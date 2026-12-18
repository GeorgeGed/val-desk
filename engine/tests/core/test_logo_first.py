"""A team story's logo card before the people its post names in passing, and nobody named in passing in both
images (George, 18 Dec 2026).

Draft 475, "troizyyy stands in for Kicks": the subjects were troizyyy (no roster row), Mandatory and Kicks, with
photoSubject "Mandatory" and secondSubject "TroizyVAL". Mandatory had no Riot photo of its own, so the picker
turned to Kicks, whom the post only names, and both images were "Kicks of Team Liquid" (Flickr 55547957598 and
55548149063). George: the team's logo comes first; a team with no logo card keeps today's order."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
import requests

from desk import logos, photojobs, photopick
from news import photos as ph
from news.photos import pick_photos as real_pick_photos       # bound before tests/core's fake replaces it
REAL_STAGE, REAL_EVENTS = ph.STAGE_PHOTOS, ph.EVENT_PHOTOS     # the arena and event frames, card_type "stage"
from news.roster import build_roster_index
from tests.news.conftest import FakeResponse

NOW = datetime(2026, 12, 18, 9, 36, tzinfo=timezone.utc)
GLOBAL, EMEA = "192820496@N05", "191223371@N05"

TEAMS = [
    {"code": "TL", "name": "Team Liquid", "flag": "🇳🇱", "region": "emea", "aliases": ["Liquid"]},
    {"code": "MDR", "name": "Mandatory", "flag": "🇫🇷", "region": "emea", "aliases": ["Mandatory GG", "MandatoryGG"]},
    {"code": "FNC", "name": "FNATIC", "flag": "🇪🇺", "region": "emea", "aliases": ["Fnatic"]},
]
PEOPLE = [
    # The 18 Dec 2026 rows: Kicks is a free agent who last played for Team Liquid; troizyyy has no row.
    {"handle": "Kicks", "team_code": None, "role": "player", "flag": "🇪🇪", "flag_verified": True, "aliases": [],
     "real_name": "Kimmie Laasner"},
    {"handle": "Veqaj", "team_code": "MDR", "role": "player", "flag": "🇫🇷", "flag_verified": True, "aliases": [],
     "joined": "2026-10-29"},
    {"handle": "Larsson", "team_code": "MDR", "role": "head coach", "flag": "🇫🇷", "flag_verified": True,
     "aliases": [], "joined": "2026-10-29"},
    {"handle": "Chronicle", "team_code": "FNC", "role": "player", "flag": "🇷🇺", "flag_verified": True, "aliases": []},
]
SUBJECTS_475 = [
    {"team_code": None, "kind": "person", "handle": "troizyyy", "flag": "🇺🇦", "name": "troizyyy", "verified": False},
    {"team_code": "MDR", "kind": "team", "handle": None, "flag": "🇫🇷", "name": "Mandatory", "verified": True},
    {"team_code": None, "kind": "person", "handle": "Kicks", "flag": "🇪🇪", "name": "Kicks", "verified": True},
]


def photo(pid, desc, day, owner=GLOBAL, tags="", w=1365, h=2048, title="x"):
    return {"id": pid, "owner": owner, "url_k": f"https://live.staticflickr.com/65535/{pid}_k.jpg", "width_k": str(w),
            "height_k": str(h), "tags": tags, "description": {"_content": desc}, "title": title,
            "datetaken": f"{day} 12:00:00"}


# Riot's captions on draft 475's two photos, word for word.
KICKS_FEATURES = photo("55547957598", "Kicks of Team Liquid during VALORANT Champions Shanghai Features Day on "
                       "September 20, 2026 in Shanghai, China (Photo by Colin Young-Wolff/Riot Games)", "2026-09-20",
                       title="2026 VALORANT Champions Shanghai - Features")
KICKS_STAGE = photo("55548149063", "Kicks of Team Liquid is seen on stage VALORANT Champions Shanghai Group Stage Day 1 "
                    "at Jing’an Sports Center on September 24, 2026 in Shanghai, China (Photo by Lance Skundrich/"
                    "Riot Games)", "2026-09-24", w=2048, h=1365,
                    title="2026 VALORANT Champions Shanghai Group Stage - Day 1")
VEQAJ_MDR = photo("55600000001", "Veqaj of Mandatory poses during the VCT EMEA Ascension Features Day on November 2, "
                  "2026 in Berlin, Germany (Photo by Riot Games)", "2026-11-02", owner=EMEA)
MDR_TEAM = photo("55600000002", "Mandatory celebrate their victory during VCT EMEA Ascension on November 8, 2026 in "
                 "Berlin, Germany (Photo by Riot Games)", "2026-11-08", owner=EMEA, w=2048, h=1365)
CHRONICLE = [photo("55600000011", "Chronicle of FNATIC poses during VCT EMEA Features Day on March 1, 2026 in Berlin, "
                   "Germany", "2026-03-01", owner=EMEA),
             photo("55600000012", "Chronicle of FNATIC is seen on stage during VCT EMEA Stage 1 on April 9, 2026 in "
                   "Berlin, Germany", "2026-04-09", owner=EMEA, w=2048, h=1365)]


class Flickr:
    """flickr.photos.search by text: the photos a query finds, per account."""

    def __init__(self, by_text: dict[str, list[dict]] | None = None) -> None:
        self.by_text = by_text or {}
        self.calls: list[dict] = []

    def __call__(self, url, params=None, headers=None, timeout=None, **kw):
        self.calls.append(dict(params or {}))
        owner = params["user_id"]
        text = params.get("text") or ""
        got = [p for p in self.by_text.get(text, []) if p["owner"] == owner]
        return FakeResponse(200, {"stat": "ok", "photos": {"page": 1, "pages": 1, "perpage": 100,
                                                           "total": len(got), "photo": got}})


def logo_card(team: dict) -> dict | None:
    """The desk's logo_lookup, without the bucket: a card for Mandatory and FNATIC only."""
    code = str(team.get("code") or "")
    if code not in ("MDR", "FNC"):
        return None
    return {"src": "logo", "key": f"logo:{code}", "subject": f"team:{team['name'].lower()}",
            "title": f"{team['name']} logo", "event": "", "card_type": "logo", "gcs_key": f"logo/{code}-v-full.jpg",
            "gcs_thumb": f"logo/{code}-v-thumb.jpg", "url": "", "thumb": ""}


