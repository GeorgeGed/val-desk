"""The day's X bill across restarts, instances and every X reader (intake phase 9), and the 429 that says when its
window resets. news/xapi.py Ledger + merge_bill, desk/context.py Desk.sync_x_bill (cursors/xbill), the tick's sync
after every step and the day plan's around its read. HTTP mocked with X's own shapes; no test calls X.

The case behind it (19 Dec 2026): only the x lane's sweep loaded and stored the bill (cursors/x "xapi:billed"). The
clip views, the clip searches, a pasted link, a Reddit lead's linked post and the day plan billed in memory, kept
only if the same instance swept X again: a restart or the second instance in between lost them, and the next read
of those posts that day was billed a second time on the desk's meter."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
import requests

from desk import board
from desk import clips as desk_clips
from desk.context import Desk
from desk.store import CURSORS
from desk.tick import Tick
from news import x, xapi
from tests.news.conftest import FakeResponse, Recorder, fixture

NOW = datetime(2026, 12, 19, 16, 50, tzinfo=timezone.utc)
KEY = xapi.XApiKey("x-bearer-test-token-0123456789")
ENV = {"X_BEARER_TOKEN": "x-bearer-test-token-0123456789", "ANTHROPIC_API_KEY": "sk-ant-test-key-123456"}
CLIPS = fixture("xapi_clips.json")
NEWS = fixture("xapi_news.json")
VIEWED = ["2133877107461640260", "2133000000000000001"]


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    def offline(*a, **kw):
        raise AssertionError(f"a real request in a test: {a[:1]}")
    monkeypatch.setattr(requests, "get", offline)
    xapi.reset()
    monkeypatch.setattr(xapi, "_now", lambda: NOW)
    monkeypatch.setattr(x, "_sleep", lambda s: None)
    monkeypatch.setattr(desk_clips, "_sleep", lambda s: None)
    yield
    xapi.reset()


def views(monkeypatch):
    rec = Recorder(lambda call: FakeResponse(200, CLIPS["views"]))
    monkeypatch.setattr(requests, "get", rec)
    return rec


def restart():
    """A new instance: the module's memory is gone (usernames, bill, field names)."""
    xapi.reset()


def stored(desk: Desk) -> dict:
    return desk.store.get(CURSORS, xapi.BILL_DOC) or {}


# ── one bill for every instance ───────────────────────────────────────────────
def test_clip_views_are_billed_once_a_day_across_a_restart(monkeypatch):
    """16:28 and 16:50 on 19 Dec: the second views read of the same posts must cost nothing, restart or not."""
    desk = Desk.memory(ENV)
    views(monkeypatch)
    _, spend, _, _ = desk_clips.lookup(KEY, VIEWED)
    assert spend == [{"purpose": "clips_views", "usd": 0.005, "n": 1}]        # one of the two was returned
    desk.sync_x_bill(force=False)                                               # the clips step's sync
    assert stored(desk)["day"] == "2026-12-19" and stored(desk)["posts"] == 1
    restart()
    desk.sync_x_bill()                                                          # the next tick's start
    _, spend, _, _ = desk_clips.lookup(KEY, VIEWED)
    assert spend == [{"purpose": "clips_views", "usd": 0.0, "n": 1}]


def test_two_instances_merge_their_bills_in_one_doc(monkeypatch):
    desk = Desk.memory(ENV)
    xapi.LEDGER.charge(NOW, ["2133877107461640260", "2133000000000000001"], ["1013546742427402240"])
    desk.sync_x_bill()
    restart()                                                     # the other instance, which billed other posts
    xapi.LEDGER.charge(NOW, ["2133000000000000002"])
    assert xapi.merge_bill(None)["posts"] == 1                    # (what it alone knows)
    out = desk.sync_x_bill(force=False)
    assert out == {"day": "2026-12-19", "posts": 3, "users": 1, "usd": 0.025}
    doc = stored(desk)
    assert (doc["posts"], doc["users"], doc["usd"]) == (3, 1, 0.025) and doc["at"] == "2026-12-19T16:50:00Z"
    assert xapi.LEDGER.charge(NOW, ["2133877107461640260"]) == (0, 0, 0.0)  # the first instance's post: paid


