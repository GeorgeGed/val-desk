"""riotnews.py: playvalorant.com and valorantesports.com news pages (recorded 14 Dec, cut to a few cards)."""
from __future__ import annotations

from datetime import datetime, timezone

import requests

from news import riotnews
from tests.news.conftest import FIXTURES, FakeResponse, Recorder

PLAY = "https://playvalorant.com/en-us/news/"
ESPORTS = "https://valorantesports.com/en-US/news"
SRCS = [{"key": "riot:playvalorant", "kind": "riot", "handle": "VALORANT", "url": PLAY, "tier": "official", "on": True},
        {"key": "riot:valorantesports", "kind": "riot", "handle": "VALORANT Esports", "url": ESPORTS,
         "tier": "official", "on": True}]
NOW = datetime(2026, 12, 11, 19, 0, tzinfo=timezone.utc)
PAGES = {PLAY: (FIXTURES / "riot_playvalorant_news.html").read_text(),
         ESPORTS: (FIXTURES / "riot_valorantesports_news.html").read_text()}


def site(**override):
    pages = {**PAGES, **override}
    return Recorder(lambda c: FakeResponse(200, text=pages[c["url"]]) if isinstance(pages[c["url"]], str) else pages[c["url"]])


def test_playvalorant_cards():
    cards = riotnews.parse_playvalorant(PAGES[PLAY])
    assert len(cards) == 14
    assert cards[1] == {"title": "Watch The OPERATION NIGHTFALL Trailer and Claim a New Player Card",
                        "url": "https://playvalorant.com/en-us/news/game-updates/watch-the-operation-nightfall-trailer-and-claim-a-new-player-card",
                        "published": "2026-12-11T04:00:00.000Z", "category": "game_updates",
                        "description": cards[1]["description"]}
    assert cards[0]["url"].startswith("https://valorantesports.com/en-us/news/verizon-valorant-game-changers")
    assert {c["category"] for c in cards} >= {"esports", "game_updates", "announcements", "community", "riotstore"}


def test_valorantesports_articles():
    arts = riotnews.parse_valorantesports(PAGES[ESPORTS])
    assert [a["title"] for a in arts[:3]] == [
        "VERIZON VALORANT GAME CHANGERS NA 2027 ANNOUNCEMENT: EVERY DETAIL YOU NEED TO KNOW FOR THE 2027 SEASON",
        "Introducing NA Opens 2027: Your Path to VCT Americas", "The Full 2027 VCT Season Format"]
    assert arts[1]["url"] == "https://valorantesports.com/en-US/news/introducing-na-opens-2027-your-path-to-vct-americas"
    assert arts[1]["published"] == "2026-12-10T18:00:00.000Z" and arts[1]["description"]


def test_one_article_has_one_key_on_both_sites():
    play = riotnews.parse_playvalorant(PAGES[PLAY])[0]["url"]
    esports = riotnews.parse_valorantesports(PAGES[ESPORTS])[0]["url"]
    assert play != esports and riotnews.item_key(play) == riotnews.item_key(esports)
    assert riotnews.norm_url("https://www.playvalorant.com/en-gb/news/x/?utm=1") == "playvalorant.com/news/x"
    assert riotnews.item_key("https://www.youtube.com/watch?v=ndjQ7H1lAgI") != \
        riotnews.item_key("https://www.youtube.com/watch?v=Uzmv6sNKZhs")


def test_collect_keeps_recent_cards_once(monkeypatch):
    net = site()
    monkeypatch.setattr(requests, "get", net)
    out = riotnews.collect_riot(SRCS, now=NOW, cursors={})
    assert [c["url"] for c in net.calls] == [PLAY, ESPORTS] and out["errors"] == []
    titles = [i["title"] for i in out["items"]]
    assert titles == [
        "VERIZON VALORANT GAME CHANGERS NA 2027 ANNOUNCEMENT: EVERY DETAIL YOU NEED TO KNOW FOR THE 2027 SEASON",
        "Watch The OPERATION NIGHTFALL Trailer and Claim a New Player Card",
        "OPERATION NIGHTFALL // Official Trailer - VALORANT", "Introducing NA Opens 2027: Your Path to VCT Americas"]
    assert [s["items"] for s in out["stats"]] == [4, 0]          # valorantesports' cards were all on playvalorant
    first = out["items"][0]
    assert first["key"].startswith("riot:") and first["lane"] == "riot" and first["author"] == "VALORANT"
    assert first["source_key"] == "riot:playvalorant" and first["posted_at"] == "2026-12-11T18:00:00.000Z"
    assert first["text"].startswith(first["title"] + "\nNew competitive opportunities")


def test_merch_and_community_cards_are_dropped(monkeypatch):
    monkeypatch.setattr(requests, "get", site())
    out = riotnews.collect_riot(SRCS[:1], now=datetime(2026, 12, 31, tzinfo=timezone.utc), cursors={},
                                max_age_hours=24 * 120)
    assert len(out["items"]) == 12
    assert not any("POP MART" in i["title"] or "Cosplay" in i["title"] for i in out["items"])


def test_a_broken_page_fails_alone(monkeypatch):
    monkeypatch.setattr(requests, "get", site(**{PLAY: "<html>no data</html>", ESPORTS: FakeResponse(503, text="")}))
    out = riotnews.collect_riot(SRCS, now=NOW, cursors={})
    assert out["items"] == [] and [s["ok"] for s in out["stats"]] == [False, False]
    assert [e["error"] for e in out["errors"]] == [
        "ValueError: no __NEXT_DATA__ on the page (the layout may have changed)", "ValueError: HTTP 503"]
    monkeypatch.setattr(requests, "get", site(**{PLAY: FakeResponse(503, text="")}))
    out = riotnews.collect_riot(SRCS, now=NOW, cursors={})
    assert [s["ok"] for s in out["stats"]] == [False, True] and len(out["items"]) == 2
