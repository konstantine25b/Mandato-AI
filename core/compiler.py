"""Mandate compiler: the user's sentence -> formal limits the user can read and sign.

The model proposes; ``finalise`` validates deterministically. Nothing takes
effect until the user signs in the bank app.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Protocol

from common.amounts import dollar_amounts, read_money, replace_dollars
from common.llm import JsonModel, LLMUnavailable
from common.money import to_minor
from common.schemas import Constraints
from common.shop_directory import ALIASES, SHOPS, shop_rules, shops_selling, unknown_shops, without_shop_names
from common.taxonomy import (
    CATEGORIES,
    PRODUCT_TYPES,
    categories_in_text,
    category_of,
    mentions,
    types_in_text,
)

from .merchants import REGISTRY

MAX_BUDGET_GEL = 10_000
ABOUT_MONEY = r"ბიუჯეტ|თანხ|ფას|რამდენ ლარ"
ABOUT_KIND = r"ტიპ|კატეგორი|რა ნივთ|რისი ყიდვა|რა გსურთ"
DEFAULT_DEADLINE_DAYS = 14


@dataclass
class Compiled:
    constraints: Constraints | None
    questions: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    summary_ka: str = ""
    model: str = ""
    restriction: str = ""  # which shops the person allowed or ruled out, in words
    usd: float | None = None  # the budget as the person wrote it, when they wrote it in dollars

    def summary(self) -> dict[str, Any]:
        return {"summary_ka": self.summary_ka, "assumptions": self.assumptions,
                "questions": self.questions, "model": self.model, **({"usd": self.usd} if self.usd else {})}


class Compiler(Protocol):
    async def compile(self, text: str, today: date) -> Compiled: ...


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and value > 0 else None


def finalise(raw: dict[str, Any], today: date, model: str, text: str = "") -> Compiled:
    """Turn extracted fields into signed-ready constraints, or ask for what is missing."""
    questions = [str(q)[:300] for q in raw.get("questions") or []][:4]
    assumptions: list[str] = []

    missing = str(raw.get("not_in_catalog") or "").strip()[:80]
    if missing:
        assumptions.append(f"ყურადღება: „{missing}“ ზუსტად არ იყიდება ამ მაღაზიებში. შეამოწმეთ კატეგორია დადასტურებამდე")

    product_types = [t for t in raw.get("product_types") or [] if t in PRODUCT_TYPES]
    categories = [c for c in raw.get("categories") or [] if c in CATEGORIES]
    for t in product_types:
        if category_of(t) not in categories:
            categories.append(category_of(t))
    if categories_in_text(text) == ["digital"]:
        # "a digital book" is not also a printed one: a model that adds bookshops would send a USDC wallet to card shops
        categories = ["digital"]
        product_types = ([t for t in product_types if category_of(t) == "digital"]
                         or [t for t in types_in_text(text) if category_of(t) == "digital"])

    def ask_once(question: str, about: str) -> None:
        """Our own wording replaces whatever a model asked about the same missing thing."""
        questions[:] = [q for q in questions if not re.search(about, q)]
        questions.append(question)

    budget = _number(raw.get("budget_gel"))
    money = read_money(without_shop_names(text))
    several = len(money.mentions)
    if several and budget == sum(money.mentions) and len(product_types) >= several:
        assumptions.append(f"ყურადღება: {several} თანხა შევკრიბე: სულ {budget:g} ₾, {several} ნივთი")
    elif money.question:  # whatever the compiler read, this cannot be signed as it stands
        questions = [money.question]
        budget = None
    if budget is None and money.question:
        pass
    elif budget is None:
        ask_once("რა არის მაქსიმალური ბიუჯეტი ლარებში?", ABOUT_MONEY)
    elif budget > MAX_BUDGET_GEL:
        questions.append(f"ბიუჯეტი {MAX_BUDGET_GEL} ₾-ზე მეტია. დაადასტურეთ უფრო მცირე თანხა.")
        budget = None
    if not categories:
        understood = [w for w in ("საჩუქარი" if str(raw.get("purpose") or "").startswith("gift") else "",
                                  f"{budget:g} ₾-მდე" if budget else "") if w]
        heard = f"გავიგე: {', '.join(understood)}. " if understood else ""
        question = f"{heard}რა ტიპის ნივთი გსურთ? (მაგ. ტექნიკა, წიგნი, სათამაშო)"
        # a model's question that mixed both is dropped here too; our budget question already stands on its own
        questions[:] = [q for q in questions if q.startswith("რა არის მაქსიმალური") or not re.search(ABOUT_KIND, q)]
        questions.append(question)

    deadline = None
    if raw.get("deadline"):
        try:
            deadline = date.fromisoformat(str(raw["deadline"]))
        except ValueError:
            questions.append("რა თარიღამდე გჭირდებათ?")
        else:
            if deadline < today:
                questions.append("მითითებული ვადა უკვე გასულია. რა თარიღამდე გჭირდებათ?")
                deadline = None
    elif not any("თარიღ" in q for q in questions):
        deadline = today + timedelta(days=DEFAULT_DEADLINE_DAYS)
        assumptions.append(f"ვადა არ მითითებულა — ავიღე {deadline.isoformat()}")

    policy = raw.get("merchant_policy") or "all"
    listed = [m for m in raw.get("merchants") or [] if m in REGISTRY]
    only, excluded = shop_rules(text)  # what the sentence says about shops overrides what a compiler made of it
    trusted = [m for m, info in REGISTRY.items() if info.tier != "low"]
    if only:
        merchants = only
    elif excluded:
        merchants = [m for m in (trusted if policy == "trusted_only" else REGISTRY) if m not in excluded]
    elif policy == "listed" and listed:
        merchants = listed
    elif policy == "trusted_only":
        merchants = trusted
        assumptions.append("„სანდო მაღაზიები“ = Mandato AI-ის რეესტრის მაღაზიები დაბალი რეიტინგის გარეშე")
    else:
        merchants = list(REGISTRY)
        assumptions.append("ნებადართულია Mandato AI-ის რეესტრის ყველა მაღაზია")

    def named(ids: list[str]) -> str:
        return ", ".join(f"„{REGISTRY[m].name}“" for m in ids)

    restriction = (f"მხოლოდ {named(only)}" if only
                   else f"ყველა მაღაზია, გარდა: {named(excluded)}" if excluded else "")
    unsellable = False
    if categories:  # a task only involves shops that sell that kind of thing
        selling = [m for m in merchants if m in shops_selling(categories)]
        if only or excluded:
            sold = {c for m in merchants for c in SHOPS[m].categories}
            if lacking := [CATEGORIES[c][0] for c in categories if c not in sold]:
                if selling:
                    assumptions.append(f"ყურადღება: ამ მაღაზიებში არ იყიდება: {', '.join(lacking)}")
            if not selling:
                where = f"{named(only)} არ ყიდის" if only else "დარჩენილი მაღაზიები არ ყიდის"
                questions.append(f"{where}: {', '.join(CATEGORIES[c][0] for c in categories)}. "
                                 "სხვა მაღაზია ავირჩიოთ, თუ სხვა ნივთი?")
                unsellable = True
            elif only and (dropped := [m for m in only if m not in selling]):
                assumptions.append(f"ყურადღება: {named(dropped)} ამას არ ყიდის, ამიტომ სიაში არ დავტოვე")
        merchants = selling or merchants

    if strangers := unknown_shops(text):  # never quietly shop somewhere else instead
        available = [m for m in REGISTRY if not categories or m in shops_selling(categories)]
        questions.insert(0, f"{', '.join(f'„{n}“' for n in strangers)} ჩვენს მაღაზიებს შორის არ არის. ხელმისაწვდომია: "
                            f"{', '.join(REGISTRY[m].name for m in available)} — რომელი ავირჩიოთ?")
        unsellable = True
    summary = str(raw.get("summary_ka") or "")[:600]
    if restriction:
        summary = f"{summary} მაღაზიები: {restriction}.".strip()
    if budget is None or not categories or deadline is None or unsellable or not merchants:
        return Compiled(None, questions, assumptions, summary, model, restriction)

    maximum = min(_number(raw.get("max_amount_gel")) or budget, budget)
    floor = 0 if categories == ["digital"] else 5  # downloads and API calls cost a few lari at most
    minimum = min(money.minimum or _number(raw.get("min_amount_gel")) or floor, maximum)
    # "a kettle and a book, 150 in total" needs room for two things
    items = len(product_types) if len(product_types) > 1 and (several or "სულ" in text or "total" in text.lower()) else 1
    attention = raw.get("attention_budget_per_week")
    constraints = Constraints(
        categories=categories, product_types=product_types, purpose=str(raw.get("purpose") or "")[:200],
        budget_minor=to_minor(budget), max_amount_minor=to_minor(maximum), min_amount_minor=to_minor(minimum),
        deadline=deadline.isoformat(), allowed_merchants=merchants,
        max_purchases=min(max(int(raw.get("max_purchases") or 1), items), 100),
        max_items=min(max(int(raw.get("max_items") or 1), items), 100),
        attention_budget_per_week=min(max(int(3 if attention is None else attention), 0), 100),
    )
    return Compiled(constraints, questions, assumptions, summary, model, restriction)


_NULLABLE_NUMBER = {"anyOf": [{"type": "number"}, {"type": "null"}]}
_NULLABLE_INT = {"anyOf": [{"type": "integer"}, {"type": "null"}]}
_PROPERTIES: dict[str, Any] = {
    "categories": {"type": "array", "items": {"type": "string", "enum": list(CATEGORIES)}},
    "product_types": {"type": "array", "items": {"type": "string", "enum": list(PRODUCT_TYPES)}},
    "purpose": {"type": "string"},
    "budget_gel": _NULLABLE_NUMBER,
    "min_amount_gel": _NULLABLE_NUMBER,
    "max_amount_gel": _NULLABLE_NUMBER,
    "deadline": {"anyOf": [{"type": "string", "format": "date"}, {"type": "null"}]},
    "merchant_policy": {"type": "string", "enum": ["all", "trusted_only", "listed"]},
    "merchants": {"type": "array", "items": {"type": "string", "enum": list(REGISTRY)}},
    "max_purchases": _NULLABLE_INT,
    "max_items": _NULLABLE_INT,
    "attention_budget_per_week": _NULLABLE_INT,
    "not_in_catalog": {"type": "string"},
    "questions": {"type": "array", "items": {"type": "string"}},
    "summary_ka": {"type": "string"},
}
SCHEMA = {"type": "object", "properties": _PROPERTIES, "required": list(_PROPERTIES), "additionalProperties": False}

SYSTEM = """You turn a shopper's request into spending limits that a shopping agent will be held to. Requests are in Georgian, English, or Georgian typed in Latin letters. Latin typing is informal: "saCuqari"/"sachuqari" is საჩუქარი (a gift), "yursasmeni"/"qursasmeni" is ყურსასმენი (headphones), "laramde" is ლარამდე (up to N lari), "dedistvis" is for mum.

