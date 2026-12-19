"""X intake (NEWS-PORT §1-2). OWNER: news builder.

Through twitterapi.io until it closed on 19 Dec 2026, and through the official X API (news/xapi.py) once the desk has
George's bearer token: the key decides. An xapi.XApiKey's reads go to news/xapi.py, which answers in twitterapi.io's
shape; there the queries of non-official handles leave replies out (each post returned is billed, and normalize_x
drops those replies anyway), the safety sweep re-reads today only (UTC: X bills a post once a UTC day), and the
spend rows carry what X bills (xapi.Ledger) instead of twitterapi.io's credits."""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import Any

import requests

from . import xapi
from ._util import iso, parse_when, scrub
from .types import AccountPost, CollectResult, ErrorRow, RawItem, SourceRec, SourceStat, SpendRow

API = "https://api.twitterapi.io"
SEARCH_URL = API + "/twitter/tweet/advanced_search"
TWEETS_URL = API + "/twitter/tweets"
LAST_TWEETS_URL = API + "/twitter/user/last_tweets"

USD_PER_UNIT = 0.00015          # 15 credits ($1 = 100,000 credits): every call, and every tweet returned
MAX_QUERY_CHARS = 500           # the API refuses over 512
MAX_PAGES = 5                   # per query per tick, for the normal window of up to 30 min
OVERLAP_S = 180                 # search-index lag
LOOKBACK_S = 30 * 60            # the normal window: a sweep every 10 min reads ~13 min
CATCHUP_MAX_S = 24 * 3600       # after any gap a handle reads back to its last good read, up to 24 h
CATCHUP_PAGES = 20              # pages per query once the window is longer than the normal 30 min
SAFETY_LOOKBACK_S = 24 * 3600   # the periodic safety sweep re-reads the last 24 h of every handle
HOLE_TRIES = 3                  # a page-capped stretch that makes no progress 3 times is given up, loudly
HOLES_PER_SWEEP = 4             # page-capped stretches re-read per full sweep, oldest first
UNTIL_CHARS = 22                # " until_time:" + 10 digits, for the hole queries
RETRY_WAITS = (5, 10)           # a 503 is not charged; retry twice, then leave the watermark alone
# twitterapi.io allows 20 requests a second per account, every client of the key together, and sends no
# rate headers; over it, a 429 that clears within seconds (twitterapi.io/qps-limits). The 00:00 UTC full
# sweep of 14 Dec met one on 1 of its 10 queries (27 handles). The desk now spaces its own requests and
# retries a 429 after 1, 2 and 4 s (or the Retry-After it sends, up to 10 s); a query that still fails
# leaves its handles' watermarks alone, so the next sweep reads the gap.
RATE_WAITS = (1, 2, 4)
RETRY_AFTER_MAX_S = 10.0
MIN_GAP_S = 0.25                # at most 4 requests a second from the desk
# Round 3 (18 Dec 2026): 59 "This search couldn't be completed right now" answers (HTTP 503, not charged) and 16
# sweeps cut short by the 100 s budget in 48 h. A 503 now costs no wait in place: the query goes to the back of the
# sweep and is tried again 3, 6 and 12 s after each failure while the other queries run. Its second retry reads
# the handles in two halves (smaller OR groups) and its third reads the fast-tier handles one by one (at most
# SINGLES_MAX a sweep); only then do its handles keep their watermarks for the next sweep. A full sweep reads the
# fast-tier handles first and then the rest stalest first, so a sweep cut short never starves the same handles.
SWEEP_RETRY_WAITS = (3.0, 6.0, 12.0)
SWEEP_TRIES = 4
SINGLES_MAX = 25
# Board analysis, 18 Dec: the retries then ran on at the end of the sweep for as long as its 100 s allowed (at 19:14
# a fast sweep whose packs and halves failed read its fast-tier handles one by one, 8 of them in vain: a 169 s tick,
# and the 19:16 tick was skipped). The tick now gives the sweep its time, the settle included (desk/tick.py
# X_SWEEP_END_S); once every query has been read once, the retries get SWEEP_RETRY_TAIL_S more at most, and a read
# still paging when the time is up stops there, its older posts queued like a page-capped read. What is not read
# keeps its watermarks for the next sweep.
SWEEP_RETRY_TAIL_S = 30.0
RETRYABLE = {None, 500, 502, 503, 504, 520, 522, 524}
# A status that stops the sweep at once: every other query would fail the same way. twitterapi.io: 402 out of
# credits, 410 the service closed (19 Dec 2026). X API: the token (401), the credits or spend cap (402; also the
# desk's own guard, Settings xDailyCapUsd, news/xapi.py paused), the app (403), the 15-minute window used up (429
# after news/xapi.py's short retries and its wait for a reset within seconds); 410 for good measure.
STOPS = {402, 410}
XAPI_STOPS = {401, 402, 403, 410, 429}
XAPI_KINDS = {SEARCH_URL: "search", TWEETS_URL: "tweets", LAST_TWEETS_URL: "last_tweets"}
# Round 3: twitterapi.io's search leaves out native retweets, and include:nativeretweets returns nothing (tested 18
# Dec, 3 tries); filter:nativeretweets returns only the retweets, packed queries included. One such query per sweep
# reads the trusted aggregators' retweets (setting trustedAggregators): each becomes the original post, read as if
# its author had posted it, with the aggregator in via_account.
RT_FILTER = " filter:nativeretweets"
# Round 3: twitterapi.io sometimes answers 200 with no posts for a query that has them (18 Dec 12:15 UTC: 22 handles'
# retweets came back empty after 8 s; the same query 6 min later held 19). An empty answer therefore moves a
# watermark no later than EMPTY_HOLD_S ago, so the next sweeps read that stretch again at no extra call; a true
# empty answer stays empty and costs nothing.
EMPTY_HOLD_S = 30 * 60
TIER_RANK = {"official": 4, "trusted_report": 3, "signal": 2, "discovery": 1, "stats": 0}

