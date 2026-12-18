"""End to end: the REAL tick (desk core + news port) over MemoryStore and memory images.

Only the network is faked. requests.get / requests.post answer twitterapi.io, the Flickr REST API, the
three RSS feeds and the Anthropic Messages API, shaped like their live answers (the news tests'
fixtures, re-dated to the test clock); any other address fails the test, so nothing here reaches the
internet. Then the board's three MCP tools, the Mac helper's own HTTP client, the Quote Desk ingest and
the board's draft actions run against what the ticks stored, the way the artifact and the helper will.
"""
from __future__ import annotations

import base64
import copy
import importlib.util
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
import requests

import app as engine_app
import news.claude
import news.photos
import news.x
from desk.context import Desk
from desk.drafts import COLUMNS, PHOTO_WAIT, get_draft, get_extras
from desk.images import MemoryImages
from desk.store import DRAFTS, ERRORS, ITEMS, PHOTO_USES, SPEND, STORIES, TICKS, MemoryStore
from desk.tick import run_tick
from desk.util import epoch_minute, iso, london_day
from news.prompts import EVENT_PROPERTIES
from tests.news.conftest import FakeResponse, claude_answer, fixture
from tests.news.test_rss import VLR_RSS

ENGINE = Path(__file__).resolve().parents[2]
ROOT = ENGINE.parent                                   # val-desk
BOARD_API_TS = ROOT.parent / "val-board" / "src" / "lib" / "api.ts"
ARTIFACT = ROOT / "artifact" / "index.html"
HELPER = ROOT / "mac" / "photo_helper.py"

# The fixture page's day. Tick 1 is a full sweep (no sweep yet); tick 2 at 14:33 runs the fast sweep only.
T1 = datetime(2026, 9, 10, 14, 31, tzinfo=timezone.utc)
ENV = {"PATH_TOKEN": "test-path-token-0123456789abcdef", "INGEST_TOKEN": "test-ingest-token",
       "ANTHROPIC_API_KEY": "sk-ant-e2e-0000000000000000", "TWITTERAPI_KEY": "tw-e2e-0000000000000000",
       "FLICKR_KEY": "fl-e2e-0000000000000000", "BUCKET": "", "GOOGLE_CLOUD_PROJECT": ""}
AUTH = {"authorization": f"Bearer {ENV['INGEST_TOKEN']}"}
MCP_HEADERS = {"accept": "application/json, text/event-stream", "content-type": "application/json"}

EMEA = "191223371@N05"
LEAK_ID = "2098061234567890123"
LEAK_TEXT = "[LEAK] FNATIC decided to not continue with Veqaj"     # tests/news/test_draft.py's trusted-desk post
BBL_ID = "2098021935309365510"        # RocketBullets relaying BBL's OFFICIAL: a lead under the drafting bar
AD_ID = "2097975585418924536"         # valohabercisi quoting his own giveaway: the ad gate
RT_ID = "2097915976407040297"         # a retweet: dropped at intake
REPLY_ID = "2097904499377516840"      # a reply from a non-official account: dropped at intake
VLR_STALE = "https://www.vlr.gg/755249/pcific-to-part-ways-with-assistant-coach-zaes"
TWEET = "NEW 🚨: FNATIC 🇬🇧 are reportedly set to part ways with Veqaj 🇫🇷.\n\n[@valohabercisi]"
MARKET_LINE = "Predict roster moves: polymarket.com/esports/valorant/props"
EMPTY_RSS = ('<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>feed</title>'
             '<link>https://example.invalid/</link></channel></rss>')

# Tiny but real image bytes: the desk sniffs magic numbers, nothing decodes them.
FULL_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01" + b"F" * 400 + b"\xff\xd9"
THUMB_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01" + b"T" * 120 + b"\xff\xd9"
QUOTE_JPEG_1 = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01" + b"1" * 160 + b"\xff\xd9"
QUOTE_JPEG_2 = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01" + b"2" * 160 + b"\xff\xd9"


# ── fixtures shaped like the live services ────────────────────────────────────
def x_time(t: datetime) -> str:
    """twitterapi.io's createdAt: 'Thu Sep 10 12:13:03 +0000 2026'."""
    return t.strftime("%a %b %d %H:%M:%S +0000 %Y")


def tweet(base: dict, tid: str, text: str, at: datetime) -> dict:
    t = copy.deepcopy(base)
    author = t["author"]["userName"]
    t.update(id=tid, text=text, createdAt=x_time(at), quoted_tweet=None, isReply=False, inReplyToId=None,
             inReplyToUsername=None, url=f"https://x.com/{author}/status/{tid}",
             twitterUrl=f"https://twitter.com/{author}/status/{tid}")
    t.pop("extendedEntities", None)
    return t


def page_tweets(now: datetime) -> list[dict]:
    """tests/news/fixtures/x_search_page.json, re-dated to the last few minutes, plus the leak."""
    page = fixture("x_search_page.json")
    tweets = []
    for i, t in enumerate(page["tweets"]):
        t = copy.deepcopy(t)
        t["createdAt"] = x_time(now - timedelta(minutes=2 + i))
        tweets.append(t)
    haberci = next(t for t in page["tweets"] if t["author"]["userName"] == "valohabercisi")
    tweets.append(tweet(haberci, LEAK_ID, LEAK_TEXT, now - timedelta(minutes=1)))
    return tweets


def created(t: dict) -> int:
    return int(datetime.strptime(t["createdAt"], "%a %b %d %H:%M:%S %z %Y").timestamp())


def vlr_feed(now: datetime) -> str:
    """tests/news/test_rss.py's VLR feed, its dated story moved to 30 hours ago (the stale rule)."""
    stale = (now - timedelta(hours=30) + timedelta(hours=1)).strftime("%a, %d %b %Y %H:%M:%S BST")
    feed = VLR_RSS.replace("Sat, 12 Sep 2026 05:30:39 BST", stale)
    assert feed != VLR_RSS, "tests/news/test_rss.py's VLR feed changed: update this fixture"
    return feed


BERLIN = ("BERLIN, GERMANY", "the Riot Games Arena", "Berlin, Germany", "Wojciech Wandzel")
LONDON = ("LONDON, ENGLAND", "the Copper Box Arena", "London, England", "Colin Young-Wolff")


def getty(scene: str, day: str, place: tuple[str, str, str, str] = BERLIN) -> str:
    """Riot's Getty caption: dateline, scene, venue, date, city, credit."""
    dateline, venue, city, by = place
    return f"{dateline} - {scene} at {venue} on {day} in {city} (Photo by {by}/Riot Games)"


