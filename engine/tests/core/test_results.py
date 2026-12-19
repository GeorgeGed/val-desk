"""The Results lane (desk/results.py) and its vlr.gg reader (desk/vlr.py), on real pages from Red Bull Home
Ground 2026 saved on 13 Dec 2026 (tests/core/fixtures/vlr, trimmed and gzipped; the trim parses the same)."""
from __future__ import annotations

import copy
import gzip
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import news.photos
from desk import board, results, vlr
from desk.context import Desk
from desk.images import MemoryImages
from desk.liquipedia import Client as LpClient
from desk.store import CURSORS, DRAFTS, MemoryStore
from desk.tick import Tick

from .conftest import STAGE, choice

FIX = Path(__file__).parent / "fixtures" / "vlr"
SF_DONE = datetime(2026, 12, 13, 5, 30, tzinfo=timezone.utc)
SEN_G2 = "https://www.vlr.gg/799378/sentinels-vs-g2-esports-red-bull-home-ground-2026-sf"


def page(name: str) -> str:
    return gzip.decompress((FIX / f"{name}.html.gz").read_bytes()).decode()


class Pages:
    """vlr.gg from the fixtures; records every URL asked for."""

    def __init__(self, override: dict[str, str] | None = None) -> None:
        self.asked: list[str] = []
        self.override = override or {}

    def __call__(self, url: str, headers=None, timeout=None):  # noqa: ANN001, ANN204
        self.asked.append(url)
        name = vlr.match_id_of(url)
        name = f"m{name}" if name else ("results" if url.endswith("/matches/results") else "matches")
        if name in self.override:
            return SimpleNamespace(status_code=200, text=self.override[name])
        try:
            return SimpleNamespace(status_code=200, text=page(name))
        except FileNotFoundError:
            return SimpleNamespace(status_code=404, text="")


class Photos:
    def __init__(self) -> None:
        self.asked: list[str] = []
        self.n = 0

    def pick_photos(self, api_key, *, subjects, primary, second, uses, now, idx, max_searches=12, item_key=""):
        self.asked.append(primary)
        base = 5000 + self.n * 10
        self.n += 1
        return ({"slot1": choice(base + 1, primary), "slot2": choice(base + 2, primary),
                 "candidates": [choice(base + 3, primary), choice(base + 4, primary)], "notes": []}, [], [])


@pytest.fixture
def rdesk(env, clock, monkeypatch) -> Desk:
    photos = Photos()
    monkeypatch.setattr(news.photos, "pick_photos", photos.pick_photos)
    monkeypatch.setattr(news.photos, "STAGE_PHOTOS", [dict(p) for p in STAGE])
    monkeypatch.setattr(news.photos, "EVENT_PHOTOS", [])     # the tests own their stock list
    clock.t = SF_DONE
    d = Desk(MemoryStore(), MemoryImages(), env, clock=clock)
    d.test_photos = photos  # type: ignore[attr-defined]
    return d


def tick(desk: Desk, pages: Pages | None = None, lp: LpClient | None = None) -> tuple[Tick, str, Pages]:
    t = Tick(desk, desk.now())
    t.idx, _ = desk.roster_index()
    p = pages or Pages()
    note = results.run(t, fetcher=vlr.Fetcher(budget=8, get=p, sleep=lambda s: None),
                       lp=lp or LpClient(desk, key=""))
    return t, note, p


def lane_drafts(desk: Desk, lane: str = "results") -> list[dict]:
    return sorted([d for d in desk.store.query(DRAFTS, []) if d.get("lane") == lane], key=lambda d: d["id"])


# ── vlr.gg ────────────────────────────────────────────────────────────────────
def test_list_pages_read_gmt_times_scores_and_status():
    rows = {r["id"]: r for r in vlr.parse_list(page("results"))}
    sf = rows["799378"]
    assert sf["status"] == "completed" and sf["start"] == "2026-12-13T03:20:00Z"
    assert sf["event"] == "Red Bull Home Ground 2026" and sf["stage"] == "Main Event–Semifinals"
    assert [(t["name"], t["score"], t["cc"], t["winner"]) for t in sf["teams"]] == \
        [("Sentinels", 1, "us", False), ("G2 Esports", 2, "us", True)]
    assert rows["799375"]["start"] == "2026-12-12T22:00:00Z"
    gf = next(r for r in vlr.parse_list(page("matches")) if r["id"] == "799379")
    assert gf["status"] == "upcoming" and gf["start"] == "2026-12-14T01:00:00Z" and gf["stage"] == "Main Event–Grand Final"


