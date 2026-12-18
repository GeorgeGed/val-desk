"""Reddit and VLR-forum posts (tier discovery) drafted from the source they link (round 3). OWNER: intake.

George's audit (18 Dec 2026): every Reddit lead of 14-18 Dec scored 39, one under the draft bar, so none drafted
(Fnatic's sale, Team Liquid's 2027 roster, YFP's visa trouble). With the setting discoveryDrafts on they draft, and
never in Reddit's or the forum's name:
- a post that links an X post is drafted from that post (one twitterapi.io read): its author is the source;
- a post that links an article is drafted from the article's own headline and summary (one page read): the site
  is the source;
- otherwise, or when the link cannot be read, the post is drafted as reported, with no credit.
The discovery post stays in the card's sources (marked as an aggregator) for George to see where it came from.
"""
from __future__ import annotations

import html
import re
from typing import Any, Callable

import requests

from . import web
from . import x as news_x
from .types import ErrorRow, RawItem, SourceRec, SpendRow

DISCOVERY_LANES = ("reddit", "vlrforum")
X_STATUS = re.compile(r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/(\w{1,15})/status(?:es)?/(\d+)", re.I)
URL = re.compile(r"https?://[^\s<>()\[\]\"']+", re.I)
# Hosts whose links are not a primary source: Reddit itself, the forum, media hosts and video sites, Liquipedia
# (relay-only, rate-limited per IP).
NOT_A_SOURCE = re.compile(r"(^|\.)(reddit\.com|redd\.it|vlr\.gg|imgur\.com|youtube\.com|youtu\.be|twitch\.tv|"
                          r"streamable\.com|instagram\.com|tiktok\.com|liquipedia\.net|discord\.gg|discord\.com|"
                          r"x\.com|twitter\.com|t\.co|pbs\.twimg\.com|video\.twimg\.com|gfycat\.com|medal\.tv|"
                          r"google\.com|tracker\.gg|sooplive\.com|kick\.com)$", re.I)
# An article from these sites is a report (the desk's own news sources and the outlets Reddit linked on 14-18 Dec:
# TalkEsport on Fnatic's sale, Lion Esports on qpert); one from Riot's own sites is official. Any other site's
# article stays a discovery source, so a claim about a person from it is held for George (news/_validate.py).
NEWS_HOSTS = re.compile(r"(^|\.)(thespike\.gg|sheepesports\.com|dotesports\.com|dexerto\.com|hltv\.org|hotspawn\.com|"
                        r"esportsinsider\.com|valorantzone\.gg|talkesport\.com|lionesports\.com)$", re.I)
RIOT_HOSTS = re.compile(r"(^|\.)(playvalorant\.com|riotgames\.com|valorantesports\.com)$", re.I)
PAGE_TIMEOUT_S = 15.0
PAGE_MAX_CHARS = 400_000
NAMES_REDDIT = re.compile(r"\b(?:r/\w+|reddit\w*|subreddit\w*|vlr(?:\.gg)?\s+forums?|forum\s+(?:post|thread|user)s?)\b",
                          re.I)


def is_discovery(item: RawItem | dict[str, Any] | None) -> bool:
    return str((item or {}).get("lane") or "") in DISCOVERY_LANES


def names_discovery(text: str) -> str:
    """The words in a caption that name Reddit or the forum ("r/ValorantCompetitive", "a Reddit post"), or ""."""
    m = NAMES_REDDIT.search(text or "")
    return m.group(0) if m else ""


def linked_tweet(text: str) -> str:
    m = X_STATUS.search(text or "")
    return m.group(0) if m else ""


def linked_article(text: str) -> str:
    for raw in URL.findall(text or ""):
        url = raw.rstrip(".,;:!?)]}*_")
        host = web.host_of(url)
        if host and not NOT_A_SOURCE.search(host):
            return url
    return ""


_META = re.compile(r"<meta\s+[^>]*?(?:property|name)\s*=\s*[\"']([^\"']+)[\"'][^>]*?content\s*=\s*[\"']([^\"']*)[\"']"
                   r"|<meta\s+[^>]*?content\s*=\s*[\"']([^\"']*)[\"'][^>]*?(?:property|name)\s*=\s*[\"']([^\"']+)[\"']",
                   re.I | re.S)
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)


def page_meta(page: str) -> dict[str, str]:
    """og:/twitter:/article: meta tags and <title>, unescaped, from an article page."""
    out: dict[str, str] = {}
    for m in _META.finditer(page[:PAGE_MAX_CHARS]):
        key = (m.group(1) or m.group(4) or "").strip().lower()
        val = html.unescape(m.group(2) if m.group(1) else m.group(3) or "").strip()
        if key and val and key not in out:
            out[key] = re.sub(r"\s+", " ", val)
    t = _TITLE.search(page[:PAGE_MAX_CHARS])
    if t:
        out.setdefault("title", re.sub(r"\s+", " ", html.unescape(t.group(1))).strip())
    return out


