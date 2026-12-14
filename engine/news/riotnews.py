"""Riot's own news pages: playvalorant.com (patch notes, agent and map reveals, events, esports) and
valorantesports.com (VCT articles). OWNER: sources lane.

Neither site has an RSS feed. playvalorant.com/en-us/news/ is a Next.js page whose __NEXT_DATA__ JSON holds
its newest 200 cards (title, publishedAt, category, link, description); valorantesports.com/en-US/news is
a React Server Components page whose flight chunks (self.__next_f.push) hold its articles (externalTitle,
path, displayedPublishDate, description). playvalorant lists the esports articles too, linking to
valorantesports.com, so both pages give one article the same key (riot:<sha1 of host + path without the
locale>) and it is stored once. Merch (riotstore) and community crafts are dropped. Only cards from the
last MAX_AGE_HOURS are returned. Tier "official".
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urljoin, urlsplit

import requests

from . import web
from ._util import iso, parse_when, scrub
from .types import CollectResult, RawItem, SourceRec, SourceStat
from .x import source_kind, source_on

MAX_AGE_HOURS = 36
BODY_MAX = 1500
DROP_CATEGORIES = {"riotstore", "community", "merch"}
_NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', re.S)
_FLIGHT = re.compile(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)')
_ARTICLE = re.compile(r'"article":\{"__typename":"Article"')
_LOCALE = re.compile(r"^/[a-z]{2}-[a-z]{2}(?=/)", re.I)


def norm_url(url: str) -> str:
    """host + path, lower case, no locale, no trailing slash: one key for one article on either site. Links
    off Riot's sites keep their query (every YouTube trailer is /watch?v=...)."""
    p = urlsplit(url)
    host = (p.hostname or "").lower().removeprefix("www.")
    path = _LOCALE.sub("", p.path or "").rstrip("/").lower()
    riot = host.endswith(("playvalorant.com", "valorantesports.com"))
    return host + path + (f"?{p.query}" if p.query and not riot else "")


def item_key(url: str) -> str:
    return "riot:" + hashlib.sha1(norm_url(url).encode("utf-8")).hexdigest()


def _strip(s: str) -> str:
    t = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


def parse_playvalorant(page: str, base: str = "https://playvalorant.com") -> list[dict[str, Any]]:
    """Cards from __NEXT_DATA__: every dict with a title, a publishedAt and an action link."""
    m = _NEXT_DATA.search(page or "")
    if not m:
        raise ValueError("no __NEXT_DATA__ on the page (the layout may have changed)")
    data = json.loads(m.group(1))
    out: list[dict[str, Any]] = []

    def walk(o: Any) -> None:
        if isinstance(o, dict):
            if o.get("title") and o.get("publishedAt") and isinstance(o.get("action"), dict):
                url = str(((o["action"].get("payload") or {}).get("url")) or "")
                if url:
                    desc = o.get("description")
                    desc = desc.get("body") if isinstance(desc, dict) else desc
                    out.append({"title": _strip(str(o["title"])), "url": urljoin(base + "/", url),
                                "published": str(o["publishedAt"]),
                                "category": str((o.get("category") or {}).get("machineName") or ""),
                                "description": _strip(str(desc or ""))})
                return
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(data)
    return out


def parse_valorantesports(page: str, base: str = "https://valorantesports.com") -> list[dict[str, Any]]:
    """Articles from the RSC flight chunks."""
    chunks = _FLIGHT.findall(page or "")
    if not chunks:
        raise ValueError("no flight data on the page (the layout may have changed)")
    payload = "".join(json.loads('"' + c + '"') for c in chunks)
    out: list[dict[str, Any]] = []
    for m in _ARTICLE.finditer(payload):
        seg = payload[m.start():m.start() + 4000]
        title = re.search(r'"externalTitle":"((?:[^"\\]|\\.)*)"', seg)
        path = re.search(r'"path":\{[^}]*"current":"([^"]+)"', seg)
        date = re.search(r'"displayedPublishDate":"([^"]+)"', seg)
        ext = re.search(r'"externalUrl":"((?:[^"\\]|\\.)*)"', seg)
        desc = re.search(r'"description":"((?:[^"\\]|\\.)*)"', seg)
        if not (title and date and (path or ext)):
            continue
        url = json.loads('"' + ext.group(1) + '"') if ext else base + "/en-US" + path.group(1)
        out.append({"title": _strip(json.loads('"' + title.group(1) + '"')), "url": url, "published": date.group(1),
                    "category": "esports", "description": _strip(json.loads('"' + desc.group(1) + '"')) if desc else ""})
    return out


def parse_page(url: str, page: str) -> list[dict[str, Any]]:
    host = (urlsplit(url).hostname or "").lower()
    if host.endswith("valorantesports.com"):
        return parse_valorantesports(page)
    return parse_playvalorant(page)


def collect_riot(sources: list[SourceRec], *, now: datetime, cursors: dict[str, str],
                 timeout: float = 25.0, max_age_hours: float = MAX_AGE_HOURS) -> CollectResult:
    srcs = [s for s in sources or [] if source_kind(s) == "riot" and source_on(s) and s.get("url")]
    result: CollectResult = {"items": [], "stats": [], "spend": [], "errors": [], "cursors": dict(cursors or {})}
    at = iso(now)
    cutoff = now - timedelta(hours=max_age_hours)
    seen: set[str] = set()
    for src in srcs:
        key = src.get("key") or src.get("id") or f"riot:{src.get('handle')}"
        stat: SourceStat = {"key": key, "ok": False, "at": at, "error": None, "items": 0}
        result["stats"].append(stat)
        try:
            r = web.get(src["url"], timeout=timeout, headers={"Accept": "text/html"})
            if r.status_code != 200:
                raise ValueError(f"HTTP {r.status_code}")
            cards = parse_page(src["url"], r.text)
        except (requests.RequestException, ValueError) as e:
            stat["error"] = scrub(f"{type(e).__name__}: {e}")
            result["errors"].append({"source": key, "error": stat["error"]})
            continue
        n = 0
        for c in cards:
            if c["category"] in DROP_CATEGORIES:
                continue
            when = parse_when(c["published"])
            if not when or when < cutoff or when > now + timedelta(minutes=10):
                continue
            k = item_key(c["url"])
            if k in seen:
                continue
            seen.add(k)
            text = c["title"] + ("\n" + c["description"][:BODY_MAX] if c["description"] else "")
            item: RawItem = {"key": k, "lane": "riot", "source_key": key, "author": src.get("handle") or "VALORANT",
                             "url": c["url"], "text": text, "title": c["title"], "quoted": None, "media": [],
                             "posted_at": iso(when), "is_reply": False, "is_retweet": False, "lang": "en"}
            result["items"].append(item)
            n += 1
        stat.update(ok=True, items=n)
    return result
