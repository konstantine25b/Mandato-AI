"""The bank's audit, one customer at a time: what their agent did, and where the proof is.

Read-only. Nothing here decides, pays or approves. The Solana rows come from the same code as the
customer's wallet page, so the two can never tell different stories.
"""

from __future__ import annotations

import time
from typing import Any

from common.money import to_gel, to_minor
from common.shop_directory import SHOPS, product_name, usdc_only
from common.taxonomy import PRODUCT_TYPES

from .customer_score import CustomerScore
from .task_list import short_title

PAID = ("CAPTURED", "PARTIALLY_REFUNDED", "REFUNDED", "REFUND_REQUESTED")
# the chips of the table; the tpay gateway and the card are one flow
FILTERS = {"tbc_card": "tbc_card", "tpay": "tbc_card", "bank_account": "bank_account",
           "installments": "installments", "solana_usdc": "solana_usdc"}
# The entry that proves what happened to a payment, most telling first.
PROOF = ("PAYMENT_CAPTURED", "SOLANA_PAID", "PAYMENT_HELD", "USER_REJECTED", "DECISION", "USER_REQUESTED")


def paid_over(db: Any, p: dict[str, Any]) -> str:
    """Which payment rail a proposal belongs to."""
    if usdc_only(p["merchant_id"]):
        return "solana_usdc"
    if "installment" in p["signals"]:
        return "installments"
    row = db.one("SELECT * FROM mandates WHERE id = ?", (p["mandate_id"],))
    found = next((i for i in (row or {}).get("instruments", []) if i["id"] == p["instrument_id"]), {})
    chosen = p["signals"].get("user_request", {}).get("instrument") or found
    return "bank_account" if chosen.get("type") == "account" else "tbc_card"


def decider(p: dict[str, Any]) -> str:
    """Who settled it, in the four words the audit uses."""
    if p["decided_by"] == "user_approval" or p["status"] == "REJECTED" or p["decided_by"] == "user_limit":
        return "customer"
    if p["decision"] == "AUTO":
        return "mandato"
    return {"bank_policy": "bank_policy", "firewall": "firewall"}.get(p["decided_by"], "mandato")


