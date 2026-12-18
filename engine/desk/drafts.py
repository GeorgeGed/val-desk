"""Drafts as stored, drafts as the board reads them (BOARD-CONTRACT §2), photo slots and stories.

Stored draft (collection drafts, id = str(int id)): every board field, camelCase, except that
`score100` (0-100) replaces `score` and `imgV` is an int; plus the desk's own fields:
    lane          the board tab: news | quote | clips (news drafts were x | rss | manual | lead in beta 1)
    via           how a draft came in: x | rss | manual | lead (clip drafts: x)
    photoPeople   news drafts: background people the photo job may use (newslane.photo_plan)
    itemKey, sourceKey, eventKind, certainty, subjects, eventKey, duplicateOf, followupOf
    edited, moved George changed the text / the column (quote ingest never overwrites those)
    cardId, cardHash, quoteFull       quote drafts
    photos        {"1": slot | None, "2": slot | None}
    needsPhotos   a slot waits for bytes from the Mac helper (the /photos/jobs query)
    rejected      Flickr ids / urls the Mac helper refused for this draft
    pending       {"alts": bool, "redraw": bool, "newphoto": [slots]}
    skipReason    why the desk itself moved it to skipped (contract 2: "Older than 24 h: ...")
    hasVideo, video, clip   clip drafts (desk/clips.py): the mp4 in GCS and where the clip came from
Big things live beside it in draftx/<id>: {copy, item, verdict, candidates, photoNotes}.

Slot: {src, url, thumb, flickrId, key, owner, shoot, subject, title, event, v,
       has: {full, thumb}, keys: {full, thumb}, prev: {full, thumb} | None}
`v` is the draft's imgV when the slot got this photo; GCS keys carry it. `prev` keeps the last
served bytes on screen until the new photo's bytes arrive.
"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Callable

from . import photoinfo
from .context import Desk
from .store import COUNTERS, DRAFTS, STORIES
from .util import iso
from .videos import video_meta

DRAFTX = "draftx"
COLUMNS = ("unsorted", "scheduled", "posted", "held", "duplicate", "skipped")
PHOTO_WAIT = "Photo on its way"     # never sent since round 3 (ROUND3 contract 2): kept for old imports
GENERIC_MARKET = ("Trade on everything VALORANT: polymarket.com/esports/valorant", "https://polymarket.com/esports/valorant")

BOARD_KEYS = ("id", "storyId", "rev", "kind", "status", "column", "inWorkSince", "category", "rumor", "score",
              "label", "format", "top", "strip", "headline", "title", "caption", "captionAlts", "quoteMode",
              "quoteTrimmable", "sourceReply", "marketLine", "marketTitle", "marketUrl", "marketSlug", "include",
              "holdReason", "photoSubject", "secondSubject", "expiresWith", "expiresAt", "sources", "createdAt",
              "sourcePostedAt", "detectedAt", "posting", "hasImages", "hasVideo", "imgV", "imgMsg", "expected",
              "typicalViews", "auto", "tier2", "skipReason")
# Optional board keys (BOARD-CONTRACT §2, typed with "?") dropped from feed rows while at their default.
LEAN_DROP = {"marketSlug": "", "expiresWith": "", "expiresAt": None, "hasVideo": False, "imgMsg": "",
             "expected": None, "typicalViews": None, "auto": None, "tier2": None, "skipReason": ""}


# ── building ──────────────────────────────────────────────────────────────────
def board_score(score100: Any) -> int:
    try:
        s = float(score100)
    except (TypeError, ValueError):
        return 0
    return max(0, min(10, int(math.floor(s / 10.0 + 0.5))))


def market_title(line: str) -> str:
    """'Predict roster moves: polymarket.com/...' -> 'Polymarket: Predict roster moves' (the board shows the part after ': ')."""
    head = (line or "").split(":", 1)[0].strip()
    return f"Polymarket: {head}" if head else ""


def new_draft(*, draft_id: int, story_id: int, now: datetime, lane: str, column: str = "unsorted",
              **fields: Any) -> dict:
    doc = {
        "id": int(draft_id), "storyId": int(story_id), "rev": 1, "kind": "new", "status": "", "column": column,
        "inWorkSince": None, "category": "other", "rumor": False, "score100": 0, "label": "", "format": "two_image",
        "top": "", "strip": "", "headline": "", "title": "", "caption": "", "captionAlts": [], "quoteMode": "",
        "quoteTrimmable": False, "sourceReply": "", "marketLine": "", "marketTitle": "", "marketUrl": "",
        "marketSlug": "", "holdReason": "", "photoSubject": "", "secondSubject": "", "expiresWith": "",
        "expiresAt": None, "sources": [], "createdAt": iso(now), "updatedAt": iso(now), "sourcePostedAt": None,
        "detectedAt": None, "posting": None, "imgV": 1, "imgMsg": "", "photos": {"1": None, "2": None},
        "needsPhotos": False, "rejected": [], "pending": {}, "lane": lane, "itemKey": "", "sourceKey": "",
        "eventKind": "", "certainty": "", "subjects": [], "eventKey": "", "duplicateOf": None, "followupOf": None,
        "edited": False, "moved": False,
    }
    doc.update(fields)
    doc["captionAlts"] = [a for a in (doc.get("captionAlts") or []) if isinstance(a, str) and a.strip()][:2]
    doc["sources"] = [s for s in (doc.get("sources") or []) if isinstance(s, dict)]
    doc["needsPhotos"] = needs_photos(doc)
    return doc


def source_entry(who: str, lane: str, url: str = "", aggregator: bool = False) -> dict:
    return {"who": str(who or ""), "lane": str(lane or ""), "url": str(url or ""), "aggregator": bool(aggregator)}


# ── photo slots ───────────────────────────────────────────────────────────────
def slot_from_choice(choice: dict | None, v: int, src: str | None = None) -> dict | None:
    if not choice or not (choice.get("url") or choice.get("thumb")):
        return None
    return {
        "src": src or str(choice.get("src") or "flickr"),
        "url": str(choice.get("url") or choice.get("thumb") or ""),
        "thumb": str(choice.get("thumb") or ""),
        "flickrId": str(choice.get("flickr_id") or ""),
        "key": str(choice.get("key") or ""),
        "owner": str(choice.get("owner") or ""),
        "shoot": str(choice.get("shoot") or ""),
        "subject": str(choice.get("subject") or ""),
        "title": str(choice.get("title") or ""),
        "event": str(choice.get("event") or ""),
        "cardType": str(choice.get("card_type") or ""),     # "" | group | stage: the Mac helper's crop mode
        "v": int(v),
        "has": {"full": False, "thumb": False},
        "keys": {"full": "", "thumb": ""},
        "prev": None,
    }


def slot_with_bytes(src: str, v: int, full_key: str, thumb_key: str | None = None, **meta: Any) -> dict:
    slot = {"src": src, "url": "", "thumb": "", "flickrId": "", "key": "", "owner": "", "shoot": "", "subject": "",
            "title": "", "event": "", "cardType": "", "v": int(v), "prev": None,
            "has": {"full": True, "thumb": True}, "keys": {"full": full_key, "thumb": thumb_key or full_key}}
    slot.update({k: str(v_) for k, v_ in meta.items() if v_ is not None})
    return slot


def served_key(slot: dict | None, kind: str = "full") -> str | None:
    """The GCS key to serve for this slot now: the current photo's bytes, else the last photo's."""
    if not slot:
        return None
    other = "thumb" if kind == "full" else "full"
    has = slot.get("has") or {}
    keys = slot.get("keys") or {}
    for k in (kind, other):
        if has.get(k) and keys.get(k):
            return keys[k]
    prev = slot.get("prev") or {}
    for k in (kind, other):
        if prev.get(k):
            return prev[k]
    return None


def slot_wants(slot: dict | None) -> list[str]:
    """What the Mac helper still has to send for this slot."""
    if not slot or not slot.get("url"):
        return []
    has = slot.get("has") or {}
    return [k for k in ("full", "thumb") if not has.get(k)]


def needs_photos(doc: dict) -> bool:
    return any(slot_wants((doc.get("photos") or {}).get(s)) for s in ("1", "2"))


def has_images(doc: dict) -> bool:
    return served_key((doc.get("photos") or {}).get("1")) is not None


def img_msg(doc: dict) -> str:
    """The card's photo note. Never "Photo on its way" (ROUND3 contract 2): a slot whose photo is still downloading
    shows a stand-in, and the page shows a quiet placeholder and the photo options when even that is missing."""
    return str(doc.get("imgMsg") or "")


def replace_slot(doc: dict, slot_no: str, new_slot: dict | None) -> dict:
    """Put a new photo in a slot: imgV goes up, the old bytes stay on screen until the new ones land."""
    photos = dict(doc.get("photos") or {})
    old = photos.get(slot_no)
    if new_slot is not None:
        prev_full, prev_thumb = served_key(old, "full"), served_key(old, "thumb")
        if not (new_slot.get("has") or {}).get("full") and (prev_full or prev_thumb):
            new_slot = {**new_slot, "prev": {"full": prev_full or prev_thumb, "thumb": prev_thumb or prev_full},
                        "prevInfo": photoinfo.info(old), "prevKey": photoinfo.shown_key(old)}
    photos[slot_no] = new_slot
    doc["photos"] = photos
    doc["imgV"] = int(doc.get("imgV") or 0) + 1
    doc["needsPhotos"] = needs_photos(doc)
    return doc


def photo_ids(doc: dict) -> set[str]:
    out = set()
    for s in ("1", "2"):
        slot = (doc.get("photos") or {}).get(s) or {}
        for k in ("flickrId", "url", "key"):
            if slot.get(k):
                out.add(str(slot[k]))
    return out


def choice_id(choice: dict) -> str:
    return str(choice.get("flickr_id") or choice.get("key") or choice.get("url") or "")


# ── the board's view ──────────────────────────────────────────────────────────
def include_for(doc: dict, settings: dict) -> dict:
    inc = doc.get("include") if isinstance(doc.get("include"), dict) else {}
    source = inc.get("source")
    market = inc.get("market")
    out = {
        "source": bool(source) if isinstance(source, bool) else bool((doc.get("sourceReply") or "").strip()),
        "market": bool(market) if isinstance(market, bool) else bool((doc.get("marketLine") or "").strip()),
    }
    if settings.get("linksOff"):
        out["market"] = False
    return out


def board_draft(doc: dict, settings: dict | None = None, lean: bool = False) -> dict:
    settings = settings or {}
    d = {k: doc.get(k) for k in BOARD_KEYS if k in doc}
    d["id"] = int(doc.get("id") or 0)
    d["storyId"] = int(doc.get("storyId") or d["id"])
    d["rev"] = max(1, int(doc.get("rev") or 1))
    d["kind"] = doc.get("kind") if doc.get("kind") in ("new", "update", "edit") else "new"
    d["column"] = doc.get("column") if doc.get("column") in COLUMNS else "unsorted"
    d["score"] = board_score(doc.get("score100"))
    for key in ("status", "category", "label", "format", "top", "strip", "headline", "title", "caption", "quoteMode",
                "sourceReply", "marketLine", "marketTitle", "marketUrl", "marketSlug", "holdReason", "photoSubject",
                "secondSubject", "expiresWith", "skipReason"):
        d[key] = str(doc.get(key) or "") if key != "format" else str(doc.get(key) or "two_image")
    d["rumor"] = bool(doc.get("rumor"))
    d["quoteTrimmable"] = bool(doc.get("quoteTrimmable"))
    d["captionAlts"] = [a for a in (doc.get("captionAlts") or []) if isinstance(a, str)]
    d["sources"] = [{"who": str(s.get("who") or ""), "lane": str(s.get("lane") or ""), "url": str(s.get("url") or ""),
                     "aggregator": bool(s.get("aggregator"))} for s in (doc.get("sources") or []) if isinstance(s, dict)]
    d["include"] = include_for(doc, settings)
    for key in ("inWorkSince", "expiresAt", "sourcePostedAt", "detectedAt", "posting", "expected", "typicalViews",
                "auto", "tier2"):
        d[key] = doc.get(key)
    d["createdAt"] = str(doc.get("createdAt") or "")
    d["hasImages"] = has_images(doc)
    d["hasVideo"] = bool(doc.get("hasVideo"))              # clip drafts (desk/clips.py)
    if d["hasVideo"]:
        d["video"] = video_meta(doc)
    d.update(clip_counts(doc))                              # clip drafts: views, likes, reposts (ROUND2 contract 3)
    d["imgV"] = str(int(doc.get("imgV") or 1))
    d["imgMsg"] = img_msg(doc)
    d["photoInfo"] = photoinfo.board(doc)                  # ROUND3 contract 1: what each slot shows
    d.update(page_fields(doc))                              # lane: the page tab (clips for clip drafts)
    if lean:
        for key, default in LEAN_DROP.items():
            if d.get(key) == default:
                d.pop(key, None)
    return d


def _count(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return max(0, n)


def clip_counts(doc: dict) -> dict:
    """A clip draft's views, likes and reposts as the page reads them (docs/lanes/ROUND2.md contract 3):
    {views, likes, reposts, viewsAt, viewsPerHour?}, from the last views refresh (desk/clips.py refresh). A clip
    drafted before views were refreshed (round 1) shows the counts its post had when it was found, as of then.
    Anything else: {} (the page hides the count)."""
    if desk_lane(doc) != "clips":
        return {}
    views = _count(doc.get("views"))
    if views is not None and doc.get("viewsAt"):
        out: dict[str, Any] = {"views": views, "likes": _count(doc.get("likes")) or 0,
                               "reposts": _count(doc.get("reposts")) or 0, "viewsAt": str(doc["viewsAt"])}
        rate = doc.get("viewsPerHour")
        if isinstance(rate, (int, float)) and not isinstance(rate, bool):
            out["viewsPerHour"] = round(float(rate), 1)
        return out
    clip = doc.get("clip") if isinstance(doc.get("clip"), dict) else {}
    views = _count(clip.get("views"))
    when = doc.get("detectedAt") or doc.get("createdAt")
    if views is None or not when:
        return {}
    return {"views": views, "likes": _count(clip.get("likes")) or 0, "reposts": _count(clip.get("reposts")) or 0,
            "viewsAt": str(when)}


# ── the desk page's tabs and marks (docs/lanes/page.md) ───────────────────────
DESK_LANES = ("news", "results", "stats", "clips", "quotes")
_LANE_ALIASES = {"quote": "quotes", "result": "results", "stat": "stats", "clip": "clips"}


def lane_name(value: Any) -> str:
    """One of DESK_LANES from a stored or asked-for lane (quote, result, stat, clip allowed), else ""."""
    raw = str(value or "").strip().lower()
    return raw if raw in DESK_LANES else _LANE_ALIASES.get(raw, "")


def desk_lane(doc: dict) -> str:
    """The page tab a draft belongs in: news | results | stats | clips | quotes.

    The data lanes write it into the stored `lane`. Older drafts keep their source lane there
    (x | rss | manual | lead | quote), so they are read from `category`, video and format instead."""
    named = lane_name(doc.get("lane"))
    if named:
        return named
    category = str(doc.get("category") or "").strip().lower()
    if doc.get("hasVideo") or category in ("clip", "clips"):
        return "clips"
    if category in ("result", "results", "schedule") or doc.get("format") == "result":
        return "results"
    if category in ("stat", "stats", "meme"):
        return "stats"
    if category == "quote":
        return "quotes"
    return "news"


def page_fields(doc: dict) -> dict:
    """`lane` on every draft, plus the page's marks while they are set (copied, link)."""
    out: dict[str, Any] = {"lane": desk_lane(doc)}
    for key in ("copiedAt", "linkLine", "linkAt"):
        if doc.get(key):
            out[key] = str(doc[key])
    # ROUND3 contract 6: the "via RocketBullets" chip. viaAccount on relayed quotes and on news read from an
    # aggregator's retweet; via only as "xquote" (news drafts' via "x" / "lead" never show a chip).
    if str(doc.get("viaAccount") or "").strip("@ "):
        out["viaAccount"] = str(doc["viaAccount"]).strip()[:60]
    if str(doc.get("via") or "") == "xquote":
        out["via"] = "xquote"
    return out


