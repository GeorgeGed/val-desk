"""Who may stand in when a card has no photo of its own subject (19 Dec 2026, after photos5 went live).

#514 "Sharks has left Xi Lai Gaming": no Riot photo of Sharks passed the identity rules, so image 1 was XLG's logo
card, and image 2 was "NoMan of Xi Lai Gaming" (Masters Santiago, Feb 2026), a teammate picked from the roster.
George would take him for Sharks. #533, the São Paulo Kickoff bracket (LOUD, chosen by the no-subject plan):
LOUD's frames are all from before its current lineup, so its people stood in, and the forced re-pick gave coach
Bati's solo trophy lift and Romanilly, two staff stand-ins on one card. Rotation chose them: every shoot of
DaviH and tkzin that Flickr returned had been shown before, Bati's and Romanilly's had not.

The rule now (news/photos.py): a story about one person never shows anyone else in their place; with no usable
photo of the person the card is their team's logo and an event frame. A team story may show one of its current
players (news.photos.current_player: not a coach, not staff, not benched) in the team's colours, in one image
only, and a pick made again or New photo never puts a second stand-in beside the first (photojobs.same_shoot).

Captions are Riot's own, read from the cards on 19 Dec 2026, unless marked as made up."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
import requests

from desk import logos, photojobs, photopick
from desk.drafts import get_draft, set_extras
from news import photos as ph
from news.photos import pick_photos as real_pick_photos       # bound before tests/core's fake replaces it
from news.roster import build_roster_index
from tests.news.conftest import FakeResponse

REAL_STAGE, REAL_EVENTS = ph.STAGE_PHOTOS, ph.EVENT_PHOTOS
DATA = Path(__file__).resolve().parents[2] / "data"
NOW = datetime(2026, 12, 19, 12, 16, tzinfo=timezone.utc)
GLOBAL, AMERICAS = "192820496@N05", "197181792@N06"

TEAMS = [
    {"code": "XLG", "name": "Xi Lai Gaming", "flag": "🇨🇳", "region": "china", "aliases": ["XLG", "XLG Esports"]},
    {"code": "LOUD", "name": "LOUD", "flag": "🇧🇷", "region": "americas", "aliases": ["Loud"]},
]


def person(handle, team, role="player", joined=None, status="active"):
    return {"handle": handle, "team_code": team, "role": role, "joined": joined, "squad_status": status,
            "flag": "", "flag_verified": False, "aliases": []}


PEOPLE = [  # the 19 Dec 2026 rows that matter
    person("NoMan", "XLG", status="inactive"), person("ZmjjKK", "XLG", joined="2026-12-01"),
    person("d4v41", "XLG", joined="2026-12-05"), person("steady", "XLG", role="staff", status=None),
    person("Sharks", "XLG", joined="2026-07-13"), person("happywei", "XLG", status=None),
    person("Bati", "LOUD", role="staff", status=None), person("DaviH", "LOUD"),
    person("Romanilly", "LOUD", role="staff", status=None), person("artzin", "LOUD", joined="2026-12-04"),
    person("tkzin", "LOUD"), person("bench", "LOUD", status="inactive"),
]


def raw(pid, desc, day, owner=GLOBAL):
    return {"id": pid, "owner": owner, "url_k": f"https://live.staticflickr.com/65535/{pid}_k.jpg", "width_k": "1365",
            "height_k": "2048", "tags": "", "description": {"_content": desc}, "title": "x",
            "datetaken": f"{day} 12:00:00"}


NOMAN = raw("55123247599", "NoMan of Xi Lai Gaming at VALORANT Masters Santiago on set during Features and B-roll in "
                           "Santiago, Chile", "2026-02-27")
# Made up: a teammate who is on XLG now, a coach, Sharks himself, and XLG's current lineup together.
ZMJJKK = raw("55600000101", "ZmjjKK of Xi Lai Gaming poses during the XLG media day on December 10, 2026 in "
                            "Shanghai, China", "2026-12-10")
STEADY = raw("55600000102", "Coach steady of Xi Lai Gaming looks on during the XLG media day on December 10, 2026 in "
                            "Shanghai, China", "2026-12-10")
SHARKS = raw("55600000103", "Sharks of Xi Lai Gaming reacts onstage during VCT China Stage 2 on August 2, 2026 in "
                            "Shanghai, China", "2026-08-02")
XLG_NOW = raw("55600000104", "Xi Lai Gaming celebrate onstage during the XLG media day on December 12, 2026 in "
                             "Shanghai, China", "2026-12-12")
XLG_TEAM = [NOMAN, ZMJJKK, STEADY]

BATI_LIFT = raw("55596950678", "Coach Bati of LOUD lifts the trophy onstage after being crowned champions of the "
                               "VALORANT Champions Shanghai Grand Finals at Mercedes-Benz Arena on October 18, 2026 in "
                               "Shanghai, China", "2026-10-18")
ROMANILLY = raw("55494725188", "LOUD Romanilly at VCT Americas 2026 Stage 2 Playoffs Day 2 at Riot Games Arena in Los "
                               "Angeles, CA on August 28 2026", "2026-08-28", owner=AMERICAS)
DAVIH = [raw("55551775956", "DaviH of LOUD during VALORANT Champions Shanghai Features Day on September 20, 2026 in "
                            "Shanghai, China", "2026-09-20"),
         raw("55419583968", "DaviH of LOUD reacts onstage during VCT Americas Stage 2 on August 9, 2026 in Los "
                            "Angeles, CA", "2026-08-09")]
TKZIN = [raw("55580849330", "tkzin of LOUD reacts onstage during VALORANT Champions Shanghai Playoffs Day 4 at "
                            "Jing’an Sports Center on October 10, 2026 in Shanghai, China", "2026-10-10")]
BENCH = [raw("55600000105", "bench of LOUD poses during VALORANT Champions Shanghai Features Day on September 20, 2026 "
                            "in Shanghai, China", "2026-09-20")]           # made up: a benched player
LOUD_PEOPLE = [*DAVIH, *TKZIN, BATI_LIFT, ROMANILLY, *BENCH]
# Every DaviH and tkzin shoot shown already, as on 19 Dec: rotation alone then put Bati's fresh one first.
SHOWN = [{"subject": s, "photo_key": f"u{i}", "shoot": shoot, "lane": "story", "used_at": "2026-12-16T13:10:00Z"}
         for i, (s, shoot) in enumerate([("davih", "valorantesports:2026-09-20"), ("davih", "valorantesports:2026-08-09"),
                                         ("tkzin", "valorantesports:2026-10-10")])]

SUBJECTS_514 = [{"kind": "person", "name": "Sharks", "handle": "Sharks", "team_code": "XLG", "verified": True},
                {"kind": "team", "name": "Xi Lai Gaming", "handle": None, "team_code": "XLG", "verified": True}]
LOUD_SUBJECTS = [{"kind": "team", "name": "LOUD", "team_code": "LOUD", "handle": None, "verified": True}]
XLG_SUBJECTS = [{"kind": "team", "name": "Xi Lai Gaming", "team_code": "XLG", "handle": None, "verified": True}]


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


@pytest.fixture
def idx():
    return build_roster_index([dict(p) for p in PEOPLE], [dict(t) for t in TEAMS])


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(ph, "_sleep", lambda s: None)
    monkeypatch.setattr(ph, "_throttled_until", 0.0)
    real_frames(monkeypatch)


def real_frames(monkeypatch):
    """The real arena and event frames (card_type "stage"); tests/core's desk fixture puts its own stock list in."""
    monkeypatch.setattr(ph, "STAGE_PHOTOS", REAL_STAGE)
    monkeypatch.setattr(ph, "EVENT_PHOTOS", REAL_EVENTS)


