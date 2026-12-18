"""Option previews (preview lane, 18 Dec 2026): every photo the Photos panel offers shows its thumbnail.

George, 18 Dec 2026, on #520 (VERNO · MIBR): "need to fix this". Every alternative under VERNO · PLAYER was a
blank "NO PREVIEW" tile, so he could not pick one. Those Riot photos (VCT Americas 2026 Stage 2, 21-29 Aug) had
no thumbnail anywhere and /board/opt64 answered {"missing": true, "reason": "Not downloaded yet."}. Opening the
panel had queued them as the player library's "lib" jobs, and every lib job fetched the photo's 2048 px
rendition (_k). Flickr's CDN answers 429 to a cold photo's large renditions for minutes to hours, through the
relay and from George's Mac alike (photos3): the engine logged "_k HTTP 429, 3K HTTP 429, 4K HTTP 429, 1600 HTTP
429, 5K HTTP 429, Original HTTP 429" for each, and six refusals in a row paused every download the Mac had,
card photos included, for five minutes. The same photos' 1024 px (_b) and 800 px (_c) renditions load at once.

A preview is a 360x504 thumbnail, so it never waits on the large sizes:

  sources(row)    the renditions to try: _b (Flickr gives every size up to 1024 px the secret of the _c thumb
                  its search returned), then the _c itself; a Liquipedia file as it is. Only a photo with no
                  small URL at all falls back to its own (large) URL. A _c built from a _k secret answers 410
                  (news/photos.py STAGE_PHOTOS), so a _k's secret is never reused.
  make(...)       the first source that loads, through the face rails a card gets (facecrop.build_thumb: a
                  two-shot, a frame with no face in focus or bytes that are no photo are refused).
  note(...)       /board/photos records where the preview of each option it lists without bytes comes from
                  (cache/optsrc). Only those options are ever previewed, so the identity rule
                  (photooptions.identity_ok, a caption naming that person alone) has already passed them.
  for_key(...)    /board/opt64's miss: the noted option's preview, made now through the relay (news/relay.py)
                  and kept at lib/<id>-thumb.jpg, where /board/opt64 and the player library already look.
                  When it cannot be made the answer says whether to ask again ({"retry": true}: Flickr would
                  not serve it this time) or never ({"gone": true}: refused by the rails, or no such photo),
                  and a refused option leaves the next options answer.

The tick's photo step makes the library's queued previews the same way (desk/photofetch.py), and the Mac
helper gets the _b for them while the engine is not fetching (photojobs.pending and jobs), so nothing asks for
a _k for a preview any more. Previews never call the Flickr API.
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlsplit

from news import relay

from . import facecrop
from . import images as img
from .store import CACHE
from .util import iso, safe_id, slug

DOC = "optsrc"                  # cache/optsrc: {rows: [{key, src: [url], mode, lib, at, refused?}]}
ROWS_MAX = 600
KINDS = ("flickr", "event", "lp")
GAP_S = 0.25                    # between two preview downloads on one instance: cached CDN sizes, not the API
TIMEOUT_S = 12                  # a preview is asked for while George waits on the panel
COOL_S = 20.0                   # a preview Flickr would not serve is not fetched again this soon
GONE = (404, 410)

# https://live.staticflickr.com/<server>/<id>_<secret>[_<size>].jpg. Sizes up to 1024 px share the base secret.
_FLICKR = re.compile(r"^(https://(?:live|farm\d+)\.staticflickr\.com/\d+/\d{5,}_[0-9a-f]{6,})(?:_([a-z0-9]{1,2}))?"
                     r"\.(jpe?g)$", re.I)
_BASE_SECRET = ("", "s", "q", "t", "m", "n", "w", "z", "c", "b")

_pace_lock = threading.Lock()
_last = [0.0]
_cool: dict[str, float] = {}


@dataclass
class Made:
    thumb: bytes = b""
    reason: str = ""
    gone: bool = False          # it can never show: the rails refused it, or Flickr no longer has it
    served: str = ""            # the URL it came from
    note: str = ""              # what the rails saw


# ── where a preview comes from ──────────────────────────────────────────────
def _small(url: str) -> list[str]:
    m = _FLICKR.match(str(url or ""))
    if not m or (m.group(2) or "").lower() not in _BASE_SECRET:
        return []
    return [f"{m.group(1)}_b.{m.group(3)}", f"{m.group(1)}_c.{m.group(3)}"]


def sources(row: dict) -> list[str]:
    """The renditions this photo's preview may come from, best first, each one the relay fetches."""
    thumb, url = str(row.get("thumb") or ""), str(row.get("url") or "")
    if str(row.get("src") or "") == "liquipedia":
        out = [thumb, url]
    else:
        out = _small(thumb) or _small(url)
        if not out:     # Flickr's search gave another small size (url_l), or a URL we cannot read: as it is
            out = [thumb, url]
    return [u for u in dict.fromkeys(out) if u and relay.allowed(u)]


