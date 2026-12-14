"""End to end for the round 2 sources: the REAL tick with the VLR forum, Riot's two news pages, Reddit (through
Arctic Shift), Liquipedia's transfer portal through the relay and the birthday cards switched on, answered from
the pages recorded on 14 Dec (tests/news/fixtures), alongside test_tick_e2e.py's X page, RSS feeds, Flickr and
Claude. The Reddit day is moved back 36 h 37 min 30 s, so its newest post lands just before the clock.

The clock is 12 Dec 2026, 14:00 UTC: AAAAY's birthday, a day after Riot's newest cards and an hour after RRQ
announced xavi8k on X, the post Liquipedia's portal cites for that move.
"""
from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from urllib.parse import quote

import pytest
import requests

import app as engine_app
import news.claude
import news.lptransfers
import news.photos
import news.reddit
import news.vlrforum
import news.x
from desk import board, settings
from desk.context import Desk
from desk.drafts import get_draft
from desk.images import MemoryImages
from desk.store import ITEMS, MemoryStore
from desk.tick import run_tick
from tests.e2e import test_tick_e2e as base
from tests.news.conftest import FIXTURES, FakeResponse

NOW = datetime(2026, 12, 12, 14, 0, tzinfo=timezone.utc)
SHIFT_S = int((datetime(2026, 12, 14, 2, 37, 30, tzinfo=timezone.utc) - NOW).total_seconds())


def arctic_day(name: str) -> dict:
    data = json.loads((FIXTURES / name).read_text())["data"]
    return {"data": [{**p, "created_utc": p["created_utc"] - SHIFT_S, "retrieved_on": p["retrieved_on"] - SHIFT_S}
                     for p in data]}
RELAY = "https://relay.example.workers.dev"
RELAY_KEY = "relay-e2e-0000000000000000"
XAVI_TWEET = "2131735827382501807"
PAGES = {
    news.vlrforum.LIST_URL: "vlr_forums_new.html",
    "https://www.vlr.gg/794362/kru-is-contract-jailing-less": "vlr_thread_794362.html",
    "https://www.vlr.gg/799536/sato-got-banned": "vlr_thread_799536.html",
    "https://www.vlr.gg/798840/prx-in-for-rbhg-sheep-reports": "vlr_thread_798840.html",
    "https://playvalorant.com/en-us/news/": "riot_playvalorant_news.html",
    "https://valorantesports.com/en-US/news": "riot_valorantesports_news.html",
}
SHANGHAI = ("SHANGHAI, CHINA", "the Shanghai Oriental Sports Center", "Shanghai, China", "Lintao Zhang")
AAAAY_1 = base.flickr_photo("55061230011", "AAAAY of FunPlus Phoenix is seen on stage during VCT China Stage 2",
                            "July 12, 2026", "2026-07-12 15:12:44", 1365, 2048, "vct china fpx aaaay", SHANGHAI)
AAAAY_2 = base.flickr_photo("55052220012", "AAAAY of FunPlus Phoenix reacts on stage during VCT China Stage 1",
                            "April 26, 2026", "2026-04-26 18:40:02", 1365, 2048, "vct china fpx aaaay", SHANGHAI)


class SourcesNet(base.Net):
    def __init__(self, clock) -> None:
        super().__init__(clock)
        haberci = next(t for t in self.tweets if t["author"]["userName"] == "valohabercisi")
        rrq = copy.deepcopy(haberci)
        rrq["author"].update(userName="teamrrqofficial", name="Team RRQ")
        self.tweets.append(base.tweet(rrq, XAVI_TWEET, "Welcome to the family, xavi8k! #RRQVALORANT",
                                      datetime(2026, 12, 12, 13, 0, 1, tzinfo=timezone.utc)))
        self.photos += [AAAAY_1, AAAAY_2]

    def get(self, url, params=None, headers=None, timeout=None, **kw):
        if url in PAGES:
            self.log.append(("page", url))
            return FakeResponse(200, text=(FIXTURES / PAGES[url]).read_text())
        if url.startswith(RELAY + "/fetch?url="):
            self.log.append(("relay", url))
            assert (headers or {}).get("x-relay-key") == RELAY_KEY
            assert url == f"{RELAY}/fetch?url={quote(news.lptransfers.API, safe='')}", url
            return FakeResponse(200, json.loads((FIXTURES / "lp_portal_transfers.json").read_text()))
        if url.startswith(news.reddit.ARCTIC_URL + "?"):
            self.log.append(("arctic", url))
            name = "arctic_vc_24h.json" if "subreddit=ValorantCompetitive&" in url else "arctic_valorant_page.json"
            data = sorted(arctic_day(name)["data"], key=lambda p: -p["created_utc"])
            if "&before=" in url:                                       # the archive pages 25 at a time
                cut = int(url.rsplit("&before=", 1)[1])
                data = [p for p in data if p["created_utc"] < cut]
            return FakeResponse(200, {"data": data[:news.reddit.ARCTIC_LIMIT]})
        if "reddit.com" in url:
            raise AssertionError("Reddit itself refuses the desk: the archive answers instead")
        return super().get(url, params=params, headers=headers, timeout=timeout, **kw)


