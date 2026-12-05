"""The "what else can we watch" rules: today's spending, repeats, night, habits, brands, delivery, rating."""

from datetime import datetime

import pytest

from core.engine import EngineError
from core.policy import Policy, Rule
from core.profile import Profile
from eval.world import ADDRESS, World

pytestmark = pytest.mark.anyio
OPEN = {"per_purchase_limit_gel": 5000, "monthly_limit_gel": 100000, "autonomy": "auto", "delivery_address": ADDRESS}
JBL = ("techshop", "SP-JBLGO4")
CABLE = ("techshop", "CB-ANKC")


@pytest.fixture
async def world(tmp_path):
    world = World(tmp_path)
    world.engine.clock = lambda: datetime(2026, 12, 2, 14, 0)  # a weekday afternoon
    yield world
    await world.close()


def rules(world, **settings):
    world.s.db.set_setting("profile", {**OPEN, **settings})


async def shop(world, *item, budget=600):
    mandate = await world.mandate(budget=budget)
    return await world.buy(mandate, *item)


async def test_a_repeat_purchase_asks_first(world):
    rules(world)
    first = await shop(world, *JBL)
    assert first["decision"] == "AUTO"
    again = await shop(world, "zoomstore", "SP-JBLGO4")
    assert "GATE_ASK_DUPLICATE" in world.codes(again) and again["decision"] == "ASK"
    rules(world, ask_duplicate=False)
    assert "GATE_ASK_DUPLICATE" not in world.codes(await shop(world, "gadgethub", "SP-JBLGO4"))


@pytest.mark.parametrize("setting,code", [
    ({"daily_limit_gel": 150}, "DAILY_LIMIT"), ({"daily_purchase_limit": 1}, "DAILY_COUNT"),
])
async def test_daily_limits_block_the_second_purchase(world, setting, code):
    rules(world, **setting)
    assert (await shop(world, *JBL))["status"] == "CAPTURED"
    second = await shop(world, *CABLE)
    assert second["decision"] == "BLOCK" and code in world.codes(second)


async def test_a_daily_limit_can_be_overridden_once_by_the_person(world):
    rules(world, daily_purchase_limit=1)
    await shop(world, *JBL)
    mandate = await world.mandate(budget=600)
    row = await world.engine.request_user_purchase(mandate, "techshop", [{"sku": "CB-ANKC"}])
    assert "DAILY_COUNT" in row["signals"]["user_request"]["overrides"]
    assert (await world.engine.resolve(row["id"], True))["status"] == "CAPTURED"


async def test_a_blocked_brand_cannot_even_be_forced(world):
    rules(world, blocked_brands=["jbl"])
    assert "BRAND_BLOCKED_BY_YOU" in world.codes(await shop(world, *JBL))
    mandate = await world.mandate()
    with pytest.raises(EngineError):
        await world.engine.request_user_purchase(mandate, "techshop", [{"sku": "SP-JBLGO4"}])


@pytest.mark.parametrize("setting,code", [
    ({"ask_above_gel": 100}, "GATE_ASK_AMOUNT"), ({"max_delivery_days": 1}, "GATE_ASK_SLOW"),
    ({"min_rating": 4.9}, "GATE_ASK_RATING"),
])
async def test_ask_me_rules_hold_the_money(world, setting, code):
    rules(world, **setting)
    result = await shop(world, *JBL)
    assert result["status"] == "AWAITING_APPROVAL" and code in world.codes(result)
    assert world.card().held_minor > 0


async def test_night_purchases_ask(world):
    rules(world, ask_at_night=True)
    assert (await shop(world, *JBL))["decision"] == "AUTO"
    world.engine.clock = lambda: datetime(2026, 12, 2, 2, 30)
    assert "GATE_ASK_NIGHT" in world.codes(await shop(world, *CABLE))


async def test_an_unusually_large_amount_asks(world):
    rules(world, ask_unusual_amount=True)
    result = await shop(world, "techshop", "SP-JBLGO4")
    assert "GATE_ASK_UNUSUAL" not in world.codes(result)
    world.s.db.execute("UPDATE history SET amount_minor = 1000")
    assert "GATE_ASK_UNUSUAL" in world.codes(await shop(world, *CABLE))


@pytest.mark.parametrize("field,op,value", [
    ("hour", ">=", 14), ("weekend", "==", False), ("purchases_today", ">=", 1), ("spent_today_gel", ">", 100),
    ("budget_share_pct", ">", 10), ("month_share_pct", ">", 0), ("return_days", ">=", 7), ("shipping_gel", ">=", 0),
    ("duplicate", "==", False), ("agreement", "==", "agrees"), ("pressure", "==", False),
    ("merchant", "==", "techshop"),
])
async def test_every_new_rule_field_is_observed(world, field, op, value):
    rules(world)
    policy = Policy(rules=[Rule(id="t", name="t", action="block",
                                conditions=[{"field": field, "op": op, "value": value}])])
    world.s.db.set_setting("policy", policy.model_dump())
    assert "GATE_RULE_t" in world.codes(await shop(world, *JBL))


