"""Offline tests for the DeepSeek provider: wire format, reasoning pass-back, cost accounting, budget cap (no network)."""

import json

import pytest

from sentinel.llm import BudgetExceeded, DeepSeekProvider


def _fake_response(content="", calls=None, reasoning="thinking...", hit=1000, miss=9000, out=500):
    msg = {"role": "assistant", "content": content, "reasoning_content": reasoning}
    if calls:
        msg["tool_calls"] = [{"id": "c1", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}} for n, a in calls]
    return {"model": "deepseek-flash", "choices": [{"message": msg, "finish_reason": "tool_calls" if calls else "stop"}],
            "usage": {"prompt_tokens": hit + miss, "prompt_cache_hit_tokens": hit, "prompt_cache_miss_tokens": miss,
                      "completion_tokens": out}}


@pytest.fixture
def provider(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-not-a-real-key")
    return DeepSeekProvider(budget_usd=0.01, ledger=tmp_path / "spend.json", max_run_usd=1.0)


def test_wire_format_and_reasoning_passback(provider, monkeypatch):
    sent = {}
    monkeypatch.setattr(provider, "_post", lambda body: sent.update(body) or _fake_response(calls=[("get_alert", {})]))
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"},
            {"role": "assistant", "content": "", "reasoning": "r1", "tool_calls": [{"id": "t0", "name": "search_logs", "arguments": {"limit": 5}}]},
            {"role": "tool", "name": "search_logs", "tool_call_id": "t0", "content": "[E1] ..."}]
    turn = provider.chat(msgs, tools=[{"name": "get_alert", "description": "d", "input_schema": {"type": "object", "properties": {}}}])
    a = sent["messages"][2]
    assert a["reasoning_content"] == "r1" and a["tool_calls"][0]["function"]["arguments"] == '{"limit": 5}'
    assert sent["messages"][3] == {"role": "tool", "tool_call_id": "t0", "content": "[E1] ..."}
    assert sent["thinking"] == {"type": "enabled"} and sent["tools"][0]["function"]["name"] == "get_alert"
    assert turn.tool_calls[0].name == "get_alert" and turn.thinking == "thinking..."
    # 1000 hit * 0.006 + 9000 miss * 0.30 + 500 out * 1.20 per 1M tokens
    assert turn.raw["cost_usd"] == pytest.approx((1000 * 0.006 + 9000 * 0.30 + 500 * 1.20) / 1e6)


def test_json_mode_and_blank_output(provider, monkeypatch):
    sent = {}
    monkeypatch.setattr(provider, "_post", lambda body: sent.update(body) or _fake_response(content="   "))
    turn = provider.chat([{"role": "user", "content": "x"}], json_schema={"type": "object"}, think=False, max_tokens=100)
    assert sent["response_format"] == {"type": "json_object"} and sent["thinking"] == {"type": "disabled"}
    assert "JSON schema" in sent["messages"][-1]["content"] and turn.text == "<empty response>"


def test_budget_cap_blocks_requests_before_spending(provider, monkeypatch):
    monkeypatch.setattr(provider, "_post", lambda body: _fake_response(miss=40_000, out=2000))  # ~$0.0144 per call
    provider.chat([{"role": "user", "content": "x"}])
    with pytest.raises(BudgetExceeded):
        provider.chat([{"role": "user", "content": "x"}])
