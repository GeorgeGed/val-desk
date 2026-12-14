#!/usr/bin/env python3
"""Record the live desk's tab feeds for the dev harness, read-only (round 2).

    engine/.venv/bin/python page/dev/capture_live.py            (needs ffmpeg and George's gcloud login)

The 13 Dec capture (page/fixtures/feed.json) had three news posts to post and no real clips, too few to
show five columns, the Older filter or clips by views. This records what the live desk holds now for
News, Results, Stats and Clips with the engine's own code (the exact /board/feed?lane=<tab> answers)
plus /board/health. It reads through capture_fixtures.make_desk, where every write raises.

Clip rows get the round-2 view fields (docs/lanes/ROUND2.md contract 3: views, likes, reposts,
viewsAt, viewsPerHour) from what the clip intake stored at detection (`clip.views`, `clip.likes`,
`clip.reposts`), as the clips2 lane will send them. viewsAt is the detection time.

Writes page/fixtures/live/feed.json ({at, lanes: {news: feed, ...}}) and live/health.json, and small
thumbs for the dev page into page/fixtures/img-dev/<id>-<slot>-thumb.jpg (both photos of a news or
results card, the poster of a clip). Quotes stay in the 13 Dec capture.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from capture_fixtures import ROOT, make_desk  # noqa: E402  (puts engine/ on the path)

from desk import board, feed as desk_feed  # noqa: E402
from desk.drafts import board_draft  # noqa: E402

FIX = ROOT / "page" / "fixtures"
OUT = FIX / "live"
IMG = FIX / "img-dev"
LANES = ("news", "results", "stats", "clips")
DAYS = 2


def parse(v) -> datetime | None:
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def view_fields(doc: dict) -> dict:
    """ROUND2 contract 3, from the numbers the clip intake stored when it found the post."""
    clip = doc.get("clip") if isinstance(doc.get("clip"), dict) else {}
    if clip.get("views") is None:
        return {}
    out = {k: int(clip.get(k) or 0) for k in ("views", "likes", "reposts")}
    seen = parse(doc.get("detectedAt") or doc.get("createdAt"))
    posted = parse(doc.get("sourcePostedAt"))
    out["viewsAt"] = doc.get("detectedAt") or doc.get("createdAt")
    if seen and posted and seen > posted:
        out["viewsPerHour"] = round(out["views"] / max(1.0, (seen - posted).total_seconds() / 3600), 1)
    return out


def thumb(desk, draft_id: int, slot: str, ffmpeg: str) -> bool:
    got, reason = board.image(desk, f"/board/img/{draft_id}/{slot}", {"s": "thumb"})
    if not got:
        print(f"  draft {draft_id} slot {slot}: {reason}")
        return False
    data, _mime = got
    dst = IMG / f"{draft_id}-{slot}-thumb.jpg"
    subprocess.run([ffmpeg, "-loglevel", "error", "-y", "-f", "image2pipe", "-i", "pipe:0",
                    "-vf", "scale=180:-2", "-q:v", "8", str(dst)], input=data, check=True)
    return True


def main() -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("needs ffmpeg for the small dev thumbs")
    desk = make_desk()
    settings = desk.settings()
    docs = desk_feed._rows(desk, DAYS)
    by_id = {int(d.get("id") or 0): d for d in docs}
    rows = [board_draft(d, settings, lean=True) for d in docs]
    for r in rows:
        if r.get("lane") == "clips":
            r.update(view_fields(by_id.get(r["id"]) or {}))
    lanes = {lane: desk_feed.build_feed(desk, DAYS, settings, lane, rows) for lane in LANES}
    health = board.health(desk)
    at = max(f["at"] for f in lanes.values())
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "feed.json").write_text(json.dumps({"at": at, "lanes": lanes}, ensure_ascii=False, indent=1))
    (OUT / "health.json").write_text(json.dumps(health, ensure_ascii=False, indent=1))
    for lane, f in lanes.items():
        cols = {k: v for k, v in f["counts"].items() if v}
        print(f"{lane}: {len(f['drafts'])} drafts {cols}" + (f", trimmed {f['trimmed']}" if f.get("trimmed") else ""))
    kept = 0
    for lane, f in lanes.items():
        for d in f["drafts"]:
            if not d.get("hasImages") or d["column"] in ("duplicate", "skipped"):
                continue
            for slot in (("1",) if lane == "clips" else ("1", "2")):
                kept += thumb(desk, d["id"], slot, ffmpeg)
    print(f"health: tick minute {(health.get('lastTick') or {}).get('minute')}, {len(health.get('lanes') or [])} lanes")
    print(f"saved {kept} thumbs to {IMG}")


if __name__ == "__main__":
    main()
