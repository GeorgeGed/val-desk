"""eventkey.py: one key per real-world event, the follow-up rule (code/dedupe.js tests)."""
from __future__ import annotations

from datetime import datetime, timezone

from news import eventkey as ek
from news.roster import resolve_subjects

NOW = datetime(2026, 9, 13, 15, 0, tzinfo=timezone.utc)


def subj(idx, person=None, team=None):
    raw = ([{"kind": "person", "name": person}] if person else []) + ([{"kind": "team", "name": team}] if team else [])
    return resolve_subjects(raw, idx)


def key(idx, kind, person=None, team=None, action="", evidence="", **kw):
    return ek.event_key(kind, subj(idx, person, team), idx, now=NOW, action=action, evidence=evidence,
                        team=team or "", **kw)


def test_the_same_story_under_two_team_spellings_gets_one_key(n8n_idx, seed_idx):
    a = key(n8n_idx, "DEPARTURE", "Veqaj", "FNATIC", evidence="FNATIC decided to not continue with Veqaj", action="released")
    b = key(n8n_idx, "DEPARTURE", "Veqaj", "FNC", evidence="FNC decided to not continue with Veqaj", action="released")
    assert a == b and a.startswith("roster_out|veqaj|")
    # real roster rows: Rex Regum Qeon and RRQ are one club
    c = key(seed_idx, "DEPARTURE", "Jemkin", "Rex Regum Qeon", action="parted ways")
    d = key(seed_idx, "DEPARTURE", "Jemkin", "RRQ", action="parted ways")
    assert c == d


def test_one_move_written_three_ways_is_one_topic():
    forms = [("NEGOTIATION", "set to join as Assistant Coach ahead of the 2027 VCT season"),
             ("SIGNING", "set to join Gentle Mates"), ("COACH_CHANGE", "joining the coaching staff")]
    assert [ek.event_topic(k, a) for k, a in forms] == ["roster_in"] * 3
    assert ek.event_topic("REPORT", "selected for partnership") == "partner_in"
    assert ek.event_topic("STATEMENT", "selected as Riot Games partners for the 2027 VCT season") == "partner_in"
    assert ek.event_topic("REPORT", "rejected from VCT Partnership") == "partner_out"
    assert ek.event_topic("STATEMENT", "will continue competing in VALORANT through Open Qualifiers") == "kind:STATEMENT"
    assert ek.event_topic("RESULT", "won") is None and ek.event_topic("GAME_UPDATE", "x") is None


def test_the_team_slot_is_out_of_the_key(seed_idx):
    a = ek.dedupe_parts("REPORT", subj(seed_idx, "erde"), seed_idx, now=NOW, action="reached the Champions Grand Final")
    b = ek.dedupe_parts("REPORT", subj(seed_idx, "erde", "LOUD"), seed_idx, now=NOW, team="LOUD",
                        action="reached the Champions Grand Final")
    ka = ek.event_key("REPORT", subj(seed_idx, "erde"), seed_idx, now=NOW, action="reached the Champions Grand Final")
    kb = ek.dedupe_keys("REPORT", subj(seed_idx, "erde", "LOUD"), seed_idx, now=NOW, team="LOUD",
                        action="reached the Champions Grand Final")
    assert a["subject"] == b["subject"] and ka == kb[0] and ka in kb
    # the model put the player's own name in the team slot
    parts = ek.dedupe_parts("REPORT", subj(seed_idx, "Chronicle"), seed_idx, now=NOW, team="Chronicle",
                            action="finished as runners-up at Champions Berlin, Champions Seoul and Champions Shanghai")
    assert parts["team_names"] == [] and parts["topic"] == "achievement"


def test_a_tournament_run_is_keyed_by_the_day_a_transfer_by_the_fortnight():
    assert ek.topic_window_hours("result") == 24
    assert ek.topic_window_hours("achievement") == 24
    assert ek.topic_window_hours("kind:REPORT") == 24
    assert ek.topic_window_hours("roster_in") == 14 * 24
    assert ek.topic_window_hours("partner_out") == 14 * 24