def test_a_sync_writes_only_when_this_process_billed_something_new(monkeypatch):
    desk = Desk.memory(ENV)
    calls = []
    real = desk.store.mutate

    def counted(coll, doc_id, fn):
        calls.append(doc_id)
        return real(coll, doc_id, fn)
    monkeypatch.setattr(desk.store, "mutate", counted)
    desk.sync_x_bill(force=False)
    assert calls == []                                            # nothing billed, nothing asked
    desk.sync_x_bill()
    assert calls == ["xbill"] and stored(desk) == {}              # asked; nothing to write
    xapi.LEDGER.charge(NOW, ["2133000000000000002"])
    desk.sync_x_bill(force=False)
    desk.sync_x_bill(force=False)
    assert calls == ["xbill", "xbill"] and stored(desk)["posts"] == 1


def test_a_failed_sync_never_breaks_the_caller_and_is_tried_again(monkeypatch):
    desk = Desk.memory(ENV)
    xapi.LEDGER.charge(NOW, ["2133000000000000002"])

    def down(*a, **kw):
        raise RuntimeError("Firestore unavailable")
    real = desk.store.mutate
    monkeypatch.setattr(desk.store, "mutate", down)
    assert desk.sync_x_bill(force=False)["posts"] == 1
    monkeypatch.setattr(desk.store, "mutate", real)
    desk.sync_x_bill(force=False)
    assert stored(desk)["posts"] == 1


def test_a_new_utc_day_starts_the_bill_again_and_the_day_never_goes_back(monkeypatch):
    desk = Desk.memory(ENV)
    xapi.LEDGER.charge(NOW, ["2133000000000000002"])
    desk.sync_x_bill()
    midnight = datetime(2026, 12, 20, 0, 0, 5, tzinfo=timezone.utc)
    monkeypatch.setattr(xapi, "_now", lambda: midnight)
    assert xapi.LEDGER.spent(midnight) == 0.0
    assert desk.sync_x_bill() == {"day": "2026-12-20", "posts": 0, "users": 0, "usd": 0.0}
    assert stored(desk)["day"] == "2026-12-19"                    # yesterday's doc stays until today bills
    assert xapi.LEDGER.charge(midnight, ["2133000000000000002"]) == (1, 0, 0.005)   # X bills it again today
    xapi.LEDGER.load(f"2026-12-19|{xapi._b36(2133000000000000003)}|", NOW)           # a tick begun at 23:59
    assert xapi.LEDGER.day == "2026-12-20" and xapi.LEDGER.today()["posts"] == 1
    desk.sync_x_bill(force=False)
    assert stored(desk)["day"] == "2026-12-20" and stored(desk)["posts"] == 1


def test_the_deploy_day_carries_the_bill_cursors_x_kept_into_cursors_xbill(monkeypatch):
    """Phase 8 kept the bill in cursors/x "xapi:billed": the first sweep after the deploy reads it once, and the
    step's sync stores it in cursors/xbill; cursors/x keeps it no longer."""
    desk = Desk.memory(ENV)
    b36 = xapi._b36
    old = f"2026-12-19|{b36(2133877107461640260)},{b36(2133000000000000002)}|{b36(1013546742427402240)}"
    cursors = {xapi.STATE_BILLED: old, "x:rocketbullets": "1797600000"}
    xapi.restore(cursors, NOW)
    xapi.save(cursors)
    assert xapi.STATE_BILLED not in cursors and cursors["x:rocketbullets"] == "1797600000"
    desk.sync_x_bill(force=False)
    assert (stored(desk)["posts"], stored(desk)["users"]) == (2, 1)


# ── every X reader is kept ────────────────────────────────────────────────────
def test_every_tick_step_stores_what_it_billed(monkeypatch):
    desk = Desk.memory(ENV)
    tick = Tick(desk, NOW)
    tick.step("clips", lambda: xapi.LEDGER.charge(NOW, VIEWED))
    assert stored(desk)["posts"] == 2
    tick.step("photos", lambda: None)
    assert stored(desk)["posts"] == 2


def test_a_tick_reads_the_bill_of_every_instance_before_its_first_x_read(monkeypatch):
    desk = Desk.memory(ENV)
    xapi.LEDGER.charge(NOW, VIEWED)
    desk.sync_x_bill()
    restart()
    seen = []
    monkeypatch.setattr(Tick, "process_queue", lambda self: seen.append(xapi.LEDGER.today()["posts"]))
    for name in ("results", "stats", "intake", "birthdays", "triage", "draft_ready", "retry_photos", "sweep_old",
                 "cards", "photofetch", "prune"):
        monkeypatch.setattr(Tick, name, lambda self: None)
    monkeypatch.setattr(desk_clips, "run", lambda tick: None)
    Tick(desk, NOW).run()
    assert seen == [2]                                            # a pasted link (the queue) is checked against it