def flickr_photo(pid: str, scene: str, day: str, taken: str, w: int, h: int, tags: str,
                 place: tuple[str, str, str, str] = BERLIN) -> dict:
    """One flickr.photos.search row with the desk's extras (description,tags,date_taken,url_k,url_l,url_c,owner_name)."""
    secret, ksecret = pid[-5:] + "ab12c", pid[-5:] + "k9x8y"
    cw, ch = (800, int(800 * h / w)) if w >= h else (int(800 * w / h), 800)
    lw, lh = (1024, int(1024 * h / w)) if w >= h else (int(1024 * w / h), 1024)
    return {"id": pid, "owner": EMEA, "secret": secret, "server": "65535", "farm": 66,
            "title": "VCT EMEA 2026", "ispublic": 1, "isfriend": 0, "isfamily": 0,
            "description": {"_content": getty(scene, day, place)}, "datetaken": taken, "datetakengranularity": 0,
            "datetakenunknown": "0", "ownername": "VCT EMEA", "tags": tags,
            "url_k": f"https://live.staticflickr.com/65535/{pid}_{ksecret}_k.jpg", "height_k": h, "width_k": w,
            "url_l": f"https://live.staticflickr.com/65535/{pid}_{secret}_b.jpg", "height_l": lh, "width_l": lw,
            "url_c": f"https://live.staticflickr.com/65535/{pid}_{secret}_c.jpg", "height_c": ch, "width_c": cw}


PHOTO_A = flickr_photo("55041230001", "Veqaj of Fnatic is seen on stage during VCT EMEA Stage 2 Playoffs",
                       "August 30, 2026", "2026-08-30 15:12:44", 1365, 2048, "vct vctemea fnatic veqaj")
PHOTO_B = flickr_photo("55032220002", "Veqaj of Fnatic reacts on stage during VCT EMEA Stage 1 Week 4",
                       "June 20, 2026", "2026-06-20 18:40:02", 2048, 1365, "vct vctemea fnatic veqaj")
# The team shot is from London: a Berlin dateline names the roster's player "BerLIN", and the team-photo
# filter (flickr-candidates.js, ported as is) refuses a caption naming another side's player.
PHOTO_C = flickr_photo("55041230003", "(L-R) kaajak, Veqaj, and Boaster of Fnatic are seen on stage during "
                       "VALORANT Masters London", "June 21, 2026", "2026-06-21 19:02:51", 2048, 1365,
                       "vct masters london fnatic kaajak veqaj boaster", LONDON)


def verdict_for(post: dict) -> dict:
    """What haiku answers for one post of the triage batch."""
    v = {"key": post["key"], "is_news": False, "reject_reason": "vague_no_event", "kind": "NONE",
         "certainty": "reported", "person": None, "team": None, "category": "other", "score": 8,
         "reason": "No concrete VALORANT event."}
    text = post["post"]
    if "Veqaj" in text:
        v.update(is_news=True, reject_reason="none", kind="DEPARTURE", person="Veqaj", team="FNATIC",
                 category="roster", score=82, reason="A trusted desk reports FNATIC and Veqaj are parting ways.")
    elif "BBL" in text and "OFFICIAL" in text:
        v.update(is_news=True, reject_reason="none", kind="LFT", certainty="confirmed", team="BBL",
                 category="roster", score=30, reason="BBL let their players talk to other teams; minor.")
    return v


def draft_for(user: dict, action: str = "parting ways") -> dict:
    """What sonnet answers for a post about Veqaj leaving FNATIC: the event, then the tweet built from the
    opener, names and attribution line the desk sent (the prompt says to use them exactly). The action
    picks the story's event key: "parting ways" matches no topic (kind:DEPARTURE), "parted ways" is roster_out."""
    post = user["post"]
    assert "Veqaj" in post, post
    team, person = user["names_with_flags"]
    body = f"{user['opener']} {team} are reportedly set to part ways with {person}."
    evidence = re.sub(r"^\[[A-Z]+\]\s*", "", post.split("\n")[0]).strip()
    ev = {k: None for k in EVENT_PROPERTIES}
    ev.update({"is_news": True, "reject_reason": "none", "kind": "DEPARTURE", "person": "Veqaj",
               "person_role": "player", "team": "FNATIC", "destination_team": None, "action": action,
               "certainty": "reported", "evidence_quote": evidence, "result_score": None, "result_opponent": None,
               "background_names": [], "credited_sources": [], "other_teams": [], "related_agents": [],
               "related_weapons": [], "more_events": [], "is_leak": False, "game_subject_type": "none"})
    ev.update({"tweet": "\n\n".join(x for x in (body, user["attribution_line"]) if x),
               "card_kicker": "REPORT", "card_subject": "VEQAJ", "card_verdict": "SET TO PART WAYS",
               "headline": "FNATIC are reportedly set to part ways with Veqaj",
               "title": "FNATIC set to part ways with Veqaj", "label": "REPORT", "photo_subject": "Veqaj",
               "second_subject": "FNATIC", "credits": []})
    return ev


class Clock:
    def __init__(self, t: datetime) -> None:
        self.t = t

    def __call__(self) -> datetime:
        return self.t

    def advance(self, **kw: Any) -> None:
        self.t += timedelta(**kw)


