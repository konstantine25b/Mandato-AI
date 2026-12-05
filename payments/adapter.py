"""One payment interface for Mandato AI, with a backend per rail.

Every method returns the bank's own view of the payment. When the bank cannot be
reached or answers with a server error, ``RailUnknown`` is raised: the caller
must then look the payment up instead of assuming success or failure.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Literal

RailState = Literal["held", "captured", "declined", "cancelled", "refunded", "partially_refunded", "pending", "expired"]


@dataclass(frozen=True)
class RailPayment:
    state: RailState
    rail_payment_id: str | None
    amount_minor: int = 0
    refunded_minor: int = 0
    result_code: str | None = None
    raw_status: str = ""


class RailError(Exception):
    """The bank refused the operation; nothing changed."""


class RailUnknown(Exception):
    """Outcome unknown (timeout or server error). Reconcile before doing anything else."""


class PaymentRail(ABC):
    name: str
    supports_hold: bool

    @abstractmethod
    async def authorise(self, token: str, amount_minor: int, reference: str) -> RailPayment:
        """Reserve the money (card rail) or send it (account rail) using a saved mandate token."""

    @abstractmethod
    async def capture(self, rail_payment_id: str, amount_minor: int) -> RailPayment: ...

    @abstractmethod
    async def cancel(self, rail_payment_id: str) -> RailPayment: ...

    @abstractmethod
    async def refund(self, rail_payment_id: str, amount_minor: int) -> RailPayment: ...

    @abstractmethod
    async def status(self, rail_payment_id: str) -> RailPayment: ...
