"""5:7 cards drawn in the engine with Pillow, on the photo the Mac helper cropped. OWNER: results lane.

The design is the n8n desk's approved compact card (valbot-n8n card-design/n8n/compact-card.js), the one
George signed off for stats on 24 September 2026 ("two 5:7 images showcasing the top 2 performers with a
flickr image with their playername and then their rating ... keep everything exact"): the photo fills the
card, a blue kicker tag up top, the subject in white Tungsten Black italic capitals, the verdict in Tungsten
on a blue slab, a dark scrim at the foot, a soft shadow pool under the type, a faint cool overlay, four
corner marks, the white Polymarket logo and 5% grain. Never a plain graphic: every card sits on a real
photo, and colour stays off the photo itself (Brain: graphics-real-photos).

The n8n card was 1200x1500 and measured the chin with a face model in headless Chrome. The engine has no
face model, but it does not need one here: the Mac helper crops every solo photo through the Quote Desk's
rails, which put the eyes at 36% of the card's height and centre the face (hermes_images/crop.py
EYE_LINE), so the type starts at 54% of the height, the n8n design's own cap for "3.5% below the chin".
Every fixed pixel size of the n8n card is scaled by 1000/1200.

Cards are never stored in place of the photo: compose_slot() keeps the clean photo's keys
(keys.photoFull / photoThumb) and points the served keys at the card, so New photo, a re-upload or new
words simply draw the card again.
"""
from __future__ import annotations

import hashlib
import io
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import images as img
from .drafts import get_draft, mutate_draft
from .shrink import FULL_BOX, FULL_MAX, THUMB_BOX, THUMB_MAX, _encode

ASSETS = Path(__file__).resolve().parent.parent / "assets"
FONT_DIR = ASSETS / "fonts"
TUNGSTEN = "Tungsten-Black.otf"
PROXIMA_XB = "Proxima Nova Extrabold.ttf"
LOGO = "logo-white.png"

W, H = FULL_BOX
K = W / 1200.0
BLUE = (46, 92, 255)
INK = (8, 12, 24)
TEXT_TOP = 0.54
SKEW = 0.21                 # the browser's synthetic italic: Tungsten Black has no italic face
SHADOWS = ((2, 4, 0.70), (6, 22, 0.66), (18, 60, 0.80))   # (dy, blur, alpha) in n8n pixels, top-most first


class FontsMissing(Exception):
    pass


class Fonts:
    """The bundled Tungsten Black and Proxima Nova Extrabold, plus the white logo. Tests may pass any
    FreeType font paths; production refuses to draw a card without the real ones."""

    def __init__(self, head: Path | str, tag: Path | str, logo: Path | str | None) -> None:
        self.head_path = str(head)
        self.tag_path = str(tag)
        self.logo_path = str(logo) if logo else ""
        self._cache: dict[tuple[str, int], Any] = {}

    @classmethod
    def bundled(cls, root: Path | None = None) -> "Fonts":
        root = Path(root) if root else ASSETS
        fonts = root / "fonts"
        need = [fonts / TUNGSTEN, fonts / PROXIMA_XB, root / LOGO]
        missing = [p.name for p in need if not p.is_file()]
        if missing:
            raise FontsMissing("card fonts or logo missing from the engine image: " + ", ".join(missing))
        return cls(fonts / TUNGSTEN, fonts / PROXIMA_XB, root / LOGO)

    @classmethod
    def stand_in(cls) -> "Fonts":
        """Pillow's own font with the real logo: for tests, where the licensed fonts are not checked in."""
        return cls("", "", ASSETS / LOGO if (ASSETS / LOGO).is_file() else None)

    def font(self, which: str, size: int):
        from PIL import ImageFont

        size = max(4, int(size))
        key = (which, size)
        if key not in self._cache:
            path = self.head_path if which == "head" else self.tag_path
            self._cache[key] = ImageFont.truetype(path, size) if path else ImageFont.load_default(size=size)
        return self._cache[key]

    def logo(self):
        from PIL import Image

        if not self.logo_path:
            return None
        return _logo(self.logo_path)


@lru_cache(maxsize=2)
def _logo(path: str):
    from PIL import Image

    return Image.open(path).convert("RGBA")


