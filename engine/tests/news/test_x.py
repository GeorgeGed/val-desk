"""x.py: twitterapi.io intake (NEWS-PORT §1-§2), HTTP mocked."""
from __future__ import annotations

import re
from datetime import datetime, timezone

import requests

from news import x
from tests.news.conftest import FakeResponse, Recorder, fixture

NOW = datetime(2026, 9, 10, 14, 0, 0, tzinfo=timezone.utc)
SOURCES = [
    {"key": "x:RocketBullets", "kind": "x", "handle": "RocketBullets", "tier": "trusted_report", "on": True},
    {"key": "x:LionEsportsGG", "kind": "x", "handle": "LionEsportsGG", "tier": "trusted_report", "on": True},
    {"key": "x:ValorINTEL", "kind": "x", "handle": "ValorINTEL", "tier": "signal", "on": True},
    {"key": "x:vctpacific", "kind": "x", "handle": "vctpacific", "tier": "official", "on": True},
    {"key": "x:valohabercisi", "kind": "x", "handle": "valohabercisi", "tier": "trusted_report", "on": True},
    {"key": "x:AkamaruVal", "kind": "x", "handle": "AkamaruVal", "tier": "trusted_report", "on": True},
    {"key": "rss:vlr", "kind": "rss", "handle": "VLR.gg", "url": "https://www.vlr.gg/rss", "tier": "trusted_report"},
]


def _quiet(monkeypatch):
    monkeypatch.setattr(x, "_sleep", lambda s: None)
    monkeypatch.setattr(x, "_wall", lambda: 30.0)


def test_seed_sources_pack_into_one_fast_query_and_ten_full_queries(seed_sources):
    fast = x.fast_sources(seed_sources)
    assert len(fast) == 23
    assert {s["handle"].lower() for s in fast} == {h.lower() for h in x.FAST_HANDLES}
    fast_q = x.pack_handles([s["handle"] for s in fast])
    assert len(fast_q) == 1
    assert len(x.build_query(fast_q[0], 1789999999)) == 455
    every = [s for s in x._x_sources(seed_sources)]
    assert len(every) == 264
    full_q = x.pack_handles([s["handle"] for s in every])
    assert len(full_q) == 10
    assert all(len(x.build_query(q, 1789999999)) <= x.MAX_QUERY_CHARS for q in full_q)
    assert sum(len(q) for q in full_q) == 264


def test_core_shaped_rows_with_normal_priority_still_get_the_fast_set(seed_sources):
    # The core stamps priority "normal" on every row; the fast set must not empty out.
    core = [{**r, "key": r["id"], "kind": r["lane"], "priority": "normal", "on": True} for r in seed_sources]
    assert len(x.fast_sources(core)) == 23
    marked = [dict(r, priority="fast") if r["handle"] == "RocketBullets" else r for r in core]
    assert [s["handle"] for s in x.fast_sources(marked)] == ["RocketBullets"]


def test_query_shape_and_watermark():
    assert x.build_query(["a", "b"], 1757500000) == "(from:a OR from:b) since_time:1757500000"
    assert x.build_query(["a"], 1757500000, 1757503600) == "(from:a) since_time:1757500000 until_time:1757503600"
    now_s = int(NOW.timestamp())
    # no watermark (a new source, the first run): the last 24 h
    assert x.since_for(["a"], {}, now_s) == now_s - 24 * 3600
    # watermark minus 180 s
    assert x.since_for(["a", "B"], {"x:a": str(now_s - 300), "x:b": str(now_s - 600)}, now_s) == now_s - 780
    # after a 2 h gap the query reaches back to the last good read (beta 1 floored this at 30 min and lost 1.5 h)
    assert x.since_for(["a"], {"x:a": str(now_s - 7200)}, now_s) == now_s - 7200 - 180
    # ... but never further than 24 h
    assert x.since_for(["a"], {"x:a": str(now_s - 3 * 86400)}, now_s) == now_s - 24 * 3600
    # a backfill or the safety sweep reads the whole window, watermarks or not
    assert x.since_for(["a"], {"x:a": str(now_s - 300)}, now_s, 18 * 3600) == now_s - 18 * 3600
    assert x.since_for(["a"], {"x:a": str(now_s - 300)}, now_s, 60) == now_s - 480    # short lookbacks: watermarks
    # 5 pages for the normal window, 20 when catching up
    assert x.pages_for(now_s - 780, now_s) == 5
    assert x.pages_for(now_s - 7380, now_s) == 20