def logo_card(team: dict) -> dict:
    code = str(team.get("code") or "")
    return {"src": "logo", "key": f"logo:{code}", "subject": f"team:{team['name'].lower()}",
            "title": f"{team['name']} logo", "event": "", "card_type": "logo", "gcs_key": f"logo/{code}-v-full.jpg",
            "gcs_thumb": f"logo/{code}-v-thumb.jpg", "url": "", "thumb": ""}


def pick(monkeypatch, idx, rows, **kw):
    monkeypatch.setattr(requests, "get", Words(rows))
    args = {"subjects": SUBJECTS_514, "primary": "Sharks", "second": "Xi Lai Gaming", "uses": [], "now": NOW,
            "idx": idx, "item_key": "x:514", "lp_lookup": lambda people, team: []}
    args.update(kw)
    got, _spend, _errors = real_pick_photos("k", **args)
    return got


def who(c: dict | None) -> str:
    """Whose face a choice shows: "" for an event frame or a logo card (those carry the story's subject)."""
    c = c or {}
    return "" if c.get("card_type") in ("stage", "logo") else str(c.get("subject") or "")


def everyone(got: dict) -> set[str]:
    return {who(c) for c in [got["slot1"], got["slot2"], *got["candidates"]]} - {""}


# ── a story about one person ──────────────────────────────────────────────────
def test_514_with_no_photo_of_sharks_no_teammate_stands_in_for_him(monkeypatch, idx):
    got = pick(monkeypatch, idx, XLG_TEAM)
    assert got["slot1"]["card_type"] == got["slot2"]["card_type"] == "stage", "an event frame, never NoMan"
    assert got["slot1"]["flickr_id"] != got["slot2"]["flickr_id"]
    assert not everyone(got) & {"noman", "zmjjkk", "steady"}, "nobody else is even a candidate"
    assert "no Riot photo of Sharks passed the identity rules" in " ".join(got["notes"])
    # Nor anyone the post names: in passing, or as the copy's image 2. Alone on the card, they would read as Sharks.
    for kw in ({"background": ["ZmjjKK"]}, {"second": "ZmjjKK"}):
        got = pick(monkeypatch, idx, XLG_TEAM, **kw)
        assert who(got["slot1"]) == who(got["slot2"]) == "", kw


