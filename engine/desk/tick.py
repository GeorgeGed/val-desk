"""One tick, every 2 minutes from Cloud Scheduler (DESIGN "The tick", MODULES.md).

lock -> paused? -> queued board work (compose, redraw, alts, new photo) -> X (fast sweep every tick, full sweep
every ~5 min) + the other sources on their own clocks (RSS, VLR forums and Reddit ~5 min, Riot 15, Liquipedia
transfers 30) -> store new items -> prefilter -> triage (<=45, batches of 15, under the cap)
-> birthday cards once a day at 09:00 London
-> draft the best (<= maxDraftsPerTick): dedupe, write, dedupe again, photos, store
-> the Clips lane on its own 10-minute cadence (desk/clips.py)
-> spend, errors, lanes, tick row -> unlock

Queued board work runs before intake so George's composer and redraws are not stuck behind a
busy news minute. Every step is wrapped: a failing lane (NotImplementedError included) records an
error row and the tick goes on.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta
from typing import Any, Callable

from news import birthdays as news_birthdays
from news import copycheck as news_copycheck
from news import discovery as news_discovery
from news import draft as news_draft
from news import eventkey as news_eventkey
from news import lptransfers as news_lptransfers
from news import market as news_market
from news import photos as news_photos
from news import prefilter as news_prefilter
from news import reddit as news_reddit
from news import relay as news_relay
from news import riotnews as news_riot
from news import rss as news_rss
from news import samestory as news_samestory
from news import splits as news_splits
from news import triage as news_triage
from news import vlrforum as news_vlrforum
from news import x as news_x

from . import alternatives
from . import clips as desk_clips
from . import graphics
from . import newslane
from . import relayquotes
from . import photofetch
from . import results as results_lane
from . import stats as stats_lane
from .context import SOURCES_STATE, Desk
from .drafts import (GENERIC_MARKET, desk_lane, find_stories, get_draft, get_extras, market_title,
                     mutate_draft, new_draft, new_ids, put_draft, put_story, set_extras, source_entry)
from .ops import Meter, key_lane_notes, new_id, record_errors, set_lanes
from .photojobs import (assign, event_fallback, excluded_ids, lean_choice, log_gap, put_stand_ins, ready_slot,
                        card_region, recent_uses, record_use, same_shoot, second_stand_in, stand_ins)
from .photopick import PhotoLane, accepted, apply_fields, due_retries, frame_ids, retry_fields, upgrades
from .settings import desk_config
from .store import CURSORS, ERRORS, ITEMS, QUEUE, SOURCES, STORIES, TICKS, acquire_lock, release_lock
from .store import DRAFTS as DRAFTS_COLL
from .util import epoch_minute, first_line, iso, london_day, parse_iso

LOCK = "tick"
LOCK_TTL_S = 9 * 60
SOFT_DEADLINE_S = 240.0
TRIAGE_MAX = 45
TRIAGE_BATCH = 15
PENDING_MAX_AGE = timedelta(hours=6)
READY_MAX_AGE = timedelta(hours=12)
MAX_ATTEMPTS = 3
FULL_EVERY = timedelta(minutes=5)       # the X full sweep (setting xFullMinutes); the fast sweep runs every tick
# The other sources, each on its own clock: kind -> (minutes between reads, the settings switch that turns it off).
CLOCKS: dict[str, tuple[int, str]] = {
    "rss": (5, ""), "vlrforum": (5, "vlrForumOn"), "reddit": (5, "redditOn"), "riot": (15, "riotNewsOn"),
    "lptransfers": (30, "lpTransfersOn"),
}
SOURCE_MIN_LEFT_S = 60.0                # a due source waits for the next tick when less time than this is left
# The X sweep ends X_SWEEP_END_S after the tick starts, its settle included, so the steps after it fit the 2 min
# slot (18 Dec: 83 of 492 ticks ran over, most of them on twitterapi.io 503s). What it does not read keeps its
# watermarks for the next sweep (news/x.py collect_x); it gets X_SWEEP_MIN_S even after slow earlier steps.
X_SWEEP_END_S = 90.0
X_SWEEP_MIN_S = 25.0
PRUNE_EVERY = timedelta(hours=1)
OLD_SWEEP_EVERY = timedelta(minutes=30)
MAX_SOURCES = 8                    # a card lists at most this many sources, the first post first
ROSTER_WINDOW = timedelta(hours=6)  # one team's moves posted this close together are one card
ROSTER_LIVE = ("unsorted", "held", "scheduled", "posted")
ROSTER_REFRESH_MAX = 6             # rewrites of one card as later posts join it
STATE_DOC = "state"
CATEGORIES = {"roster", "official", "drama", "update", "other", "market", "quote", "result", "schedule", "stat",
              "stats", "meme", "clip"}
X_STATUS = re.compile(r"(?:https?://)?(?:www\.|mobile\.)?(?:x|twitter)\.com/\w{1,15}/status(?:es)?/\d+(?:\?[^\s)\]>,]*)?",
                      re.I)
MAX_ERROR_ROWS = 40
URL = re.compile(r"https?://\S+", re.I)


class CapReached(Exception):
    pass


def clock_due(now: datetime, last: datetime | None, minutes: float) -> bool:
    """Every `minutes` on a 2-minute tick. Due once that long has passed, or once the clock has entered a new
    `minutes`-long slot with at most one tick to spare: a 5-minute clock then runs 6 and 4 minutes apart, 5 on
    average, where "5 minutes have passed" alone would mean every 6."""
    if last is None:
        return True
    gap = now - last
    every = timedelta(minutes=minutes)
    if gap >= every:
        return True
    slot = max(60, int(minutes * 60))
    return gap >= every - timedelta(minutes=2) and int(now.timestamp()) // slot != int(last.timestamp()) // slot


# Story topics too broad to make two posts one story on their own (setting teamDayCheck): any report or statement
# about one team or person that day. Kinds that name the event (DEPARTURE, SIGNING...) are not in it.
LOOSE_TOPICS = ("kind:REPORT", "kind:STATEMENT")


def run_tick(desk: Desk, now: datetime | None = None, backfill_s: int = 0) -> dict:
    """One tick. backfill_s (up to 24 h) makes this tick a full sweep that reads X back that far."""
    now = now or desk.now()
    owner = new_id("tick-")
    if not acquire_lock(desk.store, LOCK, owner, LOCK_TTL_S, now.timestamp()):
        return {"ok": True, "busy": True, "note": "Another tick holds the lock."}
    tick = Tick(desk, now)
    tick.backfill_s = max(0, min(int(backfill_s or 0), 24 * 3600))
    try:
        tick.run()
    except Exception as exc:  # noqa: BLE001 - the tick always records itself
        tick.err("tick", exc)
    finally:
        try:
            tick.finish()
        finally:
            release_lock(desk.store, LOCK, owner)
    return tick.summary


class Tick:
    def __init__(self, desk: Desk, now: datetime) -> None:
        self.desk = desk
        self.store = desk.store
        self.now = now
        self.backfill_s = 0
        self.t0 = time.monotonic()
        self.lanes: dict[str, str] = {}
        self.errors: list[dict] = []
        self.settings = desk.settings()
        self.meter = Meter(desk, float(self.settings.get("capUsd") or 0), now)
        self.recs = desk.source_recs()
        self.by_key = {r["key"]: r for r in self.recs}
        self.idx: Any = None
        self._known: list[str] | None = None
        self._official: dict[str, dict] | None = None
        self._uses: list[dict] | None = None
        self._photo_lane: PhotoLane | None = None
        self.used_sources: dict[str, int] = {}
        self._same_asked: set[int] = set()       # cards the same-story check saw for the post being drafted
        self.step_ms: dict[str, int] = {}        # step name -> ms, for the ticks doc
        self.summary: dict[str, Any] = {
            "ok": True, "minute": epoch_minute(now), "paused": False, "full": False, "fetched": 0, "fresh": 0,
            "skipped": 0, "triaged": 0, "news": 0, "drafted": 0, "duplicates": 0, "held": 0, "leads": 0,
            "queue": 0, "errors": 0, "spentToday": 0.0, "ms": 0}

    # ── helpers ───────────────────────────────────────────────────────────
    def cfg(self) -> dict:
        return desk_config(self.settings, self.meter.spent, self.now)

    def time_left(self) -> float:
        return SOFT_DEADLINE_S - (time.monotonic() - self.t0)

    def err(self, source: str, exc_or_text: Any) -> str:
        text = self.desk.error_text(exc_or_text) if isinstance(exc_or_text, BaseException) else self.desk.scrub(exc_or_text)
        self.errors.append({"source": source, "error": text})
        return text

    def absorb(self, spend: Any, errors: Any) -> None:
        self.meter.add(spend or [])
        for e in errors or []:
            if isinstance(e, dict) and e.get("error"):
                self.errors.append({"source": str(e.get("source") or "news"), "error": self.desk.scrub(e["error"])})

    def check_cap(self) -> None:
        if self.meter.over():
            raise CapReached(f"Spend cap reached: ${self.meter.spent:.2f} of ${self.meter.cap:.2f} today.")

    def uses(self) -> list[dict]:
        if self._uses is None:
            self._uses = recent_uses(self.desk, self.now)
        return self._uses

    def photo_lane(self) -> PhotoLane:
        """The photos lane's per-tick state: the visible desk and Liquipedia (desk/photopick.py)."""
        if self._photo_lane is None:
            self._photo_lane = PhotoLane(self.desk, self.now, self.uses())
        return self._photo_lane

    def claude_key(self) -> str:
        return self.desk.key("ANTHROPIC_API_KEY")

    def known_handles(self) -> list[str]:
        """write_draft's quoted-account rule (NEWS-PORT §4 gate 18): enabled X sources, team and staff
        accounts, roster people's own handles (newslane.known_handles)."""
        if self._known is None:
            self._known = newslane.known_handles(self.recs, self.idx)
        return self._known

    def official_accounts(self) -> dict[str, dict]:
        """Accounts whose quoted post is the team's (or person's, or league's) own announcement: confirmed news."""
        if self._official is None:
            self._official = newslane.official_accounts(self.recs, self.idx)
        return self._official

    def news_cfg(self) -> dict:
        """cfg for the news port's calls: the settings plus the accounts that make a quoted post official."""
        return {**self.cfg(), "official_accounts": self.official_accounts()}

    def write(self, key: str, item: dict, **kw: Any) -> tuple[dict, list, list]:
        return news_draft.write_draft(key, item, idx=self.idx, cfg=self.news_cfg(), known_handles=self.known_handles(),
                                      now=self.now, **kw)

    # ── the run ───────────────────────────────────────────────────────────
    def run(self) -> None:
        if self.settings.get("paused"):
            self.summary["paused"] = True
            self.lanes["tick"] = "Paused: nothing fetched or written."
            return
        self.idx, problem = self.desk.roster_index()
        if problem:
            self.err("roster", problem)
        self.desk.sync_x_bill()                  # the day's X bill from every instance (cursors/xbill), before X reads
        self.step("queue", self.process_queue)
        self.step("results", self.results)
        self.step("stats", self.stats)
        self.step("intake", self.intake)
        self.step("birthdays", self.birthdays)
        self.step("triage", self.triage)
        self.step("drafts", self.draft_ready)
        self.step("photos", self.retry_photos)
        self.step("stale", self.sweep_old)
        self.step("cards", self.cards)
        self.step("clips", lambda: desk_clips.run(self))      # after the quick card redraws: it needs 75 s
        self.step("photofetch", self.photofetch)              # two photos on every card, bytes via the relay
        self.step("prune", self.prune)

    def step(self, name: str, fn: Callable[[], None]) -> None:
        started = time.monotonic()
        try:
            fn()
        except CapReached as exc:
            self.lanes[name] = str(exc)
        except Exception as exc:  # noqa: BLE001
            self.lanes[name] = f"Failed: {self.err(name, exc)}"
        finally:
            self.meter.flush()
            self.desk.sync_x_bill(force=False)   # what this step billed on X, kept for every instance
            self.step_ms[name] = int((time.monotonic() - started) * 1000)

    def finish(self) -> None:
        self.meter.flush()
        if self._photo_lane is not None:
            # Whatever the photo lane has not reported yet (a logo lookup in a tick's last job, the results lane's),
            # and the logo chain's note: a Liquipedia pause that skipped a lookup is never silent (photos11).
            try:
                self.absorb([], self._photo_lane.errors())
                note = self._photo_lane.logo_note()
            except Exception as exc:  # noqa: BLE001 - the tick still records itself
                self.err("photos", exc)
                note = ""
            if note:
                self.lanes["logos"] = note
        self.summary["errors"] = len(self.errors)
        self.summary["spentToday"] = round(self.meter.spent, 4)
        self.summary["ms"] = int((time.monotonic() - self.t0) * 1000)
        rows = self.errors[:MAX_ERROR_ROWS]
        if len(self.errors) > MAX_ERROR_ROWS:
            rows.append({"source": "tick", "error": f"and {len(self.errors) - MAX_ERROR_ROWS} more errors this tick"})
        record_errors(self.desk, rows, self.now)
        self._source_stats_used()
        s = self.summary
        if not s["paused"]:
            self.lanes.setdefault("tick", f"{'Full' if s['full'] else 'Fast'} sweep: {s['fresh']} new of {s['fetched']}, "
                                          f"{s['triaged']} judged, {s['drafted']} drafted.")
        set_lanes(self.desk, {**key_lane_notes(self.desk), **self.lanes}, self.now)
        self.store.set(TICKS, str(s["minute"]), {
            "minute": s["minute"], "at": iso(self.now), "ms": s["ms"], "fetched": s["fetched"], "fresh": s["fresh"],
            "triaged": s["triaged"], "drafted": s["drafted"], "errors": s["errors"], "paused": s["paused"],
            "full": s["full"], "queue": s["queue"],
            "errorSources": sorted({e["source"] for e in self.errors})[:10],
            # Each step's own time (analysis 18 Dec 2026: 83 of 492 ticks ran past 2 minutes, so the next one was
            # skipped, and the doc could not say which step took the time).
            "stepMs": {k: v for k, v in self.step_ms.items() if v >= 1000}})

    # ── results, stats and their cards (desk/results.py, desk/stats.py, desk/graphics.py) ──
    def photofetch(self) -> None:
        """Photos lane, round 2: empty slots get event frames; photo bytes come through the relay (desk/photofetch.py)."""
        self.lanes["photofetch"] = photofetch.run(self)

    def results(self) -> None:
        self.lanes["results"] = results_lane.run(self)

    def stats(self) -> None:
        self.lanes["stats"] = stats_lane.run(self)

    def cards(self) -> None:
        """Draw any result/stats card whose photo arrived without an upload (a picked or uploaded image,
        a stage photo already in the bucket) or whose words changed."""
        since = iso(self.now - timedelta(hours=6))
        drawn = 0
        for d in self.store.query(DRAFTS_COLL, [("updatedAt", ">", since)]):
            cards = d.get("cards") or {}
            if not cards or self.time_left() < 20:
                continue
            for slot_no in ("1", "2"):
                spec, slot = cards.get(slot_no), (d.get("photos") or {}).get(slot_no) or {}
                if not spec or not (slot.get("has") or {}).get("full"):
                    continue
                made = slot.get("card") or {}
                keys = slot.get("keys") or {}
                if made.get("v") == slot.get("v") and made.get("hash") == graphics.spec_hash(spec) \
                        and keys.get("full") == made.get("full") and keys.get("thumb") == made.get("thumb"):
                    continue
                note = graphics.compose_slot(self.desk, int(d["id"]), slot_no)
                if note:
                    self.err("cards", f"draft {d['id']} slot {slot_no}: {note}")
                else:
                    drawn += 1
        if drawn:
            self.lanes["cards"] = f"Drew {drawn} card{'s' if drawn != 1 else ''}."

    # ── queued board work ─────────────────────────────────────────────────
    def process_queue(self) -> None:
        entries = sorted(self.store.query(QUEUE, [("status", "==", "queued")]),
                         key=lambda e: str(e.get("createdAt") or ""))
        for e in entries:
            if self.time_left() < 45:
                self.lanes["queue"] = f"Out of time; {len(entries)} waiting."
                break
            kind = e.get("kind")
            handler = {"compose": self.do_compose, "redraw": self.do_redraw, "alts": self.do_alts,
                       "newphoto": self.do_newphoto, "repick": self.do_repick}.get(kind)
            try:
                if handler is None:
                    raise ValueError(f"unknown queue kind {kind}")
                handler(e)
                self._close(e, "done")
            except Exception as exc:  # noqa: BLE001 - CapReached included: tell George, don't keep him waiting
                text = str(exc) if isinstance(exc, CapReached) else self.err(f"queue:{kind}", exc)
                attempts = int(e.get("attempts") or 0) + 1
                if isinstance(exc, CapReached) or kind == "compose" or attempts >= 2:
                    self._close(e, "error", text)
                    self._give_up(e, text)
                else:
                    self.store.mutate(QUEUE, e["_id"], lambda cur: {**(cur or {}), "attempts": attempts})
            self.summary["queue"] += 1
        if entries and "queue" not in self.lanes:
            self.lanes["queue"] = f"{self.summary['queue']} board jobs done."

    def _close(self, e: dict, status: str, error: str = "") -> None:
        stamp = e.get("queuedAt")

        def fn(cur: dict | None) -> dict | None:
            if not cur or cur.get("queuedAt") != stamp:
                return None       # George queued it again meanwhile: leave the new request
            return {**cur, "status": status, "error": error, "doneAt": iso(self.now)}

        self.store.mutate(QUEUE, e["_id"], fn)

    def _give_up(self, e: dict, why: str) -> None:
        kind = e.get("kind")
        if kind == "compose":
            self._held_compose(e.get("text") or "", why)
            return
        draft_id = e.get("draftId")
        if not draft_id:
            return

        def fn(d: dict) -> dict:
            pend = dict(d.get("pending") or {})
            if kind == "newphoto":
                pend["newphoto"] = [s for s in pend.get("newphoto") or [] if s != e.get("slot")]
                d["imgMsg"] = f"Could not find another photo: {why}"[:200]
            else:
                pend[kind] = False
            d["pending"] = pend
            return d

        mutate_draft(self.desk, draft_id, fn)
        record_errors(self.desk, [{"source": f"draft {draft_id}", "error": f"{kind} not done: {why}"}], self.now)

    def _held_compose(self, text: str, why: str) -> None:
        draft_id, story_id = new_ids(self.desk)
        n = self.store.next_id("manual")
        item = self._manual_item(text, n)
        doc = new_draft(draft_id=draft_id, story_id=story_id, now=self.now, lane="manual", column="held",
                        title=first_line(text, 120), caption=text, holdReason=f"Could not write this post: {why}"[:400],
                        sources=[source_entry("George", "manual", item.get("url") or "")], detectedAt=iso(self.now),
                        itemKey=item["key"], category="other")
        put_draft(self.desk, doc, {"item": item})
        self.summary["held"] += 1

    def _manual_item(self, text: str, n: int) -> dict:
        links = [u for u in URL.findall(text) if not X_STATUS.match(u)]
        return {"key": f"manual:{n}", "lane": "manual", "source_key": None, "author": "George",
                "url": links[0] if links else "", "text": text, "quoted": None, "media": [], "posted_at": iso(self.now),
                "is_reply": False, "is_retweet": False, "lang": ""}

    def do_compose(self, e: dict) -> None:
        text = str(e.get("text") or "")
        key = self.claude_key()
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set.")
        m = X_STATUS.search(text)
        source = None
        note = ""
        if m:
            x_key = self.desk.x_key(self.settings)
            if not x_key:
                raise RuntimeError(f"X is off ({self.desk.x_key_name(self.settings)} is not set), so the post link "
                                   f"could not be read.")
            got, spend, errors = news_x.fetch_tweet(x_key, m.group(0))
            self.absorb(spend, errors)
            if not got:
                first = next((str(r.get("error")) for r in errors or [] if isinstance(r, dict)), "")
                raise RuntimeError("Could not read that post on X" + (f": {first}" if first else "."))
            item = dict(got)
            note = (text[:m.start()] + " " + text[m.end():]).strip()
            source = self.desk.source_for_handle(item.get("author") or "", self.recs)
        else:
            item = self._manual_item(text, self.store.next_id("manual"))
        self.check_cap()
        copy, spend, errors = self.write(key, item, verdict=None, source=source, note=note)
        self.absorb(spend, errors)
        sources = self._sources(item, copy, source) if item.get("lane") != "manual" else []
        sources.append(source_entry("George", "manual", item.get("url") or ""))
        if item.get("key") and not self.store.get(ITEMS, item["key"]):
            self.store.create(ITEMS, item["key"], {"key": item["key"], "lane": item.get("lane") or "manual",
                                                   "status": "composed", "detectedAt": iso(self.now), "item": item})
        self._store_draft(item, copy, None, lane="manual", sources=sources, follow=None,
                          detected=iso(self.now), dedupe=False)

    def do_redraw(self, e: dict) -> None:
        doc = get_draft(self.desk, e.get("draftId"))
        if not doc:
            return
        key = self.claude_key()
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set.")
        extras = get_extras(self.desk, doc["id"])
        item = extras.get("item") or self._manual_item(doc.get("caption") or doc.get("title") or "", 0)
        # A lead was never written: draft it fresh rather than "rewriting" the raw post.
        previous = {**extras["copy"], "caption": doc.get("caption") or ""} if extras.get("copy") else None
        source = self.by_key.get(doc.get("sourceKey") or "")
        self.check_cap()
        copy, spend, errors = self.write(key, item, verdict=extras.get("verdict"), source=source,
                                         note=str(e.get("note") or ""), previous=previous)
        self.absorb(spend, errors)
        copy = copy or {}
        fields = self._copy_fields(copy, extras.get("verdict") or {}, item)
        # Beta 1 never deduped a redraw, so a redrawn draft could turn into a story already on the board
        # (13 Dec: drafts 181 and 182, both Xipto Esports). The older draft stays; the other one moves to
        # the duplicate column, unless George already scheduled, posted or moved it.
        dup_of, demote = self._redraw_duplicate(doc, copy, fields, item)
        ek = "" if dup_of else self._restory(doc, copy, fields, item)

        def fn(d: dict) -> dict:
            d.update(fields)
            d["rev"] = int(d.get("rev") or 1) + 1
            if d.get("kind") == "new":
                d["kind"] = "edit"
            lead = d.get("via") == "lead" or d.get("lane") == "lead"
            if not fields.get("holdReason") and (d.get("column") == "held"
                                                  or (lead and d.get("column") == "skipped")):
                d["column"] = "unsorted"
            if lead:
                d["via"] = (item.get("lane") or "x") if d.get("via") == "lead" else d.get("via")
            d["lane"] = newslane.LANE
            if ek:
                d["eventKey"] = ek
            if dup_of:
                d["column"] = "duplicate"
                d["duplicateOf"] = int(dup_of["id"])
                d["holdReason"] = f"Same story as #{dup_of['id']}: {dup_of.get('title') or dup_of.get('headline') or ''}"[:400]
            d["edited"] = False
            d["pending"] = {**(d.get("pending") or {}), "redraw": False}
            return d

        new = mutate_draft(self.desk, doc["id"], fn)
        set_extras(self.desk, doc["id"], {"copy": copy, "item": item})
        if demote:
            why = f"Same story as #{doc['id']}: {fields.get('title') or fields.get('headline') or ''}"[:400]
            mutate_draft(self.desk, demote["id"], lambda d: {**d, "column": "duplicate", "duplicateOf": int(doc["id"]),
                                                             "holdReason": why})
            self.summary["duplicates"] += 1
        if new and not dup_of and not (new.get("photos") or {}).get("1"):
            self._photos_for(new, copy, item)

    def _redraw_duplicate(self, doc: dict, copy: dict, fields: dict,
                          item: dict | None = None) -> tuple[dict | None, dict | None]:
        """(the draft this one duplicates, or None; the draft to move to duplicate instead, or None)."""
        if fields.get("eventKind") in ("", "NONE") and not fields.get("subjects"):
            return None, None
        outcome, story, _ = self._dedupe(fields.get("eventKind") or "", fields.get("subjects") or [],
                                         fields.get("certainty") or "", copy, exclude=int(doc["id"]), item=item)
        if outcome != "duplicate" or not story:
            return None, None
        other = self._card(story)
        if not other or other.get("column") in ("duplicate", "skipped") or int(other["id"]) == int(doc["id"]):
            return None, None
        other_locked = other.get("column") in ("scheduled", "posted") or bool(other.get("moved"))
        mine_locked = doc.get("column") in ("scheduled", "posted") or bool(doc.get("moved"))
        if other_locked and mine_locked:
            return None, None                      # George kept both: leave them
        if not other_locked and self._yields(other) and not fields.get("holdReason"):
            return None, other                     # the other card is held; this version can be posted
        if other_locked or (not mine_locked and int(other["id"]) < int(doc["id"])):
            return other, None                     # this draft is the copy
        return None, other                         # the other draft is the copy

    def _restory(self, doc: dict, copy: dict, fields: dict, item: dict | None = None) -> str:
        """Point the draft's story at its new event key (the old key and the team-day keys stay as aliases)."""
        kind = fields.get("eventKind") or ""
        ek = str(copy.get("event_key") or "")
        if not ek and kind and kind not in ("NONE", "RESULT"):
            try:
                ek = news_eventkey.event_key(kind, self._key_subjects(fields.get("subjects") or []), self.idx,
                                             now=self.now, is_leak=bool((copy.get("event") or {}).get("is_leak")),
                                             **self._key_args(copy))
            except Exception as exc:  # noqa: BLE001
                self.err("dedupe", exc)
        if ek and not newslane.keyed([ek]):
            ek = ""
        story_id = int(doc.get("storyId") or doc["id"])
        old = str((self.store.get(STORIES, str(story_id)) or {}).get("eventKey") or doc.get("eventKey") or "")
        team = str((copy.get("event") or {}).get("team") or "")
        title = fields.get("title") or fields.get("headline") or doc.get("title") or ""
        try:
            if ek:
                put_story(self.desk, story_id=story_id, draft_id=int(doc["id"]), event_key=ek,
                          certainty=fields.get("certainty") or "", live=True, title=title, news_kind=kind,
                          now=self.now, team=team)
            aliases = newslane.alias_keys(kind, fields.get("subjects") or [], team, item, self.now, lookup=False,
                                          idx=self.idx)
            if old and old != ek and newslane.keyed([old]):
                aliases.append(old)
            newslane.put_aliases(self.desk, story_id=story_id, draft_id=int(doc["id"]), keys=aliases,
                                 certainty=fields.get("certainty") or "", title=title, news_kind=kind, now=self.now,
                                 team=team)
        except Exception as exc:  # noqa: BLE001 - the redraw itself still lands
            self.err("dedupe", exc)
        return ek

    def do_alts(self, e: dict) -> None:
        doc = get_draft(self.desk, e.get("draftId"))
        if not doc:
            return
        key = self.claude_key()
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set.")
        extras = get_extras(self.desk, doc["id"])
        copy = {**(extras.get("copy") or {}), "caption": doc.get("caption") or ""}
        item = extras.get("item") or self._manual_item(doc.get("caption") or "", 0)
        self.check_cap()
        alts, spend, errors = news_draft.write_alts(key, copy, item, idx=self.idx, cfg=self.cfg())
        self.absorb(spend, errors)
        caption = doc.get("caption") or ""
        clean = []
        for a in alts or []:
            if isinstance(a, str) and a.strip() and a != caption and a not in clean:
                clean.append(a)
        if not clean:
            raise RuntimeError("No other captions came back.")
        mutate_draft(self.desk, doc["id"], lambda d: {**d, "captionAlts": clean[:2],
                                                       "pending": {**(d.get("pending") or {}), "alts": False}})

    def do_newphoto(self, e: dict) -> None:
        doc = get_draft(self.desk, e.get("draftId"))
        if not doc:
            return
        slot = str(e.get("slot") or "1")
        per_slot = str((doc.get("slotSubjects") or {}).get(slot) or "")   # results/stats: one person per slot
        who = per_slot or (doc.get("secondSubject") if slot == "2" else "") or doc.get("photoSubject") or ""
        api_key = self.desk.key("FLICKR_KEY")
        if not api_key:
            raise RuntimeError("FLICKR_KEY is not set.")
        lane = self.photo_lane()
        if per_slot and str(doc.get("lane") or "") == results_lane.LANE:
            # The side's logo card first, before the player's own Liquipedia lookup can take the request a refusal
            # answers (photos11): the logo is the slot's stand-in before any arena, and vlr.gg makes it when
            # Liquipedia is out. results.team_logo below then finds it banked.
            self.side_logos(doc, slot)
        if per_slot:                                      # results/stats: this slot's own person
            # A result card may show the player's Liquipedia photo; a stats card keeps to Riot's (photos8).
            lp = accepted(news_photos.pick_photos, {"lp_lookup": lane.lp_lookup}) \
                if str(doc.get("lane") or "") == results_lane.LANE else {}
            pick, spend, errors = news_photos.pick_photos(api_key, subjects=results_lane.side_subjects(doc, slot),
                                                          primary=per_slot or doc.get("photoSubject") or "",
                                                          second="" if per_slot else doc.get("secondSubject") or "",
                                                          uses=self.uses(), now=self.now, idx=self.idx,
                                                          item_key=doc.get("itemKey") or "", **lp)
        else:
            extras = get_extras(self.desk, doc["id"]) or {}
            pick, spend, errors = lane.pick(api_key, doc, extras.get("copy"), extras.get("item"), uses=self.uses(),
                                            idx=self.idx)
        self.absorb(spend, errors)
        self.absorb([], lane.errors())
        pick = pick or {}
        clip = str(doc.get("lane") or "") == desk_clips.LANE     # image 2 is a clip's only photo: the player first
        if per_slot or clip:
            order = [pick.get("slot1"), pick.get("slot2")]
        else:
            order = [pick.get("slot2"), pick.get("slot1")] if slot == "2" else [pick.get("slot1"), pick.get("slot2")]
        skip = excluded_ids(doc)
        card = (doc.get("cards") or {}).get(slot) or {}
        performer = doc.get("lane") == "stats" and bool(card) and card.get("kind") != "chart"
        other = (doc.get("photos") or {}).get("1" if slot == "2" else "2")
        pool, seen = [], set()
        for c in order + list(pick.get("candidates") or []):
            if not isinstance(c, dict):
                continue
            if performer and not stats_lane.own_photo(c):
                continue                                    # a performer card is the player's own photo
            if second_stand_in(c, other):
                continue                                    # one stand-in per card: an event frame before a second
            cid = str(c.get("flickr_id") or c.get("key") or c.get("url") or "")
            if not cid or cid in skip or cid in seen:
                continue
            seen.add(cid)
            pool.append(c)
        # Never the other image's subject from the same shoot while anything else is left, and an arena or event
        # frame last (photos10): a clip's image 2 is the pick's first image, the player's, which is a frame when
        # only the team's logo card passed (#472, Kryon Esports).
        pool.sort(key=lambda c: (alternatives.is_frame(c), same_shoot(c, other)))
        if str(doc.get("lane") or "") == results_lane.LANE and per_slot and (not pool or alternatives.is_frame(pool[0])):
            # A result slot's side shows its logo card, then the event's own art, before an arena, as the card's
            # first pick does (results.two_photos; photos8, George 19 Dec 2026). lane.pick does this for the rest.
            try:
                stand = results_lane.team_logo(self, results_lane.side_subjects(doc, slot),
                                               str((other or {}).get("key") or ""))
                if not stand or str(stand.get("key") or "") in skip:
                    stand = alternatives.for_empty_slot(self.desk, doc, slot, self.idx, phase="after",
                                                        region=card_region(doc, self.idx))
            except Exception as exc:  # noqa: BLE001 - the frame still fills the slot, and the error row says why
                self.err("photos", exc)
                stand = None
            self.absorb([], lane.errors())                  # the logo chain's own: never left for a later job
            if stand and str(stand.get("key") or "") not in skip:
                pool.insert(0, stand)
        if pool:
            assign(self.desk, doc["id"], slot, pool[0])
            rest = [lean_choice(c) for c in pool[1:41]]
            if per_slot:
                per = dict(get_extras(self.desk, doc["id"]).get("slotCandidates") or {})
                set_extras(self.desk, doc["id"], {"slotCandidates": {**per, slot: rest}})
            else:
                set_extras(self.desk, doc["id"], {"candidates": rest})
            lane.shown(pool[0])
            lane.note_use(record_use(self.desk, pool[0], "story second" if slot == "2" else "story",
                                     doc.get("subjects") or [], self.now, draft=doc["id"]))
            return
        # Nothing of the subject left: an event frame, never an empty image (George, 14 Dec 2026). A performer
        # card is the player's own photo or it stays held, so it never gets one.
        event = None if performer else event_fallback(self.desk, doc, slot, self.idx)
        if event is not None:
            assign(self.desk, doc["id"], slot, event)
            lane.note_use(record_use(self.desk, event, "story second" if slot == "2" else "story",
                                     doc.get("subjects") or [], self.now, draft=doc["id"]))
            return
        msg = f"No unused photos of {who or 'this subject'} left."
        assign(self.desk, doc["id"], slot, None, msg=msg)
        if not performer:
            log_gap(self.desk, doc["id"], slot, msg)

    def side_logos(self, doc: dict, slot: str) -> None:
        """The logo chain for one side of a result card (desk/photopick.py team_logos): its team, its league and the
        card's own vlr.gg match. Never raises; a failure is an error row."""
        try:
            teams = [x for x in results_lane.side_subjects(doc, slot) if x.get("kind") == "team"]
            names = [str(x.get("name") or x.get("team_code") or "") for x in teams]
            if not names:
                return
            try:
                league = news_photos.fallback_region(teams, self.idx)
            except Exception:  # noqa: BLE001 - the page's name is still checked
                league = ""
            result = doc.get("result") if isinstance(doc.get("result"), dict) else {}
            self.photo_lane().team_logos(names, self.idx, league, match=result.get("vlrId") or "")
        except Exception as exc:  # noqa: BLE001 - the slot is still picked
            self.err("photos", exc)

    # ── intake ────────────────────────────────────────────────────────────
    def intake(self) -> None:
        state = self.store.get(CURSORS, STATE_DOC) or {}
        last_full = parse_iso(state.get("lastFull"))
        full_min = int(self.settings.get("xFullMinutes") or FULL_EVERY.total_seconds() // 60)
        full = self.backfill_s > 0 or clock_due(self.now, last_full, full_min)
        self.summary["full"] = full
        if self.backfill_s:
            self.summary["backfillH"] = round(self.backfill_s / 3600, 1)
        on = [r for r in self.recs if r.get("on")]
        items: list[dict] = []
        stats: list[dict] = []
        x_key = self.desk.x_key(self.settings)
        lane = "x_full" if full else "x_fast"
        if not x_key:
            self.lanes[lane] = f"Off: {self.desk.x_key_name(self.settings)} is not set."
        safety = False
        if x_key:
            safety = full and not self.backfill_s and newslane.safety_due(state, self.settings, self.now)
            lookback = self.backfill_s or (news_x.SAFETY_LOOKBACK_S if safety else 0)
            extra = {"lookback_s": lookback} if lookback else {}
            extra["aggregators"] = self.cfg()["trusted_aggregators"]
            extra["budget_s"] = max(X_SWEEP_MIN_S, X_SWEEP_END_S - (time.monotonic() - self.t0))
            got = self._collect(lane, lambda cur: news_x.collect_x(x_key, [r for r in on if r["kind"] == "x"],
                                                                   full=full, now=self.now, cursors=cur, **extra), "x")
            items += got[0]
            stats += got[1]
            safety = safety and any(st.get("ok") for st in got[1])     # a failed safety sweep runs again next time
            if safety:
                self.summary["xSafety"] = True
                self.lanes[lane] = "24 h safety sweep: " + self.lanes.get(lane, "")
        changes: dict[str, str] = {}
        if full:
            changes.update({"lastFull": iso(self.now), **({"lastSafety": iso(self.now)} if safety else {})})
        for kind, (minutes, switch) in CLOCKS.items():
            recs = [r for r in on if r["kind"] == kind]
            if not recs:
                continue
            if switch and self.settings.get(switch) is False:
                self.lanes[kind] = "Off in settings."
                continue
            if kind == "lptransfers" and not news_relay.relay_on():
                self.lanes[kind] = "Waiting for the relay (RELAY_URL, RELAY_KEY): Liquipedia refuses Cloud Run."
                continue
            if not (self.backfill_s or clock_due(self.now, parse_iso(state.get(f"last_{kind}")), minutes)):
                continue
            if self.time_left() < SOURCE_MIN_LEFT_S:
                self.lanes[kind] = "Waiting for the next tick: this one is short of time."
                continue
            got = self._collect(kind, lambda cur, k=kind, rs=recs: self._read_source(k, rs, cur), kind)
            items += got[0]
            stats += got[1]
            changes[f"last_{kind}"] = iso(self.now)
        if changes:
            self.store.mutate(CURSORS, STATE_DOC, lambda cur: {**(cur or {}), **changes})
        self._store_items(items, stats)

    # ── birthdays (news/birthdays.py) ─────────────────────────────────────
    def birthdays(self) -> None:
        """At 09:00 London, one news card per active VCT player born that day (n8n's VAL 31, off since 14 Dec),
        in n8n's words and with two photos of the player. Made once a day (state "lastBirthdays"); a card is
        never made twice (ITEMS birthday:<handle>:<year>)."""
        if not any(r.get("kind") == "birthday" and r.get("on") for r in self.recs):
            return
        if self.settings.get("birthdaysOn") is False:
            self.lanes["birthdays"] = "Off in settings."
            return
        state = self.store.get(CURSORS, STATE_DOC) or {}
        if not news_birthdays.due(self.now, state.get("lastBirthdays")):
            return
        day = news_birthdays.london_today(self.now).isoformat()
        rows = news_birthdays.birthdays_today(self.desk.people, self.desk.teams, self.now)
        pages = {str(p.get("handle") or "").lower(): str(p.get("liquipedia_page") or "") for p in self.desk.people}
        made = []
        for b in rows:
            if self.store.get(ITEMS, b["key"]):
                continue
            page = pages.get(b["handle"].lower()) or ""
            url = f"https://liquipedia.net/valorant/{page}" if page else ""
            item = {"key": b["key"], "lane": "birthday", "source_key": "birthday:roster", "author": "Birthdays",
                    "url": url, "text": b["caption"], "title": b["title"], "quoted": None, "media": [],
                    "posted_at": iso(self.now), "is_reply": False, "is_retweet": False, "lang": "en"}
            if not self.store.create(ITEMS, b["key"], {"key": b["key"], "lane": "birthday", "sourceKey": "birthday:roster",
                                                       "author": "Birthdays", "url": url, "postedAt": iso(self.now),
                                                       "detectedAt": iso(self.now), "status": "drafted", "reason": "",
                                                       "attempts": 0, "item": item}):
                continue
            person = {"kind": "person", "name": b["handle"], "handle": b["handle"], "team_code": b["team_code"] or None,
                      "flag": b["flag"] or None, "verified": bool(b["flag"])}
            copy = {"caption": b["caption"], "title": b["title"], "label": "BIRTHDAY", "category": "other",
                    "kind": "", "certainty": "confirmed", "score": 60, "subjects": [person],
                    "photo_subject": b["handle"], "second_subject": ""}
            draft_id = self._store_draft(item, copy, None, lane="birthday",
                                         sources=[source_entry("Liquipedia", "birthday", url)], follow=None,
                                         detected=iso(self.now), dedupe=False)
            self.store.set(ITEMS, b["key"], {"draftId": draft_id}, merge=True)
            made.append(b["handle"])
        self.store.mutate(CURSORS, STATE_DOC, lambda cur: {**(cur or {}), "lastBirthdays": day})
        self.lanes["birthdays"] = (f"{len(made)} birthday card{'' if len(made) == 1 else 's'} on {day}: {', '.join(made)}."
                                   if made else f"No birthday card on {day}.")

    def _read_source(self, kind: str, recs: list[dict], cur: dict) -> dict:
        """One non-X source kind's collector (news/rss.py, vlrforum.py, reddit.py, riotnews.py, lptransfers.py)."""
        if kind == "rss":
            return news_rss.collect_rss(recs, now=self.now, cursors=cur)
        age = newslane.max_age_hours(self.cfg())         # nothing older is drafted, so nothing older is fetched
        if kind == "vlrforum":
            return news_vlrforum.collect_vlrforum(recs, now=self.now, cursors=cur, max_age_hours=age)
        if kind == "reddit":
            return news_reddit.collect_reddit(recs, now=self.now, cursors=cur, max_age_hours=age)
        if kind == "riot":
            return news_riot.collect_riot(recs, now=self.now, cursors=cur)
        if kind == "lptransfers":
            res = news_lptransfers.collect_lptransfers(recs, now=self.now, cursors=cur, teams=self.desk.teams,
                                                       people=self.desk.people)
            self.roster_moves(res.get("roster"))
            return res
        raise ValueError(f"no collector for {kind}")

    def roster_moves(self, page: dict | None) -> None:
        """A transfers sweep moves the roster rows it names before this tick triages (news/rostermoves.py): the
        moves are stored (cursors/roster), and the roster index and what hangs on it are built again."""
        if not page:
            return
        try:
            lines = self.desk.absorb_moves(page)
        except Exception as exc:  # noqa: BLE001 - the sweep's items still go on; the next sweep stores the moves
            self.err("roster", exc)
            return
        idx = self.desk.roster_index()[0]
        if idx is not self.idx:                 # the moved rows, and the players' own accounts with them
            self.idx, self._known, self._official = idx, None, None
            self.recs = self.desk.source_recs()
            self.by_key = {r["key"]: r for r in self.recs}
        if lines:
            rows = f"{len(lines)} roster row{'' if len(lines) == 1 else 's'}"
            self.lanes["roster"] = f"Liquipedia transfers moved {rows}: " + "; ".join(lines) + "."

    def _collect(self, lane: str, call: Callable[[dict], dict], cursor_doc: str) -> tuple[list[dict], list[dict]]:
        cur = (self.store.get(CURSORS, cursor_doc) or {}).get("cursors") or {}
        try:
            res = call(dict(cur)) or {}
        except Exception as exc:  # noqa: BLE001
            self.lanes[lane] = f"Failed: {self.err(lane, exc)}"
            return [], []
        self.absorb(res.get("spend"), res.get("errors"))
        if isinstance(res.get("cursors"), dict):
            self.store.set(CURSORS, cursor_doc, {"cursors": res["cursors"], "at": iso(self.now)})
        items = [i for i in res.get("items") or [] if isinstance(i, dict) and i.get("key")]
        stats = [s for s in res.get("stats") or [] if isinstance(s, dict) and s.get("key")]
        bad = sum(1 for s in stats if not s.get("ok", True))
        self.lanes[lane] = f"{len(items)} items from {len(stats)} checks" + (f", {bad} failed" if bad else "") + "."
        if res.get("note"):                      # a lane that read nothing on purpose (the X spend guard) says why
            self.lanes[lane] = str(res["note"])
        return items, stats

    def _store_items(self, items: list[dict], stats: list[dict]) -> None:
        by_key: dict[str, dict] = {}
        for it in items:
            by_key.setdefault(str(it["key"]), it)
        self.summary["fetched"] = len(items)
        existing = self.store.get_many(ITEMS, list(by_key)) if by_key else {}
        # A Liquipedia move or a Reddit post that cites a post the desk already read (or reads this tick) is
        # the same news twice: stored as skipped, so the board shows where it went.
        echoes = sorted({str(e) for k, it in by_key.items() if k not in existing for e in it.get("echo_of") or [] if e})
        echoes_read = set(self.store.get_many(ITEMS, echoes)) if echoes else set()
        echoes_read |= {e for e in echoes if e in by_key}
        cfg = self.cfg()
        fresh_by_source: dict[str, list[dict]] = {}
        prefilter_broken = False
        for key, it in by_key.items():
            if key in existing:
                continue
            keep, reason = True, ""
            echo = next((str(e) for e in it.get("echo_of") or [] if str(e) in echoes_read), "")
            if echo:
                keep, reason = False, f"already read as {echo}"
            elif not prefilter_broken:
                try:
                    keep, reason = news_prefilter.prefilter(it, now=self.now, blocked=cfg["blocked"],
                                                            source=self.by_key.get(it.get("source_key") or ""),
                                                            max_age_hours=newslane.max_age_hours(cfg))
                except Exception as exc:  # noqa: BLE001 - everything goes on to triage, which caps itself
                    prefilter_broken = True
                    self.err("prefilter", exc)
            doc = {"key": key, "lane": it.get("lane") or key.split(":", 1)[0], "sourceKey": it.get("source_key"),
                   "author": it.get("author") or "", "url": it.get("url") or "", "postedAt": it.get("posted_at") or "",
                   "detectedAt": iso(self.now), "status": "pending" if keep else "skipped", "reason": reason or "",
                   "attempts": 0, "item": it}
            if self.store.create(ITEMS, key, doc):
                self.summary["fresh"] += 1
                if not keep:
                    self.summary["skipped"] += 1
                if it.get("source_key"):
                    fresh_by_source.setdefault(it["source_key"], []).append(it)
        self._source_stats(stats, fresh_by_source)

    def _source_stats(self, stats: list[dict], fresh: dict[str, list[dict]]) -> None:
        if not stats and not fresh:
            return
        day = london_day(self.now)
        keep_days = {london_day(self.now - timedelta(days=i)) for i in range(8)}

        def fn(cur: dict | None) -> dict:
            doc = dict(cur or {})
            all_stats = dict(doc.get("stats") or {})
            for s in stats:
                row = dict(all_stats.get(s["key"]) or {})
                row["checked"] = s.get("at") or iso(self.now)
                row["error"] = None if s.get("ok", True) else self.desk.scrub(s.get("error") or "failed", 200)
                all_stats[s["key"]] = row
            for key, items in fresh.items():
                row = dict(all_stats.get(key) or {})
                days = {d: v for d, v in (row.get("days") or {}).items() if d in keep_days}
                today = dict(days.get(day) or {})
                today["items"] = int(today.get("items") or 0) + len(items)
                days[day] = today
                row["days"] = days
                newest = max((str(i.get("posted_at") or "") for i in items), default="")
                if newest and newest > str(row.get("last") or ""):
                    row["last"] = newest
                all_stats[key] = row
            doc["stats"] = all_stats
            return doc

        self.store.mutate(SOURCES, SOURCES_STATE, fn)

    def _source_stats_used(self) -> None:
        if not self.used_sources:
            return
        day = london_day(self.now)

        def fn(cur: dict | None) -> dict:
            doc = dict(cur or {})
            all_stats = dict(doc.get("stats") or {})
            for key, n in self.used_sources.items():
                row = dict(all_stats.get(key) or {})
                days = dict(row.get("days") or {})
                today = dict(days.get(day) or {})
                today["used"] = int(today.get("used") or 0) + n
                days[day] = today
                row["days"] = days
                all_stats[key] = row
            doc["stats"] = all_stats
            return doc

        try:
            self.store.mutate(SOURCES, SOURCES_STATE, fn)
        except Exception as exc:  # noqa: BLE001
            self.err("sources", exc)

    # ── triage ────────────────────────────────────────────────────────────
    def triage(self) -> None:
        key = self.claude_key()
        if not key:
            self.lanes["triage"] = "Off: ANTHROPIC_API_KEY is not set."
            return
        self.check_cap()        # capped: leave the pile unread until the London day turns (Firestore reads cost)
        pending = self.store.query(ITEMS, [("status", "==", "pending")], limit=500)
        live = []
        max_age = newslane.max_age_hours(self.cfg())
        for p in pending:
            seen = parse_iso(p.get("detectedAt")) or self.now
            posted = newslane.news_time(p)           # a retweet counts from the retweet
            if self.now - seen > PENDING_MAX_AGE:
                self.store.set(ITEMS, p["_id"], {**_strip(p), "status": "expired", "reason": "not judged within 6 hours"})
            elif newslane.too_old(posted, self.now, max_age):
                hours = (self.now - posted).total_seconds() / 3600 if posted else 0
                self.store.set(ITEMS, p["_id"], {**_strip(p), "status": "skipped", "reason": f"stale: {round(hours)}h old"})
            else:
                live.append(p)
        live.sort(key=lambda p: str(p.get("postedAt") or p.get("detectedAt") or ""), reverse=True)
        todo = live[:TRIAGE_MAX]
        judged = news = 0
        for start in range(0, len(todo), TRIAGE_BATCH):
            self.check_cap()
            if self.time_left() < 90:
                break
            batch = todo[start:start + TRIAGE_BATCH]
            verdicts, spend, errors = news_triage.triage_items(key, [b["item"] for b in batch], idx=self.idx,
                                                               cfg=self.news_cfg(), sources=self.by_key)
            self.absorb(spend, errors)
            vmap = {str(v.get("key")): v for v in verdicts or [] if isinstance(v, dict)}
            for b in batch:
                v = vmap.get(b["_id"])
                doc = _strip(b)
                if v is None:
                    doc["attempts"] = int(doc.get("attempts") or 0) + 1
                    if doc["attempts"] >= MAX_ATTEMPTS:
                        doc.update(status="unjudged", reason="triage gave no verdict 3 times")
                    self.store.set(ITEMS, b["_id"], doc)
                    continue
                judged += 1
                doc["verdict"] = v
                doc["attempts"] = 0
                score = int(v.get("score") or 0)
                if v.get("is_news") and score >= int(self.cfg()["draft_min_score"]):
                    doc["status"] = "ready"
                    news += 1 + self._split(doc, v)
                elif v.get("is_news"):
                    doc["status"] = "lead"
                    news += 1
                    # the real numbers, on the Settings scale (18 Dec: "scored 4/10, under the drafting bar of
                    # 4/10" was 35 against 40, both rounded for the board)
                    self._lead_draft(doc, v, f"Lead only: scored {score} of 100, under the drafting bar of "
                                             f"{int(self.cfg()['draft_min_score'])}. Restore it and ask for "
                                             f"a redraw to write it.")
                else:
                    doc.update(status="rejected", reason=str(v.get("reject_reason") or v.get("reason") or "not news"))
                self.store.set(ITEMS, b["_id"], doc)
        self.summary["triaged"] += judged
        self.summary["news"] += news
        self.lanes["triage"] = f"{judged} judged, {news} news, {len(live) - len(todo)} still waiting."

    def _split(self, doc: dict, verdict: dict) -> int:
        """A post that carries several stories becomes one item per story (news/splits.py): "<key>#<n>" with
        the story in `focus`, and the post's own item gets its main story's focus. Everything about one team is one
        story, whatever its kind (news_splits.group: Fire Flux's six cards, 14 Dec; AQG's six, 19 Dec), so only
        another team or region splits. Returns the items made."""
        others = [o for o in verdict.get("others") or [] if isinstance(o, dict) and o.get("kind")]
        key = str(doc.get("key") or "")
        if not others or news_splits.SEP in key:
            return 0
        subjects = [s for s in verdict.get("subjects") or [] if isinstance(s, dict)]
        person = next((s.get("name") for s in subjects if s.get("kind") == "person"), None)
        team = next((s.get("name") for s in subjects if s.get("kind") == "team"), None)
        others, members = news_splits.group(others, kind=verdict.get("kind"), person=person, team=team,
                                            same=lambda a, b: newslane.same_org(a, b, self.idx))
        others = others[:news_splits.MAX_SPLIT]
        item = doc.get("item") or {}
        if members:
            self.summary["joined"] = int(self.summary.get("joined") or 0) + len(members)
            # The writer names everyone (news/draft.py card_people); `people` is no focus, so the post's own keys
            # stay those of one story.
            doc["item"] = {**item, "people": list(dict.fromkeys(([person] if person else []) + members))}
        if not others:
            return 0                       # only the post's own team: one card, written from the whole post
        doc["item"] = {**doc["item"], "focus": news_splits.focus_of(verdict, people=members)}
        made = 0
        for n, other in enumerate(others, 1):
            child = news_splits.child_item(item, other, n)
            row = {"key": child["key"], "lane": doc.get("lane"), "sourceKey": doc.get("sourceKey"),
                   "author": doc.get("author") or "", "url": doc.get("url") or "", "postedAt": doc.get("postedAt") or "",
                   "detectedAt": doc.get("detectedAt") or iso(self.now), "status": "ready", "reason": "",
                   "attempts": 0, "item": child, "verdict": news_splits.child_verdict(verdict, other, child["key"]),
                   "parent": key}
            if self.store.create(ITEMS, child["key"], row):
                made += 1
        if made:
            self.summary["split"] = int(self.summary.get("split") or 0) + made
        return made

    # ── drafting ──────────────────────────────────────────────────────────
    def draft_ready(self) -> None:
        if not self.claude_key():
            self.lanes["drafts"] = "Off: ANTHROPIC_API_KEY is not set."
            return
        ready = self.store.query(ITEMS, [("status", "==", "ready")], limit=200)
        fresh = []
        max_age = newslane.max_age_hours(self.cfg())
        for r in ready:
            seen = parse_iso(r.get("detectedAt")) or self.now
            posted = newslane.news_time(r)
            teams = [s.get("name") for s in (r.get("verdict") or {}).get("subjects") or [] if isinstance(s, dict)
                     and s.get("kind") == "team"]
            if news_prefilter.game_changers(r.get("item") or {}, teams=teams):     # judged before 18 Dec's rule
                self.store.set(ITEMS, r["_id"], {**_strip(r), "status": "rejected",
                                                 "reason": news_prefilter.GAME_CHANGERS_OUT})
            elif posted is not None and newslane.too_old(posted, self.now, max_age):
                doc = _strip(r)
                doc["status"] = "lead"
                self._lead_draft(doc, r.get("verdict") or {}, newslane.older_reason(posted, max_age)
                                 + " Restore it and ask for a redraw to write it.")
                self.store.set(ITEMS, r["_id"], doc)
            elif self.now - seen > READY_MAX_AGE:
                doc = _strip(r)
                doc["status"] = "lead"
                self._lead_draft(doc, r.get("verdict") or {}, "Not drafted within 12 hours"
                                 + (f" (last error: {r['lastError']})" if r.get("lastError") else "") + ".")
                self.store.set(ITEMS, r["_id"], doc)
            else:
                fresh.append(r)
        # Best first; at the same score a confirmed post before a report of it (13 Dec replay: the league's own
        # Xipto Esports post lost to a "reportedly" version posted a minute later), then the newest.
        fresh.sort(key=lambda r: (int((r.get("verdict") or {}).get("score") or 0),
                                  (r.get("verdict") or {}).get("certainty") == "confirmed", str(r.get("postedAt") or "")),
                   reverse=True)
        limit = int(self.cfg()["max_drafts_per_tick"])
        done = 0
        for r in fresh:
            if done >= limit:
                break
            self.check_cap()
            if self.time_left() < 60:
                self.lanes["drafts"] = "Out of time this tick."
                break
            done += 1
            self._draft_one(r)
        self.lanes.setdefault("drafts", f"{self.summary['drafted']} drafted, {self.summary['duplicates']} duplicates, "
                                        f"{max(0, len(fresh) - done)} waiting.")

    def _draft_one(self, r: dict) -> None:
        doc = _strip(r)
        item = doc.get("item") or {}
        verdict = doc.get("verdict") or {}
        if verdict.get("quote"):                # round 3, contract 6: a relayed quote is a Quotes-tab card
            relayquotes.draft_quote(self, r["_id"], doc)
            return
        source = self.by_key.get(item.get("source_key") or "")
        key = self.claude_key()
        certainty = str(verdict.get("certainty") or "")
        if self._join_roster(doc, verdict, certainty):
            return                              # one team's moves, posted one by one: one card
        loose_ok = bool(self.settings.get("teamDayCheck", True))
        self._same_asked = set()
        outcome, story, _ = self._dedupe(verdict.get("kind") or "", verdict.get("subjects") or [], certainty,
                                         item=item, loose_ok=loose_ok)
        loose = None             # a card that only shares the team and the day: the same-story check decides
        if outcome == "loose":
            loose = self._card(story)
            outcome, story = "new", None
        weak = None              # the story's card, when the version this post makes may replace it
        if outcome == "duplicate":
            weak = self._yields(self._card(story), certainty)
            if weak is None:
                self._fold(doc, self._as_match(story))              # costs no drafting call
                return
            outcome, story = "new", None
        follow = story if outcome == "update" else None
        if outcome == "new" and weak is None:
            card = self._same_story(item, verdict, also=loose)      # one haiku call, only with a candidate
            if card is not None and self._yields(card, certainty):
                weak = card
            elif card is not None and self._confirms(card, verdict):
                follow = {"draftId": card["id"], "storyId": card.get("storyId"), "title": card.get("title") or ""}
            elif card is not None:
                self._fold(doc, {"draftId": card["id"], "title": card.get("title") or card.get("headline") or ""})
                return
        d_item, d_source, d_extra = self._primary(item, source)    # round 3: Reddit/forum posts, from their link
        try:
            copy, spend, errors = self.write(key, d_item, verdict=verdict, source=d_source)
            self.absorb(spend, errors)
        except CapReached:
            raise
        except Exception as exc:  # noqa: BLE001
            text = self.err("draft", exc)
            doc["attempts"] = int(doc.get("attempts") or 0) + 1
            doc["lastError"] = text
            if doc["attempts"] >= MAX_ATTEMPTS:
                doc["status"] = "failed"
                self._failed_draft(doc, f"Could not write this post after {MAX_ATTEMPTS} tries: {text}")
            self.store.set(ITEMS, r["_id"], doc)
            return
        copy = copy or {}
        certainty2 = str(copy.get("certainty") or certainty)
        outcome2, story2, key2 = self._dedupe(copy.get("kind") or verdict.get("kind") or "",
                                              copy.get("subjects") or verdict.get("subjects") or [], certainty2,
                                              copy, item=item, loose_ok=loose_ok)
        if outcome2 == "loose":
            card2 = self._card(story2)
            same = None
            if card2 is not None and int(card2.get("id") or 0) not in self._same_asked:
                same = self._same_story(item, verdict, also=card2)  # the copy found a card the check has not seen
            if same is None:
                outcome2, story2, key2 = "new", None, ""
            else:
                outcome2, story2 = "duplicate", {"draftId": same["id"], "storyId": same.get("storyId"),
                                                 "title": same.get("title") or same.get("headline") or ""}
        if outcome2 == "duplicate" and not (follow and (story2 or {}).get("storyId") == follow.get("storyId")):
            card2 = self._card(story2)
            if weak is None or (card2 or {}).get("id") != weak.get("id"):
                weak = self._yields(card2, certainty2)
                if weak is None:
                    self._fold(doc, self._as_match(story2), copy)
                    return
            outcome2, story2, key2 = "new", None, ""
        replaces = None
        if weak is not None:
            if copy.get("hold_reason") or not self._yields(weak, certainty2):
                self._fold(doc, {"draftId": weak["id"], "title": weak.get("title") or weak.get("headline") or ""},
                           copy)                 # this version is no better: it joins the card instead
                return
            replaces = weak
        follow = story2 if outcome2 == "update" else follow
        draft_id = self._store_draft(d_item, copy, verdict, lane=item.get("lane") or "x",
                                     sources=self._with_post(self._sources(d_item, copy, d_source), d_extra), follow=follow,
                                     detected=doc.get("detectedAt"), dedupe=True, event_key=key2)
        if replaces:
            self._replace(replaces, draft_id)
        doc.update(status="drafted", draftId=draft_id)
        self.store.set(ITEMS, r["_id"], doc)
        if item.get("source_key"):
            self.used_sources[item["source_key"]] = self.used_sources.get(item["source_key"], 0) + 1

    def _primary(self, item: dict, source: dict | None) -> tuple[dict, dict | None, list[dict]]:
        """(item, source, extra sources) to draft from (round 3, intake): a Reddit or VLR-forum post is drafted
        from the X post or article it links, else as reported with no credit; the post itself rides along as an
        aggregator source. Every other item drafts as it is."""
        if not news_discovery.is_discovery(item):
            return item, source, []
        try:
            d_item, d_source, how, spend, errors = news_discovery.primary_item(
                item, source, x_key=self.desk.x_key(self.settings), recs=self.recs)
        except Exception as exc:  # noqa: BLE001 - the post drafts as it is
            self.err("discovery", exc)
            return item, source, []
        self.absorb(spend, errors)
        d_item["discovery_how"] = how
        return d_item, d_source, [source_entry(str(item.get("author") or ""), str(item.get("lane") or ""),
                                               str(item.get("url") or ""), aggregator=True)]

    @staticmethod
    def _with_post(sources: list[dict], post: list[dict]) -> list[dict]:
        """A card's sources plus the Reddit or forum post it came from; a post drafted as reported credits nobody."""
        return [s for s in sources if s.get("who")] + post if post else sources

    @staticmethod
    def _key_args(copy: dict | None) -> dict:
        ev = (copy or {}).get("event") or {}
        return {"action": str(ev.get("action") or ""), "evidence": str(ev.get("evidence_quote") or ""),
                "team": str(ev.get("team") or ""), "destination": str(ev.get("destination_team") or ""),
                "game_subject": str(ev.get("game_subject") or "")}

    @staticmethod
    def _key_subjects(subjects: list) -> list[dict]:
        """As write_draft keys a story: the first person, then every team."""
        rows = [s for s in subjects or [] if isinstance(s, dict)]
        return [s for s in rows if s.get("kind") == "person"][:1] + [s for s in rows if s.get("kind") == "team"]

    def _dedupe(self, kind: str, subjects: list, certainty: str, copy: dict | None = None,
                exclude: int | None = None, item: dict | None = None,
                loose_ok: bool = False) -> tuple[str, dict | None, str]:
        """(new | update | duplicate | loose, the story it matched, the event key to store, "" = the copy's own).

        NEWS-PORT §7: look up every dedupe key, then the port's dedupe_decision (a different club is a
        new story keyed |t:<club>; a confirmation >= 6 h after a report is an update keyed |c). Before
        the draft is written only the verdict is known. Dedupe failing never blocks a draft.
        A team-level story (no person) also matches any live story about the same team that day, whatever
        kind either post got (newslane.team_day_keys: drafts 181 and 182).
        loose_ok (setting teamDayCheck): a match only by that team-day key, or only by the topic of a broad kind
        ("kind:REPORT|fnc|...", LOOSE_TOPICS), says nothing about what happened, so it comes back as "loose" and the
        same-story check decides (14 Dec: Fnatic's administration and its Red Bull Home Ground title became one
        card). A kind that names the event (kind:DEPARTURE|veqaj) still matches on its own."""
        hit = self._team_day_match(subjects, copy, certainty, exclude=exclude, item=item, loose_ok=loose_ok)
        if hit is not None:
            return hit
        if not kind or kind in ("NONE", "RESULT"):
            return "new", None, ""
        subjects = self._key_subjects(subjects)
        args = self._key_args(copy)
        leak = bool(((copy or {}).get("event") or {}).get("is_leak"))
        try:
            if copy is not None and isinstance(copy.get("dedupe_keys"), list):
                keys = [str(k) for k in copy["dedupe_keys"]]
            else:
                keys = news_eventkey.dedupe_keys(kind, subjects, self.idx, now=self.now, is_leak=leak, **args)
        except Exception as exc:  # noqa: BLE001
            self.err("dedupe", exc)
            return "new", None, ""
        keys = newslane.keyed(keys)
        if not keys:
            return "new", None, ""
        stories = [s for s in find_stories(self.desk, list(keys or []))
                   if exclude is None or int(s.get("draftId") or 0) != exclude]
        if not stories:
            return "new", None, ""
        by_id = {s.get("storyId"): s for s in stories}
        decide = getattr(news_eventkey, "dedupe_decision", None)
        parts_of = getattr(news_eventkey, "dedupe_parts", None)
        if decide is not None and parts_of is not None and kind != "GAME_UPDATE":
            try:
                parts = parts_of(kind, subjects, self.idx, now=self.now, certainty=certainty, **args)
                got = decide(parts, [{"id": s.get("storyId"), "event_key": s.get("eventKey") or "",
                                      "team": s.get("team") or "", "certainty": s.get("certainty") or "",
                                      "created_at": s.get("createdAt") or "", "first_line": s.get("title") or ""}
                                     for s in stories], certainty=certainty, now=self.now) or {}
                outcome = str(got.get("outcome") or "")
                if outcome == "duplicate":
                    matched = by_id.get(got.get("matched_id")) or stories[0]
                    if loose_ok and str((parts or {}).get("topic") or "") in LOOSE_TOPICS:
                        return "loose", matched, ""
                    return "duplicate", matched, ""
                if outcome == "update":
                    return "update", by_id.get(got.get("followup_of")) or stories[0], str(got.get("event_key") or "")
                if outcome == "new":
                    return "new", None, str(got.get("event_key") or "")
            except Exception as exc:  # noqa: BLE001 - fall back to the plain rule below
                self.err("dedupe", exc)
        story = stories[0]
        kind_only = all(str(k).split("|", 1)[0] in LOOSE_TOPICS for k in keys)
        if any(str(s.get("eventKey") or "").endswith("|c") for s in stories):
            return ("loose" if loose_ok and kind_only else "duplicate"), story, ""
        try:
            follow = news_eventkey.is_follow_up({"certainty": story.get("certainty") or "",
                                                 "created_at": story.get("createdAt") or "",
                                                 "event_key": story.get("eventKey") or ""},
                                                certainty=certainty, now=self.now)
        except Exception as exc:  # noqa: BLE001
            self.err("dedupe", exc)
            follow = False
        if follow:
            return "update", story, ""
        return ("loose" if loose_ok and kind_only else "duplicate"), story, ""

    def _team_day_match(self, subjects: list, copy: dict | None, certainty: str, exclude: int | None = None,
                        item: dict | None = None, loose_ok: bool = False) -> tuple[str, dict | None, str] | None:
        """A live story under the alias keys: the same team that day, or the same region announcement that day.
        The same post (src|), the same words (text|) or the same region announcement (compday|) is the same story;
        a story that only shares the team and the day is "loose" when loose_ok (see _dedupe)."""
        team = str(((copy or {}).get("event") or {}).get("team") or "")
        try:
            keys = newslane.alias_keys((copy or {}).get("kind") or "", subjects, team, item, self.now, idx=self.idx,
                                       copy=copy)
            rows = [r for r in find_stories(self.desk, keys) if int(r.get("draftId") or 0) != (exclude or -1)] \
                if keys else []
        except Exception as exc:  # noqa: BLE001
            self.err("dedupe", exc)
            return None
        if not rows:
            return None
        strong = [r for r in rows if not str(r.get("eventKey") or "").startswith(newslane.TEAMDAY)]
        story = (strong or rows)[0]
        if loose_ok and not strong:
            return "loose", story, ""
        try:
            follow = news_eventkey.is_follow_up({"certainty": story.get("certainty") or "",
                                                 "created_at": story.get("createdAt") or "",
                                                 "event_key": story.get("eventKey") or ""},
                                                certainty=certainty, now=self.now)
        except Exception as exc:  # noqa: BLE001
            self.err("dedupe", exc)
            follow = False
        return ("update", story, "") if follow else ("duplicate", story, "")

    def _card(self, story: dict | None) -> dict | None:
        """The card a matched story stands for now: a card moved to duplicate points at the one that replaced it."""
        if not story:
            return None
        card = get_draft(self.desk, story.get("draftId"))
        for _ in range(3):
            if not card or card.get("column") != "duplicate" or not card.get("duplicateOf"):
                break
            card = get_draft(self.desk, card["duplicateOf"]) or card
        return card

    @staticmethod
    def _yields(card: dict | None, certainty: str = "") -> dict | None:
        """The card when a better version of its story may replace it, else None. George has not touched it
        (edited, moved or marked in work), and it is held (a version that can be posted replaces it), or its copy
        says "reportedly" and this post is the confirmed news (drafts 181 and 182, 13 Dec: the confirmed post must
        not fold into the report). A report whose copy does not hedge (THESPIKE's write-up of Riot's draw show)
        keeps the story: a bare "the bracket is set" from the league adds only its source."""
        if not card or card.get("edited") or card.get("moved") or card.get("inWorkSince"):
            return None
        if card.get("column") == "held":
            return card
        if (card.get("column") == "unsorted" and certainty == "confirmed"
                and card.get("certainty") in ("reported", "rumour") and news_copycheck.hedged(card.get("caption"))):
            return card              # a report the card words as one: the confirmed news says it better
        return None

    def _replace(self, old: dict, draft_id: int) -> None:
        """The new card takes over the story: the old one moves to duplicate and its sources join the new card."""
        why = (f"Same story as #{draft_id}, now confirmed" if old.get("column") == "unsorted"
               else f"Same story as #{draft_id}, which can be posted as it is")[:400]

        def fn(d: dict) -> dict | None:
            if d.get("edited") or d.get("moved") or d.get("inWorkSince") or d.get("column") not in ("held", "unsorted"):
                return None
            return {**d, "column": "duplicate", "duplicateOf": draft_id, "holdReason": why}

        after = mutate_draft(self.desk, old["id"], fn) or {}
        if after.get("duplicateOf") != draft_id:
            return
        extra = [s for s in after.get("sources") or [] if isinstance(s, dict)]

        def merge(d: dict) -> dict | None:
            have = [s for s in d.get("sources") or [] if isinstance(s, dict)]
            seen = {str(s.get("who") or "").lower() for s in have} | {str(s.get("url") or "").lower() for s in have}
            new = [s for s in extra if str(s.get("who") or "").lower() not in seen
                   and str(s.get("url") or "").lower() not in seen]
            return {**d, "sources": (have + new)[:MAX_SOURCES]} if new else None

        mutate_draft(self.desk, draft_id, merge)
        self.summary["duplicates"] += 1

    def _as_match(self, story: dict | None) -> dict:
        card = self._card(story)
        if not card:
            return story or {}
        return {**(story or {}), "draftId": card["id"],
                "title": card.get("title") or card.get("headline") or (story or {}).get("title") or ""}

    def _sources(self, item: dict, copy: dict | None, source: dict | None) -> list[dict]:
        """The post we read first; then each credited reporter. A credit whose post the story belongs to
        (copy.source_url, e.g. the quoted post) links that post, else their profile."""
        credits = [str(c).lstrip("@") for c in (copy or {}).get("credits") or [] if str(c).strip()]
        author = str(item.get("author") or "")
        relayed = bool(credits) and author.lower() not in {c.lower() for c in credits}
        out = [source_entry(author, item.get("lane") or "x", item.get("url") or "", aggregator=relayed)]
        story_url = str((copy or {}).get("source_url") or "")
        m = X_STATUS.match(story_url)
        story_handle = story_url.split("/")[3].lower() if m and story_url.count("/") >= 4 else ""
        for c in credits:
            if c.lower() != author.lower():
                url = story_url if story_handle and c.lower() == story_handle else f"https://x.com/{c}"
                out.append(source_entry(c, "x", url))
        return out

    def _copy_fields(self, copy: dict, verdict: dict, item: dict) -> dict:
        category = copy.get("category") if copy.get("category") in CATEGORIES else (
            verdict.get("category") if verdict.get("category") in CATEGORIES else "other")
        kind = copy.get("kind") or verdict.get("kind") or ""
        line = str(copy.get("market_line") or "")
        url = str(copy.get("market_url") or "") if line else ""
        if not url:
            try:
                m_line, m_url = news_market.market_line(category, kind)
                line, url = line or m_line, m_url
            except Exception:  # noqa: BLE001 - the generic line until the news port fills market_line
                line, url = line or GENERIC_MARKET[0], GENERIC_MARKET[1]
        if url and not re.match(r"^https?://", url):
            url = "https://" + url
        caption = str(copy.get("caption") or "")
        title = str(copy.get("title") or "") or (first_line(caption, 120) if not copy.get("headline") else "")
        fields = {
            "caption": caption, "captionAlts": [a for a in copy.get("caption_alts") or [] if isinstance(a, str)
                                                and a.strip() and a != caption][:2],
            "headline": str(copy.get("headline") or ""), "title": title, "label": str(copy.get("label") or ""),
            "category": category, "rumor": bool(copy.get("rumor", verdict.get("rumor", False))),
            "score100": int(copy.get("score") or verdict.get("score") or 0),
            "holdReason": str(copy.get("hold_reason") or ""), "sourceReply": str(copy.get("source_reply") or ""),
            "marketLine": line, "marketUrl": url or "", "marketTitle": market_title(line),
            "photoSubject": str(copy.get("photo_subject") or ""), "secondSubject": str(copy.get("second_subject") or ""),
            "eventKind": kind, "certainty": str(copy.get("certainty") or verdict.get("certainty") or ""),
            "subjects": list(copy.get("subjects") or verdict.get("subjects") or []),
        }
        fields.update(newslane.photo_plan(copy, fields, self.idx))
        return fields

    def _store_draft(self, item: dict, copy: dict, verdict: dict | None, *, lane: str, sources: list[dict],
                     follow: dict | None, detected: str | None, dedupe: bool, event_key: str = "") -> int:
        verdict = verdict or {}
        fields = self._copy_fields(copy, verdict, item)
        column = "held" if fields["holdReason"] else "unsorted"
        if column == "held" and (fields["eventKind"] == "RESULT" or fields["holdReason"].startswith("not news")):
            column = "skipped"                  # a match result (the Results tab posts these), or the writer
            #                                     found no news in the post: nothing for George to fix in Held
        ek = ""
        if dedupe:
            ek = event_key or str(copy.get("event_key") or "")
            if not ek and fields["eventKind"] and fields["eventKind"] not in ("NONE", "RESULT"):
                try:
                    ek = news_eventkey.event_key(fields["eventKind"], self._key_subjects(fields["subjects"]),
                                                 self.idx, now=self.now,
                                                 is_leak=bool((copy.get("event") or {}).get("is_leak")),
                                                 **self._key_args(copy))
                except Exception as exc:  # noqa: BLE001
                    self.err("dedupe", exc)
            if ek and not newslane.keyed([ek]):
                ek = ""
            if follow and ek and not ek.endswith("|c"):
                ek += "|c"
        draft_id, story_id = new_ids(self.desk)
        doc = new_draft(draft_id=draft_id, story_id=story_id, now=self.now, lane=newslane.LANE, via=lane,
                        column=column, kind="update" if follow else "new", sources=sources, sourcePostedAt=item.get("posted_at") or None,
                        detectedAt=detected or iso(self.now), itemKey=item.get("key") or "",
                        sourceKey=item.get("source_key") or "", eventKey=ek,
                        followupOf=int(follow["draftId"]) if follow and follow.get("draftId") else None, **fields)
        if item.get("via_account"):
            doc["viaAccount"] = str(item["via_account"])        # round 3: read from an aggregator's retweet
            doc["retweetedAt"] = item.get("retweeted_at") or None    # its age counts from the retweet (18 Dec)
        if not doc["title"] and not doc["headline"]:
            doc["title"] = news_triage.fallback_title(verdict, item)   # round 3: English, never the post's own line
        extras = {"copy": copy, "item": item, "verdict": verdict, "candidates": [], "photoNotes": []}
        put_draft(self.desk, doc, extras)
        team = str((copy.get("event") or {}).get("team") or "")
        if ek:
            put_story(self.desk, story_id=story_id, draft_id=draft_id, event_key=ek, certainty=fields["certainty"],
                      live=True, title=doc["title"] or doc["headline"], news_kind=fields["eventKind"], now=self.now,
                      team=team)
        if dedupe:
            newslane.put_aliases(self.desk, story_id=story_id, draft_id=draft_id,
                                 keys=newslane.alias_keys(fields["eventKind"], fields["subjects"], team, item,
                                                          self.now, lookup=False, idx=self.idx, copy=copy),
                                 certainty=fields["certainty"], title=doc["title"] or doc["headline"],
                                 news_kind=fields["eventKind"], now=self.now, team=team)
            if fields["eventKind"] not in newslane.NO_ALIAS_KINDS:
                try:
                    newslane.remember_card(self.desk, doc, now=self.now, idx=self.idx, names=newslane.names_of(
                        fields["subjects"], team=team, region=str((verdict or {}).get("region") or ""),
                        focus=item.get("focus"), idx=self.idx), org=newslane.org_of(verdict, item))
                except Exception as exc:  # noqa: BLE001 - the card stands; only the same-story list misses it
                    self.err("dedupe", exc)
        self._photos_for(doc, copy, item)
        self.summary["drafted"] += 1
        if column == "held":
            self.summary["held"] += 1
        return draft_id

    def _photos_for(self, doc: dict, copy: dict, item: dict | None = None) -> None:
        api_key = self.desk.key("FLICKR_KEY")
        if not api_key:
            mutate_draft(self.desk, doc["id"], lambda d: {**d, "imgMsg": "No photo: FLICKR_KEY is not set."})
            return
        lane = self.photo_lane()
        try:
            pick, spend, errors = lane.pick(api_key, doc, copy, item, uses=self.uses(), idx=self.idx)
            self.absorb(spend, errors)
            self.absorb([], lane.errors())
        except Exception as exc:  # noqa: BLE001 - the draft stays, without photos; New photo can try again
            text = self.err("photos", exc)
            mutate_draft(self.desk, doc["id"], lambda d: {**d, "imgMsg": f"No photo yet: {text}"[:200]})
            return
        pick = pick or {}
        s1, s2 = pick.get("slot1"), pick.get("slot2")
        notes = [str(n) for n in pick.get("notes") or []][:10]
        cands = [lean_choice(c) for c in pick.get("candidates") or [] if isinstance(c, dict)][:40]
        standing = stand_ins(self.desk, doc, {"1": s1, "2": s2}, self.idx)    # photos3 round 3: bytes at storage

        def fn(d: dict) -> dict:
            v = int(d.get("imgV") or 1)
            photos = dict(d.get("photos") or {})
            shown = list(d.get("shown") or [])
            for slot_no, choice in (("1", s1), ("2", s2)):
                if isinstance(choice, dict):
                    photos[slot_no] = ready_slot(self.desk, choice, v)
                    cid = str(choice.get("flickr_id") or choice.get("key") or choice.get("url") or "")
                    if cid:
                        shown.append(cid)
            d["photos"] = put_stand_ins(photos, standing)
            d["shown"] = shown
            apply_fields(d, retry_fields(d, pick, self.now))
            if not photos.get("1"):
                who = d.get("photoSubject") or "this story"
                d["imgMsg"] = f"No photo found for {who}." + (f" {notes[0]}" if notes else "")
            return d

        stored = mutate_draft(self.desk, doc["id"], fn) or doc
        extra = {"candidates": cands, "photoNotes": notes}
        if isinstance(pick.get("why"), dict):
            extra["photoWhy"] = {k: str(v)[:200] for k, v in pick["why"].items()}
        set_extras(self.desk, doc["id"], extra)
        subjects = doc.get("subjects") or []
        lane.shown(s1 if isinstance(s1, dict) else None, s2 if isinstance(s2, dict) else None)
        lane.note_use(record_use(self.desk, s1 if isinstance(s1, dict) else None, "story", subjects, self.now,
                                 draft=doc["id"]))
        lane.note_use(record_use(self.desk, s2 if isinstance(s2, dict) else None, "story second", subjects, self.now,
                                 draft=doc["id"]))
        # Two photos on every card (George, 14 Dec 2026): a slot the pick left empty gets an event frame now.
        # A Flickr pause still re-picks it later (retry_photos replaces an arena or event frame).
        for slot_no in ("1", "2"):
            if (stored.get("photos") or {}).get(slot_no):
                continue
            event = event_fallback(self.desk, stored, slot_no, self.idx)
            if event is None:
                continue                                # photofetch's sweep logs it in health
            stored = assign(self.desk, doc["id"], slot_no, event) or stored
            lane.note_use(record_use(self.desk, event, "story second" if slot_no == "2" else "story", subjects,
                                     self.now, draft=doc["id"]))

    def retry_photos(self) -> None:
        """Drafts whose photo pick Flickr paused (HTTP 429): picked again once the pause is over. Only an arena,
        empty or Liquipedia stand-in is replaced, so nothing George or the first pick chose moves (photos lane)."""
        if news_photos.flickr_paused() or not self.desk.key("FLICKR_KEY"):
            return
        done = 0
        for draft_id in due_retries(self.desk, self.now):
            if self.time_left() < 45 or news_photos.flickr_paused():
                break
            doc = get_draft(self.desk, draft_id)
            if not doc:
                continue
            pick, _ = self._pick_again(doc, force=False)
            fields = retry_fields(doc, pick, self.now)
            mutate_draft(self.desk, doc["id"], lambda d, f=fields: apply_fields(d, f))
            done += 1
        if done:
            self.lanes["photos"] = f"Photos picked again for {done} draft{'s' if done != 1 else ''} after Flickr's pause."

    def do_repick(self, e: dict) -> None:
        """Admin (board POST /board/repick): pick an existing draft's photos again with today's rules. Replaces
        stand-ins (empty, arena, Liquipedia); with force also a Riot photo an older picker chose, never an
        upload or a quote card."""
        doc = get_draft(self.desk, e.get("draftId"))
        if not doc:
            return
        if not self.desk.key("FLICKR_KEY"):
            raise RuntimeError("FLICKR_KEY is not set.")
        pick, changed = self._pick_again(doc, force=bool(e.get("force")))
        fields = retry_fields(doc, pick, self.now) if pick.get("paused") else {"photoRetryAt": None}
        mutate_draft(self.desk, doc["id"], lambda d, f=fields: apply_fields(d, f))
        self.lanes["repick"] = f"#{doc['id']}: {changed} photo{'s' if changed != 1 else ''} replaced."

    def _pick_again(self, doc: dict, *, force: bool) -> tuple[dict, int]:
        """Pick a draft's two photos again and put the better ones in; returns (pick, slots changed).
        Results and stats drafts are left alone: each of their slots shows its own person, picked by their lane."""
        if str(doc.get("lane") or "") in ("results", "stats") or doc.get("slotSubjects"):
            return {}, 0
        extras = get_extras(self.desk, doc["id"]) or {}
        lane = self.photo_lane()
        pick, spend, errors = lane.pick(self.desk.key("FLICKR_KEY"), doc, extras.get("copy"), extras.get("item"),
                                        uses=self.uses(), idx=self.idx, own=True)
        self.absorb(spend, errors)
        self.absorb([], lane.errors())
        pick = pick or {}
        # Flickr refused or paused: what it would have found is unknown, so no Riot photo is given up for it.
        force = force and not pick.get("paused") and not any("Flickr refused" in str(n) for n in pick.get("notes") or [])
        skip = {str(x) for x in doc.get("rejected") or []}
        photos = dict(doc.get("photos") or {})
        pool = [c for c in [pick.get("slot1"), pick.get("slot2")] + list(pick.get("candidates") or [])
                if isinstance(c, dict)]
        changed = 0
        clip = str(doc.get("lane") or "") == desk_clips.LANE     # image 1 is the video's frame: never re-picked
        for slot_no in (("2",) if clip else ("1", "2")):
            cur = photos.get(slot_no)
            other = photos.get("2" if slot_no == "1" else "1")
            if force and isinstance(cur, dict) and str(cur.get("src") or "") in ("user", "quote"):
                continue
            if isinstance(cur, dict) and cur.get("photoSetBy") == "george":
                continue                                    # ROUND3 contract 2: George set it by hand
            if force and slot_no == "1" and isinstance(pick.get("slot2"), dict) and isinstance(other, dict) and \
                    other.get("photoSetBy") != "george" and str(other.get("src") or "") not in ("user", "quote"):
                # Forced, the card is picked from scratch: image 1 goes with the image 2 the fresh pick puts in next,
                # not the one it replaces (19 Dec 2026, #533: a stand-in left in image 2 put the arena in image 1).
                other = pick["slot2"]
            want = pick.get("slot1" if slot_no == "1" or clip else "slot2")
            ok = (lambda c: isinstance(c, dict)) if force else (lambda c, cur=cur: upgrades(cur, c))
            first = [want] if isinstance(want, dict) else []
            c = next((c for c in first + pool if ok(c) and not (frame_ids(c) & (skip | frame_ids(other)))
                      and not same_shoot(c, other)), None)
            if c is None or (frame_ids(c) & frame_ids(cur if isinstance(cur, dict) else None)):
                continue                                    # nothing better, or the photo already there
            stored = assign(self.desk, doc["id"], slot_no, c) or {}
            photos = dict(stored.get("photos") or photos)
            changed += 1
            lane.shown(c)
            lane.note_use(record_use(self.desk, c, "story second" if slot_no == "2" else "story",
                                     doc.get("subjects") or [], self.now, draft=doc["id"]))
        if changed:
            extra = {"candidates": [lean_choice(c) for c in pool[2:42]],
                     "photoNotes": [str(n) for n in pick.get("notes") or []][:10]}
            if isinstance(pick.get("why"), dict):
                extra["photoWhy"] = {k: str(v)[:200] for k, v in pick["why"].items()}
            set_extras(self.desk, doc["id"], extra)
        return pick, changed

    def _lean(self, doc: dict, verdict: dict, *, column: str, hold: str, lane: str, extra: dict | None = None) -> int:
        item = doc.get("item") or {}
        text = str(item.get("text") or "")
        category = verdict.get("category") if verdict.get("category") in CATEGORIES else "other"
        draft_id, story_id = new_ids(self.desk)
        source = self.by_key.get(item.get("source_key") or "")
        new = new_draft(draft_id=draft_id, story_id=story_id, now=self.now, lane=newslane.LANE, via=lane,
                        column=column, title=news_triage.fallback_title(verdict, item), caption=text, holdReason=hold[:400], category=category,
                        score100=int(verdict.get("score") or 0), rumor=bool(verdict.get("rumor")),
                        sources=self._sources(item, None, source), sourcePostedAt=item.get("posted_at") or None,
                        detectedAt=doc.get("detectedAt") or iso(self.now), itemKey=item.get("key") or "",
                        sourceKey=item.get("source_key") or "", eventKind=str(verdict.get("kind") or ""),
                        certainty=str(verdict.get("certainty") or ""), subjects=list(verdict.get("subjects") or []),
                        **(extra or {}))
        put_draft(self.desk, new, {"item": item, "verdict": verdict, "copy": None, "candidates": []})
        return draft_id

    def _lead_draft(self, doc: dict, verdict: dict, why: str) -> None:
        doc["draftId"] = self._lean(doc, verdict, column="skipped", hold=why, lane="lead")
        self.summary["leads"] += 1

    def _failed_draft(self, doc: dict, why: str) -> None:
        doc["draftId"] = self._lean(doc, doc.get("verdict") or {}, column="held", hold=why,
                                    lane=(doc.get("item") or {}).get("lane") or "x")
        self.summary["held"] += 1

    def _same_story(self, item: dict, verdict: dict, also: dict | None = None) -> dict | None:
        """The card of the last 48 hours that already has this post's story, by one haiku call over the cards that
        share a person, team or region with it (news/samestory.py); None when no card does or nothing to ask.
        `also`: a card the dedupe keys matched only loosely (the same team that day), asked about even when it is
        not among those cards."""
        key = self.claude_key()
        if not key:
            return None
        try:
            names = newslane.names_of(verdict.get("subjects") or [], region=str(verdict.get("region") or ""),
                                      focus=item.get("focus"), idx=self.idx)
            cards = newslane.candidates(newslane.recent_cards(self.desk, self.now, self.idx), names,
                                        item_key=str(item.get("key") or ""))
            if also and also.get("id") and all(int(c.get("id") or 0) != int(also["id"]) for c in cards):
                cards = [newslane.card_entry(also, names=names)] + cards[:news_samestory.MAX_CARDS - 1]
        except Exception as exc:  # noqa: BLE001 - never blocks a draft
            self.err("dedupe", exc)
            return None
        if not cards:
            return None
        self.check_cap()
        asked = getattr(self, "_same_asked", None)
        if isinstance(asked, set):
            asked.update(int(c.get("id") or 0) for c in cards)
        match, why, spend, errors = news_samestory.same_story(key, item, verdict=verdict, cards=cards, cfg=self.cfg())
        self.absorb(spend, errors)
        self.summary["sameChecks"] = int(self.summary.get("sameChecks") or 0) + 1
        if match is None:
            return None
        card = self._card({"draftId": match})
        if card is not None:
            self.summary["sameMatches"] = int(self.summary.get("sameMatches") or 0) + 1
            card = {**card, "sameWhy": why}
        return card

    def _confirms(self, card: dict, verdict: dict) -> bool:
        """This post confirms a report the card made at least 6 hours ago: a follow-up card, not a copy."""
        try:
            return bool(news_eventkey.is_follow_up({"certainty": card.get("certainty") or "",
                                                     "created_at": card.get("createdAt") or "",
                                                     "event_key": card.get("eventKey") or ""},
                                                    certainty=str(verdict.get("certainty") or ""), now=self.now))
        except Exception as exc:  # noqa: BLE001
            self.err("dedupe", exc)
            return False

    # ── one team's moves, posted one by one (14 Dec: one tweet per player is typical) ──
    def _join_roster(self, doc: dict, verdict: dict, certainty: str) -> bool:
        """A roster post joins the open card of the same team's moves the same way from the last few hours instead
        of making a card of its own. A post that only repeats the card's names just joins it. One that names
        someone new joins a card George has not touched (copied, edited, moved, in work, redrawing, scheduled or
        posted) and that is as sure as the post, and the caption is written again to list everyone. If he has the
        card, the post is a report and the card is confirmed (or the other way round), or the new version cannot be
        posted, the post makes its own card. A confirmed post never joins a card that words it as a report: it
        replaces that card the usual way."""
        item = doc.get("item") or {}
        found = self._roster_card(item, verdict)
        if found is None:
            return False
        card, adds = found
        confirmed = certainty == "confirmed"
        if confirmed and card.get("certainty") != "confirmed" and news_copycheck.hedged(card.get("caption")):
            return False
        if adds and (confirmed != (card.get("certainty") == "confirmed") or not self._untouched(card)
                     or not self._refresh_roster(card, doc)):
            return False
        org = newslane.org_of(verdict, item)
        self._fold(doc, {"draftId": card["id"], "title": card.get("title") or card.get("headline") or ""},
                   why=f"Joined #{card['id']}, the card for {org}'s moves"
                       + (f" (added {', '.join(adds[:6])})" if adds else ""))
        self.summary["rosterJoins"] = int(self.summary.get("rosterJoins") or 0) + 1
        return True

    def _roster_card(self, item: dict, verdict: dict) -> tuple[dict, list[str]] | None:
        """(the card of the same team's moves the same way, posted within ROSTER_WINDOW of this post and still
        live, the people this post names that its caption does not), or None."""
        way = news_splits.direction(verdict.get("kind"))
        org = newslane.org_of(verdict, item)
        if not way or not org:
            return None
        posted = parse_iso(item.get("posted_at")) or self.now
        src = news_splits.parent_key(str(item.get("key") or ""))
        try:
            entries = newslane.recent_cards(self.desk, self.now, self.idx)
        except Exception as exc:  # noqa: BLE001 - never blocks a draft
            self.err("dedupe", exc)
            return None
        for e in sorted(entries, key=lambda e: str(e.get("at") or ""), reverse=True):
            when = parse_iso(e.get("post")) or parse_iso(e.get("at"))
            if e.get("src") == src or when is None or abs(posted - when) > ROSTER_WINDOW:
                continue
            if (e.get("kind") and news_splits.direction(e["kind"]) != way) or \
                    (e.get("org") and not newslane.same_org(e["org"], org, self.idx)):
                continue
            card = self._card({"draftId": e.get("id")})
            if (not card or card.get("column") not in ROSTER_LIVE or desk_lane(card) != newslane.LANE
                    or news_splits.direction(card.get("eventKind")) != way):
                continue
            if not e.get("org"):           # a card listed before the list kept teams: read its verdict
                extras = get_extras(self.desk, card["id"])
                if not newslane.same_org(newslane.org_of(extras.get("verdict"), extras.get("item")), org, self.idx):
                    continue
            adds = news_splits.missing_people(news_splits.post_people(item, verdict), str(card.get("caption") or ""))
            if adds:
                # A name the post only mentions, which the writer already had and left out, is no reason to write
                # the card again; a name the post is about always is.
                about = {n.lower() for n in news_splits.post_people(item, verdict, flagged=False)}
                seen = {str(n).lower() for n in get_extras(self.desk, card["id"]).get("rosterNames") or []}
                adds = [n for n in adds if n.lower() in about or n.lower() not in seen]
            return card, adds
        return None

    @staticmethod
    def _untouched(card: dict | None) -> bool:
        """George has not copied, edited, moved, scheduled, posted, started work on or asked to redraw the card."""
        return bool(card) and card.get("column") in ("unsorted", "held") and not any(
            card.get(k) for k in ("edited", "moved", "inWorkSince", "copiedAt", "linkLine")) and not any(
            (card.get("pending") or {}).values())

    def _refresh_roster(self, card: dict, doc: dict) -> bool:
        """Write the card again from its own post and every later post that joined it, so the caption lists
        everyone. Only while George has not touched it, and a card that can be posted never turns into a held one.
        The merged post becomes the card's post, so a redraw keeps everyone; the first post stays in rosterBase.
        True when the new caption is on the card."""
        key = self.claude_key()
        extras = get_extras(self.desk, card["id"])
        base = extras.get("rosterBase") or extras.get("item")
        if not key or not isinstance(base, dict) or not str(base.get("text") or "").strip():
            return False
        if int(extras.get("rosterRefreshes") or 0) >= ROSTER_REFRESH_MAX:
            return False
        item = doc.get("item") or {}
        focus = item.get("focus") if isinstance(item.get("focus"), dict) else {}
        verdict = extras.get("verdict") or {}
        mentioned = news_splits.post_people(item, doc.get("verdict") or {})
        later = [p for p in extras.get("rosterPosts") or [] if isinstance(p, dict)]
        later.append({"author": str(item.get("author") or ""), "text": str(item.get("text") or "")[:1500],
                      "url": str(item.get("url") or ""), "posted_at": str(item.get("posted_at") or ""),
                      "people": news_splits.post_people(item, doc.get("verdict") or {}, flagged=False),
                      # a round-up's part about this team: the rest of that post is other teams' news
                      "about": f"only its part about {focus['team']}'s moves counts here" if focus.get("team") else ""})
        merged = {**base, "text": str(base.get("text") or "") + "".join(
            f"\n\nLater post by @{p['author']}" + (f" ({p['about']})" if p.get("about") else "") + f": {p['text']}"
            for p in later)}
        everyone = _union(news_draft.card_people(base) or news_splits.post_people(base, verdict, flagged=False),
                          *[p.get("people") or [] for p in later])
        merged["people"] = everyone
        self.check_cap()
        copy, spend, errors = self.write(key, merged, verdict=verdict,
                                         source=self.by_key.get(base.get("source_key") or ""))
        self.absorb(spend, errors)
        copy = copy or {}
        if not str(copy.get("caption") or "").strip():
            return False
        fields = self._copy_fields(copy, verdict, merged)
        keep = {k: fields[k] for k in ("caption", "captionAlts", "headline", "title", "label", "holdReason",
                                       "subjects", "certainty", "rumor")}

        applied = {"yes": False}

        def fn(d: dict) -> dict | None:
            applied["yes"] = False          # a transaction may run this again: the last run decides
            if not self._untouched(d) or (keep["holdReason"] and d.get("column") != "held"):
                return None
            d.update(keep)
            if not keep["holdReason"]:
                d["column"] = "unsorted"
            d["rev"] = int(d.get("rev") or 1) + 1
            applied["yes"] = True
            return d

        after = mutate_draft(self.desk, card["id"], fn) or {}
        if not applied["yes"]:
            return False
        names = _union(extras.get("rosterNames") or [], everyone, mentioned)
        set_extras(self.desk, card["id"], {"copy": copy, "item": merged, "rosterBase": base, "rosterPosts": later,
                                           "rosterNames": names[:40],
                                           "rosterRefreshes": int(extras.get("rosterRefreshes") or 0) + 1})
        org = newslane.org_of(verdict, base)
        try:
            newslane.remember_card(self.desk, after, now=self.now, idx=self.idx, org=org, names=newslane.names_of(
                after.get("subjects"), team=org, region=str(verdict.get("region") or ""), focus=base.get("focus"),
                idx=self.idx))
        except Exception as exc:  # noqa: BLE001 - the card stands; only the same-story list misses the names
            self.err("dedupe", exc)
        self.summary["rosterRefreshes"] = int(self.summary.get("rosterRefreshes") or 0) + 1
        return True

    def _fold(self, doc: dict, match: dict, copy: dict | None = None, why: str = "") -> None:
        """The same story as a card the desk already has: this post joins that card's sources and no new card is
        made (round 2: "sometimes you're posting the same tweet twice"). The item records which card it joined."""
        item = doc.get("item") or {}
        card_id = match.get("draftId")
        why = why or f"Same story as #{card_id}: {match.get('title') or match.get('eventKey') or ''}".strip()
        add = self._sources(item, copy, self.by_key.get(item.get("source_key") or ""))

        def fn(d: dict) -> dict | None:
            have = [s for s in d.get("sources") or [] if isinstance(s, dict)]
            seen = {str(s.get("url") or "").lower() for s in have if s.get("url")} | \
                   {str(s.get("who") or "").lower() for s in have if s.get("who")}
            new = [s for s in add if str(s.get("url") or "").lower() not in seen
                   and str(s.get("who") or "").lower() not in seen]
            if not new:
                return None
            return {**d, "sources": (have + new)[:MAX_SOURCES]}

        if card_id:
            mutate_draft(self.desk, card_id, fn)
        doc.update(status="duplicate", draftId=card_id, reason=why[:400])
        if copy and copy.get("caption"):
            doc["foldedCaption"] = str(copy["caption"])[:600]
        if copy and copy.get("hold_reason"):
            doc["foldedHold"] = str(copy["hold_reason"])[:300]
        self.store.set(ITEMS, doc["key"], doc)
        self.summary["duplicates"] += 1

    # ── freshness (contract 2) ────────────────────────────────────────────
    def sweep_old(self) -> None:
        """An unsorted news draft whose original post (else the draft) is more than 24 h old moves to skipped,
        with skipReason "Older than 24 h: ...". Drafts George touched (restored, moved, edited, in work) stay."""
        state = self.store.get(CURSORS, STATE_DOC) or {}
        last = parse_iso(state.get("lastOldSweep"))
        if last is not None and self.now - last < OLD_SWEEP_EVERY:
            return
        moved = 0
        for d in self.store.query(DRAFTS_COLL, [("column", "==", "unsorted")]):
            if desk_lane(d) != newslane.LANE or d.get("moved") or d.get("edited") or d.get("inWorkSince"):
                continue
            posted = newslane.news_time({"sourcePostedAt": d.get("sourcePostedAt"), "viaAccount": d.get("viaAccount"),
                                         "retweetedAt": d.get("retweetedAt")}) or parse_iso(d.get("createdAt"))
            if not newslane.too_old(posted, self.now, newslane.OLD_HOURS) or posted is None:
                continue
            why = newslane.older_reason(posted)

            def fn(cur: dict, why: str = why) -> dict | None:
                if cur.get("column") != "unsorted" or cur.get("moved") or cur.get("edited") or cur.get("inWorkSince"):
                    return None
                return {**cur, "column": "skipped", "skipReason": why}

            after = mutate_draft(self.desk, d["_id"], fn)
            if (after or {}).get("column") == "skipped" and (after or {}).get("skipReason") == why:
                moved += 1          # mutate_draft returns the doc even when fn left it alone
        latest = self.store.get(CURSORS, STATE_DOC) or {}
        self.store.set(CURSORS, STATE_DOC, {**latest, "lastOldSweep": iso(self.now)})
        if moved:
            self.lanes["stale"] = f"Moved {moved} news draft{'s' if moved != 1 else ''} older than 24 h to skipped."

    # ── housekeeping ──────────────────────────────────────────────────────
    def prune(self) -> None:
        state = self.store.get(CURSORS, STATE_DOC) or {}
        last = parse_iso(state.get("lastPrune"))
        if last is not None and self.now - last < PRUNE_EVERY:
            return
        n = 0
        cutoff_min = epoch_minute(self.now - timedelta(days=2))
        for row in self.store.query(TICKS, [("minute", "<", cutoff_min)], limit=300):
            self.store.delete(TICKS, row["_id"])
            n += 1
        for row in self.store.query(ERRORS, [("at", "<", iso(self.now - timedelta(days=7)))], limit=300):
            self.store.delete(ERRORS, row["_id"])
            n += 1
        for row in self.store.query(ITEMS, [("detectedAt", "<", iso(self.now - timedelta(days=14)))], limit=300):
            if row.get("lane") != "quote":
                self.store.delete(ITEMS, row["_id"])
                n += 1
        for row in self.store.query(QUEUE, [("createdAt", "<", iso(self.now - timedelta(days=2)))], limit=200):
            if row.get("status") != "queued":
                self.store.delete(QUEUE, row["_id"])
                n += 1
        latest = self.store.get(CURSORS, STATE_DOC) or {}
        self.store.set(CURSORS, STATE_DOC, {**latest, "lastPrune": iso(self.now)})
        if n:
            self.lanes["prune"] = f"Removed {n} old rows."


def _union(*lists: Any) -> list[str]:
    """The names of several lists, each once (case aside), in order."""
    out: list[str] = []
    for names in lists:
        for n in names or []:
            n = str(n or "").strip()
            if n and n.lower() not in {x.lower() for x in out}:
                out.append(n)
    return out


def _strip(row: dict) -> dict:
    return {k: v for k, v in row.items() if k != "_id"}
