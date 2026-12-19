"""Core tests: MemoryStore, memory images, and a fake news port (monkeypatched module functions)."""
from __future__ import annotations

import os

os.environ.setdefault("PATH_TOKEN", "test-path-token-0123456789abcdef")
os.environ.setdefault("INGEST_TOKEN", "test-ingest-token")

from collections import defaultdict
from datetime import datetime, timedelta, timezone

import pytest

import news.discovery
import news.draft
import news.eventkey
import news.lptransfers
import news.market
import news.photos
import news.prefilter
import news.reddit
import news.riotnews
import news.roster
import news.rss
import news.samestory
import news.triage
import news.vlrforum
import news.x
from desk import clips as desk_clips
from desk.context import Desk
from desk.drafts import new_draft, new_ids, put_draft
from desk.images import MemoryImages
from desk.store import MemoryStore
from desk.util import iso, parse_iso

JPEG = b"\xff\xd8\xff\xe0" + b"\x00\x10JFIF" + b"0" * 200
PNG = b"\x89PNG\r\n\x1a\n" + b"1" * 200
T0 = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
ENV = {"PATH_TOKEN": "test-path-token-0123456789abcdef", "INGEST_TOKEN": "test-ingest-token",
       "ANTHROPIC_API_KEY": "sk-ant-test-key-123456", "TWITTERAPI_KEY": "tw-test-key-123456",
       "FLICKR_KEY": "fl-test-key-123456", "BUCKET": "", "GOOGLE_CLOUD_PROJECT": ""}
STAGE = [{"key": "stage-1", "label": "Champions stage", "category": "event", "src": "stock",
          "url": "https://live.staticflickr.com/65535/900_k.jpg", "thumb": "https://live.staticflickr.com/65535/900_k.jpg",
          "flickr_id": "900"}]


class Clock:
    def __init__(self, t: datetime) -> None:
        self.t = t

    def __call__(self) -> datetime:
        return self.t

    def advance(self, **kw) -> None:
        self.t += timedelta(**kw)


def choice(n: int, subject: str = "Boaster") -> dict:
    row = {"src": "flickr", "url": f"https://live.staticflickr.com/65535/{n}_k.jpg",
           "thumb": f"https://live.staticflickr.com/65535/{n}_c.jpg", "flickr_id": str(n), "owner": "valorantesports",
           "shoot": f"valorantesports:2026-12-{n % 9 + 1:02d}", "title": f"{subject} {n}", "event": "Champions 2026",
           "subject": subject, "portrait": True, "frontal": True}
    if subject == "Boaster":    # Riot's caption, as the photo options' identity rule reads it (Boaster: M8 since 25 Nov)
        row["caption"] = f"Boaster of Gentle Mates is seen during VCT EMEA on December {n % 9 + 1}, 2026"
    return row


