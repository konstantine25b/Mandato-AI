"""Minimal client for the Gemini Interactions API (``POST /v1beta/interactions``).

Written from the public API reference. Calls are stateless (``store: false``):
the caller resends the history and returns the model's steps unchanged.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import httpx

from .llm import LLMUnavailable

BASE_URL = "https://generativelanguage.googleapis.com"
API_REVISION = "2026-05-20"
# Tried in order when a model stays overloaded after the retries.
FALLBACK_MODELS = {
    "gemini-3.8-flash": ("gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"),
    "gemini-3.5-flash-lite": ("gemini-3.1-flash-lite",),
}
COOLDOWN_SECONDS = 60.0
CALL_TIMEOUT = 20.0  # a hung call must not stall a purchase: retry, then move to the backup model


class GeminiApi:
    def __init__(
        self, api_key: str, http: httpx.AsyncClient | None = None, backoff: tuple[float, ...] = (1.0, 3.0),
        fallbacks: dict[str, tuple[str, ...]] = FALLBACK_MODELS,
    ) -> None:
        self._key = api_key
        self.http = http or httpx.AsyncClient(base_url=BASE_URL, timeout=CALL_TIMEOUT)
        self.backoff, self.fallbacks = backoff, fallbacks
        self._resting: dict[str, float] = {}  # overloaded model -> try it again after this time

    async def create(self, body: dict[str, Any]) -> dict[str, Any]:
        """Send one interaction. ``answered_by`` in the result names the model that was asked."""
        chain = [body["model"], *self.fallbacks.get(body["model"], ())]
        ready = [m for m in chain if self._resting.get(m, 0.0) <= time.monotonic()] or chain
        problem = "no attempt made"
        for model in ready:
            # With a backup still to try, one retry is enough; the last model gets them all.
            retries = len(self.backoff) if model == ready[-1] else min(1, len(self.backoff))
            for attempt in range(retries + 1):
                if attempt:
                    await asyncio.sleep(self.backoff[attempt - 1])
                try:
                    response = await self.http.post(
                        "/v1beta/interactions", json={"store": False, **body, "model": model},
                        headers={"x-goog-api-key": self._key, "Api-Revision": API_REVISION},
                    )
                except httpx.HTTPError as exc:
                    problem = f"{model}: {type(exc).__name__}"
                    continue
                if response.status_code == 200:
                    return {**response.json(), "answered_by": model}
                problem = f"{model}: HTTP {response.status_code} {response.text[:200]}"
                if response.status_code != 429 and response.status_code < 500:
                    raise LLMUnavailable(f"Gemini refused the request: {problem}")
            self._resting[model] = time.monotonic() + COOLDOWN_SECONDS
        raise LLMUnavailable(f"Gemini unavailable: {problem}")


def output_text(interaction: dict[str, Any]) -> str:
    return "".join(
        part.get("text", "")
        for step in interaction.get("steps", []) if step.get("type") == "model_output"
        for part in step.get("content", []) if part.get("type") == "text"
    )


class GeminiJson:
    """Schema-constrained answers, same interface as the Anthropic version."""

    def __init__(self, model: str, api: GeminiApi) -> None:
        self.model, self.api = model, api

    async def json(self, system: str, user: str, schema: dict[str, Any], effort: str = "low") -> tuple[dict, str]:
        interaction = await self.api.create({
            "model": self.model, "system_instruction": system, "input": user,
            "response_format": {"type": "text", "mime_type": "application/json", "schema": schema},
            "generation_config": {"thinking_level": effort, "seed": 7},  # steadier answers between runs
        })
        if interaction.get("status") != "completed":
            raise LLMUnavailable(f"Gemini finished with status {interaction.get('status')}")
        try:
            data = json.loads(output_text(interaction))
        except ValueError as exc:
            raise LLMUnavailable("model returned invalid JSON") from exc
        # Do not trust the schema to have been enforced: check the required keys.
        missing = [k for k in schema.get("required", []) if not isinstance(data, dict) or k not in data]
        if missing:
            raise LLMUnavailable(f"model answer lacks {missing}")
        return data, interaction.get("answered_by", self.model)
