"""Every GET path answers the shape BOARD-CONTRACT.md §1 and §6 describe."""
from __future__ import annotations

import re
from datetime import timedelta

from desk import board, feed as desk_feed
from desk.drafts import COLUMNS
from desk.settings import BOARD_DEFAULTS, LIST_KEYS
from desk.tick import run_tick
from desk.util import compact_json, iso

from .conftest import make_draft

REQUIRED = {"id": int, "storyId": int, "rev": int, "kind": str, "column": str, "category": str, "rumor": bool,
            "score": int, "label": str, "format": str, "title": str, "headline": str, "caption": str,
            "captionAlts": list, "quoteMode": str, "quoteTrimmable": bool, "sourceReply": str, "marketLine": str,
            "marketTitle": str, "marketUrl": str, "include": dict, "holdReason": str, "photoSubject": str,
            "secondSubject": str, "sources": list, "createdAt": str, "hasImages": bool, "imgV": str,
            "status": str, "top": str, "strip": str}


def check_draft(d: dict) -> None:
    for key, typ in REQUIRED.items():
        assert isinstance(d.get(key), typ), (key, d.get(key))
    assert d["column"] in COLUMNS
    assert d["kind"] in ("new", "update", "edit")
    assert 0 <= d["score"] <= 10 and d["rev"] >= 1
    assert "posting" in d and "sourcePostedAt" in d and "detectedAt" in d and "inWorkSince" in d
    assert set(d["include"]) == {"source", "market"}
    for s in d["sources"]:
        assert set(s) == {"who", "lane", "url", "aggregator"}
    assert "score100" not in d and "photos" not in d and "copy" not in d


def test_feed_shape_and_counts(desk):
    a = make_draft(desk)
    make_draft(desk, column="held", holdReason="No flag")
    make_draft(desk, column="skipped")
    out = board.get(desk, "/board/feed", {"days": "3"})
    assert set(out) >= {"drafts", "counts", "at"}
    assert len(out["drafts"]) == 3
    for d in out["drafts"]:
        check_draft(d)
    assert out["counts"] == {"unsorted": 1, "scheduled": 0, "posted": 0, "held": 1, "duplicate": 0, "skipped": 1}
    first = [d for d in out["drafts"] if d["id"] == a["id"]][0]
    assert first["score"] == 7 and first["imgV"] == "1" and first["hasImages"] is False
    assert first["include"] == {"source": False, "market": False}


def test_feed_window_keeps_future_scheduled(desk, clock):
    old = make_draft(desk)
    sched = make_draft(desk, column="scheduled",
                       posting={"via": "board", "status": "scheduled", "at": iso(clock() + timedelta(days=5)), "url": ""})
    clock.advance(days=4)
    recent = make_draft(desk)
    ids = {d["id"] for d in board.get(desk, "/board/feed?days=3")["drafts"]}
    assert recent["id"] in ids and sched["id"] in ids and old["id"] not in ids


def test_feed_budget_keeps_every_column_and_counts_match(desk, monkeypatch):
    for _ in range(30):
        make_draft(desk, caption="x" * 400)
    for _ in range(5):
        make_draft(desk, column="posted")
    monkeypatch.setattr(desk_feed, "BUDGET_BYTES", 15_000)
    monkeypatch.setattr(desk_feed, "PER_COLUMN_FIRST", 3)
    out = board.get(desk, "/board/feed")
    sent = {c: sum(1 for d in out["drafts"] if d["column"] == c) for c in COLUMNS}
    assert sent == out["counts"]
    assert out["counts"]["posted"] >= 3 and out["counts"]["unsorted"] < 30
    assert out["trimmed"] == 35 - len(out["drafts"])
    assert len(compact_json(out).encode("utf-8")) <= 15_000 + 300


def test_feed_is_cached_until_a_draft_changes(desk):
    make_draft(desk)
    one = board.get(desk, "/board/feed")
    assert board.get(desk, "/board/feed") is one
    make_draft(desk)
    assert len(board.get(desk, "/board/feed")["drafts"]) == 2


def test_feed_links_off_unticks_market(desk):
    make_draft(desk, marketLine="Trade on everything VALORANT: polymarket.com/esports/valorant")
    assert board.get(desk, "/board/feed")["drafts"][0]["include"]["market"] is True
    board.post(desk, "/board/settings", {"linksOff": True})
    assert board.get(desk, "/board/feed")["drafts"][0]["include"]["market"] is False


