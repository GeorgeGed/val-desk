"""A one-person card must show the caption's person (George's News column, 19 Dec 2026: "look at the duplicates,
images, all of this needs to be fixed").

#546 "QT DIG∞'s Meteor turns 27": image 2, "Meteor of T1 is seen onstage" (Flickr 55574673286), was T1 walking on
with their backs to the camera. The Mac helper had kept cardcrop's edge-energy crop of a frame with no face in it,
and banked it; the only faces YuNet then found in the card were two in the crowd, 18 and 12 px wide. The rule now
(desk/facecrop.portrait_refusal, and the helper's own copy): nobody found, or a subject's face under 8% of the
card's width, is refused; banked crops are looked at as they land, a few per tick, and before a card uses one."""
from __future__ import annotations

import pytest

from desk import bank, facecrop, photojobs, photopick
from desk.drafts import slot_wants
from tests.core.conftest import choice, make_draft


def face(w: float, sharp: float = 300.0, x: float = 400.0) -> facecrop.Face:
    return facecrop.Face(x=x, y=500.0, w=w, h=w * 1.3, score=0.9, eyes_y=540.0, sharpness=sharp)


# ── the face rule ─────────────────────────────────────────────────────────────
def test_a_one_person_card_needs_a_face_big_enough_to_be_the_caption_person():
    assert facecrop.portrait_refusal([], 1000) == facecrop.NO_FACE
    assert facecrop.portrait_refusal(None, 1000) == facecrop.NOT_LOOKED, "a frame the detector choked on"
    # #546 image 2: the two faces YuNet found in the card were in the crowd.
    crowd = [face(17.7, sharp=57.4), face(11.8, sharp=25.5, x=430.0)]
    assert facecrop.portrait_refusal(crowd, 1000) == facecrop.SMALL_FACE
    assert facecrop.portrait_refusal([face(70)], 1000) == facecrop.SMALL_FACE
    assert facecrop.portrait_refusal([face(80)], 1000) == ""
    assert facecrop.portrait_refusal([face(260)], 1000) == ""
    # The 5:7 window of a landscape frame is narrower than the frame: the share is of the card, not the photo.
    assert facecrop.portrait_refusal([face(80)], facecrop.card_size(2048, 1366)[0]) == ""
    assert facecrop.portrait_refusal([face(70)], facecrop.card_size(2048, 1366)[0]) == facecrop.SMALL_FACE
    # The old rails still speak first.
    assert facecrop.portrait_refusal([face(260), face(250, x=700.0)], 1000) == facecrop.CROWDED
    assert facecrop.portrait_refusal([face(260, sharp=5.0)], 1000) == facecrop.FACELESS


def _jpeg(w: int, h: int) -> bytes:
    import io

    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (w, h), (40, 60, 90)).save(out, "JPEG")
    return out.getvalue()


@pytest.fixture
def detector(monkeypatch):
    """facecrop with a stand-in YuNet: `seen["faces"]` is what it finds."""
    seen: dict = {"faces": []}
    monkeypatch.setattr(facecrop, "available", lambda: True)
    monkeypatch.setattr(facecrop, "detect", lambda image: seen["faces"])
    return seen


def test_the_card_rails_refuse_nobody_and_a_face_in_the_crowd_but_not_for_a_team(detector):
    data = _jpeg(2048, 1366)
    card = facecrop.build_card(data, "solo")
    assert (card.reason, card.note) == (facecrop.NO_FACE, "no face found")
    detector["faces"] = [face(17.7 * 0.976, sharp=57.4)]        # #546: a crowd face, 1.8% of the card
    assert facecrop.build_card(data, "solo").reason == facecrop.SMALL_FACE
    detector["faces"] = [face(300)]
    assert facecrop.build_card(data, "solo").reason == ""
    detector["faces"] = []
    team = facecrop.build_card(data, "group")
    assert (team.reason, team.note) == ("", "no face found, edge-energy crop"), "a team shot keeps its crop"
    assert facecrop.build_card(data, "stage").reason == ""
    assert facecrop.build_thumb(data, "solo").reason == facecrop.NO_FACE, "a picker preview: the same rails"


def test_a_banked_crop_is_judged_on_the_new_rules_only(detector):
    card = _jpeg(1000, 1400)
    assert facecrop.portrait_check(card) == facecrop.NO_FACE
    detector["faces"] = [face(18, sharp=57.4), face(12, sharp=25.5)]
    assert facecrop.portrait_check(card) == facecrop.SMALL_FACE
    # A second face as sharp is not judged again on the card's own pixels (a hand, a printed face): the whole
    # frame was judged when the crop was made.
    detector["faces"] = [face(260), face(250, x=700.0)]
    assert facecrop.portrait_check(card) == ""
    assert facecrop.portrait_check(b"\xff\xd8\xff\xe0 not a jpeg") is None


def test_no_detector_no_verdict(monkeypatch):
    monkeypatch.setattr(facecrop, "available", lambda: False)
    assert facecrop.portrait_check(_jpeg(1000, 1400)) is None


