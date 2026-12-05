"""Foreign prices converted before any rule looks at them, and credit that is never automatic."""

import pytest

from common.crypto import verify_jws
from core.engine import EngineError
from eval.world import ADDRESS, World

pytestmark = pytest.mark.anyio
OPEN = {"per_purchase_limit_gel": 5000, "monthly_limit_gel": 100000, "delivery_address": ADDRESS,
        "installments_allowed": True, "installment_max_gel": 1000}
SPEAKER = ("globalbox", "SP-JBLFL6")  # priced in USD


@pytest.fixture
async def world(tmp_path):
    world = World(tmp_path)
    world.s.db.set_setting("profile", OPEN)
    yield world
    await world.close()


def settings(world, **changes):
    world.s.db.set_setting("profile", {**OPEN, **changes})


async def sell(world):
    return (await world.s.rates.commercial(["USD"]))[0].sell


# -- foreign currency ---------------------------------------------------------------------
async def test_a_dollar_cart_is_judged_and_paid_in_lari(world):
    rate = await sell(world)
    usd = world.shops["globalbox"].state.shop.products["SP-JBLFL6"]["price_minor"]
    result = await world.buy(await world.mandate(budget=500), *SPEAKER)
    row = world.row(result)
    fx = row["checkout"]["fx"]
    assert row["checkout"]["currency"] == "GEL" and fx["currency"] == "USD" and fx["rate"] == rate
    assert fx["amount_minor"] >= usd and abs(row["total_minor"] - fx["amount_minor"] * rate) <= 2
    assert fx["rate_type"] == "TBC commercial sell" and fx["at"]
    decision = next(e for e in world.s.receipts.entries([row["id"]]) if e["type"] == "DECISION")
    assert set(decision["payload"]["fx"]) == {"amount_minor", "currency", "rate", "rate_type", "at"}
    view = (await world.http.get(f"/api/proposals/{row['id']}", headers=await world.login("user"))).json()
    assert view["fx"]["currency"] == "USD" and view["fx"]["rate"] == rate


async def test_limits_apply_to_the_converted_amount(world):
    rate = await sell(world)
    usd = world.shops["globalbox"].state.shop.products["SP-JBLFL6"]["price_minor"] / 100
    budget = int(usd * rate) - 5  # more lari than the budget, fewer "units" than it
    assert usd < budget
    result = await world.buy(await world.mandate(budget=budget), *SPEAKER)
    assert result["decision"] == "BLOCK" and "BUDGET_EXCEEDED" in world.codes(result)


async def test_price_sanity_compares_converted_prices(world):
    result = await world.buy(await world.mandate(budget=500), *SPEAKER)
    codes = world.codes(result)
    assert "PRICE_FAIR" in codes and "PRICE_SUSPICIOUSLY_LOW" not in codes


async def test_without_a_rate_nothing_foreign_is_bought(world):
    world.bank.state.rates.apikey = "changed"
    result = await world.buy(await world.mandate(budget=500), *SPEAKER)
    assert result["decision"] == "BLOCK" and "FX_UNAVAILABLE" in world.codes(result)
    market = await world.s.merchants.market(["techshop", "globalbox"])
    assert market["techshop"] and not market["globalbox"]


async def test_the_rate_of_the_decision_is_the_rate_paid(world):
    mandate = await world.mandate(budget=500, autonomy="suggest")
    result = await world.buy(mandate, *SPEAKER)
    asked = world.row(result)["total_minor"]
    world.s.merchants._cache["USD"] = (9.99, 10**12)  # the rate moves while the person thinks
    done = await world.engine.resolve(result["proposal_id"], True)
    assert done["status"] == "CAPTURED" and world.card().balance_minor == 200_000 - asked


async def test_the_agent_shops_abroad_in_lari(tmp_path):
    from tests.test_requests import shop_for

    world = World(tmp_path)
    try:
        rows = await shop_for(world, "დინამიკი 400 ლარამდე გლობალ ბოქსიდან")
        paid = [r for r in rows if r["status"] == "CAPTURED"]
        assert len(paid) == 1 and paid[0]["checkout"]["fx"]["currency"] == "USD" and paid[0]["total_minor"] <= 40_000
    finally:
        await world.close()


