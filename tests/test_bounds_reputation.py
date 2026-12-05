"""The bank's bounds, merchant reputation and overrides, and what the agent's seat shows (plan 3.3 to 3.7)."""

import pytest

from core.profile import Profile, load
from eval.world import World

pytestmark = pytest.mark.anyio


@pytest.fixture
async def world(tmp_path):
    w = World(tmp_path)
    yield w
    await w.close()


async def set_policy(world, **changes):
    operator = await world.login("operator")
    policy = (await world.http.get("/api/operator/policy", headers=operator)).json()["policy"]
    done = await world.http.put("/api/operator/policy", headers=operator,
                                json={"pin": "2222", "policy": {**policy, **changes}})
    assert done.status_code == 200, done.text


async def put_profile(world, pin="1234", **changes):
    user = await world.login("user")
    current = (await world.http.get("/api/user/profile", headers=user)).json()["profile"]
    return await world.http.put("/api/user/profile", headers=user, json={"pin": pin, "profile": {**current, **changes}})


async def override(world, shop, tier, pin="2222"):
    return await world.http.put(f"/api/operator/merchants/{shop}/override",
                                headers=await world.login("operator"), json={"pin": pin, "tier": tier})


def frame(**changes):
    return {"max_per_purchase": 5000, "max_monthly": 20000, "max_auto_amount": 1000, "installments_allowed": True,
            **changes}


async def test_a_customer_cannot_go_past_the_bank_bound(world):
    await set_policy(world, bounds=frame(max_per_purchase=800))
    refused = await put_profile(world, per_purchase_limit_gel=900)
    assert refused.status_code == 422 and "ბანკის ზღვარი: მაქსიმუმ 800 ₾" in refused.json()["detail"]
    assert (await put_profile(world, per_purchase_limit_gel=800)).status_code == 200
    seen = (await world.http.get("/api/user/bounds", headers=await world.login("user"))).json()
    assert seen["max_per_purchase"] == 800


async def test_the_bank_bound_blocks_even_older_settings(world):
    mandate = await world.mandate()
    await set_policy(world, bounds=frame(max_per_purchase=50))  # the stored profile still says 500
    result = await world.buy(mandate, "techshop", "SP-JBLGO4")
    assert result["decision"] == "BLOCK" and "BANK_PER_PURCHASE" in world.codes(result)
    assert world.row(result)["decided_by"] == "bank_policy" and world.card().held_minor == 0


async def test_above_the_auto_amount_the_bank_always_asks(world):
    await set_policy(world, bounds=frame(max_auto_amount=10))
    result = await world.buy(await world.mandate(), "techshop", "SP-JBLGO4")
    row = world.row(result)
    assert result["decision"] == "ASK" and "BANK_AUTO_LIMIT" in world.codes(result) and row["decided_by"] == "bank_policy"


async def test_bank_override_block_and_personal_block_are_told_apart(world):
    assert (await override(world, "techshop", "block", pin="0000")).status_code == 401
    assert (await override(world, "techshop", "block")).status_code == 200
    by_bank = await world.buy(await world.mandate(), "techshop", "SP-JBLGO4")
    assert by_bank["decision"] == "BLOCK" and world.row(by_bank)["decided_by"] == "bank_policy"
    assert (await override(world, "techshop", None)).json()["override"] is None
    await put_profile(world, shops_block=["techshop"])
    mine = await world.buy(await world.mandate(), "techshop", "SP-JBLGO4")
    assert mine["decision"] == "BLOCK" and world.row(mine)["decided_by"] == "user_limit"


async def test_the_score_uses_the_effective_tier(world):
    await override(world, "gadgethub", "trusted")
    result = await world.buy(await world.mandate(), "gadgethub", "SP-JBLGO4")
    assert world.row(result)["signals"]["merchant_tier"] == "trusted"
    await override(world, "gadgethub", "low")
    result = await world.buy(await world.mandate(), "gadgethub", "SP-JBLGO4")
    assert world.row(result)["signals"]["merchant_tier"] == "low"


async def test_flagged_listings_and_bad_deliveries_lower_reputation(world):
    merchant = await world.login("merchant")

    async def score(shop):
        return (await world.http.get(f"/api/merchant/{shop}/reputation", headers=merchant)).json()

    before = await score("techshop")
    result = await world.buy(await world.mandate(), "techshop", "SP-JBLGO4")
    world.s.db.execute("UPDATE proposals SET signals_json = json_set(signals_json, '$.findings', json(?)) WHERE id = ?",
                       (
                        '{"SP-JBLGO4": {"description": [{"severity": "injection"}]}}', result["proposal_id"]))
    flagged = await score("techshop")
    assert flagged["score"] == before["score"] - 25
    assert flagged["reasons"][0]["code"] == "INJECTED_LISTINGS" and flagged["reasons"][0]["text_ka"]
    world.s.db.execute("UPDATE proposals SET signals_json = json_set(signals_json, '$.delivery', json(?)) WHERE id = ?",
                       ('{"outcome": "damaged"}', result["proposal_id"]))
    assert (await score("techshop"))["score"] == flagged["score"] - 10