def test_match_page_maps_ratings_and_eastern_time():
    m = vlr.parse_match(page("m799378"), "799378", SEN_G2)
    assert (m["status"], m["series"], m["winner"], m["bo"]) == ("final", [1, 2], 1, 3)
    assert m["start"] == "2026-12-13T03:20:00Z"          # data-utc-ts is US Eastern: 22:20 on the 12th
    assert (m["event"], m["eventId"], m["stage"]) == ("Red Bull Home Ground 2026", "3121", "Main Event: Semifinals")
    assert [(x["map"], x["scores"], x["winner"]) for x in m["maps"]] == \
        [("Bind", [13, 10], 0), ("Summit", [7, 13], 1), ("Lotus", [3, 13], 1)]
    top = {p["name"]: (p["rating"], p["team"], p["cc"]) for p in m["overall"]}
    assert top["leaf"] == (1.58, 1, "us") and top["keiko"] == (1.39, 0, "gb")
    bo1 = vlr.parse_match(page("m799376"), "799376", "")
    assert (bo1["bo"], bo1["series"], bo1["maps"][0]["map"], bo1["maps"][0]["scores"]) == (1, [1, 0], "Haven", [13, 4])


def test_map_over_is_valorants_rule_and_flags():
    assert vlr.map_over(13, 11) and vlr.map_over(14, 12) and vlr.map_over(3, 13)
    assert not vlr.map_over(13, 12) and not vlr.map_over(12, 10) and not vlr.map_over(None, 13)
    assert (vlr.flag_emoji("us"), vlr.flag_emoji("uk"), vlr.flag_emoji("eu"), vlr.flag_emoji("")) == ("🇺🇸", "🇬🇧", "", "")


def test_the_fetcher_keeps_its_budget_and_gap():
    slept: list[float] = []
    f = vlr.Fetcher(budget=2, get=Pages(), sleep=slept.append, gap_s=2.0)
    assert f.page("/matches") and f.page("/matches/results")
    assert f.page("/799378/x") is None and f.waiting == ["/799378/x"] and f.calls == 2 and f.errors == []
    assert slept and 0 < slept[0] <= 2.0
    bad = vlr.Fetcher(budget=1, get=lambda *a, **k: SimpleNamespace(status_code=503, text=""), sleep=lambda s: None)
    assert bad.page("/matches") is None and "HTTP 503" in bad.errors[0]["error"]


def test_no_test_reaches_vlr_without_a_fake():
    f = vlr.Fetcher(budget=3, sleep=lambda s: None)
    assert vlr.offline() and f.page("/matches") is None and f.calls == 0 and f.errors == []


# ── coverage and copy ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("event,ok", [
    ("Red Bull Home Ground 2026", True), ("VCT 2027: Pacific Kickoff", True), ("VCT 2026: Americas Stage 2", True),
    ("Valorant Champions 2026", True), ("VCT 2026: Masters London", True), ("Esports World Cup 2026", True),
    ("VCT 2027: Pacific Kickoff - Last Chance", False), ("VCT 2027: America Kickoff - LATAM Final", False),
    ("Game Changers 2026 Championship", False), ("Challengers 2026: NA ACE", False), ("Project Blender 2026", False),
])
def test_tier_one_events(event, ok):
    assert results.is_tier1(event, {}) is ok


def test_tier_two_needs_two_partner_teams_and_the_filter_off(rdesk):
    idx, _ = rdesk.roster_index()
    assert results.covered("Project Blender 2026", ["Team Liquid", "CGN Esports"], {"tierFilter": True}, idx) == (False, None)
    assert results.covered("Project Blender 2026", ["Team Liquid", "Gentle Mates"], {"tierFilter": False}, idx) == \
        (True, "Project Blender 2026")
    assert results.covered("Project Blender 2026", ["Team Liquid", "CGN Esports"], {"tierFilter": False}, idx)[0] is False
    assert results.covered("Gwangju Esports Series Asia 2026", ["Gen.G", "T1"], {"tierFilter": True,
                                                                               "tier1Events": ["gwangju"]}, idx) == (True, None)