class Net:
    """requests.get / requests.post for every service the desk reaches. Anything else fails the test."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.log: list[tuple[str, str]] = []
        self.claude: list[tuple[str, dict]] = []
        self.tweets = page_tweets(clock())
        self.feeds = {"https://www.vlr.gg/rss": vlr_feed(clock()), "https://www.thespike.gg/rss.xml": EMPTY_RSS,
                      "https://www.hotspawn.com/feed": EMPTY_RSS, "https://esportsinsider.com/feed": EMPTY_RSS,
                      "https://valorantzone.gg/feed/": EMPTY_RSS,
                      "https://www.valorant4jp.com/feeds/posts/default": EMPTY_RSS}
        self.photos = [PHOTO_A, PHOTO_B, PHOTO_C]
        self.action = "parting ways"
        self.same = 0                   # the card id the same-story check names (0: none)

    def count(self, service: str, what: str = "") -> int:
        return sum(1 for s, w in self.log if s == service and what in w)

    def sleep(self, seconds: float) -> None:
        self.log.append(("sleep", str(seconds)))

    def get(self, url, params=None, headers=None, timeout=None, **kw):
        params, headers = dict(params or {}), dict(headers or {})
        if url.startswith(news.x.API + "/"):
            return self._x(url, params, headers)
        if url == news.photos.FLICKR_REST:
            return self._flickr(params)
        if url in self.feeds:
            self.log.append(("rss", url))
            return FakeResponse(200, text=self.feeds[url])
        raise AssertionError(f"the desk tried to GET {url}")

    def post(self, url, data=None, headers=None, timeout=None, **kw):
        if url == news.claude.API_URL:
            return self._claude(json.loads(data), dict(headers or {}))
        raise AssertionError(f"the desk tried to POST {url}")

    def _x(self, url: str, params: dict, headers: dict) -> FakeResponse:
        if "filter:native_video" in params.get("query", ""):        # the Clips lane's searches (desk/clips.py)
            return self._x_clips(url, params, headers)
        self.log.append(("x", params.get("query", "")))
        if headers.get("X-API-Key") != ENV["TWITTERAPI_KEY"]:
            return FakeResponse(401, {"status": "error", "msg": "Unauthorized"})
        assert url == news.x.SEARCH_URL, url
        assert params.get("queryType") == "Latest" and len(params["query"]) <= 512
        handles = {h.lower() for h in re.findall(r"from:(\w+)", params["query"])}
        since = int(re.search(r"since_time:(\d+)", params["query"]).group(1))
        got = [t for t in self.tweets if t["author"]["userName"].lower() in handles and created(t) >= since]
        return FakeResponse(200, {"tweets": got, "has_next_page": False, "next_cursor": ""})

    def _x_clips(self, url: str, params: dict, headers: dict) -> FakeResponse:
        """No video posts on this page; tests/e2e/test_clips_e2e.py answers with some."""
        self.log.append(("x_clips", params.get("query", "")))
        if headers.get("X-API-Key") != ENV["TWITTERAPI_KEY"]:
            return FakeResponse(401, {"status": "error", "msg": "Unauthorized"})
        assert url == news.x.SEARCH_URL, url
        assert params.get("queryType") in ("Latest", "Top") and len(params["query"]) <= 512
        return FakeResponse(200, {"tweets": [], "has_next_page": False, "next_cursor": ""})

    def _flickr(self, params: dict) -> FakeResponse:
        self.log.append(("flickr", f"{params.get('method')} {params.get('user_id')} {params.get('text')}"))
        if params.get("api_key") != ENV["FLICKR_KEY"]:
            return FakeResponse(200, {"stat": "fail", "code": 100, "message": "Invalid API Key (Key has invalid format)"})
        assert params.get("format") == "json" and params.get("nojsoncallback") == "1"
        if params.get("method") != "flickr.photos.search":
            raise AssertionError(f"unexpected Flickr method {params.get('method')}")
        text = str(params.get("text") or "").lower()
        hits = [p for p in self.photos if p["owner"] == params.get("user_id")
                and text in f"{p['title']} {p['description']['_content']} {p['tags']}".lower()]
        hits.sort(key=lambda p: p["datetaken"], reverse=True)
        return FakeResponse(200, {"photos": {"page": 1, "pages": 1 if hits else 0, "perpage": 100,
                                             "total": len(hits), "photo": hits}, "stat": "ok"})

    def _claude(self, body: dict, headers: dict) -> FakeResponse:
        assert headers.get("x-api-key") == ENV["ANTHROPIC_API_KEY"] and headers.get("anthropic-version")
        assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
        tool = body["tool_choice"]["name"]
        assert [t["name"] for t in body["tools"]] == [tool]
        user = json.loads(body["messages"][0]["content"])
        self.claude.append((tool, user))
        self.log.append(("claude", tool))
        if tool == "triage_posts":
            return claude_answer(tool, {"verdicts": [verdict_for(p) for p in user["posts"]]}, model=body["model"])
        if tool == "draft_story":
            return claude_answer(tool, draft_for(user, self.action), model=body["model"])
        if tool == "same_story":            # news/samestory.py: no card is the same story unless a test says so
            ids = [c["id"] for c in user["cards"]]
            match = self.same if self.same in ids else 0
            return claude_answer(tool, {"match": match, "reason": "test answer"}, model=body["model"])
        raise AssertionError(f"unexpected Claude tool {tool}")


@pytest.fixture
def net(monkeypatch) -> Net:
    n = Net(Clock(T1))
    monkeypatch.setattr(requests, "get", n.get)
    monkeypatch.setattr(requests, "post", n.post)
    monkeypatch.setattr(news.x, "_sleep", n.sleep)
    monkeypatch.setattr(news.x, "_wall", lambda: 1_789_000_050.0)    # 30 s past the minute: no settle wait
    monkeypatch.setattr(news.photos, "_sleep", n.sleep)
    monkeypatch.setattr(news.claude, "_sleep", n.sleep)
    return n


@pytest.fixture
def desk(net):
    d = Desk(MemoryStore(), MemoryImages(), dict(ENV), clock=net.clock)
    engine_app.set_desk(d)
    yield d
    engine_app.set_desk(None)


@pytest.fixture
def client(engine_http, desk):
    return engine_http


# ── helpers ───────────────────────────────────────────────────────────────────
def rows(desk: Desk, coll: str) -> dict[str, dict]:
    return {r.pop("_id"): r for r in desk.store.query(coll)}


def tool_json(result) -> Any:
    """A board_get / board_post answer: compact JSON in one text block, never an MCP error."""
    assert not result.is_error and result.structured_content is None
    [block] = result.content
    assert block.type == "text"
    return json.loads(block.text)


def get(path: str, query: dict | None = None) -> Any:
    out = tool_json(engine_app.board_get(path, query or {}))
    assert "error" not in out, out
    return out


def post(path: str, body: dict) -> Any:
    return tool_json(engine_app.board_post(path, body))


def image(path: str, query: dict | None = None) -> tuple[bytes, str] | dict:
    """board_image: (bytes, mime) for image content, else the {missing, reason} payload."""
    result = engine_app.board_image(path, query or {})
    [block] = result.content
    if block.type == "image":
        return base64.b64decode(block.data), block.mime_type
    return json.loads(block.text)


def feed_draft(draft_id: int) -> dict:
    feed = get("/board/feed")
    for d in feed["drafts"]:
        assert_board_draft(d)
    return next(d for d in feed["drafts"] if d["id"] == draft_id)


def items_by_url(desk: Desk) -> dict[str, dict]:
    return {r["url"]: r for r in rows(desk, ITEMS).values()}


def asked_handles(net: Net, since: int = 0) -> set[str]:
    """Every handle in a twitterapi.io query, from the since-th X call on."""
    queries = [w for s, w in net.log if s == "x"][since:]
    return {h.lower() for q in queries for h in re.findall(r"from:(\w+)", q)}


# ── the board's Draft type (val-board/src/lib/api.ts) ─────────────────────────
def _str(v: Any) -> bool:
    return isinstance(v, str)


def _opt_str(v: Any) -> bool:
    return v is None or isinstance(v, str)


def _int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _bool(v: Any) -> bool:
    return isinstance(v, bool)


def _source(v: Any) -> bool:
    return (isinstance(v, dict) and set(v) == {"who", "lane", "url", "aggregator"}
            and all(isinstance(v[k], str) for k in ("who", "lane", "url")) and isinstance(v["aggregator"], bool))


def _posting(v: Any) -> bool:
    return v is None or (isinstance(v, dict) and {"via", "status", "at", "url"} <= set(v) and _str(v["via"])
                         and _str(v["status"]) and _opt_str(v["at"]) and _opt_str(v["url"]))


DRAFT_TYPE: dict[str, tuple[bool, Any]] = {          # field -> (required in api.ts, check)
    "id": (True, _int), "storyId": (True, _int), "rev": (True, lambda v: _int(v) and v >= 1),
    "kind": (True, lambda v: v in ("new", "update", "edit")), "status": (True, _str),
    "column": (True, lambda v: v in COLUMNS), "inWorkSince": (True, _opt_str), "category": (True, _str),
    "rumor": (True, _bool), "score": (True, lambda v: _int(v) and 0 <= v <= 10), "label": (True, _str),
    "format": (True, _str), "top": (True, _str), "strip": (True, _str), "headline": (True, _str),
    "title": (True, _str), "caption": (True, _str),
    "captionAlts": (False, lambda v: isinstance(v, list) and len(v) <= 2 and all(_str(a) for a in v)),
    "quoteMode": (False, lambda v: v in ("full", "trim", "")), "quoteTrimmable": (False, _bool),
    "sourceReply": (True, _str), "marketLine": (True, _str), "marketTitle": (True, _str), "marketUrl": (True, _str),
    "marketSlug": (False, _str), "holdReason": (True, _str), "photoSubject": (True, _str),
    "secondSubject": (True, _str), "expiresWith": (False, _str), "expiresAt": (False, _opt_str),
    "sources": (True, lambda v: isinstance(v, list) and all(_source(s) for s in v)), "createdAt": (True, _str),
    "sourcePostedAt": (True, _opt_str), "detectedAt": (True, _opt_str), "posting": (True, _posting),
    "include": (False, lambda v: isinstance(v, dict) and set(v) == {"source", "market"}
                and all(_bool(x) for x in v.values())),
    "hasImages": (True, _bool), "hasVideo": (False, _bool), "imgV": (False, lambda v: _str(v) and v.isdigit()),
    "imgMsg": (False, _str), "expected": (False, lambda v: v is None or isinstance(v, dict)),
    "typicalViews": (False, lambda v: v is None or _int(v)), "auto": (False, lambda v: v is None or isinstance(v, dict)),
    "tier2": (False, _opt_str),
}
# What the desk page adds on top of api.ts's Draft (docs/lanes/page.md): its tab, the copied/link marks,
# a clip's video size and shape (docs/lanes/clips.md) and its views (docs/lanes/ROUND2.md contract 3).
PAGE_TYPE: dict[str, tuple[bool, Any]] = {
    "lane": (True, lambda v: v in ("news", "results", "stats", "clips", "quotes")),
    "copiedAt": (False, _str), "linkLine": (False, _str), "linkAt": (False, _str),
    "skipReason": (False, _str),        # ROUND2 contract 2: why the desk moved a draft to skipped
    "video": (False, lambda v: isinstance(v, dict) and {"bytes", "parts", "partBytes", "durationMs", "w", "h"} <= set(v)),
    "views": (False, lambda v: _int(v) and v >= 0), "likes": (False, lambda v: _int(v) and v >= 0),
    "reposts": (False, lambda v: _int(v) and v >= 0), "viewsAt": (False, _str),
    "viewsPerHour": (False, lambda v: isinstance(v, float) and v >= 0),
    # ROUND3 contract 1: what each slot shows, {kind, caption, credit, check, subject} or null for an empty slot.
    "photoInfo": (False, lambda v: isinstance(v, dict) and set(v) == {"1", "2"} and all(
        x is None or (isinstance(x, dict) and set(x) == {"kind", "caption", "credit", "check", "subject"}
                      and x["kind"] in ("photo", "logo", "event") and x["check"] in ("face", "caption", "logo", "event")
                      and all(isinstance(y, str) for y in x.values())) for x in v.values())),
}


def assert_board_draft(d: dict) -> None:
    allowed = {**DRAFT_TYPE, **PAGE_TYPE}
    extra = set(d) - set(allowed)
    assert not extra, f"fields the board's Draft type does not have: {sorted(extra)}"
    for name, (required, ok) in allowed.items():
        if name not in d:
            assert not required, f"draft {d.get('id')} lacks {name}"
            continue
        assert ok(d[name]), f"draft {d.get('id')}: {name} = {d[name]!r}"


def api_ts_draft_fields() -> dict[str, bool]:
    text = BOARD_API_TS.read_text(encoding="utf-8")
    body = re.search(r"export interface Draft \{\n(.*?)\n\}", text, re.S)
    assert body, "no `export interface Draft` in api.ts"
    return {name: not optional for name, optional in re.findall(r"^  (\w+)(\??):", body.group(1), re.M)}


def assert_firestore_safe(value: Any, where: str = "") -> None:
    """What Firestore stores: no array directly inside an array, string map keys that are not empty,
    and only JSON-like values (MemoryStore would keep anything)."""
    if isinstance(value, dict):
        for k, v in value.items():
            assert isinstance(k, str) and k, f"{where}: map key {k!r}"
            assert_firestore_safe(v, f"{where}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            assert not isinstance(v, (list, tuple)), f"{where}[{i}]: an array inside an array"
            assert_firestore_safe(v, f"{where}[{i}]")
    else:
        assert value is None or isinstance(value, (str, int, float, bool)), f"{where}: {type(value).__name__}"


def helper_module():
    """mac/photo_helper.py (stdlib only), imported the way tests/core/test_photos.py does."""
    if not HELPER.is_file():
        pytest.skip("mac/photo_helper.py is not beside the engine")
    name = "val_photo_helper"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, HELPER)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod             # dataclasses look their module up while the class is built
    spec.loader.exec_module(mod)
    return mod


def helper_engine(client):
    """The helper's own Engine (paths, query, job parsing, outcomes); only the socket is the TestClient."""
    helper = helper_module()

    class Through(helper.Engine):
        def _call(self, method, path, *, query=None, data=None, ctype=None, timeout=0.0):
            headers = {"Authorization": f"Bearer {self.token}", "User-Agent": helper.USER_AGENT,
                       "Accept": "application/json"}
            if ctype:
                headers["Content-Type"] = ctype
            r = client.request(method, path, params=query, content=data, headers=headers)
            if r.status_code in (401, 403):
                raise helper.EngineAuthError(f"HTTP {r.status_code}")
            return r.status_code, r.content

    return helper, Through("http://testserver", ENV["INGEST_TOKEN"])


