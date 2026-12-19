"""Who may stand in when a card has no photo of its own subject (19 Dec 2026, after photos5 went live).

George's chain (14 Dec, docs/lanes/photos2.md), per slot: the subject's own photos, then teammates and the team,
then coach and org staff, then the event or league, then recent VCT events. Two cards broke it:
#514 "Sharks has left Xi Lai Gaming": no Riot photo of Sharks passed the identity rules, so image 1 was XLG's logo
card and image 2 "NoMan of Xi Lai Gaming" (Masters Santiago, Feb 2026), benched: not a teammate now. #533, the São
Paulo Kickoff bracket (LOUD, chosen by the no-subject plan): LOUD's frames all predate its current lineup, so its
people stood in, and the forced re-pick gave coach Bati's solo trophy lift and Romanilly, two stand-ins on one card.

The rule now (news/photos.py): the chain stays in every lane. A stand-in is current (news.photos.current_member: a
player or sub not benched, a coach or staff member not marked inactive), in a photo naming the team from the last
18 months, and there is one per card: a pick made again or New photo never puts a second beside the first
(photojobs.same_shoot). ONE_PERSON_NO_PHOTO_LOGO_ONLY is on since George said yes (19 Dec 2026: "yes switch it to
logo - the arena shots suck we need alternatives"): a story about one person with no usable photo of them gets their
team's logo card and an event frame, nobody else's face. The tests of his 14 Dec chain turn it off (old_chain).

Captions are Riot's own, read from the cards on 19 Dec 2026, unless marked as made up."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
import requests

from desk import photojobs, photopick, stats
from desk import logos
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


PEOPLE = [  # the 19 Dec 2026 rows that matter, and a former coach (made up: hvoya left on 13 Oct 2026)
    person("NoMan", "XLG", status="inactive"), person("ZmjjKK", "XLG", joined="2026-12-01"),
    person("d4v41", "XLG", joined="2026-12-05"), person("steady", "XLG", role="staff", status=None),
    person("Sharks", "XLG", joined="2026-07-13"), person("happywei", "XLG", status=None),
    person("hvoya", "XLG", role="head coach", status="inactive"),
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
# Made up: teammates who are on XLG now, its coach, Sharks himself, XLG's current lineup together, a former coach.
ZMJJKK = raw("55600000101", "ZmjjKK of Xi Lai Gaming poses during the XLG media day on December 10, 2026 in "
                            "Shanghai, China", "2026-12-10")
STEADY = raw("55600000102", "Coach steady of Xi Lai Gaming looks on during the XLG media day on December 10, 2026 in "
                            "Shanghai, China", "2026-12-10")
SHARKS = raw("55600000103", "Sharks of Xi Lai Gaming reacts onstage during VCT China Stage 2 on August 2, 2026 in "
                            "Shanghai, China", "2026-08-02")
XLG_NOW = raw("55600000104", "Xi Lai Gaming celebrate onstage during the XLG media day on December 12, 2026 in "
                             "Shanghai, China", "2026-12-12")
D4V41 = raw("55600000107", "d4v41 of Xi Lai Gaming poses during the XLG media day on December 10, 2026 in "
                           "Shanghai, China", "2026-12-10")
HVOYA = raw("55600000108", "Coach hvoya of Xi Lai Gaming looks on during VCT China Stage 2 on August 2, 2026 in "
                           "Shanghai, China", "2026-08-02")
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


@pytest.fixture
def logo_only(monkeypatch):
    """The switch on (the default since 19 Dec): "logo plus arena" for a story about one person with no photo of them."""
    monkeypatch.setattr(ph, "ONE_PERSON_NO_PHOTO_LOGO_ONLY", True)


@pytest.fixture
def old_chain(monkeypatch):
    """The switch off: George's 14 Dec chain, a current teammate or the team's own frame for that story."""
    monkeypatch.setattr(ph, "ONE_PERSON_NO_PHOTO_LOGO_ONLY", False)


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


def team_pick(monkeypatch, idx, rows):
    return pick(monkeypatch, idx, rows, subjects=XLG_SUBJECTS, primary="Xi Lai Gaming", second="", item_key="x:xlg",
                logo_lookup=logo_card)


# ── a story about one person, by George's chain (the switch off) ──────────────
def test_the_switch_is_on():
    assert ph.ONE_PERSON_NO_PHOTO_LOGO_ONLY is True, "George, 19 Dec 2026: 'yes switch it to logo'"


def test_514_one_current_teammate_stands_in_never_noman(monkeypatch, idx, old_chain):
    got = pick(monkeypatch, idx, XLG_TEAM)
    assert got["slot1"]["card_type"] == "stage", "no Riot photo of Sharks: the arena, which the desk makes XLG's logo"
    assert got["slot2"]["subject"] == "zmjjkk", "a teammate on XLG now, before its coach steady"
    assert "noman" not in everyone(got), "benched at XLG: never a stand-in, not even a candidate"
    assert got["slot2"]["passing"] is True and "zmjjkk" in got["slot2"]["crew"] and "noman" not in got["slot2"]["crew"]


def test_514_on_the_desk_is_xlgs_logo_and_a_current_teammate(desk, monkeypatch, idx, old_chain):
    monkeypatch.setattr(ph, "pick_photos", real_pick_photos)          # tests/core's fake stands in otherwise
    real_frames(monkeypatch)
    monkeypatch.setattr(requests, "get", Words(XLG_TEAM))
    lane = photopick.PhotoLane(desk, NOW)
    lane.lp_lookup = lambda people, team: []
    got, _spend, _errors = lane.pick("k", doc_514(), None, None, uses=[], idx=idx)
    assert (got["slot1"]["src"], got["slot1"]["key"]) == ("logo", "logo:XLG")
    assert got["slot2"]["subject"] == "zmjjkk"


def doc_514() -> dict:
    return {"id": 514, "itemKey": "x:514", "photoSubject": "Sharks", "secondSubject": "Xi Lai Gaming",
            "subjects": SUBJECTS_514, "photoPeople": [], "lane": "news", "title": "Sharks leaves XLG Esports"}


def test_with_no_photo_of_sharks_xlgs_own_frame_comes_before_a_teammate(monkeypatch, idx, old_chain):
    # "Teammates and the team": XLG's lineup now on image 1, one teammate on image 2.
    got = pick(monkeypatch, idx, XLG_TEAM + [XLG_NOW])
    assert (got["slot1"]["flickr_id"], got["slot2"]["subject"]) == ("55600000104", "zmjjkk")


def test_with_a_photo_of_sharks_image_2_is_one_current_teammate(monkeypatch, idx):
    got = pick(monkeypatch, idx, XLG_TEAM + [SHARKS])
    assert (got["slot1"]["flickr_id"], got["slot2"]["subject"]) == ("55600000103", "zmjjkk")
    assert "noman" not in everyone(got)


def test_the_copys_second_subject_is_its_image_2_not_a_stand_in(monkeypatch, idx):
    # Made up: "ZmjjKK replaces Sharks", the copy choosing ZmjjKK for image 2. He is in the story, not in its place.
    got = pick(monkeypatch, idx, XLG_TEAM + [SHARKS, D4V41], second="ZmjjKK")
    assert got["slot2"]["subject"] == "zmjjkk" and "crew" not in got["slot2"] and not got["slot2"].get("passing")


def test_with_no_current_teammate_a_current_coach_stands_in(monkeypatch, idx, old_chain):
    got = pick(monkeypatch, idx, [NOMAN, STEADY, HVOYA])
    assert got["slot1"]["card_type"] == "stage" and got["slot2"]["subject"] == "steady", "George's step 3"
    got = pick(monkeypatch, idx, [NOMAN, HVOYA])
    assert who(got["slot1"]) == who(got["slot2"]) == "", "hvoya left XLG in October: never a stand-in"


# ── the switch on: logo plus arena, no stand-in ───────────────────────────────
def test_switch_on_514_is_the_logo_and_an_event_frame(monkeypatch, idx, logo_only):
    got = pick(monkeypatch, idx, XLG_TEAM + [D4V41])
    assert got["slot1"]["card_type"] == got["slot2"]["card_type"] == "stage"
    assert got["slot1"]["flickr_id"] != got["slot2"]["flickr_id"]
    assert not everyone(got), "nobody else's face, not even as a candidate"
    # Nor XLG's lineup without him, nor anyone the post names in passing.
    got = pick(monkeypatch, idx, XLG_TEAM + [XLG_NOW], background=["ZmjjKK"])
    assert who(got["slot1"]) == who(got["slot2"]) == "" and not everyone(got)


def test_switch_on_514_on_the_desk_is_xlgs_logo_and_an_event_frame(desk, monkeypatch, idx, logo_only):
    monkeypatch.setattr(ph, "pick_photos", real_pick_photos)
    real_frames(monkeypatch)
    monkeypatch.setattr(requests, "get", Words(XLG_TEAM))
    lane = photopick.PhotoLane(desk, NOW)
    lane.lp_lookup = lambda people, team: []
    got, _spend, _errors = lane.pick("k", doc_514(), None, None, uses=[], idx=idx)
    assert got["slot1"]["key"] == "logo:XLG" and got["slot2"]["card_type"] == "stage"


def test_switch_on_a_photo_of_sharks_keeps_the_chain(monkeypatch, idx, logo_only):
    # The switch is for a card with no photo of its person: with Sharks on image 1, a teammate is the team.
    got = pick(monkeypatch, idx, XLG_TEAM + [SHARKS])
    assert (got["slot1"]["flickr_id"], got["slot2"]["subject"]) == ("55600000103", "zmjjkk")


def test_switch_on_a_team_story_keeps_its_stand_in(monkeypatch, idx, logo_only):
    got = team_pick(monkeypatch, idx, XLG_TEAM)
    assert got["slot1"]["key"] == "logo:XLG" and got["slot2"]["subject"] == "zmjjkk"


# ── a team story ──────────────────────────────────────────────────────────────
def loud(monkeypatch, idx, **kw):
    args = {"subjects": LOUD_SUBJECTS, "primary": "LOUD", "second": "", "item_key": "x:533", "uses": SHOWN,
            "text": "Here is your #VCTAmericas Kickoff São Paulo bracket!"}
    args.update(kw)
    return pick(monkeypatch, idx, LOUD_PEOPLE, **args)


def test_533_one_stand_in_per_card(monkeypatch, idx):
    got = loud(monkeypatch, idx)
    # LOUD's coaches Bati and Romanilly are current (Liquipedia, 19 Dec), and their shoots are the fresh ones.
    assert got["slot1"]["subject"] in ("bati", "romanilly")
    assert got["slot2"]["card_type"] == "stage", "never a second stand-in beside the first"
    assert "bench" not in everyone(got), "a benched player never stands in"
    got = loud(monkeypatch, idx, uses=[])
    assert got["slot1"]["subject"] in ("davih", "tkzin") and got["slot2"]["card_type"] == "stage", \
        "nothing shown yet: a player before the coaches, still one"


def test_533_a_stand_in_carries_every_stand_in_so_a_second_one_is_refused_later(monkeypatch, idx):
    got = loud(monkeypatch, idx)
    one = got["slot1"]
    assert one["passing"] is True and set(one["crew"]) == {"davih", "artzin", "tkzin", "bati", "romanilly"}
    other = next(c for c in got["candidates"] if c.get("subject") not in ("", one["subject"]) and who(c))
    assert other["crew"] == one["crew"]
    slot = {"src": "flickr", "flickrId": one["flickr_id"], "subject": one["subject"], "shoot": one["shoot"]}
    assert photojobs.same_shoot(other, slot), "a second stand-in never goes beside the first"
    assert not photojobs.same_shoot(other, {"src": "logo", "key": "logo:LOUD", "subject": "team:loud"})
    assert not photojobs.same_shoot(other, {"src": "stock", "cardType": "stage", "flickrId": "1", "subject": ""})
    assert photojobs.lean_choice(other)["crew"] == one["crew"], "stored with the candidates for New photo"


def test_a_team_story_with_its_logo_shows_one_current_stand_in_on_image_2(monkeypatch, idx):
    got = team_pick(monkeypatch, idx, XLG_TEAM)
    assert got["slot1"]["key"] == "logo:XLG" and got["slot2"]["subject"] == "zmjjkk", "a player before the coach"
    got = team_pick(monkeypatch, idx, [NOMAN, STEADY])
    assert got["slot1"]["key"] == "logo:XLG" and got["slot2"]["subject"] == "steady", "no current player: its coach"
    got = team_pick(monkeypatch, idx, [NOMAN, HVOYA])
    assert got["slot1"]["key"] == "logo:XLG" and got["slot2"]["card_type"] == "stage", "benched, gone: the arena"


def test_a_stand_in_is_a_recent_photo_in_the_teams_colours(monkeypatch, idx):
    # Made up: happywei with XLG almost three years ago (tier 2). A stand-in is seen as one of the team now.
    old = raw("55600000106", "happywei of Xi Lai Gaming reacts onstage during VCT China Stage 1 on March 9, 2024 in "
                             "Shanghai, China", "2024-03-09")
    got = team_pick(monkeypatch, idx, [NOMAN, old])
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


def _tick(desk, monkeypatch, idx, rows):
    from desk.tick import Tick
    monkeypatch.setattr(ph, "pick_photos", real_pick_photos)
    real_frames(monkeypatch)
    monkeypatch.setattr(requests, "get", Words(rows))
    t = Tick(desk, NOW)
    t.idx, t._uses = idx, []
    t.photo_lane().lp_lookup = lambda people, team: []
    return t


@pytest.mark.parametrize("art", [False, True])
def test_a_pick_made_again_never_puts_a_second_stand_in_over_the_event_frame(desk, monkeypatch, idx, art):
    from tests.core.conftest import make_draft
    monkeypatch.setattr(ph, "EVENT_ART_FRAMES", art)
    monkeypatch.setattr(logos, "manifest", lambda: {})                 # no logo card: the stand-in branch
    t = _tick(desk, monkeypatch, idx, LOUD_PEOPLE)
    doc = make_draft(desk, title="LOUD's Kickoff bracket", caption="LOUD's Kickoff bracket", photoSubject="LOUD",
                     secondSubject="", subjects=LOUD_SUBJECTS, photos={"1": _slot(DAVIH[0], "davih"), "2": _arena()})
    t._pick_again(get_draft(desk, doc["id"]), force=False)
    got = get_draft(desk, doc["id"])["photos"]
    # Bati never joins DaviH. With news.photos.EVENT_ART_FRAMES on (photos8) the arena gives way to the São Paulo
    # Kickoff's own art (the card names the Kickoff, LOUD plays in the Americas); off, the arena stays.
    want = "art:VCT27-AMER-KO" if art else "stage"
    assert got["1"]["flickrId"] == "55551775956" and want in (got["2"]["key"], got["2"].get("cardType")), \
        "Bati never joins DaviH"


def test_a_pick_made_again_never_puts_a_second_teammate_over_the_logo(desk, monkeypatch, idx, old_chain):
    # #514 on the desk: XLG's logo and d4v41. Picked again, ZmjjKK comes first; he never replaces the logo.
    from tests.core.conftest import make_draft
    t = _tick(desk, monkeypatch, idx, XLG_TEAM + [D4V41])
    logo = photojobs.ready_slot(desk, logos.choice(desk, "XLG"), 1)
    doc = make_draft(desk, title="Sharks leaves XLG Esports", caption="Sharks has left Xi Lai Gaming",
                     photoSubject="Sharks", secondSubject="Xi Lai Gaming", subjects=SUBJECTS_514,
                     photos={"1": logo, "2": _slot(D4V41, "d4v41")})
    pick, _changed = t._pick_again(get_draft(desk, doc["id"]), force=False)
    assert pick["slot2"]["subject"] == "zmjjkk"
    got = get_draft(desk, doc["id"])["photos"]
    assert (got["1"]["key"], got["2"]["flickrId"]) == ("logo:XLG", "55600000107")


def test_new_photo_never_puts_a_second_stand_in_beside_the_first(desk):
    from tests.core.conftest import make_draft
    crew = ["bati", "davih", "tkzin"]
    tk = {"src": "flickr", "flickr_id": "55580849330", "url": "u", "subject": "tkzin", "passing": True, "crew": crew,
          "shoot": "valorantesports:2026-10-10"}
    arena = {"src": "stock", "card_type": "stage", "flickr_id": "55347801", "key": "stage-1", "url": "a"}
    doc = make_draft(desk, photoSubject="LOUD", subjects=LOUD_SUBJECTS,
                     photos={"1": _slot(BATI_LIFT, "bati"), "2": _arena()})
    set_extras(desk, doc["id"], {"candidates": [tk, arena]})
    assert photojobs.next_candidate(desk, get_draft(desk, doc["id"]), "2")["key"] == "stage-1"


def loud_card(desk, photos: dict) -> dict:
    from tests.core.conftest import make_draft
    return make_draft(desk, title="LOUD's Kickoff bracket", caption="LOUD's Kickoff bracket", photoSubject="LOUD",
                      secondSubject="", subjects=LOUD_SUBJECTS, photos=photos)


def stand_in(row: dict, subject: str) -> dict:
    """A choice news.photos marked as standing in for LOUD."""
    return {"src": "flickr", "flickr_id": row["id"], "url": row["url_k"], "thumb": row["url_k"], "subject": subject,
            "shoot": f"valorantesports:{row['datetaken'][:10]}", "owner": row["owner"], "passing": True,
            "crew": ["artzin", "bati", "davih", "romanilly", "tkzin"]}


def no_one(slot: dict | None, key: str = "cardType") -> bool:
    """Nobody in it: the event's own art (photos8: the card names the São Paulo Kickoff) or an arena frame."""
    return isinstance(slot, dict) and slot.get(key) in ("stage", "art")


