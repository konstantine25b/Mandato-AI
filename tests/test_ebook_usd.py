"""An e-book asked for in dollars ends at a USDC shop (e-book and dollar fix)."""

import json
from datetime import date

import pytest
from mcp.client import Client

from common.amounts import dollar_amounts, read_money
from common.shop_directory import USDC_SHOPS
from common.taxonomy import categories_in_text, types_in_text
from core.compiler import DollarCompiler, ModelCompiler, OfflineCompiler
from core.gateway import build_gateway
from core.merchants import MerchantError
from tests.test_solana_pay import wallet
from eval.world import World

pytestmark = pytest.mark.anyio
TODAY = date(2026, 12, 5)
RATE = 2.744
CASES = [  # sentence, budget in lari, dollars written
    ("E wigni minda 10 usd mde", 27.44, 10),
    ("მინდა E წიგნი, 1 დოლარამდე", 2.75, 1),
    ("el. wigni 20 laramde", 20, None),
    ("ელექტრონული წიგნი $5", 13.72, 5),
]


class FakeModel:
    """A model that reads the request badly: a printed book, and whatever number it sees as lari."""

    async def json(self, system, prompt, schema, **_):
        money = read_money(json.loads(prompt)["request"])
        return {"categories": ["books"], "product_types": ["book"], "purpose": "", "budget_gel": money.budget,
                "min_amount_gel": None, "max_amount_gel": None, "deadline": None, "merchant_policy": "all",
                "merchants": [], "max_purchases": 1, "max_items": 1, "attention_budget_per_week": None,
                "not_in_catalog": "", "questions": [], "summary_ka": "x"}, "fake"


async def rate(currency):
    return RATE, 0.0


async def no_rate(currency):
    raise MerchantError("FX_UNAVAILABLE", "down")


@pytest.mark.parametrize("compiler", [OfflineCompiler(), ModelCompiler(FakeModel())], ids=["offline", "model"])
@pytest.mark.parametrize("text,budget,dollars", CASES)
async def test_an_ebook_is_an_ebook_and_dollars_become_lari(compiler, text, budget, dollars):
    out = await DollarCompiler(compiler, rate).compile(text, TODAY)
    c = out.constraints
    assert c is not None, out.questions
    assert (c.categories, c.product_types) == (["digital"], ["ebook"])
    assert c.allowed_merchants and set(c.allowed_merchants) <= set(USDC_SHOPS)
    assert c.budget_minor == round(budget * 100)
    line = f"{dollars} $ ≈ {budget:.2f} ₾ (TBC კურსით)"
    assert (line in out.assumptions) == (dollars is not None), out.assumptions
    assert out.usd == dollars


@pytest.mark.parametrize("text", ["E wigni", "E წიგნი", "e-wigni", "el wigni", "el. wigni", "ელ. წიგნი", "ელ წიგნი",
                                  "ე-წიგნი", "e წიგნი", "eleqtronuli wigni", "elektronuli wigni", "pdf wigni"])
def test_every_spelling_of_an_ebook(text):
    assert types_in_text(text) == ["ebook"] and categories_in_text(text) == ["digital"], text


@pytest.mark.parametrize("text", ["nice wigni minda", "ლურჯe wigni", "model wigni", "ახალი წიგნი", "didi wigni"])
def test_an_e_inside_another_word_is_not_an_ebook(text):
    assert "ebook" not in types_in_text(text) and "digital" not in categories_in_text(text), text


@pytest.mark.parametrize("text,found", [("$10", [10]), ("10$", [10]), ("10 usd mde", [10]), ("10 დოლარამდე", [10]),
                                        ("10 dolaramde", [10]), ("10 dollar", [10]), ("2.5 usdc", [2.5]),
                                        ("10 ლარამდე", []), ("usb კაბელი 20 ლარამდე", []),
                                        ("Galaxy S23 - 10$", [10]), ("5-10 usd", [5, 10]), ("2026-12-20-მდე, $7", [7])])
def test_dollar_amounts_are_read(text, found):
    assert dollar_amounts(text) == found