def first_tick(desk: Desk) -> int:
    summary = run_tick(desk)
    assert summary["ok"] and summary["drafted"] == 1, summary
    return int(rows(desk, ITEMS)[f"x:{LEAK_ID}"]["draftId"])


# ── the ticks ─────────────────────────────────────────────────────────────────
def test_two_real_ticks_make_one_draft_and_nothing_twice(net, desk, client):
    s1 = run_tick(desk)
    assert s1["ok"] and s1["full"] and not s1["paused"], s1

    # Intake: every enabled X source asked (packed queries) and the three feeds; RT and reply never stored.
    x_on = {r["handle"].lower() for r in desk.source_recs() if r["kind"] == "x" and r["on"]}
    assert asked_handles(net) == x_on and net.count("rss") == len(net.feeds)
    items = rows(desk, ITEMS)
    assert f"x:{RT_ID}" not in items and f"x:{REPLY_ID}" not in items
    by_url = items_by_url(desk)
    # The prefilter ran before any model call: the ad and the 30-hour-old feed story are skipped with reasons.
    assert (items[f"x:{AD_ID}"]["status"], items[f"x:{AD_ID}"]["reason"]) == ("skipped", "advertisement or promotion")
    assert by_url[VLR_STALE]["status"] == "skipped" and by_url[VLR_STALE]["reason"].startswith("stale: 30")
    # One triage call for everything pending, then one drafting call for the one ready story.
    assert [tool for tool, _ in net.claude] == ["triage_posts", "draft_story"]
    sent = {p["key"] for p in net.claude[0][1]["posts"]}
    assert f"x:{LEAK_ID}" in sent and f"x:{BBL_ID}" in sent
    assert f"x:{AD_ID}" not in sent and by_url[VLR_STALE]["key"] not in sent
    assert s1["fresh"] == len(items) and s1["triaged"] == len(sent)
    assert s1["skipped"] == sum(1 for r in items.values() if r["status"] == "skipped") >= 2
    statuses = {k: r["status"] for k, r in items.items()}
    assert statuses[f"x:{LEAK_ID}"] == "drafted" and statuses[f"x:{BBL_ID}"] == "lead"
    assert {s for k, s in statuses.items() if k not in (f"x:{LEAK_ID}", f"x:{BBL_ID}")} <= {"skipped", "rejected"}
    draft_id = int(items[f"x:{LEAK_ID}"]["draftId"])

    # What the drafting call was told: the roster's names and flags, the opener, the attribution line.
    told = net.claude[1][1]
    assert told["opener"] == "NEW 🚨:" and told["names_with_flags"] == ["FNATIC 🇬🇧", "Veqaj 🇫🇷"]
    assert told["attribution_line"] == "[@valohabercisi]" and told["source_tier"] == "trusted_report"

    # The draft, as stored.
    doc = get_draft(desk, draft_id)
    assert doc["column"] == "unsorted" and doc["holdReason"] == "" and doc["caption"] == TWEET
    assert doc["sourceReply"] == "[@valohabercisi]" and doc["marketLine"] == MARKET_LINE
    assert "|veqaj|" in doc["eventKey"] and doc["needsPhotos"] is True
    one, two = doc["photos"]["1"], doc["photos"]["2"]
    assert one["flickrId"] == PHOTO_A["id"] and one["url"] == PHOTO_A["url_k"] and one["thumb"] == PHOTO_A["url_c"]
    assert two["flickrId"] == PHOTO_B["id"] and two["url"] == PHOTO_B["url_k"] and two["thumb"] == PHOTO_B["url_c"]
    assert one["v"] == two["v"] == 1 and one["cardType"] == two["cardType"] == ""
    assert not one["has"]["full"] and not two["has"]["thumb"]
    extras = get_extras(desk, draft_id)
    assert [c.get("flickr_id") or c.get("key") for c in extras["candidates"]][0] == PHOTO_C["id"]
    assert extras["copy"]["event"]["kind"] == "DEPARTURE" and extras["verdict"]["score"] == 82
    stories = rows(desk, STORIES)
    main = [s for s in stories.values() if not s.get("alias")]
    assert [(s["draftId"], s["eventKey"], s["team"]) for s in main] == [(draft_id, doc["eventKey"], "FNATIC")]
    assert {s["draftId"] for s in stories.values()} == {draft_id}, "alias rows (news lane) point at the same draft"
    # Rotation history: both photos, under the person's handle.
    uses = sorted((u["lane"], u["photo_key"], u["subject"]) for u in rows(desk, PHOTO_USES).values())
    assert uses == [("story", PHOTO_A["id"], "veqaj"), ("story second", PHOTO_B["id"], "veqaj")]
    # The lead: a lean draft in skipped that says why.
    lead = get_draft(desk, items[f"x:{BBL_ID}"]["draftId"])
    assert lead["column"] == "skipped"
    assert lead["holdReason"].startswith("Lead only: scored 30 of 100, under the drafting bar of 40.")

    # The board's view through the real MCP tool: the board's Draft type, field for field.
    d = feed_draft(draft_id)
    assert (d["column"], d["kind"], d["caption"], d["sourceReply"], d["marketLine"]) == \
        ("unsorted", "new", TWEET, "[@valohabercisi]", MARKET_LINE)
    assert d["marketUrl"] == "https://polymarket.com/esports/valorant/props"
    assert d["marketTitle"] == "Polymarket: Predict roster moves"
    assert (d["score"], d["label"], d["category"], d["rumor"]) == (8, "REPORT", "roster", False)
    assert (d["photoSubject"], d["secondSubject"], d["title"]) == ("Veqaj", "FNATIC", "FNATIC set to part ways with Veqaj")
    assert d["sources"] == [{"who": "valohabercisi", "lane": "x", "aggregator": False,
                             "url": f"https://x.com/valohabercisi/status/{LEAK_ID}"}]
    assert d["include"] == {"source": True, "market": True} and d["captionAlts"] == []
    # ROUND3 contract 2: stored with bytes in both slots. Riot's photos are still downloading, so each slot shows its
    # subject's logo card meanwhile (Veqaj's roster team is Mandatory; image 2 is FNATIC's), and no wait note.
    assert (d["hasImages"], d.get("imgMsg", "")) == (True, "")
    assert [d["photoInfo"][s]["credit"] for s in ("1", "2")] == ["Logo · Mandatory", "Logo · FNATIC"]
    assert d["sourcePostedAt"] == iso(T1 - timedelta(minutes=1)) and d["createdAt"] == iso(T1)
    assert get(f"/board/draft/{draft_id}")["draft"]["caption"] == TWEET

    # The Mac helper's queue lists both slots of the draft, through the real route.
    jobs = client.get("/photos/jobs", headers=AUTH).json()["jobs"]
    mine = [j for j in jobs if j["kind"] == "draft" and j["id"] == str(draft_id)]
    assert [(j["slot"], j["url"], j["thumb"], j["v"]) for j in mine] == [
        ("1", PHOTO_A["url_k"], PHOTO_A["url_c"], 1), ("2", PHOTO_B["url_k"], PHOTO_B["url_c"], 1)]

    # The second tick: the same posts come back in the 3-minute overlap, and nothing is made twice.
    claude_before, flickr_before, x_before = len(net.claude), net.count("flickr"), net.count("x")
    drafts_before = rows(desk, DRAFTS)
    net.clock.advance(minutes=2)
    s2 = run_tick(desk)
    assert s2["ok"] and not s2["full"] and s2["fetched"] >= 2, s2
    assert (s2["fresh"], s2["triaged"], s2["drafted"], s2["duplicates"]) == (0, 0, 0, 0), s2
    fast = {r["handle"].lower() for r in desk.source_recs() if r["kind"] == "x" and r["on"]
            and r.get("priority") == "fast"}
    assert asked_handles(net, since=x_before) == fast and len(fast) == 41  # 23 before round 2; xall: +2, AriVLRNT off
    assert net.count("rss") == len(net.feeds) and len(net.claude) == claude_before and net.count("flickr") == flickr_before
    assert rows(desk, DRAFTS).keys() == drafts_before.keys()
    assert len(rows(desk, PHOTO_USES)) == 2 and len([s for s in rows(desk, STORIES).values() if not s.get("alias")]) == 1

    # Ticks, spend and no errors.
    ticks = rows(desk, TICKS)
    assert sorted(ticks) == sorted([str(epoch_minute(T1)), str(epoch_minute(T1 + timedelta(minutes=2)))])
    assert [ticks[str(epoch_minute(T1))][k] for k in ("drafted", "full", "errors")] == [1, True, 0]
    spend = rows(desk, SPEND)[london_day(T1)]
    assert {"x", "triage", "draft", "flickr"} <= set(spend["by"]) and spend["usd"] > 0
    assert spend["by"]["flickr"]["n"] == flickr_before and spend["by"]["x"]["usd"] > 0
    assert rows(desk, ERRORS) == {}, rows(desk, ERRORS)
    health = get("/board/health")
    assert health["lastTick"]["minute"] == epoch_minute(T1 + timedelta(minutes=2)) and health["errors"] == []
    assert health["spentToday"] == round(spend["usd"], 4)

    # Everything stored is something Firestore would take.
    for coll, docs in desk.store._data.items():
        for doc_id, data in docs.items():
            assert_firestore_safe(data, f"{coll}/{doc_id}")


