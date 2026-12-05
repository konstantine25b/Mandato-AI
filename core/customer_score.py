"""Customer score: the bank's own 0–100 view of the person whose agent is paying.

Computed only from what Mandato AI already records. Like the merchant score it has a tier and
reasons; the customer can read it and cannot change it. Someone with fewer purchases than the
bank's "first N always ask" rule is simply "new": that rule already asks them.
"""

from __future__ import annotations

import time
from typing import Any

from .db import Database
from .policy import Policy

TIER_KA = {"trusted": "სანდო", "standard": "სტანდარტული", "low": "დაბალი", "new": "ახალი"}
BAD_OUTCOMES = ("not_delivered", "wrong_item", "damaged")
MANIPULATION = ("MANIPULATION_DETECTED", "GATE_SELLER_INJECTION")


def line(score: int, tier: str) -> str:
    return f"Customer score {score} / 100 · {TIER_KA[tier]}"


class CustomerScore:
    def __init__(self, db: Database) -> None:
        self.db = db

    def purchases(self, user_id: str) -> int:
        """The same count the "first N purchases always ask" rule uses."""
        rows = self.db.all("SELECT id, proposal_id FROM history WHERE user_id = ?", (user_id,))
        return len({r["proposal_id"] or f"seed{r['id']}" for r in rows})

    def signals(self, user_id: str, policy: Policy) -> dict[str, int]:
        rule, now = policy.customer_score, time.time()
        since = now - rule.window_days * 86400
        recent = now - rule.manipulation_days * 86400
        good = returns = declined = 0
        manipulated = False
        for p in self.db.all("SELECT * FROM proposals WHERE user_id = ? AND created_at > ?", (user_id, since)):
            if p["signals"].get("micro"):
                continue
            outcome = (p["signals"].get("delivery") or {}).get("outcome")
            returned = p["status"] in ("REFUNDED", "PARTIALLY_REFUNDED") and p["note"] == "user_request"
            returns += returned
            good += bool(p["order_id"]) and outcome == "delivered_ok" and not returned
            declined += p["status"] == "DECLINED"
            manipulated |= (p["created_at"] > recent and p["decision"] == "BLOCK"
                            and any(r["code"] in MANIPULATION for r in p["reasons"]))
        wrong_pins = len(self.db.all(
            "SELECT seq FROM receipts WHERE type = 'PIN_FAILED' AND subject = ? AND ts > ?", (user_id, since)))
        rejected = len(self.db.all(
            "SELECT id FROM feedback WHERE user_id = ? AND kind = 'reject' AND ts > ?", (user_id, since)))
        return {"good_purchases": good, "returns": returns, "declined": declined, "wrong_pins": wrong_pins,
                "rejected": rejected, "manipulated": int(manipulated)}

    def compute(self, user_id: str, policy: Policy | None = None) -> dict[str, Any]:
        policy = policy or Policy()
        rule = policy.customer_score
        s = self.signals(user_id, policy)
        reasons: list[dict[str, Any]] = []

        def adjust(code: str, delta: int, text_ka: str) -> None:
            if delta:
                reasons.append({"code": code, "delta": delta, "text_ka": text_ka})

        adjust("GOOD_PURCHASES", min(rule.good_purchase * s["good_purchases"], rule.good_purchase_max),
               f"გამართულად მოსული შესყიდვა: {s['good_purchases']}")
        adjust("CUSTOMER_REFUNDS", -min(rule.refund * s["returns"], rule.refund_max), f"დაბრუნება: {s['returns']}")
        failures = s["declined"] + s["wrong_pins"]
        adjust("DECLINED_OR_PIN", -min(rule.declined * failures, rule.declined_max),
               f"ბანკის უარი: {s['declined']}, არასწორი PIN: {s['wrong_pins']}")
        adjust("REJECTED_PROPOSALS", -min(rule.rejected * s["rejected"], rule.rejected_max),
               f"აგენტის შემოთავაზება არასწორად ჩაითვალა: {s['rejected']}")
        adjust("AGENT_MANIPULATED", -rule.manipulation * s["manipulated"],
               f"ბოლო {rule.manipulation_days} დღეში აგენტზე მანიპულაცია დაიბლოკა")
        score = max(0, min(100, rule.start + sum(r["delta"] for r in reasons)))
        purchases = self.purchases(user_id)
        if purchases < policy.cold_start_purchases:
            tier = "new"
        else:
            tier = "trusted" if score >= rule.trusted_from else "standard" if score >= rule.standard_from else "low"
        return {"score": score, "tier": tier, "reasons": reasons, "signals": s, "purchases": purchases,
                "start": rule.start, "window_days": rule.window_days, "line": line(score, tier)}
