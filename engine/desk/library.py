"""The image picker: /board/library, /board/lib/player, player photo adds, and picks (BOARD-CONTRACT §5).

Player searches are kept per name in lib/<slug>. `find=1` keeps arriving every 5 s while a search
runs, so a search starts only when none ran in the last 10 minutes and none is running (3 minutes).
Tiles' thumbnails come from the Mac helper (/photos/jobs "lib" jobs).
"""
from __future__ import annotations

import base64
import binascii
from datetime import timedelta
from typing import Any

from news import photos as news_photos

from . import images as img
from .context import Desk
from .ops import record_errors, set_lanes
from .photojobs import assign, lean_choice, stage_photo, stage_photos
from .store import LIB
from .util import iso, parse_iso, safe_id, slug

RUN_FRESH = timedelta(minutes=3)
DONE_FRESH = timedelta(minutes=10)
MAX_USER = 30
BETA_KINDS = ("player", "stock")


def library(desk: Desk) -> dict:
    players: dict[str, list[str]] = {}
    for p in desk.people:
        if (p.get("role") or "") != "player" or (p.get("squad_status") or "") in ("former", "inactive"):
            continue
        if p.get("team_code") and p.get("handle"):
            players.setdefault(str(p["team_code"]), []).append(str(p["handle"]))
    teams, seen = [], set()
    for i, t in enumerate(desk.teams):
        key = str(t.get("code") or t.get("name") or i)
        if key in seen:
            key = f"{key}-{i}"
        seen.add(key)
        teams.append({"name": str(t.get("name") or key), "rank": i + 1, "key": key,
                      "roster": players.get(str(t.get("code") or ""), [])})
    stock = [{"key": str(p.get("key")), "label": str(p.get("label") or p.get("key")),
              "category": str(p.get("category") or "misc")} for p in stage_photos()]
    from .results import library_results
    return {"teams": teams, "events": [], "results": library_results(desk, desk.now()), "markets": [], "stock": stock,
            "vrs": "", "at": iso(desk.now())}


def _tile(p: dict) -> dict:
    frontal = p.get("frontal")
    return {"g": str(p.get("g") or "flickr"), "id": safe_id(p.get("flickr_id") or p.get("id")),
            "event": str(p.get("event") or p.get("title") or ""),
            "frontal": (1 if frontal else 0) if isinstance(frontal, bool) else None}


def _answer(name: str, doc: dict | None, now) -> dict:
    doc = doc or {}
    tiles = [{"g": "mine", "id": u["id"], "event": u.get("event") or "Your photo", "frontal": None}
             for u in doc.get("user") or []]
    found = [p for p in doc.get("photos") or [] if not p.get("rejected")]
    found.sort(key=lambda p: 0 if p.get("thumbKey") else 1)
    tiles += [_tile(p) for p in found if safe_id(p.get("flickr_id"))]
    started = parse_iso(doc.get("startedAt"))
    done = parse_iso(doc.get("doneAt"))
    looking = doc.get("status") == "running" and started is not None and now - started < RUN_FRESH
    if not looking and done and now - done < timedelta(minutes=2) and any(not p.get("thumbKey") for p in found):
        looking = True
    return {"name": name, "photos": tiles, "looking": bool(looking)}


def player(desk: Desk, query: dict) -> dict:
    name = str(query.get("name") or "").strip()
    if len(name) < 2:
        return {"name": name, "photos": [], "looking": False}
    key = slug(name)
    doc = desk.store.get(LIB, key)
    now = desk.now()
    if str(query.get("find") or "") not in ("1", "true"):
        return _answer(name, doc, now)
    if not _claim(desk, key, name, now):
        return _answer(name, desk.store.get(LIB, key), now)
    _search(desk, key, name)
    return _answer(name, desk.store.get(LIB, key), desk.now())


def _claim(desk: Desk, key: str, name: str, now) -> bool:
    """Mark a search as running unless one runs or ran lately (in a transaction)."""
    claimed = {"yes": False}

    def fn(cur: dict | None) -> dict | None:
        doc = dict(cur or {"name": name, "photos": [], "user": []})
        started = parse_iso(doc.get("startedAt"))
        done = parse_iso(doc.get("doneAt"))
        if doc.get("status") == "running" and started and now - started < RUN_FRESH:
            claimed["yes"] = False
            return None
        if done and now - done < DONE_FRESH and doc.get("status") == "done":
            claimed["yes"] = False
            return None
        doc.update({"name": name, "status": "running", "startedAt": iso(now)})
        claimed["yes"] = True
        return doc

    desk.store.mutate(LIB, key, fn)
    return claimed["yes"]


