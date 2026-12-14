"""Clip videos: mp4 files in the board bucket ($BUCKET) under clips/, or a dict in tests.

Keys
    clips/<draft id>/<media id>.mp4

The board reads a video in parts (/board/video/<id>?part=N), so reads take a byte range. Videos are
deleted after a few days by the Clips lane (desk/clips.py); a GCS lifecycle rule on the clips/
prefix is the backstop (docs/lanes/clips.md).
"""
from __future__ import annotations

import threading
from datetime import datetime
from typing import Any, Callable, Protocol

from .util import utcnow

PREFIX = "clips/"
MIME = "video/mp4"
# Raw bytes per board part by default: 255 KiB, a multiple of 3, so no part but the last ends in base64
# padding and the page can join the parts' base64 text before decoding it once (page/src/core.js
# joinParts). Each answer is about 350 KB: under the page's 380 KB feed budget and docs/DESIGN.md's "about
# 400 KB" for a connector answer. /board/video/<id>?part=N&kb=48..384 asks for other sizes, rounded down to
# a multiple of 3 KiB (kb=384 is about 525 KB on the wire, untested against the live connector).
PART_BYTES = 255 * 1024
MAX_PART_BYTES = 384 * 1024


def video_key(draft_id: int, media_id: str) -> str:
    media = "".join(ch for ch in str(media_id or "") if ch.isalnum())[:40] or "video"
    return f"{PREFIX}{int(draft_id)}/{media}.mp4"


def draft_of(key: str) -> int | None:
    """The draft id a clips/<draft>/<file> key belongs to."""
    parts = str(key or "").split("/")
    if len(parts) >= 3 and parts[0] + "/" == PREFIX and parts[1].isdigit():
        return int(parts[1])
    return None


def video_meta(doc: dict) -> dict:
    """What the board may show before it downloads: size, parts at the default part size, length, shape."""
    v = doc.get("video") if isinstance(doc.get("video"), dict) else {}
    size = int(v.get("bytes") or 0)
    return {"bytes": size, "parts": max(1, -(-size // PART_BYTES)) if size else 0, "partBytes": PART_BYTES,
            "durationMs": int(v.get("durationMs") or 0), "w": int(v.get("w") or 0), "h": int(v.get("h") or 0)}


class Videos(Protocol):
    def put(self, key: str, data: bytes, mime: str = MIME) -> None: ...
    def read(self, key: str, start: int, end: int) -> bytes | None: ...
    def delete(self, key: str) -> bool: ...
    def listing(self, prefix: str = PREFIX) -> list[dict]: ...


class MemoryVideos:
    """The same interface over a dict. `clock` stamps each file's creation time (tests move it)."""

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self.files: dict[str, dict[str, Any]] = {}
        self._clock = clock or utcnow
        self._lock = threading.Lock()

    def put(self, key: str, data: bytes, mime: str = MIME) -> None:
        with self._lock:
            self.files[key] = {"data": bytes(data), "mime": mime, "created": self._clock()}

    def read(self, key: str, start: int, end: int) -> bytes | None:
        """Bytes [start, end) of the file; None when it is not there."""
        with self._lock:
            f = self.files.get(key)
            return None if f is None else f["data"][max(0, start):max(0, end)]

    def delete(self, key: str) -> bool:
        with self._lock:
            return self.files.pop(key, None) is not None

    def listing(self, prefix: str = PREFIX) -> list[dict]:
        with self._lock:
            return [{"key": k, "bytes": len(f["data"]), "created": f["created"]}
                    for k, f in sorted(self.files.items()) if k.startswith(prefix)]


class GcsVideos:
    """google-cloud-storage on the board bucket. The client is created on first use."""

    def __init__(self, bucket: str, project: str | None = None) -> None:
        self._bucket_name = bucket
        self._project = project
        self._bucket = None
        self._lock = threading.Lock()

    def _b(self):
        if self._bucket is None:
            with self._lock:
                if self._bucket is None:
                    from google.cloud import storage
                    self._bucket = storage.Client(project=self._project).bucket(self._bucket_name)
        return self._bucket

    def put(self, key: str, data: bytes, mime: str = MIME) -> None:
        self._b().blob(key).upload_from_string(data, content_type=mime)

    def read(self, key: str, start: int, end: int) -> bytes | None:
        """Bytes [start, end): one ranged GET (GCS ranges are inclusive)."""
        from google.api_core.exceptions import NotFound
        if end <= start:
            return b""
        try:
            return self._b().blob(key).download_as_bytes(start=int(start), end=int(end) - 1)
        except NotFound:
            return None

    def delete(self, key: str) -> bool:
        from google.api_core.exceptions import NotFound
        try:
            self._b().blob(key).delete()
        except NotFound:
            return False
        return True

    def listing(self, prefix: str = PREFIX) -> list[dict]:
        return [{"key": b.name, "bytes": int(b.size or 0), "created": b.time_created}
                for b in self._b().list_blobs(prefix=prefix)]


def videos_for(desk: Any) -> Videos:
    """The desk's video store: GCS when the desk stores images in GCS, else memory. Kept on the desk."""
    got = getattr(desk, "videos", None)
    if got is not None:
        return got
    from .images import GcsImages
    images = getattr(desk, "images", None)
    if isinstance(images, GcsImages):
        store: Videos = GcsVideos(images._bucket_name, images._project)  # noqa: SLF001 - same bucket, same project
    else:
        store = MemoryVideos(getattr(desk, "now", None))
    desk.videos = store
    return store