@pytest.fixture
def net(monkeypatch) -> SourcesNet:
    n = SourcesNet(base.Clock(NOW))
    monkeypatch.setattr(requests, "get", n.get)
    monkeypatch.setattr(requests, "post", n.post)
    monkeypatch.setattr(news.x, "_sleep", n.sleep)
    monkeypatch.setattr(news.x, "_wall", lambda: 1_789_000_050.0)
    monkeypatch.setattr(news.photos, "_sleep", n.sleep)
    monkeypatch.setattr(news.claude, "_sleep", n.sleep)
    monkeypatch.setattr(news.vlrforum, "_sleep", n.sleep)
    monkeypatch.setattr(news.reddit, "_sleep", n.sleep)
    monkeypatch.setattr(news.lptransfers, "_last", {"at": float("-inf")})
    monkeypatch.setenv("RELAY_URL", RELAY)
    monkeypatch.setenv("RELAY_KEY", RELAY_KEY)
    return n


@pytest.fixture
def desk(net):
    d = Desk(MemoryStore(), MemoryImages(), dict(base.ENV), clock=net.clock)
    settings.save(d.store, {"vlrForumOn": True, "riotNewsOn": True, "lpTransfersOn": True, "birthdaysOn": True,
                            "redditOn": True})
    engine_app.set_desk(d)
    yield d
    engine_app.set_desk(None)


def test_one_tick_reads_every_new_source(desk, net):
    out = run_tick(desk)
    assert out["ok"] and out["full"], out
    health = board.get(desk, "/board/health")
    assert health["errors"] == [], health["errors"]
    pages = [w for s, w in net.log if s == "page"]
    assert pages == [news.vlrforum.LIST_URL, "https://www.vlr.gg/794362/kru-is-contract-jailing-less",
                     "https://www.vlr.gg/798840/prx-in-for-rbhg-sheep-reports",
                     "https://www.vlr.gg/799536/sato-got-banned",
                     "https://playvalorant.com/en-us/news/", "https://valorantesports.com/en-US/news"]
    assert net.count("relay") == 1 and net.count("rss") == len(net.feeds)
    items = {k: v for k, v in ((r.pop("_id"), r) for r in desk.store.query(ITEMS))}

    # VLR forums: two threads kept (the third owned up to a lie), both older than a day by their own pages
    forum = {k: (v["status"], v["reason"]) for k, v in items.items() if k.startswith("vlrforum:")}
    assert set(forum) == {"vlrforum:794362", "vlrforum:799536"}
    assert all(status == "skipped" and reason.startswith("stale") for status, reason in forum.values())
    assert items["vlrforum:799536"]["item"]["text"].endswith("[an X post by @LeviatanGG from 30 Oct 2025]")

    # Riot: the article on both sites is stored once; the prefilter leaves out what is older than the desk's
    # newsMaxAgeHours (12 h; the 36 h the module reads back only matters when the desk was down)
    riot = sorted((v["item"]["posted_at"], v["status"], v["reason"]) for k, v in items.items() if k.startswith("riot:"))
    assert riot == [("2026-12-11T02:30:00.000Z", "skipped", "stale: 36h old"),
                    ("2026-12-11T04:00:00.000Z", "skipped", "stale: 34h old"),
                    ("2026-12-11T18:00:00.000Z", "skipped", "stale: 20h old")]

    # Liquipedia: xavi8k's move cites RRQ's post, which the X sweep read in the same tick
    moves = {k: v for k, v in items.items() if k.startswith("lptransfers:")}
    xavi = next(v for v in moves.values() if "xavi8k" in v["item"]["text"])
    assert (xavi["status"], xavi["reason"]) == ("skipped", f"already read as x:{XAVI_TWEET}")
    assert items[f"x:{XAVI_TWEET}"]["author"] == "teamrrqofficial"
    assert xavi["item"]["text"] == ("xavi8k 🇵🇭 has joined Rex Regum Qeon on 12 December 2026.\n"
                                    f"Announced: https://x.com/teamrrqofficial/status/{XAVI_TWEET}")

    # The birthday card: n8n's words, two photos of the player
    [card] = [d for d in board.get(desk, "/board/feed")["drafts"] if d["caption"].startswith("🎂")]
    assert card["caption"] == "🎂 Dragon Ranger Gaming 🇨🇳's AAAAY 🇨🇳 turns 24 today"   # DRG since 2 Dec 2026
    doc = get_draft(desk, card["id"])
    assert doc["via"] == "birthday" and doc["photoSubject"] == "AAAAY"
    shots = {doc["photos"]["1"]["url"], doc["photos"]["2"]["url"]}
    assert shots == {AAAAY_1["url_k"], AAAAY_2["url_k"]}

    # Reddit through Arctic Shift: the 9 kept posts of the desk's newsMaxAgeHours (12 h; the module reads 24 h
    # alone); the prefilter sends all but two "questions" to triage
    reddit_items = {k: v for k, v in items.items() if k.startswith("reddit:")}
    assert len(reddit_items) == 9 and net.count("arctic") == 2               # one page from each subreddit
    assert items["reddit:1ykbdm5"]["item"]["title"] == "Riot not to continue with Ender [News]"
    assert items["reddit:1ykbdm5"]["status"] != "skipped"
    assert sorted(k for k, v in reddit_items.items() if v["status"] == "skipped") == ["reddit:1yjxg96", "reddit:1yk1yjc"]

    notes = {r["lane"]: r["note"] for r in health["lanes"]}
    assert notes["vlrforum"] == "2 items from 1 checks." and notes["riot"] == "3 items from 2 checks."
    assert notes["birthdays"] == "1 birthday card on 2026-12-12: AAAAY."
    assert notes["reddit"] == "9 items from 2 checks."

    # Two minutes later nothing is read again but X's fast sweep
    net.clock.advance(minutes=2)
    before = len(net.log)
    out2 = run_tick(desk)
    assert out2["ok"] and not out2["full"] and out2["drafted"] == 0
    assert {s for s, _ in net.log[before:]} == {"x"}
