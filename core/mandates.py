"""Mandates, shaped after AP2 (an imitation, not a certified implementation).

* Open Checkout and open Payment Mandates carry the user's constraints and are
  signed by the "trusted surface" (the MOCK bank app, holding the user's key).
* Their ``cnf`` key is Mandato AI's: only Mandato AI can close them.
* Closed mandates authorise one exact checkout and carry Mandato AI's score in
  ``risk_data``.

Differences from AP2: plain ES256 JWS instead of SD-JWT with selective
disclosure, and category limits are an ``x-mandato.*`` extension constraint.
"""

from __future__ import annotations

import secrets
import time
from datetime import date, datetime, timezone
from typing import Any

import jwt

from common.crypto import SigningKey, canonical_json, sha256_b64url, sha256_hex, verify_jws
from common.money import to_gel
from common.schemas import Checkout, Constraints

from .db import Database
from .merchants import REGISTRY
from .receipts import ReceiptLog

RISK_PROFILE = "mandato.intent-confidence.v1"


class MandateError(Exception):
    pass


def _payee(merchant_id: str) -> dict[str, str]:
    info = REGISTRY[merchant_id]
    return {"id": info.id, "name": info.name, "website": info.website}


def content_hash(row: dict[str, Any]) -> str:
    """Identifies exactly what a signature screen showed."""
    return sha256_hex(canonical_json([row["id"], row["user_text"], row["constraints"]]))


def _expiry(deadline: str) -> int:
    day = date.fromisoformat(deadline)
    return int(datetime(day.year, day.month, day.day, 23, 59, 59, tzinfo=timezone.utc).timestamp())


