"""Face match (photos lane, round 3; ROUND3 contract 5): is the face in this photo the person it is meant to be?

George, 18 Dec 2026: "when we're talking about players... we need to make sure that we are 100% accurate for the
images." Riot's caption is the first check (news/photos.py: the caption names the person, in the right team for
the shoot). This is the second, for person photos only:

  reference   a person's reference face is the mean of two or more of their solo portraits in the photo bank
              (desk/bank.py) that agree with each other (cosine at or over THRESHOLD, pairwise). One portrait,
              or portraits that disagree, make no reference: nothing is checked and the caption rules stand.
  check       a solo photo of the person for a card is embedded and compared with the reference. Under
              THRESHOLD it is turned down like any photo the Mac helper turns down (the slot moves to the next
              candidate); at or over it the slot's check becomes "face".
  remember    every solo portrait the Mac helper banks is embedded once (desk/bank.py upload) and kept in the
              faces collection beside the bank, 128 numbers per photo. A banked photo that disagrees with the
              reference is marked rejected there, so it never wins a pick.

The embedder is OpenCV's SFace (face_recognition_sface_2021dec.onnx, opencv_zoo, Apache 2.0) on YuNet's
landmarks (desk/facecrop.py). THRESHOLD 0.363 is the cosine threshold OpenCV publishes for SFace; re-pick it on
the caption-verified pairs in tests/fixtures/facematch_pairs.json with tools/facematch_threshold.py once the
model is in assets/models/. Until then, and while the faceMatch setting is off (the default), available() is
False and nothing here runs. The model is not downloaded by the desk.
"""
from __future__ import annotations

import io
import math
from pathlib import Path
from typing import Any, Callable

from .context import Desk
from .util import iso, safe_id

MODEL = Path(__file__).resolve().parent.parent / "assets" / "models" / "face_recognition_sface_2021dec.onnx"
THRESHOLD = 0.363               # OpenCV's published SFace cosine threshold
AGREE = 2                       # portraits that must agree before a person has a reference face
KEEP = 12                       # embeddings kept per person (newest first)
FACES = "faces"                 # one doc per bank subject: {subject, emb: {pid: [128 floats]}, at}
DIGITS = 4                      # an embedding is stored at 4 decimals (about 1.3 KB a photo)

Embedder = Callable[[bytes], "list[float] | None"]

_sface = None
_embedder: Embedder | None = None       # tests put a stand-in here (use_embedder)


def use_embedder(fn: Embedder | None) -> None:
    """Swap the embedder (tests). None goes back to SFace."""
    global _embedder
    _embedder = fn


def _load_sface():
    global _sface
    if _sface is not None:
        return _sface
    if not MODEL.exists():
        return None
    try:
        import cv2  # noqa: PLC0415 - in the engine image, not in every venv
        _sface = cv2.FaceRecognizerSF.create(str(MODEL), "")
    except Exception:  # noqa: BLE001 - a broken model must not break the desk
        return None
    return _sface


def _sface_embed(data: bytes) -> list[float] | None:
    """The biggest face's 128-number SFace feature, L2-normalised. None: no model, no face or not a photo."""
    from . import facecrop  # noqa: PLC0415

    recognizer = _load_sface()
    detector = facecrop._load()
    if recognizer is None or detector is None:
        return None
    try:
        import numpy as np  # noqa: PLC0415
        from PIL import Image, ImageOps  # noqa: PLC0415

        image = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
        w, h = image.size
        scale = min(1.0, facecrop.MAX_SIDE / max(w, h))
        if scale < 1.0:
            image = image.resize((round(w * scale), round(h * scale)))
        bgr = np.ascontiguousarray(np.asarray(image)[:, :, ::-1])
        detector.setInputSize((bgr.shape[1], bgr.shape[0]))
        _, found = detector.detect(bgr)
        if found is None or len(found) == 0:
            return None
        row = max(found, key=lambda r: float(r[2]) * float(r[3]))
        aligned = recognizer.alignCrop(bgr, row)
        feature = [float(v) for v in recognizer.feature(aligned).flatten()]
    except Exception:  # noqa: BLE001 - "could not look" is not "a different person"
        return None
    return _unit(feature)


def embed(data: bytes) -> list[float] | None:
    fn = _embedder or _sface_embed
    try:
        out = fn(data)
    except Exception:  # noqa: BLE001
        return None
    return _unit(out) if out else None


def model_ready() -> bool:
    """The embedder can run: a test stand-in, or SFace and YuNet both loaded."""
    if _embedder is not None:
        return True
    from . import facecrop  # noqa: PLC0415
    return _load_sface() is not None and facecrop.available()


def available(desk: Desk) -> bool:
    """The faceMatch setting is on and the model is here."""
    try:
        on = bool(desk.settings().get("faceMatch"))
    except Exception:  # noqa: BLE001
        on = False
    return on and model_ready()


# ── the numbers ───────────────────────────────────────────────────────────────
def _unit(v: list[float] | None) -> list[float] | None:
    if not v:
        return None
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v] if n > 0 else None


def cosine(a: list[float] | None, b: list[float] | None) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    ua, ub = _unit(a), _unit(b)
    return sum(x * y for x, y in zip(ua or [], ub or []))