def test_rules_can_name_every_shop():
    Rule(id="a", name="a", action="ask", conditions=[{"field": "merchant", "op": "==", "value": "kidsworld"}])


def test_weakening_any_new_rule_needs_the_pin():
    strict = Profile(daily_limit_gel=100, daily_purchase_limit=2, blocked_brands=["X"], ask_above_gel=50,
                     ask_at_night=True, max_delivery_days=3, min_rating=4)
    for change in ({"daily_limit_gel": 0}, {"daily_limit_gel": 200}, {"daily_purchase_limit": 3}, {"blocked_brands": []},
                   {"ask_above_gel": 0}, {"ask_at_night": False}, {"max_delivery_days": 9}, {"min_rating": 3},
                   {"ask_duplicate": False}):
        assert strict.loosened_by(strict.model_copy(update=change)), change
    tighter = strict.model_copy(update={"daily_limit_gel": 50, "min_rating": 4.5, "ask_unusual_amount": True})
    assert strict.loosened_by(tighter) == []


# -- after the purchase ----------------------------------------------------------------
async def bought(world, fulfilment="normal"):
    rules(world)
    result = await shop(world, *JBL)
    world.shops["techshop"].state.shop.fulfilment = fulfilment
    return result["proposal_id"], world.row(result)["order_id"], world.shops["techshop"].state.shop


async def test_cancelling_before_delivery_stops_the_parcel(world):
    pid, order, store = await bought(world)
    await world.s.post.refund(pid)
    assert store.orders[order]["status"] == "cancelled"
    assert world.engine.proposal(pid)["signals"]["delivery"]["closed"] == "cancelled"


async def test_the_return_window_closes(world):
    pid, order, store = await bought(world)
    for _ in range(2):
        store.advance_order(order)
        await world.s.post.monitor()
    signals = world.engine.proposal(pid)["signals"]
    signals["delivery"]["at"]["delivered"] -= 30 * 86400
    world.s.db.update("proposals", pid, signals=signals)
    with pytest.raises(EngineError):
        await world.s.post.refund(pid)


# -- the weights have to make sense ------------------------------------------------
@pytest.mark.parametrize("change", [
    {"weights": {"manipulation": {"injection": 0.2}}}, {"weights": {"intent": {"strong": 0.0, "partial": 0.2}}},
    {"weights": {"price": {"fair": -0.1}}}, {"weights": {"contamination": {"clean_read": -0.3, "flagged_read": -0.1}}},
    {"thresholds": {"low": (0.9, 0.5), "medium": (0.8, 0.5), "high": (0.92, 0.6)}},
])
def test_nonsense_policies_are_refused(change):
    with pytest.raises(ValueError):
        Policy(**change)


@pytest.mark.parametrize("conditions", [
    [{"field": "total_gel", "op": ">", "value": 500}, {"field": "total_gel", "op": "<", "value": 100}],
    [{"field": "merchant", "op": "==", "value": "techshop"}, {"field": "merchant", "op": "==", "value": "zoomstore"}],
    [{"field": "weekend", "op": "==", "value": True}, {"field": "weekend", "op": "!=", "value": True}],
])
def test_a_rule_that_can_never_happen_is_refused_unless_any(conditions):
    with pytest.raises(ValueError):
        Rule(id="x", name="x", action="ask", conditions=conditions)
    Rule(id="x", name="x", action="ask", conditions=conditions, match="any")


def test_any_matches_one_condition():
    either = Rule(id="x", name="x", action="ask", match="any", conditions=[
        {"field": "hour", "op": "<", "value": 7}, {"field": "hour", "op": ">=", "value": 23}])
    assert either.matches({"hour": 3}) and either.matches({"hour": 23}) and not either.matches({"hour": 12})


async def test_a_shop_that_delivered_badly_is_trusted_less(world):
    pid, order, store = await bought(world, "lost")
    for _ in range(2):
        store.advance_order(order)
        await world.s.post.monitor()
    store.fulfilment = "normal"
    again = await shop(world, *CABLE)
    assert "BAD_DELIVERY_HISTORY" in world.codes(again)


async def test_good_deliveries_build_trust(world):
    for item in (JBL, CABLE):
        rules(world, ask_duplicate=False)
        result = await shop(world, *item)
        if result["status"] != "CAPTURED":
            await world.engine.resolve(result["proposal_id"], True)
        order, store = world.row(result)["order_id"], world.shops["techshop"].state.shop
        for _ in range(2):
            store.advance_order(order)
            await world.s.post.monitor()
    assert "RELIABLE_DELIVERY" in world.codes(await shop(world, "techshop", "HP-JBL510"))


async def test_a_scenario_can_be_tried_without_saving(world):
    user = await world.login("operator")
    async def attempt(**scenario):
        body = {"policy": Policy().model_dump(mode="json"), "scenario": scenario}
        return (await world.http.post("/api/operator/policy/try", headers=user, json=body)).json()
    assert (await attempt())["decision"] == "AUTO"
    assert (await attempt(manipulation="seller"))["decision"] == "BLOCK"
    assert (await attempt(merchant_new=True, price="above", merchant_tier="standard"))["decision"] == "ASK"
    assert world.s.db.setting("policy") is None
