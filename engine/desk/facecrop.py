"""5:7 card photos through the Quote Desk's face rails, on Cloud Run (photos lane, round 2).

Until 14 Dec 2026 only George's Mac turned a Flickr photo into card JPEGs (mac/photo_helper.py, which imports
the Quote Desk's worker/cardcrop.py and hermes_images). Flickr's CDN now reaches the engine through the relay
(news/relay.py), so the same rails run here, ported unchanged:

  solo   one face in focus: the crop sits on it with the eyes at EYE_LINE. A second face as big and as sharp
         (a two-shot) is rejected, and so is a frame whose widest face is a smear (the focus is on hardware).
         Unlike cardcrop.card(), a frame with no face detected at all is rejected too, and so is one whose
         subject's face is under MIN_FACE_SHARE of the card's width: the caption's person cannot be seen
         (19 Dec 2026, #546: "Meteor of T1 is seen onstage" was T1 walking on, backs to the camera, and the only
         faces YuNet found in the card were two in the crowd, 18 and 12 px wide). Across the 599 one-person crops
         in the bank that day every crop under 7% was a back, a hidden face or someone small in a wide shot;
         from 8% they are mostly faces (scratch study, 19 Dec). portrait_refusal() is the rule, also used on
         banked crops (desk/bank.py) and by the Mac helper.
  group  a team shot: no one-face rule, centred on the biggest face nearest the middle (cardcrop.anchor).
  stage  an arena photo: nobody to frame, the plain 5:7 middle.

A photo that would need more than 2.5x enlargement for a 1000x1400 card is rejected as too small. The card
is a 1000x1400 full JPEG and a 360x504 thumb, quality 90 stepping down until each fits 280 KB, with the
photo's ICC profile kept: the same bytes the Mac helper uploads. build_thumb() is the same rails for a photo
option's preview (desk/previews.py): only the thumb, so "too small" is measured against the thumb and Flickr's
800 and 1024 px renditions will do. Detection sees at most MAX_SIDE (960) px either way.

Face detection is YuNet (opencv_zoo, MIT licence, face_detection_yunet_2023mar.onnx, 227 KB, in
assets/models/), through OpenCV's FaceDetectorYN. Without OpenCV or the model, available() is False and
nothing is cropped blind: photofetch leaves the photo to the Mac helper.
"""
from __future__ import annotations

import io
import threading
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps

MODEL = Path(__file__).resolve().parent.parent / "assets" / "models" / "face_detection_yunet_2023mar.onnx"

# hermes_images/faces.py
MIN_SCORE = 0.6
SECOND_FACE_RATIO = 0.45
MAIN_SIZE = 0.6
RIVAL_SHARPNESS = 0.5
MAX_SIDE = 960
BLUR_FLOOR = 20.0
# hermes_images/crop.py
TARGET_W, TARGET_H = 5, 7
HEADROOM = 0.20
EYE_LINE = 0.36
_ANALYSIS_WIDTH = 240
# mac/photo_helper.py
FULL_SIZE = (1000, 1400)
THUMB_SIZE = (360, 504)
JPEG_QUALITY = 90
MAX_JPEG_BYTES = 280 * 1024
MAX_UPSCALE = 2.5
MAX_PIXELS = 60_000_000         # a decompression bomb is not a photo

MIN_FACE_SHARE = 0.08          # the subject's face, as a share of the 5:7 card's width (80 px of a 1000 px card)
RAILS = 2                       # bumped when a one-person rule changes: banked crops are checked again (bank.py)

CROWDED = "more than one face in focus, cannot tell which is the subject"
FACELESS = "no face in focus, the crop would land on hardware"
NO_FACE = "no face found, the caption's person cannot be seen"
NOT_LOOKED = "the face detector could not read this photo, so the caption's person cannot be checked"
SMALL_FACE = "the face is too small to be the caption's person (a wide shot, or someone in the crowd)"
BLIND = "face detector unavailable, refusing to crop blind"


@dataclass(frozen=True)
class Face:
    x: float
    y: float
    w: float
    h: float
    score: float
    eyes_y: float
    sharpness: float = 0.0

    @property
    def centre_x(self) -> float:
        return self.x + self.w / 2


