"""A team's frames show the team as it is now (George's News column, 19 Dec 2026).

#544 "Rex Regum Qeon won their first match with the new roster" showed RRQ at Champions Paris, September 2025: a
press conference naming Kushy, crazyguy and coach Ewok (all gone) and the old lineup reacting onstage; xavi8k
joined on 12 Dec 2026. #533, the São Paulo Kickoff bracket, showed LOUD at Champions Shanghai (erde's back in
frame) and "Loud erde, Davih and lukxo" (August 2026): erde and lukxo have played for LEVIATÁN since 26 Nov, and
LOUD's new players since 4 Dec. The rule now (news/photos.py): no team frame or trophy lift from before the
team's current lineup (lineup_since), none naming someone who has left it (left_the_team), and one person
standing in for the team per card, never in both images (tests/core/test_photo_standins.py).

Captions are Riot's own, read from the cards on 19 Dec 2026, unless marked as made up."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
import requests

from news import photos as ph
from news.photos import pick_photos as real_pick_photos       # bound before tests/core's fake replaces it
from news.roster import build_roster_index
from tests.news.conftest import FakeResponse

REAL_STAGE, REAL_EVENTS = ph.STAGE_PHOTOS, ph.EVENT_PHOTOS
DATA = Path(__file__).resolve().parents[2] / "data"
NOW = datetime(2026, 12, 19, 11, 25, tzinfo=timezone.utc)
GLOBAL = "192820496@N05"


# ── the team as it is now ─────────────────────────────────────────────────────
TEAMS = [
    {"code": "RRQ", "name": "Rex Regum Qeon", "flag": "🇮🇩", "region": "pacific", "aliases": ["RRQ"]},
    {"code": "LOUD", "name": "LOUD", "flag": "🇧🇷", "region": "americas", "aliases": ["Loud"]},
    {"code": "LEV", "name": "LEVIATÁN", "flag": "🇨🇱", "region": "americas", "aliases": ["Leviatán", "Leviatan"]},
    {"code": "GAM", "name": "GAM Esports", "flag": "🇻🇳", "region": "pacific", "aliases": ["GAM"]},
    {"code": "SEN", "name": "Sentinels", "flag": "🇺🇸", "region": "americas", "aliases": []},
]


def person(handle, team, role="player", joined=None, status="active"):
    return {"handle": handle, "team_code": team, "role": role, "joined": joined, "squad_status": status,
            "flag": "", "flag_verified": False, "aliases": []}


PEOPLE = [  # the 19 Dec 2026 rows that matter
    person("xffero", "RRQ", status=None), person("Jemkin", "RRQ", status=None), person("Monyet", "RRQ", status=None),
    person("autumn", "RRQ"), person("xavi8k", "RRQ", joined="2026-12-12"),
    person("Faded", "RRQ", role="head coach", joined="2026-12-08"),
    person("pho", "RRQ", role="assistant coach", joined="2026-12-13"),
    person("Kushy", None, status=None), person("crazyguy", "GAM", joined="2026-11-27"),
    person("Ewok", "SEN", role="staff", status=None),
    person("DaviH", "LOUD"), person("tkzin", "LOUD"), person("artzin", "LOUD", joined="2026-12-04"),
    person("basic", "LOUD", joined="2026-12-04"), person("cortezia", "LOUD", joined="2026-12-04"),
    person("erde", "LEV", joined="2026-11-30"), person("lukxo", "LEV", joined="2026-11-30"),
    person("Neon", "LEV", status=None), person("bench", "LOUD", joined="2026-12-15", status="inactive"),
]

RRQ_PRESSER = ("PARIS, FRANCE - (L-R) Monyet, Xffero, Kushy, crazyguy, Jemkin, and coack Ewok of Rex Regum Qeon are "
               "seen in a press conference during VALORANT Champions Paris Group Stage Day 10 at Les Arènes de Grand "
               "Paris Sud on September 22, 2025 in Paris, France. (Photo by Riot Games)")
RRQ_REACT = ("PARIS, FRANCE - Rex Regum Qeon react onstage at VALORANT Champions Paris Group Stage Day 8 at Les Arènes "
             "de Grand Paris Sud on September 20, 2025 in Paris, France. (Photo by Riot Games)")
LOUD_STAGE = ("LOUD are seen onstage during VALORANT Champions Shanghai Grand Finals at Mercedes-Benz Arena on October "
              "18, 2026 in Shanghai, China (Photo by Riot Games)")
LOUD_HUG = ("Loud erde, Davih and lukxo at VCT Americas 2026 Stage 2 Playoffs Day 4 at Riot Games Arena in Los "
            "Angeles, CA on August 30, 2026")
# Made up: the new lineups, after they came together.
RRQ_NEW = ("xavi8k and Jemkin of Rex Regum Qeon react onstage during VCT Pacific Kickoff on January 15, 2027 in "
           "Bangkok, Thailand")
LOUD_NEW = ("LOUD are seen onstage during VCT Americas Kickoff at Riot Games Arena on January 16, 2027 in Los "
            "Angeles, CA")


@pytest.fixture
def idx():
    return build_roster_index([dict(p) for p in PEOPLE], [dict(t) for t in TEAMS])


def test_a_teams_lineup_is_as_new_as_its_newest_player(idx):
    rrq = ph._team_of("Rex Regum Qeon", None, idx)
    assert ph.lineup_since(rrq, idx) == ("2026-12-12", "xavi8k"), "coaches (pho, 13 Dec) are rarely in the frame"
    assert ph.lineup_since(ph._team_of("LOUD", None, idx), idx)[0] == "2026-12-04", "a benched player does not count"
    assert ph.lineup_since({"name": "Nobody", "code": "NOB"}, idx) == ("", "")


def test_a_caption_naming_someone_who_has_left_shows_a_lineup_that_is_gone(idx):
    rrq, loud = ph._team_of("RRQ", None, idx), ph._team_of("LOUD", None, idx)
    assert ph.left_the_team(RRQ_PRESSER, rrq, idx) == "Kushy"
    assert ph.left_the_team(LOUD_HUG, loud, idx) == "erde"
    assert ph.left_the_team(RRQ_NEW, rrq, idx) == ""
    assert ph.left_the_team(RRQ_REACT, rrq, idx) == "" and ph.left_the_team(LOUD_STAGE, loud, idx) == ""
    # Made up: a name the roster does not know proves nothing.
    assert ph.left_the_team("Jemkin and Zork of Rex Regum Qeon react onstage on May 1, 2027", rrq, idx) == ""


def frames(*rows: tuple[str, str, str]):
    return ph._collect([{"photos": {"photo": [
        {"id": pid, "owner": GLOBAL, "url_k": f"https://live.staticflickr.com/65535/{pid}_k.jpg", "width_k": "2048",
         "height_k": "1365", "tags": "", "description": {"_content": desc}, "title": "x", "datetaken": f"{day} 12:00:00"}
        for pid, desc, day in rows]}}], True)


def test_the_team_frames_of_544_and_533_are_not_the_team_now(idx):
    later = datetime(2027, 1, 20, tzinfo=timezone.utc)
    rrq = ph._team_of("RRQ", None, idx)
    notes: list[str] = []
    old = frames(("54804279202", RRQ_PRESSER, "2025-09-22"), ("54799969231", RRQ_REACT, "2025-09-20"))
    assert ph._team_photos(old, rrq, idx, NOW, 18, 24, "team:rex regum qeon", notes) == []
    assert notes == ["2 Riot frames of Rex Regum Qeon predate its current lineup (xavi8k joined on 2026-12-12), so "
                     "they were not used"]
    new = frames(("1", RRQ_NEW, "2027-01-15"))
    assert [c["flickr_id"] for c in ph._team_photos(old + new, rrq, idx, later, 18, 24, "team:rex regum qeon")] == ["1"]
    loud = ph._team_of("LOUD", None, idx)
    old = frames(("55596867021", LOUD_STAGE, "2026-10-18"), ("55498979331", LOUD_HUG, "2026-08-30"))
    assert ph._team_photos(old, loud, idx, NOW, 18, 24, "team:loud") == []
    new = frames(("2", LOUD_NEW, "2027-01-16"))
    assert [c["flickr_id"] for c in ph._team_photos(old + new, loud, idx, later, 18, 24, "team:loud")] == ["2"]


def test_without_join_dates_only_a_departed_name_drops_a_frame():
    people = [person("DaviH", "LOUD"), person("tkzin", "LOUD"), person("erde", "LEV"), person("lukxo", "LEV")]
    idx = build_roster_index(people, [dict(t) for t in TEAMS])
    loud = ph._team_of("LOUD", None, idx)
    notes: list[str] = []
    got = ph._team_photos(frames(("55596867021", LOUD_STAGE, "2026-10-18"), ("55498979331", LOUD_HUG, "2026-08-30")),
                          loud, idx, NOW, 18, 24, "team:loud", notes)
    assert [c["flickr_id"] for c in got] == ["55596867021"]
    assert notes == ["a LOUD frame names erde, who has left the team, so it was not used"]


def test_a_frame_naming_a_person_storys_own_player_shows_that_player_whatever_lineup_it_was(idx):
    # Made up in Riot's style: a story about Jemkin may show him with RRQ in 2025 (team_fits judged the day).
    jemkin = ph._person_of("Jemkin", None, idx)
    rrq = ph._team_of("RRQ", None, idx)
    shot = frames(("3", "(L-R) Jemkin and Kushy of Rex Regum Qeon react onstage at VALORANT Champions Paris on "
                        "September 20, 2025 in Paris, France", "2025-09-20"))
    assert ph._team_photos(shot, rrq, idx, NOW, 18, 24, "jemkin") == []
    assert [c["flickr_id"] for c in ph._team_photos(shot, rrq, idx, NOW, 18, 24, "jemkin", person=jemkin)] == ["3"]


class Flickr:
    def __init__(self, by_text: dict[str, list[dict]]) -> None:
        self.by_text = by_text

    def __call__(self, url, params=None, headers=None, timeout=None, **kw):
        got = [p for p in self.by_text.get(params.get("text") or "", []) if p["owner"] == params["user_id"]]
        return FakeResponse(200, {"stat": "ok", "photos": {"page": 1, "pages": 1, "perpage": 100,
                                                           "total": len(got), "photo": got}})


def raw(pid, desc, day, owner=GLOBAL):
    return {"id": pid, "owner": owner, "url_k": f"https://live.staticflickr.com/65535/{pid}_k.jpg", "width_k": "2048",
            "height_k": "1365", "tags": "", "description": {"_content": desc}, "title": "x",
            "datetaken": f"{day} 12:00:00"}


def test_544_a_new_roster_story_gets_the_logo_not_the_old_lineup(monkeypatch, idx):
    monkeypatch.setattr(ph, "_sleep", lambda s: None)
    monkeypatch.setattr(ph, "_throttled_until", 0.0)
    monkeypatch.setattr(ph, "STAGE_PHOTOS", REAL_STAGE)
    monkeypatch.setattr(ph, "EVENT_PHOTOS", REAL_EVENTS)
    monkeypatch.setattr(requests, "get", Flickr({"Rex Regum Qeon": [
        raw("54804279202", RRQ_PRESSER, "2025-09-22"), raw("54799969231", RRQ_REACT, "2025-09-20")]}))

    def logo(team):
        return {"src": "logo", "key": "logo:RRQ", "subject": "team:rex regum qeon", "title": "Rex Regum Qeon logo",
                "card_type": "logo", "gcs_key": "logo/RRQ-v-full.jpg", "gcs_thumb": "logo/RRQ-v-thumb.jpg",
                "url": "", "thumb": "", "event": ""}
    subjects = [{"kind": "team", "name": "Rex Regum Qeon", "team_code": "RRQ", "handle": None, "verified": True}]
    pick, _spend, _errors = real_pick_photos("k", subjects=subjects, primary="Rex Regum Qeon", second="", uses=[],
                                             now=NOW, idx=idx, item_key="x:544", logo_lookup=logo)
    assert pick["slot1"]["key"] == "logo:RRQ"
    assert pick["slot2"]["card_type"] == "stage", "an arena, never the 2025 lineup"
    assert "54804279202" not in {c.get("flickr_id") for c in pick["candidates"]}
    assert any("predate its current lineup (xavi8k joined on 2026-12-12)" in n for n in pick["notes"])


# ── the real roster, the real captions ────────────────────────────────────────
@pytest.fixture(scope="module")
def roster():
    people = json.loads((DATA / "roster_people.json").read_text("utf-8"))
    teams = json.loads((DATA / "roster_teams.json").read_text("utf-8"))
    out = build_roster_index(people, teams)
    out.update({"people": people, "teams": teams})
    return out


def test_on_the_19_dec_roster_the_four_team_frames_are_gone(roster):
    for team, rows in (("Rex Regum Qeon", [("54804279202", RRQ_PRESSER, "2025-09-22"),
                                           ("54799969231", RRQ_REACT, "2025-09-20")]),
                       ("LOUD", [("55596867021", LOUD_STAGE, "2026-10-18"),
                                 ("55498979331", LOUD_HUG, "2026-08-30")])):
        t = ph._team_of(team, None, roster)
        assert ph._team_photos(frames(*rows), t, roster, NOW, 18, 24, f"team:{team.lower()}") == [], team


# ── #533: what stands in when the team's frames are gone ──────────────────────
class Words:
    """flickr.photos.search: every photo whose caption has all the query's words (the account's own search)."""

    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows

    def __call__(self, url, params=None, headers=None, timeout=None, **kw):
        words = str(params.get("text") or params.get("tags") or "").lower().replace(",", " ").split()
        got = [p for p in self.rows if p["owner"] == params["user_id"] and words
               and all(w in p["description"]["_content"].lower() for w in words)]
        return FakeResponse(200, {"stat": "ok", "photos": {"page": 1, "pages": 1, "perpage": 100,
                                                           "total": len(got), "photo": got}})


DAVIH = [raw("55551775956", "DaviH of LOUD during VALORANT Champions Shanghai Features Day on September 20, 2026 in "
                            "Shanghai, China", "2026-09-20"),
         raw("55419583968", "DaviH of LOUD reacts onstage during VCT Americas Stage 2 on August 9, 2026 in Los "
                            "Angeles, CA", "2026-08-09")]
TKZIN = [raw("55580849330", "tkzin of LOUD reacts onstage during VALORANT Champions Shanghai Playoffs Day 4 at "
                            "Jing’an Sports Center on October 10, 2026 in Shanghai, China", "2026-10-10")]


def loud_pick(monkeypatch, idx, text=""):
    monkeypatch.setattr(ph, "_sleep", lambda s: None)
    monkeypatch.setattr(ph, "_throttled_until", 0.0)
    monkeypatch.setattr(ph, "STAGE_PHOTOS", REAL_STAGE)
    monkeypatch.setattr(ph, "EVENT_PHOTOS", REAL_EVENTS)
    monkeypatch.setattr(requests, "get", Words([raw("55596867021", LOUD_STAGE, "2026-10-18"),
                                                raw("55498979331", LOUD_HUG, "2026-08-30"), *DAVIH, *TKZIN]))
    subjects = [{"kind": "team", "name": "LOUD", "team_code": "LOUD", "handle": None, "verified": True}]
    got, _spend, _errors = real_pick_photos("k", subjects=subjects, primary="LOUD", second="", uses=[], now=NOW,
                                            idx=idx, item_key="x:533", text=text)
    return got


def test_533_a_lift_of_a_lineup_that_is_gone_does_not_stand_in_for_the_team(monkeypatch, idx):
    got = loud_pick(monkeypatch, idx, "Here is your #VCTAmericas Kickoff São Paulo bracket!")
    ids = {got["slot1"].get("flickr_id"), got["slot2"].get("flickr_id")} | \
        {c.get("flickr_id") for c in got["candidates"]}
    assert not ids & {"52367433551", "55595809232"}, "LOUD's 2022 and 2026 Champions lifts: other players"
    assert not ids & {"55596867021", "55498979331"}
    assert "LOUD's trophy lifts predate its current lineup (artzin joined on 2026-12-04), so they were not used" \
        in got["notes"]
    # Its players stand in, DaviH and tkzin both on LOUD now, one per card: image 2 is an event frame (19 Dec 2026:
    # the live re-pick gave coach Bati and Romanilly together).
    assert got["slot1"]["subject"] in ("davih", "tkzin") and got["slot2"]["card_type"] == "stage"


def test_a_story_about_the_games_history_still_gets_the_lift(monkeypatch, idx):
    got = loud_pick(monkeypatch, idx, "Throwback: LOUD's history at Champions")
    assert got["slot1"]["flickr_id"] in ("55595809232", "52367433551")
