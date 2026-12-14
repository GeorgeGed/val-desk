"""Shared fixtures for the news port tests: the n8n test roster, the real seed rows, fake HTTP."""
from __future__ import annotations

import json
import pathlib
from datetime import datetime, timezone
from typing import Any

import pytest

from news.roster import build_roster_index

ENGINE = pathlib.Path(__file__).resolve().parents[2]
SEED = ENGINE.parent / "seed"
FIXTURES = pathlib.Path(__file__).parent / "fixtures"
NOW = datetime(2026, 9, 13, 15, 0, tzinfo=timezone.utc)

# code/test/code.test.mjs `roster`, verbatim.
N8N_TEAMS = [
    {"code": "FNC", "name": "FNATIC", "flag": "🇪🇺", "aliases": ["Fnatic"]},
    {"code": "SEN", "name": "Sentinels", "flag": "🇺🇸", "aliases": ["SEN"]},
]
N8N_PEOPLE = [
    {"handle": "Veqaj", "team_code": "FNC", "role": "inactive", "flag": "🇫🇷", "flag_verified": True, "aliases": []},
    {"handle": "ENGH", "team_code": "FNC", "role": "head coach", "flag": "🇷🇺", "flag_verified": True, "aliases": ["Engh"]},
    {"handle": "NoFlag", "team_code": "SEN", "role": "player", "flag": "", "flag_verified": False, "aliases": []},
]
VEQAJ_POST = ("After discussions with Veqaj we have decided to move him to the inactive roster while he takes some "
              "time away from competition.")
VEQAJ_EVENT = {"is_news": True, "reject_reason": "none", "kind": "INACTIVE", "person": "Veqaj", "person_role": "player",
               "team": "FNATIC", "destination_team": None, "action": "moved to the inactive roster",
               "certainty": "confirmed", "evidence_quote": "we have decided to move him to the inactive roster",
               "result_score": None, "result_opponent": None}


def seed(name: str) -> Any:
    for base in (SEED, ENGINE / "data"):
        p = base / name
        if p.exists():
            return json.loads(p.read_text())
    raise FileNotFoundError(name)


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


@pytest.fixture(scope="session")
def seed_people() -> list[dict[str, Any]]:
    return seed("roster_people.json")


@pytest.fixture(scope="session")
def seed_teams() -> list[dict[str, Any]]:
    return seed("roster_teams.json")


@pytest.fixture(scope="session")
def seed_idx(seed_people, seed_teams):
    return build_roster_index(seed_people, seed_teams)


@pytest.fixture(scope="session")
def seed_sources() -> list[dict[str, Any]]:
    return seed("sources.json")


@pytest.fixture()
def n8n_idx():
    return build_roster_index([dict(p) for p in N8N_PEOPLE], [dict(t) for t in N8N_TEAMS])


class FakeResponse:
    def __init__(self, status: int = 200, body: Any = None, text: str | None = None, content: bytes | None = None,
                 headers: dict[str, str] | None = None):
        self.status_code = status
        self.headers = dict(headers or {})
        self._body = body
        self.text = text if text is not None else (json.dumps(body) if body is not None else "")
        self.content = content if content is not None else self.text.encode("utf-8")

    def json(self) -> Any:
        if self._body is None:
            raise ValueError("no JSON")
        return self._body


class Recorder:
    """Stands in for requests.get / requests.post: records every call, answers from a handler."""

    def __init__(self, handler):
        self.handler = handler
        self.calls: list[dict[str, Any]] = []

    def __call__(self, url, params=None, headers=None, data=None, timeout=None, **kw):
        call = {"url": url, "params": dict(params or {}), "headers": dict(headers or {}), "data": data,
                "timeout": timeout}
        self.calls.append(call)
        out = self.handler(call)
        if isinstance(out, Exception):
            raise out
        return out


def claude_answer(tool: str, inp: dict[str, Any], *, model: str = "claude-sonnet-5-5", stop: str = "tool_use",
                  usage: dict[str, int] | None = None) -> FakeResponse:
    return FakeResponse(200, {
        "id": "msg_test", "type": "message", "role": "assistant", "model": model, "stop_reason": stop,
        "content": [{"type": "tool_use", "id": "toolu_test", "name": tool, "input": inp}],
        "usage": usage or {"input_tokens": 1000, "output_tokens": 200, "cache_read_input_tokens": 4000,
                           "cache_creation_input_tokens": 0},
    })


class FakeClaude(Recorder):
    """requests.post stand-in: answers each forced tool call from a per-tool queue (callable or dict)."""

    def __init__(self, **queues):
        self.queues = {k: list(v) for k, v in queues.items()}
        super().__init__(self._answer)

    def _answer(self, call):
        body = json.loads(call["data"])
        call["body"] = body
        call["user"] = json.loads(body["messages"][0]["content"])
        tool = body["tool_choice"]["name"]
        q = self.queues.get(tool) or []
        if not q:
            raise AssertionError(f"unexpected Claude call to {tool}")
        nxt = q.pop(0)
        if callable(nxt):
            nxt = nxt(call)
        if isinstance(nxt, (FakeResponse, Exception)):
            return nxt
        return claude_answer(tool, nxt, model=body["model"])

    def tools(self):
        return [c["body"]["tool_choice"]["name"] for c in self.calls]


@pytest.fixture(autouse=True)
def _no_flickr_pause(monkeypatch):
    """A 429 in one test never pauses Flickr for the next (news/photos.py keeps the pause per process)."""
    import news.photos
    monkeypatch.setattr(news.photos, "_throttled_until", 0.0)
