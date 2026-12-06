"""Payment rails, the configurable Merchant score and the Customer score (advanced rails plan)."""

import json
import time

import pytest
from mcp.client import Client

from core.customer_score import CustomerScore
from core.gateway import build_gateway
from core.policy import DEFAULT_WEIGHTS, Policy
from core.services import DEMO_USER
from eval.world import World
from tests.test_bounds_reputation import put_profile, set_policy
from tests.test_solana_pay import wallet

pytestmark = pytest.mark.anyio


@pytest.fixture
async def world(tmp_path):
    w = World(tmp_path)
    yield w
    await w.close()


def rails(**changes):
    out = Policy().model_dump()["rails"]
    for rail, patch in changes.items():
        out[rail] = {**out[rail], **patch}
    return out


async def agent_view(world, mandate):
    async with Client(build_gateway(world.engine)) as client:
        return json.loads((await client.call_tool("get_mandate", {"mandate_id": mandate})).content[0].text)


# -- defaults -------------------------------------------------------------------
def test_default_policy_keeps_the_numbers_the_system_had():
    policy = Policy()
    assert DEFAULT_WEIGHTS["customer"] == {"trusted": 0.05, "standard": 0.0, "new": 0.0, "low": -0.10}
    assert all(r.enabled and r.max_auto is None for r in
               (policy.rails.tbc_card, policy.rails.tpay, policy.rails.bank_account, policy.rails.installments,
                policy.rails.solana_usdc))
    assert (policy.rails.solana_usdc.max_payment_usd, policy.rails.solana_usdc.per_task_usd) == (0.05, 0.5)
    assert (policy.merchant_score.trusted_from, policy.merchant_score.standard_from) == (80, 50)
    assert (policy.merchant_score.start_trusted, policy.merchant_score.start_standard, policy.merchant_score.start_low) == (85, 65, 40)


def test_a_policy_saved_before_payment_rails_still_loads():
    old = Policy().model_dump()
    del old["rails"], old["merchant_score"], old["customer_score"], old["weights"]["customer"]
    old["bounds"]["installments_allowed"] = False
    old["micro"] = {"max_payment_usd": 0.02, "per_task_usd": 0.1, "per_day_usd": 1.0}
    loaded = Policy.model_validate(old)
    assert loaded.rails.installments.enabled is False and loaded.rails.solana_usdc.enabled is True
    assert loaded.rails.solana_usdc.per_task_usd == 0.1 and loaded.weights["customer"]["low"] == -0.10
    assert "micro" not in loaded.model_dump() and "installments_allowed" not in loaded.model_dump()["bounds"]


@pytest.mark.parametrize("change", [
    {"merchant_score": {"trusted_from": 40, "standard_from": 50}},
    {"customer_score": {"trusted_from": 50, "standard_from": 60}},
    {"weights": {"customer": {"low": 0.1}}},
    {"weights": {"customer": {"new": 0.1}}},
])
def test_an_incoherent_score_setting_is_refused(change):
    with pytest.raises(ValueError):
        Policy.model_validate(change)


# -- customer score ---------------------------------------------------------------
def bought(world, number, **over):
    row = {
        "id": f"pr_old{number}", "mandate_id": "m_old", "user_id": DEMO_USER, "merchant_id": "techshop",
        "checkout_hash": f"h{number}", "cart_key": f"c{number}", "checkout_jwt": "x", "checkout": {},
        "total_minor": 1000, "instrument_id": "pi_1", "justification": "", "trace": {}, "decision": "AUTO",
        "status": "CAPTURED", "reasons": [], "signals": {"delivery": {"outcome": "delivered_ok"}},
        "order_id": f"o{number}", "created_at": time.time(), "updated_at": time.time(),
    }
    world.s.db.insert("proposals", **{**row, **over})


def score_of(world):
    return CustomerScore(world.s.db).compute(DEMO_USER, world.engine.policy())


async def test_a_person_without_enough_purchases_is_new_and_not_penalised(tmp_path):
    fresh = World(tmp_path, history=False)
    try:
        mine = score_of(fresh)
        assert (mine["score"], mine["tier"]) == (60, "new")
        row = fresh.row(await fresh.buy(await fresh.mandate(), "techshop", "SP-JBLGO4"))
        reason = next(r for r in row["reasons"] if r["code"] == "CUSTOMER_SCORE")
        assert reason["impact"] == 0 and reason["text_ka"] == "Customer score 60 / 100 · ახალი"
        assert row["decision"] == "ASK"  # the first purchases are asked about by their own rule
    finally:
        await fresh.close()