# The Riot and league accounts plus every trusted_report account (NEWS-PORT §1, priority='fast').
FAST_HANDLES = (
    "20shwn AkamaruVal anonimotum AriVLRNT ElBarcoTH erafps kohteihep Lenkee11 lhfaria LionEsportsGG "
    "RocketBullets ScanVCT Sheep_VALORANT valesportsna VALO2ASIA valohabercisi VALORANT ValorantEsports "
    "ValorINTEL vct_emea VCTatualizado vctpacific VCTTracker"
).split()

_sleep = time.sleep
_pace_sleep = time.sleep
_clock = time.monotonic
_wall = time.time
_last_request = {"at": float("-inf")}

_MEDIA_HOST = re.compile(r"^https://pbs\.twimg\.com/")
_LARGE = re.compile(r"^https://pbs\.twimg\.com/media/[^?]+$")
_RT = re.compile(r"^RT @[A-Za-z0-9_]+")

# Org accounts that post about every game the org plays (sources.json "filter": "valorant": NAVI, FURIA, Vitality...)
# are read only for tweets that name VALORANT (the game, VCT, a VAL tag, its events) or read like a roster move, in
# the languages they post in; triage then tells a VALORANT move from another game's. On 14 Dec this kept 10 of 243
# such tweets (RRQ's "WELCOME TO THE KINGDOM, RRQ @phoFPS!" among them) and left out CS2, PUBG, Halo and replies.
# Words other games share stay out: a bare "Kickoff" (Vitality's "Kickoff LAN London" and Gentle Mates' "Kick Off
# Classic" were Rocket League, and the first was drafted as VCT news), "roster", "official" and "join us".
# All-games news outlets ("filter": "valorant_only": Sheep Esports, TalkEsport, Negitaku...) must name VALORANT: a
# roster move alone is not enough. In the 7 days to 14 Dec, 21 of Sheep Esports' and TalkEsport's posts got past the
# roster words and all but one were League of Legends or BGMI moves ("Head Coach GrabbZ parts ways with Fnatic").
ORG_VALORANT = re.compile(r"valorant|\bvct\b|#vct\w*|\bval\b|#\w*val\w*|\bvlr\b|\bvcl\b|game\s*changers|"
                          r"\brbhg\b|red\s*bull\s*home\s*ground|\bchampions\s+tour\b|\bradiant\b", re.I)
# An all-games outlet's post must name VALORANT itself: "Game Changers" alone is not enough, because League of Legends
# has a Game Changers scene too (Sheep Esports, 10 Dec: Delicate's retirement, Vitality's Rising Bees).
OUTLET_VALORANT = re.compile(ORG_VALORANT.pattern.replace(r"game\s*changers|", ""), re.I)
ORG_ROSTER = re.compile(r"\bwelcome\b|\bjoin(s|ed|ing)\b|\bsign(s|ed|ing)\b|\bpart(s|ed|ing)?\s+ways\b|\bfarewell\b|"
                        r"\bleav(e|es|ing)\b|\bstep(s|ped|ping)?\s+(down|away|back)\b|\bbench(ed)?\b|\binactive\b|"
                        r"\bfree\s+agen|\bcontract\b|\bnew\s+(igl|coach|head\s+coach|player|member|era)\b|"
                        r"\bannounc|\bofficially\b|bem[-\s]?vind|bienvenu|bienvenid|ho[şs]\s*geldin|ようこそ|加入|환영|欢迎|"
                        r"入団|\bdespedi|obrigad[oa]\s+por\s+tudo|merci\s+pour\s+tout", re.I)


