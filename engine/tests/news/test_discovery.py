"""news/discovery.py: Reddit and VLR-forum posts drafted from the source they link (round 3), real posts of 14-17 Dec."""
from __future__ import annotations

from news import discovery
from tests.news.conftest import FakeResponse

FNATIC = {"key": "reddit:1pfn1", "lane": "reddit", "source_key": "reddit:ValorantCompetitive",
          "author": "r/ValorantCompetitive", "url": "https://www.reddit.com/r/ValorantCompetitive/comments/1pfn1/",
          "title": "Fnatic Sold in Pre-Pack Deal, Anna Baumann Named CEO",
          "text": "Fnatic Sold in Pre-Pack Deal, Anna Baumann Named CEO\nLink: https://www.talkesport.com/business/"
                  "fnatic-sold-administration-pre-pack", "posted_at": "2026-12-14T12:15:00.000Z", "lang": ""}
VISA = {"key": "vlrforum:802557", "lane": "vlrforum", "source_key": "vlrforum:vlr", "author": "VLR forums",
        "url": "https://www.vlr.gg/802557/yfp-visa-issues", "title": "yfp visa issues",
        "text": "yfp visa issues\nhttps://x.com/1flyuh/status/2132953499034104047\n here we go again PxS emergency sub "
                "for the third time", "posted_at": "2026-12-15T21:40:00.000Z", "lang": ""}
QPERT = {"key": "reddit:1qp", "lane": "reddit", "source_key": "reddit:ValorantCompetitive",
         "author": "r/ValorantCompetitive", "url": "https://www.reddit.com/r/ValorantCompetitive/comments/1qp/",
         "text": "[Lion Esports Ari] qpert is set to join Weibo Gaming as Assistant Coach\nhttps://i.redd.it/uzqq14mex48i1."
                 "png\n\n[https://lionesports.com/article/qpert-is-set-to-join-weibo](https://lionesports.com/article/"
                 "qpert-is-set-to-join-weibo)", "posted_at": "2026-12-16T09:00:00.000Z", "lang": ""}
SELF = {"key": "reddit:1tl", "lane": "reddit", "source_key": "reddit:ValorantCompetitive",
        "author": "r/ValorantCompetitive", "url": "https://www.reddit.com/r/ValorantCompetitive/comments/1tl/",
        "text": "Team Liquid 2027 Roster Reveal\nnAts\n\nGSR\n\nKicks\n\nKamo\n\nKachoww",
        "posted_at": "2026-12-15T18:00:00.000Z", "lang": ""}
PAGE = ('<html><head><title>Fnatic sold | TalkEsport</title><meta property="og:title" content="Fnatic sold in '
        'pre-pack deal, Anna Baumann named CEO" /><meta property="og:site_name" content="TalkEsport">'
        '<meta name="description" content="The British organisation was bought out of administration &amp; keeps '
        'its VALORANT partner slot."></head></html>')


def test_the_links_a_post_carries():
    assert discovery.linked_tweet(VISA["text"]) == "https://x.com/1flyuh/status/2132953499034104047"
    assert discovery.linked_article(FNATIC["text"]).startswith("https://www.talkesport.com/business/")
    assert discovery.linked_article(QPERT["text"]) == "https://lionesports.com/article/qpert-is-set-to-join-weibo"
    assert discovery.linked_article(VISA["text"]) == "" and discovery.linked_article(SELF["text"]) == ""
    sheet = "(Rough) eDPI Data [https://docs.google.com/spreadsheets/d/1wsN/edit](https://docs.google.com/spreadsheets/d/1wsN/edit)"
    assert discovery.linked_article(sheet) == ""
    assert discovery.linked_article("LFT EU https://tracker.gg/valorant/profile/riot/x/overview") == ""


