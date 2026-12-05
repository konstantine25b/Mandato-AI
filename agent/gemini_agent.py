"""The same shopping agent, planned by Gemini through the Interactions API."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from common.gemini import GeminiApi, output_text
from common.llm import LLMUnavailable

from .claude_agent import MAX_TURNS, SYSTEM
from .toolbox import Emit, Toolbox


def declarations(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {"type": "function", "name": t["name"], "description": t["description"], "parameters": t["input_schema"]}
        for t in tools
    ]


class GeminiAgent:
    def __init__(self, model: str, api: GeminiApi) -> None:
        self.model, self.api = model, api
        self.label = model

    async def run(self, toolbox: Toolbox, emit: Emit) -> str:
        history: list[dict[str, Any]] = [{"type": "user_input", "content": [{"type": "text", "text": (
            f"შეასრულე დავალება მანდატით {toolbox.mandate_id}. ხელმისაწვდომი მაღაზიები: {', '.join(toolbox.shops())}."
        )}]}]
        continuation: str | None = None
        model = self.model
        for _ in range(MAX_TURNS):
            body: dict[str, Any] = {
                "model": model, "system_instruction": SYSTEM.format(today=date.today().isoformat()),
                "input": history, "tools": declarations(toolbox.tools),
                "generation_config": {"thinking_level": "low"},
            }
            if continuation:
                body["continuation_token"] = continuation
            interaction = await self.api.create(body)
            used = interaction.get("answered_by", model)
            if used != model:  # stay on the backup for the rest of this run
                emit("warning", {"text": f"{model} გადატვირთულია; ვაგრძელებ მოდელით {used}"})
                model = used
            status = interaction.get("status")
            steps = interaction.get("steps", [])
            history.extend(steps)  # returned unchanged, including thought signatures
            continuation = interaction.get("continuation_token") if status == "requires_continuation" else None
            if continuation:
                continue
            if status not in ("completed", "requires_action"):
                raise LLMUnavailable(f"Gemini finished with status {status}")
            calls = [s for s in steps if s.get("type") == "function_call"]
            text = output_text(interaction).strip()
            if not calls:
                return text or "დავალება დასრულდა."
            if text:
                emit("thought", {"text": text})
            for call in calls:  # one at a time: payment calls must not race
                is_error, data = await toolbox.call(call["name"], dict(call.get("arguments") or {}))
                history.append({
                    "type": "function_result", "name": call["name"], "call_id": call["id"], "is_error": is_error,
                    "result": [{"type": "text",
                                "text": data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)}],
                })
        return "ნაბიჯების ლიმიტი ამოიწურა; შევჩერდი."