def test_dayplan_today_only_and_cached(desk, fake, clock):
    fake.account = [
        {"id": "1", "at": iso(clock() - timedelta(hours=1)), "text": "Fnatic sign Boaster", "media": "photo",
         "is_reply": False},
        {"id": "2", "at": iso(clock() - timedelta(hours=2)), "text": "BREAKING: Sentinels", "media": "photo",
         "is_reply": False},
        {"id": "3", "at": iso(clock() - timedelta(hours=3)), "text": "a reply", "media": "none", "is_reply": True},
        {"id": "4", "at": iso(clock() - timedelta(hours=20)), "text": "yesterday", "media": "video",
         "is_reply": False},
    ]
    out = board.get(desk, "/board/dayplan")
    assert [p["text"] for p in out["posts"]] == ["Fnatic sign Boaster", "BREAKING: Sentinels"]
    assert [p["extra"] for p in out["posts"]] == [False, True]
    assert all(set(p) == {"at", "text", "extra"} for p in out["posts"])
    board.get(desk, "/board/dayplan")
    assert len(fake.calls["account_posts"]) == 1


def test_dayplan_without_x_key(desk, fake):
    desk.env["TWITTERAPI_KEY"] = ""
    assert board.get(desk, "/board/dayplan") == {"posts": []}
    assert fake.calls["account_posts"] == []


def test_library_shape(desk):
    lib = board.get(desk, "/board/library")
    assert set(lib) >= {"teams", "events", "results", "markets", "stock", "vrs", "at"}
    assert len(lib["teams"]) == 67                     # 49 from n8n + Xipto + 17 Kickoff teams (14 Dec 2026)
    keys = [t["key"] for t in lib["teams"]]
    assert len(set(keys)) == len(keys)
    for t in lib["teams"]:
        assert isinstance(t["rank"], int) and isinstance(t["name"], str)
        assert isinstance(t["roster"], list) and all(isinstance(n, str) for n in t["roster"])
    assert any(t["roster"] for t in lib["teams"])
    assert lib["stock"] == [{"key": "stage-1", "label": "Champions stage", "category": "event"}]
    assert lib["events"] == [] and lib["results"] == [] and lib["markets"] == [] and lib["vrs"] == ""


def test_lib_player_cached_and_idempotent_find(desk, fake):
    assert board.get(desk, "/board/lib/player", {"name": "a"}) == {"name": "a", "photos": [], "looking": False}
    assert board.get(desk, "/board/lib/player", {"name": "aspas"}) == {"name": "aspas", "photos": [], "looking": False}
    out = board.get(desk, "/board/lib/player", {"name": "aspas", "find": "1"})
    assert out["name"] == "aspas" and [p["id"] for p in out["photos"]] == ["2001", "2002"]
    for p in out["photos"]:
        assert re.fullmatch(r"[A-Za-z0-9_-]+", p["id"]) and set(p) == {"g", "id", "event", "frontal"}
        assert p["frontal"] in (0, 1, None)
    assert out["looking"] is True          # thumbnails still on their way from the Mac helper
    board.get(desk, "/board/lib/player", {"name": "aspas", "find": "1"})
    board.get(desk, "/board/lib/player", {"name": "aspas", "find": "1"})
    assert fake.calls["search_player_photos"] == ["aspas"]
    assert len(board.get(desk, "/board/lib/player", {"name": "aspas"})["photos"]) == 2


def test_beta_minimal_shapes(desk):
    assert board.get(desk, "/board/results") == {"queue": [], "recent": [], "last": None, "lastPoll": None}
    assert board.get(desk, "/board/tier2") == {"stories": [], "results": [], "flagAt": 8}
    perf = board.get(desk, "/board/perf", {"days": "7"})
    assert perf == {"summary": {"days": 7, "posts": 0, "counted": 0, "medianViews": 0, "totalViews": 0, "fromDesk": 0,
                                "groups": {"category": [], "images": [], "label": [], "hour": [], "speed": [],
                                           "imageKinds": [], "source": []},
                                "top": [], "bottom": [], "daily": []},
                    "playbook": None, "notes": "", "last": None, "ranking": None}
    board.post(desk, "/board/playbook", {"notes": "Roster news first."})
    assert board.get(desk, "/board/perf")["notes"] == "Roster news first."


def test_sources_rows(desk):
    rows = board.get(desk, "/board/sources")["sources"]
    assert len(rows) == len(desk.sources) >= 532          # round 2: 264 X + 3 RSS became 490 X + 14 others; xall +28 X
    assert {r["kind"] for r in rows} == {"x", "rss", "vlrforum", "reddit", "riot", "lptransfers", "birthday"}
    off = {s["id"] for s in desk.sources if s.get("enabled") is False}
    # xall: the account is gone; the account went private. Intake phase 7: Google News ships off (its terms).
    assert off == {"x:AriVLRNT", "x:loud_lukxo", "rss:googlenews"}
    for r in rows:
        assert set(r) == {"key", "kind", "handle", "label", "lang", "priority", "extra", "on", "last", "items7d",
                          "used7d", "error"}
        assert r["label"] == r["handle"] and isinstance(r["handle"], str) and r["lang"] == ""
        assert r["priority"] in ("official", "trusted_report", "signal", "discovery", "stats")
        assert r["on"] is (r["key"] not in off) and r["items7d"] == 0 and r["error"] is None
    assert board.post(desk, "/board/sources", {"key": "x:VALORANT", "on": False}) == {"ok": True, "on": False}
    row = [r for r in board.get(desk, "/board/sources")["sources"] if r["key"] == "x:VALORANT"][0]
    assert row["on"] is False