def spec_hash(spec: dict | None) -> str:
    return hashlib.sha1(json.dumps(spec or {}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


# ── drawing helpers ───────────────────────────────────────────────────────────
def _fit_photo(photo):
    from PIL import ImageOps

    photo = ImageOps.exif_transpose(photo).convert("RGB")
    if photo.size == (W, H):
        return photo
    # The helper sends 1000x1400 already; anything else is covered the same way, eyes kept high.
    return ImageOps.fit(photo, (W, H), centering=(0.5, 0.36))


def _vertical(stops: list[tuple[float, float]], height: int):
    """An L-mode 1 x height alpha ramp through (position 0-1, alpha 0-1) stops."""
    from PIL import Image

    col = Image.new("L", (1, height))
    px = col.load()
    for y in range(height):
        t = y / max(1, height - 1)
        a = stops[-1][1]
        for (p0, a0), (p1, a1) in zip(stops, stops[1:]):
            if p0 <= t <= p1:
                a = a0 + (a1 - a0) * ((t - p0) / (p1 - p0) if p1 > p0 else 0)
                break
        px[0, y] = max(0, min(255, round(a * 255)))
    return col


def _scrim_stops(band: float = 0.34, max_op: float = 0.86) -> list[tuple[float, float]]:
    hold = max(0.0, 1 - band)
    stops = [(0.0, 0.16), (0.12, 0.0), (hold, 0.0)]
    for i in range(1, 11):
        t = i / 10
        eased = t * t * t * (t * (t * 6 - 15) + 10)
        stops.append((hold + (1 - hold) * t, max_op * eased))
    return stops


def _grade(card):
    from PIL import Image

    alpha = _vertical(_scrim_stops(), H).resize((W, H))
    card.paste(Image.new("RGB", (W, H), INK), (0, 0), alpha)


def _cool(card):
    """linear-gradient(200deg, rgba(46,92,255,.15), rgba(8,12,24,.10) 60%), mix-blend-mode: overlay."""
    from PIL import Image, ImageChops

    small_w, small_h = 50, 70
    colour = Image.new("RGB", (small_w, small_h))
    alpha = Image.new("L", (small_w, small_h))
    cp, ap = colour.load(), alpha.load()
    # 200deg points down and a little left: progress grows along (-sin20, cos20).
    import math

    dx, dy = -math.sin(math.radians(20)), math.cos(math.radians(20))
    corners = [(x * dx + y * dy) for x in (0, 1) for y in (0, 1.4)]
    lo, hi = min(corners), max(corners)
    for y in range(small_h):
        for x in range(small_w):
            t = ((x / small_w) * dx + (y / small_w) * dy - lo) / (hi - lo)
            u = min(1.0, t / 0.6)
            c = tuple(round(BLUE[i] + (INK[i] - BLUE[i]) * u) for i in range(3))
            a = 0.15 + (0.10 - 0.15) * u
            cp[x, y] = c
            ap[x, y] = round(a * 255)
    colour = colour.resize((W, H))
    alpha = alpha.resize((W, H))
    card.paste(ImageChops.overlay(card, colour), (0, 0), alpha)


def _pool(card, top: float):
    """The soft dark ellipse that seats the type (compact-card.js #pool)."""
    from PIL import Image

    rx, ry = round(W * 0.62), round(H * 0.115)
    cx, cy = W / 2, top + H * 0.085
    stops = [(0.0, 0.60), (0.38, 0.42), (0.66, 0.20), (1.0, 0.0)]

    def alpha_at(v: int) -> int:
        r = v / 181.0           # Image.radial_gradient is 181 at the middle of each edge, 255 in the corners
        for (p0, a0), (p1, a1) in zip(stops, stops[1:]):
            if p0 <= r <= p1:
                return round((a0 + (a1 - a0) * (r - p0) / (p1 - p0)) * 255)
        return 0

    grad = Image.radial_gradient("L").point([alpha_at(v) for v in range(256)])
    grad = grad.resize((2 * rx, 2 * ry))
    card.paste(Image.new("RGB", grad.size, INK), (round(cx - rx), round(cy - ry)), grad)


def _grain(card):
    from PIL import Image

    noise = Image.effect_noise((W, H), 48).convert("RGB")
    return Image.blend(card, noise, 0.05)


def _corners(card):
    from PIL import Image, ImageDraw

    layer = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(layer)
    inset, size, stroke = 42 * K, 26 * K, max(1, round(2.2 * K))
    # top left: a dashed square at 80% white
    x0, y0 = inset, inset
    x1, y1 = x0 + size, y0 + size
    dash = max(2, round(4 * K))
    for edge in (((x0, y0), (x1, y0)), ((x0, y1), (x1, y1)), ((x0, y0), (x0, y1)), ((x1, y0), (x1, y1))):
        (ax, ay), (bx, by) = edge
        length = max(abs(bx - ax), abs(by - ay))
        steps = int(length // (2 * dash)) + 1
        for i in range(steps):
            s = i * 2 * dash
            e = min(length, s + dash)
            if ax == bx:
                d.line([(ax, ay + s), (ax, ay + e)], fill=204, width=stroke)
            else:
                d.line([(ax + s, ay), (ax + e, ay)], fill=204, width=stroke)
    for cx, cy in ((W - inset - size / 2, inset + size / 2), (inset + size / 2, H - inset - size / 2),
                   (W - inset - size / 2, H - inset - size / 2)):
        d.line([(cx, cy - size / 2), (cx, cy + size / 2)], fill=255, width=stroke)
        d.line([(cx - size / 2, cy), (cx + size / 2, cy)], fill=255, width=stroke)
    layer = layer.point(lambda v: v // 2)            # .corner{opacity:.5}
    card.paste(Image.new("RGB", (W, H), (255, 255, 255)), (0, 0), layer)


def _logo_on(card, fonts: Fonts):
    from PIL import Image, ImageFilter

    logo = fonts.logo()
    if logo is None:
        return
    lw = round(236 * K)
    lh = round(logo.height * lw / logo.width)
    logo = logo.resize((lw, lh), Image.Resampling.LANCZOS)
    x = round((W - lw) / 2)
    y = round(H - 46 * K - lh)
    a = logo.getchannel("A")
    shadow = Image.new("L", (W, H), 0)
    shadow.paste(a.point(lambda v: round(v * 0.6)), (x, y + round(3 * K)))
    shadow = shadow.filter(ImageFilter.GaussianBlur(7 * K))
    card.paste(Image.new("RGB", (W, H), (0, 0, 0)), (0, 0), shadow)
    card.paste(logo.convert("RGB"), (x, y), a.point(lambda v: round(v * 0.97)))


def _advance(font, s: str, spacing: float = 0.0, word_spacing: float = 0.0) -> float:
    if not s:
        return 0.0
    if not spacing:
        words = s.split(" ")
        return sum(font.getlength(w) for w in words) + (len(words) - 1) * (font.getlength(" ") + word_spacing)
    return sum(font.getlength(ch) for ch in s) + spacing * len(s)


def _fit(fonts: Fonts, which: str, s: str, max_w: float, max_h: float, *, line: float = 0.82,
         spacing_em: float = 0.0, word_em: float = 0.0) -> int:
    lo, hi = 8, 900
    while lo < hi:
        mid = (lo + hi + 1) // 2
        f = fonts.font(which, mid)
        wide = _advance(f, s, spacing_em * mid, word_em * mid)
        if wide <= max_w and line * mid <= max_h:
            lo = mid
        else:
            hi = mid - 1
    return lo


def _text_mask(fonts: Fonts, which: str, s: str, size: int, *, x: float, top: float, line: float,
               spacing_em: float = 0.0, word_em: float = 0.0, skew: float = 0.0):
    """Full-card L mask with the text drawn in a CSS line box starting at `top` (half-leading model),
    optionally sheared around the baseline like the browser's synthetic italic. Returns (mask, baseline)."""
    from PIL import Image, ImageDraw

    f = fonts.font(which, size)
    asc, desc = f.getmetrics()
    baseline = top + (line * size - (asc + desc)) / 2 + asc
    mask = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(mask)
    if spacing_em:
        cx = x
        for ch in s:
            d.text((cx, baseline), ch, font=f, fill=255, anchor="ls")
            cx += f.getlength(ch) + spacing_em * size
    else:
        cx = x
        for i, word in enumerate(s.split(" ")):
            if i:
                cx += f.getlength(" ") + word_em * size
            d.text((cx, baseline), word, font=f, fill=255, anchor="ls")
            cx += f.getlength(word)
    if skew:
        mask = mask.transform((W, H), Image.Transform.AFFINE, (1, skew, -skew * baseline, 0, 1, 0),
                              resample=Image.Resampling.BICUBIC)
    return mask, baseline


def _shadowed(card, mask):
    """The .hl text-shadow stack, then the white text."""
    from PIL import Image, ImageChops, ImageFilter

    for dy, blur, alpha in reversed(SHADOWS):
        sh = ImageChops.offset(mask, 0, round(dy * K))
        sh = sh.filter(ImageFilter.GaussianBlur(max(0.5, blur * K / 2)))
        card.paste(Image.new("RGB", (W, H), INK), (0, 0), sh.point(lambda v, a=alpha: round(v * a)))
    card.paste(Image.new("RGB", (W, H), (255, 255, 255)), (0, 0), mask)


def _tag(card, fonts: Fonts, label: str, top: float):
    from PIL import Image, ImageDraw

    label = str(label or "").upper().strip()
    if not label:
        return
    size = round(21 * K)
    f = fonts.font("tag", size)
    spacing = 0.16 * size
    asc, desc = f.getmetrics()
    tw = _advance(f, label, spacing)
    pad_t, pad_x, pad_b = 11 * K, 22 * K, 9 * K
    w = tw + 2 * pad_x
    h = pad_t + asc + desc + pad_b
    x0 = (W - w) / 2
    d = ImageDraw.Draw(card)
    d.rounded_rectangle([x0, top, x0 + w, top + h], radius=round(5 * K), fill=BLUE)
    cx = x0 + pad_x
    base = top + pad_t + asc
    for ch in label:
        d.text((cx, base), ch, font=f, fill=(255, 255, 255), anchor="ls")
        cx += f.getlength(ch) + spacing


def _headline(card, fonts: Fonts, subject: str, verdict: str, top: float) -> None:
    from PIL import ImageDraw

    avail = H - (46 + 54 + 96) * K - top
    nh, vh = avail * 0.52, avail * 0.28
    subject = str(subject or "").upper().strip()
    verdict = str(verdict or "").upper().strip()
    y = top
    if subject:
        size = _fit(fonts, "head", subject, W - 100 * K, nh, word_em=0.18)
        f = fonts.font("head", size)
        width = _advance(f, subject, 0, 0.18 * size)
        mask, _ = _text_mask(fonts, "head", subject, size, x=(W - width) / 2, top=y, line=0.82, word_em=0.18,
                             skew=SKEW)
        _shadowed(card, mask)
        y = top + 0.82 * size + 20 * K
    if verdict:
        size = _fit(fonts, "head", verdict, W - 280 * K, vh, spacing_em=0.02)
        f = fonts.font("head", size)
        width = _advance(f, verdict, 0.02 * size)
        pad_t, pad_x, pad_b = 15 * K, 36 * K, 11 * K
        box_w = width + 2 * pad_x
        box_h = pad_t + 0.82 * size + pad_b
        x0 = (W - box_w) / 2
        ImageDraw.Draw(card).rounded_rectangle([x0, y, x0 + box_w, y + box_h], radius=round(9 * K), fill=BLUE)
        mask, _ = _text_mask(fonts, "head", verdict, size, x=x0 + pad_x, top=y + pad_t, line=0.82,
                             spacing_em=0.02, skew=SKEW)
        _shadowed(card, mask)


# ── the cards ─────────────────────────────────────────────────────────────────
def compact_card(photo, spec: dict, fonts: Fonts):
    """kicker / subject / verdict over the photo: performer cards ("TOP RATING 1.58") and result cards
    ("TAKE BIND 13-10")."""
    card = _fit_photo(photo)
    try:
        top = H * max(0.46, min(0.68, float(spec.get("textTop") or TEXT_TOP)))
    except (TypeError, ValueError):
        top = H * TEXT_TOP
    _grade(card)
    _cool(card)
    _pool(card, top)
    _headline(card, fonts, spec.get("subject") or "", spec.get("verdict") or "", top)
    _tag(card, fonts, spec.get("kicker") or "", 110 * K)
    _corners(card)
    _logo_on(card, fonts)
    return _grain(card)


def chart_card(photo, spec: dict, fonts: Fonts):
    """A ranked board on a real photo: the photo keeps the top of the card, the rows sit on one blue slab
    below it. spec: {kicker, title, rows: [{name, value, note}] (at most 5)}."""
    from PIL import ImageDraw

    card = _fit_photo(photo)
    _grade(card)
    _cool(card)
    rows = [r for r in spec.get("rows") or [] if isinstance(r, dict) and r.get("name")][:5]
    top = H * 0.50
    _pool(card, top - H * 0.04)
    title = str(spec.get("title") or "").upper().strip()
    y = top - H * 0.08
    if title:
        size = _fit(fonts, "head", title, W - 100 * K, H * 0.075, word_em=0.18)
        f = fonts.font("head", size)
        width = _advance(f, title, 0, 0.18 * size)
        mask, _ = _text_mask(fonts, "head", title, size, x=(W - width) / 2, top=y, line=0.82, word_em=0.18,
                             skew=SKEW)
        _shadowed(card, mask)
        y += 0.82 * size + 20 * K
    slab_x0, slab_x1 = 70 * K, W - 70 * K
    bottom = H - (46 + 54 + 60) * K
    if rows:
        row_h = min(92 * K, (bottom - y - 30 * K) / len(rows))
        ImageDraw.Draw(card).rounded_rectangle([slab_x0, y, slab_x1, y + row_h * len(rows) + 24 * K],
                                               radius=round(9 * K), fill=BLUE)
        d = ImageDraw.Draw(card)
        for i, r in enumerate(rows):
            ry = y + 12 * K + i * row_h
            if i:
                d.line([(slab_x0 + 24 * K, ry), (slab_x1 - 24 * K, ry)], fill=(255, 255, 255, 60),
                       width=max(1, round(K)))
            name = f"{i + 1}  {str(r.get('name') or '').upper()}"
            value = str(r.get("value") or "")
            note = str(r.get("note") or "").upper()
            size = _fit(fonts, "head", name, (slab_x1 - slab_x0) * 0.62, row_h * 0.78)
            mask, _ = _text_mask(fonts, "head", name, size, x=slab_x0 + 30 * K, top=ry + row_h * 0.12, line=0.82,
                                 skew=SKEW)
            card.paste((255, 255, 255), (0, 0), mask)
            vsize = _fit(fonts, "head", value, (slab_x1 - slab_x0) * 0.22, row_h * 0.78)
            vf = fonts.font("head", vsize)
            vmask, _ = _text_mask(fonts, "head", value, vsize, x=slab_x1 - 30 * K - vf.getlength(value),
                                  top=ry + row_h * 0.12, line=0.82, skew=SKEW)
            card.paste((255, 255, 255), (0, 0), vmask)
            if note:
                tf = fonts.font("tag", round(17 * K))
                d.text((slab_x0 + 30 * K + fonts.font("head", size).getlength(name) + 18 * K, ry + row_h * 0.62),
                       note, font=tf, fill=(220, 228, 255), anchor="ls")
    _tag(card, fonts, spec.get("kicker") or "", 110 * K)
    _corners(card)
    _logo_on(card, fonts)
    return _grain(card)


def render(photo_bytes: bytes, spec: dict, fonts: Fonts) -> tuple[bytes, bytes]:
    """(full, thumb) JPEGs of the card for this photo and these words."""
    from PIL import Image

    photo = Image.open(io.BytesIO(photo_bytes))
    kind = str(spec.get("kind") or "compact")
    card = chart_card(photo, spec, fonts) if kind == "chart" else compact_card(photo, spec, fonts)
    return _encode(card, FULL_BOX, FULL_MAX), _encode(card, THUMB_BOX, THUMB_MAX)


# ── the slot ──────────────────────────────────────────────────────────────────
_FONTS: dict[str, Fonts] = {}


def bundled_fonts() -> Fonts:
    if "x" not in _FONTS:
        _FONTS["x"] = Fonts.bundled()
    return _FONTS["x"]


def compose_slot(desk: Any, draft_id: int, slot_no: str, fonts: Fonts | None = None) -> str:
    """Draw the slot's card from its clean photo when the draft asks for one (doc.cards[slot]).
    Returns "" when there is nothing to do or the card is in place, else a short note for imgMsg/logs."""
    slot_no = str(slot_no)
    doc = get_draft(desk, draft_id)
    if not doc:
        return "no such draft"
    spec = (doc.get("cards") or {}).get(slot_no)
    if not isinstance(spec, dict) or not spec:
        return ""
    slot = (doc.get("photos") or {}).get(slot_no) or {}
    if not slot:
        return ""
    v = int(slot.get("v") or 0)
    keys = dict(slot.get("keys") or {})
    has = slot.get("has") or {}
    made = slot.get("card") if (slot.get("card") or {}).get("v") == v else {}
    want = spec_hash(spec)
    if made and made.get("hash") == want and keys.get("full") == made.get("full"):
        if keys.get("thumb") != made.get("thumb"):
            clean_thumb = keys.get("thumb") or ""

            def repoint(d: dict) -> dict | None:
                s = (d.get("photos") or {}).get(slot_no)
                if not s or int(s.get("v") or 0) != v:
                    return None
                k = {**(s.get("keys") or {}), "photoThumb": clean_thumb, "thumb": made["thumb"]}
                photos = dict(d.get("photos") or {})
                photos[slot_no] = {**s, "keys": k, "has": {**(s.get("has") or {}), "thumb": True}}
                d["photos"] = photos
                d["imgV"] = int(d.get("imgV") or 1) + 1
                return d

            mutate_draft(desk, draft_id, repoint)
        return ""
    if made and keys.get("full") == made.get("full"):
        clean_full = keys.get("photoFull") or ""          # new words, same photo
    else:
        clean_full = keys.get("full") if has.get("full") else ""   # a new photo has landed
    if not clean_full:
        return "card waits for the photo"
    got = desk.images.get(clean_full)
    if not got:
        return f"card photo {clean_full} is missing from the bucket"
    if (slot.get("cardType") == "stage" or slot.get("src") == "stock") and "textTop" not in spec:
        spec = {**spec, "textTop": 0.60}       # compact-card.js buildStageHtml: the arena card sets type at 60%
    if slot.get("src") in ("logo", "art") and "textTop" not in spec:
        spec = {**spec, "textTop": 0.68}       # photos3 round 3: the type sits under a logo card's (or event art's) mark
    try:
        f = fonts or bundled_fonts()
        full, thumb = render(got[0], spec, f)
    except FontsMissing as exc:
        return str(exc)
    except Exception as exc:  # noqa: BLE001 - a bad photo must not break the upload that brought it
        return f"card could not be drawn: {type(exc).__name__}: {exc}"[:200]
    fkey = img.slot_key(int(draft_id), int(slot_no), v, "card-full")
    tkey = img.slot_key(int(draft_id), int(slot_no), v, "card-thumb")
    desk.images.put(fkey, full, "image/jpeg")
    desk.images.put(tkey, thumb, "image/jpeg")
    clean_thumb = (keys.get("photoThumb") if made else keys.get("thumb")) or ""

    def fn(d: dict) -> dict | None:
        s = (d.get("photos") or {}).get(slot_no)
        if not s or int(s.get("v") or 0) != v:
            return None
        k = {**(s.get("keys") or {}), "photoFull": clean_full, "photoThumb": clean_thumb, "full": fkey, "thumb": tkey}
        photos = dict(d.get("photos") or {})
        photos[slot_no] = {**s, "keys": k, "has": {**(s.get("has") or {}), "full": True, "thumb": True},
                           "card": {"v": v, "hash": want, "full": fkey, "thumb": tkey}}
        d["photos"] = photos
        d["imgV"] = int(d.get("imgV") or 1) + 1
        if str(d.get("imgMsg") or "").startswith("card "):
            d["imgMsg"] = ""
        return d

    mutate_draft(desk, draft_id, fn)
    return ""


def compose_all(desk: Any, draft_id: int, fonts: Fonts | None = None) -> list[str]:
    return [n for n in (compose_slot(desk, draft_id, s, fonts) for s in ("1", "2")) if n]
