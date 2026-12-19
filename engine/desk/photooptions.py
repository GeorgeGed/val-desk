"""Photo options (photos lane, round 3; ROUND3 contract 3): what George can put in a card's two image slots.

George, 18 Dec 2026: "double check the photos or have some alternative options... perhaps a logo or something else."

  GET  /board/photos/<draftId>         {id, slots: {"1": <slot info>, "2": <slot info>}, options: [<option>],
                                        subjects: [..]}
                                        <slot info> = {kind, caption, credit, check, subject, key}, and
                                                      photoSetBy "george" on a slot George set himself
                                        <option>    = {key, kind, subject, label, caption, credit, check}
  GET  /board/opt64/<key>?s=thumb      one option's image in the /board/img64 shape; a photo a card already
                                        shows comes from that card's slot (its options answer notes where).
                                        Without bytes yet, the preview is made then (desk/previews.py); when
                                        it cannot be, {missing, reason} carries retry: true (ask again soon)
                                        or gone: true (it can never show: drop the tile)
  POST /board/draft/<id> {action: "setphoto", slot, key}   the option in that slot, George's from then on
  POST /board/draft/<id> {action: "swapphotos"}            slots 1 and 2 change places

Option keys: "flickr:<id>", "lp:<file>", "logo:<TEAMCODE>", "event:<key>". Options come in groups: each person on
the card, then each team (its logo card first), then event frames; at most GROUP_MAX each, never-used photos
first, then the newest shoot. A person's photos are the ones the desk already holds for them: the photo bank
(ready at once), this card's own candidates and the player library (desk/library.py, BOARD-CONTRACT §5). A
person with none of those gets one library search per request (Flickr, at most once in 10 minutes per name);
photos whose thumbnails are not in the bucket yet join that person's library list (the tick's "lib" jobs), and
/board/opt64 makes each one's preview the first time the page asks (desk/previews.py, George 18 Dec 2026 on
#520: "NO PREVIEW" on every alternative). A photo the rails or Flickr turned down (the draft's, the bank's or
the library's refusals, or a preview that was refused) is never offered: no blank tiles.

Picking is George's: setphoto marks the slot photoSetBy "george", so no pick made again replaces it (contract 2).
A logo card, a banked photo or a downloaded event frame is in the slot at once; any other photo shows a stand-in
until the Mac helper brings it.
"""
from __future__ import annotations

import base64
from typing import Any

from news import photos as news_photos
from news import roster as news_roster

from . import alternatives, bank, logos, photoinfo, previews
from . import images as img
from .context import Desk
from .drafts import get_draft, get_extras, mutate_draft, needs_photos, served_key, set_extras
from .photojobs import (assign, card_region, lean_choice, record_use, stage_photo, stock_cache, stock_keys,
                        recent_uses)
from .store import CACHE, LIB
from .util import iso, safe_id, slug

GROUP_MAX = 8
EVENT_MAX = 8
IMG64_PART = 300_000            # desk/board.py image_json: the same parts
SLOT_PHOTOS_DOC = "optslots"    # cache/optslots: {rows: [{key, full, thumb, at}]}, where the cards' own photos are
SLOT_PHOTOS_MAX = 400


class OptionError(ValueError):
    """A request the page can show as is."""


# ── who is on the card ────────────────────────────────────────────────────────
def _idx(desk: Desk) -> Any:
    try:
        return desk.roster_index()[0]
    except Exception:  # noqa: BLE001
        return None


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


