"""Photo bytes: the engine's own downloads through the relay (desk/photofetch.py), George's Mac as the fallback.

Flickr's CDN refuses Google Cloud. Since round 2 the engine fetches through the val-desk-relay Worker and crops
with the same face rails each tick; the Mac helper (mac/photo_helper.py) still reads this queue, but while the
engine is fetching it only gets what the engine could not do (MAC_GRACE, ENGINE_TRIES).

GET  /photos/jobs                         slots with a URL and no bytes, player-picker thumbnails, stage photos
POST /photos/upload/<id>/<slot>?kind=full|thumb&v=<v>   raw JPEG (or PNG) body
POST /photos/reject/<id>/<slot>?v=<v>     {reason}: the slot moves on to the next candidate

<id> is a draft id, "lib-<name slug>" (slot = photo id) or "stock" (slot = stage photo key).
Every job carries its own upload and reject paths, so the helper never builds one.

Every news, results, stats and clip card ends with two photos (George, 14 Dec 2026): a slot left with nothing
gets an event frame (event_fallback, fill_gaps), and a card that still has one image is logged in health.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from news import photos as news_photos

from . import images as img
from .context import Desk
from .drafts import (choice_id, desk_lane, get_draft, get_extras, mutate_draft, photo_ids, replace_slot, served_key,
                     set_extras, slot_from_choice, slot_wants, slot_with_bytes)
from .ops import new_id, record_errors, set_lanes
from .store import CACHE, DRAFTS, LIB, PHOTO_USES
from .util import iso, parse_iso, safe_id, to_int

MAX_BYTES = 12 * 1024 * 1024
STOCK_DOC = "stock"
JOB_LIMIT = 60
FETCH_DOC = "photofetch"        # cache/photofetch: the engine's own downloads (desk/photofetch.py)
MAC_GRACE = timedelta(minutes=6)    # a slot the engine has had this long without bytes goes to the Mac too
ENGINE_TRIES = 2                # ...and so does one the engine failed this many times
ENGINE_STALE = timedelta(minutes=10)    # no engine run this recent: the Mac gets everything, as before
GAP_LANES = ("news", "results", "stats", "clips")   # George: every news, results, stats and clip card
GAP_DAYS = 3                    # the board's window (desk/feed.py)
GAP_COLUMNS_SKIPPED = ("posted", "duplicate", "skipped")


# ── stage photos ──────────────────────────────────────────────────────────────
def stage_photos() -> list[dict]:
    """Every stock frame the desk caches once: the Masters London arena and the event frames (news/photos.py)."""
    try:
        rows = list(news_photos.STAGE_PHOTOS or []) + list(getattr(news_photos, "EVENT_PHOTOS", None) or [])
        return [p for p in rows if isinstance(p, dict) and p.get("key")]
    except Exception:  # noqa: BLE001
        return []


def stage_photo(key: str) -> dict | None:
    for p in stage_photos():
        if str(p.get("key")) == key:
            return p
    return None


def stock_cache(desk: Desk) -> dict:
    return desk.store.get(CACHE, STOCK_DOC) or {}


def stock_keys(desk: Desk, key: str) -> dict | None:
    """{full, thumb} GCS keys of a cached stage photo, or None."""
    row = (stock_cache(desk).get("keys") or {}).get(safe_id(key))
    return row if row and row.get("full") else None


def _mark_stock(desk: Desk, key: str, kind: str, gcs_key: str) -> None:
    def fn(cur: dict | None) -> dict:
        doc = dict(cur or {})
        keys = dict(doc.get("keys") or {})
        row = dict(keys.get(safe_id(key)) or {})
        row[kind] = gcs_key
        keys[safe_id(key)] = row
        doc["keys"] = keys
        return doc
    desk.store.mutate(CACHE, STOCK_DOC, fn)


# ── slot assignment (pick, new photo, reject, the tick) ──────────────────────
def ready_slot(desk: Desk, choice: dict, v: int, src: str | None = None) -> dict | None:
    """A slot for this choice; already filled when its bytes are on hand (cached stage photo, user photo, lib full)."""
    if choice.get("gcs_key"):
        slot = slot_with_bytes(src or str(choice.get("src") or "user"), v, str(choice["gcs_key"]),
                               str(choice.get("gcs_thumb") or choice["gcs_key"]),
                               flickrId=choice.get("flickr_id"), subject=choice.get("subject"),
                               title=choice.get("title"), event=choice.get("event"), shoot=choice.get("shoot"),
                               owner=choice.get("owner"))
        slot["url"] = str(choice.get("url") or "")
        slot["thumb"] = str(choice.get("thumb") or "")
        return slot
    slot = slot_from_choice(choice, v, src)
    if slot is None:
        return None
    if slot["src"] == "stock" and slot.get("key"):
        cached = stock_keys(desk, slot["key"])
        if cached:
            slot["has"] = {"full": True, "thumb": True}
            slot["keys"] = {"full": cached["full"], "thumb": cached.get("thumb") or cached["full"]}
    if slot_wants(slot):
        slot["at"] = iso(desk.now())        # when it started waiting: the Mac's grace runs from here
    return slot


def assign(desk: Desk, draft_id: int, slot_no: str, choice: dict | None, *, msg: str = "") -> dict | None:
    """Put a photo (or nothing, with a message) in a slot. Returns the stored draft."""
    def fn(doc: dict) -> dict:
        v = int(doc.get("imgV") or 1) + 1
        if choice:
            slot = ready_slot(desk, choice, v)
            doc = replace_slot(doc, slot_no, slot)
            shown = list(doc.get("shown") or [])
            cid = choice_id(choice)
            if cid and cid not in shown:
                shown.append(cid)
            doc["shown"] = shown[-80:]
            doc["imgMsg"] = ""
        else:
            old = (doc.get("photos") or {}).get(slot_no)
            keep = None
            if served_key(old):
                keep = {"src": "", "url": "", "thumb": "", "v": v, "has": {}, "keys": {},
                        "prev": {"full": served_key(old, "full"), "thumb": served_key(old, "thumb")}}
            doc = replace_slot(doc, slot_no, keep)
            doc["imgMsg"] = msg
        pend = dict(doc.get("pending") or {})
        if slot_no in (pend.get("newphoto") or []):
            pend["newphoto"] = [s for s in pend["newphoto"] if s != slot_no]
        doc["pending"] = pend
        return doc
    return mutate_draft(desk, draft_id, fn)


def excluded_ids(doc: dict) -> set[str]:
    out = set(photo_ids(doc))
    out.update(str(x) for x in (doc.get("rejected") or []))
    out.update(str(x) for x in (doc.get("shown") or []))
    return out


def same_shoot(c: dict, slot: dict | None) -> bool:
    """The same subject from the same shoot as the other image: not a second picture (photos lane)."""
    if not slot or str(c.get("card_type") or "") == "stage" or str(slot.get("cardType") or "") == "stage":
        return False
    shoot, subject = str(c.get("shoot") or ""), str(c.get("subject") or "").strip().lower()
    return bool(shoot) and shoot == str(slot.get("shoot") or "") and \
        subject == str(slot.get("subject") or "").strip().lower()


def next_candidate(desk: Desk, doc: dict, slot: str | None = None) -> dict | None:
    """The best stored candidate not yet shown, used or refused for this draft; it leaves the list.
    Drafts whose two slots show two different people (results, stats) keep one list per slot
    (draftx.slotCandidates), so slot 2 never falls back to slot 1's person. Otherwise, with `slot`,
    never the other image's subject from the same shoot (those stay for later)."""
    extras = get_extras(desk, doc["id"])
    per_slot = extras.get("slotCandidates") if isinstance(extras.get("slotCandidates"), dict) else None
    if per_slot is not None and slot in ("1", "2"):
        cands = [c for c in (per_slot.get(slot) or []) if isinstance(c, dict)]
        skip = excluded_ids(doc)
        for i, c in enumerate(cands):
            if choice_id(c) and choice_id(c) not in skip:
                set_extras(desk, doc["id"], {"slotCandidates": {**per_slot, slot: cands[i + 1:]}})
                return c
        if cands:
            set_extras(desk, doc["id"], {"slotCandidates": {**per_slot, slot: []}})
        return None
    cands = [c for c in (extras.get("candidates") or []) if isinstance(c, dict)]
    skip = excluded_ids(doc)
    other = ((doc.get("photos") or {}).get("2" if str(slot) == "1" else "1") or None) if slot in ("1", "2") else None
    for i, c in enumerate(cands):
        if choice_id(c) and choice_id(c) not in skip and not same_shoot(c, other):
            left = [k for j, k in enumerate(cands) if j != i and choice_id(k) and choice_id(k) not in skip]
            set_extras(desk, doc["id"], {"candidates": left})
            return c
    left = [k for k in cands if choice_id(k) and choice_id(k) not in skip]
    if len(left) != len(cands):
        set_extras(desk, doc["id"], {"candidates": left})
    return None


