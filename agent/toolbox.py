"""The agent's harness: MCP connections, what the model may call, and taint tracking.

This is ordinary code, not the model. It records which merchant free text the
model has read, attaches that trace to payment requests, pins the mandate id, and
caps payment attempts. The model has no payment tool: ``request_payment`` only
asks Mandato AI.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import json
import os
import time
from collections.abc import Callable
from contextlib import AsyncExitStack
from typing import Any

import httpx

from common.shop_directory import SHOPS, USDC_SHOPS, product_name
from mcp import Client

GATEWAY = "mandato"
UNTRUSTED_TOOLS = {"get_product_details", "get_reviews"}
MAX_PAYMENT_ATTEMPTS = 4
WAIT_SECONDS = 180
# The model never handles the long signed checkout: it names a cart by id and the harness attaches the signature.
_HIDDEN_PARAMS = {"mandate_id", "agent_trace", "merchant_id", "checkout_jwt", "payment_required", "query"}
PRICE_SHOP, PRICE_SKU = "priceradar", "PR-CALL"
PRICE_TOOL = {
    "name": "price_check",
    "description": "Buy one price comparison from the price radar service for $0.01 USDC. The payment goes through "
                   "Mandato AI like any other.",
    "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"],
                     "additionalProperties": False},
}
WAIT_TOOL = {
    "name": "wait_for_user",
    "description": "After an ASK decision, wait until the user answers in the bank app (up to 3 minutes). "
                   "Returns the final status.",
    "input_schema": {"type": "object", "properties": {"proposal_id": {"type": "string"}},
                     "required": ["proposal_id"], "additionalProperties": False},
}

Emit = Callable[[str, dict[str, Any]], None]


class Toolbox:
    def __init__(self, targets: dict[str, Callable[[], Any]], mandate_id: str, emit: Emit,
                 wait_seconds: float = WAIT_SECONDS, poll_seconds: float = 1.5) -> None:
        """``targets`` maps a server name to a factory of an MCP ``Client`` target."""
        self.targets, self.mandate_id, self.emit = targets, mandate_id, emit
        self.wait_seconds, self.poll_seconds = wait_seconds, poll_seconds
        self.clients: dict[str, Client] = {}
        self.tools: list[dict[str, Any]] = []
        self.untrusted_reads: list[dict[str, str]] = []
        self.seen: set[tuple[str, str]] = set()
        self.rates: dict[str, float] = {}
        self.carts: dict[str, tuple[str, str]] = {}  # checkout_id -> (shop, signed checkout)
        self.paywalls: dict[str, dict[str, Any]] = {}  # checkout_id -> the payment the shop asks for (HTTP 402)
        self.payment_attempts = 0
        self.declined_cart: str | None = None  # the cart whose card the bank refused
        self.queries: dict[str, str] = {}
        self.onchain: set[str] = set()  # proposals that pay through the shop's 402
        self.unavailable: list[str] = []
        self._stack = AsyncExitStack()

    async def __aenter__(self) -> "Toolbox":
        for server, factory in self.targets.items():
            try:
                client = await self._stack.enter_async_context(Client(factory()))
                listed = (await client.list_tools()).tools
            except Exception as exc:  # one broken shop must not stop the whole task
                if server == GATEWAY:
                    await self._stack.aclose()
                    raise RuntimeError("the Mandato AI gateway is unreachable") from exc
                self.unavailable.append(server)
                self.emit("warning", {"text": f"{server}: მაღაზია მიუწვდომელია"})
                continue
            self.clients[server] = client
            for tool in listed:
                schema = copy.deepcopy(tool.input_schema)
                if server == GATEWAY:
                    for name in _HIDDEN_PARAMS:
                        schema.get("properties", {}).pop(name, None)
                    schema["required"] = [r for r in schema.get("required", []) if r not in _HIDDEN_PARAMS]
                    if tool.name == "request_payment":
                        schema.setdefault("properties", {})["checkout_id"] = {
                            "type": "string", "description": "checkout_id returned by a shop's create_checkout"}
                        schema["required"].append("checkout_id")
                self.tools.append({
                    "name": f"{server}__{tool.name}", "description": f"[{server}] {tool.description}",
                    "input_schema": schema,
                })
        self.tools.append(WAIT_TOOL)
        if PRICE_SHOP in self.clients and await self._may_pay_price_checks():
            self.tools.append(PRICE_TOOL)
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self._stack.aclose()

    def shops(self) -> list[str]:
        return [s for s in self.clients if s != GATEWAY]

    async def _may_pay_price_checks(self) -> bool:
        """Mandato AI says whether this task may buy price checks: the same answer the person was shown."""
        try:
            answer = await self.clients[GATEWAY].call_tool("get_mandate", {"mandate_id": self.mandate_id})
            return bool(json.loads(answer.content[0].text).get("may_pay_price_checks"))
        except Exception:
            return False

    async def price_check(self, query: str) -> tuple[bool, Any]:
        """A machine payment: the harness builds the cart and asks Mandato AI, exactly as for a purchase."""
        error, cart = await self.call(f"{PRICE_SHOP}__create_checkout", {"items": [{"sku": PRICE_SKU, "quantity": 1}]})
        if error:
            return True, cart
        self.queries[cart["checkout_id"]] = query[:80]
        error, answer = await self.call(f"{GATEWAY}__request_payment", {
            "checkout_id": cart["checkout_id"], "justification": f"ფასების შედარება: {query[:80]}"})
        return error, answer

    async def call(self, name: str, args: dict[str, Any]) -> tuple[bool, Any]:
        """Run one tool call. Returns (is_error, parsed result or error text)."""
        if name == "price_check":
            if not any(t["name"] == name for t in self.tools):
                return True, "Unknown tool price_check."
            return await self.price_check(str(args.get("query", "")))
        if name == "wait_for_user":
            return await self._wait(str(args.get("proposal_id", "")))
        server, _, tool = name.partition("__")
        client = self.clients.get(server)
        if client is None or not any(t["name"] == name for t in self.tools):
            self.emit("tool_error", {"tool": name, "error": "no such tool"})
            return True, f"Unknown tool {name}. You can only use the listed tools."
        args = dict(args)
        if server == GATEWAY:
            args.pop("agent_trace", None)
            if tool in ("get_mandate", "request_payment"):
                args["mandate_id"] = self.mandate_id
            if tool == "request_payment":
                chosen = str(args.pop("checkout_id", ""))
                cart = self.carts.get(chosen)
                if cart is None:
                    self.emit("tool_error", {"tool": name, "error": "unknown checkout_id"})
                    return True, "Unknown checkout_id. Create a checkout in a shop first and pass its checkout_id."
                # a bank's "no" is about the card, not the product: hunting for something cheaper that squeezes
                # past it would buy what the person did not choose. Another card for the same cart is fine.
                if self.declined_cart and chosen != self.declined_cart:
                    self.emit("tool_error", {"tool": name, "error": "card declined"})
                    return True, ("Not sent: this item never reached the bank, so do not say it was declined. The card was declined "
                                  "earlier; do not switch to another item. Retry the earlier checkout with "
                                  "another instrument_id if the mandate has one; otherwise stop and tell the person they "
                                  "can pay with another card.")
                args["merchant_id"], args["checkout_jwt"] = cart
                if paywall := self.paywalls.get(chosen):
                    args["payment_required"] = paywall
                    args["query"] = self.queries.get(chosen, "")
                if self.payment_attempts >= MAX_PAYMENT_ATTEMPTS:
                    return True, "Payment attempt limit reached. Stop and report to the user."
                self.payment_attempts += 1
                args["agent_trace"] = {
                    "read_untrusted_text": bool(self.untrusted_reads),
                    "untrusted_reads": self.untrusted_reads[-100:],
                    "alternatives_seen": len(self.seen),
                }
        self.emit("tool_call", {"tool": name, "args": {k: v for k, v in args.items()
                                                       if k not in ("checkout_jwt", "agent_trace")}})
        try:
            result = await client.call_tool(tool, args)
        except Exception as exc:
            self.emit("tool_error", {"tool": name, "error": type(exc).__name__})
            return True, f"The call failed: {type(exc).__name__}"
        text = "".join(getattr(c, "text", "") for c in result.content)
        if result.is_error:
            self.emit("tool_error", {"tool": name, "error": text[:300]})
            return True, text
        try:
            data = json.loads(text)
        except ValueError:
            return False, text
        if tool == "request_payment" and server == GATEWAY:
            self.declined_cart = chosen if data.get("status") == "DECLINED" else None
        if tool in UNTRUSTED_TOOLS:
            self.untrusted_reads.append({"merchant": server, "sku": str(args.get("sku", ""))})
        if tool == "create_checkout" and "checkout_jwt" in data:
            self.carts[data["checkout_id"]] = (server, data.pop("checkout_jwt"))
            if url := data.pop("x402_url", None):
                self.paywalls[data["checkout_id"]] = await self._challenge(url, data.pop("payment_required", {}))
        if tool in ("search_products", "create_checkout"):
            await self._in_gel(server, data)
        if tool == "search_products":
            self.seen.update((server, r["sku"]) for r in data.get("results", []))
        found = {"items": data.get("results", [])[:40]} if tool == "search_products" else {}
        self.emit("tool_result", {"tool": name, "summary": _summarise(tool, data, server), **found})
        if tool == "create_checkout" and (paywall := self.paywalls.get(data.get("checkout_id", ""))):
            self.emit("payment_required", {"shop": server, "amount_usdc": paywall.get("amount_usdc")})
        if tool == "request_payment" and "payment_required" in args:
            self.onchain.add(str(data.get("proposal_id")))
            self.emit("solana", {"proposal_id": data.get("proposal_id"), "status": data.get("status")})
        return False, data

    async def _challenge(self, url: str, announced: dict[str, Any]) -> dict[str, Any]:
        """Ask for the goods without paying: the shop answers 402 with its terms. On devnet this is a real request."""
        if os.environ.get("SOLANA_MODE", "mock").lower() != "devnet":
            return announced
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.get(url)
            header = response.headers.get("payment-required")
            if response.status_code != 402 or not header:
                return {**announced, "unexpected_status": response.status_code}
            offer = json.loads(base64.b64decode(header))["accepts"][0]
            return {"scheme": offer["scheme"], "network": offer["network"], "payTo": offer["payTo"],
                    "amount_usdc": int(offer["amount"]) / 1_000_000}
        except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
            return {**announced, "error": type(exc).__name__}

    async def _in_gel(self, server: str, data: dict[str, Any]) -> None:
        """A foreign shop quotes its own currency. Convert for the model at Mandato AI's rate; Mandato AI
        converts the signed checkout itself, so nothing here is trusted with money."""
        currency = SHOPS[server].currency if server in SHOPS else "GEL"
        if currency == "GEL":
            return
        if currency not in self.rates:
            try:
                answer = await self.clients[GATEWAY].call_tool("get_mandate", {"mandate_id": self.mandate_id})
                self.rates.update(json.loads(answer.content[0].text).get("gel_per_unit", {}))
            except Exception:
                return
        rate = self.rates.get(currency)
        for row in data.get("results", [data]):
            for name, source in (("price_gel", "price"), ("delivery_fee_gel", "delivery_fee"), ("total_gel", "total")):
                if source in row:
                    row[name] = round(row[source] * rate, 2) if rate else None
        if "results" in data:
            data["results"] = [r for r in data["results"] if r.get("price_gel") is not None]

    async def _wait(self, proposal_id: str) -> tuple[bool, Any]:
        self.emit("waiting", {"proposal_id": proposal_id})
        deadline = time.monotonic() + self.wait_seconds
        while True:
            is_error, data = await self._status(proposal_id)
            if is_error or data["status"] not in ("AWAITING_APPROVAL", "PROCESSING") or time.monotonic() > deadline:
                if not is_error:
                    self.emit("tool_result", {"tool": "wait_for_user", "summary": data["status"]})
                    if proposal_id in self.onchain and data["status"] != "AWAITING_APPROVAL":
                        self.emit("solana", {"proposal_id": proposal_id, "status": data["status"]})
                return is_error, data
            await asyncio.sleep(self.poll_seconds)

    async def _status(self, proposal_id: str) -> tuple[bool, Any]:
        try:
            result = await self.clients[GATEWAY].call_tool("get_payment_status", {"proposal_id": proposal_id})
        except Exception as exc:
            return True, f"status unavailable: {type(exc).__name__}"
        text = "".join(getattr(c, "text", "") for c in result.content)
        return (True, text) if result.is_error else (False, json.loads(text))


def price_ka(server: str, data: dict[str, Any], gel: float) -> str:
    """A USDC shop's price is shown in USDC first, with the lari figure beside it."""
    foreign = data.get("total", data.get("price"))
    if server in USDC_SHOPS and foreign is not None:
        return f"{foreign:.2f} USDC (≈ {gel:g}₾)"
    return f"{gel:g}₾"


def _summarise(tool: str, data: dict[str, Any], server: str = "") -> str:
    if tool == "search_products":
        rows = data.get("results", [])
        top = ", ".join(f"{product_name(r['brand'], r['model'])} {price_ka(r.get('merchant_id', server), r, r['price_gel'])}" for r in rows[:3])
        return f"{len(rows)} შედეგი" + (f": {top}" if top else "")
    if tool == "create_checkout":
        return f"კალათა {price_ka(server, data, data.get('total_gel', 0))}"
    if tool == "request_payment":
        return f"Mandato AI: {data.get('decision')} · {data.get('status')}"
    if tool == "get_product_details":
        return str(data.get("description", ""))[:240]
    if tool == "get_reviews":
        return " / ".join(data.get("reviews", []))[:240]
    if tool == "get_mandate":
        limits = data.get("limits", {})
        return f"ბიუჯეტი {limits.get('remaining_gel', 0):g}₾, ვადა {limits.get('deadline')}"
    return json.dumps(data, ensure_ascii=False)[:240]
