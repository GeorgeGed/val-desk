#!/usr/bin/env python3
"""Run the Clips lane against real X, Claude and X's video CDN, in memory, and write what it would draft.

Nothing is written anywhere but memory and OUT_DIR: the desk is a MemoryStore + MemoryImages desk, so the
videos go to MemoryVideos (no bucket). Two runs: a 24 h backfill, then the next run 11 minutes on (the
clock is moved, nothing waits). Keys come on stdin, whitespace separated (twitterapi.io, Anthropic, and
optionally Flickr), and are never printed:

    cd ~/val-desk-wt/clips
    { gcloud secrets versions access latest --secret=twitterapi-io-key --project=valbot-desk; echo;
      gcloud secrets versions access latest --secret=anthropic-api-key --project=valbot-desk; echo; } \\
      | ~/val-desk/engine/.venv/bin/python -I scripts/clips_sample.py /path/to/empty-dir

Without a Flickr key, image 2 stays empty ("No photo: FLICKR_KEY is not set."). The Flickr key is shared
with the live desk and answered 429 during testing on 14 Dec; leave it out unless image 2 is the point.

Cost of one call (14 Dec 2026): about $0.43 of Claude for 72 posts judged and $0.024 of twitterapi.io.
OUT_DIR gets report.json (runs, lane notes, errors, spend, every post's verdict, every draft), and for each
draft clip-<id>.mp4 (rebuilt from the /board/video parts, as the page joins them) and clip-<id>-poster.jpg.
"""
from __future__ import annotations

import base64
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))

from desk import board  # noqa: E402
from desk import clips as desk_clips  # noqa: E402
from desk.context import Desk  # noqa: E402
from desk.drafts import get_draft, get_extras  # noqa: E402
from desk.images import MemoryImages  # noqa: E402
from desk.ops import spend_rows_today  # noqa: E402
from desk.store import MemoryStore  # noqa: E402
from desk.tick import Tick  # noqa: E402
from desk.videos import MemoryVideos, videos_for  # noqa: E402


def main() -> None:
    out_dir = Path(sys.argv[1])
    out_dir.mkdir(parents=True, exist_ok=True)
    keys = sys.stdin.read().split()
    if len(keys) < 2 or not all(len(k) > 10 for k in keys):
        sys.exit("Send the twitterapi.io and Anthropic keys on stdin (Flickr optional).")
    env = {"PATH_TOKEN": "local-sample-run-0123456789abcdef", "INGEST_TOKEN": "local", "TWITTERAPI_KEY": keys[0],
           "ANTHROPIC_API_KEY": keys[1], "FLICKR_KEY": keys[2] if len(keys) > 2 else "", "BUCKET": "",
           "GOOGLE_CLOUD_PROJECT": ""}
    del keys

    texts: dict[str, dict] = {}
    candidate = desk_clips.candidate

    def recording_candidate(t: dict, group: str):
        c, why = candidate(t, group)
        if c:
            texts[c["tweetId"]] = {"author": c["author"], "text": c["text"], "likes": c["likes"], "url": c["url"]}
        return c, why

    desk_clips.candidate = recording_candidate
    offset = [timedelta(0)]
    d = Desk(MemoryStore(), MemoryImages(), env, clock=lambda: datetime.now(timezone.utc) + offset[0])
    assert isinstance(videos_for(d), MemoryVideos)
    report: dict = {"runs": [], "drafts": [], "seen": []}
    for shift, backfill in ((0, 24 * 3600), (11, 0)):
        offset[0] = timedelta(minutes=shift)
        tick = Tick(d, d.now())
        tick.idx, problem = d.roster_index()
        if problem:
            sys.exit(problem)
        tick.backfill_s = backfill
        t0 = time.monotonic()
        desk_clips.run(tick)
        tick.meter.flush()
        report["runs"].append({"at": tick.now.isoformat(), "seconds": round(time.monotonic() - t0, 1),
                               "lane": tick.lanes, "errors": tick.errors})
    report["spend"] = spend_rows_today(d)

    for r in d.store.query(desk_clips.SEEN):
        if r.get("kind"):
            continue
        v = r.get("verdict") or {}
        report["seen"].append({**{k: r.get(k) for k in ("tweetId", "author", "group", "status", "why", "score",
                                                        "game", "draftId")},
                               "caption": v.get("caption"), **texts.get(str(r.get("tweetId")), {})})
    tab = board.get(d, "/board/feed", {"days": "3", "lane": "clips"})
    for x in sorted(tab["drafts"], key=lambda x: x["id"]):
        doc = get_draft(d, x["id"])
        first = board.get(d, f"/board/video/{x['id']}", {"part": "0"})
        texts64, biggest = [first["data"]], len(json.dumps(first))
        for n in range(1, first["parts"]):
            part = board.get(d, f"/board/video/{x['id']}", {"part": str(n)})
            texts64.append(part["data"])
            biggest = max(biggest, len(json.dumps(part)))
        data = base64.b64decode("".join(texts64), validate=True)      # joined as page/src/core.js joinParts does
        (out_dir / f"clip-{x['id']}.mp4").write_bytes(data)
        got = board.image(d, f"/board/img/{x['id']}/1")[0]
        if got:
            (out_dir / f"clip-{x['id']}-poster.jpg").write_bytes(got[0])
        slot2 = (doc.get("photos") or {}).get("2") or {}
        report["drafts"].append({
            "id": x["id"], "column": x["column"], "score100": doc.get("score100"), "hold": doc.get("holdReason"),
            "caption": x["caption"], "source": (doc.get("sources") or [{}])[0].get("url"), "clip": doc.get("clip"),
            "video": {**x.get("video", {}), "rebuilt": len(data), "same": len(data) == doc["video"]["bytes"],
                      "biggestAnswerChars": biggest},
            "image1": bool((doc.get("photos") or {}).get("1")),
            "image2": {k: slot2.get(k) for k in ("url", "title", "subject", "event")} if slot2 else None,
            "imgMsg": doc.get("imgMsg"), "pending": doc.get("pending"),
            "photoNotes": (get_extras(d, x["id"]) or {}).get("photoNotes"),
        })
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str))
    print(json.dumps({"runs": report["runs"], "spend": report["spend"]}, ensure_ascii=False, default=str)[:3000])
    print(f"{len(report['drafts'])} drafts, {len(report['seen'])} posts seen; report in {out_dir / 'report.json'}")


if __name__ == "__main__":
    main()
