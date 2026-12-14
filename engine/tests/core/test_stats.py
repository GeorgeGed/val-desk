"""The Stats lane (desk/stats.py): match days, ratings, George's three-beat copy and the two performer cards."""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone

import news.photos
from desk import board, results, stats, vlr
from desk.store import CURSORS, DRAFTS
from desk.tick import Tick

from .conftest import STAGE, choice
from .test_results import SEN_G2, Pages, lane_drafts, page, rdesk, tick  # noqa: F401 - fixtures


def run_stats(desk) -> str:
    t = Tick(desk, desk.now())
    t.idx, _ = desk.roster_index()
    return stats.run(t)


def read_all(desk) -> None:
    tick(desk)
    tick(desk)


def test_match_days_split_on_an_eight_hour_gap():
    rows = [{"id": str(i), "start": s} for i, s in enumerate([
        "2026-12-11T18:00:00Z", "2026-12-12T01:10:00Z",                          # day 2
        "2026-12-12T22:00:00Z", "2026-12-12T23:25:00Z", "2026-12-13T01:00:00Z", "2026-12-13T03:20:00Z",
        "2026-12-14T01:00:00Z"])]                                               # the grand final
    assert [[r["id"] for r in d] for d in stats.sessions(rows)] == [["0", "1"], ["2", "3", "4", "5"], ["6"]]


def test_day_labels():
    day = [{"stage": "Main Event–Quarterfinals"}, {"stage": "Main Event: Semifinals"}]
    assert stats.day_label(day, []) == "the quarterfinals and semifinals"
    assert stats.day_label([{"stage": "Main Event–Day 2"}], []) == "day 2"
    assert stats.day_label([{"stage": "Main Event: Grand Final"}], []) == "the grand final"
    assert stats.day_label([{"stage": "Playoffs–Upper Final"}, {"stage": "Playoffs–Lower Round 2"},
                            {"stage": "Playoffs–Lower Final"}], []) == "the playoffs"


def test_region_line_only_when_both_share_one():
    assert stats.region_line(["🇺🇸", "🇨🇦"]) == "NA on top 🇺🇸🇨🇦"
    assert stats.region_line(["🇺🇸", "🇺🇸"]) == "NA on top 🇺🇸"
    assert stats.region_line(["🇰🇷", "🇯🇵"]) == "Pacific on top 🇰🇷🇯🇵"
    assert stats.region_line(["🇺🇸", "🇬🇧"]) == "" and stats.region_line(["🇺🇸", ""]) == ""


def test_the_day_is_rated_by_series_weighted_by_rounds(rdesk):
    read_all(rdesk)
    docs = sorted(rdesk.store.query(results.RESULTS, []), key=lambda d: d["start"])
    top = stats.leaderboard(docs)
    assert [(r["name"], r["rating"], r["rounds"], r["maps"]) for r in top[:3]] == \
        [("leaf", 1.57, 76, 4), ("keiko", 1.39, 59, 3), ("trent", 1.36, 76, 4)]
    # one series that day: exactly vlr.gg's own series rating
    assert {r["name"]: r["rating"] for r in stats.leaderboard([d for d in docs if d["id"] == "799378"])}["keiko"] == 1.39


def test_a_finished_day_gets_one_stats_draft_with_two_performer_cards(rdesk):
    tick(rdesk)
    assert "a series that day is not read yet" in run_stats(rdesk)
    tick(rdesk)
    assert run_stats(rdesk) == "1 new stats card."
    [d] = lane_drafts(rdesk, "stats")
    assert d["caption"] == ("NEW 🚨: leaf 🇺🇸 is the highest-rated player of the quarterfinals and semifinals at "
                            "Red Bull Home Ground\n\nkeiko 🇬🇧 is second even as Sentinels 🇺🇸 fell to G2 Esports 🇺🇸")
    assert d["cards"] == {"1": {"kicker": "STATS", "subject": "LEAF", "verdict": "TOP RATING 1.57"},
                          "2": {"kicker": "STATS", "subject": "KEIKO", "verdict": "SECOND BEST RATING 1.39"}}
    assert (d["lane"], d["label"], d["format"], d["column"]) == ("stats", "STATS", "card", "unsorted")
    assert d["slotSubjects"] == {"1": "leaf", "2": "keiko"}
    assert d["photos"]["1"]["subject"] == "leaf" and d["photos"]["2"]["subject"] == "keiko"
    assert [s["url"].split("/")[3] for s in d["sources"]] == ["799375", "799376", "799377", "799378"]
    assert "[@" not in d["caption"]                       # no account posted this: vlr.gg is in the sources
    assert run_stats(rdesk) == "0 new stats cards."


