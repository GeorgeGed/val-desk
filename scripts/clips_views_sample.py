#!/usr/bin/env python3
"""Run the Clips lane (the views round, docs/lanes/clips2.md) against real X and Claude, in memory, for a while.

Nothing is written anywhere but memory and OUT_DIR: a MemoryStore + MemoryImages desk (videos go to
MemoryVideos, no bucket). Run 1 reads 24 h back; then the lane runs again every SPACING seconds of real time
(default 600, the live cadence), RUNS more times, so the views refresh reads real climbs every 20 minutes.
Keys come on stdin, whitespace separated (twitterapi.io, then Anthropic), and are never printed:

    cd ~/val-desk-wt/clips2
    { gcloud secrets versions access latest --secret=twitterapi-io-key --project=valbot-desk; echo;
      gcloud secrets versions access latest --secret=anthropic-api-key --project=valbot-desk; echo; } \\
      | engine/.venv/bin/python -I scripts/clips_views_sample.py /path/to/empty-dir [RUNS] [SPACING]

twitterapi.io requests are spaced at least 1 s apart (the live desk shares the key). The desk's spend cap is
CAP_USD, so the lane stops itself before it costs more. No Flickr key: image 2 stays empty.
OUT_DIR/report.json (rewritten after every run): each run's lane notes, errors and spend; every draft with
its views; every kept, waiting and rejected post; and top10, the ten most-viewed kept plays (drafted or
waiting under the bar), one row per play. The top 10 is printed as a Markdown table at the end.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))

import news.x as news_x  # noqa: E402
from desk import board  # noqa: E402
from desk import clips as desk_clips  # noqa: E402
from desk import settings as desk_settings  # noqa: E402
from desk.context import Desk  # noqa: E402
from desk.drafts import get_draft  # noqa: E402
from desk.images import MemoryImages  # noqa: E402
from desk.store import SPEND, MemoryStore  # noqa: E402
from desk.tick import CapReached, Tick  # noqa: E402
from desk.util import london_day  # noqa: E402
from desk.videos import MemoryVideos, videos_for  # noqa: E402

CAP_USD = 1.5


def plain(caption: str) -> str:
    """A caption without its "[@source]" line or {{braces}}, on one line."""
    text = re.sub(r"\n*\[@\w+\]\s*$", "", caption or "").replace("{{", "").replace("}}", "")
    return " ".join(text.split())


def main() -> None:
    out_dir = Path(sys.argv[1])
    runs = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    spacing = float(sys.argv[3]) if len(sys.argv) > 3 else 600.0
    out_dir.mkdir(parents=True, exist_ok=True)
    keys = sys.stdin.read().split()
    if len(keys) != 2 or not all(len(k) > 10 for k in keys):
        sys.exit("Send the twitterapi.io and Anthropic keys on stdin.")
    env = {"PATH_TOKEN": "local-sample-run-0123456789abcdef", "INGEST_TOKEN": "local", "TWITTERAPI_KEY": keys[0],
           "ANTHROPIC_API_KEY": keys[1], "FLICKR_KEY": "", "BUCKET": "", "GOOGLE_CLOUD_PROJECT": ""}
    del keys
    news_x.MIN_GAP_S = max(news_x.MIN_GAP_S, 1.0)

    texts: dict[str, dict] = {}
    candidate = desk_clips.candidate

    def recording_candidate(t: dict, group: str):
        c, why = candidate(t, group)
        if c:
            texts[c["tweetId"]] = {"text": c["text"], "url": c["url"]}
        return c, why

    desk_clips.candidate = recording_candidate
    d = Desk(MemoryStore(), MemoryImages(), env)
    assert isinstance(videos_for(d), MemoryVideos)
    _, err = desk_settings.save(d.store, {"capUsd": CAP_USD})
    assert not err, err
    report: dict = {"runs": []}
    for n in range(runs + 1):
        if n:
            time.sleep(spacing)
        tick = Tick(d, d.now())
        tick.idx, problem = d.roster_index()
        if problem:
            sys.exit(problem)
        tick.backfill_s = 24 * 3600 if n == 0 else 0
        t0 = time.monotonic()
        stopped = ""
        try:
            desk_clips.run(tick)
        except CapReached as exc:
            stopped = str(exc)
        tick.meter.flush()
        report["runs"].append({"at": tick.now.isoformat(), "seconds": round(time.monotonic() - t0, 1),
                               "lanes": dict(tick.lanes), "errors": tick.errors, "stopped": stopped})
        write(d, report, texts, out_dir)
        print(json.dumps(report["runs"][-1], ensure_ascii=False, default=str)[:1200], flush=True)
        if stopped:
            break
    print(table(report["top10"]))
    print(json.dumps(report["spend"], default=str))


def write(d: Desk, report: dict, texts: dict[str, dict], out_dir: Path) -> None:
    raw = (d.store.get(SPEND, london_day(d.now())) or {}).get("by") or {}
    report["spend"] = {k: {"usd": round(float(v.get("usd") or 0), 5), "n": v.get("n")} for k, v in raw.items()}
    rows = [r for r in d.store.query(desk_clips.SEEN) if not r.get("kind")]
    report["counts"] = {}
    for r in rows:
        report["counts"][r.get("status")] = report["counts"].get(r.get("status"), 0) + 1
    drafts = []
    for x in board.get(d, "/board/feed", {"days": "3", "lane": "clips"})["drafts"]:
        doc = get_draft(d, x["id"])
        clip = doc.get("clip") or {}
        drafts.append({"id": x["id"], "views": x.get("views"), "likes": x.get("likes"), "reposts": x.get("reposts"),
                       "viewsAt": x.get("viewsAt"), "viewsPerHour": x.get("viewsPerHour"),
                       "history": doc.get("viewsHistory"), "author": clip.get("author"), "group": clip.get("group"),
                       "url": (doc.get("sources") or [{}])[0].get("url"), "caption": x["caption"],
                       "rule": clip.get("rule"), "rankViews": clip.get("rankViews"), "column": x["column"],
                       "hold": doc.get("holdReason"), "others": clip.get("others"),
                       "postedAt": doc.get("sourcePostedAt"),
                       "play": {k: clip.get(k) for k in ("player", "team", "opponent", "play", "event")}})
    report["drafts"] = sorted(drafts, key=lambda x: -(x["views"] or 0))
    waiting, posts = [], []
    for r in rows:
        c, v = r.get("cand") or {}, r.get("verdict") or {}
        info = {"tweetId": r.get("tweetId"), "author": r.get("author"), "group": r.get("group"),
                "status": r.get("status"), "why": r.get("why") or v.get("why"), "game": r.get("game") or v.get("game"),
                "views": r.get("views") if r.get("views") is not None else c.get("views"),
                "rankViews": c.get("rankViews"), "sameAs": r.get("sameAs"), "postedAt": r.get("postedAt"),
                **texts.get(str(r.get("tweetId")), {})}
        posts.append(info)
        if r.get("status") == "waiting" and v.get("keep"):
            waiting.append((c, v))
    report["posts"] = sorted(posts, key=lambda x: -(x["views"] or 0))
    plays = [{"views": x["views"], "likes": x["likes"], "author": x["author"], "what": plain(x["caption"]),
              "url": x["url"], "state": f"draft {x['id']} ({x['rule'] or 'drafted'})",
              "others": [f"@{o['author']} {o['views']:,}" for o in x["others"] or []]} for x in drafts]
    for group in desk_clips.play_groups(waiting):
        c, v = group[0]
        plays.append({"views": c.get("views"), "likes": c.get("likes"), "author": c["author"],
                      "what": plain(v.get("caption") or ""), "url": c.get("url"),
                      "state": f"waiting (ranked at {desk_clips.rank_of(c):,})",
                      "others": [f"@{o['author']} {o.get('views', 0):,}" for o, _ in group[1:]]})
    report["top10"] = sorted(plays, key=lambda p: -(p["views"] or 0))[:10]
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str))


def table(top: list[dict]) -> str:
    out = ["| # | Views | Likes | Account | What happens | Link |", "|---|---:|---:|---|---|---|"]
    for n, p in enumerate(top, 1):
        out.append(f"| {n} | {p['views']:,} | {p['likes']:,} | @{p['author']} | {p['what']} | {p['url']} |")
    return "\n".join(out)


if __name__ == "__main__":
    main()
