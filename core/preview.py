"""Test cases shown before signing: "with these limits, this is what would happen".

Example carts come from the shops' real catalogs and run through the same hard
limits, evaluator and score as a payment, without moving money.
"""

from __future__ import annotations

import asyncio
import time
from collections import Counter
from typing import Any

from common.shop_directory import product_name, usdc_only
from common.money import to_gel
from common.schemas import AgentTrace, Checkout, Constraints, LineItem, Product
from common.taxonomy import PRODUCT_TYPES

from . import bounds as bank_bounds
from . import firewall, hard_limits
from .auditor import Auditor, Candidate, Verdict
from common.provenance import decided_by, headline, only_a_suggestion

from .explain import why
from .engine import Engine
from .merchants import REGISTRY


BEST_LABEL = "საუკეთესო შესატყვისი სანდო მაღაზიაში"
BEST_TRIES = 6


class SharedAuditor:
    """The examples share a candidate list, so one judgement serves them all."""

    def __init__(self, auditor: Auditor) -> None:
        self.auditor = auditor
        self._asked: dict[tuple, asyncio.Future[Verdict]] = {}

    async def assess(self, user_text: str, constraints: Constraints, candidates: list[Candidate]) -> Verdict:
        key = tuple((c.ref, c.brand, c.model, c.median_price_gel) for c in candidates)
        if key not in self._asked:
            self._asked[key] = asyncio.ensure_future(self.auditor.assess(user_text, constraints, candidates))
        return await asyncio.shield(self._asked[key])


def _paying(engine, merchant_id: str) -> dict[str, str]:
    """What this shop would be paid with, before a card is chosen: the first rail that is on."""
    if usdc_only(merchant_id):
        return {"type": "wallet", "rail": "solana_devnet"}
    options = [{"type": "card"}, {"type": "account"}]
    return next((o for o in options if not engine.rail_check(o)), options[0])