def passes_filter(src: SourceRec | dict[str, Any], text: str) -> bool:
    """False for a tweet from a "valorant"-filtered org account that names neither VALORANT nor a roster move, and
    for a tweet from a "valorant_only" news outlet (Sheep Esports, TalkEsport...) that does not name VALORANT."""
    kind = str(src.get("filter") or "")
    if kind == "valorant_only":
        return bool(OUTLET_VALORANT.search(text or ""))
    if kind != "valorant":
        return True
    return bool(ORG_VALORANT.search(text or "") or ORG_ROSTER.search(text or ""))
_STATUS = re.compile(r"(?:x|twitter)\.com/(?:#!/)?(?:[A-Za-z0-9_]{1,15}|i(?:/web)?)/status(?:es)?/(\d{5,25})", re.I)


def _hole_key(handle: str) -> str:
    """A stretch a page-capped read did not reach: "since:until:tries" (unix seconds)."""
    return "xhole:" + str(handle).lstrip("@").lower()


def _cursor_key(handle: str) -> str:
    return "x:" + handle.lower()


def _rt_cursor_key(handle: str) -> str:
    """The watermark of an aggregator's retweets: its own, so a failed retweet read never moves "x:<handle>"."""
    return "xrt:" + str(handle).lstrip("@").lower()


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


def build_query(handles: list[str], since: int, until: int | None = None, retweets: bool = False,
                replies: bool = True) -> str:
    q = "(" + " OR ".join("from:" + h for h in handles) + ")" + (RT_FILTER if retweets else "")
    q += "" if replies else " -filter:replies"
    q += " since_time:" + str(int(since))
    return q + (" until_time:" + str(int(until)) if until else "")


def pack_handles(handles: list[str], limit: int = MAX_QUERY_CHARS, keep_order: bool = False) -> list[list[str]]:
    """Handles sorted case-insensitively (or kept in the given order), packed so each query stays within limit
    (10-digit since_time)."""
    seen: dict[str, str] = {}
    for h in handles:
        seen.setdefault(str(h).lstrip("@").lower(), str(h).lstrip("@"))
    ordered = list(seen.values()) if keep_order else sorted(seen.values(), key=str.lower)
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


def _mark(cursors: dict[str, str], handle: str) -> int:
    try:
        return int(float(cursors.get(_cursor_key(handle))))
    except (TypeError, ValueError):
        return -1


def packs_apart(handles: list[str], limit: int = MAX_QUERY_CHARS, apart: set[str] | None = None,
                keep_order: bool = False) -> list[list[str]]:
    """pack_handles, with the handles in apart (lowercase) packed on their own first when apart is given."""
    if apart is None:
        return pack_handles(handles, limit, keep_order)
    mine = [h for h in handles if str(h).lstrip("@").lower() in apart]
    rest = [h for h in handles if str(h).lstrip("@").lower() not in apart]
    return pack_handles(mine, limit, keep_order) + pack_handles(rest, limit, keep_order)


def sweep_packs(chosen: list[SourceRec], cursors: dict[str, str], *, full: bool,
                apart: set[str] | None = None) -> list[list[str]]:
    """The sweep's queries in reading order. A fast sweep packs the fast-tier handles as before. A full sweep reads
    the fast-tier handles first, then every other handle stalest first (no watermark first), packed in that order: a
    sweep the budget cuts short leaves the freshest handles for the next one, and each query's handles share a
    watermark, so none drags a fresh handle into a long catch-up read. apart (X API: the official handles, whose
    replies are kept): those handles never share a query with the others, whose queries leave replies out."""
    handles = [str(s["handle"]) for s in chosen]
    if not full:
        return packs_apart(handles, apart=apart)
    fast = {str(s["handle"]).lower() for s in fast_sources(chosen)}
    first = [h for h in handles if h.lower() in fast]
    rest = sorted((h for h in handles if h.lower() not in fast), key=lambda h: (_mark(cursors, h), h.lower()))
    return packs_apart(first, apart=apart) + packs_apart(rest, apart=apart, keep_order=True)


def since_for(handles: list[str], cursors: dict[str, str], now_s: int, lookback_s: int = LOOKBACK_S,
              key: Any = None) -> int:
    """Where one packed query starts reading.

    A backfill or the safety sweep (lookback_s above 30 min) reads its whole window. Otherwise the query
    starts at min(last good read) - 180 s, so after a gap (downtime, a failed or skipped query, a sweep cut
    short) it reaches back as far as the gap, up to 24 h. A handle with no watermark yet (a new source, the
    first run) reads the last 24 h. Beta 1 floored this at now - 30 min, so any gap over 30 min was lost."""
    if lookback_s and lookback_s > LOOKBACK_S:
        return now_s - int(lookback_s)
    floor = now_s - CATCHUP_MAX_S
    marks: list[int] = []
    for h in handles:
        raw = cursors.get((key or _cursor_key)(h))
        try:
            marks.append(int(float(raw)))
        except (TypeError, ValueError):
            return floor
    if not marks:
        return floor
    return max(floor, min(marks) - OVERLAP_S)


