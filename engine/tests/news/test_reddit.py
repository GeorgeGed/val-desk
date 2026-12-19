"""reddit.py: what is kept, the item shape, the Arctic Shift route, Reddit's own route (relay) and refusals.

Reddit refused every request the lane could make on 14 Dec (the Mac, and the relay's Cloudflare address), so
no live Reddit listing could be recorded. reddit_vc_new.json is eleven real r/ValorantCompetitive posts from
13 Oct 2026 (PullPush's archive copy, Reddit's own field names) in Reddit's listing envelope;
reddit_blocked.html is the page Reddit sent the relay on 14 Dec.
arctic_vc_24h.json is Arctic Shift's real answer on 14 Dec 02:37 UTC for r/ValorantCompetitive's last 24 h
(31 posts, the desk's ARCTIC_FIELDS); arctic_valorant_page.json is 12 of the 100 r/VALORANT posts it gave for
the same window (the only Esports one and the eleven newest).
"""
from __future__ import annotations

import re

import json
from datetime import datetime, timezone
from urllib.parse import quote

import pytest
import requests

from news import reddit, relay
from tests.news.conftest import FIXTURES, FakeResponse, Recorder

NOW = datetime(2026, 10, 13, 16, 30, tzinfo=timezone.utc)
VC = {"key": "reddit:ValorantCompetitive", "kind": "reddit", "handle": "ValorantCompetitive",
      "url": "https://www.reddit.com/r/ValorantCompetitive/", "tier": "discovery", "on": True, "route": "reddit"}
VAL = {**VC, "key": "reddit:VALORANT", "handle": "VALORANT", "url": "https://www.reddit.com/r/VALORANT/"}
AVC = {k: v for k, v in VC.items() if k != "route"}                        # the default route: Arctic Shift
AVAL = {k: v for k, v in VAL.items() if k != "route"}
LISTING = json.loads((FIXTURES / "reddit_vc_new.json").read_text())
BLOCKED = (FIXTURES / "reddit_blocked.html").read_text()
ARCTIC_VC = json.loads((FIXTURES / "arctic_vc_24h.json").read_text())
ARCTIC_VAL = json.loads((FIXTURES / "arctic_valorant_page.json").read_text())
DEC14 = datetime(2026, 12, 14, 2, 37, 30, tzinfo=timezone.utc)


def posts() -> list[dict]:
    return [c["data"] for c in LISTING["data"]["children"]]


def answer(body=LISTING, status=200, ctype="application/json; charset=UTF-8"):
    r = FakeResponse(status, body, text=None if isinstance(body, dict) else body)
    r.headers = {"content-type": ctype}
    return r


@pytest.fixture(autouse=True)
def _relay_off(monkeypatch):
    monkeypatch.delenv("RELAY_URL", raising=False)
    monkeypatch.delenv("RELAY_KEY", raising=False)


def test_what_is_kept_from_the_real_posts():
    kept = [p["title"][:40] for p in posts() if reddit.keep_post(p, official_only=False)[0]]
    assert kept == ["Dambi on the difference between AMER and",      # an image with 149 votes
                    "Plat Chat is happening Live in Shanghai ",      # News flair, 73 votes
                    "[Sheep Esports] Sources: Proxh set to jo",      # a news site link, 18 votes
                    "Patch Notes - 13.08",                           # Riot's link, 1 vote
                    "[SHEEP ESPORTS] Sources: VALORANT VCT Ch",      # a news site link, 1 vote
                    'T1 izu: "We tried to figure out our iden']      # Hotspawn interview
    why = {p["title"][:30]: reddit.keep_post(p, official_only=False)[1] for p in posts()}
    assert why["DRG Content Creator/Socials sa"] == "flair Fluff"
    assert why["VCT officials have corrected t"] == "own post or Reddit-hosted image below the score bar"
    assert why["[ Removed by moderator ]"] == "removed"
    assert why["what has been the best match a"] == "flair Question"


