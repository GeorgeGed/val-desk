"""New photo passes over the arenas an older picker stored (photos10, coordinator 19 Dec 2026).

At 16:38 on 19 Dec New photo on #498's Kryon slot and #499's MeatZn slot popped the next stored candidate, another
arena ("Riot Flickr · VALORANT Masters London arena"), and never asked the tick: the lists were stored before the
logo cards (pack, Liquipedia, vlr.gg), posts and event art came first (photos8-9), so the vlr.gg logo chain never
ran for existing cards. Now a stored arena is passed over while the tick can look, and the tick's fresh look puts
any arena last. No test here reaches vlr.gg, Liquipedia or Flickr."""
from __future__ import annotations

import pytest

from desk import board, logos, lplogos, vlrlogos
from desk.drafts import get_draft, get_extras, set_extras
from desk.store import QUEUE
from news import photos as ph
from tests.core.conftest import make_draft
from tests.core.test_vlr_logos import KRYON_LOGO, FakeVlr, NoLP, liquipedia_says_no, stored

ARENA = {"src": "stock", "key": "event-55336929193", "flickr_id": "55336929193", "card_type": "stage",
         "title": "VALORANT Masters London arena", "url": "https://live.staticflickr.com/65535/55336929193_k.jpg"}
ARENA2 = {**ARENA, "key": "event-55332197641", "flickr_id": "55332197641"}
SHOWN = {"src": "stock", "key": "event-55134914855", "flickrId": "55134914855", "cardType": "stage", "v": 1,
         "title": "VALORANT Masters Santiago arena", "has": {"full": True}, "keys": {"full": "stock/x-full.jpg"}}
PHOTO = {"src": "flickr", "flickr_id": "55400000001", "subject": "r1seN", "card_type": "solo",
         "url": "https://live.staticflickr.com/65535/55400000001_k.jpg", "owner": "valorantesports"}


def result_card(desk, **kw):
    """#498 "Kryon Esports take the series 2-0 against Revenant XSpark", image 1 (Kryon's side) an arena."""
    subjects = [{"kind": "person", "handle": "r1seN", "name": "r1seN", "team_code": "KRN"},
                {"kind": "person", "handle": "Hoax", "name": "Hoax", "team_code": "RNTX"},
                {"kind": "team", "name": "Kryon Esports", "team_code": "KRN"},
                {"kind": "team", "name": "Revenant XSpark", "team_code": "RNTX"}]
    fields = dict(lane="results", title="Kryon Esports take the series 2-0 against Revenant XSpark",
                  photoSubject="r1seN", secondSubject="Hoax", slotSubjects={"1": "r1seN", "2": "Hoax"},
                  subjects=subjects, photos={"1": dict(SHOWN)},
                  result={"vlrId": "801737", "winner": "Kryon Esports", "loser": "Revenant XSpark", "kind": "series",
                          "event": "VCT 2027: Pacific Kickoff - Last Chance"})
    fields.update(kw)
    return make_draft(desk, **fields)


@pytest.fixture
def tick(desk, monkeypatch):
    """A tick whose photo lane asks the fakes: Liquipedia has no page, vlr.gg has Kryon's, Flickr only arenas."""
    from desk.tick import Tick
    stored(desk, "801737", ("Revenant XSpark", "17180", ""), ("Kryon Esports", "21594", ""))
    monkeypatch.setattr(ph, "pick_photos", lambda api_key, **kw: ({"slot1": dict(ARENA2), "slot2": None,
                                                                    "candidates": []}, [], []))
    t = Tick(desk, desk.now())
    t.idx, t._uses = None, []
    lane = t.photo_lane()
    lane._lp, t.fake_vlr = NoLP(), FakeVlr()
    lane._vlr = t.fake_vlr.client()
    return t


