"""News lane (docs/lanes/news.md): lane "news", the 24 h safety sweep, one story per team per day,
the redraw dedupe (drafts 181/182, 13 Dec 2026), known team accounts (draft 180) and photo subjects."""
from __future__ import annotations

from datetime import timedelta

from desk import board, newslane
from desk.drafts import get_draft
from desk.store import CURSORS, STORIES
from desk.tick import run_tick

XIPTO = [{"kind": "team", "name": "XIPTO ESPORTS"}]
XIPTO_LOWER = [{"kind": "team", "name": "Xipto Esports"}]


def feed(desk):
    return board.get(desk, "/board/feed")["drafts"]


def stored(desk):
    return {d["id"]: get_draft(desk, d["id"]) for d in feed(desk)}


def test_news_drafts_carry_lane_news_and_how_they_came_in(desk, fake):
    fake.x_items = [fake.item(1, "Fnatic sign Boaster"), fake.item(2, "Pizza for the team")]
    fake.verdicts = {"x:2": {"score": 40, "kind": "REPORT", "subjects": XIPTO}}
    run_tick(desk)
    rows = stored(desk).values()
    assert {d["lane"] for d in rows} == {"news"}
    assert sorted(d["via"] for d in rows) == ["lead", "x"]


def test_the_first_full_sweep_reads_24_h_then_every_6_h(desk, fake, clock):
    run_tick(desk)
    assert fake.calls["collect_x"][0]["lookback_s"] == 24 * 3600, "a deploy needs no manual backfill"
    assert desk.store.get(CURSORS, "state")["lastSafety"]
    clock.advance(minutes=10)
    run_tick(desk)
    assert fake.calls["collect_x"][1]["lookback_s"] is None
    clock.advance(hours=6)
    run_tick(desk)
    assert fake.calls["collect_x"][2]["lookback_s"] == 24 * 3600


def test_the_safety_sweep_can_be_turned_off(desk, fake):
    board.post(desk, "/board/settings", {"xSafetyHours": 0})
    run_tick(desk)
    assert fake.calls["collect_x"][0]["lookback_s"] is None


def test_a_failed_safety_sweep_runs_again_next_full_sweep(desk, fake, clock):
    fake.fail = {"collect_x"}
    run_tick(desk)
    assert not (desk.store.get(CURSORS, "state") or {}).get("lastSafety")
    fake.fail = set()
    clock.advance(minutes=10)
    run_tick(desk)
    assert fake.calls["collect_x"][1]["lookback_s"] == 24 * 3600


def test_one_team_level_story_per_team_per_day(desk, fake):
    """13 Dec: VALO2ASIA's and RocketBullets' Xipto Esports posts became drafts 181 and 182."""
    fake.x_items = [fake.item(1, "XIPTO ESPORTS QUALIFY FOR VCT PACIFIC KICKOFF 2027!", author="VALO2ASIA"),
                    fake.item(2, "XIPTO ESPORTS ARE BACK IN VCT PACIFIC", author="RocketBullets")]
    fake.verdicts = {"x:1": {"kind": "STATEMENT", "category": "official", "subjects": XIPTO, "score": 60},
                     "x:2": {"kind": "SIGNING", "subjects": XIPTO_LOWER, "score": 60}}
    run_tick(desk)
    cols = sorted((d["column"], d["id"]) for d in feed(desk))
    assert [c for c, _ in cols] == ["duplicate", "unsorted"]
    dup = next(d for d in stored(desk).values() if d["column"] == "duplicate")
    assert dup["holdReason"].startswith("Same story as #")


def test_two_teams_the_same_day_are_two_stories(desk, fake):
    fake.x_items = [fake.item(1, "Xipto Esports qualify for Kickoff"), fake.item(2, "QT DIG qualify for Kickoff")]
    fake.verdicts = {"x:1": {"kind": "REPORT", "subjects": XIPTO},
                     "x:2": {"kind": "REPORT", "subjects": [{"kind": "team", "name": "QT DIG∞"}]}}
    run_tick(desk)
    assert sorted(d["column"] for d in feed(desk)) == ["unsorted", "unsorted"]


def test_a_redraw_that_turns_into_a_story_on_the_board_moves_to_duplicate(desk, fake):
    """13 Dec: George redrew 181 and 182; the redraw path skipped the dedupe and the story rows kept the
    first draft's keys, so both stayed on the board."""
    fake.x_items = [fake.item(1, "Xipto Esports qualify for Kickoff", author="VALO2ASIA"),
                    fake.item(2, "Sharper Esports are back", author="RocketBullets")]
    fake.verdicts = {"x:1": {"kind": "REPORT", "subjects": XIPTO},
                     "x:2": {"kind": "SIGNING", "subjects": [{"kind": "team", "name": "Sharper Esports"}]}}
    run_tick(desk)
    first, second = sorted(feed(desk), key=lambda d: d["id"])
    assert first["column"] == second["column"] == "unsorted"
    fake.copies["x:2"] = {"kind": "REPORT", "subjects": XIPTO_LOWER, "event": {"team": "Xipto Esports"}}
    board.post(desk, f"/board/draft/{second['id']}", {"action": "redraw"})
    run_tick(desk, desk.now() + timedelta(minutes=2))
    after = {d["id"]: d for d in stored(desk).values()}
    assert after[first["id"]]["column"] == "unsorted"
    assert after[second["id"]]["column"] == "duplicate" and after[second["id"]]["duplicateOf"] == first["id"]