def pages_for(since: int, now_s: int, until: int | None = None) -> int:
    """5 pages for the normal window; 20 when catching up, so a 24 h read of ~26 handles is not cut short."""
    return MAX_PAGES if (until or now_s) - since <= LOOKBACK_S + OVERLAP_S else CATCHUP_PAGES


def _read(api_key: str, query: str, max_pages: int, timeout: float,
          waits_503: tuple[float, ...] = RETRY_WAITS, deadline: float | None = None) -> dict[str, Any]:
    """One search, newest first, up to max_pages pages (20 posts each on twitterapi.io, up to 100 on the X API).
    {pages, calls, tweets, usd (what the X API billed), failed, stop (STOPS), capped, cut, oldest (unix s of the
    oldest post read)}.
    waits_503: the in-place waits before trying a 503 again (the sweep passes none: it retries later itself).
    deadline (_clock time): no further page once it has passed; the read is then capped and "cut"."""
    out: dict[str, Any] = {"pages": [], "calls": 0, "tweets": 0, "usd": 0.0, "failed": "", "status": None, "stop": "",
                           "capped": False, "cut": False, "oldest": None}
    cursor = ""
    for page_no in range(max_pages):
        if page_no and deadline is not None and _clock() >= deadline:
            out["capped"] = out["cut"] = True
            break
        status, data, err = _get(SEARCH_URL, api_key, {"query": query, "queryType": "Latest", "cursor": cursor}, timeout,
                                 waits_503=waits_503)
        out["usd"] += xapi.usd_of(data) or 0.0
        if status in (XAPI_STOPS if _is_xapi(api_key) else STOPS):
            out["stop"] = out["failed"] = _stop_note(status, err, api_key)
            break
        if status != 200 or not isinstance(data, dict):
            out["failed"] = err or f"HTTP {status}"
            out["status"] = status
            break
        out["calls"] += 1
        got = _tweets_of(data)
        out["tweets"] += len(got)
        out["pages"].append({"tweets": got})
        for t in got:
            when = parse_when(t.get("createdAt"))
            if when is not None and (out["oldest"] is None or int(when.timestamp()) < out["oldest"]):
                out["oldest"] = int(when.timestamp())
        nxt = str(data.get("next_cursor") or "")
        if not data.get("has_next_page") or not nxt:
            break
        cursor = nxt
        if page_no == max_pages - 1:
            out["capped"] = True
    return out


def _parse_hole(raw: Any) -> tuple[int, int, int] | None:
    try:
        parts = [int(float(p)) for p in str(raw).split(":")]
    except (TypeError, ValueError):
        return None
    if len(parts) < 2:
        return None
    return parts[0], parts[1], (parts[2] if len(parts) > 2 else 0)


def _add_hole(cursors: dict[str, str], handle: str, since: int, until: int) -> None:
    """Remember a stretch [since, until) a capped read did not reach; two stretches merge into one."""
    old = _parse_hole(cursors.get(_hole_key(handle)))
    if old:
        since, until = min(since, old[0]), max(until, old[1])
    if until > since:
        cursors[_hole_key(handle)] = f"{since}:{until}:{old[2] if old else 0}"   # tries survive a merge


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
    """normalizeX: drop unknown authors, repeats, retweets, replies from non-official sources, and an org account's
    tweets about its other games (passes_filter)."""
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
            if item and passes_filter(src, str(item.get("text") or "")):
                rows.append(item)
    return rows


def _rank(src: SourceRec | dict[str, Any] | None) -> int:
    return TIER_RANK.get(str((src or {}).get("tier") or ""), -1)


