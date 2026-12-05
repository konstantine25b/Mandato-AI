"""MOCK of TBC Online Installment API v1 and its OAuth token endpoint. No real credit.

https://developers.tbcbank.ge/docs/installment-overview
Error bodies are copied from the guide pages, the API reference and the screenshots on
https://developers.tbcbank.ge/docs/installment-testing-with-postman.
"""

from __future__ import annotations

import base64
import binascii
import secrets
import time
import uuid
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import parse_qs

from fastapi import APIRouter, Header, Request, Response

from .tbc_errors import GUIDE, message, problem

TOKEN_LIFETIME = 7_775_999  # ASSUMPTION: seconds (the field text says milliseconds; the sample implies ~90 days)
PENDING_LIFETIME = 24 * 3600  # status 3 after 24 h without reaching 2 or 11 (get-application-status page)
APPROVED_LIFETIME = 30 * 24 * 3600  # ... or 30 days after that
TEST_MERCHANTS = {  # merchantKey -> campaignId, both pairs the docs publish
    "MerchantIntegrationTesting": "1",
    "000000000-ce21da5e-da92-48f3-8009-4d438cbcc137": "204",
}
DEACTIVATED_MERCHANT = "MerchantDeactivated"  # ASSUMPTION: a key that stands for a deactivated merchant
STATUS = {
    0: "Installment pending for client authentication in TBC Bank", 1: "Installment is In Progress",
    2: "Installment was Approved by TBC Bank", 3: "Installment was expired", 4: "Installment was Canceled",
    5: "Installment is Waiting For Merchant Decision (Approve/Cancel)", 6: "Installment was Declined by TBC Bank",
    7: "Installment was Canceled By Merchant", 8: "Installment was Disbursed (Confirmed from both side)",
    9: "Installment pending Disbursed (Confirmed from both side)",
}
ACTIVE = (0, 1, 2, 5, 8, 9)


def not_active():
    return problem(401, "Active installment with sessionId not exists", "Online-Installment-Merchant-API",
                   code="001", base=GUIDE)


def invalid(text: str):
    return message(400, text, "Online-Installment-Merchant-API.400.undefined")


