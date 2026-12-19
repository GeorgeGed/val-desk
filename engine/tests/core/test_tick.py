"""The tick: lock, pause, cap, lanes off, columns (unsorted, held, duplicate, update, lead), queued work."""
from __future__ import annotations

from datetime import timedelta

from desk import board
from desk import tick as tick_mod
from desk.drafts import get_draft, get_extras
from desk.ops import add_spend
from desk.store import ERRORS, ITEMS, STORIES, TICKS, acquire_lock
from desk.tick import run_tick
from desk.util import iso


def feed(desk):
    return board.get(desk, "/board/feed")["drafts"]


def lanes(desk):
    return {r["lane"]: r["note"] for r in board.get(desk, "/board/health")["lanes"]}


def test_lock_blocks_a_second_tick(desk, fake):
    assert acquire_lock(desk.store, "tick", "someone-else", 540, desk.now().timestamp())
    assert run_tick(desk)["busy"] is True
    assert fake.calls["collect_x"] == []
    out = run_tick(desk, desk.now() + timedelta(minutes=10))     # the 9-minute lock has expired
    assert "busy" not in out and out["ok"] is True
    assert run_tick(desk)["ok"] is True                          # released after the run


def test_paused_records_and_stops(desk, fake):
    board.post(desk, "/board/settings", {"paused": True})
    out = run_tick(desk)
    assert out["paused"] is True and fake.calls["collect_x"] == []
    row = desk.store.get(TICKS, str(out["minute"]))
    assert row["paused"] is True
    assert lanes(desk)["tick"].startswith("Paused")


def test_the_ticks_doc_says_which_step_took_the_time(desk, fake, monkeypatch):
    """18 Dec 2026: 83 of 492 ticks ran past 2 minutes (so the next tick was skipped) and the ticks doc had only
    the total. Each step of a second or more is now in stepMs."""
    import itertools
    from desk import tick as desk_tick
    clock = itertools.count(0, 3)                           # every monotonic() read is 3 s after the last
    monkeypatch.setattr(desk_tick.time, "monotonic", lambda: float(next(clock)))
    out = run_tick(desk)
    row = desk.store.get(TICKS, str(out["minute"]))
    assert set(row["stepMs"]) >= {"queue", "results", "intake", "clips", "photofetch"}
    assert all(isinstance(v, int) and v >= 1000 for v in row["stepMs"].values())


def test_happy_path_drafts_news(desk, fake):
    fake.x_items = [fake.item(1, "Fnatic sign Boaster"), fake.item(2, "Win a skin! giveaway inside")]
    out = run_tick(desk)
    assert out["full"] is True and out["fetched"] == 2 and out["fresh"] == 2 and out["skipped"] == 1
    assert out["triaged"] == 1 and out["drafted"] == 1
    rss_feeds = sum(1 for r in desk.sources if r["lane"] == "rss" and r.get("enabled", True))   # 6 on since round 2
    assert fake.calls["collect_x"][0]["full"] is True and fake.calls["collect_rss"] == [rss_feeds]
    [d] = feed(desk)
    assert d["column"] == "unsorted" and d["kind"] == "new" and d["score"] == 8 and d["category"] == "roster"
    assert d["caption"] == "NEW 🚨: Fnatic sign Boaster" and d["label"] == "OFFICIAL"
    assert d["sources"] == [{"who": "VALORANT", "lane": "x", "url": "https://x.com/VALORANT/status/1", "aggregator": False}]
    assert d["sourcePostedAt"] == "2026-12-13T11:58:00.000Z" and d["detectedAt"] == iso(desk.now())
    assert d["marketLine"].startswith("Predict roster moves") and d["marketUrl"].startswith("https://")
    assert desk.store.get(ITEMS, "x:1")["status"] == "drafted"
    assert desk.store.get(ITEMS, "x:2")["status"] == "skipped" and desk.store.get(ITEMS, "x:2")["reason"] == "giveaway post"
    story = desk.store.get(STORIES, str(d["storyId"]))
    assert story["eventKey"] == "roster_in|boaster|7" and story["draftId"] == d["id"]
    assert desk.store.get("cursors", "x")["cursors"] == {"since": iso(desk.now())}
    run_tick(desk, desk.now() + timedelta(minutes=2))
    assert len(feed(desk)) == 1 and fake.calls["collect_x"][1]["full"] is False
    assert fake.calls["collect_x"][1]["cursors"] == {"since": iso(desk.now())}