def test_new_photo_passes_over_a_stored_arena_and_the_tick_finds_the_teams_logo(desk, tick):
    doc = result_card(desk)
    set_extras(desk, doc["id"], {"slotCandidates": {"1": [dict(ARENA)], "2": []}})
    assert board.post(desk, f"/board/draft/{doc['id']}/newphoto/1") == {"ok": True, "pending": True}
    assert get_draft(desk, doc["id"])["photos"]["1"]["key"] == SHOWN["key"]          # not another arena
    assert get_extras(desk, doc["id"])["slotCandidates"]["1"] == [ARENA]             # kept, not spent
    assert desk.store.get(QUEUE, f"newphoto-{doc['id']}-1")["status"] == "queued"
    tick.do_newphoto({"draftId": doc["id"], "slot": "1"})
    shown = get_draft(desk, doc["id"])["photos"]["1"]
    assert shown["key"] == "logo:LP-KRYONESPORTS" and logos.code_of("Kryon Esports", desk=desk) == "LP-KRYONESPORTS"
    assert tick.fake_vlr.asked == ["https://www.vlr.gg/team/21594", KRYON_LOGO]  # Liquipedia first, then vlr.gg
    assert lplogos.bank(desk)["kryonesports"]["lp"] == "no Liquipedia team page"


def test_a_stored_photo_still_comes_at_once(desk, tick):
    doc = result_card(desk)
    set_extras(desk, doc["id"], {"slotCandidates": {"1": [dict(ARENA), dict(PHOTO)], "2": []}})
    out = board.post(desk, f"/board/draft/{doc['id']}/newphoto/1")
    assert get_draft(desk, doc["id"])["photos"]["1"]["flickrId"] == PHOTO["flickr_id"]
    assert desk.store.get(QUEUE, f"newphoto-{doc['id']}-1") is None and out["ok"] is True
    assert get_extras(desk, doc["id"])["slotCandidates"]["1"] == [ARENA]             # the arena waits behind it


@pytest.mark.parametrize("why", ["no subject", "no Flickr key"])
def test_with_nothing_to_look_for_new_photo_still_shows_the_next_stored_arena(desk, why):
    # #533 the Kickoff bracket: no subject, so a fresh look has no one to find; the stored arenas are all it has.
    if why == "no Flickr key":
        desk.env["FLICKR_KEY"] = ""
        doc = make_draft(desk, photos={"1": dict(SHOWN)})
    else:
        doc = make_draft(desk, photoSubject="", secondSubject="", subjects=[], photos={"1": dict(SHOWN)})
    set_extras(desk, doc["id"], {"candidates": [dict(ARENA)]})
    board.post(desk, f"/board/draft/{doc['id']}/newphoto/1")
    assert get_draft(desk, doc["id"])["photos"]["1"]["key"] == ARENA["key"]
    assert desk.store.get(QUEUE, f"newphoto-{doc['id']}-1") is None


def test_a_news_cards_stored_arena_waits_too(desk):
    doc = make_draft(desk, photos={"1": dict(SHOWN)})                  # Boaster, a subject to look for
    set_extras(desk, doc["id"], {"candidates": [dict(ARENA)]})
    assert board.post(desk, f"/board/draft/{doc['id']}/newphoto/1") == {"ok": True, "pending": True}
    assert get_extras(desk, doc["id"])["candidates"] == [ARENA]


def test_the_queued_new_photo_on_a_clip_puts_the_arena_last(desk, tick):
    # #472 "rinsat puts up a big round for Kryon Esports": the pick's first image is rinsat's, an arena; its
    # second is Kryon's banked logo card. A clip's image 2 took the first, so it stayed an arena.
    liquipedia_says_no(desk, "Kryon Esports")
    vlrlogos.ensure(desk, ["Kryon Esports"], client=FakeVlr().client())
    doc = make_draft(desk, lane="clips", title="rinsat puts up a big round for Kryon Esports against MZN",
                     photoSubject="rinsat", secondSubject="Kryon Esports", subjects=[],
                     photos={"1": {"src": "video", "key": "", "v": 1, "has": {"full": True},
                                   "keys": {"full": "img/1/1-1-full.jpg"}}, "2": dict(SHOWN)})
    set_extras(desk, doc["id"], {"candidates": [dict(ARENA)]})
    assert board.post(desk, f"/board/draft/{doc['id']}/newphoto/2") == {"ok": True, "pending": True}
    tick.do_newphoto({"draftId": doc["id"], "slot": "2"})
    got = get_draft(desk, doc["id"])["photos"]
    assert got["2"]["key"] == "logo:LP-KRYONESPORTS" and got["1"]["src"] == "video"
