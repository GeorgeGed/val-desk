"""X through the official X API v2, pay per use (intake phase 7, 19 Dec 2026). OWNER: intake lane.

twitterapi.io closed for good on 19 Dec 2026: every call has answered 410 "service_discontinued" since 07:40 UTC.
With George's bearer token (env X_BEARER_TOKEN, Secret Manager x-api-bearer-token) and Settings xProvider "auto"
(the default) or "xapi", news/x.py and desk/clips.py read X here instead. get() answers the three reads they make
of twitterapi.io (advanced search, posts by id, an account's last posts) in twitterapi.io's own shape, so the
sweeps, watermarks, retries, normalising and their tests stay as they are:
  GET /2/tweets/search/recent  the from: packs, the aggregators' retweets, the clip searches, an account's posts
  GET /2/tweets                quoted posts and retweeted originals (with their media), clip views, a pasted link
  GET /2/users                 the username of an author the desk has not met yet (then kept: Names)

What is asked for: the post fields the desk reads (time, author, language, attachments, references, the long text,
counts, sensitivity, links), media keys with each media's type, URLs, size, length and video variants (the photos
lane wants official accounts' media), and usernames. A clip-views read asks for the counts alone.

Field names (SCHEMES). docs.x.com shows two sets in Dec 2026: the guides and the data dictionary use tweet.fields,
author_id and referenced_tweets as post fields; the API reference (OpenAPI 2.166-2.175, the versions the API
serves) and the official Python XDK (0.18.1, 18 Dec) use post.fields and list author_id and referenced_posts as
expansions only, which bills every author ($0.010) and every referenced post, replies' parents included. The desk
tries the cheapest first; a 400 about those parameters, or an answer without authors or times, moves it to the next
for the life of the process (cursors/x "xapi:scheme" keeps it over a restart).

Billing (docs.x.com/x-api/getting-started/pricing and /fundamentals/post-cap, read 19 Dec 2026): "charged per
resource returned in the response", $0.005 a post and $0.010 a user, each "deduplicated within a 24-hour UTC day
window"; a failed request is not billed. Ledger counts the same way for every X reader of the process (the news and
clips lanes, a pasted link, a Reddit lead's linked post, the day plan); the spend rows carry its figure. Since intake
phase 9 every instance keeps the day's ids in one doc, cursors/xbill, merged in a transaction (merge_bill: the tick
after each step, the day plan around its read), so a restart or a second instance no longer forgets what X billed.
Usernames the desk has looked up are kept for good (cursors/x "xapi:users"), so an author is paid for once.

Spend guard (phase 9): an XApiKey carries Settings xDailyCapUsd (default $8). Once the day's bill reaches it, get()
reads nothing (paused: a 402 whose sentence says so) until 00:00 UTC, when the bill starts again at $0. Claude's
lanes are not touched; the desk's whole-day cap (capUsd) stays as it is.

Limits (rate-limits page, 19 Dec 2026): recent search 450 requests per 15 min per app, 10-100 posts a page,
512-character queries (self-serve); GET /2/tweets 3,500 and GET /2/users 300 per 15 min. A 429 says when its window
resets in the x-rate-limit-reset header (unix s; X sends it on every answer): a reset within RETRY_AFTER_MAX_S is
waited for, a later one stops the sweep at once with its watermarks kept.
"""
from __future__ import annotations

import html
import json
import re
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Callable, Iterable

import requests

from ._util import scrub

API = "https://api.x.com/2"
SEARCH_URL = API + "/tweets/search/recent"
TWEETS_URL = API + "/tweets"
USERS_URL = API + "/users"

USD_PER_POST = 0.005
USD_PER_USER = 0.010
MAX_QUERY_CHARS = 512           # recent search, self-serve (build-a-query page, 19 Dec 2026)
PAGE_MAX = 100                  # posts a page, the most recent search gives (Latest reads: fewer calls, same bill)
TOP_PAGE = 20                   # a Top (relevancy) read keeps twitterapi.io's page of 20: each post is billed, and
                                # the clip lane's hourly discovery wants the top of the list only
IDS_MAX = 100                   # ids per GET /2/tweets and GET /2/users call
LOOKBACK_MAX_S = 7 * 86400 - 600    # recent search reaches back 7 days
END_LAG_S = 15                  # end_time must be at least 10 s before the request
RATE_WAITS = (1, 2, 4)          # a 429 that clears within seconds is tried again, as news.x does
RETRY_AFTER_MAX_S = 10.0        # a longer wait (the 15 min window is used up) is answered at once: the sweep stops
RESET_MARGIN_S = 1.0            # on top of a wait until x-rate-limit-reset (whole seconds; a clock a little behind X's)
DAILY_CAP_USD = 8.0             # Settings xDailyCapUsd's default (desk/settings.py)
PAUSED = "X reads paused"       # how the spend guard's sentence starts (news/x.py passes it on as it is)
BILL_DOC = "xbill"              # cursors/xbill: the day's billed ids, shared by every instance (desk/context.py)
NAMES_MAX = 4000
MEDIA_FIELDS = "duration_ms,height,preview_image_url,url,variants,width"
USER_FIELDS = "name,public_metrics,username"
POST_FIELDS = ("created_at", "lang", "attachments", "public_metrics", "possibly_sensitive", "entities")