def test_r_valorant_keeps_only_riot_and_news_flairs():
    kept = [(p["id"], p["link_flair_text"]) for p in posts() if reddit.keep_post(p, official_only=True)[0]]
    assert kept == [("1x50plx", "News"), ("1x4zn6i", "🟢 Green News Source"), ("1x4xb4v", "Riot Official")]
    # r/VALORANT's Esports flair: on 14 Dec its only post was a team's recruitment ad
    recruit = next(p for p in ARCTIC_VAL["data"] if p["link_flair_text"] == "Esports")
    assert recruit["title"].startswith("Xsplit Esports | VALORANT Competitive Roster Recruitment")
    assert [reddit.keep_post(p, official_only=True)[0] for p in ARCTIC_VAL["data"]] == [False] * 12
    image = next(p for p in posts() if p["id"] == "1x50uau")
    assert reddit.keep_post(image, official_only=True) == (False, "not an official or news flair")
    assert reddit.keep_post({**image, "distinguished": "admin"}, official_only=True) == (True, "")


def test_item_shape_and_echoes():
    sheep = next(p for p in posts() if p["id"] == "1x4zn6i")
    it = reddit.normalize_post(sheep, VC)
    assert it["key"] == "reddit:1x4zn6i" and it["lane"] == "reddit" and it["source_key"] == "reddit:ValorantCompetitive"
    assert it["author"] == "r/ValorantCompetitive" and it["posted_at"] == "2026-10-13T15:26:14.000Z"
    assert it["url"] == "https://www.reddit.com" + sheep["permalink"]
    assert it["title"].endswith(" [🟢 Green News Source]")
    assert it["text"].endswith("\nLink: " + sheep["url"])
    assert it["echo_of"] == ["rss:" + __import__("hashlib").sha1(sheep["url"].encode()).hexdigest()]
    image = reddit.normalize_post(next(p for p in posts() if p["id"] == "1x50uau"), VC)
    assert "Link:" not in image["text"] and image["echo_of"] == []           # i.redd.it is Reddit's own


def test_old_tweet_links_in_a_post_are_written_as_words():
    p = {"id": "t1", "title": "Sources: Less to MIBR", "is_self": True, "score": 90, "created_utc": 1795652931,
         "selftext": "per https://x.com/LeviatanGG/status/1983978946673963453", "permalink": "/r/x/comments/t1/"}
    it = reddit.normalize_post(p, VC)
    assert it["text"] == "Sources: Less to MIBR\nper [an X post by @LeviatanGG from 30 Oct 2025]"
    assert it["echo_of"] == ["x:1983978946673963453"]


def test_collect_reads_new_and_rising_once_each(monkeypatch):
    net = Recorder(lambda c: answer())
    monkeypatch.setattr(requests, "get", net)
    out = reddit.collect_reddit([VC], now=NOW, cursors={})
    assert [c["url"] for c in net.calls] == [
        "https://www.reddit.com/r/ValorantCompetitive/new.json?limit=50&raw_json=1",
        "https://www.reddit.com/r/ValorantCompetitive/rising.json?limit=50&raw_json=1"]
    assert net.calls[0]["headers"]["User-Agent"] == reddit.USER_AGENT
    assert len(out["items"]) == 6 and out["stats"] == [
        {"key": "reddit:ValorantCompetitive", "ok": True, "at": "2026-10-13T16:30:00.000Z", "error": None, "items": 6}]
    late = reddit.collect_reddit([VC], now=datetime(2026, 10, 15, 0, 0, tzinfo=timezone.utc), cursors={})
    assert late["items"] == []                                             # older than 26 h


def test_through_the_relay_when_it_is_on(monkeypatch):
    monkeypatch.setenv("RELAY_URL", "https://relay.example.workers.dev")
    monkeypatch.setenv("RELAY_KEY", "relay-test-key-0000")
    net = Recorder(lambda c: answer())
    monkeypatch.setattr(requests, "get", net)
    out = reddit.collect_reddit([VAL], now=NOW, cursors={})
    assert [c["url"] for c in net.calls] == [
        "https://relay.example.workers.dev/fetch?url=" + quote(reddit.listing_url("VALORANT", listing), safe="")
        for listing in ("new", "hot")]
    assert net.calls[0]["headers"] == {"x-relay-key": "relay-test-key-0000", "Accept": "application/json"}
    assert [i["key"] for i in out["items"]] == ["reddit:1x50plx", "reddit:1x4zn6i", "reddit:1x4xb4v"]  # once each
    assert relay.relay_on()


