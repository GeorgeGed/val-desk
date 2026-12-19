"""Photo bytes: the engine's own downloads through the relay (desk/photofetch.py), George's Mac as the fallback.

Flickr's CDN refuses Google Cloud. Since round 2 the engine fetches through the val-desk-relay Worker and crops
with the same face rails each tick; the Mac helper (mac/photo_helper.py) reads the same queue. Since round 3 the
Mac gets every job at once (the 6-minute MAC_GRACE wait is gone): whichever lands first fills the slot and the
other's upload is turned away as stale.

Round 3 (George, 18 Dec 2026: "I can't not have photos immediately"): a card is stored with bytes in both slots.
A banked photo (desk/bank.py) or a logo card has them at once; any other photo shows a stand-in (the team's logo
card, else an event frame already in the bucket) until its own bytes land (stand_ins, put_stand_ins, sweep).

GET  /photos/jobs                         slots with a URL and no bytes, player-picker thumbnails, stage photos
POST /photos/upload/<id>/<slot>?kind=full|thumb&v=<v>   raw JPEG (or PNG) body
POST /photos/reject/<id>/<slot>?v=<v>     {reason}: the slot moves on to the next candidate

<id> is a draft id, "lib-<name slug>" (slot = photo id), "bank-<subject id>" (slot = photo id) or "stock"
(slot = stage photo key).
Every job carries its own upload and reject paths, so the helper never builds one.

Every news, results, stats and clip card ends with two photos (George, 14 Dec 2026): a slot left with nothing
gets an event frame (event_fallback, fill_gaps), and a card that still has one image is logged in health.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from news import photos as news_photos

from . import bank
from . import images as img
from . import logos, lplogos
from . import photoinfo, previews
from .context import Desk
from .drafts import (choice_id, desk_lane, get_draft, get_extras, mutate_draft, needs_photos, photo_ids, replace_slot,
                     served_key, set_extras, slot_from_choice, slot_wants, slot_with_bytes)
from .ops import new_id, record_errors, set_lanes
from .store import CACHE, DRAFTS, LIB, PHOTO_USES
from .util import iso, parse_iso, safe_id, to_int

MAX_BYTES = 12 * 1024 * 1024
STOCK_DOC = "stock"
JOB_LIMIT = 60
FETCH_DOC = "photofetch"        # cache/photofetch: the engine's own downloads (desk/photofetch.py)
MAC_GRACE = timedelta(0)        # round 3: the Mac gets every job at once (it was 6 minutes)
ENGINE_TRIES = 2                # kept for the old answer's wording; nothing waits on it now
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
def ready_slot(desk: Desk, choice: dict, v: int, src: str | None = None, view: Any = None) -> dict | None:
    """A slot for this choice; already filled when its bytes are on hand (cached stage photo, user photo, lib full,
    a logo card, a banked crop of this photo). Every slot carries its contract 1 fields (desk/photoinfo.py)."""
    if not choice.get("gcs_key"):
        banked = (view or bank.View(desk)).keys(choice)
        if banked:
            choice = {**choice, "gcs_key": banked["full"], "gcs_thumb": banked["thumb"], "banked": True}
    if choice.get("gcs_key"):
        slot = slot_with_bytes(src or str(choice.get("src") or "user"), v, str(choice["gcs_key"]),
                               str(choice.get("gcs_thumb") or choice["gcs_key"]),
                               flickrId=choice.get("flickr_id"), subject=choice.get("subject"),
                               title=choice.get("title"), event=choice.get("event"), shoot=choice.get("shoot"),
                               owner=choice.get("owner"), key=choice.get("key"), cardType=choice.get("card_type"))
        slot["url"] = str(choice.get("url") or "")
        slot["thumb"] = str(choice.get("thumb") or "")
        if choice.get("banked"):
            slot["banked"] = True
        return photoinfo.stamp(slot, choice)
    slot = slot_from_choice(choice, v, src)
    if slot is None:
        return None
    if slot["src"] == "stock" and slot.get("key"):
        cached = stock_keys(desk, slot["key"])
        if cached:
            slot["has"] = {"full": True, "thumb": True}
            slot["keys"] = {"full": cached["full"], "thumb": cached.get("thumb") or cached["full"]}
    if slot_wants(slot):
        slot["at"] = iso(desk.now())        # when it started waiting
    return photoinfo.stamp(slot, choice)


def assign(desk: Desk, draft_id: int, slot_no: str, choice: dict | None, *, msg: str = "",
           set_by: str = "") -> dict | None:
    """Put a photo (or nothing, with a message) in a slot. Returns the stored draft. `set_by="george"` marks a
    slot George chose by hand: no pick made again replaces it (ROUND3 contract 2)."""
    plan: dict = {}
    if choice:
        cur = get_draft(desk, draft_id)
        if cur:
            plan = stand_ins(desk, cur, {slot_no: choice})

    def fn(doc: dict) -> dict:
        v = int(doc.get("imgV") or 1) + 1
        if choice:
            slot = ready_slot(desk, choice, v)
            if slot is not None and set_by:
                slot["photoSetBy"] = set_by
            doc = replace_slot(doc, slot_no, slot)
            doc["photos"] = put_stand_ins(doc.get("photos") or {}, plan)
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
                        "prev": {"full": served_key(old, "full"), "thumb": served_key(old, "thumb")},
                        "prevInfo": photoinfo.info(old), "prevKey": shown_key(old)}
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


def second_stand_in(c: dict, slot: dict | None) -> bool:
    """Someone standing in for the card's subject beside another stand-in in the other image (news.photos lists a
    pick's stand-ins as "crew"): one stand-in per card (19 Dec 2026, #533: LOUD's coaches Bati and Romanilly)."""
    if not slot or str(c.get("card_type") or "") == "stage" or str(slot.get("cardType") or "") == "stage":
        return False
    crew = {str(x).strip().lower() for x in c.get("crew") or []}
    return str(c.get("subject") or "").strip().lower() in crew and \
        str(slot.get("subject") or "").strip().lower() in crew


def same_shoot(c: dict, slot: dict | None) -> bool:
    """The same subject from the same shoot as the other image: not a second picture (photos lane). Nor is any
    photo of someone the post only names in passing (news.photos marks it "passing") beside that person
    (George, 18 Dec 2026, #475: Kicks in both images), nor a second stand-in (second_stand_in)."""
    if not slot or str(c.get("card_type") or "") == "stage" or str(slot.get("cardType") or "") == "stage":
        return False
    shoot, subject = str(c.get("shoot") or ""), str(c.get("subject") or "").strip().lower()
    if c.get("passing") and subject and subject == str(slot.get("subject") or "").strip().lower():
        return True
    if second_stand_in(c, slot):
        return True
    return bool(shoot) and shoot == str(slot.get("shoot") or "") and \
        subject == str(slot.get("subject") or "").strip().lower()


def next_candidate(desk: Desk, doc: dict, slot: str | None = None, frames: bool = True) -> dict | None:
    """The best stored candidate not yet shown, used or refused for this draft; it leaves the list.
    Drafts whose two slots show two different people (results, stats) keep one list per slot
    (draftx.slotCandidates), so slot 2 never falls back to slot 1's person. Otherwise, with `slot`,
    never the other image's subject from the same shoot (those stay for later). `frames=False` passes over
    the arena and event frames, which stay in the list: a list stored by an older picker is mostly arenas,
    and a fresh look (the tick's New photo) comes first (board.new_photo, photos10)."""
    from . import alternatives  # noqa: PLC0415 - alternatives reads this module's helpers

    def servable(c: dict) -> bool:
        return frames or not alternatives.is_frame(c)
    extras = get_extras(desk, doc["id"])
    per_slot = extras.get("slotCandidates") if isinstance(extras.get("slotCandidates"), dict) else None
    if per_slot is not None and slot in ("1", "2"):
        cands = [c for c in (per_slot.get(slot) or []) if isinstance(c, dict)]
        skip = excluded_ids(doc)
        fresh = [c for c in cands if choice_id(c) and choice_id(c) not in skip]
        for c in fresh:
            if servable(c):
                set_extras(desk, doc["id"], {"slotCandidates": {**per_slot, slot: [k for k in fresh if k is not c]}})
                return c
        if len(fresh) != len(cands):
            set_extras(desk, doc["id"], {"slotCandidates": {**per_slot, slot: fresh}})
        return None
    cands = [c for c in (extras.get("candidates") or []) if isinstance(c, dict)]
    skip = excluded_ids(doc)
    other = ((doc.get("photos") or {}).get("2" if str(slot) == "1" else "1") or None) if slot in ("1", "2") else None
    for i, c in enumerate(cands):
        if choice_id(c) and choice_id(c) not in skip and not same_shoot(c, other) and servable(c):
            left = [k for j, k in enumerate(cands) if j != i and choice_id(k) and choice_id(k) not in skip]
            set_extras(desk, doc["id"], {"candidates": left})
            return c
    left = [k for k in cands if choice_id(k) and choice_id(k) not in skip]
    if len(left) != len(cands):
        set_extras(desk, doc["id"], {"candidates": left})
    return None


def lean_choice(c: dict) -> dict:
    keep = ("src", "url", "thumb", "flickr_id", "owner", "shoot", "title", "event", "taken_at", "w", "h",
            "portrait", "frontal", "subject", "lenient", "key", "label", "category", "card_type", "tier", "why",
            "caption", "check", "passing", "crew")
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
PREVIEW_V = 2  # a player tile asks for a small rendition since 18 Dec 2026 (desk/previews.py): a new version, so
               # the backoff its _k refusals earned in cache/photofetch does not hold it back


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
    """Round 3: the Mac may take every job at once. Before, it waited MAC_GRACE (6 minutes) or ENGINE_TRIES engine
    failures while the engine fetched through the relay, and cards sat on "Photo on its way" (median 6.3 minutes
    from storage to the Mac's first look, p90 3.4 hours, 14-18 Dec 2026)."""
    return True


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
            # A tile is a preview: its 1024 px rendition (_b), never the _k that Flickr's CDN 429s while a photo
            # is cold (George, 18 Dec 2026, #520). The Mac gets the same URL; the engine also tries the _c.
            small = previews.sources({**p, "src": "flickr"})
            out.append({"id": f"lib-{slug}", "slot": pid, "v": PREVIEW_V, "kind": "lib", "want": ["thumb"],
                        "url": (small[0] if small else p.get("url")) or "", "thumb": p.get("thumb") or "",
                        "flickrId": pid, "subject": doc.get("name") or "", "src": "flickr", "crop": "5:7",
                        **_mode(str(p.get("card_type") or ""), "flickr"), **_paths(f"lib-{slug}", pid, PREVIEW_V)})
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
    # The bank last and a few at a time: it fills ahead of the stories and never delays a card (desk/bank.py).
    out += bank.jobs(desk)
    return out


def jobs(desk: Desk) -> dict:
    """GET /photos/jobs, the Mac helper's queue: every job at once (round 3). The engine's relay downloads work
    the same card jobs; whichever lands first fills the slot and the other's upload is turned away as stale.
    Picker tiles (lib jobs) stay with the engine while it fetches through the relay: it makes them the moment
    the Photos panel asks (desk/previews.py), and the Mac waking up is not needed for a preview."""
    out = pending(desk)
    now = desk.now()
    if engine_fetching(fetch_state(desk), now):
        out = [j for j in out if j.get("kind") != "lib"]
    banked = sum(1 for j in out if j.get("kind") == "bank")
    set_lanes(desk, {"mac_helper": f"Asked for jobs: {len(out) - banked} waiting"
                                   + (f", {banked} for the photo bank." if banked else ".")})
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
    if job_id.startswith("bank-"):
        return bank.upload(desk, job_id[5:], safe_id(slot), kind, mime, data)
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
    face, score = ("", 0.0)
    if cur.get("check") != "face" and cur.get("photoSetBy") != "george":
        from . import facematch                 # ROUND3 contract 5: the face must be the person's (faceMatch)
        face, score = facematch.verdict_for(desk, cur, data)
        if face == "mismatch":
            reason = f"the face does not match {cur.get('subject')}'s reference face ({score:.2f})"
            reject(desk, job_id, slot, str(want_v), reason)
            return 409, {"error": f"Turned down: {reason}.", "v": want_v}
    gcs = img.slot_key(draft_id, int(slot), want_v, kind, mime)
    desk.images.put(gcs, data, mime)

    def fn(d: dict) -> dict | None:
        s = (d.get("photos") or {}).get(slot)
        if not s or int(s.get("v") or 0) != want_v:
            return None
        s = {**s, "has": {**(s.get("has") or {}), kind: True}, "keys": {**(s.get("keys") or {}), kind: gcs}}
        if face == "match":
            s["check"] = "face"
        if s["has"].get("full"):
            s["prev"] = None                    # the stand-in (or the last photo) gives way to the photo itself
            s.pop("prevInfo", None)
            s.pop("prevKey", None)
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
    if kind == "full":
        # A tile's job fetches a preview-sized rendition since 18 Dec 2026 (desk/previews.py), and the Mac helper
        # uploads a full card from whatever it fetched: an upscaled 1024 px is not kept as the photo. A pick
        # downloads the photo itself at full size (photooptions.set_photo).
        return 200, {"ok": True, "key": "", "kept": "thumb only"}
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
    if job_id.startswith("bank-"):
        return bank.reject(desk, job_id[5:], safe_id(slot), reason)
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
    if cur.get("photoSetBy") == "george":
        # George picked this one: the desk never swaps in a photo he did not choose. The stand-in stays on screen.
        msg = f"The photo you picked could not be used ({reason}). Pick another in the photo options."
        assign(desk, draft_id, slot, None, msg=msg[:200])
        return 200, {"ok": True, "next": None}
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


def _own_image(c: Any) -> bool:
    """Image 1 shows the card's own subject (not empty, not an arena or event frame): only then may image 2 be a
    team the headline names. #468 (LEONES, no card) would otherwise lead with its opponent YFP's logo."""
    from . import alternatives  # noqa: PLC0415 - alternatives reads this module's helpers
    return isinstance(c, dict) and bool(c) and not alternatives.is_frame(c)


def logo_fallback(desk: Desk, doc: dict, slot_no: str, idx: Any = None) -> dict | None:
    """The team's logo card for an empty slot (round 3, George 18 Dec 2026: "if we don't have a second photo for
    one of the players... we would need to kind of utilize those logos"): the slot subject's team, then any team
    on the card, never the logo the other image shows. None when no team on the card has a card in the pack."""
    photos = doc.get("photos") or {}
    other = photos.get("2" if str(slot_no) == "1" else "1") or None
    idx = _roster_idx(desk, idx)
    cur = photos.get(str(slot_no)) or {}
    subject = str(cur.get("subject") or "") or str((doc.get("slotSubjects") or {}).get(str(slot_no)) or "") or \
        (str(doc.get("secondSubject") or "") if str(slot_no) == "2" else "") or str(doc.get("photoSubject") or "")
    taken = {option_key(other), shown_key(other)} | {f"logo:{x[5:]}" for x in excluded_ids(doc) if x.startswith("logo:")}
    taken |= {x for x in excluded_ids(doc) if x.startswith("logo:")}
    for code in logo_codes(doc, subject, idx, desk, headline=str(slot_no) == "2" and _own_image(other)):
        if f"logo:{code}" in taken:
            continue
        got = logos.choice(desk, code)
        if got:
            return {**got, "why": f"{logos.team_name(code, desk)}'s logo card: no other photo of the card's own "
                                  f"was left"}
    return None


def event_fallback(desk: Desk, doc: dict, slot_no: str, idx: Any = None, logo: bool = True) -> dict | None:
    """What fills an empty slot: the person's own banked photo or the official post's own image, then the team's
    logo card (logo_fallback, round 3), then the event's own art (desk/alternatives.py, George 19 Dec 2026: "the
    arena shots suck we need alternatives"), and only then an event frame: never one this card shows, refused or
    already showed, another shoot than the other image while one is left; its league's arena first, then recent
    VCT events."""
    from . import alternatives  # noqa: PLC0415 - alternatives reads this module's helpers

    photos = doc.get("photos") or {}
    other = photos.get("2" if str(slot_no) == "1" else "1") or None
    if idx is None:
        try:
            idx = desk.roster_index()[0]        # built once per process: the teams' own leagues
        except Exception:  # noqa: BLE001 - the flags still name a league
            idx = None
    try:
        got = alternatives.for_empty_slot(desk, doc, slot_no, idx, phase="before")
    except Exception:  # noqa: BLE001 - the logo card or an event frame still fills the slot
        got = None
    if got:
        return got
    if logo:
        try:
            got = logo_fallback(desk, doc, slot_no, idx)
        except Exception:  # noqa: BLE001 - an event frame still fills the slot
            got = None
        if got:
            return got
    try:
        got = alternatives.for_empty_slot(desk, doc, slot_no, idx, phase="after", region=card_region(doc, idx))
    except Exception:  # noqa: BLE001
        got = None
    if got:
        return got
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


# ── stand-ins (ROUND3 contract 2) ─────────────────────────────────────────────
shown_key = photoinfo.shown_key
option_key = photoinfo.option_key


def _on_hand(desk: Desk, c: dict, view: Any) -> bool:
    """This choice's own bytes are already in the bucket (a card stores it with them)."""
    if c.get("gcs_key"):
        return True
    if str(c.get("src") or "") == "stock" or str(c.get("card_type") or "") == "stage":
        return bool(c.get("key") and stock_keys(desk, safe_id(c["key"])))
    return bool(view.keys(c))


def _roster_idx(desk: Desk, idx: Any) -> Any:
    if idx is not None:
        return idx
    try:
        return desk.roster_index()[0]
    except Exception:  # noqa: BLE001 - without the roster, the stand-in is an event frame
        return None


def _person_code(name: Any, idx: Any, team_code: Any = "", desk: Desk | None = None) -> str | None:
    from news.roster import find_person  # noqa: PLC0415
    code = logos.code_of(str(team_code or ""), idx, desk) if team_code else None
    if code:
        return code
    row = find_person(str(name or ""), idx) if idx and name else None
    return logos.code_of(str((row or {}).get("team_code") or ""), idx, desk) if row and row.get("team_code") else None


def logo_codes(doc: dict, subject: Any = "", idx: Any = None, desk: Desk | None = None,
               headline: bool = False) -> list[str]:
    """Teams with a logo card for a slot: its own subject's team first, then every team on the card, then (for
    image 2, `headline`) the teams the card's headline names: #503 "Gentle Mates beat BBL 2-0 in Project Blender
    Phase 3..." had only Gentle Mates as a subject, and an arena beside its logo (coordinator, 19 Dec 2026). The
    desk's own headline only, never the title: an unwritten card's title is the post's own words ("A NOVA KEYD
    STARS" is Portuguese for "the new Keyd Stars", not Nova Esports). Never a no-subject card's headline teams:
    those keep the arena (18 Dec 2026). With a desk, Liquipedia logo cards count too."""
    out: list[str] = []

    def add(code: str | None) -> None:
        if code and code not in out:
            out.append(code)
    s = str(subject or "").strip()
    if s.lower().startswith("team:"):
        add(logos.code_of(s[5:], idx, desk))
    elif s:
        add(_person_code(s, idx, "", desk))
    for sub in doc.get("subjects") or []:
        if not isinstance(sub, dict):
            continue
        if sub.get("kind") == "team":
            add(logos.code_of(sub, idx, desk))
        elif sub.get("kind") == "person":
            add(_person_code(sub.get("handle") or sub.get("name"), idx, sub.get("team_code"), desk))
    if headline and idx is not None and lplogos.own_subject(doc):
        from news import eventteams  # noqa: PLC0415
        try:
            for t in eventteams.teams_in_text(str(doc.get("headline") or ""), idx):
                add(logos.code_of(t, idx, desk))
        except Exception:  # noqa: BLE001 - the card's subjects still stand
            pass
    return out


def _event_stand_in(desk: Desk, doc: dict, slot_no: str, avoid: set[str], idx: Any) -> dict | None:
    cache = stock_cache(desk)
    have, refused = cache.get("keys") or {}, set((cache.get("rejected") or {}).keys())
    rows = news_photos.event_rows(card_region(doc, idx), str(doc.get("itemKey") or doc.get("id") or ""))
    for r in rows:
        k = safe_id(r.get("key"))
        got = have.get(k) or {}
        if k and got.get("full") and k not in refused and f"event:{k}" not in avoid:
            return {"full": got["full"], "thumb": got.get("thumb") or got["full"], "key": f"event:{k}",
                    "info": photoinfo.derive({**r, "src": "stock"})}
    return None


def stand_ins(desk: Desk, doc: dict, choices: dict, idx: Any = None) -> dict:
    """{slot: {full, thumb, key, info}} for each chosen photo whose own bytes are not on hand: the slot subject's
    team logo card, else another team's on the card, else an event frame already in the bucket. Never what the
    other image shows or stands in with. Computed outside the draft's transaction; put_stand_ins applies it.
    A chosen photo's banked crop is looked at for a face here (bank.View(check=True)), outside the transaction,
    so the ready_slot inside it never stores one that fails (19 Dec 2026, #546)."""
    idx = _roster_idx(desk, idx)
    view = bank.View(desk, check=True)
    photos = doc.get("photos") or {}
    out: dict[str, dict] = {}
    for slot_no in ("1", "2"):
        c = choices.get(slot_no)
        if not isinstance(c, dict) or _on_hand(desk, c, view):
            continue
        other_no = "2" if slot_no == "1" else "1"
        other = choices.get(other_no) if isinstance(choices.get(other_no), dict) else photos.get(other_no)
        avoid = {si["key"] for si in out.values()} | {option_key(other), shown_key(other)
                                                      if not isinstance(choices.get(other_no), dict) else ""}
        got = None
        try:
            for code in logo_codes(doc, c.get("subject"), idx, desk):
                if f"logo:{code}" in avoid:
                    continue
                k = logos.keys(desk, code)
                if k:
                    got = {"full": k["full"], "thumb": k["thumb"], "key": f"logo:{code}",
                           "info": logos.info(code, desk)}
                    break
            if got is None:
                got = _event_stand_in(desk, doc, slot_no, avoid, idx)
        except Exception:  # noqa: BLE001 - a card without a stand-in still lands; the sweep tries again
            got = None
        if got:
            out[slot_no] = got
    return out


def put_stand_ins(photos: dict, plan: dict) -> dict:
    """The planned stand-ins on slots that still wait for their own bytes and show nothing (pure)."""
    out = dict(photos or {})
    for slot_no, si in (plan or {}).items():
        s = out.get(slot_no)
        if not isinstance(s, dict) or not slot_wants(s) or served_key(s):
            continue
        out[slot_no] = {**s, "prev": {"full": si["full"], "thumb": si["thumb"]}, "prevInfo": si["info"],
                        "prevKey": si["key"]}
    return out


def _as_choice(slot: dict) -> dict:
    return {"src": slot.get("src") or "flickr", "subject": slot.get("subject") or "", "key": slot.get("key") or "",
            "flickr_id": slot.get("flickrId") or "", "card_type": slot.get("cardType") or "",
            "url": slot.get("url") or ""}


def sweep_stand_ins(desk: Desk, idx: Any = None, limit: int = JOB_LIMIT) -> tuple[int, int]:
    """Every waiting slot that shows nothing: its own banked crop when the bank has it now, else a stand-in.
    Catches the lanes that store slots without one, and the drafts from before round 3. Returns
    (slots filled from the bank, stand-ins put)."""
    try:
        waiting = desk.store.query(DRAFTS, [("needsPhotos", "==", True)], limit=400)
    except Exception:  # noqa: BLE001 - the next tick sweeps again
        return 0, 0
    waiting.sort(key=lambda d: to_int(d.get("id"), 0), reverse=True)
    view = bank.View(desk, check=True)      # a banked crop is looked at for a face before it fills a slot
    idx = _roster_idx(desk, idx)
    from_bank = put = 0
    for doc in waiting[:limit]:
        photos = doc.get("photos") or {}
        need = {s: photos[s] for s in ("1", "2") if isinstance(photos.get(s), dict) and slot_wants(photos[s])}
        if not need:
            continue
        banked = {s: view.keys(_as_choice(slot)) for s, slot in need.items()}
        banked = {s: k for s, k in banked.items() if k}
        bare = {s: _as_choice(slot) for s, slot in need.items() if s not in banked and not served_key(slot)}
        plan = stand_ins(desk, doc, bare, idx) if bare else {}
        if not banked and not plan:
            continue
        versions = {s: int(slot.get("v") or 0) for s, slot in need.items()}

        def fn(d: dict, banked=banked, plan=plan, versions=versions) -> dict | None:
            ph = dict(d.get("photos") or {})
            changed = False
            for s, k in banked.items():
                cur = ph.get(s)
                if not isinstance(cur, dict) or int(cur.get("v") or 0) != versions[s] or not slot_wants(cur):
                    continue
                ph[s] = {**cur, "has": {"full": True, "thumb": True}, "keys": {"full": k["full"], "thumb": k["thumb"]},
                         "prev": None, "banked": True}
                ph[s].pop("prevInfo", None)
                ph[s].pop("prevKey", None)
                changed = True
            fresh = {s: si for s, si in plan.items()
                     if isinstance(ph.get(s), dict) and int(ph[s].get("v") or 0) == versions.get(s)}
            if fresh:
                before = {s: (ph.get(s) or {}).get("prevKey") for s in fresh}
                ph = put_stand_ins(ph, fresh)
                changed = changed or any((ph.get(s) or {}).get("prevKey") != before[s] for s in fresh)
            if not changed:
                return None
            d["photos"] = ph
            d["imgV"] = int(d.get("imgV") or 1) + 1
            d["needsPhotos"] = needs_photos(d)
            return d
        got = mutate_draft(desk, doc["id"], fn)
        if got:
            from_bank += sum(1 for s in banked if ((got.get("photos") or {}).get(s) or {}).get("banked"))
            put += sum(1 for s in plan if ((got.get("photos") or {}).get(s) or {}).get("prevKey") == plan[s]["key"])
            for s in banked:
                if (got.get("cards") or {}).get(s):
                    from .graphics import compose_slot      # results/stats: draw the card on the banked photo
                    compose_slot(desk, doc["id"], s)
    return from_bank, put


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
