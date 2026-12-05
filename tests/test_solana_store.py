"""The merchant console of the USDC shops (mock rail): catalog, stock, refunds, the receiving address, reconciliation."""

import time

import pytest

from common.shop_directory import USDC_SHOPS
from eval.world import World
from payments.adapter import RailUnknown

pytestmark = pytest.mark.anyio
DIGITAL = dict(categories=["digital"], allowed_merchants=list(USDC_SHOPS), budget=200, max_purchases=20, min_amount_minor=0)
SHOP = "/api/merchant/digishelf"


@pytest.fixture
async def world(tmp_path):
    w = World(tmp_path)
    w.s.db.insert("history", user_id="demo-user", merchant_id="digishelf", product_type="ebook", category="digital",
                  amount_minor=600, ts=time.time() - 10 * 86400, seeded=1)
    w.who = {role: await w.login(role) for role in ("user", "merchant", "operator", "bank")}
    yield w
    await w.close()


async def buy(world, sku="EB-VEPXIS", shop="digishelf", mandate=None):
    mandate = mandate or await world.mandate("ციფრული წიგნი", ("solana_wallet",), **DIGITAL)
    result = await world.buy(mandate, shop, sku)
    if result["status"] == "AWAITING_APPROVAL":
        await world.engine.resolve(result["proposal_id"], True, None, "pin")
    return world.row(result)


async def paywall(world, sku, shop="digishelf"):
    return await world.http.get(f"/internal/solana/product/{shop}/{sku}",
                                headers={"x-mandato-signer-secret": world.s.secrets["solana_signer_secret"]})


async def merchant(world, method, path, expect=200, **kwargs):
    response = await world.http.request(method, SHOP + path, headers=world.who["merchant"], **kwargs)
    assert response.status_code == expect, response.text
    return response.json()


async def test_only_the_usdc_shops_have_a_console_and_only_for_a_merchant(world):
    assert (await world.http.get("/api/merchant/techshop/orders", headers=world.who["merchant"])).status_code == 404
    assert (await world.http.get(SHOP + "/orders", headers=world.who["user"])).status_code in (401, 403)
    assert (await world.http.get("/internal/solana/product/digishelf/EB-VEPXIS")).status_code == 401


async def test_the_catalog_is_edited_and_validated(world):
    new = {"name": "ახალი წიგნი", "description": "აღწერა", "product_type": "ebook", "price": 3.5, "stock": None, "active": True}
    made = await merchant(world, "POST", "/products", json=new)
    assert made["price_minor"] == 350 and (await paywall(world, made["sku"])).json()["cents"] == 350
    for bad in ({"price": 0}, {"price": 101}, {"name": " "}, {"price": -1}, {"stock": -1}):
        await merchant(world, "POST", "/products", expect=422, json={**new, **bad})
    await merchant(world, "PUT", f"/products/{made['sku']}", json={"active": False})
    assert (await paywall(world, made["sku"])).status_code == 404
    found = await world.shop_tool("digishelf", "search_products", query="ახალი წიგნი")
    assert made["sku"] not in [r["sku"] for r in found["results"]]


async def test_a_new_price_is_charged_next_time_and_never_rewrites_a_paid_order(world):
    first = await buy(world)
    await merchant(world, "PUT", "/products/EB-VEPXIS", json={"price": 2.5})
    assert (await paywall(world, "EB-VEPXIS")).json()["cents"] == 250
    second = await buy(world)
    rows = {r["id"]: r for r in await merchant(world, "GET", "/orders")}
    assert rows[first["id"]]["usdc"] == 2.0 and rows[second["id"]]["usdc"] == 2.5
    assert rows[second["id"]]["status_ka"] == "მიწოდებული" and rows[second["id"]]["digital"]["value"].startswith("download://")


async def test_stock_runs_out_and_then_there_is_no_402(world):
    await merchant(world, "PUT", "/products/EB-VEPXIS", json={"stock": 1})
    assert (await paywall(world, "EB-VEPXIS")).json()["stock"] == 1
    await buy(world)
    assert (await paywall(world, "EB-VEPXIS")).status_code == 409
    with pytest.raises(AssertionError, match="OUT_OF_STOCK"):
        await world.checkout("digishelf", "EB-VEPXIS")
    await merchant(world, "PUT", "/products/EB-VEPXIS", json={"stock": None})  # unlimited again
    assert (await paywall(world, "EB-VEPXIS")).status_code == 200


