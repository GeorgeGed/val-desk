#!/usr/bin/env python3
"""Record the live desk's tab feeds for the dev harness through the VAL Desk connector, read-only (round 3).

    python3 page/dev/capture_board.py --call <board-call script> [--thumbs 30] [--options 3]

`--call` names an executable that takes `board_get '<json input>'` and prints the connector's JSON-RPC answer
(round 2's mcpcall.sh in a session scratchpad: it reads the connector's private path with gcloud at run time, so it
lives outside the repo and this script never prints it or its output). Only `board_get` is ever sent: no
board_post, no writes.

Writes page/fixtures/live/feed.json ({at, lanes: {news: feed, results, stats, clips, quotes}}), live/health.json,
and small thumbs for the dev page, page/fixtures/img-dev/<id>-<slot>-thumb.jpg (both photos of each card still to
post, the poster of a clip), scaled to 150 px wide with ffmpeg. live/thumbs.json remembers the imgV each thumb was
taken at, so a card whose photo changed is taken again. Thumbs of drafts no capture uses any more are removed, so
the dev page stays under the Browser pane's 2 MB.

The Photos panel (ROUND3 contract 3): live/photos.json holds /board/photos/<id> for `--options` News cards still to
post (the newest whose options hold a player's photos, a team logo and event frames, then the newest others that
offer a team logo), with img-dev/opt-<key>-thumb.jpg for each option /board/opt64 has bytes for and the desk's
reason for the rest. Reading /board/photos is what opening the panel on the board does: for a player the desk
holds no photos of, it may run one Flickr library search.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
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


def save_thumb(call: str, ffmpeg: str, path: str, dst: Path) -> str:
    """One image in the /board/img64 shape, saved 150 px wide: '' when saved, else the desk's reason."""
    got = board_get(call, {"path": path, "query": {"s": "thumb", "part": "0"}})
    if not got.get("data"):
        return str(got.get("reason") or got.get("error") or "no data")
    data = got["data"]
    for part in range(1, int(got.get("parts") or 1)):
        data += board_get(call, {"path": path, "query": {"s": "thumb", "part": str(part)}}).get("data") or ""
    subprocess.run([ffmpeg, "-loglevel", "error", "-y", "-f", "image2pipe", "-i", "pipe:0",
                    "-vf", "scale=150:-2", "-q:v", "8", str(dst)], input=base64.b64decode(data), check=True)
    return ""


def opt_stem(key: str) -> str:
    """An option key as a thumb's file stem: "logo:XLG" -> "opt-logo-XLG"; a key with other characters gets a hash."""
    safe = re.sub(r"[^A-Za-z0-9-]+", "_", key.replace(":", "-", 1))[:80]
    if re.fullmatch(r"[a-z]+:[A-Za-z0-9-]{1,72}", key):
        return f"opt-{safe}"
    return f"opt-{safe}-{hashlib.sha1(key.encode('utf-8')).hexdigest()[:8]}"


def option_kinds(answer: dict) -> set[str]:
    """The groups the Photos panel makes of an answer (page/src/core.js photoOptions): person, team, event, and
    "logo" when a team offers its logo card."""
    out: set[str] = set()
    for o in answer.get("options") or []:
        kind, subject = o.get("kind"), str(o.get("subject") or "")
        if kind == "event":
            out.add("event")
        elif kind == "logo":
            out.update(("team", "logo"))
        else:
            out.add("team" if subject.lower().startswith("team:") else "person")
    return out