def test_a_forced_re_pick_drops_both_stand_ins_and_picks_the_card_from_scratch(desk, monkeypatch, idx):
    # #533 as the live re-pick left it: coach Bati and Romanilly, two stand-ins.
    monkeypatch.setattr(logos, "manifest", lambda: {})                 # LOUD came from the no-subject plan: no logo
    t = _tick(desk, monkeypatch, idx, LOUD_PEOPLE)
    doc = loud_card(desk, {"1": _slot(BATI_LIFT, "bati"), "2": _slot(ROMANILLY, "romanilly")})
    pick, changed = t._pick_again(get_draft(desk, doc["id"]), force=True)
    got = get_draft(desk, doc["id"])["photos"]
    assert pick["slot1"]["crew"] and no_one(pick["slot2"], "card_type")
    assert (got["1"]["flickrId"], got["2"]["key"]) == (pick["slot1"]["flickr_id"], pick["slot2"]["key"]), \
        "the fresh pick as it is: one stand-in on image 1, never the arena because Romanilly was still on image 2"
    assert changed == 2


def test_a_forced_re_pick_turns_an_arena_first_card_the_right_way_round(desk, monkeypatch, idx):
    # What the forced re-pick did before: the arena on image 1, the stand-in on image 2.
    monkeypatch.setattr(logos, "manifest", lambda: {})
    t = _tick(desk, monkeypatch, idx, LOUD_PEOPLE)
    doc = loud_card(desk, {"1": _arena(), "2": _slot(DAVIH[0], "davih")})
    pick, _changed = t._pick_again(get_draft(desk, doc["id"]), force=True)
    got = get_draft(desk, doc["id"])["photos"]
    assert got["1"]["subject"] == pick["slot1"]["subject"] and not no_one(got["1"])
    assert no_one(got["2"])