class FakeNews:
    """Stands in for engine/news while it is being written. Records every call."""

    def __init__(self) -> None:
        self.calls: dict[str, list] = defaultdict(list)
        self.x_items: list[dict] = []
        self.rss_items: list[dict] = []
        self.source_items: dict[str, list[dict]] = defaultdict(list)   # the round 2 sources, by kind
        self.verdicts: dict[str, dict] = {}
        self.fail: set[str] = set()
        self.usd = 0.01
        self.alts = ["Alt caption one", "Alt caption two"]
        self.account: list[dict] = []
        self.photo_n = 0
        self.no_photos = False
        self.copies: dict[str, dict] = {}     # item key -> fields merged into write_draft's copy
        self.same: dict[str, int | str] = {}  # item key -> the card id the same-story check names, or "first":
        #                                       the first card it is asked about (a loose match is asked first)
        self.clip_tweets: list[dict] = []    # what the Clips lane's X searches find (tests/core/test_clips.py)
        self.clip_files: dict[str, bytes] = {}
        self.clip_statuses: list[int] = []   # final answers (after news.x's own retries) before the 200s
        self.clip_views: dict[str, dict] = {}   # tweet id -> {views, likes, reposts} the views lookup answers
        self.lookup_statuses: list[int] = []    # failed answers of the views lookup before the 200s
        self.articles: dict[str, dict] = {}     # url -> what news.discovery.read_article finds there

    # the Clips lane's network (desk/clips.py): no X search finds a video unless a test adds one
    def clip_search(self, api_key, query, query_type, cursor=""):
        self.calls["clip_search"].append({"query": query, "type": query_type})
        self._boom("clip_search")
        if self.clip_statuses:
            status = self.clip_statuses.pop(0)
            return status, None, f"HTTP {status}"
        return 200, {"tweets": [dict(t) for t in self.clip_tweets], "has_next_page": False, "next_cursor": ""}, ""

    def clip_lookup(self, api_key, ids):
        """/twitter/tweets: the posts in clip_views (a test's current counts), else the ones the searches find."""
        self.calls["clip_lookup"].append(list(ids))
        assert len(ids) <= desk_clips.LOOKUP_BATCH
        if self.lookup_statuses:
            status = self.lookup_statuses.pop(0)
            return status, None, f"HTTP {status}"
        tweets = []
        found = {str(t.get("id")): t for t in self.clip_tweets}
        for tid in ids:
            if tid in self.clip_views:
                v = self.clip_views[tid]
                tweets.append({"id": tid, "viewCount": v.get("views", 0), "likeCount": v.get("likes", 0),
                               "retweetCount": v.get("reposts", 0)})
            elif tid in found:
                tweets.append(dict(found[tid]))
        return 200, {"tweets": tweets, "status": "success"}, ""

    def clip_bytes(self, url, max_bytes):
        self.calls["clip_bytes"].append(url)
        if url not in self.clip_files:
            raise desk_clips.ClipError("video.twimg.com answered HTTP 404")
        return self.clip_files[url]

    def item(self, n: int, text: str, author: str = "VALORANT", source_key: str = "x:VALORANT",
             posted_at: str = "2026-12-13T11:58:00.000Z") -> dict:
        return {"key": f"x:{n}", "lane": "x", "source_key": source_key, "author": author,
                "url": f"https://x.com/{author}/status/{n}", "text": text, "quoted": None, "media": [],
                "posted_at": posted_at, "is_reply": False, "is_retweet": False, "lang": "en"}

    def _boom(self, name: str) -> None:
        if name in self.fail:
            raise RuntimeError(f"{name} is down (key sk-ant-test-key-123456)")

    # x
    def collect_x(self, api_key, sources, *, full, now, cursors, timeout=20.0, lookback_s=None, aggregators=None,
                  budget_s=None):
        self.calls["collect_x"].append({"full": full, "sources": len(sources), "cursors": dict(cursors),
                                        "lookback_s": lookback_s, "aggregators": list(aggregators or []),
                                        "budget_s": budget_s})
        self._boom("collect_x")
        return {"items": list(self.x_items),
                "stats": [{"key": s["key"], "ok": True, "at": iso(now), "error": None, "items": 0} for s in sources[:2]],
                "spend": [{"purpose": "x", "usd": 0.00015, "n": 1}], "errors": [], "cursors": {"since": iso(now)}}

    def fetch_tweet(self, api_key, id_or_url):
        self.calls["fetch_tweet"].append(id_or_url)
        self._boom("fetch_tweet")
        n = int(str(id_or_url).rstrip("/").split("/")[-1].split("?")[0])
        return self.item(n, "Sentinels part ways with zekken", author="Sentinels", source_key="x:Sentinels"), [], []

    def account_posts(self, api_key, handle, *, hours, now):
        self.calls["account_posts"].append(handle)
        self._boom("account_posts")
        return list(self.account), [{"purpose": "x", "usd": 0.00015, "n": 1}], []

    # rss
    def collect_rss(self, sources, *, now, cursors, timeout=20.0):
        self.calls["collect_rss"].append(len(sources))
        return {"items": list(self.rss_items), "stats": [], "spend": [], "errors": [], "cursors": {"rss": "1"}}

    # the round 2 sources (news/vlrforum.py, reddit.py, riotnews.py, lptransfers.py): nothing unless a test adds it
    def _source(self, kind: str, sources) -> dict:
        self.calls[f"collect_{kind}"].append(len(sources))
        self._boom(f"collect_{kind}")
        return {"items": list(self.source_items[kind]), "stats": [], "spend": [], "errors": [], "cursors": {kind: "1"}}

    def collect_vlrforum(self, sources, *, now, cursors, timeout=20.0, max_threads=8, max_age_hours=24):
        return self._source("vlrforum", sources)

    def collect_reddit(self, sources, *, now, cursors, timeout=20.0, max_age_hours=26.0):
        return self._source("reddit", sources)

    def collect_riot(self, sources, *, now, cursors, timeout=25.0, max_age_hours=36):
        return self._source("riot", sources)

    def collect_lptransfers(self, sources, *, now, cursors, teams, people, timeout=25.0):
        return self._source("lptransfers", sources)

    # prefilter
    def read_article(self, url, get=None):
        """news.discovery's article read (round 3): offline unless a test sets articles[url]."""
        self.calls["read_article"].append(url)
        got = self.articles.get(url)
        return (dict(got), "") if got else (None, "offline in tests")

    def prefilter(self, item, *, now, blocked, source, max_age_hours=24.0):
        self.calls["prefilter"].append(item["key"])
        if "giveaway" in (item.get("text") or "").lower():
            return False, "giveaway post"
        return True, ""

    # triage
    def triage_items(self, api_key, items, *, idx, cfg, sources):
        self.calls["triage"].append([i["key"] for i in items])
        self._boom("triage")
        out = []
        for it in items:
            v = {"key": it["key"], "is_news": True, "reject_reason": "", "category": "roster", "kind": "SIGNING",
                 "certainty": "confirmed", "rumor": False, "score": 80,
                 "subjects": [{"kind": "person", "name": "Boaster", "handle": "Boaster"}], "reason": "fake"}
            v.update(self.verdicts.get(it["key"], {}))
            out.append(v)
        return out, [{"purpose": "triage", "usd": self.usd, "n": 1}], []

    # draft
    def write_draft(self, api_key, item, *, verdict, idx, cfg, source, note="", previous=None, related=None,
                    known_handles=None, now=None):
        self.calls["write_draft"].append({"key": item.get("key"), "note": note, "previous": previous,
                                          "known_handles": known_handles, "now": now, "focus": item.get("focus"),
                                          "text": item.get("text"), "people": item.get("people"),
                                          "official": cfg.get("official_accounts")})
        self._boom("write_draft")
        verdict = verdict or {}
        subjects = verdict.get("subjects") or [{"kind": "person", "name": "Boaster", "handle": "Boaster"}]
        text = item.get("text") or ""
        caption = "NEW 🚨: " + text.splitlines()[0] + (f" [{note}]" if note else "")
        copy = {"caption": caption, "caption_alts": [], "headline": "", "title": "Story: " + text[:40],
                "label": "OFFICIAL", "category": verdict.get("category") or "roster", "rumor": False,
                "score": verdict.get("score", 70), "kind": verdict.get("kind") or "SIGNING",
                "certainty": verdict.get("certainty") or "confirmed", "subjects": subjects,
                "photo_subject": subjects[0]["name"], "second_subject": "", "credits": [], "source_reply": "",
                "market_line": "", "event": {"action": "signs"}, "event_key": "", "checks": [],
                "hold_reason": "No flag for this player" if "HOLD" in text else ""}
        copy.update(self.copies.get(item.get("key") or "", {}))
        return copy, [{"purpose": "draft", "usd": self.usd, "n": 1}], []

    # same story (news/samestory.py): no match unless a test names one
    def same_story(self, api_key, item, *, verdict, cards, cfg):
        self.calls["same_story"].append({"key": item.get("key"), "cards": [c["id"] for c in cards]})
        self._boom("same_story")
        match = self.same.get(item.get("key") or "")
        if match == "first":
            match = cards[0]["id"] if cards else None
        return (match if match in {c["id"] for c in cards} else None), "fake", \
            [{"purpose": "same", "usd": self.usd, "n": 1}], []

    def write_alts(self, api_key, copy, item, *, idx, cfg):
        self.calls["write_alts"].append(copy.get("caption"))
        self._boom("write_alts")
        return list(self.alts), [{"purpose": "alts", "usd": self.usd, "n": 1}], []

    # eventkey
    @staticmethod
    def _parts(kind, subjects):
        # like news.eventkey: no subject at all gives an empty subject field
        subj = ((subjects or [{}])[0].get("handle") or (subjects or [{}])[0].get("name") or ("none" if subjects else "")).lower()
        topic = {"SIGNING": "roster_in", "DEPARTURE": "roster_out"}.get(kind, f"kind:{kind}")
        return topic, subj

    def dedupe_keys(self, kind, subjects, idx, *, now, **kw):
        self._boom("dedupe_keys")
        topic, subj = self._parts(kind, subjects)
        team = str(kw.get("team") or "").lower()
        keys = [f"{topic}|{subj}|7", f"{topic}|{subj}|6", f"{topic}|{subj}|7|c", f"{topic}|{subj}|6|c"]
        return keys + ([f"{topic}|{subj}|7|t:{team}"] if team else [])

    def event_key(self, kind, subjects, idx, *, now, **kw):
        topic, subj = self._parts(kind, subjects)
        return f"{topic}|{subj}|7"

    def dedupe_parts(self, kind, subjects, idx, *, now, certainty="", **kw):
        topic, subj = self._parts(kind, subjects)
        teams = [x.get("name") for x in subjects or [] if x.get("kind") == "team"]
        team = str(kw.get("team") or (teams[0] if teams else "")).lower()      # as the port's _slots does
        return {"topic": topic, "subject": subj, "bucket": 7, "team_names": [team] if team else [], "team_code": ""}

    def dedupe_decision(self, parts, candidates, *, certainty, now):
        """NEWS-PORT §7's dedupeDecision in miniature: other club -> new |t:, late confirmation -> update |c."""
        self.calls["dedupe_decision"].append([c["id"] for c in candidates])
        out = {"outcome": "new", "matched_id": None, "followup_of": None, "event_key": None}
        mine = parts.get("team_names") or []
        overlapping = [r for r in candidates if not mine or not r.get("team") or r["team"].lower() in mine]
        if not overlapping:
            return {**out, "event_key": f"{parts['topic']}|{parts['subject']}|7|t:{mine[0]}"}
        report = next((r for r in overlapping if r.get("certainty") != "confirmed"), None)
        already = any(str(r.get("event_key") or "").endswith("|c") for r in candidates)
        made = parse_iso(report.get("created_at")) if report else None
        if certainty == "confirmed" and report and not already and made and now - made >= timedelta(hours=6):
            return {**out, "outcome": "update", "followup_of": report["id"],
                    "event_key": f"{parts['topic']}|{parts['subject']}|7|c"}
        return {**out, "outcome": "duplicate", "matched_id": overlapping[0]["id"]}

    def is_follow_up(self, existing, *, certainty, now):
        made = parse_iso(existing.get("created_at"))
        return (certainty == "confirmed" and existing.get("certainty") != "confirmed" and made is not None
                and now - made >= timedelta(hours=6))

    # photos
    def pick_photos(self, api_key, *, subjects, primary, second, uses, now, idx, max_searches=12, item_key=""):
        self.calls["pick_photos"].append({"primary": primary, "uses": len(uses), "item_key": item_key})
        self._boom("pick_photos")
        if self.no_photos:
            return {"slot1": None, "slot2": None, "candidates": [], "notes": ["nothing on Flickr"]}, [], []
        base = 1000 + self.photo_n * 10
        self.photo_n += 1
        return ({"slot1": choice(base + 1, primary), "slot2": choice(base + 2, primary),
                 "candidates": [choice(base + 3, primary), choice(base + 4, primary)], "notes": []},
                [{"purpose": "flickr", "usd": 0.0, "n": 3}], [])

    def search_player_photos(self, api_key, name, idx, *, now, limit=40):
        self.calls["search_player_photos"].append(name)
        self._boom("search_player_photos")
        return [choice(2001, name), choice(2002, name)], [{"purpose": "flickr", "usd": 0.0, "n": 1}], []

    def photo_by_id(self, api_key, photo_id):
        self.calls["photo_by_id"].append(photo_id)
        return (choice(int(photo_id)) if str(photo_id).isdigit() else None), [], []

    # roster, market
    def build_roster_index(self, people, teams):
        return {"people": people, "teams": teams, "by_person": {}, "by_team": {}}

    def market_line(self, category, kind):
        if category == "roster":
            return "Predict roster moves: polymarket.com/esports/valorant/props", "polymarket.com/esports/valorant/props"
        return "Trade on everything VALORANT: polymarket.com/esports/valorant", "polymarket.com/esports/valorant"