@pytest.fixture
def idx():
    return build_roster_index([dict(p) for p in PEOPLE], [dict(t) for t in TEAMS])


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(ph, "_sleep", lambda s: None)
    monkeypatch.setattr(ph, "_throttled_until", 0.0)


def pick(monkeypatch, idx, flickr, **kw):
    monkeypatch.setattr(requests, "get", flickr)
    args = {"subjects": SUBJECTS_475, "primary": "Mandatory", "second": "TroizyVAL", "uses": [], "now": NOW,
            "idx": idx, "item_key": "x:2133857719304040535", "background": []}
    args.update(kw)
    got, _spend, _errors = real_pick_photos("fk", **args)
    return got


def who(slot: dict | None) -> str:
    """Whose photo a slot shows; "" for an event frame or a logo card (those carry the story's subject)."""
    slot = slot or {}
    return "" if slot.get("card_type") in ("stage", "logo") else str(slot.get("subject") or "")


# ── draft 475 ─────────────────────────────────────────────────────────────────
def test_475_the_teams_logo_card_comes_before_kicks(monkeypatch, idx):
    got = pick(monkeypatch, idx, Flickr({"Kicks": [KICKS_FEATURES, KICKS_STAGE]}), logo_lookup=logo_card)
    one, two = got["slot1"], got["slot2"]
    assert (one["card_type"], one["key"]) == ("logo", "logo:MDR")
    assert "no Riot photo of Mandatory itself, so image 1 is its logo card" in " ".join(got["notes"])
    # Kicks is only named in passing: he comes after the logo, in one image only.
    assert two["subject"] == "kicks" and two["flickr_id"] in ("55547957598", "55548149063")
    assert {c.get("flickr_id") for c in got["candidates"]} >= {"55547957598", "55548149063"} - {two["flickr_id"]}