def mode_of(row: dict) -> str:
    """How the rails crop it (photofetch.mode_of for a row): stage = plain centre, group = team shot, else one face."""
    card_type = str(row.get("card_type") or row.get("cardType") or "").lower()
    if row.get("stage") or card_type == "stage" or str(row.get("src") or "") == "stock":
        return "stage"
    return "group" if row.get("group") or card_type == "group" else "solo"


def preview_key(key: str) -> str:
    """Where an option's preview is kept: a Riot photo's is the library's own thumb (lib/<id>-thumb.jpg)."""
    kind, _, rest = str(key or "").partition(":")
    if kind == "flickr":
        return img.lib_key(safe_id(rest), "thumb")
    return img.lib_key(f"{kind}-{slug(rest)}", "thumb")


# ── making one ──────────────────────────────────────────────────────────────
def _size(url: str) -> str:
    m = re.search(r"_([a-z0-9]{1,2})\.(?:jpe?g|png)$", urlsplit(url).path, re.I)
    return f"_{m.group(1).lower()}" if m else (urlsplit(url).hostname or "url")


def make(urls: list[str], mode: str, get: Callable[[str], Any]) -> Made:
    """The preview from the first URL that loads (get: photofetch.Fetcher.get), through the face rails.
    Never raises."""
    if not urls:
        return Made(reason="no copy of this photo the desk can fetch", gone=True)
    if mode != "stage" and not facecrop.available():
        return Made(reason=facecrop.BLIND)
    data, served, tried, statuses = None, "", [], []
    for url in urls:
        got = get(url)
        tried.append(f"{_size(url)} {got.note}")
        if got.body is not None:
            data, served = got.body, url
            break
        statuses.append(got.status)
        if got.status is None:      # the relay or the network: another size will not do better this minute
            break
    if data is None:
        trail = ", ".join(tried)
        host = "Liquipedia" if all(urlsplit(u).hostname == "liquipedia.net" for u in urls) else "Flickr"
        if statuses and all(s in GONE for s in statuses):
            return Made(reason=f"{host} no longer serves this photo ({trail})", gone=True)
        return Made(reason=f"{host} would not serve it this time ({trail})")
    try:
        card = facecrop.build_thumb(data, mode)
    except facecrop.Unreadable as exc:
        return Made(reason=f"not a readable photo ({exc})")
    except Exception as exc:  # noqa: BLE001 - OpenCV or PIL choking on this photo: it will choke again
        return Made(reason=f"could not crop it: {type(exc).__name__}: {exc}", gone=True)
    if card.reason == facecrop.BLIND:
        return Made(reason=card.reason)
    if card.reason:
        return Made(reason=card.reason, gone=True, note=card.note)
    return Made(thumb=card.thumb, served=served, note=card.note)


# ── /board/photos notes, /board/opt64 makes ─────────────────────────────────
def notes(desk: Any) -> dict[str, dict]:
    """cache/optsrc by option key."""
    try:
        rows = (desk.store.get(CACHE, DOC) or {}).get("rows") or []
    except Exception:  # noqa: BLE001 - no notes: options still list, previews wait for the tick
        return {}
    return {str(r.get("key")): r for r in rows if isinstance(r, dict) and r.get("key")}


def entry(key: str, row: dict, lib: str = "") -> dict:
    """A note for an option listed without bytes: where its preview comes from, how it is cropped and, for a
    person's Riot photo, the library list it joined (photooptions._queue_thumbs)."""
    return {"key": key, "src": sources(row), "mode": mode_of(row), "lib": lib if key.startswith("flickr:") else ""}