SCHEMES: tuple[dict[str, Any], ...] = (
    {"name": "tweet", "fields": "tweet.fields", "extra": ("author_id", "referenced_tweets", "note_tweet"),
     "expand": "attachments.media_keys", "nested": "referenced_tweets.id", "users": False},
    {"name": "post", "fields": "post.fields", "extra": ("author_id", "referenced_posts", "note_post"),
     "expand": "attachments.media_keys", "nested": "referenced_posts", "users": False},
    {"name": "post+expansions", "fields": "post.fields", "extra": ("note_post",),
     "expand": "author_id,referenced_posts,attachments.media_keys", "nested": "", "users": True},
)
_scheme: dict[str, Any] = {"i": 0}
_PARAMS = ("tweet.fields", "post.fields", "expansions", "user.fields", "media.fields")

# twitterapi.io's advanced-search words -> X API v2 operators (docs.x.com .../search/integrate/operators).
_SINCE = re.compile(r"\s*\bsince_time:(\d+)")
_UNTIL = re.compile(r"\s*\buntil_time:(\d+)")
_REWRITES = ((re.compile(r"(?<![\w-])filter:nativeretweets\b"), "is:retweet"),
             (re.compile(r"-filter:replies\b"), "-is:reply"),
             (re.compile(r"-filter:retweets\b"), "-is:retweet"),
             (re.compile(r"(?<![\w-])filter:native_video\b"), "has:video_link"),
             (re.compile(r"\bmin_faves:"), "min_likes:"),
             (re.compile(r"\bmin_retweets:"), "min_reposts:"))
_HAS_RT_WORD = re.compile(r"(?<![\w:])-?is:retweet\b")
_RT_TEXT = re.compile(r"^RT @([A-Za-z0-9_]{1,15}):")
_STATUS_URL = re.compile(r"^https?://(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/status/(\d+)(/(?:video|photo)/\d+)?")
_TCO = re.compile(r"https?://t\.co/[A-Za-z0-9]+")
_TCO_IN_TEXT = re.compile(r"([ \t]*)(https?://t\.co/[A-Za-z0-9]+)")
_PIC_LINK = re.compile(r"^(?:https?://)?pic\.(?:x|twitter)\.com/", re.I)
_MEDIA_URL = re.compile(r"^https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/[A-Za-z0-9_]{1,15}/status/\d+"
                        r"/(?:photo|video)/\d+")
_HANDLE = re.compile(r"[A-Za-z0-9_]{1,15}")
_FROM = re.compile(r"(?<![\w-])from:([A-Za-z0-9_]{1,15})\b")

_now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)   # noqa: E731 - tests replace it


class XApiKey(str):
    """A bearer token for api.x.com. news/x.py and desk/clips.py hand the key they are given to news.x._get, which
    sends an XApiKey's reads here and any other key's to twitterapi.io. cap_usd: Settings xDailyCapUsd (None: no
    guard), the most the day's X bill may reach before reads pause."""

    provider = "xapi"
    cap_usd: float | None = None

    def __new__(cls, value: str, cap_usd: float | None = None) -> "XApiKey":
        key = super().__new__(cls, value)
        key.cap_usd = cap_usd
        return key


# ── what the desk has met and what X has billed today ──────────────────────────
class Names:
    """X user id -> [username, followers, name] of every author the desk has looked up or read in a retweet."""

    def __init__(self) -> None:
        self._rows: OrderedDict[str, list[Any]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, uid: Any) -> dict[str, Any] | None:
        with self._lock:
            row = self._rows.get(str(uid or ""))
            if row is None:
                return None
            self._rows.move_to_end(str(uid))
            return {"username": row[0], "followers": row[1], "name": row[2]}

    def put(self, uid: Any, username: Any, followers: Any = None, name: Any = None) -> None:
        uid, username = str(uid or ""), str(username or "").lstrip("@")
        if not uid.isdigit() or not _HANDLE.fullmatch(username):
            return
        with self._lock:
            old = self._rows.get(uid) or [username, None, ""]
            self._rows[uid] = [username, followers if isinstance(followers, int) else old[1],
                               str(name)[:60] if name else old[2]]
            self._rows.move_to_end(uid)
            while len(self._rows) > NAMES_MAX:
                self._rows.popitem(last=False)

    def load(self, raw: Any) -> None:
        try:
            rows = json.loads(raw) if isinstance(raw, str) and raw else {}
        except ValueError:
            return
        for uid, row in (rows.items() if isinstance(rows, dict) else ()):
            if isinstance(row, list) and row and self.get(uid) is None:
                self.put(uid, row[0], row[1] if len(row) > 1 else None, row[2] if len(row) > 2 else None)

    def dump(self) -> str:
        with self._lock:
            return json.dumps(dict(self._rows), separators=(",", ":"), ensure_ascii=False)

    def clear(self) -> None:
        with self._lock:
            self._rows.clear()


def _b36(n: Any) -> str:
    v, out = int(n), ""
    while True:
        v, r = divmod(v, 36)
        out = "0123456789abcdefghijklmnopqrstuvwxyz"[r] + out
        if not v:
            return out


def _day(now: datetime) -> str:
    return now.astimezone(timezone.utc).date().isoformat()


def _usd(posts: int, users: int) -> float:
    return round(posts * USD_PER_POST + users * USD_PER_USER, 6)


