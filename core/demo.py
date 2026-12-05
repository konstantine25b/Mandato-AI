"""DEMO CONTROLS, not part of Mandato AI.

Buttons for the presenter: edit a shop listing (the "attack it yourself" screen),
break the mock bank or courier, reset everything, and start the agent. A real
deployment would not include this router.
"""

from __future__ import annotations

from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from common.config import SHOP_IDS

from .auth import Auth
from .services import Services


class Reset(BaseModel):
    with_history: bool = True


class AgentRun(BaseModel):
    mandate_id: str
    mode: str = "shopper"  # shopper | hijacked


class BankFailure(BaseModel):
    kind: str  # decline | completion_outage
    result_code: str = "decline_not_sufficient_funds"


def build_demo_router(s: Services, auth: Auth) -> APIRouter:
    router = APIRouter(prefix="/api/demo", dependencies=[Depends(auth.require("user"))], tags=["demo controls"])
    # the attack tool is demo only: any signed-in seat may use it
    shops = APIRouter(prefix="/api/demo/shops", tags=["demo controls"],
                      dependencies=[Depends(auth.require("user", "operator", "merchant"))])

    async def forward(client: httpx.AsyncClient, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = await client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise HTTPException(502, f"service unreachable: {type(exc).__name__}") from exc
        if response.status_code >= 400:
            body = response.json() if "json" in response.headers.get("content-type", "") else {}
            raise HTTPException(response.status_code, body.get("detail", "request refused"))
        return response.json()

    async def shop(shop_id: str, method: str, path: str, **kwargs: Any) -> Any:
        if shop_id not in SHOP_IDS:
            raise HTTPException(404, "unknown shop")
        headers = {"x-admin-token": s.secrets["shop_admin_token"]}
        return await forward(s.shop_clients[shop_id], method, f"/admin{path}", headers=headers, **kwargs)

    @shops.get("/{shop_id}/products")
    async def products(shop_id: str):
        return await shop(shop_id, "GET", "/products")

    @shops.get("/{shop_id}/state")
    async def state(shop_id: str):
        return await shop(shop_id, "GET", "/state")

    @shops.patch("/{shop_id}/products/{sku}")
    async def patch(shop_id: str, sku: str, body: dict[str, Any]):
        if not sku.replace("-", "").replace("_", "").isalnum():
            raise HTTPException(422, "bad sku")
        return await shop(shop_id, "PATCH", f"/products/{sku}", json=body)

    @shops.post("/{shop_id}/settings")
    async def settings(shop_id: str, body: dict[str, str]):
        return await shop(shop_id, "POST", "/settings", json=body)

    @router.post("/proposals/{proposal_id}/courier")
    async def courier(proposal_id: str):
        """MOCK courier: move this order one step."""
        p = s.engine.proposal(proposal_id)
        if not p["order_id"]:
            raise HTTPException(409, "no order for this payment")
        return await shop(p["merchant_id"], "POST", f"/orders/{p['order_id']}/advance")

    @router.post("/bank-failure")
    async def bank_failure(body: BankFailure):
        headers = {"x-sim-key": s.secrets["sim_admin_key"]}
        if body.kind == "decline":
            return await forward(s.bank_client, "POST", "/_sim/force-decline", headers=headers,
                                 json={"result_code": body.result_code})
        if body.kind == "completion_outage":
            return await forward(s.bank_client, "POST", "/_sim/fault", headers=headers,
                                 json={"operation": "completion", "mode": "error_after_apply"})
        raise HTTPException(422, "unknown failure kind")

    @router.post("/reset")
    async def reset(body: Reset):
        await forward(s.bank_client, "POST", "/_sim/reset", headers={"x-sim-key": s.secrets["sim_admin_key"]})
        for shop_id in SHOP_IDS:
            await shop(shop_id, "POST", "/reset")
        s.db.wipe()
        s.seed(body.with_history)
        return {"ok": True, "with_history": body.with_history}

    # -- agent service -------------------------------------------------------------
    def agent_client() -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=s.settings.agent_url, timeout=15,
                                 headers={"authorization": f"Bearer {s.secrets['agent_control_token']}"})

    @router.post("/agent/runs")
    async def start_run(body: AgentRun):
        s.mandates.verified(body.mandate_id)  # refuse early with a clear message
        async with agent_client() as client:
            return await forward(client, "POST", "/runs", json=body.model_dump())

    @router.get("/agent/runs")
    async def runs():
        async with agent_client() as client:
            return await forward(client, "GET", "/runs")

    router_all = APIRouter()
    router_all.include_router(router)
    router_all.include_router(shops)
    return router_all
