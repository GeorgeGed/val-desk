"""The board's HTTP API (BOARD-CONTRACT.md), carried by the connector tools board_get, board_post, board_image.

Answers are the JSON objects the HTTP API would send. Errors are {"error": "<sentence>"} in a normal
answer: the board shows the sentence in a toast. Beta behaviour per DESIGN.md "Beta scope".
"""
from __future__ import annotations

import base64
from datetime import timedelta
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

from news import x as news_x
from news import xapi as news_xapi
from news._resolve import RETIRED_OPENER, with_opener

from . import clips as desk_clips
from . import feed as desk_feed
from . import library
from . import photooptions
from . import shrink
from . import settings as desk_settings
from .context import SOURCES_STATE, Desk
from .drafts import (board_draft, desk_lane, get_draft, get_extras, include_for, mutate_draft, set_extras,
                     slot_wants, served_key)
from .ops import (add_spend, key_lane_notes, lanes, new_id, record_errors, recent_errors, spend_rows_today,
                  spent_today)
from .photojobs import assign, next_candidate, record_use, stock_keys
from .store import CACHE, DRAFTS, QUEUE, SETTINGS, SOURCES, TICKS
from .util import iso, london_day, parse_iso, safe_id, to_int

POST_OFF = "Posting from the board is off in this beta. Copy the text and save the photos."
PAUSED = "The desk is paused, so nothing gets written. Unpause it first."
NO_CLAUDE = "Drafting is off: ANTHROPIC_API_KEY is not set."
PLAYBOOK_DOC = "playbook"
DAYPLAN_DOC = "dayplan"
DAYPLAN_TTL = timedelta(minutes=5)
PERF_GROUPS = ("category", "images", "label", "hour", "speed", "imageKinds", "source")


class BoardError(Exception):
    """A sentence for the board."""


# ── paths ─────────────────────────────────────────────────────────────────────
def split_path(path: Any, query: Any = None) -> tuple[list[str], dict[str, str]]:
    raw = str(path or "").strip()
    if raw.lower().startswith(("http://", "https://")):
        parts = urlsplit(raw)
        raw = parts.path + (f"?{parts.query}" if parts.query else "")
    q: dict[str, str] = {}
    if "?" in raw:
        raw, qs = raw.split("?", 1)
        q.update({k: v for k, v in parse_qsl(qs, keep_blank_values=True)})
    if isinstance(query, dict):
        for k, v in query.items():
            if v is None:
                continue
            q[str(k)] = ("true" if v else "false") if isinstance(v, bool) else str(v)
    segs = [unquote(s) for s in raw.strip("/").split("/") if s != ""]
    if not segs or segs[0] != "board":
        raise BoardError("Paths start with /board/.")
    return segs, q


def _draft_id(seg: str) -> int:
    try:
        n = int(seg)
    except (TypeError, ValueError):
        raise BoardError("Draft ids are numbers.") from None
    if n <= 0:
        raise BoardError("Draft ids are numbers.")
    return n


def _slot(seg: str) -> str:
    if seg not in ("1", "2"):
        raise BoardError("Image slot must be 1 or 2.")
    return seg


def _need(desk: Desk, draft_id: int) -> dict:
    doc = get_draft(desk, draft_id)
    if not doc:
        raise BoardError(f"Draft {draft_id} not found.")
    return doc


# ── GET ───────────────────────────────────────────────────────────────────────
def get(desk: Desk, path: Any, query: Any = None) -> dict:
    try:
        segs, q = split_path(path, query)
        return _get(desk, segs, q)
    except BoardError as exc:
        return {"error": str(exc)}


