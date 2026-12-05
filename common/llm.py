"""Schema-constrained model calls. One small interface, one class per provider."""

from __future__ import annotations

import json
from typing import Any, Protocol

import anthropic

_FALLBACK_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5")


class LLMUnavailable(Exception):
    """No usable answer: outage, bad credentials, refusal or truncation."""


class JsonModel(Protocol):
    model: str

    async def json(self, system: str, user: str, schema: dict[str, Any], effort: str = "low") -> tuple[dict, str]:
        """Return (data matching ``schema``, model that answered) or raise ``LLMUnavailable``."""


def fallback_options(model: str) -> dict[str, Any]:
    """Server-side refusal fallback for the models that support it."""
    if model.startswith(_FALLBACK_MODELS):
        return {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
    return {}


class AnthropicJson:
    def __init__(self, model: str, client: anthropic.AsyncAnthropic | None = None) -> None:
        self.model = model
        self.client = client or anthropic.AsyncAnthropic(timeout=90.0, max_retries=2)

    async def json(self, system: str, user: str, schema: dict[str, Any], effort: str = "low") -> tuple[dict, str]:
        try:
            response = await self.client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
                **fallback_options(self.model),
            )
        except anthropic.APIError as exc:
            raise LLMUnavailable(f"{type(exc).__name__}: {getattr(exc, 'message', exc)}") from exc
        if response.stop_reason != "end_turn":
            raise LLMUnavailable(f"model stopped with {response.stop_reason}")
        text = next((b.text for b in response.content if b.type == "text"), "")
        try:
            return json.loads(text), response.model
        except ValueError as exc:
            raise LLMUnavailable("model returned invalid JSON") from exc
