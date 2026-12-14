#!/usr/bin/env python3
"""Capture realistic fixtures for the desk page from the LIVE desk, read-only.

    ~/val-desk/engine/.venv/bin/python page/dev/capture_fixtures.py [--days 2] [--photos 14]

It reads Firestore (default) and gs://valbot-desk-board in project valbot-desk with George's gcloud
login (an access token from `gcloud auth print-access-token`, never printed), builds the exact
/board/feed and /board/health answers with the engine's own code, and saves a handful of photos.
Every write path is wrapped to raise, so this script cannot change the desk.

Writes page/fixtures/feed.json, health.json and img/<id>-<slot>-{thumb,full}.jpg.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent            # the worktree
sys.path.insert(0, str(ROOT / "engine"))

from desk import board, feed as desk_feed  # noqa: E402
from desk.context import Desk  # noqa: E402
from desk.images import GcsImages  # noqa: E402
from desk.store import FirestoreStore  # noqa: E402

PROJECT, BUCKET = "valbot-desk", "valbot-desk-board"
OUT = ROOT / "page" / "fixtures"


class ReadOnly(Exception):
    pass


class ReadOnlyStore:
    """Reads go through; every write raises."""

    def __init__(self, inner: FirestoreStore) -> None:
        self._inner = inner

    def get(self, *a, **k):
        return self._inner.get(*a, **k)

    def get_many(self, *a, **k):
        return self._inner.get_many(*a, **k)

    def query(self, *a, **k):
        return self._inner.query(*a, **k)

    def _no(self, *a, **k):
        raise ReadOnly("capture is read-only")

    set = create = delete = mutate = next_id = incr = _no


class ReadOnlyImages:
    def __init__(self, inner: GcsImages) -> None:
        self._inner = inner

    def get(self, key):
        return self._inner.get(key)

    def exists(self, key):
        return self._inner.exists(key)

    def _no(self, *a, **k):
        raise ReadOnly("capture is read-only")

    put = copy = _no


def token() -> str:
    out = subprocess.run(["gcloud", "auth", "print-access-token"], capture_output=True, text=True, check=True)
    return out.stdout.strip()


def make_desk() -> Desk:
    from google.cloud import firestore, storage
    from google.oauth2.credentials import Credentials

    creds = Credentials(token())
    fs = FirestoreStore(project=PROJECT)
    fs._client = firestore.Client(project=PROJECT, credentials=creds)
    gcs = GcsImages(BUCKET, PROJECT)
    gcs._bucket = storage.Client(project=PROJECT, credentials=creds).bucket(BUCKET)
    # Placeholder key values so health reports the lanes as production does; none is ever used.
    env = {name: "placeholder-not-a-key-0000000000" for name in
           ("PATH_TOKEN", "INGEST_TOKEN", "ANTHROPIC_API_KEY", "TWITTERAPI_KEY", "FLICKR_KEY")}
    env.update(BUCKET=BUCKET, GOOGLE_CLOUD_PROJECT=PROJECT)
    return Desk(ReadOnlyStore(fs), ReadOnlyImages(gcs), env)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=2)
    ap.add_argument("--photos", type=int, default=14, help="drafts whose two thumbs to keep")
    ap.add_argument("--full", type=int, default=2, help="drafts whose full-size photos to keep")
    args = ap.parse_args()

    desk = make_desk()
    settings = desk.settings()
    feed = desk_feed.build_feed(desk, args.days, settings)
    health = board.health(desk)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "feed.json").write_text(json.dumps(feed, ensure_ascii=False, indent=1))
    (OUT / "health.json").write_text(json.dumps(health, ensure_ascii=False, indent=1))

    drafts = feed["drafts"]
    print(f"feed: {len(drafts)} drafts, counts {feed['counts']}, trimmed {feed.get('trimmed', 0)}")
    by_lane: dict[str, int] = {}
    for d in drafts:
        key = f"{d.get('category')}/{(d.get('sources') or [{}])[0].get('lane', '')}"
        by_lane[key] = by_lane.get(key, 0) + 1
    print("category/source lane:", by_lane)
    with_img = [d for d in drafts if d.get("hasImages")]
    print(f"with images: {len(with_img)}; imgMsg set: {sum(1 for d in drafts if d.get('imgMsg'))}")

    img_dir = OUT / "img"
    img_dir.mkdir(exist_ok=True)
    kept = 0
    # A mix: the newest news drafts first, then quote drafts.
    news = [d for d in with_img if d.get("category") != "quote"]
    quotes = [d for d in with_img if d.get("category") == "quote"]
    pick = news[: args.photos // 2 + 3] + quotes[: args.photos]
    pick = pick[: args.photos]
    for n, d in enumerate(pick):
        for slot in ("1", "2"):
            for size in (["thumb", "full"] if n < args.full else ["thumb"]):
                got, reason = board.image(desk, f"/board/img/{d['id']}/{slot}", {"s": "thumb"} if size == "thumb" else {})
                if got:
                    data, mime = got
                    ext = "jpg" if mime == "image/jpeg" else mime.split("/")[-1]
                    (img_dir / f"{d['id']}-{slot}-{size}.{ext}").write_bytes(data)
                    kept += 1
                else:
                    print(f"  draft {d['id']} slot {slot} {size}: {reason}")
    print(f"saved {kept} photos to {img_dir}")


if __name__ == "__main__":
    main()
