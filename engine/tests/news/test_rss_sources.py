"""rss.py with the round 2 feeds (recorded 14 Dec 02:25 UTC, cut to a few items): the keep and drop filters."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import requests

from news import rss
from tests.news.conftest import ENGINE, FIXTURES, FakeResponse, Recorder

NOW = datetime(2026, 12, 14, 2, 30, tzinfo=timezone.utc)
ROWS = {r["id"]: r for r in json.loads((ENGINE / "data" / "sources.json").read_text())}


def src(key: str) -> dict:
    r = ROWS[key]
    return {**r, "key": key, "kind": "rss", "on": True}


def feed(name: str) -> str:
    return (FIXTURES / f"feed_{name}.xml").read_text()


def titles(key: str, name: str) -> list[str]:
    return [i["title"][:40] for i in (rss.normalize_rss(e, src(key)) for e in rss.parse_feed(feed(name))) if i]


def test_esports_insider_keeps_valorant_only():
    assert titles("rss:esportsinsider", "esportsinsider") == [
        "RRQ reunite ex-Global Esports pair autum",      # "VCT Pacific" in the title
        "Sharper Esport edge M&M on Sunset to set"]      # "VCT Pacific Kickoff" in the opening words
    # FURIA's CS2 Major and Movistar KOI's LEC roster are left out


def test_valorant_zone_drops_word_games():
    assert titles("rss:valorantzone", "valorantzone") == ["Após título mundial de FalleN, Saadhak d",
                                                          "LOUD cai para a FNATIC e se despede do R"]


def test_valorant4jp_keeps_everything():
    assert titles("rss:valorant4jp", "valorant4jp") == ["VCT PACIFIC 2027 KICK-OFF トーナメント表が発表、ZET",
                                                        "Rex Regum Qeonに元Global Esportsのxavi8kが加入"]


def test_hotspawn_still_reads_titles_only():
    entry = {"title": "FURIA win the Major", "link": "https://www.hotspawn.com/counter-strike/news/furia",
             "contentSnippet": "A VALORANT star watched from the crowd.", "categories": ["CS2"]}
    assert rss.normalize_rss(entry, src("rss:hotspawn")) is None


def test_a_broken_filter_never_drops_a_feed():
    entry = rss.parse_feed(feed("valorant4jp"))[0]
    assert rss.normalize_rss(entry, {**src("rss:valorant4jp"), "drop": "("}) is not None
    assert rss.normalize_rss(entry, {**src("rss:valorant4jp"), "keep": "("}) is not None


def test_collect_reads_the_three_new_feeds(monkeypatch):
    pages = {ROWS["rss:esportsinsider"]["url"]: feed("esportsinsider"), ROWS["rss:valorantzone"]["url"]: feed("valorantzone"),
             ROWS["rss:valorant4jp"]["url"]: feed("valorant4jp")}
    monkeypatch.setattr(requests, "get", Recorder(lambda c: FakeResponse(200, text=pages[c["url"]])))
    out = rss.collect_rss([src("rss:esportsinsider"), src("rss:valorantzone"), src("rss:valorant4jp")], now=NOW,
                          cursors={})
    assert out["errors"] == [] and [s["ok"] for s in out["stats"]] == [True, True, True]
    by_source = {}
    for it in out["items"]:
        by_source.setdefault(it["source_key"], []).append(it["title"][:20])
    assert {k: len(v) for k, v in by_source.items()} == {"rss:esportsinsider": 2, "rss:valorantzone": 2,
                                                         "rss:valorant4jp": 2}
    jp = next(i for i in out["items"] if i["source_key"] == "rss:valorant4jp")
    assert jp["author"] == "VALORANT4JP" and jp["posted_at"] == "2026-12-14T01:47:34.278Z"
