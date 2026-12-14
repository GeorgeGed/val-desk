"""news/eventteams.py: two teams for a card that names no one (Riot's Kickoff brackets, drafts 184 and 185)."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from news import eventteams as et
from news.roster import build_roster_index

from .conftest import ENGINE

NOW = datetime(2026, 12, 14, 0, 0, tzinfo=timezone.utc)
POST_184 = "Here is your #VCTAmericas Kickoff São Paulo bracket! https://t.co/mUXWaWpZL2"
POST_185 = "The 2027 #VCT Kickoff brackets for Americas, EMEA and Pacific are set! https://t.co/1fVwEz"


@pytest.fixture(scope="module")
def idx():
    data = ENGINE / "data"
    return build_roster_index(json.loads((data / "roster_people.json").read_text()),
                              json.loads((data / "roster_teams.json").read_text()))


def uses(*subjects, at="2026-11-20T10:00:00Z"):
    return [{"subject": s, "photo_key": str(i), "used_at": at} for i, s in enumerate(subjects)]


def names(teams):
    return [t["name"] for t in teams]


def test_teams_are_read_in_the_order_the_card_names_them(idx):
    assert names(et.teams_in_text("PRX vs T1 opens the Pacific Kickoff, then Gen.G face DRX", idx)) == \
        ["Paper Rex", "T1", "Gen.G", "KIWOOM DRX"]
    assert names(et.teams_in_text("@FNATIC take on @TeamHeretics in Berlin", idx)) == ["FNATIC", "Team Heretics"]
    assert et.teams_in_text("a loud crowd in São Paulo; the 14th day; #LOUDWIN", idx) == [], \
        "a one-word name only capitalised, never inside a word or a hashtag"


def test_regions_in_the_order_the_card_names_them():
    assert et.regions_in_text(POST_184) == ["americas"]
    assert et.regions_in_text(POST_185) == ["americas", "emea", "pacific"]
    assert et.regions_in_text("#VCTEMEA Kickoff starts 14 Jan") == ["emea"]
    assert et.regions_in_text("PCIFIC Esports sign a coach") == []


def test_best_known_is_this_seasons_trophies_then_the_desks_own_history(idx):
    history = uses("MIBR", "MIBR", "MIBR", "NRG", "Gentle Mates", "Gentle Mates", "FNATIC", "Paper Rex", "T1", "T1")
    # 2026 trophies (LOUD, LEVIATÁN) count double; NRG's 2025 Champions once; then photos used on the desk
    assert names(et.known_teams("americas", idx, history, NOW)[:4]) == ["LOUD", "LEVIATÁN", "NRG", "MIBR"]
    # Nongshim RedForce won Masters Santiago 2026; Paper Rex and T1 won 2025 Masters, T1 used more since
    assert names(et.known_teams("pacific", idx, history, NOW)[:3]) == ["Nongshim RedForce", "T1", "Paper Rex"]
    assert names(et.known_teams("emea", idx, history, NOW)[:2]) == ["Gentle Mates", "FNATIC"]
    old = uses("MIBR", at="2025-06-01T00:00:00Z")
    assert names(et.known_teams("americas", idx, old, NOW)[:3]) == ["LOUD", "LEVIATÁN", "NRG"], "a year back only"


def test_a_bracket_with_no_team_shows_its_regions_best_known_teams(idx):
    history = uses("Gentle Mates", "Gentle Mates", "FNATIC")
    one = et.plan(POST_184, idx, history, NOW)
    assert (one["primary"], one["second"]) == ("LOUD", "LEVIATÁN")
    assert [s["kind"] for s in one["subjects"]] == ["team", "team"] and one["subjects"][0]["team_code"] == "LOUD"
    assert one["note"] == "the card names no team: the best-known Americas teams this season (LOUD, LEVIATÁN)"
    three = et.plan(POST_185, idx, history, NOW)
    assert (three["primary"], three["second"]) == ("LOUD", "Gentle Mates"), "one team from each of two regions"
    emea = et.plan("EMEA Kickoff starts 14 Jan", idx, history, NOW)
    assert (emea["primary"], emea["second"]) == ("Gentle Mates", "FNATIC")


def test_named_teams_and_matchups_come_first_and_game_news_keeps_its_moments(idx):
    got = et.plan("Opening day of #VCTEMEA Kickoff: FNATIC vs Team Heretics, then Team Liquid vs BBL", idx, [], NOW)
    assert (got["primary"], got["second"]) == ("FNATIC", "Team Heretics")
    assert got["note"].startswith("the teams the card names")
    assert et.plan("Patch 13.05 is live: Neon buffs and a new map", idx, [], NOW) is None
    assert et.plan("New agent Warden revealed", idx, [], NOW) is None