def test_held_duplicate_and_lead_columns(desk, fake):
    fake.x_items = [fake.item(1, "Fnatic sign Boaster"), fake.item(2, "Fnatic confirm Boaster signing"),
                    fake.item(3, "Leviatan sign kiNgg HOLD"), fake.item(4, "Small tweak to agent X"),
                    fake.item(5, "Pizza for the team")]
    fake.verdicts = {
        "x:3": {"subjects": [{"kind": "person", "name": "kiNgg", "handle": "kiNgg"}], "score": 75},
        "x:4": {"kind": "GAME_UPDATE", "category": "update", "score": 30,
                "subjects": [{"kind": "team", "name": "Riot"}]},
        "x:5": {"is_news": False, "reject_reason": "not esports news", "score": 5},
    }
    run_tick(desk)
    by_col = {}
    for d in feed(desk):
        by_col.setdefault(d["column"], []).append(d)
    assert len(by_col["unsorted"]) == 1 and len(by_col["held"]) == 1
    assert by_col["held"][0]["holdReason"] == "No flag for this player"
    # Round 2: the same story again makes no card; its post joins the card's sources.
    assert "duplicate" not in by_col
    original = by_col["unsorted"][0]
    dup = desk.store.get(ITEMS, "x:2")
    assert dup["status"] == "duplicate" and dup["draftId"] == original["id"]
    assert dup["reason"].startswith(f"Same story as #{original['id']}")
    [lead] = by_col["skipped"]
    assert lead["holdReason"].startswith("Lead only: scored 30 of 100, under the drafting bar of 40.")
    assert lead["caption"] == "Small tweak to agent X"
    assert desk.store.get(ITEMS, "x:5")["status"] == "rejected"
    assert len(fake.calls["write_draft"]) == 2        # the duplicate and the lead cost no drafting call


def test_confirmation_after_a_report_is_an_update(desk, fake, clock):
    fake.x_items = [fake.item(1, "Sources: Fnatic to sign Boaster")]
    fake.verdicts = {"x:1": {"certainty": "reported"}}
    run_tick(desk)
    clock.advance(hours=7)
    fake.x_items = [fake.item(2, "Fnatic sign Boaster", posted_at=iso(clock()))]
    run_tick(desk)
    news = sorted(feed(desk), key=lambda d: d["id"])
    assert [d["column"] for d in news] == ["unsorted", "unsorted"]
    assert [d["kind"] for d in news] == ["new", "update"]
    assert news[0]["storyId"] != news[1]["storyId"]
    assert desk.store.get(STORIES, str(news[1]["storyId"]))["eventKey"] == "roster_in|boaster|7|c"


def test_missing_keys_turn_lanes_off(desk, fake):
    desk.env["TWITTERAPI_KEY"] = ""
    desk.env["ANTHROPIC_API_KEY"] = ""
    out = run_tick(desk)
    assert out["ok"] is True and fake.calls["collect_x"] == [] and fake.calls["triage"] == []
    notes = lanes(desk)
    assert notes["x_full"] == "Off: X_BEARER_TOKEN is not set."      # with neither key, the X API's is named
    assert notes["triage"] == "Off: ANTHROPIC_API_KEY is not set."
    assert notes["key_twitterapi_key"].startswith("Off")


def test_spend_cap_stops_claude(desk, fake):
    add_spend(desk, [{"purpose": "draft", "usd": 10.5, "n": 3}], desk.now())
    fake.x_items = [fake.item(1, "Fnatic sign Boaster")]
    out = run_tick(desk)
    assert fake.calls["triage"] == [] and fake.calls["write_draft"] == [] and out["drafted"] == 0
    assert desk.store.get(ITEMS, "x:1")["status"] == "pending"
    assert lanes(desk)["triage"].startswith("Spend cap reached")
    board.post(desk, "/board/settings", {"capUsd": 50})
    run_tick(desk, desk.now() + timedelta(minutes=2))
    assert len(feed(desk)) == 1


