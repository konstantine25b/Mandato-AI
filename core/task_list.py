"""The customer's list of tasks: one plain status each, for display only. Nothing here decides anything.

Priority, first match wins: it needs an answer, the agent is searching, something was bought, a refund,
Mandato AI blocked it, it is over.
"""

from __future__ import annotations

import re
from typing import Any

from common.money import to_gel
from common.shop_directory import product_name, usdc_only

FINISHED_SHOWN = 3
FINISHED = ("bought", "refund", "blocked", "ended")
_BUDGET = re.compile(
    r"[,;]?\s*(?:(?:up to|under|max(?:imum)?|არაუმეტეს|მაქსიმუმ)\s+)?-?\d+(?:[.,]\d+)?\s*"
    r"(?:ლარ\S*|₾|lar(?:i|amde|ad)?\b|gel\b)(?:\s*(?:-?მდე|ფარგლებში))?", re.IGNORECASE)


def short_title(text: str) -> str:
    """The request without its budget: „ფეხბურთის ბურთი 100 ლარამდე“ is the task „ფეხბურთის ბურთი“."""
    title = re.sub(r"\s{2,}", " ", _BUDGET.sub("", text)).strip(" ,;.-")
    return title or text.strip()


def _gel(minor: int) -> str:
    """As the screens write lari: 139 ₾, 5.49 ₾."""
    return f"{to_gel(minor):,.2f}".rstrip("0").rstrip(".") + " ₾"


def _line(p: dict[str, Any]) -> str:
    items = p["checkout"].get("line_items") or []
    return product_name(items[0]["product"]["brand"], items[0]["product"]["model"]) if items else ""


def _usdc(p: dict[str, Any]) -> float | None:
    fx = p["checkout"].get("fx")
    return fx["amount_minor"] / 100 if fx and usdc_only(p["merchant_id"]) else None


def display(mandate: dict[str, Any], proposals: list[dict[str, Any]], searching: bool = False,
            too_low: bool = False) -> dict[str, Any]:
    """``proposals`` of this task. One-cent price checks are not "the purchase" and never name a task.
    ``too_low``: the agent finished and nothing fits the budget, so the person has to decide."""
    rows = sorted((p for p in proposals if not p["signals"].get("micro")), key=lambda p: p["created_at"], reverse=True)
    waiting = next((p for p in proposals if p["status"] == "AWAITING_APPROVAL"), None)
    paid = [p for p in rows if p["status"] == "CAPTURED"]
    asked_back = [p for p in rows if p["status"] == "REFUND_REQUESTED"]
    returned = [p for p in rows if p["status"] in ("REFUNDED", "PARTIALLY_REFUNDED")]
    newest = rows[0] if rows else None
    declined = (newest if mandate["status"] == "active" and not paid and newest and newest["status"] == "DECLINED"
                and "installment" not in newest["signals"] else None)

    status, pill, about, amount = "ended", "დასრულდა", None, None
    nothing_fits = too_low and not searching and not paid and mandate["status"] == "active"
    if waiting or declined or nothing_fits or mandate["status"] == "pending_signature":
        status, pill, about = "needs_answer", "გკითხავთ", waiting or declined
    elif searching and not paid:
        status, pill = "searching", "ეძებს"
    elif paid and not asked_back:
        status, about = "bought", paid[0]
        dollars = [_usdc(p) for p in paid]
        amount = (f"{sum(dollars):.2f} USDC" if all(d is not None for d in dollars)
                  else _gel(sum(p["total_minor"] - p["refunded_minor"] for p in paid)))
        pill = f"ნაყიდი · {amount}"
    elif asked_back:
        status, pill, about = "refund", "დაბრუნება: მოლოდინში", asked_back[0]
    elif returned:
        status, pill, about = "refund", "დაბრუნებული", returned[0]
    elif blocked := next((p for p in rows if p["status"] == "BLOCKED"), None):
        status, pill, about = "blocked", "დაბლოკა", blocked

    detail, price = "", ""
    if about and status != "searching":
        detail, price = _line(about), _gel(about["total_minor"])
    return {"status": status, "pill": pill, "title": short_title(mandate["user_text"]), "product": detail, "price": price}


def grouped(tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """``tasks`` newest first, each with ``id`` and ``display``. What opens by itself is never a finished one."""
    waiting = [t for t in tasks if t["display"]["status"] == "needs_answer"]
    running = [t for t in tasks if t["display"]["status"] == "searching"]
    done = [t for t in tasks if t["display"]["status"] in FINISHED]
    first = (waiting or running or [None])[0]
    return {"waiting": waiting, "running": running, "done": done[:FINISHED_SHOWN], "finished": len(done),
            "open": first and first["id"]}
