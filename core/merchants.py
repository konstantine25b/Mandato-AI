"""Mandato AI's merchant registry and its client for the shops.

Trust tiers belong to Mandato AI; a shop cannot declare itself trusted. The signing key
is pinned the first time a merchant is seen.
"""

from __future__ import annotations

import json
import asyncio
import re
import time
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import httpx
import jwt
from pydantic import ValidationError

from common.crypto import verify_jws
from common.schemas import Checkout, Product
from common.shop_directory import SHOPS, delivery_fee_minor
from payments.tbc_rates import TbcError, TbcRates, TbcUnavailable

from .db import Database


@dataclass(frozen=True)
class MerchantInfo:
    id: str
    name: str
    tier: str  # trusted | standard | low
    website: str
    payee_iban: str


REGISTRY = {
    shop_id: MerchantInfo(shop_id, info.name, info.tier, f"http://{shop_id}.test.ge", f"GE00TB{number:016d}")
    for number, (shop_id, info) in enumerate(SHOPS.items(), start=11)
}

_SAFE_ID = re.compile(r"[A-Za-z0-9_\-]{1,80}")


class MerchantError(Exception):
    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


RATE_TTL = 600  # seconds
RATE_TYPE = "TBC commercial sell"


def _converted(minor: int, rate: float) -> int:
    return int((Decimal(minor) * Decimal(str(rate))).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


class Merchants:
    def __init__(
        self, db: Database, clients: dict[str, httpx.AsyncClient], token: str, rates: TbcRates | None = None
    ) -> None:
        self.db, self.clients, self.token, self.rates = db, clients, token, rates
        self._cache: dict[str, tuple[float, float]] = {}  # currency -> (commercial sell rate, fetched at)

    # -- foreign prices -----------------------------------------------------------
    async def rate(self, currency: str) -> tuple[float, float]:
        """(TBC commercial SELL rate, when it was read): what buying this currency costs the customer."""
        if currency == "GEL":
            return 1.0, time.time()
        cached = self._cache.get(currency)
        if cached and time.time() - cached[1] < RATE_TTL:
            return cached
        if self.rates is None:
            raise MerchantError("FX_UNAVAILABLE", "no exchange rate source")
        try:
            found = {r.currency: r.sell for r in await self.rates.commercial([currency])}
            sell = found[currency]
        except (TbcError, TbcUnavailable, KeyError) as exc:
            raise MerchantError("FX_UNAVAILABLE", str(exc)) from exc
        if not sell > 0:
            raise MerchantError("FX_UNAVAILABLE", "bad rate")
        self._cache[currency] = (sell, time.time())
        return self._cache[currency]

    def delivery_fee_gel_minor(self, merchant_id: str, subtotal_gel_minor: int) -> int:
        """The shop's delivery fee for a cart worth this much, in tetri (rates must already be read)."""
        currency = SHOPS[merchant_id].currency
        sell = self._cache.get(currency, (1.0, 0.0))[0] if currency != "GEL" else 1.0
        return _converted(delivery_fee_minor(merchant_id, int(subtotal_gel_minor / sell)), sell)

    async def in_gel(self, checkout: Checkout) -> Checkout:
        """Everything Mandato AI judges is GEL. The original amount and the rate used travel along."""
        if checkout.currency == "GEL":
            return checkout
        sell, at = await self.rate(checkout.currency)
        lines = [line.model_copy(update={
            "unit_price_minor": _converted(line.unit_price_minor, sell),
            "product": line.product.model_copy(update={"price_minor": _converted(line.product.price_minor, sell)}),
        }) for line in checkout.line_items]
        shipping = _converted(checkout.shipping_minor, sell)
        total = sum(l.unit_price_minor * l.quantity for l in lines) + shipping
        original = sum(l.unit_price_minor * l.quantity for l in checkout.line_items) + checkout.shipping_minor
        if original != checkout.total_minor:  # keep a wrong total wrong, so the hard limit still sees it
            total += _converted(checkout.total_minor - original, sell) or 1
        fx = {"currency": checkout.currency, "amount_minor": checkout.total_minor, "rate": sell,
              "rate_type": RATE_TYPE, "at": int(at), "total_gel_minor": total,
              "unit_prices_minor": [l.unit_price_minor for l in checkout.line_items],
              "shipping_minor": checkout.shipping_minor}
        return checkout.model_copy(update={
            "currency": "GEL", "line_items": lines, "shipping_minor": shipping, "total_minor": total, "fx": fx})

    async def _call(self, merchant_id: str, method: str, path: str, **kwargs: Any) -> Any:
        if merchant_id not in self.clients:
            raise MerchantError("UNKNOWN_MERCHANT", merchant_id)
        try:
            response = await self.clients[merchant_id].request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise MerchantError("MERCHANT_UNREACHABLE", type(exc).__name__) from exc
        if response.status_code >= 400:
            try:
                body = response.json()
                raise MerchantError(body.get("code", "MERCHANT_ERROR"), body.get("detail", ""))
            except ValueError as exc:
                raise MerchantError("MERCHANT_ERROR", f"HTTP {response.status_code}") from exc
        try:
            return response.json()
        except ValueError as exc:
            raise MerchantError("MERCHANT_BAD_RESPONSE", path) from exc

    async def public_key(self, merchant_id: str) -> dict[str, str]:
        row = self.db.one("SELECT public_jwk_json FROM merchants WHERE id = ?", (merchant_id,))
        if row:
            return row["public_jwk"]
        profile = await self._call(merchant_id, "GET", "/.well-known/ucp")
        try:
            jwk = dict(profile["signing_keys"][0])
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise MerchantError("MERCHANT_BAD_RESPONSE", "no signing key") from exc
        # two payments may meet a new shop at once: the first key stored is the one that stays pinned
        self.db.execute("INSERT OR IGNORE INTO merchants (id, name, public_jwk_json) VALUES (?, ?, ?)",
                        (merchant_id, REGISTRY[merchant_id].name, json.dumps(jwk)))
        return self.db.one("SELECT public_jwk_json FROM merchants WHERE id = ?", (merchant_id,))["public_jwk"]

    async def verify_checkout(self, merchant_id: str, token: str) -> Checkout:
        """The only way a price enters Mandato AI: from a checkout the merchant signed."""
        if merchant_id not in REGISTRY:
            raise MerchantError("UNKNOWN_MERCHANT", merchant_id)
        jwk = await self.public_key(merchant_id)
        try:
            payload = verify_jws(token, jwk, typ="checkout+jwt")
            if payload.get("fx") is not None:
                raise MerchantError("MERCHANT_BAD_RESPONSE", "only Mandato AI converts currencies")
            checkout = Checkout(**payload)
        except jwt.ExpiredSignatureError as exc:
            raise MerchantError("CHECKOUT_EXPIRED", "the signed checkout has expired") from exc
        except (jwt.InvalidTokenError, ValidationError) as exc:
            raise MerchantError("BAD_CHECKOUT_SIGNATURE", type(exc).__name__) from exc
        if checkout.merchant_id != merchant_id:
            raise MerchantError("MERCHANT_MISMATCH", checkout.merchant_id)
        if checkout.currency != SHOPS[merchant_id].currency:
            raise MerchantError("CURRENCY_MISMATCH", checkout.currency)
        return await self.in_gel(checkout)

    async def market(self, merchant_ids: list[str]) -> dict[str, list[Product]]:
        """Structured catalogs of several shops; an unreachable shop is simply left out."""

        async def fetch(merchant_id: str) -> tuple[str, list[Product]]:
            try:
                rows = await self._call(merchant_id, "GET", "/api/catalog")
                products = [Product(**r) for r in rows]
                if SHOPS[merchant_id].currency != "GEL":  # without a rate a foreign shop is left out
                    sell, _ = await self.rate(SHOPS[merchant_id].currency)
                    products = [p.model_copy(update={"price_minor": _converted(p.price_minor, sell)}) for p in products]
                return merchant_id, products
            except (MerchantError, ValidationError, TypeError):
                return merchant_id, []

        return dict(await asyncio.gather(*(fetch(m) for m in merchant_ids if m in self.clients)))

    async def product_text(self, merchant_id: str, sku: str) -> dict[str, Any] | None:
        if not _SAFE_ID.fullmatch(sku):  # SKUs reach here from the agent too
            return None
        try:
            return await self._call(merchant_id, "GET", f"/api/products/{sku}/text")
        except MerchantError:
            return None

    async def create_checkout(self, merchant_id: str, items: list[dict[str, Any]]) -> str:
        answer = await self._call(merchant_id, "POST", "/api/checkouts", json={"items": items})
        if not isinstance(answer, dict) or not isinstance(answer.get("checkout_jwt"), str):
            raise MerchantError("MERCHANT_BAD_RESPONSE", "no signed checkout")
        return answer["checkout_jwt"]

    async def checkout_state(self, merchant_id: str, checkout_id: str) -> dict[str, Any]:
        if not _SAFE_ID.fullmatch(checkout_id):
            raise MerchantError("BAD_CHECKOUT_ID", "unexpected characters")
        return await self._call(merchant_id, "GET", f"/api/checkouts/{checkout_id}")

    async def place_order(self, merchant_id: str, mandate: str, reference: str, address: str = "") -> dict[str, Any]:
        order = await self._call(
            merchant_id, "POST", "/api/orders", headers={"x-mandato-token": self.token},
            json={"checkout_mandate": mandate, "payment_reference": reference, "address": address},
        )
        if not isinstance(order, dict) or not isinstance(order.get("order_id"), str):
            raise MerchantError("MERCHANT_BAD_RESPONSE", "order without an id")
        return order

    async def order(self, merchant_id: str, order_id: str) -> dict[str, Any]:
        return await self._call(merchant_id, "GET", f"/api/orders/{order_id}", headers={"x-mandato-token": self.token})

    async def cancel_order(self, merchant_id: str, order_id: str) -> dict[str, Any]:
        return await self._call(
            merchant_id, "POST", f"/api/orders/{order_id}/cancel", headers={"x-mandato-token": self.token}
        )