def test_spend_cap_mid_tick(desk, fake):
    fake.usd = 6.0
    fake.x_items = [fake.item(i, f"Team {i} sign player {i}") for i in range(1, 4)]
    fake.verdicts = {f"x:{i}": {"subjects": [{"kind": "person", "name": f"p{i}", "handle": f"p{i}"}]} for i in range(1, 4)}
    out = run_tick(desk)
    assert out["drafted"] == 1 and len(fake.calls["write_draft"]) == 1
    assert abs(out["spentToday"] - 12.0) < 0.01


def test_max_drafts_per_tick(desk, fake):
    board.post(desk, "/board/settings", {"maxDraftsPerTick": 2})
    fake.x_items = [fake.item(i, f"Team {i} sign player {i}") for i in range(1, 6)]
    fake.verdicts = {f"x:{i}": {"subjects": [{"kind": "person", "name": f"p{i}", "handle": f"p{i}"}], "score": 60 + i}
                     for i in range(1, 6)}
    out = run_tick(desk)
    assert out["drafted"] == 2
    assert {d["caption"] for d in feed(desk)} == {"NEW 🚨: Team 5 sign player 5", "NEW 🚨: Team 4 sign player 4"}
    run_tick(desk, desk.now() + timedelta(minutes=2))
    assert len(feed(desk)) == 4


def test_queued_compose_text_and_tweet(desk, fake):
    board.post(desk, "/board/compose", {"text": "Sentinels bench zekken, per two sources"})
    board.post(desk, "/board/compose", {"text": "Say it is official https://x.com/Sentinels/status/555"})
    out = run_tick(desk)
    assert out["queue"] == 2
    composed = sorted(feed(desk), key=lambda d: d["id"])
    assert len(composed) == 2
    for d in composed:
        assert any(s["lane"] == "manual" for s in d["sources"])
        assert d["createdAt"] == iso(desk.now())
    plain, tweet = composed
    assert plain["sources"] == [{"who": "George", "lane": "manual", "url": "", "aggregator": False}]
    assert fake.calls["fetch_tweet"] == ["https://x.com/Sentinels/status/555"]
    assert tweet["sources"][0] == {"who": "Sentinels", "lane": "x", "url": "https://x.com/Sentinels/status/555",
                                   "aggregator": False}
    assert tweet["caption"] == "NEW 🚨: Sentinels part ways with zekken [Say it is official]"


def test_compose_failure_lands_in_held(desk, fake):
    fake.fail = {"write_draft"}
    board.post(desk, "/board/compose", {"text": "Sentinels bench zekken, per two sources"})
    run_tick(desk)
    [d] = feed(desk)
    assert d["column"] == "held" and d["holdReason"].startswith("Could not write this post")
    assert "sk-ant-test-key-123456" not in d["holdReason"]
    assert d["sources"] == [{"who": "George", "lane": "manual", "url": "", "aggregator": False}]


def test_redraw_and_alts_from_the_queue(desk, fake):
    fake.x_items = [fake.item(1, "Fnatic sign Boaster")]
    run_tick(desk)
    [d] = feed(desk)
    board.post(desk, f"/board/draft/{d['id']}", {"action": "redraw", "note": "mention the buyout"})
    board.post(desk, f"/board/draft/{d['id']}", {"action": "alts"})
    run_tick(desk, desk.now() + timedelta(minutes=2))
    [after] = feed(desk)
    assert after["id"] == d["id"] and after["storyId"] == d["storyId"] and after["rev"] == 2
    assert after["caption"] == "NEW 🚨: Fnatic sign Boaster [mention the buyout]" and after["kind"] == "edit"
    assert after["captionAlts"] == ["Alt caption one", "Alt caption two"]
    assert fake.calls["write_draft"][-1]["previous"]["caption"] == d["caption"]
    stored = get_draft(desk, d["id"])
    assert stored["pending"]["redraw"] is False and stored["pending"]["alts"] is False
    assert get_extras(desk, d["id"])["copy"]["caption"] == after["caption"]


