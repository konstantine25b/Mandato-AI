import asyncio

import httpx
import pytest

from common.config import load_secrets
from payments.adapter import RailError, RailUnknown
from payments.mock_bank import create_app
from payments.tbc_openbanking import OpenBankingRail
from payments.tpay_rail import TpayRail

pytestmark = pytest.mark.anyio
CALLBACK = "http://mandato.test/callbacks/tbc"


@pytest.fixture
async def bank():
    sent: list[tuple[str, dict]] = []

    async def capture_callback(url, body):
        sent.append((url, body))

    keys = load_secrets()
    app = create_app("http://bank.test", keys, capture_callback)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://bank.test") as client:
        card = TpayRail(client, keys["tpay_apikey"], keys["tpay_client_id"], keys["tpay_client_secret"], CALLBACK)
        account = OpenBankingRail(client, keys["openbanking_token"])
        yield app, client, card, account, keys, sent


async def register(app, card, instrument="card_visa") -> str:
    pay_id, approval_url = await card.create_card_registration(10, "http://mandato.test/back", "reg")
    assert pay_id in approval_url
    app.state.tpay.cardholder_pay(pay_id, instrument)
    saved = await card.saved_card(pay_id)
    await card.cancel(pay_id)  # release the verification hold
    return saved["recId"]


def inst(app, name="card_visa"):
    return app.state.ledger.instruments[name]


async def test_access_token_rejects_bad_credentials(bank):
    _, client, _, _, keys, _ = bank
    bad = await client.post("/v1/tpay/access-token", headers={"apikey": keys["tpay_apikey"]},
                            data={"client_id": "x", "client_secret": "y"})
    assert bad.status_code == 400 and bad.json()["systemCode"] == "tpay-access-token.400.001"
    no_key = await client.get("/v1/tpay/payments/abc")
    assert no_key.status_code == 401 and no_key.json()["title"] == "Invalid Api Key"


async def test_hold_then_capture(bank):
    app, _, card, _, _, sent = bank
    rec = await register(app, card)
    assert inst(app).held_minor == 0
    held = await card.authorise(rec, 13_400, "p1")
    assert held.state == "held" and held.raw_status == "WaitingConfirm"
    assert inst(app).held_minor == 13_400 and inst(app).balance_minor == 200_000
    done = await card.capture(held.rail_payment_id, 13_400)
    assert done.state == "captured" and done.raw_status == "Succeeded"
    assert inst(app).held_minor == 0 and inst(app).balance_minor == 186_600
    await asyncio.sleep(0)
    assert (CALLBACK, {"PaymentId": held.rail_payment_id}) in sent


async def test_cancel_releases_hold_and_cannot_capture_afterwards(bank):
    app, _, card, _, _, _ = bank
    rec = await register(app, card)
    held = await card.authorise(rec, 5_000, "p2")
    cancelled = await card.cancel(held.rail_payment_id)
    assert cancelled.state == "cancelled" and inst(app).held_minor == 0
    with pytest.raises(RailError):
        await card.capture(held.rail_payment_id, 5_000)


async def test_cannot_capture_more_than_held(bank):
    app, _, card, _, _, _ = bank
    held = await card.authorise(await register(app, card), 5_000, "p3")
    with pytest.raises(RailError):
        await card.capture(held.rail_payment_id, 5_001)


async def test_partial_and_full_refund(bank):
    app, _, card, _, _, _ = bank
    held = await card.authorise(await register(app, card), 10_000, "p4")
    await card.capture(held.rail_payment_id, 10_000)
    part = await card.refund(held.rail_payment_id, 3_000)
    assert part.state == "partially_refunded" and part.refunded_minor == 3_000
    full = await card.refund(held.rail_payment_id, 7_000)
    assert full.state == "refunded" and inst(app).balance_minor == 200_000
    with pytest.raises(RailError):
        await card.refund(held.rail_payment_id, 1)


@pytest.mark.parametrize(
    ("instrument", "amount", "code"),
    [("card_mc_low", 13_400, "decline_not_sufficient_funds")],
)
async def test_declines(bank, instrument, amount, code):
    app, _, card, _, _, _ = bank
    rec = await register(app, card, instrument)
    result = await card.authorise(rec, amount, "p5")
    assert result.state == "declined" and result.result_code == code
    assert inst(app, instrument).held_minor == 0


async def test_expired_card_cannot_be_registered_and_forced_decline(bank):
    app, _, card, _, _, _ = bank
    pay_id, _ = await card.create_card_registration(10, "x", "r")
    failed = app.state.tpay.cardholder_pay(pay_id, "card_expired")
    assert failed.status == "Failed" and failed.result_code == "decline_expired_card"
    assert await card.saved_card(pay_id) is None
    rec = await register(app, card)
    app.state.ledger.forced_result = "decline_suspected_fraud"
    assert (await card.authorise(rec, 100, "p6")).result_code == "decline_suspected_fraud"


async def test_server_error_is_unknown_and_status_tells_the_truth(bank):
    app, _, card, _, _, _ = bank
    held = await card.authorise(await register(app, card), 4_000, "p7")
    app.state.tpay.faults["completion"] = "error_after_apply"
    with pytest.raises(RailUnknown):
        await card.capture(held.rail_payment_id, 4_000)
    assert (await card.status(held.rail_payment_id)).state == "captured"


async def test_sim_control_needs_key(bank):
    _, client, *_ = bank
    assert (await client.post("/_sim/reset")).status_code == 401


async def test_open_banking_requires_consent_then_pays_once(bank):
    app, _, _, account, _, _ = bank
    iban = inst(app, "acct_current").mask
    consent = await account.create_consent(iban, 20_000, "GE00TB0000000000000099", "Mandato AI escrow")
    with pytest.raises(RailError):
        await account.authorise(consent, 1_000, "a1")
    app.state.banking.approve_consent(consent)
    first = await account.authorise(consent, 13_400, "a2")
    again = await account.authorise(consent, 13_400, "a2")
    assert first.state == "captured" and again.rail_payment_id == first.rail_payment_id
    assert inst(app, "acct_current").balance_minor == 150_000 - 13_400
    with pytest.raises(RailError):
        await account.authorise(consent, 20_001, "a3")


async def test_saved_cards_survive_a_bank_restart(tmp_path):
    keys = load_secrets()
    state = tmp_path / "bank.json"

    async def quiet(url, body):
        pass

    def start():
        app = create_app("http://bank.test", keys, quiet, state)
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://bank.test")
        return app, client, TpayRail(client, keys["tpay_apikey"], keys["tpay_client_id"], keys["tpay_client_secret"])

    app, client, card = start()
    pay_id, _ = await card.create_card_registration(10, "x", "r")
    await client.post(f"/_sim/checkout/{pay_id}/approve", json={"instrument_id": "card_visa"},
                      headers={"x-sim-key": keys["sim_admin_key"]})
    token = (await card.saved_card(pay_id))["recId"]
    await client.aclose()
    app, client, card = start()  # restarted
    assert (await card.authorise(token, 1_000, "after")).state == "held"
    await client.aclose()
