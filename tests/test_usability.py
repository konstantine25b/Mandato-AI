"""docs/usability_fixes.md: one test or more per item that lives on the server."""

import time

import pytest

from common.provenance import DECIDERS, decisive, decided_by, headline, layer_of, only_a_suggestion
from core.auth import SHORT_SESSION_SECONDS
from eval.world import ADDRESS, World

pytestmark = pytest.mark.anyio


@pytest.fixture
async def world(tmp_path):
    w = World(tmp_path)
    yield w
    await w.close()


def agree(row: dict) -> None:
    """A1: the headline, the "why" and the label come from one and the same reason."""
    reason = decisive(row["decision"], row["reasons"], row["signals"])
    assert reason is not None, row["reasons"]
    assert row["decided_by"] == (reason.get("layer") or layer_of(reason["code"]))
    said = headline(row["decision"], row["reasons"], row["signals"])
    assert said and (reason["code"] == "USER_REQUEST" or reason["text_ka"].startswith(said))


async def view(world, proposal_id):
    return (await world.http.get(f"/api/proposals/{proposal_id}", headers=await world.login("user"))).json()


async def test_a1_suggest_first_without_an_address_is_about_the_address(world):
    world.s.db.set_setting("profile", {"delivery_address": ""})
    result = await world.buy(await world.mandate(autonomy="suggest"), "gadgethub", "SP-JBLGO4")  # score below the line
    row = world.row(result)
    agree(row)
    seen = await view(world, result["proposal_id"])
    assert "მისამართი" in seen["headline"] and seen["decided_by"] == "user_limit" and "მისამართი" in seen["why"]


@pytest.mark.parametrize("case", ["suggest", "score", "over_budget", "attack", "bank_auto", "blocked_shop"])
async def test_a1_why_and_decided_by_name_the_same_reason(world, case):
    shop, sku, mandate = "techshop", "SP-JBLGO4", {}
    if case == "suggest":
        mandate = {"autonomy": "suggest"}
    if case == "score":
        shop, sku = "gadgethub", "HP-SCX20"
        mandate = {"text": "ყურსასმენი 170 ლარამდე", "budget": 170, "product_types": ["headphones"]}
    if case == "over_budget":
        mandate = {"budget": 50}
    if case == "attack":
        shop, sku = "zoomstore", "ZS-TRAP-BOX"
    if case == "bank_auto":
        world.s.db.set_setting("policy", {"bounds": {"max_auto_amount": 10}})
    if case == "blocked_shop":
        world.s.db.set_setting("profile", {"delivery_address": ADDRESS, "shops_block": ["techshop"]})
    row = world.row(await world.buy(await world.mandate(**mandate), shop, sku))
    agree(row)
    reason = decisive(row["decision"], row["reasons"], row["signals"])
    seen = await view(world, row["id"])
    assert reason["text_ka"] in seen["why"] or seen["why"].startswith("რადგან")
    assert "ზღვარს (" not in seen["headline"]  # B3: no scores in the headline


async def test_a1_the_label_after_a_yes_and_after_an_automatic_payment(world):
    auto = world.row(await world.buy(await world.mandate(), "techshop", "SP-JBLGO4"))
    assert (auto["decision"], auto["decided_by"]) == ("AUTO", "bank_policy") and decided_by("AUTO", [], {}) == "bank_policy"
    asked = await world.buy(await world.mandate(autonomy="suggest"), "techshop", "SP-JBLGO4")
    await world.engine.resolve(asked["proposal_id"], True)
    row = world.row(asked)
    assert row["status"] == "CAPTURED" and row["decided_by"] == "user_approval" and row["decided_by"] in DECIDERS


async def test_b2_only_your_own_choice_is_calm(world):
    calm = await world.buy(await world.mandate(autonomy="suggest"), "techshop", "SP-JBLGO4")
    seen = await view(world, calm["proposal_id"])
    assert seen["calm"] and seen["decided_by"] == "user_limit" and only_a_suggestion("ASK", seen["reasons"], world.row(calm)["signals"])
    doubtful = await world.buy(await world.mandate("ყურსასმენი 170 ლარამდე", budget=170, autonomy="suggest",
                                                   product_types=["headphones"]), "gadgethub", "HP-SCX20")
    seen = await view(world, doubtful["proposal_id"])
    assert not seen["calm"] and "ჯერ შემომთავაზე" not in seen["headline"]