def card_subjects(doc: dict, idx: Any) -> tuple[list[str], list[dict]]:
    """(people's handles, teams [{name, code}]) on the card, in the order the card names them."""
    people: list[str] = []
    teams: list[dict] = []

    def add_team(name: Any = "", code: Any = "") -> None:
        row = (find_team(code, idx) if code and idx else None) or (find_team(name, idx) if name and idx else None)
        tname = str((row or {}).get("name") or name or "").strip()
        tcode = str((row or {}).get("code") or code or "").strip()
        if not tname or any(t["name"].lower() == tname.lower() for t in teams):
            return
        teams.append({"name": tname, "code": tcode})

    def add_name(name: Any, team_code: Any = "", kind: str = "") -> None:
        name = str(name or "").strip()
        if not name:
            return
        if name.lower().startswith("team:"):
            add_team(name[5:])
            return
        prow = find_person(name, idx) if idx and kind != "team" else None
        if prow:
            handle = str(prow.get("handle") or name)
            if handle.lower() not in [p.lower() for p in people]:
                people.append(handle)
            return
        if kind == "person":
            return                      # round 3: a name the roster does not know gets no photo search
        add_team(name, team_code)

    slots = doc.get("slotSubjects") or {}
    for name in (slots.get("1"), slots.get("2"), doc.get("photoSubject"), doc.get("secondSubject")):
        add_name(name)
    for sub in doc.get("subjects") or []:
        if isinstance(sub, dict):
            add_name(sub.get("handle") or sub.get("name"), sub.get("team_code"), str(sub.get("kind") or ""))
    for handle in list(people):                  # each person's own team too: its logo card is an option
        prow = find_person(handle, idx) if idx else None
        if prow and prow.get("team_code"):
            add_team("", prow.get("team_code"))
    return people, teams


# ── options ───────────────────────────────────────────────────────────────────
def _option(c: dict, subject: str) -> dict:
    """<option> for a choice (PhotoChoice, lean choice, bank row or library row)."""
    slotlike = {"src": c.get("src") or "flickr", "flickrId": c.get("flickr_id") or c.get("flickrId") or "",
                "title": c.get("title") or "", "event": c.get("event") or "", "shoot": c.get("shoot") or "",
                "caption": c.get("caption") or "", "cardType": c.get("card_type") or c.get("cardType") or "",
                "subject": c.get("subject") or subject, "key": c.get("key") or "", "url": c.get("url") or "",
                "label": c.get("label") or ""}
    info = photoinfo.derive(slotlike)
    if c.get("check") in photoinfo.CHECKS:
        info["check"] = str(c["check"])
    label = str(c.get("label") or "") or photoinfo._event_credit(slotlike["event"], slotlike["title"]) or \
        info["credit"]
    return {"key": photoinfo.option_key(slotlike), "kind": info["kind"], "subject": info["subject"] or subject,
            "label": label[:120], "caption": info["caption"][:300], "credit": info["credit"][:160],
            "check": info["check"]}


def _shoot_day(c: dict) -> str:
    shoot = str(c.get("shoot") or "")
    return shoot.split(":", 1)[1] if ":" in shoot else str(c.get("taken_at") or "")[:10]


def _ranked(rows: list[dict], used: set[str]) -> list[dict]:
    """Never-used first, then the newest shoot (contract 3); the first of each photo id only."""
    seen: set[str] = set()
    out = []
    for c in rows:
        pid = str(c.get("flickr_id") or c.get("url") or c.get("key") or "")
        if not pid or pid in seen or c.get("rejected"):
            continue
        seen.add(pid)
        out.append(c)
    return sorted(out, key=lambda c: (str(c.get("flickr_id") or c.get("url") or "") in used,
                                      "".join(chr(0x10FFFF - ord(ch)) for ch in _shoot_day(c))))


def _subject_is(c: dict, who: str) -> bool:
    return str(c.get("subject") or "").strip().lower() == who.strip().lower()


def _card_choices(desk: Desk, doc: dict) -> list[dict]:
    """The card's own candidates (both slots' lists) and the photos in its slots."""
    ex = get_extras(desk, doc["id"]) or {}
    rows = [c for c in ex.get("candidates") or [] if isinstance(c, dict)]
    for lst in (ex.get("slotCandidates") or {}).values():
        rows += [c for c in lst or [] if isinstance(c, dict)]
    for s in ("1", "2"):
        slot = (doc.get("photos") or {}).get(s)
        if isinstance(slot, dict) and slot.get("flickrId"):
            rows.append({"src": slot.get("src") or "flickr", "flickr_id": slot.get("flickrId"), "url": slot.get("url"),
                         "thumb": slot.get("thumb"), "title": slot.get("title"), "event": slot.get("event"),
                         "shoot": slot.get("shoot"), "caption": slot.get("caption"), "subject": slot.get("subject"),
                         "card_type": slot.get("cardType"), "owner": slot.get("owner"), "key": slot.get("key"),
                         "check": slot.get("check")})
    return rows


