"""The Exchange Rates and Online Installment MOCKS against schemas written from TBC's docs.

Each schema forbids extra fields, so an invented field fails. Sources are listed in
docs/tbc_api_mocks.md.
"""

from datetime import date

import httpx
import pytest
from jsonschema import Draft202012Validator

from common.config import get_settings, load_secrets
from eval.world import World
from payments.tbc_client import TbcError, TbcUnavailable
from payments.tbc_installments import ConfirmationExpired, InstallmentNotActive, TbcInstallments
from payments.tbc_rates import TbcRates

pytestmark = pytest.mark.anyio
EX, OI, SESSION = "/v1/exchange-rates", "/v1/online-installments", "00000000-0000-0000-0000-000000000000"
MERCHANT = "MerchantIntegrationTesting"


def obj(**props):
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


S, N, I = {"type": "string"}, {"type": "number"}, {"type": "integer"}
COMMERCIAL = obj(base={"const": "GEL"}, commercialRatesList={"type": "array", "items": obj(currency=S, buy=N, sell=N)})
OFFICIAL = {"type": "array", "items": obj(currency=S, value=N)}
CONVERSION = obj(**{"from": S, "to": S, "amount": N, "value": N})
PROBLEM = obj(type=S, title=S, status=I, detail=S, systemCode=S, code=S)
USER_MESSAGE = obj(code=S, userMessage=S, systemMessage=S, info=S)
TOKEN = obj(access_token=S, token_type={"const": "BearerToken"}, scope={"const": "online_installments"},
            issued_at={"type": "string", "pattern": "^[0-9]+$"}, expires_in=I)
CREATED = obj(sessionId={"type": "string", "pattern": "^[0-9a-f-]{36}$"})
NULL_ID = obj(id={"type": "null"})
STATUS = obj(amount=N, contributionAmount={"type": ["number", "null"]}, statusId={"type": "integer", "minimum": 0, "maximum": 13},
             description=S)
CHANGES = obj(synchronizationRequestId=S, totalCount=I, statusChanges={"type": "array", "items": obj(
    sessionId=S, statusId=I, statusDescription=S, changeDate=S, amount=N, contributionAmount={"type": ["number", "null"]})})


def check(schema, body):
    Draft202012Validator(schema).validate(body)


@pytest.fixture
async def bank(tmp_path):
    world = World(tmp_path)
    yield world
    await world.close()


def key():
    return {"apikey": load_secrets()["tbc_apikey"]}


async def token(world) -> dict:
    secrets = load_secrets()
    response = await world.bank_client.post(
        "/oauth/token", auth=(secrets["tbc_apikey"], secrets["tbc_apisecret"]),
        data={"grant_type": "client_credentials", "scope": "online_installments"})
    assert response.status_code == 200
    check(TOKEN, response.json())
    return {"authorization": f"Bearer {response.json()['access_token']}"}


def application(**changes):
    body = {"merchantKey": MERCHANT, "priceTotal": 150.33, "campaignId": "1", "invoiceId": "123",
            "products": [{"name": "მაცივარი", "price": 150.33, "quantity": 1}]}
    return {k: v for k, v in {**body, **changes}.items() if v is not ...}


async def create(world, headers, **changes):
    return await world.bank_client.post(f"{OI}/applications", headers=headers, json=application(**changes))


async def customer(world, session, approve=True):
    response = await world.bank_client.post(f"/_sim/installments/{session}/customer", json={"approve": approve, "months": 6},
                                            headers={"x-sim-key": load_secrets()["sim_admin_key"]})
    assert response.status_code == 200, response.text


# -- exchange rates ------------------------------------------------------------------
async def test_commercial_rates(bank):
    response = await bank.bank_client.get(f"{EX}/commercial?currency=usd, eur", headers=key())
    assert response.status_code == 200
    check(COMMERCIAL, response.json())
    assert [r["currency"] for r in response.json()["commercialRatesList"]] == ["USD", "EUR"]
    every = (await bank.bank_client.get(f"{EX}/commercial", headers=key())).json()
    official = (await bank.bank_client.get(f"{EX}/nbg", headers=key())).json()
    check(OFFICIAL, official)
    nbg = {r["currency"]: r["value"] for r in official}
    assert {"USD", "EUR", "GBP", "TRY"} <= set(nbg)
    assert all(r["buy"] < nbg[r["currency"]] < r["sell"] for r in every["commercialRatesList"])
    assert every == (await bank.bank_client.get(f"{EX}/commercial", headers=key())).json()  # same all day


