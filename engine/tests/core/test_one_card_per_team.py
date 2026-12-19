"""Intake lane, phase 5 (19 Dec 2026): one card per team per post.

RocketBullets' "ANY QUESTIONS GAMING 🇨🇳 HAVE QUALIFIED FOR VCT CN" post (07:11:50 UTC) made drafts #538-#543,
one per player: triage listed each of the five players as a story of its own, and news/splits.py kept every
story that was not a roster move as a card of its own. Five were drafted in one tick; the sixth waited for the
next tick (maxDraftsPerTick 5). George: "look at the duplicates". Another team's story in the same post still
gets its own card (George, 14 Dec: "make them into different tweets").
"""
from __future__ import annotations

import pytest

from desk import board
from desk.store import ITEMS
from desk.tick import run_tick
from news import splits

AQG = ("ANY QUESTIONS GAMING 🇨🇳 HAVE QUALIFIED FOR VCT CN\n\n5CM 🇨🇳 Duelist\nkoalanoob 🇨🇦 Flex\n"
       "S1Mon 🇹🇼 Initiator + IGL\nJuicy 🇸🇬 Controller\nYanggg 🇨🇳 Sentinel\n\nSunshine 🇨🇳 Head Coach\n"
       "ED101 🇨🇳 Staff\n\nCONGRATS https://t.co/4YclvmTe2G")
AQG_ID = 2134184920146980991
FIVE = ["Juicy", "Yanggg", "5CM", "koalanoob", "S1Mon"]


def _items(desk):
    return {r["_id"]: r for r in desk.store.query(ITEMS, [])}


def _team(name: str) -> dict:
    return {"kind": "team", "name": name, "handle": None, "flag": "🇨🇳",
            "team_code": None if name == "Gaming" else "AQ"}


def _aqg_verdict(team: str, extra: list | None = None) -> dict:
    """The verdict triage stored on prod (team "Gaming"), or the one it makes now (news/triage.py full_team_name)."""
    others = [{"kind": "REPORT", "person": p, "team": team, "region": "china",
               "action": f"qualified for VCT China as player, {p}",
               "subjects": [{"kind": "person", "name": p, "handle": p, "team_code": "AQ"}, _team(team)]} for p in FIVE]
    return {"kind": "REPORT", "category": "official", "certainty": "reported", "score": 70, "region": "china",
            "subjects": [_team(team)], "others": others + list(extra or [])}


@pytest.mark.parametrize("team", ["Gaming", "Any Questions Gaming"])
def test_the_rocketbullets_post_is_one_card_naming_all_five(desk, fake, team):
    fake.x_items = [fake.item(AQG_ID, AQG, author="RocketBullets")]
    fake.verdicts = {f"x:{AQG_ID}": _aqg_verdict(team)}
    s = run_tick(desk)
    assert (s["drafted"], s.get("split", 0), s["joined"]) == (1, 0, 5)
    [call] = fake.calls["write_draft"]
    assert (call["focus"], call["text"], call["people"]) == (None, AQG, FIVE)
    assert len(board.get(desk, "/board/feed")["drafts"]) == 1
    assert not [k for k in _items(desk) if splits.SEP in k]


def test_another_team_in_the_same_post_still_gets_its_own_card(desk, fake):
    """One card per team: AQG's five players are one card, and a move by another team in the post is a second."""
    text = AQG + "\n\nAlso today: XLG sign ZmjjKK 🇨🇳 from EDG."
    xlg = {"kind": "SIGNING", "person": "ZmjjKK", "team": "XLG", "region": "china", "action": "ZmjjKK joins XLG",
           "subjects": [{"kind": "person", "name": "ZmjjKK", "handle": "ZmjjKK"}, {"kind": "team", "name": "XLG"}]}
    fake.x_items = [fake.item(AQG_ID, text, author="RocketBullets")]
    fake.verdicts = {f"x:{AQG_ID}": _aqg_verdict("Any Questions Gaming", extra=[xlg])}
    s = run_tick(desk)
    assert (s["drafted"], s["split"], s["joined"]) == (2, 1, 5)
    calls = {c["key"]: (c["focus"], c["people"]) for c in fake.calls["write_draft"]}
    assert calls == {
        f"x:{AQG_ID}": ({"kind": "REPORT", "team": "Any Questions Gaming", "region": "china", "people": FIVE}, FIVE),
        f"x:{AQG_ID}#1": ({"kind": "SIGNING", "person": "ZmjjKK", "team": "XLG", "region": "china",
                           "action": "ZmjjKK joins XLG"}, None)}
    assert len(board.get(desk, "/board/feed")["drafts"]) == 2
