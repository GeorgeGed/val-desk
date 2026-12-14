"""Reddit: r/ValorantCompetitive and r/VALORANT (Riot's own posts and news flairs). OWNER: sources lane.

Two routes, chosen by a source row's "route" (default "arctic"):
- "arctic": Arctic Shift (arctic-shift.photon-reddit.com/api/posts/search), a free public archive of Reddit that
  takes in each post about 5 to 30 s after it is made. No account and no key. Its terms ask only for a
  considerate rate ("a couple requests per second" is fine); a 429 says when to come back (X-RateLimit-Reset)
  and the lane rests until then. Each run asks for r/ValorantCompetitive's posts of the last REREAD_HOURS
  (scores grow there: the archive refreshes them a few hours in) and r/VALORANT's since the last read, 25 a
  page (it refuses 100 when busy), reaching back FIRST_HOURS (or the desk's newsMaxAgeHours, if less) after a gap.
  Reddit itself refuses the desk from Cloud Run, from the relay (Cloudflare) and from the Mac (14 Dec), so
  this is the route that works without a Reddit account.
- "reddit": Reddit's own JSON listings (www.reddit.com/r/<sub>/<listing>.json), through the relay when it is
  on, directly otherwise. Kept for the day Reddit lets the desk in: Reddit's OAuth API (a registered app)
  answers the same listings, so only the base URL and a token would change. Reddit's refusal is a 403/429 or
  its "blocked by network security" page; the lane then rests PAUSE_MIN minutes (cursor "reddit:pause_until").

What is kept, per subreddit (RULES): posts linking off Reddit whatever their score (they carry the news: a
tweet, a news site); text posts and Reddit-hosted images when their flair is a news one (News, Esports...) or
once they have SELF_MIN_SCORE upvotes; never megathreads, removed posts, or the fluff, humour, clip and question
flairs. r/VALORANT keeps only Riot's own posts and the news, patch and official flairs (its Esports flair is
mostly recruitment posts).
Tier "discovery": a post is a lead unless it relays a report (a tweet or a news site in its link).
"""
from __future__ import annotations

import hashlib
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import requests

from . import web
from ._util import iso, scrub
from .types import CollectResult, RawItem, SourceRec, SourceStat
from .vlrforum import echo_keys, quiet_old_links
from .x import source_kind, source_on

BASE = "https://www.reddit.com"
USER_AGENT = "web:val-desk:1.0 (VALORANT news desk; read-only, low volume)"
LIMIT = 50
PAUSE_MIN = 60
BODY_MAX = 2000
SELF_MIN_SCORE = 25
DEFAULT_ROUTE = "arctic"

ARCTIC_URL = "https://arctic-shift.photon-reddit.com/api/posts/search"
ARCTIC_FIELDS = ("id,title,selftext,url,created_utc,link_flair_text,score,num_comments,over_18,distinguished,"
                 "author,author_flair_text,subreddit,retrieved_on")      # the archive's selectable fields only
ARCTIC_LIMIT = 25               # 100 is refused when the archive is busy ("Timeout. Maybe slow down a bit", 14 Dec)
ARCTIC_PAGES = 6                # per subreddit per run, when a page comes back full (a day of r/VALORANT)
ARCTIC_GAP_S = 1.0              # between two requests to the archive
ARCTIC_RETRIES_S = (5.0, 10.0)  # waits before a 2nd and 3rd try after the archive's "Timeout" answer, which comes
                                # and goes within seconds (14 Dec: 422, 422, then 200 five seconds on)
ARCTIC_REST_MIN_S = 60          # the shortest rest after a 429
REREAD_HOURS = 6                # each run re-reads this much, so a post's score can pass the bar
FIRST_HOURS = 24                # with no read yet, or after a longer gap

DROP_FLAIRS = re.compile(r"fluff|humou?r|meme|highlight|clip|question|help|fan\s*art|cosplay|stream|giveaway|"
                         r"pick'?em|tier\s*list|creative|gameplay|lfg|educational|discussion\s+thread|match\s+thread",
                         re.I)