def test_sources_count_items_after_a_tick(desk, fake):
    fake.x_items = [fake.item(1, "Fnatic sign Boaster"), fake.item(2, "Win a skin giveaway")]
    run_tick(desk)
    row = [r for r in board.get(desk, "/board/sources")["sources"] if r["key"] == "x:VALORANT"][0]
    assert row["items7d"] == 2 and row["used7d"] == 1 and row["last"] == "2026-12-13T11:58:00.000Z"


def test_health_shape(desk, fake):
    h = board.get(desk, "/board/health")
    assert h["paused"] is False and h["spentToday"] == 0 and h["cap"] == 10.0
    assert h["pace"] is None and h["xstream"] is None and h["lastTick"] is None
    assert isinstance(h["spend"], list) and isinstance(h["errors"], list)
    assert {r["lane"] for r in h["lanes"]} >= {"key_anthropic_api_key", "key_twitterapi_key", "key_flickr_key"}
    fake.x_items = [fake.item(1, "Fnatic sign Boaster")]
    run_tick(desk)
    h = board.get(desk, "/board/health")
    assert h["lastTick"]["minute"] == int(desk.now().timestamp() // 60)
    assert h["lastTick"]["fetched"] == 1 and h["lastTick"]["fresh"] == 1 and h["lastTick"]["drafted"] == 1
    assert {r["purpose"] for r in h["spend"]} >= {"triage", "draft", "x"}
    assert h["spentToday"] > 0
    for e in h["errors"]:
        assert isinstance(e["error"], str)


def test_health_shows_missing_keys(desk):
    desk.env["FLICKR_KEY"] = ""
    lanes = {r["lane"]: r for r in board.get(desk, "/board/health")["lanes"]}
    assert lanes["key_flickr_key"]["note"].startswith("Off: FLICKR_KEY is not set")
    assert lanes["key_anthropic_api_key"]["note"].startswith("On")


def test_settings_shape(desk):
    out = board.get(desk, "/board/settings")
    assert out["vrsFamous"] == []
    for key, value in BOARD_DEFAULTS.items():
        assert out["settings"][key] == value
    for key in LIST_KEYS:
        assert isinstance(out["settings"][key], list)
    assert out["settings"]["blockedAccounts"] == ["desatualizadovl"]
    assert out["settings"]["capUsd"] == 10.0 and out["settings"]["draftMinScore"] == 40
    assert out["settings"]["newsMaxAgeHours"] == 12
    assert out["settings"]["maxDraftsPerTick"] == 5 and out["settings"]["paused"] is False
    assert out["settings"]["triageModel"] == "claude-haiku-5-5" and out["settings"]["draftModel"] == "claude-sonnet-5-5"
    assert set(out["defaults"]) == set(out["settings"])


def test_draft_by_id_and_errors(desk):
    d = make_draft(desk)
    got = board.get(desk, f"/board/draft/{d['id']}")
    check_draft(got["draft"])
    assert board.get(desk, "/board/draft/999") == {"error": "Draft 999 not found."}
    assert board.get(desk, "/board/draft/abc") == {"error": "Draft ids are numbers."}
    assert "error" in board.get(desk, "/board/nowhere")
    assert board.get(desk, "/feed") == {"error": "Paths start with /board/."}


def test_the_xall_settings_default_on_and_turn_off(desk):
    from desk.settings import BOOL_KEYS, DESK_DEFAULTS, desk_config, load
    assert {"aggregatorNews", "teamDayCheck"} <= BOOL_KEYS
    assert DESK_DEFAULTS["aggregatorNews"] is True and DESK_DEFAULTS["teamDayCheck"] is True
    assert desk_config(load(desk.store), 0.0)["aggregator_news"] is True
    got = board.post(desk, "/board/settings", {"aggregatorNews": "false", "teamDayCheck": False})["settings"]
    assert got["aggregatorNews"] is False and got["teamDayCheck"] is False
    saved = load(desk.store)
    assert saved["aggregatorNews"] is False and saved["teamDayCheck"] is False
    assert desk_config(saved, 0.0)["aggregator_news"] is False
