#!/usr/bin/env python3
"""Record the live desk's tab feeds for the dev harness through the VAL Desk connector, read-only (round 3).

    python3 page/dev/capture_board.py --call <board-call script> [--thumbs 30]

`--call` names an executable that takes `board_get '<json input>'` and prints the connector's JSON-RPC answer
(round 2's mcpcall.sh in the session scratchpad: it holds the connector's private URL, so it lives outside the
repo and this script never prints it or its output). Only `board_get` is ever sent: no board_post, no writes.

Writes page/fixtures/live/feed.json ({at, lanes: {news: feed, results, stats, clips, quotes}}), live/health.json,
and small thumbs for the dev page, page/fixtures/img-dev/<id>-<slot>-thumb.jpg (both photos of each card still to
post, the poster of a clip), scaled to 150 px wide with ffmpeg. Thumbs of drafts no capture uses any more are
removed, so the dev page stays under the Browser pane's 2 MB.
"""
from __future__ import annotations

import argparse
import base64
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "page" / "fixtures"
OUT = FIX / "live"
IMG = FIX / "img-dev"
LANES = ("news", "results", "stats", "clips", "quotes")
DONE = ("posted", "skipped", "duplicate")


def board_get(call: str, arg: dict) -> dict:
    r = subprocess.run([call, "board_get", json.dumps(arg)], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise SystemExit(f"board_get {arg.get('path')} failed (exit {r.returncode})")
    env = json.loads(r.stdout)
    if "error" in env:
        raise SystemExit(f"board_get {arg.get('path')}: the connector refused")
    for block in (env.get("result") or {}).get("content") or []:
        if block.get("type") == "text":
            return json.loads(block["text"])
    return {}


def thumb(call: str, ffmpeg: str, draft_id: int, slot: str) -> str:
    """'' when saved, else the desk's reason."""
    got = board_get(call, {"path": f"/board/img64/{draft_id}/{slot}", "query": {"s": "thumb", "part": "0"}})
    if not got.get("data"):
        return str(got.get("reason") or got.get("error") or "no data")
    dst = IMG / f"{draft_id}-{slot}-thumb.jpg"
    subprocess.run([ffmpeg, "-loglevel", "error", "-y", "-f", "image2pipe", "-i", "pipe:0",
                    "-vf", "scale=150:-2", "-q:v", "8", str(dst)], input=base64.b64decode(got["data"]), check=True)
    return ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--call", required=True, help="the board-call script (board_get only)")
    ap.add_argument("--thumbs", type=int, default=30, help="newest cards still to post per tab that get thumbs")
    args = ap.parse_args()
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("needs ffmpeg for the small dev thumbs")
    health = board_get(args.call, {"path": "/board/health"})
    lanes = {}
    for lane in LANES:
        lanes[lane] = board_get(args.call, {"path": "/board/feed", "query": {"days": "2", "lane": lane}})
        f = lanes[lane]
        cols: dict[str, int] = {}
        for d in f.get("drafts") or []:
            cols[d.get("column")] = cols.get(d.get("column"), 0) + 1
        print(f"{lane}: {len(f.get('drafts') or [])} drafts {cols}" + (f", trimmed {f['trimmed']}" if f.get("trimmed") else ""))
        time.sleep(0.3)
    at = max(str(f.get("at") or "") for f in lanes.values())
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "feed.json").write_text(json.dumps({"at": at, "lanes": lanes}, ensure_ascii=False, indent=1) + "\n")
    (OUT / "health.json").write_text(json.dumps(health, ensure_ascii=False, indent=1) + "\n")
    IMG.mkdir(exist_ok=True)
    keep, missing = set(), {}
    for lane, f in lanes.items():
        rows = [d for d in f.get("drafts") or [] if d.get("hasImages") and d.get("column") not in DONE]
        rows.sort(key=lambda d: str(d.get("createdAt") or ""), reverse=True)
        for d in rows[:args.thumbs]:
            for slot in (("1",) if lane == "clips" else ("1", "2")):
                name = f"{d['id']}-{slot}-thumb.jpg"
                why = "" if (IMG / name).exists() else thumb(args.call, ffmpeg, d["id"], slot)
                if why:
                    missing[why] = missing.get(why, 0) + 1
                else:
                    keep.add(name)
                time.sleep(0.1)
    # The 13 Dec quotes (fixtures/feed.json) and the mocks keep theirs.
    quotes = [d for d in json.loads((FIX / "feed.json").read_text(encoding="utf-8"))["drafts"] if d.get("category") == "quote"]
    used = {p.name for p in IMG.glob("*.jpg") if int(p.name.split("-")[0]) < 186}
    used |= {f"{k}-thumb.jpg" for k in json.loads((FIX / "mock_drafts.json").read_text())["images"].values()}
    p3 = FIX / "photos3" / "photos.json"       # the photos3 stand-in borrows some of these thumbs while it lasts
    if p3.exists():
        used |= {f"{k}-thumb.jpg" for k in json.loads(p3.read_text(encoding="utf-8"))["images"].values()}
    dropped = 0
    for p in IMG.glob("*.jpg"):
        if p.name not in keep and p.name not in used and not p.name.endswith("-full.jpg"):
            p.unlink()
            dropped += 1
    print(f"health: tick minute {(health.get('lastTick') or {}).get('minute')}, {len(health.get('lanes') or [])} lanes")
    print(f"thumbs: {len(keep)} kept, {dropped} old ones removed, missing {missing or 'none'}; the Quotes tab keeps the "
          f"{len(quotes)} quotes of 13 Dec (fixtures/feed.json)")


if __name__ == "__main__":
    sys.exit(main())
