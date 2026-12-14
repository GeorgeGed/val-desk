"""Photos lane hooks (OWNER: photos lane, 13 Dec 2026): what the desk hands news.photos.pick_photos
beyond its original arguments, the visible-desk filter and the Liquipedia cache.

  background  the people a story names beyond its subjects: the copy's background_names and
              extra_names_with_flags, and the names a post lists one per line ("🞄 Surf", "⬆️ autumn 🇦🇺
              (from GE)"). Draft 182 listed Xipto's five players and still got two arena shots.
  text        title, headline, caption and post: what iconic moments are matched against.
  avoid       every photo already on the visible desk (drafts of the board's 3-day window, and every photo
              recorded in photo_uses over those days): never the same frame twice on George's desk.
  lp_lookup   a person's own VALORANT Liquipedia photo, cached in Firestore for 14 days (cache/lp-<handle>);
              a failed lookup is never cached.

One PhotoLane per tick: the desk is read once, every pick adds to it, so two drafts drafted in the same
tick never share a frame either. Keyword arguments are only passed when pick_photos accepts them, so a
test's stand-in with the old signature keeps working.
"""
from __future__ import annotations

import inspect
import re
from datetime import datetime, timedelta
from typing import Any, Callable

from news import lpphotos

from .context import Desk
from .store import CACHE, DRAFTS
from .util import iso, parse_iso

AVOID_DAYS = 3                 # desk/feed.py: the board shows drafts of the last 3 days
LP_CACHE_DAYS = lpphotos.CACHE_DAYS
RETRY_AFTER = timedelta(minutes=6)  # Flickr's pause after a 429 is five minutes (news/photos.py)
RETRY_MAX = 3                  # a draft's photos are picked again at most three times
RETRY_PER_TICK = 2             # and at most two drafts a tick
MAX_NAMES = 5
# One line of a list post: a handle, maybe a flag, maybe "(from GE)". Nothing else on the line.
_LIST_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{1,15}$")
_PAREN_TAIL = re.compile(r"\s*\((?:from|ex|to|formerly|via)\b[^)]*\)\s*$", re.I)
_NOT_NAMES = {"welcome", "congrats", "congratulations", "thanks", "thank", "roster", "lineup", "line-up", "coach",
              "coaches", "staff", "players", "player", "tbd", "tba", "gg", "ggs", "wp", "vct", "valorant", "stage",
              "day", "week", "kickoff", "masters", "champions", "finals", "final", "lcq", "sources", "breaking",
              "official", "update", "rumor", "rumour", "report", "news", "in", "out", "and", "the"}


def _ascii_words(text: str) -> str:
    """The line without emoji, flags and bullet glyphs."""
    return " ".join(re.sub(r"[^A-Za-z0-9_.\-()@'’ ]+", " ", text).split())


def names_in_text(text: Any) -> list[str]:
    """Handles a post lists one per line; none unless the post lists at least two."""
    found: list[str] = []
    for line in str(text or "").splitlines():
        clean = _PAREN_TAIL.sub("", _ascii_words(line)).strip(" .-")
        if not clean or clean.startswith("@") or not _LIST_TOKEN.match(clean):
            continue
        if not re.search(r"[A-Za-z]", clean) or clean.lower() in _NOT_NAMES or clean.isdigit():
            continue
        if clean.lower() not in [f.lower() for f in found]:
            found.append(clean)
    return found if len(found) >= 2 else []


def _strip_flag(name: Any) -> str:
    return " ".join(re.sub(r"[^\w.\-' ]+", " ", str(name or "")).split())


def _item(doc: dict, item: dict | None) -> dict:
    if isinstance(item, dict):
        return item
    return doc.get("item") if isinstance(doc.get("item"), dict) else {}