# ── banked crops ──────────────────────────────────────────────────────────────
def bank_meteor(desk, *pids: str, card_type: str = "") -> None:
    desk.store.set(bank.BANK, "meteor", {"subject": "meteor", "name": "Meteor", "kind": "person", "rank": 0,
                                         "photos": [{"flickr_id": pid, "url": f"https://live.staticflickr.com/1/{pid}_k.jpg",
                                                     "card_type": card_type, "tier": 1,
                                                     "shoot": f"valorantesports:2026-10-0{n + 4}"}
                                                    for n, pid in enumerate(pids)]})


def land(desk, pid: str, tag: bytes = b"A") -> tuple[int, dict]:
    data = b"\xff\xd8\xff\xe0" + tag * 2000 + b"\xff\xd9"
    photojobs.upload(desk, "bank-meteor", pid, "thumb", "1", data)
    return photojobs.upload(desk, "bank-meteor", pid, "full", "1", data)


@pytest.fixture
def verdicts(monkeypatch):
    """facecrop.portrait_check by the crop's bytes: `table[tag]` is the verdict on crops uploaded with that tag."""
    table: dict[bytes, str | None] = {b"A": "", b"B": facecrop.NO_FACE, b"C": facecrop.SMALL_FACE}
    monkeypatch.setattr(facecrop, "available", lambda: True)
    monkeypatch.setattr(facecrop, "portrait_check", lambda data: table.get(data[4:5]))
    return table


def row(desk, pid: str) -> dict:
    return next(p for p in desk.store.get(bank.BANK, "meteor")["photos"] if p["flickr_id"] == pid)


def test_a_crop_with_nobody_in_it_is_refused_as_it_lands(desk, verdicts):
    bank_meteor(desk, "55574673286", "55568732838")
    code, body = land(desk, "55574673286", b"B")
    assert code == 200 and body["rejected"] == facecrop.NO_FACE
    assert row(desk, "55574673286")["rejected"] == facecrop.NO_FACE
    assert bank.View(desk).keys(choice(55574673286, "Meteor")) is None
    code, body = land(desk, "55568732838", b"A")
    assert code == 200 and "rejected" not in body and row(desk, "55568732838")["rails"] == facecrop.RAILS
    assert bank.View(desk).keys(choice(55568732838, "Meteor"))["full"] == "bank/55568732838-full.jpg"


def test_a_team_crop_and_a_desk_without_a_detector_are_not_judged(desk, monkeypatch):
    bank_meteor(desk, "1", card_type="group")
    monkeypatch.setattr(facecrop, "portrait_check", lambda data: pytest.fail("a team crop has no one-face rule"))
    land(desk, "1")
    assert not row(desk, "1").get("rejected")
    monkeypatch.undo()
    monkeypatch.setattr(facecrop, "available", lambda: False)
    bank_meteor(desk, "2")
    assert land(desk, "2")[0] == 200 and not row(desk, "2").get("rejected") and not row(desk, "2").get("rails")


def banked_before_the_rule(desk, monkeypatch, *pids_tags) -> None:
    """Crops banked on 18 Dec, before the rule: no rails on them."""
    bank_meteor(desk, *[p for p, _t in pids_tags])
    with monkeypatch.context() as m:
        m.setattr(facecrop, "portrait_check", lambda data: None)     # no detector on 18 Dec's path
        for pid, tag in pids_tags:
            land(desk, pid, tag)
            desk.images.put(bank.bank_key(pid, "full"), b"\xff\xd8\xff\xe0" + tag * 2000 + b"\xff\xd9", "image/jpeg")


def test_crops_banked_before_the_rule_are_looked_at_a_few_per_tick_until_none_is_left(desk, monkeypatch, verdicts):
    banked_before_the_rule(desk, monkeypatch, ("55574673286", b"C"), ("55568732838", b"A"))
    note = bank.recheck(desk, desk.now())
    assert note == "Bank: 2 one-person crops looked at for a face, 1 refused."
    assert row(desk, "55574673286")["rejected"] == facecrop.SMALL_FACE
    assert row(desk, "55568732838")["rails"] == facecrop.RAILS
    state = desk.store.get(bank.CACHE, bank.FACES_DOC)
    assert (state["done"], state["checked"], state["refused"], state["rails"]) == (True, 2, 1, facecrop.RAILS)
    # Done: the sweep reads nothing more until the rails change.
    monkeypatch.setattr(desk.store, "query", lambda *a, **k: pytest.fail("the sweep is over"))
    assert bank.recheck(desk, desk.now()) == ""