@dataclass
class Card:
    reason: str = ""                # not empty: the photo is not usable, and why
    thumb: bytes = b""
    full: bytes = b""
    note: str = ""                  # what the rails saw
    source: tuple[int, int] = (0, 0)
    faces: list[Face] = field(default_factory=list)


class Unreadable(ValueError):
    """The bytes are not a photo PIL can open."""


_detector = None
_cv2 = None
_DETECT = threading.Lock()      # one detector for the tick and /board/opt64's previews: one frame at a time


def _load():
    """The YuNet detector, or None when OpenCV or the model is not there."""
    global _detector, _cv2
    if _detector is not None:
        return _detector
    if not MODEL.exists():
        return None
    try:
        import cv2  # noqa: PLC0415 - optional at import time; the image installs it
    except ImportError:
        return None
    try:
        _detector = cv2.FaceDetectorYN.create(str(MODEL), "", (320, 320), MIN_SCORE, 0.3, 5000)
    except Exception:  # noqa: BLE001 - a broken model must not break the desk
        return None
    _cv2 = cv2
    return _detector


def available() -> bool:
    """Whether frames are looked at at all (OpenCV and the model are both here)."""
    return _load() is not None


def detect(image: Image.Image) -> list[Face] | None:
    """Every face in an upright RGB photo, biggest first. None means nothing looked."""
    detector = _load()
    if detector is None:
        return None
    cv2 = _cv2
    try:
        import numpy as np  # noqa: PLC0415 - comes with OpenCV

        w, h = image.size
        bgr = np.ascontiguousarray(np.asarray(image.convert("RGB"))[:, :, ::-1])
        scale = min(1.0, MAX_SIDE / max(w, h))
        if scale < 1.0:     # exactly as faces.detect() shrinks what cv2.imread gave it
            bgr = cv2.resize(bgr, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA)
        sh, sw = bgr.shape[:2]
        with _DETECT:
            detector.setInputSize((sw, sh))
            _, found = detector.detect(bgr)
        if found is None:
            return []
        back = 1.0 / scale if scale else 1.0
        faces = []
        for row in found:
            x, y, fw, fh = (float(v) * back for v in row[:4])
            eyes_y = (float(row[5]) + float(row[7])) / 2 * back
            faces.append(Face(x=x, y=y, w=fw, h=fh, score=float(row[-1]), eyes_y=eyes_y,
                              sharpness=_sharpness(cv2, bgr, row[:4])))
    except Exception:  # noqa: BLE001 - a broken frame is "not looked at", not a crash
        return None
    faces.sort(key=lambda f: -f.w * f.h)
    return faces


def _sharpness(cv2, image, box) -> float:
    x, y, w, h = (int(round(float(v))) for v in box)
    x, y = max(0, x), max(0, y)
    patch = image[y:y + h, x:x + w]
    if patch.size == 0:
        return 0.0
    grey = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
    grey = cv2.resize(grey, (64, 64), interpolation=cv2.INTER_AREA)
    return float(cv2.Laplacian(grey, cv2.CV_64F).var())


def _contenders(faces: list[Face]) -> list[Face]:
    widest = faces[0].w if faces else 0
    if widest <= 0:
        return []
    return [f for f in faces if f.w / widest >= SECOND_FACE_RATIO]


def subject(faces: list[Face] | None) -> Face | None:
    """The sharpest of the faces that fill the frame (the photographer focused on the caption's person)."""
    if not faces:
        return None
    running = [f for f in _contenders(faces) if f.w / faces[0].w >= MAIN_SIZE]
    if not running:
        return faces[0]
    return max(running, key=lambda f: f.sharpness)


def crowded(faces: list[Face] | None) -> bool:
    """A second face as big and as sharp as the subject: a two-shot no caption can pin on one person."""
    if not faces or len(faces) < 2:
        return False
    main = subject(faces)
    if main is None:
        return False
    floor = main.sharpness * RIVAL_SHARPNESS
    return any(f is not main and f.sharpness >= floor for f in _contenders(faces))


def faceless(faces: list[Face] | None) -> bool:
    """Even the widest detection is a smear: whatever is in focus is furniture."""
    if not faces:
        return False
    return faces[0].sharpness < BLUR_FLOOR