def _get(desk: Desk, segs: list[str], q: dict) -> dict:
    route = segs[1] if len(segs) > 1 else ""
    if route == "feed" and len(segs) == 2:
        return desk_feed.feed(desk, q, desk.settings())
    if route == "dayplan":
        return dayplan(desk)
    if route == "library":
        return library.library(desk)
    if route == "lib" and segs[2:3] == ["player"] and len(segs) == 3:
        return library.player(desk, q)
    if route == "results":
        from . import results as results_lane
        return results_lane.board_results(desk)
    if route == "stats":
        from . import results as results_lane
        return results_lane.board_results(desk, lane="stats")
    if route == "tier2":
        return {"stories": [], "results": [], "flagAt": int(desk.settings().get("t2FlagScore") or 8)}
    if route == "perf":
        return perf(desk, q)
    if route == "sources":
        return sources(desk)
    if route == "health":
        return health(desk)
    if route == "settings":
        s = desk.settings()
        return {"settings": s, "defaults": desk_settings.defaults(desk.public_settings), "vrsFamous": []}
    if route == "draft" and len(segs) == 3:
        doc = _need(desk, _draft_id(segs[2]))
        return {"draft": board_draft(doc, desk.settings())}
    if route == "video" and len(segs) == 3:
        return desk_clips.video_part(desk, _draft_id(segs[2]), q)
    if route == "img64" and len(segs) == 4:
        return image_json(desk, segs, q)
    if route == "photos" and len(segs) == 3:            # ROUND3 contract 3 (photos lane)
        try:
            return photooptions.options(desk, _draft_id(segs[2]))
        except photooptions.OptionError as exc:
            raise BoardError(str(exc)) from exc
    if route == "opt64" and len(segs) == 3:
        try:
            return photooptions.option_json(desk, segs[2], q)
        except photooptions.OptionError as exc:
            raise BoardError(str(exc)) from exc
    raise BoardError(f"Unknown path: /{'/'.join(segs)}.")


def dayplan(desk: Desk) -> dict:
    now = desk.now()
    cached = desk.store.get(CACHE, DAYPLAN_DOC) or {}
    at = parse_iso(cached.get("at"))
    posts = cached.get("posts") or []
    if at is None or now - at >= DAYPLAN_TTL:
        api_key = desk.x_key()
        if api_key:
            desk.sync_x_bill()                   # the day's X bill from every instance: dedupe and the spend guard
        if api_key and not news_xapi.paused_for(api_key):     # paused: the plan keeps the posts it has
            handle = str(desk.settings().get("accountHandle") or "PolymarketVAL")
            try:
                got, spend, errors = news_x.account_posts(api_key, handle, hours=30, now=now)
                desk.sync_x_bill(force=False)
                add_spend(desk, spend, now)
                record_errors(desk, errors, now)
                posts = [{"at": str(p.get("at") or ""), "text": str(p.get("text") or "")[:300],
                          "extra": p.get("media") == "video" or "BREAKING" in str(p.get("text") or "").upper()}
                         for p in got or [] if isinstance(p, dict) and not p.get("is_reply") and p.get("at")]
            except Exception as exc:  # noqa: BLE001 - the day plan just shows no posts
                record_errors(desk, [{"source": "dayplan", "error": desk.error_text(exc)}], now)
        desk.store.set(CACHE, DAYPLAN_DOC, {"at": iso(now), "posts": posts})
    today = london_day(now)
    out = []
    for p in posts:
        when = parse_iso(p.get("at"))
        if when is not None and london_day(when) == today:
            out.append({"at": iso(when), "text": p.get("text") or "", "extra": bool(p.get("extra"))})
    return {"posts": out}


def perf(desk: Desk, q: dict) -> dict:
    notes = str((desk.store.get(SETTINGS, PLAYBOOK_DOC) or {}).get("notes") or "")
    days = max(1, min(90, to_int(q.get("days"), 7)))
    return {"summary": {"days": days, "posts": 0, "counted": 0, "medianViews": 0, "totalViews": 0, "fromDesk": 0,
                        "groups": {g: [] for g in PERF_GROUPS}, "top": [], "bottom": [], "daily": []},
            "playbook": None, "notes": notes, "last": None, "ranking": None}


def sources(desk: Desk) -> dict:
    state = desk.source_state()
    stats = state.get("stats") or {}
    now = desk.now()
    week = {london_day(now - timedelta(days=i)) for i in range(7)}
    rows = []
    for rec in desk.source_recs(state):
        st = stats.get(rec["key"]) or {}
        days = st.get("days") or {}
        rows.append({
            "key": rec["key"], "kind": rec["kind"], "handle": str(rec.get("handle") or ""),
            "label": str(rec.get("handle") or ""), "lang": "", "priority": str(rec.get("tier") or ""),
            "extra": False, "on": bool(rec["on"]), "last": st.get("last") or None,
            "items7d": sum(int((days.get(d) or {}).get("items") or 0) for d in week),
            "used7d": sum(int((days.get(d) or {}).get("used") or 0) for d in week),
            "error": st.get("error") or None,
        })
    return {"sources": rows}


