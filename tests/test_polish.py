"""The polish pass: one figure per payment, product names without the shop, the edited summary."""

import time

import pytest

from agent.scripted import OfflineShopper
from agent.server import run_agent
from common.shop_directory import USDC_SHOPS, product_name
from eval.world import World

pytestmark = pytest.mark.anyio


@pytest.fixture
async def world(tmp_path):
    w = World(tmp_path)
    w.s.db.insert("history", user_id="demo-user", merchant_id="digishelf", product_type="ebook", category="digital",
                  amount_minor=600, ts=time.time() - 10 * 86400, seeded=1)
    yield w
    await w.close()


async def test_every_place_shows_the_same_lari_value_for_one_payment(world):
    mandate = await world.mandate("ციფრული წიგნი", ("solana_wallet",), categories=["digital"],
                                  allowed_merchants=list(USDC_SHOPS), budget=60, max_purchases=3, min_amount_minor=0)
    await world.buy(mandate, "priceradar", "PR-CALL")  # the agent's one-cent price check on the way
    book = await world.buy(mandate, "digishelf", "EB-VEPXIS")
    row = world.row(book)
    assert row["status"] == "CAPTURED" and row["checkout"]["fx"]["rate"] > 0  # fixed at decision time
    user, operator = await world.login("user"), await world.login("operator")
    card = (await world.http.get(f"/api/proposals/{row['id']}", headers=user)).json()["total_gel"]
    task = (await world.http.get(f"/api/mandates/{mandate}", headers=user)).json()
    month = (await world.http.get("/api/user/profile", headers=user)).json()
    feed = (await world.http.get("/api/operator/dashboard", headers=operator)).json()["feed"]
    order = next(o for o in (await world.http.get("/api/orders", headers=user)).json() if o["id"] == row["id"])
    assert {card, task["spent_gel"], month["spent_this_month_gel"], order["total_gel"],
            next(p for p in feed if p["id"] == row["id"])["total_gel"]} == {card}
    assert task["machine_gel"] == month["machine_this_month_gel"] > 0  # not hidden: shown beside
    assert world.engine.usage(mandate).reserved_minor > row["total_minor"]  # and still counted against the budget


def test_a_title_is_the_product_not_the_shop():
    assert product_name("ციფრული თარო", "ვეფხისტყაოსანი (ე-წიგნი)") == "ვეფხისტყაოსანი (ე-წიგნი)"
    assert product_name("NoLabel", "VPN სამუდამოდ") == "VPN სამუდამოდ"
    assert product_name("JBL", "Go 4") == "JBL Go 4"


async def test_an_edited_draft_reads_like_any_other_with_the_changes_marked(world):
    user = await world.login("user")
    draft = (await world.http.post("/api/mandates/compile", headers=user,
                                   json={"user_text": "ციფრული წიგნი 40 ლარამდე"})).json()["mandate"]
    changed = {**draft["constraints"], "budget_minor": 6000, "max_amount_minor": 6000}
    after = (await world.http.put(f"/api/mandates/{draft['id']}", headers=user, json=changed)).json()["mandate"]["summary"]
    assert "შეცვლილი წესები" not in after["summary_ka"]
    assert after["summary_ka"].startswith("ციფრული წიგნი — სულ არაუმეტეს 60 ₾, ") and after["summary_ka"].endswith("-მდე.")
    assert [p["text"] for p in after["summary_parts"] if p["edited"]] == ["60 ₾"]


async def test_the_bell_rings_for_what_matters_and_names_the_product(world):
    mandate = await world.mandate("ციფრული წიგნი", ("solana_wallet",), categories=["digital"],
                                  allowed_merchants=list(USDC_SHOPS), budget=60, max_purchases=3, min_amount_minor=0)
    await world.buy(mandate, "priceradar", "PR-CALL")
    book = world.row(await world.buy(mandate, "digishelf", "EB-VEPXIS"))
    texts = lambda: [n["text"] for n in world.s.db.all("SELECT * FROM notifications ORDER BY id")]
    assert not any("ფასების შედარება" in t for t in texts())  # the one-cent call is silent
    assert any(t.startswith("გადახდილია: ვეფხისტყაოსანი") for t in texts())
    await world.s.post.refund(book["id"])
    await world.s.post.refuse_refund(book["id"], "ფაილი ჩამოტვირთულია")
    assert "დაბრუნებაზე უარი თქვა: ვეფხისტყაოსანი" in texts()[-1]


async def test_the_offline_shopper_reports_a_failed_payment_in_words():
    from agent.scripted import NOT_BOUGHT

    assert all(not any(c.isascii() and c.isupper() for c in words.replace("Mandato AI", "")) for words in NOT_BOUGHT.values())


async def test_price_checks_are_not_orders_and_the_wallet_groups_them_by_task(world):
    mandate = await world.mandate("ციფრული წიგნი", ("solana_wallet",), categories=["digital"],
                                  allowed_merchants=list(USDC_SHOPS), budget=60, max_purchases=3, min_amount_minor=0)
    await world.buy(mandate, "priceradar", "PR-CALL")
    await world.buy(mandate, "priceradar", "PR-ELEC")
    await world.buy(mandate, "digishelf", "EB-VEPXIS")
    user = await world.login("user")
    orders = (await world.http.get("/api/orders", headers=user)).json()
    assert [o["merchant_id"] for o in orders] == ["digishelf"]
    activity = (await world.http.get("/api/wallet", headers=user)).json()["activity"]
    checks = next(a for a in activity if a["kind"] == "checks")
    assert (checks["count"], checks["usdc"], len(checks["items"])) == (2, 0.02, 2) and len(activity) == 2