def test_dedupe_keys_cover_both_buckets_and_both_team_spellings(n8n_idx):
    keys = ek.dedupe_keys("INACTIVE", subj(n8n_idx, "Veqaj", "FNATIC"), n8n_idx, now=NOW, team="FNATIC",
                          action="moved to the inactive roster")
    bucket = int(NOW.timestamp() // 3600 // 336)
    assert keys[:6] == [f"roster_out|veqaj|{bucket}", f"roster_out|veqaj|{bucket}|t:fnc", f"roster_out|veqaj|{bucket}|t:fnatic",
                        f"roster_out|veqaj|{bucket}|c", f"roster_out|veqaj|{bucket}|t:fnc|c", f"roster_out|veqaj|{bucket}|t:fnatic|c"]
    assert f"roster_out|veqaj|{bucket - 1}" in keys


def test_game_news_keys():
    from news.roster import build_roster_index
    idx = build_roster_index([], [])
    k = ek.dedupe_keys("GAME_UPDATE", [], idx, now=NOW, game_subject="Agent Mastery", is_leak=True)
    bucket = int(NOW.timestamp() // 86400 // 14)
    assert k == [f"GAME_UPDATE|agent mastery||leak|{bucket}", f"GAME_UPDATE|agent mastery||leak|{bucket - 1}",
                 f"GAME_UPDATE|agent mastery||announced|{bucket}", f"GAME_UPDATE|agent mastery||announced|{bucket - 1}"]
    assert ek.event_key("GAME_UPDATE", [], idx, now=NOW, game_subject="Agent Mastery") == f"GAME_UPDATE|agent mastery||announced|{bucket}"


def live(parts, **extra):
    row = {"id": 912, "event_key": "|".join([parts["topic"], parts["subject"], str(parts["bucket"])]),
           "certainty": "reported", "created_at": "2026-09-13T14:30:00Z", "team": "FNATIC",
           "first_line": "SOURCES 🚨: Veqaj 🇫🇷 has reportedly left FNATIC 🇪🇺."}
    row.update(extra)
    return row


def test_a_confirmation_of_a_fresh_report_is_a_duplicate_of_an_older_one_the_follow_up(n8n_idx):
    parts = ek.dedupe_parts("DEPARTURE", subj(n8n_idx, "Veqaj", "FNATIC"), n8n_idx, now=NOW, team="FNATIC",
                            action="decided to not continue")
    fresh = ek.dedupe_decision(parts, [live(parts, created_at="2026-09-13T14:50:00Z")], certainty="confirmed", now=NOW)
    assert fresh["outcome"] == "duplicate" and "reported 0h ago" in fresh["reason"]
    assert fresh["reason"].startswith('duplicate event: story 912 "SOURCES')
    later = ek.dedupe_decision(parts, [live(parts, created_at="2026-09-12T23:00:00Z")], certainty="confirmed", now=NOW)
    assert later["outcome"] == "update" and later["followup_of"] == 912 and later["event_key"].endswith("|c")
    # only one follow-up
    again = ek.dedupe_decision(parts, [live(parts, created_at="2026-09-12T23:00:00Z"),
                                       live(parts, id=913, event_key=later["event_key"], certainty="confirmed")],
                               certainty="confirmed", now=NOW)
    assert again["outcome"] == "duplicate"
    # a rumour after the official post never goes out
    assert ek.dedupe_decision(parts, [live(parts, certainty="confirmed", created_at="2026-09-13T07:00:00Z")],
                              certainty="reported", now=NOW)["outcome"] == "duplicate"
    # George can turn the follow-up off, or have every confirmation
    assert ek.dedupe_decision(parts, [live(parts, created_at="2026-09-12T23:00:00Z")], certainty="confirmed", now=NOW,
                              confirm_after_hours=9999)["outcome"] == "duplicate"
    assert ek.dedupe_decision(parts, [live(parts, created_at="2026-09-13T14:50:00Z")], certainty="confirmed", now=NOW,
                              confirm_after_hours=0)["outcome"] == "update"
    assert ek.dedupe_decision(parts, [], certainty="confirmed", now=NOW)["outcome"] == "new"


def test_a_second_club_is_a_second_story(n8n_idx):
    parts = ek.dedupe_parts("SIGNING", subj(n8n_idx, "ENGH", "Sentinels"), n8n_idx, now=NOW, team="Sentinels",
                            action="set to join Sentinels")
    second = ek.dedupe_decision(parts, [live(parts, team="FNATIC")], certainty="reported", now=NOW)
    assert second["outcome"] == "new" and second["event_key"].endswith("|t:sen")
    third = ek.dedupe_decision(parts, [live(parts, team="FNATIC"), live(parts, id=913, team="Sentinels")],
                               certainty="reported", now=NOW)
    assert third["outcome"] == "duplicate" and third["matched_id"] == 913
    assert ek.dedupe_decision(parts, [live(parts, team="")], certainty="reported", now=NOW)["outcome"] == "duplicate"
    assert ek.same_club("BARÇA", "Barça eSports") and not ek.same_club("G2 Esports", "G2 Gozen")


def test_is_follow_up():
    rep = {"certainty": "reported", "created_at": "2026-09-13T08:00:00Z"}
    assert ek.is_follow_up(rep, certainty="confirmed", now=NOW)
    assert not ek.is_follow_up({**rep, "created_at": "2026-09-13T12:00:00Z"}, certainty="confirmed", now=NOW)
    assert not ek.is_follow_up(rep, certainty="reported", now=NOW)
    assert not ek.is_follow_up({**rep, "certainty": "confirmed"}, certainty="confirmed", now=NOW)
