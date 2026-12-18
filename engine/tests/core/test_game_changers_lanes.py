"""Game Changers is out of every lane (George, 14 and 18 Dec 2026: "we dont need game changers"): the tick skips the
posts that name it and never drafts one judged before the rule, and the Results and Stats lanes never cover a Game
Changers series, whatever George's tier1Events extras say."""
from __future__ import annotations

from desk import results
from desk.settings import save as save_settings
from desk.store import CURSORS, ITEMS
from desk.tick import run_tick
from desk.util import iso
from news.prefilter import GAME_CHANGERS_OUT

from .test_results import Pages, lane_drafts, page, rdesk, tick  # noqa: F401 - fixtures
from .test_stats import read_all, run_stats
from .test_tick import feed

GC_EVENT = "Game Changers 2026: Championship São Paulo"


def test_the_drafting_step_never_drafts_a_game_changers_story(desk, fake, clock):
    # The fakes here stand in for the prefilter and triage (tests/news/test_game_changers.py has the real ones), so
    # the post that names MIBR GC reaches the drafting step as news, as a post judged before 18 Dec's rule would.
    fake.x_items = [fake.item(1, "🚨 MIBR GC deve contar com bonzitt e Mizu, campeões mundiais pela KRÜ, na comissão "
                                 "técnica de 2027."),
                    fake.item(2, "FNATIC sign Boaster")]
    # judged and ready before the rule: the model called the team a GC side
    desk.store.set(ITEMS, "x:8", {"key": "x:8", "status": "ready", "detectedAt": iso(clock()),
                                  "item": fake.item(8, "MIBR set to sign Mizu as assistant coach for 2027"),
                                  "verdict": {"is_news": True, "score": 70, "category": "roster", "kind": "SIGNING",
                                              "subjects": [{"kind": "team", "name": "MIBR GC"}]}})
    run_tick(desk)
    gc, fnatic, ready = (desk.store.get(ITEMS, k) for k in ("x:1", "x:2", "x:8"))
    assert (gc["status"], gc["reason"]) == ("rejected", GAME_CHANGERS_OUT)
    assert (ready["status"], ready["reason"]) == ("rejected", GAME_CHANGERS_OUT)
    assert fnatic["status"] == "drafted"
    assert [d["sources"][0]["url"].rsplit("/", 1)[1] for d in feed(desk)] == ["2"]


def test_a_game_changers_event_is_never_covered():
    # tier1Events match anywhere in a name: "Champions" used to let the GC Championship in
    assert results.is_tier1(GC_EVENT, {"tier1Events": ["Champions"]}) is False
    assert results.is_tier1("Valorant Champions 2026", {"tier1Events": ["Champions"]}) is True
    for s in ({"tierFilter": True, "tier1Events": ["Champions"]},
              {"tierFilter": False, "tier1Events": ["Game Changers"]}):
        assert results.covered("Game Changers 2026: EMEA Cash Cup December", ["Xipto GC", "G2 Gozen"], s, None) == \
            (False, None)
        assert results.covered(GC_EVENT, ["Team Liquid Brazil", "KRÜ Blaze"], s, None) == (False, None)
    # a GC side at another event (a showmatch, an off-season cup)
    assert results.covered("Red Bull Home Ground 2026", ["MIBR GC", "Sentinels"], {"tierFilter": True}, None) == \
        (False, None)


def test_the_results_lane_reads_no_game_changers_series(rdesk):
    save_settings(rdesk.store, {"tier1Events": ["Champions"]})
    gc = Pages({"results": page("results").replace("Red Bull Home Ground 2026", GC_EVENT),
                "matches": page("matches").replace("Red Bull Home Ground 2026", GC_EVENT)})
    tick(rdesk, gc)
    tick(rdesk, gc)
    assert rdesk.store.query(results.RESULTS, []) == [] and lane_drafts(rdesk) == []
    st = rdesk.store.get(CURSORS, results.STATE) or {}
    assert not any(GC_EVENT in str(m.get("event")) for m in (st.get("listed") or {}).values())


def test_stats_never_count_a_game_changers_day(rdesk):
    read_all(rdesk)                                    # the same day makes one stats card (test_stats)
    for d in rdesk.store.query(results.RESULTS, []):
        rdesk.store.set(results.RESULTS, d["id"], {**d, "event": GC_EVENT})
    st = rdesk.store.get(CURSORS, results.STATE)
    for m in [*(st.get("listed") or {}).values(), *(st.get("open") or {}).values()]:
        m["event"] = GC_EVENT
    rdesk.store.set(CURSORS, results.STATE, st)
    run_stats(rdesk)
    assert lane_drafts(rdesk, "stats") == []