def health(desk: Desk) -> dict:
    s = desk.settings()
    now = desk.now()
    last = desk.store.query(TICKS, order_by="minute", desc=True, limit=1)
    tick = None
    if last:
        t = last[0]
        tick = {"minute": int(t.get("minute") or 0), "fetched": int(t.get("fetched") or 0),
                "fresh": int(t.get("fresh") or 0), "errors": list(t.get("errorSources") or [])[:10],
                "triaged": int(t.get("triaged") or 0), "drafted": int(t.get("drafted") or 0),
                "ms": int(t.get("ms") or 0)}
    rows = {r["lane"]: r for r in lanes(desk)}
    for lane, note in key_lane_notes(desk).items():
        rows[lane] = {"lane": lane, "at": iso(now), "note": note}
    return {"paused": bool(s.get("paused")), "spentToday": round(spent_today(desk, now), 4),
            "cap": float(s.get("capUsd") or 0), "spend": spend_rows_today(desk, now), "pace": None,
            "xstream": None, "lastTick": tick, "lanes": sorted(rows.values(), key=lambda r: r["lane"]),
            "errors": recent_errors(desk, 40)}


# ── POST ──────────────────────────────────────────────────────────────────────
def post(desk: Desk, path: Any, body: Any = None) -> dict:
    try:
        segs, _ = split_path(path)
        return _post(desk, segs, body if body is not None else {})
    except BoardError as exc:
        return {"error": str(exc)}


def _post(desk: Desk, segs: list[str], body: Any) -> dict:
    route = segs[1] if len(segs) > 1 else ""
    if route == "login":
        return {"token": "val-desk"}
    if route == "draft" and len(segs) >= 3:
        draft_id = _draft_id(segs[2])
        if len(segs) == 3:
            return act(desk, draft_id, body)
        if len(segs) == 5:
            slot = _slot(segs[4])
            if segs[3] == "photo":
                return upload_photo(desk, draft_id, slot, body)
            if segs[3] == "newphoto":
                return new_photo(desk, draft_id, slot)
            if segs[3] == "pick":
                return library.pick(desk, _need(desk, draft_id), slot, body)
    if route == "compose" and len(segs) == 2:
        return compose(desk, body)
    if route == "repick" and len(segs) == 2:
        return repick(desk, body)
    if route == "admin" and segs[2:] == ["openers"]:
        return fix_openers(desk, body)
    if route == "trimall":
        return {"ok": True, "queued": 0, "waiting": 0}
    if route == "lib" and len(segs) == 5 and segs[2] == "player" and segs[4] == "add":
        return library.add_player_photo(desk, segs[3], body)
    if route == "playbook":
        notes = body.get("notes") if isinstance(body, dict) else None
        if not isinstance(notes, str):
            raise BoardError("Send {notes}.")
        desk.store.set(SETTINGS, PLAYBOOK_DOC, {"notes": notes[:20000], "at": iso(desk.now())})
        return {"ok": True, "notes": notes[:20000], "playbook": None}
    if route == "results":
        from . import results as results_lane
        b = body if isinstance(body, dict) else {}
        try:
            return results_lane.queue_post(desk, str(b.get("url") or ""), str(b.get("stinker") or ""))
        except ValueError as exc:
            raise BoardError(str(exc)) from None
    if route == "sources":
        return toggle_source(desk, body)
    if route == "settings":
        saved, err = desk_settings.save(desk.store, body if isinstance(body, dict) else {}, desk.public_settings)
        if err:
            raise BoardError(err)
        return {"settings": saved}
    if route == "tier2":
        return {"ok": False, "note": "Tier 2 is off in this beta."}
    raise BoardError(f"Unknown path: /{'/'.join(segs)}.")


