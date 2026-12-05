"""M6: delivery checks and refunds."""

from datetime import date, timedelta

import pytest

from core.engine import EngineError
from eval.world import World

pytestmark = pytest.mark.anyio


@pytest.fixture
async def world(tmp_path):
    w = World(tmp_path)
    yield w
    await w.close()


async def bought(world, fulfilment="normal", **mandate):
    shop = world.shops["techshop"].state.shop
    shop.fulfilment = fulfilment
    result = await world.buy(await world.mandate(**mandate), "techshop", "SP-JBLGO4")
    assert result["status"] == "CAPTURED", world.row(result)["reasons"]
    return result["proposal_id"], world.row(result)["order_id"], shop


async def test_good_delivery_needs_nothing(world):
    pid, order, shop = await bought(world)
    assert (await world.s.post.check_delivery(pid))["outcome"] == "in_transit"
    shop.advance_order(order)
    shop.advance_order(order)
    assert (await world.s.post.check_delivery(pid))["outcome"] == "delivered_ok"
    assert world.engine.proposal(pid)["status"] == "CAPTURED"


@pytest.mark.parametrize(("fulfilment", "outcome"), [("wrong_item", "wrong_item"), ("lost", "not_delivered")])
async def test_clear_failures_are_refunded_automatically(world, fulfilment, outcome):
    pid, order, shop = await bought(world, fulfilment)
    shop.advance_order(order)
    shop.advance_order(order)
    report = await world.s.post.check_delivery(pid)
    assert report["outcome"] == outcome and report["refund"]["status"] == "REFUNDED"
    assert world.card().balance_minor == 200_000
    assert world.engine.proposal(pid)["status"] == "REFUNDED"
    with pytest.raises(EngineError):
        await world.s.post.refund(pid)


async def test_overdue_order_counts_as_not_delivered(world):
    pid, _, _ = await bought(world)
    later = date.today() + timedelta(days=60)
    world.engine.today = lambda: later
    assert (await world.s.post.check_delivery(pid))["outcome"] == "not_delivered"


async def test_a_damaged_parcel_is_refunded_on_the_couriers_report(world):
    pid, order, shop = await bought(world, "damaged")
    shop.advance_order(order)
    shop.advance_order(order)
    report = await world.s.post.check_delivery(pid)
    assert report["outcome"] == "damaged" and report["refund"]["status"] == "REFUNDED"
    assert world.card().balance_minor == 200_000 and shop.orders[order]["status"] == "delivered"
    assert world.s.receipts.verify()["ok"]


async def test_partial_refund_and_limits(world):
    pid, _, _ = await bought(world)
    assert (await world.s.post.refund(pid, 34))["status"] == "PARTIALLY_REFUNDED"
    with pytest.raises(EngineError):
        await world.s.post.refund(pid, 100.01)
    assert (await world.s.post.refund(pid, 100))["status"] == "REFUNDED"
    assert world.card().balance_minor == 200_000


async def test_refund_during_bank_outage_is_not_doubled(world):
    pid, _, _ = await bought(world)
    world.bank.state.tpay.faults["cancel"] = "error_after_apply"
    assert (await world.s.post.refund(pid, 34))["status"] == "PARTIALLY_REFUNDED"
    assert world.engine.proposal(pid)["refunded_minor"] == 3_400
    world.bank.state.tpay.faults["cancel"] = "error"
    with pytest.raises(EngineError):
        await world.s.post.refund(pid, 10)
    assert world.card().balance_minor == 200_000 - 10_000


async def test_account_rail_pays_without_hold_and_requests_refunds(world):
    pid, order, shop = await bought(world, instruments=("acct_current",))
    assert world.card("acct_current").balance_minor == 150_000 - 13_400
    assert (await world.s.post.refund(pid))["status"] == "REFUND_REQUESTED"
    assert world.card("acct_current").balance_minor == 150_000 - 13_400


async def test_account_rail_asks_before_any_money_moves(world):
    mandate = await world.mandate("სპორტული ყურსასმენი Soundcore Sport X20, 170 ლარამდე",
                                  instruments=("acct_current",), budget=170)
    result = await world.buy(mandate, "gadgethub", "HP-SCX20")
    assert result["status"] == "AWAITING_APPROVAL"
    assert world.card("acct_current").balance_minor == 150_000
    row = await world.engine.resolve(result["proposal_id"], True)
    assert row["status"] == "CAPTURED" and world.card("acct_current").balance_minor < 150_000


