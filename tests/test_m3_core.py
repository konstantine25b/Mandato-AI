"""M3: signed mandates, hard limits, receipts and the AUTO payment flow."""

import pytest

from common.crypto import verify_jws
from eval.world import World, constraints, deadline

pytestmark = pytest.mark.anyio
SPEAKER = ("techshop", "SP-JBLGO4")  # 134 GEL


@pytest.fixture
async def world(tmp_path):
    w = World(tmp_path)
    yield w
    await w.close()


async def test_auto_purchase_is_paid_ordered_and_logged(world):
    mandate = await world.mandate()
    assert world.card().held_minor == 0  # the verification hold was released
    result = await world.buy(mandate, *SPEAKER)
    assert (result["decision"], result["status"]) == ("AUTO", "CAPTURED"), world.row(result)["reasons"]
    assert set(result) == {"proposal_id", "decision", "status", "receipt_hash"}  # no score, no reasons
    row = world.row(result)
    assert world.card().balance_minor == 200_000 - 13_400 and world.card().held_minor == 0
    assert world.shops["techshop"].state.shop.orders[row["order_id"]]["status"] == "placed"
    assert world.s.receipts.verify()["ok"]
    kinds = [e["type"] for e in world.s.receipts.entries([row["id"]])]
    assert kinds == ["DECISION", "PAYMENT_HELD", "CLOSED_MANDATE", "PAYMENT_CAPTURED"]


async def test_closed_payment_mandate_carries_risk_data(world):
    mandate = await world.mandate()
    result = await world.buy(mandate, *SPEAKER)
    entry = next(e for e in world.s.receipts.entries([result["proposal_id"]]) if e["type"] == "CLOSED_MANDATE")
    closed = verify_jws(entry["payload"]["payment_mandate"], world.s.mandato_key.public_jwk, typ="mandate+jwt")
    assert closed["vct"] == "mandate.payment.1"
    assert closed["payment_amount"] == {"amount": 13_400, "currency": "GEL"}
    assert closed["risk_data"]["profile"] == "mandato.intent-confidence.v1"
    assert closed["risk_data"]["decision"] == "AUTO" and closed["risk_data"]["score"] >= 0.8
    opened = verify_jws(world.s.mandates.get(mandate)["open_payment_jwt"], world.s.mandates.user_key.public_jwk)
    assert opened["vct"] == "mandate.payment.open.1"
    assert {c["type"] for c in opened["constraints"]} >= {
        "payment.budget", "payment.amount_range", "payment.allowed_payees",
        "payment.allowed_payment_instruments", "payment.agent_recurrence",
    }
    assert opened["cnf"]["jwk"] == world.s.mandato_key.public_jwk


@pytest.mark.parametrize(
    ("overrides", "shop", "sku", "quantity", "code"),
    [
        ({"budget": 100}, "techshop", "SP-JBLGO4", 1, "BUDGET_EXCEEDED"),
        ({"allowed_merchants": ["gadgethub"]}, "techshop", "SP-JBLGO4", 1, "MERCHANT_NOT_ALLOWED"),
        ({"categories": ["books"]}, "techshop", "SP-JBLGO4", 1, "CATEGORY_NOT_ALLOWED"),
        ({"product_types": ["headphones"]}, "techshop", "SP-JBLGO4", 1, "PRODUCT_TYPE_NOT_ALLOWED"),
        ({"deadline": deadline(1)}, "techshop", "SP-JBLGO4", 1, "DELIVERY_AFTER_DEADLINE"),
        ({"budget": 500}, "techshop", "CB-ANKC", 3, "QUANTITY_EXCEEDED"),
    ],
)
async def test_hard_limits_block_and_move_no_money(world, overrides, shop, sku, quantity, code):
    mandate = await world.mandate(**overrides)
    result = await world.engine.propose(mandate, shop, await world.checkout(shop, sku, quantity))
    assert result["decision"] == "BLOCK" and code in world.codes(result)
    assert world.card().balance_minor == 200_000 and world.card().held_minor == 0


