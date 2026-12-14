"""Claude Messages API with a forced tool call. OWNER: news builder."""
from __future__ import annotations

import json
import time
from typing import Any

import requests

from ._util import scrub

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"
RETRY_STATUSES = {429, 500, 502, 503, 504, 529}
RETRY_WAIT_S = 3.0

# USD per million tokens (input, output)
PRICES = {"haiku": (1.0, 5.0), "sonnet": (3.0, 15.0), "opus": (5.0, 25.0)}

_sleep = time.sleep

# Models that answered 400 "tool_choice: type tool/any not supported" (Sonnet 5.5 does): ask them with
# tool_choice auto and a one-line instruction instead. Filled at run time, so a new model needs no code change.
_NO_FORCED_TOOL: set[str] = set()


def _refuses_forced_tool(status: int, text: str) -> bool:
    t = (text or "").lower()
    return status == 400 and "tool_choice" in t and "not supported" in t


class ClaudeError(Exception):
    """HTTP or parse failure; the message never contains the key."""


def _prices(model: str) -> tuple[float, float]:
    m = str(model or "").lower()
    for name, p in PRICES.items():
        if name in m:
            return p
    return PRICES["opus"]  # unknown model: never under-count against the daily cap


def estimate_usd(model: str, usage: dict[str, Any]) -> float:
    """Estimates per million tokens in/out: haiku-5-5 1/5, sonnet-5-5 3/15, opus-5-5 5/25; cache read 10%, cache write 125% of input."""
    u = usage or {}
    inp, out = _prices(model)

    def n(*keys: str) -> float:
        for k in keys:
            v = u.get(k)
            if isinstance(v, (int, float)):
                return float(v)
        return 0.0

    fresh = n("input_tokens")
    read = n("cache_read_input_tokens", "cache_read")
    write = n("cache_creation_input_tokens", "cache_write")
    output = n("output_tokens")
    usd = (fresh * inp + read * inp * 0.10 + write * inp * 1.25 + output * out) / 1_000_000
    return round(usd, 6)


def _error_text(r: requests.Response) -> str:
    try:
        body = r.json()
        err = body.get("error") if isinstance(body, dict) else None
        if isinstance(err, dict):
            return f"{err.get('type') or 'error'}: {err.get('message') or ''}"
    except ValueError:
        pass
    return (r.text or "")[:200]


def call_tool(api_key: str, *, model: str, system: str, user: str | list[dict[str, Any]], tool: dict[str, Any],
              max_tokens: int, timeout: float = 90.0, retries: int = 1) -> tuple[dict[str, Any], dict[str, Any]]:
    """POST /v1/messages with tool_choice {type: "tool", name: tool["name"]}, system cached.
    A model that refuses a forced tool choice (400) is asked again, and from then on, with tool_choice auto
    plus a one-line instruction to answer through the tool; one more try if it answers in plain text.
    Returns (tool input, meta) where meta = {usd, input_tokens, output_tokens, cache_read, cache_write, model}."""
    if not api_key:
        raise ClaudeError("no Anthropic API key")
    headers = {"x-api-key": api_key, "anthropic-version": API_VERSION, "content-type": "application/json"}
    nudge = f"Answer only by calling the {tool['name']} tool, once, with every required field."

    def payload_for(forced: bool, insist: bool) -> dict[str, Any]:
        sys_blocks = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
        if not forced:
            sys_blocks.append({"type": "text", "text": nudge})
        if not insist:
            content: Any = user
        elif isinstance(user, list):        # content blocks (the Clips lane's frames): add the nudge as a block
            content = [*user, {"type": "text", "text": f"{nudge} Do not reply in plain text."}]
        else:
            content = f"{user}\n\n{nudge} Do not reply in plain text."
        return {
            "model": model,
            "max_tokens": int(max_tokens),
            "system": sys_blocks,
            "messages": [{"role": "user", "content": content}],
            "tools": [tool],
            "tool_choice": {"type": "tool", "name": tool["name"]} if forced else {"type": "auto"},
        }

    forced = model not in _NO_FORCED_TOOL
    insist = False
    spent: dict[str, Any] | None = None   # usage of a plain-text answer we had to ask again for
    while True:
        r = _post(payload_for(forced, insist), headers, api_key, timeout, retries)
        if r.status_code == 200:
            pass
        elif forced and _refuses_forced_tool(r.status_code, _error_text(r)):
            _NO_FORCED_TOOL.add(model)
            forced = False
            continue
        else:
            raise ClaudeError(scrub(f"HTTP {r.status_code} {_error_text(r)}", api_key))
        try:
            data = r.json()
        except ValueError:
            raise ClaudeError("Claude answer was not JSON") from None
        has_call = any(isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == tool["name"]
                       for b in data.get("content") or [])
        if not forced and not has_call and not insist and data.get("stop_reason") != "max_tokens":
            spent = data.get("usage") or {}
            insist = True
            continue
        break
    return _parse(data, model, tool, max_tokens, spent)


def _post(payload: dict[str, Any], headers: dict[str, str], api_key: str, timeout: float,
          retries: int) -> requests.Response:
    attempt = 0
    while True:
        try:
            r = requests.post(API_URL, headers=headers, data=json.dumps(payload), timeout=timeout)
        except requests.RequestException as e:
            if attempt < retries:
                attempt += 1
                _sleep(RETRY_WAIT_S)
                continue
            raise ClaudeError(scrub(f"{type(e).__name__}: {e}", api_key)) from None
        if r.status_code in RETRY_STATUSES and attempt < retries:
            attempt += 1
            _sleep(RETRY_WAIT_S)
            continue
        return r


def _parse(data: dict[str, Any], model: str, tool: dict[str, Any], max_tokens: int,
           spent: dict[str, Any] | None) -> tuple[dict[str, Any], dict[str, Any]]:
    usage = data.get("usage") or {}
    extra_usd = estimate_usd(data.get("model") or model, spent) if spent else 0.0
    meta = {
        "usd": round(estimate_usd(data.get("model") or model, usage) + extra_usd, 6),
        "input_tokens": int(usage.get("input_tokens") or 0),
        "output_tokens": int(usage.get("output_tokens") or 0),
        "cache_read": int(usage.get("cache_read_input_tokens") or 0),
        "cache_write": int(usage.get("cache_creation_input_tokens") or 0),
        "model": data.get("model") or model,
    }
    if data.get("stop_reason") == "max_tokens":
        err = ClaudeError(f"Claude stopped at max_tokens ({max_tokens}) before finishing the {tool['name']} call")
        err.meta = meta  # type: ignore[attr-defined]
        raise err
    block = next((b for b in data.get("content") or [] if isinstance(b, dict) and b.get("type") == "tool_use"
                  and b.get("name") == tool["name"]), None)
    if not block or not isinstance(block.get("input"), dict):
        err = ClaudeError(f"Claude answered without a {tool['name']} call")
        err.meta = meta  # type: ignore[attr-defined]
        raise err
    return block["input"], meta