def lean_choice(c: dict) -> dict:
    keep = ("src", "url", "thumb", "flickr_id", "owner", "shoot", "title", "event", "taken_at", "w", "h",
            "portrait", "frontal", "subject", "lenient", "key", "label", "category", "card_type", "tier", "why")
    return {k: c[k] for k in keep if k in c and c[k] is not None}


# ── photo uses (rotation history) ─────────────────────────────────────────────
def use_subject(choice: dict, subjects: list[dict]) -> str:
    """Rotation subject: the lowercase handle, or team:<lowercase team name> (NEWS-PORT §8)."""
    who = str(choice.get("subject") or "").strip()
    low = who.lower()
    if low.startswith("team:"):
        return low
    for s in subjects or []:
        names = {str(s.get(k) or "").lower() for k in ("name", "handle", "team_code")} - {""}
        if low and low in names:
            if s.get("kind") == "team":
                return f"team:{str(s.get('name') or who).lower()}"
            return str(s.get("handle") or s.get("name") or who).lower()
    return low


USE_SRCS = ("flickr", "liquipedia", "stock")    # a user's own upload never rotates


def record_use(desk: Desk, choice: dict | None, lane: str, subjects: list[dict], now: datetime,
               draft: int | str | None = None) -> dict | None:
    """One photo_uses row (rotation history and the visible desk). Returns it, with its id as "_id".
    `draft` lets a photo the Mac helper refused give its reservation back (release_uses)."""
    if not choice or str(choice.get("src") or "flickr") not in USE_SRCS:
        return None
    key = str(choice.get("flickr_id") or choice.get("url") or choice.get("key") or "")
    if not key:
        return None
    subject = use_subject(choice, subjects)
    shoot = str(choice.get("shoot") or f"photo:{key}")
    row = {"subject": subject, "photo_key": key, "shoot": shoot, "lane": lane, "used_at": iso(now)}
    if draft not in (None, ""):
        row["draft"] = str(draft)
    use_id = new_id("u")
    desk.store.set(PHOTO_USES, use_id, row)
    return {**row, "_id": use_id}