def test_the_board_draft_type_matches_api_ts():
    if not BOARD_API_TS.is_file():
        pytest.skip("val-board is not beside val-desk")
    assert api_ts_draft_fields() == {name: required for name, (required, _) in DRAFT_TYPE.items()}


# ── the Mac helper, with its own client ──────────────────────────────────────
def test_mac_helper_uploads_then_the_board_shows_them(net, desk, client):
    draft_id = first_tick(desk)
    helper, engine = helper_engine(client)
    jobs, malformed = engine.jobs()
    assert malformed == 0
    mine = {j.slot: j for j in jobs if j.draft == str(draft_id)}
    assert set(mine) == {"1", "2"} and mine["1"].mode == "solo" and mine["1"].flickr_id == PHOTO_A["id"]
    assert {j.mode for j in jobs if j.draft == "stock"} == {"stage"}

    def view() -> dict:
        return feed_draft(draft_id)

    stand_in = image(f"/board/img/{draft_id}/1")            # round 3: FNATIC's logo card until Riot's photo lands
    assert isinstance(stand_in, tuple) and stand_in[1] == "image/jpeg" and view()["photoInfo"]["1"]["kind"] == "logo"
    v0 = int(view()["imgV"])
    # Thumb first, then the full, as the helper sends them.
    assert engine.upload(mine["1"], "thumb", THUMB_JPEG) == "ok"
    after_thumb = view()
    assert after_thumb["hasImages"] is True and int(after_thumb["imgV"]) > v0
    assert image(f"/board/img/{draft_id}/1", {"s": "thumb"}) == (THUMB_JPEG, "image/jpeg")
    assert image(f"/board/img/{draft_id}/1") == (THUMB_JPEG, "image/jpeg")      # the thumb stands in
    assert engine.upload(mine["1"], "full", FULL_JPEG) == "ok"
    after_full = view()
    assert int(after_full["imgV"]) > int(after_thumb["imgV"]) and after_full.get("imgMsg", "") == "" != PHOTO_WAIT
    assert image(f"/board/img/{draft_id}/1") == (FULL_JPEG, "image/jpeg")
    assert image(f"/board/img/{draft_id}/1", {"s": "thumb"}) == (THUMB_JPEG, "image/jpeg")
    assert after_full["photoInfo"]["1"]["kind"] == "photo" and after_full["photoInfo"]["1"]["check"] == "caption"

    # The helper turns down slot 2: the slot moves to the next candidate (the team shot) at a new version.
    assert engine.reject(mine["2"], "no single face in frame") == "ok"
    moved = get_draft(desk, draft_id)["photos"]["2"]
    assert moved["flickrId"] == PHOTO_C["id"] and moved["cardType"] == "group" and moved["v"] > 1
    assert int(view()["imgV"]) > int(after_full["imgV"])
    assert engine.upload(mine["2"], "full", FULL_JPEG) == "stale"      # the old job's version is gone
    again, _ = engine.jobs()
    slot2 = next(j for j in again if j.draft == str(draft_id) and j.slot == "2")
    assert slot2.mode == "group" and str(slot2.v) == str(moved["v"]) and slot2.url == PHOTO_C["url_k"]
    assert not [j for j in again if j.draft == str(draft_id) and j.slot == "1"]
    assert engine.upload(slot2, "thumb", THUMB_JPEG) == "ok" and engine.upload(slot2, "full", FULL_JPEG) == "ok"
    done = view()
    assert done["hasImages"] is True and "imgMsg" not in done          # the lean feed drops an empty message
    assert not [j for j in engine.jobs()[0] if j.draft == str(draft_id)]
    assert image(f"/board/img/{draft_id}/2") == (FULL_JPEG, "image/jpeg")

    # Over the wire, as the artifact reads it: MCP image content with base64 data and mimeType.
    r = client.post(f"/mcp/{engine_app.TOKEN}", headers=MCP_HEADERS, json={
        "jsonrpc": "2.0", "id": 7, "method": "tools/call",
        "params": {"name": "board_image", "arguments": {"path": f"/board/img/{draft_id}/1", "query": {"s": "thumb"}}}})
    [block] = r.json()["result"]["content"]
    assert block["type"] == "image" and block["mimeType"] == "image/jpeg"
    assert base64.b64decode(block["data"]) == THUMB_JPEG

    # Stage photos (the board's stock tiles) and the player library go through the same queue.
    stock = next(j for j in jobs if j.draft == "stock")
    assert engine.upload(stock, "thumb", THUMB_JPEG) == "ok" and engine.upload(stock, "full", FULL_JPEG) == "ok"
    assert image(f"/board/lib/stock/{stock.slot}") in ((THUMB_JPEG, "image/jpeg"), (FULL_JPEG, "image/jpeg"))
    lib = get("/board/lib/player", {"name": "Veqaj", "find": "1"})
    assert lib["name"] == "Veqaj" and [p["id"] for p in lib["photos"]] == [PHOTO_A["id"], PHOTO_B["id"]]
    assert all(set(p) == {"g", "id", "event", "frontal"} for p in lib["photos"])
    tile = f"/board/lib/player/Veqaj/{PHOTO_A['id']}"
    assert image(tile) == {"missing": True, "reason": "Thumbnail on its way."}
    lib_job = next(j for j in engine.jobs()[0] if j.draft.startswith("lib-") and j.slot == PHOTO_A["id"])
    # The helper sends every job a thumb then a full; a library tile only waits for the thumb.
    assert engine.upload(lib_job, "thumb", THUMB_JPEG) == "ok" and engine.upload(lib_job, "full", FULL_JPEG) == "ok"
    assert image(tile) == (THUMB_JPEG, "image/jpeg")
    assert not [j for j in engine.jobs()[0] if j.draft == lib_job.draft and j.slot == PHOTO_A["id"]]


