"""MOCK of the TBC E-Commerce (tpay) API. Not affiliated with TBC; no real money.

Paths, headers, field names, statuses, result codes and the unsigned callback
(`{"PaymentId": ...}`) follow the public documentation at developers.tbcbank.ge.
Where the documentation is silent (status after cancelling a pre-authorisation,
the body returned by cancel) the choice made here is marked ``ASSUMPTION``.
"""

from __future__ import annotations

import asyncio
import html
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from fastapi import APIRouter, Form, Header, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel

from common.money import to_gel, to_minor

from .ledger import Ledger

PREAUTH_VALID_SECONDS = 30 * 24 * 3600
FINAL_STATUSES = {"Succeeded", "Failed", "Expired", "WaitingConfirm", "Returned", "PartialReturned"}

CallbackSender = Callable[[str, dict[str, Any]], Awaitable[None]]


async def http_callback(url: str, body: dict[str, Any]) -> None:
    for delay in (0.0, 1.0, 3.0):
        await asyncio.sleep(delay)
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                if (await client.post(url, json=body)).status_code == 200:
                    return
        except httpx.HTTPError:
            continue


@dataclass
class Payment:
    pay_id: str
    amount_minor: int
    currency: str
    pre_auth: bool
    status: str = "Created"
    instrument_id: str | None = None
    confirmed_minor: int = 0
    returned_minor: int = 0
    result_code: str | None = None
    callback_url: str | None = None
    return_url: str = ""
    merchant_payment_id: str | None = None
    save_card: bool = False
    rec_id: str | None = None
    initiator: str = "client"
    created: float = field(default_factory=time.time)


class Money(BaseModel):
    amount: float
    currency: str


class Amount(BaseModel):
    currency: str
    total: float


class CreatePayment(BaseModel):
    amount: Amount
    returnurl: str
    preAuth: bool = False
    callbackUrl: str | None = None
    merchantPaymentId: str | None = None
    saveCard: bool = False
    saveCardToDate: str | None = None
    language: str | None = None
    expirationMinutes: int | None = None
    methods: list[int] | None = None
    extra: str | None = None
    extra2: str | None = None
    description: str | None = None
    userIpAddress: str | None = None
    skipInfoMessage: bool | None = None


class ExecutePayment(BaseModel):
    recId: str
    money: Money
    preAuth: bool = False
    initiator: str | None = None
    merchantPaymentId: str | None = None
    extra: str | None = None
    extra2: str | None = None
    callbackUrl: str | None = None  # SIMULATOR ONLY: real TBC uses the dashboard default


class AmountBody(BaseModel):
    amount: float | None = None


class TpayError(Exception):
    def __init__(self, status: int, title: str, detail: str, code: str, result_code: str | None = None):
        self.status = status
        self.body = {
            "type": f"https://developers.tbcbank.ge/docs/error-type-{status}",
            "title": title,
            "status": str(status),
            "detail": detail,
            "systemCode": code,
        }
        if result_code:
            self.body["resultCode"] = result_code