def person_rows(desk: Desk, doc: dict, handle: str, card_rows: list[dict], view: Any,
                idx: Any = None) -> list[dict]:
    rows = [{**p, "src": "flickr", "subject": handle, "banked": True} for p in view.photos(handle)]
    rows += [c for c in card_rows if _subject_is(c, handle) and
             str(c.get("card_type") or "") not in ("stage", "logo", "post", "art")]   # those have their own options
    lib = desk.store.get(LIB, slug(handle)) or {}
    rows += [{**p, "src": "flickr", "subject": p.get("subject") or handle} for p in lib.get("photos") or []
             if not p.get("rejected")]
    sub = card_subject(doc, handle)
    return [r for r in rows if identity_ok(r, handle, idx, sub)]


def card_subject(doc: dict, handle: str) -> dict | None:
    """The card's own subject entry for this handle (its team_code and flag pick between namesakes)."""
    want = str(handle or "").strip().lower()
    for s in doc.get("subjects") or []:
        if isinstance(s, dict) and str(s.get("kind") or "person") == "person" and \
                want in (str(s.get("handle") or "").lower(), str(s.get("name") or "").lower()):
            return s
    return None


def _said(row: dict) -> str:
    """What Riot wrote about the photo, as the panel shows it (photoinfo.derive): the caption, else the title.
    Riot's 2021 uploads put the whole caption in the title ('YNG Sharks, Matheus "fra" Fragozo')."""
    return str(row.get("caption") or row.get("title") or "")


def _row_day(row: dict) -> str:
    """The day a library or card photo was shot: the caption's own date, else taken_at, else the shoot key's."""
    day = news_photos.caption_day(_said(row))
    if day:
        return day
    for raw in (str(row.get("taken_at") or ""), str(row.get("shoot") or "").rpartition(":")[2]):
        if len(raw) >= 10 and raw[4] == "-" and raw[7] == "-":
            return raw[:10]
    return ""


def identity_ok(row: dict, handle: str, idx: Any, sub: dict | None = None) -> bool:
    """ROUND3 (George, 18 Dec 2026: "100% accurate for the images"): a person option obeys the picker's rule.
    Library and card rows were found by the older text search, and the bank keeps photos it downloaded before
    the rule existed (bank.plan_one carries old downloads over), so draft 473 offered YNG Sharks frames of fra and
    prozin for XLG's Sharks. A rostered person's photo now needs Riot's caption to name that person alone, in a
    team right for the day of the shoot, banked or not. George's uploads and off-roster subjects are left as
    they are."""
    if idx is None or str(row.get("src") or "flickr") != "flickr":
        return True
    if not _said(row).strip():
        return True                                         # nothing to judge by: the panel shows it as before
    try:
        person = news_photos._person_of(handle, sub, idx)
        # Namesakes (analysis 18 Dec 2026, two Laz): the bank and the library keep photos by name, so Sharper's
        # Laz could be offered ZETA's Laz. A frame naming another same-named person's team, and none of ours,
        # is them, whether ours is on the roster or not.
        home = news_photos.find_team(person.get("team_code"), idx) if person.get("team_code") else None
        own = [n for n in [(home or {}).get("name"), (home or {}).get("code"), *((home or {}).get("aliases") or [])] if n]
        if news_photos.homonym_conflict(_said(row), [], person, idx, own):
            return False
        if person.get("unrostered"):
            return True
        entry, count = news_photos.caption_person(_said(row), person, idx)
        return entry is not None and count == 1 and news_photos.team_fits(person, entry, _row_day(row))
    except Exception:  # noqa: BLE001 - a roster that did not build: show what the library has
        return True


