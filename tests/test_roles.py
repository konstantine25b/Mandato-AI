"""Who may do what: bank policy belongs to the operator, the customer cannot reach it."""

import pytest

from eval.world import World

pytestmark = pytest.mark.anyio


@pytest.fixture
async def world(tmp_path):
    world = World(tmp_path)
    yield world
    await world.close()


OPERATOR_CALLS = [
    ("GET", "/api/operator/policy"), ("PUT", "/api/operator/policy"), ("POST", "/api/operator/policy/try"),
    ("POST", "/api/operator/policy/simulate"), ("POST", "/api/operator/policy/reset"), ("GET", "/api/operator/dashboard"),
    ("GET", "/api/operator/settings/replay"), ("PUT", "/api/operator/settings"),
    ("GET", "/api/operator/receipts"), ("GET", "/api/operator/proposals/x"),
]


@pytest.mark.parametrize("method,path", OPERATOR_CALLS)
@pytest.mark.parametrize("seat", ["user", "bank", "merchant", None])
async def test_only_the_operator_reaches_bank_endpoints(world, method, path, seat):
    headers = await world.login(seat) if seat else {}
    response = await world.http.request(method, path, headers=headers, json={})
    assert response.status_code in (401, 403)


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/policy"), ("PUT", "/api/policy"), ("GET", "/api/dashboard"),
    ("GET", "/api/receipts"), ("GET", "/api/settings/replay"),
])
async def test_the_old_customer_versions_are_gone(world, method, path):
    response = await world.http.request(method, path, headers=await world.login("user"), json={})
    assert response.status_code in (404, 405)


async def test_the_operator_cannot_approve_a_purchase(world):
    result = await world.buy(await world.mandate(autonomy="suggest"), "techshop", "SP-JBLGO4")
    headers = await world.login("operator")
    for path in (f"/api/proposals/{result['proposal_id']}/confirm", f"/api/bank/approvals/{result['proposal_id']}"):
        assert (await world.http.post(path, headers=headers, json={"approve": True, "pin": "1234"})).status_code == 401
    seen = await world.http.get(f"/api/operator/proposals/{result['proposal_id']}", headers=headers)
    assert seen.status_code == 200 and seen.json()["receipts"]


async def test_the_customer_sees_their_own_receipts(world):
    await world.buy(await world.mandate(), "techshop", "SP-JBLGO4")
    own = (await world.http.get("/api/user/receipts", headers=await world.login("user"))).json()
    assert own["check"]["ok"] and any(e["type"] == "DECISION" for e in own["entries"])


@pytest.mark.parametrize("method,path", [("GET", "/api/user/disputes"), ("POST", "/api/user/disputes"),
                                         ("GET", "/api/operator/disputes")])
async def test_disputes_are_gone(world, method, path):
    seat = "operator" if "operator" in path else "user"
    response = await world.http.request(method, path, headers=await world.login(seat), json={})
    assert response.status_code in (404, 405)


async def test_the_attack_tool_works_from_any_seat(world):
    for seat in ("user", "operator", "merchant"):
        response = await world.http.get("/api/demo/shops/techshop/state", headers=await world.login(seat))
        assert response.status_code in (200, 502), seat
    assert (await world.http.get("/api/demo/shops/techshop/state", headers=await world.login("bank"))).status_code == 401