def test_475_without_a_logo_card_keeps_todays_order_but_kicks_fills_one_image(monkeypatch, idx):
    got = pick(monkeypatch, idx, Flickr({"Kicks": [KICKS_FEATURES, KICKS_STAGE]}), logo_lookup=lambda team: None)
    assert got["slot1"]["flickr_id"] == "55547957598", "today's order: the person the post names"
    assert who(got["slot2"]) != "kicks" and got["slot2"]["card_type"] == "stage", "then an event frame, not Kicks"
    # No logo hook at all (results and stats lanes): the same.
    got = pick(monkeypatch, idx, Flickr({"Kicks": [KICKS_FEATURES, KICKS_STAGE]}))
    assert got["slot1"]["flickr_id"] == "55547957598" and who(got["slot2"]) != "kicks"


def test_475_without_a_logo_card_image_2_is_a_teammate_before_any_event_frame(monkeypatch, idx):
    # Riot's caption names Veqaj alone: never the team's own photo, but a teammate for image 2 (George's step 2).
    flickr = Flickr({"Kicks": [KICKS_FEATURES, KICKS_STAGE], "Mandatory": [VEQAJ_MDR]})
    got = pick(monkeypatch, idx, flickr, logo_lookup=lambda team: None)
    assert got["slot1"]["subject"] == "kicks"
    assert (got["slot2"]["subject"], got["slot2"]["flickr_id"]) == ("veqaj", "55600000001")
    # With the logo card: the logo, then Kicks (named in the post) before the teammate (not named at all).
    got = pick(monkeypatch, idx, flickr, logo_lookup=logo_card)
    assert got["slot1"]["key"] == "logo:MDR" and got["slot2"]["subject"] == "kicks"


def test_the_teams_own_photo_still_comes_first(monkeypatch, idx):
    asked = []

    def lookup(team):
        asked.append(team["name"])
        return logo_card(team)

    got = pick(monkeypatch, idx, Flickr({"Kicks": [KICKS_FEATURES, KICKS_STAGE], "Mandatory": [MDR_TEAM]}),
               logo_lookup=lookup)
    assert (got["slot1"]["flickr_id"], got["slot1"]["card_type"]) == ("55600000002", "group")
    assert asked == [], "the logo card is only asked for when the team has no frame of its own"


def test_a_team_frame_already_on_the_desk_gives_way_to_the_logo_not_to_kicks(monkeypatch, idx):
    got = pick(monkeypatch, idx, Flickr({"Kicks": [KICKS_FEATURES, KICKS_STAGE], "Mandatory": [MDR_TEAM]}),
               logo_lookup=logo_card, avoid={"55600000002"})
    assert got["slot1"]["key"] == "logo:MDR" and got["slot2"]["subject"] == "kicks"


def test_the_logo_card_is_never_avoided_for_being_on_another_card(monkeypatch, idx):
    got = pick(monkeypatch, idx, Flickr({"Kicks": [KICKS_FEATURES, KICKS_STAGE]}), logo_lookup=logo_card,
               avoid={"logo:MDR", "55547957598"})
    assert got["slot1"]["key"] == "logo:MDR"
    assert got["slot2"]["flickr_id"] == "55548149063", "Kicks's photo on another card is still avoided"


def test_the_second_subject_comes_before_the_people_named_in_passing(monkeypatch, idx):
    flickr = Flickr({"Kicks": [KICKS_FEATURES, KICKS_STAGE], "Team Liquid": [
        photo("55600000021", "Team Liquid celebrate their victory during VCT EMEA Stage 2 on July 4, 2026 in Berlin",
              "2026-07-04", owner=EMEA, w=2048, h=1365)]})
    subjects = SUBJECTS_475 + [{"team_code": "TL", "kind": "team", "name": "Team Liquid", "handle": None,
                                "flag": "🇳🇱", "verified": True}]
    got = pick(monkeypatch, idx, flickr, subjects=subjects, second="Team Liquid", logo_lookup=logo_card)
    assert got["slot1"]["key"] == "logo:MDR"
    assert got["slot2"]["flickr_id"] == "55600000021", "the copy's image 2 before Kicks"