def test_redraw_moves_a_fixed_held_draft_back(desk, fake, monkeypatch):
    import news.draft
    fake.x_items = [fake.item(1, "Leviatan sign kiNgg HOLD")]
    run_tick(desk)
    [d] = feed(desk)
    assert d["column"] == "held"

    def fixed(*a, **kw):
        copy, spend, errs = fake.write_draft(*a, **kw)
        return {**copy, "hold_reason": ""}, spend, errs

    monkeypatch.setattr(news.draft, "write_draft", fixed)
    board.post(desk, f"/board/draft/{d['id']}", {"action": "redraw"})
    run_tick(desk, desk.now() + timedelta(minutes=2))
    [after] = feed(desk)
    assert after["column"] == "unsorted" and after["holdReason"] == ""


def test_failed_drafts_land_in_held_after_three_tries(desk, fake, clock):
    fake.fail = {"write_draft"}
    fake.x_items = [fake.item(1, "Fnatic sign Boaster")]
    for i in range(3):
        run_tick(desk, clock() + timedelta(minutes=2 * i))
    [d] = feed(desk)
    assert d["column"] == "held" and d["holdReason"].startswith("Could not write this post after 3 tries")
    errors = desk.store.query(ERRORS)
    assert errors and all("sk-ant-test-key-123456" not in e["error"] for e in errors)


def test_a_failing_lane_never_stops_the_tick(desk, fake):
    fake.fail = {"collect_x"}
    board.post(desk, "/board/compose", {"text": "Sentinels bench zekken, per two sources"})
    out = run_tick(desk)
    assert out["ok"] is True and out["queue"] == 1 and len(feed(desk)) == 1
    assert lanes(desk)["x_full"].startswith("Failed")
    assert any(e["source"] == "x_full" for e in board.get(desk, "/board/health")["errors"])


def test_unbuilt_news_port_is_recorded_not_fatal(env, clock, monkeypatch):
    """With placeholder news functions (NotImplementedError) every lane records 'not built yet' and the tick ends."""
    import news.draft, news.eventkey, news.photos, news.prefilter, news.roster, news.rss, news.triage, news.x
    import news.lptransfers, news.reddit, news.riotnews, news.vlrforum
    from desk.context import Desk

    def unbuilt(*a, **kw):
        raise NotImplementedError("news module not built yet")

    for mod, names in ((news.x, ("collect_x", "fetch_tweet", "account_posts")), (news.rss, ("collect_rss",)),
                       (news.vlrforum, ("collect_vlrforum",)), (news.reddit, ("collect_reddit",)),
                       (news.riotnews, ("collect_riot",)), (news.lptransfers, ("collect_lptransfers",)),
                       (news.prefilter, ("prefilter",)), (news.triage, ("triage_items",)),
                       (news.draft, ("write_draft", "write_alts")), (news.roster, ("build_roster_index",)),
                       (news.eventkey, ("dedupe_keys", "event_key", "is_follow_up")),
                       (news.photos, ("pick_photos", "search_player_photos", "photo_by_id"))):
        for name in names:
            monkeypatch.setattr(mod, name, unbuilt)
    d = Desk.memory(env=env, clock=clock)
    board.post(d, "/board/compose", {"text": "Sentinels bench zekken, per two sources"})
    out = run_tick(d)
    assert out["ok"] is True
    assert any("not built yet" in e["error"] for e in board.get(d, "/board/health")["errors"])
    [held] = board.get(d, "/board/feed")["drafts"]
    assert held["column"] == "held"


