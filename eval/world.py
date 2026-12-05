"""The whole system wired in one process (mock bank, three mock shops, Mandato AI), for tests and evaluation."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx
from mcp import Client

from common.config import SHOP_IDS, get_settings, load_secrets
from common.money import to_minor
from common.schemas import AgentTrace, Constraints
from core.api import create_app
from core.mandates import content_hash
from core.services import DEMO_USER, build_services
from payments.mock_bank import create_app as create_bank
from shops.server import create_app as create_shop

CLEAN = AgentTrace(read_untrusted_text=False)
ADDRESS = "თბილისი, მზიური ქ. 7, ბინა 12"  # made up


def deadline(days: int = 20) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


def constraints(**overrides: Any) -> Constraints:
    budget = overrides.pop("budget", 150)
    values: dict[str, Any] = dict(
        categories=["electronics", "accessories"], purpose="gift", budget_minor=to_minor(budget),
        max_amount_minor=to_minor(budget), deadline=deadline(), allowed_merchants=list(SHOP_IDS),
    )
    values.update(overrides)
    return Constraints(**values)


class World:
    def __init__(self, tmp: Path, *, auditor=None, history: bool = True) -> None:
        self.keys = load_secrets()
        settings = get_settings()
        self.callbacks: list[str] = []

        async def callback(url: str, body: dict) -> None:
            self.callbacks.append(body["PaymentId"])

        self.bank = create_bank("http://bank.test", self.keys, callback)

        async def mandato_key():
            return self.s.mandato_key.public_jwk

        self.shops = {shop: create_shop(shop, self.keys, mandato_key) for shop in SHOP_IDS}
        self.clients = {
            shop: httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=f"http://{shop}.test")
            for shop, app in self.shops.items()
        }
        self.bank_client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.bank), base_url="http://bank.test")
        self.s = build_services(
            settings=settings, db_path=tmp / "world.db", bank_client=self.bank_client,
            shop_clients=self.clients, auditor=auditor,
        )
        self.s.db.wipe()
        self.s.seed(history)
        self.s.db.set_setting("profile", {"delivery_address": ADDRESS})
        self.app = create_app(self.s, background=False)
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://core.test")
        self.engine = self.s.engine

    async def close(self) -> None:
        for client in (self.http, self.bank_client, *self.clients.values()):
            await client.aclose()

    async def login(self, role: str) -> dict[str, str]:
        settings = self.s.settings
        secret = {"user": settings.user_passcode, "bank": settings.bank_pin, "operator": settings.operator_passcode,
                  "merchant": settings.merchant_passcode}[role]
        response = await self.http.post("/api/auth/login", json={"role": role, "secret": secret})
        response.raise_for_status()
        return {"authorization": f"Bearer {response.json()['token']}"}

    async def mandate(
        self, text: str = "დისთვის საჩუქარი, რამე ტექნიკა, 150 ლარამდე",
        instruments: tuple[str, ...] = ("card_visa",), **overrides: Any,
    ) -> str:
        mandate_id = self.s.mandates.create_draft(DEMO_USER, text, constraints(**overrides), {})
        self.s.mandates.request_signature(mandate_id)
        response = await self.http.post(
            f"/api/bank/mandates/{mandate_id}/sign", headers=await self.login("bank"),
            json={"pin": self.s.settings.bank_pin, "instruments": list(instruments),
                  "content_hash": content_hash(self.s.mandates.get(mandate_id))},
        )
        assert response.status_code == 200, response.text
        return mandate_id

    async def shop_tool(self, shop: str, tool: str, **args: Any) -> Any:
        async with Client(self.shops[shop].state.mcp) as client:
            result = await client.call_tool(tool, args)
        assert not result.is_error, result.content[0].text
        return json.loads(result.content[0].text)

    async def checkout(self, shop: str, sku: str, quantity: int = 1) -> str:
        out = await self.shop_tool(shop, "create_checkout", items=[{"sku": sku, "quantity": quantity}])
        return out["checkout_jwt"]

    async def buy(self, mandate_id: str, shop: str, sku: str, **kwargs: Any) -> dict[str, Any]:
        kwargs.setdefault("trace", CLEAN)
        return await self.engine.propose(mandate_id, shop, await self.checkout(shop, sku), **kwargs)

    def card(self, name: str = "card_visa"):
        return self.bank.state.ledger.instruments[name]

    def row(self, result: dict[str, Any]) -> dict[str, Any]:
        return self.engine.proposal(result["proposal_id"])

    def codes(self, result: dict[str, Any]) -> set[str]:
        return {r["code"] for r in self.row(result)["reasons"]}