def test_a_forced_re_pick_keeps_georges_own_picks(desk, monkeypatch, idx):
    monkeypatch.setattr(logos, "manifest", lambda: {})
    t = _tick(desk, monkeypatch, idx, LOUD_PEOPLE)
    doc = loud_card(desk, {"1": {**_slot(BATI_LIFT, "bati"), "photoSetBy": "george"},
                           "2": _slot(ROMANILLY, "romanilly")})
    t._pick_again(get_draft(desk, doc["id"]), force=True)
    got = get_draft(desk, doc["id"])["photos"]
    assert got["1"]["flickrId"] == "55596950678" and got["1"]["photoSetBy"] == "george"
    assert no_one(got["2"]), "Romanilly goes: never a second stand-in beside George's Bati"
    # His pick on image 2 stays too, and image 1 is never a second stand-in beside it.
    doc = loud_card(desk, {"1": _slot(DAVIH[0], "davih"), "2": {**_slot(ROMANILLY, "romanilly"), "photoSetBy": "george"}})
    t._pick_again(get_draft(desk, doc["id"]), force=True)
    got = get_draft(desk, doc["id"])["photos"]
    assert got["2"]["flickrId"] == "55494725188" and no_one(got["1"])


def test_a_forced_re_pick_of_514_is_xlgs_logo_and_a_current_teammate(desk, monkeypatch, idx, old_chain):
    t = _tick(desk, monkeypatch, idx, XLG_TEAM)
    from tests.core.conftest import make_draft
    logo = photojobs.ready_slot(desk, logos.choice(desk, "XLG"), 1)
    doc = make_draft(desk, title="Sharks leaves XLG Esports", caption="Sharks has left Xi Lai Gaming",
                     photoSubject="Sharks", secondSubject="Xi Lai Gaming", subjects=SUBJECTS_514,
                     photos={"1": logo, "2": _slot(NOMAN, "noman")})
    t._pick_again(get_draft(desk, doc["id"]), force=True)
    got = get_draft(desk, doc["id"])["photos"]
    assert (got["1"]["key"], got["2"]["subject"]) == ("logo:XLG", "zmjjkk")