def _parse_bill(raw: Any) -> tuple[str, set[str], set[str]]:
    """("day", posts, users) of a dump ("day|p,p|u,u"); ("", set(), set()) for anything else."""
    parts = str(raw or "").split("|")
    if len(parts) != 3 or not parts[0]:
        return "", set(), set()
    return parts[0], {p for p in parts[1].split(",") if p}, {u for u in parts[2].split(",") if u}


class Ledger:
    """The posts and users X has billed this UTC day (each once a day): charge() returns what an answer added.
    The day only moves forward (a tick that started before midnight reads after it). grew counts the times the
    sets gained an id, so a sync after a step that read nothing writes nothing."""

    def __init__(self) -> None:
        self.day = ""
        self.posts: set[str] = set()
        self.users: set[str] = set()
        self.grew = 0
        self._lock = threading.Lock()

    def _roll(self, now: datetime) -> None:
        day = _day(now)
        if day > self.day:
            self.day, self.posts, self.users = day, set(), set()

    def charge(self, now: datetime, posts: Iterable[Any], users: Iterable[Any] = ()) -> tuple[int, int, float]:
        """(new posts, new users, their USD)."""
        with self._lock:
            self._roll(now)
            new_p = {_b36(p) for p in posts if str(p).isdigit()} - self.posts
            new_u = {_b36(u) for u in users if str(u).isdigit()} - self.users
            self.posts |= new_p
            self.users |= new_u
            self.grew += bool(new_p or new_u)
        return len(new_p), len(new_u), _usd(len(new_p), len(new_u))

    def load(self, raw: Any, now: datetime) -> int:
        """Lay a dump of this UTC day under what the ledger holds (another day's adds nothing): the ids it added."""
        day, posts, users = _parse_bill(raw)
        with self._lock:
            self._roll(now)
            if day != self.day:
                return 0
            new_p, new_u = posts - self.posts, users - self.users
            self.posts |= new_p
            self.users |= new_u
            self.grew += bool(new_p or new_u)
            return len(new_p) + len(new_u)

    def missing_from(self, raw: Any) -> bool:
        """This ledger holds ids of its day that the dump lacks (or the dump is of another day and the ledger is
        not empty)."""
        day, posts, users = _parse_bill(raw)
        with self._lock:
            if not (self.posts or self.users):
                return False
            return day != self.day or bool(self.posts - posts or self.users - users)

    def dump(self) -> str:
        with self._lock:
            return f"{self.day}|{','.join(sorted(self.posts))}|{','.join(sorted(self.users))}"

    def today(self) -> dict[str, Any]:
        with self._lock:
            return {"day": self.day, "posts": len(self.posts), "users": len(self.users),
                    "usd": round(_usd(len(self.posts), len(self.users)), 4)}

    def spent(self, now: datetime) -> float:
        """What X has billed in the UTC day of now, as far as this process knows; $0 once a new day has begun."""
        with self._lock:
            if _day(now) != self.day:
                return 0.0
            return round(_usd(len(self.posts), len(self.users)), 4)

    def clear(self) -> None:
        with self._lock:
            self.day, self.posts, self.users, self.grew = "", set(), set(), 0


NAMES = Names()
LEDGER = Ledger()
STATE_USERS = "xapi:users"
STATE_BILLED = "xapi:billed"
STATE_SCHEME = "xapi:scheme"


def restore(cursors: dict[str, Any], now: datetime) -> None:
    """Lay what cursors/x kept (usernames, the field names that work) under what this process knows. Its
    "xapi:billed" (the day's bill before phase 9 moved it to cursors/xbill) is read once more, the day phase 9 is
    deployed, and then dropped by save()."""
    cur = cursors or {}
    NAMES.load(cur.get(STATE_USERS))
    LEDGER.load(cur.get(STATE_BILLED), now)
    names = [s["name"] for s in SCHEMES]
    kept = str(cur.get(STATE_SCHEME) or "")
    if not _scheme.get("set") and kept in names:
        _scheme["i"] = names.index(kept)
    _scheme["set"] = True


def save(cursors: dict[str, Any]) -> None:
    cursors[STATE_USERS] = NAMES.dump()
    cursors.pop(STATE_BILLED, None)              # the bill lives in cursors/xbill (merge_bill), for every instance
    cursors[STATE_SCHEME] = SCHEMES[_scheme["i"]]["name"]


def reset() -> None:
    """Forget the usernames, the bill and the field names (tests)."""
    NAMES.clear()
    LEDGER.clear()
    _scheme.clear()
    _scheme["i"] = 0
    _synced["grew"] = 0


# ── the day's bill across instances, and the spend guard ──────────────────────
_synced: dict[str, int] = {"grew": 0}       # LEDGER.grew when this process last synced cursors/xbill


def merge_bill(cur: dict[str, Any] | None, now: datetime | None = None) -> dict[str, Any] | None:
    """One transaction's work on cursors/xbill (Store.mutate; it may run again on contention): lay the day's ids the
    doc keeps under LEDGER's, and give back the doc to write when this process billed ids it lacks, else None (no
    write). A doc of an earlier UTC day adds nothing and is replaced by today's. now: the clock's time (a tick's
    start can be the day before its reads)."""
    now = now or _now()
    stored = (cur or {}).get("billed")
    LEDGER.load(stored, now)
    if not LEDGER.missing_from(stored):
        return None
    at = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"billed": LEDGER.dump(), **LEDGER.today(), "at": at}


