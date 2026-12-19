"""Google News search feeds as a news source (intake phase 7, 19 Dec 2026). OWNER: intake.

A Google News feed (news.google.com/rss/search?q=VALORANT...) lists other sites' articles, and news/rss.py hands
such a feed's entries here. Each kept item is the article itself, credited to its own site (the entry's <source>,
"Sheep Esports"), never to Google, with the news.google.com link unwrapped to the article's own address and the
headline without Google's " - Site" tail.
- Only news sites are kept (SITES, or the source row's own "sites"), and never one the desk already reads through
  another RSS row: that feed brings the article with its text. Prediction markets, video and fan sites, match pages,
  guides and everything else Google lists are left out.
- Unwrapping: an id from before mid-2024 holds the address (decoded here, no request). A current "AU_yqL" id needs
  Google's article page (its data-n-a-sg signature and data-n-a-ts time) and one batchexecute call: two requests, at
  most UNWRAPS a sweep, newest first. Each address is kept in the cursors (gnews:links), so it is asked once. An item
  waits for its address and is not stored before it; after TRIES failures it keeps its news.google.com link.
- The feed itself is read every EVERY_S (15 minutes), not every 5.

The feed's own <copyright> says it is for personal, non-commercial feed readers only, so the source row ships off
(data/sources.json "enabled": false) and turning it on is George's call (docs/lanes/intake.md, phase 7).
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import time
from datetime import datetime, timedelta
from typing import Any, Callable
from urllib.parse import urlsplit

import requests

from ._util import iso, parse_when, scrub
from .types import RawItem, SourceRec

HOST = "news.google.com"
ARTICLE = re.compile(r"^https?://news\.google\.com/(?:rss/)?articles/([A-Za-z0-9_-]{16,})")
PAGE_URL = "https://news.google.com/rss/articles/{}"
BATCH_URL = "https://news.google.com/_/DotsSplashUi/data/batchexecute"
USER_AGENT = "Mozilla/5.0 (compatible; val-desk/1.0; +https://polymarket.com)"
EVERY_S = 900            # the feed is read every 15 minutes
UNWRAPS = 8              # links unwrapped a sweep (two Google requests each)
MAX_AGE_H = 26.0         # an older entry is neither unwrapped nor kept: nothing older is drafted
TRIES = 3                # a link that fails 3 times keeps its news.google.com address
CACHE_MAX = 600          # unwrapped links kept in the cursors
GAP_S = 1.0              # between two Google requests
CACHE_KEY = "gnews:links"
READ_KEY = "gnews:read:"
# News outlets that report VALORANT, from the Google News feed of 17-19 Dec 2026 and the sites Reddit linked (news/
# discovery.py NEWS_HOSTS). A source row's own "sites" list replaces this one.
SITES = ("sheepesports.com", "pley.gg", "talkesport.com", "esports.net", "invenglobal.com", "players.com.ua",
         "esports-news.co.uk", "games.gg", "insider-gaming.com", "dexerto.com", "dotesports.com", "lionesports.com",
         "gosugamers.net", "esports.gg", "upcomer.com", "egw.news", "gameriv.com")
_SG = re.compile(r'data-n-a-sg="([^"]+)"')
_TS = re.compile(r'data-n-a-ts="(\d+)"')
_OLD_URL = re.compile(rb"https?://[\x21-\x7e]+")
_sleep: Callable[[float], None] = time.sleep


def is_gnews(src: SourceRec | dict[str, Any] | None) -> bool:
    return _host(str((src or {}).get("url") or "")) == HOST


def _host(url: str) -> str:
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def _on(host: str, names: Any) -> bool:
    return any(host == s or host.endswith("." + s) for s in (str(n).lower().removeprefix("www.") for n in names) if s)


def due(cursors: dict[str, str], key: str, now: datetime) -> bool:
    last = parse_when(cursors.get(READ_KEY + key))
    return last is None or (now - last).total_seconds() >= EVERY_S


def headline(title: str, site: str) -> str:
    """Google's "Headline - Site" without the site."""
    t, tail = str(title or "").strip(), " - " + str(site or "").strip()
    return t[: -len(tail)].rstrip() if site and t.endswith(tail) and len(t) > len(tail) else t


def decode(aid: str) -> str:
    """The article address inside an id from before mid-2024, or "" for a current ("AU_yqL") id."""
    try:
        raw = base64.urlsafe_b64decode(aid + "=" * (-len(aid) % 4))
    except (ValueError, binascii.Error):
        return ""
    if b"AU_yqL" in raw[:16]:
        return ""
    m = _OLD_URL.search(raw)
    return m.group(0).decode("ascii") if m else ""


