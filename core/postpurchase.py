"""After payment: delivery checks and refunds."""

from __future__ import annotations

import time
from collections import Counter
from datetime import date
from typing import Any

from common.money import fmt, to_gel, to_minor
from common.schemas import Constraints
from common.shop_directory import SHOPS
from payments.adapter import RailError, RailUnknown
from payments.solana_rail import NAME as SOLANA, usdc

from .engine import REFUND_UNCONFIRMED, Engine, EngineError
from .merchants import MerchantError

REFUNDABLE = ("CAPTURED", "PARTIALLY_REFUNDED", "REFUND_REQUESTED")


class PostPurchase:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.db, self.receipts = engine.db, engine.receipts

    async def monitor(self) -> int:
        """Follow every paid order. A lost, wrong or damaged delivery is refunded without being asked."""
        changed = 0
        for row in self.db.all("SELECT id FROM proposals WHERE status IN ('CAPTURED','PARTIALLY_REFUNDED')"
                               " AND order_id IS NOT NULL"):
            p = self.engine.proposal(row["id"])
            delivery = p["signals"].get("delivery")
            if delivery is None or delivery.get("outcome"):
                continue
            try:
                order = await self.engine.merchants.order(p["merchant_id"], p["order_id"])
            except MerchantError:
                continue
            status = order["status"]
            deadline = Constraints(**self.engine.mandates.get(p["mandate_id"])["constraints"]).deadline
            late = self.engine.today() > date.fromisoformat(deadline) and status in ("placed", "shipped")
            if status == delivery["status"] and not late:
                continue
            delivery.update(status=status)
            delivery.setdefault("at", {})[status] = time.time()
            self._remember(p["id"], delivery)
            self.receipts.append("DELIVERY_UPDATE", p["id"], {"status": status, "order_id": p["order_id"]})
            changed += 1
            if status in ("delivered", "lost") or late:
                try:
                    report = await self.check_delivery(p["id"])
                except EngineError:
                    continue  # tried again on the next round
                delivery["outcome"] = report["outcome"]
                self._remember(p["id"], delivery)
        return changed

    def _remember(self, proposal_id: str, delivery: dict[str, Any]) -> None:
        signals = self.engine.proposal(proposal_id)["signals"]
        self.db.update("proposals", proposal_id, signals={**signals, "delivery": delivery})

    async def check_delivery(self, proposal_id: str) -> dict[str, Any]:
        p = self.engine.proposal(proposal_id)
        if p["status"] not in ("CAPTURED", "PARTIALLY_REFUNDED") or not p["order_id"]:
            raise EngineError("there is no paid order to check")
        try:
            order = await self.engine.merchants.order(p["merchant_id"], p["order_id"])
        except MerchantError as exc:
            raise EngineError(f"the shop cannot be reached: {exc.code}") from exc
        constraints = Constraints(**self.engine.mandates.get(p["mandate_id"])["constraints"])
        late = self.engine.today() > date.fromisoformat(constraints.deadline)

        def summary(outcome: str, **extra: Any) -> dict[str, Any]:
            self.receipts.append("DELIVERY_CHECKED", p["id"], {"outcome": outcome, "order_status": order["status"]})
            return {"outcome": outcome, "order": order, **extra}

        if order["status"] == "lost" or (late and order["status"] in ("placed", "shipped")):
            return summary("not_delivered", refund=await self.refund(p["id"], reason="not_delivered"))
        if order["status"] != "delivered":
            return summary("in_transit")
        ordered = Counter({i["sku"]: i["quantity"] for i in order["items"]})
        delivered = Counter({i["sku"]: i["quantity"] for i in order["delivered_items"]})
        if ordered != delivered:
            # Hard evidence (the courier scan), so no human judgement is needed.
            return summary("wrong_item", refund=await self.refund(p["id"], reason="wrong_item"))
        if order["condition"] == "damaged":  # the courier's own report, so it is evidence too
            return summary("damaged", refund=await self.refund(p["id"], reason="damaged"))
        return summary("delivered_ok")

    async def refuse_refund(self, proposal_id: str, why_ka: str) -> None:
        """The merchant says no to a customer's request. Nothing moves; the reason is recorded for the customer and the bank."""
        user_id = self.engine.proposal(proposal_id)["user_id"]
        async with self.engine._locks[user_id]:
            p = self.engine.proposal(proposal_id)
            asked = p["signals"].get("refund_request")
            if p["status"] != "REFUND_REQUESTED" or not asked:
                raise EngineError("ამ შეკვეთაზე დაბრუნების მოთხოვნა არ არის")
            signals = {**p["signals"], "refund_refused": {"reason": why_ka, "at": time.time(), "amount_minor": asked["amount_minor"],
                                                          "answered": False}}
            signals.pop("refund_request")
            self.db.update("proposals", p["id"], status="PARTIALLY_REFUNDED" if p["refunded_minor"] else "CAPTURED",
                           note="refund refused", signals=signals)
            self.receipts.append("REFUND_REFUSED", p["id"], {"reason": why_ka, "merchant": p["merchant_id"]})

    async def refund(self, proposal_id: str, amount_gel: float | None = None, reason: str = "user_request",
                     units: int | None = None, why: str = "") -> dict[str, Any]:
        """``units`` is an exact USDC amount (base units), used by the merchant of a USDC shop."""
        user_id = self.engine.proposal(proposal_id)["user_id"]
        async with self.engine._locks[user_id]:
            p = self.engine.proposal(proposal_id)
            if p["status"] not in REFUNDABLE or not p["rail_payment_id"]:
                raise EngineError(f"nothing to refund: this payment is {p['status']}")
            remaining = p["total_minor"] - p["refunded_minor"]
            asked = p["signals"].get("refund_request")
            if reason == "user_request" and asked and p["status"] == "REFUND_REQUESTED":
                raise EngineError("დაბრუნების მოთხოვნა უკვე გაგზავნილია")
            if reason == "user_request" and p["signals"].get("refund_refused", {}).get("answered") is False:
                raise EngineError("მაღაზიამ ამ შესყიდვაზე უკვე უარი თქვა; ეს შემთხვევა ბანკმაც ნახა")
            if reason == "user_request" and not all(
                line["product"]["returnable"] for line in p["checkout"]["line_items"]
            ):
                raise EngineError("ეს ნივთი უკან არ ბრუნდება.")
            delivery = p["signals"].get("delivery") or {}
            delivered_at = delivery.get("at", {}).get("delivered")
            shop = SHOPS.get(p["merchant_id"])
            if reason == "user_request" and delivered_at and shop and time.time() - delivered_at > shop.return_days * 86400:
                raise EngineError(f"დაბრუნების ვადა ({shop.return_days} დღე) გავიდა.")
            amount = remaining if amount_gel is None else to_minor(amount_gel)
            if reason == "merchant" and amount_gel is None and units is None and asked:
                amount = min(asked["amount_minor"], remaining)  # exactly what the customer asked for
            if not 0 < amount <= remaining:
                raise EngineError(f"refund must be between 0 and {fmt(remaining)}")
            rail, _ = self.engine._rail_for(self.engine.mandates.get(p["mandate_id"]), p)
            if units is not None:
                if rail.name != SOLANA:
                    raise EngineError("USDC თანხა მხოლოდ Solana გადახდაზე მიეთითება")
                paid = self.engine.solana.paid(p["rail_payment_id"])
                left = paid["units"] - paid["refunded_units"]
                if units != left and not 10_000 <= units <= left:  # whatever is left may always be returned
                    raise EngineError(f"დაბრუნება 0.01-დან {usdc(left):g} USDC-მდე შეიძლება")
                amount = remaining if units == left else max(1, min(p["total_minor"] * units // paid["units"], remaining - 1))
            if "installment" in p["signals"] and amount != remaining:
                raise EngineError("განვადებით ნაყიდზე დაბრუნება მხოლოდ სრულად შეიძლება")
            by_the_shop = rail.name == SOLANA and reason == "user_request"  # a USDC merchant answers the customer
            if by_the_shop or (not rail.supports_hold and not getattr(rail, "refunds_directly", False)):
                signals = {**p["signals"], "refund_request": {"amount_minor": amount, "at": time.time(), "why": why}}
                signals.pop("refund_refused", None)
                self.db.update("proposals", p["id"], status="REFUND_REQUESTED", note=reason, signals=signals)
                self.receipts.append("REFUND_REQUESTED", p["id"], {"amount_minor": amount, "reason": reason,
                                                                  "to": p["merchant_id"], **({"why": why} if why else {})})
                return {"status": "REFUND_REQUESTED", "amount": to_gel(amount)}
            try:
                result = await (rail.refund(p["rail_payment_id"], amount, units) if units is not None
                                else rail.refund(p["rail_payment_id"], amount))
            except RailError as exc:
                raise EngineError(f"the bank refused the refund: {exc}") from exc
            except RailUnknown:
                # Never repeat a refund blindly: look it up first.
                try:
                    result = await rail.status(p["rail_payment_id"])
                except (RailError, RailUnknown) as exc:
                    self.db.update("proposals", p["id"], note=REFUND_UNCONFIRMED)  # looked up again later
                    raise EngineError("the bank is unreachable; check the status before retrying") from exc
                if result.refunded_minor < p["refunded_minor"] + amount:
                    if rail.name == SOLANA:  # it may still land: keep looking, and the signer will not send it twice
                        self.db.update("proposals", p["id"], note=REFUND_UNCONFIRMED)
                        raise EngineError("დაბრუნება ჯერ არ დადასტურებულა; ცოტა ხანში სცადეთ — ორჯერ არ გაიგზავნება") from None
                    raise EngineError("the bank did not apply the refund; you can retry") from None
            full = result.state == "refunded"
            status = "REFUNDED" if full else "PARTIALLY_REFUNDED"
            self.db.update("proposals", p["id"], status=status, refunded_minor=result.refunded_minor, note=reason)
            if full:  # a refunded purchase should not build trust
                self.db.execute("DELETE FROM history WHERE proposal_id = ?", (p["id"],))
                if p["order_id"] and reason not in ("wrong_item", "damaged"):  # that parcel already arrived
                    await self.engine._cancel_order(p, p["order_id"])
                if delivery and reason in ("user_request", "merchant"):
                    closed = "returned" if delivered_at else "cancelled"  # what happened to the parcel
                    self._remember(p["id"], {**delivery, "closed": closed})
            if rail.name == SOLANA and result.raw_status in rail.refunded:
                done, solana = rail.refunded[result.raw_status], self.engine.proposal(p["id"])["signals"]
                grant = solana.get("solana", {})
                self.db.update("proposals", p["id"], signals={**solana, "solana": {
                    **grant, "refunds": [*grant.get("refunds", []), {**done, "at": time.time()}]}})
                self.receipts.append("SOLANA_REFUNDED", p["id"], {
                    "signature": done["signature"], "amount_usdc": usdc(done["units"]),
                    "explorer": self.engine.solana.link(done["signature"])})
            signals = {k: v for k, v in self.engine.proposal(p["id"])["signals"].items() if k != "refund_request"}
            if "refund_refused" in signals:  # money did come back after all: the "no" is history (the bank still sees it)
                signals["refund_refused"] = {**signals["refund_refused"], "answered": True}
            self.db.update("proposals", p["id"], signals=signals)
            self.receipts.append("REFUNDED", p["id"], {"amount_minor": amount, "reason": reason,
                                                       "bank_status": result.raw_status})
            return {"status": status, "amount": to_gel(amount)}