def toggle_source(desk: Desk, body: Any) -> dict:
    if not isinstance(body, dict) or not isinstance(body.get("key"), str) or not isinstance(body.get("on"), bool):
        raise BoardError("Send {key, on}.")
    key, on = body["key"], body["on"]
    if key not in {r.get("id") for r in desk.sources}:
        raise BoardError(f"Unknown source {key}.")

    def fn(cur: dict | None) -> dict:
        doc = dict(cur or {})
        doc["toggles"] = {**(doc.get("toggles") or {}), key: on}
        return doc

    desk.store.mutate(SOURCES, SOURCES_STATE, fn)
    return {"ok": True, "on": on}


# ── draft actions (BOARD-CONTRACT §3) ─────────────────────────────────────────
def _queue(desk: Desk, queue_id: str, entry: dict) -> None:
    now = iso(desk.now())
    desk.store.set(QUEUE, queue_id, {**entry, "id": queue_id, "status": "queued", "queuedAt": now,
                                     "createdAt": now, "attempts": 0})


def _result(desk: Desk, doc: dict | None, **extra: Any) -> dict:
    out: dict[str, Any] = {"ok": True}
    if doc:
        out["draft"] = board_draft(doc, desk.settings())
    out.update(extra)
    return out


def act(desk: Desk, draft_id: int, body: Any) -> dict:
    if not isinstance(body, dict) or not isinstance(body.get("action"), str):
        raise BoardError("Send {action}.")
    action = body["action"]
    doc = _need(desk, draft_id)
    now = desk.now()
    if action == "edit":
        return _edit(desk, draft_id, body)
    if action == "post_now":
        return {"error": POST_OFF}
    if action in PAGE_MARKS:
        return page_mark(desk, draft_id, action, body)
    if action in ("posted", "skip", "restore", "unschedule", "inwork", "unwork"):
        stamp = iso(now)

        def fn(d: dict) -> dict:
            if action == "posted":
                d.update(column="posted", posting={"via": "board", "status": "posted", "at": stamp, "url": ""},
                         moved=True, postedAt=stamp)
            elif action == "skip":
                d.update(column="skipped", posting=None, moved=True)
            elif action in ("restore", "unschedule"):
                d.update(column="unsorted", posting=None, moved=True)
            elif action == "inwork":
                d["inWorkSince"] = stamp
            else:
                d["inWorkSince"] = None
            return d

        return _result(desk, mutate_draft(desk, draft_id, fn))
    if action == "schedule":
        at = parse_iso(body.get("at"))
        if at is None:
            raise BoardError("Send the time to schedule as an ISO date.")
        if at < now - timedelta(minutes=2):
            raise BoardError("That time has passed. Pick a later one.")
        if at > now + timedelta(days=60):
            raise BoardError("Pick a time within the next 60 days.")
        when = iso(at)
        new = mutate_draft(desk, draft_id, lambda d: {**d, "column": "scheduled", "moved": True,
                                                       "posting": {"via": "board", "status": "scheduled", "at": when,
                                                                   "url": ""}})
        return _result(desk, new)
    if action == "quote":
        return _quote(desk, doc, body)
    if action in ("setphoto", "swapphotos"):           # ROUND3 contract 3 (photos lane)
        try:
            if action == "setphoto":
                new = photooptions.set_photo(desk, draft_id, str(body.get("slot") or ""), str(body.get("key") or ""))
            else:
                new = photooptions.swap_photos(desk, draft_id)
        except photooptions.OptionError as exc:
            raise BoardError(str(exc)) from exc
        return _result(desk, new)
    if action in ("redraw", "alts"):
        if doc.get("lane") == "quote" or doc.get("category") == "quote":
            raise BoardError("Quote posts keep the speaker's own words. Edit the text instead.")
        if doc.get("lane") == "clips":
            raise BoardError("Clip posts are written once from the clip's post. Edit the text instead.")
        if desk.settings().get("paused"):
            raise BoardError(PAUSED)
        if not desk.key("ANTHROPIC_API_KEY"):
            raise BoardError(NO_CLAUDE)
        if action == "alts":
            _queue(desk, f"alts-{draft_id}", {"kind": "alts", "draftId": draft_id})
            mutate_draft(desk, draft_id, lambda d: {**d, "pending": {**(d.get("pending") or {}), "alts": True}})
            return {"ok": True, "pending": True}
        note = body.get("note")
        note = note[:2000] if isinstance(note, str) else ""
        _queue(desk, f"redraw-{draft_id}", {"kind": "redraw", "draftId": draft_id, "note": note})

        def fn_r(d: dict) -> dict:
            d["pending"] = {**(d.get("pending") or {}), "redraw": True}
            if d.get("column") == "scheduled":
                d.update(column="unsorted", posting=None)
            return d

        mutate_draft(desk, draft_id, fn_r)
        return {"ok": True, "pending": True}
    raise BoardError(f"Unknown action: {action}.")


