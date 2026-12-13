"""Image bytes: GCS bucket $BUCKET in production, a dict in tests.

Keys
    img/<draft>/<slot>-<imgV>-full.jpg   draft photos (Mac helper uploads, board uploads)
    img/<draft>/<slot>-<imgV>-thumb.jpg
    q/<card>/<slot>.jpg, <slot>-thumb.jpg Quote Desk photos (5:7), shrunk to card size
    lib/<photo id>-thumb.jpg             image-picker player tiles (Mac helper)
    lib/user/<name>/<n>.jpg              photos George added to a player's set
    stock/<key>-{full,thumb}.jpg         stage photos, kept once and reused
The extension follows the real bytes (.png for a PNG upload), so the MIME type is the extension's.
"""
from __future__ import annotations

import threading
from typing import Protocol

from .util import safe_id

MIME_EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}
EXT_MIME = {v: k for k, v in MIME_EXT.items()} | {"jpeg": "image/jpeg"}


def sniff(data: bytes) -> str | None:
    """The image type from its first bytes; None when it is not an image we keep."""
    if not data or len(data) < 12:
        return None
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return None


def ext_for(mime: str) -> str:
    return MIME_EXT.get(mime, "jpg")


def mime_for_key(key: str) -> str:
    return EXT_MIME.get(key.rsplit(".", 1)[-1].lower(), "image/jpeg")


def slot_key(draft_id: int, slot: int, v: int, kind: str, mime: str = "image/jpeg") -> str:
    return f"img/{int(draft_id)}/{int(slot)}-{int(v)}-{kind}.{ext_for(mime)}"


def quote_key(card_id: str, slot: int, mime: str = "image/jpeg") -> str:
    return f"q/{safe_id(card_id)}/{int(slot)}.{ext_for(mime)}"


def quote_thumb_key(card_id: str, slot: int) -> str:
    return f"q/{safe_id(card_id)}/{int(slot)}-thumb.jpg"


def lib_key(photo_id: str, kind: str, mime: str = "image/jpeg") -> str:
    return f"lib/{safe_id(photo_id)}-{kind}.{ext_for(mime)}"


def user_photo_key(name_slug: str, n: int, mime: str) -> str:
    return f"lib/user/{name_slug}/{int(n)}.{ext_for(mime)}"


def stock_key(key: str, kind: str, mime: str = "image/jpeg") -> str:
    return f"stock/{safe_id(key)}-{kind}.{ext_for(mime)}"


class Images(Protocol):
    def put(self, key: str, data: bytes, mime: str) -> None: ...
    def get(self, key: str) -> tuple[bytes, str] | None: ...
    def exists(self, key: str) -> bool: ...
    def copy(self, src: str, dst: str) -> bool: ...


class MemoryImages:
    def __init__(self) -> None:
        self.blobs: dict[str, tuple[bytes, str]] = {}
        self._lock = threading.Lock()

    def put(self, key: str, data: bytes, mime: str) -> None:
        with self._lock:
            self.blobs[key] = (bytes(data), mime)

    def get(self, key: str) -> tuple[bytes, str] | None:
        with self._lock:
            return self.blobs.get(key)

    def exists(self, key: str) -> bool:
        with self._lock:
            return key in self.blobs

    def copy(self, src: str, dst: str) -> bool:
        with self._lock:
            if src not in self.blobs:
                return False
            self.blobs[dst] = self.blobs[src]
            return True


class GcsImages:
    """google-cloud-storage. The client is created on first use."""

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

    def put(self, key: str, data: bytes, mime: str) -> None:
        self._b().blob(key).upload_from_string(data, content_type=mime)

    def get(self, key: str) -> tuple[bytes, str] | None:
        from google.api_core.exceptions import NotFound
        try:
            data = self._b().blob(key).download_as_bytes()
        except NotFound:
            return None
        return data, mime_for_key(key)

    def exists(self, key: str) -> bool:
        return bool(self._b().blob(key).exists())

    def copy(self, src: str, dst: str) -> bool:
        from google.api_core.exceptions import NotFound
        bucket = self._b()
        try:
            bucket.copy_blob(bucket.blob(src), bucket, dst)
        except NotFound:
            return False
        return True