@pytest.mark.parametrize("compiler", [OfflineCompiler(), ModelCompiler(FakeModel())], ids=["offline", "model"])
async def test_without_a_rate_the_dollars_are_asked_about_never_dropped(compiler):
    out = await DollarCompiler(compiler, no_rate).compile("E wigni minda $10 mde", TODAY)
    assert out.constraints is None
    assert "რა არის მაქსიმალური ბიუჯეტი ლარებში? (10 $)" in out.questions
    answered = await DollarCompiler(compiler, no_rate).compile("E wigni minda $10 mde, 50 ლარამდე", TODAY)
    assert answered.constraints.budget_minor == 5000 and any("10 $" in a for a in answered.assumptions)


@pytest.fixture
async def world(tmp_path):
    w = World(tmp_path)
    yield w
    await w.close()


async def compile_for(world, text):
    user = await world.login("user")
    out = (await world.http.post("/api/mandates/compile", headers=user, json={"user_text": text})).json()
    assert out["mandate"], out
    return out["mandate"]


async def sign(world, mandate, instruments):
    user = await world.login("user")
    await world.http.post(f"/api/mandates/{mandate['id']}/request-signature", headers=user)
    shown = (await world.http.get(f"/api/mandates/{mandate['id']}", headers=user)).json()["content_hash"]
    return await world.http.post(f"/api/bank/mandates/{mandate['id']}/sign", headers=await world.login("bank"),
                                 json={"pin": "1234", "instruments": instruments, "content_hash": shown})


async def test_signing_with_only_the_wallet_limits_the_task_to_usdc_shops(world):
    draft = await compile_for(world, "ციფრული წიგნი ან ტექნიკა 100 ლარამდე")
    assert set(draft["constraints"]["allowed_merchants"]) - set(USDC_SHOPS)  # card shops are in the draft
    signed = await sign(world, draft, ["solana_wallet"])
    assert signed.status_code == 200, signed.text
    shops = signed.json()["constraints"]["allowed_merchants"]
    assert shops and set(shops) <= set(USDC_SHOPS)
    offered = world.engine.mandates.verified(draft["id"])
    assert set(offered[0].allowed_merchants) <= set(USDC_SHOPS)
    refused = await world.buy(draft["id"], "bookhouse", "BK-LITTLE")
    assert refused["decision"] == "BLOCK"
    row = (await world.http.get(f"/api/proposals/{refused['proposal_id']}", headers=await world.login("user"))).json()
    assert row["can_retry"] is False  # no "buy it anyway" on a rail the task cannot use


async def agent_view(world, mandate_id):
    async with Client(build_gateway(world.engine)) as client:
        return json.loads((await client.call_tool("get_mandate", {"mandate_id": mandate_id})).content[0].text)


async def test_a_wallet_mandate_never_offers_the_agent_a_shop_it_cannot_pay(world):
    draft = await compile_for(world, "ჩაიდანი 100 ლარამდე")  # nothing here is sold for USDC
    assert (await sign(world, draft, ["solana_wallet"])).status_code == 200
    assert (await agent_view(world, draft["id"]))["limits"]["allowed_merchants"] == []
    mixed = await world.mandate(instruments=("solana_wallet",))
    assert not set((await agent_view(world, mixed))["limits"]["allowed_merchants"]) - set(USDC_SHOPS)


async def test_a_block_nobody_can_lift_has_no_override(world):
    user = await world.login("user")

    async def seen(result):
        return (await world.http.get(f"/api/proposals/{result['proposal_id']}", headers=user)).json()

    both = await world.mandate(instruments=("card_visa", "solana_wallet"))
    paid = await seen(await world.buy(both, "techshop", "SP-JBLGO4", instrument_id="pi_2"))  # the wallet at a card shop
    assert paid["instrument_id"] == "pi_1" and paid["decision"] != "BLOCK"  # the task has a card, so the card is used
    wallet_only = await seen(await world.buy(await world.mandate(instruments=("solana_wallet",)), "techshop", "SP-JBLGO4"))
    assert wallet_only["decision"] == "BLOCK" and wallet_only["can_retry"] is False
    profile = (await world.http.get("/api/user/profile", headers=user)).json()["profile"]
    await world.http.put("/api/user/profile", headers=user, json={"pin": "", "profile": {**profile, "shops_block": ["techshop"]}})
    mine = await seen(await world.buy(await world.mandate(), "techshop", "SP-JBLGO4"))
    assert mine["decision"] == "BLOCK" and mine["can_retry"] is False
    over = await seen(await world.buy(await world.mandate(budget=20), "gadgethub", "SP-JBLGO4"))
    assert over["decision"] == "BLOCK" and over["can_retry"] is True  # the person may still lift this one with the PIN


