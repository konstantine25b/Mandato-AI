"""MOCK of the TBC Open Banking payment API (NextGenPSD2 style). No real money.

``POST /0.8/v1/payments/{product}``, ``GET /0.8/v1/payments/{product}/{id}`` and
``POST /v2/recurring-payments/{product}/{id}/initiations`` follow the public
reference. The body of the recurring *consent* request was not published in a
page we could read, so that one endpoint is APPROXIMATE. Real TBC also needs a
QWAC certificate and OAuth; the mock uses a bearer token.
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from common.money import to_gel, to_minor

from .ledger import Ledger

Product = Literal["domestic", "aspsp", "foreign"]


class Account(BaseModel):
    iban: str


class InstructedAmount(BaseModel):
    currency: str
    amount: str


class RecurringConsent(BaseModel):
    debtorAccount: Account
    creditorAccount: Account
    creditorName: str
    maximumAmount: InstructedAmount


class Initiation(BaseModel):
    instructedAmount: InstructedAmount
    paymentIdentification: dict[str, str] | None = None
    remittanceInformationUnstructured: str | None = None


@dataclass
class Transfer:
    payment_id: str
    amount_minor: int
    status: str
    instrument_id: str
    returned_minor: int = 0
    reason: str | None = None


@dataclass
class Consent:
    consent_id: str
    instrument_id: str
    maximum_minor: int
    status: str = "RCVD"


class ObError(Exception):
    def __init__(self, status: int, code: str, detail: str):
        self.status = status
        self.body = {
            "type": "about:blank", "title": code, "status": status, "detail": detail,
            "code": code, "traceId": secrets.token_hex(8), "errors": None, "instance": None,
        }


class OpenBankingSim:
    def __init__(self, ledger: Ledger, token: str, public_url: str) -> None:
        self.ledger, self.token, self.public_url = ledger, token, public_url
        self.reset()

    def reset(self) -> None:
        self.consents: dict[str, Consent] = {}
        self.transfers: dict[str, Transfer] = {}
        self.by_request_id: dict[str, str] = {}

    def authorise(self, authorization: str | None, request_id: str | None) -> str:
        if not secrets.compare_digest((authorization or "").removeprefix("Bearer "), self.token):
            raise ObError(401, "TOKEN_INVALID", "Invalid access token")
        try:
            return str(uuid.UUID(request_id or ""))
        except ValueError as exc:
            raise ObError(400, "FORMAT_ERROR", "X-Request-ID must be a UUID") from exc

    def instrument_for(self, iban: str) -> str:
        for inst in self.ledger.instruments.values():
            if inst.kind == "account" and inst.mask == iban:
                return inst.id
        raise ObError(400, "RESOURCE_UNKNOWN", "Unknown debtor account")

    def approve_consent(self, consent_id: str) -> Consent:
        """The payer's strong customer authentication in the bank app."""
        consent = self.consents.get(consent_id)
        if consent is None:
            raise ObError(404, "RESOURCE_UNKNOWN", "Unknown consent")
        consent.status = "ACTC"
        return consent

    def router(self) -> APIRouter:
        r = APIRouter()
        sim = self

        @r.post("/v2/recurring-payments/{product}", status_code=201)
        async def create_consent(
            product: Product, body: RecurringConsent,
            authorization: str | None = Header(None), x_request_id: str | None = Header(None),
        ):
            sim.authorise(authorization, x_request_id)
            consent = Consent(
                str(uuid.uuid4()), sim.instrument_for(body.debtorAccount.iban), to_minor(body.maximumAmount.amount)
            )
            sim.consents[consent.consent_id] = consent
            base = f"{sim.public_url}/v2/recurring-payments/{product}/{consent.consent_id}"
            return {
                "paymentId": consent.consent_id,
                "transactionStatus": consent.status,
                "_links": {"scaRedirect": {"href": f"{base}/sca"}, "self": {"href": base}},
            }

        @r.post("/v2/recurring-payments/{product}/{consent_id}/initiations", status_code=201)
        async def initiate(
            product: Product, consent_id: str, body: Initiation,
            authorization: str | None = Header(None), x_request_id: str | None = Header(None),
        ):
            request_id = sim.authorise(authorization, x_request_id)
            if request_id in sim.by_request_id:  # idempotent replay
                return sim.view(product, sim.transfers[sim.by_request_id[request_id]])
            consent = sim.consents.get(consent_id)
            if consent is None or consent.status != "ACTC":
                raise ObError(400, "CONSENT_INVALID", "Recurring consent is not authorised")
            amount = to_minor(body.instructedAmount.amount)
            if body.instructedAmount.currency != "GEL" or amount <= 0:
                raise ObError(400, "FORMAT_ERROR", "Amount must be a positive GEL value")
            if amount > consent.maximum_minor:
                raise ObError(400, "ACCESS_EXCEEDED", "Amount exceeds the consented maximum")
            code = sim.ledger.check(consent.instrument_id, amount)
            transfer = Transfer(str(uuid.uuid4()), amount, "ACSC" if code == "approved" else "RJCT",
                                consent.instrument_id, reason=None if code == "approved" else code)
            if code == "approved":
                sim.ledger.debit(consent.instrument_id, amount)
            sim.transfers[transfer.payment_id] = transfer
            sim.by_request_id[request_id] = transfer.payment_id
            return sim.view(product, transfer)

        @r.get("/0.8/v1/payments/{product}/{payment_id}")
        async def details(
            product: Product, payment_id: str,
            authorization: str | None = Header(None), x_request_id: str | None = Header(None),
        ):
            sim.authorise(authorization, x_request_id)
            transfer = sim.transfers.get(payment_id)
            if transfer is None:
                raise ObError(404, "RESOURCE_UNKNOWN", "Unknown payment")
            return sim.view(product, transfer)

        return r

    def view(self, product: str, t: Transfer) -> dict[str, Any]:
        href = f"{self.public_url}/0.8/v1/payments/{product}/{t.payment_id}"
        return {
            "paymentId": t.payment_id,
            "transactionStatus": t.status,
            "instructedAmount": {"currency": "GEL", "amount": f"{to_gel(t.amount_minor):.2f}"},
            "psuMessage": t.reason,
            "_links": {"self": {"href": href}, "status": {"href": href}},
        }

    def merchant_return(self, payment_id: str, amount_minor: int) -> Transfer:
        """SIMULATOR ONLY. A bank transfer is refunded by the merchant sending money back."""
        t = self.transfers.get(payment_id)
        if t is None or t.status != "ACSC" or not 0 < amount_minor <= t.amount_minor - t.returned_minor:
            raise ObError(400, "FORMAT_ERROR", "Transfer cannot be returned")
        t.returned_minor += amount_minor
        self.ledger.credit(t.instrument_id, amount_minor)
        return t


async def ob_error_handler(_: Request, exc: ObError) -> JSONResponse:
    return JSONResponse(exc.body, status_code=exc.status, media_type="application/problem+json")