def story_names(doc: dict, copy: dict | None = None, item: dict | None = None) -> list[str]:
    """The people a story names beyond its subjects, best source first, at most five. `item` is the
    source post (draftx extras); a draft doc does not carry it."""
    copy = copy if isinstance(copy, dict) else {}
    event = copy.get("event") if isinstance(copy.get("event"), dict) else {}
    item = _item(doc, item)
    taken = set()
    for s in doc.get("subjects") or []:
        if isinstance(s, dict):
            taken |= {str(s.get(k) or "").strip().lower() for k in ("name", "handle", "team_code")}
    taken |= {str(doc.get(k) or "").strip().lower() for k in ("photoSubject", "secondSubject")}
    taken.discard("")
    out: list[str] = []
    pools = (list(event.get("background_names") or []), [_strip_flag(n) for n in event.get("extra_names_with_flags") or []],
             names_in_text(item.get("text")))
    for pool in pools:
        for name in pool:
            name = str(name or "").strip()
            if not name or len(name) > 24 or name.lower() in taken or name.lower() in [o.lower() for o in out]:
                continue
            out.append(name)
    return out[:MAX_NAMES]


def story_text(doc: dict, copy: dict | None = None, item: dict | None = None) -> str:
    item = _item(doc, item)
    parts = [doc.get("title"), doc.get("headline"), doc.get("caption"), str(item.get("text") or "")[:800]]
    return "\n".join(str(p) for p in parts if p)


def frame_ids(slot_or_choice: dict | None) -> set[str]:
    """Every id a photo is known by: Flickr id, URL, stock key."""
    c = slot_or_choice or {}
    out = {str(c.get(k) or "") for k in ("flickrId", "flickr_id", "url", "key")}
    out.discard("")
    return out


def visible_frames(desk: Desk, now: datetime, uses: list[dict] | None = None, days: int = AVOID_DAYS) -> set[str]:
    """Photos on the drafts of the board's window and photos recorded as used in it."""
    cutoff = iso(now - timedelta(days=days)) or ""
    seen: set[str] = set()
    try:
        for d in desk.store.query(DRAFTS, [("createdAt", ">=", cutoff)], fields=("id", "photos")):
            for slot in ((d.get("photos") or {}).get(s) for s in ("1", "2")):
                if isinstance(slot, dict):
                    seen |= frame_ids(slot)
    except Exception:  # noqa: BLE001 - the filter is a nicety; photo_uses still rotates
        pass
    for u in uses or []:
        if str(u.get("used_at") or "") >= cutoff and u.get("photo_key"):
            seen.add(str(u["photo_key"]))
    return seen


# ── a pick Flickr paused is made again ────────────────────────────────────────
def retry_fields(doc: dict, pick: dict | None, now: datetime) -> dict[str, Any]:
    """Draft fields after a pick: one Flickr paused (HTTP 429) is made again in six minutes, three times at most.
    A None value means the field goes."""
    n = int(doc.get("photoRetries") or 0)
    if isinstance(pick, dict) and pick.get("paused") and n < RETRY_MAX:
        return {"photoRetryAt": iso(now + RETRY_AFTER), "photoRetries": n + 1}
    return {"photoRetryAt": None}


def apply_fields(doc: dict, fields: dict[str, Any]) -> dict:
    for k, v in fields.items():
        if v is None:
            doc.pop(k, None)
        else:
            doc[k] = v
    return doc


def due_retries(desk: Desk, now: datetime, limit: int = RETRY_PER_TICK) -> list[str]:
    """Drafts whose photo pick Flickr paused and whose wait is over, oldest first (never posted ones)."""
    try:
        rows = desk.store.query(DRAFTS, [("photoRetryAt", "<=", iso(now))], fields=("id", "photoRetryAt", "column"))
    except Exception:  # noqa: BLE001 - a retry is a nicety; New photo still works
        return []
    rows = [r for r in rows if r.get("column") not in ("posted", "duplicate")]
    rows.sort(key=lambda r: str(r.get("photoRetryAt") or ""))
    return [str(r["_id"]) for r in rows[:limit]]