def test_short_event_names():
    assert results.short_event("Red Bull Home Ground 2026") == "Red Bull Home Ground"
    assert results.short_event("Valorant Champions 2026") == "Champions"
    assert results.short_event("VCT 2026: Masters London") == "Masters London"
    assert results.short_event("VCT 2027: Pacific Kickoff") == "VCT Pacific Kickoff"
    assert results.trophy("Valorant Champions 2026") == " 🏆" and results.trophy("Red Bull Home Ground 2026") == ""


# ── the lane ──────────────────────────────────────────────────────────────────
def test_first_pass_catches_up_on_the_last_day_with_series_cards(rdesk):
    t, note, pages = tick(rdesk)
    drafts = lane_drafts(rdesk)
    assert [d["caption"] for d in drafts] == [                      # newest first, three a tick
        "NEW 🚨: G2 🇺🇸 take the series 2-1 against Sentinels 🇺🇸",
        "NEW 🚨: FNATIC 🇪🇺 take the series 2-0 against LOUD 🇧🇷",
        "NEW 🚨: G2 🇺🇸 take Haven 13-4 against ZETA DIVISION 🇯🇵",   # a best-of-one is its map
    ]
    # the 2nd card to come (round 3, contract 7): the SEA Qualifier final, Xipto 3-0 Sharper, both in the 2027 Kickoff field
    assert "3 new cards" in note and "2 finished, card to come" in note
    sf = drafts[0]
    assert (sf["lane"], sf["label"], sf["format"], sf["category"], sf["column"]) == \
        ("results", "RESULT", "card", "result", "unsorted")
    assert sf["sources"] == [{"who": "vlr.gg", "lane": "vlr", "url": SEN_G2, "aggregator": False}]
    assert sf["cards"]["1"] == {"kicker": "RED BULL HOME GROUND", "subject": "G2 ESPORTS", "verdict": "TAKE THE SERIES 2-1"}
    assert sf["cards"]["2"] is None
    # George's "G2" is the copy's only: the result, the subjects and the card keep the roster's "G2 Esports"
    assert sf["title"] == "G2 take the series 2-1 against Sentinels" and sf["result"]["winner"] == "G2 Esports"
    assert [s["name"] for s in sf["subjects"] if s["kind"] == "team"] == ["G2 Esports", "Sentinels"]
    # the winners' face first, from their own squad; the losers' second (keiko is new to Sentinels)
    assert sf["slotSubjects"] == {"1": "leaf", "2": "johnqt"}
    assert sf["photos"]["1"]["subject"] == "leaf" and sf["photos"]["2"]["subject"] == "johnqt"
    assert sf["photos"]["1"]["flickrId"] != sf["photos"]["2"]["flickrId"]
    assert "vlr.gg alone" in sf["resultNote"]
    assert drafts[1]["slotSubjects"] == {"1": "Cloud", "2": "DaviH"}   # marteen led FNATIC but has no FNATIC photos yet
    assert drafts[2]["cards"]["1"] == {"kicker": "RED BULL HOME GROUND", "subject": "G2 ESPORTS",
                                       "verdict": "TAKE HAVEN 13-4"}
    _, note2, _ = tick(rdesk)
    after = lane_drafts(rdesk)
    assert len(after) == 4 and after[3]["caption"] == "NEW 🚨: LOUD 🇧🇷 take Summit 13-9 against Envy 🇺🇸"
    _, note3, p3 = tick(rdesk)
    assert len(lane_drafts(rdesk)) == 4 and "0 new cards" in note3
    assert not any(vlr.match_id_of(u) for u in p3.asked)          # nothing left to read


