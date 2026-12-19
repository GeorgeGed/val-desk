"""The photo bank (photos lane, round 3): ready 5:7 crops of the people and teams the desk writes about, made
before any card needs them (George, 18 Dec 2026: "I can't not have photos immediately").

Why: Flickr's CDN refuses the big sizes of a photo nobody asked for lately (HTTP 429 from the origin on a
CloudFront miss, per photo, 5 minutes to 4.6 hours; measured 18 Dec 2026, docs/lanes/photos3.md). A photo
downloaded hours before a story breaks is never in that race.

Who: anyone a draft named in the last RECENT_DAYS days first (newest first), then every player of the 2027
Kickoff field (George's logo pack, ROUND3 contract 7), then the field's teams.

How:
  plan()     each full-sweep tick plans PLAN_PER_TICK subjects with the same search and identity rules as the picker's player
             tiles (news.photos.search_player_photos) and keeps up to PER_SUBJECT photos from different shoots
             that the desk has not used for that subject, best first. A subject is planned again after
             REPLAN_DAYS, or sooner once its banked photos are used up.
  jobs()     the Mac helper downloads and crops them through /photos/jobs: "bank-<doc id>" jobs (slot = photo id),
             at most JOBS_PER_LIST per listing and after every card's own jobs, so the bank fills at a polite pace
             and never delays a card.
  upload()   the crop lands in bank/<photo id>-{full,thumb}.jpg.
  View       a card's pick prefers a banked photo of the same subject, kind and tier among the candidates the
             rules already allowed (desk/photopick.prefer_banked), and photojobs.ready_slot takes its bytes from
             here: the card is stored with them.
  Faces      a one-person crop must show the caption's person (desk/facecrop.portrait_refusal; 19 Dec 2026, #546:
             the Mac helper had banked "Meteor of T1 is seen onstage", T1 walking on with their backs to the
             camera). The engine looks at every one-person crop as it lands (upload), at the ones banked before
             the rule a few per tick (recheck), and at a crop a pick is about to use (View(check=True)); a crop
             that fails is marked rejected, one that passes carries rails = facecrop.RAILS.

bank/<doc id>: {subject, name, kind, rank, plannedAt, want, photos: [{flickr_id, url, thumb, owner, shoot, title,
event, caption, card_type, tier, taken_at, fullKey, thumbKey, rejected, rails, at}]}
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta
from typing import Any

from news import photos as news_photos
from news import roster as news_roster


def find_person(name: Any, idx: Any) -> dict | None:
    try:
        return news_roster.find_person(name, idx)
    except (KeyError, TypeError, AttributeError):    # a bare index: the roster did not build
        return None


def find_team(name: Any, idx: Any) -> dict | None:
    try:
        return news_roster.find_team(name, idx)
    except (KeyError, TypeError, AttributeError):
        return None

from . import facecrop
from . import images as img
from . import logos
from .context import Desk
from .store import CACHE, DRAFTS, PHOTO_USES
from .util import iso, parse_iso, safe_id, slug

BANK = "bank"
QUEUE_DOC = "bankqueue"          # cache/bankqueue: {at, todo: [{subject, name, kind}], planned: {doc id: iso}}
QUEUE_TTL = timedelta(hours=1)
PER_SUBJECT = 4                  # two cards' worth: rotation never repeats a photo or a shoot per subject
KEEP_MAX = 8                     # downloaded photos stay banked after a re-plan, up to this many per subject
PLAN_PER_TICK = 3                # subjects per full-sweep tick (every 10 minutes), up to 8 Flickr calls each
REPLAN_DAYS = 7
RECENT_DAYS = 14
JOBS_PER_LIST = 3                # the helper asks every 60 s: at most 180 bank downloads an hour
QUEUE_MAX = 600
PLAN_SECONDS = 25                # one subject's searches at Flickr's pace, with room to spare
FACES_DOC = "bankfaces"          # cache/bankfaces: {rails, done, checked, refused, at}: the sweep after a rails change
FACE_SWEEP_S = 8.0               # a tick's share of that sweep (a crop: one bucket read and one detection)


def subject_key(subject: Any) -> str:
    """The rotation subject (photojobs.use_subject): lowercase handle or team:<lowercase name>."""
    return str(subject or "").strip().lower()


def doc_id(subject: Any) -> str:
    return safe_id(slug(subject_key(subject)), 80)


def _person_entry(row: dict) -> dict:
    handle = str(row.get("handle") or "")
    return {"subject": handle.lower(), "name": handle, "kind": "person"}


def _team_entry(row: dict) -> dict:
    name = str(row.get("name") or "")
    return {"subject": f"team:{name.lower()}", "name": name, "kind": "team"}


def _resolve(sub: Any, idx: Any) -> dict | None:
    """A draft's subject as a bank entry, through the roster only (round 3: never a guessed name)."""
    if isinstance(sub, dict):
        name = str(sub.get("handle") or sub.get("name") or "").strip()
        kind = str(sub.get("kind") or "")
    else:
        name, kind = str(sub or "").strip(), ""
    if not name:
        return None
    if name.lower().startswith("team:"):
        name, kind = name[5:].strip(), "team"
    if kind != "team":
        row = find_person(name, idx)
        if row and row.get("handle"):
            return _person_entry(row)
    if kind != "person":
        row = find_team(name, idx)
        if row and row.get("name"):
            return _team_entry(row)
    return None


