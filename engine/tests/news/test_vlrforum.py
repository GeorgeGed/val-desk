"""vlrforum.py: news-like thread titles, the listing and thread pages (recorded 14 Dec), the two guards."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
import requests

from news import vlrforum
from tests.news.conftest import FIXTURES, FakeResponse, Recorder

NOW = datetime(2026, 12, 14, 2, 13, tzinfo=timezone.utc)
SRC = {"key": "vlrforum:vlr", "kind": "vlrforum", "handle": "VLR forums", "url": vlrforum.LIST_URL,
       "tier": "discovery", "on": True}


def page(name: str) -> str:
    return (FIXTURES / name).read_text()


@pytest.fixture(autouse=True)
def _no_gap(monkeypatch):
    monkeypatch.setattr(vlrforum, "_sleep", lambda s: None)


def site(missing: set[str] | None = None):
    """vlr.gg: the recorded listing and thread pages."""
    def handler(call):
        url = call["url"]
        if url == vlrforum.LIST_URL:
            return FakeResponse(200, text=page("vlr_forums_new.html"))
        tid = url.rsplit("/", 2)[-2]
        if tid in (missing or set()):
            return FakeResponse(404, text="")
        try:
            return FakeResponse(200, text=page(f"vlr_thread_{tid}.html"))
        except FileNotFoundError:
            raise AssertionError(f"the forum read a thread it should have skipped: {url}")
    return Recorder(handler)


# n8n's VLR 22 history (Neon, read 14 Dec): titles it turned into posts or leads, and fan chatter.
NEWS = ["Sato got banned", "KRU is contract jailing Less", "NAVI handed four-year ban following CQ cheating",
        "primmie CANT join prx", "GEKKO NERFED", "T1 moving to VCT americas", "VCT EMEA partner teams revealed for 2027",
        "ENVY allows nightz to explore options", "waddle set to leave PCIFIC Esports", "nightz LFT",
        "Evil Geniuses to cease operations", "Cloud9 exits Valorant", "PRX IN FOR RBHG Sheep Reports",
        "Aurora Gaming benches B1SK and chiwa", "FNATIC adds ANGE1 as head coach and ShadoW as assistant coach",
        "[Rumour] Boaster to join Karmine Corp", "Sources: zekken signs with NRG", "100T PRAC SCHEDULE LEAKED"]
CHATTER = ["nrg ideal roster", "bans in pro play", "we should ban rookies entering vct", "MIBR best case Roster",
           'Both of fnatic\'s IGL\'s are named "Jake"', "My 2027 SEN roster", "This SEN roster would cook",
           "Guys, I got the perfect Sen roster atp", "What is the M8 Koshmaras rumour?", "Champs has officially started",
           "100T vs VIT Grand final confirmed", "EMEA Must sign list", "Marteen is a cheatcode", "Kaajak",
           "Imagine if Leaf", "Would you rather?", "One dude in X asked to explain Boaster leaving FNC"]


@pytest.mark.parametrize("title", NEWS)
def test_news_titles_are_kept(title):
    assert vlrforum.news_like(title)


@pytest.mark.parametrize("title", CHATTER)
def test_chatter_titles_are_not(title):
    assert not vlrforum.news_like(title)


def test_listing_parses_every_thread_with_its_forum_and_age():
    threads = vlrforum.parse_threads(page("vlr_forums_new.html"), NOW)
    assert len(threads) == 15
    first = threads[0]
    assert (first["id"], first["forum"], first["title"], first["url"]) == \
        (802045, "valorant-discussion", "Kaajak", "https://www.vlr.gg/802045/kaajak")
    assert first["posted"] == datetime(2026, 12, 14, 2, 12, 56, tzinfo=timezone.utc)     # "4 seconds ago"
    article = next(t for t in threads if t["id"] == 801994)
    assert article["forum"] == "" and article["title"] == "VCT Americas Kickoff opening matches drawn"
    assert next(t for t in threads if t["id"] == 802035)["forum"] == "off-topic"
    assert [t["id"] for t in threads if t["forum"] and vlrforum.news_like(t["title"])] == [794362, 799536, 798840]


def test_thread_page_gives_the_opening_post_and_its_exact_time():
    body, posted = vlrforum.parse_thread(page("vlr_thread_794362.html"))
    assert posted == datetime(2026, 11, 25, 23, 27, tzinfo=timezone.utc)
    assert body.startswith("https://x.com/brunopovoleri/status/2125732058584547480\n")
    assert "talks between MIBR and KRU have paused" in body
    assert "October, 2025" not in vlrforum.parse_thread(page("vlr_thread_799536.html"))[0]    # the reply, not read
    assert vlrforum.parse_post_time("Dec 14, 2026 at 1:34 AM GMT") == datetime(2026, 12, 14, 1, 34, tzinfo=timezone.utc)


def test_old_x_links_are_written_as_words():
    body, posted = vlrforum.parse_thread(page("vlr_thread_799536.html"))
    assert vlrforum.tweet_time("1983978946673963453").date().isoformat() == "2025-10-30"
    assert vlrforum.quiet_old_links(body, posted) == "G2 is soo done 🥀\n[an X post by @LeviatanGG from 30 Oct 2025]"
    fresh, posted = vlrforum.parse_thread(page("vlr_thread_794362.html"))
    assert vlrforum.quiet_old_links(fresh, posted) == fresh                   # 4 minutes and 4 hours old: kept


def test_collect_reads_new_news_threads_and_drops_the_joke(monkeypatch):
    net = site()
    monkeypatch.setattr(requests, "get", net)
    out = vlrforum.collect_vlrforum([SRC], now=NOW, cursors={})
    assert out["errors"] == [] and out["stats"][0]["ok"] and out["stats"][0]["items"] == 2
    assert [c["url"] for c in net.calls] == [vlrforum.LIST_URL, "https://www.vlr.gg/794362/kru-is-contract-jailing-less",
                                             "https://www.vlr.gg/798840/prx-in-for-rbhg-sheep-reports",
                                             "https://www.vlr.gg/799536/sato-got-banned"]
    assert net.calls[0]["headers"]["User-Agent"].startswith("Mozilla/5.0 (compatible; val-desk/1.0")
    kru, sato = out["items"]
    assert kru["key"] == "vlrforum:794362" and kru["lane"] == "vlrforum" and kru["source_key"] == "vlrforum:vlr"
    assert kru["author"] == "VLR forums" and kru["posted_at"] == "2026-11-25T23:27:00.000Z"
    assert kru["text"].startswith("KRU is contract jailing Less\nhttps://x.com/brunopovoleri/status/2125732058584547480")
    assert kru["echo_of"] == ["x:2125668051441881427", "x:2125732058584547480"]
    assert sato["text"] == "Sato got banned\nG2 is soo done 🥀\n[an X post by @LeviatanGG from 30 Oct 2025]"
    assert sato["echo_of"] == ["x:1983978946673963453"]
    # every thread read, the joke too, is remembered; the chatter is never fetched
    assert out["cursors"]["vlrforum:seen"] == "794362,798840,799536"


def test_seen_threads_are_not_read_again(monkeypatch):
    net = site()
    monkeypatch.setattr(requests, "get", net)
    out = vlrforum.collect_vlrforum([SRC], now=NOW, cursors={"vlrforum:seen": "794362,798840,799536"})
    assert out["items"] == [] and [c["url"] for c in net.calls] == [vlrforum.LIST_URL]


@pytest.mark.parametrize("seen", ["", "801994"])
def test_only_threads_of_the_last_day_are_read(monkeypatch, seen):
    net = site()
    monkeypatch.setattr(requests, "get", net)
    monkeypatch.setattr(vlrforum, "MAX_AGE_HOURS", 1)              # 794362 was posted 33 minutes ago, the others 2 and 5 h
    out = vlrforum.collect_vlrforum([SRC], now=NOW, cursors={"vlrforum:seen": seen} if seen else {})
    assert [i["key"] for i in out["items"]] == ["vlrforum:794362"]


def test_a_thread_that_fails_is_tried_again(monkeypatch):
    monkeypatch.setattr(requests, "get", site(missing={"799536"}))
    out = vlrforum.collect_vlrforum([SRC], now=NOW, cursors={})
    assert [i["key"] for i in out["items"]] == ["vlrforum:794362"]
    assert out["stats"][0]["ok"] and out["stats"][0]["error"] == "1 thread pages did not load"
    assert "799536" not in out["cursors"]["vlrforum:seen"]


def test_a_capped_run_reads_the_oldest_first(monkeypatch):
    net = site()
    monkeypatch.setattr(requests, "get", net)
    out = vlrforum.collect_vlrforum([SRC], now=NOW, cursors={}, max_threads=1)
    assert [i["key"] for i in out["items"]] == ["vlrforum:794362"] and len(net.calls) == 2


def test_a_changed_page_is_an_error_not_silence(monkeypatch):
    monkeypatch.setattr(requests, "get", Recorder(lambda c: FakeResponse(200, text="<html><body>new layout</body></html>")))
    out = vlrforum.collect_vlrforum([SRC], now=NOW, cursors={"vlrforum:seen": "1"})
    assert out["items"] == [] and not out["stats"][0]["ok"]
    assert out["errors"] == [{"source": "vlrforum:vlr",
                              "error": "ValueError: no threads on the page (the layout may have changed)"}]
    monkeypatch.setattr(requests, "get", Recorder(lambda c: FakeResponse(503, text="")))
    out = vlrforum.collect_vlrforum([SRC], now=NOW, cursors={})
    assert out["errors"][0]["error"] == "ValueError: HTTP 503" and out["cursors"] == {}


def test_off_sources_read_nothing(monkeypatch):
    monkeypatch.setattr(requests, "get", Recorder(lambda c: AssertionError("no request")))
    out = vlrforum.collect_vlrforum([{**SRC, "on": False}], now=NOW, cursors={})
    assert out == {"items": [], "stats": [], "spend": [], "errors": [], "cursors": {}}
