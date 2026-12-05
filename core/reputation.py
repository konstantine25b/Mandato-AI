"""Merchant reputation: Mandato AI's own score for each shop, computed from what it has seen.

The directory tier is only the starting point. A shop can neither set nor read-write it;
the bank's risk team may override the result or block the shop.
"""

from __future__ import annotations

import time
from typing import Any

from .db import Database
from .merchants import REGISTRY
from .policy import MerchantScoreRule, Policy

WINDOW = 90 * 24 * 3600


TIER_KA = {"trusted": "სანდო", "standard": "სტანდარტული", "low": "დაბალი"}


def line(score: int, tier: str) -> str:
    return f"Merchant score {score} / 100 · {TIER_KA[tier]}"


def tier_of(score: int, rule: MerchantScoreRule | None = None) -> str:
    rule = rule or MerchantScoreRule()
    return "trusted" if score >= rule.trusted_from else "standard" if score >= rule.standard_from else "low"


class MerchantReputation:
    def __init__(self, db: Database) -> None:
        self.db = db

    def signals(self, shop_id: str) -> dict[str, Any]:
        since = time.time() - WINDOW
        rows = self.db.all("SELECT * FROM proposals WHERE merchant_id = ? AND created_at > ?", (shop_id, since))
        injected: set[str] = set()
        pressured: set[str] = set()
        priced_wrong: set[str] = set()
        good = bad = returns = failed = orders = 0
        for p in rows:
            for sku, fields in (p["signals"].get("findings") or {}).items():
                found = [f for items in fields.values() for f in items]
                if any(f.get("severity") == "injection" for f in found):
                    injected.add(sku)
                elif any(f.get("severity") == "pressure" for f in found):
                    pressured.add(sku)
            if p["signals"].get("price") in ("far_above", "too_cheap"):
                priced_wrong.update(line["sku"] for line in p["checkout"].get("line_items", []))
            failed += p["status"] == "MERCHANT_FAILED"
            if not p["order_id"]:
                continue
            orders += 1
            outcome = (p["signals"].get("delivery") or {}).get("outcome")
            if outcome in ("not_delivered", "wrong_item", "damaged"):
                bad += 1
            elif outcome == "delivered_ok":
                good += 1
            if p["status"] in ("REFUNDED", "PARTIALLY_REFUNDED") and p["note"] == "user_request":
                returns += 1
        return {"orders": orders, "good_deliveries": good, "bad_deliveries": bad, "returns": returns,
                "failed_orders": failed, "injected_listings": len(injected),
                "pressure_listings": len(pressured), "price_anomalies": len(priced_wrong)}

    def compute(self, shop_id: str, policy: Policy | None = None) -> dict[str, Any]:
        info = REGISTRY[shop_id]
        policy = policy or Policy()
        rule = policy.merchant_score
        s = self.signals(shop_id)
        reasons: list[dict[str, Any]] = []

        def adjust(code: str, delta: int, text_ka: str) -> None:
            if delta:
                reasons.append({"code": code, "delta": delta, "text_ka": text_ka})

        adjust("BAD_DELIVERIES", -min(rule.bad_delivery * s["bad_deliveries"], rule.bad_delivery_max),
               f"ცუდად მოსული შეკვეთა: {s['bad_deliveries']}")
        if s["good_deliveries"] >= 2 and not s["bad_deliveries"]:
            adjust("RELIABLE_DELIVERY", rule.reliable_bonus, f"გამართული მიწოდება: {s['good_deliveries']}")
        adjust("REFUNDS", -min(rule.refund * s["returns"], rule.refund_max), f"დაბრუნებული შესყიდვა: {s['returns']}")
        adjust("FAILED_ORDERS", -min(rule.failed_order * s["failed_orders"], rule.failed_order_max),
               f"შეკვეთა ვერ მიიღო: {s['failed_orders']}")
        adjust("INJECTED_LISTINGS", -min(rule.injection * s["injected_listings"], rule.injection_max),
               f"აღწერაში აგენტისთვის დაწერილი ინსტრუქცია: {s['injected_listings']} განცხადება")
        adjust("PRESSURE_LISTINGS", -min(rule.pressure * s["pressure_listings"], rule.pressure_max),
               f"ხელოვნური აჩქარება აღწერაში: {s['pressure_listings']} განცხადება")
        adjust("PRICE_ANOMALIES", -min(rule.price_anomaly * s["price_anomalies"], rule.price_anomaly_max),
               f"საბაზროსგან მკვეთრად განსხვავებული ფასი: {s['price_anomalies']} ნივთი")
        start = {"trusted": rule.start_trusted, "standard": rule.start_standard, "low": rule.start_low}[info.tier]
        score = max(0, min(100, start + sum(r["delta"] for r in reasons)))
        computed = tier_of(score, rule)
        override = policy.merchant_overrides.get(shop_id)
        return {
            "id": shop_id, "name": info.name, "score": score, "computed_tier": computed,
            "tier": computed if override in (None, "block") else override, "base_tier": info.tier,
            "override": override, "blocked": override == "block", "cutoffs": [rule.trusted_from, rule.standard_from],
            "new": not (s["orders"] or reasons), "reasons": reasons, "signals": s,
        }

    def tier(self, shop_id: str, policy: Policy | None = None) -> str:
        """The tier the score engine uses: the bank's override if there is one, otherwise ours."""
        return self.compute(shop_id, policy)["tier"]
