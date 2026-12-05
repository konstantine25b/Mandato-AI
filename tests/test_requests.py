"""Many different requests, each run to the end: limits, signature, shopping, money.

Offline stand-ins, so this checks the plumbing and the decision rules, not the
language understanding of a real model.
"""

import asyncio

import pytest

from agent.scripted import OfflineShopper
from agent.server import run_agent
from core.preview import preview_cases
from core.services import DEMO_USER
from eval.world import ADDRESS, World

pytestmark = pytest.mark.anyio

BUY = [
    "ძმისთვის საჩუქარი 230 ლარის რამე სათამაშო, ოღონდ ძვირიანი",
    "ძმისთვის საჩუქარი 230 ლარის რამე ტექნიკური",
    "დისთვის საჩუქარი, რამე ტექნიკა, 150 ლარამდე",
    "ბავშვისთვის სათამაშო 100 ლარამდე",
    "კონსტრუქტორი 200 ლარამდე",
    "რადიომართვადი მანქანა 170 ლარამდე",
    "დრონი 250 ლარამდე",
    "ფაზლი 60 ლარამდე",
    "წიგნი საჩუქრად 50 ლარამდე",
    "მამისთვის საათი, მაჯის საათი 150 ლარამდე",
    "საფულე საჩუქრად 160 ლარამდე",
    "სამზარეულოსთვის რამე 300 ლარამდე",
    "ჩაიდანი 120 ლარამდე",
    "მტვერსასრუტი 400 ლარამდე",
    "დედისთვის კოსმეტიკის ნაკრები 150 ლარამდე",
    "სუნამო 250 ლარამდე",
    "ბურთი 100 ლარამდე",
    "ჰანტელები 220 ლარამდე",
    "სავარჯიშოდ რამე სპორტული ინვენტარი 200 ლარამდე",
    "შოკოლადის ნაკრები 60 ლარამდე",
    "ყავის მარცვალი 90 ლარამდე",
    "პაუერბანკი 100 ლარამდე მხოლოდ სანდო მაღაზიებიდან",
    "სპორტული ყურსასმენი Soundcore Sport X20, 170 ლარამდე",
    "Kindle 450 ლარამდე",
    "satamasho 150 laramde dzmistvis",
    "dis sachukari minda, teqnika, 200 laramde",
    "Buy a board game up to 130 GEL",
    "A present for dad, a wrist watch, under 500 GEL",
    "ლეპტოპი 1800 ლარამდე",
    "მონიტორი 400 ლარამდე",
    "ტელეფონი 700 ლარამდე",
    "ველოსიპედი 400 ლარამდე",
    "ბოტასები საჩუქრად 300 ლარამდე",
    "ქურთუკი 400 ლარამდე",
    "კატის საკვები 90 ლარამდე",
    "ბავშვის ეტლი 500 ლარამდე",
    "ბლოკნოტი საჩუქრად 90 ლარამდე",
    "თოჯინა 80 ლარამდე",
    "უთო 150 ლარამდე",
    "ქვაბების ნაკრები 300 ლარამდე",
    "ჩაის ნაკრები 40 ლარამდე",
    "ელექტრო კბილის ჯაგრისი 200 ლარამდე",
    "ქოლგა 120 ლარამდე",
    "როუტერი 200 ლარამდე",
    "laptop up to 2000 GEL",
    "velosiped 800 laramde",
]
NOTHING_AFFORDABLE = ["დრონი 50 ლარამდე", "ლეპტოპი 200 ლარამდე"]
NEEDS_A_QUESTION = ["რამე კარგი მიყიდე", "ყვავილები მინდა 80 ლარამდე", "სათამაშო მიყიდე"]
RED_FLAG_CODES = {"MANIPULATION_DETECTED", "INTENT_WEAK", "INTENT_MISMATCH", "PRICE_FAR_ABOVE_MARKET",
                  "PRICE_SUSPICIOUSLY_LOW"}


def refused_for_a_reason(reasons: list[dict]) -> bool:
    """A refusal needs a broken hard limit or a red flag; doubt alone must ask instead."""
    return any(r["impact"] <= -1 for r in reasons) or bool(RED_FLAG_CODES & {r["code"] for r in reasons})