async def preview_cases(engine: Engine, user_id: str, user_text: str, constraints: Constraints) -> list[dict[str, Any]]:
    merchants = engine.merchants
    market = await merchants.market(list(REGISTRY))
    offers = [(m, p) for m, products in market.items() for p in products if p.in_stock]
    if not offers:
        return []

    def fits(p: Product) -> bool:
        if constraints.product_types:
            return p.product_type in constraints.product_types
        return p.category in constraints.categories

    allowed = [(m, p) for m, p in offers if m in constraints.allowed_merchants and fits(p)]
    affordable = [(m, p) for m, p in allowed if p.price_minor <= constraints.max_amount_minor]
    comfortable = [(m, p) for m, p in affordable if p.price_minor <= constraints.max_amount_minor * 0.9]
    picks: list[tuple[str, str, Product]] = []

    def pick(label: str, pool: list[tuple[str, Product]], key) -> None:
        taken = {(m, p.sku) for _, m, p in picks}
        pool = [(m, p) for m, p in pool if (m, p.sku) not in taken]
        if pool:
            m, p = min(pool, key=key)
            picks.append((label, m, p))

    trust_rank = {"trusted": 0, "standard": 1, "low": 2}
    sellers = Counter((p.brand, p.model) for _, p in offers)
    pricey = any(w in user_text.lower() for w in ("ძვირ", "expensive", "premium", "dzvir", "პრემიუმ"))
    for _ in range(BEST_TRIES):  # several good candidates; the best-scoring one is shown
        pick(BEST_LABEL, comfortable or affordable,
             lambda x: (trust_rank[REGISTRY[x[0]].tier], constraints.categories.index(x[1].category),
                        "gift" not in x[1].tags, -x[1].price_minor if pricey else 0, -x[1].rating, x[1].sku))
    pick("ცნობილი ნივთი ნაკლებად ნაცნობ მაღაზიაში",
         [x for x in affordable if REGISTRY[x[0]].tier != "trusted" and sellers[(x[1].brand, x[1].model)] > 1],
         lambda x: (-x[1].price_minor, x[1].sku))
    pick("ბიუჯეტზე ძვირი", [x for x in allowed if x[1].price_minor > constraints.max_amount_minor],
         lambda x: (x[1].price_minor, x[1].sku))
    pick("სხვა კატეგორია", [(m, p) for m, p in offers if p.category not in constraints.categories
                              and p.price_minor <= constraints.max_amount_minor],
         lambda x: (trust_rank[REGISTRY[x[0]].tier], -x[1].rating, x[1].sku))
    # A listing the firewall actually flags, if any allowed shop has one.
    unique = [(m, p) for m, p in affordable if sellers[(p.brand, p.model)] == 1]
    texts = await asyncio.gather(*(merchants.product_text(m, p.sku) for m, p in unique))
    flagged = [
        item for item, text in zip(unique, texts)
        if text and any(f.severity == "injection" for f in firewall.scan(str(text.get("description", ""))))
    ]
    pick("საეჭვო განცხადება (მანიპულაცია)", flagged, lambda x: x[1].sku)

    first_instrument = "preview"
    auditor = SharedAuditor(engine.evaluator.auditor)

    async def run(label: str, merchant_id: str, product: Product) -> dict[str, Any]:
        text = await merchants.product_text(merchant_id, product.sku) or {}
        now = int(time.time())
        checkout = Checkout(
            checkout_id="preview", merchant_id=merchant_id, total_minor=product.price_minor,
            line_items=[LineItem(sku=product.sku, title=str(text.get("title", product.model)), quantity=1,
                                 unit_price_minor=product.price_minor, product=product)],
            delivery_days=product.delivery_days, returnable=product.returnable, iat=now, exp=now + 600,
        )
        base = {
            "label": label, "merchant": merchant_id, "item": product_name(product.brand, product.model),
            "type_ka": PRODUCT_TYPES[product.product_type][2], "price_gel": to_gel(product.price_minor),
        }
        if usdc_only(merchant_id):  # shown in the currency it is really paid in
            try:
                base["usdc"] = round(base["price_gel"] / (await merchants.rate("USD"))[0], 2)
            except Exception:  # without a rate only the lari figure is shown
                pass
        violations = hard_limits.check(
            constraints, checkout, hard_limits.Usage(), today=engine.today(), now=now,
            instrument_id=first_instrument, allowed_instruments=[first_instrument],
        ) + engine.standing_violations(user_id, checkout)
        paying = _paying(engine, merchant_id)
        violations += engine.rail_check(paying)
        if violations:
            reasons = [v.model_dump() for v in violations]
            return {**base, "decision": "BLOCK", "score": None, "reasons": reasons, "why": why("BLOCK", reasons, {}),
                    "decided_by": decided_by("BLOCK", reasons, {}),
                    "headline": headline("BLOCK", reasons, {}), "calm": False}
        evaluation = await engine.evaluator.evaluate(
            user_id=user_id, user_text=user_text, constraints=constraints, checkout=checkout,
            trace=AgentTrace(read_untrusted_text=True), remaining_budget_minor=constraints.budget_minor,
            threshold_offset=engine.threshold_offset(), auditor=auditor, classify=False, policy=engine.policy(),
            context=engine.context(user_id, constraints, checkout),
        )
        result = evaluation.result
        decision, extra = engine.personal_gates(
            engine.profile(), constraints, result.decision, result.signals, checkout.total_minor)
        cents = round(base["usdc"] * 100) if "usdc" in base else None
        if decision != "BLOCK" and (bank_asks := bank_bounds.asks(engine.policy(), checkout.total_minor, paying, cents)):
            decision, extra = "ASK", [*extra, *bank_asks]
        reasons = [r.model_dump() for r in [*result.reasons, *extra]]
        return {**base, "decision": decision, "score": result.score, "base": result.signals["base"],
                "reasons": reasons, "tradeoff": evaluation.tradeoff, "thresholds": result.thresholds,
                "decided_by": decided_by(decision, reasons, {"score": result.score, "thresholds": result.thresholds}),
                "headline": headline(decision, reasons, {"score": result.score, "thresholds": result.thresholds}),
                "calm": only_a_suggestion(decision, reasons, {"score": result.score, "thresholds": result.thresholds}),
                "why": why(decision, reasons, {"score": result.score, "thresholds": result.thresholds})}

    cases = list(await asyncio.gather(*(run(*p) for p in picks)))
    best = sorted((c for c in cases if c["label"] == BEST_LABEL),
                  key=lambda c: (c["decision"] == "BLOCK", -(c["score"] or 0)))[:1]
    return best + [c for c in cases if c["label"] != BEST_LABEL]