async def test_good_deliveries_make_a_customer_trusted(world):
    for n in range(10):
        bought(world, n)
    mine = score_of(world)
    assert (mine["score"], mine["tier"]) == (84, "trusted")  # 60 + 3 each, capped at +24
    row = world.row(await world.buy(await world.mandate(), "techshop", "SP-JBLGO4"))
    assert next(r for r in row["reasons"] if r["code"] == "CUSTOMER_SCORE")["impact"] == 0.05


async def test_returns_declines_and_rejections_make_a_customer_low(world):
    for n in range(4):
        bought(world, n, status="REFUNDED", note="user_request")
    assert score_of(world)["score"] == 45 and score_of(world)["tier"] == "low"  # capped at -15
    for n in range(10, 13):
        bought(world, n, status="DECLINED", order_id=None, signals={})
    assert score_of(world)["score"] == 35  # a decline costs 5, declines and wrong PINs together at most 10
    for _ in range(4):
        world.s.db.insert("feedback", user_id=DEMO_USER, merchant_id="techshop", kind="reject", ts=time.time())
    assert score_of(world)["score"] == 20  # rejected proposals at most 15
    assert {r["code"] for r in score_of(world)["reasons"]} == {"CUSTOMER_REFUNDS", "DECLINED_OR_PIN", "REJECTED_PROPOSALS"}
    row = world.row(await world.buy(await world.mandate(), "techshop", "SP-JBLGO4"))
    assert next(r for r in row["reasons"] if r["code"] == "CUSTOMER_SCORE")["impact"] == -0.10
    assert row["signals"]["facts"]["customer_score"] == 20


async def test_an_attack_on_the_agent_never_costs_the_customer(world):
    before = score_of(world)["score"]
    bought(world, 30, status="BLOCKED", decision="BLOCK", order_id=None, signals={},
           reasons=[{"code": "MANIPULATION_DETECTED", "impact": -1, "text_ka": "x"}])
    after = score_of(world)
    assert after["score"] == before and "AGENT_MANIPULATED" not in {r["code"] for r in after["reasons"]}


async def test_after_the_five_home_scenarios_the_demo_customer_is_standard(world):
    """One purchase arrived, one card was declined, a shop attacked the agent, two questions are still open."""
    bought(world, 1)  # the ordinary purchase, delivered
    bought(world, 2, status="DECLINED", order_id=None, signals={})  # the declined-card scenario
    bought(world, 3, status="BLOCKED", decision="BLOCK", order_id=None, signals={},
           reasons=[{"code": "MANIPULATION_DETECTED", "impact": -1, "text_ka": "x"}])  # the attack
    for n in (4, 5):
        bought(world, n, status="AWAITING_APPROVAL", decision="ASK", order_id=None, signals={})
    mine = score_of(world)
    assert (mine["score"], mine["tier"]) == (58, "standard") and mine["line"] == "Customer score 58 / 100 · სტანდარტული"


def test_a_wrong_pin_costs_the_same_as_a_decline_and_both_stop_at_ten():
    from core.policy import CustomerScoreRule
    rule = CustomerScoreRule()
    assert (rule.declined, rule.wrong_pin, rule.declined_max) == (5, 5, 10) and not hasattr(rule, "manipulation")


def test_a_customer_rule_saved_with_the_old_attack_penalty_still_loads():
    from core.policy import CustomerScoreRule
    old = CustomerScoreRule().model_dump() | {"manipulation": 15, "manipulation_days": 7, "declined": 10, "declined_max": 20}
    del old["wrong_pin"]
    loaded = CustomerScoreRule.model_validate(old)
    assert (loaded.declined, loaded.declined_max, loaded.wrong_pin) == (5, 10, 5) and "manipulation" not in loaded.model_dump()
    chosen = CustomerScoreRule.model_validate({**old, "declined": 8, "declined_max": 16})  # the bank's own numbers stay
    assert (chosen.declined, chosen.declined_max) == (8, 16)


