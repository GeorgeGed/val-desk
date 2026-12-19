"""news/gnews.py through news/rss.py: a Google News search feed (recorded 19 Dec 2026 15:23 UTC, cut to 12 items),
Google's article page (cut to its signature element) and a recorded batchexecute answer. HTTP mocked."""
from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote

import pytest
import requests

from news import gnews, rss
from tests.news.conftest import ENGINE, FIXTURES, FakeResponse, Recorder

NOW = datetime(2026, 12, 19, 15, 30, tzinfo=timezone.utc)
ROWS = {r["id"]: r for r in json.loads((ENGINE / "data" / "sources.json").read_text())}
FEED = (FIXTURES / "feed_googlenews.xml").read_bytes()
PAGE = (FIXTURES / "gnews_article_page.html").read_text()
BATCH = (FIXTURES / "gnews_batchexecute.txt").read_text()
G2 = "https://www.sheepesports.com/en/articles/g2-gozen-and-eva-part-ways-after-one-season-together/en"


def src(key: str, **kw) -> dict:
    return {**ROWS[key], "key": key, "kind": "rss", "on": True, **kw}


GN = src("rss:googlenews", enabled=True)
FEEDS = [GN, src("rss:hotspawn"), src("rss:vlr")]


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    """No pauses, and no request leaves the test: a call nobody faked fails."""
    def offline(*a, **kw):
        raise AssertionError(f"a real request in a test: {a[:1]}")
    monkeypatch.setattr(gnews, "_sleep", lambda s: None)
    monkeypatch.setattr(requests, "get", offline)
    monkeypatch.setattr(requests, "post", offline)


def _aid_of(call) -> str:
    req = json.loads(json.loads(call["data"]["f.req"])[0][0][1])
    return req[2]


def _title_of(aid: str) -> str:
    for e in rss.parse_feed(FEED):
        if aid in e["link"]:
            return e["title"]
    raise AssertionError(aid)


class Google:
    """news.google.com as it answered on 19 Dec: the feed, each article page, and batchexecute (the recorded answer
    for G2 Gozen's article, the same shape for the others)."""

    def __init__(self, refuse: set[str] = frozenset()):
        self.refuse = refuse
        self.get = Recorder(self._get)
        self.post = Recorder(self._post)

    def _get(self, call):
        url = call["url"]
        if url == GN["url"]:
            return FakeResponse(200, text=FEED.decode("utf-8"), content=FEED)
        if url in (ROWS["rss:hotspawn"]["url"], ROWS["rss:vlr"]["url"]):
            return FakeResponse(200, text="<rss><channel></channel></rss>")
        assert url.startswith("https://news.google.com/rss/articles/"), url
        return FakeResponse(200, text=PAGE.replace("{aid}", url.rsplit("/", 1)[1]))

    def _post(self, call):
        assert call["url"] == gnews.BATCH_URL
        aid = _aid_of(call)
        title = _title_of(aid)
        if any(w in title for w in self.refuse):
            return FakeResponse(429, text="Too Many Requests")
        if "G2 Gozen" in title:
            return FakeResponse(200, text=BATCH)
        slug = unquote(title.rsplit(" - ", 1)[0]).lower().replace(" ", "-")[:40]
        return FakeResponse(200, text=BATCH.replace(G2.split("/articles/")[1].split("/")[0], slug))

    def install(self, monkeypatch):
        monkeypatch.setattr(requests, "get", self.get)
        monkeypatch.setattr(requests, "post", self.post)
        return self


def test_each_article_is_its_own_sites_item_with_googles_link_unwrapped(monkeypatch):
    g = Google().install(monkeypatch)
    out = rss.collect_rss(FEEDS, now=NOW, cursors={})
    assert out["errors"] == []
    got = {i["title"]: i for i in out["items"]}
    # kept: news sites only, 26 h at most, newest first; left out: VALORANT Esports (not a news site of the list),
    # Robinhood, Weverse, Hotspawn (the desk reads its feed), and GameRiv's and Esports.net's older stories
    assert list(got) == ["Riot paid VCT teams $96M from digital goods in 2026",
                         "League of Legends Player Banned After ChatGPT’s Skydive Plays and Wins a Full Match",
                         "Starry joins Trace Esports ahead of the 2027 season",
                         "YFP beat LEONES 3-1 to take the last Kickoff spot",
                         "G2 Gozen and eva part ways after one season together",
                         "VCT has shared $390 million with teams since its creation, Leo Faria reveals"]
    g2 = got["G2 Gozen and eva part ways after one season together"]
    assert g2["url"] == G2 and g2["author"] == "Sheep Esports" and g2["site_url"] == "https://www.sheepesports.com"
    assert g2["source_key"] == "rss:googlenews" and g2["lane"] == "rss" and g2["text"] == g2["title"]
    assert g2["posted_at"] == "2026-12-19T06:30:00.000Z" and g2["lang"] == "en"
    assert g2["key"] == "rss:" + __import__("hashlib").sha1(G2.encode()).hexdigest()
    assert all("news.google.com" not in i["url"] for i in out["items"])
    assert {i["author"] for i in out["items"]} == {"Sheep Esports", "Pley.gg", "TalkEsport"}
    pages = [c for c in g.get.calls if "/rss/articles/" in c["url"]]
    assert len(pages) == len(g.post.calls) == 6
    assert g.post.calls[0]["headers"]["Content-Type"] == "application/x-www-form-urlencoded;charset=UTF-8"
    req = json.loads(json.loads(g.post.calls[0]["data"]["f.req"])[0][0][1])
    assert req[0] == "garturlreq" and req[3:] == [1797693893, "AcrgZT-test-signature-0000"]
    assert out["stats"][0] == {"key": "rss:googlenews", "ok": True, "at": "2026-12-19T15:30:00.000Z", "error": None,
                               "items": 6}
    assert out["cursors"]["gnews:read:rss:googlenews"] == "2026-12-19T15:30:00.000Z"
    assert G2 in json.loads(out["cursors"]["gnews:links"]).values()