def normalize_retweets(pages: list[dict[str, Any]], aggregators: dict[str, SourceRec],
                       sources: list[SourceRec]) -> list[RawItem]:
    """The trusted aggregators' native retweets as the original posts (round 3).

    Each retweet becomes the post it repeats: its author, text, time and URL, key "x:<original id>", so it dedupes
    against the same post read from its author. Its trust is the higher of the aggregator's and the author's: a
    source row for the author at least as trusted as the aggregator is used (its tier, speaker and team), else the
    aggregator's row. via_account names the aggregator, via_url the retweet. The aggregator's choice to retweet
    stands for the reply and org-account rules: a retweeted reply is kept, and a multi-game org's post is not held
    to its VALORANT filter (the prefilter still drops other games)."""
    by_handle = {str(s["handle"]).lower(): s for s in _x_sources(sources)}
    rows: list[RawItem] = []
    seen: set[str] = set()
    for page in pages or []:
        for t in (page or {}).get("tweets") or []:
            if not isinstance(t, dict):
                continue
            by = str((t.get("author") or {}).get("userName") or "")
            agg = aggregators.get(by.lower())
            rt = t.get("retweeted_tweet")
            if agg is None or not isinstance(rt, dict):
                continue
            oid = str(rt.get("id") or "")
            author = str((rt.get("author") or {}).get("userName") or "")
            if not oid or not author or oid in seen or author.lower() == by.lower():
                continue                    # a retweet of his own post: his own search reads it
            seen.add(oid)
            own = by_handle.get(author.lower())
            src = own if own is not None and _rank(own) >= _rank(agg) else agg
            item = normalize_tweet(rt, src)
            if item is None:
                continue
            when = parse_when(t.get("createdAt"))
            item["via_account"] = str(agg["handle"])
            item["via_key"] = str(agg.get("key") or agg.get("id") or f"x:{agg['handle']}")
            item["via_url"] = str(t.get("url") or f"https://x.com/{by}/status/{t.get('id')}")
            item["retweeted_at"] = iso(when) if when else ""
            rows.append(item)
    return rows


def _pace() -> None:
    """Space requests at least MIN_GAP_S apart."""
    wait = MIN_GAP_S - (_clock() - _last_request["at"])
    if wait > 0:
        _pace_sleep(wait)
    _last_request["at"] = _clock()


def _retry_after(r: Any, default: float) -> float:
    raw = (getattr(r, "headers", None) or {}).get("Retry-After")
    try:
        return max(0.0, min(float(raw), RETRY_AFTER_MAX_S))
    except (TypeError, ValueError):
        return float(default)


def _is_xapi(api_key: Any) -> bool:
    return isinstance(api_key, xapi.XApiKey)


def _stop_note(status: int | None, err: str, api_key: Any) -> str:
    if str(err or "").startswith(xapi.PAUSED):        # the spend guard (xDailyCapUsd): its own sentence says it all
        return err
    if not _is_xapi(api_key) and status == 402:
        return "402 Credits is not enough — X lane off"
    if not _is_xapi(api_key) and status == 410:
        return "410 twitterapi.io has closed its API (19 Dec 2026) — X lane off until the X API token is set"
    if status == 429:
        return f"{err}; the X sweep stops here and the next one reads the gap"
    return f"{err or f'HTTP {status}'} — X lane off"