def test_a_close_second_a_win_and_a_shared_region(rdesk):
    idx, _ = rdesk.roster_index()
    doc = vlr.parse_match(page("m799376"), "799376", "u")
    doc["teams"] = [{**t, "cc": cc} for t, cc in zip(doc["teams"], ("us", "jp"))]
    board_rows = stats.leaderboard([doc])
    assert [(r["name"], r["rating"]) for r in board_rows[:2]] == [("trent", 1.87), ("leaf", 1.55)]
    board_rows[1]["rating"] = 1.80
    text, flags, hold = stats.stats_copy([doc], board_rows, "the quarterfinals", idx)
    assert text == ("NEW 🚨: trent 🇺🇸 is the highest-rated player of the quarterfinals at Red Bull Home Ground\n\n"
                    "leaf 🇺🇸 is a close second after G2 Esports 🇺🇸 took down ZETA DIVISION 🇯🇵\n\nNA on top 🇺🇸")
    assert hold == ""


def test_a_tie_has_no_leader(rdesk):
    idx, _ = rdesk.roster_index()
    doc = vlr.parse_match(page("m799376"), "799376", "u")
    doc["teams"] = [{**t, "cc": cc} for t, cc in zip(doc["teams"], ("us", "jp"))]
    rows = stats.leaderboard([doc])
    rows[1]["rating"] = rows[0]["rating"]
    text, _, _ = stats.stats_copy([doc], rows, "the quarterfinals", idx)
    assert text.startswith("NEW 🚨: trent 🇺🇸 and leaf 🇺🇸 share the top rating of the quarterfinals")
    assert "highest" not in text and "leads" not in text
    c1, c2 = stats.performer_cards(rows)
    assert c1["verdict"] == c2["verdict"] == "JOINT TOP RATING 1.87"


def test_no_flag_holds_the_draft(rdesk):
    idx, _ = rdesk.roster_index()
    doc = vlr.parse_match(page("m799376"), "799376", "u")
    rows = stats.leaderboard([doc])
    rows[0]["name"], rows[0]["cc"] = "nobody-known", ""
    _, _, hold = stats.stats_copy([doc], rows, "the quarterfinals", idx)
    assert hold.startswith("held: no flag for nobody-known")


def test_a_day_waits_while_its_event_still_plays(rdesk, monkeypatch, clock):
    clock.t = datetime(2026, 12, 13, 3, 50, tzinfo=timezone.utc)     # the second semifinal is on
    real = vlr.parse_list

    def lists(html):
        rows = real(html)
        for r in rows:
            if r["id"] == "799378":
                r["status"] = "live"
        return rows

    final = vlr.parse_match
    sf2 = vlr.parse_match(page("m799378"), "799378", SEN_G2)
    sf2_live = copy.deepcopy(sf2)
    sf2_live.update({"status": "live", "series": [1, 0], "winner": None})
    for m in sf2_live["maps"][1:]:
        m.update({"winner": None, "over": False, "scores": [0, 0]})
    monkeypatch.setattr(vlr, "parse_list", lists)
    monkeypatch.setattr(vlr, "parse_match", lambda html, mid, url: copy.deepcopy(sf2_live) if mid == "799378"
                        else final(html, mid, url))
    tick(rdesk)
    tick(rdesk)
    note = run_stats(rdesk)
    assert note == "0 new stats cards. Waiting: Red Bull Home Ground: a series is still being played."
    assert lane_drafts(rdesk, "stats") == []
    assert "NEW 🚨: Sentinels 🇺🇸 take Bind 13-10 against G2 Esports 🇺🇸" in \
        [d["caption"] for d in lane_drafts(rdesk)]                     # its first map is in already


def test_stats_off_and_the_chart_trial(rdesk):
    read_all(rdesk)
    assert "error" not in board.post(rdesk, "/board/settings", {"statsOn": False})
    assert run_stats(rdesk) == "Off in settings (statsOn)."
    board.post(rdesk, "/board/settings", {"statsOn": True, "statsCharts": True})
    assert run_stats(rdesk) == "2 new stats cards."
    chart = next(d for d in lane_drafts(rdesk, "stats") if d["cards"]["1"].get("kind") == "chart")
    assert chart["column"] == "held" and "chart card for George to judge" in chart["holdReason"]
    assert [r["name"] for r in chart["cards"]["1"]["rows"]] == ["leaf", "keiko", "trent", "marteen", "Xeppaa"]


def test_a_performer_card_is_never_drawn_on_the_arena_or_the_other_player(rdesk, monkeypatch):
    real = rdesk.test_photos.pick_photos

    def no_keiko(api_key, **kw):
        if kw["primary"] != "keiko":
            return real(api_key, **kw)
        arena = {**STAGE[0], "card_type": "stage", "subject": "keiko"}
        team = {**choice(7001, "keiko"), "card_type": "group"}
        return {"slot1": arena, "slot2": None, "candidates": [team], "notes": []}, [], []

    monkeypatch.setattr(news.photos, "pick_photos", no_keiko)
    tick(rdesk)
    tick(rdesk)
    run_stats(rdesk)
    [d] = lane_drafts(rdesk, "stats")
    assert d["photos"]["1"]["subject"] == "leaf"
    assert not d["photos"].get("2")                               # not the arena, not a team shot, not leaf
    assert d["column"] == "held" and "no Riot photo of keiko" in d["holdReason"]
    assert "no Riot photo of keiko" in d["imgMsg"]