async def test_the_merchant_refunds_part_and_then_the_rest_and_never_more(world):
    row = await buy(world)
    url = f"/orders/{row['id']}/refund"
    await merchant(world, "POST", url, expect=409, json={"usdc": 2.01})
    part = await merchant(world, "POST", url, json={"usdc": 0.75})
    assert (part["state"], part["refunded_usdc"], part["left_usdc"]) == ("partial", 0.75, 1.25)
    await merchant(world, "POST", url, expect=409, json={"usdc": 1.26})
    done = await merchant(world, "POST", url, json={})
    assert (done["state"], done["refunded_usdc"], done["left_usdc"]) == ("refunded", 2.0, 0)
    assert world.s.signer.balance_units == 20_000_000 and world.engine.proposal(row["id"])["refunded_minor"] == row["total_minor"]
    kinds = [e["type"] for e in world.s.receipts.entries([row["id"]])]
    assert kinds.count("SOLANA_REFUNDED") == 2 and world.s.receipts.verify()["ok"]


async def test_a_customers_request_can_be_refused_with_a_reason_the_bank_sees(world):
    row = await buy(world)
    asked = await world.http.post(f"/api/proposals/{row['id']}/refund", headers=world.who["user"], json={})
    assert asked.json()["status"] == "REFUND_REQUESTED" and world.s.signer.balance_units == 18_000_000
    again = await world.http.post(f"/api/proposals/{row['id']}/refund", headers=world.who["user"], json={})
    assert again.status_code == 409
    seen = (await merchant(world, "GET", "/orders"))[0]
    assert seen["status_ka"] == "დაბრუნების მოთხოვნა" and seen["requested_usdc"] == 2.0
    refused = await merchant(world, "POST", f"/orders/{row['id']}/refuse", json={"reason": "ფაილი უკვე ჩამოტვირთულია"})
    assert refused["state"] == "delivered" and refused["refused"] == "ფაილი უკვე ჩამოტვირთულია"
    bank = (await world.http.get("/api/operator/merchants-usdc", headers=world.who["operator"])).json()
    assert bank["refused_refunds"][0]["reason"] == "ფაილი უკვე ჩამოტვირთულია"
    mine = (await world.http.get(f"/api/proposals/{row['id']}", headers=world.who["user"])).json()
    assert mine["status"] == "CAPTURED" and mine["refund_refused"] and world.s.signer.balance_units == 18_000_000


@pytest.mark.parametrize("approve", [True, False])
async def test_a_new_receiving_address_waits_for_the_bank(world, approve):
    old = world.s.solana.address("digishelf")
    new = "7" * 44
    await merchant(world, "POST", "/address-change", expect=422, json={"address": "not an address"})
    change = await merchant(world, "POST", "/address-change", json={"address": new})
    await merchant(world, "POST", "/address-change", expect=409, json={"address": "8" * 44})
    # the paywall already asks for the new one: Mandato AI still holds the old one, and refuses to sign
    assert (await paywall(world, "EB-VEPXIS")).json()["payTo"] == new
    held = await buy(world)
    assert held["status"] == "FAILED" and "მისამართი" in held["signals"]["stopped_ka"] and world.s.signer.balance_units == 20_000_000
    url = f"/api/operator/merchants/digishelf/address-change/{change['id']}"
    assert (await world.http.post(url, headers=world.who["operator"], json={"approve": approve, "pin": "0000"})).status_code == 401
    done = await world.http.post(url, headers=world.who["operator"],
                                 json={"approve": approve, "pin": world.s.settings.operator_passcode})
    assert done.json()["status"] == ("approved" if approve else "rejected")
    assert world.s.solana.address("digishelf") == (new if approve else old)
    assert (await paywall(world, "EB-VEPXIS")).json()["payTo"] == (new if approve else old)
    paid = await buy(world)
    assert paid["status"] == "CAPTURED" and world.s.signer.sent[paid["rail_payment_id"]]["payTo"] == (new if approve else old)
    types = [e["type"] for e in world.s.receipts.entries(["digishelf"])]
    assert ("ADDRESS_CHANGE_APPROVED" if approve else "ADDRESS_CHANGE_REJECTED") in types


async def test_reconciliation_matches_until_something_arrives_that_no_order_explains(world):
    first = await buy(world)
    await buy(world, "EB-COOK")
    await merchant(world, "POST", f"/orders/{first['id']}/refund", json={"usdc": 1.0})  # money going out is not income
    clean = await merchant(world, "GET", "/reconciliation")
    expected = {"in_usdc": 6.0, "refunded_usdc": 1.0, "net_usdc": 5.0}
    assert clean["match"] and (clean["orders"], clean["refunds"], clean["difference_usdc"]) == (2, 1, 0)
    assert clean["ours"] == expected and clean["chain"] == expected
    world.s.signer.extra_incoming.append(
        {"signature": "stranger", "amount": "500000", "payTo": world.s.solana.address("digishelf"), "at": time.time()})
    off = await merchant(world, "GET", "/reconciliation")
    assert not off["match"] and off["difference_usdc"] == 0.5 and [u["signature"] for u in off["unmatched"]] == ["stranger"]
    wallet = await merchant(world, "GET", "/wallet")
    assert wallet["mode"] == "mock" and wallet["address"] is None