@pytest.mark.parametrize("resp", [answer(BLOCKED, ctype="text/html; charset=utf-8"), answer({"message": "Too Many Requests"}, 429),
                                  answer({"reason": "blocked"}, 403)])
def test_a_refusal_rests_the_lane_for_an_hour(monkeypatch, resp):
    net = Recorder(lambda c: resp)
    monkeypatch.setattr(requests, "get", net)
    out = reddit.collect_reddit([VC, VAL], now=NOW, cursors={})
    assert len(net.calls) == 1 and out["items"] == []
    assert out["cursors"]["reddit:pause_until"] == "2026-10-13T17:30:00.000Z"
    assert [s["key"] for s in out["stats"]] == ["reddit:ValorantCompetitive", "reddit:VALORANT"]
    assert all(not s["ok"] and s["error"].startswith("Reddit refused the desk (") for s in out["stats"])
    assert len(out["errors"]) == 1
    rested = reddit.collect_reddit([VC, VAL], now=NOW, cursors=out["cursors"])
    assert len(net.calls) == 1 and rested["errors"] == []
    assert rested["stats"][0]["error"] == "resting until 17:30 UTC after Reddit refused the desk"


# ── Arctic Shift (the default route) ─────────────────────────────────────────
def arctic(body, status=200, reset=None):
    r = FakeResponse(status, body)
    r.headers = {"content-type": "application/json; charset=utf-8",
                 **({"x-ratelimit-reset": str(reset)} if reset is not None else {})}
    return r


@pytest.fixture
def no_sleep(monkeypatch):
    slept = []
    monkeypatch.setattr(reddit, "_sleep", slept.append)
    return slept


def test_a_real_day_of_r_valorantcompetitive():
    kept = sorted((p["created_utc"], p["title"]) for p in ARCTIC_VC["data"] if reddit.keep_post(p, official_only=False)[0])
    assert [t for _, t in kept] == [
        "May be Ender's last time casting",                       # Esports flair, a Reddit-hosted image
        "SypherPK's Valorant Caster Debut at Red Bull Home Ground 2026",
        "Tarik's Casting Debut at Red Bull Home Ground 2026",
        "Fancy United's insane buyouts for GAM Esports",          # Discussion, past the score bar (65)
        "Ultra Low-Sens Players",
        "This was South american FPS' best year ever",
        "Sacy Asks Sacy about Coaching Valorant",
        "RBHG Streamer Showmatch Players",
        "Pacific Draw results", "EMEA Draw Results", "EMEA Kickoff Draw Results", "Americas Draw Results",
        "Riot not to continue with Ender"]                        # News flair, 1 vote 28 minutes in
    why = {p["title"][:40]: reddit.keep_post(p, official_only=False)[1] for p in ARCTIC_VC["data"]}
    assert why["Red Bull Home Ground / Grand Final / Liv"] == "megathread"
    assert why["Fancy United's buyout conditions for GAM"] == "own post or Reddit-hosted image below the score bar"
    assert why["FNC marteen filthy Jett ace vs LOUD"] == "flair Highlights"


def test_an_archive_post_becomes_an_item():
    ender = next(p for p in ARCTIC_VC["data"] if p["id"] == "1ykbdm5")
    it = reddit.normalize_post(ender, AVC)
    assert it["key"] == "reddit:1ykbdm5" and it["source_key"] == "reddit:ValorantCompetitive"
    assert it["url"] == "https://www.reddit.com/r/ValorantCompetitive/comments/1ykbdm5/"
    assert it["text"] == "Riot not to continue with Ender" and it["title"] == "Riot not to continue with Ender [News]"
    assert it["posted_at"] == "2026-12-14T02:04:35.000Z" and it["echo_of"] == []
    yt = reddit.normalize_post(next(p for p in ARCTIC_VC["data"] if p["id"] == "1yjqlzx"), AVC)
    assert yt["text"].endswith("\nLink: https://youtu.be/HalObTvu1d8")