def recent_subjects(desk: Desk, now: datetime, idx: Any, days: int = RECENT_DAYS) -> list[dict]:
    """Everyone a draft named in the last `days` days, newest draft first."""
    cutoff = iso(now - timedelta(days=days)) or ""
    try:
        rows = desk.store.query(DRAFTS, [("createdAt", ">=", cutoff)],
                                fields=("id", "createdAt", "subjects", "photoSubject", "secondSubject", "slotSubjects"))
    except Exception:  # noqa: BLE001 - the field still fills the bank
        return []
    rows.sort(key=lambda r: str(r.get("createdAt") or ""), reverse=True)
    out: list[dict] = []
    for r in rows:
        subs = list(r.get("subjects") or []) + [r.get("photoSubject"), r.get("secondSubject")]
        subs += list((r.get("slotSubjects") or {}).values()) if isinstance(r.get("slotSubjects"), dict) else []
        for s in subs:
            got = _resolve(s, idx)
            if got:
                out.append(got)
    return out


def field_subjects(desk: Desk) -> list[dict]:
    """The 2027 Kickoff field: each team's active players, then the teams."""
    codes = logos.field_codes()
    people = [p for p in desk.people if str(p.get("team_code") or "").upper() in codes
              and str(p.get("role") or "") == "player" and str(p.get("squad_status") or "") not in ("former", "inactive")
              and p.get("handle")]
    people.sort(key=lambda p: (codes.index(str(p.get("team_code")).upper()), str(p.get("handle")).lower()))
    teams = [t for t in desk.teams if str(t.get("code") or "").upper() in codes and t.get("name")]
    return [_person_entry(p) for p in people] + [_team_entry(t) for t in teams]


def build_queue(desk: Desk, now: datetime, idx: Any) -> list[dict]:
    out, seen = [], set()
    for e in recent_subjects(desk, now, idx) + field_subjects(desk):
        k = doc_id(e["subject"])
        if k in seen:
            continue
        seen.add(k)
        out.append(e)
    return out[:QUEUE_MAX]


def queue_state(desk: Desk, now: datetime, idx: Any) -> dict:
    """cache/bankqueue, rebuilt every QUEUE_TTL."""
    doc = desk.store.get(CACHE, QUEUE_DOC) or {}
    at = parse_iso(doc.get("at"))
    if at is None or now - at > QUEUE_TTL or not isinstance(doc.get("todo"), list):
        todo = build_queue(desk, now, idx)

        def fn(cur: dict | None) -> dict:
            d = dict(cur or {})
            d.update({"at": iso(now), "todo": todo})
            d["planned"] = {k: v for k, v in (d.get("planned") or {}).items()
                            if k in {doc_id(e["subject"]) for e in todo}}
            return d
        doc = desk.store.mutate(CACHE, QUEUE_DOC, fn) or {"todo": todo, "planned": {}}
    return doc