def test_a_redraw_keeps_the_board_copy_george_already_scheduled(desk, fake):
    fake.x_items = [fake.item(1, "Xipto Esports qualify for Kickoff"), fake.item(2, "Sharper Esports are back")]
    fake.verdicts = {"x:1": {"kind": "REPORT", "subjects": XIPTO},
                     "x:2": {"kind": "REPORT", "subjects": [{"kind": "team", "name": "Sharper Esports"}]}}
    run_tick(desk)
    first, second = sorted(feed(desk), key=lambda d: d["id"])
    board.post(desk, f"/board/draft/{second['id']}", {"action": "schedule", "at": (desk.now() + timedelta(hours=1)).isoformat()})
    fake.copies["x:1"] = {"kind": "REPORT", "subjects": [{"kind": "team", "name": "Sharper Esports"}],
                          "event": {"team": "Sharper Esports"}}
    board.post(desk, f"/board/draft/{first['id']}", {"action": "redraw"})
    run_tick(desk, desk.now() + timedelta(minutes=2))
    after = {d["id"]: d for d in stored(desk).values()}
    assert after[second["id"]]["column"] != "duplicate"
    assert after[first["id"]]["column"] == "duplicate" and after[first["id"]]["duplicateOf"] == second["id"]


def test_a_redraw_moves_the_story_to_its_new_key(desk, fake):
    fake.x_items = [fake.item(1, "Xipto Esports qualify for Kickoff")]
    fake.verdicts = {"x:1": {"kind": "STATEMENT", "subjects": XIPTO}}
    run_tick(desk)
    [d] = feed(desk)
    fake.copies["x:1"] = {"kind": "REPORT", "event_key": "result|xipto|20800"}
    board.post(desk, f"/board/draft/{d['id']}", {"action": "redraw"})
    run_tick(desk, desk.now() + timedelta(minutes=2))
    keys = {r["eventKey"] for r in desk.store.query(STORIES, [("draftId", "==", d["id"])])}
    assert "result|xipto|20800" in keys and "kind:STATEMENT|xipto esports|7" in keys, keys


def test_team_and_staff_accounts_are_sources_the_desk_knows(desk, fake):
    """Draft 180 (13 Dec): RRQ's own announcement of pho was held as 'not a source the desk knows'."""
    fake.x_items = [fake.item(1, "RRQ sign pho")]
    run_tick(desk)
    known = fake.calls["write_draft"][0]["known_handles"]
    assert "teamrrqofficial" in known and "VALORANT" in known


def test_photo_plan_fills_the_second_subject_and_background_people():
    copy = {"kind": "REPORT", "event": {"team": "XIPTO ESPORTS", "person": None,
                                        "background_names": ["endoist", "doffy", "canady", "aLerT", "Surf"]}}
    fields = {"photoSubject": "XIPTO ESPORTS", "secondSubject": "", "eventKind": "REPORT",
              "subjects": [{"kind": "team", "name": "XIPTO ESPORTS"}]}
    plan = newslane.photo_plan(copy, fields, None)
    assert plan["photoSubject"] == "XIPTO ESPORTS"
    assert plan["secondSubject"] == "endoist"
    assert plan["photoPeople"] == ["doffy", "canady", "aLerT", "Surf"]
    person = newslane.photo_plan({"kind": "COACH_CHANGE", "event": {"person": "pho", "team": "RRQ",
                                                                   "background_names": ["Faded", "EG"]}},
                                 {"photoSubject": "pho", "secondSubject": "", "eventKind": "COACH_CHANGE",
                                  "subjects": [{"kind": "person", "name": "pho"}]}, None)
    assert person["photoSubject"] == "pho" and person["secondSubject"] == "RRQ"


def test_team_day_keys_skip_person_stories(clock):
    assert newslane.team_day_keys([{"kind": "person", "name": "pho"}, {"kind": "team", "name": "RRQ"}], "RRQ",
                                  clock()) == []
    keys = newslane.team_day_keys(XIPTO, "", clock())
    assert any(k.startswith("teamday|xipto esports|") for k in keys) and any(k.startswith("teamday|xipto|") for k in keys)


def test_a_story_about_two_teams_gets_no_team_day_key(clock):
    final = [{"kind": "team", "name": "QT DIG∞"}, {"kind": "team", "name": "Murash Gaming"}]
    assert newslane.team_day_keys(final, "", clock()) == []
    assert newslane.team_day_keys(final, "QT DIG∞", clock(), lookup=False) == []
    same_club = [{"kind": "team", "name": "XIPTO ESPORTS"}]
    assert newslane.team_day_keys(same_club, "Xipto Esports", clock(), lookup=False)