async def test_official_rates_for_a_date(bank):
    one = (await bank.bank_client.get(f"{EX}/nbg?currency=USD&date=2026-01-15", headers=key())).json()
    two = (await bank.bank_client.get(f"{EX}/nbg?currency=USD&date=2026-01-16", headers=key())).json()
    check(OFFICIAL, one)
    assert one != two


@pytest.mark.parametrize("path", ["/commercial/convert", "/nbg/convert"])
async def test_conversion(bank, path):
    response = await bank.bank_client.get(f"{EX}{path}?amount=10&from=usd&to=gel", headers=key())
    assert response.status_code == 200
    check(CONVERSION, response.json())
    assert response.json()["from"] == "USD" and 25 < response.json()["value"] < 30
    cross = (await bank.bank_client.get(f"{EX}{path}?amount=100&from=USD&to=EUR", headers=key())).json()
    assert 75 < cross["value"] < 95


@pytest.mark.parametrize("path", ["/commercial", "/commercial/convert", "/nbg", "/nbg/convert"])
@pytest.mark.parametrize("headers", [{}, {"apikey": "wrong"}])
async def test_a_bad_apikey_is_401_exactly_as_documented(bank, path, headers):
    response = await bank.bank_client.get(EX + path, headers=headers)
    assert response.status_code == 401
    assert response.json() == {
        "type": "https://developers.tbcbank.ge/error-reference#type-401", "title": "Invalid Api Key", "status": 401,
        "detail": "Please make sure api key is valid", "systemCode": "System code for problem is exchange-rates.401.001",
        "code": ""}


AMOUNT = "'Amount' must not be empty.'Amount' must be greater than '0'."


@pytest.mark.parametrize("path,status,title", [
    ("/commercial/convert?from=usd&to=gel", 400, AMOUNT),
    ("/commercial/convert?amount=0&from=usd&to=gel", 400, AMOUNT),
    ("/nbg/convert?amount=-5&from=usd&to=gel", 400, AMOUNT),
    ("/commercial/convert?amount=abc&from=usd&to=gel", 400, "Invalid input parameter."),
    ("/commercial/convert?amount=10&to=gel", 400, "Invalid input parameter."),
    ("/nbg?date=31/05/2021", 400, "Invalid input parameter."),
    ("/commercial?currency=AAA", 500, "Invalid currency code: `AAA`"),
    ("/nbg/convert?amount=1&from=AAA&to=gel", 500, "Invalid currency code: `AAA`"),
    ("/nothing", 404, "Not Found"),
])
async def test_exchange_errors(bank, path, status, title):
    response = await bank.bank_client.get(EX + path, headers=key())
    assert response.status_code == status, response.text
    check(PROBLEM, response.json())
    assert response.json()["title"] == title and response.json()["status"] == status
    assert response.json()["systemCode"] == f"System code for problem is exchange-rates.{status}.001"


# -- installments: token ---------------------------------------------------------------
async def test_token_errors(bank):
    secrets = load_secrets()
    form = {"grant_type": "client_credentials", "scope": "online_installments"}
    for auth in (("x", "y"), (secrets["tbc_apikey"], "wrong")):
        response = await bank.bank_client.post("/oauth/token", auth=auth, data=form)
        assert response.status_code == 401 and response.json()["title"] == "Invalid Api Key"
        check(PROBLEM, response.json())
    response = await bank.bank_client.post("/oauth/token", auth=(secrets["tbc_apikey"], secrets["tbc_apisecret"]),
                                           data={**form, "scope": "payments"})
    assert response.status_code == 400
    check(PROBLEM, response.json())


@pytest.mark.parametrize("headers", [{}, {"authorization": "Bearer nonsense"}])
async def test_every_installment_call_needs_a_live_token(bank, headers):
    calls = [("POST", "/applications"), ("POST", f"/applications/{SESSION}/confirm"),
             ("POST", f"/applications/{SESSION}/cancel"), ("GET", f"/applications/{SESSION}/status"),
             ("GET", "/merchant/applications/status-changes"), ("POST", "/merchant/applications/status-changes-sync")]
    for method, path in calls:
        response = await bank.bank_client.request(method, OI + path, headers=headers, json={"merchantKey": MERCHANT})
        assert response.status_code == 401, path
        check(PROBLEM, response.json())
        assert response.json()["title"] == "Invalid access-token"


async def test_an_expired_token_is_refused(bank):
    headers = await token(bank)
    bank.bank.state.loans.tokens = {k: 0 for k in bank.bank.state.loans.tokens}
    assert (await create(bank, headers)).status_code == 401