def _garturl(text: str) -> str:
    """The address in a batchexecute answer: [["wrb.fr","Fbv4je","[\\"garturlres\\",\\"https://...\\",1]",...]]."""
    for line in str(text or "").splitlines():
        line = line.strip()
        if not line.startswith("[["):
            continue
        try:
            rows = json.loads(line)
        except ValueError:
            continue
        for row in rows if isinstance(rows, list) else []:
            if not (isinstance(row, list) and len(row) > 2 and row[0] == "wrb.fr" and isinstance(row[2], str)):
                continue
            try:
                inner = json.loads(row[2])
            except ValueError:
                continue
            if isinstance(inner, list) and len(inner) > 1 and inner[0] == "garturlres" and isinstance(inner[1], str):
                return inner[1]
    return ""


def unwrap(aid: str, *, timeout: float = 15.0) -> tuple[str, str]:
    """(the article's address, error): Google's article page for the signature, then batchexecute for the address."""
    try:
        r = requests.get(PAGE_URL.format(aid), headers={"User-Agent": USER_AGENT}, timeout=timeout)
        if r.status_code != 200:
            return "", f"HTTP {r.status_code} from Google's article page"
        page = r.text or ""
        sg, ts = _SG.search(page), _TS.search(page)
        if not sg or not ts:
            return "", "no signature on Google's article page"
        req = ["garturlreq", [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None, None, None, None, None,
                               0, 1], "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0],
               aid, int(ts.group(1)), sg.group(1)]
        _sleep(GAP_S)
        b = requests.post(BATCH_URL, data={"f.req": json.dumps([[["Fbv4je", json.dumps(req, separators=(",", ":")),
                                                                    None, "generic"]]], separators=(",", ":"))},
                          headers={"User-Agent": USER_AGENT,
                                   "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"}, timeout=timeout)
        if b.status_code != 200:
            return "", f"HTTP {b.status_code} from Google's batchexecute"
        url = _garturl(b.text or "")
    except requests.RequestException as e:
        return "", scrub(f"{type(e).__name__}: {e}")
    if not url.startswith(("https://", "http://")) or _host(url) == HOST:
        return "", "no article address in Google's answer"
    return url, ""


def _cache(cursors: dict[str, str]) -> dict[str, Any]:
    try:
        got = json.loads(cursors.get(CACHE_KEY) or "{}")
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


def items(src: SourceRec, key: str, entries: list[dict[str, Any]], *, now: datetime, cursors: dict[str, str],
          covered: set[str], parse_date: Callable[[str], datetime | None],
          timeout: float = 15.0) -> tuple[list[RawItem], list[str], int]:
    """(the feed's kept articles as items, why unwraps failed, how many unwrapped). Updates cursors: the read
    time and the addresses."""
    cursors[READ_KEY + key] = iso(now) or ""
    sites = src.get("sites") if isinstance(src.get("sites"), list) else SITES
    cache = _cache(cursors)
    dated = [(parse_date(str(e.get("pubDate") or "")), e) for e in entries]
    dated.sort(key=lambda p: p[0].timestamp() if p[0] else 0.0, reverse=True)
    out: list[RawItem] = []
    failed: list[str] = []
    done = 0
    budget = UNWRAPS
    for when, e in dated:
        site, site_url = str(e.get("source") or "").strip(), str(e.get("source_url") or "")
        host = _host(site_url)
        if not site or not host or not _on(host, sites) or _on(host, covered):
            continue
        if when is None or now - when > timedelta(hours=MAX_AGE_H):
            continue
        link = str(e.get("link") or "").strip()
        m = ARTICLE.match(link)
        if not m:
            url = link if link.startswith(("https://", "http://")) else ""
        else:
            aid = m.group(1)
            ck = hashlib.sha1(aid.encode("utf-8")).hexdigest()[:16]
            got = cache.get(ck)
            url = got if isinstance(got, str) else decode(aid)
            if not url and int(got or 0) >= TRIES:
                url = link.split("?", 1)[0]                 # Google's own link, after TRIES failures
            elif not url and budget > 0:
                if budget < UNWRAPS:
                    _sleep(GAP_S)
                budget -= 1
                url, why = unwrap(aid, timeout=timeout)
                done += bool(url)
                if not url:
                    failed.append(why)
                    cache[ck] = int(got or 0) + 1
                    if cache[ck] < TRIES:
                        continue
                    url = link.split("?", 1)[0]
            elif not url:
                continue                                    # waits for the next sweep's unwraps
            cache.pop(ck, None)
            cache[ck] = url                                 # newest last: the oldest go first
        if not url:
            continue
        title = headline(str(e.get("title") or ""), site)
        out.append({"key": "rss:" + hashlib.sha1(url.encode("utf-8")).hexdigest(), "lane": "rss", "source_key": key,
                    "author": site, "url": url, "text": title, "title": title, "quoted": None, "media": [],
                    "posted_at": iso(when) or "", "is_reply": False, "is_retweet": False,
                    "lang": src.get("lang") or "", "site_url": site_url})
    keep = list(cache.items())[-CACHE_MAX:]
    cursors[CACHE_KEY] = json.dumps(dict(keep), separators=(",", ":"))
    return out, failed, done
