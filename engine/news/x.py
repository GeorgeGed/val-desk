"""X intake through twitterapi.io (NEWS-PORT §1-2). OWNER: news builder."""
from __future__ import annotations

import re
import time
from datetime import datetime
from typing import Any

import requests

from ._util import iso, parse_when, scrub
from .types import AccountPost, CollectResult, ErrorRow, RawItem, SourceRec, SourceStat, SpendRow

API = "https://api.twitterapi.io"
SEARCH_URL = API + "/twitter/tweet/advanced_search"
TWEETS_URL = API + "/twitter/tweets"
LAST_TWEETS_URL = API + "/twitter/user/last_tweets"

USD_PER_UNIT = 0.00015          # 15 credits ($1 = 100,000 credits): every call, and every tweet returned
MAX_QUERY_CHARS = 500           # the API refuses over 512
MAX_PAGES = 5                   # per query per tick
OVERLAP_S = 180                 # search-index lag
LOOKBACK_S = 30 * 60            # never further back than now - 30 min
RETRY_WAITS = (5, 10)           # a 503 is not charged; retry twice, then leave the watermark alone

# The Riot and league accounts plus every trusted_report account (NEWS-PORT §1, priority='fast').
FAST_HANDLES = (
    "20shwn AkamaruVal anonimotum AriVLRNT ElBarcoTH erafps kohteihep Lenkee11 lhfaria LionEsportsGG "
    "RocketBullets ScanVCT Sheep_VALORANT valesportsna VALO2ASIA valohabercisi VALORANT ValorantEsports "
    "ValorINTEL vct_emea VCTatualizado vctpacific VCTTracker"
).split()

_sleep = time.sleep
_clock = time.monotonic
_wall = time.time

_MEDIA_HOST = re.compile(r"^https://pbs\.twimg\.com/")
_LARGE = re.compile(r"^https://pbs\.twimg\.com/media/[^?]+$")
_RT = re.compile(r"^RT @[A-Za-z0-9_]+")
_STATUS = re.compile(r"(?:x|twitter)\.com/(?:#!/)?(?:[A-Za-z0-9_]{1,15}|i(?:/web)?)/status(?:es)?/(\d{5,25})", re.I)


def _cursor_key(handle: str) -> str:
    return "x:" + handle.lower()


def source_kind(s: SourceRec | dict[str, Any]) -> str:
    """"x" | "rss": SourceRec.kind, else the seed row's lane, else the key's prefix."""
    key = str(s.get("key") or s.get("id") or "")
    return str(s.get("kind") or s.get("lane") or (key.split(":", 1)[0] if ":" in key else "x"))


def source_on(s: SourceRec | dict[str, Any]) -> bool:
    return bool(s["on"]) if "on" in s else s.get("enabled", True) is not False


def _x_sources(sources: list[SourceRec]) -> list[SourceRec]:
    return [s for s in sources or [] if source_kind(s) == "x" and source_on(s) and s.get("handle")]


def fast_sources(sources: list[SourceRec]) -> list[SourceRec]:
    """priority == "fast" when some row is marked fast; else the 23 hard-coded handles (NEWS-PORT §1)."""
    xs = _x_sources(sources)
    if any(s.get("priority") == "fast" for s in xs):
        return [s for s in xs if s.get("priority") == "fast"]
    fast = {h.lower() for h in FAST_HANDLES}
    return [s for s in xs if str(s["handle"]).lower() in fast]


def build_query(handles: list[str], since: int) -> str:
    return "(" + " OR ".join("from:" + h for h in handles) + ") since_time:" + str(int(since))


def pack_handles(handles: list[str], limit: int = MAX_QUERY_CHARS) -> list[list[str]]:
    """Handles sorted case-insensitively, packed so each query stays within limit (10-digit since_time)."""
    seen: dict[str, str] = {}
    for h in handles:
        seen.setdefault(str(h).lstrip("@").lower(), str(h).lstrip("@"))
    ordered = sorted(seen.values(), key=str.lower)
    batches: list[list[str]] = []
    cur: list[str] = []
    for h in ordered:
        trial = cur + [h]
        if cur and len(build_query(trial, 10 ** 9)) > limit:
            batches.append(cur)
            cur = [h]
        else:
            cur = trial
    if cur:
        batches.append(cur)
    return batches