def _search(desk: Desk, key: str, name: str) -> None:
    api_key = desk.key("FLICKR_KEY")
    now = desk.now()
    photos: list[dict] = []
    error = ""
    if not api_key:
        error = "FLICKR_KEY is not set."
    else:
        idx, _ = desk.roster_index()
        try:
            found, spend, errors = news_photos.search_player_photos(api_key, name, idx, now=now, limit=40)
            from .ops import add_spend
            add_spend(desk, spend, now)
            record_errors(desk, errors, now)
            photos = [lean_choice(p) for p in found or [] if isinstance(p, dict) and safe_id(p.get("flickr_id"))]
        except Exception as exc:  # noqa: BLE001 - shown as an empty list; the error goes to health
            error = desk.error_text(exc)
            record_errors(desk, [{"source": "flickr", "error": f"player photos for {name}: {error}"}], now)

    def fn(cur: dict | None) -> dict:
        doc = dict(cur or {"name": name, "user": []})
        old = {safe_id(p.get("flickr_id")): p for p in doc.get("photos") or []}
        merged = []
        for p in photos:
            pid = safe_id(p.get("flickr_id"))
            prev = old.get(pid) or {}
            merged.append({**p, **{k: prev[k] for k in ("thumbKey", "fullKey", "rejected") if prev.get(k)}})
        doc.update({"name": name, "status": "error" if error else "done", "doneAt": iso(desk.now()),
                    "photos": merged if photos or not error else doc.get("photos") or [], "error": error})
        doc["needsThumbs"] = any(not p.get("thumbKey") and not p.get("rejected") for p in doc["photos"])
        return doc

    desk.store.mutate(LIB, key, fn)
    set_lanes(desk, {"player_photos": f"{name}: {len(photos)} photos" + (f" ({error})" if error else "")})


def decode_upload(body: Any) -> tuple[bytes | None, str | None, str | None]:
    """{base64, mime} from the board (or a data: URL) -> (bytes, sniffed mime, error)."""
    if not isinstance(body, dict):
        return None, None, "Send {base64, mime}."
    raw = body.get("base64") or body.get("data") or ""
    if not isinstance(raw, str) or not raw:
        return None, None, "No image in the request."
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    try:
        data = base64.b64decode(raw, validate=False)
    except (binascii.Error, ValueError):
        return None, None, "The image is not valid base64."
    mime = img.sniff(data)
    if mime not in ("image/jpeg", "image/png", "image/webp", "image/gif"):
        return None, None, "That file is not a JPEG, PNG, WebP or GIF image."
    if len(data) > 12 * 1024 * 1024:
        return None, None, "Image is over 12 MB."
    return data, mime, None


def add_player_photo(desk: Desk, name: str, body: Any) -> dict:
    name = (name or "").strip()
    if len(name) < 2:
        return {"error": "Type a player name first."}
    data, mime, err = decode_upload(body)
    if err:
        return {"error": err}
    key = slug(name)
    n = desk.store.next_id(f"lib-user-{key}")
    pid = f"u{n}-{key}"[:60]
    gcs = img.user_photo_key(key, n, mime)
    desk.images.put(gcs, data, mime)

    def fn(cur: dict | None) -> dict:
        doc = dict(cur or {"name": name, "photos": [], "status": "idle"})
        user = list(doc.get("user") or [])
        user.insert(0, {"id": safe_id(pid), "key": gcs, "event": "Your photo", "at": iso(desk.now())})
        doc["user"] = user[:MAX_USER]
        doc.setdefault("name", name)
        return doc

    doc = desk.store.mutate(LIB, key, fn)
    return _answer(name, doc, desk.now())