def _get(url: str, api_key: str, params: dict[str, Any], timeout: float,
         waits_503: tuple[float, ...] = RETRY_WAITS) -> tuple[int | None, Any, str]:
    """(status, json, error). Retries a 429 (too many requests a second) after 1, 2 and 4 s or its
    Retry-After, and a 503 after each of waits_503 (5 s, then 10 s). Never retries a 402.
    An xapi.XApiKey's read goes to the X API (news/xapi.py), paced the same way, under the key's spend guard."""
    if _is_xapi(api_key):
        return xapi.get(XAPI_KINDS.get(url, url), str(api_key), params, timeout, waits_503=waits_503, pace=_pace,
                        sleep=_sleep, cap_usd=getattr(api_key, "cap_usd", None))
    waits = list(waits_503)
    rate_waits = list(RATE_WAITS)
    while True:
        _pace()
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
        if r.status_code == 429 and rate_waits:
            _sleep(_retry_after(r, rate_waits.pop(0)))
            continue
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
              settle_s: float = 12.0, lookback_s: int = LOOKBACK_S,
              aggregators: list[str] | None = None) -> CollectResult:
    """Fast sweep (priority "fast" sources) when full is False; every enabled X source when True.
    cursors holds one watermark per handle ("x:<handle lower>" -> unix seconds of the last good read)
    and, for a read the page cap cut short, the stretch it did not reach ("xhole:<handle lower>").
    lookback_s above 30 min is a backfill or the safety sweep: every query reads back that far.
    Each query reads from its handles' watermarks (up to 24 h back after a gap), with 20 pages instead
    of 5 when the window is longer than 30 min; full sweeps then re-read the capped stretches.
    aggregators (setting trustedAggregators): enabled X handles whose native retweets are read first, every sweep,
    by one filter:nativeretweets query with its own watermarks ("xrt:<handle lower>"); see normalize_retweets.
    A query that fails with a 503, a 5xx or a timeout is tried again later in the sweep (SWEEP_RETRY_WAITS), then
    in halves, then its fast-tier handles one by one; result["retries"] counts the retries, result["recovered"]
    the queries a retry saved. budget_s counts from the call, the settle included: the first reads stop there,
    and the retries SWEEP_RETRY_TAIL_S after the last first read at the latest."""
    chosen = _x_sources(sources) if full else fast_sources(sources)
    out_cursors = dict(cursors or {})
    result: CollectResult = {"items": [], "stats": [], "spend": [], "errors": [], "cursors": out_cursors}
    every = {str(s["handle"]).lower(): s for s in _x_sources(sources)}
    aggs = {h: every[h] for h in dict.fromkeys(str(a).lstrip("@").lower() for a in aggregators or []) if h in every}
    if not chosen and not aggs:
        return result
    if not api_key:
        result["errors"].append({"source": "x", "error": "no twitterapi.io key: X lane off"})
        return result
    now_s = int(now.timestamp())
    at = iso(now)
    xa = _is_xapi(api_key)
    if xa:
        xapi.restore(out_cursors, now)
        pause = xapi.paused_for(api_key)
        if pause:                                     # X's bill is at xDailyCapUsd: nothing read, every watermark kept
            result["note"] = pause + "."              # type: ignore[typeddict-unknown-key]
            return result
    by_handle = {str(s["handle"]).lower(): s for s in chosen}
    fast_set = {str(s["handle"]).lower() for s in fast_sources(chosen)} if full else set(by_handle)
    official = {h for h, s in every.items() if s.get("tier") == "official"} if xa else None
    jobs: list[dict[str, Any]] = []
    for pack in pack_handles([str(s["handle"]) for s in aggs.values()], MAX_QUERY_CHARS - len(RT_FILTER)):
        jobs.append({"handles": pack, "rt": True, "n": 0, "part": "", "tries": 0, "replies": True})
    for n, pack in enumerate(sweep_packs(chosen, out_cursors, full=full, apart=official), 1):
        jobs.append({"handles": pack, "rt": False, "n": n, "part": "", "tries": 0,
                     "replies": official is None or pack[0].lower() in official})
    n_queries = sum(1 for j in jobs if not j["rt"])
    tally: dict[str, Any] = {"calls": 0, "tweets": 0, "usd": 0.0, "retries": 0, "recovered": 0, "singles": 0}
    pages_x: list[dict[str, Any]] = []
    pages_rt: list[dict[str, Any]] = []
    status_of: dict[str, tuple[bool, str | None]] = {}
    stop_reason = ""
    started = _clock()
    _settle(0 if xa else settle_s)                      # the X API asks for no such pause
    end = started + budget_s
    retry_end = end
    queue = list(jobs)
    waiting: list[tuple[float, int, dict[str, Any]]] = []
    seq = 0
    first_pass = True

    def label(job: dict[str, Any]) -> str:
        if job["rt"]:
            return "x:retweets"
        return f"x:query{job['n']}" + (f"{job['part']}" if job["part"] else "")

    def give_up(job: dict[str, Any], handles: list[str], why: str) -> None:
        if not handles:
            return
        what = "retweet watermark" if job["rt"] else "watermark"
        who = (f"{len(handles)} handles keep their {what}s" if len(handles) != 1
               else f"@{handles[0]} keeps its {what}")
        result["errors"].append({"source": label(job), "error": f"{why} ({who}; the next sweep reads the gap)"})
        if not job["rt"]:
            for h in handles:
                status_of[h.lower()] = (False, why)

    while queue or waiting:
        if _clock() - started > budget_s:
            left = sum(1 for j in queue if not j["rt"] and not j["tries"] and not j["part"])
            if left:
                stop_reason = f"X sweep stopped after {int(budget_s)} s; {left} queries left for the next tick"
                result["errors"].append({"source": "x", "error": stop_reason})
            break
        if queue:
            job = queue.pop(0)
        else:
            if first_pass:                                     # every query read once: the retries' own time
                first_pass = False
                retry_end = min(end, _clock() + SWEEP_RETRY_TAIL_S)
            waiting.sort(key=lambda w: (w[0], w[1]))
            ready_at, _, job = waiting[0]
            if max(ready_at, _clock()) > retry_end:
                break                                          # the retries left wait for the next sweep
            waiting.pop(0)
            wait = ready_at - _clock()
            if wait > 0:
                _sleep(wait)
        key = _rt_cursor_key if job["rt"] else _cursor_key
        since = since_for(job["handles"], out_cursors, now_s, lookback_s, key=key)
        if xa and lookback_s > LOOKBACK_S:              # the safety sweep: today (UTC), and any gap the marks show
            since = min(max(since, now_s - now_s % 86400), since_for(job["handles"], out_cursors, now_s, key=key))
        max_pages = pages_for(since, now_s)
        got = _read(api_key, build_query(job["handles"], since, retweets=job["rt"], replies=job["replies"]), max_pages,
                    timeout, waits_503=(), deadline=None if job["rt"] else retry_end)
        tally["calls"] += got["calls"]
        tally["tweets"] += got["tweets"]
        tally["usd"] += got["usd"]
        (pages_rt if job["rt"] else pages_x).extend(got["pages"])
        if got["stop"]:
            stop_reason = got["stop"]
            result["errors"].append({"source": "x", "error": stop_reason})
            break
        if got["failed"]:
            job = dict(job, tries=job["tries"] + 1, last=got["failed"])
            if got["status"] not in RETRYABLE or job["tries"] >= SWEEP_TRIES:
                give_up(job, job["handles"], got["failed"])
                continue
            parts, dropped = _retry_parts(job, fast_set, SINGLES_MAX - tally["singles"])
            tally["singles"] += sum(1 for pt in parts if pt["part"].startswith(":"))
            give_up(job, dropped, got["failed"])
            for pt in parts:
                seq += 1
                waiting.append((_clock() + SWEEP_RETRY_WAITS[job["tries"] - 1], seq, pt))
            tally["retries"] += 1
            continue
        if job["tries"]:
            tally["recovered"] += 1
        if got["capped"] and not job["rt"]:
            why = (f"the sweep's time ran out after {got['calls']} pages" if got["cut"]
                   else f"page cap hit: {max_pages} pages of 20")
            result["errors"].append({"source": label(job),
                                     "error": f"{why}; the older posts in the window are queued and read on the next "
                                              f"full sweeps"})
        for h in job["handles"]:
            out_cursors[key(h)] = str(now_s if got["tweets"] else max(_num(out_cursors.get(key(h))), now_s - EMPTY_HOLD_S))
            if not job["rt"]:
                status_of[h.lower()] = (True, None)
                if got["capped"]:
                    _add_hole(out_cursors, h, since, got["oldest"] or now_s)
    for _, _, job in waiting:
        give_up(job, job["handles"], str(job.get("last") or "not read this tick"))
    if full and not stop_reason:
        waiting_holes = [s["handle"] for s in chosen if _hole_key(s["handle"]) in (cursors or {})]
        hole = _fill_holes(api_key, waiting_holes, out_cursors, now_s, timeout, end - _clock(), apart=official)
        tally["calls"] += hole["calls"]
        tally["tweets"] += hole["tweets"]
        tally["usd"] += hole["usd"]
        pages_x.extend(hole["pages"])
        result["errors"].extend(hole["errors"])
    items = normalize_x(pages_x, chosen)
    if aggs:
        known = {it["key"]: it for it in items}
        for it in normalize_retweets(pages_rt, aggs, sources):
            if it["key"] in known:                      # read from its author this sweep too: one item
                for k in ("via_account", "via_url", "retweeted_at"):
                    known[it["key"]].setdefault(k, it.get(k))
            else:
                items.append(it)
                known[it["key"]] = it
    per_source: dict[str, int] = {}
    for it in items:
        per_source[str(it["author"]).lower()] = per_source.get(str(it["author"]).lower(), 0) + 1
    for h, src in by_handle.items():
        ok, err = status_of.get(h, (False, stop_reason or "not read this tick"))
        stat: SourceStat = {"key": src.get("key") or src.get("id") or f"x:{src['handle']}", "ok": ok, "at": at, "error": err,
                            "items": per_source.get(h, 0)}
        result["stats"].append(stat)
    result["items"] = items
    result["retries"] = tally["retries"]             # type: ignore[typeddict-unknown-key]
    result["recovered"] = tally["recovered"]         # type: ignore[typeddict-unknown-key]
    result["queries"] = n_queries                    # type: ignore[typeddict-unknown-key]
    if tally["calls"] or tally["usd"]:
        usd = tally["usd"] if xa else (tally["calls"] + tally["tweets"]) * USD_PER_UNIT
        result["spend"].append({"purpose": "x", "usd": round(usd, 6), "n": tally["calls"]})
    if xa:
        xapi.save(out_cursors)
        result["billed"] = xapi.LEDGER.today()          # type: ignore[typeddict-unknown-key]
    return result


