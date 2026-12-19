"""RSS/Atom intake (phase 2 in NEWS-PORT, cheap enough for the beta). OWNER: news builder.

normalizeRss + repairFeedDates from code/normalize.js: the body is the content snippet (HTML
stripped), else the content, else the summary, cut to 4000 characters; rss:hotspawn keeps only
VALORANT items; dates that JS's Date cannot read get a trailing zone name replaced from TZ; a feed
that prints a 12-hour clock without AM/PM (THESPIKE) is rebuilt from the feed's own order.
"""
from __future__ import annotations

import email.utils
import hashlib
import html
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from . import gnews
from ._jsre import js
from ._util import iso, scrub
from .types import CollectResult, RawItem, SourceRec, SourceStat
from .x import source_kind, source_on

TZ = {"BST": "+0100", "IST": "+0100", "CEST": "+0200", "CET": "+0200", "EEST": "+0300", "EET": "+0200",
      "EDT": "-0400", "EST": "-0500", "CDT": "-0500", "CST": "-0600", "PDT": "-0700", "PST": "-0800",
      "KST": "+0900", "JST": "+0900"}
_EMAIL_ZONES = {"UT", "UTC", "GMT", "Z", "AST", "ADT", "EST", "EDT", "CST", "CDT", "MST", "MDT", "PST", "PDT"}
TWELVE_HOUR = 12
HALF_DAY = timedelta(hours=TWELVE_HOUR)
BODY_MAX = 4000
USER_AGENT = "Mozilla/5.0 (compatible; val-desk/1.0; +https://polymarket.com)"
_HOTSPAWN_KEEP = js("valorant|\\bvct\\b", "i")
_HOTSPAWN_KEEP_RE = re.compile(r"valorant|\bvct\b", re.I)
KEEP_SNIPPET = 300                 # a filtered feed also looks at the first 300 characters of the body
_TRAILING_ZONE = js("\\b([A-Z]{3,4})$")
_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?)?\s*(Z|[+-]\d{2}:?\d{2})?$", re.I)


def _parse_once(s: str) -> datetime | None:
    m = _ISO.match(s)
    if m:
        y, mo, d, hh, mi, ss, frac, zone = m.groups()
        try:
            dt = datetime(int(y), int(mo), int(d), int(hh or 0), int(mi or 0), int(ss or 0),
                          int((frac or "0")[:6].ljust(6, "0")), tzinfo=timezone.utc)
        except ValueError:
            return None
        if zone and zone.upper() != "Z":
            sign = 1 if zone[0] == "+" else -1
            z = zone[1:].replace(":", "")
            dt -= sign * timedelta(hours=int(z[:2]), minutes=int(z[2:]))
        return dt
    tup = email.utils.parsedate_tz(s)
    if not tup or tup[0] is None:
        try:
            return datetime.strptime(s, "%a %b %d %H:%M:%S %z %Y").astimezone(timezone.utc)
        except ValueError:
            return None
    last = s.split()[-1] if s.split() else ""
    if re.fullmatch(r"[A-Za-z]+", last) and last.upper() not in _EMAIL_ZONES:
        return None  # an unknown zone name: JS Date says Invalid Date (parsedate_tz would say UTC)
    try:
        ts = email.utils.mktime_tz(tup[:9] + ((tup[9] if tup[9] is not None else 0),))
    except (OverflowError, ValueError, TypeError):
        return None
    return datetime.fromtimestamp(ts, timezone.utc)


def parse_feed_date(s: str) -> datetime | None:
    """RFC 822 / ISO, including VLR's "BST" (zone names from TZ). THESPIKE's 12-hour clock is
    repaired per feed by repair_twelve_hour_clock, since one date alone cannot show it."""
    if not s:
        return None
    t = str(s).strip()
    d = _parse_once(t)
    if d is None:
        t2 = _TRAILING_ZONE.sub(lambda m: TZ.get(m.group(1), m.group(1)), t, count=1)
        d = _parse_once(t2) if t2 != t else None
    return d