def bill_changed() -> bool:
    """LEDGER has gained ids since the last sync of cursors/xbill (bill_synced)."""
    return LEDGER.grew != _synced["grew"]


def bill_synced(mark: int) -> None:
    """A sync stored or found everything LEDGER held when its grew was mark."""
    _synced["grew"] = mark


def paused(cap_usd: Any, now: datetime | None = None) -> str:
    """The spend guard's sentence once the X bill of the UTC day has reached cap_usd (Settings xDailyCapUsd), else
    "". None never pauses; 0 pauses every read. At 00:00 UTC the day's bill starts again at $0, and reads with it."""
    if cap_usd is None or isinstance(cap_usd, bool):
        return ""
    try:
        cap = float(cap_usd)
    except (TypeError, ValueError):
        return ""
    spent = LEDGER.spent(now or _now())
    if spent < cap:
        return ""
    return (f"{PAUSED}: X's bill today (UTC) is ${spent:.2f}, at the xDailyCapUsd cap of ${cap:.2f}; "
            "X reads resume at 00:00 UTC")


def paused_for(api_key: Any) -> str:
    """paused() for the cap an XApiKey carries; "" for any other key."""
    return paused(api_key.cap_usd) if isinstance(api_key, XApiKey) else ""


def usd_of(data: Any) -> float | None:
    """What one get() answer added to today's bill, or None for an answer that did not come from here."""
    if isinstance(data, dict) and "_usd" in data:
        try:
            return float(data["_usd"])
        except (TypeError, ValueError):
            return 0.0
    return None


# ── queries and parameters ────────────────────────────────────────────────────
def _rfc(ts: int) -> str:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def translate(query: Any, query_type: Any, now_s: int) -> tuple[str, dict[str, Any], bool]:
    """A twitterapi.io advanced search as an X API v2 search: (query, params, nothing to read).

    since_time / until_time become start_time / end_time (inside the 7 days recent search reaches, ending at least
    END_LAG_S ago); filter:nativeretweets is:retweet; -filter:replies -is:reply; -filter:retweets -is:retweet;
    filter:native_video has:video_link; min_faves: min_likes:. twitterapi.io's search left native retweets out
    unless asked; X returns them, so a query that does not name retweets gets -is:retweet (each would be billed and
    then dropped: normalize_x keeps no retweet). Top is relevancy order (TOP_PAGE posts a page), Latest recency."""
    q = str(query or "")
    since, until = _SINCE.search(q), _UNTIL.search(q)
    q = _UNTIL.sub("", _SINCE.sub("", q))
    for pattern, repl in _REWRITES:
        q = pattern.sub(repl, q)
    if not _HAS_RT_WORD.search(q):
        q += " -is:retweet"
    top = str(query_type or "") == "Top"
    params: dict[str, Any] = {"sort_order": "relevancy" if top else "recency",
                              "max_results": TOP_PAGE if top else PAGE_MAX}
    hi = now_s - END_LAG_S
    start = max(int(since.group(1)), now_s - LOOKBACK_MAX_S) if since else None
    end = min(int(until.group(1)), hi) if until else None
    if start is not None:
        params["start_time"] = _rfc(start)
    if end is not None:
        params["end_time"] = _rfc(end)
    empty = start is not None and start >= (end if end is not None else hi)
    return " ".join(q.split()), params, empty


def fields(scheme: dict[str, Any], purpose: str = "full", nested: bool = False) -> dict[str, str]:
    """The field and expansion parameters of one read. purpose: "full" (news and clips), "account" (an account's
    own posts: times, counts, media, links), "counts" (clip views). nested: also the posts the read posts point at.
    A field costs nothing: X bills each post and user an answer returns, whatever fields it carries (the canary of
    19 Dec asked for entities and the rest and was billed $0.005 a post and $0.010 a user)."""
    if purpose == "counts":
        return {scheme["fields"]: "public_metrics"}
    if purpose == "account":                 # entities: the links in George's posts written out (phase 9)
        return {scheme["fields"]: "attachments,created_at,entities,public_metrics",
                "expansions": "attachments.media_keys", "media.fields": MEDIA_FIELDS}
    out = {scheme["fields"]: ",".join(POST_FIELDS + tuple(scheme["extra"])),
           "expansions": scheme["expand"] + ("," + scheme["nested"] if nested and scheme["nested"] else ""),
           "media.fields": MEDIA_FIELDS}
    if scheme["users"]:
        out["user.fields"] = USER_FIELDS
    return out


# ── HTTP ──────────────────────────────────────────────────────────────────────
def _int(v: Any) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _json(r: Any) -> Any:
    try:
        return r.json()
    except ValueError:
        return None


def _problem(status: int, body: Any, text: str, reset: int | None = None) -> str:
    """One sentence from an RFC 7807 answer (title, the first error's message or the detail, when a 429 resets:
    reset, the x-rate-limit-reset header, else the body's)."""
    b = body if isinstance(body, dict) else {}
    title = str(b.get("title") or "").strip()
    errs = b.get("errors") if isinstance(b.get("errors"), list) else []
    first = next((str(e.get("message") or "") for e in errs if isinstance(e, dict) and e.get("message")), "")
    words = " ".join(w for w in (title, (first or str(b.get("detail") or "")).strip()[:200]) if w)
    words = words or str(text or "")[:160]
    if status == 429:
        reset = reset or _int(b.get("reset"))
        if reset:
            words += f" (resets at {datetime.fromtimestamp(reset, tz=timezone.utc):%H:%M} UTC)"
    return f"X API HTTP {status} {words}".strip()


