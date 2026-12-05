"""Which layer of the system produced a reason, and which one decided a payment."""

from __future__ import annotations

from typing import Any, Literal

Layer = Literal["bank_policy", "user_limit", "merchant_reputation", "firewall", "intent"]
LAYERS = ("bank_policy", "user_limit", "merchant_reputation", "firewall", "intent")
LAYER_KA = {"bank_policy": "ბანკის წესი", "user_limit": "თქვენი ლიმიტი", "merchant_reputation": "Merchant score",
            "firewall": "Firewall", "intent": "განზრახვა"}
APPROVED_BY_PERSON = "user_approval"  # not a layer of reasons: the person said yes to a question
DECIDERS = (*LAYERS, APPROVED_BY_PERSON)

_BY_CODE: dict[str, Layer] = {
    # what the listing text or the cart itself tried to do
    **dict.fromkeys((
        "MANIPULATION_DETECTED", "PRESSURE_TACTICS", "CONTAMINATED_BY_FLAGGED_TEXT", "REJECTED_SUSPICIOUS_LISTING",
        "READ_MERCHANT_TEXT", "GATE_SELLER_INJECTION", "GATE_REVIEW_INJECTION", "GATE_TEXT_UNVERIFIED",
        # a cart that is not what the merchant signed, or cannot be verified
        "BAD_CHECKOUT_SIGNATURE", "BAD_CHECKOUT_ID", "CART_CHANGED", "CART_UNVERIFIABLE", "CHECKOUT_EXPIRED",
        "CHECKOUT_ALREADY_USED", "TOTAL_MISMATCH", "LINE_MISMATCH", "CATEGORY_FORGED", "CURRENCY_MISMATCH",
        "MERCHANT_MISMATCH", "MERCHANT_BAD_RESPONSE", "MERCHANT_ERROR", "MERCHANT_UNREACHABLE", "UNKNOWN_MERCHANT",
    ), "firewall"),
    **dict.fromkeys((
        "TRUSTED_MERCHANT", "NEW_MERCHANT", "MERCHANT_TRUST", "LOW_TRUST_MERCHANT", "BAD_DELIVERY_HISTORY",
        "RELIABLE_DELIVERY", "LOW_RATING",
    ), "merchant_reputation"),
    **dict.fromkeys((
        "NEW_CATEGORY", "NEW_PRODUCT_TYPE", "UNUSUAL_AMOUNT", "GATE_UNVERIFIED_INTENT",
    ), "intent"),
    # the bank's own configuration and system protections
    **dict.fromkeys((
        "COLD_START", "GATE_ASK_NOT_BLOCK", "RATE_LIMITED", "REPEATED_BLOCKED_CART", "FX_UNAVAILABLE",
        "MERCHANT_BLOCKED_BY_BANK", "BANK_PER_PURCHASE", "BANK_MONTHLY", "BANK_AUTO_LIMIT", "BANK_RAIL_OFF",
        "BANK_RAIL_LIMIT", "CUSTOMER_SCORE", "MICRO_PAYMENT",
        "GATE_MICRO_CAP",
    ), "bank_policy"),
}


def layer_of(code: str) -> Layer:
    if code in _BY_CODE:
        return _BY_CODE[code]
    if code.startswith(("RULE_", "GATE_RULE_", "BANK_")):
        return "bank_policy"
    if code.startswith(("INTENT_", "AUDITOR_", "PRICE_")):
        return "intent"
    return "user_limit"  # hard limits of the mandate and the person's own settings


# What can force a question, strongest first: the person's own gates, the bank's hard bounds, the
# filter. "Show me first" is deliberately last: it is the reason only when nothing is doubtful.
_FORCING = (
    "GATE_NEEDS_SOLANA", "GATE_MICRO_CAP", "GATE_INSTALLMENT", "GATE_NEEDS_ADDRESS", "GATE_ASK_", "ATTENTION_BUDGET_EXHAUSTED",
    "BANK_AUTO_LIMIT", "BANK_RAIL_LIMIT", "GATE_RULE_", "COLD_START",
    "GATE_REVIEW_INJECTION", "GATE_TEXT_UNVERIFIED", "GATE_UNVERIFIED_INTENT",
)
_BLOCKING = ("GATE_SELLER_INJECTION", "GATE_RULE_", "ATTENTION_BUDGET_EXHAUSTED")
SUGGESTION = "GATE_SUGGEST_FIRST"


def decisive(decision: str | None, reasons: list[dict[str, Any]], signals: dict[str, Any]) -> dict[str, Any] | None:
    """The one reason behind a question or a refusal. The headline and the "who decided" label both
    come from it, so they can never contradict each other. None for automatic payments."""
    if decision not in ("ASK", "BLOCK"):
        return None

    def first(*prefixes: str) -> dict[str, Any] | None:
        for prefix in prefixes:
            for r in reasons:
                if r["code"].startswith(prefix) and r["code"] != "GATE_ASK_NOT_BLOCK":
                    return r
        return None

    if chosen := first("USER_REQUEST"):
        return chosen
    if hard := next((r for r in reasons if r["impact"] <= -1), None):
        return hard
    if forced := first(*(_BLOCKING if decision == "BLOCK" else _FORCING)):
        return forced
    score, auto = signals.get("score"), (signals.get("thresholds") or {}).get("auto")
    suggestion = first(SUGGESTION)
    if suggestion and (score is None or auto is None or score >= auto):
        return suggestion
    # the score fell short: name what pulled it down, the filter and the shop before the rest
    doubts = sorted((r for r in reasons if -1 < r["impact"] < 0), key=lambda r: r["impact"])
    for layer in ("firewall", "merchant_reputation"):
        if found := next((r for r in doubts if _layer(r) == layer), None):
            return found
    return doubts[0] if doubts else suggestion


def _layer(reason: dict[str, Any]) -> Layer:
    return reason.get("layer") or layer_of(reason["code"])


def headline(decision: str | None, reasons: list[dict[str, Any]], signals: dict[str, Any]) -> str:
    """The decisive reason in plain words, without scores."""
    found = decisive(decision, reasons, signals)
    if found is None:
        return ""
    if found["code"] == "USER_REQUEST":
        return "ეს ნივთი თქვენ აირჩიეთ"
    return found["text_ka"].removesuffix(" — დაბლოკილია")


def only_a_suggestion(decision: str | None, reasons: list[dict[str, Any]], signals: dict[str, Any]) -> bool:
    """Nothing is doubtful: the person simply asked to be shown first."""
    found = decisive(decision, reasons, signals)
    return decision == "ASK" and found is not None and found["code"] == SUGGESTION


def decided_by(decision: str | None, reasons: list[dict[str, Any]], signals: dict[str, Any]) -> Layer:
    """The layer of the decisive reason; an automatic payment was allowed by the bank's policy."""
    found = decisive(decision, reasons, signals)
    return "bank_policy" if found is None else _layer(found)