def test_514_on_the_desk_is_xlgs_logo_and_an_event_frame(desk, monkeypatch, idx):
    monkeypatch.setattr(ph, "pick_photos", real_pick_photos)          # tests/core's fake stands in otherwise
    real_frames(monkeypatch)
    monkeypatch.setattr(requests, "get", Words(XLG_TEAM))
    doc = {"id": 514, "itemKey": "x:514", "photoSubject": "Sharks", "secondSubject": "Xi Lai Gaming",
           "subjects": SUBJECTS_514, "photoPeople": [], "lane": "news", "title": "Sharks leaves XLG Esports"}
    lane = photopick.PhotoLane(desk, NOW)
    lane.lp_lookup = lambda people, team: []
    got, _spend, _errors = lane.pick("k", doc, None, None, uses=[], idx=idx)
    assert (got["slot1"]["src"], got["slot1"]["key"]) == ("logo", "logo:XLG")
    assert got["slot2"]["card_type"] == "stage"


def test_a_team_frame_without_the_person_is_not_their_photo_either(monkeypatch, idx):
    # XLG's lineup now, without Sharks: the faces would read as his. The card is XLG's logo and an event frame.
    got = pick(monkeypatch, idx, XLG_TEAM + [XLG_NOW])
    assert got["slot1"]["card_type"] == got["slot2"]["card_type"] == "stage"
    assert "55600000104" not in {c.get("flickr_id") for c in [got["slot1"], got["slot2"], *got["candidates"]]}


def test_with_one_photo_of_sharks_image_2_is_never_a_teammate(monkeypatch, idx):
    got = pick(monkeypatch, idx, XLG_TEAM + [SHARKS])
    assert got["slot1"]["flickr_id"] == "55600000103"
    assert got["slot2"]["card_type"] == "stage", "the arena (the desk's logo card), never NoMan or ZmjjKK"
    assert not everyone(got) & {"noman", "zmjjkk", "steady"}