def test_a_series_seen_live_gets_a_card_per_map_then_the_deciding_map(rdesk, monkeypatch, clock):
    clock.t = datetime(2026, 12, 13, 4, 20, tzinfo=timezone.utc)
    final = vlr.parse_match(page("m799378"), "799378", SEN_G2)
    live = copy.deepcopy(final)
    live.update({"status": "live", "series": [1, 1], "winner": None})
    live["maps"][2].update({"scores": [2, 5], "winner": None, "over": False})
    row = {"id": "799378", "slug": "x", "url": SEN_G2, "status": "live", "event": "Red Bull Home Ground 2026",
           "stage": "Main Event–Semifinals", "start": "2026-12-13T03:20:00Z", "day": "", "clock": "",
           "teams": [{"name": "Sentinels", "cc": "us", "score": 1, "winner": False},
                     {"name": "G2 Esports", "cc": "us", "score": 1, "winner": False}]}
    state = {"doc": live, "rows": [row]}
    monkeypatch.setattr(vlr, "parse_list", lambda html: [dict(r) for r in state["rows"]])
    monkeypatch.setattr(vlr, "parse_match", lambda html, mid, url: copy.deepcopy(state["doc"]))
    tick(rdesk)
    caps = [d["caption"] for d in lane_drafts(rdesk)]
    assert caps == ["NEW 🚨: Sentinels 🇺🇸 take Bind 13-10 against G2 🇺🇸",
                    "NEW 🚨: G2 🇺🇸 take Summit 13-7 against Sentinels 🇺🇸"]
    cards = [d["cards"]["1"] for d in lane_drafts(rdesk)]
    assert cards[0] == {"kicker": "MAP 1", "subject": "SENTINELS", "verdict": "TAKE BIND 13-10"}
    # nothing new while the list's map count stands still and the page was read moments ago
    clock.advance(minutes=2)
    _, _, p = tick(rdesk)
    assert not any(vlr.match_id_of(u) for u in p.asked)
    # the series ends: gone from /matches, final on its page
    clock.advance(minutes=30)
    state["rows"], state["doc"] = [], final
    tick(rdesk)
    caps = [d["caption"] for d in lane_drafts(rdesk)]
    assert caps[-1] == "NEW 🚨: G2 🇺🇸 take Lotus 13-3 against Sentinels 🇺🇸\n\nG2 take the series 2-1"
    assert len(caps) == 3
    tick(rdesk)
    assert len(lane_drafts(rdesk)) == 3


def test_the_grand_final_card(rdesk):
    final = vlr.parse_match(page("m799378"), "799378", SEN_G2)
    doc = {**final, "stage": "Main Event: Grand Final", "teams": [{**t, "cc": "us"} for t in final["teams"]]}
    idx, _ = rdesk.roster_index()
    assert results.series_copy(doc, idx) == \
        "NEW 🚨: G2 🇺🇸 win Red Bull Home Ground 🏆\n\nG2 take the grand final 2-1 against Sentinels 🇺🇸"
    assert results.series_card(doc, idx) == {"kicker": "RED BULL HOME GROUND", "subject": "G2 ESPORTS",
                                             "verdict": "WIN THE GRAND FINAL 2-1"}


class FakeLp:
    def __init__(self, rows):
        self.rows = rows
        self.calls = 0

    def available(self):
        return True, ""

    def finished(self, now):
        self.calls += 1
        return self.rows, ""


def lp_row(a: str, sa: int, b: str, sb: int) -> dict:
    return {"id": "x", "date": "", "tournament": "Red Bull Home Ground", "tier": "", "bestOf": 3, "finished": True,
            "teams": [{"name": a, "template": "", "score": sa}, {"name": b, "template": "", "score": sb}], "games": []}


def test_a_liquipedia_contradiction_holds_the_card_and_agreement_is_noted(rdesk):
    lp = FakeLp([lp_row("G2 Esports", 2, "Sentinels", 0), lp_row("LOUD", 0, "FNATIC", 2)])
    tick(rdesk, lp=lp)
    by = {d["result"]["vlrId"]: d for d in lane_drafts(rdesk)}
    assert lp.calls == 1                                            # one call a tick, whatever finished
    assert by["799378"]["column"] == "held" and "Liquipedia has the series 0-2" in by["799378"]["holdReason"]
    assert by["799377"]["column"] == "unsorted" and by["799377"]["resultNote"].startswith("Liquipedia agrees")
    assert by["799376"]["column"] == "unsorted" and "no row" in by["799376"]["resultNote"]   # silence ships