def test_normalize_real_search_page():
    page = fixture("x_search_page.json")
    rows = x.normalize_x([page], SOURCES)
    keys = [r["key"] for r in rows]
    # the retweet (AkamaruVal) and the reply from a non-official source are dropped
    assert "x:2097915976407040297" not in keys
    assert "x:2097904499377516840" not in keys
    assert keys[0] == "x:2098021935309365510"
    quote = rows[0]
    assert "\n\nQuoting @aardabayram on 2026-09-10 (https://x.com/aardabayram/status/2097990815918219302): " in quote["text"]
    assert quote["quoted"]["author"] == "aardabayram"
    assert quote["media"] == ["https://pbs.twimg.com/media/HR2r1H5aQAAbbBx.jpg?name=large"]
    assert quote["posted_at"] == "2026-09-10T12:13:03.000Z"
    assert quote["source_key"] == "x:RocketBullets"
    lion = next(r for r in rows if r["author"] == "LionEsportsGG")
    assert lion["media"] == [] and lion["url"] == "https://x.com/LionEsportsGG/status/2097915799805501757"
    thumb = next(r for r in rows if r["key"] == "x:2097904392129192290")
    # ?name=large only on /media/ URLs
    assert thumb["media"][0].startswith("https://pbs.twimg.com/amplify_video_thumb/") and "?name=" not in thumb["media"][0]
    selfq = next(r for r in rows if r["author"] == "valohabercisi")
    assert "Quoting @valohabercisi on 2026-09-02" in selfq["text"]


def test_replies_kept_for_official_accounts_only():
    tweets = [
        {"id": "10", "text": "Sentinels sign X", "author": {"userName": "RocketBullets"}, "createdAt": "Sun Sep 13 14:26:46 +0000 2026"},
        {"id": "11", "text": "RT @someone: hi", "author": {"userName": "RocketBullets"}},
        {"id": "12", "text": "reply", "isReply": True, "author": {"userName": "RocketBullets"}},
        {"id": "13", "text": "hi", "author": {"userName": "stranger"}},
        {"id": "14", "text": "Look at this", "quoted_tweet": {"text": "FNATIC part ways with Boaster", "author": {"userName": "FNATIC"}}, "author": {"userName": "RocketBullets"}},
        {"id": "15", "text": "official reply", "isReply": True, "author": {"userName": "vctpacific"}},
    ]
    rows = x.normalize_x([{"tweets": tweets}], SOURCES)
    assert [r["key"] for r in rows] == ["x:10", "x:14", "x:15"]
    assert "Quoting @FNATIC: FNATIC part ways with Boaster" in rows[1]["text"]
    assert rows[0]["posted_at"] == "2026-09-13T14:26:46.000Z"


def test_collect_fast_sweep_paginates_charges_and_moves_watermarks(monkeypatch):
    _quiet(monkeypatch)
    page = fixture("x_search_page.json")

    def handler(call):
        assert call["url"] == x.SEARCH_URL
        assert call["headers"]["X-API-Key"] == "tk"
        assert call["params"]["queryType"] == "Latest"
        if call["params"]["cursor"] == "":
            return FakeResponse(200, {"tweets": page["tweets"][:4], "has_next_page": True, "next_cursor": "c2"})
        return FakeResponse(200, {"tweets": page["tweets"][4:], "has_next_page": False, "next_cursor": ""})

    rec = Recorder(handler)
    monkeypatch.setattr(requests, "get", rec)
    srcs = [dict(s, priority="fast") if s["kind"] == "x" else s for s in SOURCES]
    out = x.collect_x("tk", srcs, full=False, now=NOW, cursors={}, settle_s=0)
    assert len(rec.calls) == 2
    q = rec.calls[0]["params"]["query"]
    assert q.startswith("(from:AkamaruVal OR from:LionEsportsGG OR from:RocketBullets") and q.endswith(
        f"since_time:{int(NOW.timestamp()) - 24 * 3600}"), "a first read covers the last 24 h"
    assert len(out["items"]) == 6
    assert out["spend"] == [{"purpose": "x", "usd": round((2 + 8) * 0.00015, 6), "n": 2}]
    assert out["cursors"]["x:rocketbullets"] == str(int(NOW.timestamp()))
    assert all(s["ok"] for s in out["stats"]) and len(out["stats"]) == 6
    assert out["errors"] == []


class _FakeClock:
    """A monotonic clock that only the desk's own sleeps move (each answer can add its own latency)."""

    def __init__(self, monkeypatch, t: float = 1000.0):
        self.t = t
        self.slept: list[float] = []
        monkeypatch.setattr(x, "_clock", lambda: self.t)
        monkeypatch.setattr(x, "_sleep", self.sleep)
        monkeypatch.setattr(x, "_pace_sleep", lambda s: setattr(self, "t", self.t + s))
        monkeypatch.setattr(x, "_last_request", {"at": float("-inf")})
        monkeypatch.setattr(x, "_wall", lambda: 30.0)

    def sleep(self, s: float) -> None:
        self.slept.append(round(s, 2))
        self.t += s