def release_uses(desk: Desk, photo_key: str, draft: int | str) -> int:
    """A reservation is not a use (Quote Desk rule): the rows this draft wrote for a photo it never showed."""
    if not photo_key:
        return 0
    gone = 0
    try:
        for r in desk.store.query(PHOTO_USES, [("photo_key", "==", str(photo_key))]):
            if str(r.get("draft") or "") == str(draft) and r.get("_id"):
                desk.store.delete(PHOTO_USES, r["_id"])
                gone += 1
    except Exception:  # noqa: BLE001 - rotation history is advisory
        return gone
    return gone


def recent_uses(desk: Desk, now: datetime, days: int = 365) -> list[dict]:
    from datetime import timedelta
    cutoff = iso(now - timedelta(days=days)) or ""
    rows = [r for r in desk.seed_uses if str(r.get("used_at") or "") > cutoff]
    try:
        rows += [{k: r.get(k) for k in ("subject", "photo_key", "shoot", "lane", "used_at")}
                 for r in desk.store.query(PHOTO_USES, [("used_at", ">", cutoff)])]
    except Exception:  # noqa: BLE001 - rotation still works on the seed
        pass
    return rows


# ── the helper's API ──────────────────────────────────────────────────────────
LIB_V = 1      # player tiles and stage photos never change under a job; the helper still needs a version


