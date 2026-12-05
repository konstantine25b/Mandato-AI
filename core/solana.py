"""Mandato AI's side of a Solana payment: what may be signed, once, and the offline stand-in.

The signer cannot decide anything. At the moment of signing it asks here, and the
answer is yes only for the exact shop address, network, token and amount of a
proposal that is being paid, with its single-use approval.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import time
from typing import Any
from urllib.parse import quote

from common.shop_directory import SHOPS, usdc_only
from payments.solana_rail import EXPLORER, UNITS_PER_CENT, SignerRefused

from .db import Database

DEVNET_CAIP2 = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"
DEVNET_GENESIS = "EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG"
USDC_MINT = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"
APPROVAL_SECONDS = 120
WALLET_ID = "solana_wallet"
WALLET_LABEL = "Solana საფულე · devnet · test USDC"


def wallet_label(mode: str) -> str:
    """The wallet's name never says "devnet" where nothing is on devnet."""
    return WALLET_LABEL if mode == "devnet" else "Solana საფულე · სიმულაცია · test USDC"


def simulated(signature: str | None) -> bool:
    """A signature of the mock signer: "sim", the kind, and hex. Nothing like it exists on any chain."""
    return bool(signature) and re.fullmatch(r"sim[a-z]+[0-9a-f]{40}", signature) is not None


WALLET = {"id": WALLET_ID, "type": "wallet", "description": WALLET_LABEL, "rail": "solana_devnet", "token": "solana"}


PRICE_SHOP = "priceradar"


def may_pay_price_checks(engine: Any, categories: list[str], instruments: list[dict[str, Any]] | None = None) -> bool:
    """Whether the agent may buy price checks by itself for a task. The review screen and the agent both ask this,
    so what the person is told and what the agent does cannot differ. ``instruments`` = None for a draft,
    where the wallet has not been chosen yet."""
    return bool(
        engine.solana is not None and engine.solana.enabled and "digital" in categories
        and not engine.rail_check(WALLET)  # the rail may be switched off by the bank or the person
        and engine.profile().shop_allowed(PRICE_SHOP) and engine.policy().merchant_overrides.get(PRICE_SHOP) != "block"
        and (instruments is None or any(i.get("rail") == "solana_devnet" for i in instruments)))


