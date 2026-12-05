"""The merchant console of the USDC shops: orders as x402 settles them, refunds, catalog, wallet,
reconciliation, and a receiving-address change that only the bank can approve.

The shops are our own fictional ones. The merchant never touches Mandato AI's rules: a new address
is only a request until the bank agrees, and until then a paywall that asks for it is refused.
"""

from __future__ import annotations

import re
import secrets
import time
from datetime import datetime
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from common.money import to_gel
from common.shop_directory import SHOPS, usdc_only
from payments.adapter import RailError, RailUnknown
from payments.solana_rail import SignerRefused, usdc

from .solana import DEVNET_CAIP2, USDC_MINT

UNREACHABLE = (RailError, RailUnknown, SignerRefused, KeyError, ValueError, TypeError)
_ADDRESS = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
_SKU = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
# what a merchant reads for each state of a payment
STATUS_KA = {
    "paid": "გადახდილი (დადასტურებული)", "delivered": "მიწოდებული", "refunded": "დაბრუნებული",
    "partial": "ნაწილობრივ დაბრუნებული", "requested": "დაბრუნების მოთხოვნა", "failed": "არ შესრულდა",
    "unknown": "მოწმდება",
}


class Refund(BaseModel):
    usdc: float | None = Field(default=None, gt=0, le=100)  # None = what was asked for, or everything if nothing was


class Refusal(BaseModel):
    reason: str = Field(min_length=3, max_length=200)


class AddressRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    address: str = Field(max_length=60)


class AddressDecision(BaseModel):
    approve: bool
    pin: str = ""


_BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def is_address(text: str) -> bool:
    """Base58 for exactly 32 bytes, which is what a Solana address is."""
    if not _ADDRESS.fullmatch(text):
        return False
    number = 0
    for char in text:
        number = number * 58 + _BASE58.index(char)
    leading = len(text) - len(text.lstrip("1"))
    return leading + (number.bit_length() + 7) // 8 == 32


def usdc_shop(shop_id: str) -> str:
    if shop_id not in SHOPS or not usdc_only(shop_id):
        raise HTTPException(404, "ამ მაღაზიას USDC კონსოლი არ აქვს")
    return shop_id


async def shop_admin(s: Any, shop_id: str, method: str, path: str, **kwargs: Any) -> Any:
    try:
        response = await s.shop_clients[shop_id].request(
            method, f"/admin{path}", headers={"x-admin-token": s.secrets["shop_admin_token"]}, **kwargs)
        body = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(502, "მაღაზია ახლა მიუწვდომელია") from exc
    if response.status_code >= 400:
        detail = body.get("detail")
        if isinstance(detail, list):  # a validation message the merchant can act on
            detail = "; ".join(f"{'.'.join(str(x) for x in d['loc'][1:])}: {d['msg']}" for d in detail)
        raise HTTPException(response.status_code, detail or "მაღაზიამ უარი თქვა")
    return body


async def live_product(s: Any, shop_id: str, sku: str) -> dict[str, Any]:
    usdc_shop(shop_id)
    if not _SKU.fullmatch(sku):
        raise HTTPException(404, "no such product")
    item = next((p for p in await shop_admin(s, shop_id, "GET", "/products") if p["sku"] == sku), None)
    if item is None or not item.get("active", True):
        raise HTTPException(404, "no such product")
    if not item["in_stock"] or item.get("stock") == 0:
        raise HTTPException(409, "out of stock")
    return {"title": item["title"], "cents": item["price_minor"], "stock": item.get("stock"),
            "payTo": s.solana.advertised(shop_id)}