def _header(r: Any, name: str) -> Any:
    """A response header, whatever its case (requests' headers ignore case; a plain dict does not)."""
    headers = getattr(r, "headers", None) or {}
    got = headers.get(name)
    if got is None and hasattr(headers, "items"):
        got = next((v for k, v in headers.items() if str(k).lower() == name.lower()), None)
    return got


def _retry_after(r: Any, body: Any) -> float | None:
    """Seconds to wait before a 429 is tried again: its Retry-After, the body's retry_after, else until X's
    x-rate-limit-reset (unix s) and RESET_MARGIN_S more. None when X gives none of them."""
    raw = _header(r, "Retry-After")
    if raw is None and isinstance(body, dict):
        raw = body.get("retry_after")
    try:
        return max(0.0, float(raw))
    except (TypeError, ValueError):
        pass
    reset = _int(_header(r, "x-rate-limit-reset"))
    if reset is None:
        return None
    return max(0.0, reset - _now().timestamp()) + RESET_MARGIN_S


def _about_fields(body: Any, err: str) -> bool:
    """A 400 about the field or expansion parameters (not the query)."""
    errs = body.get("errors") if isinstance(body, dict) and isinstance(body.get("errors"), list) else []
    named = [k for e in errs if isinstance(e, dict) and isinstance(e.get("parameters"), dict) for k in e["parameters"]]
    if named:
        return any(k in _PARAMS for k in named)
    return any(p in (json.dumps(body) if body else str(err)) for p in _PARAMS)


def _complete(body: Any) -> bool:
    """Every post of a full read carries its time and its author, and a retweet the post it repeats (else the field
    names were not taken)."""
    posts = [p for p in body.get("data") or [] if isinstance(p, dict)] if isinstance(body, dict) else []
    return all(p.get("created_at") and (p.get("author_id") or p.get("username"))
               and not (_RT_TEXT.match(str(p.get("text") or "")) and not _refs(p)) for p in posts)


class _Http:
    def __init__(self, token: str, timeout: float, waits_503: tuple[float, ...], pace: Callable[[], None],
                 sleep: Callable[[float], None]) -> None:
        self.token, self.timeout, self.waits_503, self.pace, self.sleep = token, timeout, waits_503, pace, sleep

    def call(self, url: str, params: dict[str, Any]) -> tuple[int | None, Any, str]:
        """(status, json, error). A 429 that clears within RETRY_AFTER_MAX_S is tried again after its Retry-After or
        at its x-rate-limit-reset (_retry_after; 1, 2, 4 s without either), up to three times; one that clears later
        is answered at once. A 503 is tried after each of waits_503. Never another 4xx, and never a key in the
        error."""
        waits, rate_waits = list(self.waits_503), list(RATE_WAITS)
        while True:
            self.pace()
            try:
                r = requests.get(url, headers={"Authorization": f"Bearer {self.token}"}, params=params,
                                 timeout=self.timeout)
            except requests.RequestException as e:
                return None, None, scrub(f"X API {type(e).__name__}: {e}", self.token)
            body = _json(r)
            if r.status_code == 200:
                return (200, body, "") if isinstance(body, dict) else (200, None, "X API answer was not JSON")
            reset = _int(_header(r, "x-rate-limit-reset")) if r.status_code == 429 else None
            err = scrub(_problem(r.status_code, body, getattr(r, "text", ""), reset), self.token)
            if r.status_code == 429 and rate_waits:
                wait = _retry_after(r, body)
                default = rate_waits.pop(0)
                if wait is None or wait <= RETRY_AFTER_MAX_S:
                    self.sleep(default if wait is None else wait)
                    continue
            if r.status_code == 503 and waits:
                self.sleep(waits.pop(0))
                continue
            return r.status_code, body, err

    def read(self, url: str, make: Callable[[dict[str, Any]], dict[str, Any]], full: bool = True
             ) -> tuple[int | None, Any, str]:
        """call() with the field names in use (SCHEMES). A 400 about those parameters, or a full read whose posts
        come back without times or authors, moves to the next names, each tried once; the names that work stay."""
        status: int | None = None
        body: Any = None
        err = ""
        for _ in range(len(SCHEMES)):
            status, body, err = self.call(url, make(SCHEMES[_scheme["i"]]))
            wrong = (status == 400 and _about_fields(body, err)) or (status == 200 and full and not _complete(body))
            if not wrong:
                return status, body, err
            _scheme["i"] = (_scheme["i"] + 1) % len(SCHEMES)
        if status == 200:
            return 502, body, "X API: the answers carry no post times or authors under any field names"
        return status, body, err


# ── answers in twitterapi.io's shape ──────────────────────────────────────────
def _refs(p: dict[str, Any]) -> list[tuple[str, str]]:
    out = []
    for r in p.get("referenced_posts") or p.get("referenced_tweets") or []:
        if isinstance(r, dict) and r.get("id"):
            out.append((str(r.get("type") or ""), str(r["id"])))
    return out


def _included(inc: dict[str, Any]) -> list[dict[str, Any]]:
    rows = inc.get("posts") if isinstance(inc.get("posts"), list) else inc.get("tweets")
    return [p for p in rows or [] if isinstance(p, dict) and p.get("id")]