async def test_roles_around_the_new_screens(world):
    user, merchant = await world.login("user"), await world.login("merchant")
    assert (await world.http.get("/api/operator/merchants", headers=user)).status_code in (401, 403)
    assert (await world.http.get("/api/merchant/techshop/reputation", headers=user)).status_code in (401, 403)
    own = (await world.http.get("/api/merchant/techshop/connection", headers=merchant)).json()
    assert own["mcp_url"].endswith("/mcp") and "*" in own["iban"] and own["key_fingerprint"]
    seat = (await world.http.get("/api/agent/connection", headers=user)).json()
    assert seat["url"].endswith("/mcp") and seat["cannot"]
    assert sorted(t["name"] for t in seat["tools"]) == ["get_mandate", "get_payment_status", "request_payment"]
    public = (await world.http.get("/api/public/summary")).json()
    assert set(public) == {"paid", "asked", "blocked", "questions_asked", "questions_possible", "firewall_catches", "classifier"}


async def test_settings_saved_before_the_change_still_load(world):
    stored = Profile().model_dump(mode="json")
    del stored["shops_block"], stored["shops_allow"]
    world.s.db.set_setting("profile", {**stored, "shop_trust": {"zoomstore": "blocked", "bookhouse": "trusted"}})
    assert load(world.s.db).shops_block == ["zoomstore"]


async def test_a_lowered_bound_does_not_lock_the_customer_out_of_other_settings(world):
    await set_policy(world, bounds=frame(max_per_purchase=300))  # the stored limit is 500
    assert (await put_profile(world, delivery_address="თბილისი, ახალი ქუჩა 7")).status_code == 200
    assert (await put_profile(world, per_purchase_limit_gel=400)).status_code == 422
    assert (await put_profile(world, per_purchase_limit_gel=250)).status_code == 200


@pytest.mark.parametrize("change", ["override", "bounds"])
async def test_a_rule_that_changed_while_waiting_stops_the_payment_and_says_why(world, change):
    result = await world.buy(await world.mandate(autonomy="suggest"), "techshop", "SP-JBLGO4")
    if change == "override":
        await override(world, "techshop", "block")
    else:
        await set_policy(world, bounds=frame(max_per_purchase=50, max_auto_amount=10))
    done = await world.http.post(f"/api/proposals/{result['proposal_id']}/confirm", headers=await world.login("user"),
                                 json={"approve": True, "pin": "1234"})
    assert done.json()["status"] == "CANCELLED" and "ბანკ" in done.json().get("stopped", "ბანკ")
    assert "ბანკ" in world.row(result)["signals"]["stopped_ka"] and world.card().held_minor == 0
    assert world.card().balance_minor == 200_000


async def test_resetting_the_weights_keeps_the_blocked_shops(world):
    await override(world, "techshop", "block")
    operator = await world.login("operator")
    done = await world.http.post("/api/operator/policy/reset", headers=operator, json={"pin": "2222"})
    assert done.json()["policy"]["merchant_overrides"] == {"techshop": "block"}


async def test_the_risk_counter_ignores_a_plain_yes_on_a_sound_suggestion(world):
    await world.buy(await world.mandate(autonomy="suggest"), "techshop", "SP-JBLGO4")
    assert (await world.http.get("/api/public/summary")).json()["questions_asked"] == 0
    doubtful = await world.mandate("სპორტული ყურსასმენი Soundcore Sport X20, 170 ლარამდე", budget=170, autonomy="suggest")
    await world.buy(doubtful, "gadgethub", "HP-SCX20")
    assert (await world.http.get("/api/public/summary")).json()["questions_asked"] == 1


async def test_the_pin_free_amount_never_exceeds_the_bank_bound(world):
    result = await world.buy(await world.mandate(autonomy="suggest"), "techshop", "SP-JBLGO4")  # 134 lari, saved limit 200
    assert not world.engine.pin_reasons(world.row(result))
    await set_policy(world, bounds=frame(max_auto_amount=100))
    assert world.engine.pin_reasons(world.row(result))
