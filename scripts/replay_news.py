#!/usr/bin/env python3
"""Replay real X/RSS items through the news pipeline in memory and print what it would draft.

Nothing is written anywhere but memory: the desk is Desk.memory() (MemoryStore, MemoryImages). Production
is only ever read, by --export (Firestore REST list calls with your gcloud token; never a write).

    # 1. the last 24 h of items the live desk stored (read-only), to a file
    python scripts/replay_news.py --export items.json --hours 24
    # 2. prefilter only (free): what would reach triage
    python scripts/replay_news.py items.json
    # 3. the whole pipeline with real Claude calls (triage + drafts), capped
    ANTHROPIC_API_KEY="$(gcloud secrets versions access latest --secret=anthropic-api-key --project valbot-desk)" \\
        python scripts/replay_news.py items.json --live --cap-usd 2 --json replay.json

Items are processed in time order, --step-min minutes at a time (each step is one "tick" at the end of its
window), so dedupe sees stories in the order the desk would have. --cache PATH keeps every Claude answer by
the exact request, so a rerun after a code change that leaves the prompts alone costs nothing. Extra items
(for example the n8n desk's
seen_items for a window the live desk never read) can be merged with --also other.json; a list of RawItems
or {key: {"item": RawItem}} both work. No photos are searched (FLICKR_KEY is never set here).

Spend: the printed spend is what the pipeline would cost; "new API spend" is what this run paid.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ENGINE = Path(__file__).resolve().parent.parent / "engine"
sys.path.insert(0, str(ENGINE))

from desk.context import Desk  # noqa: E402
from desk.drafts import get_draft  # noqa: E402
from desk.store import DRAFTS, ITEMS, SETTINGS, SPEND  # noqa: E402
from desk.tick import CapReached, Tick  # noqa: E402
from desk.util import iso, parse_iso  # noqa: E402

PROJECT = "valbot-desk"
FS = f"https://firestore.googleapis.com/v1/projects/{PROJECT}/databases/(default)/documents"


# ── read-only export ──────────────────────────────────────────────────────────
def _dec(v: dict) -> Any:
    for k in ("stringValue", "booleanValue", "timestampValue", "doubleValue"):
        if k in v:
            return v[k]
    if "integerValue" in v:
        return int(v["integerValue"])
    if "nullValue" in v:
        return None
    if "mapValue" in v:
        return {k: _dec(x) for k, x in (v["mapValue"].get("fields") or {}).items()}
    if "arrayValue" in v:
        return [_dec(x) for x in (v["arrayValue"].get("values") or [])]
    return v


def export(path: str, hours: float) -> None:
    import requests
    tok = subprocess.run(["gcloud", "auth", "print-access-token"], capture_output=True, text=True,
                         check=True).stdout.strip()
    since = iso(datetime.now(timezone.utc) - timedelta(hours=hours))
    out: list[dict] = []
    page = None
    while True:
        params: dict[str, Any] = {"pageSize": 300}
        if page:
            params["pageToken"] = page
        r = requests.get(f"{FS}/items", headers={"Authorization": f"Bearer {tok}"}, params=params, timeout=60)
        r.raise_for_status()
        j = r.json()
        for d in j.get("documents") or []:
            doc = {k: _dec(x) for k, x in (d.get("fields") or {}).items()}
            it = doc.get("item")
            if doc.get("lane") in ("x", "rss") and isinstance(it, dict) and str(doc.get("postedAt") or "") >= since:
                out.append(it)
        page = j.get("nextPageToken")
        if not page:
            break
    Path(path).write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(f"{len(out)} X/RSS items posted since {since} written to {path}")


# ── Claude answer cache ───────────────────────────────────────────────────────
class _Cached:
    status_code = 200

    def __init__(self, data: dict) -> None:
        self._data = data
        self.text = json.dumps(data)

    def json(self) -> dict:
        return self._data


PAID = {"usd": 0.0, "calls": 0, "hits": 0}


def use_cache(path: str) -> None:
    """Wrap news.claude._post: answers are stored by a hash of the request (model, prompts, tool)."""
    from news import claude
    store: dict[str, dict] = json.loads(Path(path).read_text()) if Path(path).exists() else {}
    real = claude._post

    def post(payload: dict, headers: dict, api_key: str, timeout: float, retries: int):
        key = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        if key in store:
            PAID["hits"] += 1
            return _Cached(store[key])
        r = real(payload, headers, api_key, timeout, retries)
        if r.status_code == 200:
            data = r.json()
            PAID["calls"] += 1
            PAID["usd"] += claude.estimate_usd(data.get("model") or payload.get("model") or "", data.get("usage") or {})
            store[key] = data
            Path(path).write_text(json.dumps(store))
        return r

    claude._post = post


# ── replay ────────────────────────────────────────────────────────────────────
def load(path: str) -> list[dict]:
    data = json.loads(Path(path).read_text())
    rows = list(data.values()) if isinstance(data, dict) else list(data)
    items = [r.get("item") if isinstance(r.get("item"), dict) else r for r in rows if isinstance(r, dict)]
    return [i for i in items if i.get("key") and i.get("posted_at")]


def total_spend(desk: Desk) -> float:
    return round(sum(float(d.get("usd") or 0) for d in desk.store.query(SPEND, [])), 4)


def replay(items: list[dict], *, live: bool, cap: float, step_min: int, max_drafts: int) -> dict:
    """Feed the items to the pipeline in time order, step_min minutes per step. Stops spending at cap (total,
    across days: the desk's own cap is per London day)."""
    items = sorted(items, key=lambda i: str(i["posted_at"]))
    start = parse_iso(items[0]["posted_at"])
    end = parse_iso(items[-1]["posted_at"])
    clock = {"now": start}
    env = {"ANTHROPIC_API_KEY": os.environ.get("ANTHROPIC_API_KEY", "") if live else ""}
    desk = Desk.memory(env=env, clock=lambda: clock["now"])
    desk.store.set(SETTINGS, "desk", {"capUsd": cap, "maxDraftsPerTick": max_drafts, "xSafetyHours": 0})
    step = timedelta(minutes=step_min)
    t = start
    i = 0
    stopped = ""
    idx, _ = desk.roster_index()

    def run(fn_name: str) -> None:
        tick = Tick(desk, clock["now"])
        tick.idx = idx
        try:
            getattr(tick, fn_name)()
        finally:
            tick.meter.flush()

    while t <= end + step:
        t_end = t + step
        batch = []
        while i < len(items) and parse_iso(items[i]["posted_at"]) < t_end:
            batch.append(items[i])
            i += 1
        clock["now"] = t_end + timedelta(minutes=2)
        if batch:
            tick = Tick(desk, clock["now"])
            tick.idx = idx
            tick._store_items(batch, [])
        if live and not stopped:
            try:
                for _ in range(10):                      # drain the pile as a run of ticks would
                    if total_spend(desk) >= cap:
                        raise CapReached(f"replay cap ${cap:.2f} reached")
                    if not desk.store.query(ITEMS, [("status", "==", "pending")]):
                        break
                    run("triage")
                for _ in range(20):
                    if total_spend(desk) >= cap:
                        raise CapReached(f"replay cap ${cap:.2f} reached")
                    if not desk.store.query(ITEMS, [("status", "==", "ready")]):
                        break
                    run("draft_ready")
            except CapReached as exc:
                stopped = f"{exc} at {iso(clock['now'])}; later items were only prefiltered"
        t = t_end
    return {"desk": desk, "capped": stopped, "start": start, "end": end}


def report(res: dict, live: bool) -> dict:
    desk: Desk = res["desk"]
    items = desk.store.query(ITEMS, [])
    status = Counter(r.get("status") for r in items)
    reasons = Counter(str(r.get("reason") or "")[:40] for r in items if r.get("status") in ("skipped", "rejected"))
    drafts = sorted(desk.store.query(DRAFTS, []), key=lambda d: int(d.get("id") or 0))
    rows = []
    for d in drafts:
        d = get_draft(desk, d["id"]) or d
        row = {k: d.get(k) for k in ("id", "column", "lane", "via", "eventKind", "certainty", "score100",
                                     "caption", "holdReason", "duplicateOf", "photoSubject", "secondSubject",
                                     "photoPeople", "itemKey", "sourcePostedAt")}
        row["sources"] = [str(x.get("who") or "") for x in d.get("sources") or [] if isinstance(x, dict)]
        rows.append(row)
    # Round 2: the same story again makes no card; the item joins the card (its sources) and says which.
    folded = [{"key": r.get("key"), "author": (r.get("item") or {}).get("author"), "card": r.get("draftId"),
               "reason": r.get("reason"), "text": str((r.get("item") or {}).get("text") or "")[:160],
               "caption": r.get("foldedCaption") or "", "hold": r.get("foldedHold") or ""}
              for r in items if r.get("status") == "duplicate"]
    split = [r.get("key") for r in items if r.get("parent")]
    by_purpose: Counter = Counter()
    calls: Counter = Counter()
    for doc in desk.store.query(SPEND, []):
        for k, v in (doc.get("by") or {}).items():
            by_purpose[k] += float(v.get("usd") or 0)
            calls[k] += int(v.get("n") or 0)
    return {"window": [iso(res["start"]), iso(res["end"])], "items": len(items), "status": dict(status),
            "reasons": dict(reasons.most_common(25)), "drafts": rows, "folded": folded, "split": split,
            "capped": res["capped"], "spend": {k: round(v, 4) for k, v in by_purpose.items()},
            "calls": dict(calls), "spendTotal": total_spend(desk)}


def show(out: dict) -> None:
    print(f"Window {out['window'][0]} .. {out['window'][1]}: {out['items']} items")
    print("Status:", ", ".join(f"{k} {v}" for k, v in sorted(out["status"].items())))
    print("Top skip/reject reasons:")
    for k, v in out["reasons"].items():
        print(f"  {v:4}  {k}")
    if out.get("capped"):
        print("STOPPED:", out["capped"])
    cols = Counter(d["column"] for d in out["drafts"])
    print("Drafts by column:", dict(cols))
    for d in out["drafts"]:
        cap = " / ".join(ln for ln in str(d["caption"] or "").splitlines() if ln.strip())[:260]
        extra = f" dup of #{d['duplicateOf']}" if d.get("duplicateOf") else ""
        hold = f" HOLD: {d['holdReason'][:120]}" if d.get("holdReason") and d["column"] != "duplicate" else ""
        print(f"#{d['id']} [{d['column']}{extra}] {d['eventKind']} {d['certainty']} {d['score100']} via {d['via']}{hold}")
        print(f"    {cap}")
        print(f"    photos: {d['photoSubject'] or '-'} | {d['secondSubject'] or '-'} | people: {', '.join(d.get('photoPeople') or []) or '-'}")
        if len(d.get("sources") or []) > 1:
            print(f"    sources: {', '.join(d['sources'])}")
    if out.get("split"):
        print(f"Split into a card per story: {', '.join(out['split'])}")
    if out.get("folded"):
        print(f"Joined a card already made ({len(out['folded'])}):")
        for f in out["folded"]:
            written = f" (written, then held: {f['hold'][:80]})" if f.get("hold") else \
                (" (written first)" if f.get("caption") else "")
            print(f"  {f['key']} @{f['author']} -> #{f['card']}: {str(f['reason'] or '')[:110]}{written}")
    print("Spend:", out.get("spend"), "calls", out.get("calls"), "total", out.get("spendTotal"))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("items", nargs="?", help="items JSON (list of RawItems or Firestore items export)")
    ap.add_argument("--also", action="append", default=[], help="more items to merge (same formats)")
    ap.add_argument("--export", metavar="PATH", help="read the live desk's items (read-only) into PATH and stop")
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--since", help="only items posted at or after this ISO time")
    ap.add_argument("--until", help="only items posted before this ISO time")
    ap.add_argument("--live", action="store_true", help="real Claude calls (needs ANTHROPIC_API_KEY)")
    ap.add_argument("--cap-usd", type=float, default=2.0)
    ap.add_argument("--step-min", type=int, default=30)
    ap.add_argument("--max-drafts", type=int, default=20, help="drafts per step")
    ap.add_argument("--json", metavar="PATH", help="also write the result as JSON")
    ap.add_argument("--cache", metavar="PATH", help="keep Claude answers here and reuse them on a rerun")
    a = ap.parse_args()
    if a.export:
        export(a.export, a.hours)
        return
    if not a.items:
        ap.error("give an items file, or --export PATH")
    if a.live and not os.environ.get("ANTHROPIC_API_KEY"):
        ap.error("--live needs ANTHROPIC_API_KEY in the environment")
    if a.cache:
        use_cache(a.cache)
    seen: dict[str, dict] = {}
    for path in [a.items, *a.also]:
        for it in load(path):
            seen.setdefault(str(it["key"]), it)
    items = list(seen.values())
    if a.since:
        items = [i for i in items if str(i["posted_at"]) >= a.since]
    if a.until:
        items = [i for i in items if str(i["posted_at"]) < a.until]
    if not items:
        sys.exit("no items in the window")
    out = report(replay(items, live=a.live, cap=a.cap_usd, step_min=a.step_min, max_drafts=a.max_drafts), a.live)
    show(out)
    if a.live:
        print(f"New API spend this run: ${PAID['usd']:.4f} over {PAID['calls']} calls ({PAID['hits']} answers from the cache)")
    if a.json:
        Path(a.json).write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    main()