def test_the_day_plan_keeps_what_it_billed_for_every_instance(monkeypatch):
    desk = Desk.memory(ENV)
    page = {"data": [{"id": "2133950011112223334", "text": "FUT just took the map off Aurora 👀",
                      "created_at": "2026-12-19T15:00:00.000Z", "public_metrics": {"impression_count": 1}}],
            "meta": {"result_count": 1}}
    monkeypatch.setattr(requests, "get", Recorder(lambda call: FakeResponse(200, page)))
    assert [p["text"] for p in board.dayplan(desk)["posts"]] == ["FUT just took the map off Aurora 👀"]
    assert stored(desk)["posts"] == 1


# ── a 429 that says when its window resets ────────────────────────────────────
def rate_limited(reset_in: float | None, **headers: str) -> FakeResponse:
    """X's 429: its own body and the x-rate-limit-* headers it sends on every answer."""
    h = {"x-rate-limit-limit": "450", "x-rate-limit-remaining": "0", **headers}
    if reset_in is not None:
        h["x-rate-limit-reset"] = str(int(NOW.timestamp() + reset_in))
    return FakeResponse(429, {"title": "Too Many Requests", "detail": "Too Many Requests", "type": "about:blank",
                              "status": 429}, headers=h)


def test_a_reset_within_seconds_is_waited_for_and_the_read_tried_again(monkeypatch):
    slept = []
    monkeypatch.setattr(x, "_sleep", lambda s: slept.append(s))
    answers = [rate_limited(5), FakeResponse(200, CLIPS["views"])]
    monkeypatch.setattr(requests, "get", Recorder(lambda call: answers.pop(0)))
    got, spend, errors, complete = desk_clips.lookup(KEY, VIEWED)
    assert slept == [6.0] and errors == [] and complete                      # 5 s, and a second to spare
    assert got == {"2133877107461640260": {"views": 96402, "likes": 5210, "reposts": 702}}


def test_a_reset_minutes_away_stops_the_sweep_at_once_with_every_watermark_kept(monkeypatch):
    slept = []
    monkeypatch.setattr(x, "_sleep", lambda s: slept.append(s))
    rec = Recorder(lambda call: rate_limited(14 * 60))
    monkeypatch.setattr(requests, "get", rec)
    src = [{"key": "x:RocketBullets", "kind": "x", "handle": "RocketBullets", "tier": "trusted_report",
            "priority": "fast"}]
    cur = {"x:rocketbullets": "1797697000"}
    out = x.collect_x(KEY, src, full=False, now=NOW, cursors=cur, settle_s=0)
    assert len(rec.calls) == 1 and slept == []
    assert out["errors"][0]["error"] == ("X API HTTP 429 Too Many Requests Too Many Requests (resets at 17:04 UTC); "
                                         "the X sweep stops here and the next one reads the gap")
    assert out["cursors"]["x:rocketbullets"] == "1797697000"


@pytest.mark.parametrize("answer, wait", [
    (rate_limited(-3), 1.0),                                                   # the reset has passed: a second
    (rate_limited(600, **{"Retry-After": "2"}), 2.0),                          # Retry-After says sooner
    (rate_limited(None, **{"X-Rate-Limit-Reset": str(int(NOW.timestamp()) + 4)}), 5.0),   # any case
    (rate_limited(None), 1.0),                                                 # nothing said: 1, 2, 4 s
])
def test_what_a_429_says_decides_the_wait(monkeypatch, answer, wait):
    slept = []
    monkeypatch.setattr(x, "_sleep", lambda s: slept.append(s))
    answers = [answer, FakeResponse(200, CLIPS["views"])]
    monkeypatch.setattr(requests, "get", Recorder(lambda call: answers.pop(0)))
    _, _, errors, _ = desk_clips.lookup(KEY, VIEWED)
    assert slept == [wait] and errors == []


def test_three_quick_resets_in_a_row_are_the_most_it_waits(monkeypatch):
    slept = []
    monkeypatch.setattr(x, "_sleep", lambda s: slept.append(s))
    rec = Recorder(lambda call: rate_limited(2))
    monkeypatch.setattr(requests, "get", rec)
    _, _, errors, complete = desk_clips.lookup(KEY, VIEWED)
    assert slept == [3.0, 3.0, 3.0] and len(rec.calls) == 4 and not complete
    assert errors[0]["error"].startswith("views lookup: X API HTTP 429 Too Many Requests")
    assert (NOW + timedelta(seconds=2)).strftime("%H:%M") in errors[0]["error"]