def test_collect_retries_503_later_in_halves_then_one_by_one_then_reports(monkeypatch):
    """Round 3: a 503 costs no wait in place. The query is tried again 3 s later, then in halves 6 s later, then its
    fast-tier handles one by one 12 s later; only then do they keep their watermarks for the next sweep."""
    clock = _FakeClock(monkeypatch)
    rec = Recorder(lambda call: FakeResponse(503, None, text="unavailable"))
    monkeypatch.setattr(requests, "get", rec)
    out = x.collect_x("tk", SOURCES, full=True, now=NOW, cursors={"x:rocketbullets": "123"}, settle_s=0)
    queries = [c["params"]["query"] for c in rec.calls]
    assert len(queries) == 1 + 1 + 2 + 6, "the pack twice, its two halves, then the six fast handles one by one"
    assert queries[0] == queries[1] and queries[2].count("from:") == 3 and queries[3].count("from:") == 3
    assert all(q.count("from:") == 1 for q in queries[4:])
    assert clock.slept == [3.0, 6.0, 12.0]
    assert out["spend"] == [] and out["items"] == []
    assert len(out["errors"]) == 6 and all(e["error"].startswith("HTTP 503") for e in out["errors"])
    assert "@AkamaruVal keeps its watermark; the next sweep reads the gap" in out["errors"][0]["error"]
    assert out["cursors"] == {"x:rocketbullets": "123"}, "a failed read leaves the watermark alone"
    assert not any(s["ok"] for s in out["stats"])
    assert out["retries"] == 4 and out["recovered"] == 0, "the pack twice and each half once went back in the queue"


def test_a_503_that_clears_on_the_retry_reports_nothing(monkeypatch):
    clock = _FakeClock(monkeypatch)
    answers = [FakeResponse(503, None, text="This search couldn't be completed right now."),
               FakeResponse(200, {"tweets": [_tweet(7, "RocketBullets", int(NOW.timestamp()) - 60)],
                                  "has_next_page": False})]
    rec = Recorder(lambda call: answers.pop(0) if answers else FakeResponse(200, {"tweets": [], "has_next_page": False}))
    monkeypatch.setattr(requests, "get", rec)
    srcs = [dict(s, priority="fast") if s["kind"] == "x" else s for s in SOURCES]
    out = x.collect_x("tk", srcs, full=False, now=NOW, cursors={}, settle_s=0)
    assert len(rec.calls) == 2 and clock.slept == [3.0]
    assert out["errors"] == [] and [i["key"] for i in out["items"]] == ["x:7"]
    assert out["retries"] == 1 and out["recovered"] == 1
    assert all(s["ok"] for s in out["stats"])


def test_a_failing_query_waits_at_the_back_while_the_others_run(monkeypatch):
    clock = _FakeClock(monkeypatch)
    srcs = _many()
    handles = [s["handle"] for s in srcs if s["kind"] == "x"]
    now_s = int(NOW.timestamp())
    marks = {f"x:{h.lower()}": str(now_s - 600) for h in handles}
    packs = x.sweep_packs(x._x_sources(srcs), marks, full=True)
    assert len(packs) >= 3
    failed_once = []

    def answer(call):
        q = call["params"]["query"]
        clock.t += 1.5                              # each answer takes 1.5 s
        if f"from:{packs[1][0]} " in q and not failed_once:
            failed_once.append(q)
            return FakeResponse(503, None, text="unavailable")
        return _posted(call)

    rec = Recorder(answer)
    monkeypatch.setattr(requests, "get", rec)
    out = x.collect_x("tk", srcs, full=True, now=NOW, cursors=marks, settle_s=0)
    order = [c["params"]["query"] for c in rec.calls]
    assert order[1] == failed_once[0] and order[-1] == failed_once[0], "tried again after the other queries"
    assert clock.slept == [], "the other queries took longer than the 3 s wait"
    assert out["errors"] == [] and all(out["cursors"][f"x:{h.lower()}"] == str(now_s) for h in handles)


def test_the_sweep_s_time_counts_its_settle(monkeypatch):
    """Board analysis, 18 Dec: the tick gives the sweep its time (desk/tick.py X_SWEEP_END_S), so the settle before
    the first read is inside it, and the queries left wait for the next sweep with their watermarks."""
    clock = _FakeClock(monkeypatch)
    monkeypatch.setattr(x, "_wall", lambda: 61.0)            # the tick starts at :01, the settle waits 11 s

    def answer(call):
        clock.t += 4.0
        return _posted(call)

    rec = Recorder(answer)
    monkeypatch.setattr(requests, "get", rec)
    srcs = _many()
    out = x.collect_x("tk", srcs, full=True, now=NOW, cursors={}, budget_s=20.0)
    assert clock.slept == [11.0] and len(x.sweep_packs(x._x_sources(srcs), {}, full=True)) == 5
    assert len(rec.calls) == 3, "11 s of settle, then reads until the 20 s were used"
    assert out["errors"] == [{"source": "x", "error": "X sweep stopped after 20 s; 2 queries left for the next tick"}]
    assert sum(1 for s in out["stats"] if not s["ok"]) == sum(len(p) for p in x.sweep_packs(x._x_sources(srcs), {},
                                                                                          full=True)[3:])


