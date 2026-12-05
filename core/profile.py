"""What the account holder decides in advance, like card controls in a banking app.

Tightening a setting takes effect with one tap. Loosening one needs the bank PIN.
These limits apply on top of every mandate.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from common.money import fmt, to_minor
from common.schemas import Checkout, Reason
from common.taxonomy import CATEGORIES

from .merchants import REGISTRY

Autonomy = Literal["suggest", "auto"]
# Violations a one-off exception can never lift: the person must change the setting itself.
HARD_BLOCKS = frozenset({"AGENT_PAUSED", "SHOP_BLOCKED_BY_YOU", "SHOP_NOT_IN_YOUR_LIST", "CATEGORY_BLOCKED_BY_YOU",
                         "BRAND_BLOCKED_BY_YOU", "RAIL_OFF_BY_YOU"})
NIGHT_FROM, NIGHT_TO = 23, 8
UNUSUAL_RATIO = 3.0  # "unusual" = this many times the person's typical purchase


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    autonomy: Autonomy = "suggest"
    per_purchase_limit_gel: float = Field(default=500, ge=0, le=100_000)
    monthly_limit_gel: float = Field(default=1500, ge=0, le=1_000_000)
    no_pin_limit_gel: float = Field(default=200, ge=0, le=1000)  # "yes, buy it" needs no PIN up to this
    # personal lists. Tiers are Mandato AI's and the bank's; a customer only allows or forbids.
    shops_allow: list[str] = Field(default_factory=list)  # empty = any shop; otherwise only these
    shops_block: list[str] = Field(default_factory=list)
    blocked_categories: list[str] = Field(default_factory=list)
    ask_new_shop: bool = False
    ask_non_returnable: bool = False
    attention_budget_per_week: int = Field(default=3, ge=0, le=100)
    paused: bool = False
    delivery_address: str = Field(default="", max_length=200)
    installments_allowed: bool = False  # buying on credit is off until the person switches it on
    # payment rails the person does not want used. Only ever "off": the bank's switch cannot be overridden
    rails_off: list[Literal["tbc_card", "tpay", "bank_account", "solana_usdc"]] = Field(default_factory=list)
    installment_max_gel: float = Field(default=1000, ge=0, le=100_000)
    # 0 switches a numeric rule off
    daily_limit_gel: float = Field(default=0, ge=0, le=1_000_000)
    daily_purchase_limit: int = Field(default=0, ge=0, le=100)
    blocked_brands: list[str] = Field(default_factory=list, max_length=30)
    ask_duplicate: bool = True
    ask_above_gel: float = Field(default=0, ge=0, le=100_000)
    ask_at_night: bool = False
    ask_unusual_amount: bool = False
    max_delivery_days: int = Field(default=0, ge=0, le=60)
    min_rating: float = Field(default=0, ge=0, le=5)

    @field_validator("delivery_address")
    @classmethod
    def tidy_address(cls, value: str) -> str:
        value = " ".join(value.split())
        if value and len(value) < 8:
            raise ValueError("მისამართი ძალიან მოკლეა: ქალაქი, ქუჩა, ნომერი")
        return value

    @field_validator("blocked_brands")
    @classmethod
    def tidy_brands(cls, value: list[str]) -> list[str]:
        cleaned = {b.strip()[:40].lower(): b.strip()[:40] for b in value if b.strip()}
        return [cleaned[k] for k in sorted(cleaned)]

    @field_validator("shops_allow", "shops_block")
    @classmethod
    def known_shops(cls, value: list[str]) -> list[str]:
        if unknown := set(value) - set(REGISTRY):
            raise ValueError(f"unknown shops: {sorted(unknown)}")
        return sorted(set(value))

    @field_validator("blocked_categories")
    @classmethod
    def known_categories(cls, value: list[str]) -> list[str]:
        if unknown := set(value) - set(CATEGORIES):
            raise ValueError(f"unknown categories: {sorted(unknown)}")
        return sorted(set(value))

    def shop_allowed(self, shop: str) -> bool:
        return shop not in self.shops_block and (not self.shops_allow or shop in self.shops_allow)

    def violations(
        self, checkout: Checkout, spent_this_month_minor: int, spent_today_minor: int = 0, bought_today: int = 0
    ) -> list[Reason]:
        found: list[Reason] = []

        def hit(code: str, text_ka: str) -> None:
            found.append(Reason(code=code, impact=-1.0, text_ka=text_ka))

        total = checkout.total_minor
        if self.paused:
            hit("AGENT_PAUSED", "თქვენ აგენტის გადახდები შეაჩერეთ")
        if checkout.merchant_id in self.shops_block:
            hit("SHOP_BLOCKED_BY_YOU", "ეს მაღაზია თქვენ დაბლოკილი გაქვთ")
        elif self.shops_allow and checkout.merchant_id not in self.shops_allow:
            hit("SHOP_NOT_IN_YOUR_LIST", "ეს მაღაზია თქვენს ნებადართულ სიაში არ არის")
        if any(line.product.category in self.blocked_categories for line in checkout.line_items):
            hit("CATEGORY_BLOCKED_BY_YOU", "ეს კატეგორია თქვენ აკრძალული გაქვთ")
        banned = {b.lower() for b in self.blocked_brands}
        if brand := next((l.product.brand for l in checkout.line_items if l.product.brand.lower() in banned), None):
            hit("BRAND_BLOCKED_BY_YOU", f"ბრენდი „{brand}“ თქვენ აკრძალული გაქვთ")
        if self.daily_limit_gel and spent_today_minor + total > to_minor(self.daily_limit_gel):
            left = max(to_minor(self.daily_limit_gel) - spent_today_minor, 0)
            hit("DAILY_LIMIT", f"დღის ლიმიტში დარჩენილია {fmt(left)}, საჭიროა {fmt(total)}")
        if self.daily_purchase_limit and bought_today >= self.daily_purchase_limit:
            hit("DAILY_COUNT", f"დღეს უკვე {bought_today} შესყიდვაა, თქვენი ლიმიტი {self.daily_purchase_limit}-ია")
        if total > to_minor(self.per_purchase_limit_gel):
            hit("PERSONAL_LIMIT", f"ღირს {fmt(total)}, თქვენი ერთი შესყიდვის ლიმიტი {self.per_purchase_limit_gel:g} ₾-ია")
        if spent_this_month_minor + total > to_minor(self.monthly_limit_gel):
            left = max(to_minor(self.monthly_limit_gel) - spent_this_month_minor, 0)
            hit("MONTHLY_LIMIT", f"თვის ლიმიტში დარჩენილია {fmt(left)}, საჭიროა {fmt(total)}")
        return found

    def asks(self, facts: dict[str, Any], total_minor: int) -> list[Reason]:
        """The person's "ask me first" rules that this cart trips."""
        found: list[Reason] = []

        def hit(code: str, text_ka: str) -> None:
            found.append(Reason(code=code, text_ka=text_ka))

        if self.ask_new_shop and facts.get("merchant_new"):
            hit("GATE_ASK_NEW_SHOP", "თქვენ ითხოვეთ: ახალ მაღაზიაზე ყოველთვის მკითხე")
        if self.ask_non_returnable and facts.get("returnable") is False:
            hit("GATE_ASK_FINAL", "თქვენ ითხოვეთ: დაუბრუნებელ ნივთზე ყოველთვის მკითხე")
        if self.ask_duplicate and facts.get("duplicate"):
            hit("GATE_ASK_DUPLICATE", "ეს ნივთი ბოლო 30 დღეში უკვე იყიდეთ")
        if self.ask_above_gel and total_minor > to_minor(self.ask_above_gel):
            hit("GATE_ASK_AMOUNT", f"თქვენ ითხოვეთ: {self.ask_above_gel:g} ₾-ზე ძვირზე მკითხე")
        hour = facts.get("hour")
        if self.ask_at_night and hour is not None and (hour >= NIGHT_FROM or hour < NIGHT_TO):
            hit("GATE_ASK_NIGHT", f"ღამის შესყიდვა ({NIGHT_FROM}:00–0{NIGHT_TO}:00)")
        ratio = facts.get("usual_ratio")
        if self.ask_unusual_amount and ratio is not None and ratio >= UNUSUAL_RATIO:
            hit("GATE_ASK_UNUSUAL", f"თანხა {ratio:.1f}-ჯერ აღემატება თქვენს ჩვეულ შესყიდვას")
        days = facts.get("delivery_days")
        if self.max_delivery_days and days is not None and days > self.max_delivery_days:
            hit("GATE_ASK_SLOW", f"მიწოდება {days} დღეა, თქვენ {self.max_delivery_days}-მდე გინდათ")
        ratings = facts.get("rating")
        if self.min_rating and ratings and min(ratings) < self.min_rating:
            hit("GATE_ASK_RATING", f"რეიტინგი {min(ratings):g}, თქვენი მინიმუმი {self.min_rating:g}-ია")
        return found

    def loosened_by(self, new: "Profile") -> list[str]:
        """What in ``new`` gives the agent or a quick tap more power than this profile."""
        out = []
        if new.autonomy == "auto" and self.autonomy == "suggest":
            out.append("აგენტი თავად იყიდის შეკითხვის გარეშე")
        for field, label in (("per_purchase_limit_gel", "ერთი შესყიდვის ლიმიტი იზრდება"),
                             ("monthly_limit_gel", "თვის ლიმიტი იზრდება"),
                             ("no_pin_limit_gel", "PIN-ის გარეშე დადასტურების ზღვარი იზრდება")):
            if getattr(new, field) > getattr(self, field):
                out.append(label)
        if set(self.shops_block) - set(new.shops_block):
            out.append("დაბლოკილი მაღაზია იხსნება")
        if self.shops_allow and (not new.shops_allow or set(new.shops_allow) - set(self.shops_allow)):
            out.append("ნებადართული მაღაზიების სია ფართოვდება")
        if set(self.blocked_categories) - set(new.blocked_categories):
            out.append("აკრძალული კატეგორია იხსნება")
        for field in ("ask_new_shop", "ask_non_returnable", "ask_duplicate", "ask_at_night", "ask_unusual_amount"):
            if getattr(self, field) and not getattr(new, field):
                out.append("„ყოველთვის მკითხე“ ითიშება")
                break
        for field, label in (("daily_limit_gel", "დღის ლიმიტი სუსტდება"),
                             ("daily_purchase_limit", "დღეში შესყიდვების ლიმიტი სუსტდება"),
                             ("ask_above_gel", "„ამ თანხაზე მეტი → მკითხე“ სუსტდება"),
                             ("max_delivery_days", "მიწოდების ვადის წესი სუსტდება")):
            old, value = getattr(self, field), getattr(new, field)
            if old and (not value or value > old):  # 0 means "no rule"
                out.append(label)
        if new.min_rating < self.min_rating:
            out.append("მინიმალური რეიტინგი მცირდება")
        if {b.lower() for b in self.blocked_brands} - {b.lower() for b in new.blocked_brands}:
            out.append("აკრძალული ბრენდი იხსნება")
        if new.attention_budget_per_week < self.attention_budget_per_week:
            out.append("კვირაში ნაკლებ კითხვას დაგისვამთ")
        if set(self.rails_off) - set(new.rails_off):
            out.append("გამორთული გადახდის რელსი ისევ ირთვება")
        if new.installments_allowed and not self.installments_allowed:
            out.append("განვადება (კრედიტი) ირთვება")
        if new.installment_max_gel > self.installment_max_gel:
            out.append("განვადების ზღვარი იზრდება")
        if new.delivery_address.strip() != self.delivery_address.strip():
            out.append("მიწოდების მისამართი იცვლება")
        if self.paused and not new.paused:
            out.append("აგენტი ისევ ირთვება")
        return out


def load(db) -> Profile:
    stored = db.setting("profile")
    if stored is None:
        return Profile()
    if "shop_trust" in stored:  # saved before customers lost control over tiers
        stored = dict(stored)
        old = stored.pop("shop_trust")
        stored["shops_block"] = sorted(shop for shop, level in old.items() if level == "blocked")
    return Profile.model_validate(stored)