@pytest.fixture
def fake(monkeypatch) -> FakeNews:
    f = FakeNews()
    for mod, names in ((news.x, ("collect_x", "fetch_tweet", "account_posts")), (news.rss, ("collect_rss",)),
                       (news.vlrforum, ("collect_vlrforum",)), (news.reddit, ("collect_reddit",)),
                       (news.riotnews, ("collect_riot",)), (news.lptransfers, ("collect_lptransfers",)),
                       (news.prefilter, ("prefilter",)), (news.triage, ("triage_items",)),
                       (news.discovery, ("read_article",)),
                       (news.draft, ("write_draft", "write_alts")), (news.samestory, ("same_story",)),
                       (news.eventkey, ("dedupe_keys", "event_key", "is_follow_up", "dedupe_parts",
                                        "dedupe_decision")),
                       (news.photos, ("pick_photos", "search_player_photos", "photo_by_id")),
                       (news.roster, ("build_roster_index",)), (news.market, ("market_line",))):
        for name in names:
            monkeypatch.setattr(mod, name, getattr(f, name))
    monkeypatch.setattr(news.photos, "STAGE_PHOTOS", [dict(p) for p in STAGE])
    monkeypatch.setattr(news.photos, "EVENT_PHOTOS", [])     # the tests own their stock list
    monkeypatch.setattr(desk_clips, "search", f.clip_search)
    monkeypatch.setattr(desk_clips, "fetch_bytes", f.clip_bytes)
    monkeypatch.setattr(desk_clips, "lookup_page", f.clip_lookup)
    monkeypatch.setattr(desk_clips, "_sleep", lambda s: f.calls["clip_sleep"].append(s))
    return f