Extract only what the person said or clearly implied. These limits will be signed, so a limit looser than they meant costs them money and a limit they never stated surprises them.

- categories: every category the request allows. "Something tech" means electronics and accessories.
- product_types: only when they named a specific kind of product (headphones, a drone, a kettle). A broad word such as gift, toy, tech or something for the home names a category, so leave this empty.
- dollar amounts reach you already converted to lari; if one is still written in dollars, never ignore it: ask for the budget in lari.
- "E wigni", "E წიგნი", "el. wigni" and "ელ. წიგნი" mean an e-book (product type ebook, category digital), not a printed book.
- "expensive", "cheap" or "good quality" are preferences, not limits: never turn them into a minimum or maximum amount.
- budget_gel: the most they will spend in total. null if they gave no amount, or if the amount is zero or negative (then ask).
- several separate amounts ("X up to 30 and Y up to 40"): never take just one of them. Either set budget_gel to their sum with every product type and max_items and max_purchases to match, or leave it null and ask for the total.
- deadline: ISO date the goods are needed by, resolved against today's date. null if unstated.
- merchant_policy: "trusted_only" if they asked for trusted or reliable shops, "listed" if they restricted the shops, otherwise "all".
- merchants: the shops they allow. "from X" or "only X" means just X. "except X", "X-ის გარდა", "გარდა X-ისა" means every shop but X. A shop's name is not a wish for what it is named after.
- max_purchases and max_items: 1 unless they asked for more.
- attention_budget_per_week: only if they said how often they may be asked.
- not_in_catalog: if they asked for a specific thing that none of the product types describes, name it here in Georgian and do not substitute a different product type for it; otherwise an empty string.
- questions: in Georgian, only for things you cannot proceed without.
- summary_ka: one or two Georgian sentences restating the limits in plain words."""


class ModelCompiler:
    def __init__(self, llm: JsonModel) -> None:
        self.llm = llm

    async def compile(self, text: str, today: date) -> Compiled:
        prompt = json.dumps({
            "today": today.isoformat(), "weekday": today.strftime("%A"), "request": text,
            "shops": {m: {"name": info.name, "also_written": list(ALIASES[m])} for m, info in REGISTRY.items()},
        }, ensure_ascii=False)
        data, model = await self.llm.json(SYSTEM, prompt, SCHEMA, effort="medium")
        return finalise(data, today, model, text)


_MONTH_STEMS = (
    ("იანვ", "ianv", "jan"), ("თებერვ", "teberv", "feb"), ("მარტ", "mart", "mar"), ("აპრილ", "april", "apr"),
    ("მაის", "mais", "may"), ("ივნის", "ivnis", "jun"), ("ივლის", "ivlis", "jul"), ("აგვისტ", "agvist", "aug"),
    ("სექტემბ", "seqtemb", "sektemb", "sep"), ("ოქტომბ", "oqtomb", "oktomb", "oct"),
    ("ნოემბ", "noemb", "nov"), ("დეკემბ", "dekemb", "dec"),
)


def _find_deadline(text: str, today: date) -> str | None:
    iso = re.search(r"\d{4}-\d{2}-\d{2}", text)
    if iso:
        return iso.group()
    for month, stems in enumerate(_MONTH_STEMS, start=1):
        for stem in stems:
            match = re.search(rf"(\d{{1,2}})\s*(?:-?ს\s*)?{stem}", text) or re.search(
                rf"{stem}[a-z]*\.?\s+(\d{{1,2}})\b", text)
            if match:
                day = int(match.group(1))
                try:
                    found = date(today.year, month, day)
                    return (found if found >= today else date(today.year + 1, month, day)).isoformat()
                except ValueError:
                    return None
    for words, days in ((("ხვალ", "tomorrow", "xval"), 1), (("კვირაში", "ერთ კვირ", "within a week", "kvirashi"), 7),
                        (("ერთ თვე", "within a month"), 30)):
        if any(w in text for w in words):
            return (today + timedelta(days=days)).isoformat()
    return None


class OfflineCompiler:
    """OFFLINE stand-in used without an API key and in tests. Pattern matching, not a model."""

    model = "offline-pattern-compiler"

    async def compile(self, text: str, today: date) -> Compiled:
        lowered = text.lower()
        product_types = types_in_text(text)
        categories = categories_in_text(text)
        if mentions(without_shop_names(text), ("ტექნიკ", "tech", "teqnik", "teknik", "გაჯეტ", "gadget")):
            categories = list(dict.fromkeys([*categories, "electronics", "accessories"]))
            product_types = [t for t in product_types if category_of(t) in categories]
        trusted = any(w in lowered for w in ("სანდო", "trusted", "sando", "reliable"))
        count = re.search(r"(\d+)\s*(?:ცალი|cali|pieces|units)", lowered)
        asks = re.search(r"(\d+)\s*(?:კითხვ|შეკითხვ|questions)", lowered)
        raw = {
            "categories": categories, "product_types": product_types,
            "purpose": "gift" if mentions(text, ("საჩუქ", "gift", "sachuq", "sachuk")) else "",
            "budget_gel": read_money(without_shop_names(text)).budget,
            "deadline": _find_deadline(lowered, today),
            "merchant_policy": "trusted_only" if trusted else "all", "merchants": [],
            "max_items": int(count.group(1)) if count else 1, "max_purchases": 1,
            "attention_budget_per_week": int(asks.group(1)) if asks else None, "questions": [],
        }
        compiled = finalise(raw, today, self.model, text)
        if compiled.constraints:
            c = compiled.constraints
            kinds = ", ".join(PRODUCT_TYPES[t][2] for t in c.product_types) or ", ".join(
                CATEGORIES[x][0] for x in c.categories)
            compiled.summary_ka = (
                f"{kinds} — სულ არაუმეტეს {c.budget_minor / 100:g} ₾, {c.deadline}-მდე, "
                + (f"მაღაზიები: {compiled.restriction}." if compiled.restriction
                   else f"{len(c.allowed_merchants)} ნებადართული მაღაზია.")
            )
        return compiled


class FallbackCompiler:
    """If the model cannot answer, draft the limits from keywords and say so.

    Safe because a draft does nothing until the person reads and signs it.
    """

    def __init__(self, primary: Compiler, backup: Compiler) -> None:
        self.primary, self.backup = primary, backup

    async def compile(self, text: str, today: date) -> Compiled:
        try:
            return await self.primary.compile(text, today)
        except (LLMUnavailable, ValueError, TypeError, KeyError):
            draft = await self.backup.compile(text, today)
            draft.assumptions.insert(0, "მოდელი ახლა მიუწვდომელია: წესები საკვანძო სიტყვებით შედგა, გადაამოწმეთ")
            return draft


class DollarCompiler:
    """Limits are signed in lari. A budget written in dollars is converted at the TBC rate before anyone
    reads the sentence, and is never dropped: without a rate the person is asked."""

    def __init__(self, inner: Compiler, rate: Callable[[str], Awaitable[tuple[float, float]]]) -> None:
        self.inner, self.rate = inner, rate

    async def compile(self, text: str, today: date) -> Compiled:
        amounts = dollar_amounts(text)
        if not amounts:
            return await self.inner.compile(text, today)
        written = ", ".join(f"{v:g} $" for v in amounts)
        if read_money(without_shop_names(text)).budget is not None:  # they also gave lari: that is the budget
            compiled = await self.inner.compile(text, today)
            compiled.assumptions.insert(0, f"ყურადღება: ბიუჯეტად ავიღე ლარში დაწერილი თანხა, არა {written}")
            return compiled
        try:
            sell = (await self.rate("USD"))[0]
        except Exception:  # whatever went wrong with the rate service
            compiled = await self.inner.compile(text, today)
            others = [q for q in compiled.questions if not re.search(ABOUT_MONEY, q)]
            return Compiled(None, [f"რა არის მაქსიმალური ბიუჯეტი ლარებში? ({written})", *others], compiled.assumptions,
                            compiled.summary_ka, compiled.model, compiled.restriction)

        def lari(usd: float) -> float:
            return math.ceil(round(usd * sell * 100, 6)) / 100  # up to the tetri, so the same dollars always fit

        compiled = await self.inner.compile(replace_dollars(text, lambda v: f"{lari(v):.2f}", "ლარ"), today)
        compiled.assumptions[:0] = [f"{v:g} $ ≈ {lari(v):.2f} ₾ (TBC კურსით)" for v in amounts]
        compiled.usd = max(amounts)
        return compiled


def build_compiler(llm: JsonModel | None) -> Compiler:
    return OfflineCompiler() if llm is None else FallbackCompiler(ModelCompiler(llm), OfflineCompiler())