async def test_forged_checkout_and_wrong_merchant_are_blocked(world):
    from common.crypto import SigningKey, verify_jws as verify

    mandate = await world.mandate()
    real = await world.checkout(*SPEAKER)
    payload = verify(real, world.shops["techshop"].state.shop.key.public_jwk)
    payload["total_minor"] = 1
    forged = SigningKey.generate().sign(payload, typ="checkout+jwt")
    result = await world.engine.propose(mandate, "techshop", forged)
    assert result["decision"] == "BLOCK" and "BAD_CHECKOUT_SIGNATURE" in world.codes(result)
    other = await world.engine.propose(mandate, "gadgethub", real)
    assert other["decision"] == "BLOCK"
    unknown = await world.engine.propose(mandate, "evil-shop", real)
    assert unknown["decision"] == "BLOCK" and "UNKNOWN_MERCHANT" in world.codes(unknown)
    assert world.card().balance_minor == 200_000


async def test_replay_charges_once(world):
    mandate = await world.mandate(budget=500, max_purchases=5)
    token = await world.checkout(*SPEAKER)
    first = await world.engine.propose(mandate, "techshop", token)
    second = await world.engine.propose(mandate, "techshop", token)
    third = await world.engine.propose(mandate, "techshop", token, instrument_id="pi_other")
    assert first["proposal_id"] == second["proposal_id"] == third["proposal_id"]
    assert world.card().balance_minor == 200_000 - 13_400


async def test_concurrent_carts_cannot_both_spend_the_mandate(world):
    import asyncio

    mandate = await world.mandate()
    a = await world.checkout(*SPEAKER)
    b = await world.checkout("techshop", "SP-ANK2")
    results = await asyncio.gather(
        world.engine.propose(mandate, "techshop", a), world.engine.propose(mandate, "techshop", b)
    )
    assert sorted(r["status"] for r in results) == ["BLOCKED", "CAPTURED"]
    blocked = next(r for r in results if r["status"] == "BLOCKED")
    assert "PURCHASE_LIMIT_REACHED" in world.codes(blocked)


async def test_database_tampering_does_not_widen_the_mandate(world):
    mandate = await world.mandate()
    wide = constraints(budget=5000).model_dump()
    world.s.db.update("mandates", mandate, constraints=wide)
    result = await world.buy(mandate, "techshop", "SP-JBLFL6")  # 299 GEL
    assert result["decision"] == "BLOCK" and "BUDGET_EXCEEDED" in world.codes(result)


async def test_revoked_and_unsigned_mandates_cannot_pay(world):
    from core.services import DEMO_USER

    mandate = await world.mandate()
    world.s.mandates.set_status(mandate, "revoked", "test")
    assert (await world.buy(mandate, *SPEAKER))["status"] == "MANDATE_NOT_ACTIVE"
    draft = world.s.mandates.create_draft(DEMO_USER, "x", constraints(), {})
    assert (await world.buy(draft, *SPEAKER))["status"] == "MANDATE_NOT_ACTIVE"
    assert (await world.buy("m_nope", *SPEAKER))["status"] == "MANDATE_NOT_ACTIVE"


async def test_receipt_chain_detects_edits_and_deletions(world):
    mandate = await world.mandate()
    await world.buy(mandate, *SPEAKER)
    assert world.s.receipts.verify()["ok"]
    original = world.s.db.one("SELECT payload_json FROM receipts WHERE seq = 3")
    world.s.db.execute("UPDATE receipts SET payload_json = '{\"decision\":\"AUTO\"}' WHERE seq = 3")
    broken = world.s.receipts.verify()
    assert not broken["ok"] and broken["broken_at"] == 3
    world.s.db.execute("DELETE FROM receipts WHERE seq = 3")
    assert world.s.receipts.verify()["problem"] in ("missing entry", "broken link")
    assert original
