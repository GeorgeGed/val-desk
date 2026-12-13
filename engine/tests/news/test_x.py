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
    now_s = int(NOW.timestamp())
    # no watermark: now - 30 min
    assert x.since_for(["a"], {}, now_s) == now_s - 1800
    # watermark minus 180 s, never earlier than now - 30 min
    assert x.since_for(["a", "B"], {"x:a": str(now_s - 300), "x:b": str(now_s - 600)}, now_s) == now_s - 780
    assert x.since_for(["a"], {"x:a": str(now_s - 7200)}, now_s) == now_s - 1800
    # a backfill reads the whole window, watermarks or not
    assert x.since_for(["a"], {"x:a": str(now_s - 300)}, now_s, 18 * 3600) == now_s - 18 * 3600
    assert x.since_for(["a"], {}, now_s, 60) == now_s - 1800          # never shorter than the 30 min floor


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
        f"since_time:{int(NOW.timestamp()) - 1800}")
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
    out = x.collect_x("tk", SOURCES, full=True, now=NOW, cursors={}, settle_s=0)
    assert len(rec.calls) == 5
    assert "page cap hit" in out["errors"][0]["error"]

    def boom(call):
        return requests.ConnectionError("HTTPSConnectionPool: failed with key secret-key-123")

    monkeypatch.setattr(requests, "get", Recorder(boom))
    out = x.collect_x("secret-key-123", SOURCES, full=True, now=NOW, cursors={}, settle_s=0)
    assert out["errors"] and all("secret-key-123" not in e["error"] for e in out["errors"])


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