def due(state: dict, now: datetime, limit: int) -> list[dict]:
    planned = state.get("planned") or {}
    out = []
    for rank, e in enumerate(state.get("todo") or []):
        if not isinstance(e, dict) or not e.get("subject"):
            continue
        at = parse_iso(planned.get(doc_id(e["subject"])))
        if at is None or now - at > timedelta(days=REPLAN_DAYS):
            out.append({**e, "rank": rank})
            if len(out) >= limit:
                break
    return out


def used_keys(desk: Desk, subject: str) -> set[str]:
    try:
        rows = desk.store.query(PHOTO_USES, [("subject", "==", subject_key(subject))], limit=400)
    except Exception:  # noqa: BLE001 - rotation still applies at pick time
        return set()
    seed = {str(r.get("photo_key")) for r in desk.seed_uses if subject_key(r.get("subject")) == subject_key(subject)}
    return {str(r.get("photo_key")) for r in rows} | seed


def choose(found: list[dict], used: set[str], per_subject: int = PER_SUBJECT) -> list[dict]:
    """Best first, one photo per shoot, none the desk already used for this subject."""
    keep, shoots = [], set()
    for c in found or []:
        pid = str(c.get("flickr_id") or "")
        shoot = str(c.get("shoot") or f"photo:{pid}")
        if not pid or pid in used or shoot in shoots or c.get("src", "flickr") != "flickr":
            continue
        keep.append(c)
        shoots.add(shoot)
        if len(keep) >= per_subject:
            break
    return keep


_PHOTO_KEYS = ("flickr_id", "url", "thumb", "owner", "shoot", "title", "event", "caption", "card_type", "tier",
               "taken_at", "portrait", "frontal")


def plan_one(desk: Desk, now: datetime, idx: Any, api_key: str, entry: dict) -> tuple[int, list, list]:
    """Search one subject and bank its best photos. Returns (photos wanted, spend rows, error rows)."""
    found, spend, errors = news_photos.search_player_photos(api_key, entry["name"], idx, now=now, limit=40)
    keep = choose(found, used_keys(desk, entry["subject"]))
    stamp = iso(now)

    def fn(cur: dict | None) -> dict:
        doc = dict(cur or {})
        old = {str(p.get("flickr_id")): p for p in doc.get("photos") or [] if isinstance(p, dict)}
        photos = []
        for c in keep:
            pid = str(c.get("flickr_id"))
            prev = old.pop(pid, {})
            row = {k: c.get(k) for k in _PHOTO_KEYS if c.get(k) not in (None, "")}
            row.update({k: prev[k] for k in ("fullKey", "thumbKey", "rejected", "rails", "emb", "at") if prev.get(k)})
            photos.append(row)
        # Photos already downloaded stay banked (still the subject's, just ranked lower now), up to KEEP_MAX.
        photos += [p for p in old.values() if p.get("fullKey") and not p.get("rejected")][:max(0, KEEP_MAX - len(photos))]
        doc.update({"subject": entry["subject"], "name": entry["name"], "kind": entry["kind"],
                    "rank": int(entry.get("rank") or 0), "plannedAt": stamp, "photos": photos})
        doc["want"] = any(not p.get("fullKey") and not p.get("rejected") for p in photos)
        return doc
    desk.store.mutate(BANK, doc_id(entry["subject"]), fn)
    return sum(1 for c in keep), spend, errors


