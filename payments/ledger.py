"""MOCK bank ledger: fake cards and accounts with balances and holds. No real money."""

from __future__ import annotations

from dataclasses import dataclass, replace


@dataclass
class Instrument:
    id: str
    kind: str  # "card" | "account"
    label: str
    mask: str
    balance_minor: int
    state: str = "active"  # active | expired | restricted | inactive | fraud
    held_minor: int = 0

    @property
    def available_minor(self) -> int:
        return self.balance_minor - self.held_minor


# Result codes are the ones TBC publishes at developers.tbcbank.ge/docs/result-code
STATE_RESULT_CODES = {
    "expired": "decline_expired_card",
    "restricted": "decline_restricted_card",
    "inactive": "decline_card_not_effective",
    "fraud": "decline_suspected_fraud",
}

_SEED = (
    Instrument("card_visa", "card", "Visa", "400000******1111", 200_000),
    Instrument("card_mc_low", "card", "Mastercard (მცირე ნაშთი)", "520000******2222", 10_000),
    Instrument("card_expired", "card", "Visa (ვადაგასული)", "400000******0069", 100_000, "expired"),
    Instrument("card_blocked", "card", "Visa (დაბლოკილი)", "400000******0002", 100_000, "restricted"),
    Instrument("acct_current", "account", "მიმდინარე ანგარიში", "GE00TB0000000000000001", 150_000),
)


class Ledger:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.instruments: dict[str, Instrument] = {i.id: replace(i) for i in _SEED}
        self.forced_result: str | None = None

    def check(self, instrument_id: str, amount_minor: int) -> str:
        """Return a TBC result code: ``approved`` or a ``decline_*`` value."""
        if self.forced_result:
            code, self.forced_result = self.forced_result, None
            return code
        inst = self.instruments.get(instrument_id)
        if inst is None:
            return "decline_invalid_card_number"
        if inst.state != "active":
            return STATE_RESULT_CODES[inst.state]
        if amount_minor > inst.available_minor:
            return "decline_not_sufficient_funds"
        return "approved"

    def hold(self, instrument_id: str, amount_minor: int) -> None:
        self.instruments[instrument_id].held_minor += amount_minor

    def release(self, instrument_id: str, amount_minor: int) -> None:
        self.instruments[instrument_id].held_minor -= amount_minor

    def debit(self, instrument_id: str, amount_minor: int) -> None:
        self.instruments[instrument_id].balance_minor -= amount_minor

    def credit(self, instrument_id: str, amount_minor: int) -> None:
        self.instruments[instrument_id].balance_minor += amount_minor
