"""Client for TBC Online Installment API v1, and the payment rail Mandato AI drives it through."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx

from common.money import to_gel, to_minor

from .adapter import PaymentRail, RailError, RailPayment, RailUnknown
from .tbc_client import TbcError, TbcUnavailable, call

BASE = "/v1/online-installments"


class InstallmentNotActive(TbcError):
    """"Active installment with sessionId not exists"."""


class ConfirmationExpired(TbcError):
    """"Cannot confirm installment. Expired confirmation date"."""


def _typed(status: int, body: Any) -> TbcError:
    error = TbcError(status, body)
    if error.title.startswith("Active installment with sessionId not exists"):
        return InstallmentNotActive(status, body)
    if error.title.startswith("Cannot confirm installment. Expired confirmation date"):
        return ConfirmationExpired(status, body)
    return error


@dataclass(frozen=True)
class Application:
    session_id: str
    redirect_url: str


@dataclass(frozen=True)
class ApplicationStatus:
    status_id: int
    description: str
    amount_minor: int


class TbcInstallments:
    def __init__(self, client: httpx.AsyncClient, apikey: str, secret: str, merchant_key: str, campaign_id: str):
        self.client, self.apikey, self.secret = client, apikey, secret
        self.merchant_key, self.campaign_id = merchant_key, campaign_id
        self._token, self._expires = "", 0.0

    async def token(self) -> str:
        if self._expires < time.time():
            response = await call(self.client, "POST", "/oauth/token", _typed, auth=(self.apikey, self.secret),
                                  data={"grant_type": "client_credentials", "scope": "online_installments"})
            try:
                body = response.json()
                self._token = body["access_token"]
                self._expires = time.time() + max(int(body["expires_in"]) - 60, 0)
            except (KeyError, TypeError, ValueError):
                raise TbcUnavailable("unexpected token answer") from None
        return self._token

    async def _call(self, method: str, path: str, body: dict) -> httpx.Response:
        for attempt in (1, 2):
            headers = {"authorization": f"Bearer {await self.token()}"}
            try:
                return await call(self.client, method, BASE + path, _typed, headers=headers, json=body)
            except TbcError as exc:
                if attempt == 1 and exc.title == "Invalid access-token":
                    self._expires = 0.0  # the bank dropped the token: ask for a new one once
                    continue
                raise
        raise AssertionError("unreachable")

    async def create(self, price_total_minor: int, products: list[dict], invoice_id: str) -> Application:
        response = await self._call("POST", "/applications", {
            "merchantKey": self.merchant_key, "campaignId": self.campaign_id, "invoiceId": invoice_id,
            "priceTotal": to_gel(price_total_minor), "products": products,
        })
        try:
            return Application(str(response.json()["sessionId"]), response.headers.get("location", ""))
        except (KeyError, TypeError, ValueError):
            raise TbcUnavailable("application without a sessionId") from None

    async def confirm(self, session_id: str) -> None:
        await self._call("POST", f"/applications/{session_id}/confirm", {"merchantKey": self.merchant_key})

    async def cancel(self, session_id: str) -> None:
        await self._call("POST", f"/applications/{session_id}/cancel", {"merchantKey": self.merchant_key})

    async def status(self, session_id: str) -> ApplicationStatus:
        response = await self._call("GET", f"/applications/{session_id}/status", {"merchantKey": self.merchant_key})
        try:
            body = response.json()
            return ApplicationStatus(int(body["statusId"]), str(body["description"]), to_minor(body["amount"]))
        except (KeyError, TypeError, ValueError):
            raise TbcUnavailable("unexpected status answer") from None

    async def status_changes(self, take: int = 100) -> dict[str, Any]:
        return (await self._call("GET", "/merchant/applications/status-changes",
                                 {"merchantKey": self.merchant_key, "take": take})).json()

    async def synchronise(self, request_id: str) -> None:
        await self._call("POST", "/merchant/applications/status-changes-sync",
                         {"merchantKey": self.merchant_key, "synchronizationRequestId": request_id})


# statusId -> what it means for the money
_STATES = {0: "held", 1: "held", 2: "held", 5: "held", 10: "held", 11: "held", 12: "held", 13: "held",
           3: "expired", 4: "cancelled", 6: "declined", 7: "cancelled", 8: "captured", 9: "captured"}


class InstallmentRail(PaymentRail):
    """A loan application seen as a payment: open = nothing paid yet, confirm = the shop is paid.

    The sessionId is the payment id. Mandato AI never starts one on its own.
    """

    name = "installment"
    supports_hold = True

    def __init__(self, client: TbcInstallments) -> None:
        self.client = client

    async def authorise(self, token: str, amount_minor: int, reference: str) -> RailPayment:
        raise RailError("an installment is never opened automatically")

    async def status(self, rail_payment_id: str) -> RailPayment:
        try:
            now = await self.client.status(rail_payment_id)
        except InstallmentNotActive:
            return RailPayment("cancelled", rail_payment_id, raw_status="not active")
        except TbcError as exc:
            raise RailError(exc.title) from exc
        except TbcUnavailable as exc:
            raise RailUnknown(str(exc)) from exc
        state = _STATES.get(now.status_id, "pending")
        return RailPayment(state, rail_payment_id, amount_minor=now.amount_minor,
                           refunded_minor=0, result_code=str(now.status_id), raw_status=now.description)

    async def capture(self, rail_payment_id: str, amount_minor: int) -> RailPayment:
        try:
            await self.client.confirm(rail_payment_id)
        except TbcError as exc:
            raise RailError(exc.title) from exc
        except TbcUnavailable as exc:
            raise RailUnknown(str(exc)) from exc
        return RailPayment("captured", rail_payment_id, amount_minor=amount_minor, raw_status="confirmed")

    async def cancel(self, rail_payment_id: str) -> RailPayment:
        try:
            await self.client.cancel(rail_payment_id)
        except InstallmentNotActive:
            return await self.status(rail_payment_id)  # already closed: say how
        except TbcError as exc:
            raise RailError(exc.title) from exc
        except TbcUnavailable as exc:
            raise RailUnknown(str(exc)) from exc
        return RailPayment("cancelled", rail_payment_id, raw_status="cancelled by merchant")

    async def refund(self, rail_payment_id: str, amount_minor: int) -> RailPayment:
        """A return cancels the whole application; TBC documents no partial one."""
        current = await self.status(rail_payment_id)
        if amount_minor != current.amount_minor:
            raise RailError("an installment can only be cancelled in full")
        await self.cancel(rail_payment_id)
        return RailPayment("refunded", rail_payment_id, amount_minor=amount_minor, refunded_minor=amount_minor,
                           raw_status="application cancelled")