def note(desk: Any, entries: list[dict], have: dict[str, dict] | None = None) -> None:
    """Remember the entries (only what is new or changed is written). A refusal stays with the same sources."""
    have = notes(desk) if have is None else have
    same = ("src", "mode", "lib")
    fresh = {e["key"]: e for e in entries
             if e.get("key") and any((have.get(e["key"]) or {}).get(k) != e.get(k) for k in same)}
    if not fresh:
        return
    at = iso(desk.now())

    def fn(cur: dict | None) -> dict:
        rows = [r for r in (cur or {}).get("rows") or [] if isinstance(r, dict)]
        old = {r.get("key"): r for r in rows}
        kept = [r for r in rows if r.get("key") not in fresh]
        add = []
        for key, e in fresh.items():
            row = {**e, "at": at}
            prev = old.get(key) or {}
            if prev.get("refused") and prev.get("src") == e.get("src"):
                row["refused"] = prev["refused"]
            add.append(row)
        return {"rows": (kept + add)[-ROWS_MAX:]}
    try:
        desk.store.mutate(CACHE, DOC, fn)
    except Exception:  # noqa: BLE001 - only a preview: the options answer still goes out
        pass


def _pace() -> None:
    with _pace_lock:
        wait = _last[0] + GAP_S - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.monotonic()


def _store(desk: Any, key: str, row: dict, thumb: bytes) -> None:
    kind, _, rest = key.partition(":")
    if kind == "flickr" and row.get("lib"):
        from .photojobs import upload  # noqa: PLC0415 - photojobs imports this module
        code, _ = upload(desk, f"lib-{row['lib']}", safe_id(rest), "thumb", None, thumb)
        if code == 200:
            return                                  # the library row has its thumb: its lib job is done
    desk.images.put(preview_key(key), thumb, "image/jpeg")


def _refuse(desk: Any, key: str, row: dict, reason: str) -> None:
    reason = desk.scrub(reason, 200) if hasattr(desk, "scrub") else reason[:200]

    def fn(cur: dict | None) -> dict:
        rows = [r for r in (cur or {}).get("rows") or [] if isinstance(r, dict)]
        return {"rows": [{**r, "refused": reason} if r.get("key") == key else r for r in rows]}
    try:
        desk.store.mutate(CACHE, DOC, fn)
        kind, _, rest = key.partition(":")
        if kind == "flickr" and row.get("lib"):
            from .photojobs import reject  # noqa: PLC0415
            reject(desk, f"lib-{row['lib']}", safe_id(rest), None, reason)
    except Exception:  # noqa: BLE001 - the page drops the tile anyway; the next try refuses it again
        pass


def for_key(desk: Any, key: str, reason: str = "Not downloaded yet.") -> tuple[tuple[bytes, str] | None, dict]:
    """/board/opt64's miss for a thumb: ((bytes, mime), {}) made now, else (None, {reason, retry | gone}).
    `reason` is what option_bytes said, for an option /board/photos never listed."""
    row = notes(desk).get(key)
    if not row:
        return None, {"reason": reason, "retry": True}
    if row.get("refused"):
        return None, {"reason": f"This photo cannot be shown: {row['refused']}", "gone": True}
    if not relay.relay_on():
        return None, {"reason": reason, "retry": True}
    if _cool.get(key, 0.0) > time.monotonic():
        return None, {"reason": "Flickr would not serve it a moment ago. Asking again shortly.", "retry": True}
    from .photofetch import Fetcher, family  # noqa: PLC0415 - photofetch imports this module

    fetcher = Fetcher(timeout=TIMEOUT_S)          # no Flickr key: a preview never walks the large sizes

    def get(url: str) -> Any:
        if family(url) == "flickr":
            _pace()
        return fetcher.get(url)
    made = make(list(row.get("src") or []), str(row.get("mode") or "solo"), get)
    if made.thumb:
        _store(desk, key, row, made.thumb)
        _cool.pop(key, None)
        return (made.thumb, "image/jpeg"), {}
    if made.gone:
        _refuse(desk, key, row, made.reason)
        return None, {"reason": f"This photo cannot be shown: {made.reason}", "gone": True}
    if len(_cool) > 2000:
        _cool.clear()
    _cool[key] = time.monotonic() + COOL_S
    return None, {"reason": f"Not downloaded yet: {made.reason}", "retry": True}
