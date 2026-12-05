"""Gemini provider, tested against a fake HTTP server shaped like the public reference."""

import json

import httpx
import pytest

from agent.gemini_agent import GeminiAgent
from agent.server import run_agent
from common.config import Settings
from common.gemini import GeminiApi, GeminiJson
from common.llm import LLMUnavailable
from eval.world import World

pytestmark = pytest.mark.anyio


def api(*responses, seen=None):
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append((request, json.loads(request.content)))
        item = queue.pop(0)
        if callable(item):
            item = item(json.loads(request.content))
        return item if isinstance(item, httpx.Response) else httpx.Response(200, json=item)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://g.test")
    return GeminiApi("test-key", http, backoff=(0, 0))


def interaction(*steps, status="completed"):
    return {"id": "i", "status": status, "model": "gemini-test", "steps": list(steps)}


def text(value):
    return {"type": "model_output", "content": [{"type": "text", "text": value}]}


SCHEMA = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]}


async def test_json_request_shape_and_parsing():
    seen = []
    data, model = await GeminiJson("gemini-test", api(interaction(text('{"a":"ok"}')), seen=seen)).json("s", "u", SCHEMA)
    request, body = seen[0]
    assert data == {"a": "ok"} and model == "gemini-test"
    assert request.url.path == "/v1beta/interactions" and request.headers["x-goog-api-key"] == "test-key"
    assert body["store"] is False and body["system_instruction"] == "s" and body["input"] == "u"
    assert body["response_format"] == {"type": "text", "mime_type": "application/json", "schema": SCHEMA}


@pytest.mark.parametrize("responses", [
    [interaction(text("not json"))],
    [interaction(text('{"b":1}'))],
    [interaction(status="failed")],
    [httpx.Response(400, json={"error": "bad"})],
    [httpx.Response(503), httpx.Response(429), httpx.Response(500)],
])
async def test_bad_answers_become_unavailable(responses):
    with pytest.raises(LLMUnavailable):
        await GeminiJson("m", api(*responses)).json("s", "u", SCHEMA)


async def test_overloaded_model_falls_back_and_rests():
    seen = []
    fake = api(*[httpx.Response(503)] * 2, interaction(text('{"a":"1"}')), interaction(text('{"a":"2"}')), seen=seen)
    model = GeminiJson("gemini-3.8-flash", fake)
    assert (await model.json("s", "u", SCHEMA))[1] == "gemini-3.6-flash"
    assert (await model.json("s", "u", SCHEMA))[0] == {"a": "2"}
    asked = [body["model"] for _, body in seen]
    assert asked == ["gemini-3.8-flash"] * 2 + ["gemini-3.6-flash"] * 2  # the busy model is left alone


async def test_agent_loop_returns_steps_and_results(tmp_path):
    world = World(tmp_path)
    try:
        mandate = await world.mandate()
        thought = {"type": "thought", "signature": "abc"}
        call = lambda name, args, i: {"type": "function_call", "id": i, "name": name, "arguments": args}
        seen = []

        def pay(body):  # the id comes from the checkout result in the history
            cart = json.loads(body["input"][-1]["result"][0]["text"])
            return interaction(call("mandato__request_payment", {"checkout_id": cart["checkout_id"]}, "2"),
                               status="requires_action")

        fake = api(
            interaction(thought, call("mandato__get_mandate", {}, "1"), status="requires_action"),
            interaction(call("techshop__create_checkout", {"items": [{"sku": "SP-JBLGO4"}]}, "1b"),
                        status="requires_action"),
            pay,
            interaction(text("ვიყიდე.")),
            seen=seen,
        )
        targets = {"mandato": lambda: world.app.state.gateway,
                   **{s: (lambda app=app: app.state.mcp) for s, app in world.shops.items()}}
        record = {"events": [], "status": "running"}
        await run_agent(GeminiAgent("gemini-test", fake), targets, mandate, record)
        assert record["status"] == "done" and record["events"][-1]["text"] == "ვიყიდე."
        assert world.s.db.one("SELECT status FROM proposals")["status"] == "CAPTURED"
        history = seen[1][1]["input"]
        assert history[1] == thought and history[3]["type"] == "function_result" and history[3]["call_id"] == "1"
        assert {t["name"] for t in seen[0][1]["tools"]} >= {"mandato__request_payment", "techshop__search_products"}
    finally:
        await world.close()


@pytest.mark.parametrize(("env", "provider"), [
    ({}, "offline"),
    ({"GEMINI_API_KEY": "k"}, "offline"),  # never used unless asked for
    ({"LLM_PROVIDER": "gemini", "GEMINI_API_KEY": "k"}, "gemini"),
    ({"LLM_PROVIDER": "gemini"}, "offline"),
    ({"ANTHROPIC_API_KEY": "k"}, "anthropic"),
    ({"LLM_PROVIDER": "anthropic          # comment"}, "offline"),
])
def test_provider_selection(monkeypatch, env, provider):
    for name in ("LLM_PROVIDER", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "GEMINI_API_KEY", "AGENT_MODEL"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    settings = Settings()
    assert settings.llm_provider == provider
    assert bool(settings.llm_warning) == (provider == "offline")