OFFICIAL_FLAIRS = re.compile(r"riot|official|news|patch|game\s*update|dev|announcement|leak", re.I)
NEWS_FLAIRS = re.compile(r"news|esports|official|announcement|roster|leak|rumou?r|transfer", re.I)
MEGATHREAD = re.compile(r"\b(match thread|post-?match thread|daily discussion|weekly|megathread|free talk|"
                        r"questions? thread|pick'?ems?|(live\s+)?discussion thread)\b", re.I)

# Listings read (Reddit's route), hours re-read (the archive) and rules, by subreddit (lower case). r/VALORANT keeps
# posts by flair alone, so it re-reads only a quarter of an hour. Unknown subreddits: "new", the default rules.
RULES: dict[str, dict[str, Any]] = {
    "valorantcompetitive": {"listings": ("new", "rising"), "official_only": False, "reread_hours": REREAD_HOURS},
    "valorant": {"listings": ("new", "hot"), "official_only": True, "reread_hours": 0.25},
}
DEFAULT_RULES: dict[str, Any] = {"listings": ("new",), "official_only": False, "reread_hours": REREAD_HOURS}


def listing_url(sub: str, listing: str) -> str:
    return f"{BASE}/r/{sub}/{listing}.json?limit={LIMIT}&raw_json=1"


def arctic_url(sub: str, after: datetime, before: int | None = None) -> str:
    q: dict[str, Any] = {"subreddit": sub, "after": iso(after), "limit": ARCTIC_LIMIT, "sort": "desc",
                         "fields": ARCTIC_FIELDS}
    if before:
        q["before"] = int(before)
    return ARCTIC_URL + "?" + urlencode(q)


def _sleep(s: float) -> None:
    time.sleep(s)


def _refused(r: requests.Response) -> str:
    ctype = str(r.headers.get("content-type") or "").lower()
    if r.status_code in (401, 403, 429):
        return f"HTTP {r.status_code}"
    if r.status_code == 200 and "json" not in ctype:
        return "a blocked-by-network-security page instead of JSON"
    if r.status_code != 200:
        return f"HTTP {r.status_code}"
    return ""


def keep_post(p: dict[str, Any], *, official_only: bool, self_min_score: int = SELF_MIN_SCORE) -> tuple[bool, str]:
    title = str(p.get("title") or "")
    flair = str(p.get("link_flair_text") or "")
    if p.get("stickied") or MEGATHREAD.search(title):
        return False, "megathread"
    if p.get("removed_by_category") or title.strip().startswith("[ Removed") or p.get("over_18"):
        return False, "removed"
    if official_only:
        riot = str(p.get("distinguished") or "") == "admin" or bool(re.search(r"riot", str(p.get("author_flair_text") or ""), re.I))
        if not riot and not OFFICIAL_FLAIRS.search(flair):
            return False, "not an official or news flair"
        return True, ""
    if flair and DROP_FLAIRS.search(flair):
        return False, f"flair {flair}"
    if not outside_link(p) and not NEWS_FLAIRS.search(flair) and int(p.get("score") or 0) < self_min_score:
        return False, "own post or Reddit-hosted image below the score bar"
    return True, ""


_REDDIT_HOSTED = re.compile(r"^(?:/|https?://(?:[a-z0-9-]+\.)?(?:reddit\.com|redd\.it)/)", re.I)


def outside_link(p: dict[str, Any]) -> str:
    """The post's link when it leads off Reddit (a tweet, a news site); "" for text posts, images, videos and
    galleries hosted on Reddit, which only count once they have votes."""
    if p.get("is_self"):
        return ""
    link = str(p.get("url_overridden_by_dest") or p.get("url") or "")
    return "" if not link or _REDDIT_HOSTED.match(link) else link