def upgrades(slot: dict | None, choice: dict | None) -> bool:
    """A pick made again replaces only what stood in for Flickr while it was paused: an empty slot, the arena,
    or a Liquipedia photo (by a Riot photo only), never with the arena. A Riot photo George or the first pick
    chose stays."""
    if not isinstance(choice, dict) or str(choice.get("card_type") or "") == "stage":
        return False
    if not isinstance(slot, dict) or not (slot.get("url") or slot.get("flickrId") or (slot.get("keys") or {}).get("full")):
        return True
    if str(slot.get("src") or "") == "stock" or str(slot.get("cardType") or "") == "stage":
        return True
    return str(slot.get("src") or "") == "liquipedia" and str(choice.get("src") or "flickr") == "flickr"


def accepted(fn: Callable[..., Any], kwargs: dict[str, Any]) -> dict[str, Any]:
    """The keyword arguments `fn` takes (all of them when it takes **kwargs)."""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return {}
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return dict(kwargs)
    return {k: v for k, v in kwargs.items() if k in params}


class PhotoLane:
    """Per tick: the visible desk (read once, then kept current) and the Liquipedia client and cache."""

    def __init__(self, desk: Desk, now: datetime, uses: list[dict] | None = None) -> None:
        self.desk = desk
        self.now = now
        self.uses = uses if uses is not None else []
        self._visible: set[str] | None = None
        self._lp: lpphotos.Liquipedia | None = None
        self._errors_seen = 0

    # ── the visible desk ─────────────────────────────────────────────────────
    def visible(self) -> set[str]:
        if self._visible is None:
            self._visible = visible_frames(self.desk, self.now, self.uses)
        return self._visible

    def shown(self, *choices: dict | None) -> None:
        """Photos just put on a card: no later pick in this tick may use them."""
        vis = self.visible()
        for c in choices:
            vis |= frame_ids(c)

    def note_use(self, row: dict | None) -> None:
        """A photo_uses row just written: rotation in this tick sees it too."""
        if isinstance(row, dict) and row.get("photo_key"):
            self.uses.append({k: row.get(k) for k in ("subject", "photo_key", "shoot", "lane", "used_at")})
            self.visible().add(str(row["photo_key"]))

    # ── Liquipedia ───────────────────────────────────────────────────────────
    def _cache_get(self, key: str) -> list[dict] | None:
        try:
            doc = self.desk.store.get(CACHE, f"lp-{key}") or {}
        except Exception:  # noqa: BLE001
            return None
        at = parse_iso(doc.get("at"))
        if not at or self.now - at > timedelta(days=LP_CACHE_DAYS) or not isinstance(doc.get("photos"), list):
            return None
        return [p for p in doc["photos"] if isinstance(p, dict)]

    def _cache_put(self, key: str, photos: list[dict]) -> None:
        try:
            self.desk.store.set(CACHE, f"lp-{key}", {"at": iso(self.now), "photos": photos[:4]})
        except Exception:  # noqa: BLE001 - an uncached answer is asked again next time
            pass

    def lp_lookup(self, people: list[dict], team: dict | None) -> list[dict]:
        if self._lp is None:
            self._lp = lpphotos.Liquipedia()
        return lpphotos.lookup_choices(people, team, client=self._lp, cache_get=self._cache_get,
                                       cache_put=self._cache_put)

    def errors(self) -> list[dict]:
        """Liquipedia failures not reported yet, as the tick's error rows."""
        if self._lp is None:
            return []
        new = self._lp.errors[self._errors_seen:]
        self._errors_seen = len(self._lp.errors)
        return [{"source": "liquipedia", "error": e} for e in new]

    # ── the call ─────────────────────────────────────────────────────────────
    def kwargs(self, fn: Callable[..., Any], doc: dict, copy: dict | None = None,
               item: dict | None = None) -> dict[str, Any]:
        return accepted(fn, {"background": story_names(doc, copy, item), "text": story_text(doc, copy, item),
                             "avoid": set(self.visible()), "lp_lookup": self.lp_lookup})
