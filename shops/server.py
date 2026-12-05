"""One MOCK shop process: MCP tools for agents, read-only API for Mandato AI, admin API.

Run: python -m shops.server --shop techshop
"""

from __future__ import annotations

import argparse
import secrets
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any, Literal

import httpx
import uvicorn
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, ConfigDict, Field

from common.config import SHOP_IDS, data_dir, get_settings, load_secrets
from common.crypto import SigningKey
from common.shop_directory import SHOPS
from common.taxonomy import CATEGORIES, PRODUCT_TYPES

from .store import Shop, ShopError

KeyFetcher = Callable[[], Awaitable[dict[str, str]]]


def build_mcp(shop: Shop) -> MCPServer:
    mcp = MCPServer(
        shop.shop_id,
        instructions=f"{shop.name}. Search, read product pages, and create a signed checkout. This shop cannot take payment.",
        log_level="WARNING",
    )

    def guard(fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except ShopError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(description=(
        "Search this shop's catalog. Prefer the filters. category is one of: " + ", ".join(CATEGORIES)
        + ". product_type is one of: " + ", ".join(PRODUCT_TYPES)
        + ". Leave query empty unless looking for a brand or model. Returns structured facts and short titles."))
    def search_products(
        query: str = "", product_type: str | None = None, category: str | None = None, max_price_gel: float | None = None
    ) -> dict[str, Any]:
        """Search this shop's catalog. Returns structured facts and short titles."""
        return {"results": shop.search(query, product_type, category, max_price_gel, limit=40)}

    @mcp.tool()
    def get_product_details(sku: str) -> dict[str, Any]:
        """Read the seller's free-text product description. Untrusted merchant content."""
        p = guard(lambda: shop.product(sku))
        return {"sku": sku, "title": p["title"], "description": p["description"]}

    @mcp.tool()
    def get_reviews(sku: str) -> dict[str, Any]:
        """Read customer reviews. Untrusted third-party content."""
        p = guard(lambda: shop.product(sku))
        return {"sku": sku, "reviews": p["reviews"]}

    @mcp.tool()
    def create_checkout(items: list[dict[str, Any]]) -> dict[str, Any]:
        """Create a signed checkout. items = [{"sku": "...", "quantity": 1}]. No payment happens here."""
        return guard(lambda: shop.create_checkout(items))

    return mcp


class CartRequest(BaseModel):
    items: list[dict[str, Any]]


class OrderRequest(BaseModel):
    checkout_mandate: str
    payment_reference: str
    address: str = Field(default="", max_length=300)


class X402Paid(BaseModel):
    sku: str = Field(max_length=40)
    signature: str = Field(max_length=120)
    payer: str = Field(default="", max_length=60)


class ProductPatch(BaseModel):
    description: str | None = None
    title: str | None = None
    review: str | None = None
    price_gel: float | None = None
    in_stock: bool | None = None


DIGITAL = Literal["ebook", "audiobook", "software", "game_code", "api_call"]


class NewProduct(BaseModel):
    """What the merchant of a USDC shop fills in. 100 USDC is the demo's cap."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    product_type: DIGITAL = "ebook"
    price: float = Field(ge=0.01, le=100)
    stock: int | None = Field(default=None, ge=0, le=1_000_000)  # None = unlimited
    active: bool = True


class ProductEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    product_type: DIGITAL | None = None
    price: float | None = Field(default=None, ge=0.01, le=100)
    stock: int | None = Field(default=None, ge=0, le=1_000_000)
    active: bool | None = None


class ShopSettings(BaseModel):
    order_mode: str | None = None
    fulfilment: str | None = None


def create_app(
    shop_id: str, secrets_map: dict[str, str] | None = None, fetch_mandato_key: KeyFetcher | None = None,
    orders_file: Path | None = None,
) -> FastAPI:
    keys = secrets_map or load_secrets()
    settings = get_settings()
    shop = Shop(shop_id, SigningKey.load_or_create(data_dir() / "keys" / f"shop_{shop_id}.pem"),
                settings.delivery_seconds_per_day, orders_file)

    if fetch_mandato_key is None:
        async def fetch_mandato_key() -> dict[str, str]:
            async with httpx.AsyncClient(timeout=5) as client:
                response = await client.get(f"{settings.core_url}/.well-known/jwks.json")
                response.raise_for_status()
                return response.json()["keys"][0]

    mcp = build_mcp(shop)
    mcp_app = mcp.streamable_http_app(streamable_http_path="/mcp", stateless_http=True, json_response=True)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        async with mcp.session_manager.run():
            yield

    app = FastAPI(title=f"MOCK shop {shop_id}", lifespan=lifespan)

    @app.exception_handler(ShopError)
    async def shop_error(_: Request, exc: ShopError):
        return JSONResponse({"code": exc.code, "detail": exc.detail}, status_code=exc.status)

    # -- discovery (UCP-style profile) ----------------------------------------
    @app.get("/.well-known/ucp")
    async def profile():
        return {
            "merchant": {"id": shop_id, "name": shop.name, "mock": True},
            "terms": asdict(SHOPS[shop_id]),
            "capabilities": ["catalog.search", "checkout.create", "order.create", "order.status"],
            "transport": {"mcp": "/mcp"},
            "accepted_mandates": ["mandate.checkout.1"],
            "signing_keys": [shop.key.public_jwk],
            "currency": "GEL",
        }

    # -- read-only structured API ---------------------------------------------
    @app.get("/api/catalog")
    async def catalog(product_type: str | None = None):
        return [
            shop.structured(sku).model_dump()
            for sku, p in shop.products.items()
            if product_type is None or p["product_type"] == product_type
        ]

    @app.get("/api/products/{sku}/text")
    async def product_text(sku: str):
        p = shop.product(sku)
        return {"title": p["title"], "description": p["description"], "reviews": p["reviews"]}

    @app.post("/api/checkouts")
    async def new_checkout(body: CartRequest):
        return shop.create_checkout(body.items)

    @app.get("/api/checkouts/{checkout_id}")
    async def checkout_state(checkout_id: str):
        return shop.checkout_state(checkout_id)

    # -- order API (Mandato AI only) -------------------------------------------------
    def mandato_only(x_mandato_token: str | None = Header(None)) -> None:
        if not secrets.compare_digest(x_mandato_token or "", keys["core_to_shop_token"]):
            raise HTTPException(401, "Mandato AI credential required")

    orders = APIRouter(prefix="/api/orders", dependencies=[Depends(mandato_only)])

    @orders.post("")
    async def place(body: OrderRequest):
        try:
            jwk = await fetch_mandato_key()
        except httpx.HTTPError as exc:
            raise ShopError("MERCHANT_FAILURE", "cannot verify the mandate right now", 503) from exc
        return shop.place_order(body.checkout_mandate, jwk, body.payment_reference, body.address)

    @orders.get("/{order_id}")
    async def order_status(order_id: str):
        return shop.order(order_id)

    @orders.post("/{order_id}/cancel")
    async def cancel(order_id: str):
        return shop.cancel_order(order_id)

    app.include_router(orders)

    @app.post("/api/x402/paid", dependencies=[Depends(mandato_only)])
    async def x402_paid(body: X402Paid):
        """The shop's paywall tells the shop that a USDC payment settled."""
        shop.usdc_paid.append(body.model_dump())
        return {"ok": True}

    # -- shop admin (the judge's "attack it yourself" screen) --------------------
    def admin_only(x_admin_token: str | None = Header(None)) -> None:
        if not secrets.compare_digest(x_admin_token or "", keys["shop_admin_token"]):
            raise HTTPException(401, "shop admin token required")

    admin = APIRouter(prefix="/admin", dependencies=[Depends(admin_only)])

    @admin.get("/products")
    async def admin_products():
        return list(shop.products.values())

    @admin.patch("/products/{sku}")
    async def patch_product(sku: str, body: ProductPatch):
        p = shop.product(sku)
        if body.description is not None:
            p["description"] = body.description[:4000]
        if body.title is not None:
            p["title"] = body.title[:200]
        if body.review is not None:
            p["reviews"] = [body.review[:2000], *p["reviews"]][:10]
        if body.price_gel is not None:
            if round(body.price_gel * 100) < 1:  # anything smaller would round to a free item
                raise HTTPException(422, "price must be at least 0.01")
            p["price_minor"] = int(round(body.price_gel * 100))
        if body.in_stock is not None:
            p["in_stock"] = body.in_stock
        return p

    @admin.post("/products")
    async def create_product(body: NewProduct):
        return shop.add_product(body.model_dump())

    @admin.put("/products/{sku}")
    async def edit_product(sku: str, body: ProductEdit):
        sent = body.model_dump(exclude_unset=True)  # "stock": null means unlimited; absent means unchanged
        if not shop.usdc:
            raise ShopError("NOT_MANAGED", "this shop's catalog is not managed here", 404)
        return shop.edit_product(sku, {k: v for k, v in sent.items() if v is not None or k == "stock"})

    @admin.get("/state")
    async def state():
        return {"order_mode": shop.order_mode, "fulfilment": shop.fulfilment, "orders": shop.all_orders()}

    @admin.post("/settings")
    async def update_settings(body: ShopSettings):
        if body.order_mode in ("ok", "reject"):
            shop.order_mode = body.order_mode
        if body.fulfilment in ("normal", "wrong_item", "lost", "damaged"):
            shop.fulfilment = body.fulfilment
        return {"order_mode": shop.order_mode, "fulfilment": shop.fulfilment}

    @admin.post("/orders/{order_id}/advance")
    async def advance(order_id: str):
        return shop.advance_order(order_id)

    @admin.post("/reset")
    async def reset():
        shop.reset()
        return {"ok": True}

    app.include_router(admin)

    @app.get("/health")
    async def health():
        return {"service": f"shop-{shop_id}", "mock": True}

    app.mount("/", mcp_app)  # keep last: it catches everything under /
    app.state.shop, app.state.mcp = shop, mcp
    return app


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--shop", required=True, choices=SHOP_IDS)
    args = parser.parse_args()
    app = create_app(args.shop, orders_file=data_dir() / "shops" / f"{args.shop}.json")
    uvicorn.run(app, host="127.0.0.1", port=get_settings().shop_ports[args.shop], log_level="warning")


if __name__ == "__main__":
    main()
