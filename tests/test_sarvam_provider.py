"""Offline tests for the Sarvam provider through the real SDK, with a mocked HTTP transport (no key, no network)."""

import json

import httpx
import pytest

pytest.importorskip("sarvamai")

from sentinel.llm import BudgetExceeded, SarvamProvider  # noqa: E402


def _resp(content=None, calls=None, reasoning="considering...", prompt=10_000, cached=8_000, out=600):
    msg = {"role": "assistant", "content": content, "reasoning_content": reasoning}
    if calls:
        msg["tool_calls"] = [{"id": "c1", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}} for n, a in calls]
    return {"id": "x", "object": "chat.completion", "created": 0, "model": "deepseekv4.1-flash-1214",
            "choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls" if calls else "stop"}],
            "usage": {"prompt_tokens": prompt, "completion_tokens": out, "total_tokens": prompt + out,
                      "prompt_tokens_details": {"cached_tokens": cached}}}


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "test-not-a-real-key")

    def _make(handler, **kw):
        from sarvamai import SarvamAI

        p = SarvamProvider(ledger=tmp_path / "spend.json", **kw)
        p.client = SarvamAI(api_subscription_key="test-not-a-real-key", httpx_client=httpx.Client(transport=httpx.MockTransport(handler)))
        return p
    return _make


def test_request_shape_tools_reasoning_and_cost(make):
    seen = {}

    def handler(req: httpx.Request):
        seen["url"], seen["body"], seen["key"] = str(req.url), json.loads(req.content), req.headers.get("api-subscription-key")
        return httpx.Response(200, json=_resp(calls=[("search_logs", {"limit": 5})]))

    p = make(handler)
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"},
            {"role": "assistant", "content": "", "reasoning": "r0", "tool_calls": [{"id": "t0", "name": "get_alert", "arguments": {}}]},
            {"role": "tool", "name": "get_alert", "tool_call_id": "t0", "content": "[E1] alert"}]
    turn = p.chat(msgs, tools=[{"name": "search_logs", "description": "d", "input_schema": {"type": "object", "properties": {}}}])
    b = seen["body"]
    assert seen["url"].endswith("/v2/chat/completions") and seen["key"] == "test-not-a-real-key"
    assert b["model"] == "deepseekv4.1-flash-1214" and b["reasoning_effort"] == "high" and b["tools"][0]["function"]["name"] == "search_logs"
    assert b["messages"][2]["tool_calls"][0]["function"]["name"] == "get_alert"
    assert b["messages"][2].get("reasoning_content") == "r0"  # SDK must not drop it
    assert b["messages"][3] == {"role": "tool", "tool_call_id": "t0", "content": "[E1] alert"}
    assert turn.tool_calls[0].arguments == {"limit": 5} and turn.thinking == "considering..."
    assert turn.raw["cost_inr"] == pytest.approx((2000 * 14 + 8000 * 0.25 + 600 * 55) / 1e6)


def test_structured_output_and_fallback_to_json_object(make):
    bodies = []

    def handler(req: httpx.Request):
        body = json.loads(req.content)
        bodies.append(body)
        if body.get("response_format", {}).get("type") == "json_schema":
            return httpx.Response(400, json={"error": {"message": "json_schema not supported for this model"}})
        return httpx.Response(200, json=_resp(content='{"ok": true}'))

    p = make(handler)
    turn = p.chat([{"role": "user", "content": "x"}], json_schema={"type": "object"}, think=False, max_tokens=100)
    assert bodies[0]["response_format"]["json_schema"]["schema"] == {"type": "object"} and bodies[0]["reasoning_effort"] == "none"
    assert bodies[-1]["response_format"] == {"type": "json_object"} and "JSON schema" in bodies[-1]["messages"][-1]["content"]
    assert json.loads(turn.text) == {"ok": True}


def test_budget_cap_and_out_of_credits(make):
    p = make(lambda req: httpx.Response(200, json=_resp(prompt=200_000, cached=0, out=5_000)), budget_inr=1.0)  # ~Rs 3.1/call
    p.chat([{"role": "user", "content": "x"}])
    with pytest.raises(BudgetExceeded):
        p.chat([{"role": "user", "content": "x"}])
    q = make(lambda req: httpx.Response(402, json={"error": {"message": "insufficient credits"}}))
    with pytest.raises(BudgetExceeded):
        q.chat([{"role": "user", "content": "x"}])