# -- installments: applications ----------------------------------------------------------
@pytest.mark.parametrize("merchant,campaign", [(MERCHANT, "1"), ("000000000-ce21da5e-da92-48f3-8009-4d438cbcc137", "204")])
async def test_create_returns_201_session_and_location(bank, merchant, campaign):
    response = await create(bank, await token(bank), merchantKey=merchant, campaignId=campaign)
    assert response.status_code == 201
    check(CREATED, response.json())
    assert response.headers["location"].endswith(f"/Installment/InitializeNewLoan?sessionId={response.json()['sessionId']}")


@pytest.mark.parametrize("changes,status,message", [
    ({"priceTotal": ...}, 400, "FullPriceInCoins is missing"),
    ({"priceTotal": 0}, 400, "FullPriceInCoins is invalid. Value must be greater then zero"),
    ({"products": []}, 400, "Product(s) was not specified"),
    ({"products": [{"name": "a", "quantity": 1}]}, 400, "Product price is missing"),
    ({"products": [{"name": "a", "price": 150.33}]}, 400, "Product quantity is missing"),
    ({"products": [{"name": "a", "price": 150.33, "quantity": 0}]}, 400, "Product quantity is invalid. Value must be 1 or more"),
    ({"priceTotal": 150.34}, 400, "Product price and full prices does not match"),
    ({"merchantKey": "someone"}, 404, "Merchant was not found"),
    ({"merchantKey": "MerchantDeactivated"}, 404, "Merchant is deactivated"),
])
async def test_create_errors(bank, changes, status, message):
    response = await create(bank, await token(bank), **changes)
    assert response.status_code == status, response.text
    check(USER_MESSAGE, response.json())
    assert response.json()["userMessage"] == message
    assert response.json()["code"] == f"Online-Installment-Merchant-API.{status}.undefined"


async def test_quantities_count_towards_the_total(bank):
    products = [{"name": "a", "price": 10.10, "quantity": 3}, {"name": "b", "price": 0.03, "quantity": 1}]
    assert (await create(bank, await token(bank), priceTotal=30.33, products=products)).status_code == 201


async def test_lifecycle_confirm_and_status(bank):
    headers = await token(bank)
    session = (await create(bank, headers)).json()["sessionId"]
    body = {"merchantKey": MERCHANT}

    async def status():
        response = await bank.bank_client.request("GET", f"{OI}/applications/{session}/status", headers=headers, json=body)
        check(STATUS, response.json())
        return response.json()["statusId"]

    assert await status() == 0
    early = await bank.bank_client.post(f"{OI}/applications/{session}/confirm", headers=headers, json=body)
    assert early.status_code == 401
    await customer(bank, session)
    assert await status() == 5
    done = await bank.bank_client.post(f"{OI}/applications/{session}/confirm", headers=headers, json=body)
    assert done.status_code == 200 and done.json() == {"id": None}
    check(NULL_ID, done.json())
    assert await status() == 8


async def test_cancel_then_unknown_session_wording(bank):
    headers = await token(bank)
    session = (await create(bank, headers)).json()["sessionId"]
    body = {"merchantKey": MERCHANT}
    done = await bank.bank_client.post(f"{OI}/applications/{session}/cancel", headers=headers, json=body)
    assert done.status_code == 200 and done.json() == {"id": None}
    for path in (f"{session}/cancel", f"{SESSION}/cancel", f"{SESSION}/confirm"):
        response = await bank.bank_client.post(f"{OI}/applications/{path}", headers=headers, json=body)
        assert response.status_code == 401
        assert response.json() == {
            "type": "https://developers.tbcbank.ge/docs/error-type-401", "title": "Active installment with sessionId not exists",
            "status": 401, "detail": "Active installment with sessionId not exists",
            "systemCode": "System code for problem is Online-Installment-Merchant-API.401.001", "code": "001"}


async def test_expired_confirmation_date(bank):
    headers = await token(bank)
    session = (await create(bank, headers)).json()["sessionId"]
    await customer(bank, session)
    bank.bank.state.loans.applications[session]["expires"] = 0
    response = await bank.bank_client.post(f"{OI}/applications/{session}/confirm", headers=headers, json={"merchantKey": MERCHANT})
    assert response.status_code == 401
    check(USER_MESSAGE, response.json())
    assert response.json()["userMessage"] == "Cannot confirm installment. Expired confirmation date"