async def test_too_few_dollars_ends_with_the_cheapest_price_and_a_way_up(world):
    draft = await compile_for(world, "მინდა E წიგნი, 0.5 დოლარამდე")
    user = await world.login("user")
    floor = (await world.http.get(f"/api/mandates/{draft['id']}/dollar-floor", headers=user)).json()
    assert floor["usd"] == 0.5 and floor["cheapest_usdc"] == 1.0
    raised = (await world.http.post(f"/api/mandates/{draft['id']}/raise-budget", headers=user)).json()["mandate"]
    assert raised["id"] != draft["id"] and f"{floor['cheapest_usdc']:g} $" in raised["user_text"]
    assert (await world.http.get(f"/api/mandates/{raised['id']}/dollar-floor", headers=user)).json() is None
    plenty = await compile_for(world, "E wigni minda 10 usd mde")
    assert (await world.http.get(f"/api/mandates/{plenty['id']}/dollar-floor", headers=user)).json() is None


@pytest.mark.parametrize("text,low,high", [("E wigni 5-10 usd", 5, 10), ("E wigni $5-$10", 5, 10),
                                           ("E წიგნი 5 დან 10 დოლარამდე", 5, 10), ("E წიგნი 5-დან 10 $-მდე", 5, 10)])
async def test_both_ends_of_a_dollar_range_are_converted(text, low, high):
    out = await DollarCompiler(OfflineCompiler(), rate).compile(text, TODAY)
    c = out.constraints
    assert c is not None, out.questions
    assert (c.min_amount_minor, c.budget_minor) == (round(low * RATE * 100), round(high * RATE * 100))


@pytest.mark.parametrize("change", ["solana_off", "paused", "shop_blocked_later"])
async def test_no_override_button_for_a_block_that_has_since_become_fixed(world, change):
    user = await world.login("user")
    shop, sku = ("digishelf", "EB-VEPXIS") if change == "solana_off" else ("gadgethub", "SP-JBLGO4")
    mandate = await world.mandate(instruments=("card_visa",), categories=["digital"], allowed_merchants=list(USDC_SHOPS)) \
        if change == "solana_off" else await world.mandate(budget=20)
    result = await world.buy(mandate, shop, sku)
    if change == "solana_off":
        await world.engine.resolve(result["proposal_id"], False)

    async def can():
        return (await world.http.get(f"/api/proposals/{result['proposal_id']}", headers=user)).json()["can_retry"]

    assert await can() is True
    if change == "solana_off":
        rails = world.engine.policy().model_dump(mode="json")["rails"]
        rails["solana_usdc"]["enabled"] = False
        world.s.db.set_setting("policy", {"rails": rails})
    else:
        profile = (await world.http.get("/api/user/profile", headers=user)).json()["profile"]
        patch = {"paused": True} if change == "paused" else {"shops_block": [shop]}
        await world.http.put("/api/user/profile", headers=user, json={"pin": "", "profile": {**profile, **patch}})
    assert await can() is False


async def test_the_list_asks_the_person_once_the_agent_has_finished_with_nothing(world):
    draft = await compile_for(world, "მინდა E წიგნი, 0.5 დოლარამდე")
    assert (await sign(world, draft, ["solana_wallet"])).status_code == 200
    user = await world.login("user")

    async def groups(query):
        out = (await world.http.get(f"/api/tasks?{query}", headers=user)).json()
        return {name: [t["id"] for t in out[name]] for name in ("waiting", "running", "done")}

    assert draft["id"] in (await groups(f"searching={draft['id']}"))["running"]
    assert draft["id"] in (await groups(f"finished={draft['id']}"))["waiting"]
    assert draft["id"] in (await groups(""))["done"]  # nothing has searched yet: nothing to answer