def add_store_console(s: Any, auth: Any, merchant: APIRouter, operator: APIRouter, chain: Any) -> None:
    solana, db, engine = s.solana, s.db, s.engine

    def sales(shop_id: str) -> list[dict[str, Any]]:
        return db.all("SELECT * FROM proposals WHERE merchant_id = ? ORDER BY created_at DESC LIMIT 200", (shop_id,))

    def own(shop_id: str, proposal_id: str) -> dict[str, Any]:
        p = engine.proposal(proposal_id)
        if p["merchant_id"] != usdc_shop(shop_id):
            raise HTTPException(404, "ეს შეკვეთა ამ მაღაზიის არ არის")
        return p

    def order_row(p: dict[str, Any], buyer: str | None) -> dict[str, Any] | None:
        seen = solana.view(p)
        if not seen or not (seen["signature"] or p["status"] in ("FAILED", "UNKNOWN")):
            return None  # blocked or still waiting for the customer: the shop was never paid or asked
        returned = sum(r["usdc"] for r in seen["refunds"])
        delivered = p["signals"].get("delivery", {}).get("status") == "delivered"
        state = {"REFUNDED": "refunded", "PARTIALLY_REFUNDED": "partial", "REFUND_REQUESTED": "requested",
                 "FAILED": "failed", "UNKNOWN": "unknown"}.get(p["status"], "delivered" if delivered else "paid")
        asked = p["signals"].get("refund_request")
        line = p["checkout"]["line_items"][0]
        return {
            "id": p["id"], "order_id": p["order_id"], "at": p["created_at"], "title": line["title"], "sku": line["sku"],
            "usdc": seen["usdc"], "gel": to_gel(p["total_minor"]), "buyer": buyer, "state": state, "status_ka": STATUS_KA[state],
            "signature": seen["signature"], "explorer": seen["explorer"], "refunds": seen["refunds"],
            "refunded_usdc": round(returned, 6), "left_usdc": round(max(seen["usdc"] - returned, 0), 6) if seen["signature"] else 0,
            "requested_usdc": round(seen["usdc"] * asked["amount_minor"] / p["total_minor"], 2) if asked else None,
            "requested_why": asked.get("why") if asked else None,
            # money arrived but the shop could not make the order: nothing to refuse, only to return
            "no_order": p["status"] == "REFUND_REQUESTED" and not p["order_id"],
            "digital": p["signals"].get("digital"), "stopped": p["signals"].get("stopped_ka"),
            "refused": None if p["signals"].get("refund_refused", {}).get("answered") else p["signals"].get("refund_refused", {}).get("reason"),
            "simulated": solana.mode != "devnet",
        }

    async def buyer_address() -> str | None:
        held = await chain.balances() if solana.mode == "devnet" else None
        return held["address"] if held else None

    @merchant.get("/pending-requests")
    async def pending_requests():
        """Which shops have a customer waiting for an answer, so the console can open there."""
        rows = db.all("SELECT merchant_id, COUNT(*) AS n FROM proposals WHERE status = 'REFUND_REQUESTED' GROUP BY merchant_id")
        return {r["merchant_id"]: r["n"] for r in rows if usdc_only(r["merchant_id"])}

    @merchant.get("/{shop_id}/orders")
    async def orders(shop_id: str):
        buyer = await buyer_address()
        return [row for p in sales(usdc_shop(shop_id)) if (row := order_row(p, buyer))]

    @merchant.post("/{shop_id}/orders/{proposal_id}/refund")
    async def refund(shop_id: str, proposal_id: str, body: Refund):
        own(shop_id, proposal_id)
        units = None if body.usdc is None else round(body.usdc * 1_000_000)  # the chain counts millionths
        await s.post.refund(proposal_id, reason="merchant", units=units)
        return order_row(engine.proposal(proposal_id), await buyer_address())

    @merchant.post("/{shop_id}/orders/{proposal_id}/refuse")
    async def refuse(shop_id: str, proposal_id: str, body: Refusal):
        own(shop_id, proposal_id)
        await s.post.refuse_refund(proposal_id, body.reason.strip())
        return order_row(engine.proposal(proposal_id), await buyer_address())

    @merchant.get("/{shop_id}/products")
    async def products(shop_id: str):
        keep = ("sku", "title", "description", "product_type", "price_minor", "stock", "active", "in_stock")
        return [{**{k: p.get(k) for k in keep}, "active": p.get("active", True), "price": p["price_minor"] / 100}
                for p in await shop_admin(s, usdc_shop(shop_id), "GET", "/products")]

    @merchant.post("/{shop_id}/products")
    async def new_product(shop_id: str, body: dict[str, Any]):
        made = await shop_admin(s, usdc_shop(shop_id), "POST", "/products", json=body)
        s.receipts.append("CATALOG_CHANGED", shop_id, {"sku": made["sku"], "added": True, "price_usdc": made["price_minor"] / 100})
        return made

    @merchant.put("/{shop_id}/products/{sku}")
    async def edit_product(shop_id: str, sku: str, body: dict[str, Any]):
        if not _SKU.fullmatch(sku):
            raise HTTPException(422, "bad sku")
        made = await shop_admin(s, usdc_shop(shop_id), "PUT", f"/products/{sku}", json=body)
        s.receipts.append("CATALOG_CHANGED", shop_id, {"sku": sku, "fields": sorted(body), "price_usdc": made["price_minor"] / 100})
        return made

    async def reconcile_shop(shop_id: str) -> dict[str, Any]:
        """Today's payments and refunds in our journal against what arrived at and left the shop's addresses."""
        midnight = datetime.combine(engine.today(), datetime.min.time()).timestamp()
        since = max(midnight, float(db.setting("solana_since", 0.0)))
        ours: dict[str, dict[str, int]] = {"in": {}, "out": {}}
        for p in sales(shop_id):
            seen = solana.view(p)
            if not seen:
                continue
            if seen["signature"] and p["created_at"] >= since:
                ours["in"][seen["signature"]] = solana.units(p["checkout"])
            for r in p["signals"].get("solana", {}).get("refunds", []):
                if r.get("at", p["updated_at"]) >= since:
                    ours["out"][r["signature"]] = int(r["units"])
        chain_side: dict[str, dict[str, int]] = {"in": {}, "out": {}}
        try:
            for address in solana.addresses(shop_id):
                moved = await s.signer.movements(address, since - 5)
                for side, key in (("in", "incoming"), ("out", "outgoing")):
                    for t in moved[key]:
                        chain_side[side][t["signature"]] = chain_side[side].get(t["signature"], 0) + int(t["units"])
        except UNREACHABLE:
            return {"available": False, "since": since}
        wrong = []
        for side in ("in", "out"):
            wrong += [{"signature": sig, "usdc": usdc(n), "side": side, "where": "only_ours", "explorer": solana.link(sig)}
                      for sig, n in ours[side].items() if chain_side[side].get(sig) != n]
            wrong += [{"signature": sig, "usdc": usdc(n), "side": side, "where": "only_chain", "explorer": solana.link(sig)}
                      for sig, n in chain_side[side].items() if sig not in ours[side]]

        def totals(book: dict[str, dict[str, int]]) -> dict[str, float]:
            got, back = sum(book["in"].values()), sum(book["out"].values())
            return {"in_usdc": usdc(got), "refunded_usdc": usdc(back), "net_usdc": usdc(got - back)}

        mine, theirs = totals(ours), totals(chain_side)
        return {"available": True, "since": since, "orders": len(ours["in"]), "refunds": len(ours["out"]), "ours": mine,
                "chain": theirs, "difference_usdc": round(theirs["net_usdc"] - mine["net_usdc"], 6),
                "match": not wrong, "unmatched": wrong}

    @merchant.get("/{shop_id}/wallet")
    async def wallet(shop_id: str):
        address = solana.address(usdc_shop(shop_id))
        try:
            held = await s.signer.wallet(address)
        except UNREACHABLE:
            held = None
        live = solana.mode == "devnet"
        return {"mode": solana.mode, "address": address if live else None,
                "usdc": usdc(int(held["usdc_units"])) if held else None, "sol": held["sol"] if held and live else None,
                "token_account": held["token_account"] if held else None}

    @merchant.get("/{shop_id}/reconciliation")
    async def reconciliation(shop_id: str):
        return await reconcile_shop(usdc_shop(shop_id))

    # -- settings: the receiving address ------------------------------------------
    def changes() -> list[dict[str, Any]]:
        return db.setting("address_changes", [])

    @merchant.get("/{shop_id}/settings")
    async def settings(shop_id: str):
        usdc_shop(shop_id)
        status = await chain.status()
        mine = [c for c in changes() if c["shop"] == shop_id]
        live = solana.mode == "devnet"
        return {"mode": solana.mode, "asset": "USDC (devnet)", "mint": USDC_MINT, "network": DEVNET_CAIP2,
                "facilitator": status["facilitator_url"], "facilitator_ok": status["facilitator"],
                "address": solana.address(shop_id) if live else None,
                "pending": next((c for c in mine if c["status"] == "pending"), None),
                "last": next((c for c in reversed(mine) if c["status"] != "pending"), None)}

    @merchant.post("/{shop_id}/address-change")
    async def ask_change(shop_id: str, body: AddressRequest):
        usdc_shop(shop_id)
        if not is_address(body.address):
            raise HTTPException(422, "ეს Solana მისამართი არ არის")
        mine = await chain.balances() if solana.mode == "devnet" else None
        if mine and body.address == mine["address"]:
            raise HTTPException(422, "ეს Mandato AI-ის საფულეა და არა მაღაზიის")
        if body.address == solana.address(shop_id):
            raise HTTPException(409, "ეს მისამართი უკვე რეგისტრირებულია")
        everyone = changes()
        if any(c["shop"] == shop_id and c["status"] == "pending" for c in everyone):
            raise HTTPException(409, "ერთი მოთხოვნა უკვე ელოდება ბანკს")
        change = {"id": f"ac_{secrets.token_hex(5)}", "shop": shop_id, "address": body.address,
                  "old": solana.address(shop_id), "status": "pending", "at": time.time()}
        db.set_setting("address_changes", [*everyone, change])
        s.receipts.append("ADDRESS_CHANGE_REQUESTED", shop_id, {"id": change["id"], "old": change["old"], "new": body.address})
        return change

    @operator.get("/merchants-usdc")
    async def for_the_bank():
        refused = [{"id": p["id"], "shop": p["merchant_id"], "shop_name": SHOPS[p["merchant_id"]].name,
                    "title": p["checkout"]["line_items"][0]["title"], "gel": to_gel(p["signals"]["refund_refused"]["amount_minor"]),
                    "reason": p["signals"]["refund_refused"]["reason"], "at": p["signals"]["refund_refused"]["at"]}
                   for p in db.all("SELECT * FROM proposals WHERE signals_json LIKE '%refund_refused%' ORDER BY updated_at DESC LIMIT 50")]
        listed = []
        for c in list(reversed(changes()))[:20]:
            ready = None  # can the new address receive USDC at all? asked only while the bank is deciding
            if c["status"] == "pending" and solana.mode == "devnet":
                try:
                    ready = bool((await s.signer.wallet(c["address"]))["token_account"])
                except UNREACHABLE:
                    pass
            listed.append({**c, "shop_name": SHOPS[c["shop"]].name, "token_account": ready})
        return {"address_changes": listed,
                "refused_refunds": refused}

    @operator.post("/merchants/{shop_id}/address-change/{change_id}")
    async def decide_change(shop_id: str, change_id: str, body: AddressDecision):
        auth.check_secret("operator", body.pin)
        everyone = changes()
        change = next((c for c in everyone if c["id"] == change_id and c["shop"] == usdc_shop(shop_id)), None)
        if change is None or change["status"] != "pending":
            raise HTTPException(409, "ასეთი მოთხოვნა აღარ ელოდება")
        if body.approve:
            before = db.setting("shop_addresses_before", {})
            before[shop_id] = [*before.get(shop_id, []), solana.address(shop_id)]
            db.set_setting("shop_addresses_before", before)
            db.set_setting("shop_addresses", {**db.setting("shop_addresses", {}), shop_id: change["address"]})
        change.update(status="approved" if body.approve else "rejected", decided_at=time.time())
        db.set_setting("address_changes", everyone)
        s.receipts.append("ADDRESS_CHANGE_APPROVED" if body.approve else "ADDRESS_CHANGE_REJECTED", shop_id,
                          {"id": change_id, "old": change["old"], "new": change["address"]})
        return change