def plan(desk: Desk, now: datetime, idx: Any, *, limit: int = PLAN_PER_TICK,
         time_left: Any = None) -> tuple[str, list, list]:
    """The tick's bank step: plan up to `limit` subjects while `time_left()` (seconds) allows. Returns (lane note,
    spend rows, error rows)."""
    api_key = desk.key("FLICKR_KEY")
    if not api_key or news_photos.flickr_paused():
        return "", [], []
    state = queue_state(desk, now, idx)
    todo = due(state, now, limit)
    spend: list = []
    errors: list = []
    names = []
    for e in todo:
        if time_left is not None and time_left() < PLAN_SECONDS:
            break
        try:
            n, s, errs = plan_one(desk, now, idx, api_key, e)
        except Exception as exc:  # noqa: BLE001 - one subject's failure waits for the next plan
            errors.append({"source": "bank", "error": f"{e['name']}: {type(exc).__name__}: {exc}"[:300]})
            continue
        spend += s
        errors += errs
        names.append(f"{e['name']} ({n})")

        def mark(cur: dict | None, k=doc_id(e["subject"])) -> dict:
            d = dict(cur or {})
            d["planned"] = {**(d.get("planned") or {}), k: iso(now)}
            return d
        desk.store.mutate(CACHE, QUEUE_DOC, mark)
    left = len(due(desk.store.get(CACHE, QUEUE_DOC) or state, now, QUEUE_MAX))
    note = (f"Bank: planned {', '.join(names)}; {left} subject{'s' if left != 1 else ''} to go." if names
            else f"Bank: {left} subject{'s' if left != 1 else ''} to plan." if left else "")
    return note, spend, errors


# ── the helper's jobs ────────────────────────────────────────────────────────
def jobs(desk: Desk, limit: int = JOBS_PER_LIST) -> list[dict]:
    """Bank downloads for /photos/jobs, the queue's order (recent subjects first)."""
    if limit <= 0:
        return []
    try:
        docs = desk.store.query(BANK, [("want", "==", True)], limit=40)
    except Exception:  # noqa: BLE001 - the bank waits; cards never do
        return []
    docs.sort(key=lambda d: int(d.get("rank") or 0))
    out: list[dict] = []
    for d in docs:
        jid = f"bank-{d.get('_id') or doc_id(d.get('subject'))}"
        for p in d.get("photos") or []:
            if p.get("fullKey") or p.get("rejected"):
                continue
            pid = safe_id(p.get("flickr_id"))
            if not pid or not p.get("url"):
                continue
            card_type = str(p.get("card_type") or "")
            out.append({"id": jid, "slot": pid, "v": 1, "kind": "bank", "want": ["full", "thumb"],
                        "url": p.get("url") or "", "thumb": p.get("thumb") or "", "flickrId": pid,
                        "subject": d.get("name") or d.get("subject") or "", "src": "flickr", "crop": "5:7",
                        "card_type": card_type, "stage": False, "group": card_type == "group",
                        "upload": {"full": f"/photos/upload/{jid}/{pid}?kind=full&v=1",
                                   "thumb": f"/photos/upload/{jid}/{pid}?kind=thumb&v=1"},
                        "reject": f"/photos/reject/{jid}/{pid}?v=1"})
            if len(out) >= limit:
                return out
    return out


def bank_key(pid: str, kind: str, mime: str = "image/jpeg") -> str:
    return f"bank/{safe_id(pid)}-{kind}.{img.ext_for(mime)}"


def upload(desk: Desk, bank_id: str, pid: str, kind: str, mime: str, data: bytes) -> tuple[int, dict]:
    doc = desk.store.get(BANK, bank_id)
    row = next((p for p in (doc or {}).get("photos") or [] if safe_id(p.get("flickr_id")) == pid), None)
    if row is None:
        return 404, {"error": "No such banked photo."}
    gcs = bank_key(pid, kind, mime)
    desk.images.put(gcs, data, mime)
    stamp = iso(desk.now())
    # The face rule on a one-person crop as it lands, whichever helper made it (an old one keeps cardcrop's
    # edge-energy crop of a frame with nobody in it). None: nothing could look here (no detector).
    verdict = facecrop.portrait_check(data) if kind == "full" and _family(row.get("card_type")) == "solo" else None

    def fn(cur: dict | None) -> dict | None:
        if not cur:
            return None
        photos = []
        for p in cur.get("photos") or []:
            if safe_id(p.get("flickr_id")) == pid:
                p = {**p, ("thumbKey" if kind == "thumb" else "fullKey"): gcs, "at": stamp}
                if verdict:
                    p["rejected"] = verdict
                elif verdict == "":
                    p["rails"] = facecrop.RAILS
            photos.append(p)
        cur["photos"] = photos
        cur["want"] = any(not p.get("fullKey") and not p.get("rejected") for p in photos)
        return cur
    desk.store.mutate(BANK, bank_id, fn)
    if verdict:
        return 200, {"ok": True, "key": gcs, "rejected": verdict}
    if kind == "full":
        try:
            from . import facematch
            facematch.remember(desk, bank_id, pid, data)
        except Exception:  # noqa: BLE001 - the face check is a nicety on top of the caption rules
            pass
    return 200, {"ok": True, "key": gcs}