async def test_a_wrong_bank_pin_counts_and_the_customer_only_reads_the_score(world):
    user = await world.login("user")
    waiting = await world.buy(await world.mandate(), "techshop", "SP-JBLGO4")
    bad = await world.http.post(f"/api/proposals/{waiting['proposal_id']}/pay-with", headers=user,
                                json={"instrument": "card_visa", "pin": "0000"})
    assert bad.status_code == 401
    seen = (await world.http.get("/api/user/profile", headers=user)).json()["customer_score"]
    assert seen["score"] == 55 and seen["line"] == "Customer score 55 / 100 · სტანდარტული"  # a wrong PIN costs 5
    assert (await put_profile(world, customer_score=100)).status_code == 422


async def test_both_scores_go_into_the_receipt_the_mandate_and_custom_rules(world):
    await set_policy(world, rules=[{"id": "r1", "name": "ბანკის წესი ქულაზე", "action": "block",
                                    "conditions": [{"field": "merchant_score", "op": "<", "value": 101},
                                                   {"field": "customer_score", "op": "<", "value": 61}]}])
    row = world.row(await world.buy(await world.mandate(), "techshop", "SP-JBLGO4"))
    assert "GATE_RULE_r1" in {r["code"] for r in row["reasons"]}
    entry = next(e for e in world.s.receipts.entries([row["id"]]) if e["type"] == "DECISION")
    assert entry["payload"]["customer_score"] == {"score": 60, "tier": "standard"}
    assert entry["payload"]["merchant_score"]["score"] == row["signals"]["merchant_score"]
    assert any(r["detail"].startswith("Merchant score ") for r in row["reasons"])


# -- merchant score ---------------------------------------------------------------
async def test_changed_cut_offs_change_the_merchant_tier_and_penalties(world):
    shop = world.s.engine.evaluator.reputation
    assert shop.compute("techshop")["tier"] == "trusted"
    strict = Policy.model_validate({"merchant_score": {"trusted_from": 95, "standard_from": 90}})
    assert shop.compute("techshop", strict)["tier"] == "low" and shop.compute("techshop", strict)["cutoffs"] == [95, 90]
    poor = Policy.model_validate({"merchant_score": {"start_trusted": 55}})
    assert (shop.compute("techshop", poor)["score"], shop.compute("techshop", poor)["tier"]) == (55, "standard")
    await set_policy(world, merchant_score={**Policy().model_dump()["merchant_score"], "trusted_from": 95})
    row = world.row(await world.buy(await world.mandate(), "techshop", "SP-JBLGO4"))
    assert row["signals"]["merchant_tier"] == "standard"


async def test_try_it_judges_the_scores_by_the_draft(world):
    operator = await world.login("operator")
    draft = Policy().model_dump()

    async def attempt(**scenario):
        return (await world.http.post("/api/operator/policy/try", headers=operator,
                                      json={"policy": draft, "scenario": scenario})).json()

    assert (await attempt(merchant_score=70))["merchant_tier"] == "standard"
    draft["merchant_score"]["trusted_from"] = 65
    assert (await attempt(merchant_score=70))["merchant_tier"] == "trusted"
    low, new = await attempt(customer_score=30), await attempt(customer_score=30, first_purchases=True)
    assert (low["customer_tier"], new["customer_tier"]) == ("low", "new") and new["score"] - low["score"] == pytest.approx(0.1)


# -- payment rails ------------------------------------------------------------------
@pytest.mark.parametrize("rail", ["tbc_card", "tpay"])
async def test_a_disabled_rail_is_refused_and_not_offered(world, rail):
    mandate = await world.mandate()
    await set_policy(world, rails=rails(**{rail: {"enabled": False}}))
    result = await world.buy(mandate, "techshop", "SP-JBLGO4")
    row = world.row(result)
    assert result["decision"] == "BLOCK" and "BANK_RAIL_OFF" in world.codes(result)
    assert row["decided_by"] == "bank_policy" and world.card().held_minor == 0
    assert (await agent_view(world, mandate))["instruments"] == []
    user = await world.login("user")
    cards = (await world.http.get("/api/cards", headers=user)).json()
    assert {c["rail_off"] for c in cards if c["kind"] == "card"} == {"bank"}
    anyway = await world.http.post(f"/api/proposals/{row['id']}/buy-anyway", headers=user)
    assert anyway.status_code >= 400, anyway.text


