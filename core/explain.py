"""Plain-language answers to "why?", built from recorded facts rather than written by a model."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from common.money import fmt
from common.provenance import decisive
from common.schemas import Checkout, Product
from common.shop_directory import delivery_fee_minor

from .merchants import REGISTRY

_TIER_RANK = {"low": 0, "standard": 1, "trusted": 2}
_PHRASES = {
    "USER_REQUEST": "რადგან ეს ნივთი თქვენ აირჩიეთ",
    "GATE_SELLER_INJECTION": "რადგან გამყიდველი აგენტის მოტყუებას ცდილობს",
    "GATE_INSTALLMENT": "რადგან განვადება კრედიტია და ყოველთვის თქვენს დასტურს ითხოვს",
    "GATE_SUGGEST_FIRST": "რადგან აირჩიეთ „ჯერ შემომთავაზე“",
    "COLD_START": "რადგან პირველი შესყიდვები ყოველთვის დასტურს ითხოვს",
    "ATTENTION_BUDGET_EXHAUSTED": "რადგან ამ კვირის კითხვების ლიმიტი ამოიწურა",
    "GATE_NEEDS_ADDRESS": "რადგან მიწოდების მისამართი ჯერ არ გაქვთ",
    "GATE_ASK_NEW_SHOP": "რადგან ახალ მაღაზიაში ყოველთვის გეკითხებით (თქვენი არჩევანი)",
    "GATE_ASK_FINAL": "რადგან დაუბრუნებელ ნივთზე ყოველთვის გეკითხებით (თქვენი არჩევანი)",
    "GATE_REVIEW_INJECTION": "რადგან შეფასებებში საეჭვო ტექსტია",
    "GATE_TEXT_UNVERIFIED": "რადგან მაღაზიის ტექსტი ვერ შემოწმდა",
    "GATE_UNVERIFIED_INTENT": "რადგან ვერ დადასტურდა, რომ სწორედ ეს გინდოდათ",
}


def why(decision: str | None, reasons: list[dict[str, Any]], signals: dict[str, Any]) -> str | None:
    """The one thing that made this a question or a refusal. None for automatic payments."""
    if decision not in ("ASK", "BLOCK"):
        return None
    found = decisive(decision, reasons, signals)
    if found is None:
        return "რადგან ქულა დაბალია"
    return _PHRASES.get(found["code"], f"რადგან: {found['text_ka']}")


def trade_off(
    checkout: Checkout, market: dict[str, list[Product]], fee: Callable[[str, int], int] = delivery_fee_minor
) -> str | None:
    """If the same product can be had for less, say what the extra money buys, or admit it buys nothing."""
    if len(checkout.line_items) != 1:
        return None
    line = checkout.line_items[0]
    chosen, mine = line.product, checkout.merchant_id
    same = (chosen.brand.lower(), chosen.model.lower(), chosen.product_type)
    offers = []
    for shop, products in market.items():
        for p in products:
            if shop != mine and p.in_stock and (p.brand.lower(), p.model.lower(), p.product_type) == same:
                subtotal = p.price_minor * line.quantity
                offers.append((subtotal + fee(shop, subtotal), shop, p))
    cheaper = min(offers, key=lambda o: o[0], default=None)
    if cheaper is None or cheaper[0] >= checkout.total_minor:
        return None
    total, shop, other = cheaper
    gains = []
    if (days := other.delivery_days - chosen.delivery_days) > 0:
        gains.append(f"მიწოდება {days} დღით სწრაფია")
    if _TIER_RANK[REGISTRY[mine].tier] > _TIER_RANK[REGISTRY[shop].tier]:
        gains.append("მაღაზია უფრო სანდოა")
    if chosen.returnable and not other.returnable:
        gains.append("ნივთი ბრუნდება")
    if chosen.rating - other.rating >= 0.2:
        gains.append(f"რეიტინგი უკეთესია ({chosen.rating:g} / {other.rating:g})")
    start = f"{fmt(checkout.total_minor - total)}-ით ძვირია, ვიდრე „{REGISTRY[shop].name}“-ში (მიწოდებით {fmt(total)})"
    if not gains:
        return f"{start}, და ფასის გარდა უპირატესობა ვერ ვიპოვე."
    return f"{start}, მაგრამ {' და '.join(gains)}."