class Solana:
    def __init__(self, db: Database, mode: str, merchants_url: str) -> None:
        self.db, self.mode, self.merchants_url = db, mode, merchants_url
        self._tokens: dict[str, str] = {}  # proposal -> approval token, held in memory only

    @property
    def enabled(self) -> bool:
        return self.mode in ("mock", "devnet")

    def address(self, shop: str) -> str:
        """The shop's receiving address in Mandato AI's registry: the only one that may ever be paid."""
        if approved := self.db.setting("shop_addresses", {}).get(shop):
            return approved
        return self.original_address(shop)

    def addresses(self, shop: str) -> list[str]:
        """Every address this shop has been paid at since the journal began."""
        return list(dict.fromkeys([self.original_address(shop), *self.db.setting("shop_addresses_before", {}).get(shop, []),
                                   self.address(shop)]))

    def advertised(self, shop: str) -> str:
        """What the shop's own paywall asks to be paid at: a requested new address, before the bank agreed."""
        pending = next((c for c in self.db.setting("address_changes", []) if c["shop"] == shop and c["status"] == "pending"), None)
        return pending["address"] if pending else self.address(shop)

    def original_address(self, shop: str) -> str:
        known = SHOPS[shop].solana_address
        if self.mode == "devnet":
            return known  # empty until scripts/solana_setup.py has run: every payment is then refused
        return f"Mock{hashlib.sha256(shop.encode()).hexdigest()[:28]}"

    def link(self, signature: str | None) -> str | None:
        """An Explorer link only for something that really is on the chain."""
        return EXPLORER.format(signature) if signature and self.mode == "devnet" and not simulated(signature) else None

    @staticmethod
    def units(checkout: dict[str, Any]) -> int:
        """USDC base units of a dollar checkout, from the merchant's signed cents."""
        return int(checkout["fx"]["amount_minor"]) * UNITS_PER_CENT

    def _proposal(self, proposal_id: str) -> dict[str, Any] | None:
        return self.db.one("SELECT * FROM proposals WHERE id = ?", (proposal_id,))

    def _note(self, proposal_id: str, **values: Any) -> None:
        p = self._proposal(proposal_id)
        signals = {**p["signals"], "solana": {**p["signals"].get("solana", {}), **values}}
        self.db.update("proposals", proposal_id, signals=signals)

    def terms(self, proposal_id: str) -> dict[str, Any]:
        """The payment address comes from Mandato AI's own registry and the signed cart, never from the agent."""
        p = self._proposal(proposal_id)
        line = p["checkout"]["line_items"][0]
        url = f"{self.merchants_url}/x402/{p['merchant_id']}/buy/{line['sku']}"
        if query := p["signals"].get("query"):
            url += f"?q={quote(query[:80])}"
        known = p["signals"].get("solana", {})
        token = self._tokens.get(proposal_id)
        if token is None or known.get("used"):
            token = secrets.token_hex(24)
            self._tokens[proposal_id] = token
            if not known.get("used"):
                self._note(proposal_id, url=url, token_hash=hashlib.sha256(token.encode()).hexdigest(),
                           expires=time.time() + APPROVAL_SECONDS, units=self.units(p["checkout"]))
        return {"url": url, "approval_token": token}

    def authorize(self, proposal_id: str, token: str, requirements: dict[str, Any], genesis: str) -> tuple[bool, str]:
        """Called by the signer just before signing. No await between the check and marking the token used."""
        def no(reason: str) -> tuple[bool, str]:
            if self._proposal(proposal_id):
                self._note(proposal_id, refused=reason, advertised=requirements.get("payTo"))
            return False, reason

        if genesis != DEVNET_GENESIS:
            return no("ქსელი Solana devnet არ არის")
        p = self._proposal(proposal_id)
        if p is None or p["status"] != "PROCESSING" or p["decision"] not in ("AUTO", "ASK") or not usdc_only(p["merchant_id"]):
            return no("გადახდა დამტკიცებული არ არის")
        grant = p["signals"].get("solana", {})
        if not grant.get("token_hash") or hashlib.sha256(token.encode()).hexdigest() != grant["token_hash"]:
            return no("დამტკიცების კოდი არასწორია")
        if grant.get("used"):
            return no("დამტკიცების კოდი უკვე გამოყენებულია")
        if grant["expires"] < time.time():
            return no("დამტკიცების ვადა გავიდა")
        if requirements.get("network") != DEVNET_CAIP2:
            return no("ქსელი Solana devnet არ არის")
        if requirements.get("asset") != USDC_MINT:
            return no("აქტივი devnet USDC არ არის")
        if requirements.get("payTo") != self.address(p["merchant_id"]) or not requirements.get("payTo"):
            return no("მიმღების მისამართი არ ემთხვევა მაღაზიის რეგისტრირებულ მისამართს")
        if str(requirements.get("amount")) != str(self.units(p["checkout"])):
            return no("თანხა არ ემთხვევა დამტკიცებულს")
        self._note(proposal_id, used=True)
        return True, ""

    def view(self, p: dict[str, Any]) -> dict[str, Any] | None:
        """What a screen may show about a USDC payment. In mock mode there is nothing to link to."""
        if not usdc_only(p["merchant_id"]) or not p["checkout"].get("fx"):
            return None
        grant = p["signals"].get("solana", {})
        signature, memo = grant.get("signature"), grant.get("memo")
        paid_to = grant.get("pay_to")
        fake = simulated(signature)
        # a simulation paid a made-up address: after a restart on devnet it must not be held against the real registry
        forgotten = fake and self.mode == "devnet"
        return {
            "pay_to": paid_to if self.mode == "devnet" and not fake else None,
            "registry_match": paid_to == self.address(p["merchant_id"]) if paid_to and not forgotten else None,
            # a payment made in simulation stays one, also after the app is restarted on devnet
            "mode": "mock" if simulated(signature) else self.mode, "usdc": self.units(p["checkout"]) / 1_000_000,
            "signature": signature, "explorer": self.link(signature), "memo": memo, "memo_explorer": self.link(memo),
            "refunds": [{"signature": r["signature"], "usdc": r["units"] / 1_000_000, "explorer": self.link(r["signature"]),
                         "at": r.get("at")}
                        for r in grant.get("refunds", [])],
            "advertised": (p["signals"].get("payment_required") or {}).get("payTo") or grant.get("advertised"),
            "micro": bool(p["signals"].get("micro")),
        }

    def paid(self, signature: str) -> dict[str, Any]:
        p = self.db.one("SELECT * FROM proposals WHERE rail_payment_id = ?", (signature,))
        if p is None:
            p = self.db.one("SELECT * FROM proposals WHERE signals_json LIKE ?", (f'%{signature}%',))
        grant = p["signals"].get("solana", {})
        return {"proposal_id": p["id"], "shop": p["merchant_id"], "units": grant.get("units") or self.units(p["checkout"]),
                "total_minor": p["total_minor"], "refunded_minor": p["refunded_minor"],
                "refunded_units": sum(r["units"] for r in grant.get("refunds", []))}