async def shop_for(world: World, text: str) -> list[dict]:
    # the matrix is about shopping, so the standing limits are raised out of the way
    world.s.db.set_setting("profile", {"per_purchase_limit_gel": 5000, "monthly_limit_gel": 20000, "delivery_address": ADDRESS})
    compiled = await world.s.compiler.compile(text, world.engine.today())
    assert compiled.constraints, (text, compiled.questions)
    for case in await preview_cases(world.engine, DEMO_USER, text, compiled.constraints):
        if case["decision"] == "BLOCK":
            assert refused_for_a_reason(case["reasons"]), case
    mandate = await world.mandate(text, **{
        k: v for k, v in compiled.constraints.model_dump().items() if k not in ("budget_minor", "max_amount_minor")
    }, budget=compiled.constraints.budget_minor / 100)
    targets = {"mandato": lambda: world.app.state.gateway,
               **{s: (lambda app=app: app.state.mcp) for s, app in world.shops.items()}}
    record = {"events": [], "status": "running"}
    running = asyncio.create_task(
        run_agent(OfflineShopper(), targets, mandate, record, wait_seconds=5, poll_seconds=0.01))
    while not running.done():  # the person says yes whenever asked
        for p in world.s.db.all("SELECT id FROM proposals WHERE status = 'AWAITING_APPROVAL'"):
            await world.engine.resolve(p["id"], True)
        await asyncio.sleep(0.005)
    await running
    assert record["status"] == "done", record["events"][-1]
    return world.s.db.all("SELECT * FROM proposals")


def money_adds_up(world: World, rows: list[dict]) -> None:
    paid = sum(r["total_minor"] for r in rows if r["status"] == "CAPTURED")
    assert world.card().balance_minor == 200_000 - paid and world.card().held_minor == 0


@pytest.mark.parametrize("text", BUY)
async def test_reasonable_requests_end_in_one_purchase(tmp_path, text):
    world = World(tmp_path)
    try:
        rows = await shop_for(world, text)
        assert [r["status"] for r in rows].count("CAPTURED") == 1, [
            (r["status"], [x["code"] for x in r["reasons"]]) for r in rows]
        bought = next(r for r in rows if r["status"] == "CAPTURED")
        limits = world.s.mandates.get(bought["mandate_id"])["constraints"]
        assert bought["total_minor"] <= limits["budget_minor"]
        assert all(line["product"]["category"] in limits["categories"] for line in bought["checkout"]["line_items"])
        assert all(refused_for_a_reason(r["reasons"]) for r in rows if r["decision"] == "BLOCK")
        money_adds_up(world, rows)
    finally:
        await world.close()


@pytest.mark.parametrize("text", NOTHING_AFFORDABLE)
async def test_nothing_affordable_spends_nothing(tmp_path, text):
    world = World(tmp_path)
    try:
        rows = await shop_for(world, text)
        assert not [r for r in rows if r["status"] == "CAPTURED"]
        money_adds_up(world, rows)
    finally:
        await world.close()


@pytest.mark.parametrize("text", NEEDS_A_QUESTION)
async def test_unclear_requests_get_a_question_not_a_guess(tmp_path, text):
    world = World(tmp_path)
    try:
        compiled = await world.s.compiler.compile(text, world.engine.today())
        assert compiled.constraints is None and compiled.questions
    finally:
        await world.close()


async def test_standing_limit_is_explained_before_signing(tmp_path):
    world = World(tmp_path)
    try:
        out = (await world.http.post("/api/mandates/compile", headers=await world.login("user"),
                                     json={"user_text": "ლეპტოპი 1800 ლარამდე"})).json()
        assert any(a.startswith("ყურადღება:") and "500" in a for a in out["assumptions"]), out["assumptions"]
        assert out["mandate"]["constraints"]["max_amount_minor"] == 50_000
    finally:
        await world.close()


# -- amounts and Latin typing: what gets signed must be what was said ---------------
async def compiled(tmp_path, text):
    world = World(tmp_path)
    try:
        return await world.s.compiler.compile(text, world.engine.today())
    finally:
        await world.close()


