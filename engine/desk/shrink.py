"""Keep every image small enough to cross the claude.ai connector in one board_image answer.

Quote Desk photos arrive at full camera quality (up to ~600 KB) and the board uploads whatever George
picks. Each stored photo gets a card-size full (fits 1000x1400, at most FULL_MAX bytes) and a
360x504 thumb, so the feed's tiles stay light. serve() is the last guard for anything stored before
this existed: an answer over SERVE_MAX is re-encoded on the way out.
"""
from __future__ import annotations

import io
import threading
from collections import OrderedDict

FULL_BOX = (1000, 1400)
THUMB_BOX = (360, 504)
FULL_MAX = 240 * 1024
THUMB_MAX = 60 * 1024
SERVE_MAX = 300 * 1024          # about 400 KB once base64-encoded
QUALITIES = (86, 80, 74, 68, 60, 52)

_cache: OrderedDict[tuple, tuple[bytes, str]] = OrderedDict()
_cache_lock = threading.Lock()
_CACHE_ITEMS = 48


def _open(data: bytes):
    from PIL import Image, ImageOps

    im = Image.open(io.BytesIO(data))
    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        flat = Image.new("RGB", im.size, (0, 0, 0))
        flat.paste(im, mask=im.getchannel("A"))
        return flat
    return im.convert("RGB") if im.mode != "RGB" else im


def _encode(im, box: tuple[int, int], max_bytes: int) -> bytes:
    from PIL import Image

    im = im.copy()
    im.thumbnail(box, Image.Resampling.LANCZOS)
    out = b""
    for q in QUALITIES:
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=q, optimize=True, progressive=True)
        out = buf.getvalue()
        if len(out) <= max_bytes:
            break
    return out


def card(data: bytes) -> tuple[bytes, bytes]:
    """(full, thumb) JPEGs for one photo. Raises when the bytes are not a readable image."""
    im = _open(data)
    return _encode(im, FULL_BOX, FULL_MAX), _encode(im, THUMB_BOX, THUMB_MAX)


def serve(key: str, data: bytes, mime: str, thumb: bool = False) -> tuple[bytes, str]:
    """The bytes to send: as stored when small enough, else a re-encoded copy (cached per key)."""
    limit = THUMB_MAX * 2 if thumb else SERVE_MAX
    if len(data) <= limit:
        return data, mime
    ck = (key, len(data), thumb)
    with _cache_lock:
        hit = _cache.get(ck)
        if hit:
            _cache.move_to_end(ck)
            return hit
    try:
        im = _open(data)
        out = (_encode(im, THUMB_BOX if thumb else FULL_BOX, THUMB_MAX if thumb else FULL_MAX), "image/jpeg")
    except Exception:  # noqa: BLE001 - an unreadable file goes out as stored; the board reports what it gets
        return data, mime
    with _cache_lock:
        _cache[ck] = out
        while len(_cache) > _CACHE_ITEMS:
            _cache.popitem(last=False)
    return out