def test_retries_stop_a_while_after_the_last_first_read(monkeypatch):
    """18 Dec, 19:14: a fast sweep whose packs and halves failed read its handles one by one, a 169 s tick. The
    retries now get SWEEP_RETRY_TAIL_S after the first reads; the handles not reached keep their watermarks."""
    clock = _FakeClock(monkeypatch)

    def answer(call):
        clock.t += 4.0                                       # a slow, failing API
        return FakeResponse(503, None, text="This search couldn't be completed right now.")

    rec = Recorder(answer)
    monkeypatch.setattr(requests, "get", rec)
    srcs = [dict(s, priority="fast") if s["kind"] == "x" else s for s in SOURCES]
    out = x.collect_x("tk", srcs, full=False, now=NOW, cursors={"x:rocketbullets": "123"}, settle_s=0)
    sizes = [c["params"]["query"].count("from:") for c in rec.calls]
    assert sizes == [6, 6, 3, 3, 1], "the pack twice, its halves, then one handle before the 30 s were up"
    assert clock.t <= 1000 + 4 + x.SWEEP_RETRY_TAIL_S + 4, "the last first read, the tail, one read in flight"
    assert len(out["errors"]) == 6 and all("keeps its watermark" in e["error"] for e in out["errors"])
    assert out["cursors"] == {"x:rocketbullets": "123"} and not any(s["ok"] for s in out["stats"])


def test_a_read_still_paging_when_the_time_is_up_stops_and_queues_the_rest(monkeypatch):
    clock = _FakeClock(monkeypatch)
    now_s = int(NOW.timestamp())

    def answer(call):
        clock.t += 10.0
        n = len(rec.calls)
        return FakeResponse(200, {"tweets": [_tweet(100 + n, "RocketBullets", now_s - 3600 * n)],
                                  "has_next_page": True, "next_cursor": f"c{n}"})

    rec = Recorder(answer)
    monkeypatch.setattr(requests, "get", rec)
    srcs = [dict(s, priority="fast") if s["kind"] == "x" else s for s in SOURCES]
    out = x.collect_x("tk", srcs, full=False, now=NOW, cursors={}, settle_s=0, budget_s=25.0)
    assert len(rec.calls) == 3, "a 24 h first read may take 20 pages; it stops at the first page past the end"
    assert [e["error"] for e in out["errors"]] == ["the sweep's time ran out after 3 pages; the older posts in the "
                                                   "window are queued and read on the next full sweeps"]
    assert out["cursors"]["x:rocketbullets"] == str(now_s)
    assert out["cursors"]["xhole:rocketbullets"].startswith(f"{now_s - 24 * 3600}:{now_s - 3 * 3600}:")


def test_a_full_sweep_reads_the_fast_tier_first_then_the_stalest(monkeypatch):
    now_s = int(NOW.timestamp())
    srcs = _many(70)
    chosen = x._x_sources(srcs)
    marks = {f"x:{s['handle'].lower()}": str(now_s - 300) for s in chosen}
    marks["x:handle_number_069"] = str(now_s - 5000)        # behind: read before the others
    del marks["x:handle_number_068"]                         # never read: first of all
    packs = x.sweep_packs(chosen, marks, full=True)
    assert packs[0] == ["AkamaruVal", "LionEsportsGG", "RocketBullets", "valohabercisi", "ValorINTEL", "vctpacific"]
    assert packs[1][:3] == ["handle_number_068", "handle_number_069", "handle_number_000"]
    assert all(len(x.build_query(p, now_s)) <= x.MAX_QUERY_CHARS for p in packs)
    assert sorted(h for p in packs for h in p) == sorted(s["handle"] for s in chosen)
    assert x.sweep_packs(chosen, marks, full=False) == x.pack_handles([s["handle"] for s in chosen])


def test_collect_402_turns_the_lane_off(monkeypatch):
    _quiet(monkeypatch)
    rec = Recorder(lambda call: FakeResponse(402, {"error": "Credits is not enough"}))
    monkeypatch.setattr(requests, "get", rec)
    many = SOURCES + [{"key": f"x:h{i}", "kind": "x", "handle": f"handle_number_{i:03d}", "tier": "signal"} for i in range(60)]
    out = x.collect_x("tk", many, full=True, now=NOW, cursors={}, settle_s=0)
    assert len(rec.calls) == 1, "a 402 is never retried and stops the sweep"
    assert out["errors"] == [{"source": "x", "error": "402 Credits is not enough — X lane off"}]
    assert out["spend"] == []


