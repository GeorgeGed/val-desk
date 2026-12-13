"""claude.py: raw Messages API with a forced tool call, HTTP mocked."""
from __future__ import annotations

import json

import pytest
import requests

from news import claude
from tests.news.conftest import FakeResponse, Recorder

TOOL = {"name": "triage_posts", "description": "d", "input_schema": {"type": "object", "properties": {}}}
KEY = "sk-ant-test-0123456789"


def answer(inp=None, *, stop="tool_use", usage=None, name="triage_posts", model="claude-haiku-5-5"):
    return FakeResponse(200, {
        "id": "msg_1", "type": "message", "role": "assistant", "model": model, "stop_reason": stop,
        "content": [{"type": "text", "text": "ok"}, {"type": "tool_use", "id": "toolu_1", "name": name, "input": inp if inp is not None else {"verdicts": []}}],
        "usage": usage or {"input_tokens": 120, "output_tokens": 40, "cache_creation_input_tokens": 2400, "cache_read_input_tokens": 0},
    })


def test_request_shape_and_tool_use_parse(monkeypatch):
    rec = Recorder(lambda call: answer({"verdicts": [{"key": "x:1"}]}))
    monkeypatch.setattr(requests, "post", rec)
    out, meta = claude.call_tool(KEY, model="claude-haiku-5-5", system="SYSTEM", user="USER", tool=TOOL, max_tokens=500)
    assert out == {"verdicts": [{"key": "x:1"}]}
    call = rec.calls[0]
    assert call["url"] == "https://api.anthropic.com/v1/messages"
    assert call["headers"] == {"x-api-key": KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    assert call["timeout"] == 90.0
    body = json.loads(call["data"])
    assert body["model"] == "claude-haiku-5-5" and body["max_tokens"] == 500
    assert body["system"] == [{"type": "text", "text": "SYSTEM", "cache_control": {"type": "ephemeral"}}]
    assert body["messages"] == [{"role": "user", "content": "USER"}]
    assert body["tools"] == [TOOL] and body["tool_choice"] == {"type": "tool", "name": "triage_posts"}
    assert meta == {"usd": round((120 * 1 + 2400 * 1.25 + 40 * 5) / 1e6, 6), "input_tokens": 120, "output_tokens": 40,
                    "cache_read": 0, "cache_write": 2400, "model": "claude-haiku-5-5"}


def test_estimate_usd():
    u = {"input_tokens": 1_000_000, "output_tokens": 1_000_000}
    assert claude.estimate_usd("claude-haiku-5-5", u) == 6.0
    assert claude.estimate_usd("claude-sonnet-5-5", u) == 18.0
    assert claude.estimate_usd("claude-opus-5-5", u) == 30.0
    assert claude.estimate_usd("some-new-model", u) == 30.0, "unknown models are priced as opus"
    assert claude.estimate_usd("claude-sonnet-5-5", {"cache_read_input_tokens": 1_000_000}) == 0.3
    assert claude.estimate_usd("claude-sonnet-5-5", {"cache_creation_input_tokens": 1_000_000}) == 3.75
    assert claude.estimate_usd("claude-haiku-5-5", {}) == 0.0


def test_retries_once_on_overload_then_succeeds(monkeypatch):
    slept = []
    monkeypatch.setattr(claude, "_sleep", lambda s: slept.append(s))
    replies = [FakeResponse(529, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}), answer()]
    rec = Recorder(lambda call: replies.pop(0))
    monkeypatch.setattr(requests, "post", rec)
    out, _ = claude.call_tool(KEY, model="m", system="s", user="u", tool=TOOL, max_tokens=10)
    assert out == {"verdicts": []} and len(rec.calls) == 2 and slept == [3.0]


def test_errors_never_carry_the_key(monkeypatch):
    monkeypatch.setattr(claude, "_sleep", lambda s: None)
    leak = {"type": "error", "error": {"type": "authentication_error", "message": f"invalid x-api-key {KEY}"}}
    monkeypatch.setattr(requests, "post", Recorder(lambda call: FakeResponse(401, leak)))
    with pytest.raises(claude.ClaudeError) as e:
        claude.call_tool(KEY, model="m", system="s", user="u", tool=TOOL, max_tokens=10)
    assert KEY not in str(e.value) and "authentication_error" in str(e.value) and "HTTP 401" in str(e.value)

    monkeypatch.setattr(requests, "post", Recorder(lambda call: requests.ConnectionError(f"boom {KEY}")))
    with pytest.raises(claude.ClaudeError) as e:
        claude.call_tool(KEY, model="m", system="s", user="u", tool=TOOL, max_tokens=10)
    assert KEY not in str(e.value) and "ConnectionError" in str(e.value)