def test_the_sweep_stops_at_its_budget_and_goes_on_next_tick(desk, monkeypatch, verdicts):
    banked_before_the_rule(desk, monkeypatch, ("1", b"A"), ("2", b"B"))
    assert bank.recheck(desk, desk.now(), budget_s=0) == ""
    clock = iter([0.0, 0.0, 9.0])          # the deadline, crop 1 in time, crop 2 too late
    monkeypatch.setattr(bank.time, "monotonic", lambda: next(clock, 99.0))
    assert bank.recheck(desk, desk.now(), budget_s=1.0) == "Bank: 1 one-person crop looked at for a face, 0 refused, 1 to go."
    assert desk.store.get(bank.CACHE, bank.FACES_DOC)["done"] is False
    monkeypatch.setattr(bank.time, "monotonic", lambda: 0.0)
    assert bank.recheck(desk, desk.now()) == "Bank: 1 one-person crop looked at for a face, 1 refused."
    assert desk.store.get(bank.CACHE, bank.FACES_DOC)["done"] is True


def test_a_pick_looks_at_a_banked_crop_before_using_it(desk, monkeypatch, verdicts):
    banked_before_the_rule(desk, monkeypatch, ("55574673286", b"C"), ("55568732838", b"A"))
    meteor_2 = {**choice(55574673286, "Meteor"), "tier": 1, "shoot": "valorantesports:2026-10-07"}
    meteor_1 = {**choice(55568732838, "Meteor"), "tier": 1, "shoot": "valorantesports:2026-10-04"}
    assert bank.View(desk).keys(meteor_2) is not None, "a plain read (a slot's bytes) does not look"
    assert bank.View(desk, check=True).keys(meteor_2) is None
    assert row(desk, "55574673286")["rejected"] == facecrop.SMALL_FACE
    assert bank.View(desk, check=True).keys(meteor_1) is not None and row(desk, "55568732838")["rails"] == facecrop.RAILS


def test_prefer_banked_never_stores_a_refused_crop_on_a_card(desk, monkeypatch, verdicts):
    banked_before_the_rule(desk, monkeypatch, ("55568732838", b"A"), ("55574673286", b"C"), ("55581128977", b"A"))
    other = {**choice(55568732838, "Meteor"), "tier": 1, "shoot": "valorantesports:2026-10-04"}
    wide = {**choice(55574673286, "Meteor"), "tier": 1, "shoot": "valorantesports:2026-10-07"}
    spare = {**choice(55581128977, "Meteor"), "tier": 1, "shoot": "valorantesports:2026-10-12"}
    got = photopick.prefer_banked(desk, {"slot1": other, "slot2": wide, "candidates": [spare]})
    assert got["slot1"]["flickr_id"] == "55568732838"
    assert got["slot2"]["flickr_id"] == "55581128977" and got["slot2"]["why"].endswith("(banked: ready at once)")
    assert row(desk, "55574673286")["rejected"] == facecrop.SMALL_FACE
    assert [c["flickr_id"] for c in got["candidates"]] == ["55574673286"], "its own photo stays a candidate: " \
        "downloaded, it goes through the face rails like any other"
    assert photojobs.ready_slot(desk, wide, 2).get("banked") is None, "and its banked crop is never stored"



def test_a_slot_never_stores_a_banked_crop_that_fails(desk, monkeypatch, verdicts):
    # The results lane and a slot moving on after a refusal (photojobs.assign) store a pick's bytes in the
    # draft's transaction: the crop is looked at before it (stand_ins), never inside.
    banked_before_the_rule(desk, monkeypatch, ("55574673286", b"C"), ("55568732838", b"A"))
    d = make_draft(desk, title="Meteor turns 27 today", photoSubject="Meteor",
                   subjects=[{"kind": "person", "name": "Meteor", "handle": "Meteor"}])
    wide = {**choice(55574673286, "Meteor"), "tier": 1, "shoot": "valorantesports:2026-10-07"}
    good = {**choice(55568732838, "Meteor"), "tier": 1, "shoot": "valorantesports:2026-10-04"}
    doc = photojobs.assign(desk, d["id"], "2", wide)
    assert not doc["photos"]["2"].get("banked") and slot_wants(doc["photos"]["2"]), "it waits for the rails"
    assert row(desk, "55574673286")["rejected"] == facecrop.SMALL_FACE
    doc = photojobs.assign(desk, d["id"], "1", good)
    assert doc["photos"]["1"].get("banked") is True


def test_the_sweep_for_waiting_slots_does_not_fill_one_from_a_crop_that_fails(desk, monkeypatch, verdicts):
    d = make_draft(desk, title="Meteor turns 27 today", photoSubject="Meteor",
                   subjects=[{"kind": "person", "name": "Meteor", "handle": "Meteor"}])
    wide = {**choice(55574673286, "Meteor"), "tier": 1, "shoot": "valorantesports:2026-10-07"}
    photojobs.assign(desk, d["id"], "2", wide)                  # nothing banked yet: the slot waits
    banked_before_the_rule(desk, monkeypatch, ("55574673286", b"C"))
    assert photojobs.sweep_stand_ins(desk)[0] == 0
    assert row(desk, "55574673286")["rejected"] == facecrop.SMALL_FACE
    assert not photojobs.get_draft(desk, d["id"])["photos"]["2"].get("banked")
