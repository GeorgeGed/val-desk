"""x.py: twitterapi.io intake (NEWS-PORT §1-§2), HTTP mocked."""
from __future__ import annotations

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


def test_collect_retries_503_twice_then_reports(monkeypatch):
    slept = []
    monkeypatch.setattr(x, "_sleep", lambda s: slept.append(s))
    monkeypatch.setattr(x, "_wall", lambda: 30.0)
    rec = Recorder(lambda call: FakeResponse(503, None, text="unavailable"))
    monkeypatch.setattr(requests, "get", rec)
    out = x.collect_x("tk", SOURCES, full=True, now=NOW, cursors={"x:rocketbullets": "123"}, settle_s=0)
    assert len(rec.calls) == 3 and slept == [5, 10]
    assert out["spend"] == [] and out["items"] == []
    assert out["errors"][0]["error"].startswith("HTTP 503")
    assert out["cursors"] == {"x:rocketbullets": "123"}, "a failed read leaves the watermark alone"
    assert not any(s["ok"] for s in out["stats"])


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
    packs = x.pack_handles(handles)
    assert len(packs) >= 3
    limited = {h.lower() for h in packs[1]}
    marks = {f"x:{h.lower()}": str(now_s - 600) for h in handles}
    calls = []

    def first(call):
        calls.append(call["params"]["query"])
        if f"from:{packs[1][0]} " in call["params"]["query"]:
            return FakeResponse(429, {"error": "rate limit exceeded"}, text="rate limit exceeded")
        return FakeResponse(200, {"tweets": [], "has_next_page": False})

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
        return FakeResponse(200, {"tweets": [], "has_next_page": False})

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