def primary(faces: list[Face] | None) -> Face | None:
    if not faces or crowded(faces) or faceless(faces):
        return None
    return subject(faces)


def portrait_refusal(faces: list[Face] | None, card_w: float) -> str:
    """Why a one-person frame is not that person's portrait, or "". `faces` in the frame's pixels and `card_w` the
    width of the 5:7 window cut from it (card_size): a two-shot, a smear, nobody, or a face too small to be the
    subject (MIN_FACE_SHARE). None (the detector choked on this frame, detect()) is never cropped blind either."""
    if faces is None:
        return NOT_LOOKED
    if not faces:
        return NO_FACE
    if crowded(faces):
        return CROWDED
    if faceless(faces):
        return FACELESS
    return _too_small(faces, card_w)


def _too_small(faces: list[Face], card_w: float) -> str:
    main = subject(faces)
    return SMALL_FACE if main is None or card_w <= 0 or main.w / card_w < MIN_FACE_SHARE else ""


def portrait_check(data: bytes) -> str | None:
    """The rules of 19 Dec on a finished 5:7 card's bytes (a crop banked before them): nobody, or a face too small
    to be the subject. "" passes, else the reason; None when nothing could look (no detector, or not a photo). A
    two-shot or a smear was judged on the whole frame when the crop was made: the card's own pixels, seen at
    another scale, would judge them again and wrongly (on the 599 banked crops of 19 Dec, 9 of the 15 "two-shots"
    found that way were one player alone, a hand or a printed face counted as a second face)."""
    if not available():
        return None
    try:
        image, _icc = open_photo(data)
    except Unreadable:
        return None
    seen = detect(image)
    if seen is None:
        return None
    if not seen:
        return NO_FACE
    return _too_small(seen, float(card_size(*image.size)[0]))


def anchor(seen: list[Face] | None) -> Face | None:
    """A team shot's face to frame on: the biggest one nearest the middle (cardcrop.anchor)."""
    if not seen:
        return None
    widest = max(f.w for f in seen)
    big = [f for f in seen if f.w >= widest * 0.6] or list(seen)
    mid = sum(f.centre_x for f in big) / len(big)
    return min(big, key=lambda f: abs(f.centre_x - mid))


# ── the crop (hermes_images/crop.py, in memory) ──────────────────────────────
def _energy(image: Image.Image) -> tuple[list[float], list[float]]:
    scale = _ANALYSIS_WIDTH / image.width
    small = image.convert("L").resize(
        (_ANALYSIS_WIDTH, max(1, round(image.height * scale))), Image.BILINEAR
    ).filter(ImageFilter.FIND_EDGES)
    w, h = small.size
    px = small.load()
    row_weight = [1.0 if y < h * 0.55 else 0.45 for y in range(h)]
    cols, rows = [0.0] * w, [0.0] * h
    for y in range(h):
        wy = row_weight[y]
        for x in range(w):
            v = px[x, y]
            cols[x] += v * wy
            rows[y] += v
    return cols, rows


def _best_window(values: list[float], width: int) -> int:
    if width >= len(values):
        return 0
    running = sum(values[:width])
    best, best_at = running, 0
    for i in range(1, len(values) - width + 1):
        running += values[i + width - 1] - values[i - 1]
        if running > best:
            best, best_at = running, i
    return best_at


def _subject_top(rows: list[float]) -> int:
    peak = max(rows) if rows else 0.0
    if peak <= 0:
        return 0
    threshold = peak * 0.35
    for y, value in enumerate(rows):
        if value >= threshold:
            return y
    return 0


def card_size(w: int, h: int) -> tuple[int, int]:
    """The 5:7 window cut from a w x h photo."""
    cw = min(w, round(h * TARGET_W / TARGET_H))
    ch = round(cw * TARGET_H / TARGET_W)
    if ch > h:
        ch = h
        cw = round(ch * TARGET_W / TARGET_H)
    return max(cw, 1), max(ch, 1)


