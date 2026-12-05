"""The bank's bounds and merchant overrides, applied on top of everything the customer chose."""

from __future__ import annotations

from common.money import fmt, to_minor
from common.schemas import Checkout, Reason

from .policy import RAIL_LABELS, Policy
from .profile import Profile

BANK_BLOCKS = ("BANK_PER_PURCHASE", "BANK_MONTHLY", "MERCHANT_BLOCKED_BY_BANK", "BANK_RAIL_OFF")  # nobody can lift these


def rails_of(instrument: dict) -> tuple[str, ...]:
    """The payment rails an instrument goes over. A card needs the card itself and the tpay gateway under it."""
    if instrument.get("type") == "installment" or instrument.get("rail") == "installment":
        return ("installments",)
    if instrument.get("rail") == "solana_devnet":
        return ("solana_usdc",)
    kind = instrument.get("type") or instrument.get("kind")
    return {"card": ("tbc_card", "tpay"), "account": ("bank_account",), "wallet": ("solana_usdc",)}.get(kind, ())


def rail_off(instrument: dict, policy: Policy, profile: Profile) -> tuple[str, str] | None:
    """("bank" | "you", rail id) if this instrument cannot be used at all; None if it can."""
    rails = rails_of(instrument)
    if found := next((r for r in rails if not getattr(policy.rails, r).enabled), None):
        return "bank", found
    if found := next((r for r in rails if r in profile.rails_off), None):
        return "you", found
    return None


def rail_violations(instrument: dict, policy: Policy, profile: Profile) -> list[Reason]:
    found = rail_off(instrument, policy, profile)
    if found is None:
        return []
    who, rail = found
    if who == "bank":
        return [Reason(code="BANK_RAIL_OFF", impact=-1.0, layer="bank_policy",
                       text_ka=f"ბანკის წესი: გადახდის რელსი „{RAIL_LABELS[rail]}“ გამორთულია")]
    return [Reason(code="RAIL_OFF_BY_YOU", impact=-1.0, text_ka=f"გადახდის რელსი „{RAIL_LABELS[rail]}“ თქვენ გამორთული გაქვთ")]


def refusal(maximum: float) -> str:
    return f"ბანკის ზღვარი: მაქსიმუმ {maximum:g} ₾"


def profile_errors(profile: Profile, policy: Policy, saved: Profile) -> list[str]:
    """Why this change would exceed the bank's frame. Nothing is silently clamped.

    A value saved before the bank lowered its bound may stay: the bound is enforced on every
    payment anyway, and refusing it would stop the person from changing anything else.
    """
    b = policy.bounds
    found = []
    for field, maximum in (
        ("per_purchase_limit_gel", b.max_per_purchase), ("monthly_limit_gel", b.max_monthly),
        ("daily_limit_gel", b.max_monthly), ("no_pin_limit_gel", b.max_auto_amount),
        ("installment_max_gel", b.max_per_purchase),
    ):
        if field == "installment_max_gel" and not profile.installments_allowed:
            continue
        value = getattr(profile, field)
        newly = value != getattr(saved, field) or (field == "installment_max_gel" and not saved.installments_allowed)
        if value > maximum and newly:
            found.append(refusal(maximum))
    if profile.installments_allowed and not saved.installments_allowed and not policy.rails.installments.enabled:
        found.append("ბანკის ზღვარი: განვადება გამორთულია")
    return list(dict.fromkeys(found))


def violations(checkout: Checkout, policy: Policy, spent_this_month_minor: int) -> list[Reason]:
    b, total = policy.bounds, checkout.total_minor
    found = []

    def hit(code: str, text_ka: str) -> None:
        found.append(Reason(code=code, impact=-1.0, text_ka=text_ka, layer="bank_policy"))

    if policy.merchant_overrides.get(checkout.merchant_id) == "block":
        hit("MERCHANT_BLOCKED_BY_BANK", "ეს მაღაზია ბანკმა დაბლოკა")
    if total > to_minor(b.max_per_purchase):
        hit("BANK_PER_PURCHASE", f"{refusal(b.max_per_purchase)} ერთ შესყიდვაზე, საჭიროა {fmt(total)}")
    if spent_this_month_minor + total > to_minor(b.max_monthly):
        hit("BANK_MONTHLY", f"{refusal(b.max_monthly)} თვეში")
    return found


def asks(policy: Policy, total_minor: int, instrument: dict | None = None, usd_cents: int | None = None) -> list[Reason]:
    """What the bank wants asked about: its general ceiling, and the ceiling of the rail being used."""
    found = []
    if total_minor > to_minor(policy.bounds.max_auto_amount):
        found.append(Reason(code="BANK_AUTO_LIMIT", layer="bank_policy",
                            text_ka=f"ბანკის წესი: {policy.bounds.max_auto_amount:g} ₾-ზე ზემოთ ავტომატურად არ იხდის"))
    for rail in rails_of(instrument or {}):
        ceiling = getattr(policy.rails, rail).max_auto
        if ceiling is None:
            continue
        dollars = rail == "solana_usdc"  # that rail's ceiling is in dollars
        if dollars and usd_cents is None:
            continue
        if (usd_cents > round(ceiling * 100)) if dollars else (total_minor > to_minor(ceiling)):
            found.append(Reason(code="BANK_RAIL_LIMIT", layer="bank_policy",
                                text_ka=f"ბანკის წესი: „{RAIL_LABELS[rail]}“ {'$' if dollars else ''}{ceiling:g}{'' if dollars else ' ₾'}-ზე ზემოთ ავტომატურად არ იხდის"))
    return found
