"""The bank's Audit page by customer (bank audit plan)."""

import asyncio
import re
import time

import pytest

from common.config import ROOT
from core.firewall import safe_label
from core.services import CUSTOMERS, DEMO_USER
from eval.world import World
from tests.test_solana_pay import give_back, wallet

pytestmark = pytest.mark.anyio


@pytest.fixture
async def world(tmp_path):
    w = World(tmp_path)
    yield w
    await w.close()


async def ask(world, path, seat="operator"):
    return await world.http.get(f"/api/operator/{path}", headers=await world.login(seat) if seat else {})


async def rows(world, user=DEMO_USER, rail=""):
    response = await ask(world, f"customers/{user}/transactions" + (f"?rail={rail}" if rail else ""))
    assert response.status_code == 200, response.text
    return response.json()


async def test_the_customer_table_has_the_real_one_and_two_card_only_demos(world):
    table = (await ask(world, "customers")).json()
    assert [c["id"] for c in table] == list(CUSTOMERS) and [c["demo"] for c in table] == [False, True, True]
    real, nino, levan = table
    assert (real["transactions"], real["blocked"], real["month_usdc"]) == (0, 0, 0)
    assert nino["transactions"] == 4 and nino["tier"] == "standard" and not nino["paused"]
    assert levan["transactions"] == 2 and levan["tier"] == "new" and levan["paused"]


async def test_seeded_customers_have_only_their_history_and_nothing_invented(world):
    for user in ("demo-card-1", "demo-card-2"):
        mine = await rows(world, user)
        assert mine and all(r["kind"] == "seeded" and r["rail"] == "tbc_card" and r["solana"] is None
                            and r["usdc"] is None and r["receipt_hash"] is None and r["proposal_id"] is None for r in mine)
        assert await rows(world, user, "solana_usdc") == []
        assert (await ask(world, f"receipts?user_id={user}")).json()["entries"] == []


async def test_card_blocked_and_refunded_purchases_carry_their_proof(world):
    paid = world.row(await world.buy(await world.mandate(autonomy="auto"), "techshop", "SP-JBLGO4"))
    assert paid["status"] == "CAPTURED"
    blocked = world.row(await world.buy(await world.mandate(budget=20), "techshop", "SP-JBLGO4"))
    await world.s.post.refund(paid["id"])
    mine = await rows(world)
    by_key = {r["key"]: r for r in mine}
    card = by_key[paid["id"]]
    entry = next(e for e in world.s.receipts.entries([paid["id"]]) if e["type"] == "PAYMENT_CAPTURED")
    assert (card["payment_id"], card["receipt_hash"], card["receipt_ok"]) == (paid["rail_payment_id"], entry["hash"], True)
    assert (card["status"], card["rail"], card["decided_by"], card["decision"]) == ("REFUNDED", "tbc_card", "mandato", "AUTO")
    assert card["task"] and card["items"] and card["amount_gel"] == paid["total_minor"] / 100
    refund = next(r for r in mine if r["kind"] == "refund")
    assert refund["proposal_id"] == paid["id"] and refund["amount_gel"] == card["amount_gel"] and refund["receipt_ok"]
    assert refund["receipt_hash"] != card["receipt_hash"]
    refused = by_key[blocked["id"]]
    assert refused["decision"] == "BLOCK" and refused["receipt_ok"] and refused["payment_id"] is None
    table = (await ask(world, "customers")).json()[0]
    assert (table["transactions"], table["blocked"], table["month_gel"]) == (2, 1, 0)


async def test_a_broken_chain_is_not_called_checked(world):
    first = world.row(await world.buy(await world.mandate(autonomy="auto"), "techshop", "SP-JBLGO4"))
    entry = next(e for e in world.s.receipts.entries([first["id"]]) if e["type"] == "PAYMENT_CAPTURED")
    world.s.db.execute("UPDATE receipts SET payload_json = '{}' WHERE seq = ?", (entry["seq"],))
    assert (await rows(world))[0]["receipt_ok"] is False


