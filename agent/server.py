"""The shopping agent service. Run: python -m agent.server

It uses exactly two secrets: ``agent_token`` to reach the Mandato AI gateway and
``agent_control_token`` so only the demo control can start runs. It has no bank
or approval credential.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from collections.abc import Callable
from typing import Any

import anthropic
import httpx2
import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel

from common.config import SHOP_IDS, Settings, api_key, get_settings, load_secrets
from common.gemini import GeminiApi
from common.llm import LLMUnavailable

from .claude_agent import ClaudeAgent
from .gemini_agent import GeminiAgent
from .scripted import HijackedAgent, OfflineShopper
from .toolbox import GATEWAY, Toolbox

log = logging.getLogger("mandato.agent")
MAX_RUNS = 20


class RunRequest(BaseModel):
    mandate_id: str
    mode: str = "shopper"


def network_targets(settings: Settings, agent_token: str) -> dict[str, Callable[[], Any]]:
    def gateway():
        client = httpx2.AsyncClient(headers={"authorization": f"Bearer {agent_token}"},
                                    timeout=httpx2.Timeout(120.0, connect=5.0))
        return streamable_http_client(f"{settings.core_url}/mcp", http_client=client)

    targets: dict[str, Callable[[], Any]] = {GATEWAY: gateway}
    for shop in SHOP_IDS:
        targets[shop] = lambda shop=shop: f"{settings.shop_url(shop)}/mcp"
    return targets


def pick_brain(mode: str, settings: Settings):
    if mode == "hijacked":
        return HijackedAgent()
    if settings.llm_provider == "anthropic":
        return ClaudeAgent(settings.agent_model)
    if settings.llm_provider == "gemini":
        return GeminiAgent(settings.agent_model, GeminiApi(api_key("GEMINI_API_KEY")))
    return OfflineShopper()


async def run_agent(brain, targets: dict, mandate_id: str, run: dict[str, Any], **toolbox_options: Any) -> None:
    def emit(kind: str, data: dict[str, Any]) -> None:
        run["events"].append({"seq": len(run["events"]) + 1, "ts": time.time(), "type": kind, **data})

    try:
        async with Toolbox(targets, mandate_id, emit, **toolbox_options) as toolbox:
            try:
                answer = await brain.run(toolbox, emit)
            except (LLMUnavailable, anthropic.APIError) as exc:
                # Mandato AI still decides every payment, so a simpler agent can safely finish the task.
                log.warning("model unavailable, using the rule-based shopper: %s", exc)
                emit("warning", {"text": "მოდელი მიუწვდომელია; ვაგრძელებ მარტივი, წესებზე დაფუძნებული აგენტით"})
                run["brain"] = f"{run.get('brain', brain.label)} → {OfflineShopper.label}"
                answer = await OfflineShopper().run(toolbox, emit)
        emit("final", {"text": answer})
        run["status"] = "done"
    except Exception as exc:  # report every failure to the user instead of dying silently
        log.exception("agent run failed")
        emit("error", {"text": f"აგენტი შეჩერდა შეცდომით: {type(exc).__name__}: {exc}"[:500]})
        run["status"] = "failed"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    keys = load_secrets()
    runs: dict[str, dict[str, Any]] = {}
    tasks: set[asyncio.Task] = set()
    app = FastAPI(title="Mandato AI shopping agent")

    def control_only(authorization: str | None = Header(None)) -> None:
        if not secrets.compare_digest(authorization or "", f"Bearer {keys['agent_control_token']}"):
            raise HTTPException(401, "control token required")

    @app.get("/health")
    async def health():
        return {"service": "agent", "llm": settings.llm_provider}

    @app.post("/runs", dependencies=[Depends(control_only)])
    async def start(body: RunRequest):
        if any(r["mandate_id"] == body.mandate_id and r["status"] == "running" for r in runs.values()):
            raise HTTPException(409, "an agent is already working on this mandate")
        if body.mode not in ("shopper", "hijacked"):
            raise HTTPException(422, "unknown mode")
        brain = pick_brain(body.mode, settings)
        run = {"id": f"run_{secrets.token_hex(5)}", "mandate_id": body.mandate_id, "mode": body.mode,
               "brain": brain.label, "status": "running", "created_at": time.time(), "events": []}
        runs[run["id"]] = run
        for old in list(runs)[:-MAX_RUNS]:
            if runs[old]["status"] != "running":
                del runs[old]
        task = asyncio.create_task(
            run_agent(brain, network_targets(settings, keys["agent_token"]), body.mandate_id, run))
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return run

    @app.get("/runs", dependencies=[Depends(control_only)])
    async def listing():
        return sorted(runs.values(), key=lambda r: -r["created_at"])

    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    settings = get_settings()
    uvicorn.run(create_app(settings), host="127.0.0.1", port=settings.agent_port, log_level="warning")


if __name__ == "__main__":
    main()