def team_rows(desk: Desk, team: dict, card_rows: list[dict], view: Any) -> list[dict]:
    subject = f"team:{team['name']}"
    rows = [{**p, "src": "flickr", "subject": subject, "card_type": "group", "banked": True}
            for p in view.photos(subject)]
    rows += [c for c in card_rows if _subject_is(c, subject) and str(c.get("card_type") or "") == "group"]
    return rows


def event_rows(desk: Desk, doc: dict, idx: Any) -> list[dict]:
    """The event frames the desk would use for this card, downloaded ones first (marked cached)."""
    cache = stock_cache(desk)
    have, refused = cache.get("keys") or {}, set((cache.get("rejected") or {}).keys())
    rows = news_photos.event_rows(card_region(doc, idx), str(doc.get("itemKey") or doc.get("id") or ""))
    rows = [{**r, "src": "stock", "cached": bool((have.get(safe_id(r.get("key"))) or {}).get("full"))}
            for r in rows if safe_id(r.get("key")) not in refused]
    rows.sort(key=lambda r: 0 if r["cached"] else 1)
    return rows


def alternative_options(desk: Desk, doc: dict, idx: Any) -> list[dict]:
    """The official post's own images (stored on first view; photographs of people only, never on a results or
    stats card) and the event's own art while EVENT_ART_FRAMES is on (desk/alternatives.py)."""
    out: list[dict] = []
    ex = get_extras(desk, doc["id"]) or {}
    item = ex.get("item") if isinstance(ex.get("item"), dict) else None
    author, urls = alternatives.post_media(item) if alternatives.posts_allowed(doc) else ("", [])
    for n in range(min(len(urls), 2)):        # fetched once and stored: two at most per panel
        got = alternatives.post_choice(desk, item, n, str(doc.get("photoSubject") or ""))
        if got:
            out.append(_option(got, str(doc.get("photoSubject") or "")))
    row = alternatives.art_for(alternatives.art_texts(doc, ex.get("copy"), item, ex), card_region(doc, idx),
                               desk.now()) if alternatives.art_on() else None
    if row and alternatives.art_bytes(row["key"], "thumb"):
        name = str(row.get("name") or row["key"])
        out.append({"key": f"art:{row['key']}", "kind": "event", "subject": f"event:{name}", "label": name[:120],
                    "caption": "", "credit": f"Liquipedia · {name}"[:160], "check": "event"})
    return out


# ── what can be shown ─────────────────────────────────────────────────────────
def _on_card(doc: dict) -> set[str]:
    """Option keys of this card's own photos with bytes: /board/opt64 serves them from the card (optslots)."""
    out = set()
    for s in ("1", "2"):
        slot = (doc.get("photos") or {}).get(s)
        if isinstance(slot, dict) and served_key(slot, "full"):
            out.add(photoinfo.shown_key(slot))
    return out - {""}


def _turned_down(doc: dict, *docs: dict) -> set[str]:
    """Photo ids the rails or Flickr refused: this draft's refusals and those of the bank or library docs given."""
    out = {str(x) for x in doc.get("rejected") or []}
    for d in docs:
        out |= {safe_id(p.get("flickr_id")) for p in (d or {}).get("photos") or []
                if isinstance(p, dict) and p.get("rejected")}
    return out - {""}


def _key_of(c: dict) -> str:
    return photoinfo.option_key({**c, "src": c.get("src") or "flickr"})


def _has_bytes(c: dict, thumbs: set[str], on_card: set[str]) -> bool:
    pid = safe_id(c.get("flickr_id"))
    return bool(c.get("banked") or c.get("thumbKey") or c.get("cached") or (pid and pid in thumbs)
                or _key_of(c) in on_card)


def _showable(rows: list[dict], down: set[str], refused: set[str], thumbs: set[str], on_card: set[str]) -> list[dict]:
    """The rows the panel can show: never a refused photo, and never one with no bytes and nowhere to fetch a
    preview from (ROUND3 contract 3: no blank tiles)."""
    out = []
    for c in rows:
        if str(c.get("flickr_id") or c.get("url") or "") in down or _key_of(c) in refused:
            continue
        if _has_bytes(c, thumbs, on_card) or previews.sources(c):
            out.append(c)
    return out