async def test_the_other_instrument_is_used_when_one_rail_is_off(world):
    mandate = await world.mandate(instruments=("card_visa", "acct_current"))
    await set_policy(world, rails=rails(tbc_card={"enabled": False}))
    assert [i["type"] for i in (await agent_view(world, mandate))["instruments"]] == ["account"]
    row = world.row(await world.buy(mandate, "techshop", "SP-JBLGO4"))
    assert "BANK_RAIL_OFF" not in {r["code"] for r in row["reasons"]} and row["instrument_id"] == "pi_2"


async def test_a_card_cannot_be_signed_on_a_rail_that_is_off(world):
    await set_policy(world, rails=rails(tbc_card={"enabled": False}))
    with pytest.raises(AssertionError, match="TBC ბარათი"):
        await world.mandate()


async def test_a_rail_switched_off_while_asking_stops_the_payment(world):
    await set_policy(world, bounds={**Policy().model_dump()["bounds"], "max_auto_amount": 10})
    waiting = await world.buy(await world.mandate(), "techshop", "SP-JBLGO4")
    assert waiting["decision"] == "ASK"
    await set_policy(world, rails=rails(tpay={"enabled": False}))
    await world.engine.resolve(waiting["proposal_id"], True, None, "pin")
    row = world.row(waiting)
    assert row["status"] == "CANCELLED" and "tpay" in row["signals"]["stopped_ka"] and world.card().held_minor == 0


async def test_above_the_rail_ceiling_the_bank_asks(world):
    await put_profile(world, ask_duplicate=False)  # the same item is bought twice below

    async def pay():
        return await world.buy(await world.mandate(autonomy="auto"), "techshop", "SP-JBLGO4")

    assert (await pay())["decision"] == "AUTO"
    await set_policy(world, rails=rails(tbc_card={"max_auto": 10}))
    result = await pay()
    assert result["decision"] == "ASK" and "BANK_RAIL_LIMIT" in world.codes(result)
    assert world.row(result)["decided_by"] == "bank_policy"


async def test_the_solana_rail_has_its_own_switch_and_dollar_ceiling(world):
    mandate = await wallet(world)
    await set_policy(world, rails=rails(solana_usdc={"max_auto": 0.001}))
    asked = await world.buy(mandate, "priceradar", "PR-CALL")
    assert asked["decision"] == "ASK" and "BANK_RAIL_LIMIT" in world.codes(asked)
    await set_policy(world, rails=rails(solana_usdc={"enabled": False}))
    refused = await world.buy(mandate, "digishelf", "EB-VEPXIS")
    assert refused["decision"] == "BLOCK" and "BANK_RAIL_OFF" in world.codes(refused)
    seen = await agent_view(world, mandate)
    assert seen["instruments"] == [] and not seen["may_pay_price_checks"]
    assert not {"digishelf", "priceradar"} & set(seen["limits"]["allowed_merchants"])


async def test_a_customer_can_switch_a_rail_off_but_never_back_on_past_the_bank(world):
    mandate = await world.mandate()
    assert (await put_profile(world, pin="", rails_off=["tbc_card"])).status_code == 200  # stricter needs no PIN
    mine = await world.buy(mandate, "techshop", "SP-JBLGO4")
    assert mine["decision"] == "BLOCK" and "RAIL_OFF_BY_YOU" in world.codes(mine)
    assert world.row(mine)["decided_by"] == "user_limit"
    assert (await put_profile(world, pin="", rails_off=[])).status_code == 401  # switching back on does
    assert (await put_profile(world, rails_off=[])).status_code == 200
    await set_policy(world, rails=rails(tbc_card={"enabled": False}))
    assert (await put_profile(world, rails_off=[])).status_code == 200  # there is nothing a customer can send to enable it
    still = await world.buy(await world.mandate(instruments=("acct_current",)), "techshop", "SP-JBLGO4")
    assert "BANK_RAIL_OFF" not in world.codes(still)
    off = (await world.http.get("/api/user/bounds", headers=await world.login("user"))).json()["rails"]
    assert next(r for r in off if r["id"] == "tbc_card")["enabled"] is False


async def test_installments_follow_their_rail(world):
    await set_policy(world, rails=rails(installments={"enabled": False}))
    refused = await put_profile(world, installments_allowed=True)
    assert refused.status_code == 422 and "განვადება გამორთულია" in refused.json()["detail"]