def vc_pages(c):
    """The recorded day 25 posts a page, newest first, as the archive pages it (before = the oldest so far)."""
    data = sorted(ARCTIC_VC["data"], key=lambda p: -p["created_utc"])
    if "&before=" in c["url"]:
        cut = int(c["url"].rsplit("&before=", 1)[1])
        data = [p for p in data if p["created_utc"] < cut]
    return arctic({"data": data[:reddit.ARCTIC_LIMIT]})


def test_arctic_reads_a_day_then_six_hours(monkeypatch, no_sleep):
    net = Recorder(lambda c: vc_pages(c) if "ValorantCompetitive" in c["url"] else arctic(ARCTIC_VAL))
    monkeypatch.setattr(requests, "get", net)
    out = reddit.collect_reddit([AVC, AVAL], now=DEC14, cursors={})
    day = datetime(2026, 12, 13, 2, 37, 30, tzinfo=timezone.utc)
    oldest_of_25 = sorted(p["created_utc"] for p in ARCTIC_VC["data"])[-25]
    assert [c["url"] for c in net.calls] == [reddit.arctic_url("ValorantCompetitive", day),
                                              reddit.arctic_url("ValorantCompetitive", day, oldest_of_25),
                                              reddit.arctic_url("VALORANT", day)]
    assert "after=2026-12-13T02%3A37%3A30.000Z&limit=25&sort=desc&fields=id%2Ctitle" in net.calls[0]["url"]
    assert net.calls[0]["headers"]["User-Agent"] == reddit.USER_AGENT and no_sleep == [reddit.ARCTIC_GAP_S] * 2
    assert len(out["items"]) == 13 and [s["items"] for s in out["stats"]] == [13, 0]
    assert all(s["ok"] and s["error"] is None for s in out["stats"]) and out["errors"] == []
    assert out["cursors"] == {"reddit:read:valorantcompetitive": "2026-12-14T02:37:30.000Z",
                              "reddit:newest:valorantcompetitive": "2026-12-14T02:04:35.000Z",
                              "reddit:read:valorant": "2026-12-14T02:37:30.000Z",
                              "reddit:newest:valorant": "2026-12-14T02:33:45.000Z"}
    later = datetime(2026, 12, 14, 2, 42, 30, tzinfo=timezone.utc)
    reddit.collect_reddit([AVC, AVAL], now=later, cursors=out["cursors"])
    assert [c["url"] for c in net.calls[-2:]] == [     # from each one's newest post: 6 h back where scores grow,
        reddit.arctic_url("ValorantCompetitive", datetime(2026, 12, 13, 20, 4, 35, tzinfo=timezone.utc)),
        reddit.arctic_url("VALORANT", datetime(2026, 12, 14, 2, 18, 45, tzinfo=timezone.utc))]   # 15 min for flairs


def test_a_full_page_reads_the_next_older_one(monkeypatch, no_sleep):
    full = {"data": [{**ARCTIC_VAL["data"][i % 12], "id": f"p{i}", "created_utc": 1797215000 - 60 * i}
                     for i in range(reddit.ARCTIC_LIMIT)]}
    pages = iter([arctic(full), arctic({"data": ARCTIC_VAL["data"][:3]})])
    net = Recorder(lambda c: next(pages))
    monkeypatch.setattr(requests, "get", net)
    reddit.collect_reddit([AVAL], now=DEC14, cursors={})
    assert len(net.calls) == 2 and net.calls[1]["url"].endswith(f"&before={1797215000 - 60 * 24}")


