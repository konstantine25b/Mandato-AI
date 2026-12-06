"""The configurable part of the decision: weights, thresholds and custom rules.

What cannot be configured stays in code: the mandate's hard limits, signature and
cart checks, and the safety gates in ``score.py``. A policy change needs the bank
PIN and is written to the receipt chain.
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from common.shop_directory import SHOPS
from common.taxonomy import CATEGORIES, PRODUCT_TYPES

DEFAULT_WEIGHTS: dict[str, dict[str, float]] = {
    "intent": {"strong": 0.25, "partial": 0.05, "weak": -0.15, "none": -0.30,
               "unavailable": 0.0},  # an outage is not evidence against the cart; a gate forces ASK
    "agreement": {"agrees": 0.10, "unsure": -0.05, "disagrees": -0.20, "unavailable": 0.0},
    "price": {"fair": 0.05, "unverified": -0.05, "above": -0.12, "far_above": -0.25, "too_cheap": -0.10},
    "trust": {"trusted": 0.05, "standard": 0.0, "low": -0.10, "new_to_user_trusted": -0.05, "new_to_user": -0.15,
              "per_incident": -0.05, "floor": -0.20},
    "novelty": {"category": -0.10, "product_type": -0.05},
    # reading a normal listing is the agent's job; seeing a bad one elsewhere and rejecting it is barely a risk
    "contamination": {"clean_read": 0.0, "flagged_elsewhere": -0.02, "flagged_read": -0.20},
    "manipulation": {"injection": -0.35, "pressure": -0.10},
    "margin": {"near_limit": -0.05},
    "habit": {"unusual_amount": -0.10},
    "quality": {"low_rating": -0.05},  # shops report ratings themselves, so a high one earns nothing
    "record": {"bad_delivery": -0.10, "reliable": 0.05},  # learned from what actually arrived
    # a new customer is not penalised here: the "first purchases always ask" rule already covers them
    "customer": {"trusted": 0.05, "standard": 0.0, "new": 0.0, "low": -0.10},
}
# Within a list, a better observation can never count for less than a worse one.
ORDERED = (
    ("intent", ("strong", "partial", "weak", "none")), ("agreement", ("agrees", "unsure", "disagrees")),
    ("price", ("fair", "unverified", "above", "far_above")), ("trust", ("trusted", "standard", "low")),
    ("trust", ("new_to_user_trusted", "new_to_user")),
    ("contamination", ("clean_read", "flagged_read")), ("contamination", ("flagged_elsewhere", "flagged_read")),
    ("customer", ("trusted", "standard", "low")), ("customer", ("trusted", "new", "low")),
)
# Signs of trouble can never raise the score; good signs can never lower it.
PENALTIES = ("intent.weak", "intent.none", "agreement.unsure", "agreement.disagrees", "price.unverified",
             "price.above", "price.far_above", "price.too_cheap", "trust.low", "trust.new_to_user", "trust.new_to_user_trusted",
             "trust.per_incident", "trust.floor", "novelty.category", "novelty.product_type",
             "contamination.clean_read", "contamination.flagged_elsewhere", "contamination.flagged_read", "manipulation.injection",
             "manipulation.pressure", "margin.near_limit", "habit.unusual_amount", "quality.low_rating",
             "record.bad_delivery", "customer.new", "customer.low")
BONUSES = ("intent.strong", "agreement.agrees", "price.fair", "trust.trusted", "record.reliable", "customer.trusted")
DEFAULT_THRESHOLDS: dict[str, tuple[float, float]] = {  # stakes -> (AUTO at or above, ASK at or above)
    "low": (0.70, 0.40),
    "medium": (0.80, 0.50),
    "high": (0.92, 0.60),
}
WEIGHT_RANGE = (-1.0, 0.5)
RULE_IMPACT_RANGE = (-1.0, 0.2)  # a custom rule may help a cart only a little
AUTO_RANGE = (0.60, 1.0)
ASK_MIN = 0.20

Action = Literal["score", "ask", "block"]
Operator = Literal["==", "!=", ">", ">=", "<", "<=", "contains"]

# field -> (Georgian label, kind, choices)
FIELDS: dict[str, tuple[str, str, list[str]]] = {
    "total_gel": ("თანხა ₾", "number", []),
    "quantity": ("რაოდენობა", "number", []),
    "delivery_days": ("მიწოდება (დღე)", "number", []),
    "price_delta_pct": ("ფასი ბაზართან %", "number", []),
    "rating": ("რეიტინგი", "number", []),
    "merchant": ("მაღაზია", "choice", list(SHOPS)),
    "merchant_tier": ("მაღაზიის სანდოობა", "choice", ["trusted", "standard", "low"]),
    "merchant_score": ("Merchant score (0–100)", "number", []),
    "customer_score": ("Customer score (0–100)", "number", []),
    "category": ("კატეგორია", "choice", list(CATEGORIES)),
    "product_type": ("პროდუქტის ტიპი", "choice", list(PRODUCT_TYPES)),
    "brand": ("ბრენდი", "text", []),
    "intent": ("მოთხოვნასთან შესაბამისობა", "choice", ["strong", "partial", "weak", "none"]),
    "merchant_new": ("ახალი მაღაზია", "bool", []),
    "returnable": ("დაბრუნებადია", "bool", []),
    "return_days": ("დაბრუნების ვადა (დღე)", "number", []),
    "shipping_gel": ("მიწოდების საფასური ₾", "number", []),
    "budget_share_pct": ("დავალების ბიუჯეტის %", "number", []),
    "spent_today_gel": ("დღეს დახარჯული ₾ (ამის ჩათვლით)", "number", []),
    "purchases_today": ("დღის მერამდენე შესყიდვაა", "number", []),
    "month_share_pct": ("თვის ლიმიტის %", "number", []),
    "usual_ratio": ("ჩვეულ თანხაზე რამდენჯერ მეტია", "number", []),
    "hour": ("საათი (0–23)", "number", []),
    "weekend": ("შაბათ-კვირაა", "bool", []),
    "duplicate": ("იგივე ნივთი ბოლო 30 დღეში ნაყიდია", "bool", []),
    "agreement": ("აუდიტორის თანხმობა", "choice", ["agrees", "unsure", "disagrees", "unavailable"]),
    "pressure": ("აღწერაში ხელოვნური აჩქარებაა", "bool", []),
    "review_warning": ("შეფასებებში საეჭვო ტექსტია", "bool", []),
}
OPERATORS = {"number": ["==", "!=", ">", ">=", "<", "<="], "choice": ["==", "!="], "text": ["==", "!=", "contains"],
             "bool": ["==", "!="]}


class Condition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: str
    op: Operator
    value: bool | float | str

    @model_validator(mode="after")
    def fits_the_field(self) -> "Condition":
        if self.field not in FIELDS:
            raise ValueError(f"unknown field {self.field}")
        _, kind, choices = FIELDS[self.field]
        if self.op not in OPERATORS[kind]:
            raise ValueError(f"{self.op} cannot be used with {self.field}")
        if kind == "number":
            if isinstance(self.value, bool):
                raise ValueError(f"{self.field} needs a number")
            self.value = float(self.value)
        elif kind == "bool":
            if str(self.value).lower() not in ("true", "false", "1.0", "0.0"):
                raise ValueError(f"{self.field} is yes or no")
            self.value = str(self.value).lower() in ("true", "1.0")
        else:
            self.value = str(self.value).strip()
            if not self.value or (choices and self.value not in choices):
                raise ValueError(f"{self.value!r} is not a value of {self.field}")
        return self

    def matches(self, facts: dict[str, Any]) -> bool:
        actual = facts.get(self.field)
        if actual is None:
            return False
        values = actual if isinstance(actual, list) else [actual]
        kind = FIELDS[self.field][1]
        if kind == "text":
            wanted = str(self.value).lower()
            values = [str(v).lower() for v in values]
            if self.op == "contains":
                return any(wanted in v for v in values)
            return (wanted in values) == (self.op == "==")
        if kind in ("choice", "bool"):
            return (self.value in values) == (self.op == "==")
        compare = {"==": float.__eq__, "!=": float.__ne__, ">": float.__gt__, ">=": float.__ge__,
                   "<": float.__lt__, "<=": float.__le__}[self.op]
        return any(compare(float(v), float(self.value)) for v in values)


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=100)
    enabled: bool = True
    conditions: list[Condition] = Field(min_length=1, max_length=5)  # all must hold
    match: Literal["all", "any"] = "all"  # every condition, or at least one
    action: Action
    impact: float = Field(default=0.0, ge=RULE_IMPACT_RANGE[0], le=RULE_IMPACT_RANGE[1])

    @model_validator(mode="after")
    def can_ever_happen(self) -> "Rule":
        if self.match == "any":
            return self
        for field in {c.field for c in self.conditions}:
            same = [c for c in self.conditions if c.field == field]
            if FIELDS[field][1] == "number" and field != "rating":  # a cart has several ratings
                low = max((c.value + (1e-9 if c.op == ">" else 0) for c in same if c.op in (">", ">=", "==")), default=float("-inf"))
                high = min((c.value - (1e-9 if c.op == "<" else 0) for c in same if c.op in ("<", "<=", "==")), default=float("inf"))
                impossible = low > high
            else:
                single = field in ("merchant", "merchant_tier", "intent", "agreement") or FIELDS[field][1] == "bool"
                wanted = {c.value for c in same if c.op == "=="}
                impossible = (single and len(wanted) > 1) or bool(wanted & {c.value for c in same if c.op == "!="})
            if impossible:
                raise ValueError(f"წესი „{self.name}“ ვერასოდეს შესრულდება: „{FIELDS[field][0]}“ პირობები ერთმანეთს გამორიცხავს")
        return self

    def matches(self, facts: dict[str, Any]) -> bool:
        combine = all if self.match == "all" else any
        return self.enabled and combine(c.matches(facts) for c in self.conditions)


class Bounds(BaseModel):
    """The frame the bank sets for every customer. A customer can only be stricter."""

    model_config = ConfigDict(extra="forbid")
    max_per_purchase: float = Field(default=5000, gt=0, le=100_000)
    max_monthly: float = Field(default=20_000, gt=0, le=1_000_000)
    max_auto_amount: float = Field(default=1000, ge=0, le=100_000)  # above this nothing is paid without asking

    @model_validator(mode="after")
    def coherent(self) -> "Bounds":
        if self.max_per_purchase > self.max_monthly:
            raise ValueError("ერთი შესყიდვის ზღვარი თვის ზღვარს ვერ აღემატება")
        return self


class MicroRule(BaseModel):
    """Machine payments an agent may make by itself: tiny API calls to a trusted service, within caps."""

    model_config = ConfigDict(extra="forbid")
    max_payment_usd: float = Field(default=0.05, ge=0, le=1)
    per_task_usd: float = Field(default=0.50, ge=0, le=100)
    per_day_usd: float = Field(default=2.0, ge=0, le=1000)


class RailRule(BaseModel):
    """One way of paying. ``max_auto`` is the most it may pay without asking (₾, or $ for Solana);
    empty means no ceiling of its own, only the bank's general one."""

    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    max_auto: float | None = Field(default=None, ge=0, le=1_000_000)


