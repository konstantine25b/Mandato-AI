"""Read-only views of the Solana side for the screens: live status, the on-chain receipt check,
the wallet page and the bank's status block. Nothing here decides or pays anything."""

from __future__ import annotations

import os
import time
from typing import Any

import httpx

from common.money import to_gel
from common.shop_directory import SHOPS, usdc_only
from payments.adapter import RailError, RailUnknown
from payments.solana_rail import SignerRefused, usdc

from .solana import DEVNET_CAIP2, DEVNET_GENESIS, simulated

UNREACHABLE = (RailError, RailUnknown, SignerRefused, KeyError, ValueError, TypeError)
STAGES = {"processed": "sent", "confirmed": "confirmed", "finalized": "final"}


class ChainViews:
    def __init__(self, services: Any) -> None:
        self.s = services
        self._chain: dict[str, tuple[float, dict[str, Any]]] = {}
        self._balance: tuple[float, dict[str, Any] | None] = (0.0, None)

    async def balances(self) -> dict[str, Any] | None:
        """The Mandato AI wallet, read at most every ten seconds."""
        at, known = self._balance
        if time.time() - at < 10 and self.s.solana.mode == "devnet":
            return known
        try:
            out = await self.s.signer.balance()
            known = {"address": out["address"], "usdc": usdc(int(out["usdc_units"])), "sol": float(out["sol"])}
        except UNREACHABLE:
            known = None
        self._balance = (time.time(), known)
        return known

    async def proposal(self, p: dict[str, Any]) -> dict[str, Any]:
        """Where the payment is on the chain, and whether the anchored memo really names our journal entry."""
        grant = p["signals"].get("solana", {})
        signature, memo = grant.get("signature"), grant.get("memo")
        if not signature or not usdc_only(p["merchant_id"]):
            return {"stage": "none", "receipt": "none"}
        at, known = self._chain.get(p["id"], (0.0, None))
        if known and (time.time() - at < 4 or (known["stage"] == "final" and known["receipt"] == "verified")):
            return known
        try:
            found = await self.s.signer.status(signature)
            if simulated(signature) and (self.s.solana.mode == "devnet" or not found.get("found")):
                return {"stage": "none", "receipt": "none"}  # a simulation forgotten by a restart claims nothing
            stage = ("failed" if found.get("failed") else
                     STAGES.get(str(found.get("status")), "sent") if found.get("found") else "sent")
        except UNREACHABLE:
            if simulated(signature):
                return {"stage": "none", "receipt": "none"}
            stage = "unknown"
        out = {"stage": stage, "receipt": await self._receipt(p, signature, memo)}
        self._chain[p["id"]] = (time.time(), out)
        return out

    async def _receipt(self, p: dict[str, Any], signature: str, memo: str | None) -> str:
        entry = next((e for e in self.s.receipts.entries([p["id"]]) if e["type"] == "SOLANA_PAID"), None)
        if not memo or entry is None or not self.s.receipts.verify()["ok"]:
            return "failed"
        try:
            found = await self.s.signer.status(memo)
        except UNREACHABLE:
            return "unknown"
        if not found.get("found"):
            return "pending"
        wanted = f"mandato:v1:{p['id']}:{entry['hash']}:{signature}"
        return "verified" if not found.get("failed") and any(wanted in str(m) for m in found.get("memos", [])) else "failed"

    async def wallet(self, user_id: str) -> dict[str, Any]:
        solana = self.s.solana
        if not solana.enabled:
            return {"mode": "off"}
        held = await self.balances()
        try:
            rate = (await self.s.engine.merchants.rate("USD"))[0]
        except Exception:  # the rate service is down: show USDC without a lari figure
            rate = None
        activity: list[dict[str, Any]] = []
        for p in self.s.db.all("SELECT * FROM proposals WHERE user_id = ? ORDER BY created_at DESC LIMIT 100", (user_id,)):
            activity += self.activity(p)
        activity = self.grouped(activity)
        activity.sort(key=lambda a: a["at"], reverse=True)
        live = solana.mode == "devnet"
        return {"mode": solana.mode, "address": held["address"] if live and held else None,
                "usdc": held["usdc"] if held else None, "sol": held["sol"] if held else None, "rate": rate,
                "micro": self.s.engine.policy().rails.solana_usdc.model_dump(
                    include={"max_payment_usd", "per_task_usd", "per_day_usd"}), "activity": activity[:30]}

    def activity(self, p: dict[str, Any]) -> list[dict[str, Any]]:
        """What one payment did on the chain: the payment itself, then each refund. Empty if nothing was sent.
        The customer's wallet and the bank's audit both read it from here."""
        seen = self.s.solana.view(p)
        if not seen or not seen["signature"]:
            return []
        row = {"proposal_id": p["id"], "mandate_id": p["mandate_id"], "micro": seen["micro"], "shop": p["merchant_id"],
               "shop_name": SHOPS[p["merchant_id"]].name, "usdc": seen["usdc"], "gel": to_gel(p["total_minor"]),
               "at": p["created_at"]}
        out = [{**row, "kind": "paid", "signature": seen["signature"], "explorer": seen["explorer"],
                "memo": seen["memo"], "memo_explorer": seen["memo_explorer"]}]
        for r in seen["refunds"]:
            out.append({**row, "kind": "refund", "usdc": r["usdc"],
                        "gel": to_gel(round(p["total_minor"] * r["usdc"] / seen["usdc"])), "at": r.get("at") or p["updated_at"],
                        "signature": r["signature"], "explorer": r["explorer"]})
        return out

    def grouped(self, activity: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The agent's price checks of one task become one row; each transaction stays reachable inside it."""
        out: list[dict[str, Any]] = []
        groups: dict[str, dict[str, Any]] = {}
        for a in activity:
            if not (a["micro"] and a["kind"] == "paid"):
                out.append(a)
                continue
            group = groups.get(a["mandate_id"])
            if group is None:
                task = self.s.db.one("SELECT user_text FROM mandates WHERE id = ?", (a["mandate_id"],))
                group = groups[a["mandate_id"]] = {**a, "kind": "checks", "count": 0, "usdc": 0.0, "gel": 0.0,
                                                   "task": task["user_text"] if task else "", "items": []}
                out.append(group)
            group["count"] += 1
            group["usdc"] = round(group["usdc"] + a["usdc"], 6)
            group["gel"] = round(group["gel"] + a["gel"], 2)
            group["at"] = max(group["at"], a["at"])
            group["items"].append({k: a[k] for k in ("signature", "explorer", "memo_explorer", "at", "proposal_id")})
        return out

    async def status(self) -> dict[str, Any]:
        """The bank's technical block."""
        solana = self.s.solana
        out: dict[str, Any] = {"mode": solana.mode, "network": DEVNET_CAIP2, "rpc": None, "devnet": None,
                               "facilitator": None, "facilitator_url": None, "wallet": None, "last_anchor": None}
        anchored = next((e for e in reversed(self.s.receipts.entries(limit=500)) if e["type"] == "SOLANA_ANCHORED"), None)
        if anchored:
            memo = anchored["payload"]["memo_signature"]
            out["last_anchor"] = {"at": anchored["ts"], "signature": memo, "explorer": solana.link(memo)}
        if solana.mode != "devnet":
            return out
        rpc = os.environ.get("SOLANA_RPC_URL") or "https://api.devnet.solana.com"
        url = (os.environ.get("X402_FACILITATOR_URL") or "https://x402.org/facilitator").rstrip("/")
        async with httpx.AsyncClient(timeout=8, follow_redirects=True) as client:
            async def ask(method: str) -> Any:
                response = await client.post(rpc, json={"jsonrpc": "2.0", "id": 1, "method": method})
                return response.json().get("result")

            try:
                out["rpc"] = await ask("getHealth") == "ok"
                out["devnet"] = await ask("getGenesisHash") == DEVNET_GENESIS
            except (httpx.HTTPError, ValueError):
                out["rpc"] = False
            try:
                kinds = (await client.get(f"{url}/supported")).json()["kinds"]
                out["facilitator"] = any(k.get("scheme") == "exact" and k.get("network") == DEVNET_CAIP2 for k in kinds)
            except (httpx.HTTPError, ValueError, KeyError):
                out["facilitator"] = False
        out["facilitator_url"] = url
        out["wallet"] = await self.balances()
        return out