def test_collect_page_cap_and_key_never_in_errors(monkeypatch):
    _quiet(monkeypatch)
    rec = Recorder(lambda call: FakeResponse(200, {"tweets": [], "has_next_page": True, "next_cursor": "more"}))
    monkeypatch.setattr(requests, "get", rec)
    now_s = int(NOW.timestamp())
    marks = {f"x:{s['handle'].lower()}": str(now_s - 600) for s in SOURCES if s["kind"] == "x"}
    out = x.collect_x("tk", SOURCES, full=True, now=NOW, cursors=marks, settle_s=0)
    assert len(rec.calls) == 5, "the normal 13 min window reads at most 5 pages"
    assert "page cap hit" in out["errors"][0]["error"]
    assert out["cursors"]["xhole:rocketbullets"] == f"{now_s - 780}:{now_s}:0", "the unread stretch is queued"

    def boom(call):
        return requests.ConnectionError("HTTPSConnectionPool: failed with key secret-key-123")

    monkeypatch.setattr(requests, "get", Recorder(boom))
    out = x.collect_x("secret-key-123", SOURCES, full=True, now=NOW, cursors={}, settle_s=0)
    assert out["errors"] and all("secret-key-123" not in e["error"] for e in out["errors"])


def _tweet(tid: int, author: str, ts: int) -> dict:
    when = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%a %b %d %H:%M:%S +0000 %Y")
    return {"type": "tweet", "id": str(tid), "url": f"https://x.com/{author}/status/{tid}", "text": f"post {tid}",
            "createdAt": when, "author": {"userName": author}}


def _posted(call: dict, ts: int | None = None) -> FakeResponse:
    """A search answer holding one post by the query's first handle (an empty answer only holds watermarks back)."""
    handle = re.search(r"from:(\w+)", call["params"]["query"]).group(1)
    tid = abs(hash(call["params"]["query"])) % 10 ** 9
    when = ts if ts is not None else int(NOW.timestamp()) - 60
    return FakeResponse(200, {"tweets": [_tweet(tid, handle, when)], "has_next_page": False})


def test_gap_catch_up_reads_back_to_the_watermark_with_more_pages(monkeypatch):
    """Beta 1 lost everything a 2 h outage hid: the query floor was now - 30 min."""
    _quiet(monkeypatch)
    now_s = int(NOW.timestamp())
    queries = []

    def handler(call):
        queries.append(call["params"]["query"])
        return FakeResponse(200, {"tweets": [_tweet(1, "RocketBullets", now_s - 6000)], "has_next_page": False})

    monkeypatch.setattr(requests, "get", Recorder(handler))
    srcs = [dict(s, priority="fast") if s["kind"] == "x" else s for s in SOURCES]
    marks = {f"x:{s['handle'].lower()}": str(now_s - 7200) for s in SOURCES if s["kind"] == "x"}
    out = x.collect_x("tk", srcs, full=False, now=NOW, cursors=marks, settle_s=0)
    assert queries[0].endswith(f"since_time:{now_s - 7200 - 180}")
    assert [i["key"] for i in out["items"]] == ["x:1"], "a post from 100 min ago is read after the gap"
    assert out["cursors"]["x:rocketbullets"] == str(now_s)


def test_capped_catch_up_is_finished_by_the_next_full_sweep(monkeypatch):
    _quiet(monkeypatch)
    now_s = int(NOW.timestamp())
    seen = []

    def first(call):
        seen.append(call["params"]["query"])
        n = len(seen)
        return FakeResponse(200, {"tweets": [_tweet(100 + n, "RocketBullets", now_s - 60 * n)],
                                  "has_next_page": True, "next_cursor": f"c{n}"})

    monkeypatch.setattr(requests, "get", Recorder(first))
    srcs = [s for s in SOURCES if s["handle"] in ("RocketBullets", "VLR.gg")]
    out = x.collect_x("tk", srcs, full=True, now=NOW, cursors={"x:rocketbullets": str(now_s - 5 * 3600)}, settle_s=0)
    assert len(seen) == 20, "a 5 h catch-up reads 20 pages"
    hole = out["cursors"]["xhole:rocketbullets"]
    assert hole == f"{now_s - 5 * 3600 - 180}:{now_s - 60 * 20}:0"
    seen.clear()
    later = NOW.replace(minute=10)

    def second(call):
        seen.append(call["params"]["query"])
        if "until_time" in call["params"]["query"]:
            return FakeResponse(200, {"tweets": [_tweet(900, "RocketBullets", now_s - 4 * 3600)], "has_next_page": False})
        return FakeResponse(200, {"tweets": [], "has_next_page": False})

    monkeypatch.setattr(requests, "get", Recorder(second))
    out2 = x.collect_x("tk", srcs, full=True, now=later, cursors=out["cursors"], settle_s=0)
    assert any(q.endswith(f"since_time:{now_s - 5 * 3600 - 180} until_time:{now_s - 1200 + 1}") for q in seen)
    assert "xhole:rocketbullets" not in out2["cursors"], "a finished re-read clears the stretch"
    assert [i["key"] for i in out2["items"]] == ["x:900"]