def _paths(job_id: str, slot: str, v: int) -> dict:
    return {"upload": {"full": f"/photos/upload/{job_id}/{slot}?kind=full&v={v}",
                       "thumb": f"/photos/upload/{job_id}/{slot}?kind=thumb&v={v}"},
            "reject": f"/photos/reject/{job_id}/{slot}?v={v}"}


def _mode(card_type: str, src: str) -> dict:
    """How mac/photo_helper.py crops: stage = plain centre, group = team shot (no one-face rule), else one face."""
    card_type = (card_type or "").lower()
    if src == "stock" or card_type == "stage":
        return {"card_type": "stage", "stage": True, "group": False}
    return {"card_type": card_type, "stage": False, "group": card_type == "group"}


def job_key(job: dict) -> str:
    """One job's name in cache/photofetch: id/slot/v."""
    return f"{job.get('id')}/{job.get('slot')}/{job.get('v')}"


def fetch_state(desk: Desk) -> dict:
    try:
        return desk.store.get(CACHE, FETCH_DOC) or {}
    except Exception:  # noqa: BLE001 - no state: the Mac gets every job, as before round 2
        return {}


def engine_fetching(state: dict, now: datetime) -> bool:
    """The engine downloaded through the relay in the last ENGINE_STALE (and its face rails are there)."""
    ran = parse_iso(state.get("ranAt"))
    return bool(state.get("ok")) and ran is not None and now - ran <= ENGINE_STALE


def mac_may(job: dict, state: dict, now: datetime) -> bool:
    """While the engine fetches, the Mac takes a job only when the engine failed it ENGINE_TRIES times or a
    draft slot has waited MAC_GRACE (a slot from before round 2 has no "at": the Mac may take it)."""
    fail = (state.get("fails") or {}).get(job_key(job)) or {}
    if int(fail.get("n") or 0) >= ENGINE_TRIES:
        return True
    if job.get("kind") != "draft":
        return False
    at = parse_iso(job.get("at"))
    return at is None or now - at >= MAC_GRACE


