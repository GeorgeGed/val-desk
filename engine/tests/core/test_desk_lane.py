"""Round 2, desk lane (docs/lanes/desk.md): openers, freshness, one card per story, the same story once."""
from __future__ import annotations

from datetime import timedelta

from desk import board
from desk.drafts import get_draft, get_extras, set_extras
from desk.store import DRAFTS
from desk.util import iso
from tests.core.conftest import make_draft


# ── contract 1: the opener ────────────────────────────────────────────────────
def test_admin_openers_rewrites_sources_to_new_and_nothing_else(desk):
    reported = "SOURCES 🚨: Rex Regum Qeon 🇮🇩 have reportedly appointed pho 🇺🇸 as assistant coach.\n\n[@RocketBullets]"
    a = make_draft(desk, lane="news", caption=reported,
                   captionAlts=["SOURCES 🚨: pho 🇺🇸 is reportedly RRQ's new assistant coach.\n\n[@RocketBullets]"])
    set_extras(desk, a["id"], {"copy": {"caption": reported, "caption_alts": [],
                                        "event": {"opener": "SOURCES 🚨:", "certainty": "reported"}}})
    fine = make_draft(desk, lane="news", caption="NEW 🚨: FNATIC 🇬🇧 sign Boaster 🇬🇧.")
    lead = make_draft(desk, lane="news", via="lead", column="skipped", caption="SOURCES 🚨: someone else's post")
    set_extras(desk, lead["id"], {"copy": None})
    quote = make_draft(desk, lane="quote", category="quote", caption="SOURCES 🚨: a quote card's words stay")

    dry = board.post(desk, "/board/admin/openers", {"dryRun": True})
    assert dry == {"ok": True, "checked": 3, "changed": [a["id"]], "dryRun": True, "days": 30}
    assert get_draft(desk, a["id"])["caption"] == reported

    out = board.post(desk, "/board/admin/openers", {})
    assert out["changed"] == [a["id"]] and out["dryRun"] is False
    doc = get_draft(desk, a["id"])
    assert doc["caption"] == ("NEW 🚨: Rex Regum Qeon 🇮🇩 have reportedly appointed pho 🇺🇸 as assistant coach."
                              "\n\n[@RocketBullets]")
    assert doc["captionAlts"] == ["NEW 🚨: pho 🇺🇸 is reportedly RRQ's new assistant coach.\n\n[@RocketBullets]"]
    assert doc["rev"] == 2 and doc["edited"] is False
    copy = get_extras(desk, a["id"])["copy"]
    assert copy["caption"] == doc["caption"] and copy["event"]["opener"] == "NEW 🚨:"
    assert copy["event"]["certainty"] == "reported"
    assert get_draft(desk, fine["id"])["caption"] == "NEW 🚨: FNATIC 🇬🇧 sign Boaster 🇬🇧."
    assert get_draft(desk, lead["id"])["caption"] == "SOURCES 🚨: someone else's post"
    assert get_draft(desk, quote["id"])["caption"] == "SOURCES 🚨: a quote card's words stay"
    # Run twice: nothing left to change.
    assert board.post(desk, "/board/admin/openers", {})["changed"] == []


def test_admin_openers_looks_back_the_days_asked(desk, clock):
    old = make_draft(desk, lane="news", caption="SOURCES 🚨: an old story.")
    set_extras(desk, old["id"], {"copy": {"caption": "SOURCES 🚨: an old story."}})
    clock.advance(days=5)
    assert board.post(desk, "/board/admin/openers", {"days": 3, "dryRun": True})["changed"] == []
    assert board.post(desk, "/board/admin/openers", {"days": 7, "dryRun": True})["changed"] == [old["id"]]
    assert board.post(desk, "/board/admin/openers", {"days": 999, "dryRun": True})["days"] == 60
    assert "error" in board.post(desk, "/board/admin/nothing", {})
    assert desk.store.query(DRAFTS, [("createdAt", "<", iso(clock() - timedelta(days=4)))])


# ── freshness: newsMaxAgeHours (default 12) and contract 2 (24 h) ─────────────
def _items(desk):
    from desk.store import ITEMS
    return {r["_id"]: r for r in desk.store.query(ITEMS, [])}