def test_a_stretch_that_never_finishes_is_given_up_loudly(monkeypatch):
    _quiet(monkeypatch)
    now_s = int(NOW.timestamp())
    monkeypatch.setattr(requests, "get", Recorder(lambda call: FakeResponse(200, {"tweets": [], "has_next_page": True,
                                                                                   "next_cursor": "more"})))
    srcs = [s for s in SOURCES if s["handle"] == "RocketBullets"]
    cur = {"x:rocketbullets": str(now_s), "xhole:rocketbullets": f"{now_s - 3600}:{now_s - 1800}:{x.HOLE_TRIES - 1}"}
    out = x.collect_x("tk", srcs, full=True, now=NOW, cursors=cur, settle_s=0)
    assert out["cursors"]["xhole:rocketbullets"].endswith(f":{x.HOLE_TRIES}")
    out = x.collect_x("tk", srcs, full=True, now=NOW, cursors=out["cursors"], settle_s=0)
    assert "xhole:rocketbullets" not in out["cursors"]
    assert any("gave up re-reading" in e["error"] for e in out["errors"])


def test_collect_without_key_or_sources():
    assert x.collect_x("", SOURCES, full=True, now=NOW, cursors={})["errors"][0]["error"].startswith("no twitterapi.io key")
    assert x.collect_x("tk", [], full=True, now=NOW, cursors={})["items"] == []


def test_fetch_tweet_by_url(monkeypatch):
    page = fixture("x_search_page.json")
    rec = Recorder(lambda call: FakeResponse(200, {"tweets": [page["tweets"][1]], "status": "success"}))
    monkeypatch.setattr(requests, "get", rec)
    item, spend, errors = x.fetch_tweet("tk", "https://x.com/LionEsportsGG/status/2097915799805501757?s=20")
    assert rec.calls[0]["url"] == x.TWEETS_URL and rec.calls[0]["params"] == {"tweet_ids": "2097915799805501757"}
    assert item["key"] == "x:2097915799805501757" and item["author"] == "LionEsportsGG"
    assert spend == [{"purpose": "x", "usd": 0.0003, "n": 1}] and errors == []
    assert x.fetch_tweet("tk", "not a link")[0] is None


def test_account_posts_window_and_media(monkeypatch):
    page = fixture("x_search_page.json")
    rec = Recorder(lambda call: FakeResponse(200, {"status": "success", "data": {"tweets": page["tweets"]}}))
    monkeypatch.setattr(requests, "get", rec)
    posts, spend, errors = x.account_posts("tk", "@RocketBullets", hours=3, now=NOW)
    assert rec.calls[0]["params"]["userName"] == "RocketBullets"
    assert [p["id"] for p in posts] == ["2098048729802801650", "2098021935309365510"]
    assert posts[1]["media"] == "photo" and errors == []


def _many(n=60):
    return SOURCES + [{"key": f"x:h{i}", "kind": "x", "handle": f"handle_number_{i:03d}", "tier": "signal"}
                      for i in range(n)]


def test_a_429_is_retried_with_backoff_and_retry_after(monkeypatch):
    slept = []
    monkeypatch.setattr(x, "_sleep", lambda s: slept.append(s))
    monkeypatch.setattr(x, "_wall", lambda: 30.0)
    answers = [FakeResponse(429, {"error": "rate limit exceeded"}), FakeResponse(429, {"error": "rate limit exceeded"}),
               FakeResponse(200, {"tweets": [], "has_next_page": False})]
    answers[1].headers = {"Retry-After": "3"}
    rec = Recorder(lambda call: answers.pop(0))
    monkeypatch.setattr(requests, "get", rec)
    srcs = [dict(s, priority="fast") if s["kind"] == "x" else s for s in SOURCES]
    out = x.collect_x("tk", srcs, full=False, now=NOW, cursors={}, settle_s=0)
    assert len(rec.calls) == 3 and slept == [1, 3.0]
    assert out["errors"] == [] and all(s["ok"] for s in out["stats"])


def test_a_rate_limited_query_keeps_its_watermarks_and_the_next_sweep_reads_the_gap(monkeypatch):
    """14 Dec 00:00 UTC: a 429 on 1 of the 10 full-sweep queries (27 handles)."""
    slept = []
    monkeypatch.setattr(x, "_sleep", lambda s: slept.append(s))
    monkeypatch.setattr(x, "_wall", lambda: 30.0)
    now_s = int(NOW.timestamp())
    srcs = _many()
    handles = [s["handle"] for s in srcs if s["kind"] == "x"]
    marks = {f"x:{h.lower()}": str(now_s - 600) for h in handles}
    packs = x.sweep_packs(x._x_sources(srcs), marks, full=True)
    assert len(packs) >= 3
    limited = {h.lower() for h in packs[1]}
    calls = []

    def first(call):
        calls.append(call["params"]["query"])
        if f"from:{packs[1][0]} " in call["params"]["query"]:
            return FakeResponse(429, {"error": "rate limit exceeded"}, text="rate limit exceeded")
        return _posted(call)

    monkeypatch.setattr(requests, "get", Recorder(first))
    out = x.collect_x("tk", srcs, full=True, now=NOW, cursors=marks, settle_s=0)
    assert slept == [1, 2, 4], "the limited query is tried 4 times, backing off 1, 2 and 4 s"
    assert len(calls) == len(packs) + 3, "the other queries still run"
    assert [e["source"] for e in out["errors"]] == ["x:query2"] and "HTTP 429" in out["errors"][0]["error"]
    for h in handles:
        want = str(now_s - 600) if h.lower() in limited else str(now_s)
        assert out["cursors"][f"x:{h.lower()}"] == want
    assert {s["key"] for s in out["stats"] if not s["ok"]} == {f"x:{h}" if not h.startswith("handle_number_")
                                                              else f"x:h{int(h[-3:])}" for h in packs[1]}
    # 40 minutes later every query works: the limited handles read from their old watermark, with catch-up pages
    later = NOW.replace(minute=40)
    queries = []

    def second(call):
        queries.append(call["params"]["query"])
        return _posted(call, int(later.timestamp()) - 60)

    monkeypatch.setattr(requests, "get", Recorder(second))
    out2 = x.collect_x("tk", srcs, full=True, now=later, cursors=out["cursors"], settle_s=0)
    again = next(q for q in queries if f"from:{packs[1][0]} " in q)
    assert again.endswith(f"since_time:{now_s - 600 - 180}")
    assert x.pages_for(now_s - 780, int(later.timestamp())) == x.CATCHUP_PAGES
    assert all(out2["cursors"][f"x:{h.lower()}"] == str(int(later.timestamp())) for h in handles)