def test_the_liquipedia_client_budget_and_refusal(rdesk):
    calls: list[str] = []

    def get(url, headers=None, timeout=None):
        calls.append(headers["Authorization"])
        return SimpleNamespace(status_code=200, json=lambda: {"result": [{
            "match2id": "1", "date": "2026-12-13 03:20:00", "tournament": "Red Bull Home Ground", "bestof": 3,
            "finished": 1, "match2opponents": [{"name": "Sentinels", "score": 1}, {"name": "G2 Esports", "score": 2}],
            "match2games": [{"map": "Bind", "scores": [13, 10], "winner": 1}]}]})

    c = LpClient(rdesk, key="k-123", get=get, hourly_max=2)
    rows, note = c.finished(rdesk.now())
    assert note == "" and rows[0]["teams"][1] == {"name": "G2 Esports", "template": "", "score": 2}
    assert calls == ["Apikey k-123"]
    c.finished(rdesk.now())
    rows, note = c.finished(rdesk.now())
    assert rows is None and "2 calls this hour" in note and len(calls) == 2
    refused = LpClient(rdesk, key="k", get=lambda *a, **k: SimpleNamespace(status_code=403), hourly_max=9)
    assert refused.finished(rdesk.now())[0] is None and refused.available()[0] is False
    assert LpClient(rdesk, key="").available() == (False, "Liquipedia: no relay key (LP_RELAY_KEY), so results run on vlr.gg alone")


def test_off_in_settings(rdesk):
    assert "error" not in board.post(rdesk, "/board/settings", {"resultsOn": False})
    _, note, pages = tick(rdesk)
    assert note == "Off in settings (resultsOn)." and pages.asked == []


def test_the_board_queue_posts_a_result_and_a_bad_game(rdesk, clock):
    clock.t = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)   # long after: only the board can ask now
    assert board.post(rdesk, "/board/results", {"url": SEN_G2}) == {"ok": True, "queued": True}
    assert board.post(rdesk, "/board/results", {"url": SEN_G2, "stinker": "OXY"}) == {"ok": True, "queued": True}
    assert "error" in board.post(rdesk, "/board/results", {"url": "https://www.vlr.gg/news/1"})
    got = board.get(rdesk, "/board/results")
    assert [q["url"] for q in got["queue"]] == [SEN_G2, SEN_G2]
    tick(rdesk)
    res = lane_drafts(rdesk)
    assert [d["caption"] for d in res] == ["NEW 🚨: G2 🇺🇸 take the series 2-1 against Sentinels 🇺🇸"]
    bad = lane_drafts(rdesk, "stats")
    assert [d["caption"] for d in bad] == \
        ["NEW 🚨: OXY 🇺🇸 finished on a 0.59 rating as Sentinels 🇺🇸 fell 1-2 to G2 🇺🇸"]
    assert bad[0]["cards"]["1"] == {"kicker": "RED BULL HOME GROUND", "subject": "OXY", "verdict": "RATING 0.59"}
    got = board.get(rdesk, "/board/results")
    assert got["queue"] == [] and [r["id"] for r in got["recent"]] == [res[0]["id"]]
    assert got["last"] and got["lastPoll"]
    tick(rdesk)
    assert len(lane_drafts(rdesk)) == 1 and len(lane_drafts(rdesk, "stats")) == 1


def test_slot_two_new_photo_keeps_to_its_own_person(rdesk):
    from desk import photojobs

    tick(rdesk)
    d = next(x for x in lane_drafts(rdesk) if x["result"]["vlrId"] == "799378")
    nxt = photojobs.next_candidate(rdesk, d, "2")
    assert nxt["subject"] == "johnqt"
    nxt1 = photojobs.next_candidate(rdesk, d, "1")
    assert nxt1["subject"] == "leaf"


def test_the_lane_state_forgets_old_series(rdesk, clock):
    tick(rdesk)
    tick(rdesk)
    clock.advance(days=3)
    t, note, p = tick(rdesk, Pages(override={"results": "<html></html>", "matches": "<html></html>"}))
    st = rdesk.store.get(CURSORS, results.STATE)
    assert st["open"] == {} and all(v["start"] for v in st["listed"].values())


