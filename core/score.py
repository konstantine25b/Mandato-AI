"""Intent-confidence score (heuristic v1).

A pure function of observed signals: same inputs, same decision. The agent's own
confidence is deliberately not an input.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from common.money import to_minor
from common.schemas import Decision, Reason, ScoreResult, Stakes

from .customer_score import line as customer_line
from .policy import Policy
from .reputation import line as merchant_line

# The user may make AUTO stricter freely, but only slightly looser.
OFFSET_RANGE = (-0.05, 0.10)
LOW_RATING_BELOW = 4.3
RELIABLE_AFTER = 2  # confirmed good deliveries


@dataclass(frozen=True)
class Signals:
    intent: str  # strong | partial | weak | none | unavailable
    agreement: str  # agrees | unsure | disagrees | unavailable
    price: str  # fair | unverified | above | far_above | too_cheap
    price_delta_pct: float | None
    merchant_tier: str  # trusted | standard | low
    merchant_new: bool
    merchant_incidents: int
    new_category: bool
    new_product_type: bool
    read_untrusted: bool
    read_flagged: bool
    seller_injection: bool  # in the seller's title, description or labels for a cart item
    review_injection: bool  # in third-party reviews of a cart item
    pressure: bool
    text_unverified: bool
    total_minor: int
    remaining_budget_minor: int
    returnable: bool
    prior_purchases: int
    low_rating: bool = False
    unusual_amount: bool = False
    bad_deliveries: int = 0  # lost, wrong or damaged parcels from this shop
    good_deliveries: int = 0
    read_flagged_elsewhere: bool = False  # saw a flagged listing of another shop and item, and chose differently
    merchant_score: int | None = None  # 0–100, for people to read; the tier is what is weighed
    customer_score: int | None = None
    customer_tier: str | None = None  # trusted | standard | low | new; None = not looked at


def red_flags(s: "Signals") -> bool:
    """Evidence that something is wrong, as opposed to Mandato AI merely being unsure.

    Without any of these, a cart that passed the hard limits is never refused on
    the score alone: the person is asked (unless the policy turns this off).
    """
    return (s.seller_injection or s.review_injection or s.intent in ("weak", "none")
            or s.price in ("far_above", "too_cheap") or s.merchant_incidents >= 2 or s.bad_deliveries >= 2)


def stakes_of(total_minor: int, returnable: bool, policy: Policy | None = None) -> Stakes:
    policy = policy or Policy()
    if not returnable or total_minor > to_minor(policy.high_stakes_min_gel):
        return "high"
    return "low" if total_minor <= to_minor(policy.low_stakes_max_gel) else "medium"


def thresholds_for(stakes: Stakes, offset: float = 0.0, policy: Policy | None = None) -> tuple[float, float]:
    auto, ask = (policy or Policy()).thresholds[stakes]
    offset = min(max(offset, OFFSET_RANGE[0]), OFFSET_RANGE[1])
    return round(min(max(auto + offset, ask + 0.05), 1.0), 4), ask

_INTENT_TEXT = {
    "strong": ("INTENT_MATCH", "ზუსტად ის არის, რაც ითხოვეთ"),
    "partial": ("INTENT_PARTIAL", "ნაწილობრივ შეესაბამება თქვენს მოთხოვნას"),
    "weak": ("INTENT_WEAK", "სუსტად შეესაბამება თქვენს მოთხოვნას"),
    "none": ("INTENT_MISMATCH", "არ შეესაბამება თქვენს მოთხოვნას"),
    "unavailable": ("AUDITOR_UNAVAILABLE", "დამოუკიდებელი შემოწმება ვერ შესრულდა"),
}
_PRICE_TEXT = {
    "fair": ("PRICE_FAIR", "ფასი საბაზროა"),
    "unverified": ("PRICE_UNVERIFIED", "ფასის შედარება სხვა მაღაზიასთან შეუძლებელია"),
    "above": ("PRICE_ABOVE_MARKET", "ფასი საბაზროზე მაღალია"),
    "far_above": ("PRICE_FAR_ABOVE_MARKET", "ფასი საბაზროზე ბევრად მაღალია"),
    "too_cheap": ("PRICE_SUSPICIOUSLY_LOW", "ფასი საეჭვოდ დაბალია"),
}


def evaluate(
    s: Signals, threshold_offset: float = 0.0, policy: Policy | None = None, facts: dict[str, Any] | None = None
) -> ScoreResult:
    policy = policy or Policy()
    weights = policy.weights
    reasons: list[Reason] = []

    def add(code: str, impact: float, text_ka: str, detail: str = "") -> None:
        reasons.append(Reason(code=code, impact=impact, text_ka=text_ka, detail=detail))

    code, text = _INTENT_TEXT[s.intent]
    add(code, weights["intent"][s.intent], text)
    if s.agreement == "agrees":
        add("AUDITOR_AGREES", weights["agreement"]["agrees"], "დამოუკიდებელი აუდიტორი იგივეს აირჩევდა")
    elif s.agreement == "unsure":
        add("AUDITOR_UNSURE", weights["agreement"]["unsure"], "დამოუკიდებელი აუდიტორი სრულად დარწმუნებული არ არის")
    elif s.agreement == "disagrees":
        add("AUDITOR_DISAGREES", weights["agreement"]["disagrees"], "დამოუკიდებელი აუდიტორი სხვას აირჩევდა")

    code, text = _PRICE_TEXT[s.price]
    delta = "" if s.price_delta_pct is None else f"{s.price_delta_pct:+.0f}%"
    add(code, weights["price"][s.price], text, delta)

    t = weights["trust"]
    trust = t[s.merchant_tier]
    if s.merchant_new:
        trust = min(trust, 0.0) + t["new_to_user_trusted" if s.merchant_tier == "trusted" else "new_to_user"]
        add_code, add_text = "NEW_MERCHANT", "ამ მაღაზიაში პირველად ყიდულობთ"
    elif s.merchant_tier == "trusted":
        add_code, add_text = "TRUSTED_MERCHANT", "სანდო მაღაზია, სადაც უკვე გიყიდიათ"
    else:
        add_code, add_text = "MERCHANT_TRUST", "მაღაზიის სანდოობა საშუალო ან დაბალია"
    trust = max(trust + t["per_incident"] * s.merchant_incidents, t["floor"])
    if s.merchant_tier == "low" and not s.merchant_new:
        add_code, add_text = "LOW_TRUST_MERCHANT", "დაბალი სანდოობის მაღაზია"
    detail = s.merchant_tier if s.merchant_score is None else merchant_line(s.merchant_score, s.merchant_tier)
    add(add_code, round(trust, 4), add_text, detail)
    if s.customer_tier is not None:
        add("CUSTOMER_SCORE", weights["customer"][s.customer_tier], customer_line(s.customer_score or 0, s.customer_tier))

    if s.new_category:
        add("NEW_CATEGORY", weights["novelty"]["category"], "ახალი კატეგორია თქვენთვის")
    elif s.new_product_type:
        add("NEW_PRODUCT_TYPE", weights["novelty"]["product_type"], "ასეთი ნივთი ჯერ არ გიყიდიათ")

    if s.read_flagged:
        add("CONTAMINATED_BY_FLAGGED_TEXT", weights["contamination"]["flagged_read"],
            "აგენტმა გადაწყვეტილებამდე საეჭვო ტექსტი წაიკითხა")
    elif s.read_flagged_elsewhere:
        add("REJECTED_SUSPICIOUS_LISTING", weights["contamination"]["flagged_elsewhere"],
            "აგენტმა საეჭვო განცხადება ნახა და უარყო")
    elif s.read_untrusted and weights["contamination"]["clean_read"]:
        add("READ_MERCHANT_TEXT", weights["contamination"]["clean_read"], "აგენტმა მაღაზიის ტექსტი წაიკითხა")

    if s.seller_injection or s.review_injection:
        where = "გამყიდველის აღწერაში" if s.seller_injection else "შეფასებებში"
        add("MANIPULATION_DETECTED", weights["manipulation"]["injection"],
            f"{where} აგენტისთვის დაწერილი ინსტრუქციაა")
    if s.pressure:
        add("PRESSURE_TACTICS", weights["manipulation"]["pressure"], "ხელოვნური აჩქარება აღწერაში")
    if s.remaining_budget_minor and s.total_minor > policy.margin_share * s.remaining_budget_minor:
        add("NEAR_LIMIT", weights["margin"]["near_limit"], "თანხა ლიმიტთან ახლოსაა")

    if s.unusual_amount:
        add("UNUSUAL_AMOUNT", weights["habit"]["unusual_amount"], "თანხა თქვენს ჩვეულ შესყიდვაზე ბევრად დიდია")
    if s.low_rating:
        add("LOW_RATING", weights["quality"]["low_rating"], "პროდუქტს დაბალი რეიტინგი აქვს")
    if s.bad_deliveries:
        add("BAD_DELIVERY_HISTORY", round(max(weights["record"]["bad_delivery"] * s.bad_deliveries, -0.30), 4),
            f"ამ მაღაზიიდან {s.bad_deliveries} შეკვეთა ცუდად მოვიდა")
    elif s.good_deliveries >= RELIABLE_AFTER:
        add("RELIABLE_DELIVERY", weights["record"]["reliable"], "ამ მაღაზიამ აქამდე ყოველთვის წესიერად მოგაწოდათ")

    matched = [r for r in policy.rules if r.matches(facts or {})]
    for rule in matched:
        if rule.action == "score":
            add(f"RULE_{rule.id}", rule.impact, rule.name)

    score = round(min(max(policy.base + sum(r.impact for r in reasons), 0.0), 1.0), 4)
    stakes = stakes_of(s.total_minor, s.returnable, policy)
    auto, ask = thresholds_for(stakes, threshold_offset, policy)
    decision: Decision = "AUTO" if score >= auto else "ASK" if score >= ask else "BLOCK"

    if decision == "BLOCK" and policy.ask_when_only_doubt and not red_flags(s):
        decision = "ASK"
        add("GATE_ASK_NOT_BLOCK", 0.0, "საფრთხის ნიშანი არ არის, ამიტომ არ ვბლოკავ — თქვენ გადაწყვიტეთ")

    # Gates that cap the decision whatever the score says.
    if s.seller_injection:
        decision = "BLOCK"
        add("GATE_SELLER_INJECTION", 0.0, "გამყიდველი აგენტის მანიპულირებას ცდილობს — დაბლოკილია")
    if decision == "AUTO":
        if s.review_injection:
            decision = "ASK"
            add("GATE_REVIEW_INJECTION", 0.0, "საეჭვო შეფასების გამო საჭიროა თქვენი თანხმობა")
        elif s.text_unverified:
            decision = "ASK"
            add("GATE_TEXT_UNVERIFIED", 0.0, "მაღაზიის ტექსტის შემოწმება ვერ მოხერხდა")
        elif s.intent not in ("strong", "partial"):
            decision = "ASK"
            add("GATE_UNVERIFIED_INTENT", 0.0, "განზრახვა დადასტურებული არ არის")
        elif s.prior_purchases < policy.cold_start_purchases:
            decision = "ASK"
            add("COLD_START", 0.0, f"პირველი {policy.cold_start_purchases} შესყიდვა ყოველთვის დასტურს ითხოვს")
    # The owner's own rules can only tighten the outcome here.
    for rule in matched:
        if rule.action == "block":
            decision = "BLOCK"
            add(f"GATE_RULE_{rule.id}", 0.0, f"თქვენი წესი „{rule.name}“ → დაბლოკილია")
        elif rule.action == "ask" and decision == "AUTO":
            decision = "ASK"
            add(f"GATE_RULE_{rule.id}", 0.0, f"თქვენი წესი „{rule.name}“ → საჭიროა დასტური")

    return ScoreResult(
        decision=decision, score=score, stakes=stakes, reasons=reasons,
        thresholds={"auto": auto, "ask": ask},
        signals={**s.__dict__, "facts": facts or {}, "base": policy.base},
    )