def test_the_intake_cutoff_is_the_news_max_age_setting(desk, fake, clock, monkeypatch):
    seen = []
    real = fake.prefilter

    def spy(item, *, now, blocked, source, max_age_hours=24.0):
        seen.append(max_age_hours)
        return real(item, now=now, blocked=blocked, source=source, max_age_hours=max_age_hours)

    import news.prefilter
    from desk.tick import run_tick
    monkeypatch.setattr(news.prefilter, "prefilter", spy)
    fake.x_items = [fake.item(1, "Fnatic sign Boaster")]
    run_tick(desk)
    assert seen == [12.0]
    assert "error" not in board.post(desk, "/board/settings", {"newsMaxAgeHours": 6})
    fake.x_items = [fake.item(2, "Fnatic sign Chronicle")]
    clock.advance(minutes=10)
    run_tick(desk)
    assert seen[-1] == 6.0
    assert "error" in board.post(desk, "/board/settings", {"newsMaxAgeHours": 0})
    assert "error" in board.post(desk, "/board/settings", {"newsMaxAgeHours": 49})


def test_a_post_older_than_the_setting_is_never_judged_or_written(desk, fake, clock):
    from desk.tick import run_tick
    old = iso(clock() - timedelta(hours=13))
    fake.x_items = [fake.item(1, "Fnatic sign Boaster", posted_at=old), fake.item(2, "Fnatic sign Chronicle")]
    s = run_tick(desk)
    items = _items(desk)
    assert (items["x:1"]["status"], items["x:1"]["reason"]) == ("skipped", "stale: 13h old")
    assert fake.calls["triage"] == [["x:2"]] and [c["key"] for c in fake.calls["write_draft"]] == ["x:2"]
    assert s["drafted"] == 1


def test_a_story_judged_in_time_but_not_written_in_time_becomes_a_lead(desk, fake, clock):
    from desk.tick import run_tick
    assert "error" not in board.post(desk, "/board/settings", {"maxDraftsPerTick": 0})
    fake.x_items = [fake.item(1, "Fnatic sign Boaster", posted_at=iso(clock() - timedelta(hours=1)))]
    run_tick(desk)
    assert _items(desk)["x:1"]["status"] == "ready"
    fake.x_items = []
    clock.advance(hours=11, minutes=30)
    board.post(desk, "/board/settings", {"maxDraftsPerTick": 5})
    run_tick(desk)
    item = _items(desk)["x:1"]
    assert item["status"] == "lead" and fake.calls["write_draft"] == []
    lead = get_draft(desk, item["draftId"])
    assert lead["column"] == "skipped"
    assert lead["holdReason"] == ("Older than 12 h: the post is from 13 Dec 11:00 UTC. "
                                  "Restore it and ask for a redraw to write it.")


def test_unsorted_news_older_than_24_h_moves_to_skipped_with_a_reason(desk, fake, clock):
    from desk.tick import run_tick
    old = make_draft(desk, lane="news", sourcePostedAt=iso(clock() - timedelta(hours=25)))
    fresh = make_draft(desk, lane="news", sourcePostedAt=iso(clock() - timedelta(hours=23)))
    no_post_time = make_draft(desk, lane="news")                 # falls back to createdAt (now)
    kept = make_draft(desk, lane="news", sourcePostedAt=iso(clock() - timedelta(hours=30)), edited=True)
    moved = make_draft(desk, lane="news", sourcePostedAt=iso(clock() - timedelta(hours=30)), moved=True)
    result = make_draft(desk, lane="results", category="result", sourcePostedAt=iso(clock() - timedelta(hours=30)))
    run_tick(desk)
    doc = get_draft(desk, old["id"])
    assert doc["column"] == "skipped" and doc["skipReason"] == "Older than 24 h: the post is from 12 Dec 11:00 UTC."
    assert doc["skipReason"].startswith("Older than 24 h")             # the contract's prefix
    feed = {d["id"]: d for d in board.get(desk, "/board/feed", {"days": "3"})["drafts"]}
    assert feed[old["id"]]["skipReason"].startswith("Older than 24 h")
    assert "skipReason" not in feed[fresh["id"]]                       # lean feed: empty fields dropped
    for d in (fresh, no_post_time, kept, moved, result):
        assert get_draft(desk, d["id"])["column"] == "unsorted", d["id"]
    # The sweep runs every 30 minutes, not every 2-minute tick; a draft created without a post time ages by createdAt.
    clock.advance(hours=23, minutes=50)
    run_tick(desk)                                  # sweeps: 23 h 50 old
    assert get_draft(desk, no_post_time["id"])["column"] == "unsorted"
    clock.advance(minutes=20)
    run_tick(desk)                                  # 24 h 10 old, but the last sweep was 20 minutes ago
    assert get_draft(desk, no_post_time["id"])["column"] == "unsorted"
    clock.advance(minutes=15)
    run_tick(desk)
    assert get_draft(desk, no_post_time["id"])["column"] == "skipped"
    assert get_draft(desk, no_post_time["id"])["skipReason"].startswith("Older than 24 h")