def _edit(desk: Desk, draft_id: int, body: dict) -> dict:
    fields = {}
    for key in ("caption", "sourceReply", "marketLine"):
        if key in body and body[key] is not None:
            if not isinstance(body[key], str):
                raise BoardError(f"{key} must be text.")
            fields[key] = body[key]
    include = body.get("include")
    if include is not None:
        if not isinstance(include, dict) or not all(k in ("source", "market") and isinstance(v, bool)
                                                    for k, v in include.items()):
            raise BoardError("include takes source and market switches.")
    if not fields and not include:
        raise BoardError("Nothing to save.")

    def fn(d: dict) -> dict:
        if "caption" in fields:
            old, new = d.get("caption") or "", fields["caption"]
            alts = list(d.get("captionAlts") or [])
            if new in alts:
                alts[alts.index(new)] = old
                alts = [a for a in alts if isinstance(a, str) and a.strip()]
            d["caption"] = new
            d["captionAlts"] = alts
        for key in ("sourceReply", "marketLine"):
            if key in fields:
                d[key] = fields[key]
        if include:
            d["include"] = {**include_for(d, {}), **include}
        d["edited"] = True
        return d

    return _result(desk, mutate_draft(desk, draft_id, fn))


def _quote(desk: Desk, doc: dict, body: dict) -> dict:
    if doc.get("category") != "quote":
        raise BoardError("This post has no quote to trim.")
    mode = body.get("mode")
    if mode == "full":
        full = doc.get("quoteFull") or doc.get("caption") or ""
        new = mutate_draft(desk, doc["id"], lambda d: {**d, "caption": full, "quoteMode": "full"})
        return _result(desk, new)
    raise BoardError("Trimmed quotes are off in this beta. The full quote stays.")


def upload_photo(desk: Desk, draft_id: int, slot: str, body: Any) -> dict:
    doc = _need(desk, draft_id)
    data, mime, err = library.decode_upload(body)
    if err:
        raise BoardError(err)
    from . import images as img
    v0 = int(doc.get("imgV") or 1) + 1
    try:
        full, thumb = shrink.card(data)
    except Exception:  # noqa: BLE001 - Pillow could not read it: keep it as sent, the full doubles as thumb
        key = tkey = img.slot_key(draft_id, int(slot), v0, "full", mime)
        desk.images.put(key, data, mime)
    else:
        key = img.slot_key(draft_id, int(slot), v0, "full")
        tkey = img.slot_key(draft_id, int(slot), v0, "thumb")
        desk.images.put(key, full, "image/jpeg")
        desk.images.put(tkey, thumb, "image/jpeg")

    def fn(d: dict) -> dict:
        v = max(int(d.get("imgV") or 1) + 1, v0)
        photos = dict(d.get("photos") or {})
        photos[slot] = {"src": "upload", "url": "", "thumb": "", "flickrId": "", "key": "", "owner": "", "shoot": "",
                        "subject": "", "title": "", "event": "", "v": v, "has": {"full": True, "thumb": True},
                        "keys": {"full": key, "thumb": tkey}, "prev": None, "photoSetBy": "george",
                        "kind": "photo", "caption": "", "credit": "Your photo", "check": "caption"}
        d["photos"] = photos
        d["imgV"] = v
        d["imgMsg"] = ""
        return d

    new = mutate_draft(desk, draft_id, fn)
    return {"ok": True, "imgV": str((new or {}).get("imgV") or "")}