def _queue_thumbs(desk: Desk, handle: str, rows: list[dict]) -> None:
    """Photos with no thumbnail anywhere join the person's library list: the Mac helper's lib jobs bring them."""
    want = [lean_choice({**c, "src": "flickr"}) for c in rows if c.get("flickr_id") and not c.get("banked")
            and not c.get("thumbKey") and str(c.get("src") or "flickr") == "flickr"]
    if not want:
        return

    def fn(cur: dict | None) -> dict:
        doc = dict(cur or {"name": handle, "photos": [], "user": []})
        have = {safe_id(p.get("flickr_id")) for p in doc.get("photos") or []}
        add = [p for p in want if safe_id(p.get("flickr_id")) not in have]
        if not add:
            return doc
        doc["photos"] = list(doc.get("photos") or []) + add
        doc["needsThumbs"] = any(not p.get("thumbKey") and not p.get("rejected") for p in doc["photos"])
        doc.setdefault("name", handle)
        return doc

    try:
        desk.store.mutate(LIB, slug(handle), fn)
    except Exception:  # noqa: BLE001 - the options still list; their thumbnails come later
        pass


def options(desk: Desk, draft_id: int) -> dict:
    doc = get_draft(desk, draft_id)
    if not doc:
        raise OptionError(f"Draft {draft_id} not found.")
    idx = _idx(desk)
    people, teams = card_subjects(doc, idx)
    view = bank.View(desk)
    card_rows = _card_choices(desk, doc)
    used = {str(u.get("photo_key") or "") for u in recent_uses(desk, desk.now(), days=365)}
    noted = previews.notes(desk)
    refused = {k for k, r in noted.items() if r.get("refused")}
    down, on_card = _turned_down(doc), _on_card(doc)
    out: list[dict] = []
    waiting: list[dict] = []                # listed without bytes: where each preview comes from (cache/optsrc)
    searched = False
    for handle in people:
        rows = person_rows(desk, doc, handle, card_rows, view, idx)
        if not rows and not searched and desk.key("FLICKR_KEY"):
            searched = True                                       # one library search per request
            from . import library  # noqa: PLC0415 - library imports photojobs, as this module does
            key = slug(handle)
            if library._claim(desk, key, handle, desk.now()):
                library._search(desk, key, handle)
            rows = person_rows(desk, doc, handle, card_rows, view, idx)
        lib = desk.store.get(LIB, slug(handle)) or {}
        thumbs = {safe_id(p.get("flickr_id")) for p in lib.get("photos") or [] if p.get("thumbKey")}
        rows = _showable(rows, down | _turned_down({}, lib, view.doc(handle)), refused, thumbs, on_card)
        ranked = _ranked(rows, used)[:GROUP_MAX]
        bare = [c for c in ranked if not _has_bytes(c, thumbs, on_card)]
        _queue_thumbs(desk, handle, bare)
        out += [_option(c, handle) for c in ranked]
        waiting += [previews.entry(_key_of(c), c, slug(handle)) for c in bare]
    for team in teams:
        group: list[dict] = []
        code = logos.code_of(team.get("code") or team["name"], idx, desk) or logos.code_of(team["name"], idx, desk)
        if code and logos.card_bytes(code, "thumb", desk):
            group.append({**logos.info(code, desk), "key": f"logo:{code}",
                          "label": f"{logos.team_name(code, desk)} logo"})
        rows = _showable(team_rows(desk, team, card_rows, view), down, refused, set(), on_card)
        for c in _ranked(rows, used)[:GROUP_MAX - len(group)]:
            group.append(_option(c, f"team:{team['name']}"))
            if not _has_bytes(c, set(), on_card):
                waiting.append(previews.entry(_key_of(c), c))
        out += group
    out += alternative_options(desk, doc, idx)
    for r in _showable(event_rows(desk, doc, idx), set(), refused, set(), on_card)[:EVENT_MAX]:
        out.append(_option(r, ""))
        if not r.get("cached"):
            waiting.append(previews.entry(_key_of(r), r))
    previews.note(desk, waiting, have=noted)
    seen: set[str] = set()
    options_ = []
    for o in out:
        if o["key"] and o["key"] not in seen:
            seen.add(o["key"])
            options_.append({k: o.get(k, "") for k in ("key", "kind", "subject", "label", "caption", "credit", "check")})
    slots = {}
    for s in ("1", "2"):
        slot = (doc.get("photos") or {}).get(s)
        got = photoinfo.info(slot)
        slots[s] = ({**{k: got[k] for k in photoinfo.INFO_KEYS}, "key": photoinfo.shown_key(slot)} if got else
                    {"kind": "", "caption": "", "credit": "", "check": "", "subject": "", "key": ""})
        if got and got.get("photoSetBy") == "george":     # contract 2: the panel says George picked it
            slots[s]["photoSetBy"] = "george"
    _note_slot_photos(desk, doc)
    return {"id": str(doc["id"]), "slots": slots, "options": options_,
            "subjects": people + [f"team:{t['name']}" for t in teams]}