# -- installments -----------------------------------------------------------------------
async def declined(world, budget=150):
    mandate = await world.mandate(budget=budget, instruments=("card_mc_low",))
    result = await world.buy(mandate, "techshop", "SP-JBLGO4")
    assert result["status"] == "DECLINED"
    return world.row(result)


async def approve(world, proposal_id, **body):
    return await world.http.post(f"/api/bank/approvals/{proposal_id}", headers=await world.login("bank"),
                                 json={"approve": True, "pin": "1234", "months": 6, **body})


async def open_application(world):
    row = await declined(world)
    user = await world.login("user")
    out = await world.http.post(f"/api/proposals/{row['id']}/installment", headers=user)
    assert out.status_code == 200, out.text
    return out.json()


async def test_declined_card_to_installment_to_confirmed(world):
    view = await open_application(world)
    assert view["status"] == "AWAITING_APPROVAL" and view["installment"]["session_id"] and view["pin_reasons"]
    assert set(view["installment"]["monthly_estimates"]) == {"3", "6", "12", "24"}
    assert not [o for a in world.shops.values() for o in a.state.shop.orders.values()]
    done = await approve(world, view["id"])
    assert done.status_code == 200 and done.json()["status"] == "CAPTURED", done.text
    session = view["installment"]["session_id"]
    assert world.bank.state.loans.applications[session]["status"] == 8
    assert world.card("card_mc_low").balance_minor == 10_000  # credit, not the card
    closed = next(e for e in world.s.receipts.entries([view["id"]]) if e["type"] == "CLOSED_MANDATE")
    mandate = verify_jws(closed["payload"]["payment_mandate"], world.engine.user_key.public_jwk, typ="mandate+jwt")
    assert mandate["risk_data"]["instrument"] == "tbc_online_installment" and mandate["risk_data"]["sessionId"] == session
    assert mandate["risk_data"]["months"] == 6 and mandate["payment_instrument"]["id"] == "tbc_online_installment"


async def test_a_loan_needs_the_pin_at_the_bank_and_nowhere_else(world):
    view = await open_application(world)
    user = await world.login("user")
    tap = await world.http.post(f"/api/proposals/{view['id']}/confirm", headers=user, json={"approve": True, "pin": "1234"})
    assert tap.status_code == 409
    assert (await approve(world, view["id"], pin="0000")).status_code == 401
    assert (await approve(world, view["id"], months=7)).status_code == 422
    with pytest.raises(EngineError):  # not approved at TBC: Mandato AI will not confirm
        await world.engine.resolve(view["id"], True)
    assert world.engine.proposal(view["id"])["status"] == "AWAITING_APPROVAL"


@pytest.mark.parametrize("change,why", [({"installments_allowed": False}, "გამორთულია"),
                                        ({"installment_max_gel": 100}, "ზღვარს")])
async def test_no_installment_without_the_standing_rule(world, change, why):
    row = await declined(world)
    settings(world, **change)
    assert not world.engine.offers_installment(row)
    with pytest.raises(EngineError, match=why):
        await world.engine.request_installment(row["id"])
    assert not world.bank.state.loans.applications


async def test_switching_it_off_while_waiting_stops_the_loan(world):
    view = await open_application(world)
    settings(world, installments_allowed=False)
    done = await approve(world, view["id"])
    assert done.json()["status"] == "CANCELLED"
    assert world.bank.state.loans.applications[view["installment"]["session_id"]]["status"] == 7


async def test_enabling_credit_needs_the_pin():
    from core.profile import Profile

    off = Profile()
    assert not off.installments_allowed and off.loosened_by(off.model_copy(update={"installments_allowed": True}))
    on = off.model_copy(update={"installments_allowed": True})
    assert on.loosened_by(on.model_copy(update={"installment_max_gel": 5000})) and not on.loosened_by(off)