def site_name(meta: dict[str, str], url: str) -> str:
    name = meta.get("og:site_name") or ""
    if not name:
        host = web.host_of(url)
        host = host[4:] if host.startswith("www.") else host
        name = host.rsplit(".", 1)[0] if "." in host else host
        name = name[:1].upper() + name[1:]
    return name[:40]


def read_article(url: str, *, get: Callable[..., Any] = web.get) -> tuple[dict[str, str] | None, str]:
    """({title, summary, site, published}, error)."""
    try:
        r = get(url, timeout=PAGE_TIMEOUT_S, headers={"Accept": "text/html,application/xhtml+xml"})
    except (requests.RequestException, web.NoRelay) as e:
        return None, f"{type(e).__name__}"
    ctype = str(getattr(r, "headers", {}).get("content-type") or "").lower()
    if r.status_code != 200 or ("html" not in ctype and ctype):
        return None, f"HTTP {r.status_code}"
    meta = page_meta(r.text or "")
    title = meta.get("og:title") or meta.get("twitter:title") or meta.get("title") or ""
    summary = meta.get("og:description") or meta.get("twitter:description") or meta.get("description") or ""
    if not title:
        return None, "no headline on the page"
    return {"title": title[:300], "summary": summary[:1200], "site": site_name(meta, url),
            "published": meta.get("article:published_time") or ""}, ""


def article_source(url: str, site: str, recs: list[SourceRec] | None = None) -> SourceRec:
    """The source row of an article: the desk's own RSS row for that site, else a web row whose tier says whether
    the site reports (NEWS_HOSTS), is Riot's (RIOT_HOSTS) or is unknown (discovery)."""
    host = web.host_of(url)
    bare = host[4:] if host.startswith("www.") else host
    for r in recs or []:
        feed = web.host_of(str(r.get("url") or r.get("feed") or ""))
        if r.get("kind") == "rss" and feed and (feed == host or feed.endswith("." + bare) or feed[4:] == bare):
            return r
    tier = "official" if RIOT_HOSTS.search(host) else ("trusted_report" if NEWS_HOSTS.search(host) else "discovery")
    return {"key": f"web:{host}", "kind": "web", "handle": site, "tier": tier, "on": True}


def _reported(item: RawItem, source: SourceRec | None) -> tuple[RawItem, SourceRec]:
    """The post itself, with no author for the copy to credit."""
    d = dict(item)
    d.update(author="", lane="web", source_key=None, discovery_key=item.get("key"), discovery_lane=item.get("lane"))
    return d, {"key": "discovery", "kind": "web", "handle": "", "tier": "discovery", "on": True}


def primary_item(item: RawItem, source: SourceRec | None, *, x_key: str, recs: list[SourceRec] | None = None,
                 fetch_tweet: Callable[..., Any] | None = None,
                 get: Callable[..., Any] = web.get) -> tuple[RawItem, SourceRec, str, list[SpendRow], list[ErrorRow]]:
    """(the item to draft from, its source row, how: "tweet" | "article" | "reported", spend, errors).
    The item keeps the discovery post's key, so the card belongs to that item."""
    spend: list[SpendRow] = []
    errors: list[ErrorRow] = []
    text = str(item.get("text") or "")
    keep = {"key": item.get("key"), "discovery_key": item.get("key"), "discovery_lane": item.get("lane"),
            "discovery_url": item.get("url") or ""}
    tweet_url = linked_tweet(text)
    if tweet_url and x_key:
        got, sp, errs = (fetch_tweet or news_x.fetch_tweet)(x_key, tweet_url)
        spend += sp or []
        if got:
            d = {**got, **keep}
            author = str(got.get("author") or "")
            row = next((r for r in recs or [] if r.get("kind") == "x" and str(r.get("handle") or "").lower()
                        == author.lower()), None)
            return d, row or {"key": f"x:{author}", "kind": "x", "handle": author, "tier": "discovery",
                              "on": True}, "tweet", spend, errors
        errors += [{"source": str(item.get("source_key") or "discovery"),
                    "error": f"the X post this {item.get('lane')} post links could not be read: "
                             + str((errs or [{}])[0].get("error") or "")[:120]}]
    article = linked_article(text)
    if article:
        got, why = read_article(article, get=get)
        if got:
            body = got["summary"]
            d = dict(item)
            d.update(keep)
            d.update(lane="web", source_key=None, author=got["site"], url=article, title=got["title"],
                     text=got["title"] + ("\n" + body if body else ""), quoted=None, media=[],
                     posted_at=item.get("posted_at"))
            return d, article_source(article, got["site"], recs), "article", spend, errors
        errors.append({"source": str(item.get("source_key") or "discovery"),
                       "error": f"the article this {item.get('lane')} post links could not be read ({why})"})
    d, row = _reported(item, source)
    return d, row, "reported", spend, errors
