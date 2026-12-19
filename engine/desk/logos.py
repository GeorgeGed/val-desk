"""Team logo cards (photos lane, round 3): George's 2027 Kickoff pack as 5:7 JPEGs in engine/assets/logos.

George, 18 Dec 2026: "if we don't have a second photo for one of the players, then yeah, we would need to kind of
utilize those logos." A logo card is local bytes, so it can fill a slot the moment a card is stored: as the team's
own picture on a team story, as image 2 when a player has only one good photo, as the stand-in while a Riot photo
is still downloading, and as an option in the board's photo picker.

engine/assets/logos/manifest.json maps each card to its roster_teams.json code (tools/import_logos.py). The bytes
go to the bucket once per card version (logo/<CODE>-<hash>-{full,thumb}.jpg) so a draft slot can point at them like
any other photo. A team the pack has no card for gets one made from its Liquipedia logo the pack's way
(desk/lplogos.py, photos8): given a desk, code_of hands out its "LP-<SLUG>" code once it is banked, and every
function here takes that code like a pack code.
"""
from __future__ import annotations

import hashlib
import io
import json
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image

from . import lplogos
from .context import Desk
from .store import CACHE

LOGO_DIR = Path(__file__).resolve().parent.parent / "assets" / "logos"
CACHE_DOC = "logos"              # cache/logos: {code: {"v": hash, "full": key, "thumb": key}}
THUMB = (360, 504)               # desk/facecrop.py THUMB
_lock = threading.Lock()
_thumbs: dict[str, bytes] = {}


@lru_cache(maxsize=1)
def manifest() -> dict[str, dict]:
    """{code: {code, name, card, group, region, file}} for every card in the pack."""
    try:
        data = json.loads((LOGO_DIR / "manifest.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for row in data.get("teams") or []:
        code = str(row.get("code") or "").upper()
        if code and (LOGO_DIR / str(row.get("file") or "")).is_file():
            out[code] = {**row, "code": code}
    return out


def unmapped() -> list[dict]:
    try:
        return list(json.loads((LOGO_DIR / "manifest.json").read_text("utf-8")).get("unmapped") or [])
    except (OSError, ValueError):
        return []


def field_codes() -> list[str]:
    """The 2027 Kickoff field George's pack covers (ROUND3 contract 7), as roster codes."""
    return list(manifest())


def code_of(team: Any, idx: Any = None, desk: Desk | None = None) -> str | None:
    """The logo code for a team: a code, a name, a "team:<name>" subject or a {code, name} row. None when the team
    has no card. With a desk, a team the pack lacks gets its banked Liquipedia card's "LP-<SLUG>" code."""
    from news.roster import find_team  # noqa: PLC0415 - news imports stay out of module load
    names: list[str] = []
    if isinstance(team, dict):
        for k in ("code", "team_code"):
            c = str(team.get(k) or "").upper()
            if c in manifest():
                return c
        team = team.get("name") or team.get("code") or team.get("team_code") or ""
    text = str(team or "").strip()
    if text.lower().startswith("team:"):
        text = text[5:].strip()
    if not text:
        return None
    if text.upper() in manifest():
        return text.upper()
    if lplogos.is_code(text):
        return text.upper() if lplogos.keys(desk, text) else None
    if idx is not None:
        try:
            row = find_team(text, idx)
        except (KeyError, TypeError):            # a bare index (the roster failed to build): names still match
            row = None
        code = str((row or {}).get("code") or "").upper()
        if code in manifest():
            return code
        if row and row.get("name"):
            names.append(str(row["name"]))
    low = text.lower()
    for code, row in manifest().items():
        if low in (str(row.get("name") or "").lower(), str(row.get("card") or "").lower()):
            return code
    if desk is not None:
        for name in [*names, text]:
            got = lplogos.code_for(desk, name)
            if got:
                return got
    return None


def team_name(code: str, desk: Desk | None = None) -> str:
    if lplogos.is_code(code):
        return lplogos.name_of(code, desk)
    row = manifest().get(str(code or "").upper()) or {}
    return str(row.get("name") or code)


def card_bytes(code: str, kind: str = "full", desk: Desk | None = None) -> bytes | None:
    """The card's JPEG: full (1000x1400) from the pack, thumb (360x504) made once per process; a Liquipedia card's
    from the bucket (it needs the desk)."""
    if lplogos.is_code(code):
        return lplogos.card_bytes(desk, code, kind)
    row = manifest().get(str(code or "").upper())
    if not row:
        return None
    try:
        full = (LOGO_DIR / row["file"]).read_bytes()
    except OSError:
        return None
    if kind != "thumb":
        return full
    with _lock:
        got = _thumbs.get(row["code"])
    if got is None:
        with Image.open(io.BytesIO(full)) as im:
            small = im.convert("RGB").resize(THUMB, Image.LANCZOS)
        buf = io.BytesIO()
        small.save(buf, "JPEG", quality=85, optimize=True)
        got = buf.getvalue()
        with _lock:
            _thumbs[row["code"]] = got
    return got


def _version(code: str) -> str:
    data = card_bytes(code) or b""
    return hashlib.sha1(data).hexdigest()[:10]


def keys(desk: Desk, code: str) -> dict | None:
    """{"full": key, "thumb": key} in the bucket for this card, put there on first use."""
    code = str(code or "").upper()
    if lplogos.is_code(code):
        return lplogos.keys(desk, code)
    if code not in manifest():
        return None
    v = _version(code)
    cache = desk.store.get(CACHE, CACHE_DOC) or {}
    have = cache.get(code) or {}
    if have.get("v") == v and have.get("full") and have.get("thumb"):
        return {"full": have["full"], "thumb": have["thumb"]}
    out = {}
    for kind in ("full", "thumb"):
        key = f"logo/{code}-{v}-{kind}.jpg"
        desk.images.put(key, card_bytes(code, kind) or b"", "image/jpeg")
        out[kind] = key

    def fn(cur: dict | None) -> dict:
        doc = dict(cur or {})
        doc[code] = {"v": v, **out}
        return doc
    desk.store.mutate(CACHE, CACHE_DOC, fn)
    return out


def choice(desk: Desk, code: str) -> dict | None:
    """A photo choice for photojobs.ready_slot: the logo card with its bytes already in the bucket."""
    code = str(code or "").upper()
    if lplogos.is_code(code):
        return lplogos.choice(desk, code)
    k = keys(desk, code)
    if not k:
        return None
    name = team_name(code)
    return {"src": "logo", "key": f"logo:{code}", "subject": f"team:{name.lower()}", "title": f"{name} logo",
            "event": "", "card_type": "logo", "gcs_key": k["full"], "gcs_thumb": k["thumb"], "url": "", "thumb": ""}


def info(code: str, desk: Desk | None = None) -> dict:
    """photoInfo for a logo slot (ROUND3 contract 1)."""
    name = team_name(code, desk)
    return {"kind": "logo", "caption": "", "credit": f"Logo · {name}", "check": "logo", "subject": f"team:{name}"}