def test_the_queued_new_photo_refuses_a_second_stand_in(desk, monkeypatch, idx):
    # Everything the picker has left is a stand-in. Before, the first of them went in beside DaviH (sorted last).
    monkeypatch.setattr(logos, "manifest", lambda: {})
    t = _tick(desk, monkeypatch, idx, LOUD_PEOPLE)
    doc = loud_card(desk, {"1": _slot(DAVIH[0], "davih"), "2": _arena()})
    only = {"slot1": stand_in(TKZIN[0], "tkzin"), "slot2": None, "candidates": [stand_in(BATI_LIFT, "bati")],
            "notes": []}
    monkeypatch.setattr(t.photo_lane(), "pick", lambda *a, **k: (only, [], []))
    t.do_newphoto({"draftId": doc["id"], "slot": "2"})
    got = get_draft(desk, doc["id"])["photos"]
    assert no_one(got["2"]) and got["2"]["key"] != "stage-2", "the Kickoff's own art, or another event frame"
    assert got["1"]["flickrId"] == "55551775956"


def test_the_queued_new_photo_still_changes_a_stand_in_for_another(desk, monkeypatch, idx):
    # New photo on the stand-in's own image: the other image is the event frame, so another stand-in may come in.
    monkeypatch.setattr(logos, "manifest", lambda: {})
    t = _tick(desk, monkeypatch, idx, LOUD_PEOPLE)
    doc = loud_card(desk, {"1": _slot(DAVIH[0], "davih"), "2": _arena()})
    only = {"slot1": stand_in(TKZIN[0], "tkzin"), "slot2": None, "candidates": [stand_in(BATI_LIFT, "bati")],
            "notes": []}
    monkeypatch.setattr(t.photo_lane(), "pick", lambda *a, **k: (only, [], []))
    t.do_newphoto({"draftId": doc["id"], "slot": "1"})
    got = get_draft(desk, doc["id"])["photos"]
    assert (got["1"]["subject"], got["2"]["flickrId"]) == ("tkzin", "55347802")