async def test_status_without_merchant_key(bank):
    response = await bank.bank_client.request("GET", f"{OI}/applications/{SESSION}/status", headers=await token(bank), json={})
    assert response.status_code == 400
    assert response.json() == {"code": "online-installments.400.001", "userMessage": "",
                               "systemMessage": "ველის შევსება სავალდებულოა", "info": "https://developers.tbcbank.ge"}
    check(USER_MESSAGE, response.json())


async def test_status_changes_and_their_synchronisation(bank):
    headers = await token(bank)
    first = (await create(bank, headers)).json()["sessionId"]
    await create(bank, headers)

    async def changes(**extra):
        response = await bank.bank_client.request(
            "GET", f"{OI}/merchant/applications/status-changes", headers=headers, json={"merchantKey": MERCHANT, **extra})
        assert response.status_code == 200
        check(CHANGES, response.json())
        return response.json()

    page = await changes(take=1)
    assert page["totalCount"] == 2 and len(page["statusChanges"]) == 1 and page["statusChanges"][0]["sessionId"] == first
    sync = {"merchantKey": MERCHANT, "synchronizationRequestId": page["synchronizationRequestId"]}
    url = f"{OI}/merchant/applications/status-changes-sync"
    done = await bank.bank_client.post(url, headers=headers, json=sync)
    assert done.status_code == 200 and done.content == b""
    assert (await changes())["totalCount"] == 1
    for bad in ("null", page["synchronizationRequestId"]):
        response = await bank.bank_client.post(url, headers=headers, json={**sync, "synchronizationRequestId": bad})
        assert response.status_code == 400
        assert response.json()["title"] == "Invalid SynchronizationRequestId parameter value"
        check(PROBLEM, response.json())
    unknown = await bank.bank_client.request("GET", f"{OI}/merchant/applications/status-changes", headers=headers,
                                             json={"merchantKey": "someone"})
    assert unknown.status_code == 404 and unknown.json()["title"] == "Merchant was not found"


# -- the clients ------------------------------------------------------------------------
async def test_typed_clients(bank):
    rates, loans = bank.s.rates, bank.s.installments
    usd = (await rates.commercial(["usd"]))[0]
    assert usd.currency == "USD" and usd.buy < usd.sell
    assert (await rates.official(["EUR"], date(2026, 1, 15)))[0].currency == "EUR"
    assert (await rates.convert(10, "usd", "gel", official=True)).value > 20
    made = await loans.create(15033, [{"name": "a", "price": 150.33, "quantity": 1}], "inv")
    assert (await loans.status(made.session_id)).amount_minor == 15033 and "sessionId=" in made.redirect_url
    await loans.cancel(made.session_id)
    with pytest.raises(InstallmentNotActive):
        await loans.confirm(made.session_id)
    with pytest.raises(TbcError, match="does not match"):
        await loans.create(100, [{"name": "a", "price": 150.33, "quantity": 1}], "inv")
    late = await loans.create(100, [{"name": "a", "price": 1.0, "quantity": 1}], "inv")
    await customer(bank, late.session_id)
    bank.bank.state.loans.applications[late.session_id]["expires"] = 0
    with pytest.raises(ConfirmationExpired):
        await loans.confirm(late.session_id)
    changed = await loans.status_changes()
    await loans.synchronise(changed["synchronizationRequestId"])
    bank.bank.state.loans.tokens.clear()  # a dropped token is fetched again once
    assert (await loans.status_changes())["totalCount"] == 0
    with pytest.raises(TbcError) as refused:
        await TbcRates(bank.bank_client, "wrong").commercial()
    assert refused.value.status == 401 and refused.value.title == "Invalid Api Key"
    with pytest.raises(TbcError):
        await TbcInstallments(bank.bank_client, "x", "y", MERCHANT, "1").token()


async def test_an_unreachable_bank_is_unknown_not_refused():
    def fail(request):
        raise httpx.ConnectError("down")

    async with httpx.AsyncClient(transport=httpx.MockTransport(fail), base_url="http://x") as client:
        with pytest.raises(TbcUnavailable):
            await TbcRates(client, "k").commercial()


def test_by_default_nothing_leaves_this_machine(monkeypatch):
    monkeypatch.delenv("TBC_BASE_URL", raising=False)
    assert get_settings().tbc_base_url == "" and "127.0.0.1" in get_settings().bank_url
    monkeypatch.setenv("TBC_BASE_URL", "https://test-api.tbcbank.ge")
    assert get_settings().tbc_base_url == "https://test-api.tbcbank.ge"  # the whole switch