def new_photo(desk: Desk, draft_id: int, slot: str) -> dict:
    """The next stored candidate, else a fresh look by the tick (Tick.do_newphoto). While the tick can look (a
    subject and a Flickr key), a stored arena or event frame is passed over: older cards' lists are mostly
    arenas, stored before the logo cards (pack, Liquipedia, vlr.gg), posts and event art came first (photos8-9),
    and the fresh look tries those before it settles for a frame (coordinator, 19 Dec 2026: New photo on #498's
    Kryon slot put up another arena)."""
    doc = _need(desk, draft_id)
    who = (doc.get("slotSubjects") or {}).get(slot) or (doc.get("secondSubject") if slot == "2" else "") \
        or doc.get("photoSubject") or ""
    look = bool(who) and bool(desk.key("FLICKR_KEY"))
    nxt = next_candidate(desk, doc, slot, frames=not look)
    if nxt:
        new = assign(desk, draft_id, slot, nxt)
        record_use(desk, nxt, "story second" if slot == "2" else "story", doc.get("subjects") or [], desk.now(),
                   draft=draft_id)
        waiting = bool(slot_wants(((new or {}).get("photos") or {}).get(slot)))
        return {"ok": True, "pending": waiting}
    if not look:
        msg = f"No unused photos of {who} left." if who else "No unused photos left."
        mutate_draft(desk, draft_id, lambda d: {**d, "imgMsg": msg})
        raise BoardError(msg + " Pick one in Change image.")
    _queue(desk, f"newphoto-{draft_id}-{slot}", {"kind": "newphoto", "draftId": draft_id, "slot": slot})

    def fn(d: dict) -> dict:
        pend = dict(d.get("pending") or {})
        pend["newphoto"] = sorted(set((pend.get("newphoto") or []) + [slot]))
        d["pending"] = pend
        d["imgMsg"] = f"Looking for more photos of {who}."
        return d

    mutate_draft(desk, draft_id, fn)
    return {"ok": True, "pending": True}


REPICK_MAX = 60


def repick(desk: Desk, body: Any) -> dict:
    """Admin (photos lane): queue a fresh photo pick for existing drafts; the tick does it (Tick.do_repick).

    {"drafts": [180, 181]} picks those drafts; {"days": 3} every draft of the board's last days except posted,
    duplicate and quote drafts. Stand-ins (empty, arena, Liquipedia) are replaced; "force": true also
    replaces a Riot photo an older picker chose, never George's upload or a quote card."""
    if not isinstance(body, dict):
        raise BoardError('Send {"drafts": [ids]} or {"days": 1-3}, optionally "force": true.')
    force = bool(body.get("force"))
    if isinstance(body.get("drafts"), list) and body["drafts"]:
        ids = sorted({_draft_id(str(x)) for x in body["drafts"]})
    elif body.get("days") is not None:
        days = min(3, max(1, to_int(body.get("days"), 3)))
        cutoff = iso(desk.now() - timedelta(days=days))
        rows = desk.store.query(DRAFTS, [("createdAt", ">=", cutoff)], fields=("id", "column", "lane"))
        ids = sorted(int(r["_id"]) for r in rows
                     if r.get("column") not in ("posted", "duplicate") and r.get("lane") != "quotes")
    else:
        raise BoardError('Send {"drafts": [ids]} or {"days": 1-3}, optionally "force": true.')
    if len(ids) > REPICK_MAX:
        raise BoardError(f"At most {REPICK_MAX} drafts at a time.")
    missing = [i for i in ids if not get_draft(desk, i)]
    ids = [i for i in ids if i not in missing]
    for i in ids:
        _queue(desk, f"repick-{i}", {"kind": "repick", "draftId": i, "force": force})
    return {"ok": True, "queued": len(ids), "drafts": ids, "missing": missing, "force": force}


OPENER_DAYS = 30