def pending(desk: Desk) -> list[dict]:
    """Every photo job: draft slots newest first, picker tiles, stock frames."""
    out: list[dict] = []
    # Newest drafts first: Firestore would hand them back in document-id string order.
    waiting = desk.store.query(DRAFTS, [("needsPhotos", "==", True)], limit=400)
    waiting.sort(key=lambda d: to_int(d.get("id"), 0), reverse=True)
    for doc in waiting[:JOB_LIMIT]:
        for s in ("1", "2"):
            slot = (doc.get("photos") or {}).get(s)
            want = slot_wants(slot)
            if not want:
                continue
            v = int(slot.get("v") or 1)
            out.append({"id": str(doc["id"]), "slot": s, "v": v, "kind": "draft", "want": want,
                        "url": slot.get("url") or "", "thumb": slot.get("thumb") or "",
                        "flickrId": slot.get("flickrId") or "", "subject": slot.get("subject") or "",
                        "src": slot.get("src") or "", "crop": "5:7", "at": slot.get("at") or "",
                        **_mode(slot.get("cardType") or "", slot.get("src") or ""), **_paths(str(doc["id"]), s, v)})
    for doc in desk.store.query(LIB, [("needsThumbs", "==", True)], limit=20):
        slug = doc.get("_id") or ""
        for p in doc.get("photos") or []:
            if p.get("thumbKey") or p.get("rejected"):
                continue
            pid = safe_id(p.get("flickr_id"))
            if not pid:
                continue
            out.append({"id": f"lib-{slug}", "slot": pid, "v": LIB_V, "kind": "lib", "want": ["thumb"],
                        "url": p.get("url") or "", "thumb": p.get("thumb") or "", "flickrId": pid,
                        "subject": doc.get("name") or "", "src": "flickr", "crop": "5:7",
                        **_mode(str(p.get("card_type") or ""), "flickr"), **_paths(f"lib-{slug}", pid, LIB_V)})
            if len(out) >= JOB_LIMIT * 2:
                break
    cache = stock_cache(desk)
    have = cache.get("keys") or {}
    refused = cache.get("rejected") or {}
    for p in stage_photos():
        k = safe_id(p.get("key"))
        if not k or k in refused or (have.get(k) or {}).get("full"):
            continue
        out.append({"id": "stock", "slot": k, "v": LIB_V, "kind": "stock", "want": ["full", "thumb"],
                    "url": p.get("url") or "", "thumb": p.get("thumb") or "", "flickrId": str(p.get("flickr_id") or ""),
                    "subject": str(p.get("label") or ""), "src": "stock", "crop": "5:7", **_mode("stage", "stock"),
                    **_paths("stock", k, LIB_V)})
    return out


def jobs(desk: Desk) -> dict:
    """GET /photos/jobs, the Mac helper's queue: everything, unless the engine is fetching through the relay,
    when only what the engine could not do (mac_may)."""
    out = pending(desk)
    now = desk.now()
    state = fetch_state(desk)
    if engine_fetching(state, now):
        every = len(out)
        out = [j for j in out if mac_may(j, state, now)]
        set_lanes(desk, {"mac_helper": f"Asked for jobs: {len(out)} for the Mac, {every - len(out)} left to the "
                                       f"engine's relay downloads."})
    else:
        set_lanes(desk, {"mac_helper": f"Asked for jobs: {len(out)} waiting."})
    return {"jobs": out, "at": iso(now)}


def _check_image(data: bytes) -> tuple[str | None, str | None]:
    if not data:
        return None, "Empty body."
    if len(data) > MAX_BYTES:
        return None, "Image is over 12 MB."
    mime = img.sniff(data)
    if mime not in ("image/jpeg", "image/png", "image/webp"):
        return None, "Send JPEG or PNG bytes."
    return mime, None