def repair_twelve_hour_clock(dates: list[datetime | None], now: datetime) -> list[datetime | None]:
    known = [d for d in dates if d]
    if len(known) < 2:
        return dates
    if any(d.hour > TWELVE_HOUR for d in known):
        return dates
    if not any(known[i] > known[i - 1] for i in range(1, len(known))):
        return dates
    ceiling = now
    out: list[datetime | None] = []
    for d in dates:
        if not d:
            out.append(d)
            continue
        other = d - HALF_DAY if d.hour == TWELVE_HOUR else d + HALF_DAY
        pick = other if (other > d and other <= ceiling) else (d if d <= ceiling else (other if other <= ceiling else d))
        if pick <= ceiling:
            ceiling = pick
        out.append(pick)
    return out


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child_text(el: ET.Element, *names: str) -> str:
    for name in names:
        for c in el:
            if _local(c.tag) == name and c.text and c.text.strip():
                return c.text.strip()
    return ""


def _strip_html(s: str) -> str:
    t = re.sub(r"<[^>]+>", " ", s or "")
    t = html.unescape(t)
    return re.sub(r"[ \t\r\f\v]+", " ", re.sub(r"\n\s*\n+", "\n", t)).strip()


def parse_feed(xml_text: str | bytes) -> list[dict[str, Any]]:
    """RSS 2.0 items or Atom entries as rss-parser-like dicts: title, link, guid, content,
    contentSnippet, summary, pubDate, categories, and source / source_url (an RSS 2.0 <source>: Google News
    names the article's own site there)."""
    root = ET.fromstring(xml_text)
    entries: list[dict[str, Any]] = []
    for el in root.iter():
        name = _local(el.tag)
        if name not in ("item", "entry"):
            continue
        link = ""
        for c in el:
            if _local(c.tag) == "link":
                link = (c.attrib.get("href") or c.text or "").strip()
                if link and c.attrib.get("rel", "alternate") == "alternate":
                    break
        content = ""
        for c in el:
            if _local(c.tag) in ("encoded", "content") and (c.text or "").strip():
                content = c.text.strip()
                break
        description = _child_text(el, "description")
        summary = _child_text(el, "summary")
        cats = []
        for c in el:
            if _local(c.tag) == "category":
                v = (c.attrib.get("term") or c.text or "").strip()
                if v:
                    cats.append(v)
        main = description or content
        site = next((c for c in el if _local(c.tag) == "source"), None)
        entries.append({
            "title": _strip_html(_child_text(el, "title")),
            "link": link,
            "guid": _child_text(el, "guid", "id"),
            "content": main,
            "contentSnippet": _strip_html(main) if main else "",
            "summary": _strip_html(summary) if summary else "",
            "pubDate": _child_text(el, "pubdate", "published", "updated", "date"),
            "categories": cats,
            "source": (site.text or "").strip() if site is not None else "",
            "source_url": (site.attrib.get("url") or "").strip() if site is not None else "",
        })
    return entries


def _is_hotspawn(src: SourceRec) -> bool:
    return str(src.get("key") or src.get("id") or "").lower() == "rss:hotspawn" or "hotspawn.com" in str(src.get("url") or "")


def _keep(src: SourceRec) -> re.Pattern[str] | None:
    """An all-game feed's filter: the source's own `keep` regex (sources.json), or Hotspawn's. A source's
    `drop` regex then leaves out what matches it in the title, link or categories (word-game answers)."""
    pattern = str(src.get("keep") or "")
    if pattern:
        try:
            return re.compile(pattern, re.I)
        except re.error:
            return _HOTSPAWN_KEEP_RE
    return _HOTSPAWN_KEEP_RE if _is_hotspawn(src) else None