def test_each_address_is_asked_for_once_and_the_feed_is_read_every_15_minutes(monkeypatch):
    Google().install(monkeypatch)
    first = rss.collect_rss(FEEDS, now=NOW, cursors={})
    g = Google().install(monkeypatch)
    rss.collect_rss(FEEDS, now=NOW + timedelta(minutes=5), cursors=first["cursors"])
    assert [c["url"] for c in g.get.calls] == [ROWS["rss:hotspawn"]["url"], ROWS["rss:vlr"]["url"]]
    again = rss.collect_rss(FEEDS, now=NOW + timedelta(minutes=15), cursors=first["cursors"])
    assert g.post.calls == [] and len(again["items"]) == 6                   # every address from the cursors
    assert {i["key"] for i in again["items"]} == {i["key"] for i in first["items"]}


def test_at_most_eight_unwraps_a_sweep_newest_first(monkeypatch):
    monkeypatch.setattr(gnews, "UNWRAPS", 2)
    g = Google().install(monkeypatch)
    out = rss.collect_rss([GN], now=NOW, cursors={})
    assert [i["title"][:20] for i in out["items"]] == ["Riot paid VCT teams ", "League of Legends Pl"]
    later = rss.collect_rss([GN], now=NOW + timedelta(minutes=15), cursors=out["cursors"])
    assert [i["title"][:20] for i in later["items"]] == ["Riot paid VCT teams ", "League of Legends Pl",
                                                         "Starry joins Trace E", "YFP beat LEONES 3-1 "]
    assert len(g.post.calls) == 4


def test_a_link_google_will_not_unwrap_waits_then_keeps_googles_address(monkeypatch):
    Google(refuse={"G2 Gozen"}).install(monkeypatch)
    cur: dict = {}
    for n in range(3):
        out = rss.collect_rss([GN], now=NOW + timedelta(minutes=15 * n), cursors=cur)
        cur = out["cursors"]
        g2 = [i for i in out["items"] if i["title"].startswith("G2 Gozen")]
        assert (len(out["items"]), len(g2)) == ((5, 0) if n < 2 else (6, 1))
    assert g2[0]["url"].startswith("https://news.google.com/rss/articles/CBMi") and "?" not in g2[0]["url"]
    assert g2[0]["author"] == "Sheep Esports"


def test_google_refusing_every_unwrap_is_one_error_row(monkeypatch):
    Google(refuse={""}).install(monkeypatch)
    out = rss.collect_rss([GN], now=NOW, cursors={})
    assert out["items"] == [] and out["errors"] == [
        {"source": "rss:googlenews", "error": "Google News: 6 links not unwrapped (HTTP 429 from Google's batchexecute)"}]


def test_an_old_style_id_is_decoded_without_a_request():
    url = "https://www.sheepesports.com/en/articles/old-style/en"
    raw = b"\x08\x13\x22" + bytes([len(url)]) + url.encode() + b"\xd2\x01\x00"
    aid = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    assert gnews.decode(aid) == url
    current = rss.parse_feed(FEED)[0]["link"].split("/articles/")[1].split("?")[0]
    assert gnews.decode(current) == ""


def test_headlines_lose_googles_site_tail_only():
    assert gnews.headline("Starry joins Trace Esports - Sheep Esports", "Sheep Esports") == "Starry joins Trace Esports"
    assert gnews.headline("Sheep Esports", "Sheep Esports") == "Sheep Esports"
    assert gnews.headline("A - B - Pley.gg", "Pley.gg") == "A - B"


def test_a_rows_own_sites_list_replaces_the_default(monkeypatch):
    Google().install(monkeypatch)
    out = rss.collect_rss([{**GN, "sites": ["pley.gg"]}], now=NOW, cursors={})
    assert {i["author"] for i in out["items"]} == {"Pley.gg"}


def test_the_source_row_ships_off_and_credits_the_site():
    row = ROWS["rss:googlenews"]
    assert row["enabled"] is False and row["tier"] == "trusted_report" and row["lane"] == "rss"
    assert gnews.is_gnews(row) and not gnews.is_gnews(ROWS["rss:vlr"])
    from news._resolve import attribution_for
    assert attribution_for(certainty="reported", tier="trusted_report", credited=[], lane="rss",
                           source_key="rss:googlenews", author="Sheep Esports") == "[Sheep Esports]"
