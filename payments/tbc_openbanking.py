"""Client for TBC Open Banking recurring payments (account-to-account).

Tested against the MOCK only. There is no hold on this rail: ``authorise`` moves
the money, so Mandato AI calls it only after the decision is AUTO or the user approved.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx

from common.money import to_gel, to_minor

from .adapter import PaymentRail, RailError, RailPayment, RailUnknown

_STATES = {"ACSC": "captured", "ACCC": "captured", "RJCT": "declined", "RCVD": "pending", "ACTC": "pending", "PDNG": "pending"}


class OpenBankingRail(PaymentRail):
    name = "tbc_openbanking_sim"
    supports_hold = False

    def __init__(self, client: httpx.AsyncClient, token: str) -> None:
        self.client, self.token = client, token

    async def _request(self, method: str, path: str, request_id: str | None = None, **kwargs: Any) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self.token}", "X-Request-ID": request_id or str(uuid.uuid4())}
        try:
            response = await self.client.request(method, path, headers=headers, **kwargs)
        except httpx.HTTPError as exc:
            raise RailUnknown(f"bank unreachable: {type(exc).__name__}") from exc
        if response.status_code >= 500:
            raise RailUnknown(f"bank error {response.status_code}")
        return response

    @staticmethod
    def _parse(body: dict[str, Any]) -> RailPayment:
        return RailPayment(
            state=_STATES.get(body["transactionStatus"], "pending"),
            rail_payment_id=body["paymentId"],
            amount_minor=to_minor(body["instructedAmount"]["amount"]),
            result_code=body.get("psuMessage"),
            raw_status=body["transactionStatus"],
        )

    async def create_consent(self, debtor_iban: str, maximum_minor: int, creditor_iban: str, creditor: str) -> str:
        response = await self._request(
            "POST", "/v2/recurring-payments/domestic",
            json={
                "debtorAccount": {"iban": debtor_iban},
                "creditorAccount": {"iban": creditor_iban},
                "creditorName": creditor,
                "maximumAmount": {"currency": "GEL", "amount": f"{to_gel(maximum_minor):.2f}"},
            },
        )
        if response.status_code != 201:
            raise RailError(response.json().get("detail", "consent refused"))
        return response.json()["paymentId"]

    async def authorise(self, token: str, amount_minor: int, reference: str) -> RailPayment:
        # The same reference yields the same X-Request-ID, so a retry cannot pay twice.
        request_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"mandato:{reference}"))
        response = await self._request(
            "POST", f"/v2/recurring-payments/domestic/{token}/initiations", request_id,
            json={
                "instructedAmount": {"currency": "GEL", "amount": f"{to_gel(amount_minor):.2f}"},
                "paymentIdentification": {"endToEndId": reference[:35], "instructionId": reference[:35]},
            },
        )
        if response.status_code != 201:
            raise RailError(response.json().get("detail", "initiation refused"))
        return self._parse(response.json())

    async def status(self, rail_payment_id: str) -> RailPayment:
        response = await self._request("GET", f"/0.8/v1/payments/domestic/{rail_payment_id}")
        if response.status_code != 200:
            raise RailError(response.json().get("detail", "unknown payment"))
        return self._parse(response.json())

    async def capture(self, rail_payment_id: str, amount_minor: int) -> RailPayment:
        return await self.status(rail_payment_id)  # nothing to capture: already sent

    async def cancel(self, rail_payment_id: str) -> RailPayment:
        raise RailError("an executed bank transfer cannot be cancelled; ask the merchant for a refund")

    async def refund(self, rail_payment_id: str, amount_minor: int) -> RailPayment:
        raise RailError("bank transfers are refunded by the merchant; a refund request is required")