# ── an option's image ─────────────────────────────────────────────────────────
NO_LOGO, NO_PHOTO, UNKNOWN = "No logo card for that team.", "No such photo.", "Unknown option key."
NEVER = (NO_LOGO, NO_PHOTO, UNKNOWN)     # misses no preview can mend: the page drops the tile


def option_bytes(desk: Desk, key: str, thumb: bool) -> tuple[tuple[bytes, str] | None, str]:
    kind, _, rest = str(key or "").partition(":")
    want = "thumb" if thumb else "full"
    if kind == "logo":
        data = logos.card_bytes(safe_id(rest).upper(), want, desk)
        return ((data, "image/jpeg"), "") if data else (None, NO_LOGO)
    if kind == "event":
        cached = stock_keys(desk, safe_id(rest))
        if cached:
            got = desk.images.get(cached.get(want) or cached["full"]) or desk.images.get(cached["full"])
            if got:
                return got, ""
        got = desk.images.get(previews.preview_key(str(key)))
        return (got, "") if got else (None, "This event photo is not downloaded yet.")
    if kind == "flickr":
        pid = safe_id(rest)
        if not pid:
            return None, NO_PHOTO
        for k in ((bank.bank_key(pid, want), bank.bank_key(pid, "full")) +
                  ((img.lib_key(pid, "thumb"), img.lib_key(pid, "full")) if thumb else
                   (img.lib_key(pid, "full"), img.lib_key(pid, "thumb")))):
            got = desk.images.get(k)
            if got:
                return got, ""
        got = _slot_photo(desk, f"flickr:{pid}", want)
        return (got, "") if got else (None, "Not downloaded yet.")
    if kind == "lp":
        got = _slot_photo(desk, str(key), want) or desk.images.get(previews.preview_key(str(key)))
        return (got, "") if got else (None, "Liquipedia photos show once they are in a slot.")
    if kind == "art":
        data = alternatives.art_bytes(safe_id(rest), want)
        return ((data, "image/jpeg"), "") if data else (None, NO_PHOTO)
    if kind == "post":
        got = alternatives.post_bytes(desk, rest, want)
        return (got, "") if got else (None, "This post image is not stored yet.")
    return None, UNKNOWN