def test_a_team_with_its_own_trophy_lifts_shows_them_before_its_logo(monkeypatch, idx):
    subjects = [{"kind": "team", "name": "FNATIC", "team_code": "FNC", "handle": None, "flag": "🇪🇺"},
                {"kind": "person", "name": "Kicks", "handle": "Kicks", "team_code": None, "flag": "🇪🇪"}]
    got = pick(monkeypatch, idx, Flickr({"Kicks": [KICKS_FEATURES, KICKS_STAGE]}), subjects=subjects,
               primary="FNATIC", second="", logo_lookup=logo_card)
    assert {got["slot1"]["flickr_id"], got["slot2"]["flickr_id"]} == {"52999744576", "52726542454"}
    assert "kicks" not in (who(got["slot1"]), who(got["slot2"]))


# ── nobody named in passing fills both images ─────────────────────────────────
def test_a_story_with_no_subject_shows_two_of_the_people_it_names_not_one_twice(monkeypatch, idx):
    flickr = Flickr({"Kicks": [KICKS_FEATURES, KICKS_STAGE], "Chronicle": CHRONICLE})
    got = pick(monkeypatch, idx, flickr, subjects=[], primary="", second="", background=["Kicks", "Chronicle"])
    assert got["slot1"]["subject"] == "kicks"
    assert got["slot2"]["subject"] == "chronicle"
    # Only Kicks has photos: image 2 is an event frame, never his second shoot.
    got = pick(monkeypatch, idx, Flickr({"Kicks": [KICKS_FEATURES, KICKS_STAGE]}), subjects=[], primary="",
               second="", background=["Kicks"])
    assert got["slot1"]["subject"] == "kicks" and got["slot2"]["card_type"] == "stage"


def test_the_copys_second_subject_is_not_in_passing(monkeypatch, idx):
    """The copy chose Kicks for image 2 himself: with no team photo and no logo card he may fill both."""
    got = pick(monkeypatch, idx, Flickr({"Kicks": [KICKS_FEATURES, KICKS_STAGE]}), second="Kicks",
               logo_lookup=lambda team: None)
    assert {got["slot1"]["flickr_id"], got["slot2"]["flickr_id"]} == {"55547957598", "55548149063"}
    # With Mandatory's logo card: the logo, then the copy's image 2.
    got = pick(monkeypatch, idx, Flickr({"Kicks": [KICKS_FEATURES, KICKS_STAGE]}), second="Kicks",
               logo_lookup=logo_card)
    assert got["slot1"]["key"] == "logo:MDR" and got["slot2"]["subject"] == "kicks"


def test_a_person_story_still_shows_two_shoots_of_its_own_person(monkeypatch, idx):
    subjects = [{"kind": "person", "name": "Kicks", "handle": "Kicks", "team_code": None, "flag": "🇪🇪"},
                {"kind": "team", "name": "Mandatory", "team_code": "MDR", "handle": None, "flag": "🇫🇷"}]
    got = pick(monkeypatch, idx, Flickr({"Kicks": [KICKS_FEATURES, KICKS_STAGE]}), subjects=subjects,
               primary="Kicks", second="", logo_lookup=logo_card)
    assert {got["slot1"]["flickr_id"], got["slot2"]["flickr_id"]} == {"55547957598", "55548149063"}


# ── the desk hands the picker the logo pack ───────────────────────────────────
def test_the_photo_lane_puts_mandatorys_logo_card_first_with_its_bytes(desk, monkeypatch, idx):
    monkeypatch.setattr(ph, "pick_photos", real_pick_photos)          # tests/core's fake stands in otherwise
    monkeypatch.setattr(requests, "get", Flickr({"Kicks": [KICKS_FEATURES, KICKS_STAGE]}))
    assert logos.code_of({"code": "MDR", "name": "Mandatory"}) == "MDR", "George's pack has Mandatory's card"
    doc = {"id": 475, "itemKey": "x:2133857719304040535", "photoSubject": "Mandatory", "secondSubject": "TroizyVAL",
           "subjects": SUBJECTS_475, "photoPeople": [], "lane": "news",
           "title": "troizyyy stands in for Mandatory",
           "headline": "troizyyy will stand in as smoker for Mandatory at Project Blender Phase 3 in place of Kicks."}
    lane = photopick.PhotoLane(desk, NOW)
    got, _spend, _errors = lane.pick("fk", doc, None, None, uses=[], idx=idx)
    one, two = got["slot1"], got["slot2"]
    assert (one["src"], one["key"], one["card_type"]) == ("logo", "logo:MDR", "logo")
    assert one["why"] == "Mandatory's logo card: no Riot photo of the team itself"
    assert desk.images.get(one["gcs_key"]), "the card's bytes are in the bucket: the slot is ready at once"
    assert two["subject"] == "kicks"
    slot = photojobs.ready_slot(desk, one, 1)
    assert slot["src"] == "logo" and slot["has"]["full"] and slot["kind"] == "logo"