async def test_new_is_only_said_of_a_shop_nobody_bought_from(world):
    merchant = await world.login("merchant")
    known = (await world.http.get("/api/merchant/techshop/reputation", headers=merchant)).json()
    unknown = (await world.http.get("/api/merchant/kidsworld/reputation", headers=merchant)).json()
    assert known["new"] is False and unknown["new"] is True


async def test_with_the_solana_rail_off_no_task_is_drafted_for_its_shops(world):
    world.s.solana.mode = "off"
    user = await world.login("user")
    out = (await world.http.post("/api/mandates/compile", headers=user, json={"user_text": "ციფრული წიგნი 20 ლარამდე"})).json()
    assert out["mandate"] is None and any("Solana" in q for q in out["questions"])
    gift = (await world.http.post("/api/mandates/compile", headers=user,
                                  json={"user_text": "დისთვის საჩუქარი, რამე ტექნიკა, 150 ლარამდე"})).json()
    assert gift["mandate"] and not set(gift["mandate"]["constraints"]["allowed_merchants"]) & set(USDC_SHOPS)


def agent_targets(world):
    return {"mandato": lambda: world.app.state.gateway, **{shop: (lambda app=app: app.state.mcp) for shop, app in world.shops.items()}}


async def shop_for(world, mandate):
    record = {"events": [], "status": "running"}
    await run_agent(OfflineShopper(), agent_targets(world), mandate, record, poll_seconds=0.01, wait_seconds=0.05)
    return [c for c in world.s.signer.calls if c[0] == "pay"], world.s.db.all("SELECT * FROM proposals WHERE merchant_id = 'priceradar'")


async def test_a_digital_task_is_told_about_price_checks_before_it_is_signed(world):
    user = await world.login("user")
    out = (await world.http.post("/api/mandates/compile", headers=user, json={"user_text": "ციფრული წიგნი 10 ლარამდე"})).json()
    constraints = out["mandate"]["constraints"]
    assert out["mandate"]["may_pay_price_checks"] is True  # even though the price service is not one of its shops
    edited = (await world.http.put(f"/api/mandates/{out['mandate']['id']}", headers=user,
                                   json={**constraints, "budget_minor": 2000, "max_amount_minor": 2000})).json()
    assert edited["mandate"]["may_pay_price_checks"] is True
    gift = (await world.http.post("/api/mandates/compile", headers=user,
                                  json={"user_text": "დისთვის საჩუქარი, რამე ტექნიკა, 150 ლარამდე"})).json()
    assert gift["mandate"]["may_pay_price_checks"] is False


@pytest.mark.parametrize("why", ["the bank blocked the price service", "the task has no wallet", "nothing digital"])
async def test_a_task_without_the_flag_pays_for_no_price_check(world, why):
    instruments, categories = ("solana_wallet",), ["digital"]
    if why == "the bank blocked the price service":
        world.s.db.set_setting("policy", {"merchant_overrides": {"priceradar": "block"}})
    elif why == "the task has no wallet":
        instruments = ("card_visa",)
    else:
        categories = ["electronics"]
    mandate = await world.mandate("ციფრული წიგნი 10 ლარამდე", instruments, categories=categories,
                                  allowed_merchants=[*USDC_SHOPS, "techshop"], budget=60, min_amount_minor=0)
    seen = (await world.http.get(f"/api/mandates/{mandate}", headers=await world.login("user"))).json()
    assert seen["may_pay_price_checks"] is False
    paid, checks = await shop_for(world, mandate)
    assert checks == [] and not any(world.engine.proposal(i)["merchant_id"] == "priceradar" for _, i in paid)


async def test_a_task_with_the_flag_does_pay_for_one(world):
    mandate = await world.mandate("ციფრული წიგნი 10 ლარამდე", ("solana_wallet",), categories=["digital"],
                                  product_types=["ebook"], allowed_merchants=["digishelf"], budget=60, min_amount_minor=0)
    _, checks = await shop_for(world, mandate)
    assert len(checks) == 1 and checks[0]["signals"]["micro"]


def test_a_model_that_adds_bookshops_to_a_digital_book_is_corrected():
    from datetime import date

    from core.compiler import finalise

    raw = {"categories": ["books", "digital"], "product_types": ["ebook"], "budget_gel": 10, "merchant_policy": "all",
           "merchants": [], "questions": [], "summary_ka": "x", "max_items": 1, "max_purchases": 1}
    c = finalise(raw, date.today(), "model", "ციფრული წიგნი 10 ლარამდე").constraints
    assert c.categories == ["digital"] and c.product_types == ["ebook"] and c.min_amount_minor == 0
    assert set(c.allowed_merchants) <= set(USDC_SHOPS) and c.allowed_merchants
    printed = finalise({**raw, "categories": ["books"], "product_types": []}, date.today(), "model", "წიგნი 40 ლარამდე")
    assert printed.constraints.categories == ["books"]


async def test_a_ready_made_situation_chooses_the_mode_while_compiling(world):
    user = await world.login("user")
    for mode in ("auto", "suggest"):
        out = (await world.http.post("/api/mandates/compile", headers=user,
                                     json={"user_text": "ციფრული წიგნი 10 ლარამდე", "autonomy": mode})).json()
        assert out["mandate"]["constraints"]["autonomy"] == mode