class MockSigner:
    """SOLANA_MODE=mock: no network and no chain. It still asks the same authorize question.
    Its "signatures" start with "sim" and are never shown as links."""

    def __init__(self, solana: Solana, balance_units: int = 20_000_000) -> None:
        self.solana, self.balance_units = solana, balance_units
        self.calls: list[tuple[str, str]] = []
        self.pay_to_override = ""
        self.sent: dict[str, dict[str, Any]] = {}
        self.memos: dict[str, str] = {}
        self.extra_incoming: list[dict[str, Any]] = []  # money that arrived outside Mandato AI (tests)

    def _signature(self, kind: str, key: str) -> str:
        return f"sim{kind}{hashlib.sha256(key.encode()).hexdigest()[:40]}"

    async def wallet(self, address: str) -> dict[str, Any]:
        received = sum(int(x["amount"]) - x["refunded"] for x in self.sent.values() if x["payTo"] == address)
        return {"address": address, "sol": 0.0, "usdc_units": str(received), "token_account": True}

    async def movements(self, address: str, since: float) -> dict[str, list[dict[str, Any]]]:
        mine = [x for x in [*self.sent.values(), *self.extra_incoming] if x["payTo"] == address]
        return {"incoming": [{"signature": x["signature"], "units": x["amount"], "at": x["at"]} for x in mine if x["at"] >= since],
                "outgoing": [{"signature": r["signature"], "units": r["units"], "at": r["at"]}
                             for x in mine for r in x.get("refunds", []) if r["at"] >= since]}

    async def pay(self, url: str, proposal_id: str, approval_token: str) -> dict[str, Any]:
        self.calls.append(("pay", proposal_id))
        signature = self._signature("pay", proposal_id)
        if signature in self.sent:
            return self.sent[signature]
        p = self.solana._proposal(proposal_id)
        units = self.solana.units(p["checkout"])
        wanted = {"network": DEVNET_CAIP2, "asset": USDC_MINT, "amount": str(units),
                  "payTo": self.pay_to_override or self.solana.advertised(p["merchant_id"])}
        allowed, reason = self.solana.authorize(proposal_id, approval_token, wanted, DEVNET_GENESIS)
        if not allowed:
            raise SignerRefused("ABORTED", reason)
        if units > self.balance_units:
            raise SignerRefused("INSUFFICIENT", "insufficient USDC")
        self.balance_units -= units
        self.sent[signature] = {"signature": signature, "payTo": wanted["payTo"], "amount": str(units),
                                "network": DEVNET_CAIP2, "body": {"simulated": True}, "refunded": 0, "at": time.time()}
        return self.sent[signature]

    async def anchor(self, proposal_id: str, receipt_hash: str, payment_signature: str) -> str:
        self.calls.append(("anchor", proposal_id))
        text = f"mandato:v1:{proposal_id}:{receipt_hash}:{payment_signature}"
        signature = self._signature("memo", text)
        self.memos[signature] = text
        return signature

    async def refund(self, shop: str, units: int, proposal_id: str, payment_signature: str, refund_id: str) -> str:
        self.calls.append(("refund", proposal_id))
        self.balance_units += units
        signature = self._signature("refund", f"{proposal_id}:{refund_id}")
        if payment_signature in self.sent:
            self.sent[payment_signature]["refunded"] += units
            self.sent[payment_signature].setdefault("refunds", []).append({"signature": signature, "units": str(units), "at": time.time()})
        return signature

    async def status(self, signature: str) -> dict[str, Any]:
        if signature in self.memos:
            return {"found": True, "status": "finalized", "failed": False, "memos": [self.memos[signature]]}
        found = self.sent.get(signature)
        return {"found": found is not None, "status": "finalized" if found else "unknown", "failed": False,
                "refunded_units": str(found["refunded"]) if found else "0",
                "refunds": found.get("refunds", []) if found else []}

    async def by_proposal(self, proposal_id: str) -> dict[str, Any]:
        return self.sent.get(self._signature("pay", proposal_id), {})

    async def balance(self) -> dict[str, Any]:
        return {"address": "MockMandato", "usdc_units": str(self.balance_units), "sol": 1.0}
