"""What a photo slot shows, for the page (ROUND3 contract 1, photos lane round 3).

Every stored slot carries {kind, caption, credit, check, subject}; board_draft and /board/feed rows carry them per
slot as photoInfo. kind is "photo" | "logo" | "event"; check is how the desk knows who is in it: "face" (matched to
the person's reference face, desk/facematch.py), "caption" (Riot's caption and the identity rules), "logo",
"event", or "post" (an official account's own post image, desk/alternatives.py; the page shows no badge for it
until it learns the word). An event's own art is kind "event", check "event". A slot whose own photo is still downloading shows a stand-in (a logo card or an event frame, contract 2);
its info then describes the stand-in, since that is what is on screen.

Slots stored before round 3 have none of these fields: info() derives them from the fields they do have.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

INFO_KEYS = ("kind", "caption", "credit", "check", "subject")
KINDS = ("photo", "logo", "event")
CHECKS = ("face", "caption", "logo", "event", "post")   # post: an official account's own post image (photos8)
LEAN_CAPTION = 120             # board rows: the page's card list (desk/feed.py BUDGET_BYTES)
_ISO_DAY = re.compile(r"\s*·\s*(\d{4}-\d{2}-\d{2})\s*$")


def _safe(value: Any) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "", str(value or ""))[:64]


def nice_day(day: str) -> str:
    """"2026-01-15" -> "15 Jan 2026"."""
    try:
        d = datetime.strptime(str(day or "")[:10], "%Y-%m-%d")
    except ValueError:
        return ""
    return f"{d.day} {d.strftime('%b %Y')}"


def _event_credit(event: str, title: str = "") -> str:
    """"VCT Americas 2026 Kickoff Media Day · 2026-01-15" -> "VCT Americas 2026 Kickoff Media Day · 15 Jan 2026"."""
    text = str(event or "").strip() or str(title or "").strip()
    m = _ISO_DAY.search(text)
    if m:
        day = nice_day(m.group(1))
        text = text[:m.start()].strip() + (f" · {day}" if day else "")
    return text


def team_label(subject: str) -> str:
    """"team:leviatán" -> "team:LEVIATÁN" when the logo pack knows the team's own spelling."""
    if not str(subject or "").lower().startswith("team:"):
        return str(subject or "")
    name = str(subject)[5:].strip()
    try:
        from . import logos
        code = logos.code_of(name)
        if code:
            return f"team:{logos.team_name(code)}"
    except Exception:  # noqa: BLE001 - the stored spelling still reads
        pass
    return f"team:{name}"


def derive(slot: dict) -> dict:
    """{kind, caption, credit, check, subject} for a slot's own photo, from its stored fields."""
    src = str(slot.get("src") or "")
    card_type = str(slot.get("cardType") or slot.get("card_type") or "")
    subject = team_label(str(slot.get("subject") or ""))
    title, event = str(slot.get("title") or ""), str(slot.get("event") or "")
    if src == "logo" or card_type == "logo":
        name = subject[5:] if subject.lower().startswith("team:") else (title[:-5] if title.endswith(" logo") else title)
        return {"kind": "logo", "caption": "", "credit": f"Logo · {name}".strip(), "check": "logo",
                "subject": subject or (f"team:{name}" if name else "")}
    if src == "post":                   # desk/alternatives.py (a): an official account's own post image
        who = str(slot.get("owner") or title).lstrip("@")
        return {"kind": "photo", "caption": "", "credit": f"Official post · @{who}" if who else "Official post",
                "check": "post", "subject": subject}
    if src == "art":                    # desk/alternatives.py (e): the event's own art from its Liquipedia page
        name = event or title
        return {"kind": "event", "caption": "", "credit": f"Liquipedia · {name}".strip(" ·")[:160], "check": "event",
                "subject": subject}
    if src == "stock" or card_type == "stage":
        label = str(slot.get("label") or "") or _event_credit(event, title) or "VALORANT event"
        return {"kind": "event", "caption": str(slot.get("caption") or ""), "credit": f"Riot Flickr · {label}",
                "check": "event", "subject": subject}
    if src == "liquipedia":
        return {"kind": "photo", "caption": str(slot.get("caption") or title), "credit": f"Liquipedia · {title}"[:160],
                "check": "caption", "subject": subject}
    if src == "video":
        return {"kind": "photo", "caption": str(slot.get("caption") or ""), "credit": "Clip frame", "check": "event",
                "subject": subject}
    if src in ("upload", "user"):
        return {"kind": "photo", "caption": "", "credit": "Your photo", "check": "caption", "subject": subject}
    if src == "quote":
        return {"kind": "photo", "caption": str(slot.get("caption") or ""), "credit": "Quote Desk photo",
                "check": "caption", "subject": subject}
    credit = _event_credit(event, title)
    return {"kind": "photo", "caption": str(slot.get("caption") or title), "check": "caption", "subject": subject,
            "credit": f"Riot Flickr · {credit}" if credit else "Riot Flickr"}


