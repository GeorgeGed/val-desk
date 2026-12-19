"""Intake lane, phase 5 (19 Dec 2026): a team name the triage model cut short.

RocketBullets' "ANY QUESTIONS GAMING 🇨🇳 HAVE QUALIFIED FOR VCT CN" came back from triage as team "Gaming" (its
stored verdict and focus), so #540, #541 and #543 read "Gaming 🇨🇳 have reportedly ..." and the dedupe took
"Gaming" and "Any Questions Gaming" for two clubs (#541's key "result|5cm|20806|t:gaming"). No code cut it: the
model did, and nothing put it back. news/triage.py full_team_name now does, from the post and the roster.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from desk import newslane
from news import splits, triage
from news.roster import build_roster_index
from tests.news.test_triage import item, verdict

DATA = Path(__file__).resolve().parents[2] / "data"
AQG = ("ANY QUESTIONS GAMING 🇨🇳 HAVE QUALIFIED FOR VCT CN\n\n5CM 🇨🇳 Duelist\nkoalanoob 🇨🇦 Flex\n"
       "S1Mon 🇹🇼 Initiator + IGL\nJuicy 🇸🇬 Controller\nYanggg 🇨🇳 Sentinel\n\nSunshine 🇨🇳 Head Coach\n"
       "ED101 🇨🇳 Staff\n\nCONGRATS https://t.co/4YclvmTe2G")
KEY = "x:2134184920146980991"
ROLES = [("Juicy", "Singapore", "controller"), ("Yanggg", "China", "sentinel"), ("5CM", "China", "duelist"),
         ("koalanoob", "Canada", "flex"), ("S1Mon", "Taiwan", "initiator and IGL")]


@pytest.fixture(scope="module")
def live_idx():
    people = json.loads((DATA / "roster_people.json").read_text("utf-8"))
    teams = json.loads((DATA / "roster_teams.json").read_text("utf-8"))
    return build_roster_index(people, teams)


def _prod_raw() -> dict:
    """What triage answered on prod, as the stored verdict shows: team "Gaming" and one story per player."""
    others = [{"kind": "REPORT", "person": p, "team": "Gaming", "region": "china", "new": True,
               "action": f"qualified for VCT China as player, {p} ({c}) {r}"} for p, c, r in ROLES]
    return verdict(KEY, kind="REPORT", person=None, team="Gaming", region="china", category="official",
                   certainty="reported", score=70, other_stories=others,
                   headline="Gaming have qualified for VCT China with a roster led by 5CM, Yanggg and S1Mon")


def test_the_aqg_post_names_its_team_in_full_and_is_one_story(live_idx):
    v = triage.finish_verdict(_prod_raw(), item(KEY, "x:RocketBullets", AQG),
                              {"key": "x:RocketBullets", "tier": "trusted_report"}, live_idx, 40)
    assert (v["is_news"], v["kind"], v["region"]) == (True, "REPORT", "china")
    assert [(s["kind"], s["name"], s["team_code"], s["flag"], s["verified"]) for s in v["subjects"]] == [
        ("team", "Any Questions Gaming", "AQ", "🇨🇳", True)]
    assert v["headline"] == "Any Questions Gaming have qualified for VCT China with a roster led by 5CM, Yanggg and S1Mon"
    assert [(o["person"], o["team"]) for o in v["others"]] == [(p, "Any Questions Gaming") for p, _, _ in ROLES]
    parts, members = splits.group(v["others"], kind=v["kind"], person=None, team=v["subjects"][0]["name"],
                                  same=lambda a, b: newslane.same_org(a, b, live_idx))
    assert (parts, members) == ([], [p for p, _, _ in ROLES])


def test_a_cut_name_is_written_out_only_when_the_post_and_the_roster_agree(live_idx):
    full = triage.full_team_name
    assert full("Gaming", AQG, live_idx) == full("Questions Gaming", AQG, live_idx) == "Any Questions Gaming"
    assert full("ANY QUESTIONS", AQG, live_idx) == "Any Questions Gaming"
    assert full("Gaming", "BILIBILI GAMING HAVE QUALIFIED", live_idx) == "Bilibili Gaming"
    # Two teams the name could be, or a post that does not write the team out: no guess, the name stays (so the
    # main story and its team's other stories keep one name and stay one card).
    assert full("Gaming", "Bilibili Gaming face JD Gaming in the final", live_idx) == "Gaming"
    assert full("Gaming", "AQ HAVE QUALIFIED FOR VCT CN", live_idx) == "Gaming"
    assert full("Esports", AQG, live_idx) == "Esports" and full("Team", AQG, live_idx) == "Team"
    # A name the roster knows, or one it does not that is not part of a rostered name, stays as it is.
    for name in ("Any Questions Gaming", "AQ", "Sentinels", "G2", "REIGNITED", "MIBR GC", "GG Esports"):
        assert full(name, AQG, live_idx) == name
    assert full(None, AQG, live_idx) is None
    # 18 Dec, erafps: "9z Globant 🇨🇱 takes map 1 from LEONES" came back as team "Globant".
    assert full("Globant", "9z Globant 🇨🇱 takes map 1 from LEONES 🌐", live_idx) == "9z Team"
    # The headline changes only where the team was cut, and not when it already names the team in full.
    raw = {"team": "Sentinels", "headline": "Gaming news: Sentinels sign zekken"}
    assert triage._full_names(raw, "SENTINELS SIGN ZEKKEN", live_idx) == raw
    raw = {"team": "Globant", "headline": "9z Globant take map 1 from LEONES"}
    assert triage._full_names(raw, "9z Globant 🇨🇱 takes map 1 from LEONES", live_idx) == {
        "team": "9z Team", "headline": "9z Globant take map 1 from LEONES"}


def test_the_one_card_names_the_lineup_with_the_flags_the_post_writes(live_idx):
    """No hold for a flag: the post writes each player's flag (news/draft.py _people_with_flags)."""
    from news import draft
    people, bare = draft._people_with_flags(draft.card_people({"people": [p for p, _, _ in ROLES]}), text=AQG,
                                            idx=live_idx)
    assert people == ["juicy 🇸🇬", "Yanggg 🇨🇳", "5CM 🇨🇳", "koalanoob 🇨🇦", "S1Mon 🇹🇼"] and bare == []