def agreeing(embs: dict[str, list[float]], threshold: float = THRESHOLD) -> list[str]:
    """The biggest group of photos whose faces all agree with each other (pairwise at or over threshold).
    Ties go to the group with the higher mean agreement. Under AGREE photos: no group."""
    ids = sorted(embs)
    best: list[str] = []
    best_mean = -1.0
    for seed in ids:                                   # greedy from each seed: few photos per person (KEEP)
        group = [seed]
        for other in sorted(ids, key=lambda o: -cosine(embs[seed], embs[o])):
            if other == seed:
                continue
            if all(cosine(embs[other], embs[g]) >= threshold for g in group):
                group.append(other)
        pairs = [(a, b) for i, a in enumerate(group) for b in group[i + 1:]]
        mean = sum(cosine(embs[a], embs[b]) for a, b in pairs) / len(pairs) if pairs else 0.0
        if len(group) > len(best) or (len(group) == len(best) and mean > best_mean):
            best, best_mean = sorted(group), mean
    return best if len(best) >= AGREE else []


def reference_of(embs: dict[str, list[float]], threshold: float = THRESHOLD) -> list[float] | None:
    group = agreeing(embs, threshold)
    if not group:
        return None
    dim = len(embs[group[0]])
    mean = [sum(embs[g][i] for g in group) / len(group) for i in range(dim)]
    return _unit(mean)


# ── the store ─────────────────────────────────────────────────────────────────
def faces_doc(desk: Desk, bank_id: str) -> dict:
    return desk.store.get(FACES, safe_id(bank_id, 80)) or {}


def reference(desk: Desk, bank_id: str) -> list[float] | None:
    return reference_of(faces_doc(desk, bank_id).get("emb") or {})


def remember(desk: Desk, bank_id: str, pid: str, data: bytes) -> str:
    """Embed a banked solo portrait and keep it. Returns "" or what happened ("disagrees" marks it rejected)."""
    from . import bank  # noqa: PLC0415

    if not available(desk):
        return ""
    doc = desk.store.get(bank.BANK, bank_id) or {}
    photo = next((p for p in doc.get("photos") or [] if safe_id(p.get("flickr_id")) == pid), None)
    if not photo or photo.get("card_type") in ("group", "stage") or str(doc.get("subject") or "").startswith("team:"):
        return ""
    vec = embed(data)
    if vec is None:
        return "no face"
    stored = [round(x, DIGITS) for x in vec]
    stamp = iso(desk.now())

    def fn(cur: dict | None) -> dict:
        cur = dict(cur or {})
        emb = dict(cur.get("emb") or {})
        emb[pid] = stored
        if len(emb) > KEEP:
            emb = dict(list(emb.items())[-KEEP:])
        cur.update({"subject": doc.get("subject") or bank_id, "emb": emb, "at": stamp})
        return cur

    after = desk.store.mutate(FACES, safe_id(bank_id, 80), fn) or {}
    emb = after.get("emb") or {}
    ref = reference_of(emb)
    if ref is None:
        return ""
    gone = {safe_id(p.get("flickr_id")) for p in doc.get("photos") or [] if p.get("rejected")}
    out = ""
    for other, vec_other in emb.items():           # every portrait the reference now disagrees with
        if cosine(ref, vec_other) < THRESHOLD and other not in gone:
            bank.reject(desk, bank_id, other, "face does not match the person's other portraits")
            if other == pid:
                out = "disagrees"
    return out


def check(desk: Desk, subject: str, data: bytes) -> tuple[str, float]:
    """("match" | "mismatch" | "unknown", score). Unknown: no reference face yet, or no face in the photo."""
    from . import bank  # noqa: PLC0415

    if not subject or subject.lower().startswith("team:"):
        return "unknown", 0.0
    ref = reference(desk, bank.doc_id(subject))
    if ref is None:
        return "unknown", 0.0
    vec = embed(data)
    if vec is None:
        return "unknown", 0.0
    score = cosine(ref, vec)
    return ("match" if score >= THRESHOLD else "mismatch"), round(score, 3)


def applies(slot: dict | None) -> bool:
    """A person's solo photo from Riot or Liquipedia: the only photos with one face that should be theirs."""
    if not isinstance(slot, dict):
        return False
    subject = str(slot.get("subject") or "")
    return bool(subject) and not subject.lower().startswith("team:") and \
        str(slot.get("src") or "flickr") in ("flickr", "liquipedia") and \
        str(slot.get("cardType") or "solo") not in ("group", "stage", "logo")


def verdict_for(desk: Desk, slot: dict | None, data: bytes) -> tuple[str, float]:
    if not applies(slot) or not available(desk):
        return "unknown", 0.0
    return check(desk, str((slot or {}).get("subject") or ""), data)


def stats(desk: Desk, limit: int = 500) -> dict[str, Any]:
    rows = desk.store.query(FACES, [], limit=limit) or []
    with_ref = sum(1 for r in rows if reference_of((r or {}).get("emb") or {}) is not None)
    return {"people": len(rows), "withReference": with_ref, "model": MODEL.exists()}