async def test_account_rail_merchant_failure_flags_a_refund(world):
    world.shops["techshop"].state.shop.order_mode = "reject"
    result = await world.buy(await world.mandate(instruments=("acct_current",)), "techshop", "SP-JBLGO4")
    assert result["status"] == "REFUND_REQUESTED"


async def test_demo_controls_drive_courier_and_reset(world):
    user = await world.login("user")
    pid, order, _ = await bought(world)
    step = await world.http.post(f"/api/demo/proposals/{pid}/courier", headers=user)
    assert step.json()["status"] == "shipped"
    shops = await world.http.get("/api/demo/shops/techshop/products", headers=user)
    assert len(shops.json()) >= 38
    assert (await world.http.post("/api/demo/reset", headers=user, json={"with_history": True})).status_code == 200
    assert not world.s.db.all("SELECT id FROM proposals") and world.card().balance_minor == 200_000


# -- Mandato AI follows the order by itself ---------------------------------------------

def notes(world):
    return [n["kind"] + ":" + n["tone"] for n in world.s.db.all("SELECT * FROM notifications ORDER BY id")]


async def test_monitor_tracks_the_parcel_and_notifies(world):
    pid, order, shop = await bought(world)
    assert await world.s.post.monitor() == 0
    shop.advance_order(order)
    assert await world.s.post.monitor() == 1
    shop.advance_order(order)
    await world.s.post.monitor()
    delivery = world.engine.proposal(pid)["signals"]["delivery"]
    assert (delivery["status"], delivery["outcome"]) == ("delivered", "delivered_ok")
    assert await world.s.post.monitor() == 0  # finished orders are left alone
    assert notes(world) == ["PAYMENT_CAPTURED:good", "DELIVERY_UPDATE:info", "DELIVERY_UPDATE:good"]


@pytest.mark.parametrize("fulfilment", ["wrong_item", "lost", "damaged"])
async def test_monitor_refunds_without_being_asked(world, fulfilment):
    pid, order, shop = await bought(world, fulfilment)
    shop.advance_order(order)
    await world.s.post.monitor()
    shop.advance_order(order)
    await world.s.post.monitor()
    assert world.engine.proposal(pid)["status"] == "REFUNDED" and world.card().balance_minor == 200_000
    assert "REFUNDED:good" in notes(world)


async def test_a_non_returnable_item_cannot_just_be_refunded(world):
    mandate = await world.mandate("სუნამო 250 ლარამდე", categories=["beauty"], budget=250)
    result = await world.buy(mandate, "zoomstore", "PF-VERS")
    row = await world.engine.request_user_purchase(mandate, "zoomstore", [{"sku": "PF-VERS"}]) \
        if result["status"] != "AWAITING_APPROVAL" else world.row(result)
    await world.engine.resolve(row["id"], True)
    with pytest.raises(EngineError):
        await world.s.post.refund(row["id"])


async def test_the_order_carries_the_delivery_address_and_changing_it_needs_the_pin(world):
    user = await world.login("user")
    profile = (await world.http.get("/api/user/profile", headers=user)).json()["profile"]
    body = {"profile": {**profile, "delivery_address": "თბილისი, სატესტო ქუჩა 5"}}
    assert (await world.http.put("/api/user/profile", headers=user, json=body)).status_code == 401
    assert (await world.http.put("/api/user/profile", headers=user, json={**body, "pin": "1234"})).status_code == 200
    pid, order, shop = await bought(world)
    assert shop.orders[order]["address"] == "თბილისი, სატესტო ქუჩა 5"
    listed = (await world.http.get("/api/orders", headers=user)).json()
    assert listed[0]["id"] == pid and listed[0]["delivery"]["status"] == "placed"
    assert (await world.http.get("/api/notifications", headers=user)).json()["unseen"] == 1


async def test_a_refund_whose_answer_was_lost_is_found_again(world):
    pid, order, shop = await bought(world)
    world.bank.state.tpay.faults.update({"cancel": "error_after_apply", "details": "error"})
    with pytest.raises(EngineError):
        await world.s.post.refund(pid, 10)
    assert world.card().balance_minor > 200_000 - world.engine.proposal(pid)["total_minor"]  # the bank did it
    world.bank.state.tpay.faults.clear()
    await world.engine.reconcile_all()
    row = world.engine.proposal(pid)
    assert (row["status"], row["refunded_minor"], row["note"]) == ("PARTIALLY_REFUNDED", 1000, "")
