"""MOCK of TBC Exchange Rates API v1, following developers.tbcbank.ge. No real rates.

https://developers.tbcbank.ge/docs/exchangerates-overview
"""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Callable
from datetime import date

from fastapi import APIRouter, Header, Query

from .tbc_errors import problem

SYSTEM = "exchange-rates"
# invented mid rates for one unit, in GEL
# ASSUMPTION: every currency is quoted per 1 unit (the docs only show EUR and USD).
_MID = {"USD": 2.7050, "EUR": 3.1520, "GBP": 3.6480, "TRY": 0.0648, "CHF": 3.3840}
BUY_SPREAD, SELL_SPREAD = 0.0125, 0.0135


def _fault(status: int, title: str, *, detail: str | None = None):
    return problem(status, title, SYSTEM, detail=detail)


def invalid_input():
    return _fault(400, "Invalid input parameter.")


def unknown_currency(code: str):
    return _fault(500, f"Invalid currency code: `{code}`")  # 500, as the reference documents it


def official_rate(currency: str, day: date) -> float:
    """Moves by at most half a percent, the same way all day."""
    seed = int(hashlib.sha256(f"{day.isoformat()}:{currency}".encode()).hexdigest()[:8], 16)
    return round(_MID[currency] * (1 + (seed % 1001 - 500) / 100_000), 4)


def commercial_rate(currency: str, day: date) -> tuple[float, float]:
    mid = official_rate(currency, day)
    return round(mid * (1 - BUY_SPREAD), 4), round(mid * (1 + SELL_SPREAD), 4)


class RatesSim:
    def __init__(self, apikey: str, today: Callable[[], date] = date.today) -> None:
        self.apikey, self.today = apikey, today

    def authorise(self, apikey: str | None) -> None:
        if not apikey or not secrets.compare_digest(apikey.encode(), self.apikey.encode()):
            raise problem(401, "Invalid Api Key", SYSTEM, detail="Please make sure api key is valid")

    def wanted(self, currency: str | None) -> list[str]:
        if currency is None or not currency.strip():
            return sorted(_MID)
        codes = [c.strip().upper() for c in currency.split(",") if c.strip()]
        for code in codes:
            if code not in _MID:
                raise unknown_currency(code)
        return codes

    def convert(self, amount: str | None, source: str | None, target: str | None, commercial: bool) -> dict:
        try:
            value = float(amount) if amount not in (None, "") else None
        except ValueError:
            raise invalid_input() from None
        if value is None or not value > 0 or value > 1e12:
            raise _fault(400, "'Amount' must not be empty.'Amount' must be greater than '0'.")
        if not source or not target:
            raise invalid_input()
        source, target = source.strip().upper(), target.strip().upper()
        for code in (source, target):
            if code != "GEL" and code not in _MID:
                raise unknown_currency(code)
        day = self.today()

        def in_gel(code: str, buying: bool) -> float:
            if code == "GEL":
                return 1.0
            if not commercial:
                return official_rate(code, day)
            return commercial_rate(code, day)[0 if buying else 1]  # the bank buys what you hand it

        result = value if source == target else value * in_gel(source, True) / in_gel(target, False)
        return {"from": source, "to": target, "amount": value, "value": round(result, 5)}


def build_rates_router(sim: RatesSim) -> APIRouter:
    router = APIRouter(prefix="/v1/exchange-rates", tags=["MOCK TBC Exchange Rates"])

    @router.get("/commercial")
    async def commercial(currency: str | None = None, apikey: str | None = Header(None)):
        sim.authorise(apikey)
        day = sim.today()
        rows = [{"currency": c, "buy": commercial_rate(c, day)[0], "sell": commercial_rate(c, day)[1]}
                for c in sim.wanted(currency)]
        return {"base": "GEL", "commercialRatesList": rows}

    @router.get("/commercial/convert")
    async def commercial_convert(
        amount: str | None = None, source: str | None = Query(None, alias="from"), to: str | None = None,
        apikey: str | None = Header(None),
    ):
        sim.authorise(apikey)
        return sim.convert(amount, source, to, commercial=True)

    @router.get("/nbg")
    async def official(currency: str | None = None, day: str | None = Query(None, alias="date"),
                       apikey: str | None = Header(None)):
        sim.authorise(apikey)
        if day:
            try:
                wanted_day = date.fromisoformat(day)
            except ValueError:
                raise invalid_input() from None
            if wanted_day > sim.today():  # ASSUMPTION: a date with no published rate is an invalid input
                raise invalid_input()
        else:
            wanted_day = sim.today()
        return [{"currency": c, "value": official_rate(c, wanted_day)} for c in sim.wanted(currency)]

    @router.get("/nbg/convert")
    async def official_convert(
        amount: str | None = None, source: str | None = Query(None, alias="from"), to: str | None = None,
        apikey: str | None = Header(None),
    ):
        sim.authorise(apikey)
        return sim.convert(amount, source, to, commercial=False)

    @router.get("/{rest:path}")
    async def unknown(rest: str):
        raise problem(404, "Not Found", SYSTEM, detail="")

    return router