def fix_openers(desk: Desk, body: Any) -> dict:
    """Admin, run once after the round-2 deploy: stored news drafts that still open with "SOURCES 🚨:" (or
    another retired opener) open with "NEW 🚨:" (contract 1). Only the opener changes: "reportedly" and the
    [@source] line stay. The caption, its alternatives and the stored copy are rewritten; a lead's or a
    duplicate's caption is the source post itself and is left alone.

    {"days": 1-60 (default 30)} limits it to drafts created in the last days; "dryRun": true lists them only."""
    b = body if isinstance(body, dict) else {}
    days = min(60, max(1, to_int(b.get("days"), OPENER_DAYS)))
    dry = bool(b.get("dryRun"))
    cutoff = iso(desk.now() - timedelta(days=days))
    checked, changed = 0, []
    for row in sorted(desk.store.query(DRAFTS, [("createdAt", ">=", cutoff)]), key=lambda r: int(r.get("id") or 0)):
        if desk_lane(row) != "news":
            continue
        checked += 1
        extras = get_extras(desk, row["id"])
        copy = extras.get("copy") if isinstance(extras.get("copy"), dict) else None
        if not copy:
            continue                                    # never written by the desk: the caption is the post
        texts = [row.get("caption"), *(row.get("captionAlts") or []), copy.get("caption"),
                 *(copy.get("caption_alts") or []), (copy.get("event") or {}).get("opener")]
        if not any(isinstance(t, str) and RETIRED_OPENER.match(t) for t in texts):
            continue
        changed.append(int(row["id"]))
        if dry:
            continue

        def fn(d: dict) -> dict:
            cap = str(d.get("caption") or "")
            d["captionAlts"] = [with_opener(a) for a in d.get("captionAlts") or [] if isinstance(a, str)]
            if RETIRED_OPENER.match(cap):
                d["caption"] = with_opener(cap)
                d["rev"] = int(d.get("rev") or 1) + 1
            return d

        mutate_draft(desk, row["id"], fn)
        ev = dict(copy.get("event") or {})
        if RETIRED_OPENER.match(str(ev.get("opener") or "")):
            ev["opener"] = "NEW 🚨:"
        set_extras(desk, row["id"], {"copy": {**copy, "caption": with_opener(str(copy.get("caption") or "")),
                                              "caption_alts": [with_opener(a) for a in copy.get("caption_alts") or []
                                                               if isinstance(a, str)],
                                              "event": ev}})
    return {"ok": True, "checked": checked, "changed": changed, "dryRun": dry, "days": days}


def compose(desk: Desk, body: Any) -> dict:
    text = body.get("text") if isinstance(body, dict) else None
    if not isinstance(text, str) or len(text.strip()) < 8:
        raise BoardError("Write at least 8 characters, or paste a post link.")
    if len(text) > 4000:
        raise BoardError("Keep it under 4,000 characters.")
    if desk.settings().get("paused"):
        raise BoardError(PAUSED)
    if not desk.key("ANTHROPIC_API_KEY"):
        raise BoardError(NO_CLAUDE)
    since = iso(desk.now())
    _queue(desk, new_id("compose-"), {"kind": "compose", "text": text.strip()})
    return {"ok": True, "pending": True, "since": since}


# ── images (board_image) ──────────────────────────────────────────────────────
def image(desk: Desk, path: Any, query: Any = None) -> tuple[tuple[bytes, str] | None, str]:
    """((bytes, mime), "") or (None, reason)."""
    try:
        segs, q = split_path(path, query)
    except BoardError as exc:
        return None, str(exc)
    route = segs[1] if len(segs) > 1 else ""
    if route == "img" and len(segs) == 4:
        try:
            draft_id, slot = _draft_id(segs[2]), _slot(segs[3])
        except BoardError as exc:
            return None, str(exc)
        doc = get_draft(desk, draft_id)
        if not doc:
            return None, f"Draft {draft_id} not found."
        s = (doc.get("photos") or {}).get(slot)
        thumb = q.get("s") == "thumb"
        key = served_key(s, "thumb" if thumb else "full")
        if key:
            got = desk.images.get(key)
            if got:
                return shrink.serve(key, got[0], got[1], thumb=thumb), ""
            return None, "The photo file is missing from storage."
        if s and s.get("url"):
            return None, "No photo in this slot yet."          # ROUND3 contract 2: never "on its way"
        return None, doc.get("imgMsg") or f"No image {slot} for this draft."
    if route == "video":
        return None, "No video."
    if route == "lib" and len(segs) >= 3:
        kind = segs[2]
        if kind == "player" and len(segs) == 5:
            got, reason = library.player_tile_bytes(desk, segs[3], segs[4])
            if got:
                return shrink.serve(f"lib/{segs[3]}/{segs[4]}", got[0], got[1]), ""
            return None, reason
        if kind == "stock" and len(segs) == 4:
            cached = stock_keys(desk, safe_id(segs[3]))
            if cached:
                got = desk.images.get(cached.get("thumb") or cached["full"]) or desk.images.get(cached["full"])
                if got:
                    return shrink.serve(f"stock/{segs[3]}", got[0], got[1]), ""
            return None, "Stock image on its way."
        if kind == "logo" and len(segs) in (4, 5):         # George's logo cards (photos lane, round 3)
            from . import logos                            # /board/lib/logo/team/<name> or /board/lib/logo/<CODE>
            if len(segs) == 5 and segs[3] != "team":
                return None, f"Unknown image path: /{'/'.join(segs)}."
            try:
                idx = desk.roster_index()[0]
            except Exception:  # noqa: BLE001 - codes and the pack's own names still resolve
                idx = None
            code = logos.code_of(segs[4], idx, desk) if len(segs) == 5 else \
                (logos.code_of(segs[3], idx, desk) or segs[3].upper())
            data = logos.card_bytes(code or "", "full" if q.get("s") == "full" else "thumb", desk)   # 1000x1400
            return ((data, "image/jpeg"), "") if data else (None, "No logo card for that team.")
        if kind == "plate":
            return None, "Event plates are off in this beta."
    return None, f"Unknown image path: /{'/'.join(segs)}."