class MandateService:
    def __init__(self, db: Database, receipts: ReceiptLog, user_key: SigningKey, mandato_key: SigningKey) -> None:
        self.db, self.receipts = db, receipts
        self.user_key, self.mandato_key = user_key, mandato_key

    # -- lifecycle ------------------------------------------------------------
    def create_draft(self, user_id: str, user_text: str, constraints: Constraints, summary: dict[str, Any]) -> str:
        unknown = [m for m in constraints.allowed_merchants if m not in REGISTRY]
        if unknown:
            raise MandateError(f"unknown merchants: {unknown}")
        mandate_id = f"m_{secrets.token_hex(5)}"
        self.db.insert(
            "mandates", id=mandate_id, user_id=user_id, status="draft", user_text=user_text,
            constraints=constraints.model_dump(), summary=summary, created_at=time.time(),
        )
        self.receipts.append("MANDATE_DRAFTED", mandate_id, {"user_text": user_text, "constraints": constraints.model_dump()})
        return mandate_id

    def get(self, mandate_id: str) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM mandates WHERE id = ?", (mandate_id,))
        if row is None:
            raise MandateError("unknown mandate")
        return row

    def update_draft(self, mandate_id: str, constraints: Constraints) -> None:
        if self.get(mandate_id)["status"] not in ("draft", "pending_signature"):
            raise MandateError("a signed mandate cannot be edited; revoke it and create a new one")
        self.db.update("mandates", mandate_id, constraints=constraints.model_dump(), status="draft")
        self.receipts.append("MANDATE_EDITED", mandate_id, {"constraints": constraints.model_dump()})

    def request_signature(self, mandate_id: str) -> None:
        if self.get(mandate_id)["status"] != "draft":
            raise MandateError("only a draft can be sent for signature")
        self.db.update("mandates", mandate_id, status="pending_signature")

    def set_status(self, mandate_id: str, status: str, why: str) -> None:
        self.db.update("mandates", mandate_id, status=status)
        self.receipts.append(f"MANDATE_{status.upper()}", mandate_id, {"why": why})

    def sign(self, mandate_id: str, instruments: list[dict[str, Any]]) -> None:
        """Called by the bank app after the user's strong confirmation."""
        row = self.get(mandate_id)
        if row["status"] != "pending_signature":
            raise MandateError("this mandate is not waiting for a signature")
        c = Constraints(**row["constraints"])
        now = int(time.time())
        exp = _expiry(c.deadline)
        if exp <= now:
            raise MandateError("the deadline has already passed")
        public_instruments = [{"id": i["id"], "type": i["type"], "description": i["description"]} for i in instruments]
        common = {"mandate_id": mandate_id, "sub": row["user_id"], "cnf": {"jwk": self.mandato_key.public_jwk},
                  "iat": now, "exp": exp}
        payment = {
            **common,
            "vct": "mandate.payment.open.1",
            "constraints": [
                {"type": "payment.budget", "max": to_gel(c.budget_minor), "currency": c.currency},
                {"type": "payment.amount_range", "min": to_gel(c.min_amount_minor),
                 "max": to_gel(c.max_amount_minor), "currency": c.currency},
                {"type": "payment.allowed_payees", "allowed": [_payee(m) for m in c.allowed_merchants]},
                {"type": "payment.allowed_payment_instruments", "allowed": public_instruments},
                {"type": "payment.agent_recurrence", "frequency": "ON_DEMAND", "max_occurrences": c.max_purchases},
                {"type": "payment.execution_date", "not_after": f"{c.deadline}T23:59:59Z"},
            ],
        }
        checkout = {
            **common,
            "vct": "mandate.checkout.open.1",
            "constraints": [
                {"type": "checkout.allowed_merchants", "allowed": [_payee(m) for m in c.allowed_merchants]},
                {"type": "x-mandato.product_categories", "allowed": c.categories, "product_types": c.product_types},
            ],
            "x-mandato": {"constraints": c.model_dump(), "user_text": row["user_text"]},
        }
        self.db.update(
            "mandates", mandate_id, status="active", signed_at=time.time(), instruments=instruments,
            open_payment_jwt=self.user_key.sign(payment, typ="mandate+jwt"),
            open_checkout_jwt=self.user_key.sign(checkout, typ="mandate+jwt"),
        )
        self.receipts.append(
            "MANDATE_SIGNED", mandate_id,
            {"instruments": public_instruments, "constraints": c.model_dump(), "user_key": self.user_key.kid},
        )

    # -- verification -----------------------------------------------------------
    def verified(self, mandate_id: str) -> tuple[Constraints, str, dict[str, Any]]:
        """Constraints and request text taken from the *signed* mandate, not from the database row."""
        row = self.get(mandate_id)
        if row["status"] != "active":
            raise MandateError(f"mandate is {row['status']}")
        try:
            checkout = verify_jws(row["open_checkout_jwt"], self.user_key.public_jwk, typ="mandate+jwt")
            payment = verify_jws(row["open_payment_jwt"], self.user_key.public_jwk, typ="mandate+jwt")
        except jwt.ExpiredSignatureError as exc:
            raise MandateError("mandate expired") from exc
        except jwt.InvalidTokenError as exc:
            raise MandateError("mandate signature is invalid") from exc
        if checkout["mandate_id"] != mandate_id or payment["mandate_id"] != mandate_id:
            raise MandateError("signed mandate belongs to a different id")
        signed = checkout["x-mandato"]
        signed_instruments = next(
            c["allowed"] for c in payment["constraints"] if c["type"] == "payment.allowed_payment_instruments"
        )
        allowed = {i["id"] for i in signed_instruments}
        row["instruments"] = [i for i in row["instruments"] if i["id"] in allowed]
        return Constraints(**signed["constraints"]), signed["user_text"], row

    # -- closing ----------------------------------------------------------------
    def closed_mandates(
        self, checkout: Checkout, checkout_jwt: str, instrument: dict[str, Any], risk: dict[str, Any],
        *, signer: SigningKey,
    ) -> tuple[str, str]:
        now = int(time.time())
        checkout_hash = sha256_b64url(checkout_jwt)
        closed_checkout = {
            "vct": "mandate.checkout.1", "checkout_jwt": checkout_jwt, "checkout_hash": checkout_hash,
            "iat": now, "exp": now + 3600,
        }
        closed_payment = {
            "vct": "mandate.payment.1",
            "transaction_id": checkout_hash,
            "payee": _payee(checkout.merchant_id),
            "payment_amount": {"amount": checkout.total_minor, "currency": checkout.currency},
            "payment_instrument": {k: instrument[k] for k in ("id", "type", "description")},
            "risk_data": {"profile": RISK_PROFILE, **risk},
            "iat": now, "exp": now + 3600,
        }
        return signer.sign(closed_checkout, typ="mandate+jwt"), signer.sign(closed_payment, typ="mandate+jwt")