class TpaySim:
    def __init__(
        self,
        ledger: Ledger,
        apikey: str,
        client_id: str,
        client_secret: str,
        public_url: str,
        send_callback: CallbackSender = http_callback,
    ) -> None:
        self.ledger = ledger
        self.apikey, self.client_id, self.client_secret = apikey, client_id, client_secret
        self.public_url = public_url
        self.send_callback = send_callback
        self._tasks: set[asyncio.Task] = set()
        self.reset()

    def reset(self) -> None:
        self.payments: dict[str, Payment] = {}
        self.saved_cards: dict[str, str] = {}  # recId -> instrument id
        self.tokens: dict[str, float] = {}
        self.faults: dict[str, str] = {}  # operation -> "error" | "error_after_apply"

    # -- helpers -----------------------------------------------------------
    def authorise(self, apikey: str | None, authorization: str | None) -> None:
        self.check_apikey(apikey)
        token = (authorization or "").removeprefix("Bearer ").strip()
        if self.tokens.get(token, 0) < time.time():
            raise TpayError(401, "Unauthorized", "Missing or expired access token", "tpay-access-token.401.002")

    def check_apikey(self, apikey: str | None) -> None:
        if not apikey or not secrets.compare_digest(apikey, self.apikey):
            raise TpayError(401, "Invalid Api Key", "Please make sure api key is valid", "tpay-access-token.401.001")

    def get(self, pay_id: str) -> Payment:
        payment = self.payments.get(pay_id)
        if payment is None:
            raise TpayError(404, "Not Found", "Payment not found", "tpay-payments.404.001")
        if payment.status == "WaitingConfirm" and time.time() - payment.created > PREAUTH_VALID_SECONDS:
            self.ledger.release(payment.instrument_id, payment.amount_minor)
            payment.status = "Expired"
        return payment

    def fault(self, operation: str, stage: str) -> None:
        wanted = "error" if stage == "before" else "error_after_apply"
        if self.faults.get(operation) == wanted:
            del self.faults[operation]
            raise TpayError(500, "Internal Server Error", "Simulated outage", f"tpay-{operation}.500.001")

    def notify(self, payment: Payment) -> None:
        if payment.callback_url and payment.status in FINAL_STATUSES:
            task = asyncio.create_task(self.send_callback(payment.callback_url, {"PaymentId": payment.pay_id}))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    def authorise_instrument(self, payment: Payment, instrument_id: str) -> str:
        code = self.ledger.check(instrument_id, payment.amount_minor)
        payment.instrument_id, payment.result_code = instrument_id, code
        if code != "approved":
            payment.status = "Failed"
        elif payment.pre_auth:
            self.ledger.hold(instrument_id, payment.amount_minor)
            payment.status = "WaitingConfirm"
        else:
            self.ledger.debit(instrument_id, payment.amount_minor)
            payment.confirmed_minor = payment.amount_minor
            payment.status = "Succeeded"
        return code

    def new_payment(self, **kwargs: Any) -> Payment:
        if kwargs["amount_minor"] <= 0:
            raise TpayError(400, "Bad Request", "Amount must be positive", "tpay-payments.400.002")
        if kwargs["currency"] != "GEL":
            raise TpayError(400, "Bad Request", "This test merchant accepts GEL only", "tpay-payments.400.003")
        payment = Payment(pay_id=f"tpay-sim{secrets.token_hex(7)}", **kwargs)
        self.payments[payment.pay_id] = payment
        return payment

    def view(self, p: Payment) -> dict[str, Any]:
        card = None
        if p.rec_id and p.instrument_id:
            card = {"recId": p.rec_id, "cardMask": self.ledger.instruments[p.instrument_id].mask, "expiryDate": "1229"}
        return {
            "payId": p.pay_id,
            "status": p.status,
            "currency": p.currency,
            "amount": to_gel(p.amount_minor),
            "confirmedAmount": to_gel(p.confirmed_minor),
            "returnedAmount": to_gel(p.returned_minor),
            "links": None,
            "transactionId": p.pay_id[-12:],
            "paymentMethod": 5,
            "preAuth": p.pre_auth,
            "recurringCard": card,
            "initiator": p.initiator,
            "resultCode": p.result_code,
            "httpStatusCode": 200,
            "developerMessage": None,
            "userMessage": None,
        }

    # -- cardholder side of the checkout page -------------------------------
    def cardholder_pay(self, pay_id: str, instrument_id: str) -> Payment:
        payment = self.get(pay_id)
        if payment.status != "Created":
            raise TpayError(400, "Bad Request", "Payment is no longer open", "tpay-payments.400.004")
        code = self.authorise_instrument(payment, instrument_id)
        if code == "approved" and payment.save_card:
            payment.rec_id = secrets.token_hex(20)
            self.saved_cards[payment.rec_id] = instrument_id
        self.notify(payment)
        return payment

    # -- API ----------------------------------------------------------------
    def router(self) -> APIRouter:
        r = APIRouter()
        sim = self

        @r.post("/v1/tpay/access-token")
        async def access_token(
            client_id: str = Form(""), client_secret: str = Form(""), apikey: str | None = Header(None)
        ):
            sim.check_apikey(apikey)
            if not (
                secrets.compare_digest(client_id, sim.client_id)
                and secrets.compare_digest(client_secret, sim.client_secret)
            ):
                raise TpayError(400, "Bad Request", "Invalid client credentials", "tpay-access-token.400.001")
            token = secrets.token_urlsafe(32)
            sim.tokens[token] = time.time() + 86400
            return {"access_token": token, "expires_in": 86400, "token_type": "Bearer"}

        @r.post("/v1/tpay/payments")
        async def create(body: CreatePayment, apikey: str | None = Header(None), authorization: str | None = Header(None)):
            sim.authorise(apikey, authorization)
            sim.fault("create", "before")
            p = sim.new_payment(
                amount_minor=to_minor(body.amount.total),
                currency=body.amount.currency,
                pre_auth=body.preAuth,
                callback_url=body.callbackUrl,
                return_url=body.returnurl,
                merchant_payment_id=body.merchantPaymentId,
                save_card=body.saveCard,
            )
            base = sim.public_url
            return {
                **sim.view(p),
                "links": [
                    {"uri": f"{base}/v1/tpay/payments/{p.pay_id}", "method": "GET", "rel": "self"},
                    {"uri": f"{base}/checkout/choose-payment-method/{p.pay_id}", "method": "REDIRECT", "rel": "approval_url"},
                ],
            }

        @r.post("/v1/tpay/payments/execution")
        async def execution(body: ExecutePayment, apikey: str | None = Header(None), authorization: str | None = Header(None)):
            sim.authorise(apikey, authorization)
            sim.fault("execution", "before")
            instrument_id = sim.saved_cards.get(body.recId)
            if instrument_id is None:
                raise TpayError(400, "Bad Request", "Unknown recId", "tpay-payments-execution.400.001", "decline_general")
            p = sim.new_payment(
                amount_minor=to_minor(body.money.amount),
                currency=body.money.currency,
                pre_auth=body.preAuth,
                merchant_payment_id=body.merchantPaymentId,
                callback_url=body.callbackUrl,
                rec_id=body.recId,
                initiator="Merchant" if body.initiator == "merchant" else "client",
            )
            code = sim.authorise_instrument(p, instrument_id)
            sim.notify(p)
            if code != "approved":
                raise TpayError(400, "Bad Request", "Payment declined", "tpay-payments-execution.400.002", code)
            sim.fault("execution", "after")
            return sim.view(p)

        @r.get("/v1/tpay/payments/{pay_id}")
        async def details(pay_id: str, apikey: str | None = Header(None), authorization: str | None = Header(None)):
            sim.authorise(apikey, authorization)
            sim.fault("details", "before")
            return sim.view(sim.get(pay_id))

        @r.post("/v1/tpay/payments/{pay_id}/completion")
        async def completion(
            pay_id: str, body: AmountBody, apikey: str | None = Header(None), authorization: str | None = Header(None)
        ):
            sim.authorise(apikey, authorization)
            sim.fault("completion", "before")
            p = sim.get(pay_id)
            if p.status != "WaitingConfirm":
                raise TpayError(400, "Bad Request", f"Cannot complete a payment in status {p.status}", "tpay-completion.400.001")
            amount = p.amount_minor if body.amount is None else to_minor(body.amount)
            if not 0 < amount <= p.amount_minor:
                raise TpayError(400, "Bad Request", "Amount exceeds the held amount", "tpay-completion.400.002")
            sim.ledger.release(p.instrument_id, p.amount_minor)
            sim.ledger.debit(p.instrument_id, amount)
            p.status, p.confirmed_minor = "Succeeded", amount
            sim.notify(p)
            sim.fault("completion", "after")
            return sim.view(p)

        @r.post("/v1/tpay/payments/{pay_id}/cancel")
        async def cancel(
            pay_id: str, body: AmountBody | None = None,
            apikey: str | None = Header(None), authorization: str | None = Header(None),
        ):
            sim.authorise(apikey, authorization)
            sim.fault("cancel", "before")
            p = sim.get(pay_id)
            requested = None if body is None or body.amount is None else to_minor(body.amount)
            if p.status == "WaitingConfirm":
                if requested is not None and requested != p.amount_minor:
                    raise TpayError(400, "Bad Request", "Partial cancel is not allowed before completion", "tpay-cancel.400.002")
                sim.ledger.release(p.instrument_id, p.amount_minor)
                p.status = "Returned"  # ASSUMPTION
                p.returned_minor = p.amount_minor
            elif p.status in ("Succeeded", "PartialReturned"):
                remaining = p.confirmed_minor - p.returned_minor
                amount = remaining if requested is None else requested
                if not 0 < amount <= remaining:
                    raise TpayError(400, "Bad Request", "Amount exceeds the refundable amount", "tpay-cancel.400.003")
                sim.ledger.credit(p.instrument_id, amount)
                p.returned_minor += amount
                p.status = "Returned" if p.returned_minor == p.confirmed_minor else "PartialReturned"
            elif p.status == "Created":
                p.status = "Expired"
            else:
                raise TpayError(400, "Bad Request", f"Cannot cancel a payment in status {p.status}", "tpay-cancel.400.001")
            sim.notify(p)
            sim.fault("cancel", "after")
            return JSONResponse({"httpStatusCode": 200})  # ASSUMPTION: body is undocumented

        @r.get("/checkout/choose-payment-method/{pay_id}", response_class=HTMLResponse)
        async def checkout_page(pay_id: str):
            p = sim.get(pay_id)
            options = "".join(
                f'<label><input type="radio" name="card" value="{i.id}" required> {html.escape(i.label)} {i.mask}</label><br>'
                for i in sim.ledger.instruments.values()
                if i.kind == "card"
            )
            return (
                "<!doctype html><meta charset='utf-8'><title>MOCK checkout</title>"
                "<h2>MOCK TBC checkout (test cards only)</h2>"
                f"<p>{to_gel(p.amount_minor):.2f} {p.currency} · {p.status}</p>"
                f"<form method='post' action='/checkout/pay/{p.pay_id}'>{options}<button>Pay</button></form>"
            )

        @r.post("/checkout/pay/{pay_id}")
        async def checkout_pay(pay_id: str, card: str = Form(...)):
            p = sim.cardholder_pay(pay_id, card)
            return RedirectResponse(p.return_url or "/", status_code=303)

        return r


async def tpay_error_handler(_: Request, exc: TpayError) -> JSONResponse:
    return JSONResponse(exc.body, status_code=exc.status, media_type="application/problem+json")
