"""Reads the money in a request. These checks apply to whatever compiled the limits,
because a misread amount becomes a signed limit."""

from __future__ import annotations

import re
from dataclasses import dataclass

_NUMBER = r"(\d+(?:[.,]\d+)?)"
_CURRENCY = r"\s*[- ]?\s*(?:ლარ|₾|gel\b|lari|laram|lar\b)"
_AMOUNT = re.compile(_NUMBER + _CURRENCY + r"|₾\s*" + _NUMBER)
_WORDED = re.compile(r"(?:up to|under|max|budget|ბიუჯეტი|biujeti)\s*:?\s*" + _NUMBER)
_NEGATIVE = re.compile(r"(?:(?<![\d\w.,])[-−–]\s*|(?:მინუს|minus)\s+)\d+(?:[.,]\d+)?" + _CURRENCY)
_RANGE = re.compile(
    _NUMBER + r"\s*(?:ლარიდან|ლარამდე-დან|-?დან|[-−–]|-?dan|to)\s*" + _NUMBER + _CURRENCY
    + r"|between\s+" + _NUMBER + r"\s+and\s+" + _NUMBER)
_TOTAL = re.compile(
    r"(?:სულ|ჯამში|ჯამურად|\bsul\b|\bjamshi\b|\btotal(?: of)?)\s*(?:ბიუჯეტი\s*)?(?:არაუმეტეს\s*)?:?\s*" + _NUMBER
    + r"|" + _NUMBER + _CURRENCY + r"\S*\s+(?:სულ|ჯამში|\bsul\b|in total)")


def _value(text: str) -> float:
    return float(text.replace(",", "."))


@dataclass
class Money:
    budget: float | None = None
    minimum: float | None = None
    mentions: tuple[float, ...] = ()  # several separate amounts, with no total said
    question: str | None = None  # why the amount cannot be taken as written


def read_money(text: str) -> Money:
    lowered = text.lower()
    if _NEGATIVE.search(lowered):
        return Money(question="თანხა უარყოფითი ვერ იქნება. რამდენ ლარამდე შეიძლება დაიხარჯოს?")
    found = [_value(next(g for g in m.groups() if g)) for m in _AMOUNT.finditer(lowered)]
    if not found:
        found = [_value(m.group(1)) for m in _WORDED.finditer(lowered)]
    if any(v == 0 for v in found):
        return Money(question="0 ₾-ით ვერაფერს ვიყიდი. რამდენ ლარამდე შეიძლება დაიხარჯოს?")
    if total := _TOTAL.search(lowered):
        return Money(budget=_value(next(g for g in total.groups() if g)))
    if span := _RANGE.search(lowered):
        low, high = sorted(_value(g) for g in span.groups() if g)
        return Money(budget=high, minimum=low)
    if len(found) > 1:
        listed = " და ".join(f"{v:g} ₾" for v in found)
        return Money(mentions=tuple(found), question=(
            f"რამდენიმე თანხა დაწერეთ ({listed}). სულ რამდენის დახარჯვა შეიძლება? "
            f"მაგალითად: „სულ {sum(found):g} ლარამდე“."))
    return Money(budget=found[0] if found else None)