def test_the_photo_lane_keeps_todays_order_for_a_team_without_a_logo_card(desk, monkeypatch, idx):
    monkeypatch.setattr(ph, "pick_photos", real_pick_photos)
    monkeypatch.setattr(requests, "get", Flickr({"Kicks": [KICKS_FEATURES, KICKS_STAGE]}))
    monkeypatch.setattr(logos, "manifest", lambda: {})
    doc = {"id": 475, "itemKey": "x:2133857719304040535", "photoSubject": "Mandatory", "secondSubject": "TroizyVAL",
           "subjects": SUBJECTS_475, "photoPeople": [], "lane": "news", "title": "troizyyy stands in for Mandatory"}
    got, _spend, _errors = photopick.PhotoLane(desk, NOW).pick("fk", doc, None, None, uses=[], idx=idx)
    assert got["slot1"]["flickr_id"] == "55547957598"
    assert who(got["slot2"]) != "kicks"


# ── a pick made again (Tick._pick_again: Flickr's pause over, or /board/repick) ─
DOC_475 = {"title": "troizyyy stands in for Mandatory", "caption": "NEW 🚨: troizyyy stands in for Mandatory",
           "photoSubject": "Mandatory", "secondSubject": "TroizyVAL", "subjects": SUBJECTS_475}


def _arena_slot(n: int) -> dict:
    return {"src": "stock", "cardType": "stage", "flickrId": f"5534780{n}", "key": f"stage-{n}", "subject": "",
            "url": f"https://live.staticflickr.com/65535/5534780{n}_k.jpg", "thumb": "", "v": 1,
            "has": {"full": True, "thumb": True}, "keys": {"full": f"stock/{n}.jpg", "thumb": f"stock/{n}t.jpg"}}


def _kicks_slot(row: dict) -> dict:
    return {"src": "flickr", "flickrId": row["id"], "url": row["url_k"], "thumb": row["url_k"], "subject": "kicks",
            "shoot": f"valorantesports:{row['datetaken'][:10]}", "cardType": "", "v": 1,
            "has": {"full": True, "thumb": True}, "keys": {"full": f"photos/{row['id']}.jpg",
                                                          "thumb": f"photos/{row['id']}t.jpg"}}


def _again(desk, monkeypatch, idx, photos: dict, *, force: bool) -> dict:
    from desk.drafts import get_draft
    from desk.tick import Tick
    from tests.core.conftest import make_draft
    monkeypatch.setattr(ph, "pick_photos", real_pick_photos)
    monkeypatch.setattr(ph, "STAGE_PHOTOS", REAL_STAGE)
    monkeypatch.setattr(ph, "EVENT_PHOTOS", REAL_EVENTS)
    monkeypatch.setattr(requests, "get", Flickr({"Kicks": [KICKS_FEATURES, KICKS_STAGE]}))
    doc = make_draft(desk, **DOC_475, photos=photos)
    t = Tick(desk, NOW)
    t.idx, t._uses = idx, []
    t.photo_lane().lp_lookup = lambda people, team: []         # Liquipedia stays out of it
    t._pick_again(get_draft(desk, doc["id"]), force=force)
    return get_draft(desk, doc["id"])["photos"]


def _logo_slot(desk) -> dict:
    return photojobs.ready_slot(desk, photopick.PhotoLane(desk, NOW).logo_lookup({"code": "MDR", "name": "Mandatory"}), 1)


def test_after_flickrs_pause_the_logo_card_stays_and_kicks_fills_image_2_once(desk, monkeypatch, idx):
    # Flickr paused the first pick: the logo card (no Flickr needed) and an arena frame.
    got = _again(desk, monkeypatch, idx, {"1": _logo_slot(desk), "2": _arena_slot(2)}, force=False)
    assert got["1"]["src"] == "logo" and got["1"]["key"] == "logo:MDR", "Kicks never beats the team's logo card"
    assert got["2"]["subject"] == "kicks"


