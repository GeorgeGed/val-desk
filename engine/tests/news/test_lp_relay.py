"""Liquipedia photo lookups through the relay (photos lane, round 2): Liquipedia answers 429 to Cloud Run, so
api.php goes through val-desk-relay when RELAY_URL and RELAY_KEY are set. The 2.1 s pacing and the 30-minute
pause after a 429 or 403 stay; the relay's own refusals never start the pause."""
from __future__ import annotations

import gzip
import json

import pytest
import requests

from news import lpphotos, relay

BODY = {"query": {"pages": {}}}


def answer(status: int, body: bytes = b"", headers: dict | None = None) -> requests.Response:
    r = requests.Response()
    r.status_code = status
    r._content = body
    r.headers.update(headers or {})
    return r


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    lpphotos.clear_refused_pause()
    monkeypatch.setattr(lpphotos, "_shared_last", {"t": None})
    yield
    lpphotos.clear_refused_pause()


@pytest.fixture
def via(monkeypatch):
    monkeypatch.setenv("RELAY_URL", "https://val-desk-relay.example.workers.dev")
    monkeypatch.setenv("RELAY_KEY", "k" * 40)
    calls: list[tuple[str, dict]] = []
    replies: list[requests.Response] = []

    def get(url, *, timeout=20, headers=None):
        calls.append((url, dict(headers or {})))
        return replies.pop(0)

    monkeypatch.setattr(relay, "relay_get", get)

    def direct(*a, **kw):
        raise AssertionError("Liquipedia was asked directly while the relay is on")

    monkeypatch.setattr(lpphotos.requests, "get", direct)
    return calls, replies


def test_a_lookup_goes_through_the_relay(via):
    calls, replies = via
    replies.append(answer(200, gzip.compress(json.dumps(BODY).encode())))
    lp = lpphotos.Liquipedia(sleep=lambda s: None)
    assert lp._api(action="query", titles="Boaster") == BODY
    url, headers = calls[0]
    assert url.startswith(lpphotos.API + "?") and "titles=Boaster" in url and "format=json" in url
    assert headers == {"Accept": "application/json"}


def test_liquipedia_refusing_through_the_relay_starts_the_pause(via):
    calls, replies = via
    replies.append(answer(429, b"Too many requests", {"x-relay-upstream": "liquipedia.net"}))
    lp = lpphotos.Liquipedia(sleep=lambda s: None)
    assert lp._api(action="query", titles="Boaster") == {}
    assert lpphotos.refused_pause_left() > 1700
    assert lp._api(action="query", titles="Derke") == {} and len(calls) == 1


def test_the_relay_refusing_never_starts_the_pause(via):
    calls, replies = via
    replies.append(answer(401, b"", {"x-relay-error": "missing or wrong x-relay-key"}))
    lp = lpphotos.Liquipedia(sleep=lambda s: None)
    assert lp._api(action="query", titles="Boaster") == {}
    assert lpphotos.refused_pause_left() == 0
    assert "relay refused (401)" in lp.errors[-1]


def test_without_the_relay_liquipedia_is_asked_directly_with_our_user_agent(monkeypatch):
    monkeypatch.delenv("RELAY_URL", raising=False)
    monkeypatch.delenv("RELAY_KEY", raising=False)
    seen = {}

    def get(url, headers=None, timeout=None):
        seen.update(url=url, headers=headers)
        return answer(200, json.dumps(BODY).encode())

    monkeypatch.setattr(lpphotos.requests, "get", get)
    assert lpphotos.Liquipedia(sleep=lambda s: None)._api(action="query", titles="Boaster") == BODY
    assert seen["headers"]["User-Agent"] == lpphotos.USER_AGENT


def test_every_liquipedia_request_in_the_process_shares_one_clock():
    t = {"now": 10.0}
    waits: list[float] = []

    def sleep(s):
        waits.append(s)
        t["now"] += s

    lpphotos.pace_shared(sleep, lambda: t["now"])
    t["now"] += 0.5
    lpphotos.pace_shared(sleep, lambda: t["now"])
    assert waits == [pytest.approx(lpphotos.PAUSE_S - 0.5)]


def test_a_photo_download_refused_by_liquipedia_pauses_lookups_too():
    lpphotos.note_refusal(403)
    assert lpphotos.refused_pause_left() > 1700
    lpphotos.clear_refused_pause()
    lpphotos.note_refusal(404)
    assert lpphotos.refused_pause_left() == 0