# ── the Quote Desk ingest ────────────────────────────────────────────────────
def test_quote_ingest_twice_makes_one_draft(net, desk, client):
    card = {"id": "c20260910-boaster-01", "speaker": "Boaster", "date": "2026-09-10", "at": 3723,
            "text": "🎙️ FNATIC Boaster 🇬🇧 on the Champions run:\n\n\"We were one map away... we know exactly "
                    "what to fix.\"",
            "vod": "https://www.twitch.tv/videos/2235566778?t=1h", "subjects": ["Boaster", "team:FNATIC"],
            "about": "Post-match stream after the Champions exit", "notes": ["face checked"],
            "photos": [base64.b64encode(QUOTE_JPEG_1).decode(), base64.b64encode(QUOTE_JPEG_2).decode()]}
    body = {"day": "2026-09-10", "cards": [card]}
    assert client.post("/ingest/quotes", json=body).status_code == 401
    first = client.post("/ingest/quotes", json=body, headers=AUTH)
    assert first.status_code == 200, first.text
    made = first.json()
    assert (made["created"], made["failed"], made["problems"]) == (1, 0, [])
    quote_id = made["drafts"][card["id"]]
    again = client.post("/ingest/quotes", json=body, headers=AUTH).json()
    assert (again["created"], again["unchanged"], again["drafts"]) == (0, 1, {card["id"]: quote_id})
    quotes = [d for d in rows(desk, DRAFTS).values() if d.get("cardId") == card["id"]]
    assert len(quotes) == 1

    d = feed_draft(quote_id)
    assert (d["category"], d["label"], d["quoteMode"], d["column"]) == ("quote", "QUOTE", "full", "unsorted")
    assert d["caption"] == card["text"] and d["title"] == "FNATIC Boaster 🇬🇧 on the Champions run"
    assert d["sources"][0]["url"] == "https://www.twitch.tv/videos/2235566778?t=3723s"
    assert d["hasImages"] is True and "imgMsg" not in d
    assert image(f"/board/img/{quote_id}/1") == (QUOTE_JPEG_1, "image/jpeg")
    assert image(f"/board/img/{quote_id}/2", {"s": "thumb"}) == (QUOTE_JPEG_2, "image/jpeg")
    assert not [j for j in client.get("/photos/jobs", headers=AUTH).json()["jobs"] if j["id"] == str(quote_id)]