def test_after_flickrs_pause_with_no_logo_card_kicks_never_fills_both_images(desk, monkeypatch, idx):
    monkeypatch.setattr(logos, "manifest", lambda: {})
    got = _again(desk, monkeypatch, idx, {"1": _arena_slot(1), "2": _arena_slot(2)}, force=False)
    assert got["1"]["subject"] == "kicks", "today's order: the person the post names"
    assert got["2"]["flickrId"] == "55347802", "his second shoot never takes the other arena frame's place"


def test_a_forced_repick_of_draft_475_gives_the_logo_card_then_kicks_once(desk, monkeypatch, idx):
    got = _again(desk, monkeypatch, idx, {"1": _kicks_slot(KICKS_FEATURES), "2": _kicks_slot(KICKS_STAGE)}, force=True)
    assert got["1"]["src"] == "logo" and got["1"]["key"] == "logo:MDR"
    assert got["2"]["subject"] == "kicks"


def test_a_repick_without_force_leaves_draft_475s_riot_photos_alone(desk, monkeypatch, idx):
    got = _again(desk, monkeypatch, idx, {"1": _kicks_slot(KICKS_FEATURES), "2": _kicks_slot(KICKS_STAGE)}, force=False)
    assert (got["1"]["flickrId"], got["2"]["flickrId"]) == ("55547957598", "55548149063")


def test_the_passing_mark_in_upgrades_same_shoot_and_the_stored_candidates():
    logo = {"src": "logo", "key": "logo:MDR", "subject": "team:mandatory", "has": {"full": True},
            "keys": {"full": "logo/MDR.jpg"}, "url": ""}
    kicks = {"src": "flickr", "flickr_id": "1", "url": "u1", "subject": "kicks", "shoot": "valorantesports:2026-09-24"}
    assert photopick.upgrades(logo, kicks), "a Riot photo of the subject still beats the logo card"
    assert not photopick.upgrades(logo, {**kicks, "passing": True})
    beside = {"src": "flickr", "flickrId": "2", "subject": "kicks", "shoot": "valorantesports:2026-09-20"}
    assert not photojobs.same_shoot(kicks, beside), "another shoot of the card's own subject is a second picture"
    assert photojobs.same_shoot({**kicks, "passing": True}, beside), "not of someone named in passing"
    assert not photojobs.same_shoot({**kicks, "passing": True}, {**beside, "subject": "veqaj"})
    assert photojobs.lean_choice({**kicks, "passing": True})["passing"] is True


def test_a_team_the_no_subject_plan_chose_keeps_the_arena_not_its_logo(desk, monkeypatch, idx):
    """Drafts 471 and 528 named Unsettled Resentment in their text but had no subject of their own: the plan
    (news/eventteams.py) chose the team, and a wrong team's logo is worse than a neutral arena (18 Dec 2026)."""
    monkeypatch.setattr(ph, "pick_photos", real_pick_photos)
    monkeypatch.setattr(ph, "STAGE_PHOTOS", REAL_STAGE)
    monkeypatch.setattr(ph, "EVENT_PHOTOS", REAL_EVENTS)
    monkeypatch.setattr(requests, "get", Flickr({}))
    text = "Project Blender Phase 3 semi-finals set: Mandatory play on Friday"
    doc = {"id": 900, "itemKey": "x:900", "photoSubject": "", "secondSubject": "", "subjects": [], "photoPeople": [],
           "lane": "news", "title": text, "headline": text}
    got, _spend, _errors = photopick.PhotoLane(desk, NOW).pick("fk", doc, None, None, uses=[], idx=idx)
    assert got["notes"][0] == "the teams the card names (Mandatory)"
    assert (got["slot1"]["card_type"], got["slot2"]["card_type"]) == ("stage", "stage")
    assert "logo" not in {got["slot1"].get("src"), got["slot2"].get("src")}
    # The same card with Mandatory as its own subject: the logo card first.
    own = {**doc, "photoSubject": "Mandatory", "subjects": [SUBJECTS_475[1]]}
    got, _spend, _errors = photopick.PhotoLane(desk, NOW).pick("fk", own, None, None, uses=[], idx=idx)
    assert got["slot1"]["key"] == "logo:MDR"
