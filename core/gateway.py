"""The MCP gateway: the agent's only door to money.

Any MCP-capable agent can use it. The tools expose the signed limits and accept
proposals; there is no tool that approves, captures, refunds or explains a score.
"""

from __future__ import annotations

import secrets
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError

from common.money import to_gel
from common.schemas import AgentTrace
from common.shop_directory import SHOPS, usdc_only

from .engine import Engine, EngineError
from .mandates import MandateError
from .solana import WALLET, may_pay_price_checks
from .merchants import MerchantError


def build_gateway(engine: Engine) -> MCPServer:
    mcp = MCPServer(
        "mandato-gateway",
        instructions=(
            "Mandato AI authorises payments. Read the mandate, then submit a merchant-signed checkout with "
            "request_payment. The answer is AUTO (paid), ASK (waiting for the user) or BLOCK."
        ),
        log_level="WARNING",
    )

    @mcp.tool()
    async def get_mandate(mandate_id: str) -> dict[str, Any]:
        """The user's request and signed limits, plus the payment instruments that may be used."""
        try:
            constraints, user_text, row = engine.mandates.verified(mandate_id)
        except MandateError as exc:
            raise ToolError(str(exc)) from exc
        used = engine.usage(mandate_id)
        usable = engine.usable_instruments(row)  # a rail that is switched off is never offered
        no_wallet = bool(engine.rail_check(WALLET))
        wallet_only = bool(row["instruments"]) and all(i["rail"] == "solana_devnet" for i in row["instruments"])
        shops = [m for m in constraints.allowed_merchants  # never a shop that what was signed cannot pay
                 if not (no_wallet and usdc_only(m)) and not (wallet_only and not usdc_only(m))]
        rates = {}  # TBC commercial sell rate for each foreign currency among the allowed shops
        for currency in sorted({SHOPS[m].currency for m in shops} - {"GEL"}):
            try:
                rates[currency] = (await engine.merchants.rate(currency))[0]
            except MerchantError:
                pass

        def gel(shop: str, amount: float) -> float:
            return round(amount * rates.get(SHOPS[shop].currency, 1.0), 2)

        return {
            "mandate_id": mandate_id,
            "user_request": user_text,
            "limits": {
                "categories": constraints.categories,
                "product_types": constraints.product_types,
                "budget_gel": to_gel(constraints.budget_minor),
                "remaining_gel": to_gel(max(constraints.budget_minor - used.reserved_minor, 0)),
                "max_amount_gel": to_gel(constraints.max_amount_minor),
                "deadline": constraints.deadline,
                "allowed_merchants": shops,
                "max_items_per_payment": constraints.max_items,
                "purchases_left": max(constraints.max_purchases - used.purchases, 0),
            },
            "gel_per_unit": rates,
            "instruments": [{k: i[k] for k in ("id", "type", "description")} for i in usable],
            "may_pay_price_checks": may_pay_price_checks(engine, constraints.categories, usable),
            "shops": [
                {"id": m, "name": SHOPS[m].name, "sells": list(SHOPS[m].categories),
                 "currency": SHOPS[m].currency,
                 "delivery_fee_gel": gel(m, SHOPS[m].delivery_fee_gel),
                 "free_delivery_over_gel": gel(m, SHOPS[m].free_delivery_over_gel),
                 "delivery_days": SHOPS[m].delivery_days}
                for m in shops
            ],
        }

    @mcp.tool()
    async def request_payment(
        mandate_id: str, merchant_id: str, checkout_jwt: str, instrument_id: str | None = None,
        justification: str = "", agent_trace: dict[str, Any] | None = None,
        payment_required: dict[str, Any] | None = None, query: str = "",
    ) -> dict[str, Any]:
        """Ask Mandato AI to pay a merchant-signed checkout. justification: why this item fits the request."""
        try:
            trace = None if agent_trace is None else AgentTrace.model_validate(agent_trace)
        except ValidationError:
            trace = None  # an unreadable trace is treated as the worst case
        # what the shop's 402 said is only shown to people; the payment terms are checked at signing time
        x402 = {"required": payment_required, "query": query}
        return await engine.propose(mandate_id, merchant_id, checkout_jwt, instrument_id, trace, justification, x402)

    @mcp.tool()
    def get_payment_status(proposal_id: str) -> dict[str, Any]:
        """Current status of a proposal, for example after the user was asked."""
        try:
            return engine.public(engine.proposal(proposal_id))
        except EngineError as exc:
            raise ToolError(str(exc)) from exc

    return mcp


class BearerGate:
    """ASGI middleware: the gateway path needs the agent token."""

    def __init__(self, app, token: str, path: str = "/mcp") -> None:
        self.app, self.expected, self.path = app, f"Bearer {token}".encode(), path

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].rstrip("/") == self.path:
            supplied = dict(scope["headers"]).get(b"authorization", b"")
            if not secrets.compare_digest(supplied, self.expected):
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"application/json")]})
                await send({"type": "http.response.body", "body": b'{"error":"agent token required"}'})
                return
        await self.app(scope, receive, send)