async def test_a_refund_whose_answer_was_lost_is_written_down_once_it_shows(world):
    row = await buy(world)
    real = world.s.signer.refund

    async def lost(*args):
        await real(*args)  # it did go through
        raise RailUnknown("the signer did not answer")

    async def blind(signature):
        raise RailUnknown("rate limited")

    seeing, world.s.signer.status, world.s.signer.refund = world.s.signer.status, blind, lost
    await merchant(world, "POST", f"/orders/{row['id']}/refund", expect=409, json={})
    world.s.signer.status, world.s.signer.refund = seeing, real
    await world.engine.reconcile(row["id"])
    after = world.engine.proposal(row["id"])
    assert after["status"] == "REFUNDED" and len(after["signals"]["solana"]["refunds"]) == 1
    assert world.s.signer.balance_units == 20_000_000
    await merchant(world, "POST", f"/orders/{row['id']}/refund", expect=409, json={})  # nothing left to send twice


async def test_after_a_partial_refund_the_net_is_the_same_on_both_sides(world):
    row = await buy(world)
    await merchant(world, "POST", f"/orders/{row['id']}/refund", json={"usdc": 0.5})
    books = await merchant(world, "GET", "/reconciliation")
    assert books["match"] and books["ours"]["net_usdc"] == books["chain"]["net_usdc"] == 1.5
    assert float((await world.s.signer.wallet(world.s.solana.address("digishelf")))["usdc_units"]) == 1_500_000


async def test_a_price_too_small_to_exist_is_refused_and_the_shop_keeps_working(world):
    await merchant(world, "PUT", "/products/EB-VEPXIS", expect=422, json={"price": 0.004})
    hidden = await world.http.patch("/api/demo/shops/digishelf/products/EB-VEPXIS", headers=world.who["user"],
                                    json={"price_gel": 0.004})
    assert hidden.status_code == 422
    assert (await world.shop_tool("digishelf", "search_products"))["results"]


async def test_turning_a_book_into_a_game_code_makes_it_non_returnable(world):
    made = await merchant(world, "PUT", "/products/EB-VEPXIS", json={"product_type": "game_code"})
    assert made["returnable"] is False
    assert (await merchant(world, "PUT", "/products/EB-VEPXIS", json={"product_type": "ebook"}))["returnable"] is True


async def test_the_merchant_can_return_everything_when_less_was_asked_and_the_remainder_after_odd_parts(world):
    row = await buy(world)
    await world.s.post.refund(row["id"], 1.0)  # the customer asks for one lari: not a round number of cents
    part = await merchant(world, "POST", f"/orders/{row['id']}/refund", json={})
    assert part["state"] == "partial" and round(part["left_usdc"], 2) != part["left_usdc"]
    done = await merchant(world, "POST", f"/orders/{row['id']}/refund", json={"usdc": part["left_usdc"]})
    assert (done["state"], done["left_usdc"]) == ("refunded", 0) and world.s.signer.balance_units == 20_000_000
    other = await buy(world, "EB-COOK")
    await world.s.post.refund(other["id"], 1.0)
    whole = await merchant(world, "POST", f"/orders/{other['id']}/refund", json={"usdc": 4.0})
    assert whole["state"] == "refunded"  # typed in full: not just the lari that was asked for


async def test_a_price_changed_while_the_question_waits_says_why_nothing_was_paid(world):
    mandate = await world.mandate("ციფრული წიგნი", ("solana_wallet",), autonomy="suggest", **DIGITAL)
    asked = await world.buy(mandate, "digishelf", "EB-VEPXIS")
    await merchant(world, "PUT", "/products/EB-VEPXIS", json={"price": 3})
    await world.engine.resolve(asked["proposal_id"], True, None, "pin")
    row = world.row(asked)
    assert row["status"] == "CANCELLED" and "კალათა შეიცვალა" in row["signals"]["stopped_ka"]
    assert world.s.signer.balance_units == 20_000_000


@pytest.mark.parametrize("address", ["z" * 44, "2" * 32, "1" * 33])
async def test_only_a_real_32_byte_address_can_be_asked_for(world, address):
    await merchant(world, "POST", "/address-change", expect=422, json={"address": address})


