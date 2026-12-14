#!/usr/bin/env python3
"""One real intake in memory: every source the desk reads, against the real sites. Nothing is written but memory.

    cd ~/val-desk-wt/sources
    TWITTERAPI_KEY="$(gcloud secrets versions access latest --secret=twitterapi-io-key --project=valbot-desk)" \\
    RELAY_URL=https://val-desk-relay.georgegeddes123.workers.dev \\
    RELAY_KEY="$(gcloud secrets versions access latest --secret=relay-key --project=valbot-desk)" \\
        engine/.venv/bin/python scripts/sources_dryrun.py --x new --json intake.json

The tick's own intake step runs once as a 24 h backfill: the X accounts read back a day, every other source
runs once and reads what a first run reads (a day back). The VLR forum then runs again until it has read
every news-like thread of the day (8 thread pages a run). Prints the count per source, what the prefilter
kept, and every failure; --json writes the items in the form scripts/replay_news.py reads (--also).

--x new reads only the X accounts main does not have (the live desk reads the others); --x none skips X.
X requests are spaced 1.05 s apart (ROUND2: the live desk shares the key and was refused with a 429).
Birthday cards are left off (they need no network but Flickr; see tests/core/test_sources_tick.py).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))

import desk.tick as desk_tick  # noqa: E402
import news.x as news_x  # noqa: E402
from desk import settings  # noqa: E402
from desk.context import Desk  # noqa: E402
from desk.store import ITEMS, SPEND  # noqa: E402
from desk.tick import Tick  # noqa: E402


def main_handles() -> set[str]:
    """The X handles on main (the live desk reads these already)."""
    try:
        raw = subprocess.run(["git", "-C", str(ROOT), "show", "main:engine/data/sources.json"], capture_output=True,
                             text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        sys.exit("--x new needs git and a main branch")
    return {str(r.get("handle") or "").lower() for r in json.loads(raw) if r.get("lane") == "x"}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--x", choices=("all", "new", "none"), default="new")
    ap.add_argument("--forum-runs", type=int, default=6, help="extra VLR forum runs after the first")
    ap.add_argument("--json", metavar="PATH", help="write the stored items here (for replay_news.py --also)")
    a = ap.parse_args()
    if a.x != "none" and not os.environ.get("TWITTERAPI_KEY"):
        ap.error("TWITTERAPI_KEY is not set (or use --x none)")

    news_x.MIN_GAP_S = max(news_x.MIN_GAP_S, 1.05)
    desk_tick.SOFT_DEADLINE_S = 3600.0                  # one long tick: no source waits for the next one
    real_collect = news_x.collect_x
    news_x.collect_x = lambda *args, **kw: real_collect(*args, **{**kw, "budget_s": 1200.0, "settle_s": 0.0})

    env = {"TWITTERAPI_KEY": os.environ.get("TWITTERAPI_KEY", "") if a.x != "none" else ""}
    desk = Desk.memory(env=env)
    merged, err = settings.save(desk.store, {"vlrForumOn": True, "riotNewsOn": True, "lpTransfersOn": True,
                                             "redditOn": True, "birthdaysOn": False, "xSafetyHours": 0})
    if err:
        sys.exit(err)
    if a.x == "new":
        old = main_handles()
        every = desk.source_recs
        desk.source_recs = lambda state=None: [r for r in every(state)
                                               if not (r["kind"] == "x" and str(r["handle"]).lower() in old)]
    recs = desk.source_recs()
    on = [r for r in recs if r.get("on")]
    print(f"Sources on: {dict(Counter(r['kind'] for r in on))}  (X: {a.x})")

    now = datetime.now(timezone.utc)
    tick = Tick(desk, now)
    tick.backfill_s = 24 * 3600
    tick.idx, _ = desk.roster_index()
    t0 = time.monotonic()
    tick.intake()
    forum = [r for r in on if r["kind"] == "vlrforum"]
    forum_items = 0
    for _ in range(a.forum_runs if forum else 0):
        before = len(desk.store.query(ITEMS, []))
        items, stats = tick._collect("vlrforum", lambda cur: tick._read_source("vlrforum", forum, cur), "vlrforum")
        tick._store_items(items, stats)
        forum_items += len(items)
        if len(desk.store.query(ITEMS, [])) == before and not items:
            break
    tick.meter.flush()
    took = time.monotonic() - t0

    docs = desk.store.query(ITEMS, [])
    by_source: dict[str, Counter] = defaultdict(Counter)
    for d in docs:
        by_source[str(d.get("sourceKey") or "?")][str(d.get("status"))] += 1
    kinds: dict[str, Counter] = defaultdict(Counter)
    for key, c in by_source.items():
        kinds[key.split(":", 1)[0]].update(c)
    print(f"\nIntake took {took:.0f} s; {len(docs)} items stored")
    print("\nBy kind (pending = goes to triage; skipped = prefilter, stale or an echo):")
    for kind, c in sorted(kinds.items(), key=lambda kv: -sum(kv[1].values())):
        print(f"  {kind:12} {sum(c.values()):4}  {dict(c)}")
    print("\nBy source (every source with items):")
    for key, c in sorted(by_source.items(), key=lambda kv: (-sum(kv[1].values()), kv[0])):
        print(f"  {key:40} {sum(c.values()):4}  {dict(c)}")
    silent = sorted(r["key"] for r in on if r["kind"] != "x" and r["key"] not in by_source)
    print(f"\nNon-X sources with no items: {silent}")
    xs = [r for r in on if r["kind"] == "x"] if a.x != "none" else []
    if xs:
        quiet = [r["handle"] for r in xs if r["key"] not in by_source]
        print(f"X accounts read: {len(xs)}; with items in 24 h: {len(xs) - len(quiet)}; quiet: {len(quiet)}")
    reasons = Counter(str(d.get("reason") or "")[:50] for d in docs if d.get("status") == "skipped")
    print("\nSkip reasons:", dict(reasons.most_common(15)))
    print("\nLane notes:")
    for lane, note in sorted(tick.lanes.items()):
        print(f"  {lane:12} {note}")
    print("\nErrors:")
    for e in tick.errors:
        print(f"  {e.get('source')}: {str(e.get('error'))[:220]}")
    spend = sum(float(d.get("usd") or 0) for d in desk.store.query(SPEND, []))
    print(f"\nAPI spend recorded by the desk: ${spend:.4f}")
    if a.json:
        out = [{**d["item"], "_status": d.get("status"), "_reason": d.get("reason")} for d in docs
               if isinstance(d.get("item"), dict)]
        Path(a.json).write_text(json.dumps(out, ensure_ascii=False, indent=1))
        print(f"{len(out)} items written to {a.json}")


if __name__ == "__main__":
    main()
