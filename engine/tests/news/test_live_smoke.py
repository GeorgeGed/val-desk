"""Live smoke test against the real services. Skipped unless LIVE=1.

Runs: the fast X sweep limited to 3 sources, the VLR.gg RSS feed, a Flickr photo search for a rostered
player (plus one photo_by_id to check the getSizes/getInfo field names), and one haiku triage call on 2
real items. Keys come from TWITTERAPI_KEY, FLICKR_KEY and ANTHROPIC_API_KEY (tests may read the
environment; the news modules never do). Only counts, one title and the photo count are printed."""
from __future__ import annotations

import os
from datetime import datetime, timezone

import pytest

from news import photos, rss, triage, x

pytestmark = pytest.mark.skipif(os.environ.get("LIVE") != "1", reason="live smoke test: set LIVE=1")

FAST_THREE = ["RocketBullets", "ValorINTEL", "Sheep_VALORANT"]
PLAYER = "Boaster"


def _keys():
    keys = {k: os.environ.get(k, "") for k in ("TWITTERAPI_KEY", "FLICKR_KEY", "ANTHROPIC_API_KEY")}
    missing = [k for k, v in keys.items() if not v]
    if missing:
        pytest.fail("missing env: " + ", ".join(missing))
    return keys


def _no_secret(rows, keys):
    for r in rows:
        for v in keys.values():
            assert v not in str(r), "a key leaked into an error or spend row"


def test_live_smoke(seed_sources, seed_idx):
    keys = _keys()
    now = datetime.now(timezone.utc)
    recs = [{**r, "key": r["id"], "kind": r["lane"], "on": bool(r.get("enabled", True))} for r in seed_sources]

    three = [r for r in recs if r["kind"] == "x" and r["handle"] in FAST_THREE]
    assert len(three) == 3
    xr = x.collect_x(keys["TWITTERAPI_KEY"], three, full=False, now=now, cursors={}, settle_s=0)
    _no_secret(xr["errors"] + xr["spend"], keys)
    print(f"\nX fast (3 sources): items={len(xr['items'])} errors={len(xr['errors'])} "
          f"spend=${sum(s['usd'] for s in xr['spend']):.5f} ok={[s['ok'] for s in xr['stats']]}")
    assert not xr["errors"], xr["errors"]
    assert all(s["ok"] for s in xr["stats"])

    vlr = [r for r in recs if r["key"] == "rss:vlr"]
    rr = rss.collect_rss(vlr, now=now, cursors={})
    _no_secret(rr["errors"], keys)
    print(f"RSS VLR.gg: items={len(rr['items'])} errors={len(rr['errors'])}")
    assert not rr["errors"], rr["errors"]
    assert rr["items"], "VLR.gg returned no items"
    first = rr["items"][0]
    assert first["posted_at"], "the VLR date did not parse"
    print(f"example item: {first.get('title')!r} at {first['posted_at']}")

    found, spend, errors = photos.search_player_photos(keys["FLICKR_KEY"], PLAYER, seed_idx, now=now)
    _no_secret(errors + spend, keys)
    print(f"Flickr {PLAYER}: photos={len(found)} calls={sum(s['n'] for s in spend)} errors={len(errors)}")
    assert not errors, errors
    assert found, f"no Riot photo of {PLAYER} passed the identity rule"
    top = found[0]
    assert top["url"].startswith("https://live.staticflickr.com/") and top["thumb"]
    one, _spend, perrors = photos.photo_by_id(keys["FLICKR_KEY"], top["flickr_id"])
    _no_secret(perrors, keys)
    assert one is not None and not perrors, perrors
    print(f"photo_by_id {top['flickr_id']}: owner_ok={one['owner'] == top['owner']} "
          f"taken_ok={one['taken_at'][:10] == top['taken_at'][:10]} shoot={one['shoot']} size={one['w']}x{one['h']}")
    assert one["owner"] == top["owner"] and one["taken_at"][:10] == top["taken_at"][:10]

    items = (xr["items"] + rr["items"])[:2]
    assert len(items) == 2
    by_key = {r["key"]: r for r in recs}
    cfg = {"triage_model": "claude-haiku-5-5", "draft_min_score": 55, "cap_usd": 1.0, "spent_today": 0.0}
    verdicts, tspend, terrors = triage.triage_items(keys["ANTHROPIC_API_KEY"], items, idx=seed_idx, cfg=cfg,
                                                    sources=by_key)
    _no_secret(terrors + tspend, keys)
    print(f"triage (haiku) on 2 items: verdicts={len(verdicts)} errors={len(terrors)} "
          f"spend=${sum(s['usd'] for s in tspend):.5f} "
          + "; ".join(f"{v['key'][:14]} news={v['is_news']} kind={v['kind']} score={v['score']}" for v in verdicts))
    assert not terrors, terrors
    assert len(verdicts) == 2