def test_requests_are_spaced_out(monkeypatch):
    clock = {"t": 100.0}
    waits = []

    def pace_sleep(s):
        waits.append(round(s, 3))
        clock["t"] += s

    monkeypatch.setattr(x, "MIN_GAP_S", 0.25)
    monkeypatch.setattr(x, "_clock", lambda: clock["t"])
    monkeypatch.setattr(x, "_pace_sleep", pace_sleep)
    monkeypatch.setattr(x, "_last_request", {"at": float("-inf")})
    monkeypatch.setattr(x, "_wall", lambda: 30.0)

    def answer(call):
        clock["t"] += 0.05                      # a fast answer
        return FakeResponse(200, {"tweets": [], "has_next_page": False})

    monkeypatch.setattr(requests, "get", Recorder(answer))
    x.collect_x("tk", _many(), full=True, now=NOW, cursors={}, settle_s=0)
    assert waits and all(w == 0.2 for w in waits), "each request waits for the 0.25 s gap"


def test_a_rate_limit_does_not_use_up_a_stretch_s_tries(monkeypatch):
    _quiet(monkeypatch)
    now_s = int(NOW.timestamp())
    cursors = {"x:rocketbullets": str(now_s - 300), "xhole:rocketbullets": f"{now_s - 7200}:{now_s - 3600}:1"}
    monkeypatch.setattr(requests, "get", Recorder(lambda call: FakeResponse(429, {"error": "rate limit exceeded"})))
    out = x.collect_x("tk", SOURCES, full=True, now=NOW, cursors=cursors, settle_s=0)
    assert out["cursors"]["xhole:rocketbullets"] == f"{now_s - 7200}:{now_s - 3600}:1"


def test_an_empty_answer_holds_the_watermark_so_the_next_sweep_reads_the_stretch_again(monkeypatch):
    """18 Dec 12:15 UTC: a query for 22 handles' retweets came back 200 and empty; 6 min later it held 19 posts."""
    _quiet(monkeypatch)
    now_s = int(NOW.timestamp())
    srcs = [s for s in SOURCES if s["handle"] == "RocketBullets"]
    empty = Recorder(lambda call: FakeResponse(200, {"tweets": [], "has_next_page": False}))
    monkeypatch.setattr(requests, "get", empty)
    out = x.collect_x("tk", srcs, full=True, now=NOW, cursors={"x:rocketbullets": str(now_s - 120)}, settle_s=0)
    assert out["cursors"]["x:rocketbullets"] == str(now_s - 120), "an empty answer does not move a fresh watermark"
    out = x.collect_x("tk", srcs, full=True, now=NOW, cursors={"x:rocketbullets": str(now_s - 7200)}, settle_s=0)
    assert out["cursors"]["x:rocketbullets"] == str(now_s - x.EMPTY_HOLD_S), "... and moves an old one 30 min back"
    out = x.collect_x("tk", srcs, full=True, now=NOW, cursors={}, settle_s=0)
    assert out["cursors"]["x:rocketbullets"] == str(now_s - x.EMPTY_HOLD_S)
    later = NOW.replace(minute=4)
    monkeypatch.setattr(requests, "get", Recorder(lambda call: _posted(call, now_s - 30)))
    out2 = x.collect_x("tk", srcs, full=True, now=later, cursors=out["cursors"], settle_s=0)
    assert [i["key"] for i in out2["items"]], "the post the empty answer hid is read on the next sweep"
    assert out2["cursors"]["x:rocketbullets"] == str(int(later.timestamp()))


