"""The X spend guard (intake phase 9): once X's bill for the UTC day reaches Settings xDailyCapUsd (default $8), X
reads stop for the rest of the day, every X lane says so, and reads resume at 00:00 UTC. Claude's lanes run on.
news/xapi.py paused, Desk.x_key's cap, news/x.py, desk/clips.py, the day plan. No test calls X."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
import requests

from desk import board
from desk import clips as desk_clips
from desk import settings as desk_settings
from desk.context import Desk
from desk.store import CACHE, CURSORS
from desk.tick import Tick
from news import x, xapi
from tests.news.conftest import FakeResponse, Recorder, fixture

NOW = datetime(2026, 12, 19, 21, 0, tzinfo=timezone.utc)
ENV = {"X_BEARER_TOKEN": "x-bearer-test-token-0123456789", "ANTHROPIC_API_KEY": "sk-ant-test-key-123456"}
NEWS = fixture("xapi_news.json")
SENTENCE = ("X reads paused: X's bill today (UTC) is $8.02, at the xDailyCapUsd cap of $8.00; X reads resume at "
            "00:00 UTC")
SOURCES = [{"key": "x:RocketBullets", "kind": "x", "handle": "RocketBullets", "tier": "trusted_report",
            "priority": "fast"},
           {"key": "x:vctpacific", "kind": "x", "handle": "vctpacific", "tier": "official", "priority": "fast"}]


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    def offline(*a, **kw):
        raise AssertionError(f"a real request in a test: {a[:1]}")
    monkeypatch.setattr(requests, "get", offline)          # a paused read never gets this far
    xapi.reset()
    monkeypatch.setattr(xapi, "_now", lambda: NOW)
    monkeypatch.setattr(x, "_sleep", lambda s: None)
    yield
    xapi.reset()


def bill(usd_posts: int, users: int = 0) -> None:
    """Today's bill: usd_posts posts ($0.005 each) and users ($0.010 each)."""
    xapi.LEDGER.charge(NOW, [str(2133000000000000000 + i) for i in range(usd_posts)],
                       [str(1000000000 + i) for i in range(users)])


def capped(cap: float = 8.0) -> xapi.XApiKey:
    return xapi.XApiKey("x-bearer-test-token-0123456789", cap_usd=cap)


# ── the rule ──────────────────────────────────────────────────────────────────
def test_reads_pause_at_the_cap_and_resume_at_midnight_utc():
    bill(1594, 3)                                                  # $7.97 + $0.03 = $8.00
    assert xapi.LEDGER.spent(NOW) == 8.0
    assert xapi.paused(8.0).startswith("X reads paused: X's bill today (UTC) is $8.00")
    assert xapi.paused(8.5) == "" and xapi.paused(None) == "" and xapi.paused("eight") == ""
    bill(1598, 3)
    assert xapi.paused(8.0) == SENTENCE
    assert xapi.paused(8.0, datetime(2026, 12, 20, 0, 0, 1, tzinfo=timezone.utc)) == ""   # a new UTC day: $0
    assert xapi.paused(0) != ""                                    # 0 stops X reads


def test_a_paused_read_asks_x_nothing(monkeypatch):
    bill(1598, 3)
    status, body, err = xapi.get("tweets", "token", {"tweet_ids": "1"}, 5, cap_usd=8.0)
    assert (status, body, err) == (402, None, SENTENCE)
    rec = Recorder(lambda call: FakeResponse(200, {"data": []}))
    monkeypatch.setattr(requests, "get", rec)
    assert xapi.get("tweets", "token", {"tweet_ids": "1"}, 5, cap_usd=9.0)[0] == 200 and len(rec.calls) == 1


def test_the_desks_x_key_carries_the_setting():
    desk = Desk.memory(ENV)
    assert desk.x_key().cap_usd == 8.0 == desk_settings.DESK_DEFAULTS["xDailyCapUsd"]
    desk_settings.save(desk.store, {"xDailyCapUsd": 5})
    assert desk.x_key().cap_usd == 5.0 and desk.x_key({"xProvider": "xapi"}).cap_usd == xapi.DAILY_CAP_USD
    assert desk_settings.clean_value("xDailyCapUsd", 7.5) == (7.5, None)
    assert desk_settings.clean_value("xDailyCapUsd", 51)[1] == "xDailyCapUsd must be between 0 and 50."