def _media_map(inc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(m["media_key"]): m for m in inc.get("media") or [] if isinstance(m, dict) and m.get("media_key")}


def _keep_users(inc: dict[str, Any]) -> list[str]:
    """The users an answer carries (the author_id expansion, GET /2/users) into Names: their ids, billed."""
    got = []
    for u in inc.get("users") or []:
        if isinstance(u, dict) and u.get("id") and u.get("username"):
            followers = (u.get("public_metrics") or {}).get("followers_count")
            NAMES.put(u["id"], u["username"], followers if isinstance(followers, int) else None, u.get("name"))
            got.append(str(u["id"]))
    return got


def _urls(p: dict[str, Any]) -> list[str]:
    return [str(u.get("expanded_url") or "") for u in ((p.get("entities") or {}).get("urls") or [])
            if isinstance(u, dict)]


def _source_of(p: dict[str, Any]) -> tuple[str, str]:
    """(post id, its link) of the post a re-used video or photo comes from: the link X adds for it, else the source
    id X gives (attachments.media_source_tweet_id)."""
    for url in _urls(p):
        m = _STATUS_URL.match(url)
        if m and m.group(3) and m.group(2) != str(p.get("id")):
            return m.group(2), url
    ids = (p.get("attachments") or {}).get("media_source_tweet_id") or []
    sid = next((str(i) for i in ids if str(i).isdigit() and str(i) != str(p.get("id"))), "")
    return (sid, f"https://x.com/i/status/{sid}") if sid else ("", "")


def _media(m: dict[str, Any], src: tuple[str, str]) -> dict[str, Any]:
    key = str(m.get("media_key") or "")
    variants = [{"url": v.get("url"), "content_type": v.get("content_type"),
                 "bitrate": v.get("bit_rate") if v.get("bit_rate") is not None else v.get("bitrate")}
                for v in m.get("variants") or [] if isinstance(v, dict)]
    row: dict[str, Any] = {"type": m.get("type"),
                           "media_url_https": str(m.get("url") or m.get("preview_image_url") or ""),
                           "id_str": key.split("_", 1)[1] if "_" in key else key, "media_key": key,
                           "original_info": {"width": m.get("width"), "height": m.get("height")},
                           "video_info": {"variants": variants, "duration_millis": m.get("duration_ms")}}
    if src[0]:
        row["source_status_id_str"], row["expanded_url"] = src
    return row


def _handle(p: dict[str, Any], author: str = "") -> str:
    who = NAMES.get(p.get("author_id")) or {}
    return str(who.get("username") or p.get("username") or author or "")


def _media_link(u: dict[str, Any]) -> bool:
    """A link X adds for photos or a video, the post's own or another post's it shows again: it carries a
    media_key, reads pic.x.com, or points at .../photo/N or .../video/N."""
    return bool(u.get("media_key") or _PIC_LINK.match(str(u.get("display_url") or ""))
                or _MEDIA_URL.match(str(u.get("expanded_url") or "")))


def expand_links(text: str, *entities: Any) -> str:
    """The post's words with each t.co link written out as the address X gives for it (entities.urls expanded_url),
    in place, and the links X adds for photos and videos taken out: the media come with the post (intake phase 9).
    entities: the entities objects whose urls cover the text (a long post's note first, then the post's own). A t.co
    link X gives no address for stays as it is, and so does a post with no words but its photos' link (its quote
    still reads as a quote: "\\n\\nQuoting @..." follows the post's own words)."""
    swap: dict[str, str] = {}
    for ents in entities:
        for u in (ents.get("urls") if isinstance(ents, dict) else None) or []:
            short = str(u.get("url") or "") if isinstance(u, dict) else ""
            if short in swap or not _TCO.fullmatch(short):
                continue
            if _media_link(u):
                swap[short] = ""
            elif u.get("expanded_url"):
                swap[short] = str(u["expanded_url"])
    if not swap:
        return text
    dropped = []

    def one(m: re.Match[str]) -> str:
        new = swap.get(m.group(2))
        if new is None:
            return m.group(0)
        if not new:
            dropped.append(m.group(2))
            return ""
        return m.group(1) + new

    out = _TCO_IN_TEXT.sub(one, text)
    if not dropped:
        return out
    return out.strip() or text