# ── the board's actions ──────────────────────────────────────────────────────
def test_board_actions_round_trip(net, desk):
    draft_id = first_tick(desk)
    path = f"/board/draft/{draft_id}"

    def act(body: dict) -> dict:
        out = post(path, body)
        assert out.get("ok") is True, out
        d = out["draft"]
        assert_board_draft(d)
        lean = feed_draft(draft_id)
        assert {k: d[k] for k in lean} == lean          # the feed now shows what the action answered
        return d

    assert act({"action": "skip"})["column"] == "skipped"
    assert act({"action": "restore"})["column"] == "unsorted"
    edited = act({"action": "edit", "caption": "NEW 🚨: FNATIC 🇬🇧 and Veqaj 🇫🇷 are set to part ways.",
                  "sourceReply": "[@valohabercisi] first", "marketLine": "Predict roster moves: polymarket.com/esports",
                  "include": {"source": False, "market": True}})
    assert edited["caption"] == "NEW 🚨: FNATIC 🇬🇧 and Veqaj 🇫🇷 are set to part ways."
    assert (edited["sourceReply"], edited["marketLine"]) == ("[@valohabercisi] first",
                                                             "Predict roster moves: polymarket.com/esports")
    assert edited["include"] == {"source": False, "market": True}
    at = iso(T1 + timedelta(hours=2))
    scheduled = act({"action": "schedule", "at": at})
    assert scheduled["column"] == "scheduled" and scheduled["posting"]["status"] == "scheduled"
    assert scheduled["posting"]["at"] == at
    unscheduled = act({"action": "unschedule"})
    assert unscheduled["column"] == "unsorted" and unscheduled["posting"] is None
    posted = act({"action": "posted"})
    assert posted["column"] == "posted" and posted["posting"]["status"] == "posted"
    assert posted["posting"]["at"] == iso(T1) and posted["caption"] == edited["caption"]
    assert post(path, {"action": "post_now"}) == {
        "error": "Posting from the board is off in this beta. Copy the text and save the photos."}
    assert "error" in post(path, {"action": "schedule", "at": iso(T1 - timedelta(hours=1))})