# ── the lanes ─────────────────────────────────────────────────────────────────
def test_the_sweep_does_not_start_when_paused_and_keeps_every_watermark():
    bill(1598, 3)
    cur = {"x:rocketbullets": "1797699000", "x:vctpacific": "1797698000"}
    out = x.collect_x(capped(), SOURCES, full=False, now=NOW, cursors=cur, settle_s=0)
    assert out["note"] == SENTENCE + "." and out["errors"] == [] and out["stats"] == [] and out["items"] == []
    assert out["cursors"] == cur and out["spend"] == []


def test_a_sweep_that_reaches_the_cap_stops_there_with_the_guards_own_sentence(monkeypatch):
    def route(call):
        if call["url"] == xapi.USERS_URL:
            return FakeResponse(200, NEWS["users_official"])
        return FakeResponse(200, NEWS["official_page"])
    rec = Recorder(route)
    monkeypatch.setattr(requests, "get", rec)
    out = x.collect_x(capped(0.01), SOURCES, full=False, now=NOW, cursors={"x:rocketbullets": "1797699000"},
                      settle_s=0)
    assert [c["url"] for c in rec.calls].count(xapi.SEARCH_URL) == 1      # the officials' page, then no more
    stop = out["errors"][0]["error"]
    assert stop.startswith("X reads paused: X's bill today (UTC) is $") and stop.endswith("resume at 00:00 UTC")
    assert "X lane off" not in stop and out["cursors"]["x:rocketbullets"] == "1797699000"


def test_the_x_lane_note_says_reads_are_paused(monkeypatch):
    desk = Desk.memory(ENV)
    bill(1598, 3)
    desk.store.set(CURSORS, "x", {"cursors": {"x:rocketbullets": "1797699000"}, "at": "2026-12-19T20:58:00Z"})
    monkeypatch.setattr(Tick, "_read_source", lambda self, kind, recs, cur: {})
    tick = Tick(desk, NOW)
    tick.intake()
    lane = "x_full" if tick.summary["full"] else "x_fast"
    assert tick.lanes[lane] == SENTENCE + "."
    assert desk.store.get(CURSORS, "x")["cursors"]["x:rocketbullets"] == "1797699000"
    assert not tick.meter.over()                                   # Claude's lanes: capUsd is untouched


def test_the_clips_lane_and_its_views_say_reads_are_paused(monkeypatch):
    desk = Desk.memory(ENV)
    bill(1598, 3)
    searched = []
    monkeypatch.setattr(desk_clips, "search", lambda *a, **kw: searched.append(a) or (200, {"tweets": []}, ""))
    tick = Tick(desk, NOW)
    desk_clips.run(tick)
    assert tick.lanes["clips"] == tick.lanes["clips_views"] == SENTENCE + "." and searched == []


def test_a_pasted_link_says_why_it_was_not_read():
    bill(1598, 3)
    item, spend, errors = x.fetch_tweet(capped(), "https://x.com/erafps/status/2133721410388607009")
    assert item is None and spend == [] and errors == [{"source": "x", "error": SENTENCE}]


def test_the_day_plan_keeps_its_posts_while_paused():
    desk = Desk.memory(ENV)
    posts = [{"at": "2026-12-19T15:00:00.000Z", "text": "FUT just took the map off Aurora 👀", "extra": False}]
    desk.store.set(CACHE, board.DAYPLAN_DOC, {"at": "2026-12-19T19:00:00Z", "posts": posts})
    bill(1598, 3)
    assert board.dayplan(desk)["posts"] == posts                    # no X call (requests.get would raise)
    assert desk.store.get(CACHE, board.DAYPLAN_DOC)["posts"] == posts