def normalize_rss(entry: dict[str, Any], src: SourceRec) -> RawItem | None:
    link = entry.get("link") or entry.get("guid") or ""
    title = entry.get("title") or ""
    body = entry.get("contentSnippet") or entry.get("content") or entry.get("summary") or ""
    keep = _keep(src)
    snippet = str(body)[:KEEP_SNIPPET] if src.get("keep") else ""     # Hotspawn's n8n rule reads no body
    labels = " ".join([title, link, " ".join(entry.get("categories") or [])])
    if keep is not None and not keep.search(labels + " " + snippet):
        return None
    if src.get("drop"):
        try:
            if re.search(str(src["drop"]), labels, re.I):
                return None
        except re.error:
            pass
    if not link:
        return None
    d = parse_feed_date(entry.get("pubDate") or "")
    body = str(body)[:BODY_MAX]
    text = f"{title}\n{body}" if title else body
    return {
        "key": "rss:" + hashlib.sha1(link.encode("utf-8")).hexdigest(),
        "lane": "rss", "source_key": src.get("key") or src.get("id"), "author": src.get("handle") or src.get("key") or "",
        "url": link, "text": text, "title": title, "quoted": None, "media": [],
        "posted_at": iso(d) if d else "", "is_reply": False, "is_retweet": False, "lang": src.get("lang") or "",
    }


def collect_rss(sources: list[SourceRec], *, now: datetime, cursors: dict[str, str], timeout: float = 20.0) -> CollectResult:
    feeds = [s for s in sources or [] if source_kind(s) == "rss" and source_on(s) and s.get("url")]
    result: CollectResult = {"items": [], "stats": [], "spend": [], "errors": [], "cursors": dict(cursors or {})}
    at = iso(now)
    covered = {gnews._host(str(s["url"])) for s in feeds if not gnews.is_gnews(s)}  # noqa: SLF001
    for src in feeds:
        key = src.get("key") or src.get("id") or f"rss:{src.get('handle')}"
        google = gnews.is_gnews(src)
        if google and not gnews.due(result["cursors"], key, now):
            continue                                    # news/gnews.py: every 15 minutes
        stat: SourceStat = {"key": key, "ok": False, "at": at, "error": None, "items": 0}
        try:
            r = requests.get(src["url"], headers={"User-Agent": USER_AGENT,
                                                  "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml"},
                             timeout=timeout)
            if r.status_code != 200:
                raise ValueError(f"HTTP {r.status_code}")
            entries = parse_feed(r.content)
        except (requests.RequestException, ValueError, ET.ParseError) as e:
            stat["error"] = scrub(f"{type(e).__name__}: {e}")
            result["errors"].append({"source": key, "error": stat["error"]})
            result["stats"].append(stat)
            continue
        if google:
            rows, failed, done = gnews.items(src, key, entries, now=now, cursors=result["cursors"], covered=covered,
                                             parse_date=parse_feed_date, timeout=timeout)
            if failed and not done:                     # Google refused every unwrap this sweep
                result["errors"].append({"source": key, "error": f"Google News: {len(failed)} link"
                                         f"{'' if len(failed) == 1 else 's'} not unwrapped ({failed[0]})"})
            stat.update(ok=True, items=len(rows))
            result["stats"].append(stat)
            result["items"].extend(rows)
            continue
        rows = [x for x in (normalize_rss(e, src) for e in entries) if x]
        dates = [datetime.fromisoformat(x["posted_at"].replace("Z", "+00:00")) if x.get("posted_at") else None for x in rows]
        fixed = repair_twelve_hour_clock(dates, now)
        for row, d in zip(rows, fixed):
            if d:
                row["posted_at"] = iso(d)
        stat.update(ok=True, items=len(rows))
        result["stats"].append(stat)
        result["items"].extend(rows)
        newest = max((x["posted_at"] for x in rows if x.get("posted_at")), default="")
        if newest:
            result["cursors"][f"rss:last:{key}"] = newest
    return result
