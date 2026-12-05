"""USDC on Solana devnet through x402. Test funds only.

Like the account rail there is no hold: the money moves once, when Mandato AI
asks its signer to pay. The signer asks Mandato AI back, at the moment of
signing, whether exactly these terms are allowed (see core/solana.py).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

import httpx

from .adapter import PaymentRail, RailError, RailPayment, RailUnknown

NAME = "solana_devnet"
UNITS_PER_CENT = 10_000  # USDC has 6 decimals
INSUFFICIENT_KA = "Solana საფულეში საკმარისი თანხა არ არის"
EXPLORER = "https://explorer.solana.com/tx/{}?cluster=devnet"


def usdc(units: int) -> float:
    return units / 1_000_000


class SignerRefused(Exception):
    def __init__(self, code: str, reason: str):
        super().__init__(f"{code}: {reason}")
        self.code, self.reason = code, reason


class Signer(Protocol):
    async def pay(self, url: str, proposal_id: str, approval_token: str) -> dict[str, Any]: ...
    async def anchor(self, proposal_id: str, receipt_hash: str, payment_signature: str) -> str: ...
    async def refund(self, shop: str, units: int, proposal_id: str, payment_signature: str, refund_id: str) -> str: ...
    async def status(self, signature: str) -> dict[str, Any]: ...
    async def by_proposal(self, proposal_id: str) -> dict[str, Any]: ...
    async def balance(self) -> dict[str, Any]: ...
    async def wallet(self, address: str) -> dict[str, Any]: ...
    async def movements(self, address: str, since: float) -> dict[str, list[dict[str, Any]]]: ...


class HttpSigner:
    """The Node service in solana/ on this machine."""

    def __init__(self, base_url: str, secret: str, client: httpx.AsyncClient | None = None) -> None:
        self.client = client or httpx.AsyncClient(base_url=base_url, timeout=120)
        self.headers = {"x-mandato-signer-secret": secret}

    async def _call(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            response = await self.client.request(method, path, headers=self.headers, **kwargs)
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise RailUnknown(f"the signer did not answer: {type(exc).__name__}") from exc
        if response.status_code == 504:
            raise RailUnknown(str(body.get("error", "timeout")))
        if response.status_code == 409:
            raise SignerRefused(str(body.get("code", "ABORTED")), str(body.get("error", "")))
        if response.status_code >= 400:
            raise RailError(f"Solana: {body.get('error', response.status_code)}")
        return body

    async def pay(self, url: str, proposal_id: str, approval_token: str) -> dict[str, Any]:
        try:
            return await self._call("POST", "/pay", json={"url": url, "proposal_id": proposal_id, "approval_token": approval_token})
        except RailError as exc:  # only an explicit refusal proves nothing was sent
            raise RailUnknown(str(exc)) from exc

    async def anchor(self, proposal_id: str, receipt_hash: str, payment_signature: str) -> str:
        return (await self._call("POST", "/anchor", json={
            "proposal_id": proposal_id, "receipt_hash": receipt_hash, "payment_signature": payment_signature}))["signature"]

    async def refund(self, shop: str, units: int, proposal_id: str, payment_signature: str, refund_id: str) -> str:
        return (await self._call("POST", "/refund", json={
            "shop": shop, "amount": str(units), "proposal_id": proposal_id,
            "payment_signature": payment_signature, "refund_id": refund_id}))["signature"]

    async def status(self, signature: str) -> dict[str, Any]:
        return await self._call("GET", f"/status/{signature}")

    async def by_proposal(self, proposal_id: str) -> dict[str, Any]:
        return await self._call("GET", f"/by-proposal/{proposal_id}")

    async def balance(self) -> dict[str, Any]:
        return await self._call("GET", "/balance")

    async def wallet(self, address: str) -> dict[str, Any]:
        return await self._call("GET", f"/wallet/{address}")

    async def movements(self, address: str, since: float) -> dict[str, list[dict[str, Any]]]:
        """USDC that arrived at and left this address since the given time."""
        return await self._call("GET", f"/movements/{address}", params={"since": int(since)})


class SolanaRail(PaymentRail):
    name = NAME
    supports_hold = False
    refunds_directly = True  # the shop's wallet can send the money back, unlike a bank transfer

    def __init__(self, signer: Signer, terms: Callable[[str], dict[str, Any]],
                 paid: Callable[[str], dict[str, Any]]) -> None:
        """``terms(proposal_id)`` is what to pay and with which approval; ``paid(signature)`` what was paid."""
        self.signer, self.terms, self.paid = signer, terms, paid
        self.results: dict[str, dict[str, Any]] = {}  # payment signature -> what the signer reported
        self.refunded: dict[str, dict[str, Any]] = {}  # refund signature -> amount
        self.history: dict[str, list[dict[str, Any]]] = {}  # payment -> refunds the signer knows went through

    async def authorise(self, token: str, amount_minor: int, reference: str) -> RailPayment:
        terms = self.terms(reference)
        try:
            out = await self.signer.pay(terms["url"], reference, terms["approval_token"])
        except SignerRefused as exc:
            raise RailError(INSUFFICIENT_KA if exc.code == "INSUFFICIENT"
                            else f"Mandato AI-მ ხელი არ მოაწერა: {exc.reason}") from exc
        try:  # from here on money may have moved: a failed lookup is "unknown", never "failed"
            found = await self.signer.status(out["signature"])
        except (RailError, SignerRefused) as exc:
            raise RailUnknown(f"payment {out['signature']} could not be looked up: {exc}") from exc
        if not found.get("found") or found.get("status") not in ("confirmed", "finalized") or found.get("failed"):
            raise RailUnknown(f"payment {out['signature']} is not confirmed yet")
        self.results[out["signature"]] = out
        return RailPayment("captured", out["signature"], amount_minor, raw_status=found["status"])

    async def capture(self, rail_payment_id: str, amount_minor: int) -> RailPayment:
        return await self.status(rail_payment_id)

    async def cancel(self, rail_payment_id: str) -> RailPayment:
        return await self.status(rail_payment_id)  # settled money cannot be cancelled, only refunded

    async def refund(self, rail_payment_id: str, amount_minor: int, units: int | None = None) -> RailPayment:
        paid = self.paid(rail_payment_id)
        remaining = paid["total_minor"] - paid["refunded_minor"]
        if units is None:  # the same share of the USDC as of the lari; the last refund returns exactly what is left
            units = (paid["units"] - paid["refunded_units"] if amount_minor >= remaining
                     else paid["units"] * amount_minor // paid["total_minor"])
        try:
            signature = await self.signer.refund(
                paid["shop"], units, paid["proposal_id"], rail_payment_id, str(paid["refunded_minor"]))
        except SignerRefused as exc:
            raise RailError(f"Solana refund refused: {exc.reason}") from exc
        total = paid["refunded_minor"] + amount_minor
        self.refunded[signature] = {"signature": signature, "units": units}
        return RailPayment("refunded" if total >= paid["total_minor"] else "partially_refunded", rail_payment_id,
                           paid["total_minor"], total, raw_status=signature)

    async def status(self, rail_payment_id: str) -> RailPayment:
        try:
            found = await self.signer.status(rail_payment_id)
        except SignerRefused as exc:
            raise RailError(exc.reason) from exc
        paid = self.paid(rail_payment_id)
        self.history = {rail_payment_id: found.get("refunds", [])}
        if not found.get("found"):
            return RailPayment("pending", rail_payment_id, paid["total_minor"], raw_status="not found")
        if found.get("failed"):
            return RailPayment("declined", rail_payment_id, paid["total_minor"], raw_status="failed on chain")
        returned = int(found.get("refunded_units", 0))
        if not returned:
            return RailPayment("captured", rail_payment_id, paid["total_minor"], raw_status=str(found.get("status")))
        full = returned >= paid["units"]
        refunded = paid["total_minor"] if full else paid["total_minor"] * returned // paid["units"]
        return RailPayment("refunded" if full else "partially_refunded", rail_payment_id, paid["total_minor"],
                           refunded, raw_status=str(found.get("status")))