def _num(raw: Any) -> int:
    try:
        return int(float(raw))
    except (TypeError, ValueError):
        return 0


def _retry_parts(job: dict[str, Any], fast_set: set[str], singles_left: int) -> tuple[list[dict[str, Any]], list[str]]:
    """What a failed query tries next: the same query after its first failure; two halves after its second (smaller
    OR groups); after its third, each fast-tier handle on its own (up to singles_left), the others waiting for the
    next sweep. Returns (queries to try, handles given up for this sweep). A retweet query is retried whole."""
    hs = list(job["handles"])
    tries = int(job["tries"])
    if tries <= 1 or job["rt"] or (len(hs) == 1 and tries < SWEEP_TRIES):
        return [job], []
    if tries == 2:
        mid = (len(hs) + 1) // 2
        base = job["part"] or ""
        return [dict(job, handles=hs[:mid], part=base + "a"), dict(job, handles=hs[mid:], part=base + "b")], []
    fast = [h for h in hs if h.lower() in fast_set][:max(0, singles_left)]
    rest = [h for h in hs if h not in fast]
    return [dict(job, handles=[h], part=":" + h) for h in fast], rest


def _fill_holes(api_key: str, handles: list[str], cursors: dict[str, str], now_s: int, timeout: float,
                budget_s: float, apart: set[str] | None = None) -> dict[str, Any]:
    """Re-read the stretches a page-capped read did not reach, with until_time, oldest first.
    A stretch older than 24 h, or one that makes no progress in 3 tries, is dropped and reported.
    apart: as for sweep_packs (the X API's official handles, the others' replies left out)."""
    out: dict[str, Any] = {"pages": [], "calls": 0, "tweets": 0, "usd": 0.0, "errors": []}
    groups: dict[tuple[int, int, int], list[str]] = {}
    for h in handles:
        key = _hole_key(h)
        if key not in cursors:
            continue
        hole = _parse_hole(cursors.get(key))
        if hole is None or hole[1] <= max(hole[0], now_s - CATCHUP_MAX_S):
            cursors.pop(key, None)
            continue
        if hole[2] >= HOLE_TRIES:
            cursors.pop(key, None)
            out["errors"].append({"source": f"x:{h}", "error": f"gave up re-reading {iso_s(hole[0])} to {iso_s(hole[1])} "
                                                               f"after {HOLE_TRIES} tries; posts in it may be missing"})
            continue
        since = max(hole[0], now_s - CATCHUP_MAX_S)
        groups.setdefault((since, hole[1], hole[2]), []).append(h)
    started = _clock()
    for (since, until, tries), group in sorted(groups.items())[:HOLES_PER_SWEEP]:
        for pack in packs_apart(group, MAX_QUERY_CHARS - UNTIL_CHARS, apart):
            if _clock() - started > budget_s:
                return out
            replies = apart is None or pack[0].lower() in apart
            got = _read(api_key, build_query(pack, since, until + 1, replies=replies), CATCHUP_PAGES, timeout,
                        deadline=started + budget_s)
            out["calls"] += got["calls"]
            out["tweets"] += got["tweets"]
            out["usd"] += got["usd"]
            out["pages"].extend(got["pages"])
            if got["stop"]:
                out["errors"].append({"source": "x", "error": got["stop"]})
                return out
            for h in pack:
                key = _hole_key(h)
                if got["failed"]:
                    cursors[key] = f"{since}:{until}:{tries + (0 if got['status'] == 429 else 1)}"
                elif not got["capped"]:
                    cursors.pop(key, None)
                elif got["oldest"] is not None and since < got["oldest"] < until:
                    cursors[key] = f"{since}:{got['oldest']}:{tries}"
                else:
                    cursors[key] = f"{since}:{until}:{tries + 1}"
            if got["failed"]:
                out["errors"].append({"source": "x:hole", "error": got["failed"]})
    return out