def _note_slot_photos(desk: Desk, doc: dict) -> None:
    """A card's own photo is one of its options, but its bytes sit under the card's keys (img/<id>/...), not the
    bank's or the library's, and /board/opt64 names no card. The card's options answer notes where they are."""
    rows = []
    for s in ("1", "2"):
        slot = (doc.get("photos") or {}).get(s)
        key, full = photoinfo.shown_key(slot), served_key(slot, "full")
        if key.partition(":")[0] in ("flickr", "lp") and full:
            rows.append({"key": key, "full": full, "thumb": served_key(slot, "thumb") or full})
    if not rows:
        return
    try:
        have = {(r.get("key"), r.get("full"), r.get("thumb"))
                for r in (desk.store.get(CACHE, SLOT_PHOTOS_DOC) or {}).get("rows") or [] if isinstance(r, dict)}
        if all((r["key"], r["full"], r["thumb"]) in have for r in rows):
            return                                                  # noted already: no write
        at = iso(desk.now())

        def fn(cur: dict | None) -> dict:
            keys = {r["key"] for r in rows}
            old = [r for r in (cur or {}).get("rows") or [] if isinstance(r, dict) and r.get("key") not in keys]
            return {"rows": (old + [{**r, "at": at} for r in rows])[-SLOT_PHOTOS_MAX:]}
        desk.store.mutate(CACHE, SLOT_PHOTOS_DOC, fn)
    except Exception:  # noqa: BLE001 - only a preview: the options answer still goes out
        pass


def _slot_photo(desk: Desk, key: str, want: str) -> tuple[bytes, str] | None:
    """The bytes a card shows for this option key (noted by _note_slot_photos), or None."""
    rows = (desk.store.get(CACHE, SLOT_PHOTOS_DOC) or {}).get("rows") or []
    row = next((r for r in reversed(rows) if isinstance(r, dict) and r.get("key") == key), None)
    for k in dict.fromkeys(x for x in ((row or {}).get(want), (row or {}).get("full")) if x):
        got = desk.images.get(str(k))
        if got:
            return got
    return None


