"""VLR.gg forum threads, newest first (vlr.gg/forums/?sort=new). OWNER: sources lane.

The forum is mostly match chatter, so a thread is kept only when its title reads like news: a roster move, a
rumour, an announcement, a leak or drama ("Sources: ...", "[Rumour] ...", "X leaves Y"), and never a
question, a poll or a meme. Threads with no forum category are VLR's own article and match threads (rss:vlr
carries the articles) and are skipped, as are the off-topic and site-feedback forums. Each new kept
thread's opening post is read for its words, its links and its exact time: at most MAX_THREADS pages a
run, a second apart. The source is tier "discovery": a thread stays a lead unless it relays a report (a
tweet or a news site), the rule n8n's VLR 22 had ("community posts may relay a report, never originate one").

Two guards came from n8n's own history: it posted "Sato got banned" (10 Dec, a year-old clip of a joke) and
"PRX IN FOR RBHG Sheep Reports" (7 Dec, "yeah i lied") as SOURCES posts. An X link much older than the
thread is written as words ("[an X post by @LeviatanGG from 30 Oct 2025]"), so triage does not count it as a
source, and a thread whose opening post owns up to a joke or bait is dropped.

Cursor "vlrforum:seen": the ids of the threads already read (newest 300), so a thread page is fetched once.
"""
from __future__ import annotations

import html
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from . import web
from ._util import iso, scrub
from .rss import TZ
from .types import CollectResult, RawItem, SourceRec, SourceStat
from .x import source_kind, source_on

LIST_URL = "https://www.vlr.gg/forums/?sort=new"
BASE = "https://www.vlr.gg"
MAX_THREADS = 8                 # thread pages read per run
PAGE_GAP_S = 1.0                # between thread pages
MAX_AGE_HOURS = 24              # default age bar; the tick passes the desk's newsMaxAgeHours (older is stale)
SEEN_MAX = 300
BODY_MAX = 2000
SKIP_FORUMS = {"off-topic", "site-feedback"}

_sleep = time.sleep

# A thread title that reads like news (roster, rumour, announcement, leak, drama, a game change). Measured on
# n8n's VLR 22 history (Neon, 14 Dec): bare role words (roster, coach, IGL, ban) were mostly fan chatter
# ("nrg ideal roster", "bans in pro play"), so they count only inside a move ("benches", "got banned").
NEWS_TITLE = re.compile(
    r"\b(rumou?rs?|sources?\s*:|per\s+sources|reportedly|reports?\s*:|insiders?|official(ly)?|confirm(s|ed)?"
    r"|announce[sd]?|announcement|unveil(s|ed)?|leak(s|ed)?|datamin\w*|sign(s|ed|ing|ings)?|joins?|joined|joining"
    r"|leaves?|leaving|depart(s|ure|ing)?|part(s|ed|ing)?\s+(ways|with)|released?|bench(ed|es)?|inactive|retir\w*"
    r"|transfers?|free\s+agents?|lft|stand-?ins?|trials?|on\s+loan|loaned|contracts?|buyout|adds|added|revamp\w*"
    r"|(new|full|complete(ly)?\s+new)\s+roster|roster\s+(change|move|update|reveal|announce)\w*"
    r"|banned|bans?\s+(for|from|following|after)|(handed|given|gets?|got|receives?|received)\s+(a\s+)?([\w-]+\s+){0,2}ban"
    r"|suspen\w*|disqualif\w*|fined?|cheat(ing|ers?|ed)|visas?|drama|allegations?|statement|apolog(y|ies|i[sz]es?)"
    r"|patch(\s+notes)?|nerf(s|ed)?|buff(s|ed)?|new\s+(agent|map)|agent\s+reveal|map\s+pool\s+(change|update)\w*"
    r"|reveal(s|ed)?|teaser|franchis\w*|partner\s+teams?|acquir\w*|shut(s|ting)?\s*down|disband\w*|rebrand\w*"
    r"|replac\w*|step(s|ping)?\s+(down|away)|exits?\s+(valorant|vct|the\s+scene|esports)|ceas(e|es|ing)\s+operations"
    r"|explor(e|es|ing)\s+(other\s+)?options|moving\s+to\s+(vct|americas|emea|pacific|china)"
    r"|host(s|ed|ing)?\s+(vct|champions|masters|cit(y|ies)|locations?|venues?))\b"
    r"|\w\s+reports?\s*$", re.I)
# A question, a poll, a meme, a take, a wish list or a match thread: not news even with a news word in it.
NOT_NEWS_TITLE = re.compile(
    r"\?\s*$|^\s*(who|what|why|how|is|are|do|does|did|should|would|could|can|will|which|when|where|anyone|the\s+way)\b"
    r"|\b(poll|vote|rate|rank(ing|ings)?|tier\s*list|predictions?|pick'?ems?|hot\s+take|unpopular\s+opinion|meme"
    r"|shitpost|appreciation|thoughts|opinions?|lol|lmao|xd|goat|glaz\w*|cooked|fraud|w\s+or\s+l"
    r"|ideal|best\s+case|perfect|dream|fantasy|wish\s*list|must\s+sign|would\s+cook|imagine|explain|asked"
    r"|vs\.?|v|started|starts|begins|top\s+\d+|grand\s+final"
    r"|my|i'?m|i\s+(was|am|think|feel|got|have|need|want|bet|love|hate))\b", re.I)