def test_max_tokens_and_missing_tool_call_raise_with_meta(monkeypatch):
    monkeypatch.setattr(requests, "post", Recorder(lambda call: answer(stop="max_tokens")))
    with pytest.raises(claude.ClaudeError) as e:
        claude.call_tool(KEY, model="m", system="s", user="u", tool=TOOL, max_tokens=10)
    assert "max_tokens" in str(e.value) and e.value.meta["usd"] > 0

    monkeypatch.setattr(requests, "post", Recorder(lambda call: answer(name="other_tool")))
    with pytest.raises(claude.ClaudeError, match="without a triage_posts call"):
        claude.call_tool(KEY, model="m", system="s", user="u", tool=TOOL, max_tokens=10)

    with pytest.raises(claude.ClaudeError, match="no Anthropic API key"):
        claude.call_tool("", model="m", system="s", user="u", tool=TOOL, max_tokens=10)


def test_a_400_is_not_retried(monkeypatch):
    monkeypatch.setattr(claude, "_sleep", lambda s: None)
    rec = Recorder(lambda call: FakeResponse(400, {"type": "error", "error": {"type": "invalid_request_error", "message": "bad"}}))
    monkeypatch.setattr(requests, "post", rec)
    with pytest.raises(claude.ClaudeError, match="invalid_request_error: bad"):
        claude.call_tool(KEY, model="m", system="s", user="u", tool=TOOL, max_tokens=10)
    assert len(rec.calls) == 1


REFUSED = FakeResponse(400, {"type": "error", "error": {
    "type": "invalid_request_error",
    "message": 'tool_choice: type "tool" and "any" are not supported for this model.'}})


def test_model_refusing_forced_tool_falls_back_to_auto(monkeypatch):
    claude._NO_FORCED_TOOL.discard("claude-sonnet-5-5")
    seen = []

    def handler(call):
        body = json.loads(call["data"])
        seen.append(body["tool_choice"]["type"])
        return REFUSED if body["tool_choice"]["type"] == "tool" else answer({"verdicts": []}, model="claude-sonnet-5-5")

    rec = Recorder(handler)
    monkeypatch.setattr(requests, "post", rec)
    out, _ = claude.call_tool(KEY, model="claude-sonnet-5-5", system="S", user="U", tool=TOOL, max_tokens=50)
    assert out == {"verdicts": []} and seen == ["tool", "auto"]
    body = json.loads(rec.calls[-1]["data"])
    assert "triage_posts" in body["system"][-1]["text"]                     # told to answer through the tool
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}        # main prompt still cached
    claude.call_tool(KEY, model="claude-sonnet-5-5", system="S", user="U", tool=TOOL, max_tokens=50)
    assert seen == ["tool", "auto", "auto"]                                   # remembered: no second refusal
    claude._NO_FORCED_TOOL.discard("claude-sonnet-5-5")


def test_auto_mode_asks_again_once_after_plain_text(monkeypatch):
    claude._NO_FORCED_TOOL.add("m-auto")
    plain = FakeResponse(200, {"model": "m-auto", "stop_reason": "end_turn",
                               "content": [{"type": "text", "text": "Tokyo."}],
                               "usage": {"input_tokens": 100, "output_tokens": 10}})
    answers = [plain, answer({"verdicts": [1]}, model="m-auto")]
    rec = Recorder(lambda call: answers.pop(0))
    monkeypatch.setattr(requests, "post", rec)
    out, meta = claude.call_tool(KEY, model="m-auto", system="S", user="U", tool=TOOL, max_tokens=50)
    assert out == {"verdicts": [1]} and len(rec.calls) == 2
    assert "Do not reply in plain text" in json.loads(rec.calls[1]["data"])["messages"][0]["content"]
    assert meta["usd"] > claude.estimate_usd("m-auto", {"input_tokens": 120, "output_tokens": 40,
                                                         "cache_creation_input_tokens": 2400})   # both answers counted
    # a second plain answer is an error, not a loop
    answers[:] = [plain, plain, plain]
    with pytest.raises(claude.ClaudeError, match="without a triage_posts call"):
        claude.call_tool(KEY, model="m-auto", system="S", user="U", tool=TOOL, max_tokens=50)
    assert len(rec.calls) == 4
    claude._NO_FORCED_TOOL.discard("m-auto")


def test_other_400_is_not_mistaken_for_a_refusal(monkeypatch):
    claude._NO_FORCED_TOOL.discard("m")
    rec = Recorder(lambda call: FakeResponse(400, {"error": {"type": "invalid_request_error", "message": "max_tokens: too big"}}))
    monkeypatch.setattr(requests, "post", rec)
    with pytest.raises(claude.ClaudeError, match="HTTP 400"):
        claude.call_tool(KEY, model="m", system="s", user="u", tool=TOOL, max_tokens=10)
    assert len(rec.calls) == 1 and "m" not in claude._NO_FORCED_TOOL
