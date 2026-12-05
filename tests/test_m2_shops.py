import json

import httpx
import jwt
import pytest
from mcp import Client

from common.shop_directory import SHOPS
from common.config import SHOP_IDS, load_secrets
from common.crypto import SigningKey, sha256_b64url, verify_jws
from shops.server import create_app

pytestmark = pytest.mark.anyio
MANDATO = SigningKey.generate()


async def mandato_jwk():
    return MANDATO.public_jwk


@pytest.fixture
async def shop():
    keys = load_secrets()
    app = create_app("zoomstore", keys, mandato_jwk)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://shop.test") as http:
        yield app, http, keys


async def call(app, tool, **args):
    async with Client(app.state.mcp) as client:
        result = await client.call_tool(tool, args)
    text = result.content[0].text
    return result.is_error, (text if result.is_error else json.loads(text))


def mandate_for(token: str, key: SigningKey = MANDATO) -> str:
    return key.sign(
        {"vct": "mandate.checkout.1", "checkout_jwt": token, "checkout_hash": sha256_b64url(token)}, typ="mandate+jwt"
    )


def test_catalogs_have_enough_products_and_only_known_types():
    from shops.store import Shop

    for shop_id in SHOP_IDS:
        shop = Shop(shop_id, MANDATO)
        # the digital USDC shops are small on purpose: their test funds come from a limited faucet
        assert len(shop.products) >= (8 if "usdc" in SHOPS[shop_id].accepts else 20)
        for sku in shop.products:
            shop.structured(sku)  # validates every field


async def test_mcp_tools_and_search_has_no_free_text(shop):
    app, *_ = shop
    async with Client(app.state.mcp) as client:
        names = {t.name for t in (await client.list_tools()).tools}
    assert names == {"search_products", "get_product_details", "get_reviews", "create_checkout"}
    _, found = await call(app, "search_products", product_type="speaker", max_price_gel=150)
    assert found["results"] and all(r["price_gel"] <= 150 for r in found["results"])
    assert all("description" not in r and "reviews" not in r for r in found["results"])
    _, georgian = await call(app, "search_products", query="დინამიკი")
    assert georgian["results"]


async def test_checkout_is_signed_and_totals_match(shop):
    app, http, _ = shop
    _, out = await call(app, "create_checkout", items=[{"sku": "SP-JBLGO4", "quantity": 2}])
    profile = (await http.get("/.well-known/ucp")).json()
    payload = verify_jws(out["checkout_jwt"], profile["signing_keys"][0], typ="checkout+jwt")
    assert payload["total_minor"] == 2 * payload["line_items"][0]["unit_price_minor"]
    forged = out["checkout_jwt"][:-4] + ("AAAA" if not out["checkout_jwt"].endswith("AAAA") else "BBBB")
    with pytest.raises(jwt.InvalidTokenError):
        verify_jws(forged, profile["signing_keys"][0])


async def test_bad_cart_is_a_tool_error(shop):
    app, *_ = shop
    for items in ([{"sku": "nope"}], [], [{"sku": "SP-JBLGO4", "quantity": 0}]):
        is_error, text = await call(app, "create_checkout", items=items)
        assert is_error and "_" in text


async def test_order_needs_mandato_token_and_signed_mandate(shop):
    app, http, keys = shop
    _, out = await call(app, "create_checkout", items=[{"sku": "SP-JBLGO4"}])
    body = {"checkout_mandate": mandate_for(out["checkout_jwt"]), "payment_reference": "p1"}
    assert (await http.post("/api/orders", json=body)).status_code == 401
    headers = {"x-mandato-token": keys["core_to_shop_token"]}
    forged = {**body, "checkout_mandate": mandate_for(out["checkout_jwt"], SigningKey.generate())}
    assert (await http.post("/api/orders", json=forged, headers=headers)).status_code == 401
    first = await http.post("/api/orders", json=body, headers=headers)
    second = await http.post("/api/orders", json=body, headers=headers)
    assert first.status_code == 200 and first.json()["order_id"] == second.json()["order_id"]


async def test_price_change_invalidates_checkout(shop):
    app, http, keys = shop
    _, out = await call(app, "create_checkout", items=[{"sku": "SP-JBLGO4"}])
    admin = {"x-admin-token": keys["shop_admin_token"]}
    assert (await http.patch("/admin/products/SP-JBLGO4", json={"price_gel": 200})).status_code == 401
    await http.patch("/admin/products/SP-JBLGO4", json={"price_gel": 200}, headers=admin)
    state = (await http.get(f"/api/checkouts/{out['checkout_id']}")).json()
    assert state["valid"] is False and state["problem"] == "CART_CHANGED"
    order = await http.post(
        "/api/orders", json={"checkout_mandate": mandate_for(out["checkout_jwt"]), "payment_reference": "p"},
        headers={"x-mandato-token": keys["core_to_shop_token"]},
    )
    assert order.status_code == 409


async def test_mcp_over_real_http():
    """The mounted app answers MCP over streamable HTTP, not only in process."""
    import asyncio
    import socket

    import uvicorn
    from mcp.client.streamable_http import streamable_http_client

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app("techshop"), port=port, log_level="error"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.02)
    try:
        async with Client(streamable_http_client(f"http://127.0.0.1:{port}/mcp")) as client:
            result = await client.call_tool("search_products", {"product_type": "powerbank"})
        assert json.loads(result.content[0].text)["results"]
    finally:
        server.should_exit = True
        await task


async def test_delivery_fee_is_part_of_the_signed_total(shop):
    app, *_ = shop
    _, cheap = await call(app, "create_checkout", items=[{"sku": "CB-ANKC"}])
    _, dear = await call(app, "create_checkout", items=[{"sku": "SP-JBLGO4"}])
    assert cheap["delivery_fee_gel"] == 8 and cheap["total_gel"] == 25 - 0 + 8 - 1  # 24 + 8
    assert dear["delivery_fee_gel"] == 0


def test_orders_move_on_their_own_when_delivery_time_passes():
    import time

    from shops.store import Shop

    shop = Shop("techshop", MANDATO, seconds_per_day=10)
    token = shop.create_checkout([{"sku": "SP-JBLGO4", "quantity": 1}])["checkout_jwt"]
    mandate = mandate_for(token)
    order = shop.place_order(mandate, MANDATO.public_jwk, "p")
    assert shop.order(order["order_id"])["status"] == "placed"
    order["created"] = time.time() - 8  # a third of two days has passed
    assert shop.order(order["order_id"])["status"] == "shipped"
    order["created"] = time.time() - 25
    assert shop.order(order["order_id"])["status"] == "delivered"
    shop.cancel_order(order["order_id"])
    assert shop.order(order["order_id"])["status"] == "cancelled"


def test_orders_survive_a_shop_restart(tmp_path):
    from shops.store import Shop

    path = tmp_path / "techshop.json"
    shop = Shop("techshop", MANDATO, orders_file=path)
    shop.orders["ord_1"] = {"order_id": "ord_1", "checkout_id": "chk_1", "status": "placed", "created": 0.0,
                            "delivery_days": 2, "items": [], "delivered_items": [], "condition": None, "events": []}
    shop.advance_order("ord_1")
    assert Shop("techshop", MANDATO, orders_file=path).order("ord_1")["status"] == "shipped"
    shop.reset()
    assert Shop("techshop", MANDATO, orders_file=path).orders == {}