# ── the desk page (docs/lanes/page.md) ────────────────────────────────────────
# George copies each post and pastes it into X by hand, so the page needs two marks besides
# posted/skip/restore: "copied" (when he last copied it, on every device) and "link" (the
# polymarket.com/r/ line he minted through the Quote Desk Links connector, kept so a reload or
# his phone shows the same link instead of minting another).
PAGE_MARKS = ("copied", "link")
LINK_LINE_MAX = 300


def page_mark(desk: Desk, draft_id: int, action: str, body: dict) -> dict:
    stamp = iso(desk.now())
    if action == "copied":
        def copied(d: dict) -> dict:
            d["copiedAt"] = stamp
            d["copies"] = int(d.get("copies") or 0) + 1
            return d

        return _result(desk, mutate_draft(desk, draft_id, copied))
    line, url = body.get("line"), body.get("url", "")
    if not isinstance(line, str) or not isinstance(url, str):
        raise BoardError("Send {line, url}: the link line and its polymarket.com/r/ link.")
    line, url = line.strip(), url.strip()
    if "\n" in line or len(line) > LINK_LINE_MAX:
        raise BoardError("The link line is one line of at most 300 characters.")
    if line and ("polymarket.com/r/" not in line or "polymarket.com/r/" not in url):
        raise BoardError("The link line must carry its polymarket.com/r/ link.")
    destination = body.get("destination") if isinstance(body.get("destination"), str) else ""

    def linked(d: dict) -> dict:
        if line:
            links = [x for x in (d.get("links") or []) if isinstance(x, dict)][-9:]
            links.append({"line": line, "url": url, "destination": destination[:500], "at": stamp})
            d["links"] = links
        d["linkLine"] = line
        d["linkAt"] = stamp if line else ""
        return d

    return _result(desk, mutate_draft(desk, draft_id, linked))


IMG64_PART = 300_000            # base64 characters per answer (a multiple of 4, so every part decodes alone)


def image_json(desk: Desk, segs: list[str], q: dict) -> dict:
    """GET /board/img64/<id>/<slot>[?s=thumb][&part=N]: one photo as JSON through board_get.

    {mime, bytes, parts, part, data}: `data` is base64, cut into parts of IMG64_PART characters
    (part counts from 0). A thumb is always one part, a full photo at most two. The page reads
    this instead of board_image, whose MCP image content it cannot count on receiving."""
    query = {"s": "thumb"} if q.get("s") == "thumb" else {}
    got, reason = image(desk, f"/board/img/{segs[2]}/{segs[3]}", query)
    if not got:
        return {"missing": True, "reason": reason or "No image."}
    data, mime = got
    text = base64.b64encode(data).decode("ascii")
    parts = max(1, -(-len(text) // IMG64_PART))
    part = to_int(q.get("part"), 0)
    if part < 0 or part >= parts:
        raise BoardError(f"This photo has {parts} part{'s' if parts != 1 else ''}, counted from 0.")
    return {"mime": mime, "bytes": len(data), "parts": parts, "part": part,
            "data": text[part * IMG64_PART:(part + 1) * IMG64_PART]}