def test_the_archive_busy_answer_is_tried_twice_more_asking_for_less(monkeypatch, no_sleep):
    # 14 Dec, 03:10 UTC: two quick "Timeout" answers, then the posts five seconds on. Round 3: each retry asks for
    # fewer posts a page (the archive's timeout is its own query time), and skips the run's re-read.
    busy = arctic({"data": None, "error": "Timeout. Maybe slow down a bit"}, 422, reset=33)
    answers = iter([busy, busy, arctic({"data": ARCTIC_VAL["data"][:4]})])
    net = Recorder(lambda c: next(answers))
    monkeypatch.setattr(requests, "get", net)
    read = "2026-12-14T02:20:00.000Z"
    out = reddit.collect_reddit([AVC], now=DEC14, cursors={"reddit:read:valorantcompetitive": read})
    assert len(net.calls) == 3 and out["stats"][0]["ok"]
    assert [re.search(r"limit=(\d+)", c["url"]).group(1) for c in net.calls] == ["25", "10", "5"]
    six_hours_back = reddit.arctic_url("ValorantCompetitive", datetime(2026, 12, 13, 20, 20, tzinfo=timezone.utc))
    since_last = reddit.arctic_url("ValorantCompetitive", datetime(2026, 12, 14, 2, 20, tzinfo=timezone.utc), limit=10)
    assert net.calls[0]["url"] == six_hours_back and net.calls[1]["url"] == since_last
    assert no_sleep == [5.0, 10.0]


def test_a_busy_archive_soon_after_a_read_is_a_delay_not_an_error(monkeypatch, no_sleep):
    # 16-17 Dec: 25 "Timeout" error rows, each alone: the next run, 5 or 10 minutes on, read the posts.
    busy = arctic({"data": None, "error": "Timeout. Maybe slow down a bit"}, 422, reset=33)
    monkeypatch.setattr(requests, "get", Recorder(lambda c: busy))
    recent = {"reddit:read:valorantcompetitive": "2026-12-14T02:27:30.000Z"}
    out = reddit.collect_reddit([AVC], now=DEC14, cursors=recent)
    assert out["errors"] == [] and out["stats"][0]["error"].startswith("Arctic Shift: HTTP 422")
    assert out["cursors"] == recent                 # the window stays open for the next run
    stale = {"reddit:read:valorantcompetitive": "2026-12-14T01:37:30.000Z"}   # an hour without a read: an error
    out = reddit.collect_reddit([AVC], now=DEC14, cursors=stale)
    assert [e["error"] for e in out["errors"]] == ["Arctic Shift: HTTP 422: Timeout. Maybe slow down a bit"]


def test_an_archive_still_busy_leaves_the_other_subreddit_for_the_next_run(monkeypatch, no_sleep):
    busy = arctic({"data": None, "error": "Timeout. Maybe slow down a bit"}, 422, reset=33)
    net = Recorder(lambda c: busy)
    monkeypatch.setattr(requests, "get", net)
    out = reddit.collect_reddit([AVC, AVAL], now=DEC14, cursors={})
    assert len(net.calls) == 3 and all("ValorantCompetitive" in c["url"] for c in net.calls)
    assert [s["error"] for s in out["stats"]] == ["Arctic Shift: HTTP 422: Timeout. Maybe slow down a bit",
                                                  "Arctic Shift was busy; read next run"]
    assert out["errors"] == [{"source": "reddit:ValorantCompetitive",
                              "error": "Arctic Shift: HTTP 422: Timeout. Maybe slow down a bit"}]
    assert out["cursors"] == {}                     # no pause, and both windows are kept for the next run


def test_a_429_rests_the_lane_as_long_as_the_archive_asks(monkeypatch, no_sleep):
    net = Recorder(lambda c: arctic({"data": None, "error": "rate limited"}, 429, reset=150))
    monkeypatch.setattr(requests, "get", net)
    out = reddit.collect_reddit([AVC, AVAL], now=DEC14, cursors={})
    assert len(net.calls) == 1 and out["items"] == []
    assert out["cursors"]["reddit:pause_until"] == "2026-12-14T02:40:00.000Z"
    assert [s["error"] for s in out["stats"]] == [
        "Arctic Shift asked the desk to slow down (HTTP 429); resting until 02:40 UTC"] * 2
    rested = reddit.collect_reddit([AVC, AVAL], now=DEC14, cursors=out["cursors"])
    assert len(net.calls) == 1
    assert rested["stats"][0]["error"] == "resting until 02:40 UTC after Arctic Shift asked the desk to slow down"


