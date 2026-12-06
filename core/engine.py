"""The payment authority: the only code that can move money.

``propose`` is all the agent can reach. Approval, rejection, refunds and
reconciliation are called by the user's side or by the bank's callback.

Money safety rules:
* one lock per user serialises decisions, so two carts cannot spend the same budget;
* an unknown bank answer keeps the budget reserved until a status lookup settles it;
* everything is re-checked immediately before capture.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime
from statistics import median
from typing import Any

from common.crypto import SigningKey, canonical_json, sha256_b64url, sha256_hex
from common.money import to_gel
from common.provenance import APPROVED_BY_PERSON, decided_by
from common.schemas import AgentTrace, Checkout, Constraints, Reason
from payments.tbc_installments import TbcError, TbcInstallments, TbcUnavailable
from payments.adapter import PaymentRail, RailError, RailPayment, RailUnknown
from payments.solana_rail import NAME as SOLANA, SolanaRail, usdc
from common.shop_directory import usdc_only

from . import bounds as bank_bounds
from . import firewall, hard_limits
from . import policy as policy_store
from . import profile as profile_store
from .db import Database
from .evaluate import Evaluator
from .mandates import MandateError, MandateService
from .merchants import MerchantError, Merchants
from .receipts import ReceiptLog
from .solana import DEVNET_CAIP2, WALLET, Solana

log = logging.getLogger("mandato.engine")

# Statuses that still reserve budget and count as a purchase.
ACTIVE = ("PROCESSING", "AWAITING_APPROVAL", "CAPTURED", "UNKNOWN", "RELEASE_PENDING",
          "PARTIALLY_REFUNDED", "REFUND_REQUESTED")
# Reserved but not paid yet: a question is open, or the bank is still answering. It counts against every limit,
# and the screens say "held", not "spent".
HELD = ("AWAITING_APPROVAL", "PROCESSING", "UNKNOWN", "RELEASE_PENDING")
RATE_LIMIT = (8, 600)  # proposals per mandate per window (seconds)
FREEZE_AFTER_BLOCKS = (5, 3600)
REPEAT_WINDOW = 3600
DUPLICATE_WINDOW = 30 * 24 * 3600
FAST_APPROVAL_SECONDS = 2.0
# The person may make a one-off exception to their own limits, with their PIN.
# These are not preferences but signs that the cart or the authority is broken.
NEVER_OVERRIDABLE = frozenset(
    "TOTAL_MISMATCH LINE_MISMATCH CATEGORY_FORGED CHECKOUT_EXPIRED CART_CHANGED CART_UNVERIFIABLE "
    "DEADLINE_PASSED INSTRUMENT_NOT_ALLOWED".split()
) | profile_store.HARD_BLOCKS | frozenset(bank_bounds.BANK_BLOCKS)
SELLER_FIELDS = ("title", "description")


INSTALLMENT = {"id": "tbc_online_installment", "type": "installment",
               "description": "TBC ონლაინ განვადება (კრედიტი)", "rail": "installment", "token": ""}
INSTALLMENT_TTL = 24 * 3600  # TBC expires a pending application after a day


def _scores(signals: dict[str, Any]) -> dict[str, Any]:
    """The two scores as they stood when the payment was judged, for the receipt and AP2 ``risk_data``."""
    out: dict[str, Any] = {}
    for key in ("merchant", "customer"):
        if signals.get(f"{key}_score") is not None:
            out[f"{key}_score"] = {"score": signals[f"{key}_score"], "tier": signals[f"{key}_tier"]}
    return out


def _fx_record(fx: dict[str, Any]) -> dict[str, Any]:
    """What the receipt keeps about a conversion: amount, currency, rate, kind of rate, time."""
    return {"amount_minor": fx["amount_minor"], "currency": fx["currency"], "rate": str(fx["rate"]),
            "rate_type": fx["rate_type"], "at": fx["at"]}


REFUND_UNCONFIRMED = "refund unconfirmed"  # asked for, answer lost: reconcile must look
# what the housekeeping must look up again with the bank
UNSETTLED = (f"SELECT id FROM proposals WHERE status IN ('UNKNOWN','RELEASE_PENDING') OR note = '{REFUND_UNCONFIRMED}'"
             " OR (status = 'PROCESSING' AND updated_at < ?)")


def _layered(reasons: list[Reason]) -> list[dict[str, str]]:
    """What a receipt keeps of the reasons: each code and the layer that produced it."""
    return [{"code": r.code, "layer": r.layer} for r in reasons]


class EngineError(Exception):
    pass


class Engine:
    def __init__(
        self, *, db: Database, receipts: ReceiptLog, mandates: MandateService, merchants: Merchants,
        evaluator: Evaluator, rails: dict[str, PaymentRail], mandato_key: SigningKey, user_key: SigningKey,
        installments: TbcInstallments | None = None,
        approval_ttl: int = 900, today: Callable[[], date] = date.today, clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        self.db, self.receipts, self.mandates, self.merchants = db, receipts, mandates, merchants
        self.evaluator, self.rails = evaluator, rails
        self.mandato_key, self.user_key = mandato_key, user_key
        self.solana: Solana | None = None  # set by services when the Solana rail is switched on
        self.installments = installments
        self.approval_ttl, self.today, self.clock = approval_ttl, today, clock
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    # -- queries ----------------------------------------------------------------
    def proposal(self, proposal_id: str) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM proposals WHERE id = ?", (proposal_id,))
        if row is None:
            raise EngineError("unknown proposal")
        return row

    def usage(self, mandate_id: str, *exclude: str | None) -> hard_limits.Usage:
        marks = ",".join("?" for _ in ACTIVE)
        rows = self.db.all(
            f"SELECT id, total_minor, refunded_minor, signals_json FROM proposals WHERE mandate_id = ? AND status IN ({marks})",
            (mandate_id, *ACTIVE),
        )
        rows = [r for r in rows if r["id"] not in exclude]
        # machine payments cost money from the budget but are not "purchases" the person counted
        bought = sum(not r["signals"].get("micro") for r in rows)
        return hard_limits.Usage(sum(r["total_minor"] - r["refunded_minor"] for r in rows), bought)

    def asks_this_week(self, user_id: str) -> int:
        row = self.db.one(
            "SELECT COUNT(*) AS n FROM proposals WHERE user_id = ? AND asked = 1 AND created_at > ?",
            (user_id, time.time() - 7 * 24 * 3600),
        )
        return row["n"]

    def profile(self) -> profile_store.Profile:
        return profile_store.load(self.db)

    def machine_spent(self, field: str, value: str, since: float = 0.0) -> int:
        """Tetri of the agent's own one-cent API calls: part of every limit, but shown apart from purchases."""
        marks = ",".join("?" for _ in ACTIVE)
        rows = self.db.all(f"SELECT total_minor, refunded_minor, signals_json FROM proposals WHERE {field} = ?"
                           f" AND created_at >= ? AND status IN ({marks})", (value, since, *ACTIVE))
        return sum(r["total_minor"] - r["refunded_minor"] for r in rows if r["signals"].get("micro"))

    def held(self, field: str, value: str, since: float = 0.0) -> int:
        """Tetri of purchases still waiting, for one task or one person. Only words change: limit checks count them."""
        marks = ",".join("?" for _ in HELD)
        rows = self.db.all(f"SELECT total_minor, refunded_minor, signals_json FROM proposals WHERE {field} = ?"
                           f" AND created_at >= ? AND status IN ({marks})", (value, since, *HELD))
        return sum(r["total_minor"] - r["refunded_minor"] for r in rows if not r["signals"].get("micro"))

    def month_start(self) -> float:
        return time.mktime(self.today().replace(day=1).timetuple())

    def spent_this_month(self, user_id: str, *exclude: str | None) -> int:
        start = self.today().replace(day=1)
        since = time.mktime(start.timetuple())
        marks = ",".join("?" for _ in ACTIVE)
        rows = self.db.all(
            f"SELECT id, total_minor, refunded_minor FROM proposals WHERE user_id = ? AND created_at >= ?"
            f" AND status IN ({marks})", (user_id, since, *ACTIVE),
        )
        return sum(r["total_minor"] - r["refunded_minor"] for r in rows if r["id"] not in exclude)

    def _today_rows(self, user_id: str, exclude: tuple[str | None, ...]) -> list[dict[str, Any]]:
        since = time.mktime(self.today().timetuple())
        marks = ",".join("?" for _ in ACTIVE)
        rows = self.db.all(
            f"SELECT id, total_minor, refunded_minor FROM proposals WHERE user_id = ? AND created_at >= ?"
            f" AND status IN ({marks})", (user_id, since, *ACTIVE),
        )
        return [r for r in rows if r["id"] not in exclude]

    def standing_violations(self, user_id: str, checkout: Checkout, *exclude: str | None) -> list[Reason]:
        """The bank's bounds first, then the customer's own limits: the strictest wins."""
        today = self._today_rows(user_id, exclude)
        month = self.spent_this_month(user_id, *exclude)
        return bank_bounds.violations(checkout, self.policy(), month) + self.profile().violations(
            checkout, month, sum(r["total_minor"] - r["refunded_minor"] for r in today), len(today),
        )

    def context(self, user_id: str, constraints: Constraints, checkout: Checkout, *exclude: str | None) -> dict[str, Any]:
        """What is going on around this cart: the clock, today's spending, repeats and habits."""
        now = self.clock()
        today = self._today_rows(user_id, exclude)
        spent_today = sum(r["total_minor"] - r["refunded_minor"] for r in today) + checkout.total_minor
        monthly = self.profile().monthly_limit_gel * 100
        wanted = {(l.product.brand.lower(), l.product.model.lower()) for l in checkout.line_items}
        recent = self.db.all(
            "SELECT id, checkout_json FROM proposals WHERE user_id = ? AND created_at > ?"
            " AND status IN ('CAPTURED','PARTIALLY_REFUNDED')", (user_id, time.time() - DUPLICATE_WINDOW),
        ) if wanted else []
        duplicate = any(
            (line["product"]["brand"].lower(), line["product"]["model"].lower()) in wanted
            for row in recent if row["id"] not in exclude for line in row["checkout"].get("line_items", [])
        )
        amounts = [r["amount_minor"] for r in self.db.all(
            "SELECT amount_minor FROM history WHERE user_id = ?", (user_id,))]
        return {
            "hour": now.hour, "weekend": now.weekday() >= 5, "spent_today_gel": to_gel(spent_today),
            "purchases_today": len(today) + 1, "duplicate": duplicate,
            "budget_share_pct": round(checkout.total_minor / max(constraints.budget_minor, 1) * 100, 1),
            "month_share_pct": round(
                (self.spent_this_month(user_id, *exclude) + checkout.total_minor) / monthly * 100, 1) if monthly else None,
            "usual_ratio": round(checkout.total_minor / median(amounts), 2) if len(amounts) >= 3 else None,
        }

    def can_retry(self, p: dict[str, Any]) -> bool:
        """Whether "buy it anyway" could work at all. A button for a block nobody can lift is never shown."""
        if p["status"] not in ("BLOCKED", "DECLINED", "REJECTED", "EXPIRED", "CANCELLED", "MERCHANT_FAILED"):
            return False
        if not p["checkout"].get("line_items") or p["decided_by"] == "firewall":
            return False
        codes = {r["code"] for r in p["reasons"]}
        if codes & {"MANIPULATION_DETECTED", "GATE_SELLER_INJECTION", "SOLANA_OFF"}:
            return False
        row = self.db.one("SELECT * FROM mandates WHERE id = ?", (p["mandate_id"],))
        if row is None or row["status"] != "active":
            return False
        if self.today() > date.fromisoformat(row["constraints"]["deadline"]):
            return False
        if usdc_only(p["merchant_id"]) and (self.solana is None or not self.solana.enabled or self.rail_check(WALLET)):
            return False
        # what has become fixed since: the agent paused, the shop or category blocked, a bank limit lowered
        if any(v.code in NEVER_OVERRIDABLE for v in self.standing_violations(p["user_id"], Checkout(**p["checkout"]))):
            return False
        # a rail mismatch is lifted only by another instrument the task already has
        fits = [i for i in row["instruments"] if usdc_only(p["merchant_id"]) or i["rail"] != SOLANA]
        if not fits or not any(not self.rail_check(i) for i in fits):
            return False
        return not (codes & NEVER_OVERRIDABLE - {"INSTRUMENT_NOT_ALLOWED", "BANK_RAIL_OFF", "RAIL_OFF_BY_YOU"})

    def pin_reasons(self, p: dict[str, Any]) -> list[str]:
        """Why a quick "yes, buy it" is not enough for this payment and the PIN is needed."""
        reasons = []
        if "installment" in p["signals"]:
            reasons.append("განვადებაა (კრედიტი)")
        if p["signals"].get("user_request", {}).get("overrides"):
            reasons.append("თქვენს ლიმიტებს სცდება")
        limit = min(self.profile().no_pin_limit_gel, self.policy().bounds.max_auto_amount)
        if p["total_minor"] > limit * 100:
            reasons.append(f"თანხა {limit:g} ₾-ზე მეტია")
        s = p["signals"]
        if s.get("returnable") is False:
            reasons.append("ნივთი არ ბრუნდება")
        if (s.get("review_injection") or s.get("text_unverified") or s.get("intent") in ("weak", "none", "unavailable")
                or s.get("price") in ("far_above", "too_cheap")):
            reasons.append("Mandato AI-მ საეჭვო ნიშანი შენიშნა")
        return reasons

    def policy(self) -> policy_store.Policy:
        return policy_store.load(self.db)

    def threshold_offset(self) -> float:
        return float(self.db.setting("threshold_offset", 0.0))

    def public(self, p: dict[str, Any]) -> dict[str, Any]:
        """All the agent ever learns about a proposal. No score, no reasons."""
        out = {"proposal_id": p["id"], "decision": p["decision"], "status": p["status"],
               "receipt_hash": self.receipts.head()}
        if p["status"] == "DECLINED":
            out["decline_code"] = p["result_code"]
        if p["signals"].get("micro") and p["status"] == "CAPTURED":
            out["purchased"] = p["signals"].get("solana", {}).get("response")
        return out

    # -- which wallet or card ------------------------------------------------------
    def usable_instruments(self, mandate: dict[str, Any]) -> list[dict[str, Any]]:
        """Those whose payment rail neither the bank nor the person has switched off."""
        policy, mine = self.policy(), self.profile()
        return [i for i in mandate["instruments"] if bank_bounds.rail_off(i, policy, mine) is None]

    def rail_check(self, instrument: dict[str, Any]) -> list[Reason]:
        return bank_bounds.rail_violations(instrument, self.policy(), self.profile())

    def pick_instrument(self, mandate: dict[str, Any], merchant_id: str, wanted: str | None) -> str:
        """A USDC shop is paid from the Solana wallet if the mandate has one; a card shop never is.
        Left to choose, it takes one whose rail is on."""
        offered = sorted(mandate["instruments"], key=lambda i: bool(self.rail_check(i)))
        instruments = {i["id"]: i for i in offered}
        wallet = next((i for i, x in instruments.items() if x["rail"] == SOLANA), None)
        chosen = wanted or next(iter(instruments), "")
        if usdc_only(merchant_id):
            return wallet or chosen
        if instruments.get(chosen, {}).get("rail") == SOLANA:
            return next((i for i, x in instruments.items() if x["rail"] != SOLANA), chosen)
        return chosen

    @staticmethod
    def check_rail(merchant_id: str, instrument: dict[str, Any]) -> None:
        """Refuse a wallet at a card shop, and a card at a USDC shop, before anything is touched."""
        wallet = instrument.get("rail") == SOLANA
        if usdc_only(merchant_id) and not wallet:
            raise EngineError("ამ მაღაზიაში მხოლოდ USDC-ით (Solana საფულით) იხდით")
        if wallet and not usdc_only(merchant_id):
            raise EngineError("Solana საფულით მხოლოდ USDC მაღაზიაში იხდით: აირჩიეთ ბარათი")

    def _wallet_violations(self, usdc_shop: bool, instrument: dict[str, Any]) -> list[Reason]:
        if usdc_shop and (self.solana is None or not self.solana.enabled):
            return [Reason(code="SOLANA_OFF", impact=-1, text_ka="Solana გადახდა გამორთულია")]
        if not usdc_shop and instrument.get("rail") == SOLANA:
            return [Reason(code="INSTRUMENT_NOT_ALLOWED", impact=-1, text_ka="Solana საფულით მხოლოდ USDC მაღაზიაში იხდით")]
        return []

    # -- machine payments ------------------------------------------------------------
    def _is_micro(self, checkout: Checkout) -> bool:
        rule = self.policy().rails.solana_usdc
        return (all(l.product.product_type == "api_call" for l in checkout.line_items) and checkout.fx is not None
                and checkout.fx["amount_minor"] <= round(rule.max_payment_usd * 100)
                and self.evaluator.reputation.tier(checkout.merchant_id, self.policy()) == "trusted")

    def _micro_spent(self, field: str, value: str, since: float = 0.0) -> int:
        """US cents of machine payments already made or running, for one task or one person."""
        marks = ",".join("?" for _ in ACTIVE)
        rows = self.db.all(f"SELECT signals_json FROM proposals WHERE {field} = ? AND created_at >= ? AND status IN ({marks})",
                           (value, since, *ACTIVE))
        return sum(r["signals"].get("usd_cents", 0) for r in rows if r["signals"].get("micro"))

    async def _micro_violations(
        self, constraints: Constraints, user_id: str, mandate_id: str, checkout: Checkout, checkout_hash: str,
        exclude: str = "",
    ) -> list[Reason]:
        """The rules of a machine payment. The limits on what a *purchase* may be (kind, shop, smallest amount,
        how many) do not apply; money, time, blocks and the stop switch do."""
        usage = self.usage(mandate_id, *([exclude] if exclude else []))
        violations = await self._cart_changed(checkout, checkout_hash)
        violations += [v for v in self.standing_violations(user_id, checkout, *([exclude] if exclude else []))
                       if v.code != "CATEGORY_BLOCKED_BY_YOU"]
        violations += self.rail_check(WALLET)
        if usage.reserved_minor + checkout.total_minor > constraints.budget_minor:
            violations.append(Reason(code="BUDGET_EXCEEDED", impact=-1, text_ka="დავალების ბიუჯეტი ამოიწურა"))
        if self.today() > date.fromisoformat(constraints.deadline):
            violations.append(Reason(code="DEADLINE_PASSED", impact=-1, text_ka="დავალების ვადა გავიდა"))
        return violations

    async def _micro(
        self, record: dict[str, Any], constraints: Constraints, checkout: Checkout, checkout_hash: str, query: str,
    ) -> dict[str, Any]:
        """A one-cent API call by the agent: no question for each, but the mandate's money, the person's
        stop switch and the bank's caps all still apply."""
        user_id, mandate_id = record["user_id"], record["mandate_id"]
        cents = checkout.fx["amount_minor"]
        violations = await self._micro_violations(constraints, user_id, mandate_id, checkout, checkout_hash)
        record["signals"] = {"micro": True, "usd_cents": cents, "query": query}
        if violations:
            return self._block(record, violations)
        rule = self.policy().rails.solana_usdc
        today = time.mktime(self.today().timetuple())
        over = (self._micro_spent("mandate_id", mandate_id) + cents > round(rule.per_task_usd * 100)
                or self._micro_spent("user_id", user_id, today) + cents > round(rule.per_day_usd * 100))
        ceiling = bank_bounds.asks(self.policy(), checkout.total_minor, WALLET, cents)
        decision = "ASK" if over or ceiling else "AUTO"
        reasons = [Reason(code="MICRO_PAYMENT", impact=0, text_ka=f"მანქანური გადახდა ${cents / 100:.2f} სანდო სერვისს, ბანკის მიკრო-წესით"), *ceiling]
        if over:
            reasons.append(Reason(code="GATE_MICRO_CAP", text_ka=f"მიკრო-გადახდების ზღვარი ამოიწურა (დავალებაზე ${rule.per_task_usd:g}, დღეში ${rule.per_day_usd:g})"))
        rows = [r.model_dump() for r in reasons]
        record.update(decision=decision, score=None, stakes="low",
                      status="PROCESSING", reasons=rows, decided_by=decided_by(decision, rows, {}))
        self.db.insert("proposals", **record)
        self.receipts.append("DECISION", record["id"], {
            "mandate_id": mandate_id, "merchant": record["merchant_id"], "checkout_hash": checkout_hash,
            "total_minor": checkout.total_minor, "decision": decision, "decided_by": record["decided_by"],
            "reasons": _layered(reasons), "usd_cents": cents,
        })
        if decision == "ASK":
            self.db.update("proposals", record["id"], status="AWAITING_APPROVAL", asked=1,
                           approval_expires_at=time.time() + self.approval_ttl)
            self.receipts.append("APPROVAL_REQUESTED", record["id"], {"money": "not moved"})
        else:
            constraints_, _, mandate = self.mandates.verified(mandate_id)
            await self._complete(self.proposal(record["id"]), constraints_, mandate, approved_by="mandato")
        return self.public(self.proposal(record["id"]))

    async def _record_solana(self, p: dict[str, Any], rail: SolanaRail, signature: str) -> None:
        """The payment is on the chain: write it to the journal and anchor that entry back onto the chain."""
        out = rail.results.get(signature, {})
        grant = p["signals"].get("solana", {})
        amount = int(out.get("amount") or grant.get("units") or 0)
        entry = self.receipts.append("SOLANA_PAID", p["id"], {
            "signature": signature, "payTo": out.get("payTo"), "amount_usdc": usdc(amount), "network": DEVNET_CAIP2,
            "explorer": self.solana.link(signature)})
        memo = None
        try:
            memo = await rail.signer.anchor(p["id"], entry, signature)
            self.receipts.append("SOLANA_ANCHORED", p["id"], {"memo_signature": memo, "receipt_hash": entry,
                                                              "explorer": self.solana.link(memo)})
        except Exception as exc:  # the money moved and is recorded; only the on-chain anchor is missing
            log.warning("anchor failed for %s: %s", p["id"], exc)
            self.receipts.append("SOLANA_ANCHOR_FAILED", p["id"], {"why": str(exc)[:200]})
        signals = self.proposal(p["id"])["signals"]
        self.db.update("proposals", p["id"], signals={**signals, "solana": {
            **signals.get("solana", {}), "signature": signature, "memo": memo, "units": amount, "pay_to": out.get("payTo"),
            "response": out.get("body"), "receipt_hash": entry}})

    async def _deliver_late(self, p: dict[str, Any]) -> None:
        """The payment turned out to have gone through after all: the shop still has to get the order."""
        if p["order_id"]:
            return
        _, _, mandate = self.mandates.verified(p["mandate_id"])
        closed, _ = self.mandates.closed_mandates(
            Checkout(**p["checkout"]), p["checkout_jwt"], self._instrument(mandate, p), {}, signer=self.mandato_key)
        try:
            order = await self._order(p, closed)
        except MerchantError as exc:
            self._finish(p, "REFUND_REQUESTED", "REFUND_REQUESTED", note=f"money sent but the shop failed: {exc}")
            return
        self.db.update("proposals", p["id"], order_id=order["order_id"])
        self._keep_download(p["id"], order)

    def _record_late_refunds(self, proposal_id: str, known: list[dict[str, Any]]) -> None:
        """A refund that confirmed after we had given up waiting: write it down like any other."""
        signals = self.proposal(proposal_id)["signals"]
        grant = signals.get("solana", {})
        have = {r["signature"] for r in grant.get("refunds", [])}
        new = [{"signature": r["signature"], "units": int(r["units"]), "at": time.time()}
               for r in known if r["signature"] not in have]
        if not new:
            return
        signals = {k: v for k, v in signals.items() if k != "refund_request"}
        self.db.update("proposals", proposal_id, signals={**signals, "solana": {**grant, "refunds": [*grant.get("refunds", []), *new]}})
        for r in new:
            self.receipts.append("SOLANA_REFUNDED", proposal_id, {
                "signature": r["signature"], "amount_usdc": r["units"] / 1_000_000, "explorer": self.solana.link(r["signature"])})

    def _keep_download(self, proposal_id: str, order: dict[str, Any]) -> None:
        if order.get("digital"):
            self.db.update("proposals", proposal_id,
                           signals={**self.proposal(proposal_id)["signals"], "digital": order["digital"]})

    # -- propose ------------------------------------------------------------------
    async def propose(
        self, mandate_id: str, merchant_id: str, checkout_jwt: str, instrument_id: str | None = None,
        trace: AgentTrace | None = None, justification: str = "", x402: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            user_id = self.mandates.get(mandate_id)["user_id"]
        except MandateError:
            return {"decision": "BLOCK", "status": "MANDATE_NOT_ACTIVE", "proposal_id": None}
        async with self._locks[user_id]:
            return await self._propose(mandate_id, merchant_id, checkout_jwt, instrument_id, trace, justification, x402 or {})

    async def _propose(
        self, mandate_id: str, merchant_id: str, token: str, instrument_id: str | None,
        trace: AgentTrace | None, justification: str, x402: dict[str, Any],
    ) -> dict[str, Any]:
        try:
            constraints, user_text, mandate = self.mandates.verified(mandate_id)
        except MandateError as exc:
            self.receipts.append("PROPOSAL_REFUSED", mandate_id, {"why": str(exc), "merchant": merchant_id})
            return {"decision": "BLOCK", "status": "MANDATE_NOT_ACTIVE", "proposal_id": None}
        instruments = {i["id"]: i for i in mandate["instruments"]}
        instrument_id = self.pick_instrument(mandate, merchant_id, instrument_id)
        checkout_hash = sha256_b64url(token)
        now = time.time()

        # The same signed checkout gets the same answer: no double charge, no re-rolling.
        # Blocks by a hard limit are re-checked, because their cause may have passed.
        for old in self.db.all(
            "SELECT * FROM proposals WHERE mandate_id = ? AND merchant_id = ? AND checkout_hash = ?"
            " ORDER BY created_at DESC", (mandate_id, merchant_id, checkout_hash),
        ):
            same_try = old["instrument_id"] == instrument_id and (
                old["status"] in ("DECLINED", "REJECTED") or (old["status"] == "BLOCKED" and old["score"] is not None)
            )
            if old["status"] in ACTIVE or same_try:
                return self.public(old)

        blank = {"id": f"pr_{secrets.token_hex(6)}", "mandate_id": mandate_id, "user_id": mandate["user_id"],
                 "merchant_id": merchant_id[:40], "checkout_hash": checkout_hash, "cart_key": "",
                 "checkout_jwt": token[:20000], "checkout": {}, "total_minor": 0, "instrument_id": instrument_id[:40],
                 "justification": justification[:2000], "trace": (trace or AgentTrace()).model_dump(),
                 "created_at": now, "updated_at": now}

        recent = self.db.all(
            "SELECT status, created_at FROM proposals WHERE mandate_id = ? AND created_at > ?",
            (mandate_id, now - FREEZE_AFTER_BLOCKS[1]),
        )
        if sum(r["created_at"] > now - RATE_LIMIT[1] for r in recent) >= RATE_LIMIT[0]:
            return self._block(blank, [Reason(code="RATE_LIMITED", impact=-1, text_ka="ძალიან ბევრი მცდელობა მოკლე დროში")])

        marks = ",".join("?" for _ in ACTIVE)
        if self.db.one(  # one signed checkout is one order, so it can be paid under one mandate only
            f"SELECT id FROM proposals WHERE checkout_hash = ? AND status IN ({marks})", (checkout_hash, *ACTIVE)
        ):
            return self._block(blank, [Reason(code="CHECKOUT_ALREADY_USED", impact=-1,
                                              text_ka="ეს კალათა უკვე გამოყენებულია")])

        try:
            checkout = await self.merchants.verify_checkout(merchant_id, token)
        except MerchantError as exc:
            return self._block(blank, [Reason(code=exc.code, impact=-1, detail=exc.detail,
                                              text_ka="კალათის ხელმოწერა ვერ დადასტურდა")])
        cart_key = sha256_hex(canonical_json(
            [merchant_id, sorted([l.sku, l.quantity, l.unit_price_minor] for l in checkout.line_items)]
        ))
        blank.update(cart_key=cart_key, checkout=checkout.model_dump(), total_minor=checkout.total_minor)
        usdc_shop = usdc_only(merchant_id)
        paid_with = instruments.get(instrument_id, {})
        if usdc_shop and self.solana and paid_with.get("rail") == SOLANA and self._is_micro(checkout):
            return await self._micro(blank, constraints, checkout, checkout_hash, str(x402.get("query", ""))[:200])

        # A new checkout for a cart that was just scored and blocked is still blocked.
        repeat = self.db.one(
            "SELECT * FROM proposals WHERE mandate_id = ? AND cart_key = ? AND status = 'BLOCKED'"
            " AND score IS NOT NULL AND created_at > ?", (mandate_id, cart_key, now - REPEAT_WINDOW),
        )
        if repeat:
            return self._block(blank, [Reason(code="REPEATED_BLOCKED_CART", impact=-1, detail=repeat["id"],
                                              text_ka="ეს კალათა უკვე დაიბლოკა")])

        usage = self.usage(mandate_id)
        violations = hard_limits.check(
            constraints, checkout, usage, today=self.today(), now=now,
            instrument_id=instrument_id, allowed_instruments=list(instruments),
        )
        violations += await self._cart_changed(checkout, checkout_hash)
        mine = self.profile()
        violations += self.standing_violations(mandate["user_id"], checkout)
        violations += self._wallet_violations(usdc_shop, paid_with)
        paying = WALLET if usdc_shop else paid_with  # a USDC shop is only ever paid from the wallet
        violations += self.rail_check(paying)
        if violations:
            # Still report manipulation in a refused cart, so the attempt is visible.
            findings, _ = await self.evaluator.scan_cart(checkout, classify=False)
            if any(firewall.has_injection(items) for report in findings.values() for items in report.values()):
                violations.append(Reason(code="MANIPULATION_DETECTED", impact=-1,
                                         text_ka="აღწერაში აგენტისთვის დაწერილი ინსტრუქციაა"))
                blank["signals"] = {"findings": findings}
            result = self._block(blank, violations)
            self._maybe_freeze(mandate_id, recent)
            return result

        evaluation = await self.evaluator.evaluate(
            user_id=mandate["user_id"], user_text=user_text, constraints=constraints, checkout=checkout,
            trace=trace, remaining_budget_minor=constraints.budget_minor - usage.reserved_minor,
            threshold_offset=self.threshold_offset(), policy=self.policy(),
            context=self.context(mandate["user_id"], constraints, checkout),
        )
        score = evaluation.result
        decision, reasons = score.decision, list(score.reasons)
        suggesting = constraints.autonomy == "suggest"
        if (decision == "ASK" and score.stakes == "low" and not suggesting
                and self.asks_this_week(mandate["user_id"]) >= constraints.attention_budget_per_week):
            decision = "BLOCK"
            reasons.append(Reason(code="ATTENTION_BUDGET_EXHAUSTED",
                                  text_ka="კვირის კითხვების ლიმიტი ამოიწურა; ნახეთ კვირის შეჯამება"))
        decision, extra = self.personal_gates(mine, constraints, decision, score.signals, checkout.total_minor)
        reasons += extra
        if usdc_shop and paid_with.get("rail") != SOLANA and decision != "BLOCK":
            decision = "ASK"
            reasons.append(Reason(code="GATE_NEEDS_SOLANA", text_ka="ამ მაღაზიაში მხოლოდ USDC-ით გადახდაა შესაძლებელი"))
        cents = checkout.fx["amount_minor"] if usdc_shop and checkout.fx else None
        if decision != "BLOCK" and (bank_asks := bank_bounds.asks(self.policy(), checkout.total_minor, paying, cents)):
            decision = "ASK"
            reasons += bank_asks
        no_address = not mine.delivery_address and not usdc_shop  # a download needs no address
        if no_address and decision != "BLOCK":
            decision = "ASK"
            reasons.append(Reason(code="GATE_NEEDS_ADDRESS", text_ka="მიწოდების მისამართი ჯერ არ გაქვთ მითითებული"))
        only_address = no_address and score.decision == "AUTO" and len(extra) == 0
        risk_question = decision == "ASK" and not suggesting and not only_address

        record = {
            **blank, "decision": decision, "score": score.score, "stakes": score.stakes,
            "status": "BLOCKED" if decision == "BLOCK" else "PROCESSING",
            "reasons": [r.model_dump() for r in reasons],
            "signals": {**score.signals, **({"payment_required": x402["required"]} if x402.get("required") else {}),
                        "thresholds": score.thresholds, "findings": evaluation.findings,
                        "score": score.score, "tradeoff": evaluation.tradeoff,
                        # asked only because of suggest mode or a missing address: nothing looked doubtful
                        "only_suggestion": score.decision == "AUTO" and (suggesting or only_address)},
            "auditor": evaluation.verdict.to_dict(), "alternatives": evaluation.alternatives,
        }
        record["decided_by"] = decided_by(decision, record["reasons"], record["signals"])
        self.db.insert("proposals", **record)
        self.receipts.append("DECISION", record["id"], {
            "mandate_id": mandate_id, "merchant": merchant_id, "checkout_hash": checkout_hash,
            "total_minor": checkout.total_minor, "items": [{"sku": l.sku, "qty": l.quantity} for l in checkout.line_items],
            "decision": decision, "decided_by": record["decided_by"], "score": score.score, "stakes": score.stakes,
            "reasons": _layered(reasons), "alternatives": evaluation.alternatives, **_scores(score.signals),
            "auditor_model": evaluation.verdict.model, "agent_justification": justification[:500],
            **({"fx": _fx_record(checkout.fx)} if checkout.fx else {}),
        })
        if decision == "BLOCK":
            self._maybe_freeze(mandate_id, recent)
            return self.public(self.proposal(record["id"]))

        p = self.proposal(record["id"])
        rail, token_ = self._rail_for(mandate, p)
        if rail.supports_hold:
            held = await self._hold(p, rail, token_)
            if held is None:
                return self.public(self.proposal(p["id"]))
            p = self.proposal(p["id"])

        if decision == "ASK":
            self.db.update("proposals", p["id"], status="AWAITING_APPROVAL", asked=int(risk_question),
                           approval_expires_at=time.time() + self.approval_ttl)
            self.receipts.append("APPROVAL_REQUESTED", p["id"], {"money": "held" if rail.supports_hold else "not moved"})
        else:
            await self._complete(p, constraints, mandate, approved_by="mandato")
        return self.public(self.proposal(p["id"]))

    @staticmethod
    def personal_gates(
        mine: profile_store.Profile, constraints: Constraints, decision: str, signals: dict[str, Any], total_minor: int
    ) -> tuple[str, list[Reason]]:
        """The person's own "always ask me" choices. They only turn AUTO into ASK."""
        if decision == "BLOCK":
            return decision, []
        gates = mine.asks(signals.get("facts", {}), total_minor)
        if constraints.autonomy == "suggest":
            gates.append(Reason(code="GATE_SUGGEST_FIRST", text_ka="თქვენ ითხოვეთ: ჯერ შემომთავაზე"))
        return ("ASK" if gates else decision), gates  # AUTO stays AUTO only with no gate

    def _block(self, record: dict[str, Any], reasons: list[Reason]) -> dict[str, Any]:
        rows = [r.model_dump() for r in reasons]
        layer = decided_by("BLOCK", rows, record.get("signals", {}))
        self.db.insert("proposals", **record, decision="BLOCK", status="BLOCKED", reasons=rows, decided_by=layer)
        self.receipts.append("DECISION", record["id"], {
            "mandate_id": record["mandate_id"], "merchant": record["merchant_id"],
            "checkout_hash": record["checkout_hash"], "total_minor": record["total_minor"],
            "decision": "BLOCK", "decided_by": layer, "reasons": _layered(reasons),
        })
        return self.public(self.proposal(record["id"]))

    def _maybe_freeze(self, mandate_id: str, recent: list[dict[str, Any]]) -> None:
        blocks = sum(r["status"] == "BLOCKED" for r in recent) + 1
        if blocks >= FREEZE_AFTER_BLOCKS[0]:
            self.mandates.set_status(mandate_id, "frozen", f"{blocks} blocked proposals in an hour")

    async def _cart_changed(self, checkout: Checkout, checkout_hash: str) -> list[Reason]:
        try:
            state = await self.merchants.checkout_state(checkout.merchant_id, checkout.checkout_id)
        except MerchantError as exc:
            return [Reason(code="CART_UNVERIFIABLE", impact=-1, detail=exc.code, text_ka="კალათის შემოწმება ვერ მოხერხდა")]
        if not state.get("valid") or state.get("checkout_hash") != checkout_hash:
            return [Reason(code="CART_CHANGED", impact=-1, detail=str(state.get("problem")),
                           text_ka="კალათა შეიცვალა ხელმოწერის შემდეგ")]
        return []

    # -- the person picks an item themselves ----------------------------------------
    async def request_user_purchase(self, mandate_id: str, merchant_id: str, items: list[dict[str, Any]]) -> dict[str, Any]:
        """"Buy this anyway." Only the user's screen can call it, and nothing is paid
        until the bank app confirms with the PIN. Broken carts and manipulative
        sellers stay refused; the person's own limits can be overridden once.
        """
        user_id = self.mandates.get(mandate_id)["user_id"]
        async with self._locks[user_id]:
            try:
                constraints, user_text, mandate = self.mandates.verified(mandate_id)
            except MandateError as exc:
                raise EngineError(f"ეს მანდატი აღარ მუშაობს ({exc}). შექმენით ახალი.") from exc
            token = await self.merchants.create_checkout(merchant_id, items)
            checkout = await self.merchants.verify_checkout(merchant_id, token)
            cart_key = sha256_hex(canonical_json(
                [merchant_id, sorted([l.sku, l.quantity, l.unit_price_minor] for l in checkout.line_items)]
            ))
            waiting = self.db.one(
                "SELECT * FROM proposals WHERE mandate_id = ? AND cart_key = ? AND status = 'AWAITING_APPROVAL'",
                (mandate_id, cart_key),
            )
            if waiting:
                return waiting
            others = self.db.all(
                "SELECT * FROM proposals WHERE mandate_id = ? AND status = 'AWAITING_APPROVAL'", (mandate_id,))
            replaced = [o["id"] for o in others]
            usage = self.usage(mandate_id, *replaced)
            instrument_id = self.pick_instrument(mandate, merchant_id, None)
            picked = next((i for i in mandate["instruments"] if i["id"] == instrument_id), {})
            if picked.get("rail") == SOLANA and not usdc_only(merchant_id):
                raise EngineError("ეს ნებართვა მხოლოდ Solana საფულეს ფარავს: ბარათის მაღაზიისთვის შექმენით ახალი დავალება")
            mine = self.profile()
            violations = await self._violations(constraints, mandate, checkout, sha256_b64url(token), usage, instrument_id)
            violations += self.standing_violations(user_id, checkout, *replaced)
            violations += self.rail_check(WALLET if usdc_only(merchant_id) else picked)
            broken = [v for v in violations if v.code in NEVER_OVERRIDABLE]
            if broken:
                raise EngineError(f"ამის ყიდვა შეუძლებელია: {broken[0].text_ka}")
            evaluation = await self.evaluator.evaluate(
                user_id=user_id, user_text=user_text, constraints=constraints, checkout=checkout,
                trace=AgentTrace(read_untrusted_text=False),
                remaining_budget_minor=constraints.budget_minor - usage.reserved_minor,
                threshold_offset=self.threshold_offset(), policy=self.policy(),
                context=self.context(user_id, constraints, checkout, *replaced),
            )
            if self._seller_manipulates(evaluation.findings):
                raise EngineError("ამ გამყიდველის აღწერაში აგენტისთვის დაწერილი ინსტრუქციაა, "
                                  "ამიტომ Mandato AI აქედან ყიდვას არ უშვებს.")
            for other in others:  # choosing this one releases whatever was waiting for an answer
                rail, _ = self._rail_for(mandate, other)
                await self._release(other, rail, "CANCELLED", "replaced by your choice")
            if not mine.delivery_address and not usdc_only(merchant_id):
                violations_note = [Reason(code="GATE_NEEDS_ADDRESS", text_ka="მიწოდების მისამართი ჯერ არ გაქვთ მითითებული")]
            else:
                violations_note = []
            if usdc_only(merchant_id):
                if self.solana is None or not self.solana.enabled:
                    raise EngineError("Solana გადახდა გამორთულია")
                if not any(i["rail"] == SOLANA for i in mandate["instruments"]):
                    violations_note.append(Reason(code="GATE_NEEDS_SOLANA", text_ka="ამ მაღაზიაში მხოლოდ USDC-ით გადახდაა შესაძლებელი"))
            reasons = [Reason(code="USER_REQUEST", text_ka="ეს ნივთი თქვენ აირჩიეთ"), *violations_note, *violations,
                       *(r for r in evaluation.result.reasons
                         if r.impact != 0 or r.code.startswith("GATE_RULE_"))]
            record = {
                "id": f"pr_{secrets.token_hex(6)}", "mandate_id": mandate_id, "user_id": user_id,
                "merchant_id": merchant_id, "checkout_hash": sha256_b64url(token), "cart_key": cart_key,
                "checkout_jwt": token, "checkout": checkout.model_dump(), "total_minor": checkout.total_minor,
                "instrument_id": instrument_id, "decision": "ASK", "score": evaluation.result.score,
                "stakes": evaluation.result.stakes, "status": "AWAITING_APPROVAL",
                "reasons": [r.model_dump() for r in reasons],
                "signals": {**evaluation.result.signals, "findings": evaluation.findings,
                            "score": evaluation.result.score, "tradeoff": evaluation.tradeoff,
                            "thresholds": evaluation.result.thresholds,
                            "user_request": {"overrides": [v.code for v in violations]}},
                "auditor": evaluation.verdict.to_dict(), "alternatives": evaluation.alternatives,
                "approval_expires_at": time.time() + self.approval_ttl,
                "created_at": time.time(), "updated_at": time.time(),
            }
            record["decided_by"] = "user_limit"  # the person chose it, lifting their own limits where listed
            self.db.insert("proposals", **record)
            self.receipts.append("USER_REQUESTED", record["id"], {
                "reasons": _layered(reasons), "decided_by": record["decided_by"],
                "mandate_id": mandate_id, "merchant": merchant_id, "total_minor": checkout.total_minor,
                "overrides": [v.code for v in violations], "score": evaluation.result.score,
                **_scores(evaluation.result.signals),
                **({"fx": _fx_record(checkout.fx)} if checkout.fx else {}),
            })
            return self.proposal(record["id"])

    async def _violations(
        self, constraints: Constraints, mandate: dict[str, Any], checkout: Checkout, checkout_hash: str,
        usage: hard_limits.Usage, instrument_id: str,
    ) -> list[Reason]:
        found = hard_limits.check(
            constraints, checkout, usage, today=self.today(), now=time.time(), instrument_id=instrument_id,
            allowed_instruments=[i["id"] for i in mandate["instruments"]] + [instrument_id],
        )
        return found + await self._cart_changed(checkout, checkout_hash)

    @staticmethod
    def _seller_manipulates(findings: dict[str, Any]) -> bool:
        return any(firewall.has_injection(items) for report in findings.values()
                   for field, items in report.items() if field in SELLER_FIELDS)

    # -- buying on credit ------------------------------------------------------------
    def installment_blocker(self, p: dict[str, Any]) -> str | None:
        """Why this purchase cannot be offered on installments. None = it can."""
        mine = self.profile()
        if not self.policy().rails.installments.enabled:
            return "ბანკის წესით განვადება გამორთულია"
        if not mine.installments_allowed:
            return "განვადება თქვენს წესებში გამორთულია"
        if p["total_minor"] > mine.installment_max_gel * 100:
            return f"თანხა განვადების ზღვარს ({mine.installment_max_gel:g} ₾) აჭარბებს"
        if p["checkout"].get("fx"):
            return "უცხოურ მაღაზიაში განვადება არ არის"
        return None

    def offers_installment(self, p: dict[str, Any]) -> bool:
        waiting = p["status"] == "AWAITING_APPROVAL" and "installment" not in p["signals"]
        short = p["status"] == "DECLINED" and p["result_code"] == "decline_not_sufficient_funds"
        return (waiting or short) and self.installment_blocker(p) is None

    async def request_installment(self, proposal_id: str) -> dict[str, Any]:
        """Only the person's screen asks for this. It opens a TBC application and spends
        nothing: the loan still needs the bank approval with the PIN."""
        p = self.proposal(proposal_id)
        if not self.offers_installment(p):
            raise EngineError(self.installment_blocker(p) or "ამ შესყიდვაზე განვადება ვეღარ გაფორმდება")
        if p["status"] == "DECLINED":  # a fresh signed cart, judged again like any choice of the person's
            items = [{"sku": l["sku"], "quantity": l["quantity"]} for l in p["checkout"]["line_items"]]
            p = await self.request_user_purchase(p["mandate_id"], p["merchant_id"], items)
        user_id = p["user_id"]
        async with self._locks[user_id]:
            p = self.proposal(p["id"])
            if p["status"] != "AWAITING_APPROVAL" or "installment" in p["signals"]:
                raise EngineError("ამ შესყიდვაზე განვადება ვეღარ გაფორმდება")
            if reason := self.installment_blocker(p):
                raise EngineError(reason)
            mandate = self.mandates.get(p["mandate_id"])
            checkout = Checkout(**p["checkout"])
            products = [{"name": f"{l.product.brand} {l.product.model}"[:200], "price": to_gel(l.unit_price_minor),
                         "quantity": l.quantity} for l in checkout.line_items]
            if checkout.shipping_minor:
                products.append({"name": "მიწოდება", "price": to_gel(checkout.shipping_minor), "quantity": 1})
            try:
                application = await self.installments.create(checkout.total_minor, products, p["id"])
            except (TbcError, TbcUnavailable) as exc:
                raise EngineError(f"განვადების განაცხადი ვერ შეიქმნა: {exc}") from exc
            if p["rail_payment_id"]:  # the card hold is no longer needed
                rail, _ = self._rail_for(mandate, p)
                if not await self._hold_is_gone(rail, p["rail_payment_id"]):
                    await self._drop_application(application.session_id)
                    # let the ordinary release path finish, and retry, whatever the bank did
                    await self._release(p, rail, "CANCELLED", "card hold could not be moved to an installment")
                    raise EngineError("ბარათზე დაკავებული თანხა ვერ გათავისუფლდა, განვადება არ გაიხსნა")
                self.receipts.append("HOLD_RELEASED", p["id"], {"pay_id": p["rail_payment_id"], "status": "to installment"})
            signals = {**p["signals"], "installment": {
                "session_id": application.session_id, "redirect_url": application.redirect_url,
                "requested_at": time.time(), "months": None}}
            reasons = [*p["reasons"], Reason(
                code="GATE_INSTALLMENT", text_ka="განვადება კრედიტია: მხოლოდ თქვენი დასტურით და PIN-ით").model_dump()]
            self.db.update("proposals", p["id"], signals=signals, reasons=reasons, decision="ASK", decided_by="user_limit",
                           instrument_id=INSTALLMENT["id"], rail_payment_id=application.session_id,
                           approval_expires_at=time.time() + INSTALLMENT_TTL)
            self.receipts.append("INSTALLMENT_REQUESTED", p["id"], {
                "decided_by": "user_limit", "reasons": _layered([Reason(**r) for r in reasons]),
                "instrument": INSTALLMENT["id"], "session_id": application.session_id,
                "amount_minor": p["total_minor"]})
            return self.proposal(p["id"])

    @staticmethod
    async def _hold_is_gone(rail: PaymentRail, pay_id: str) -> bool:
        """Cancel, and if the answer is doubtful ask the bank what actually happened."""
        try:
            result = await rail.cancel(pay_id)
        except (RailError, RailUnknown):
            try:
                result = await rail.status(pay_id)
            except (RailError, RailUnknown):
                return False
        return result.state in ("cancelled", "expired", "declined")

    async def _drop_application(self, session_id: str) -> None:
        try:
            await self.installments.cancel(session_id)
        except (TbcError, TbcUnavailable):
            log.warning("installment application %s could not be cancelled", session_id)

    async def poll_installments(self) -> None:
        """The way TBC tells a merchant: ask for the status. Approved applications are confirmed,
        closed ones released. (The mock bank screen calls resolve directly.)"""
        for p in self.db.all("SELECT * FROM proposals WHERE status = 'AWAITING_APPROVAL' AND instrument_id = ?",
                             (INSTALLMENT["id"],)):
            try:
                now = await self.installments.status(p["rail_payment_id"])
                if now.status_id == 5:
                    await self.resolve(p["id"], True, method="tbc")
                elif now.status_id in (3, 4, 6, 7):
                    async with self._locks[p["user_id"]]:
                        fresh = self.proposal(p["id"])
                        if fresh["status"] == "AWAITING_APPROVAL":
                            self._finish(fresh, "EXPIRED" if now.status_id == 3 else "REJECTED",
                                         "INSTALLMENT_CLOSED", note=now.description)
            except (TbcError, TbcUnavailable, EngineError) as exc:
                log.info("installment %s not settled yet: %s", p["id"], exc)

    # -- money --------------------------------------------------------------------
    def _instrument(self, mandate: dict[str, Any], p: dict[str, Any]) -> dict[str, Any]:
        if usdc_only(p["merchant_id"]):  # never a card: the saved wallet, or the one chosen in the bank app
            saved = next((i for i in mandate["instruments"] if i["rail"] == SOLANA), None)
            return p["signals"].get("solana_instrument") or saved or {**WALLET, "id": p["instrument_id"]}
        if "installment" in p["signals"]:
            return {**INSTALLMENT, "token": p["signals"]["installment"]["session_id"]}
        chosen = p["signals"].get("user_request", {}).get("instrument")
        if chosen and chosen["id"] == p["instrument_id"]:
            return chosen
        return next(i for i in mandate["instruments"] if i["id"] == p["instrument_id"])

    def _rail_for(self, mandate: dict[str, Any], p: dict[str, Any]) -> tuple[PaymentRail, str]:
        instrument = self._instrument(mandate, p)
        return self.rails[instrument["rail"]], instrument["token"]

    def _finish(self, p: dict[str, Any], status: str, kind: str, **extra: Any) -> None:
        values = {k: v for k, v in extra.items() if k in ("result_code", "note", "order_id", "rail_payment_id")}
        self.db.update("proposals", p["id"], status=status, **values)
        self.receipts.append(kind, p["id"], {"status": status, **extra})

    async def _hold(self, p: dict[str, Any], rail: PaymentRail, token: str) -> RailPayment | None:
        try:
            result = await rail.authorise(token, p["total_minor"], p["id"])
        except RailUnknown as exc:
            self._finish(p, "UNKNOWN", "PAYMENT_UNKNOWN", note=f"hold outcome unknown: {exc}")
            return None
        except RailError as exc:
            self._finish(p, "FAILED", "PAYMENT_ERROR", note=str(exc))
            return None
        if result.state != "held":
            self._finish(p, "DECLINED", "PAYMENT_DECLINED", result_code=result.result_code or result.raw_status)
            return None
        self.db.update("proposals", p["id"], rail_payment_id=result.rail_payment_id)
        self.receipts.append("PAYMENT_HELD", p["id"], {"rail": rail.name, "pay_id": result.rail_payment_id,
                                                       "amount_minor": result.amount_minor, "status": result.raw_status})
        return result

    async def _release(self, p: dict[str, Any], rail: PaymentRail, final_status: str, why: str) -> None:
        """Cancel a hold (if any) and move the proposal to ``final_status``."""
        if p["rail_payment_id"] and rail.supports_hold:
            try:
                released = await rail.cancel(p["rail_payment_id"])
            except RailUnknown:
                self._finish(p, "RELEASE_PENDING", "RELEASE_PENDING", note=f"{final_status}|{why}")
                return
            except RailError:
                try:
                    released = await rail.status(p["rail_payment_id"])
                except (RailError, RailUnknown):
                    self._finish(p, "RELEASE_PENDING", "RELEASE_PENDING", note=f"{final_status}|{why}")
                    return
            if released.state not in ("cancelled", "expired", "declined"):
                self._finish(p, "UNKNOWN", "PAYMENT_UNKNOWN", note=f"release failed, bank says {released.raw_status}")
                return
            self.receipts.append("HOLD_RELEASED", p["id"], {"pay_id": p["rail_payment_id"], "status": released.raw_status})
        self._finish(p, final_status, final_status, note=why)

    async def _order(self, p: dict[str, Any], mandate_jwt: str) -> dict[str, Any]:
        address = self.profile().delivery_address
        try:
            return await self.merchants.place_order(p["merchant_id"], mandate_jwt, p["id"], address)
        except MerchantError as exc:
            if exc.code != "MERCHANT_UNREACHABLE":
                raise
            # Orders are idempotent per checkout, so one retry is safe.
            return await self.merchants.place_order(p["merchant_id"], mandate_jwt, p["id"], address)

    async def _cancel_order(self, p: dict[str, Any], order_id: str) -> None:
        try:
            await self.merchants.cancel_order(p["merchant_id"], order_id)
        except MerchantError as exc:
            self.receipts.append("ORDER_CANCEL_FAILED", p["id"], {"order_id": order_id, "why": str(exc)})

    async def _complete(
        self, p: dict[str, Any], constraints: Constraints, mandate: dict[str, Any], *, approved_by: str
    ) -> None:
        rail, token = self._rail_for(mandate, p)
        checkout = Checkout(**p["checkout"])
        if self.profile().paused:  # or paused the agent
            await self._release(p, rail, "CANCELLED", "AGENT_PAUSED")
            return
        if not self.profile().delivery_address and not usdc_only(p["merchant_id"]):  # nowhere to send it: no order, no charge
            await self._release(p, rail, "CANCELLED", "ADDRESS_MISSING")
            return
        try:  # the user may have revoked the mandate while we were deciding
            self.mandates.verified(p["mandate_id"])
        except MandateError as exc:
            await self._release(p, rail, "CANCELLED", str(exc))
            return
        changed = await self._cart_changed(checkout, p["checkout_hash"])
        if changed:  # say why: the person had just said yes
            signals = self.proposal(p["id"])["signals"]
            self.db.update("proposals", p["id"], signals={**signals, "stopped_ka": changed[0].text_ka})
            await self._release(p, rail, "CANCELLED", changed[0].code)
            return
        instrument = self._instrument(mandate, p)
        if off := self.rail_check(instrument):  # switched off while the question was open
            signals = self.proposal(p["id"])["signals"]
            self.db.update("proposals", p["id"], signals={**signals, "stopped_ka": off[0].text_ka})
            await self._release(p, rail, "CANCELLED", off[0].code)
            return
        if approved_by == "user":  # from here on the record says who really decided
            self.db.update("proposals", p["id"], decided_by=APPROVED_BY_PERSON)
            p = {**p, "decided_by": APPROVED_BY_PERSON}
        checkout_mandate, payment_mandate = self.mandates.closed_mandates(
            checkout, p["checkout_jwt"], instrument,
            {"decision": p["decision"], "decided_by": p["decided_by"], "score": p["score"], "stakes": p["stakes"],
             "approved_by": approved_by,
             "reason_codes": [r["code"] for r in p["reasons"]], **_scores(p["signals"]), **self._risk_extras(p)},
            signer=self.user_key if approved_by == "user" else self.mandato_key,
        )
        # The merchant trusts Mandato AI's key, so the checkout mandate is always countersigned by Mandato AI.
        if approved_by == "user":
            checkout_mandate, _ = self.mandates.closed_mandates(
                checkout, p["checkout_jwt"], instrument, {}, signer=self.mandato_key
            )
        self.receipts.append("CLOSED_MANDATE", p["id"], {"approved_by": approved_by, "payment_mandate": payment_mandate})

        if rail.supports_hold:
            try:
                order = await self._order(p, checkout_mandate)
            except MerchantError as exc:
                await self._release(p, rail, "MERCHANT_FAILED", str(exc))
                return
            self.db.update("proposals", p["id"], order_id=order["order_id"])
            captured = await self._capture(p, rail)
            if captured is None:
                await self._cancel_order(p, order["order_id"])
                return
        else:
            try:
                paid = await rail.authorise(token, p["total_minor"], p["id"])
            except RailUnknown:
                try:  # the same reference cannot pay twice on this rail
                    paid = await rail.authorise(token, p["total_minor"], p["id"])
                except (RailUnknown, RailError) as exc:
                    self._finish(p, "UNKNOWN", "PAYMENT_UNKNOWN", note=str(exc))
                    return
            except RailError as exc:
                if rail.name == SOLANA:
                    signals = self.proposal(p["id"])["signals"]
                    self.db.update("proposals", p["id"], signals={**signals, "stopped_ka": str(exc)})
                    self.receipts.append("SOLANA_ABORTED", p["id"], {"reason": str(exc),
                                                                     "advertised": signals.get("solana", {}).get("advertised")})
                self._finish(p, "FAILED", "PAYMENT_ERROR", note=str(exc))
                return
            if paid.state != "captured":
                self._finish(p, "DECLINED", "PAYMENT_DECLINED", result_code=paid.result_code or paid.raw_status)
                return
            self.db.update("proposals", p["id"], rail_payment_id=paid.rail_payment_id)
            if rail.name == SOLANA:
                await self._record_solana(self.proposal(p["id"]), rail, paid.rail_payment_id)
            try:
                order = await self._order(p, checkout_mandate)
            except MerchantError as exc:
                self._finish(p, "REFUND_REQUESTED", "REFUND_REQUESTED",
                             note=f"money sent but the shop failed: {exc}")
                return
            self.db.update("proposals", p["id"], order_id=order["order_id"])
            self._keep_download(p["id"], order)
            captured = paid
        self._record_capture(self.proposal(p["id"]), captured, approved_by)

    @staticmethod
    def _risk_extras(p: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if loan := p["signals"].get("installment"):
            out |= {"instrument": INSTALLMENT["id"], "sessionId": loan["session_id"], "months": loan["months"]}
        if fx := p["checkout"].get("fx"):
            out["fx"] = _fx_record(fx)
        return out

    async def _capture(self, p: dict[str, Any], rail: PaymentRail) -> RailPayment | None:
        pay_id = p["rail_payment_id"]
        for attempt in (1, 2):
            try:
                result = await rail.capture(pay_id, p["total_minor"])
            except RailError as exc:
                await self._release(p, rail, "CANCELLED", f"capture refused: {exc}")
                return None
            except RailUnknown:
                try:
                    result = await rail.status(pay_id)  # did it happen despite the error?
                except (RailError, RailUnknown) as exc:
                    self._finish(p, "UNKNOWN", "PAYMENT_UNKNOWN", note=f"capture outcome unknown: {exc}")
                    return None
                if result.state == "held" and attempt == 1:
                    continue
            if result.state == "captured":
                return result
            break
        self._finish(p, "UNKNOWN", "PAYMENT_UNKNOWN", note="capture not confirmed by the bank")
        return None

    def _record_capture(self, p: dict[str, Any], result: RailPayment, approved_by: str) -> None:
        now = time.time()
        if usdc_only(p["merchant_id"]):  # a download: nothing travels
            p["signals"]["delivery"] = {"status": "delivered", "at": {"placed": now, "delivered": now}, "address": "",
                                        "outcome": "delivered_ok"}
        else:
            p["signals"]["delivery"] = {"status": "placed", "at": {"placed": now}, "address": self.profile().delivery_address}
        self.db.update("proposals", p["id"], status="CAPTURED", note="", signals=p["signals"])
        if not p["signals"].get("micro") and not self.db.one("SELECT id FROM history WHERE proposal_id = ?", (p["id"],)):
            for line in Checkout(**p["checkout"]).line_items:
                self.db.insert(
                    "history", user_id=p["user_id"], merchant_id=p["merchant_id"],
                    product_type=line.product.product_type, category=line.product.category,
                    amount_minor=line.unit_price_minor * line.quantity, ts=time.time(), proposal_id=p["id"],
                )
        # AP2-style payment receipt
        self.receipts.append("PAYMENT_CAPTURED", p["id"], {
            "status": "Success", "iss": "mandato", "reference": p["checkout_hash"],
            "payment_id": result.rail_payment_id, "order_id": p["order_id"],
            "amount": {"amount": p["total_minor"], "currency": "GEL"}, "approved_by": approved_by,
            "bank_status": result.raw_status, **_scores(p["signals"]), **self._risk_extras(p),
        })

    # -- the human ----------------------------------------------------------------
    async def resolve(
        self, proposal_id: str, approve: bool, instrument: dict[str, Any] | None = None, method: str = "pin"
    ) -> dict[str, Any]:
        """Only the bank app calls this, after checking the PIN. ``instrument`` is a
        card the person chose there for a purchase they requested themselves."""
        user_id = self.proposal(proposal_id)["user_id"]
        async with self._locks[user_id]:
            p = self.proposal(proposal_id)
            if p["status"] != "AWAITING_APPROVAL":
                raise EngineError(f"nothing to approve: this payment is {p['status']}")
            mandate_row = self.mandates.get(p["mandate_id"])
            rail, _ = self._rail_for(mandate_row, p)
            if time.time() > p["approval_expires_at"]:
                await self._release(p, rail, "EXPIRED", "approval window closed")
                raise EngineError("the approval window has closed; nothing was charged")
            if approve and "installment" in p["signals"]:
                try:
                    status = await self.installments.status(p["rail_payment_id"])
                except (TbcError, TbcUnavailable) as exc:
                    raise EngineError(f"განვადების სტატუსი ვერ შემოწმდა: {exc}") from exc
                if status.status_id not in (3, 5):  # 3 is let through: confirming it releases the order
                    raise EngineError("განვადება ბანკში ჯერ არ არის დამტკიცებული")
            if approve and instrument:
                self.check_rail(p["merchant_id"], instrument)  # the question stays open for a fitting choice
            if approve and usdc_only(p["merchant_id"]):
                if instrument and instrument.get("rail") == SOLANA:
                    self.db.update("proposals", p["id"], instrument_id=instrument["id"],
                                   signals={**p["signals"], "solana_instrument": instrument})
                    p, instrument = self.proposal(p["id"]), None
                    rail, _ = self._rail_for(mandate_row, p)
                elif not any(i["rail"] == SOLANA for i in mandate_row["instruments"]) and "solana_instrument" not in p["signals"]:
                    raise EngineError("აირჩიეთ „Solana საფულე“ ამ გადახდისთვის")
            if approve and not self.profile().delivery_address and not usdc_only(p["merchant_id"]):  # the question stays open until there is one
                raise EngineError("მიწოდების მისამართი საჭიროა: მიუთითეთ და შემდეგ დაადასტურეთ")
            latency = time.time() - p["created_at"]
            self.db.update("proposals", p["id"], approval_resolved_at=time.time())
            own = p["signals"].get("user_request")
            if not approve:
                if own is None and not p["signals"].get("only_suggestion"):  # "show me another" says nothing against the shop
                    self.db.insert(
                        "feedback", user_id=user_id, merchant_id=p["merchant_id"], kind="reject", ts=time.time())
                self.receipts.append("USER_REJECTED", p["id"], {"latency_s": round(latency, 1)})
                await self._release(p, rail, "REJECTED", "rejected by the user")
                return self.proposal(p["id"])
            try:
                constraints, _, mandate = self.mandates.verified(p["mandate_id"])
            except MandateError as exc:
                await self._release(p, rail, "CANCELLED", str(exc))
                raise EngineError(f"cannot pay: {exc}") from exc
            if own is not None and instrument is not None:
                p["signals"]["user_request"]["instrument"] = instrument
                self.db.update("proposals", p["id"], signals=p["signals"], instrument_id=instrument["id"])
                p = self.proposal(p["id"])
                rail, _ = self._rail_for(mandate, p)
            if p["signals"].get("micro"):
                violations = await self._micro_violations(
                    constraints, user_id, p["mandate_id"], Checkout(**p["checkout"]), p["checkout_hash"], p["id"])
            else:
                violations = hard_limits.check(
                    constraints, Checkout(**p["checkout"]), self.usage(p["mandate_id"], p["id"]),
                    today=self.today(), now=time.time(), instrument_id=p["instrument_id"],
                    allowed_instruments=[self._instrument(mandate, p)["id"]],
                )
                violations += self.standing_violations(user_id, Checkout(**p["checkout"]), p["id"])
            if "installment" in p["signals"] and (reason := self.installment_blocker(p)):
                violations.append(Reason(code="INSTALLMENT_NOT_ALLOWED", text_ka=reason, impact=-1))
            if own is not None:  # only the exceptions the person was shown are excused
                violations = [v for v in violations
                              if v.code in NEVER_OVERRIDABLE or v.code not in own["overrides"]]
            if violations:  # the rules moved while the question was waiting: say so, do not just cancel
                said = " · ".join(dict.fromkeys(v.text_ka or v.code for v in violations))
                self.db.update("proposals", p["id"], signals={**self.proposal(p["id"])["signals"], "stopped_ka": said})
                await self._release(p, rail, "CANCELLED", ",".join(v.code for v in violations))
                return self.proposal(p["id"])
            fast = latency < FAST_APPROVAL_SECONDS
            self.receipts.append("USER_APPROVED", p["id"], {
                "latency_s": round(latency, 1), "too_fast_to_learn": fast, "method": method})
            self.db.update("proposals", p["id"], status="PROCESSING")
            if own is not None and "installment" not in p["signals"]:
                rail, token = self._rail_for(mandate, p)
                if rail.supports_hold and await self._hold(self.proposal(p["id"]), rail, token) is None:
                    return self.proposal(p["id"])
            await self._complete(self.proposal(p["id"]), constraints, mandate, approved_by="user")
            if fast:  # a reflex tap must not teach Mandato AI to ask less
                self.db.execute("DELETE FROM history WHERE proposal_id = ?", (p["id"],))
            return self.proposal(p["id"])

    async def revoke(self, mandate_id: str) -> None:
        """Takes effect at once (no lock for the status change), then releases waiting holds."""
        self.mandates.set_status(mandate_id, "revoked", "revoked by the user")
        rows = self.db.all(
            "SELECT id, user_id FROM proposals WHERE mandate_id = ? AND status = 'AWAITING_APPROVAL'", (mandate_id,)
        )
        for row in rows:
            async with self._locks[row["user_id"]]:
                p = self.proposal(row["id"])
                if p["status"] == "AWAITING_APPROVAL":
                    rail, _ = self._rail_for(self.mandates.get(mandate_id), p)
                    await self._release(p, rail, "CANCELLED", "mandate revoked")

    async def release_waiting(self, user_id: str, why: str) -> None:
        """Cancel everything still waiting for an answer, for example when the agent is paused."""
        async with self._locks[user_id]:
            for p in self.db.all(
                "SELECT * FROM proposals WHERE user_id = ? AND status = 'AWAITING_APPROVAL'", (user_id,)
            ):
                rail, _ = self._rail_for(self.mandates.get(p["mandate_id"]), p)
                await self._release(p, rail, "CANCELLED", why)

    # -- housekeeping ---------------------------------------------------------------
    async def expire_approvals(self) -> int:
        rows = self.db.all(
            "SELECT id, user_id FROM proposals WHERE status = 'AWAITING_APPROVAL' AND approval_expires_at < ?",
            (time.time(),),
        )
        for row in rows:
            async with self._locks[row["user_id"]]:
                p = self.proposal(row["id"])
                if p["status"] == "AWAITING_APPROVAL":
                    rail, _ = self._rail_for(self.mandates.get(p["mandate_id"]), p)
                    await self._release(p, rail, "EXPIRED", "no answer in time")
        return len(rows)

    async def reconcile(self, proposal_id: str) -> str:
        """Settle our record against the bank's answer to a status lookup."""
        user_id = self.proposal(proposal_id)["user_id"]
        async with self._locks[user_id]:
            p = self.proposal(proposal_id)
            if p["status"] == "PROCESSING":  # we hold the lock, so this was interrupted by a crash
                self.db.update("proposals", p["id"], status="UNKNOWN", note="interrupted while processing")
                p = self.proposal(proposal_id)
            if not p["rail_payment_id"] and p["status"] == "UNKNOWN" and usdc_only(p["merchant_id"]) and self.solana:
                rail, _ = self._rail_for(self.mandates.get(p["mandate_id"]), p)
                try:
                    found = await rail.signer.by_proposal(p["id"])
                except (RailError, RailUnknown):
                    return p["status"]
                if not found.get("signature"):
                    return p["status"]
                self.db.update("proposals", p["id"], rail_payment_id=found["signature"])
                rail.results[found["signature"]] = found
                p = self.proposal(proposal_id)
            if not p["rail_payment_id"]:
                return p["status"]
            rail, _ = self._rail_for(self.mandates.get(p["mandate_id"]), p)
            try:
                truth = await rail.status(p["rail_payment_id"])
            except (RailError, RailUnknown):
                return p["status"]
            if p["status"] == "RELEASE_PENDING":
                target, _, why = p["note"].partition("|")
                await self._release(p, rail, target or "CANCELLED", why)
            elif p["status"] == "UNKNOWN":
                if truth.state == "captured":
                    self._record_capture(p, truth, "reconciliation")
                    if rail.name == SOLANA:
                        await self._record_solana(self.proposal(p["id"]), rail, truth.rail_payment_id)
                        await self._deliver_late(self.proposal(p["id"]))
                elif truth.state == "held":
                    if p["order_id"]:
                        await self._cancel_order(p, p["order_id"])
                    await self._release(p, rail, "CANCELLED", "released during reconciliation")
                elif truth.state in ("declined", "cancelled", "expired"):
                    self._finish(p, "CANCELLED", "CANCELLED", note=f"bank says {truth.raw_status}")
            elif p["status"] == "AWAITING_APPROVAL" and truth.state != "held":
                self._finish(p, "EXPIRED", "EXPIRED", note=f"bank says {truth.raw_status}")
            elif p["status"] in ("CAPTURED", "PARTIALLY_REFUNDED", "REFUND_REQUESTED"):
                if p["note"] == REFUND_UNCONFIRMED and not (
                        rail.name == SOLANA and truth.refunded_minor == p["refunded_minor"]):  # it may still land
                    self.db.update("proposals", p["id"], note="")
                if rail.name == SOLANA:
                    self._record_late_refunds(p["id"], rail.history.get(p["rail_payment_id"], []))
                if truth.state in ("refunded", "partially_refunded") and truth.refunded_minor != p["refunded_minor"]:
                    status = "REFUNDED" if truth.state == "refunded" else "PARTIALLY_REFUNDED"
                    self.db.update("proposals", p["id"], status=status, refunded_minor=truth.refunded_minor)
                    if status == "REFUNDED":  # the same consequences as a refund that answered
                        self.db.execute("DELETE FROM history WHERE proposal_id = ?", (p["id"],))
                        if p["order_id"]:
                            await self._cancel_order(p, p["order_id"])
                    self.receipts.append("REFUND_CONFIRMED", p["id"], {"refunded": to_gel(truth.refunded_minor)})
            return self.proposal(proposal_id)["status"]

    async def reconcile_all(self) -> None:
        for row in self.db.all(UNSETTLED, (float("inf"),)):
            try:
                await self.reconcile(row["id"])
            except Exception:
                log.exception("reconciliation of %s failed", row["id"])

    async def handle_callback(self, pay_id: str) -> bool:
        """The callback is unsigned: it only tells us *which* payment to look up."""
        row = self.db.one("SELECT id FROM proposals WHERE rail_payment_id = ?", (pay_id,))
        if row is None:
            return False
        status = await self.reconcile(row["id"])
        self.receipts.append("CALLBACK_CHECKED", row["id"], {"pay_id": pay_id, "status_after_lookup": status})
        return True