def test_a_failed_write_gives_the_card_back_for_the_next_tick(rdesk, monkeypatch, clock):
    real = results.make_draft
    calls = {"n": 0}

    def flaky(t, doc, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("firestore blinked")
        return real(t, doc, **kw)

    monkeypatch.setattr(results, "make_draft", flaky)
    sf2 = "NEW 🚨: G2 🇺🇸 take the series 2-1 against Sentinels 🇺🇸"
    t, _, _ = tick(rdesk)
    assert any("firestore blinked" in e["error"] for e in t.errors)
    assert sf2 not in [d["caption"] for d in lane_drafts(rdesk)]
    assert len(lane_drafts(rdesk)) == 3                           # the other results still landed
    clock.advance(minutes=2)
    tick(rdesk)
    assert [d["caption"] for d in lane_drafts(rdesk)].count(sf2) == 1


def test_one_odd_page_does_not_stop_the_others(rdesk, monkeypatch, clock):
    real = vlr.parse_match

    def odd(html, mid, url):
        if mid == "799378":
            raise IndexError("list index out of range")
        return real(html, mid, url)

    monkeypatch.setattr(vlr, "parse_match", odd)
    t, _, p = tick(rdesk)
    assert any("799378" in e["error"] and "IndexError" in e["error"] for e in t.errors)
    assert len(lane_drafts(rdesk)) == 3
    _, _, p = tick(rdesk)                                        # same minute: the odd page waits its turn
    assert not any("799378" in u for u in p.asked)
    clock.advance(minutes=2)
    _, _, p = tick(rdesk)
    assert any("799378" in u for u in p.asked)


def test_an_empty_list_page_is_reported(rdesk):
    t, note, _ = tick(rdesk, Pages(override={"results": "<html><body></body></html>"}))
    assert any("/matches/results read as 0 matches" in e["error"] for e in t.errors)
    assert note.startswith("Failing: vlr.gg /matches/results read as 0 matches.")     # the page's down state


def test_vlr_down_shows_the_lane_as_failing(rdesk):
    class Down(Pages):
        def __call__(self, url, **kw):
            return SimpleNamespace(status_code=503, text="")

    _, note, _ = tick(rdesk, Down())
    assert note.startswith("Failing: vlr.gg /matches HTTP 503, /matches/results HTTP 503. 0 new cards.")
    _, note, _ = tick(rdesk)
    assert not note.startswith("Failing")


def test_player_flag_reads_the_series_side_for_namesakes(rdesk):
    """Stats card 501 (18 Dec 2026, Pacific LCQ): Sharper's Laz (vlr.gg: Thailand) got ZETA's Laz's 🇯🇵 because
    the roster's first Laz won. The side he played for now picks the row; a roster row at another team whose flag
    is not the one vlr.gg prints is someone else, so vlr.gg's flag stands and he is not that row's person."""
    idx, _ = rdesk.roster_index()
    assert results.player_flag("Laz", "th", idx, "SHP") == ("🇹🇭", "roster")
    assert results.player_flag("Laz", "th", idx, "Sharper Esport") == ("🇹🇭", "roster")
    assert results.player_flag("Laz", "jp", idx, "ZETA") == ("🇯🇵", "roster")
    assert results.player_flag("Laz", "ph", idx, "MZN") == ("🇵🇭", "vlr.gg")     # a third Laz, at an unrostered team
    assert results.player_flag("Laz", "jp", idx) == ("🇯🇵", "roster")            # no side given: as before
    assert results.player_flag("Laz", "", idx, "MZN") == ("🇯🇵", "roster")        # nothing to compare: the roster
    shp = {"name": "Sharper Esports", "code": "SHP", "flag": "🇹🇭"}
    assert results.person_subject({"name": "Laz", "cc": "th"}, shp, idx) == {
        "kind": "person", "name": "Laz", "handle": "Laz", "team_code": "SHP", "flag": "🇹🇭", "verified": True}
    mzn = {"name": "MeatZn", "code": "MZN", "flag": "🇵🇭"}
    assert results.person_subject({"name": "Laz", "cc": "ph"}, mzn, idx)["verified"] is False


def test_project_blender_is_covered_by_default(rdesk):
    """18 Dec 2026: George posted two Project Blender quarter-final results by hand; the news lane skipped the
    same results (503, 504) as "the Results tab posts these" though the Results tab did not cover the event.
    The default tier1Events now lists it; George can drop it in Settings."""
    from desk.settings import BOARD_DEFAULTS
    idx, _ = rdesk.roster_index()
    s = {**BOARD_DEFAULTS}
    assert results.covered("Project Blender 2026", ["FUT Esports", "Aurora Gaming"], s, idx) == (True, None)
    assert results.covered("Project Blender 2026", ["Team Liquid", "CGN Esports"], s, idx) == (True, None)
    assert results.covered("Project Blender 2026", ["FUT Esports", "Aurora Gaming"], {**s, "tier1Events": []},
                           idx) == (False, None)
    assert rdesk.settings()["tier1Events"] == ["Project Blender"]