async def test_a_solana_purchase_has_explorer_and_memo_links_and_the_same_ones_as_the_customer(world):
    # bought e-books at this shop before, so a small one is paid without a question
    world.s.db.insert("history", user_id=DEMO_USER, merchant_id="digishelf", product_type="ebook", category="digital",
                      amount_minor=600, ts=time.time() - 10 * 86400, seeded=1)
    bought = world.row(await world.buy(await wallet(world), "digishelf", "EB-VEPXIS"))
    mock = next(r for r in await rows(world) if r["key"] == bought["id"])
    assert mock["solana"]["mode"] == "mock" and mock["solana"]["signature"] and mock["solana"]["explorer"] is None
    world.s.solana.mode = "devnet"
    still = next(r for r in await rows(world) if r["key"] == bought["id"])
    assert still["solana"]["explorer"] is None and still["solana"]["mode"] == "mock"  # a simulation never gets a link
    grant = {**bought["signals"]["solana"], "signature": "5" * 88, "memo": "4" * 88}  # shaped like real ones
    world.s.db.update("proposals", bought["id"], signals={**bought["signals"], "solana": grant})
    row = next(r for r in await rows(world) if r["key"] == bought["id"])
    assert row["solana"]["explorer"] == f"https://explorer.solana.com/tx/{grant['signature']}?cluster=devnet"
    assert row["solana"]["memo_explorer"] == f"https://explorer.solana.com/tx/{grant['memo']}?cluster=devnet"
    assert row["usdc"] == 2.0 and row["rail"] == "solana_usdc"
    assert row["receipt_hash"] == next(e for e in world.s.receipts.entries([bought["id"]]) if e["type"] == "SOLANA_PAID")["hash"]
    theirs = (await world.http.get("/api/wallet", headers=await world.login("user"))).json()["activity"]
    assert next(a for a in theirs if a["kind"] == "paid")["explorer"] == row["solana"]["explorer"]
    world.s.solana.mode = "mock"
    world.s.db.update("proposals", bought["id"], signals=world.engine.proposal(bought["id"])["signals"] | {"solana": bought["signals"]["solana"]})
    await give_back(world, bought["id"])
    mine = await rows(world)
    refund = next(r for r in mine if r["kind"] == "refund")
    theirs = (await world.http.get("/api/wallet", headers=await world.login("user"))).json()["activity"]
    returned = next(a for a in theirs if a["kind"] == "refund")
    assert (refund["solana"]["explorer"], refund["usdc"]) == (returned["explorer"], returned["usdc"]) and refund["receipt_ok"]

async def test_price_checks_are_one_row_per_task_with_every_transaction_inside(world):
    mandate = await wallet(world)
    for sku in ("PR-CALL", "PR-ELEC"):
        assert (await world.buy(mandate, "priceradar", sku))["decision"] == "AUTO"
    group = [r for r in await rows(world) if r["kind"] == "checks"]
    assert len(group) == 1 and group[0]["count"] == 2 and group[0]["usdc"] == pytest.approx(0.02)
    assert len({i["signature"] for i in group[0]["checks"]}) == 2 and all(i["receipt_ok"] for i in group[0]["checks"])
    assert len(await rows(world)) == 1  # not also listed one by one


async def test_the_rail_filter(world):
    card = world.row(await world.buy(await world.mandate(), "techshop", "SP-JBLGO4"))
    chain = world.row(await world.buy(await wallet(world), "digishelf", "EB-VEPXIS"))
    assert [r["key"] for r in await rows(world, rail="tbc_card")] == [card["id"]]
    assert [r["key"] for r in await rows(world, rail="tpay")] == [card["id"]]
    assert [r["key"] for r in await rows(world, rail="solana_usdc")] == [chain["id"]]
    assert await rows(world, rail="installments") == []
    assert (await ask(world, f"customers/{DEMO_USER}/transactions?rail=cash")).status_code == 422


async def test_the_audit_log_can_be_narrowed_to_one_customer(world):
    row = world.row(await world.buy(await world.mandate(), "techshop", "SP-JBLGO4"))
    world.s.receipts.append("POLICY_CHANGED", "operator", {})
    everything = (await ask(world, "receipts")).json()["entries"]
    mine = (await ask(world, f"receipts?user_id={DEMO_USER}")).json()
    assert mine["check"]["ok"] and {row["id"], row["mandate_id"]} <= {e["subject"] for e in mine["entries"]}
    assert "operator" in {e["subject"] for e in everything} and "operator" not in {e["subject"] for e in mine["entries"]}


@pytest.mark.parametrize("path", ["customers", f"customers/{DEMO_USER}/transactions", "receipts", f"receipts?user_id={DEMO_USER}"])
async def test_only_the_bank_reads_the_audit(world, path):
    assert (await ask(world, path, "user")).status_code == 403
    assert (await ask(world, path, None)).status_code == 401
    assert (await world.http.post(f"/api/operator/{path}", headers=await world.login("operator"))).status_code == 405


async def test_an_unknown_customer_is_404(world):
    assert (await ask(world, "customers/nobody/transactions")).status_code == 404
    assert (await ask(world, "receipts?user_id=nobody")).status_code == 404


async def test_two_payments_meeting_a_new_shop_at_once_do_not_trip_over_its_key(world):
    world.s.db.execute("DELETE FROM merchants")
    first, second = await asyncio.gather(*(world.s.merchants.public_key("techshop") for _ in range(2)))
    assert first == second


async def test_a_refunded_price_check_is_not_lost_and_not_called_paid(world):
    mandate = await wallet(world)
    check = world.row(await world.buy(mandate, "priceradar", "PR-CALL"))
    await world.s.post.refund(check["id"], reason="merchant")  # only the shop can send a call's price back
    mine = await rows(world)
    theirs = (await world.http.get("/api/wallet", headers=await world.login("user"))).json()["activity"]
    returned = next(a for a in theirs if a["kind"] == "refund")
    back = [r for r in mine if r["kind"] == "refund"]
    assert [r["solana"]["signature"] for r in back] == [returned["signature"]] and back[0]["receipt_ok"]
    group = next(r for r in mine if r["kind"] == "checks")
    assert group["count"] == 1 and group["status"] == "REFUNDED"