# An opening post that owns up to a joke, a lie or bait.
JOKE_BODY = re.compile(r"\b(i\s+lied|jk|just\s+kidding|kidding|joking|ragebait|bait(ed|ing)?|troll(ed|ing)?|satire"
                       r"|fake\s+news|not\s+real|april\s+fools?)\b", re.I)
OLD_LINK_DAYS = 3               # an X link this much older than the post relays nothing new

_BLOCK = re.compile(r'<div class="thread(?:\s+thread-first)?\s*">', re.I)
_TITLE = re.compile(r'class="thread-main-header-title"\s+href="/(\d{3,9})/([^"#?]+)"[^>]*?(?:title="([^"]*)")?\s*>'
                    r'(.*?)</a>', re.S)
_FORUM = re.compile(r'thread-main-header-category">.*?href="/forums/([^"/]+)"', re.S)
_META = re.compile(r'class="thread-main-meta">(.*?)</div>\s*</div>', re.S)
_AGO = re.compile(r"(\d+)\s*(second|minute|min|hour|hr|day|week|month|year)s?\s+ago", re.I)
_POST_BODY = re.compile(r'<div class="post-body">(.*?)</div>\s*<div class="post-footer">', re.S)
_POST_TIME = re.compile(r'class="js-date-toggle"\s+title="([^"]+)"')
_LINK = re.compile(r'<a\s[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.S | re.I)
_UNITS = {"second": 1, "minute": 60, "min": 60, "hour": 3600, "hr": 3600, "day": 86400, "week": 7 * 86400,
          "month": 30 * 86400, "year": 365 * 86400}


def _text(fragment: str) -> str:
    t = re.sub(r"<br\s*/?>|</p>|</div>|</li>", "\n", fragment or "", flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t)
    t = re.sub(r"[ \t\r\f\v]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n", t).strip()


def news_like(title: str) -> bool:
    t = str(title or "").strip()
    return bool(t) and bool(NEWS_TITLE.search(t)) and not NOT_NEWS_TITLE.search(t)


def ago(text: str, now: datetime) -> datetime | None:
    m = _AGO.search(text or "")
    if not m:
        return None
    return now - timedelta(seconds=int(m.group(1)) * _UNITS[m.group(2).lower()])


def parse_threads(page: str, now: datetime) -> list[dict[str, Any]]:
    """Every thread on a listing page: id, slug, title, forum ("" for article and match threads), posted."""
    out: list[dict[str, Any]] = []
    parts = _BLOCK.split(page or "")[1:]
    for block in parts:
        m = _TITLE.search(block)
        if not m:
            continue
        tid, slug, attr_title, inner = m.groups()
        title = html.unescape((attr_title or _text(inner)).strip())
        f = _FORUM.search(block[:m.end() + 800])
        meta = _META.search(block)
        posted = ago(_text(meta.group(1)) if meta else "", now)
        out.append({"id": int(tid), "slug": slug, "title": title, "forum": f.group(1) if f else "",
                    "posted": posted, "url": f"{BASE}/{tid}/{slug}"})
    return out


def parse_post_time(s: str) -> datetime | None:
    """"Dec 14, 2026 at 1:34 AM GMT" (VLR prints UK time; BST and the US zones come from rss.TZ)."""
    m = re.match(r"^\s*([A-Za-z]{3,9})\s+(\d{1,2}),\s*(\d{4})\s+at\s+(\d{1,2}):(\d{2})\s*([AP]M)\s*([A-Z]{2,4})?\s*$",
                 str(s or ""))
    if not m:
        return None
    mon, day, year, hh, mm, ampm, zone = m.groups()
    try:
        d = datetime.strptime(f"{mon[:3]} {day} {year} {hh}:{mm} {ampm}", "%b %d %Y %I:%M %p")
    except ValueError:
        return None
    zone = (zone or "GMT").upper()
    if zone in ("GMT", "UTC", "UT", "Z"):
        offset = 0
    elif zone in TZ:
        z = TZ[zone]
        offset = (1 if z[0] == "+" else -1) * (int(z[1:3]) * 60 + int(z[3:5]))
    else:
        return None
    return (d - timedelta(minutes=offset)).replace(tzinfo=timezone.utc)


def parse_thread(page: str) -> tuple[str, datetime | None]:
    """(the opening post as text with its links written out, its time)."""
    m = _POST_BODY.search(page or "")
    if not m:
        return "", None
    raw = m.group(1)
    raw = _LINK.sub(lambda a: f"{_text(a.group(2))} ({html.unescape(a.group(1))})"
                    if a.group(1).startswith("http") and html.unescape(a.group(1)) not in _text(a.group(2))
                    else _text(a.group(2)), raw)
    t = _POST_TIME.search(page[m.end():m.end() + 1500])
    return _text(raw)[:BODY_MAX], parse_post_time(t.group(1)) if t else None


def _seen(cursors: dict[str, str]) -> list[int]:
    out = []
    for x in str(cursors.get("vlrforum:seen") or "").split(","):
        if x.strip().isdigit():
            out.append(int(x))
    return out


def collect_vlrforum(sources: list[SourceRec], *, now: datetime, cursors: dict[str, str],
                     timeout: float = 20.0, max_threads: int = MAX_THREADS,
                     max_age_hours: float = MAX_AGE_HOURS) -> CollectResult:
    srcs = [s for s in sources or [] if source_kind(s) == "vlrforum" and source_on(s)]
    result: CollectResult = {"items": [], "stats": [], "spend": [], "errors": [], "cursors": dict(cursors or {})}
    if not srcs:
        return result
    src = srcs[0]
    key = src.get("key") or src.get("id") or "vlrforum:vlr"
    stat: SourceStat = {"key": key, "ok": False, "at": iso(now), "error": None, "items": 0}
    result["stats"].append(stat)
    try:
        r = web.get(src.get("url") or LIST_URL, timeout=timeout, headers={"Accept": "text/html"})
        if r.status_code != 200:
            raise ValueError(f"HTTP {r.status_code}")
        threads = parse_threads(r.text, now)
        if not threads:
            raise ValueError("no threads on the page (the layout may have changed)")
    except (requests.RequestException, ValueError) as e:
        stat["error"] = scrub(f"{type(e).__name__}: {e}")
        result["errors"].append({"source": key, "error": stat["error"]})
        return result
    seen = _seen(cursors or {})
    seen_set = set(seen)
    wanted = []
    for t in threads:
        if t["id"] in seen_set or not t["forum"] or t["forum"] in SKIP_FORUMS or not news_like(t["title"]):
            continue
        if t["posted"] and now - t["posted"] > timedelta(hours=max_age_hours):
            continue
        wanted.append(t)
    wanted.sort(key=lambda t: t["id"])               # oldest first: a capped run leaves the newest for next time
    items: list[RawItem] = []
    failed = 0
    for i, t in enumerate(wanted[:max_threads]):
        if i:
            _sleep(PAGE_GAP_S)
        body, posted = "", None
        try:
            p = web.get(t["url"], timeout=timeout, headers={"Accept": "text/html"})
            if p.status_code == 200:
                body, posted = parse_thread(p.text)
            else:
                failed += 1
                continue
        except requests.RequestException:
            failed += 1
            continue
        seen.append(t["id"])
        if JOKE_BODY.search(body):
            continue
        when = posted or t["posted"]
        echoes = echo_keys(body)
        body = quiet_old_links(body, when)
        text = t["title"] + ("\n" + body if body else "")
        items.append({
            "key": f"vlrforum:{t['id']}", "lane": "vlrforum", "source_key": key,
            "author": src.get("handle") or "VLR forums", "url": t["url"], "text": text, "title": t["title"],
            "quoted": None, "media": [], "posted_at": iso(when) if when else "", "is_reply": False,
            "is_retweet": False, "lang": "", "echo_of": echoes,
        })
    result["cursors"]["vlrforum:seen"] = ",".join(str(x) for x in sorted(set(seen))[-SEEN_MAX:])
    stat.update(ok=True, items=len(items))
    if failed:
        stat["error"] = f"{failed} thread pages did not load"
    result["items"] = items
    return result


_X_STATUS = re.compile(r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/\w{1,15}/status(?:es)?/(\d{5,25})", re.I)
_X_LINK = re.compile(r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/(\w{1,15})/status(?:es)?/(\d{5,25})[^\s)\]]*", re.I)


def echo_keys(text: str) -> list[str]:
    """The tweets a post cites, as item keys ("x:<id>")."""
    return sorted({"x:" + m.group(1) for m in _X_STATUS.finditer(text or "")})


def tweet_time(tweet_id: str) -> datetime | None:
    """When a tweet was posted, from its id (X snowflake)."""
    try:
        return datetime.fromtimestamp(((int(tweet_id) >> 22) + 1288834974657) / 1000, timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def quiet_old_links(text: str, posted: datetime | None, days: float = OLD_LINK_DAYS) -> str:
    """X links posted long before `posted` written as words, so they no longer read as a source for the claim."""
    if not posted:
        return text or ""

    def sub(m: re.Match) -> str:
        t = tweet_time(m.group(2))
        if t and posted - t > timedelta(days=days):
            return f"[an X post by @{m.group(1)} from {t.day} {t:%b %Y}]"
        return m.group(0)

    return _X_LINK.sub(sub, text or "")
