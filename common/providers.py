"""Builds the model clients for the configured provider."""

from __future__ import annotations

from .config import Settings, api_key
from .gemini import GeminiApi, GeminiJson
from .llm import AnthropicJson, JsonModel


def json_model(settings: Settings, model: str) -> JsonModel | None:
    """``None`` means offline: the caller uses its labelled rule-based stand-in."""
    if settings.llm_provider == "anthropic":
        return AnthropicJson(model)
    if settings.llm_provider == "gemini":
        return GeminiJson(model, GeminiApi(api_key("GEMINI_API_KEY")))
    return None