# ── storage ───────────────────────────────────────────────────────────────────
def bump_feed(desk: Desk) -> None:
    try:
        desk.store.incr(COUNTERS, "feed", "n", 1)
    except Exception:  # noqa: BLE001 - the feed cache also expires on its own
        pass


def get_draft(desk: Desk, draft_id: int | str) -> dict | None:
    try:
        return desk.store.get(DRAFTS, str(int(draft_id)))
    except (TypeError, ValueError):
        return None


def put_draft(desk: Desk, doc: dict, extras: dict | None = None) -> dict:
    doc["updatedAt"] = iso(desk.now())
    doc["needsPhotos"] = needs_photos(doc)
    if extras is not None:
        desk.store.set(DRAFTX, str(doc["id"]), extras)
    desk.store.set(DRAFTS, str(doc["id"]), doc)
    bump_feed(desk)
    return doc


def mutate_draft(desk: Desk, draft_id: int | str, fn: Callable[[dict], dict | None]) -> dict | None:
    """Read-modify-write one draft in a transaction. fn returns the new doc, or None to leave it."""
    stamp = iso(desk.now())
    changed = {"yes": False}

    def wrap(cur: dict | None) -> dict | None:
        if cur is None:
            return None
        new = fn(cur)
        if new is None:
            changed["yes"] = False
            return None
        new["updatedAt"] = stamp
        new["needsPhotos"] = needs_photos(new)
        changed["yes"] = True
        return new

    doc = desk.store.mutate(DRAFTS, str(int(draft_id)), wrap)
    if changed["yes"]:
        bump_feed(desk)
    return doc