def test_an_article_counts_as_its_sites_report():
    spike = {"key": "rss:thespike", "kind": "rss", "handle": "THESPIKE.GG", "tier": "trusted_report",
             "url": "https://www.thespike.gg/rss.xml"}
    assert discovery.article_source("https://www.thespike.gg/br/valorant/news/mibr-bstrdd/9425", "Thespike",
                                    [spike]) is spike
    talk = discovery.article_source("https://www.talkesport.com/business/fnatic-sold", "TalkEsport", [spike])
    assert (talk["tier"], talk["handle"]) == ("trusted_report", "TalkEsport")
    assert discovery.article_source("https://playvalorant.com/en-us/news/dev/gg-wp/", "VALORANT")["tier"] == "official"
    assert discovery.article_source("https://southasiagaming.com/valorant/x", "Southasiagaming")["tier"] == "discovery"


def test_a_linked_tweet_is_drafted_from(seed_sources):
    asked = []

    def fetch(key, url):
        asked.append(url)
        return ({"key": "x:2132953499034104047", "lane": "x", "source_key": None, "author": "1flyuh",
                 "url": url, "text": "I won't have my visa in time for LCQ Americas", "posted_at": "2026-12-15T21:31:00Z"},
                [{"purpose": "x", "usd": 0.0003, "n": 1}], [])
    d, src, how, spend, errors = discovery.primary_item(VISA, None, x_key="k", recs=[], fetch_tweet=fetch)
    assert how == "tweet" and asked == ["https://x.com/1flyuh/status/2132953499034104047"]
    assert d["key"] == "vlrforum:802557" and d["author"] == "1flyuh" and d["text"].startswith("I won't have my visa")
    assert d["discovery_url"] == VISA["url"] and src["tier"] == "discovery" and src["handle"] == "1flyuh"
    assert spend and errors == []
    yfp = {"key": "x:YFP_gg", "kind": "x", "handle": "1flyuh", "tier": "official"}
    assert discovery.primary_item(VISA, None, x_key="k", recs=[yfp], fetch_tweet=fetch)[1] is yfp


def test_an_unreadable_link_drafts_as_reported_with_no_credit():
    def gone(key, url):
        return None, [], [{"source": "x", "error": "post not found (deleted or protected)"}]
    d, src, how, spend, errors = discovery.primary_item(VISA, None, x_key="k", fetch_tweet=gone)
    assert how == "reported" and d["author"] == "" and d["lane"] == "web" and d["source_key"] is None
    assert src == {"key": "discovery", "kind": "web", "handle": "", "tier": "discovery", "on": True}
    assert "could not be read" in errors[0]["error"]
    assert discovery.primary_item(SELF, None, x_key="k")[2] == "reported"


def test_a_linked_article_is_drafted_from_its_own_headline():
    asked = []

    def get(url, **kw):
        asked.append(url)
        return FakeResponse(200, text=PAGE, headers={"content-type": "text/html; charset=utf-8"})
    d, src, how, _, errors = discovery.primary_item(FNATIC, None, x_key="", get=get)
    assert how == "article" and len(asked) == 1 and errors == []
    assert d["title"] == "Fnatic sold in pre-pack deal, Anna Baumann named CEO" and d["author"] == "TalkEsport"
    assert d["text"].endswith("keeps its VALORANT partner slot.") and src["handle"] == "TalkEsport"
    assert src["tier"] == "trusted_report"          # a news site's article is a report, not a community post
    assert d["key"] == FNATIC["key"] and d["url"].startswith("https://www.talkesport.com/")

    def down(url, **kw):
        return FakeResponse(503, text="busy", headers={"content-type": "text/html"})
    assert discovery.primary_item(FNATIC, None, x_key="", get=down)[2] == "reported"


def test_copy_that_names_reddit_or_the_forum():
    assert discovery.names_discovery("NEW 🚨: Fnatic have been sold [r/ValorantCompetitive]") == "r/ValorantCompetitive"
    assert discovery.names_discovery("according to a Reddit post") == "Reddit"
    assert discovery.names_discovery("as a VLR forum post claims") == "VLR forum"
    assert discovery.names_discovery("NEW 🚨: Sentinels sign canezerra [@ScanVCT]") == ""