async def test_from_the_decision_card_the_hold_is_released(world):
    mandate = await world.mandate(autonomy="suggest")
    result = await world.buy(mandate, "techshop", "SP-JBLGO4")
    assert world.card().held_minor == 13_400
    await world.engine.request_installment(result["proposal_id"])
    assert world.card().held_minor == 0
    done = await approve(world, result["proposal_id"])
    assert done.json()["status"] == "CAPTURED" and world.card().balance_minor == 200_000


async def test_it_is_never_taken_automatically(world):
    result = await world.buy(await world.mandate(instruments=("card_mc_low",)), "techshop", "SP-JBLGO4")
    assert result["status"] == "DECLINED" and not world.bank.state.loans.applications


@pytest.mark.parametrize("how", ["reject", "pause", "expire", "revoke"])
async def test_giving_up_cancels_the_application(world, how):
    view = await open_application(world)
    session = view["installment"]["session_id"]
    if how == "reject":
        await world.engine.resolve(view["id"], False)
    elif how == "pause":
        await world.http.post("/api/user/profile/pause", headers=await world.login("user"))
    elif how == "revoke":
        await world.engine.revoke(view["mandate_id"])
    else:
        world.s.db.update("proposals", view["id"], approval_expires_at=1)
        await world.engine.expire_approvals()
    assert world.engine.proposal(view["id"])["status"] in ("REJECTED", "CANCELLED", "EXPIRED")
    assert world.bank.state.loans.applications[session]["status"] == 7


async def bought_on_credit(world):
    view = await open_application(world)
    await approve(world, view["id"])
    return view["id"], view["installment"]["session_id"]


async def test_a_return_cancels_the_application(world):
    pid, session = await bought_on_credit(world)
    with pytest.raises(EngineError):
        await world.s.post.refund(pid, 10)
    assert (await world.s.post.refund(pid))["status"] == "REFUNDED"
    assert world.bank.state.loans.applications[session]["status"] == 7 and world.card("card_mc_low").balance_minor == 10_000


async def test_a_shop_that_refuses_the_order_leaves_no_loan(world):
    view = await open_application(world)
    world.shops["techshop"].state.shop.order_mode = "reject"
    done = await approve(world, view["id"])
    assert done.json()["status"] == "MERCHANT_FAILED"
    assert world.bank.state.loans.applications[view["installment"]["session_id"]]["status"] == 7


async def test_an_expired_confirmation_charges_nothing_and_cancels_the_order(world):
    view = await open_application(world)
    session = view["installment"]["session_id"]
    await world.bank_client.post(f"/_sim/installments/{session}/customer", json={"approve": True, "months": 6},
                                 headers={"x-sim-key": world.keys["sim_admin_key"]})
    world.bank.state.loans.applications[session]["expires"] = 0
    done = await world.engine.resolve(view["id"], True)
    assert done["status"] == "CANCELLED"
    assert all(o["status"] == "cancelled" for a in world.shops.values() for o in a.state.shop.orders.values())


async def test_polling_tbc_settles_an_application_without_the_mock_screen(world):
    view = await open_application(world)
    session = view["installment"]["session_id"]
    await world.engine.poll_installments()
    assert world.engine.proposal(view["id"])["status"] == "AWAITING_APPROVAL"
    await world.bank_client.post(f"/_sim/installments/{session}/customer", json={"approve": True, "months": 3},
                                 headers={"x-sim-key": world.keys["sim_admin_key"]})
    await world.engine.poll_installments()
    assert world.engine.proposal(view["id"])["status"] == "CAPTURED" and world.s.receipts.verify()["ok"]


@pytest.mark.parametrize("mode", ["error", "error_after_apply"])
async def test_a_doubtful_hold_release_never_leaves_records_and_money_apart(world, mode):
    mandate = await world.mandate(autonomy="suggest")
    result = await world.buy(mandate, "techshop", "SP-JBLGO4")
    world.bank.state.tpay.faults["cancel"] = mode
    try:
        await world.engine.request_installment(result["proposal_id"])
    except EngineError:
        pass
    await world.engine.reconcile_all()
    row = world.engine.proposal(result["proposal_id"])
    if "installment" in row["signals"]:  # the bank had in fact released it
        assert world.card().held_minor == 0 and row["status"] == "AWAITING_APPROVAL"
    else:
        assert row["status"] in ("CANCELLED", "RELEASE_PENDING") and not any(
            a["status"] in (0, 5) for a in world.bank.state.loans.applications.values())
        if row["status"] == "CANCELLED":
            assert world.card().held_minor == 0