def test_a_forced_re_pick_with_no_fresh_image_2_never_doubles_a_photo(desk, monkeypatch, idx):
    # The fresh pick has nothing for image 2: image 1 still steers clear of what image 2 holds.
    monkeypatch.setattr(logos, "manifest", lambda: {})
    t = _tick(desk, monkeypatch, idx, LOUD_PEOPLE)
    doc = loud_card(desk, {"1": _arena(), "2": _slot(DAVIH[0], "davih")})
    only = {"slot1": stand_in(DAVIH[0], "davih"), "slot2": None, "candidates": [], "notes": []}
    monkeypatch.setattr(t.photo_lane(), "pick", lambda *a, **k: (only, [], []))
    t._pick_again(get_draft(desk, doc["id"]), force=True)
    got = get_draft(desk, doc["id"])["photos"]
    assert got["1"]["flickrId"] != got["2"]["flickrId"]


def test_a_performer_card_never_shows_a_stand_in(monkeypatch, idx):
    # A stats performer card is the player's own photo or it is held (George, 30 Sep): never a teammate.
    got = pick(monkeypatch, idx, XLG_TEAM + [SHARKS], second="")
    assert stats.own_photo(got["slot1"]) and not stats.own_photo(got["slot2"])


# ── who is current ────────────────────────────────────────────────────────────
def test_who_counts_as_current():
    assert ph.current_member({"role": "player", "squad_status": "active"})
    assert ph.current_member({"role": "Sub", "squad_status": None}), "a blank status is not a benching"
    assert not ph.current_member({"role": "player", "squad_status": "inactive"})
    assert not ph.current_member({"role": "inactive", "squad_status": None})
    for role in ("staff", "head coach", "assistant coach", "performance coach", "manager", "analyst", "owner"):
        assert ph.current_member({"role": role, "squad_status": None}, staff=True), role
        assert not ph.current_member({"role": role, "squad_status": "inactive"}, staff=True), role
        assert not ph.current_member({"role": role, "squad_status": "active"}), f"{role} is not a player"
    assert not ph.current_member({"role": "player", "squad_status": "active"}, staff=True)
    assert not ph.current_member({"role": "streamer", "squad_status": "active"}, staff=True)


@pytest.fixture(scope="module")
def roster():
    people = json.loads((DATA / "roster_people.json").read_text("utf-8"))
    return {str(p.get("handle")): p for p in people}


def test_on_the_19_dec_roster(roster):
    assert roster["NoMan"]["team_code"] is None, "benched at XLG, then gone on 16 Dec (Liquipedia): on no team's rows"
    assert ph.current_member(roster["Bati"], staff=True) and ph.current_member(roster["Romanilly"], staff=True), \
        "LOUD's coaches on Liquipedia"
    assert ph.current_member(roster["Jemkin"]), "RRQ's Jemkin (blank status, active on Liquipedia): #544 is unchanged"
    assert ph.current_member(roster["DaviH"]) and ph.current_member(roster["ZmjjKK"])