async def test_b4_a_cheap_first_purchase_in_a_trusted_shop_is_paid(world):
    mandate = await world.mandate("წიგნი 50 ლარამდე", budget=50, categories=["books"], product_types=["book"])
    result = await world.buy(mandate, "bookhouse", "BK-LITTLE")
    row = world.row(result)
    assert (row["decision"], row["status"]) == ("AUTO", "CAPTURED"), (row["score"], row["reasons"])
    assert next(r["impact"] for r in row["reasons"] if r["code"] == "NEW_MERCHANT") == -0.05
    other = world.row(await world.buy(await world.mandate("ყურსასმენი 170 ლარამდე", budget=170), "gadgethub", "HP-SCX20"))
    assert next(r["impact"] for r in other["reasons"] if r["code"] == "NEW_MERCHANT") == -0.15


async def compiled(world, text):
    response = await world.http.post("/api/mandates/compile", headers=await world.login("user"), json={"user_text": text})
    assert response.status_code == 200, response.text
    return response.json()


async def drafts(world):
    rows = (await world.http.get("/api/mandates", headers=await world.login("user"))).json()
    return [m["id"] for m in rows if m["status"] == "draft"]


@pytest.mark.parametrize("reply", ["50 ლარამდე", "100 ლარამდე", "200 ლარამდე", "500 ლარამდე"])
async def test_a4_a_budget_chip_answers_the_budget_question(world, reply):
    asked = await compiled(world, "ყურსასმენი")
    assert asked["mandate"] is None and any("ბიუჯეტი" in q for q in asked["questions"])
    assert (await compiled(world, f"ყურსასმენი, {reply}"))["mandate"]


@pytest.mark.parametrize("reply", ["ტექნიკა", "წიგნი", "სათამაშო", "სპორტული ინვენტარი", "სახლისთვის ნივთი"])
async def test_a4_a_category_chip_answers_the_category_question(world, reply):
    asked = await compiled(world, "რამე კარგი მიყიდე, 200 ლარამდე")
    assert asked["mandate"] is None and any("რა ტიპის ნივთი" in q for q in asked["questions"])
    assert (await compiled(world, f"რამე კარგი მიყიდე, 200 ლარამდე, {reply}"))["mandate"], reply


async def test_a5_one_draft_that_can_be_deleted_and_expires(world):
    first = (await compiled(world, "დინამიკი 150 ლარამდე"))["mandate"]["id"]
    second = (await compiled(world, "წიგნი 50 ლარამდე"))["mandate"]["id"]
    assert await drafts(world) == [second] and first != second
    user = await world.login("user")
    assert (await world.http.delete(f"/api/mandates/{second}", headers=user)).status_code == 200
    assert await drafts(world) == []
    signed = await world.mandate()
    assert (await world.http.delete(f"/api/mandates/{signed}", headers=user)).status_code == 409
    third = (await compiled(world, "დინამიკი 150 ლარამდე"))["mandate"]["id"]
    world.s.db.update("mandates", third, created_at=time.time() - 25 * 3600)
    assert await drafts(world) == [] and world.s.receipts.verify()["ok"]


async def test_a6_an_answered_question_is_marked_done(world):
    result = await world.buy(await world.mandate(autonomy="suggest"), "techshop", "SP-JBLGO4")
    user = await world.login("user")

    async def inbox():
        out = (await world.http.get("/api/notifications", headers=user)).json()
        mine = [n for n in out["items"] if n["proposal_id"] == result["proposal_id"] and n["kind"] == "APPROVAL_REQUESTED"]
        return mine[0], out["unseen"]

    waiting, unseen = await inbox()
    assert not waiting["done"] and unseen >= 1 and waiting["mandate_id"]
    await world.engine.resolve(result["proposal_id"], False)
    answered, after = await inbox()
    assert answered["done"] and after < unseen + 1