# ── picks ─────────────────────────────────────────────────────────────────────
def pick(desk: Desk, doc: dict, slot_no: str, body: Any) -> dict:
    if not isinstance(body, dict):
        return {"error": "Send a pick."}
    kind = str(body.get("kind") or "")
    name = str(body.get("name") or "").strip()
    if kind == "stock":
        p = stage_photo(safe_id(name))
        if not p:
            return {"error": f"No stock image {name}."}
        assign(desk, doc["id"], slot_no, {**p, "src": "stock"}, set_by="george")
        return {"ok": True}
    if kind == "player":
        return _pick_player(desk, doc, slot_no, name, str(body.get("photo") or ""))
    if kind in ("team", "teamphoto", "event", "result", "game", "market", "stats", "matchup", "maps"):
        return {"error": "Only player photos and stock images can be picked in this beta."}
    return {"error": "Unknown image kind."}


def _pick_player(desk: Desk, doc: dict, slot_no: str, name: str, photo: str) -> dict:
    if len(name) < 2:
        return {"error": "Pick a player first."}
    key = slug(name)
    lib = desk.store.get(LIB, key) or {}
    pid = safe_id(photo)
    if pid:
        for u in lib.get("user") or []:
            if u.get("id") == pid:
                assign(desk, doc["id"], slot_no, {"src": "user", "url": "", "thumb": "", "gcs_key": u["key"],
                                                   "subject": name, "event": "Your photo", "flickr_id": pid},
                       set_by="george")
                return {"ok": True}
        for p in lib.get("photos") or []:
            if safe_id(p.get("flickr_id")) == pid:
                choice = {**p, "subject": p.get("subject") or name}
                if p.get("fullKey"):
                    choice["gcs_key"] = p["fullKey"]
                    choice["gcs_thumb"] = p.get("thumbKey") or p["fullKey"]
                assign(desk, doc["id"], slot_no, choice, set_by="george")
                _used(desk, doc, choice)
                return {"ok": True}
        api_key = desk.key("FLICKR_KEY")
        if not api_key:
            return {"error": "Flickr is off: FLICKR_KEY is not set."}
        try:
            got, spend, errors = news_photos.photo_by_id(api_key, pid)
        except Exception as exc:  # noqa: BLE001
            return {"error": f"Could not load that photo: {desk.error_text(exc)}"}
        from .ops import add_spend
        add_spend(desk, spend, desk.now())
        record_errors(desk, errors)
        if not got:
            return {"error": "That photo is gone. Pick another."}
        assign(desk, doc["id"], slot_no, {**got, "subject": got.get("subject") or name}, set_by="george")
        _used(desk, doc, got)
        return {"ok": True}
    # "Next photo of <name>": the best search result this draft has not shown yet
    if not lib.get("photos"):
        if _claim(desk, key, name, desk.now()):
            _search(desk, key, name)
        lib = desk.store.get(LIB, key) or {}
    from .photojobs import excluded_ids
    skip = excluded_ids(doc)
    for p in lib.get("photos") or []:
        if p.get("rejected") or safe_id(p.get("flickr_id")) in skip:
            continue
        assign(desk, doc["id"], slot_no, {**p, "subject": p.get("subject") or name}, set_by="george")
        _used(desk, doc, {**p, "subject": p.get("subject") or name})
        return {"ok": True}
    return {"error": f"No more photos of {name}. Try Find more photos or add your own."}


def _used(desk: Desk, doc: dict, choice: dict) -> None:
    """A picked Riot photo counts for rotation like a drafted one (photos lane): src flickr only."""
    from .photojobs import record_use
    record_use(desk, {**choice, "src": "flickr"} if choice.get("flickr_id") else None, "manual",
               doc.get("subjects") or [], desk.now(), draft=doc.get("id"))


def player_tile_bytes(desk: Desk, name: str, photo_id: str) -> tuple[tuple[bytes, str] | None, str]:
    key = slug(name)
    lib = desk.store.get(LIB, key) or {}
    pid = safe_id(photo_id)
    for u in lib.get("user") or []:
        if u.get("id") == pid:
            got = desk.images.get(u["key"])
            return got, "" if got else "Photo not found."
    for p in lib.get("photos") or []:
        if safe_id(p.get("flickr_id")) == pid:
            for k in (p.get("thumbKey"), p.get("fullKey")):
                if k:
                    got = desk.images.get(k)
                    if got:
                        return got, ""
            return None, "Thumbnail on its way."
    got = desk.images.get(img.lib_key(pid, "thumb"))
    return got, "" if got else "Photo not found."