class Audit:
    def __init__(self, services: Any, chain: Any, customers: dict[str, dict[str, Any]]) -> None:
        self.s, self.chain, self.customers = services, chain, customers

    # -- the receipt chain ---------------------------------------------------------
    def entries(self, user_id: str, limit: int | None = 200) -> list[dict[str, Any]]:
        """Every journal entry about this person: their tasks, their payments and their settings."""
        db = self.s.db
        own = [user_id]
        own += [r["id"] for r in db.all("SELECT id FROM mandates WHERE user_id = ?", (user_id,))]
        own += [r["id"] for r in db.all("SELECT id FROM proposals WHERE user_id = ?", (user_id,))]
        found = self.s.receipts.entries(own)
        return found[-limit:] if limit else found

    # -- customers -----------------------------------------------------------------
    def table(self) -> list[dict[str, Any]]:
        return [self._customer(user_id) for user_id in self.customers]

    def _customer(self, user_id: str) -> dict[str, Any]:
        engine, db, about = self.s.engine, self.s.db, self.customers[user_id]
        since = engine.month_start()
        score = CustomerScore(db).compute(user_id, engine.policy())
        out = {"id": user_id, "name": about["name"], "demo": about["seeded"],
               "score": score["score"], "tier": score["tier"]}
        if about["seeded"]:  # a card-only customer known from their history, nothing else
            rows = db.all("SELECT * FROM history WHERE user_id = ? AND seeded = 1", (user_id,))
            month = sum(r["amount_minor"] for r in rows if r["ts"] >= since)
            return {**out, "paused": about["paused"], "month_gel": to_gel(month), "month_usdc": 0.0,
                    "transactions": len(rows), "blocked": 0}
        rows = db.all("SELECT * FROM proposals WHERE user_id = ?", (user_id,))
        gel_minor, usdc = 0, 0.0
        for p in rows:
            if p["status"] not in PAID or p["created_at"] < since:
                continue
            seen = self.s.solana.view(p)
            if usdc_only(p["merchant_id"]):
                if seen:
                    usdc += seen["usdc"] - sum(r["usdc"] for r in seen["refunds"])
            else:
                gel_minor += p["total_minor"] - p["refunded_minor"]
        return {**out, "paused": engine.profile().paused, "month_gel": to_gel(gel_minor), "month_usdc": round(usdc, 6),
                "transactions": len(rows), "blocked": sum(p["decision"] == "BLOCK" for p in rows)}

    # -- transactions --------------------------------------------------------------
    def transactions(self, user_id: str, rail: str | None = None) -> list[dict[str, Any]]:
        rows = self._seeded(user_id) if self.customers[user_id]["seeded"] else self._agent(user_id)
        if rail:
            rows = [r for r in rows if r["rail"] == FILTERS[rail]]
        return sorted(rows, key=lambda r: r["at"], reverse=True)

    def _seeded(self, user_id: str) -> list[dict[str, Any]]:
        """Past card purchases of a demo customer. There is no decision and no receipt to show, and none is made up."""
        return [{
            "key": f"history-{r['id']}", "kind": "seeded", "at": r["ts"], "task": "", "shop": r["merchant_id"],
            "shop_name": SHOPS[r["merchant_id"]].name, "items": PRODUCT_TYPES[r["product_type"]][2],
            "amount_gel": to_gel(r["amount_minor"]), "usdc": None, "rail": "tbc_card", "decision": None,
            "decided_by": None, "status": "CAPTURED", "refund_refused": None, "proposal_id": None,
            "payment_id": None, "receipt_hash": None, "receipt_ok": None, "solana": None,
        } for r in self.s.db.all("SELECT * FROM history WHERE user_id = ? AND seeded = 1", (user_id,))]

    def _agent(self, user_id: str) -> list[dict[str, Any]]:
        check = self.s.receipts.verify()  # once for the whole table: every row is judged against the same chain
        journal: dict[str, list[dict[str, Any]]] = {}
        for entry in self.entries(user_id, limit=None):
            journal.setdefault(entry["subject"], []).append(entry)

        def proof(entry: dict[str, Any] | None) -> dict[str, Any]:
            """Sound means: its own signature and every link up to it verify."""
            if entry is None:
                return {"receipt_hash": None, "receipt_ok": False}
            return {"receipt_hash": entry["hash"], "receipt_ok": check["ok"] or entry["seq"] < check["broken_at"]}

        def of(proposal_id: str, *kinds: str) -> list[dict[str, Any]]:
            return [e for e in journal.get(proposal_id, []) if e["type"] in kinds]

        def main_entry(proposal_id: str) -> dict[str, Any] | None:
            for kind in PROOF:
                if found := of(proposal_id, kind):
                    return found[-1]
            return (journal.get(proposal_id) or [None])[-1]

        tasks = {m["id"]: short_title(m["user_text"])
                 for m in self.s.db.all("SELECT * FROM mandates WHERE user_id = ?", (user_id,))}
        rows: list[dict[str, Any]] = []
        checks: list[dict[str, Any]] = []  # the agent's own paid price checks, grouped below
        for p in self.s.db.all("SELECT * FROM proposals WHERE user_id = ?", (user_id,)):
            lines = p["checkout"].get("line_items", [])
            seen = self.s.solana.view(p)
            base = {
                "key": p["id"], "kind": "purchase", "at": p["created_at"], "task": tasks.get(p["mandate_id"], ""),
                "shop": p["merchant_id"], "shop_name": SHOPS[p["merchant_id"]].name if p["merchant_id"] in SHOPS else p["merchant_id"],
                "items": ", ".join(product_name(l["product"]["brand"], l["product"]["model"])
                                   + (f" ×{l['quantity']}" if l["quantity"] > 1 else "") for l in lines),
                "amount_gel": to_gel(p["total_minor"]), "usdc": seen["usdc"] if seen else None,
                "rail": paid_over(self.s.db, p), "decision": p["decision"], "decided_by": decider(p),
                "status": p["status"], "proposal_id": p["id"], "payment_id": p["rail_payment_id"],
                # whether the person actually answered yes, as opposed to merely being the one who would have been asked
                "approved": bool(p["approval_resolved_at"]) and p["status"] != "REJECTED",
                "refund_refused": None if p["signals"].get("refund_refused", {}).get("answered")
                else p["signals"].get("refund_refused", {}).get("reason"),
                "solana": None, **proof(main_entry(p["id"])),
            }
            on_chain = self.chain.activity(p)
            price_check = bool(on_chain) and on_chain[0]["micro"]
            for a in on_chain:
                if a["kind"] == "paid" and price_check:
                    checks.append({**a, "receipt": proof((of(p["id"], "SOLANA_PAID") or [None])[-1]),
                                   "status": p["status"], "automatic": p["decision"] == "AUTO"})
                    continue
                if a["kind"] == "paid":
                    base["solana"] = {"mode": seen["mode"], **{k: a[k] for k in ("signature", "explorer", "memo", "memo_explorer")}}
                    base.update(proof((of(p["id"], "SOLANA_PAID") or [None])[-1]))
                    continue
                entry = next((e for e in of(p["id"], "SOLANA_REFUNDED") if e["payload"]["signature"] == a["signature"]), None)
                rows.append({**base, "key": a["signature"], "kind": "refund", "at": a["at"], "usdc": a["usdc"],
                             "amount_gel": a["gel"], "status": "REFUNDED", "decision": None, "decided_by": None,
                             "refund_refused": None, "payment_id": a["signature"], **proof(entry),
                             "solana": {"mode": seen["mode"], "signature": a["signature"], "explorer": a["explorer"],
                                        "memo": None, "memo_explorer": None}})
            if not price_check:  # a price check is shown inside its task's group
                rows.append(base)
            if not usdc_only(p["merchant_id"]):  # money returned to a card or account, one row each time
                returned = 0
                for entry in of(p["id"], "REFUNDED", "REFUND_CONFIRMED"):
                    # a refund whose answer was lost is confirmed later, as the total returned so far
                    amount = (entry["payload"]["amount_minor"] if entry["type"] == "REFUNDED"
                              else to_minor(entry["payload"]["refunded"]) - returned)
                    if amount <= 0:
                        continue
                    returned += amount
                    rows.append({**base, "key": f"refund-{entry['seq']}", "kind": "refund", "at": entry["ts"],
                                 "amount_gel": to_gel(amount), "status": "REFUNDED",
                                 "decision": None, "decided_by": None, "refund_refused": None, **proof(entry)})
        by_signature = {a["signature"]: a for a in checks}
        for group in self.chain.grouped(checks):
            parts = [by_signature[i["signature"]] for i in group["items"]]
            items = [{**i, **by_signature[i["signature"]]["receipt"]} for i in group["items"]]
            automatic = all(a["automatic"] for a in parts)  # one approved by hand and the group is not "AUTO"
            states = {a["status"] for a in parts}
            status = (states.pop() if len(states) == 1 else "REFUND_REQUESTED" if "REFUND_REQUESTED" in states
                      else "PARTIALLY_REFUNDED")
            rows.append({
                "key": f"checks-{group['mandate_id']}", "kind": "checks", "at": group["at"],
                "task": short_title(group["task"]), "shop": group["shop"], "shop_name": group["shop_name"], "items": "",
                "amount_gel": group["gel"], "usdc": group["usdc"], "rail": "solana_usdc",
                "decision": "AUTO" if automatic else "ASK", "decided_by": "mandato" if automatic else "customer",
                "status": status, "refund_refused": None, "proposal_id": parts[0]["proposal_id"], "payment_id": None,
                "receipt_hash": items[0]["receipt_hash"], "receipt_ok": all(i["receipt_ok"] for i in items),
                "solana": {"mode": self.s.solana.mode}, "count": group["count"], "checks": items,
            })
        return rows


def seed_customers(db: Any, customers: dict[str, dict[str, Any]]) -> None:
    """MOCK history for the card-only demo customers, so the customers table is a table."""
    for user_id, about in customers.items():
        if not about["seeded"] or db.one("SELECT id FROM history WHERE user_id = ?", (user_id,)):
            continue
        for merchant, product_type, category, amount, days_ago in about["history"]:
            db.insert("history", user_id=user_id, merchant_id=merchant, product_type=product_type, category=category,
                      amount_minor=amount, ts=time.time() - days_ago * 86400, seeded=1)