def normalize_post(p: dict[str, Any], src: SourceRec) -> RawItem | None:
    pid = str(p.get("id") or "")
    title = str(p.get("title") or "").strip()
    if not pid or not title:
        return None
    link = outside_link(p)
    sub = str(p.get("subreddit") or src.get("handle") or "")
    permalink = BASE + str(p.get("permalink") or (f"/r/{sub}/comments/{pid}/" if sub else f"/comments/{pid}/"))
    body = str(p.get("selftext") or "").strip()[:BODY_MAX]
    try:
        posted = datetime.fromtimestamp(float(p.get("created_utc")), timezone.utc)
    except (TypeError, ValueError):
        posted = None
    parts = [title]
    if body:
        parts.append(body)
    if link:
        parts.append(f"Link: {link}")
    flair = str(p.get("link_flair_text") or "").strip()
    echoes = echo_keys(" ".join(parts))
    parts = [quiet_old_links(x, posted) for x in parts]
    if link and not echoes:
        echoes = ["rss:" + hashlib.sha1(link.encode("utf-8")).hexdigest()]
    return {
        "key": f"reddit:{pid}", "lane": "reddit", "source_key": src.get("key") or src.get("id"),
        "author": f"r/{sub}", "url": permalink, "text": "\n".join(parts), "title": title + (f" [{flair}]" if flair else ""),
        "quoted": None, "media": [], "posted_at": iso(posted) if posted else "", "is_reply": False,
        "is_retweet": False, "lang": "", "echo_of": echoes,
    }


def _read_reddit(src: SourceRec, rules: dict[str, Any], timeout: float) -> tuple[list[dict], str, str]:
    """Reddit's own listings: (posts, refusal, error)."""
    posts: list[dict] = []
    error = ""
    for listing in rules["listings"]:
        try:
            r = web.get(listing_url(src["handle"], listing), timeout=timeout,
                        headers={"Accept": "application/json"}, user_agent=USER_AGENT)
        except requests.RequestException as e:
            error = scrub(f"{type(e).__name__}: {e}")
            continue
        why = _refused(r)
        if why:
            return posts, f"Reddit refused the desk ({why})", ""
        try:
            children = ((r.json() or {}).get("data") or {}).get("children") or []
        except ValueError:
            error = "not JSON"
            continue
        posts += [(c or {}).get("data") or {} for c in children]
    return posts, "", error


def _rest_s(r: requests.Response) -> int:
    try:
        return max(ARCTIC_REST_MIN_S, int(float(r.headers.get("x-ratelimit-reset") or 0)))
    except (TypeError, ValueError):
        return ARCTIC_REST_MIN_S


def _busy(body: Any) -> bool:
    """The archive's "Timeout. Maybe slow down a bit" answer (HTTP 422): busy for a moment, not refusing the desk."""
    return isinstance(body, dict) and "timeout" in str(body.get("error") or "").lower()


def _read_arctic(src: SourceRec, rules: dict[str, Any], now: datetime, cursors: dict[str, str], timeout: float,
                 first: bool, max_age_hours: float = FIRST_HOURS) -> tuple[list[dict], int, str]:
    """Arctic Shift, newest first, from the window start: (posts, seconds to rest after a 429, error)."""
    sub = str(src["handle"])
    floor = now - timedelta(hours=min(FIRST_HOURS, max_age_hours))
    try:
        last = datetime.fromisoformat(str(cursors.get(f"reddit:read:{sub.lower()}")).replace("Z", "+00:00"))
    except ValueError:
        last = None
    reread = timedelta(hours=float(rules.get("reread_hours", REREAD_HOURS)))
    start = max(floor, last - reread) if last else floor
    posts: list[dict] = []
    before: int | None = None
    tries = 0
    page = 0
    while page < ARCTIC_PAGES:
        if page or not first:
            _sleep(ARCTIC_GAP_S)
        try:
            r = web.get(arctic_url(sub, start, before), timeout=timeout, headers={"Accept": "application/json"},
                        user_agent=USER_AGENT)
        except requests.RequestException as e:
            return posts, 0, scrub(f"Arctic Shift: {type(e).__name__}: {e}")
        if r.status_code == 429:
            return posts, _rest_s(r), ""
        try:
            body = r.json()
        except ValueError:
            return posts, 0, f"Arctic Shift: HTTP {r.status_code}, not JSON"
        data = body.get("data") if isinstance(body, dict) else None
        if r.status_code == 422 and tries < len(ARCTIC_RETRIES_S) and _busy(body):
            _sleep(ARCTIC_RETRIES_S[tries])         # the archive is busy: again, a little later
            tries += 1
            continue
        if r.status_code != 200 or not isinstance(data, list):
            why = str((body or {}).get("error") or "") if isinstance(body, dict) else ""
            return posts, 0, scrub(f"Arctic Shift: HTTP {r.status_code}" + (f": {why[:160]}" if why else ""))
        posts += [p for p in data if isinstance(p, dict)]
        page += 1
        if len(data) < ARCTIC_LIMIT:
            break
        before = min(int(float(p.get("created_utc") or 0)) for p in data if isinstance(p, dict)) or None
        if not before or before <= start.timestamp():
            break
    return posts, 0, ""