def pick_options(call: str, news: dict, n: int) -> tuple[list[int], dict]:
    """The News cards still to post whose options the dev page gets, and their /board/photos answers."""
    rows = [d for d in news.get("drafts") or [] if d.get("column") not in DONE and d.get("hasImages")]
    rows.sort(key=lambda d: str(d.get("createdAt") or ""), reverse=True)
    full, more, answers = None, [], {}
    for d in rows:
        if n <= 0 or (full is not None and len(more) >= n - 1):
            break
        a = board_get(call, {"path": f"/board/photos/{d['id']}"})
        time.sleep(0.2)
        if a.get("error"):
            continue
        kinds = option_kinds(a)
        if full is None and {"person", "logo", "event"} <= kinds:
            full = d["id"]
        elif "logo" in kinds:
            more.append(d["id"])
        else:
            continue
        answers[d["id"]] = a
    ids = [full] + more[:n - 1] if full is not None else more[:n]
    return ids, {i: answers[i] for i in ids}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--call", required=True, help="the board-call script (board_get only)")
    ap.add_argument("--thumbs", type=int, default=30, help="newest cards still to post per tab that get thumbs")
    ap.add_argument("--options", type=int, default=3, help="News cards whose photo options are recorded")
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
    ids, answers = pick_options(args.call, lanes["news"], args.options)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "feed.json").write_text(json.dumps({"at": at, "lanes": lanes}, ensure_ascii=False, indent=1) + "\n")
    (OUT / "health.json").write_text(json.dumps(health, ensure_ascii=False, indent=1) + "\n")
    IMG.mkdir(exist_ok=True)
    taken_at = OUT / "thumbs.json"
    was = json.loads(taken_at.read_text(encoding="utf-8")) if taken_at.exists() else {}
    keep, missing, versions = set(), {}, {}
    for lane, f in lanes.items():
        rows = [d for d in f.get("drafts") or [] if d.get("hasImages") and d.get("column") not in DONE]
        rows.sort(key=lambda d: str(d.get("createdAt") or ""), reverse=True)
        for d in rows[:args.thumbs]:
            v = str(d.get("imgV") or "")
            for slot in (("1",) if lane == "clips" else ("1", "2")):
                name = f"{d['id']}-{slot}-thumb.jpg"
                same = (IMG / name).exists() and was.get(name) == v
                why = "" if same else save_thumb(args.call, ffmpeg, f"/board/img64/{d['id']}/{slot}", IMG / name)
                if why:
                    missing[why] = missing.get(why, 0) + 1
                else:
                    keep.add(name)
                    versions[name] = v
                if not same:
                    time.sleep(0.1)
    # The options' thumbs: a key always names the same picture, so one taken before is kept.
    images, no_bytes = {}, {}
    for i in ids:
        for o in answers[i].get("options") or []:
            key = str(o.get("key") or "")
            if not key or key in images or key in no_bytes:
                continue
            stem = opt_stem(key)
            name = f"{stem}-thumb.jpg"
            why = "" if (IMG / name).exists() else save_thumb(args.call, ffmpeg, "/board/opt64/" + urllib.parse.quote(key, safe=""), IMG / name)
            if why:
                no_bytes[key] = why
            else:
                images[key] = stem
                keep.add(name)
            time.sleep(0.1)
    (OUT / "photos.json").write_text(json.dumps({"at": at, "ids": ids, "answers": {str(i): answers[i] for i in ids},
                                                 "images": images, "missing": no_bytes}, ensure_ascii=False, indent=1) + "\n")
    taken_at.write_text(json.dumps(dict(sorted(versions.items())), indent=1) + "\n")
    # The 13 Dec quotes (fixtures/feed.json) and the mocks keep theirs.
    quotes = [d for d in json.loads((FIX / "feed.json").read_text(encoding="utf-8"))["drafts"] if d.get("category") == "quote"]
    used = {p.name for p in IMG.glob("*.jpg") if p.name.split("-")[0].isdigit() and int(p.name.split("-")[0]) < 186}
    used |= {f"{k}-thumb.jpg" for k in json.loads((FIX / "mock_drafts.json").read_text())["images"].values()}
    dropped = 0
    for p in IMG.glob("*.jpg"):
        if p.name not in keep and p.name not in used and not p.name.endswith("-full.jpg"):
            p.unlink()
            dropped += 1
    print(f"health: tick minute {(health.get('lastTick') or {}).get('minute')}, {len(health.get('lanes') or [])} lanes")
    print(f"thumbs: {len(keep) - len(images)} kept, {dropped} old ones removed, missing {missing or 'none'}; the Quotes tab "
          f"keeps the {len(quotes)} quotes of 13 Dec (fixtures/feed.json)")
    print(f"photo options: cards {', '.join('#' + str(i) for i in ids) or 'none'}, {len(images)} option thumbs, "
          f"{len(no_bytes)} without bytes {sorted(set(no_bytes.values())) or ''}")


if __name__ == "__main__":
    sys.exit(main())
