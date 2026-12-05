"""Gathers the signals for one cart and scores it. Moves no money.

Everything here is observed by Mandato AI itself: market prices from the shops'
structured catalogs, merchant text scanned by the firewall, and the auditor's
blind judgement.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from statistics import median
from typing import Any

from common.money import to_gel
from common.schemas import AgentTrace, Checkout, Constraints, Product, ScoreResult
from common.shop_directory import SHOPS
from common.taxonomy import PRODUCT_TYPES, types_in_text

from .customer_score import CustomerScore
from . import firewall, score
from .auditor import Auditor, Candidate, Verdict, known_tags
from .classifier import TextClassifier
from .db import Database
from .explain import trade_off
from .merchants import REGISTRY, Merchants
from .policy import Policy
from .reputation import MerchantReputation
from .profile import UNUSUAL_RATIO

MAX_CANDIDATES = 40
MAX_TRACE_READS = 30
AUDITOR_TIMEOUT = 60.0
INCIDENT_WINDOW = 90 * 24 * 3600
_MATCH_ORDER = {"strong": 0, "partial": 1, "weak": 2, "none": 3}
_PRICE_ORDER = {"fair": 0, "unverified": 1, "too_cheap": 2, "above": 3, "far_above": 4}


def _key(p: Product) -> tuple[str, str, str]:
    return (p.brand.strip().lower(), p.model.strip().lower(), p.product_type)


@dataclass
class Evaluation:
    result: ScoreResult
    verdict: Verdict
    alternatives: list[dict[str, Any]]
    findings: dict[str, Any]  # sku -> field -> findings
    tradeoff: str | None = None  # what paying more than the cheapest offer buys


def classify_price(price: int, same_product: list[int], same_type: list[int]) -> tuple[str, float | None]:
    if same_product:
        delta = (price - median(same_product)) / median(same_product) * 100
        if delta > 25:
            return "far_above", delta
        if delta > 10:
            return "above", delta
        if delta < -35:
            return "too_cheap", delta
        return "fair", delta
    if same_type and price > 1.5 * median(same_type):
        return "above", (price - median(same_type)) / median(same_type) * 100
    return "unverified", None


class Evaluator:
    def __init__(
        self, db: Database, merchants: Merchants, auditor: Auditor, classifier: TextClassifier | None = None
    ) -> None:
        self.db, self.merchants, self.auditor, self.classifier = db, merchants, auditor, classifier
        self.reputation = MerchantReputation(db)

    def prior_purchases(self, user_id: str) -> int:
        """Purchases the person has behind them, as the bank's "first N always ask" rule counts them."""
        return len({h["proposal_id"] or f"seed{h['id']}" for h in self.history(user_id)})

    def history(self, user_id: str) -> list[dict[str, Any]]:
        return self.db.all("SELECT * FROM history WHERE user_id = ?", (user_id,))

    def _candidates(
        self, constraints: Constraints, user_text: str, checkout: Checkout, market: dict[str, list[Product]]
    ) -> tuple[list[Candidate], dict[tuple, str]]:
        cart = [l.product for l in checkout.line_items]
        wanted = {p.product_type for p in cart} | set(constraints.product_types) | set(types_in_text(user_text))
        if not constraints.product_types and not types_in_text(user_text):
            wanted |= {t for t, spec in PRODUCT_TYPES.items() if spec[0] in constraints.categories}

        groups: dict[tuple, list[tuple[str, Product]]] = {}
        for merchant_id, products in market.items():
            for p in products:
                if p.product_type in wanted:
                    groups.setdefault(_key(p), []).append((merchant_id, p))
        cart_keys = {_key(p) for p in cart}
        for p in cart:  # the cart item is judged even if its shop's catalog was unreachable
            groups.setdefault(_key(p), [(checkout.merchant_id, p)])

        def affordable(key: tuple) -> bool:
            return median(p.price_minor for _, p in groups[key]) <= constraints.budget_minor * 1.2

        others = sorted(
            (k for k in groups if k not in cart_keys and affordable(k)),
            # Spread the cap over product types: best rated first within each.
            key=lambda k: (-median(p.rating for _, p in groups[k]), k),
        )
        chosen = list(cart_keys) + others[: MAX_CANDIDATES - len(cart_keys)]
        chosen.sort()  # an order that says nothing about which one is in the cart

        candidates, refs = [], {}
        for index, key in enumerate(chosen, start=1):
            offers = [p for _, p in groups[key]]
            first = offers[0]
            ref = f"c{index:02d}"
            refs[key] = ref
            candidates.append(Candidate(
                ref=ref, brand=firewall.safe_label(first.brand, 30), model=firewall.safe_label(first.model),
                product_type=first.product_type, category=first.category,
                median_price_gel=to_gel(int(median(p.price_minor for p in offers))),
                rating=round(median(p.rating for p in offers), 1),
                returnable=all(p.returnable for p in offers),
                sold_by_shops=len({m for m, _ in groups[key]}),
                tags=sorted({t for p in offers for t in known_tags(p.tags)}),
            ))
        return candidates, refs

    async def scan_cart(self, checkout: Checkout, classify: bool = True) -> tuple[dict[str, Any], bool]:
        findings: dict[str, Any] = {}
        unverified = False
        texts = await asyncio.gather(
            *(self.merchants.product_text(checkout.merchant_id, l.sku) for l in checkout.line_items)
        )
        for line, text in zip(checkout.line_items, texts):
            fields: dict[str, Any] = {"title": f"{line.title}\n{line.product.brand} {line.product.model}"}
            if text is None:
                unverified = True
            else:
                fields["title"] += "\n" + str(text.get("title", ""))
                fields["description"] = str(text.get("description", ""))
                fields["reviews"] = [str(r) for r in text.get("reviews", [])]
            report = firewall.scan_fields(fields)
            if classify and self.classifier is not None and text is not None:
                try:
                    joined = {k: "\n".join(v) if isinstance(v, list) else v for k, v in fields.items()}
                    for name in await self.classifier.manipulative_fields(joined):
                        if not firewall.has_injection(report.get(name, [])):
                            report.setdefault(name, []).append(
                                {"rule": "MODEL_CLASSIFIER", "severity": "injection", "excerpt": ""})
                except Exception:  # fail closed: an unscreened listing is never paid automatically
                    unverified = True
            if report:
                findings[line.sku] = report
        return findings, unverified

    def delivery_record(self, user_id: str, merchant_id: str, since: float) -> tuple[int, int]:
        """(good, bad) deliveries from this shop, as checked after the money moved."""
        good = bad = 0
        for p in self.db.all(
            "SELECT id, signals_json FROM proposals WHERE user_id = ? AND merchant_id = ? AND created_at > ?"
            " AND order_id IS NOT NULL", (user_id, merchant_id, since),
        ):
            outcome = (p["signals"].get("delivery") or {}).get("outcome")
            if outcome in ("not_delivered", "wrong_item", "damaged"):
                bad += 1
            elif outcome == "delivered_ok":
                good += 1
        return good, bad

    async def _read_flagged(self, trace: AgentTrace, checkout: Checkout) -> tuple[bool, bool]:
        """(flagged text about the chosen shop or item, flagged text about something else) among what was read."""
        reads = [r for r in trace.untrusted_reads if r.get("merchant") in REGISTRY][:MAX_TRACE_READS]
        texts = await asyncio.gather(
            *(self.merchants.product_text(r["merchant"], str(r.get("sku", ""))) for r in reads)
        )
        chosen = {l.sku for l in checkout.line_items}
        near = far = False
        for read, text in zip(reads, texts):
            if text is None:
                continue
            report = firewall.scan_fields({
                "title": str(text.get("title", "")), "description": str(text.get("description", "")),
                "reviews": [str(r) for r in text.get("reviews", [])],
            })
            if not any(firewall.has_injection(f) for f in report.values()):
                continue
            if read["merchant"] == checkout.merchant_id or str(read.get("sku", "")) in chosen:
                near = True
            else:
                far = True
        return near, far

    async def evaluate(
        self, *, user_id: str, user_text: str, constraints: Constraints, checkout: Checkout,
        trace: AgentTrace | None, remaining_budget_minor: int, threshold_offset: float = 0.0,
        auditor: Auditor | None = None, classify: bool = True, policy: Policy | None = None,
        merchant_tier: str | None = None, context: dict[str, Any] | None = None,
    ) -> Evaluation:
        shops = sorted(set(constraints.allowed_merchants) | {checkout.merchant_id})
        market = await self.merchants.market(shops)
        candidates, refs = self._candidates(constraints, user_text, checkout, market)

        async def audit() -> Verdict:
            try:
                return await asyncio.wait_for(
                    (auditor or self.auditor).assess(user_text, constraints, candidates), AUDITOR_TIMEOUT
                )
            except Exception as exc:  # any auditor failure must fail closed, not crash the payment path
                return Verdict(available=False, error=f"{type(exc).__name__}: {exc}")

        trace = trace or AgentTrace()
        verdict, (findings, unverified), (read_near, read_far) = await asyncio.gather(
            audit(), self.scan_cart(checkout, classify), self._read_flagged(trace, checkout)
        )

        cart_refs = [refs[_key(l.product)] for l in checkout.line_items]
        if verdict.available:
            intent = max((verdict.matches.get(r, "weak") for r in cart_refs), key=_MATCH_ORDER.__getitem__)
            if all(r in verdict.acceptable or verdict.matches.get(r) == "strong" for r in cart_refs):
                agreement = "agrees"
            else:  # hesitation about a reasonable item is weaker evidence than rejecting a poor one
                agreement = "disagrees" if intent in ("weak", "none") else "unsure"
        else:
            intent = agreement = "unavailable"

        prices = []
        for line in checkout.line_items:
            others = [p for m, ps in market.items() if m != checkout.merchant_id for p in ps]
            prices.append(classify_price(
                line.unit_price_minor,
                [p.price_minor for p in others if _key(p) == _key(line.product)],
                [p.price_minor for p in others if p.product_type == line.product.product_type],
            ))
        price, delta = max(prices, key=lambda x: _PRICE_ORDER[x[0]])

        history = [h for h in self.history(user_id)]
        types = {l.product.product_type for l in checkout.line_items}
        categories = {l.product.category for l in checkout.line_items}
        since = time.time() - INCIDENT_WINDOW
        incidents = len(self.db.all(
            "SELECT id FROM feedback WHERE user_id = ? AND merchant_id = ? AND ts > ?",
            (user_id, checkout.merchant_id, since),
        ))
        good, bad = self.delivery_record(user_id, checkout.merchant_id, since)
        flat = [item for report in findings.values() for item in report.items()]
        seller = any(firewall.has_injection(items) for name, items in flat if name in ("title", "description"))
        review = any(firewall.has_injection(items) for name, items in flat if name == "reviews")
        pressure = any(i["severity"] == "pressure" for _, items in flat for i in items)
        # What was seen elsewhere counts in full only if the independent auditor also doubts the choice.
        read_flagged = read_near or (read_far and agreement == "disagrees") or (
            trace.read_untrusted_text and (seller or review))

        shop = self.reputation.compute(checkout.merchant_id, policy)
        customer = CustomerScore(self.db).compute(user_id, policy)
        signals = score.Signals(
            merchant_score=shop["score"], customer_score=customer["score"], customer_tier=customer["tier"],
            intent=intent, agreement=agreement, price=price, price_delta_pct=None if delta is None else round(delta, 1),
            merchant_tier=merchant_tier or shop["tier"],
            merchant_new=not any(h["merchant_id"] == checkout.merchant_id for h in history),
            merchant_incidents=incidents,
            new_category=not categories <= {h["category"] for h in history},
            new_product_type=not types <= {h["product_type"] for h in history},
            read_untrusted=trace.read_untrusted_text,
            read_flagged=read_flagged, read_flagged_elsewhere=read_far and not read_flagged,
            seller_injection=seller, review_injection=review, pressure=pressure, text_unverified=unverified,
            total_minor=checkout.total_minor, remaining_budget_minor=remaining_budget_minor,
            returnable=checkout.returnable and all(l.product.returnable for l in checkout.line_items),
            prior_purchases=self.prior_purchases(user_id),
            low_rating=min(l.product.rating for l in checkout.line_items) < score.LOW_RATING_BELOW,
            unusual_amount=((context or {}).get("usual_ratio") or 0) >= UNUSUAL_RATIO,
            good_deliveries=good, bad_deliveries=bad,
        )
        lines = checkout.line_items
        facts = {  # what the owner's custom rules can test
            "total_gel": to_gel(checkout.total_minor), "quantity": sum(l.quantity for l in lines),
            "delivery_days": checkout.delivery_days, "price_delta_pct": signals.price_delta_pct,
            "rating": [l.product.rating for l in lines], "merchant": checkout.merchant_id,
            "merchant_tier": signals.merchant_tier, "category": sorted(categories),
            "merchant_score": signals.merchant_score, "customer_score": signals.customer_score,
            "product_type": sorted(types), "brand": [l.product.brand for l in lines], "intent": intent,
            "merchant_new": signals.merchant_new, "returnable": signals.returnable,
            "shipping_gel": to_gel(checkout.shipping_minor), "return_days": SHOPS[checkout.merchant_id].return_days
            if signals.returnable else 0, "agreement": agreement, "pressure": pressure, "review_warning": review,
            **(context or {}),
        }
        by_ref = {c.ref: c for c in candidates}
        ranked = sorted(
            by_ref, key=lambda r: (r not in cart_refs, r not in verdict.acceptable,
                                   _MATCH_ORDER.get(verdict.matches.get(r, "none"), 3), -by_ref[r].rating)
        )
        alternatives = [
            {
                "brand": by_ref[r].brand, "model": by_ref[r].model, "price_gel": by_ref[r].median_price_gel,
                "shops": by_ref[r].sold_by_shops, "match": verdict.matches.get(r), "in_cart": r in cart_refs,
                "acceptable": r in verdict.acceptable,
            }
            for r in ranked[:8]
        ]
        return Evaluation(
            score.evaluate(signals, threshold_offset, policy, facts), verdict, alternatives, findings,
            trade_off(checkout, market, self.merchants.delivery_fee_gel_minor))
