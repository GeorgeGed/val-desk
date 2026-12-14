"""GET /board/feed: every column for the last `days`, plus future-scheduled drafts, under a size budget.

A connector answer that is too large is refused (response_too_large), so the feed stays under
about 380 KB of compact JSON. Every column first gets its newest drafts (so no tab is empty),
then the rest fills in column order: scheduled, unsorted, held, posted, duplicate, skipped.
`counts` describes exactly the drafts sent (BOARD-CONTRACT §2.1).

`?lane=news|results|stats|clips|quotes` (the desk page, docs/lanes/page.md) sends one tab's drafts
under a budget of its own, so a day of quotes cannot push the news out, and echoes `lane`.
Without it the feed is exactly what it was.

Polls are cheap: one counter read; the feed is rebuilt only when a draft changed (or after a minute).
The per-lane feeds share one read of the drafts, so five tabs cost one store query, not five.
"""
from __future__ import annotations

import threading
import time
from datetime import timedelta

from .context import Desk
from .drafts import COLUMNS, DESK_LANES, board_draft, lane_name
from .store import DRAFTS, counter
from .util import compact_json, iso, to_int

BUDGET_BYTES = 380_000
PER_COLUMN_FIRST = 15
ORDER = ("scheduled", "unsorted", "held", "posted", "duplicate", "skipped")
MAX_AGE_S = 60.0
_ROW_BUILD = threading.Lock()   # the page's five lane feeds arrive together: one of them reads the drafts


def _rows(desk: Desk, days: int) -> list[dict]:
    now = desk.now()
    cutoff = iso(now - timedelta(days=days))
    docs = {str(d.get("id")): d for d in desk.store.query(DRAFTS, [("createdAt", ">=", cutoff)])}
    for d in desk.store.query(DRAFTS, [("column", "==", "scheduled")]):
        docs.setdefault(str(d.get("id")), d)
    return list(docs.values())


def build_feed(desk: Desk, days: int, settings: dict, lane: str = "", rows: list[dict] | None = None) -> dict:
    if rows is None:
        rows = [board_draft(d, settings, lean=True) for d in _rows(desk, days)]
    if lane:
        rows = [r for r in rows if r.get("lane") == lane]
    by_col: dict[str, list[dict]] = {c: [] for c in COLUMNS}
    for r in rows:
        by_col.setdefault(r["column"], []).append(r)
    for col, items in by_col.items():
        if col == "scheduled":
            items.sort(key=lambda r: (str((r.get("posting") or {}).get("at") or ""), -r["id"]))
        else:
            items.sort(key=lambda r: (str(r.get("createdAt") or ""), r["id"]), reverse=True)

    chosen: dict[int, dict] = {}
    size = 40
    sizes: dict[int, int] = {}

    def take(r: dict) -> bool:
        nonlocal size
        if r["id"] in chosen:
            return True
        n = sizes.setdefault(r["id"], len(compact_json(r).encode("utf-8")) + 1)
        if size + n > BUDGET_BYTES:
            return False
        chosen[r["id"]] = r
        size += n
        return True

    for col in ORDER:
        for r in by_col.get(col, [])[:PER_COLUMN_FIRST]:
            take(r)
    for col in ORDER:
        for r in by_col.get(col, []):
            take(r)

    drafts = sorted(chosen.values(), key=lambda r: (str(r.get("createdAt") or ""), r["id"]), reverse=True)
    counts = {c: 0 for c in COLUMNS}
    for r in drafts:
        counts[r["column"]] = counts.get(r["column"], 0) + 1
    out = {"drafts": drafts, "counts": counts, "at": iso(desk.now())}
    if lane:
        out["lane"] = lane
    left_out = len(rows) - len(drafts)
    if left_out > 0:
        out["trimmed"] = left_out
    return out


def _cached(desk: Desk, key: tuple, version: int, build):
    with desk.feed_lock:
        hit = desk.feed_cache.get(key)
        if hit and hit[0] == version and time.monotonic() - hit[1] < MAX_AGE_S:
            return hit[2]
    value = build()
    with desk.feed_lock:
        desk.feed_cache[key] = (version, time.monotonic(), value)
    return value


def feed(desk: Desk, query: dict, settings: dict) -> dict:
    days = max(1, min(14, to_int(query.get("days"), 3)))
    asked = str(query.get("lane") or "").strip()
    lane = lane_name(asked)
    if asked and not lane:
        return {"error": f"Unknown lane: {asked[:40]}. Lanes: {', '.join(DESK_LANES)}."}
    version = counter(desk.store, "feed")
    key = (days, bool(settings.get("linksOff")))
    if not lane:
        return _cached(desk, key, version, lambda: build_feed(desk, days, settings))

    def every_row() -> list[dict]:
        return [board_draft(d, settings, lean=True) for d in _rows(desk, days)]

    def one_lane() -> dict:
        with _ROW_BUILD:
            rows = _cached(desk, ("rows", *key), version, every_row)
        return build_feed(desk, days, settings, lane, rows)

    return _cached(desk, (*key, lane), version, one_lane)