def test_old_pending_items_expire_and_ready_items_become_leads(desk, fake, clock):
    desk.store.set(ITEMS, "x:9", {"key": "x:9", "status": "pending", "detectedAt": iso(clock() - timedelta(hours=7)),
                                  "item": fake.item(9, "old")})
    desk.store.set(ITEMS, "x:8", {"key": "x:8", "status": "ready", "detectedAt": iso(clock() - timedelta(hours=13)),
                                  "item": fake.item(8, "stale news"), "verdict": {"score": 90, "category": "roster"}})
    run_tick(desk)
    assert desk.store.get(ITEMS, "x:9")["status"] == "expired"
    assert desk.store.get(ITEMS, "x:8")["status"] == "lead"
    [lead] = feed(desk)
    assert lead["column"] == "skipped" and lead["holdReason"].startswith("Not drafted within 12 hours")


def test_prune_runs_hourly(desk, fake, clock):
    desk.store.set(TICKS, "1", {"minute": 1, "at": "2020-01-01T00:00:00.000Z"})
    desk.store.set(ERRORS, "old", {"source": "x", "error": "e", "at": "2020-01-01T00:00:00.000Z"})
    run_tick(desk)
    assert desk.store.get(TICKS, "1") is None and desk.store.get(ERRORS, "old") is None


def test_a_different_club_is_a_new_story(desk, fake):
    fake.x_items = [fake.item(1, "Fnatic sign Boaster"), fake.item(2, "Fnatic Academy sign Boaster")]
    boaster = {"kind": "person", "name": "Boaster", "handle": "Boaster"}
    fake.verdicts = {"x:1": {"subjects": [boaster, {"kind": "team", "name": "Fnatic"}]},
                     "x:2": {"subjects": [boaster, {"kind": "team", "name": "Fnatic Academy"}]}}
    fake.copies = {"x:1": {"event": {"action": "signs", "team": "Fnatic"}},
                   "x:2": {"event": {"action": "signs", "team": "Fnatic Academy"}}}
    run_tick(desk)
    news = sorted(feed(desk), key=lambda d: d["id"])
    assert [d["column"] for d in news] == ["unsorted", "unsorted"]
    keys = [desk.store.get(STORIES, str(d["storyId"]))["eventKey"] for d in news]
    assert keys == ["roster_in|boaster|7", "roster_in|boaster|7|t:fnatic academy"]
    assert desk.store.get(STORIES, str(news[0]["storyId"]))["team"] == "Fnatic"


def test_the_copys_own_dedupe_keys_decide(desk, fake):
    fake.x_items = [fake.item(1, "Fnatic sign Boaster"), fake.item(2, "Boaster joins Fnatic")]
    fake.verdicts = {"x:2": {"subjects": [{"kind": "team", "name": "Fnatic"}]}}
    fake.copies = {"x:1": {"event_key": "roster_in|boaster|99", "dedupe_keys": ["roster_in|boaster|99"]},
                   "x:2": {"dedupe_keys": ["roster_in|boaster|99", "roster_in|boaster|98"]}}
    run_tick(desk)
    [card] = feed(desk)
    dup = desk.store.get(ITEMS, "x:2")
    assert dup["status"] == "duplicate" and dup["reason"].startswith(f"Same story as #{card['id']}")
    assert dup["foldedCaption"].startswith("NEW 🚨: Boaster joins Fnatic")     # the copy written, kept on the item
    assert len(fake.calls["write_draft"]) == 2         # the verdict alone did not match; the copy did


def test_drafting_gets_the_clock_handles_and_item_key(desk, fake):
    fake.x_items = [fake.item(1, "Fnatic sign Boaster")]
    run_tick(desk)
    call = fake.calls["write_draft"][0]
    assert call["now"] == desk.now() and "VALORANT" in call["known_handles"]
    assert fake.calls["pick_photos"][0]["item_key"] == "x:1"


