"""news/xapi.py expand_links (intake phase 9): each t.co link in a post's words written out as the address X gives for
it, and the links X adds for photos and videos taken out. The posts are the desk's own of 16-19 Dec 2026 with the
addresses their t.co links led to (read once, one a second, 19 Dec); the entities are in the X API's shape, as the
canary's answer (fixtures/xapi_live.json) carries them. No test calls X."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
import requests

from news import relayquote, x, xapi
from news.triage import relays_report
from tests.news.conftest import FakeResponse, Recorder, fixture

NOW = datetime(2026, 12, 19, 16, 30, tzinfo=timezone.utc)
KEY = xapi.XApiKey("x-bearer-test-token-0123456789")
LIVE = fixture("xapi_live.json")["answers"][0]["body"]["data"]       # X's own: the canary's two posts


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    def offline(*a, **kw):
        raise AssertionError(f"a real request in a test: {a[:1]}")
    monkeypatch.setattr(requests, "get", offline)
    xapi.reset()
    monkeypatch.setattr(xapi, "_now", lambda: NOW)
    monkeypatch.setattr(x, "_sleep", lambda s: None)
    yield
    xapi.reset()


def url(short, expanded, display=None, **extra):
    return {"url": short, "expanded_url": expanded, "display_url": display or expanded.split("//", 1)[1][:24],
            "start": 0, "end": 23, **extra}


THESPIKEBR = ("❌ @ElevateGG_BR cai no LCQ e fica fora do #VCTAmericas 2027 Kickoff https://t.co/sUi1WkptjD",
              url("https://t.co/sUi1WkptjD",
                  "https://www.thespike.gg/br/valorant/news/valorant-elevate-eliminada-vct-americas-2027-kickoff/9436"))
VCTCN = ("Someone give this guy a Riot Buddy so that he will maybe announce where he’s going 😭 https://t.co/Bpx3HVxwEQ",
         url("https://t.co/Bpx3HVxwEQ", "https://x.com/mevius_vlr/status/2133650632435462502"))


# ── the words ─────────────────────────────────────────────────────────────────
def test_an_article_link_is_written_out_in_place():
    text, link = THESPIKEBR
    assert xapi.expand_links(text, {"urls": [link]}) == (
        "❌ @ElevateGG_BR cai no LCQ e fica fora do #VCTAmericas 2027 Kickoff "
        "https://www.thespike.gg/br/valorant/news/valorant-elevate-eliminada-vct-americas-2027-kickoff/9436")
    mid = "Read https://t.co/sUi1WkptjD now\nhttps://t.co/sUi1WkptjD"
    assert xapi.expand_links(mid, {"urls": [link]}) == (
        "Read https://www.thespike.gg/br/valorant/news/valorant-elevate-eliminada-vct-americas-2027-kickoff/9436 now\n"
        "https://www.thespike.gg/br/valorant/news/valorant-elevate-eliminada-vct-americas-2027-kickoff/9436")


def test_the_canary_posts_lose_the_links_x_adds_for_their_photos_and_video():
    bday, clip = LIVE
    assert len(bday["entities"]["urls"]) == 2                     # one t.co for both photos, listed twice
    assert xapi.expand_links(bday["text"], bday["entities"]) == (
        "Pacific’s resident dancer gets a birthday shoutout 🕺 Happy birthday, @Akame_o3!")
    assert xapi.expand_links(clip["text"], clip["entities"]) == "@Karonvlrt took on the entire site by himself 😮\u200d💨"


@pytest.mark.parametrize("link", [
    url("https://t.co/AAAAAAAAAA", "https://x.com/vctpacific/status/2134317850534044015/photo/1",
        "pic.x.com/AAAAAAAAAA"),
    url("https://t.co/AAAAAAAAAA", "https://x.com/erafps/status/2133700000000000000/video/1", "pic.x.com/AAAAAAAAAA",
        media_key="13_2133699999999999999"),                       # a video shown again from another post
    url("https://t.co/AAAAAAAAAA", "https://twitter.com/teamrrqofficial/status/2133879976688853040/photo/2"),
], ids=["pic.x.com", "media_key", "photo-url"])
def test_every_kind_of_media_link_is_taken_out(link):
    assert xapi.expand_links("Ask away, Kingdom! 💛 https://t.co/AAAAAAAAAA", {"urls": [link]}) == "Ask away, Kingdom! 💛"
    assert xapi.expand_links("Two lines\n\nhttps://t.co/AAAAAAAAAA", {"urls": [link]}) == "Two lines"


def test_a_post_of_only_its_photos_keeps_its_text_and_its_quote_still_reads_as_one():
    """RaGe1030, 16 Dec: two photos and a quote of VALORANTLeaksEN, no words of his own."""
    photo = url("https://t.co/82OptbHfDT", "https://x.com/RaGe1030/status/2133335411292529079/photo/1",
                "pic.x.com/82OptbHfDT", media_key="3_2133335400000000000")
    assert xapi.expand_links("https://t.co/82OptbHfDT", {"urls": [photo]}) == "https://t.co/82OptbHfDT"
    post = {"id": "2133335411292529079", "text": "https://t.co/82OptbHfDT", "author_id": "1", "username": "RaGe1030",
            "created_at": "2026-12-16T22:56:12.000Z", "entities": {"urls": [photo]},
            "referenced_tweets": [{"type": "quoted", "id": "2133249509312360925"}]}
    quoted = {"id": "2133249509312360925", "author_id": "2", "username": "VALORANTLeaksEN",
              "created_at": "2026-12-16T17:14:51.000Z",
              "text": "The AROS:R (All Random One Site: Replication) game mode is coming in Patch 14.00! // #VALORANT  "
                      "https://t.co/MB9UIXBwGp",
              "entities": {"urls": [url("https://t.co/MB9UIXBwGp",
                                        "https://x.com/VALORANTLeaksEN/status/2133249509312360925/photo/1",
                                        "pic.x.com/MB9UIXBwGp")]}}
    t = xapi._legacy(post, {}, {quoted["id"]: quoted})
    item = x.normalize_tweet(t, None)
    assert item["text"].startswith("https://t.co/82OptbHfDT\n\nQuoting @VALORANTLeaksEN on 2026-12-16")
    assert item["text"].endswith("is coming in Patch 14.00! // #VALORANT")      # the quoted post's photo link is out


def test_a_link_x_gives_no_address_for_stays_and_the_first_address_wins():
    text = "Lineup https://t.co/BBBBBBBBBB and https://t.co/CCCCCCCCCC"
    ents = {"urls": [url("https://t.co/CCCCCCCCCC", "https://www.vlr.gg/team/2593/fnatic"),
                     url("https://t.co/CCCCCCCCCC", "https://example.com/second")]}
    assert xapi.expand_links(text, ents) == "Lineup https://t.co/BBBBBBBBBB and https://www.vlr.gg/team/2593/fnatic"
    assert xapi.expand_links(text) == text and xapi.expand_links(text, None, {}) == text


def test_a_long_post_takes_its_links_from_the_note():
    """A long post's text is its note_tweet's; the note carries its own entities (the t.co links of the whole)."""
    note = {"text": "OFFICIAL: the full statement " + "word " * 60 + "https://t.co/DDDDDDDDDD",
            "entities": {"urls": [url("https://t.co/DDDDDDDDDD", "https://www.sheepesports.com/en/articles/x/en")]}}
    post = {"id": "2133940776115527745", "text": "OFFICIAL: the full statement word… https://t.co/EEEEEEEEEE",
            "author_id": "1", "username": "Sheep_VALORANT", "created_at": "2026-12-18T15:01:00.000Z",
            "note_tweet": note, "entities": {"urls": [url("https://t.co/EEEEEEEEEE", "https://x.com/i/web/status/1")]}}
    t = xapi._legacy(post, {}, {})
    assert t["text"].endswith("word https://www.sheepesports.com/en/articles/x/en")


def test_html_in_the_words_is_unescaped_before_the_links_are_written_out():
    post = {"id": "2133879976688853040", "text": "Q&amp;A tonight https://t.co/FFFFFFFFFF", "author_id": "1",
            "username": "teamrrqofficial", "created_at": "2026-12-18T11:00:06.000Z",
            "entities": {"urls": [url("https://t.co/FFFFFFFFFF", "https://www.youtube.com/watch?v=abc&t=10")]}}
    assert xapi._legacy(post, {}, {})["text"] == "Q&A tonight https://www.youtube.com/watch?v=abc&t=10"


# ── what the links open ───────────────────────────────────────────────────────
def test_a_linked_report_or_x_post_now_counts_as_relaying_a_report():
    """triage's cap on signal and discovery accounts, and gate 20 (news/_validate.py), ask whether the words point
    at a report: an X post or a news site. Behind a t.co link they never could."""
    for text, link in (THESPIKEBR, VCTCN):
        assert not relays_report(text)
        assert relays_report(xapi.expand_links(text, {"urls": [link]}))


def test_a_linked_x_post_names_the_clip_a_relay_shares():
    text, link = VCTCN
    item = {"key": "x:2133749778504691889", "url": "https://x.com/VCTCNPosting/status/2133749778504691889",
            "text": text, "media": []}
    assert relayquote.clip_refs(item) == ["x:2133749778504691889"]
    item["text"] = xapi.expand_links(text, {"urls": [link]})
    assert relayquote.clip_refs(item) == ["x:2133749778504691889", "x:2133650632435462502"]


def test_the_day_plan_reads_georges_links_written_out(monkeypatch):
    body = {"data": [{"id": "2134300000000000001", "text": "FNATIC are favourites tonight 👀 https://t.co/GGGGGGGGGG",
                      "created_at": "2026-12-19T15:00:00.000Z",
                      "public_metrics": {"impression_count": 1200, "like_count": 30},
                      "entities": {"urls": [url("https://t.co/GGGGGGGGGG",
                                                "https://polymarket.com/event/vct-fnatic-vs-team-heretics")]}}],
            "meta": {"result_count": 1}}
    rec = Recorder(lambda call: FakeResponse(200, body))
    monkeypatch.setattr(requests, "get", rec)
    posts, spend, errors = x.account_posts(KEY, "PolymarketVAL", hours=30, now=NOW)
    assert "entities" in rec.calls[0]["params"]["tweet.fields"]
    assert errors == [] and posts[0]["text"] == (
        "FNATIC are favourites tonight 👀 https://polymarket.com/event/vct-fnatic-vs-team-heretics")