def _retweet(rt_id: int, by: str, orig_id: int, author: str, text: str, ts: int, **orig) -> dict:
    when = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%a %b %d %H:%M:%S +0000 %Y")
    original = {"type": "tweet", "id": str(orig_id), "url": f"https://x.com/{author}/status/{orig_id}", "text": text,
                "createdAt": when, "author": {"userName": author}, **orig}
    return {"type": "tweet", "id": str(rt_id), "url": f"https://x.com/{by}/status/{rt_id}",
            "text": f"RT @{author}: {text[:60]}", "createdAt": when, "author": {"userName": by},
            "retweeted_tweet": original}


def test_aggregator_retweets_become_the_original_posts(monkeypatch):
    """Round 3: 41 of RocketBullets' 92 posts (14-18 Dec) were retweets the desk never read."""
    _quiet(monkeypatch)
    now_s = int(NOW.timestamp())
    srcs = SOURCES + [{"key": "x:YFP_gg", "kind": "x", "handle": "YFP_gg", "tier": "official", "on": True,
                       "speaker_team": "YFP"},
                      {"key": "x:noman_val", "kind": "x", "handle": "noman_val", "tier": "official", "on": True,
                       "speaker": "noman"}]
    retweets = [
        _retweet(901, "RocketBullets", 501, "YFP_gg", "Due to visa issues, Flyuh will be unable to play the LCQ.", now_s - 600),
        _retweet(902, "RocketBullets", 502, "1flyuh", "Yo, there's a very high chance YFP cannot get all 5 players to LCQ",
                 now_s - 900),
        _retweet(903, "RocketBullets", 503, "vcttryouts", "@Arthurvalval No, he wasn't there. The reports are false.",
                 now_s - 1200, isReply=True),
        _retweet(904, "RocketBullets", 504, "RocketBullets", "his own post, read by his own search", now_s - 1300),
        _retweet(905, "RocketBullets", 505, "ValorINTEL", "[SOURCES] a leak", now_s - 1400),
    ]
    queries = []

    def handler(call):
        q = call["params"]["query"]
        queries.append(q)
        if "filter:nativeretweets" in q:
            return FakeResponse(200, {"tweets": retweets, "has_next_page": False})
        return FakeResponse(200, {"tweets": [_tweet(505, "ValorINTEL", now_s - 1400)], "has_next_page": False})

    monkeypatch.setattr(requests, "get", Recorder(handler))
    out = x.collect_x("tk", srcs, full=True, now=NOW, cursors={}, settle_s=0, aggregators=["@RocketBullets", "nobody"])
    assert queries[0] == f"(from:RocketBullets) filter:nativeretweets since_time:{now_s - 24 * 3600}"
    items = {i["key"]: i for i in out["items"]}
    assert set(items) >= {"x:501", "x:502", "x:503", "x:505"} and "x:504" not in items
    yfp = items["x:501"]
    assert yfp["author"] == "YFP_gg" and yfp["url"] == "https://x.com/YFP_gg/status/501"
    assert yfp["source_key"] == "x:YFP_gg", "the author's official row is more trusted than the aggregator's"
    assert yfp["via_account"] == "RocketBullets" and yfp["via_url"] == "https://x.com/RocketBullets/status/901"
    assert yfp["posted_at"] == yfp["retweeted_at"] and not yfp["is_retweet"]
    flyuh = items["x:502"]
    assert flyuh["source_key"] == "x:RocketBullets", "an author the desk does not follow reads as the aggregator"
    assert items["x:503"]["is_reply"] is True, "a retweeted reply is kept"
    assert items["x:505"]["source_key"] == "x:ValorINTEL" and items["x:505"]["via_account"] == "RocketBullets"
    assert list(items).count("x:505") == 1, "read from its author too: one item"
    assert out["cursors"]["xrt:rocketbullets"] == str(now_s)
    assert out["cursors"]["x:rocketbullets"] == str(now_s)


def test_a_failed_retweet_read_keeps_its_own_watermark(monkeypatch):
    clock = _FakeClock(monkeypatch)
    now_s = int(NOW.timestamp())

    def handler(call):
        if "filter:nativeretweets" in call["params"]["query"]:
            return FakeResponse(503, None, text="unavailable")
        return _posted(call)

    rec = Recorder(handler)
    monkeypatch.setattr(requests, "get", rec)
    srcs = [dict(s, priority="fast") if s["kind"] == "x" else s for s in SOURCES]
    marks = {"xrt:rocketbullets": str(now_s - 300)}
    out = x.collect_x("tk", srcs, full=False, now=NOW, cursors=marks, settle_s=0, aggregators=["RocketBullets"])
    rt_calls = [c for c in rec.calls if "filter:nativeretweets" in c["params"]["query"]]
    assert len(rt_calls) == x.SWEEP_TRIES, "the retweet query is retried whole"
    assert out["cursors"]["xrt:rocketbullets"] == str(now_s - 300)
    assert out["cursors"]["x:rocketbullets"] == str(now_s)
    assert [e["source"] for e in out["errors"]] == ["x:retweets"]
    assert "@RocketBullets keeps its retweet watermark" in out["errors"][0]["error"]
    assert all(s["ok"] for s in out["stats"])