async def test_the_wallet_is_not_called_devnet_in_simulation(world):
    user = await world.login("user")
    cards = (await world.http.get("/api/cards", headers=user)).json()
    assert "devnet" not in next(c["label"] for c in cards if c["kind"] == "wallet")
    mandate = await wallet(world)
    assert "devnet" not in world.s.mandates.get(mandate)["instruments"][0]["description"]
    assert (await world.http.get("/api/user/bounds", headers=user)).json()["solana_mode"] == "mock"


async def test_a_refused_wallet_leaves_the_draft_as_the_person_saw_it(world):
    draft = await compile_for(world, "ციფრული წიგნი ან ტექნიკა 100 ლარამდე")
    shown = world.s.mandates.get(draft["id"])
    world.s.solana.mode = "off"  # the wallet cannot be used at all
    refused = await sign(world, draft, ["solana_wallet"])
    assert refused.status_code == 409
    after = world.s.mandates.get(draft["id"])
    assert after["constraints"] == shown["constraints"] and after["status"] == "pending_signature"
    assert not [e for e in world.s.receipts.entries([draft["id"]]) if e["type"] == "MANDATE_EDITED"]


# -- final check (6 December) -------------------------------------------------------------------
async def test_spent_and_held_money_are_shown_apart_and_the_limits_still_count_both(world):
    user = await world.login("user")
    paid = world.row(await world.buy(await world.mandate(autonomy="auto"), "techshop", "SP-JBLGO4"))
    assert paid["status"] == "CAPTURED"
    await world.http.put("/api/operator/policy", headers=await world.login("operator"), json={"pin": "2222", "policy": {
        **(await world.http.get("/api/operator/policy", headers=await world.login("operator"))).json()["policy"],
        "bounds": {"max_per_purchase": 5000, "max_monthly": 20000, "max_auto_amount": 10}}})
    waiting = await world.buy(await world.mandate(), "gadgethub", "SP-JBLGO4")
    waiting = world.row(waiting)
    assert waiting["status"] == "AWAITING_APPROVAL"
    me = (await world.http.get("/api/user/profile", headers=user)).json()
    assert me["spent_this_month_gel"] == paid["total_minor"] / 100 and me["held_this_month_gel"] == waiting["total_minor"] / 100
    # the limits count both: the held amount still stands against the monthly limit
    assert world.engine.spent_this_month("demo-user") == paid["total_minor"] + waiting["total_minor"]
    task = (await world.http.get(f"/api/mandates/{waiting['mandate_id']}", headers=user)).json()
    assert (task["spent_gel"], task["held_gel"]) == (0, waiting["total_minor"] / 100)
    once = (await world.http.get(f"/api/mandates/{paid['mandate_id']}", headers=user)).json()
    assert (once["spent_gel"], once["held_gel"]) == (paid["total_minor"] / 100, 0)


async def test_a_new_ordinary_task_starts_from_the_standing_choice_and_a_scenario_from_its_own(world):
    user = await world.login("user")
    profile = (await world.http.get("/api/user/profile", headers=user)).json()["profile"]
    for standing in ("suggest", "auto"):
        await world.http.put("/api/user/profile", headers=user, json={"pin": "1234", "profile": {**profile, "autonomy": standing}})
        out = (await world.http.post("/api/mandates/compile", headers=user, json={"user_text": "ჩაიდანი 100 ლარამდე"})).json()
        assert out["mandate"]["constraints"]["autonomy"] == standing
    scenario = (await world.http.post("/api/mandates/compile", headers=user,
                                      json={"user_text": "ჩაიდანი 100 ლარამდე", "autonomy": "suggest"})).json()
    assert scenario["mandate"]["constraints"]["autonomy"] == "suggest"