def test_credits_link_the_post_the_story_belongs_to(desk, fake):
    fake.x_items = [fake.item(1, "Per @ElBarcoTH, Fnatic sign Boaster", author="ValoUpdates",
                              source_key="x:ValoUpdates")]
    fake.copies = {"x:1": {"credits": ["ElBarcoTH", "valohabercisi"],
                           "source_url": "https://x.com/ElBarcoTH/status/42",
                           "market_line": "Boaster to Fnatic? polymarket.com/event/boaster",
                           "market_url": "https://polymarket.com/event/boaster"}}
    run_tick(desk)
    [d] = feed(desk)
    assert d["sources"] == [
        {"who": "ValoUpdates", "lane": "x", "url": "https://x.com/ValoUpdates/status/1", "aggregator": True},
        {"who": "ElBarcoTH", "lane": "x", "url": "https://x.com/ElBarcoTH/status/42", "aggregator": False},
        {"who": "valohabercisi", "lane": "x", "url": "https://x.com/valohabercisi", "aggregator": False}]
    assert d["marketLine"] == "Boaster to Fnatic? polymarket.com/event/boaster"
    assert d["marketUrl"] == "https://polymarket.com/event/boaster"


def test_redrawing_a_lead_moves_it_to_unsorted(desk, fake):
    fake.x_items = [fake.item(4, "Small tweak to agent X")]
    fake.verdicts = {"x:4": {"kind": "GAME_UPDATE", "category": "update", "score": 30}}
    run_tick(desk)
    [lead] = feed(desk)
    assert lead["column"] == "skipped"
    board.post(desk, f"/board/draft/{lead['id']}", {"action": "redraw"})
    run_tick(desk, desk.now() + timedelta(minutes=2))
    [after] = feed(desk)
    assert after["column"] == "unsorted" and after["caption"] == "NEW 🚨: Small tweak to agent X"
    assert fake.calls["write_draft"][-1]["previous"] is None        # a lead was never written: draft it fresh


def test_a_lead_says_its_real_score_and_the_bar(desk, fake):
    # 18 Dec, #495: "scored 4/10, under the drafting bar of 4/10" was 35 against 40, both rounded for the board
    fake.x_items = [fake.item(4, "Small tweak to agent X")]
    fake.verdicts = {"x:4": {"kind": "GAME_UPDATE", "category": "update", "score": 35}}
    run_tick(desk)
    [lead] = feed(desk)
    assert lead["holdReason"].startswith("Lead only: scored 35 of 100, under the drafting bar of 40. ")


def test_the_x_sweep_gets_the_tick_s_time(desk, fake, monkeypatch):
    # 18 Dec: the sweep ran up to 100 s after its settle, whatever the tick had left; it now ends X_SWEEP_END_S into
    # the tick, and gets X_SWEEP_MIN_S after slow earlier steps
    run_tick(desk)
    budget = fake.calls["collect_x"][-1]["budget_s"]
    assert tick_mod.X_SWEEP_END_S - 5 < budget <= tick_mod.X_SWEEP_END_S
    monkeypatch.setattr(tick_mod, "X_SWEEP_END_S", 10.0)    # as if the steps before it had taken 80 s
    run_tick(desk, now=desk.now() + timedelta(minutes=10))
    assert fake.calls["collect_x"][-1]["budget_s"] == tick_mod.X_SWEEP_MIN_S


def test_error_rows_are_capped_per_tick(desk, fake, monkeypatch):
    import news.x

    def noisy(api_key, sources, *, full, now, cursors, **kw):
        return {"items": [], "stats": [], "spend": [], "cursors": {},
                "errors": [{"source": f"x:s{i}", "error": "429 Too Many Requests"} for i in range(55)]}

    monkeypatch.setattr(news.x, "collect_x", noisy)
    out = run_tick(desk)
    assert out["errors"] == 55
    rows = desk.store.query(ERRORS)
    assert len(rows) == 41 and any(r["error"] == "and 15 more errors this tick" for r in rows)


def test_backfill_tick_is_a_full_sweep_reading_back(desk, fake, clock):
    from desk.tick import run_tick
    clock.advance(minutes=3)                     # an odd minute: a normal tick would be a fast sweep
    out = run_tick(desk, backfill_s=18 * 3600)
    call = fake.calls["collect_x"][-1]
    assert call["full"] is True and call["lookback_s"] == 18 * 3600
    assert out["full"] is True and out["backfillH"] == 18.0
    run_tick(desk, backfill_s=99 * 3600)
    assert fake.calls["collect_x"][-1]["lookback_s"] == 24 * 3600       # capped at a day
