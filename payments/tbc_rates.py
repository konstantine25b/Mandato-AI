"""Client for TBC Exchange Rates API v1. Point ``TBC_BASE_URL`` at TBC's test host to use it there."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import httpx

from .tbc_client import TbcError, TbcUnavailable, call

BASE = "/v1/exchange-rates"


@dataclass(frozen=True)
class CommercialRate:
    currency: str
    buy: float
    sell: float


@dataclass(frozen=True)
class OfficialRate:
    currency: str
    value: float


@dataclass(frozen=True)
class Conversion:
    source: str
    target: str
    amount: float
    value: float


class TbcRates:
    def __init__(self, client: httpx.AsyncClient, apikey: str) -> None:
        self.client, self.apikey = client, apikey

    async def _get(self, path: str, params: dict) -> object:
        response = await call(self.client, "GET", BASE + path, headers={"apikey": self.apikey},
                              params={k: v for k, v in params.items() if v is not None})
        try:
            return response.json()
        except ValueError:
            raise TbcUnavailable("unreadable answer") from None

    async def commercial(self, currencies: list[str] | None = None) -> list[CommercialRate]:
        body = await self._get("/commercial", {"currency": ",".join(currencies) if currencies else None})
        try:
            return [CommercialRate(r["currency"], float(r["buy"]), float(r["sell"])) for r in body["commercialRatesList"]]
        except (KeyError, TypeError, ValueError):
            raise TbcUnavailable("unexpected rate list") from None

    async def official(self, currencies: list[str] | None = None, day: date | None = None) -> list[OfficialRate]:
        body = await self._get("/nbg", {"currency": ",".join(currencies) if currencies else None,
                                        "date": day.isoformat() if day else None})
        try:
            return [OfficialRate(r["currency"], float(r["value"])) for r in body]
        except (KeyError, TypeError, ValueError):
            raise TbcUnavailable("unexpected rate list") from None

    async def convert(self, amount: float, source: str, target: str, official: bool = False) -> Conversion:
        body = await self._get("/nbg/convert" if official else "/commercial/convert",
                               {"amount": amount, "from": source, "to": target})
        try:
            return Conversion(body["from"], body["to"], float(body["amount"]), float(body["value"]))
        except (KeyError, TypeError, ValueError):
            raise TbcUnavailable("unexpected conversion") from None


__all__ = ["CommercialRate", "Conversion", "OfficialRate", "TbcError", "TbcRates", "TbcUnavailable"]