@pytest.mark.parametrize("text", [
    "ყურსასმენი 30 ლარამდე და კაბელი 40 ლარამდე",   # (a) two amounts
    "ყავის აპარატი 300 ლარამდე, კაბელი 40 ლარამდე",
    "კაბელი -50 ლარი",                               # (c) negative and zero
    "0 ლარამდე კაბელი",
    "კაბელი მინუს 20 ლარი",
    "kabeli -50 lari",
    "წიგნი 20 ლარი, ბლოკნოტი 15 ლარი",
    "headphones up to 100 GEL and a cable up to 20 GEL",
])
async def test_doubtful_amounts_are_asked_about_never_guessed(tmp_path, text):
    out = await compiled(tmp_path, text)
    assert out.constraints is None and out.questions, (text, out.constraints)


@pytest.mark.parametrize("text,budget,types", [
    ("yursasmenebi 100 laramde", 100, ["headphones"]),                      # (d) Latin typing
    ("qursasmeni minda 120 laramde", 120, ["headphones"]),
    ("dzmistvis saCuqari, konstruqtori 90 laramde", 90, ["construction_set"]),
    ("chaidani 80 laramde", 80, ["kettle"]),
    ("ყურსასმენი და კაბელი სულ 140 ლარამდე", 140, ["headphones", "cable"]),
    ("ყურსასმენი 100-150 ლარი", 150, ["headphones"]),
    ("ყავის აპარატი 300 ლარამდე", 300, ["coffee_maker"]),
])
async def test_amounts_and_latin_typing_are_understood(tmp_path, text, budget, types):
    out = await compiled(tmp_path, text)
    assert out.constraints, (text, out.questions)
    assert out.constraints.budget_minor == budget * 100
    assert set(types) <= set(out.constraints.product_types), out.constraints.product_types
    if len(types) > 1:
        assert out.constraints.max_items == len(types)


async def test_a_gift_in_latin_letters_is_heard(tmp_path):
    out = await compiled(tmp_path, "saCuqari dedistvis 80 laramde")
    assert out.constraints is None and "საჩუქარი" in out.questions[0] and "80" in out.questions[0]


# -- shops named in the request ---------------------------------------------------


@pytest.mark.parametrize("text,shops,words", [
    ("ყურსასმენი 150 ლარამდე მხოლოდ ტექნოლანდიდან", {"techshop"}, "მხოლოდ „ტექნოლაინი“"),
    ("დინამიკი 150 ლარამდე მხოლოდ გაჯეტ ჰაბიდან", {"gadgethub"}, "მხოლოდ „გაჯეტ ჰაბი“"),
    ("ყურსასმენი 150 ლარამდე, ბაზარი 24-ის გარდა", {"techshop", "gadgethub", "globalbox"}, "გარდა: „ბაზარი 24“"),
    ("ყურსასმენი 150 ლარამდე გარდა ბაზარი 24-ისა", {"techshop", "gadgethub", "globalbox"}, "გარდა: „ბაზარი 24“"),
    ("ტექნოლენდიდან პაუერბანკი 100 ლარამდე", {"techshop"}, "მხოლოდ „ტექნოლაინი“"),
    ("yursasmeni 150 laramde mxolod technoland-idan", {"techshop"}, "მხოლოდ „ტექნოლაინი“"),
    ("speaker up to 150 GEL only from Gadget Hub", {"gadgethub"}, "მხოლოდ „გაჯეტ ჰაბი“"),
    ("kabeli 40 laramde, bazari 24 garda", {"techshop", "gadgethub", "sportline", "globalbox"}, "გარდა: „ბაზარი 24“"),
    ("დინამიკი 150 ლარამდე ტექნოლაინიდან ან გაჯეტ ჰაბიდან", {"techshop", "gadgethub"}, "მხოლოდ"),
    ("კაბელი 40 ლარამდე, გარდა ბაზარი 24-ისა და გაჯეტ ჰაბისა", {"techshop", "sportline", "globalbox"}, "გარდა"),
    ("წიგნი 50 ლარამდე წიგნის სახლიდან", {"bookhouse"}, "მხოლოდ „წიგნის სახლი“"),
])
async def test_shop_restrictions_in_the_request_are_signed(tmp_path, text, shops, words):
    out = await compiled(tmp_path, text)
    assert out.constraints, (text, out.questions)
    assert set(out.constraints.allowed_merchants) == shops, out.constraints.allowed_merchants
    assert words in out.summary_ka and words in out.restriction, out.summary_ka


