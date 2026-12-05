"""Solana step 1: the four USDC shops, their catalogs and how requests reach them."""

import pytest

from common.shop_directory import SHOPS, USDC_SHOPS, shop_rules, solana_addresses, usdc_only
from common.taxonomy import categories_in_text, types_in_text
from eval.world import World

NEW = ("digishelf", "appkeys", "priceradar", "cryptodeals")


def test_the_registry_says_who_takes_usdc():
    assert USDC_SHOPS == NEW and all(usdc_only(s) and SHOPS[s].currency == "USD" for s in NEW)
    assert all(SHOPS[s].accepts == ("card",) and not usdc_only(s) for s in SHOPS if s not in NEW)
    assert [SHOPS[s].tier for s in NEW] == ["standard", "standard", "trusted", "low"]


def test_addresses_come_from_the_setup_file(tmp_path):
    f = tmp_path / ".env.solana"
    f.write_text("# test\nSOLANA_ADDRESS_DIGISHELF=abc123\n")
    assert solana_addresses(f) == {"SOLANA_ADDRESS_DIGISHELF": "abc123"} and solana_addresses(tmp_path / "none") == {}


@pytest.mark.parametrize("text,types,category", [
    ("ციფრული წიგნი 10 ლარამდე", ["ebook"], "digital"), ("აუდიოწიგნი 15 ლარამდე", ["audiobook"], "digital"),
    ("ანტივირუსის ლიცენზია 40 ლარამდე", ["software"], "digital"), ("თამაშის კოდი 30 ლარამდე", ["game_code"], "digital"),
])
def test_digital_requests_are_understood(text, types, category):
    assert types_in_text(text) == types and categories_in_text(text) == [category]


def test_printed_books_and_readers_are_unchanged():
    assert types_in_text("წიგნი 40 ლარამდე") == ["book"] and categories_in_text("წიგნი 40 ლარამდე") == ["books"]
    assert types_in_text("ელექტრონული წიგნი 400 ლარამდე") == ["ebook"]  # an e-book, as people say it
    assert types_in_text("Kindle ელექტრონული წიგნი 400 ლარამდე") == ["e_reader"] == types_in_text("ე-რიდერი 400 ლარამდე")
    assert shop_rules("ციფრული წიგნი ციფრული თაროდან")[0] == ["digishelf"]


@pytest.mark.anyio
async def test_usdc_shops_sell_small_priced_goods_and_a_digital_task_uses_only_them(tmp_path):
    world = World(tmp_path)
    try:
        for shop in NEW:
            products = world.shops[shop].state.shop.products.values()
            assert 8 <= len(products) <= 12 and all(1 <= p["price_minor"] <= 2000 for p in products)
            assert all(p["category"] == "digital" and p["delivery_days"] == 0 for p in products)
        assert {p["price_minor"] for p in world.shops["priceradar"].state.shop.products.values()} == {1}
        out = (await world.http.post("/api/mandates/compile", headers=await world.login("user"),
                                     json={"user_text": "ციფრული წიგნი 10 ლარამდე"})).json()
        assert set(out["mandate"]["constraints"]["allowed_merchants"]) <= set(NEW)
        out = (await world.http.post("/api/mandates/compile", headers=await world.login("user"),
                                     json={"user_text": "ყურსასმენი 150 ლარამდე"})).json()
        assert not set(out["mandate"]["constraints"]["allowed_merchants"]) & set(NEW)
    finally:
        await world.close()
