"""One status per task for the customer, and which task opens by itself. Display only."""

import time

import pytest

from core.task_list import display, grouped, short_title
from eval.world import World
from common.shop_directory import USDC_SHOPS

pytestmark = pytest.mark.anyio


def mandate(status="active", text="ფეხბურთის ბურთი 100 ლარამდე"):
    return {"id": "m", "status": status, "user_text": text}


def proposal(status, total=8600, merchant="sportline", micro=False, at=1.0, fx=None, installment=False):
    signals = {"micro": True} if micro else {}
    if installment:
        signals["installment"] = {}
    return {"status": status, "total_minor": total, "refunded_minor": 0, "merchant_id": merchant, "created_at": at,
            "signals": signals, "checkout": {"fx": fx, "line_items": [{"product": {"brand": "Adidas", "model": "UCL"}}]}}


@pytest.mark.parametrize("text,title", [
    ("ფეხბურთის ბურთი 100 ლარამდე", "ფეხბურთის ბურთი"), ("დისთვის საჩუქარი, რამე ტექნიკა, 150 ლარამდე", "დისთვის საჩუქარი, რამე ტექნიკა"),
    ("headphones up to 150 GEL only from Alta", "headphones only from Alta"), ("yursasmeni 150 laramde", "yursasmeni"),
    ("ლეპტოპი 3000 ₾", "ლეპტოპი"), ("iPhone 15 case", "iPhone 15 case"),
])
def test_the_title_leaves_the_budget_out(text, title):
    assert short_title(text) == title


@pytest.mark.parametrize("m,rows,searching,status,pill", [
    (mandate(), [proposal("AWAITING_APPROVAL")], False, "needs_answer", "გკითხავთ"),
    (mandate(), [proposal("DECLINED")], False, "needs_answer", "გკითხავთ"),
    (mandate("pending_signature"), [], False, "needs_answer", "გკითხავთ"),
    (mandate(), [], True, "searching", "ეძებს"),
    (mandate(), [proposal("BLOCKED")], True, "searching", "ეძებს"),
    (mandate(), [proposal("CAPTURED", 13900)], False, "bought", "ნაყიდი · 139 ₾"),
    (mandate("revoked"), [proposal("CAPTURED", 551, "digishelf", fx={"amount_minor": 200})], False, "bought", "ნაყიდი · 2.00 USDC"),
    (mandate(), [proposal("REFUND_REQUESTED")], False, "refund", "დაბრუნება: მოლოდინში"),
    (mandate(), [proposal("REFUNDED")], False, "refund", "დაბრუნებული"),
    (mandate(), [proposal("BLOCKED")], False, "blocked", "დაბლოკა"),
    (mandate("revoked"), [], False, "ended", "დასრულდა"),
    (mandate(), [], False, "ended", "დასრულდა"),
    (mandate(), [proposal("REJECTED")], False, "ended", "დასრულდა"),
    (mandate("revoked"), [proposal("DECLINED")], False, "ended", "დასრულდა"),
    (mandate(), [proposal("CAPTURED", 3, "priceradar", micro=True)], False, "ended", "დასრულდა"),
])
def test_one_status_per_task(m, rows, searching, status, pill):
    out = display(m, rows, searching)
    assert (out["status"], out["pill"]) == (status, pill)
    assert "აქტიური" not in str(out)


def test_what_opens_by_itself():
    def task(name, status):
        return {"id": name, "display": {"status": status}}

    finished = [task(f"done{i}", "bought") for i in range(5)]
    assert grouped(finished)["open"] is None and len(grouped(finished)["done"]) == 3 and grouped(finished)["finished"] == 5
    assert grouped([*finished, task("look", "searching")])["open"] == "look"
    assert grouped([task("look", "searching"), task("newer", "needs_answer"), task("older", "needs_answer")])["open"] == "newer"


async def test_the_list_over_http_keeps_drafts_out(tmp_path):
    world = World(tmp_path)
    try:
        user = await world.login("user")
        draft = (await world.http.post("/api/mandates/compile", headers=user, json={"user_text": "ლეპტოპი 3000 ლარამდე"})).json()["mandate"]
        bought = await world.mandate()
        await world.buy(bought, "techshop", "SP-JBLGO4")
        ebook = await world.mandate("ციფრული წიგნი 20 ლარამდე", ("solana_wallet",), categories=["digital"],
                                    allowed_merchants=list(USDC_SHOPS), budget=60, autonomy="suggest")
        await world.buy(ebook, "digishelf", "EB-VEPXIS")
        out = (await world.http.get("/api/tasks", headers=user)).json()
        ids = [t["id"] for group in ("waiting", "running", "done") for t in out[group]]
        assert draft["id"] not in ids and ebook in ids and bought in ids
        assert out["open"] == ebook and out["waiting"][0]["display"]["title"] == "ციფრული წიგნი"
        running = (await world.http.get(f"/api/tasks?searching={await world.mandate()}", headers=user)).json()
        assert running["running"][0]["display"]["pill"] == "ეძებს"
    finally:
        await world.close()
    assert time.time()


def test_when_nothing_fits_the_budget_the_task_waits_for_the_person():
    price_check = proposal("CAPTURED", 3, "priceradar", micro=True)
    out = display(mandate(), [price_check], False, too_low=True)
    assert (out["status"], out["pill"]) == ("needs_answer", "გკითხავთ")
    assert display(mandate(), [], True, too_low=True)["status"] == "searching"  # still at it
    assert display(mandate("revoked"), [], False, too_low=True)["status"] == "ended"
    assert display(mandate(), [proposal("CAPTURED")], False, too_low=True)["status"] == "bought"
