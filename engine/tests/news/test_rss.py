"""rss.py: feed dates (BST, 12-hour clock), RSS/Atom parsing, Hotspawn filter (code/normalize.js)."""
from __future__ import annotations

from datetime import datetime, timezone

import requests

from news import rss
from news._util import iso
from tests.news.conftest import FakeResponse, Recorder


def at(h: int, m: int) -> datetime:
    return datetime(2026, 9, 30, h, m, tzinfo=timezone.utc)


def hhmm(dates):
    return [d.strftime("%H:%M") if d else "null" for d in dates]


def test_feed_dates_with_zone_names():
    assert iso(rss.parse_feed_date("Sat, 12 Sep 2026 05:30:39 BST")) == "2026-09-12T04:30:39.000Z"
    assert rss.parse_feed_date("not a date") is None
    assert iso(rss.parse_feed_date("Wed, 30 Sep 2026 03:00:00 Z")) == "2026-09-30T03:00:00.000Z"
    assert iso(rss.parse_feed_date("Sat, 12 Sep 2026 05:30:39 EDT")) == "2026-09-12T09:30:39.000Z"
    assert iso(rss.parse_feed_date("Sat, 12 Sep 2026 05:30:39 KST")) == "2026-09-11T20:30:39.000Z"
    assert iso(rss.parse_feed_date("2026-09-12T05:30:39+02:00")) == "2026-09-12T03:30:39.000Z"
    assert rss.parse_feed_date("Sat, 12 Sep 2026 05:30:39 AEST") is None, "an unknown zone is never read as UTC"
    assert rss.parse_feed_date("") is None


def test_twelve_hour_clock_is_rebuilt_from_feed_order():
    now = at(15, 30)
    assert hhmm(rss.repair_twelve_hour_clock([at(3, 17), at(3, 0), at(2, 0), at(12, 30)], now)) == \
        ["15:17", "15:00", "14:00", "12:30"]
    # a feed that shows any hour past 12 is a real 24-hour clock
    assert hhmm(rss.repair_twelve_hour_clock([at(16, 0), at(14, 0), at(9, 0)], now)) == ["16:00", "14:00", "09:00"]
    # times that already descend agree with the order
    assert hhmm(rss.repair_twelve_hour_clock([at(11, 0), at(9, 0), at(8, 0)], now)) == ["11:00", "09:00", "08:00"]
    assert hhmm(rss.repair_twelve_hour_clock([at(3, 0)], now)) == ["03:00"]
    # nothing lands in the future: read at 10:00, the 12:30 face is midnight, not noon
    assert hhmm(rss.repair_twelve_hour_clock([at(3, 17), at(2, 0), at(12, 30)], at(10, 0))) == ["03:17", "02:00", "00:30"]
    # undated rows are skipped, not counted as evidence
    assert hhmm(rss.repair_twelve_hour_clock([at(3, 17), None, at(3, 0)], now)) == ["03:17", "null", "03:00"]
    assert hhmm(rss.repair_twelve_hour_clock([at(3, 0), None, at(3, 17)], now)) == ["15:00", "null", "03:17"]


VLR_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>VLR.gg</title>
<item><title>PCIFIC to part ways with assistant coach ZaeS</title>
<link>https://www.vlr.gg/755249/pcific-to-part-ways-with-assistant-coach-zaes</link>
<description>&lt;p&gt;PCIFIC Esports &amp;amp; ZaeS have &lt;b&gt;parted ways&lt;/b&gt;.&lt;/p&gt;</description>
<pubDate>Sat, 12 Sep 2026 05:30:39 BST</pubDate></item>
<item><title>No date here</title><link>https://www.vlr.gg/1/x</link><pubDate>not a date</pubDate></item>
</channel></rss>"""

SPIKE_RSS = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>A</title><link>https://www.thespike.gg/a</link><pubDate>Wed, 30 Sep 2026 03:17:00 Z</pubDate></item>
<item><title>B</title><link>https://www.thespike.gg/b</link><pubDate>Wed, 30 Sep 2026 03:00:00 Z</pubDate></item>
<item><title>C</title><link>https://www.thespike.gg/c</link><pubDate>Wed, 30 Sep 2026 02:00:00 Z</pubDate></item>
<item><title>D</title><link>https://www.thespike.gg/d</link><pubDate>Wed, 30 Sep 2026 12:30:00 Z</pubDate></item>
</channel></rss>"""