def option_json(desk: Desk, key: str, q: dict) -> dict:
    """The /board/img64 JSON shape for an option's image. A thumb not made yet is made now (desk/previews.py);
    a miss says retry (ask again soon) or gone (it never shows: the page drops the tile, contract 3)."""
    from .util import to_int  # noqa: PLC0415
    thumb = q.get("s") == "thumb"
    got, reason = option_bytes(desk, key, thumb)
    if not got and reason not in NEVER and thumb and str(key).partition(":")[0] in previews.KINDS:
        got, why = previews.for_key(desk, str(key), reason)
        if not got:
            return {"missing": True, **why}
    if not got:
        return {"missing": True, "reason": reason or "No image.", **({"gone": True} if reason in NEVER else
                                                                      {"retry": True})}
    data, mime = got
    if q.get("s") == "thumb":
        from . import shrink  # noqa: PLC0415
        data, mime = shrink.serve(f"opt/{key}", data, mime, thumb=True)
    text = base64.b64encode(data).decode("ascii")
    parts = max(1, -(-len(text) // IMG64_PART))
    part = to_int(q.get("part"), 0)
    if part < 0 or part >= parts:
        raise OptionError(f"This photo has {parts} part{'s' if parts != 1 else ''}, counted from 0.")
    return {"mime": mime, "bytes": len(data), "parts": parts, "part": part,
            "data": text[part * IMG64_PART:(part + 1) * IMG64_PART]}


# ── George's picks ────────────────────────────────────────────────────────────
def _find_choice(desk: Desk, doc: dict, key: str) -> dict | None:
    kind, _, rest = key.partition(":")
    if kind == "logo":
        return logos.choice(desk, safe_id(rest).upper())
    if kind == "event":
        p = stage_photo(safe_id(rest))
        return {**p, "src": "stock"} if p else None
    if kind == "art":
        return alternatives.art_choice(desk, safe_id(rest))
    if kind == "post":
        if not alternatives.posts_allowed(doc):
            return None
        item = (get_extras(desk, doc["id"]) or {}).get("item")
        pid, _, n = rest.rpartition("-")
        if not isinstance(item, dict) or not n.isdigit() or alternatives.post_id(item) != safe_id(pid, 40):
            return None
        return alternatives.post_choice(desk, item, int(n), str(doc.get("photoSubject") or ""))
    idx = _idx(desk)
    people, teams = card_subjects(doc, idx)
    view = bank.View(desk)
    card_rows = _card_choices(desk, doc)
    if kind == "lp":
        return next((c for c in card_rows if str(c.get("src")) == "liquipedia" and
                     str(c.get("url") or "").rsplit("/", 1)[-1] == rest), None)
    if kind != "flickr":
        return None
    pid = safe_id(rest)
    pools = [person_rows(desk, doc, h, card_rows, view) for h in people] + \
            [team_rows(desk, t, card_rows, view) for t in teams] + [card_rows]
    for rows in pools:
        for c in rows:
            if safe_id(c.get("flickr_id")) == pid and not c.get("rejected"):
                c = {k: v for k, v in c.items() if k not in ("banked", "thumbKey", "fullKey", "rejected", "at", "emb")}
                return {**c, "src": "flickr"}
    api_key = desk.key("FLICKR_KEY")
    if not api_key:
        return None
    got, spend, errors = news_photos.photo_by_id(api_key, pid)
    from .ops import add_spend, record_errors  # noqa: PLC0415
    add_spend(desk, spend, desk.now())
    record_errors(desk, errors)
    if got and not got.get("subject"):
        got = {**got, "subject": (doc.get("photoSubject") or "")}
    return got


def set_photo(desk: Desk, draft_id: int, slot: str, key: str) -> dict:
    """George puts an option in a slot. Returns the stored draft."""
    if slot not in ("1", "2"):
        raise OptionError("Send slot \"1\" or \"2\".")
    key = str(key or "").strip()
    if ":" not in key:
        raise OptionError("Send an option key such as flickr:<id>, lp:<file>, logo:<TEAMCODE> or event:<key>.")
    doc = get_draft(desk, draft_id)
    if not doc:
        raise OptionError(f"Draft {draft_id} not found.")
    try:
        choice = _find_choice(desk, doc, key)
    except Exception as exc:  # noqa: BLE001 - Flickr's photo lookup failed
        raise OptionError(f"Could not load that photo: {desk.error_text(exc)}") from exc
    if not choice:
        raise OptionError("That option is gone. Open the photo options again.")
    new = assign(desk, draft_id, slot, choice, set_by="george")
    record_use(desk, choice, "manual", doc.get("subjects") or [], desk.now(), draft=draft_id)
    if new and (new.get("cards") or {}).get(slot) and ((new.get("photos") or {}).get(slot) or {}).get("has", {}).get("full"):
        from .graphics import compose_slot  # noqa: PLC0415 - results/stats: the card on the photo George chose
        compose_slot(desk, draft_id, slot)
    return get_draft(desk, draft_id) or new or doc


def swap_photos(desk: Desk, draft_id: int) -> dict:
    """Slots 1 and 2 change places, each photo with its card, subject and candidates. Both slots take new
    versions, so a download already under way for the old places lands nowhere; both count as George's."""

    def fn(d: dict) -> dict:
        v = int(d.get("imgV") or 1) + 1
        photos = dict(d.get("photos") or {})
        a, b = photos.get("1"), photos.get("2")

        def moved(s: Any) -> Any:
            if not isinstance(s, dict):
                return s
            s = {**s, "v": v, "photoSetBy": "george"}
            if isinstance(s.get("card"), dict):
                s["card"] = {**s["card"], "v": v}
            return s

        photos["1"], photos["2"] = moved(b), moved(a)
        d["photos"] = photos
        cards = dict(d.get("cards") or {})
        if cards:
            cards["1"], cards["2"] = cards.get("2"), cards.get("1")
            d["cards"] = cards
        subj = dict(d.get("slotSubjects") or {})
        if subj:
            subj["1"], subj["2"] = subj.get("2"), subj.get("1")
            d["slotSubjects"] = subj
        d["imgV"] = v
        d["needsPhotos"] = needs_photos(d)
        return d

    if not get_draft(desk, draft_id):
        raise OptionError(f"Draft {draft_id} not found.")
    new = mutate_draft(desk, draft_id, fn)
    ex = get_extras(desk, draft_id) or {}
    sc = ex.get("slotCandidates") or {}
    if sc:
        set_extras(desk, draft_id, {"slotCandidates": {"1": sc.get("2") or [], "2": sc.get("1") or []}})
    return new or get_draft(desk, draft_id) or {}