def upload(desk: Desk, job_id: str, slot: str, kind: str, v: str | None, data: bytes) -> tuple[int, dict]:
    if kind not in ("full", "thumb"):
        return 400, {"error": "kind must be full or thumb."}
    mime, err = _check_image(data)
    if err:
        return 400, {"error": err}
    if job_id == "stock":
        key = safe_id(slot)
        if not stage_photo(key):
            return 404, {"error": f"No stage photo {key}."}
        gcs = img.stock_key(key, kind, mime)
        desk.images.put(gcs, data, mime)
        _mark_stock(desk, key, kind, gcs)
        return 200, {"ok": True, "key": gcs}
    if job_id.startswith("lib-"):
        return _upload_lib(desk, job_id[4:], safe_id(slot), kind, mime, data)
    try:
        draft_id = int(job_id)
    except ValueError:
        return 404, {"error": "Unknown job id."}
    if slot not in ("1", "2"):
        return 400, {"error": "Slot must be 1 or 2."}
    doc = get_draft(desk, draft_id)
    if not doc:
        return 404, {"error": f"Draft {draft_id} not found."}
    cur = (doc.get("photos") or {}).get(slot)
    if not cur or not cur.get("url"):
        return 409, {"error": "That slot is not waiting for a photo."}
    try:
        want_v = int(v) if v not in (None, "") else None
    except ValueError:
        return 400, {"error": "v must be a number."}
    if want_v is None or want_v != int(cur.get("v") or 0):
        return 409, {"error": "Stale photo version: the slot has moved on.", "v": int(cur.get("v") or 0)}
    gcs = img.slot_key(draft_id, int(slot), want_v, kind, mime)
    desk.images.put(gcs, data, mime)

    def fn(d: dict) -> dict | None:
        s = (d.get("photos") or {}).get(slot)
        if not s or int(s.get("v") or 0) != want_v:
            return None
        s = {**s, "has": {**(s.get("has") or {}), kind: True}, "keys": {**(s.get("keys") or {}), kind: gcs}}
        if s["has"].get("full"):
            s["prev"] = None
        photos = dict(d.get("photos") or {})
        photos[slot] = s
        d["photos"] = photos
        d["imgV"] = int(d.get("imgV") or 1) + 1
        return d

    new = mutate_draft(desk, draft_id, fn)
    stored = ((new or {}).get("photos") or {}).get(slot) or {}
    if int(stored.get("v") or 0) != want_v or not (stored.get("has") or {}).get(kind):
        return 409, {"error": "Stale photo version: the slot has moved on."}
    if stored.get("src") == "stock" and stored.get("key") and kind == "full" and not stock_keys(desk, stored["key"]):
        _mark_stock(desk, stored["key"], "full", gcs)
    if (new.get("cards") or {}).get(slot):
        from .graphics import compose_slot       # results/stats: draw the card on the photo that just landed
        note = compose_slot(desk, draft_id, slot)
        if note and kind == "full":
            mutate_draft(desk, draft_id, lambda d: {**d, "imgMsg": note[:200]})
        new = get_draft(desk, draft_id) or new
    return 200, {"ok": True, "imgV": str(new.get("imgV")), "key": gcs}


def _upload_lib(desk: Desk, slug: str, pid: str, kind: str, mime: str, data: bytes) -> tuple[int, dict]:
    doc = desk.store.get(LIB, slug)
    if not doc or not any(safe_id(p.get("flickr_id")) == pid for p in doc.get("photos") or []):
        return 404, {"error": "No such player photo."}
    gcs = img.lib_key(pid, kind, mime)
    desk.images.put(gcs, data, mime)

    def fn(cur: dict | None) -> dict | None:
        if not cur:
            return None
        photos = []
        for p in cur.get("photos") or []:
            if safe_id(p.get("flickr_id")) == pid:
                p = {**p, ("thumbKey" if kind == "thumb" else "fullKey"): gcs}
            photos.append(p)
        cur["photos"] = photos
        cur["needsThumbs"] = any(not p.get("thumbKey") and not p.get("rejected") for p in photos)
        return cur

    desk.store.mutate(LIB, slug, fn)
    return 200, {"ok": True, "key": gcs}