LIQUIPEDIA_ASKED: list[str] = []          # what the suite would have sent to Liquipedia (never sent)


@pytest.fixture(autouse=True)
def no_liquipedia(monkeypatch):
    """No test reaches liquipedia.net: a Liquipedia client made without its own fetch (desk/lplogos.py's logo
    lookups, PhotoLane.lp_lookup) gets this refusal and goes on without the answer."""
    import news.lpphotos

    def refuse(url):
        LIQUIPEDIA_ASKED.append(str(url))
        raise RuntimeError("no network in tests")
    monkeypatch.setattr(news.lpphotos.Liquipedia, "_http", staticmethod(refuse))


@pytest.fixture
def clock() -> Clock:
    return Clock(T0)


@pytest.fixture
def env() -> dict:
    return dict(ENV)


@pytest.fixture
def desk(fake, env, clock) -> Desk:
    return Desk(MemoryStore(), MemoryImages(), env, clock=clock)


def make_draft(desk: Desk, **fields) -> dict:
    """A stored draft with defaults (unsorted news draft) and the given fields."""
    draft_id, story_id = new_ids(desk)
    base = {"title": "Fnatic sign Boaster", "caption": "NEW 🚨: Fnatic sign Boaster", "category": "roster",
            "score100": 70, "sources": [{"who": "FNATIC", "lane": "x", "url": "https://x.com/FNATIC/status/1",
                                         "aggregator": False}],
            "photoSubject": "Boaster", "subjects": [{"kind": "person", "name": "Boaster", "handle": "Boaster"}]}
    base.update(fields)
    lane = base.pop("lane", "x")
    column = base.pop("column", "unsorted")
    doc = new_draft(draft_id=draft_id, story_id=story_id, now=desk.now(), lane=lane, column=column, **base)
    extras = {"copy": {"caption": doc["caption"], "subjects": doc["subjects"]},
              "item": {"key": f"x:{draft_id}", "lane": "x", "text": doc["caption"], "author": "FNATIC",
                       "url": "https://x.com/FNATIC/status/1"},
              "verdict": {"kind": "SIGNING", "certainty": "confirmed", "subjects": doc["subjects"]},
              "candidates": [choice(3001), choice(3002)]}
    return put_draft(desk, doc, extras)