def reject(desk: Desk, bank_id: str, pid: str, reason: str) -> tuple[int, dict]:
    def fn(cur: dict | None) -> dict | None:
        if not cur:
            return None
        photos = [{**p, "rejected": reason} if safe_id(p.get("flickr_id")) == pid else p
                  for p in cur.get("photos") or []]
        cur["photos"] = photos
        cur["want"] = any(not p.get("fullKey") and not p.get("rejected") for p in photos)
        return cur
    got = desk.store.mutate(BANK, bank_id, fn)
    return (200, {"ok": True}) if got else (404, {"error": "No such banked photo."})


# ── the face rule on banked crops ─────────────────────────────────────────────
def needs_face_check(p: dict) -> bool:
    """A banked one-person crop nobody has looked at under the current face rails."""
    return bool(p.get("fullKey")) and not p.get("rejected") and _family(p.get("card_type")) == "solo" and \
        int(p.get("rails") or 0) < facecrop.RAILS


def face_verdict(desk: Desk, p: dict) -> str | None:
    """The face rule on a banked crop's bytes: "" passes, else the refusal; None when nothing could look (no
    detector here, or the bucket did not answer)."""
    if not facecrop.available():
        return None
    try:
        got = desk.images.get(str(p.get("fullKey") or ""))
    except Exception:  # noqa: BLE001 - the bucket hiccuped: look again later
        return None
    if not got:
        return "the banked crop is missing from the bucket"
    verdict = facecrop.portrait_check(got[0])
    return "the banked crop is not a readable photo" if verdict is None else verdict


def _mark_faces(desk: Desk, bank_id: str, verdicts: dict[str, str]) -> dict | None:
    """Write the verdicts (photo id -> "" or the refusal) on the bank doc: rails, or rejected."""
    def fn(cur: dict | None) -> dict | None:
        if not cur:
            return None
        photos = []
        for p in cur.get("photos") or []:
            v = verdicts.get(safe_id(p.get("flickr_id")))
            if v is not None and not p.get("rejected"):
                p = {**p, "rejected": v} if v else {**p, "rails": facecrop.RAILS}
            photos.append(p)
        cur["photos"] = photos
        return cur
    return desk.store.mutate(BANK, bank_id, fn)


def recheck(desk: Desk, now: datetime, *, budget_s: float = FACE_SWEEP_S) -> str:
    """The one-person crops banked before the current face rails, looked at a few per tick (recent subjects
    first) until none is left; then nothing runs until facecrop.RAILS changes, since every upload is looked at as
    it lands. Returns the lane note."""
    if budget_s <= 0 or not facecrop.available():
        return ""
    state = desk.store.get(CACHE, FACES_DOC) or {}
    if int(state.get("rails") or 0) >= facecrop.RAILS and state.get("done"):
        return ""
    try:
        docs = desk.store.query(BANK, [])
    except Exception:  # noqa: BLE001 - the next tick looks again
        return ""
    docs.sort(key=lambda d: int(d.get("rank") or 0))
    deadline = time.monotonic() + budget_s
    checked = refused = left = 0
    for d in docs:
        todo = [p for p in d.get("photos") or [] if needs_face_check(p)]
        verdicts: dict[str, str] = {}
        for p in todo:
            if time.monotonic() >= deadline:
                break
            v = face_verdict(desk, p)
            if v is not None:
                verdicts[safe_id(p.get("flickr_id"))] = v
        left += len(todo) - len(verdicts)
        if verdicts:
            _mark_faces(desk, str(d.get("_id") or doc_id(d.get("subject"))), verdicts)
            checked += len(verdicts)
            refused += sum(1 for v in verdicts.values() if v)
    total_checked = (int(state.get("checked") or 0) if int(state.get("rails") or 0) == facecrop.RAILS else 0) + checked
    total_refused = (int(state.get("refused") or 0) if int(state.get("rails") or 0) == facecrop.RAILS else 0) + refused
    desk.store.set(CACHE, FACES_DOC, {"rails": facecrop.RAILS, "done": left == 0, "at": iso(now),
                                      "checked": total_checked, "refused": total_refused})
    if not checked:
        return ""
    return (f"Bank: {checked} one-person crop{'s' if checked != 1 else ''} looked at for a face, {refused} refused"
            + (f", {left} to go." if left else "."))