def test_with_one_photo_of_sharks_his_teams_frame_is_still_image_2(monkeypatch, idx):
    # Image 1 shows Sharks, so XLG as it is now is the team, not someone in his place.
    got = pick(monkeypatch, idx, XLG_TEAM + [SHARKS, XLG_NOW])
    assert (got["slot1"]["flickr_id"], got["slot2"]["flickr_id"]) == ("55600000103", "55600000104")


# ── a team story ──────────────────────────────────────────────────────────────
def loud(monkeypatch, idx, **kw):
    args = {"subjects": LOUD_SUBJECTS, "primary": "LOUD", "second": "", "item_key": "x:533", "uses": SHOWN,
            "text": "Here is your #VCTAmericas Kickoff São Paulo bracket!"}
    args.update(kw)
    return pick(monkeypatch, idx, LOUD_PEOPLE, **args)


def test_533_one_current_player_stands_in_never_a_coach_and_never_two(monkeypatch, idx):
    got = loud(monkeypatch, idx)
    assert got["slot1"]["subject"] in ("davih", "tkzin"), "a player on LOUD now, though Bati's shoot is fresher"
    assert got["slot2"]["card_type"] == "stage", "one stand-in: image 2 is an event frame, not a second player"
    assert not everyone(got) & {"bati", "romanilly", "bench"}, "coaches, staff and benched players never stand in"


def test_533_a_stand_in_carries_every_stand_in_so_a_second_one_is_refused_later(monkeypatch, idx):
    got = loud(monkeypatch, idx)
    one = got["slot1"]
    assert one["passing"] is True and set(one["crew"]) == {"davih", "artzin", "tkzin"}
    other = next(c for c in got["candidates"] if c.get("subject") not in ("", one["subject"]) and who(c))
    assert other["crew"] == one["crew"]
    slot = {"src": "flickr", "flickrId": one["flickr_id"], "subject": one["subject"], "shoot": one["shoot"]}
    assert photojobs.same_shoot(other, slot), "a second stand-in never goes beside the first"
    assert not photojobs.same_shoot(other, {"src": "logo", "key": "logo:LOUD", "subject": "team:loud"})
    assert not photojobs.same_shoot(other, {"src": "stock", "cardType": "stage", "flickrId": "1", "subject": ""})
    assert photojobs.lean_choice(other)["crew"] == one["crew"], "stored with the candidates for New photo"


def test_a_team_story_with_its_logo_shows_one_current_player_on_image_2(monkeypatch, idx):
    got = pick(monkeypatch, idx, XLG_TEAM, subjects=XLG_SUBJECTS, primary="Xi Lai Gaming", second="",
               item_key="x:xlg", logo_lookup=logo_card)
    assert got["slot1"]["key"] == "logo:XLG"
    assert got["slot2"]["subject"] == "zmjjkk", "on XLG now; NoMan is benched, steady a coach"
    # No current player with a photo: the logo and an event frame.
    got = pick(monkeypatch, idx, [NOMAN, STEADY], subjects=XLG_SUBJECTS, primary="Xi Lai Gaming", second="",
               item_key="x:xlg", logo_lookup=logo_card)
    assert got["slot1"]["key"] == "logo:XLG" and got["slot2"]["card_type"] == "stage"


def test_a_stand_in_is_a_recent_photo_in_the_teams_colours(monkeypatch, idx):
    # Made up: happywei with XLG almost three years ago (tier 2). A stand-in is seen as one of the team now.
    old = raw("55600000106", "happywei of Xi Lai Gaming reacts onstage during VCT China Stage 1 on March 9, 2024 in "
                             "Shanghai, China", "2024-03-09")
    got = pick(monkeypatch, idx, [NOMAN, STEADY, old], subjects=XLG_SUBJECTS, primary="Xi Lai Gaming", second="",
               item_key="x:xlg", logo_lookup=logo_card)
    assert got["slot1"]["key"] == "logo:XLG" and got["slot2"]["card_type"] == "stage"