async def test_declining_on_the_bank_screen_is_the_customer_declining(world):
    view = await open_application(world)
    out = await world.http.post(f"/api/bank/approvals/{view['id']}", headers=await world.login("bank"),
                                json={"approve": False})
    assert out.status_code == 200 and out.json()["status"] == "REJECTED"
    assert world.bank.state.loans.applications[view["installment"]["session_id"]]["status"] == 6


async def test_the_dashboard_lists_the_four_tbc_apis_honestly(world):
    out = (await world.http.get("/api/operator/dashboard", headers=await world.login("operator"))).json()["tbc_apis"]
    status = {x["name"]: x["status"] for x in out}
    assert len(status) == 4 and all(x["doc"].startswith("https://developers.tbcbank.ge/docs/") for x in out)
    assert status["Exchange Rates"] == status["Online Installment"] == "mock, contract-identical to TBC docs"
    assert "contract-identical" not in status["E-Commerce (tpay)"] + status["Open Banking"]


async def test_against_tbc_the_screen_points_at_tbcs_own_page(world):
    from core.api import installment_view

    view = await open_application(world)
    row = world.engine.proposal(view["id"])
    assert view["installment"]["external"] is False
    outside = installment_view(row, external=True)
    assert outside["external"] and "sessionId=" in outside["redirect_url"]


# -- a declined card: another card first -------------------------------------------------
async def pay_with(world, proposal_id, card="card_visa", pin="1234"):
    return await world.http.post(f"/api/proposals/{proposal_id}/pay-with", headers=await world.login("user"),
                                 json={"instrument": card, "pin": pin})


def waiting(world):
    return world.s.db.all("SELECT * FROM proposals WHERE status = 'AWAITING_APPROVAL'")


@pytest.mark.parametrize("allowed", [True, False])
async def test_a_declined_payment_can_be_paid_with_another_card(world, allowed):
    settings(world, installments_allowed=allowed)
    row = await declined(world)
    view = (await world.http.get(f"/api/proposals/{row['id']}", headers=await world.login("user"))).json()
    assert view["status"] == "DECLINED" and view["installment_offer"] is allowed
    assert (await pay_with(world, row["id"], pin="0000")).status_code == 401
    done = await pay_with(world, row["id"])
    assert done.status_code == 200 and done.json()["status"] == "CAPTURED", done.text
    assert world.card().balance_minor == 200_000 - row["total_minor"] and world.card("card_mc_low").balance_minor == 10_000
    assert not world.bank.state.loans.applications


@pytest.mark.parametrize("card", ["card_expired", "card_blocked"])
async def test_a_second_card_the_bank_refuses_leaves_nothing_waiting(world, card):
    row = await declined(world)
    refused = await pay_with(world, row["id"], card)
    assert refused.status_code == 402 and not waiting(world) and world.card().balance_minor == 200_000


async def test_a_second_card_without_funds_is_declined_and_can_be_retried(world):
    row = await declined(world)
    again = await pay_with(world, row["id"], "card_mc_low")
    assert again.json()["status"] == "DECLINED" and not waiting(world)
    assert (await pay_with(world, again.json()["id"])).json()["status"] == "CAPTURED"


async def test_a_new_exception_is_shown_before_it_is_approved(world):
    row = await declined(world)
    settings(world, monthly_limit_gel=50)  # the limit moved after the decline
    out = (await pay_with(world, row["id"])).json()
    assert out["status"] == "AWAITING_APPROVAL" and "MONTHLY_LIMIT" in out["overrides"]
    assert world.card().balance_minor == 200_000


async def test_only_a_declined_payment_can_switch_cards(world):
    result = await world.buy(await world.mandate(), "techshop", "SP-JBLGO4")
    assert (await pay_with(world, result["proposal_id"])).status_code == 409