def collect_reddit(sources: list[SourceRec], *, now: datetime, cursors: dict[str, str],
                   timeout: float = 20.0, max_age_hours: float = 26.0) -> CollectResult:
    srcs = [s for s in sources or [] if source_kind(s) == "reddit" and source_on(s) and s.get("handle")]
    result: CollectResult = {"items": [], "stats": [], "spend": [], "errors": [], "cursors": dict(cursors or {})}
    if not srcs:
        return result
    at = iso(now)
    paused = str((cursors or {}).get("reddit:pause_until") or "")
    if paused and paused > at:
        who = str((cursors or {}).get("reddit:pause_why") or "Reddit refused the desk")
        for s in srcs:
            key = s.get("key") or s.get("id") or f"reddit:{s['handle']}"
            result["stats"].append({"key": key, "ok": False, "at": at, "items": 0,
                                    "error": f"resting until {paused[11:16]} UTC after {who}"})
        return result
    seen: set[str] = set()
    cutoff = iso(now - timedelta(hours=max_age_hours))
    asked = 0
    for n, src in enumerate(srcs):
        key = src.get("key") or src.get("id") or f"reddit:{src['handle']}"
        stat: SourceStat = {"key": key, "ok": False, "at": at, "error": None, "items": 0}
        result["stats"].append(stat)
        rules = RULES.get(str(src["handle"]).lower(), DEFAULT_RULES)
        route = str(src.get("route") or DEFAULT_ROUTE)
        rest_s, refused = 0, ""
        if route == "reddit":
            posts, refused, error = _read_reddit(src, rules, timeout)
            rest_s = PAUSE_MIN * 60 if refused else 0
        else:
            posts, rest_s, error = _read_arctic(src, rules, now, result["cursors"], timeout, first=asked == 0,
                                                max_age_hours=max_age_hours)
            refused = "Arctic Shift asked the desk to slow down (HTTP 429)" if rest_s else ""
            asked += 1
        if refused:
            until = now + timedelta(seconds=rest_s)
            stat["error"] = f"{refused}; resting until {iso(until)[11:16]} UTC"
            result["errors"].append({"source": key, "error": stat["error"]})
            result["cursors"]["reddit:pause_until"] = iso(until)
            result["cursors"]["reddit:pause_why"] = refused.split(" (")[0]
            for rest in srcs[n + 1:]:
                result["stats"].append({"key": rest.get("key") or rest.get("id") or f"reddit:{rest['handle']}",
                                        "ok": False, "at": at, "items": 0, "error": stat["error"]})
            break
        rows: list[RawItem] = []
        for p in posts:
            if not keep_post(p, official_only=bool(rules.get("official_only")))[0]:
                continue
            item = normalize_post(p, src)
            if not item or item["key"] in seen or (item["posted_at"] and item["posted_at"] < cutoff):
                continue
            seen.add(item["key"])
            rows.append(item)
        if error:
            stat["error"] = error
            result["errors"].append({"source": key, "error": error})
        elif route != "reddit":
            result["cursors"][f"reddit:read:{str(src['handle']).lower()}"] = at
        stat.update(ok=not error, items=len(rows))
        result["items"].extend(rows)
        if route != "reddit" and "HTTP 422" in error and "timeout" in error.lower():
            for rest in srcs[n + 1:]:                    # still busy: ask for the others next run, not now
                result["stats"].append({"key": rest.get("key") or rest.get("id") or f"reddit:{rest['handle']}",
                                        "ok": False, "at": at, "items": 0,
                                        "error": "Arctic Shift was busy; read next run"})
            break
    return result
