"""In-app notifications, derived from the receipt chain so nothing can happen silently."""

from __future__ import annotations

import time
from typing import Any

from common.money import fmt
from common.shop_directory import product_name

from .db import Database
from .merchants import REGISTRY

# receipt type -> (tone, Georgian text; {item}, {shop}, {amount} are filled in)
MESSAGES = {
    "APPROVAL_REQUESTED": ("ask", "თქვენი პასუხი სჭირდება: {item} · {amount} ({shop})"),
    "PAYMENT_CAPTURED": ("good", "გადახდილია: {item} · {amount} ({shop})"),
    "PAYMENT_DECLINED": ("bad", "ბანკმა უარი თქვა: {item} · {amount}"),
    "MERCHANT_FAILED": ("bad", "{shop}-მა შეკვეთა ვერ მიიღო: {item}"),
    "EXPIRED": ("info", "პასუხის ვადა გავიდა, თანხა გათავისუფლდა: {item}"),
    "PAYMENT_UNKNOWN": ("bad", "გადახდა ბანკთან მოწმდება: {item} · {amount}"),
    "REFUNDED": ("good", "თანხა დაბრუნდა: {item}"),
    "REFUND_REQUESTED": ("info", "თანხის დაბრუნება მოთხოვნილია მაღაზიისგან: {item}"),
    "INSTALLMENT_REQUESTED": ("ask", "განვადების განაცხადი ბანკში გელოდებათ: {item} · {amount}"),
    "REFUND_REFUSED": ("bad", "{shop}-მა დაბრუნებაზე უარი თქვა: {item}"),
    "SOLANA_ABORTED": ("bad", "გადახდა არ შესრულდა, ხელი არ მოეწერა: {item} ({shop})"),
}
DELIVERY = {
    "shipped": ("info", "შეკვეთა გაიგზავნა: {item} ({shop})"),
    "delivered": ("good", "შეკვეთა ჩაბარდა: {item}"),
    "lost": ("bad", "შეკვეთა დაიკარგა: {item}. ვამოწმებ და თანხას ვაბრუნებ."),
}


class Notifier:
    def __init__(self, db: Database) -> None:
        self.db = db

    def __call__(self, kind: str, subject: str, payload: dict[str, Any]) -> None:
        p = self.db.one("SELECT * FROM proposals WHERE id = ?", (subject,))
        if p is None:
            return
        found = MESSAGES.get(kind)
        if kind == "DELIVERY_UPDATE":
            found = DELIVERY.get(payload.get("status"))
        if kind == "DECISION" and any(r["code"] == "MANIPULATION_DETECTED" for r in payload.get("reasons", [])):
            found = ("bad", "დავბლოკე საეჭვო გაყიდვა: {item} ({shop}) აგენტის მოტყუებას ცდილობდა")
        if found is None or (kind == "PAYMENT_CAPTURED" and p["signals"].get("micro")):
            return  # a one-cent API call the agent made by itself is in the history, not worth a bell
        tone, template = found
        lines = p["checkout"].get("line_items", [])
        item = ", ".join(product_name(l["product"]["brand"], l["product"]["model"]) for l in lines) or "შესყიდვა"
        shop = REGISTRY[p["merchant_id"]].name if p["merchant_id"] in REGISTRY else p["merchant_id"]
        self.db.insert(
            "notifications", ts=time.time(), kind=kind, tone=tone, proposal_id=p["id"], mandate_id=p["mandate_id"],
            text=template.format(item=item, shop=shop, amount=fmt(p["total_minor"])), seen=0,
        )