def test_a_tie_for_second_is_held_not_dropped(rdesk):
    idx, _ = rdesk.roster_index()
    doc = vlr.parse_match(page("m799376"), "799376", "u")
    doc["teams"] = [{**t, "cc": cc} for t, cc in zip(doc["teams"], ("us", "jp"))]
    rows = stats.leaderboard([doc])
    rows[2]["rating"] = rows[1]["rating"]
    _, _, hold = stats.stats_copy([doc], rows, "the quarterfinals", idx)
    assert hold == f"held: {rows[2]['name']} tied with leaf on 1.55 but the copy names only leaf"


def test_a_gap_of_exactly_a_tenth_is_second_not_close(rdesk):
    idx, _ = rdesk.roster_index()
    doc = vlr.parse_match(page("m799376"), "799376", "u")
    doc["teams"] = [{**t, "cc": cc} for t, cc in zip(doc["teams"], ("us", "jp"))]
    rows = stats.leaderboard([doc])
    rows[0]["rating"], rows[1]["rating"] = 1.45, 1.35                 # 1.45 - 1.35 is 0.10000000000000009
    text, _, _ = stats.stats_copy([doc], rows, "the quarterfinals", idx)
    assert "leaf 🇺🇸 is second after" in text
    rows[1]["rating"] = 1.36
    assert "leaf 🇺🇸 is a close second after" in stats.stats_copy([doc], rows, "the quarterfinals", idx)[0]


def test_new_photo_on_a_performer_card_never_lands_the_arena(rdesk, monkeypatch):
    tick(rdesk)
    tick(rdesk)
    run_stats(rdesk)
    [d] = lane_drafts(rdesk, "stats")
    before = d["photos"]["2"]["flickrId"]
    arena = {**STAGE[0], "card_type": "stage", "subject": "keiko"}
    monkeypatch.setattr(news.photos, "pick_photos", lambda api_key, **kw: (
        {"slot1": arena, "slot2": None, "candidates": [{**choice(7002, "keiko"), "card_type": "group"}],
         "notes": []}, [], []))
    t = Tick(rdesk, rdesk.now())
    t.idx, _ = rdesk.roster_index()
    t.do_newphoto({"draftId": d["id"], "slot": "2"})
    after = rdesk.store.get(DRAFTS, str(d["id"]))
    slot2 = after["photos"].get("2") or {}
    assert slot2.get("flickrId") != "900" and slot2.get("src") != "stock" and slot2.get("flickrId") != "7002"
    assert before != "900" and "No unused photos of keiko" in str(after.get("imgMsg"))


def test_each_tab_gets_its_own_drafts(rdesk):
    tick(rdesk)
    tick(rdesk)
    run_stats(rdesk)
    res = board.get(rdesk, "/board/feed", {"lane": "results", "days": "3"})
    st = board.get(rdesk, "/board/feed", {"lane": "stats", "days": "3"})
    news = board.get(rdesk, "/board/feed", {"lane": "news", "days": "3"})
    assert res["drafts"] and {d["lane"] for d in res["drafts"]} == {"results"}
    assert [d["label"] for d in st["drafts"]] == ["STATS"] and st["drafts"][0]["lane"] == "stats"
    assert news["drafts"] == []
    assert {d["lane"] for d in board.get(rdesk, "/board/results")["recent"]} == {"results"}
    assert [d["lane"] for d in board.get(rdesk, "/board/stats")["recent"]] == ["stats"]


def test_a_day_that_may_have_begun_before_the_list_reached_gets_no_card(rdesk, clock):
    from desk.util import parse_iso

    oldest = min(parse_iso(r["start"]) for r in vlr.parse_list(page("results")))
    tick(rdesk)
    st = rdesk.store.get(CURSORS, results.STATE)
    assert parse_iso(st["listFloor"]) == oldest
    st["listFloor"] = "2026-12-12T20:00:00Z"            # as if vlr.gg's first page had stopped there
    rdesk.store.set(CURSORS, results.STATE, st)
    tick(rdesk)
    assert run_stats(rdesk) == "0 new stats cards."      # 22:00 is within 8 h of the list's edge
    clock.advance(minutes=11)
    tick(rdesk)                                          # the next read reaches back again: the floor only falls
    assert parse_iso(rdesk.store.get(CURSORS, results.STATE)["listFloor"]) == oldest
    assert run_stats(rdesk) == "1 new stats card."