def _legacy(p: dict[str, Any], media: dict[str, dict[str, Any]], refs: dict[str, dict[str, Any]], depth: int = 0,
            author: str = "") -> dict[str, Any]:
    """One X API post as twitterapi.io gave it: author.userName, createdAt, isReply, counts, extendedEntities.media,
    quoted_tweet and (for a retweet) retweeted_tweet."""
    pid = str(p.get("id") or "")
    handle = _handle(p, author)
    who = NAMES.get(p.get("author_id")) or {}
    note = p.get("note_post") or p.get("note_tweet")
    long = str((note.get("text") if isinstance(note, dict) else "") or "")
    text = expand_links(html.unescape(long or str(p.get("text") or "")),
                        note.get("entities") if long and isinstance(note, dict) else None, p.get("entities"))
    kinds = dict(_refs(p))
    pm = p.get("public_metrics") if isinstance(p.get("public_metrics"), dict) else {}
    src = _source_of(p)
    keys = (p.get("attachments") or {}).get("media_keys") or []
    out: dict[str, Any] = {
        "type": "tweet", "id": pid, "url": f"https://x.com/{handle or 'i'}/status/{pid}", "text": text,
        "createdAt": str(p.get("created_at") or ""), "lang": str(p.get("lang") or ""),
        "isReply": "replied_to" in kinds, "inReplyToId": kinds.get("replied_to"),
        "isRetweet": "retweeted" in kinds or bool(_RT_TEXT.match(text)),
        "author": {"userName": handle, "name": str(who.get("name") or ""), "id": str(p.get("author_id") or ""),
                   "followers": who.get("followers")},
        "likeCount": pm.get("like_count"), "retweetCount": pm.get("repost_count", pm.get("retweet_count")),
        "replyCount": pm.get("reply_count"), "quoteCount": pm.get("quote_count"),
        "bookmarkCount": pm.get("bookmark_count"), "viewCount": pm.get("impression_count"),
        "possiblySensitive": bool(p.get("possibly_sensitive")),
        "extendedEntities": {"media": [_media(media[str(k)], src) for k in keys if str(k) in media]},
    }
    if depth < 2 and kinds.get("quoted") in refs:
        out["quoted_tweet"] = _legacy(refs[kinds["quoted"]], media, refs, depth + 1)
    if depth == 0 and kinds.get("retweeted") in refs:
        out["retweeted_tweet"] = _legacy(refs[kinds["retweeted"]], media, refs, depth + 1)
    return out


def _chunks(ids: list[str], n: int) -> list[list[str]]:
    return [ids[i:i + n] for i in range(0, len(ids), n)]


def _lookup(http: _Http, ids: list[str], purpose: str = "full", nested: bool = False
            ) -> tuple[int | None, dict[str, Any] | None, str]:
    """GET /2/tweets for these ids, IDS_MAX a call: {data, includes: {posts, media, users}}."""
    data: list[dict[str, Any]] = []
    inc: dict[str, list[dict[str, Any]]] = {"posts": [], "media": [], "users": []}
    for chunk in _chunks(ids, IDS_MAX):
        def make(scheme: dict[str, Any], chunk: list[str] = chunk) -> dict[str, Any]:
            return {"ids": ",".join(chunk), **fields(scheme, purpose, nested)}
        status, body, err = http.read(TWEETS_URL, make, full=purpose == "full")
        if status != 200 or not isinstance(body, dict):
            return status, (body if isinstance(body, dict) else None), err
        data += [p for p in body.get("data") or [] if isinstance(p, dict) and p.get("id")]
        got = body.get("includes") if isinstance(body.get("includes"), dict) else {}
        inc["posts"] += _included(got)
        inc["media"] += [m for m in got.get("media") or [] if isinstance(m, dict)]
        inc["users"] += [u for u in got.get("users") or [] if isinstance(u, dict)]
    return 200, {"data": data, "includes": inc}, ""


def _users(http: _Http, ids: list[str]) -> tuple[int | None, list[str], str]:
    """GET /2/users for ids the desk has not met: (status, ids X returned, error); each lands in Names."""
    got: list[str] = []
    for chunk in _chunks(ids, IDS_MAX):
        status, body, err = http.call(USERS_URL, {"ids": ",".join(chunk), "user.fields": USER_FIELDS})
        if status != 200 or not isinstance(body, dict):
            return status, got, err
        got += _keep_users({"users": body.get("data") or []})
    return 200, got, ""


def _wanted(posts: list[dict[str, Any]]) -> dict[str, str]:
    """The quoted and retweeted posts these posts point at: {id: the username the post names for it, or ""}
    ("RT @name:" for a retweet, the quoted post's link for a quote)."""
    want: dict[str, str] = {}
    for p in posts:
        for kind, rid in _refs(p):
            if kind not in ("quoted", "retweeted"):
                continue
            m = _RT_TEXT.match(str(p.get("text") or "")) if kind == "retweeted" else None
            hint = m.group(1) if m else next((s.group(1) for s in map(_STATUS_URL.match, _urls(p))
                                              if s and s.group(2) == rid and s.group(1).lower() != "i"), "")
            want[rid] = want.get(rid) or hint
    return want


