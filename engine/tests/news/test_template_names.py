"""The template lanes write teams the way George does (19 Dec 2026): his name for the team in the copy (news/copycheck.py
TEAM_DISPLAY: Liquid, G2, Aurora, FUT, BBL, Envy) while cards, photos, subjects and matching keep the roster's name,
and a possessive takes its flag after the apostrophe, as in his "Neon's 🇦🇷" and "Jinggg's 🇸🇬 All Gamers": the
birthday card is "🎂 QT DIG∞'s 🇯🇵 Meteor 🇰🇷", no longer n8n's "QT DIG∞ 🇯🇵's", and a name ending in s takes a bare
apostrophe ("Sentinels' 🇺🇸", "100 Thieves'"), as every one of his posts writes it."""
from __future__ import annotations

from desk import results
from news.birthdays import copy_line
from news.copycheck import possessive
from news.roster import find_team


def series(stage: str = "Playoffs", teams=(("Team Liquid", "nl"), ("G2 Esports", "us"))) -> dict:
    return {"teams": [{"name": n, "cc": cc} for n, cc in teams], "winner": 0, "series": [2, 1], "bo": 3,
            "stage": stage, "event": "Red Bull Home Ground 2026"}


def test_results_copy_says_his_team_names_and_the_card_keeps_the_roster_name(seed_idx):
    doc = series()
    tl = find_team("Team Liquid", seed_idx)["flag"]                # the roster's (George's 🇪🇺 call, 19 Dec)
    assert results.series_copy(doc, seed_idx) == f"NEW 🚨: Liquid {tl} take the series 2-1 against G2 🇺🇸"
    lotus = {"n": 3, "map": "Lotus", "scores": [13, 3], "winner": 0}
    assert results.map_copy(doc, lotus, seed_idx, deciding=True) == \
        f"NEW 🚨: Liquid {tl} take Lotus 13-3 against G2 🇺🇸\n\nLiquid take the series 2-1"
    assert results.series_copy(series("Grand Final"), seed_idx) == \
        f"NEW 🚨: Liquid {tl} win Red Bull Home Ground 🏆\n\nLiquid take the grand final 2-1 against G2 🇺🇸"
    assert results.series_card(doc, seed_idx)["subject"] == "TEAM LIQUID"         # the card is not the copy
    assert results._side(doc, 0, seed_idx)["name"] == "Team Liquid"               # what photos and subjects use


def test_a_team_he_has_no_name_for_stays_whole(seed_idx):
    doc = series(teams=(("Sentinels", "us"), ("Any Questions Gaming", "us")))
    assert results.series_copy(doc, seed_idx) == \
        "NEW 🚨: Sentinels 🇺🇸 take the series 2-1 against Any Questions Gaming 🇺🇸"


def test_a_possessive_takes_its_flag_after_the_apostrophe():
    assert possessive("Neon", "🇦🇷") == "Neon's 🇦🇷"
    assert possessive("QT DIG∞", "🇯🇵") == "QT DIG∞'s 🇯🇵"
    assert possessive("100 Thieves", "🇺🇸") == "100 Thieves' 🇺🇸" and possessive("Riot Games") == "Riot Games'"


def test_the_birthday_card_reads_as_he_writes_a_possessive():
    meteor = copy_line("Meteor", "🇰🇷", 27, {"name": "QT DIG∞", "flag": "🇯🇵"})
    assert meteor == "🎂 QT DIG∞'s 🇯🇵 Meteor 🇰🇷 turns 27 today"                    # card 546 read "QT DIG∞ 🇯🇵's"
    assert copy_line("zekken", "🇺🇸", 21, {"name": "Sentinels", "flag": "🇺🇸"}) == \
        "🎂 Sentinels' 🇺🇸 zekken 🇺🇸 turns 21 today"
    assert copy_line("kamo", "🇵🇱", 21, {"name": "Team Liquid", "flag": "🇪🇺"}) == \
        "🎂 Liquid's 🇪🇺 kamo 🇵🇱 turns 21 today"
    assert copy_line("someone", "🇧🇷", 21, {"name": "Unflagged", "flag": ""}) == "🎂 Unflagged's someone 🇧🇷 turns 21 today"
    assert copy_line("thyy", "🇹🇭", 20, None) == "🎂 thyy 🇹🇭 turns 20 today"