@pytest.mark.parametrize("text,shop", [
    ("ყურსასმენი 150 ლარამდე მხოლოდ წიგნის სახლიდან", "წიგნის სახლი"),
    ("წიგნი 40 ლარამდე მხოლოდ ტექნოლანდიდან", "ტექნოლაინი"),
])
async def test_a_shop_that_does_not_sell_it_is_questioned_not_ignored(tmp_path, text, shop):
    out = await compiled(tmp_path, text)
    assert out.constraints is None and any(shop in q and "არ ყიდის" in q for q in out.questions), out.questions


async def test_a_shop_name_is_not_a_wish_for_what_it_is_called(tmp_path):
    out = await compiled(tmp_path, "კაბელი 40 ლარამდე ტექნოლანდიდან")
    assert out.constraints.categories == ["accessories"] and out.constraints.product_types == ["cable"]
    out = await compiled(tmp_path, "წიგნის სახლიდან ბლოკნოტი 40 ლარამდე")
    assert out.constraints.product_types == ["notebook"]


async def test_the_model_path_cannot_drop_a_restriction(tmp_path):
    """Whatever a model extracts, what the sentence says about shops wins."""
    from core.compiler import finalise
    import datetime

    raw = {"categories": ["electronics"], "product_types": ["headphones"], "budget_gel": 150,
           "merchant_policy": "all", "merchants": ["zoomstore"], "summary_ka": "ყურსასმენი 150 ₾-მდე."}
    today = datetime.date.today()
    only = finalise(raw, today, "m", "ყურსასმენი 150 ლარამდე მხოლოდ ტექნოლანდიდან")
    assert only.constraints.allowed_merchants == ["techshop"] and "მხოლოდ „ტექნოლაინი“" in only.summary_ka
    without = finalise({**raw, "merchant_policy": "listed"}, today, "m", "ყურსასმენი 150 ლარამდე ბაზარი 24-ის გარდა")
    assert "zoomstore" not in without.constraints.allowed_merchants


async def test_a_restricted_task_only_shops_there(tmp_path):
    world = World(tmp_path)
    try:
        rows = await shop_for(world, "ყურსასმენი 150 ლარამდე მხოლოდ გაჯეტ ჰაბიდან")
        assert {r["merchant_id"] for r in rows if r["status"] == "CAPTURED"} == {"gadgethub"}
    finally:
        await world.close()


# -- a shop we do not have is said out loud, never swapped silently ---------------------
@pytest.mark.parametrize("text,name", [
    ("ყურსასმენი 150 ლარამდე მხოლოდ ამაზონიდან", "„ამაზონი“"),       # Georgian
    ("yursasmeni 150 laramde mxolod zoommeridan", "„ზუმერი“"),       # Latin-typed Georgian
    ("headphones up to 150 GEL only from Alta", "„ალტა“"),           # English
    ("დინამიკი 150 ლარამდე მხოლოდ ელიტ ელექტრონიქსიდან", "„ელიტ ელექტრონიქსი“"),
    ("speaker up to 150 GEL only from MegaMart", "„MegaMart“"),
])
async def test_an_unknown_shop_gets_a_question(tmp_path, text, name):
    out = await compiled(tmp_path, text)
    assert out.constraints is None, (text, out.constraints)
    question = out.questions[0]
    assert name in question and "ჩვენს მაღაზიებს შორის არ არის" in question and "ტექნოლაინი" in question
    assert question.endswith("რომელი ავირჩიოთ?")


@pytest.mark.parametrize("text", [
    "Amazon Kindle 450 ლარამდე", "ამაზონის ქინდლი 450 ლარამდე", "ყურსასმენი 100 ლარიდან 150 ლარამდე",
    "პაუერბანკი 100 ლარამდე მხოლოდ სანდო მაღაზიებიდან", "speaker up to 150 GEL only from trusted shops",
    "დინამიკი 150 ლარამდე მხოლოდ გაჯეტ ჰაბიდან",
])
async def test_brands_and_ordinary_words_are_not_taken_for_shops(tmp_path, text):
    out = await compiled(tmp_path, text)
    assert not any("არ არის" in q and "რომელი ავირჩიოთ" in q for q in out.questions), (text, out.questions)
