"""Intake lane, phase 5 (19 Dec 2026): a former team is no story (news/splits.py former_only).

RocketBullets' S1Mon post (16 Dec): "AQ are one win from China Kickoff. His 2024 EDG teammates will be there on
new teams:" and three lines, "ZmjjKK 🇨🇳 → XLG", "nobody 🇨🇳 & CHICHOO 🇨🇳 → Trace", "Smoggy 🇨🇳 → BLG". Triage
listed the four as signings that were news, and the desk made drafts 389-391 ("ZmjjKK reportedly joins XLG").
Where S1Mon's old teammates play now is background to his story, not news of its own.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from news import splits, triage
from news.roster import build_roster_index
from tests.news.test_triage import item, verdict

DATA = Path(__file__).resolve().parents[2] / "data"
S1MON = ('S1Mon 🇹🇼: "VCT CN, I\'m coming!"\n\nAQ are one win from China Kickoff. His 2024 EDG teammates will be '
         'there on new teams:\n\nZmjjKK 🇨🇳 → XLG\nnobody 🇨🇳 & CHICHOO 🇨🇳 → Trace\nSmoggy 🇨🇳 → BLG\n\n'
         'When asked who he wants to face first:\n\n"Definitely my Kang-ge" (ZmjjKK)\n\n'
         'Which reunion do you want to see first? 👀')
KEY = "x:2133240167129403448"


@pytest.fixture(scope="module")
def live_idx():
    people = json.loads((DATA / "roster_people.json").read_text("utf-8"))
    teams = json.loads((DATA / "roster_teams.json").read_text("utf-8"))
    return build_roster_index(people, teams)


def _s1mon_raw() -> dict:
    """What triage answered on prod, as the stored verdict shows it."""
    moves = [("ZmjjKK", "XLG", "joins XLG from EDG teammates reunion"), ("nobody", "Trace", "joins Trace on new team"),
             ("CHICHOO", "Trace", "joins Trace on new team"), ("Smoggy", "BLG", "joins BLG on new team")]
    return verdict(KEY, kind="STATEMENT", person="S1Mon", team="Any Questions Gaming", region="china",
                   category="official", certainty="confirmed", score=60,
                   other_stories=[{"kind": "SIGNING", "person": p, "team": t, "region": "china", "action": a,
                                   "new": True} for p, t, a in moves])


def test_s1mon_s_old_teammates_are_his_story_s_background(live_idx):
    v = triage.finish_verdict(_s1mon_raw(), item(KEY, "x:RocketBullets", S1MON),
                              {"key": "x:RocketBullets", "tier": "trusted_report"}, live_idx, 40)
    assert v["is_news"] and v["kind"] == "STATEMENT" and v["others"] == []


def test_a_former_team_is_no_story_but_other_teams_still_are():
    rrq = "RRQ reunite ex-Global Esports pair autumn and xavi8k under Faded for VCT Pacific 2027"
    assert splits.former_only(rrq, None, "Global Esports") and splits.former_only(rrq, "autumn", "Global Esports")
    assert not splits.former_only(rrq, "xavi8k", "RRQ")
    assert splits.former_only("All 4 RRQ changes: autumn (from GE), xavi8k (from GE)", None, "GE")
    assert splits.former_only("Sentinels' former coach kaplan joins G2", None, "Sentinels")
    assert not splits.former_only("Sentinels' former coach kaplan joins G2. Sentinels confirmed it.", None,
                                  "Sentinels")
    assert splits.former_only("S1Mon's former teammates ZmjjKK and Smoggy have moved on.", "Smoggy", "BLG")
    # Without a possessive the teammates are the story; "his teammates" are current ones; a round-up is news.
    assert not splits.former_only("Former teammates TenZ and Sick reunite at Sentinels", "Sick", "Sentinels")
    assert not splits.former_only("his teammates ZmjjKK and Smoggy", "Smoggy", None)
    roundup = "Done deals: Boaster to FNATIC, Leo to BBL Esports, Derke to Team Vitality"
    assert not any(splits.former_only(roundup, p, t) for p, t in (("Leo", "BBL Esports"), ("Derke", "Team Vitality")))
    # The list under "his 2024 EDG teammates ...:" ends at the blank line.
    [(a, b)] = splits.former_mates(S1MON)
    assert S1MON[a:b].startswith("His 2024 EDG teammates") and S1MON[a:b].rstrip().endswith("Smoggy 🇨🇳 → BLG")


def test_the_post_s_own_team_is_never_a_former_team(live_idx):
    """The rule only takes another team's story: one about the post's own team still joins its card."""
    others = [{"kind": "SIGNING", "person": "xavi8k", "team": "RRQ", "region": None, "action": "joins RRQ", "new": True},
              {"kind": "DEPARTURE", "person": "autumn", "team": "Global Esports", "region": None, "action": "leaves",
               "new": True}]
    rrq = "RRQ reunite ex-Global Esports pair autumn and xavi8k under Faded for VCT Pacific 2027"
    kept = splits.clean_others(others, text=rrq, person=None, team="RRQ", region=None)
    assert [(o["person"], o["team"]) for o in kept] == [("xavi8k", "RRQ")]
    # In someone else's post RRQ's move is another team's story and still a card; Global Esports is still not.
    kept = splits.clean_others(others, text="FNATIC sign Boaster. " + rrq, person="Boaster", team="FNATIC", region=None)
    assert [(o["person"], o["team"]) for o in kept] == [("xavi8k", "RRQ")]
    assert [(o["person"], o["team"]) for o in splits.clean_others(
        others[1:], text="FNATIC sign Boaster. autumn leaves Global Esports.", person="Boaster", team="FNATIC",
        region=None)] == [("autumn", "Global Esports")]