def crop_to_card(image: Image.Image, face: Face | None = None) -> Image.Image:
    """The 5:7 window: on the face with the eyes at EYE_LINE, else on the busiest columns' centre of mass."""
    w, h = image.size
    crop_w, crop_h = card_size(w, h)
    if face is not None:
        left = max(0, min(round(face.centre_x - crop_w / 2), w - crop_w))
        top = max(0, min(round(face.eyes_y - crop_h * EYE_LINE), h - crop_h))
        return image.crop((left, top, left + crop_w, top + crop_h))
    cols, rows = _energy(image)
    sx, sy = w / len(cols), h / len(rows)
    band = max(1, round(crop_w / sx))
    start = _best_window(cols, band)
    window = cols[start:start + band]
    total = sum(window) or 1.0
    centroid = start + sum(i * v for i, v in enumerate(window)) / total
    left = max(0, min(round(centroid * sx - crop_w / 2), w - crop_w))
    top = max(0, min(round(_subject_top(rows) * sy - crop_h * HEADROOM), h - crop_h))
    return image.crop((left, top, left + crop_w, top + crop_h))


def centre_card(image: Image.Image) -> Image.Image:
    w, h = image.size
    cw, ch = card_size(w, h)
    left, top = (w - cw) // 2, (h - ch) // 2
    return image.crop((left, top, left + cw, top + ch))


# ── the card ──────────────────────────────────────────────────────────────────
def open_photo(data: bytes) -> tuple[Image.Image, bytes | None]:
    """Decoded, upright (EXIF orientation applied) RGB, and its ICC profile."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > MAX_PIXELS:
                raise Unreadable(f"{image.width}x{image.height} is too many pixels")
            image.load()
            icc = image.info.get("icc_profile")
            upright = ImageOps.exif_transpose(image).convert("RGB")
    except Unreadable:
        raise
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise Unreadable(f"{type(exc).__name__}: {exc}") from None
    return upright, icc


def _jpeg(image: Image.Image, icc: bytes | None) -> bytes:
    out = b""
    for quality in (JPEG_QUALITY, 85, 80, 74, 68):
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=quality, optimize=True, **({"icc_profile": icc} if icc else {}))
        out = buffer.getvalue()
        if len(out) <= MAX_JPEG_BYTES:
            break
    return out


def face_note(seen: list[Face] | None, mode: str) -> str:
    if seen is None:
        return "faces not looked at"
    if not seen:
        return "no face found" + (", edge-energy crop" if mode == "group" else "")
    return "one face" if len(seen) == 1 else f"{len(seen)} faces"


def build_card(data: bytes, mode: str) -> Card:
    """The photo as a 5:7 card (mode: solo, group or stage), or the reason it is not usable.
    Raises Unreadable when the bytes are not a photo."""
    return _build(data, mode, thumb_only=False)


def build_thumb(data: bytes, mode: str) -> Card:
    """Only the 360x504 thumb, through the same rails (a photo option's preview, desk/previews.py). Card.full
    stays empty. Raises Unreadable when the bytes are not a photo."""
    return _build(data, mode, thumb_only=True)


def _build(data: bytes, mode: str, thumb_only: bool) -> Card:
    image, icc = open_photo(data)
    w, h = image.size
    cw, _ = card_size(w, h)
    target = THUMB_SIZE if thumb_only else FULL_SIZE
    if target[0] / cw > MAX_UPSCALE:
        return Card(reason=f"too small for a {'preview' if thumb_only else 'card'}: {w}x{h} would need "
                           f"{target[0] / cw:.1f}x enlargement", source=(w, h))
    seen: list[Face] | None = None
    if mode == "stage":
        cut = centre_card(image)
        note = "stage photo, centre crop"
    else:
        if not available():
            return Card(reason=BLIND, source=(w, h))
        seen = detect(image)
        note = face_note(seen, mode)
        if mode == "group":
            cut = crop_to_card(image, anchor(seen))
        else:
            why = portrait_refusal(seen, float(cw))
            if why:
                return Card(reason=why, note=note, source=(w, h), faces=seen or [])
            cut = crop_to_card(image, primary(seen))
    thumb = cut.resize(THUMB_SIZE, Image.Resampling.LANCZOS)
    full = b"" if thumb_only else _jpeg(cut.resize(FULL_SIZE, Image.Resampling.LANCZOS), icc)
    return Card(thumb=_jpeg(thumb, icc), full=full, note=note, source=(w, h), faces=seen or [])