def reject(desk: Desk, job_id: str, slot: str, v: str | None, reason: str) -> tuple[int, dict]:
    reason = desk.scrub(reason or "no reason given", 200)
    if job_id == "stock":
        key = safe_id(slot)

        def fn(cur: dict | None) -> dict:
            doc = dict(cur or {})
            doc["rejected"] = {**(doc.get("rejected") or {}), key: reason}
            return doc
        desk.store.mutate(CACHE, STOCK_DOC, fn)
        return 200, {"ok": True}
    if job_id.startswith("lib-"):
        slug, pid = job_id[4:], safe_id(slot)

        def fn_lib(cur: dict | None) -> dict | None:
            if not cur:
                return None
            photos = [{**p, "rejected": reason} if safe_id(p.get("flickr_id")) == pid else p
                      for p in cur.get("photos") or []]
            cur["photos"] = photos
            cur["needsThumbs"] = any(not p.get("thumbKey") and not p.get("rejected") for p in photos)
            return cur
        desk.store.mutate(LIB, slug, fn_lib)
        return 200, {"ok": True}
    try:
        draft_id = int(job_id)
    except ValueError:
        return 404, {"error": "Unknown job id."}
    if slot not in ("1", "2"):
        return 400, {"error": "Slot must be 1 or 2."}
    doc = get_draft(desk, draft_id)
    if not doc:
        return 404, {"error": f"Draft {draft_id} not found."}
    cur = (doc.get("photos") or {}).get(slot) or {}
    if v not in (None, "") and str(v) != str(cur.get("v")):
        return 409, {"error": "Stale photo version: the slot has moved on.", "v": int(cur.get("v") or 0)}
    gone = str(cur.get("flickrId") or cur.get("url") or "")

    def fn_draft(d: dict) -> dict:
        rej = list(d.get("rejected") or [])
        if gone and gone not in rej:
            rej.append(gone)
        d["rejected"] = rej[-200:]
        notes = list(d.get("rejectNotes") or [])
        notes.append({"id": gone, "reason": reason, "at": iso(desk.now())})
        d["rejectNotes"] = notes[-20:]
        return d

    doc = mutate_draft(desk, draft_id, fn_draft) or doc
    release_uses(desk, gone, draft_id)
    nxt = next_candidate(desk, doc, slot) or event_fallback(desk, doc, slot)
    who = cur.get("subject") or doc.get("photoSubject") or "this subject"
    msg = "" if nxt else f"No usable photo of {who} left: the photo rails turned down {len(doc.get('rejected') or [])}."
    new = assign(desk, draft_id, slot, nxt, msg=msg)
    if not nxt:
        log_gap(desk, draft_id, slot, msg)
    if nxt:
        record_use(desk, nxt, "story second" if slot == "2" else "story", doc.get("subjects") or [], desk.now(),
                   draft=draft_id)
    nslot = ((new or {}).get("photos") or {}).get(slot) or {}
    return 200, {"ok": True, "next": ({"url": nslot.get("url"), "v": nslot.get("v")} if nxt else None)}


def lib_has_thumb(photo: dict) -> bool:
    return bool(photo.get("thumbKey"))


def bytes_for(desk: Desk, key: str | None) -> tuple[bytes, str] | None:
    if not key:
        return None
    return desk.images.get(key)


def any_bytes(desk: Desk, keys: list[Any]) -> tuple[bytes, str] | None:
    for k in keys:
        got = bytes_for(desk, k) if k else None
        if got:
            return got
    return None


# ── two photos on every card (photos lane, round 2) ──────────────────────────
def card_region(doc: dict, idx: Any = None) -> str:
    """The VCT league a draft's event frames come from: its team's (news.photos.fallback_region), else the one
    league its words name ("Xipto Esports back in VCT Pacific"), else "" (recent VCT events)."""
    try:
        region = news_photos.fallback_region(doc.get("subjects") or [], idx, str(doc.get("photoSubject") or ""))
    except Exception:  # noqa: BLE001 - the words may still name the league
        region = ""
    return region or news_photos.region_in_text(doc.get("title"), doc.get("headline"), doc.get("caption"))


def event_fallback(desk: Desk, doc: dict, slot_no: str, idx: Any = None) -> dict | None:
    """An event frame for an empty slot: never one this card shows, refused or already showed, another shoot
    than the other image while one is left; its league's arena first, then recent VCT events."""
    photos = doc.get("photos") or {}
    other = photos.get("2" if str(slot_no) == "1" else "1") or None
    if idx is None:
        try:
            idx = desk.roster_index()[0]        # built once per process: the teams' own leagues
        except Exception:  # noqa: BLE001 - the flags still name a league
            idx = None
    skip = excluded_ids(doc)
    for k in ("flickrId", "url", "key"):
        if isinstance(other, dict) and other.get(k):
            skip.add(str(other[k]))
    refused = set((stock_cache(desk).get("rejected") or {}).keys())
    rows = news_photos.event_rows(card_region(doc, idx), str(doc.get("itemKey") or doc.get("id") or ""),
                                  str((other or {}).get("subject") or doc.get("photoSubject") or ""))
    free = [r for r in rows if str(r.get("key")) not in refused and
            not ({str(r.get("flickr_id")), str(r.get("url")), str(r.get("key"))} & skip)]
    other_shoot = str((other or {}).get("shoot") or "")
    best = next((r for r in free if str(r.get("shoot") or "") != other_shoot), None) or (free[0] if free else None)
    if best is None:
        return None
    return {**best, "why": f"{best.get('label') or 'an event photo'}: nothing of the card's own was left"}