def own(slot: dict) -> dict:
    """The slot's own photo: its stored fields first, derived ones for what is missing."""
    got = derive(slot)
    for k in ("kind", "caption", "credit", "check"):
        v = slot.get(k)
        if isinstance(v, str) and (v or k == "caption"):
            if k == "kind" and v not in KINDS or k == "check" and v not in CHECKS:
                continue
            got[k] = v
    if got["kind"] == "logo":
        got["caption"] = ""
    return got


def info(slot: Any, lean: bool = False) -> dict | None:
    """What the page shows in this slot now: the slot's own photo once its bytes are in, else the stand-in on
    screen (prevInfo), else the photo that is coming. None for an empty slot."""
    if not isinstance(slot, dict) or not (slot.get("url") or slot.get("flickrId") or slot.get("key")
                                          or (slot.get("keys") or {}).get("full") or slot.get("prev")):
        return None
    has = slot.get("has") or {}
    shown = own(slot)
    if not has.get("full") and isinstance(slot.get("prevInfo"), dict) and (slot.get("prev") or {}).get("full"):
        shown = {**shown, **{k: str(slot["prevInfo"].get(k) or "") for k in INFO_KEYS}}
    if lean and len(shown.get("caption") or "") > LEAN_CAPTION:
        shown["caption"] = shown["caption"][:LEAN_CAPTION - 1].rstrip() + "…"
    if slot.get("photoSetBy") == "george":                 # contract 2: the page marks George's own picks
        shown["photoSetBy"] = "george"
    return shown


def stamp(slot: dict | None, choice: dict | None = None) -> dict | None:
    """A slot about to be stored, with its contract 1 fields (and the choice's caption and check)."""
    if not isinstance(slot, dict):
        return slot
    if isinstance(choice, dict):
        if choice.get("caption") and not slot.get("caption"):
            slot["caption"] = str(choice["caption"])[:300]
        if choice.get("check") in CHECKS:
            slot["check"] = str(choice["check"])
        if choice.get("card_type") == "logo" or choice.get("src") == "logo":
            slot["kind"] = "logo"
    got = own(slot)
    for k in ("kind", "caption", "credit", "check"):
        slot[k] = got[k]
    return slot


def shown_key(slot: dict | None) -> str:
    """The photo-option key (contract 3) of what a slot shows: "logo:<CODE>", "event:<key>", "flickr:<id>",
    "lp:<file>", "post:<tweet id>-<n>", "art:<KEY>", or "" for an upload or a clip's frame."""
    if not isinstance(slot, dict):
        return ""
    if not (slot.get("has") or {}).get("full") and slot.get("prevKey"):
        return str(slot["prevKey"])
    return option_key(slot)


def option_key(c: dict | None) -> str:
    """A slot's or a choice's own option key."""
    if not isinstance(c, dict):
        return ""
    src = str(c.get("src") or "")
    key = str(c.get("key") or "")
    if src == "logo" or key.startswith("logo:"):
        return key if key.startswith("logo:") else f"logo:{key}"
    if src in ("post", "art") or key.startswith(("post:", "art:")):
        return key if key.startswith(("post:", "art:")) else ""
    if src == "stock" or str(c.get("cardType") or c.get("card_type") or "") == "stage":
        return f"event:{_safe(key)}" if key else ""
    if src == "liquipedia":
        name = str(c.get("url") or "").rsplit("/", 1)[-1]
        return f"lp:{name}" if name else ""
    pid = str(c.get("flickrId") or c.get("flickr_id") or "")
    return f"flickr:{pid}" if pid and src in ("flickr", "") else ""


def board(doc: dict, lean: bool = True) -> dict:
    """photoInfo for board_draft and feed rows: {"1": info or None, "2": info or None}, captions cut to
    LEAN_CAPTION so a feed row and the draft an action answers stay the same (/board/photos has them whole)."""
    photos = doc.get("photos") or {}
    return {s: info(photos.get(s), lean) for s in ("1", "2")}