# ── reading the bank ──────────────────────────────────────────────────────────
def _family(card_type: Any) -> str:
    """Crops are made for their kind: a group crop never stands in for a one-face crop."""
    return "group" if str(card_type or "") == "group" else "solo"


class View:
    """Banked bytes for one request or tick: each subject's doc is read once. With check=True (a pick about to use
    a crop), a one-person crop nobody has looked at under the current face rails is looked at first, and one
    that fails is marked rejected and never offered (the sweep, recheck(), gets to the rest)."""

    def __init__(self, desk: Desk, check: bool = False) -> None:
        self.desk = desk
        self.check = check
        self._docs: dict[str, dict] = {}

    def _passes(self, subject: Any, p: dict) -> bool:
        if not (self.check and needs_face_check(p)):
            return True
        v = face_verdict(self.desk, p)
        if v is None:
            return True                 # nothing could look: the crop stands as before
        got = _mark_faces(self.desk, doc_id(subject), {safe_id(p.get("flickr_id")): v})
        if got is not None:
            self._docs[doc_id(subject)] = got
        return not v

    def doc(self, subject: Any) -> dict:
        k = doc_id(subject)
        if k not in self._docs:
            try:
                self._docs[k] = self.desk.store.get(BANK, k) or {}
            except Exception:  # noqa: BLE001 - no bank: the photo downloads as before
                self._docs[k] = {}
        return self._docs[k]

    def keys(self, choice: dict | None) -> dict | None:
        """{"full", "thumb"} when this choice's photo is banked with its crop, else None."""
        if not isinstance(choice, dict) or str(choice.get("src") or "flickr") != "flickr":
            return None
        pid = str(choice.get("flickr_id") or "")
        if not pid:
            return None
        for p in self.doc(choice.get("subject")).get("photos") or []:
            if str(p.get("flickr_id")) == pid and p.get("fullKey") and not p.get("rejected") and \
                    _family(p.get("card_type")) == _family(choice.get("card_type")):
                if not self._passes(choice.get("subject"), p):
                    return None
                return {"full": str(p["fullKey"]), "thumb": str(p.get("thumbKey") or p["fullKey"])}
        return None

    def photos(self, subject: Any) -> list[dict]:
        """The subject's banked photos with bytes, best first."""
        return [p for p in self.doc(subject).get("photos") or [] if p.get("fullKey") and not p.get("rejected")]


def keys_for(desk: Desk, choice: dict | None) -> dict | None:
    return View(desk).keys(choice)


def photo_keys(desk: Desk, pid: str) -> dict:
    """{"full", "thumb"} bucket keys a banked photo would have (for /board/opt64), present or not."""
    return {"full": bank_key(pid, "full"), "thumb": bank_key(pid, "thumb")}


def stats(desk: Desk) -> dict:
    """For health and the handoff: subjects banked, photos ready, photos waiting."""
    try:
        rows = desk.store.query(BANK, [], fields=("photos", "want"))
    except Exception:  # noqa: BLE001
        return {}
    ready = sum(1 for d in rows for p in d.get("photos") or [] if p.get("fullKey") and not p.get("rejected"))
    waiting = sum(1 for d in rows for p in d.get("photos") or [] if not p.get("fullKey") and not p.get("rejected"))
    return {"subjects": len(rows), "ready": ready, "waiting": waiting}