async def test_a_price_check_the_person_approved_is_not_shown_as_automatic(world):
    world.s.db.set_setting("policy", {"micro": {"max_payment_usd": 0.05, "per_task_usd": 0.0, "per_day_usd": 2.0}})
    asked = await world.buy(await wallet(world), "priceradar", "PR-CALL")
    assert asked["decision"] == "ASK"
    await world.engine.resolve(asked["proposal_id"], True, None, "pin")
    group = next(r for r in await rows(world) if r["kind"] == "checks")
    assert (group["decision"], group["decided_by"]) == ("ASK", "customer")


async def test_a_card_refund_confirmed_late_still_has_its_row(world):
    paid = world.row(await world.buy(await world.mandate(autonomy="auto"), "techshop", "SP-JBLGO4"))
    await world.s.tpay.refund(paid["rail_payment_id"], paid["total_minor"])  # the bank did it, the answer got lost
    await world.engine.reconcile(paid["id"])
    assert world.engine.proposal(paid["id"])["status"] == "REFUNDED"
    back = [r for r in await rows(world) if r["kind"] == "refund"]
    assert len(back) == 1 and back[0]["amount_gel"] == paid["total_minor"] / 100 and back[0]["receipt_ok"]


async def test_a_refused_cart_from_an_unknown_shop_does_not_break_the_page(world):
    await world.engine.propose(await world.mandate(), "nowhere", "not-a-checkout")
    row = (await rows(world))[0]
    assert row["decision"] == "BLOCK" and row["shop_name"] == "nowhere" and row["receipt_ok"]
    assert (await ask(world, "customers")).json()[0]["blocked"] == 1


async def test_a_stranger_failing_to_sign_in_does_not_count_against_the_customer(world):
    before = (await ask(world, "customers")).json()[0]["score"]
    for _ in range(3):
        assert (await world.http.post("/api/auth/login", json={"role": "bank", "secret": "0000"})).status_code == 401
    assert (await ask(world, "customers")).json()[0]["score"] == before


async def test_a_simulation_forgotten_by_a_restart_claims_nothing(world):
    asked = world.row(await world.buy(await wallet(world), "digishelf", "EB-VEPXIS"))
    await world.engine.resolve(asked["id"], True, None, "pin")
    world.s.signer.sent.clear(), world.s.signer.memos.clear()  # what a restart does to the mock signer
    seen = await world.http.get(f"/api/proposals/{asked['id']}/chain", headers=await world.login("operator"))
    assert seen.json() == {"stage": "none", "receipt": "none"}


async def test_georgian_product_names_survive_for_the_auditor(world):
    assert safe_label("ვეფხისტყაოსანი (ე-წიგნი)") == "ვეფხისტყაოსანი (ე-წიგნი)"
    assert safe_label("საღამოს ზღაპრები (აუდიო)", 60) == "საღამოს ზღაპრები (აუდიო)"
    assert safe_label("Sony<script>") == "Sonyscript" and safe_label("???") == "[unnamed]"
    row = world.row(await world.buy(await wallet(world), "digishelf", "EB-VEPXIS"))
    assert all(a["model"] not in ("[unnamed]", "()", "(-)") for a in row["alternatives"])


async def test_an_old_simulation_seen_on_devnet_is_not_called_a_wrong_recipient(world):
    asked = world.row(await world.buy(await wallet(world), "digishelf", "EB-VEPXIS"))
    await world.engine.resolve(asked["id"], True, None, "pin")
    world.s.solana.mode = "devnet"
    world.s.solana.address = lambda shop: "9" * 44  # the registry now holds the real devnet wallet
    seen = world.s.solana.view(world.engine.proposal(asked["id"]))
    assert (seen["mode"], seen["pay_to"], seen["registry_match"], seen["explorer"]) == ("mock", None, None, None)


def test_every_journal_entry_has_a_georgian_name():
    code = "".join(f.read_text() for f in (ROOT / "core").glob("*.py"))
    kinds = set(re.findall(r'receipts\.append\(\s*"([A-Z_]+)"', code)) | set(re.findall(r'_finish\(p, "[A-Z_]+", "([A-Z_]+)"', code))
    kinds |= {f"MANDATE_{s}" for s in ("SIGNED", "REVOKED", "REJECTED", "FROZEN")}
    screen = (ROOT / "apps" / "web" / "src" / "screens" / "Dashboard.tsx").read_text()
    names = screen[screen.index("const RECEIPT_KA"):]
    assert not {k for k in kinds if not re.search(rf"\b{k}:", names[:names.index("};")])}
