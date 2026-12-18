"""The photo bank, stand-ins and the face match (photos lane, round 3; ROUND3 contracts 2 and 5).

George, 18 Dec 2026: "I can't not have photos immediately." Cards are stored with bytes in both slots: banked
crops of the people the desk writes about, or the team's logo card (or an event frame) until the photo lands."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from desk import bank, facematch, photofetch, photojobs, photopick
from desk import settings as desk_settings
from desk.drafts import board_draft, get_draft
from desk.store import SETTINGS
from news import photos as news_photos
from news.roster import build_roster_index as real_roster_index
from tests.core.conftest import choice, make_draft

DATA = Path(__file__).resolve().parents[2] / "data"


def jpeg(tag: bytes = b"A") -> bytes:
    return b"\xff\xd8\xff\xe0" + tag * 2000 + b"\xff\xd9"


@pytest.fixture
def bdesk(desk):
    people = json.loads((DATA / "roster_people.json").read_text("utf-8"))
    teams = json.loads((DATA / "roster_teams.json").read_text("utf-8"))
    desk._idx = real_roster_index(people, teams)
    return desk


def plan_boaster(bdesk):
    make_draft(bdesk)                                   # a card about Boaster: he goes to the front of the queue
    note, spend, errors = bank.plan(bdesk, bdesk.now(), bdesk._idx, limit=1)
    return note, spend, errors


def test_the_bank_plans_the_people_on_recent_cards_first(bdesk, fake):
    note, spend, errors = plan_boaster(bdesk)
    assert fake.calls["search_player_photos"] == ["Boaster"] and not errors and spend
    assert note.startswith("Bank: planned Boaster (2);")
    doc = bdesk.store.get(bank.BANK, "boaster")
    assert [p["flickr_id"] for p in doc["photos"]] == ["2001", "2002"] and doc["want"] is True
    # Planned once: the next plan moves on to the next subject in the queue.
    bank.plan(bdesk, bdesk.now(), bdesk._idx, limit=1)
    assert fake.calls["search_player_photos"][0] == "Boaster" and fake.calls["search_player_photos"][1] != "Boaster"


def test_the_bank_skips_photos_the_desk_already_used_for_that_person(bdesk, fake):
    photojobs.record_use(bdesk, choice(2001, "Boaster"), "story", [], bdesk.now(), draft=1)
    plan_boaster(bdesk)
    assert [p["flickr_id"] for p in bdesk.store.get(bank.BANK, "boaster")["photos"]] == ["2002"]


def test_bank_jobs_come_after_every_cards_jobs_and_fill_the_bank(bdesk):
    plan_boaster(bdesk)
    d = make_draft(bdesk)
    photojobs.assign(bdesk, d["id"], "1", choice(3001))
    listed = photojobs.pending(bdesk)
    kinds = [j.get("kind") for j in listed]
    assert "bank" in kinds and kinds.index("bank") > max(i for i, k in enumerate(kinds) if k == "draft")
    job = next(j for j in listed if j.get("kind") == "bank")
    assert job["id"] == "bank-boaster" and job["slot"] == "2001" and job["want"] == ["full", "thumb"]
    assert photojobs.upload(bdesk, "bank-boaster", "2001", "thumb", "1", jpeg())[0] == 200
    assert photojobs.upload(bdesk, "bank-boaster", "2001", "full", "1", jpeg())[0] == 200
    assert bank.View(bdesk).keys(choice(2001, "Boaster")) == {"full": "bank/2001-full.jpg",
                                                               "thumb": "bank/2001-thumb.jpg"}
    assert photojobs.reject(bdesk, "bank-boaster", "2002", None, "no single face in frame")[0] == 200
    assert bdesk.store.get(bank.BANK, "boaster")["want"] is False
    assert not [j for j in photojobs.pending(bdesk) if j.get("kind") == "bank"]


def test_a_banked_photo_is_in_the_card_at_once_and_wins_the_pick(bdesk):
    plan_boaster(bdesk)
    photojobs.upload(bdesk, "bank-boaster", "2002", "full", "1", jpeg())
    slot = photojobs.ready_slot(bdesk, choice(2002, "Boaster"), 3)
    assert slot["has"] == {"full": True, "thumb": True} and slot["banked"] is True and not photojobs.slot_wants(slot)
    # The pick chose 2001 (not banked); 2002 is banked, the same person, crop and tier: it takes the slot.
    pick = {"slot1": {**choice(2001, "Boaster"), "tier": 1}, "slot2": None,
            "candidates": [{**choice(2002, "Boaster"), "tier": 1}, choice(2003, "Boaster")]}
    got = photopick.prefer_banked(bdesk, pick, [])
    assert got["slot1"]["flickr_id"] == "2002" and "banked" in got["slot1"]["why"]
    assert got["candidates"][0]["flickr_id"] == "2001"                  # the pick's own photo stays a candidate
    # Never a photo the desk already used for him.
    used = [{"subject": "boaster", "photo_key": "2002", "shoot": choice(2002)["shoot"]}]
    assert photopick.prefer_banked(bdesk, pick, used)["slot1"]["flickr_id"] == "2001"


def test_a_photo_still_downloading_shows_the_team_logo_then_itself(bdesk):
    d = make_draft(bdesk)
    photojobs.assign(bdesk, d["id"], "1", choice(3001))
    slot = get_draft(bdesk, d["id"])["photos"]["1"]
    assert photojobs.slot_wants(slot) and slot["prevKey"] == "logo:M8"     # Boaster plays for Gentle Mates
    view = board_draft(get_draft(bdesk, d["id"]), {})
    assert view["hasImages"] is True and view.get("imgMsg", "") == ""
    assert view["photoInfo"]["1"] == {"kind": "logo", "caption": "", "credit": "Logo · Gentle Mates", "check": "logo",
                                      "subject": "team:Gentle Mates"}
    assert photojobs.upload(bdesk, str(d["id"]), "1", "full", str(slot["v"]), jpeg())[0] == 200
    after = get_draft(bdesk, d["id"])["photos"]["1"]
    assert after["has"]["full"] and after["prev"] is None and "prevKey" not in after
    assert board_draft(get_draft(bdesk, d["id"]), {})["photoInfo"]["1"]["kind"] == "photo"


def test_the_sweep_fills_a_waiting_slot_from_the_bank(bdesk):
    plan_boaster(bdesk)
    d = make_draft(bdesk)
    photojobs.assign(bdesk, d["id"], "2", choice(2001, "Boaster"))
    assert photojobs.slot_wants(get_draft(bdesk, d["id"])["photos"]["2"])
    photojobs.upload(bdesk, "bank-boaster", "2001", "full", "1", jpeg())
    from_bank, _put = photojobs.sweep_stand_ins(bdesk, bdesk._idx)
    slot = get_draft(bdesk, d["id"])["photos"]["2"]
    assert from_bank == 1 and slot["has"]["full"] and slot["banked"] and not photojobs.slot_wants(slot)


def test_the_bank_plans_on_full_sweep_ticks_only():
    class T:
        summary = {"full": False}
        desk = now = idx = None

        def time_left(self):
            return 100.0
    assert photofetch._bank_step(T()) == ""


def test_a_wrong_handle_or_a_team_never_goes_to_the_bank(bdesk):
    assert bank._resolve({"kind": "person", "name": "Corp GC"}, bdesk._idx) is None
    assert bank._resolve("team:FNATIC", bdesk._idx) == {"subject": "team:fnatic", "name": "FNATIC", "kind": "team"}


# ── the face match (ROUND3 contract 5), with a stand-in embedder: the SFace model is not in the repo ──────────
FACES = {b"A": [1.0, 0.0, 0.0], b"B": [0.0, 1.0, 0.0], b"a": [0.9, 0.3, 0.0]}


@pytest.fixture
def faces(bdesk):
    facematch.use_embedder(lambda data: FACES.get(data[4:5]))
    bdesk.store.set(SETTINGS, desk_settings.DOC, {"faceMatch": True})
    yield bdesk
    facematch.use_embedder(None)


def bank_two_portraits(desk):
    desk.store.set(bank.BANK, "boaster", {"subject": "boaster", "name": "Boaster", "kind": "person", "photos": [
        choice(2001, "Boaster"), choice(2002, "Boaster"), choice(2003, "Boaster")], "want": True})
    for pid, face in (("2001", b"A"), ("2002", b"a")):
        assert photojobs.upload(desk, "bank-boaster", pid, "full", "1", jpeg(face))[0] == 200


def test_face_match_is_off_without_the_setting_or_the_model(bdesk):
    assert desk_settings.DESK_DEFAULTS["faceMatch"] is False
    assert facematch.available(bdesk) is False
    assert facematch.model_ready() is facematch.MODEL.exists()


def test_two_agreeing_portraits_make_a_reference_and_a_stranger_is_turned_down(faces):
    bank_two_portraits(faces)
    ref = facematch.reference(faces, "boaster")
    assert ref is not None and facematch.cosine(ref, FACES[b"A"]) > 0.9
    # A third banked portrait with another face is marked rejected: it never wins a pick.
    photojobs.upload(faces, "bank-boaster", "2003", "full", "1", jpeg(b"B"))
    rows = {p["flickr_id"]: p for p in faces.store.get(bank.BANK, "boaster")["photos"]}
    assert rows["2003"].get("rejected") and not rows["2001"].get("rejected")
    assert facematch.check(faces, "Boaster", jpeg(b"B"))[0] == "mismatch"
    assert facematch.check(faces, "Boaster", jpeg(b"a"))[0] == "match"
    assert facematch.check(faces, "Nobody Known", jpeg(b"A")) == ("unknown", 0.0)


def test_one_portrait_is_no_reference(faces):
    faces.store.set(bank.BANK, "boaster", {"subject": "boaster", "photos": [choice(2001, "Boaster")]})
    photojobs.upload(faces, "bank-boaster", "2001", "full", "1", jpeg(b"A"))
    assert facematch.reference(faces, "boaster") is None
    assert facematch.check(faces, "Boaster", jpeg(b"B")) == ("unknown", 0.0)


def test_a_card_photo_with_the_wrong_face_moves_on_and_the_right_one_says_face(faces):
    bank_two_portraits(faces)
    d = make_draft(faces)
    photojobs.assign(faces, d["id"], "1", choice(3001, "Boaster"))
    extras = faces.store.get("draftx", str(d["id"]))
    faces.store.set("draftx", str(d["id"]), {**extras, "candidates": [choice(3002, "Boaster")]})
    slot = get_draft(faces, d["id"])["photos"]["1"]
    status, body = photojobs.upload(faces, str(d["id"]), "1", "thumb", str(slot["v"]), jpeg(b"B"))
    assert status == 409 and "does not match" in body["error"]
    moved = get_draft(faces, d["id"])["photos"]["1"]
    assert moved["flickrId"] == "3002" and int(moved["v"]) > int(slot["v"])
    assert photojobs.upload(faces, str(d["id"]), "1", "full", str(moved["v"]), jpeg(b"a"))[0] == 200
    assert get_draft(faces, d["id"])["photos"]["1"]["check"] == "face"
    assert board_draft(get_draft(faces, d["id"]), {})["photoInfo"]["1"]["check"] == "face"


def test_agreeing_finds_the_biggest_group_that_agrees():
    embs = {"1": [1, 0, 0], "2": [0.95, 0.31, 0], "3": [0, 1, 0], "4": [0.9, 0, 0.43]}
    assert facematch.agreeing(embs) == ["1", "2", "4"]
    assert facematch.agreeing({"1": [1, 0, 0], "3": [0, 1, 0]}) == []


def test_a_caption_reads_without_markup_or_the_photographer():
    raw = ('Dambi of NS RedForce reacts onstage at <b>Jing&#8217;an</b> on October 03, 2026 '
           '(Photo by Colin Young-Wolff/Riot Games)')
    assert news_photos.caption_text(raw) == "Dambi of NS RedForce reacts onstage at Jing’an on October 03, 2026"
    assert news_photos.caption_text("", "VCT Masters Reykjavík") == "VCT Masters Reykjavík"
    long = news_photos.caption_text("word " * 200)
    assert len(long) == news_photos.CAPTION_MAX and long.endswith("…")
