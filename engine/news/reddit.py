"""Reddit: r/ValorantCompetitive and r/VALORANT (Riot's own posts and news flairs). OWNER: sources lane.

Two routes, chosen by a source row's "route" (default "arctic"):
- "arctic": Arctic Shift (arctic-shift.photon-reddit.com/api/posts/search), a free public archive of Reddit that
  takes in each post about 5 to 30 s after it is made. No account and no key. Its terms ask only for a
  considerate rate ("a couple requests per second" is fine); a 429 says when to come back (X-RateLimit-Reset)
  and the lane rests until then. Each run asks for r/ValorantCompetitive's posts of the last REREAD_HOURS
  (scores grow there: the archive refreshes them a few hours in) and r/VALORANT's since the last read, 25 a
  page (it refuses 100 when busy), reaching back FIRST_HOURS (or the desk's newsMaxAgeHours, if less) after a gap.
  The re-read runs back from the newest post the archive has given (cursor reddit:newest:<sub>), so after a stall
  the first read reaches back newsMaxAgeHours and no further.
  Reddit itself refuses the desk from Cloud Run, from the relay (Cloudflare) and from the Mac (14 Dec), so
  this is the route that works without a Reddit account.
  19 Dec 2026 (intake phase 10): the archive has taken in nothing since 17 Dec 18:10 UTC, for all of Reddit
  (AskReddit's newest post too; its maintainer on GitHub issue 99: Reddit started blocking it). No other route
  without an account answers: PullPush's newest posts are from 13 Oct 2026, and Reddit's JSON and RSS listings
  refuse anonymous readers from the Mac and the relay (403, 429, an empty 404 feed, a login redirect; the same from
  Google's servers on 18 Dec). The archive stays the route, read every run, so Reddit comes back with it; until
  then the lane note says how long it has been.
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
# Round 3 (intake, 18 Dec 2026): 25 "Timeout" answers in 48 h, each one alone (the next run read the posts), each after
# three tries of the same heavy query: 25 posts over the six-hour re-read. The archive's timeout is its own query
# time, so a retry asks for less: only the posts since the last read, 10 then 5 a page. A busy answer is an error row
# only when the subreddit has not been read for BUSY_GRACE_MIN; before that the next run reads the gap.
ARCTIC_BUSY_LIMITS = (10, 5)
BUSY_GRACE_MIN = 30
# Also 18 Dec: the archive took in no post after 17 Dec 17:56 UTC (newest r/ValorantCompetitive post 17:52, r/VALORANT
# 18:04, still so at 12:44 next day) while answering every query 200 with no posts, so the lane said "ok" with nothing
# to read. The newest post a run's read gives for r/VALORANT (dozens an hour), or when the read gives none one more
# request for it, older than STALE_HOURS means the archive has stopped: an error row, once an hour (reddit:stale_noted).
STALE_HOURS = 3
STALE_NOTE_MIN = 60
NEWEST_KEY = "reddit:newest:"   # + subreddit (lower case): the newest post the archive has given for it (ISO)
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


def arctic_url(sub: str, after: datetime, before: int | None = None, limit: int = ARCTIC_LIMIT) -> str:
    q: dict[str, Any] = {"subreddit": sub, "after": iso(after), "limit": int(limit), "sort": "desc",
                         "fields": ARCTIC_FIELDS}
    if before:
        q["before"] = int(before)
    return ARCTIC_URL + "?" + urlencode(q)


def _sleep(s: float) -> None:
    time.sleep(s)


def _when(cursors: dict[str, str], key: str) -> datetime | None:
    """A cursor's ISO time, None when it is not set or not a time."""
    raw = (cursors or {}).get(key)
    if not raw:
        return None
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None


