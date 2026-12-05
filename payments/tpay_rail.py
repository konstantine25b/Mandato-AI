"""Client for the TBC E-Commerce (tpay) API. Points at the MOCK simulator by default."""

from __future__ import annotations

import time
from typing import Any

import httpx

from common.money import to_gel, to_minor

from .adapter import PaymentRail, RailError, RailPayment, RailUnknown

_STATES = {
    "Created": "pending",
    "Processing": "pending",
    "PaymentCompletionProcessing": "pending",
    "CancelPaymentProcessing": "pending",
    "WaitingConfirm": "held",
    "Succeeded": "captured",
    "Failed": "declined",
    "Expired": "expired",
    "PartialReturned": "partially_refunded",
    "Returned": "refunded",
}


class TpayRail(PaymentRail):
    name = "tbc_card_sim"
    supports_hold = True

    def __init__(
        self, client: httpx.AsyncClient, apikey: str, client_id: str, client_secret: str, callback_url: str | None = None
    ) -> None:
        self.client = client
        self.apikey, self.client_id, self.client_secret = apikey, client_id, client_secret
        self.callback_url = callback_url
        self._token: tuple[str, float] | None = None

    async def _request(self, method: str, path: str, *, retry_auth: bool = True, **kwargs: Any) -> httpx.Response:
        headers = {"apikey": self.apikey, "Authorization": f"Bearer {await self._access_token()}"}
        try:
            response = await self.client.request(method, path, headers=headers, **kwargs)
        except httpx.HTTPError as exc:
            raise RailUnknown(f"bank unreachable: {type(exc).__name__}") from exc
        if response.status_code == 401 and retry_auth:
            self._token = None
            return await self._request(method, path, retry_auth=False, **kwargs)
        if response.status_code >= 500:
            raise RailUnknown(f"bank error {response.status_code}")
        return response

    async def _access_token(self) -> str:
        if self._token and self._token[1] > time.time() + 60:
            return self._token[0]
        try:
            response = await self.client.post(
                "/v1/tpay/access-token",
                headers={"apikey": self.apikey},
                data={"client_id": self.client_id, "client_secret": self.client_secret},
            )
        except httpx.HTTPError as exc:
            raise RailUnknown(f"bank unreachable: {type(exc).__name__}") from exc
        if response.status_code >= 500:
            raise RailUnknown(f"bank error {response.status_code}")
        if response.status_code != 200:
            raise RailError(f"bank rejected merchant credentials ({response.status_code})")
        body = response.json()
        self._token = (body["access_token"], time.time() + body["expires_in"])
        return self._token[0]

    @staticmethod
    def _parse(body: dict[str, Any]) -> RailPayment:
        state = _STATES.get(body["status"], "pending")
        refunded = to_minor(body.get("returnedAmount") or 0)
        # A released pre-authorisation was never captured.
        if state == "refunded" and not body.get("confirmedAmount"):
            state, refunded = "cancelled", 0
        return RailPayment(
            state=state,
            rail_payment_id=body["payId"],
            amount_minor=to_minor(body["amount"]),
            refunded_minor=refunded,
            result_code=body.get("resultCode"),
            raw_status=body["status"],
        )

    @staticmethod
    def _reason(response: httpx.Response) -> str:
        try:
            body = response.json()
            return f"{body.get('detail')} ({body.get('systemCode')})"
        except ValueError:
            return f"HTTP {response.status_code}"

    async def create_card_registration(self, amount_minor: int, return_url: str, reference: str) -> tuple[str, str]:
        """Strong-authentication step: a small pre-authorisation that saves the card."""
        response = await self._request(
            "POST", "/v1/tpay/payments",
            json={
                "amount": {"currency": "GEL", "total": to_gel(amount_minor)},
                "returnurl": return_url, "preAuth": True, "saveCard": True,
                "merchantPaymentId": reference, "language": "KA",
            },
        )
        if response.status_code != 200:
            raise RailError(self._reason(response))
        body = response.json()
        approval = next(link["uri"] for link in body["links"] if link["rel"] == "approval_url")
        return body["payId"], approval

    async def saved_card(self, pay_id: str) -> dict[str, str] | None:
        response = await self._request("GET", f"/v1/tpay/payments/{pay_id}")
        if response.status_code != 200:
            raise RailError(self._reason(response))
        return response.json().get("recurringCard")

    async def authorise(self, token: str, amount_minor: int, reference: str) -> RailPayment:
        body: dict[str, Any] = {
            "recId": token,
            "money": {"amount": to_gel(amount_minor), "currency": "GEL"},
            "preAuth": True,
            "initiator": "merchant",
            "merchantPaymentId": reference,
        }
        if self.callback_url:
            body["callbackUrl"] = self.callback_url
        response = await self._request("POST", "/v1/tpay/payments/execution", json=body)
        if response.status_code == 200:
            return self._parse(response.json())
        problem = response.json() if "json" in response.headers.get("content-type", "") else {}
        if problem.get("resultCode"):
            return RailPayment("declined", None, amount_minor, result_code=problem["resultCode"], raw_status="Failed")
        raise RailError(self._reason(response))

    async def status(self, rail_payment_id: str) -> RailPayment:
        response = await self._request("GET", f"/v1/tpay/payments/{rail_payment_id}")
        if response.status_code != 200:
            raise RailError(self._reason(response))
        return self._parse(response.json())

    async def capture(self, rail_payment_id: str, amount_minor: int) -> RailPayment:
        response = await self._request(
            "POST", f"/v1/tpay/payments/{rail_payment_id}/completion", json={"amount": to_gel(amount_minor)}
        )
        if response.status_code != 200:
            raise RailError(self._reason(response))
        return await self.status(rail_payment_id)  # always confirm with a GET

    async def cancel(self, rail_payment_id: str) -> RailPayment:
        response = await self._request("POST", f"/v1/tpay/payments/{rail_payment_id}/cancel", json={})
        if response.status_code != 200:
            raise RailError(self._reason(response))
        return await self.status(rail_payment_id)

    async def refund(self, rail_payment_id: str, amount_minor: int) -> RailPayment:
        response = await self._request(
            "POST", f"/v1/tpay/payments/{rail_payment_id}/cancel", json={"amount": to_gel(amount_minor)}
        )
        if response.status_code != 200:
            raise RailError(self._reason(response))
        return await self.status(rail_payment_id)
