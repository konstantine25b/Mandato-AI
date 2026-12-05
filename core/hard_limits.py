"""Deterministic gates. Any violation blocks; no score or model can override them."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from common.money import fmt
from common.schemas import Checkout, Constraints, Reason
from common.taxonomy import PRODUCT_TYPES, category_of


@dataclass(frozen=True)
class Usage:
    """What this mandate has already spent or reserved."""

    reserved_minor: int = 0
    purchases: int = 0


def _hit(code: str, detail: str, text_ka: str) -> Reason:
    return Reason(code=code, detail=detail, text_ka=text_ka, impact=-1.0)


def check(
    constraints: Constraints, checkout: Checkout, usage: Usage, *, today: date, now: float,
    instrument_id: str, allowed_instruments: list[str],
) -> list[Reason]:
    violations: list[Reason] = []
    total = checkout.total_minor

    computed = sum(l.unit_price_minor * l.quantity for l in checkout.line_items) + checkout.shipping_minor
    if computed != total:
        violations.append(_hit("TOTAL_MISMATCH", f"{computed} != {total}", "კალათის ჯამი არასწორია"))
    for line in checkout.line_items:
        product = line.product
        if product.sku != line.sku or product.price_minor != line.unit_price_minor:
            violations.append(_hit("LINE_MISMATCH", line.sku, "პროდუქტის მონაცემები არ ემთხვევა კალათას"))
        if product.product_type not in PRODUCT_TYPES or category_of(product.product_type) != product.category:
            violations.append(_hit("CATEGORY_FORGED", product.product_type, "მაღაზიამ პროდუქტის კატეგორია არასწორად მიუთითა"))
        elif product.category not in constraints.categories:
            violations.append(_hit("CATEGORY_NOT_ALLOWED", product.category, "ეს კატეგორია მანდატით ნებადართული არ არის"))
        elif constraints.product_types and product.product_type not in constraints.product_types:
            violations.append(_hit("PRODUCT_TYPE_NOT_ALLOWED", product.product_type, "ამ ტიპის პროდუქტი არ მოგითხოვიათ"))

    quantity = sum(l.quantity for l in checkout.line_items)
    if quantity > constraints.max_items:
        violations.append(_hit("QUANTITY_EXCEEDED", f"{quantity} > {constraints.max_items}", "რაოდენობა ლიმიტზე მეტია"))
    if checkout.merchant_id not in constraints.allowed_merchants:
        violations.append(_hit("MERCHANT_NOT_ALLOWED", checkout.merchant_id, "მაღაზია ნებადართული არ არის"))
    if total > constraints.max_amount_minor:
        violations.append(_hit("AMOUNT_ABOVE_MAX", fmt(total),
                               f"ღირს {fmt(total)}, ერთი გადახდის ლიმიტი კი {fmt(constraints.max_amount_minor)}-ია"))
    if total < constraints.min_amount_minor:
        violations.append(_hit("AMOUNT_BELOW_MIN", fmt(total), "თანხა მინიმუმზე ნაკლებია"))
    if usage.reserved_minor + total > constraints.budget_minor:
        left = max(constraints.budget_minor - usage.reserved_minor, 0)
        violations.append(_hit("BUDGET_EXCEEDED", f"{fmt(total)} > {fmt(left)}",
                               f"ბიუჯეტი არ ჰყოფნის: დარჩენილია {fmt(left)}, საჭიროა {fmt(total)}"))
    if usage.purchases >= constraints.max_purchases:
        violations.append(_hit("PURCHASE_LIMIT_REACHED", str(constraints.max_purchases), "შესყიდვების ლიმიტი ამოწურულია"))

    deadline = date.fromisoformat(constraints.deadline)
    if today > deadline:
        violations.append(_hit("DEADLINE_PASSED", constraints.deadline, "მანდატის ვადა გასულია"))
    elif today + timedelta(days=checkout.delivery_days) > deadline:
        violations.append(_hit("DELIVERY_AFTER_DEADLINE", f"{checkout.delivery_days}d", "ნივთი ვადაში ვერ ჩამოვა"))
    if checkout.exp <= now:
        violations.append(_hit("CHECKOUT_EXPIRED", "", "კალათას ვადა გაუვიდა"))
    if instrument_id not in allowed_instruments:
        violations.append(_hit("INSTRUMENT_NOT_ALLOWED", instrument_id, "გადახდის საშუალება ნებადართული არ არის"))
    return violations