async def test_the_shop_reads_the_customers_reason_and_a_refusal_ends_the_asking(world):
    row = await buy(world)
    url = f"/api/proposals/{row['id']}/refund"
    sent = await world.http.post(url, headers=world.who["user"], json={"why": "  არ ჩამოიტვირთა   / არ მუშაობს "})
    assert sent.json()["status"] == "REFUND_REQUESTED"
    assert (await merchant(world, "GET", "/orders"))[0]["requested_why"] == "არ ჩამოიტვირთა / არ მუშაობს"
    assert (await world.http.get("/api/merchant/pending-requests", headers=world.who["merchant"])).json() == {"digishelf": 1}
    await merchant(world, "POST", f"/orders/{row['id']}/refuse", json={"reason": "ფაილი ჩამოტვირთულია"})
    again = await world.http.post(url, headers=world.who["user"], json={"why": "სხვა"})
    assert again.status_code == 409 and "უარი" in again.json()["detail"]
    assert (await world.http.get("/api/merchant/pending-requests", headers=world.who["merchant"])).json() == {}
    part = await merchant(world, "POST", f"/orders/{row['id']}/refund", json={"usdc": 0.5})  # the shop may change its mind
    assert part["refused"] is None
    mine = (await world.http.get(f"/api/proposals/{row['id']}", headers=world.who["user"])).json()
    assert mine["refund_refused"] is None
    bank = (await world.http.get("/api/operator/merchants-usdc", headers=world.who["operator"])).json()
    assert bank["refused_refunds"]  # the refusal stays on record
    assert (await world.http.post(url, headers=world.who["user"], json={})).status_code == 200


async def picked(world, shop, sku, instruments):
    mandate = await world.mandate("ციფრული წიგნი", instruments, **{**DIGITAL, "categories": ["digital", "accessories", "electronics"],
                                                                   "allowed_merchants": [*USDC_SHOPS, "techshop"]})
    return await world.http.post(f"/api/mandates/{mandate}/buy", headers=world.who["user"],
                                 json={"merchant_id": shop, "items": [{"sku": sku, "quantity": 1}]})


@pytest.mark.parametrize("shop,sku,wrong,right", [("digishelf", "EB-VEPXIS", "card_visa", "solana_wallet"),
                                                  ("techshop", "SP-JBLGO4", "solana_wallet", "card_visa")])
async def test_the_wrong_way_to_pay_is_refused_and_the_question_stays_open(world, shop, sku, wrong, right):
    asked = (await picked(world, shop, sku, ("card_visa", "solana_wallet"))).json()
    for url, headers in ((f"/api/proposals/{asked['id']}/confirm", "user"), (f"/api/bank/approvals/{asked['id']}", "bank")):
        refused = await world.http.post(url, headers=world.who[headers], json={"approve": True, "pin": "1234", "instrument": wrong})
        assert refused.status_code == 409, refused.text
        assert world.engine.proposal(asked["id"])["status"] == "AWAITING_APPROVAL"
    assert not world.s.signer.calls and world.card().held_minor == 0
    done = await world.http.post(f"/api/proposals/{asked['id']}/confirm", headers=world.who["user"],
                                 json={"approve": True, "pin": "1234", "instrument": right})
    assert done.json()["status"] == "CAPTURED", done.text


async def test_a_wallet_only_task_cannot_pick_a_card_shop(world):
    refused = await picked(world, "techshop", "SP-JBLGO4", ("solana_wallet",))
    assert refused.status_code == 409 and "Solana" in refused.json()["detail"]


async def test_a_shop_that_fails_after_being_paid_still_sees_the_money_and_can_return_it(world):
    mandate = await world.mandate("ციფრული წიგნი", ("solana_wallet",), autonomy="suggest", **DIGITAL)
    asked = await world.buy(mandate, "digishelf", "EB-VEPXIS")
    world.shops["digishelf"].state.shop.order_mode = "reject"
    await world.engine.resolve(asked["proposal_id"], True, None, "pin")
    assert world.row(asked)["status"] == "REFUND_REQUESTED"
    assert "SOLANA_PAID" in [e["type"] for e in world.s.receipts.entries([asked["proposal_id"]])]
    row = (await merchant(world, "GET", "/orders"))[0]
    assert row["no_order"] and row["state"] == "requested" and row["signature"]
    books = await merchant(world, "GET", "/reconciliation")
    assert books["match"] and books["ours"]["net_usdc"] == 2.0
    mine = (await world.http.get("/api/wallet", headers=world.who["user"])).json()["activity"]
    assert [a["kind"] for a in mine] == ["paid"]
    back = await merchant(world, "POST", f"/orders/{asked['proposal_id']}/refund", json={})
    assert back["state"] == "refunded" and world.s.signer.balance_units == 20_000_000
