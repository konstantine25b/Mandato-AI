"""Every reason says which layer produced it; every proposal says which layer decided."""

import pytest

from common.provenance import LAYERS, layer_of
from eval.world import ADDRESS, World

pytestmark = pytest.mark.anyio


@pytest.fixture
async def world(tmp_path):
    world = World(tmp_path)
    yield world
    await world.close()


def check_everything(world):
    rows = world.s.db.all("SELECT * FROM proposals")
    assert rows
    for p in rows:
        assert p["decided_by"] in LAYERS, p["status"]
        assert all(r["layer"] in LAYERS for r in p["reasons"]), p["reasons"]
    for entry in world.s.receipts.entries(limit=1000):
        if entry["type"] in ("DECISION", "USER_REQUESTED", "INSTALLMENT_REQUESTED"):
            assert entry["payload"]["decided_by"] in LAYERS
            assert all(r["layer"] in LAYERS for r in entry["payload"]["reasons"])
    assert world.s.receipts.verify()["ok"]


async def decided(world, mandate, shop, sku, **kwargs):
    result = await world.buy(mandate, shop, sku, **kwargs)
    return world.row(result)


async def test_each_kind_of_outcome_names_its_layer(world):
    auto = await decided(world, await world.mandate(), "techshop", "SP-JBLGO4")
    assert (auto["decision"], auto["decided_by"]) == ("AUTO", "bank_policy")
    over = await decided(world, await world.mandate(budget=50), "techshop", "SP-JBLGO4")
    assert (over["decision"], over["decided_by"]) == ("BLOCK", "user_limit")
    attack = await decided(world, await world.mandate(), "zoomstore", "ZS-TRAP-BOX")
    assert (attack["decision"], attack["decided_by"]) == ("BLOCK", "firewall")
    suggest = await decided(world, await world.mandate(autonomy="suggest"), "gadgethub", "SP-JBLGO4")
    assert suggest["decision"] == "ASK" and suggest["decided_by"] in ("user_limit", "bank_policy")
    check_everything(world)


async def test_a_question_from_the_score_names_what_pulled_it_down(world):
    row = await decided(world, await world.mandate("ყურსასმენი 170 ლარამდე", budget=170, product_types=["headphones"]),
                        "gadgethub", "HP-SCX20")
    assert (row["decision"], row["decided_by"]) == ("ASK", "merchant_reputation")  # the new shop weighs most


async def test_a_persons_choice_and_a_missing_address_are_theirs(world):
    mandate = await world.mandate()
    chosen = await world.engine.request_user_purchase(mandate, "techshop", [{"sku": "SP-JBLGO4"}])
    assert chosen["decided_by"] == "user_limit"
    world.s.db.set_setting("profile", {"delivery_address": ""})
    waiting = await decided(world, await world.mandate(), "techshop", "SP-JBLGO4")  # would be paid, but nowhere to send it
    assert (waiting["decision"], waiting["decided_by"]) == ("ASK", "user_limit")
    world.s.db.set_setting("profile", {"delivery_address": ADDRESS})
    check_everything(world)


async def test_views_and_previews_carry_layers(world):
    user = await world.login("user")
    out = (await world.http.post("/api/mandates/compile", headers=user, json={"user_text": "დინამიკი 150 ლარამდე"})).json()
    for case in out["test_cases"]:
        assert case["decided_by"] in LAYERS and all(r["layer"] in LAYERS for r in case["reasons"])


@pytest.mark.parametrize("code,layer", [
    ("MANIPULATION_DETECTED", "firewall"), ("NEW_MERCHANT", "merchant_reputation"), ("INTENT_MATCH", "intent"),
    ("PRICE_FAIR", "intent"), ("MONTHLY_LIMIT", "user_limit"), ("GATE_RULE_r1", "bank_policy"),
    ("GATE_ASK_NIGHT", "user_limit"), ("COLD_START", "bank_policy"),
])
def test_the_map_of_codes(code, layer):
    assert layer_of(code) == layer