def since_for(handles: list[str], cursors: dict[str, str], now_s: int, lookback_s: int = LOOKBACK_S) -> int:
    """min(lastOk) - 180 s, never earlier than now - lookback (30 min unless a backfill asks for more);
    a handle with no watermark means now - lookback."""
    floor = now_s - max(LOOKBACK_S, int(lookback_s or 0))
    if lookback_s and lookback_s > LOOKBACK_S:
        return floor                 # a backfill reads the whole window whatever the watermarks say
    marks: list[int] = []
    for h in handles:
        raw = cursors.get(_cursor_key(h))
        try:
            marks.append(int(float(raw)))
        except (TypeError, ValueError):
            return floor
    if not marks:
        return floor
    return max(floor, min(marks) - OVERLAP_S)


def _media_list(x: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(x, dict):
        return []
    for key in ("extendedEntities", "extended_entities"):
        holder = x.get(key)
        if isinstance(holder, dict) and holder.get("media"):
            lst = holder.get("media")
            return lst if isinstance(lst, list) else []
    lst = x.get("media")
    return lst if isinstance(lst, list) else []


def large(url: str) -> str:
    """?name=large on plain /media/ images only; video thumbnails are never changed."""
    return url + "?name=large" if _LARGE.match(url) else url


def tweet_media(t: dict[str, Any]) -> list[str]:
    urls: list[str] = []
    for m in _media_list(t) + _media_list(t.get("quoted_tweet")):
        u = m.get("media_url_https") or m.get("url") if isinstance(m, dict) else None
        if u and _MEDIA_HOST.match(str(u)) and u not in urls:
            urls.append(str(u))
    return [large(u) for u in urls[:4]]


def normalize_tweet(t: dict[str, Any], src: SourceRec | None) -> RawItem | None:
    """normalizeX for one tweet (author matching and the reply rule are the caller's)."""
    tid = str(t.get("id") or "")
    author = ((t.get("author") or {}).get("userName")) or ""
    if not tid or not author:
        return None
    body = str(t.get("text") or "")
    quoted = None
    q = t.get("quoted_tweet")
    if isinstance(q, dict) and q.get("text"):
        qa = (q.get("author") or {}).get("userName")
        qurl = f"https://x.com/{qa}/status/{q['id']}" if qa and q.get("id") else None
        qd = parse_when(q.get("createdAt"))
        qon = f" on {iso(qd)[:10]}" if qd else ""
        body += f"\n\nQuoting @{qa or 'unknown'}{qon}{f' ({qurl})' if qurl else ''}: {q['text']}"
        quoted = {"author": qa or "unknown", "url": qurl, "text": q["text"], "at": iso(qd) if qd else None}
    posted = parse_when(t.get("createdAt"))
    item: RawItem = {
        "key": "x:" + tid,
        "lane": "x",
        "source_key": (src or {}).get("key") or (src or {}).get("id"),
        "author": author,
        "url": t.get("url") or f"https://x.com/{author}/status/{tid}",
        "text": body,
        "quoted": quoted,
        "media": tweet_media(t),
        "posted_at": iso(posted) if posted else "",
        "is_reply": bool(t.get("isReply")),
        "is_retweet": bool(t.get("retweeted_tweet")) or bool(_RT.match(str(t.get("text") or ""))),
        "lang": str(t.get("lang") or (src or {}).get("lang") or ""),
    }
    return item


def normalize_x(pages: list[dict[str, Any]], sources: list[SourceRec]) -> list[RawItem]:
    """normalizeX: drop unknown authors, repeats, retweets, and replies from non-official sources."""
    by_handle = {str(s["handle"]).lower(): s for s in _x_sources(sources)}
    rows: list[RawItem] = []
    seen: set[str] = set()
    for page in pages or []:
        for t in (page or {}).get("tweets") or []:
            if not isinstance(t, dict):
                continue
            author = (t.get("author") or {}).get("userName")
            src = by_handle.get(str(author).lower()) if author else None
            tid = str(t.get("id") or "")
            if not src or not tid or tid in seen:
                continue
            seen.add(tid)
            if t.get("retweeted_tweet") or _RT.match(str(t.get("text") or "")):
                continue
            if t.get("isReply") and src.get("tier") != "official":
                continue
            item = normalize_tweet(t, src)
            if item:
                rows.append(item)
    return rows


def _get(url: str, api_key: str, params: dict[str, Any], timeout: float) -> tuple[int | None, Any, str]:
    """(status, json, error). Retries a 503 after 5 s, then 10 s. Never retries a 402."""
    waits = list(RETRY_WAITS)
    while True:
        try:
            r = requests.get(url, headers={"X-API-Key": api_key}, params=params, timeout=timeout)
        except requests.RequestException as e:
            return None, None, scrub(f"{type(e).__name__}: {e}", api_key)
        if r.status_code == 200:
            try:
                return 200, r.json(), ""
            except ValueError:
                return 200, None, "response was not JSON"
        err = scrub(f"HTTP {r.status_code} {r.text[:160]}", api_key)
        if r.status_code == 503 and waits:
            _sleep(waits.pop(0))
            continue
        return r.status_code, None, err


def _tweets_of(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    for k in ("tweets", "data"):
        v = data.get(k)
        if isinstance(v, list):
            return [t for t in v if isinstance(t, dict)]
        if isinstance(v, dict):
            for k2 in ("tweets", "data"):
                if isinstance(v.get(k2), list):
                    return [t for t in v[k2] if isinstance(t, dict)]
    return []


def _settle(settle_s: float) -> None:
    """twitterapi.io asks clients to avoid :00 and :30; a */2 cron lands on both."""
    if settle_s <= 0:
        return
    sec = _wall() % 60
    if sec < settle_s:
        _sleep(settle_s - sec)


def collect_x(api_key: str, sources: list[SourceRec], *, full: bool, now: datetime,
              cursors: dict[str, str], timeout: float = 20.0, budget_s: float = 100.0,
              settle_s: float = 12.0, lookback_s: int = LOOKBACK_S) -> CollectResult:
    """Fast sweep (priority "fast" sources) when full is False; every enabled X source when True.
    cursors holds one watermark per handle ("x:<handle lower>" -> unix seconds of the last good read).
    lookback_s above 30 min is a one-off backfill: every query reads back that far."""
    chosen = _x_sources(sources) if full else fast_sources(sources)
    out_cursors = dict(cursors or {})
    result: CollectResult = {"items": [], "stats": [], "spend": [], "errors": [], "cursors": out_cursors}
    if not chosen:
        return result
    if not api_key:
        result["errors"].append({"source": "x", "error": "no twitterapi.io key: X lane off"})
        return result
    now_s = int(now.timestamp())
    at = iso(now)
    by_handle = {str(s["handle"]).lower(): s for s in chosen}
    batches = pack_handles([s["handle"] for s in chosen])
    calls = tweets = 0
    pages_all: list[dict[str, Any]] = []
    status_of: dict[str, tuple[bool, str | None]] = {}
    stop_reason = ""
    _settle(settle_s)
    started = _clock()
    for bi, handles in enumerate(batches):
        if stop_reason:
            break
        if _clock() - started > budget_s:
            stop_reason = f"X sweep stopped after {int(budget_s)} s; {len(batches) - bi} queries left for the next tick"
            result["errors"].append({"source": "x", "error": stop_reason})
            break
        since = since_for(handles, out_cursors, now_s, lookback_s)
        query = build_query(handles, since)
        cursor = ""
        pages: list[dict[str, Any]] = []
        failed = ""
        capped = False
        for page_no in range(MAX_PAGES):
            status, data, err = _get(SEARCH_URL, api_key, {"query": query, "queryType": "Latest", "cursor": cursor}, timeout)
            if status == 402:
                stop_reason = "402 Credits is not enough — X lane off"
                failed = stop_reason
                result["errors"].append({"source": "x", "error": stop_reason})
                break
            if status != 200 or not isinstance(data, dict):
                failed = err or f"HTTP {status}"
                result["errors"].append({"source": f"x:query{bi + 1}", "error": failed})
                break
            calls += 1
            got = _tweets_of(data)
            tweets += len(got)
            pages.append({"tweets": got})
            nxt = str(data.get("next_cursor") or "")
            if not data.get("has_next_page") or not nxt:
                break
            cursor = nxt
            if page_no == MAX_PAGES - 1:
                capped = True
        if capped:
            result["errors"].append({"source": f"x:query{bi + 1}",
                                     "error": f"page cap hit: {MAX_PAGES} pages of 20; older posts in the window were not read"})
        pages_all.extend(pages)
        for h in handles:
            status_of[h.lower()] = (not failed, failed or None)
            if not failed:
                out_cursors[_cursor_key(h)] = str(now_s)
    items = normalize_x(pages_all, chosen)
    per_source: dict[str, int] = {}
    for it in items:
        per_source[str(it["author"]).lower()] = per_source.get(str(it["author"]).lower(), 0) + 1
    for h, src in by_handle.items():
        ok, err = status_of.get(h, (False, stop_reason or "not read this tick"))
        stat: SourceStat = {"key": src.get("key") or src.get("id") or f"x:{src['handle']}", "ok": ok, "at": at, "error": err,
                            "items": per_source.get(h, 0)}
        result["stats"].append(stat)
    result["items"] = items
    if calls:
        result["spend"].append({"purpose": "x", "usd": round((calls + tweets) * USD_PER_UNIT, 6), "n": calls})
    return result


def tweet_id(id_or_url: str) -> str | None:
    s = str(id_or_url or "").strip()
    if re.fullmatch(r"\d{5,25}", s):
        return s
    m = _STATUS.search(s)
    return m.group(1) if m else None


def fetch_tweet(api_key: str, id_or_url: str, *, timeout: float = 20.0) -> tuple[RawItem | None, list[SpendRow], list[ErrorRow]]:
    """One post by id or x.com/twitter.com URL (composer)."""
    tid = tweet_id(id_or_url)
    if not tid:
        return None, [], [{"source": "x", "error": "not a post id or x.com status link"}]
    if not api_key:
        return None, [], [{"source": "x", "error": "no twitterapi.io key"}]
    status, data, err = _get(TWEETS_URL, api_key, {"tweet_ids": tid}, timeout)
    if status != 200:
        return None, [], [{"source": "x", "error": err or f"HTTP {status}"}]
    got = _tweets_of(data)
    spend: list[SpendRow] = [{"purpose": "x", "usd": round((1 + len(got)) * USD_PER_UNIT, 6), "n": 1}]
    t = next((x for x in got if str(x.get("id")) == tid), got[0] if got else None)
    if not t:
        return None, spend, [{"source": "x", "error": f"post {tid} not found (deleted or protected)"}]
    item = normalize_tweet(t, None)
    if item is None:
        return None, spend, [{"source": "x", "error": f"post {tid} had no author"}]
    return item, spend, []


def _media_kind(t: dict[str, Any]) -> tuple[str, str | None]:
    lst = _media_list(t)
    if not lst:
        return "none", None
    first = lst[0] if isinstance(lst[0], dict) else {}
    kind = "video" if any(isinstance(m, dict) and m.get("type") in ("video", "animated_gif") for m in lst) else "photo"
    return kind, first.get("media_url_https") or first.get("url")


def _int(v: Any) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def account_posts(api_key: str, handle: str, *, hours: int, now: datetime,
                  timeout: float = 20.0, count: int = 20) -> tuple[list[AccountPost], list[SpendRow], list[ErrorRow]]:
    """The account's own recent posts (day plan / perf): user/last_tweets, newest first, within `hours`."""
    h = str(handle or "").lstrip("@")
    if not api_key or not h:
        return [], [], [{"source": "x", "error": "no twitterapi.io key or handle"}]
    status, data, err = _get(LAST_TWEETS_URL, api_key, {"userName": h, "count": count}, timeout)
    if status != 200:
        return [], [], [{"source": f"x:{h}", "error": err or f"HTTP {status}"}]
    got = _tweets_of(data)
    spend: list[SpendRow] = [{"purpose": "x", "usd": round((1 + len(got)) * USD_PER_UNIT, 6), "n": 1}]
    cutoff = now.timestamp() - hours * 3600
    posts: list[AccountPost] = []
    for t in got:
        when = parse_when(t.get("createdAt"))
        if not when or when.timestamp() < cutoff:
            continue
        if t.get("retweeted_tweet") or _RT.match(str(t.get("text") or "")):
            continue
        kind, img = _media_kind(t)
        posts.append({
            "id": str(t.get("id") or ""), "at": iso(when), "text": str(t.get("text") or ""),
            "views": _int(t.get("viewCount")), "likes": _int(t.get("likeCount")),
            "is_reply": bool(t.get("isReply")), "media": kind, "img": img,
        })
    posts.sort(key=lambda p: p["at"], reverse=True)
    return posts, spend, []