def _answer(http: _Http, body: dict[str, Any], purpose: str = "full", author: str = "",
            expect: set[str] | None = None) -> tuple[int | None, Any, str]:
    """A search or lookup answer as twitterapi.io's {tweets, has_next_page, next_cursor}, plus _usd (what it added
    to today's bill). A full read also gets the quoted and retweeted posts it points at, with their media and
    authors (GET /2/tweets), and every author's username (Names, else GET /2/users); when one of those reads fails,
    the answer fails (status 503: the sweep tries again), and _usd keeps what was billed. expect: the handles a
    from: search asked for (lowercase); an author Names knows by another name has been renamed and is read again."""
    posts = [p for p in body.get("data") or [] if isinstance(p, dict) and p.get("id")]
    inc = body.get("includes") if isinstance(body.get("includes"), dict) else {}
    media = _media_map(inc)
    included = {str(p["id"]): p for p in _included(inc)}
    billed = [str(p["id"]) for p in posts] + list(included)
    refs = dict(included)
    for p in posts:                                         # a post quoting another of the page needs no lookup
        refs[str(p["id"])] = {**included.get(str(p["id"]), {}), **p}
    users = _keep_users(inc)

    def fail(why: str) -> tuple[int, dict[str, Any], str]:
        return 503, {"_usd": LEDGER.charge(_now(), billed, users)[2]}, why

    if purpose == "full":
        for p in posts:
            if p.get("username") and p.get("author_id"):
                NAMES.put(p["author_id"], p["username"])
        want = _wanted(posts)
        for rid, hint in want.items():
            if rid in refs and hint and not refs[rid].get("author_id"):
                refs[rid].setdefault("username", hint)
        need = [rid for rid in want if rid not in refs or not (refs[rid].get("author_id") or refs[rid].get("username"))
                or any(str(k) not in media for k in (refs[rid].get("attachments") or {}).get("media_keys") or [])]
        if need:
            status, more, err = _lookup(http, need, nested=True)
            if status != 200 or more is None:
                return fail(f"X API: the quoted and retweeted posts could not be read ({err or status})")
            for p in more["data"] + more["includes"]["posts"]:
                refs[str(p["id"])] = {**refs.get(str(p["id"]), {}), **p}
                billed.append(str(p["id"]))
            media.update(_media_map(more["includes"]))
            users += _keep_users(more["includes"])
        for rid, hint in want.items():
            ref = refs.get(rid)
            if ref is not None and hint and not _handle(ref):
                ref["username"] = hint
                NAMES.put(ref.get("author_id"), hint)
        stale = {str(p["author_id"]) for p in posts if expect and p.get("author_id") and _handle(p)
                 and _handle(p).lower() not in expect and not p.get("username")}
        unknown = sorted(stale | {str(p["author_id"]) for p in posts + [refs[r] for r in want if r in refs]
                                  if p.get("author_id") and not _handle(p)})
        if unknown:
            status, got, err = _users(http, unknown)
            users += got
            if status != 200:
                return fail(f"X API: the authors' usernames could not be read ({err or status})")
    tweets = [_legacy(p, media, refs, author=author) for p in posts]
    n_posts, n_users, usd = LEDGER.charge(_now(), billed, users)
    nxt = str((body.get("meta") or {}).get("next_token") or "")
    return 200, {"tweets": tweets, "has_next_page": bool(nxt), "next_cursor": nxt, "_usd": usd,
                 "_posts": n_posts, "_users": n_users}, ""


# ── the three reads ───────────────────────────────────────────────────────────
def _search(http: _Http, params: dict[str, Any], purpose: str = "full", author: str = "",
            max_results: int | None = None) -> tuple[int | None, Any, str]:
    q, extra, empty = translate(params.get("query"), params.get("queryType"), int(_now().timestamp()))
    if empty:
        return 200, {"tweets": [], "has_next_page": False, "next_cursor": "", "_usd": 0.0}, ""
    if len(q) > MAX_QUERY_CHARS:
        return 400, None, f"X API: the query is {len(q)} characters, over the {MAX_QUERY_CHARS} recent search takes"
    if max_results:
        extra["max_results"] = max(10, min(PAGE_MAX, int(max_results)))
    cursor = str(params.get("cursor") or "")

    def make(scheme: dict[str, Any]) -> dict[str, Any]:
        return {"query": q, **extra, **fields(scheme, purpose), **({"next_token": cursor} if cursor else {})}

    status, body, err = http.read(SEARCH_URL, make, full=purpose == "full")
    if status != 200 or not isinstance(body, dict):
        return status, body, err
    return _answer(http, body, purpose, author, expect={h.lower() for h in _FROM.findall(q)})


def get(kind: str, token: str, params: dict[str, Any], timeout: float, *, waits_503: tuple[float, ...] = (5, 10),
        pace: Callable[[], None] | None = None, sleep: Callable[[float], None] | None = None,
        cap_usd: float | None = None) -> tuple[int | None, Any, str]:
    """(status, json in twitterapi.io's shape, error) for one of news.x's reads:
    "search"       {query, queryType, cursor} as twitterapi.io's advanced search takes them
    "tweets"       {tweet_ids: "1,2,3"}; "_light": counts only (the clip views: no quoted posts, no usernames)
    "last_tweets"  {userName, count, "_since": unix s}: the account's own posts, newest first, no replies or retweets
    An error answer's json is X's problem body; a failed full read's is {"_usd": what it billed}. cap_usd: the
    spend guard (Settings xDailyCapUsd): once the day's bill has reached it, nothing is read and the answer is a 402
    whose sentence starts with PAUSED."""
    stop = paused(cap_usd)
    if stop:
        return 402, None, stop
    http = _Http(token, timeout, waits_503, pace or (lambda: None), sleep or time.sleep)
    if kind == "search":
        return _search(http, params)
    if kind == "tweets":
        ids = list(dict.fromkeys(i for i in re.split(r"[\s,]+", str(params.get("tweet_ids") or "")) if i.isdigit()))
        if not ids:
            return 200, {"tweets": [], "_usd": 0.0}, ""
        purpose = "counts" if params.get("_light") else "full"
        status, body, err = _lookup(http, ids, purpose)
        if status != 200 or body is None:
            return status, body, err
        return _answer(http, body, purpose)
    if kind == "last_tweets":
        user = str(params.get("userName") or "").lstrip("@")
        since = _int(params.get("_since"))
        query = f"from:{user} -is:reply -is:retweet" + (f" since_time:{since}" if since else "")
        return _search(http, {"query": query, "queryType": "Latest"}, "account", author=user,
                       max_results=_int(params.get("count")) or 20)
    return None, None, f"X API: no read called {kind!r}"