@pytest.mark.parametrize("action, same, tools, gap", [
    # Two minutes later: FNATIC's moves the same way within six hours, naming nobody the card does not, join the
    # card before any key or model is asked (desk/tick.py _join_roster).
    ("parted ways", False, ["triage_posts"], timedelta(minutes=2)),
    # Seven hours later the keys and the same-story check decide.
    # The story's key is kind:DEPARTURE|veqaj|<day>, which the verdict alone also gives: caught before drafting.
    ("parting ways", False, ["triage_posts"], timedelta(hours=7)),
    # The story's key is roster_out|veqaj|<fortnight>. Before the draft only the verdict is known, so its key is
    # kind:DEPARTURE and misses. The same-story check (haiku, the cards that share Veqaj or FNATIC) catches it
    # before drafting...
    ("parted ways", True, ["triage_posts", "same_story"], timedelta(hours=7)),
    # ...and when it does not, the draft's own dedupe_keys do, one drafting call later.
    ("parted ways", False, ["triage_posts", "same_story", "draft_story"], timedelta(hours=7)),
])
def test_same_story_from_another_desk_joins_the_card(net, desk, action, same, tools, gap):
    """Round 2: the same story from another source makes no second card. Its post joins the card's sources."""
    net.action = action
    draft_id = first_tick(desk)
    key = get_draft(desk, draft_id)["eventKey"]
    assert key.startswith("roster_out|veqaj|" if action == "parted ways" else "kind:DEPARTURE|veqaj|"), key
    net.same = draft_id if same else 0
    lion = next(t for t in fixture("x_search_page.json")["tweets"] if t["author"]["userName"] == "LionEsportsGG")
    net.clock.advance(minutes=gap.total_seconds() / 60)
    net.tweets.append(tweet(lion, "2098063333333333333", "[SOURCES] FNATIC are set to part ways with Veqaj",
                            net.clock() - timedelta(seconds=40)))
    calls = len(net.claude)
    s2 = run_tick(desk)
    assert (s2["fresh"], s2["drafted"], s2["duplicates"]) == (1, 0, 1), s2
    assert [tool for tool, _ in net.claude[calls:]] == tools
    if "same_story" in tools:
        asked = next(user for tool, user in net.claude[calls:] if tool == "same_story")
        assert [c["id"] for c in asked["cards"]] == [draft_id]
        assert asked["post"]["post"] == "[SOURCES] FNATIC are set to part ways with Veqaj"
    item = rows(desk, ITEMS)["x:2098063333333333333"]
    assert item["status"] == "duplicate" and item["draftId"] == draft_id
    assert item["reason"].startswith(f"Joined #{draft_id}, the card for FNATIC" if gap < timedelta(hours=6)
                                     else f"Same story as #{draft_id}"), item["reason"]
    card = get_draft(desk, draft_id)
    assert [(s["who"], s["url"]) for s in card["sources"]] == [
        ("valohabercisi", f"https://x.com/valohabercisi/status/{LEAK_ID}"),
        ("LionEsportsGG", "https://x.com/LionEsportsGG/status/2098063333333333333")]
    feed = get("/board/feed")["drafts"]
    assert [d["id"] for d in feed if d["column"] == "unsorted"] == [draft_id]
    assert not [d for d in feed if d["column"] == "duplicate"]
    assert len([s for s in rows(desk, STORIES).values() if not s.get("alias")]) == 1


# ── the HTTP surface ─────────────────────────────────────────────────────────
def test_routes_and_the_mcp_handshake(net, desk, client):
    assert client.get("/healthz").status_code == 200 and client.get("/healthz").text == "ok"
    assert client.post("/tick").status_code == 401
    assert client.post("/tick", headers={"x-desk-key": "nope"}).status_code == 401
    ran = client.post("/tick", headers={"x-desk-key": ENV["INGEST_TOKEN"]})
    assert ran.status_code == 200 and ran.json()["ok"] is True and ran.json()["drafted"] == 1

    url = f"/mcp/{engine_app.TOKEN}"
    init = client.post(url, headers=MCP_HEADERS, json={
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                   "clientInfo": {"name": "claude-ai", "version": "0.1.0"}}})
    assert init.status_code == 200 and init.headers["content-type"].startswith("application/json")
    result = init.json()["result"]
    assert result["serverInfo"]["name"] == "VAL Desk" and "tools" in result["capabilities"]
    assert "mcp-session-id" not in {k.lower() for k in init.headers}          # stateless, like desk-links
    version = {**MCP_HEADERS, "mcp-protocol-version": result["protocolVersion"]}
    assert client.post(url, headers=version, json={"jsonrpc": "2.0", "method": "notifications/initialized"}
                       ).status_code == 202
    listed = client.post(url, headers=version, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    tools = {t["name"]: t for t in listed.json()["result"]["tools"]}
    assert set(tools) == {"board_get", "board_post", "board_image"}
    assert tools["board_get"]["inputSchema"]["required"] == ["path"]
    assert tools["board_get"]["annotations"]["readOnlyHint"] is True
    assert tools["board_post"]["annotations"]["readOnlyHint"] is False
    assert client.post(f"/mcp/{'x' * 32}", headers=MCP_HEADERS, json={"jsonrpc": "2.0", "id": 3,
                                                                      "method": "tools/list"}).status_code == 404


# ── the built artifact ───────────────────────────────────────────────────────
def test_the_artifact_calls_only_the_desk_tools_on_paths_the_desk_has(net, desk):
    if not ARTIFACT.is_file():
        pytest.skip("artifact/index.html is not built")
    html = ARTIFACT.read_text(encoding="utf-8")
    assert re.search(r"=`VAL Desk`|=\"VAL Desk\"|='VAL Desk'", html), "the connector name changed"
    assert set(re.findall(r"\bboard_[a-z]+\b", html)) == {"board_get", "board_post", "board_image"}
    assert "workers.dev" not in html and "pf-aleksa" not in html
    first_tick(desk)
    draft_id = next(int(k) for k, d in rows(desk, DRAFTS).items() if d["column"] == "unsorted")
    samples = {"e": str(draft_id), "t": "1", "e.id": str(draft_id), "s": "Veqaj", "e.key": "stage-1",
               "e.name": "FNATIC"}
    paths = set()
    for raw in re.findall(r"`(/board/[^`]*)`", html):
        path = re.sub(r"\$\{(?:encodeURIComponent\()?([\w.]+)\)?\}", lambda m: samples.get(m.group(1), "1"), raw)
        paths.add(path.split("$")[0].rstrip("/"))
    assert {"/board/feed", "/board/health", f"/board/draft/{draft_id}", "/board/compose"} <= paths
    assert "Unknown path" in tool_json(engine_app.board_get("/board/nope", {}))["error"]
    assert "Unknown image path" in image("/board/nope/1")["reason"]
    images = {p for p in paths if p.startswith(("/board/img/", "/board/lib/stock/", "/board/lib/logo/",
                                                 "/board/lib/plate/"))
              or re.fullmatch(r"/board/lib/player/[^/]+/\d+", p)}
    assert f"/board/img/{draft_id}/1" in images and len(images) >= 5
    for path in sorted(images):                         # what board_image is asked for
        got = image(path)
        assert isinstance(got, tuple) or "Unknown image path" not in got["reason"], (path, got)
    for path in sorted(paths - images - {"/board/img"}):  # "/board/img/" is the image client's prefix test
        got = tool_json(engine_app.board_get(path, {}))
        if "Unknown path" in str(got.get("error", "")):
            got = tool_json(engine_app.board_post(path, {}))
        assert "Unknown path" not in str(got.get("error", "")), (path, got)