def test_an_archive_error_keeps_the_window_for_the_next_run(monkeypatch, no_sleep):
    answers = {"ValorantCompetitive": arctic({"data": None, "error": "Timeout. Maybe slow down a bit"}, 400),
               "VALORANT": arctic(ARCTIC_VAL)}
    net = Recorder(lambda c: answers["ValorantCompetitive" if "ValorantCompetitive" in c["url"] else "VALORANT"])
    monkeypatch.setattr(requests, "get", net)
    out = reddit.collect_reddit([AVC, AVAL], now=DEC14, cursors={})
    assert out["stats"][0]["error"] == "Arctic Shift: HTTP 400: Timeout. Maybe slow down a bit"
    assert out["stats"][1]["ok"] and "reddit:pause_until" not in out["cursors"]
    assert out["cursors"] == {"reddit:read:valorant": "2026-12-14T02:37:30.000Z",
                              "reddit:newest:valorant": "2026-12-14T02:33:45.000Z"}
    assert out["errors"] == [{"source": "reddit:ValorantCompetitive",
                              "error": "Arctic Shift: HTTP 400: Timeout. Maybe slow down a bit"}]


def test_an_archive_that_stopped_taking_in_posts_is_an_error_once_an_hour(monkeypatch, no_sleep):
    # 18 Dec 2026, 12:44 UTC: every query answered 200 with no posts; the newest r/VALORANT post the archive had was
    # from 17 Dec 18:04, so the lane said "ok" for 18 hours with nothing to read.
    newest = int(datetime(2026, 12, 17, 18, 4, tzinfo=timezone.utc).timestamp())

    def answer(c):
        if "after=" not in c["url"]:
            return arctic({"data": [{"id": "1pz0", "created_utc": newest}]})
        return arctic({"data": []})
    net = Recorder(answer)
    monkeypatch.setattr(requests, "get", net)
    now = datetime(2026, 12, 18, 12, 44, tzinfo=timezone.utc)
    out = reddit.collect_reddit([AVC, AVAL], now=now, cursors={})
    assert [s["ok"] for s in out["stats"]] == [True, True]
    assert out["errors"] == [{"source": "reddit", "error": "Arctic Shift has taken in no Reddit post since 17 Dec "
                                                           "18:04 UTC (18 h, newest r/VALORANT post): Reddit news is "
                                                           "not reaching the desk"}]
    # Phase 10: each subreddit's newest post is asked for once (two reads gave none) and kept; the stop is the lane's
    # note on every run, and an error row once an hour.
    assert sum("after=" not in c["url"] for c in net.calls) == 2
    assert out["cursors"]["reddit:newest:valorant"] == out["cursors"]["reddit:newest:valorantcompetitive"] \
        == "2026-12-17T18:04:00.000Z"
    note = ("No Reddit news: Arctic Shift has taken in no Reddit post since 17 Dec 18:04 UTC (18 h, newest r/VALORANT "
            "post).")
    assert out["note"] == note
    again = reddit.collect_reddit([AVC, AVAL], now=now.replace(minute=54), cursors=out["cursors"])
    assert again["errors"] == [] and sum("after=" not in c["url"] for c in net.calls) == 2
    assert again["note"] == note
    # A fresh archive with a quiet window says nothing.
    newest = int(datetime(2026, 12, 18, 12, 30, tzinfo=timezone.utc).timestamp())
    fresh = reddit.collect_reddit([AVC, AVAL], now=now, cursors={})
    assert fresh["errors"] == [] and "note" not in fresh