HOTSPAWN_ATOM = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Hotspawn</title>
<entry><title>Legacy demolish G2</title><link href="https://www.hotspawn.com/counter-strike/news/legacy"/>
<category term="Short News"/><updated>2026-09-30T10:00:00Z</updated><summary>CS2 result</summary></entry>
<entry><title>Team Heretics sign a new IGL</title><link href="https://www.hotspawn.com/valorant/news/heretics"/>
<category term="Short News"/><published>2026-09-30T11:00:00Z</published><summary>VALORANT roster news</summary></entry>
</feed>"""

FEEDS = [
    {"key": "rss:vlr", "kind": "rss", "handle": "VLR.gg", "url": "https://www.vlr.gg/rss", "tier": "trusted_report"},
    {"id": "rss:thespike", "lane": "rss", "handle": "THESPIKE", "url": "https://www.thespike.gg/rss", "tier": "trusted_report", "enabled": True},
    {"key": "rss:hotspawn", "kind": "rss", "handle": "Hotspawn", "url": "https://www.hotspawn.com/feed", "tier": "trusted_report"},
    {"key": "rss:off", "kind": "rss", "handle": "Off", "url": "https://off.example/rss", "on": False},
    {"key": "x:RocketBullets", "kind": "x", "handle": "RocketBullets"},
]


def test_collect_rss_parses_repairs_and_filters(monkeypatch):
    bodies = {"https://www.vlr.gg/rss": VLR_RSS, "https://www.thespike.gg/rss": SPIKE_RSS,
              "https://www.hotspawn.com/feed": HOTSPAWN_ATOM}
    rec = Recorder(lambda call: FakeResponse(200, None, text=bodies[call["url"]]))
    monkeypatch.setattr(requests, "get", rec)
    out = rss.collect_rss(FEEDS, now=at(15, 30), cursors={})
    assert [c["url"] for c in rec.calls] == list(bodies), "only enabled RSS feeds are fetched"
    assert "val-desk" in rec.calls[0]["headers"]["User-Agent"]
    by_url = {i["url"]: i for i in out["items"]}
    vlr = by_url["https://www.vlr.gg/755249/pcific-to-part-ways-with-assistant-coach-zaes"]
    assert vlr["posted_at"] == "2026-09-12T04:30:39.000Z"
    assert vlr["title"] == "PCIFIC to part ways with assistant coach ZaeS"
    assert vlr["text"] == "PCIFIC to part ways with assistant coach ZaeS\nPCIFIC Esports & ZaeS have parted ways ."
    assert vlr["key"].startswith("rss:") and "/" not in vlr["key"] and vlr["source_key"] == "rss:vlr"
    assert by_url["https://www.vlr.gg/1/x"]["posted_at"] == ""
    spike = [by_url[f"https://www.thespike.gg/{c}"]["posted_at"][11:16] for c in "abcd"]
    assert spike == ["15:17", "15:00", "14:00", "12:30"]
    assert "https://www.hotspawn.com/counter-strike/news/legacy" not in by_url
    assert by_url["https://www.hotspawn.com/valorant/news/heretics"]["posted_at"] == "2026-09-30T11:00:00.000Z"
    assert [s["items"] for s in out["stats"]] == [2, 4, 1] and out["spend"] == [] and out["errors"] == []


def test_collect_rss_reports_a_broken_feed_and_goes_on(monkeypatch):
    def handler(call):
        if "vlr" in call["url"]:
            return FakeResponse(403, None, text="cloudflare")
        if "thespike" in call["url"]:
            return FakeResponse(200, None, text="<html>not xml")
        return FakeResponse(200, None, text=HOTSPAWN_ATOM)

    monkeypatch.setattr(requests, "get", Recorder(handler))
    out = rss.collect_rss(FEEDS, now=at(15, 30), cursors={})
    assert [e["source"] for e in out["errors"]] == ["rss:vlr", "rss:thespike"]
    assert len(out["items"]) == 1 and [s["ok"] for s in out["stats"]] == [False, False, True]