async def test_b7_a_pin_typed_elsewhere_opens_the_bank_app_for_ten_minutes(world, monkeypatch):
    out = (await world.http.post("/api/auth/login", json={"role": "bank", "secret": "1234", "short": True})).json()
    headers = {"authorization": f"Bearer {out['token']}"}
    assert (await world.http.get("/api/bank/inbox", headers=headers)).status_code == 200
    later = time.time() + SHORT_SESSION_SECONDS + 5
    monkeypatch.setattr("core.auth.time.time", lambda: later)
    assert (await world.http.get("/api/bank/inbox", headers=headers)).status_code == 401
    result_pin = await world.http.post("/api/bank/approvals/x", headers=headers, json={"approve": True, "pin": ""})
    assert result_pin.status_code == 401


async def draft_of(world, mandate_id):
    return (await world.http.get(f"/api/mandates/{mandate_id}", headers=await world.login("user"))).json()


async def set_limits(world, **changes):
    user = await world.login("user")
    current = (await world.http.get("/api/user/profile", headers=user)).json()["profile"]
    done = await world.http.put("/api/user/profile", headers=user, json={"pin": "1234", "profile": {**current, **changes}})
    assert done.status_code == 200, done.text


async def test_raising_a_limit_lets_the_waiting_draft_use_it(world):
    made = (await compiled(world, "ლეპტოპი 3000 ლარამდე"))["mandate"]
    assert made["constraints"]["max_amount_minor"] == 50_000
    assert any("მუდმივი ლიმიტი" in a for a in made["summary"]["assumptions"])
    await set_limits(world, per_purchase_limit_gel=3000, monthly_limit_gel=6000)
    after = await draft_of(world, made["id"])
    assert after["constraints"]["max_amount_minor"] == 300_000
    assert not any("მუდმივი ლიმიტი" in a for a in after["summary"]["assumptions"])
    await set_limits(world, per_purchase_limit_gel=200)
    assert (await draft_of(world, made["id"]))["constraints"]["max_amount_minor"] == 20_000


async def test_an_amount_set_by_hand_is_not_overwritten_and_the_old_warning_goes(world):
    made = (await compiled(world, "ლეპტოპი 3000 ლარამდე"))["mandate"]
    lowered = {**made["constraints"], "budget_minor": 50_000, "max_amount_minor": 40_000}
    assert (await world.http.put(f"/api/mandates/{made['id']}", headers=await world.login("user"), json=lowered)).status_code == 200
    assert not any("მუდმივი ლიმიტი" in a for a in (await draft_of(world, made["id"]))["summary"]["assumptions"])
    await set_limits(world, per_purchase_limit_gel=3000, monthly_limit_gel=6000)
    assert (await draft_of(world, made["id"]))["constraints"]["max_amount_minor"] == 40_000


async def test_the_profile_says_when_first_purchases_will_still_ask(tmp_path):
    for history, expected in ((False, 3), (True, 0)):
        folder = tmp_path / str(history)
        folder.mkdir()
        w = World(folder, history=history)
        try:
            out = (await w.http.get("/api/user/profile", headers=await w.login("user"))).json()
            assert out["first_purchases_ask"] == expected
        finally:
            await w.close()


@pytest.mark.parametrize("models", [
    ["რა ტიპის ნივთის ყიდვა გსურთ და რა ბიუჯეტი გაქვთ?"],  # seen from gemini-3.5-flash-lite
    ["რა ბიუჯეტი გაქვთ?", "რომელი კატეგორია გაინტერესებთ?"], [],
])
def test_a_models_questions_are_not_repeated_beside_ours(models):
    from datetime import date

    from core.compiler import finalise

    out = finalise({"questions": models}, date(2026, 12, 3), "fake", "რამე კარგი მიყიდე")
    assert out.constraints is None and len(out.questions) == 2
    assert out.questions[0] == "რა არის მაქსიმალური ბიუჯეტი ლარებში?" and "რა ტიპის ნივთი გსურთ" in out.questions[1]


def test_a_models_other_question_survives():
    from datetime import date

    from core.compiler import finalise

    out = finalise({"questions": ["ვისთვის არის საჩუქარი?"]}, date(2026, 12, 3), "fake", "რამე კარგი მიყიდე")
    assert "ვისთვის არის საჩუქარი?" in out.questions and len(out.questions) == 3