def get_extras(desk: Desk, draft_id: int | str) -> dict:
    return desk.store.get(DRAFTX, str(int(draft_id))) or {}


def set_extras(desk: Desk, draft_id: int | str, patch: dict) -> None:
    desk.store.mutate(DRAFTX, str(int(draft_id)), lambda cur: {**(cur or {}), **patch})


def new_ids(desk: Desk) -> tuple[int, int]:
    return desk.store.next_id("draft"), desk.store.next_id("story")


# ── stories (dedupe) ──────────────────────────────────────────────────────────
def put_story(desk: Desk, *, story_id: int, draft_id: int, event_key: str, certainty: str, live: bool,
              title: str, news_kind: str, now: datetime, team: str = "") -> None:
    """team: the event's team as written (NEWS-PORT §7 dedupeDecision compares clubs with it)."""
    desk.store.set(STORIES, str(story_id), {
        "storyId": int(story_id), "draftId": int(draft_id), "eventKey": event_key or "", "certainty": certainty or "",
        "live": bool(live), "title": title or "", "kind": news_kind or "", "team": team or "", "createdAt": iso(now)})


def find_stories(desk: Desk, keys: list[str]) -> list[dict]:
    """Live stories holding any of these event keys, oldest first (keys carry their bucket, so no time limit)."""
    keys = [k for k in dict.fromkeys(keys or []) if isinstance(k, str) and k]
    if not keys:
        return []
    rows = [r for r in desk.store.query(STORIES, [("eventKey", "in", keys)]) if r.get("live")]
    rows.sort(key=lambda r: (str(r.get("createdAt") or ""), int(r.get("storyId") or 0)))
    return rows


def find_story(desk: Desk, keys: list[str]) -> dict | None:
    rows = find_stories(desk, keys)
    return rows[0] if rows else None