def iso_s(ts: int) -> str:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%d %b %H:%M UTC")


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
    billed = xapi.usd_of(data)
    if status != 200:
        return None, ([{"purpose": "x", "usd": billed, "n": 1}] if billed else []), \
            [{"source": "x", "error": err or f"HTTP {status}"}]
    got = _tweets_of(data)
    usd = billed if billed is not None else (1 + len(got)) * USD_PER_UNIT
    spend: list[SpendRow] = [{"purpose": "x", "usd": round(usd, 6), "n": 1}]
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
    """The account's own recent posts (day plan / perf): user/last_tweets, newest first, within `hours`.
    On the X API: a search of the account's posts in the window, replies and retweets left out."""
    h = str(handle or "").lstrip("@")
    if not api_key or not h:
        return [], [], [{"source": "x", "error": "no twitterapi.io key or handle"}]
    params: dict[str, Any] = {"userName": h, "count": count}
    if _is_xapi(api_key):
        params["_since"] = int(now.timestamp() - hours * 3600)
    status, data, err = _get(LAST_TWEETS_URL, api_key, params, timeout)
    if status != 200:
        return [], [], [{"source": f"x:{h}", "error": err or f"HTTP {status}"}]
    got = _tweets_of(data)
    billed = xapi.usd_of(data)
    usd = billed if billed is not None else (1 + len(got)) * USD_PER_UNIT
    spend: list[SpendRow] = [{"purpose": "x", "usd": round(usd, 6), "n": 1}]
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