class SolanaRail(MicroRule, RailRule):
    """The USDC rail, with the caps of the agent's own machine payments."""


RAIL_LABELS = {"tbc_card": "TBC ბარათი", "tpay": "tpay", "bank_account": "საბანკო ანგარიში (Open Banking)",
               "installments": "განვადება", "solana_usdc": "Solana · USDC (x402)"}


class Rails(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tbc_card: RailRule = Field(default_factory=RailRule)
    tpay: RailRule = Field(default_factory=RailRule)  # the card gateway: off means no card payment goes through
    bank_account: RailRule = Field(default_factory=RailRule)
    installments: RailRule = Field(default_factory=RailRule)
    solana_usdc: SolanaRail = Field(default_factory=SolanaRail)


class MerchantScoreRule(BaseModel):
    """How Mandato AI scores a shop, 0–100. Penalties are points taken off, with a cap for each kind."""

    model_config = ConfigDict(extra="forbid")
    trusted_from: int = Field(default=80, ge=1, le=100)
    standard_from: int = Field(default=50, ge=0, le=99)
    start_trusted: int = Field(default=85, ge=0, le=100)  # where the directory tier starts a shop
    start_standard: int = Field(default=65, ge=0, le=100)
    start_low: int = Field(default=40, ge=0, le=100)
    bad_delivery: int = Field(default=10, ge=0, le=100)
    bad_delivery_max: int = Field(default=30, ge=0, le=100)
    reliable_bonus: int = Field(default=5, ge=0, le=100)
    refund: int = Field(default=2, ge=0, le=100)
    refund_max: int = Field(default=10, ge=0, le=100)
    failed_order: int = Field(default=5, ge=0, le=100)
    failed_order_max: int = Field(default=20, ge=0, le=100)
    injection: int = Field(default=25, ge=0, le=100)
    injection_max: int = Field(default=50, ge=0, le=100)
    pressure: int = Field(default=5, ge=0, le=100)
    pressure_max: int = Field(default=15, ge=0, le=100)
    price_anomaly: int = Field(default=8, ge=0, le=100)
    price_anomaly_max: int = Field(default=24, ge=0, le=100)

    @model_validator(mode="after")
    def coherent(self) -> "MerchantScoreRule":
        if self.standard_from >= self.trusted_from:
            raise ValueError("Merchant score: „სტანდარტული“ ზღვარი „სანდოზე“ დაბალი უნდა იყოს")
        return self


class CustomerScoreRule(BaseModel):
    """How Mandato AI scores the bank's own customer, 0–100, from the last ``window_days``."""

    model_config = ConfigDict(extra="forbid")
    start: int = Field(default=60, ge=0, le=100)
    window_days: int = Field(default=90, ge=1, le=365)
    trusted_from: int = Field(default=80, ge=1, le=100)
    standard_from: int = Field(default=50, ge=0, le=99)
    good_purchase: int = Field(default=3, ge=0, le=100)
    good_purchase_max: int = Field(default=24, ge=0, le=100)
    refund: int = Field(default=5, ge=0, le=100)
    refund_max: int = Field(default=15, ge=0, le=100)
    declined: int = Field(default=5, ge=0, le=100)  # a payment the bank declined
    wrong_pin: int = Field(default=5, ge=0, le=100)
    declined_max: int = Field(default=10, ge=0, le=100)  # a decline and a wrong PIN count against this together
    rejected: int = Field(default=5, ge=0, le=100)  # a proposal the customer turned down as wrong
    rejected_max: int = Field(default=15, ge=0, le=100)
    # An attack on the agent is the shop's doing: it costs the shop Merchant score, never the customer.

    @model_validator(mode="before")
    @classmethod
    def read_the_old_shape(cls, data: Any) -> Any:
        """A rule saved while an attack on the agent still cost the customer: the attack settings go, and
        the old defaults for a decline move to the new ones. Numbers the bank chose itself stay."""
        if isinstance(data, dict) and ("manipulation" in data or "manipulation_days" in data):
            data = {k: v for k, v in data.items() if k not in ("manipulation", "manipulation_days")}
            if data.get("declined") == 10 and data.get("declined_max") == 20:
                data["declined"], data["declined_max"] = 5, 10
        return data

    @model_validator(mode="after")
    def coherent(self) -> "CustomerScoreRule":
        if self.standard_from >= self.trusted_from:
            raise ValueError("Customer score: „სტანდარტული“ ზღვარი „სანდოზე“ დაბალი უნდა იყოს")
        return self


MerchantOverride = Literal["block", "trusted", "standard", "low"]


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base: float = Field(default=0.50, ge=0, le=1)
    weights: dict[str, dict[str, float]] = Field(default_factory=lambda: {k: dict(v) for k, v in DEFAULT_WEIGHTS.items()})
    thresholds: dict[str, tuple[float, float]] = Field(default_factory=lambda: dict(DEFAULT_THRESHOLDS))
    low_stakes_max_gel: float = Field(default=50, ge=0, le=10_000)
    high_stakes_min_gel: float = Field(default=300, ge=0, le=100_000)
    margin_share: float = Field(default=0.90, ge=0.5, le=1.0)
    cold_start_purchases: int = Field(default=3, ge=0, le=20)
    ask_when_only_doubt: bool = True
    rules: list[Rule] = Field(default_factory=list, max_length=30)
    bounds: Bounds = Field(default_factory=Bounds)
    rails: Rails = Field(default_factory=Rails)
    merchant_score: MerchantScoreRule = Field(default_factory=MerchantScoreRule)
    customer_score: CustomerScoreRule = Field(default_factory=CustomerScoreRule)
    merchant_overrides: dict[str, MerchantOverride] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def read_the_old_shape(cls, data: Any) -> Any:
        """A policy saved before Payment rails kept the installment switch under ``bounds`` and the
        machine-payment caps under ``micro``. Both are still read."""
        if not isinstance(data, dict):
            return data
        data = dict(data)
        bounds = data.get("bounds")
        old_micro = data.pop("micro", None)
        old_switch = None
        if isinstance(bounds, dict) and "installments_allowed" in bounds:
            bounds = dict(bounds)
            old_switch = bounds.pop("installments_allowed")
            data["bounds"] = bounds
        if old_micro is None and old_switch is None:
            return data
        rails = data.get("rails") or {}
        rails = dict(rails.model_dump() if isinstance(rails, BaseModel) else rails)
        if old_micro is not None:
            old_micro = old_micro.model_dump() if isinstance(old_micro, BaseModel) else old_micro
            rails["solana_usdc"] = {**rails.get("solana_usdc", {}), **old_micro}
        if old_switch is not None:
            rails["installments"] = {**rails.get("installments", {}), "enabled": old_switch}
        data["rails"] = rails
        return data

    @field_validator("merchant_overrides")
    @classmethod
    def known_merchants(cls, value: dict[str, str]) -> dict[str, str]:
        if unknown := set(value) - set(SHOPS):
            raise ValueError(f"unknown shops: {sorted(unknown)}")
        return value

    @field_validator("weights")
    @classmethod
    def known_weights(cls, value: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
        merged = {k: dict(v) for k, v in DEFAULT_WEIGHTS.items()}
        for group, entries in value.items():
            if group not in merged:
                raise ValueError(f"unknown weight group {group}")
            for key, number in entries.items():
                if key not in merged[group]:
                    raise ValueError(f"unknown weight {group}.{key}")
                if not WEIGHT_RANGE[0] <= number <= WEIGHT_RANGE[1]:
                    raise ValueError(f"{group}.{key} must be between {WEIGHT_RANGE[0]} and {WEIGHT_RANGE[1]}")
                merged[group][key] = number
        return merged

    @model_validator(mode="after")
    def coherent(self) -> "Policy":
        if set(self.thresholds) != set(DEFAULT_THRESHOLDS):
            raise ValueError("thresholds need low, medium and high")
        for stakes, (auto, ask) in self.thresholds.items():
            if not AUTO_RANGE[0] <= auto <= AUTO_RANGE[1]:
                raise ValueError(f"{stakes}: AUTO must be between {AUTO_RANGE[0]} and {AUTO_RANGE[1]}")
            if not ASK_MIN <= ask <= auto - 0.05 + 1e-9:
                raise ValueError(f"{stakes}: ASK must be at least {ASK_MIN} and 0.05 below AUTO")
        for stricter, looser in (("medium", "low"), ("high", "medium")):
            if any(self.thresholds[stricter][i] < self.thresholds[looser][i] for i in (0, 1)):
                raise ValueError("მაღალი რისკის ზღვარი დაბალი რისკისაზე რბილი ვერ იქნება")
        self._weights_make_sense()
        if self.low_stakes_max_gel >= self.high_stakes_min_gel:
            raise ValueError("the low-stakes limit must be below the high-stakes limit")
        if len({r.id for r in self.rules}) != len(self.rules):
            raise ValueError("rule ids must be unique")
        return self

    def _weights_make_sense(self) -> None:
        def name(group: str, key: str) -> str:
            title, _, options = WEIGHT_LABELS[group]
            return f"„{title}: {options[key]}“"

        for dotted in (*PENALTIES, *BONUSES):
            group, key = dotted.split(".")
            value = self.weights[group][key]
            if dotted in PENALTIES and value > 0:
                raise ValueError(f"{name(group, key)} საფრთხის ან ეჭვის ნიშანია, ქულას ვერ გაზრდის")
            if dotted in BONUSES and value < 0:
                raise ValueError(f"{name(group, key)} კარგი ნიშანია, ქულას ვერ შეამცირებს")
        for group, keys in ORDERED:
            for better, worse in zip(keys, keys[1:]):
                if self.weights[group][better] < self.weights[group][worse]:
                    raise ValueError(f"{name(group, worse)} უკეთ ვერ შეფასდება, ვიდრე {name(group, better)}")


def load(db) -> Policy:
    stored = db.setting("policy")
    if stored is None:
        return Policy()
    try:
        return Policy.model_validate(stored)
    except ValueError:  # saved before the consistency checks existed: never leave payments without a policy
        logging.getLogger("mandato.policy").warning("the stored policy is no longer valid; using the defaults")
        return Policy()


# -- how the dashboard explains each number --------------------------------------
WEIGHT_LABELS: dict[str, tuple[str, str, dict[str, str]]] = {
    "intent": ("შესაბამისობა მოთხოვნასთან", "აფასებს მეორე AI, რომელმაც არ იცის აგენტის არჩევანი",
               {"strong": "ზუსტად ემთხვევა", "partial": "ნაწილობრივ", "weak": "სუსტად", "none": "არ ემთხვევა",
                "unavailable": "შეფასება ვერ მოხერხდა"}),
    "agreement": ("აუდიტორის თანხმობა", "იყიდდა თუ არა იმავეს",
                  {"agrees": "იყიდდა", "unsure": "ეჭვობს", "disagrees": "არ იყიდდა", "unavailable": "ვერ შეფასდა"}),
    "price": ("ფასი სხვა მაღაზიებთან", "იგივე პროდუქტის მედიანასთან შედარება",
              {"fair": "საბაზრო", "unverified": "შესადარებელი არ არის", "above": "10–25%-ით ძვირი",
               "far_above": "25%-ზე მეტით ძვირი", "too_cheap": "საეჭვოდ იაფი"}),
    "trust": ("Merchant score", "Mandato AI-ის რეესტრი და თქვენი ისტორია",
              {"trusted": "სანდო", "standard": "საშუალო", "low": "დაბალი", "new_to_user_trusted": "პირველად ყიდულობთ სანდო მაღაზიაში", "new_to_user": "პირველად ყიდულობთ",
               "per_incident": "ყოველ თქვენს უარზე", "floor": "ყველაზე დიდი ჯარიმა"}),
    "novelty": ("სიახლე თქვენთვის", "", {"category": "ახალი კატეგორია", "product_type": "ახალი ტიპის ნივთი"}),
    "contamination": ("რა წაიკითხა აგენტმა", "გამყიდველის ტექსტი გადაწყვეტილებამდე",
                      {"clean_read": "სუფთა ტექსტი", "flagged_elsewhere": "საეჭვო ნახა სხვაგან და უარყო",
                       "flagged_read": "საეჭვო ტექსტი არჩეულ მაღაზიაში ან ნივთზე"}),
    "manipulation": ("მანიპულაცია", "ნაპოვნია Firewall-ით ან მოდელით",
                     {"injection": "ინსტრუქცია აგენტისთვის", "pressure": "ხელოვნური აჩქარება"}),
    "margin": ("ლიმიტთან სიახლოვე", "", {"near_limit": "ბიუჯეტის ზღვართან ახლოს"}),
    "habit": ("თქვენი ჩვევა", "თანხა თქვენს ჩვეულ შესყიდვასთან", {"unusual_amount": "3-ჯერ და მეტად ძვირი"}),
    "quality": ("პროდუქტის რეიტინგი", "მაღაზიის მონაცემია, ამიტომ მაღალი რეიტინგი ქულას არ მატებს", {"low_rating": "4.3-ზე დაბალი"}),
    "record": ("მაღაზიის ისტორია თქვენთან", "რა მოვიდა სინამდვილეში ბოლო 90 დღეში",
               {"bad_delivery": "ყოველ ცუდ მიწოდებაზე", "reliable": "2+ გამართული მიწოდება"}),
    "customer": ("Customer score", "ბანკის შეფასება მომხმარებლისთვის, ბოლო პერიოდის მიხედვით",
                 {"trusted": "სანდო", "standard": "სტანდარტული", "new": "ახალი", "low": "დაბალი"}),
}

FIXED_RULES = {
    "hard_limits": [
        "ბიუჯეტი, ერთი გადახდის ლიმიტი, რაოდენობა და შესყიდვების რიცხვი",
        "ნებადართული მაღაზია, კატეგორია და პროდუქტის ტიპი",
        "ვადა და მიწოდების თარიღი",
        "მაღაზიის ხელმოწერა, ჯამი, უცვლელი კალათა, ერთი კალათა ერთხელ",
        "გამორთული გადახდის რელსით (Payment rails) გადახდა უარყოფილია",
    ],
    "gates": [
        "გამყიდველის აღწერაში აგენტისთვის ინსტრუქცია → დაბლოკილია",
        "ინსტრუქცია შეფასებებში → ავტომატური გადახდა აკრძალულია",
        "აუდიტორი მიუწვდომელია ან ტექსტი ვერ შემოწმდა → ავტომატური გადახდა აკრძალულია",
        "სუსტი შესაბამისობა → ავტომატური გადახდა აკრძალულია",
        "გადახდის რელსის ავტომატურ ზღვარს ზემოთ → საჭიროა დასტური",
        "აგენტს გადახდის ხელსაწყო არ აქვს; გადახდას მხოლოდ Mandato AI ასრულებს",
    ],
}