class InstallmentSim:
    def __init__(self, apikey: str, secret: str, base_url: str) -> None:
        self.apikey, self.secret, self.base_url = apikey, secret, base_url
        self.reset()

    def reset(self) -> None:
        self.tokens: dict[str, float] = {}
        self.applications: dict[str, dict[str, Any]] = {}
        self.syncs: dict[str, list[tuple[str, int]]] = {}

    # -- auth ----------------------------------------------------------------
    def token(self, authorization: str | None, form: dict[str, str]) -> dict[str, Any]:
        wrong_key = problem(401, "Invalid Api Key", "online-installments", detail="Please make sure api key is valid")
        scheme, _, packed = (authorization or "").partition(" ")
        try:
            user, _, password = base64.b64decode(packed, validate=True).decode().partition(":")
        except (binascii.Error, UnicodeDecodeError):
            raise wrong_key from None
        if scheme != "Basic" or not (secrets.compare_digest(user.encode(), self.apikey.encode())
                                     and secrets.compare_digest(password.encode(), self.secret.encode())):
            raise wrong_key
        if form.get("grant_type") != "client_credentials" or form.get("scope") != "online_installments":
            # ASSUMPTION: the reference's 400 sample is copied from another API; the generic title is used.
            raise problem(400, "Invalid input parameter.", "online-installmnets")
        value = secrets.token_urlsafe(24)
        self.tokens[value] = time.time() + TOKEN_LIFETIME
        return {"access_token": value, "token_type": "BearerToken", "scope": "online_installments",
                "issued_at": str(int(time.time() * 1000)), "expires_in": TOKEN_LIFETIME}

    def bearer(self, authorization: str | None) -> None:
        token = (authorization or "").removeprefix("Bearer ").strip()
        if self.tokens.get(token, 0) < time.time():
            raise problem(401, "Invalid access-token", "online-installments", detail="Please make sure api key is valid")

    @staticmethod
    def merchant(body: dict[str, Any]) -> str:
        key = body.get("merchantKey")
        if not key:
            raise message(400, "ველის შევსება სავალდებულოა", "online-installments.400.001", user="")
        if key == DEACTIVATED_MERCHANT:
            raise message(404, "Merchant is deactivated", "Online-Installment-Merchant-API.404.undefined")
        if key not in TEST_MERCHANTS:
            raise message(404, "Merchant was not found", "Online-Installment-Merchant-API.404.undefined")
        return key

    # -- applications -----------------------------------------------------------
    def create(self, body: dict[str, Any]) -> str:
        merchant = self.merchant(body)

        def number(value: Any) -> Decimal | None:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return None
            try:
                return Decimal(str(value))
            except InvalidOperation:
                return None

        total = number(body.get("priceTotal"))
        if total is None:
            raise invalid("FullPriceInCoins is missing")
        if total <= 0:
            raise invalid("FullPriceInCoins is invalid. Value must be greater then zero")  # sic
        products = body.get("products")
        if not isinstance(products, list) or not products:
            raise invalid("Product(s) was not specified")
        summed = Decimal(0)
        for product in products:
            price = number(product.get("price")) if isinstance(product, dict) else None
            if price is None:
                raise invalid("Product price is missing")
            quantity = product.get("quantity")
            if quantity is None:
                raise invalid("Product quantity is missing")
            if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
                raise invalid("Product quantity is invalid. Value must be 1 or more")
            summed += price * quantity  # ASSUMPTION: "sum of all product prices" counts quantity
        if abs(summed - total) >= Decimal("0.005"):
            raise invalid("Product price and full prices does not match")
        session = str(uuid.uuid4())
        self.applications[session] = {
            "merchant": merchant, "amount": float(total), "invoice": body.get("invoiceId"),
            "campaign": body.get("campaignId"), "products": products, "status": 0,
            "expires": time.time() + PENDING_LIFETIME, "changed": time.time(), "synced": None, "months": None,
        }
        return session

    def location(self, session: str) -> str:
        return f"{self.base_url}/Installment/InitializeNewLoan?sessionId={session}"

    def _move(self, application: dict[str, Any], status: int) -> None:
        application.update(status=status, changed=time.time())

    def get(self, session: str, merchant: str | None = None) -> dict[str, Any]:
        application = self.applications.get(session)
        if application is None or (merchant is not None and application["merchant"] != merchant):
            raise not_active()
        if application["status"] in (0, 1, 2, 5) and application["expires"] < time.time():
            self._move(application, 3)
        return application

    def confirm(self, session: str, body: dict[str, Any]) -> None:
        application = self.get(session, self.merchant(body))
        if application["status"] == 3:
            raise message(401, "Cannot confirm installment. Expired confirmation date",
                          "Online-Installment-Merchant-API.401.undefined")
        if application["status"] != 5:  # ASSUMPTION: only a customer-approved application is "active" for confirm
            raise not_active()
        self._move(application, 8)

    def cancel(self, session: str, body: dict[str, Any]) -> None:
        application = self.get(session, self.merchant(body))
        if application["status"] not in ACTIVE:  # ASSUMPTION: a disbursed application can still be cancelled (return)
            raise not_active()
        self._move(application, 7)

    def status(self, session: str, body: dict[str, Any]) -> dict[str, Any]:
        application = self.get(session, self.merchant(body))
        return {"amount": application["amount"], "contributionAmount": None, "statusId": application["status"],
                "description": STATUS[application["status"]]}

    def changes(self, body: dict[str, Any]) -> dict[str, Any]:
        key = body.get("merchantKey")
        if key not in TEST_MERCHANTS:
            raise problem(404, "Merchant was not found", "Online-Installment-Merchant-API", code="001")
        take = body.get("take")
        take = take if isinstance(take, int) and take > 0 else 100  # ASSUMPTION: default page size
        pending = [(sid, a) for sid, a in self.applications.items()
                   if a["merchant"] == key and self.get(sid)["synced"] != a["status"]]
        page = pending[:take]
        request_id = str(uuid.uuid4())
        self.syncs[request_id] = [(sid, a["status"]) for sid, a in page]
        return {"synchronizationRequestId": request_id, "totalCount": len(pending), "statusChanges": [
            {"sessionId": sid, "statusId": a["status"], "statusDescription": STATUS[a["status"]],
             "changeDate": datetime.fromtimestamp(a["changed"]).isoformat(), "amount": a["amount"],
             "contributionAmount": None} for sid, a in page]}

    def synchronise(self, body: dict[str, Any]) -> None:
        self.merchant(body)
        batch = self.syncs.pop(str(body.get("synchronizationRequestId")), None)
        if batch is None:
            raise problem(400, "Invalid SynchronizationRequestId parameter value", "Online-Installment-Merchant-API",
                          code="001", base=GUIDE)
        for session, status in batch:
            self.applications[session]["synced"] = status

    # -- what the customer does on TBC's pages (SIMULATOR ONLY) -----------------------
    def customer(self, session: str, approve: bool, months: int | None = None) -> None:
        application = self.get(session)
        if application["status"] not in (0, 1, 2):
            raise not_active()
        application["months"] = months
        if approve:
            application["expires"] = time.time() + APPROVED_LIFETIME
        self._move(application, 5 if approve else 6)


async def _json(request: Request) -> dict[str, Any]:
    """The docs send a JSON body even on GET requests."""
    try:
        body = await request.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def build_installment_router(sim: InstallmentSim, save) -> APIRouter:
    router = APIRouter(tags=["MOCK TBC Online Installment"])

    @router.post("/oauth/token")
    async def token(request: Request, authorization: str | None = Header(None)):
        form = {k: v[0] for k, v in parse_qs((await request.body()).decode(errors="replace")).items()}
        return sim.token(authorization, form)

    base = "/v1/online-installments"

    @router.post(f"{base}/applications", status_code=201)
    async def create(request: Request, response: Response, authorization: str | None = Header(None)):
        sim.bearer(authorization)
        session = sim.create(await _json(request))
        save()
        response.headers["Location"] = sim.location(session)
        return {"sessionId": session}

    @router.post(base + "/applications/{session}/confirm")
    async def confirm(session: str, request: Request, authorization: str | None = Header(None)):
        sim.bearer(authorization)
        sim.confirm(session, await _json(request))
        save()
        return {"id": None}

    @router.post(base + "/applications/{session}/cancel")
    async def cancel(session: str, request: Request, authorization: str | None = Header(None)):
        sim.bearer(authorization)
        sim.cancel(session, await _json(request))
        save()
        return {"id": None}

    @router.get(base + "/applications/{session}/status")
    async def status(session: str, request: Request, authorization: str | None = Header(None)):
        sim.bearer(authorization)
        return sim.status(session, await _json(request))

    @router.get(f"{base}/merchant/applications/status-changes")
    async def changes(request: Request, authorization: str | None = Header(None)):
        sim.bearer(authorization)
        return sim.changes(await _json(request))

    @router.post(f"{base}/merchant/applications/status-changes-sync")
    async def synchronise(request: Request, authorization: str | None = Header(None)):
        sim.bearer(authorization)
        sim.synchronise(await _json(request))
        save()
        return Response(status_code=200)

    return router