def test_after_the_stall_the_first_read_reaches_back_news_max_age_hours_and_no_further(monkeypatch, no_sleep):
    # Phase 10, 19 Dec 2026: the archive has taken in nothing since 17 Dec 18:10 UTC. Each empty read moved the last
    # read on, so on the archive's return r/ValorantCompetitive would have been read 6 h back and r/VALORANT 15 min.
    # Now the window runs from the newest post the archive has given: newsMaxAgeHours (12 h) while it is stopped,
    # and what it takes in late (a backfill) counts only from there.
    from urllib.parse import parse_qs, urlsplit

    def at(*a):
        return int(datetime(*a, tzinfo=timezone.utc).timestamp())
    kept = [p for p in ARCTIC_VC["data"] if reddit.keep_post(p, official_only=False)[0]]
    before_stall = {**kept[0], "created_utc": at(2026, 12, 17, 17, 52, 55)}
    held = {"ValorantCompetitive": [before_stall],
            "VALORANT": [{**ARCTIC_VAL["data"][0], "created_utc": at(2026, 12, 17, 18, 4, 53)}]}

    def archive(c):
        q = {k: v[0] for k, v in parse_qs(urlsplit(c["url"]).query).items()}
        posts = sorted(held[q["subreddit"]], key=lambda p: -p["created_utc"])
        if "after" in q:
            after = datetime.fromisoformat(q["after"].replace("Z", "+00:00")).timestamp()
            posts = [p for p in posts if p["created_utc"] > after]
        if "before" in q:
            posts = [p for p in posts if p["created_utc"] < int(q["before"])]
        return arctic({"data": posts[:int(q["limit"])]})
    net = Recorder(archive)
    monkeypatch.setattr(requests, "get", net)
    cursors = {"reddit:read:valorantcompetitive": "2026-12-19T20:20:00.000Z", "reddit:read:valorant":
               "2026-12-19T20:20:00.000Z", "reddit:stale_noted": "2026-12-19T20:05:00.000Z"}   # production, 20:27
    out = reddit.collect_reddit([AVC, AVAL], now=datetime(2026, 12, 19, 20, 27, tzinfo=timezone.utc),
                                cursors=cursors, max_age_hours=12)
    assert out["items"] == [] and out["errors"] == []                    # the hour's error row is already there
    assert out["note"] == ("No Reddit news: Arctic Shift has taken in no Reddit post since 17 Dec 18:04 UTC (50 h, "
                           "newest r/VALORANT post).")
    assert out["cursors"]["reddit:newest:valorantcompetitive"] == "2026-12-17T17:52:55.000Z"
    assert sum("after=" not in c["url"] for c in net.calls) == 2          # each one's newest, asked once
    still = reddit.collect_reddit([AVC, AVAL], now=datetime(2026, 12, 19, 20, 37, tzinfo=timezone.utc),
                                  cursors=out["cursors"], max_age_hours=12)
    assert [c["url"] for c in net.calls[-2:]] == [                       # both at the floor, no more asking
        reddit.arctic_url("ValorantCompetitive", datetime(2026, 12, 19, 8, 37, tzinfo=timezone.utc)),
        reddit.arctic_url("VALORANT", datetime(2026, 12, 19, 8, 37, tzinfo=timezone.utc))]
    assert still["note"] == out["note"]
    # 21:00: the archive is back and catching up. A post from 18 Dec 15:00 (30 h) stays out; one from 10:00 (11 h,
    # before the old 6 h re-read) and one from 20:30 come in.
    late = [{**kept[1], "created_utc": at(2026, 12, 18, 15, 0)}, {**kept[2], "created_utc": at(2026, 12, 19, 10, 0)},
            {**kept[3], "created_utc": at(2026, 12, 19, 20, 30)}]
    held["ValorantCompetitive"] += late
    held["VALORANT"].append({**ARCTIC_VAL["data"][1], "created_utc": at(2026, 12, 19, 20, 45)})
    back = reddit.collect_reddit([AVC, AVAL], now=datetime(2026, 12, 19, 21, 0, tzinfo=timezone.utc),
                                 cursors=still["cursors"], max_age_hours=12)
    assert [i["key"] for i in back["items"]] == [f"reddit:{kept[3]['id']}", f"reddit:{kept[2]['id']}"]
    assert "note" not in back and back["errors"] == []
    assert back["cursors"]["reddit:newest:valorantcompetitive"] == "2026-12-19T20:30:00.000Z"
    reddit.collect_reddit([AVC, AVAL], now=datetime(2026, 12, 19, 21, 5, tzinfo=timezone.utc),
                          cursors=back["cursors"], max_age_hours=12)
    assert net.calls[-2]["url"] == reddit.arctic_url(                    # and the usual 6 h re-read again
        "ValorantCompetitive", datetime(2026, 12, 19, 14, 30, tzinfo=timezone.utc))