# ── a pick made again, and New photo ──────────────────────────────────────────
def _slot(row: dict, subject: str) -> dict:
    return {"src": "flickr", "flickrId": row["id"], "url": row["url_k"], "thumb": row["url_k"], "subject": subject,
            "shoot": f"valorantesports:{row['datetaken'][:10]}", "cardType": "", "v": 1,
            "has": {"full": True, "thumb": True}, "keys": {"full": f"photos/{row['id']}.jpg",
                                                          "thumb": f"photos/{row['id']}t.jpg"}}


def _arena() -> dict:
    return {"src": "stock", "cardType": "stage", "flickrId": "55347802", "key": "stage-2", "subject": "",
            "url": "https://live.staticflickr.com/65535/55347802_k.jpg", "thumb": "", "v": 1,
            "has": {"full": True, "thumb": True}, "keys": {"full": "stock/2.jpg", "thumb": "stock/2t.jpg"}}


def test_a_pick_made_again_never_puts_a_second_stand_in_over_the_event_frame(desk, monkeypatch, idx):
    from desk.tick import Tick
    from tests.core.conftest import make_draft
    monkeypatch.setattr(ph, "pick_photos", real_pick_photos)
    real_frames(monkeypatch)
    monkeypatch.setattr(logos, "manifest", lambda: {})                 # no logo card: the stand-in branch
    monkeypatch.setattr(requests, "get", Words(LOUD_PEOPLE))
    doc = make_draft(desk, title="LOUD's Kickoff bracket", caption="LOUD's Kickoff bracket", photoSubject="LOUD",
                     secondSubject="", subjects=LOUD_SUBJECTS, photos={"1": _slot(DAVIH[0], "davih"), "2": _arena()})
    t = Tick(desk, NOW)
    t.idx, t._uses = idx, []
    t.photo_lane().lp_lookup = lambda people, team: []
    t._pick_again(get_draft(desk, doc["id"]), force=False)
    got = get_draft(desk, doc["id"])["photos"]
    assert got["1"]["flickrId"] == "55551775956" and got["2"]["flickrId"] == "55347802", "tkzin never joins DaviH"


def test_new_photo_never_puts_a_second_stand_in_beside_the_first(desk):
    from tests.core.conftest import make_draft
    crew = ["davih", "tkzin"]
    tk = {"src": "flickr", "flickr_id": "55580849330", "url": "u", "subject": "tkzin", "passing": True, "crew": crew,
          "shoot": "valorantesports:2026-10-10"}
    arena = {"src": "stock", "card_type": "stage", "flickr_id": "55347801", "key": "stage-1", "url": "a"}
    doc = make_draft(desk, photoSubject="LOUD", subjects=LOUD_SUBJECTS,
                     photos={"1": _slot(DAVIH[0], "davih"), "2": _arena()})
    set_extras(desk, doc["id"], {"candidates": [tk, arena]})
    assert photojobs.next_candidate(desk, get_draft(desk, doc["id"]), "2")["key"] == "stage-1"


# ── who counts as a current player ────────────────────────────────────────────
def test_a_current_player_plays_for_the_team_now():
    assert ph.current_player({"role": "player", "squad_status": "active"})
    assert ph.current_player({"role": "Sub", "squad_status": None}), "a blank status is not a benching"
    assert not ph.current_player({"role": "player", "squad_status": "inactive"})
    assert not ph.current_player({"role": "inactive", "squad_status": None})
    for role in ("staff", "head coach", "assistant coach", "performance coach", "manager", "streamer", "owner"):
        assert not ph.current_player({"role": role, "squad_status": "active"}), role


@pytest.fixture(scope="module")
def roster():
    people = json.loads((DATA / "roster_people.json").read_text("utf-8"))
    return {str(p.get("handle")): p for p in people}


def test_on_the_19_dec_roster(roster):
    assert not ph.current_player(roster["NoMan"]), "benched at XLG"
    assert not ph.current_player(roster["Bati"]) and not ph.current_player(roster["Romanilly"]), "LOUD staff"
    assert ph.current_player(roster["Jemkin"]), "RRQ's Jemkin (blank status, active on Liquipedia): #544 is unchanged"
    assert ph.current_player(roster["DaviH"]) and ph.current_player(roster["ZmjjKK"])