def log_gap(desk: Desk, draft_id: Any, slot_no: str, why: str) -> None:
    """A card left with one image: in health, so it never goes unnoticed (George, 14 Dec 2026)."""
    record_errors(desk, [{"source": "photos", "error": f"Draft {draft_id} has no image {slot_no}: "
                                                         f"{why or 'no photo of any kind was left'}"}])


def _empty(slot: Any) -> bool:
    return not isinstance(slot, dict) or not (slot.get("url") or slot.get("flickrId") or served_key(slot))


def fill_gaps(desk: Desk, now: datetime, idx: Any = None, limit: int = 12) -> tuple[int, list[str]]:
    """Every news, results, stats and clip draft on the board with an empty slot gets an event frame there
    (a clip's image 1 is its video frame). Returns (slots filled, notes for the slots nothing could fill).
    A slot waiting on a queued New photo is left to it, and a stats performer card's slot too: it shows the
    player's own photo or the draft stays held (desk/stats.py)."""
    cutoff = iso(now - timedelta(days=GAP_DAYS)) or ""
    try:
        rows = desk.store.query(DRAFTS, [("createdAt", ">=", cutoff)],
                                fields=("id", "photos", "lane", "column", "pending", "createdAt", "cards",
                                        "category", "hasVideo", "format"))
    except Exception:  # noqa: BLE001 - the next tick sweeps again
        return 0, []
    filled, missed = 0, []
    for row in sorted(rows, key=lambda r: to_int(r.get("id"), 0), reverse=True):
        if filled >= limit:
            break
        lane = desk_lane(row)       # older drafts keep their source lane (x, rss, manual): read as the page does
        if lane not in GAP_LANES or str(row.get("column") or "") in GAP_COLUMNS_SKIPPED:
            continue
        photos = row.get("photos") or {}
        waiting = set((row.get("pending") or {}).get("newphoto") or [])
        slots = [s for s in ("1", "2") if _empty(photos.get(s)) and s not in waiting]
        if lane == "clips":
            slots = [s for s in slots if s == "2"]
        if lane == "stats":     # a performer card is the player's own photo or it stays held (George, 30 Sep)
            cards = row.get("cards") or {}
            slots = [s for s in slots if not (cards.get(s) and (cards.get(s) or {}).get("kind") != "chart")]
        if not slots:
            continue
        doc = get_draft(desk, to_int(row.get("id"), 0))
        if not doc:
            continue
        for s in slots:
            choice = event_fallback(desk, doc, s, idx)
            if choice is None:
                missed.append(f"#{doc['id']} image {s}")
                if s not in (doc.get("photoGap") or []):      # logged once, not every tick
                    log_gap(desk, doc["id"], s, "every event frame is refused or already on this card")
                    mutate_draft(desk, doc["id"], lambda d, s=s: {**d, "photoGap": sorted({*(d.get("photoGap") or []), s})})
                continue
            doc = assign(desk, doc["id"], s, choice) or doc
            record_use(desk, choice, "story second" if s == "2" else "story", doc.get("subjects") or [], now,
                       draft=doc["id"])
            if (doc.get("cards") or {}).get(s) and served_key((doc.get("photos") or {}).get(s)):
                from .graphics import compose_slot          # results/stats: the card on a stock frame already cached
                compose_slot(desk, doc["id"], s)
            filled += 1
    return filled, missed