def _raise_newest(cursors: dict[str, str], sub: str, when: datetime) -> datetime:
    """Move the subreddit's newest-post cursor on to `when` (never back): the newest post the archive has given."""
    key = NEWEST_KEY + str(sub).lower()
    have = _when(cursors, key)
    if have is None or when > have:
        cursors[key] = iso(when)
        return when
    return have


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
    last = _when(cursors, f"reddit:read:{sub.lower()}")
    reread = timedelta(hours=float(rules.get("reread_hours", REREAD_HOURS)))
    # From the newest post the archive has given, or the last read if that is earlier. While the archive takes in
    # nothing (17 Dec 18:10 UTC on) each read moves the last read on and finds nothing; the newest post stays, so the
    # window stays at the floor (newsMaxAgeHours) and the first read after the archive comes back reaches that far.
    marks = [t for t in (last, _when(cursors, NEWEST_KEY + sub.lower())) if t is not None]
    start = max(floor, min(marks) - reread) if marks else floor
    posts: list[dict] = []
    before: int | None = None
    tries = 0
    page = 0
    limit = ARCTIC_LIMIT
    while page < ARCTIC_PAGES:
        if page or not first:
            _sleep(ARCTIC_GAP_S)
        try:
            r = web.get(arctic_url(sub, start, before, limit), timeout=timeout, headers={"Accept": "application/json"},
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
            _sleep(ARCTIC_RETRIES_S[tries])         # the archive is busy: again, a little later, asking for less
            limit = ARCTIC_BUSY_LIMITS[min(tries, len(ARCTIC_BUSY_LIMITS) - 1)]
            if last and not posts:
                start = max(start, last)            # skip this run's re-read: the next run re-reads
            tries += 1
            continue
        if r.status_code != 200 or not isinstance(data, list):
            why = str((body or {}).get("error") or "") if isinstance(body, dict) else ""
            return posts, 0, scrub(f"Arctic Shift: HTTP {r.status_code}" + (f": {why[:160]}" if why else ""))
        posts += [p for p in data if isinstance(p, dict)]
        page += 1
        if len(data) < limit:
            break
        before = min(int(float(p.get("created_utc") or 0)) for p in data if isinstance(p, dict)) or None
        if not before or before <= start.timestamp():
            break
    return posts, 0, ""


def newest_post_at(sub: str, timeout: float) -> datetime | None:
    """The archive's newest post in this subreddit (one request, limit 1), or None when it cannot say."""
    url = ARCTIC_URL + "?" + urlencode({"subreddit": sub, "limit": 1, "sort": "desc", "fields": "id,created_utc"})
    try:
        r = web.get(url, timeout=timeout, headers={"Accept": "application/json"}, user_agent=USER_AGENT)
        data = (r.json() or {}).get("data") if r.status_code == 200 else None
    except (requests.RequestException, ValueError, AttributeError):
        return None
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        return None
    try:
        return datetime.fromtimestamp(int(float(data[0].get("created_utc") or 0)), timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def _stale_check(result: CollectResult, sub: str, now: datetime, timeout: float, seen: float | None,
                 asked: bool = False) -> None:
    """`seen`: the newest post this run's read gave for the subreddit (None: the read gave none). A stopped archive
    is the lane's note every run (phase 10) and an error row once an hour; with nothing read, the archive is asked
    for its newest post once an hour (it may be taking in older posts again), unless this run asked already."""
    newest = (datetime.fromtimestamp(seen, timezone.utc) if seen
              else _when(result["cursors"], NEWEST_KEY + sub.lower()))
    if newest is not None and now - newest <= timedelta(hours=STALE_HOURS):
        return
    noted = str(result["cursors"].get("reddit:stale_noted") or "")
    due = not (noted and noted > iso(now - timedelta(minutes=STALE_NOTE_MIN)))
    if due and not seen and not asked:
        _sleep(ARCTIC_GAP_S)
        got = newest_post_at(sub, timeout)
        if got is not None:
            newest = _raise_newest(result["cursors"], sub, got)
    if newest is None or now - newest <= timedelta(hours=STALE_HOURS):
        return
    hours = int((now - newest).total_seconds() // 3600)
    since = f"since {newest.strftime('%d %b %H:%M')} UTC ({hours} h, newest r/{sub} post)"
    note = f"No Reddit news: Arctic Shift has taken in no Reddit post {since}."
    result["note"] = note                   # type: ignore[typeddict-unknown-key]   the lane's note (desk/tick.py)
    if not due:
        return
    result["errors"].append({"source": "reddit", "error": (
        f"Arctic Shift has taken in no Reddit post {since}: Reddit news is not reaching the desk")})
    result["cursors"]["reddit:stale_noted"] = iso(now)


def _busy_error(error: str) -> bool:
    return "HTTP 422" in (error or "") and "timeout" in (error or "").lower()


def _read_lately(cursors: dict[str, str], src: SourceRec, now: datetime) -> bool:
    """The subreddit was read within BUSY_GRACE_MIN: a busy archive now is a delay, not a gap."""
    try:
        last = datetime.fromisoformat(str(cursors.get(f"reddit:read:{str(src['handle']).lower()}")).replace("Z", "+00:00"))
    except ValueError:
        return False
    return now - last <= timedelta(minutes=BUSY_GRACE_MIN)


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
    newest_read: dict[str, float | None] = {}     # subreddit -> its newest post the archive gave (None: no post)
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
            if not error and not rest_s:
                times = [float(p.get("created_utc") or 0) for p in posts if isinstance(p, dict)]
                top = max(times) if times and max(times) > 0 else None
                newest_read[str(src["handle"])] = top
                if top:
                    _raise_newest(result["cursors"], str(src["handle"]), datetime.fromtimestamp(top, timezone.utc))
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
            if not (route != "reddit" and _busy_error(error) and _read_lately(result["cursors"], src, now)):
                result["errors"].append({"source": key, "error": error})
        elif route != "reddit":
            result["cursors"][f"reddit:read:{str(src['handle']).lower()}"] = at
        stat.update(ok=not error, items=len(rows))
        result["items"].extend(rows)
        if route != "reddit" and _busy_error(error):
            for rest in srcs[n + 1:]:                    # still busy: ask for the others next run, not now
                result["stats"].append({"key": rest.get("key") or rest.get("id") or f"reddit:{rest['handle']}",
                                        "ok": False, "at": at, "items": 0,
                                        "error": "Arctic Shift was busy; read next run"})
            break
    probed: set[str] = set()
    for handle, top in newest_read.items():           # a read with no post and no newest yet: ask for it, once
        if top is None and _when(result["cursors"], NEWEST_KEY + handle.lower()) is None:
            _sleep(ARCTIC_GAP_S)
            got = newest_post_at(handle, timeout)
            probed.add(handle)
            if got is not None:
                _raise_newest(result["cursors"], handle, got)
    if newest_read:
        busiest = next((h for h in newest_read if h.lower() == "valorant"), next(iter(newest_read)))
        _stale_check(result, busiest, now, timeout, newest_read[busiest], asked=busiest in probed)
    return result
