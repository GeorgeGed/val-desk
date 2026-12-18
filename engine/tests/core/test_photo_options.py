"""Photo options (photos lane, round 3; ROUND3 contract 3): George sees what each slot shows, the other photos he
can use (each person's, each team's logo card and photos, event frames) and puts one in a slot himself."""
from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest

from desk import bank, board, logos, photojobs, photooptions, photopick
from desk.drafts import board_draft, get_draft
from desk.store import CACHE, LIB
from news.roster import build_roster_index as real_roster_index      # bound before the fake replaces it
from tests.core.conftest import choice, make_draft

DATA = Path(__file__).resolve().parents[2] / "data"
SLOT_INFO = {"kind", "caption", "credit", "check", "subject", "key"}
OPTION = {"key", "kind", "subject", "label", "caption", "credit", "check"}
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 2000 + b"\xff\xd9"


@pytest.fixture
def odesk(desk):
    people = json.loads((DATA / "roster_people.json").read_text("utf-8"))
    teams = json.loads((DATA / "roster_teams.json").read_text("utf-8"))
    desk._idx = real_roster_index(people, teams)          # the bundled roster, as production builds it
    return desk


def card(odesk, **fields):
    base = {"subjects": [{"kind": "person", "name": "Boaster", "handle": "Boaster"},
                         {"kind": "team", "name": "FNATIC"}], "secondSubject": "FNATIC"}
    base.update(fields)
    return make_draft(odesk, **base)


def test_the_options_answer_has_exactly_the_contract_shape_and_order(odesk):
    d = card(odesk)
    out = board.get(odesk, f"/board/photos/{d['id']}")
    assert set(out) == {"id", "slots", "options", "subjects"} and out["id"] == str(d["id"])
    assert set(out["slots"]) == {"1", "2"} and all(set(s) == SLOT_INFO for s in out["slots"].values())
    # Boaster, the card's team, and Boaster's own team in the bundled roster (Gentle Mates for 2027).
    assert out["subjects"] == ["Boaster", "team:FNATIC", "team:Gentle Mates"]
    opts = out["options"]
    assert opts and all(set(o) == OPTION for o in opts)
    assert all(o["kind"] in ("photo", "logo", "event") and o["check"] in ("face", "caption", "logo", "event")
               for o in opts)
    kinds = [o["kind"] for o in opts]
    # Boaster's photos, then FNATIC's logo card, then event frames: grouped, in that order.
    assert [o["key"] for o in opts[:2]] == ["flickr:3002", "flickr:3001"] or \
        {o["key"] for o in opts[:2]} == {"flickr:3001", "flickr:3002"}
    logo = next(o for o in opts if o["key"] == "logo:FNC")
    assert logo == {"key": "logo:FNC", "kind": "logo", "subject": "team:FNATIC", "label": "FNATIC logo",
                    "caption": "", "credit": "Logo · FNATIC", "check": "logo"}
    assert kinds.index("logo") > max(i for i, k in enumerate(kinds) if k == "photo" and opts[i]["subject"] == "Boaster")
    assert kinds[-1] == "event" and all(k == "event" for k in kinds[kinds.index("event"):])
    assert sum(1 for o in opts if o["kind"] == "event") <= photooptions.EVENT_MAX


def test_never_used_photos_come_first_then_the_newest_shoot(odesk):
    d = card(odesk)
    newer, older = choice(3003), choice(3001)          # shoots on 12-07 and 12-05
    assert newer["shoot"] > older["shoot"]
    photojobs.record_use(odesk, newer, "story", [], odesk.now(), draft=1)
    odesk.store.set("draftx", str(d["id"]), {**odesk.store.get("draftx", str(d["id"])),
                                              "candidates": [older, newer, choice(3005)]})
    keys = [o["key"] for o in board.get(odesk, f"/board/photos/{d['id']}")["options"] if o["subject"] == "Boaster"]
    assert keys == ["flickr:3005", "flickr:3001", "flickr:3003"]   # never used, newest first; the used one last


def test_a_person_group_holds_at_most_eight(odesk):
    d = card(odesk)
    odesk.store.set("draftx", str(d["id"]), {**odesk.store.get("draftx", str(d["id"])),
                                              "candidates": [choice(4000 + i) for i in range(14)]})
    opts = board.get(odesk, f"/board/photos/{d['id']}")["options"]
    assert sum(1 for o in opts if o["subject"] == "Boaster") == photooptions.GROUP_MAX


def test_an_option_image_comes_in_the_img64_shape(odesk):
    d = card(odesk)
    got = board.get(odesk, "/board/opt64/logo:FNC", {"s": "thumb"})
    assert set(got) == {"mime", "bytes", "parts", "part", "data"} and got["mime"] == "image/jpeg"
    assert base64.b64decode(got["data"])[:2] == b"\xff\xd8" and got["parts"] == 1
    # A Riot photo nobody downloaded yet: missing for now (no relay here to make its preview), worth asking
    # again, and it joins Boaster's library list so the tick's lib jobs bring its thumbnail.
    board.get(odesk, f"/board/photos/{d['id']}")
    assert board.get(odesk, "/board/opt64/flickr:3001", {"s": "thumb"}) == {"missing": True, "retry": True,
                                                                            "reason": "Not downloaded yet."}
    lib = odesk.store.get(LIB, "boaster")
    assert "3001" in [p["flickr_id"] for p in lib["photos"]] and lib["needsThumbs"] is True
    assert any(j.draft == "lib-boaster" and j.slot == "3001" for j in _jobs(odesk))
    odesk.images.put("lib/3001-thumb.jpg", JPEG, "image/jpeg")
    assert board.get(odesk, "/board/opt64/flickr:3001", {"s": "thumb"})["bytes"] == len(JPEG)
    assert board.get(odesk, "/board/opt64/nope:1") == {"missing": True, "reason": "Unknown option key.", "gone": True}


def test_a_photo_on_the_card_has_a_preview_from_the_cards_own_slot(odesk):
    # Draft 494, 18 Dec 2026: photo 2 showed on the card through /board/img64 while /board/opt64 said "Not
    # downloaded yet." for the same photo. Its bytes sit under the card's own keys, not the bank's or the library's.
    d = card(odesk)
    board.post(odesk, f"/board/draft/{d['id']}", {"action": "setphoto", "slot": "1", "key": "flickr:3002"})
    v = str(get_draft(odesk, d["id"])["photos"]["1"]["v"])
    thumb = JPEG[:-2] + b"1" * 40 + b"\xff\xd9"
    assert photojobs.upload(odesk, str(d["id"]), "1", "full", v, JPEG)[0] == 200
    assert photojobs.upload(odesk, str(d["id"]), "1", "thumb", v, thumb)[0] == 200
    assert board.get(odesk, "/board/opt64/flickr:3002", {"s": "thumb"}) == {"missing": True, "retry": True,
                                                                            "reason": "Not downloaded yet."}
    assert board.get(odesk, f"/board/photos/{d['id']}")["slots"]["1"]["key"] == "flickr:3002"
    assert base64.b64decode(board.get(odesk, "/board/opt64/flickr:3002", {"s": "thumb"})["data"]) == thumb
    assert base64.b64decode(board.get(odesk, "/board/opt64/flickr:3002")["data"]) == JPEG
    # Reading the options again writes nothing new; a photo on no card stays missing.
    before = odesk.store.get(CACHE, photooptions.SLOT_PHOTOS_DOC)
    board.get(odesk, f"/board/photos/{d['id']}")
    assert odesk.store.get(CACHE, photooptions.SLOT_PHOTOS_DOC) == before and len(before["rows"]) == 1
    assert board.get(odesk, "/board/opt64/flickr:3001", {"s": "thumb"})["missing"] is True
    # The library's own copy of the photo still comes first.
    odesk.images.put("lib/3002-thumb.jpg", JPEG, "image/jpeg")
    assert base64.b64decode(board.get(odesk, "/board/opt64/flickr:3002", {"s": "thumb"})["data"]) == JPEG


def test_a_liquipedia_photo_on_the_card_has_a_preview_and_the_notes_stay_short(odesk, monkeypatch):
    from desk.drafts import mutate_draft
    d = card(odesk)
    url = "https://liquipedia.net/commons/images/1/12/Boaster_at_Champions_2026.jpg"
    key = f"img/{d['id']}/2-5-full.jpg"
    odesk.images.put(key, JPEG, "image/jpeg")

    def lp(doc):
        doc["photos"] = {**(doc.get("photos") or {}), "2": {
            "src": "liquipedia", "url": url, "v": 5, "has": {"full": True}, "keys": {"full": key},
            "subject": "Boaster", "kind": "photo", "caption": "", "credit": "Liquipedia", "check": "caption"}}
        return doc
    mutate_draft(odesk, d["id"], lp)
    lp_key = "lp:Boaster_at_Champions_2026.jpg"
    assert board.get(odesk, f"/board/opt64/{lp_key}", {"s": "thumb"})["reason"] == \
        "Liquipedia photos show once they are in a slot."
    assert board.get(odesk, f"/board/photos/{d['id']}")["slots"]["2"]["key"] == lp_key
    assert base64.b64decode(board.get(odesk, f"/board/opt64/{lp_key}", {"s": "thumb"})["data"]) == JPEG
    # The notes keep the newest SLOT_PHOTOS_MAX photos, one row per option key.
    monkeypatch.setattr(photooptions, "SLOT_PHOTOS_MAX", 2)
    for n in (1, 2, 3):
        photooptions._note_slot_photos(odesk, {"photos": {"1": {
            "src": "flickr", "flickrId": str(9000 + n), "has": {"full": True}, "keys": {"full": f"img/x/{n}.jpg"}}}})
    rows = odesk.store.get(CACHE, photooptions.SLOT_PHOTOS_DOC)["rows"]
    assert [r["key"] for r in rows] == ["flickr:9002", "flickr:9003"] and rows[-1]["thumb"] == "img/x/3.jpg"


def _jobs(desk):
    from desk.photojobs import pending
    return [type("J", (), {"draft": str(j.get("id")), "slot": str(j.get("slot"))}) for j in pending(desk)]


def test_setphoto_with_a_logo_is_ready_at_once_and_stays_georges(odesk):
    d = card(odesk)
    v0 = int(get_draft(odesk, d["id"])["imgV"])
    out = board.post(odesk, f"/board/draft/{d['id']}", {"action": "setphoto", "slot": "2", "key": "logo:FNC"})
    assert "draft" in out and int(out["draft"]["imgV"]) > v0
    slot = get_draft(odesk, d["id"])["photos"]["2"]
    assert slot["src"] == "logo" and slot["has"]["full"] and slot["photoSetBy"] == "george"
    assert out["draft"]["photoInfo"]["2"]["kind"] == "logo"
    assert board.image(odesk, f"/board/img/{d['id']}/2")[0][1] == "image/jpeg"
    # No pick made again replaces it, not even a Riot photo of the subject.
    assert photopick.upgrades(slot, choice(3009, "FNATIC")) is False
    slots = board.get(odesk, f"/board/photos/{d['id']}")["slots"]
    assert slots["2"]["key"] == "logo:FNC" and slots["2"]["check"] == "logo"
    # The panel's answer says so too (contract 2), so "You picked this one." stays after the panel reads again.
    assert slots["2"]["photoSetBy"] == "george" and set(slots["2"]) == SLOT_INFO | {"photoSetBy"}
    assert set(slots["1"]) == SLOT_INFO


def test_setphoto_with_a_banked_photo_is_ready_at_once(odesk):
    d = card(odesk)
    pid = "3005"                                               # shoot 2026-12-09, the newest
    odesk.images.put(bank.bank_key(pid, "full"), JPEG, "image/jpeg")
    odesk.images.put(bank.bank_key(pid, "thumb"), JPEG, "image/jpeg")
    odesk.store.set(bank.BANK, bank.doc_id("Boaster"), {"subject": "Boaster", "photos": [
        {**choice(int(pid)), "fullKey": bank.bank_key(pid, "full"), "thumbKey": bank.bank_key(pid, "thumb")}]})
    opts = board.get(odesk, f"/board/photos/{d['id']}")["options"]
    assert opts[0]["key"] == "flickr:3005"                          # banked, never used, newest shoot
    out = board.post(odesk, f"/board/draft/{d['id']}", {"action": "setphoto", "slot": "1", "key": "flickr:3005"})
    slot = get_draft(odesk, d["id"])["photos"]["1"]
    assert slot["flickrId"] == pid and slot["has"]["full"] and slot["banked"] and slot["photoSetBy"] == "george"
    assert out["draft"]["photoInfo"]["1"]["kind"] == "photo"
    assert board.get(odesk, "/board/opt64/flickr:3005")["bytes"] == len(JPEG)


def test_setphoto_with_a_photo_still_to_download_shows_a_stand_in_then_the_photo(odesk):
    d = card(odesk)
    board.post(odesk, f"/board/draft/{d['id']}", {"action": "setphoto", "slot": "1", "key": "flickr:3002"})
    slot = get_draft(odesk, d["id"])["photos"]["1"]
    assert slot["flickrId"] == "3002" and not slot["has"].get("full") and slot["photoSetBy"] == "george"
    assert slot["prevKey"] == "logo:M8"                          # Boaster's own team's logo until it lands
    status, _ = photojobs.upload(odesk, str(d["id"]), "1", "full", str(slot["v"]), JPEG)
    assert status == 200
    after = get_draft(odesk, d["id"])["photos"]["1"]
    assert after["has"]["full"] and not after.get("prevKey") and after["photoSetBy"] == "george"


def test_swapphotos_swaps_slots_cards_and_subjects_and_strands_old_downloads(odesk):
    d = card(odesk, slotSubjects={"1": "Boaster", "2": "FNATIC"}, cards={"1": {"subject": "A"}, "2": None})
    board.post(odesk, f"/board/draft/{d['id']}", {"action": "setphoto", "slot": "2", "key": "logo:FNC"})
    board.post(odesk, f"/board/draft/{d['id']}", {"action": "setphoto", "slot": "1", "key": "flickr:3002"})
    before = get_draft(odesk, d["id"])
    one, two = before["photos"]["1"], before["photos"]["2"]
    out = board.post(odesk, f"/board/draft/{d['id']}", {"action": "swapphotos"})
    after = get_draft(odesk, d["id"])
    assert after["photos"]["1"]["key"] == two["key"] and after["photos"]["2"]["flickrId"] == one["flickrId"]
    assert after["cards"] == {"1": None, "2": {"subject": "A"}}
    assert after["slotSubjects"] == {"1": "FNATIC", "2": "Boaster"}
    assert int(after["photos"]["2"]["v"]) > int(one["v"]) and int(out["draft"]["imgV"]) > int(before["imgV"])
    assert {after["photos"][s]["photoSetBy"] for s in ("1", "2")} == {"george"}
    slots = board.get(odesk, f"/board/photos/{d['id']}")["slots"]
    assert {slots[s].get("photoSetBy") for s in ("1", "2")} == {"george"}
    # The download the Mac helper started for the old slot 1 lands nowhere.
    assert photojobs.upload(odesk, str(d["id"]), "1", "full", str(one["v"]), JPEG)[0] == 409


def test_bad_option_requests_say_what_to_send(odesk):
    d = card(odesk)
    for body, words in (({"action": "setphoto", "slot": "3", "key": "logo:FNC"}, "slot"),
                        ({"action": "setphoto", "slot": "1", "key": "FNC"}, "option key"),
                        ({"action": "setphoto", "slot": "1", "key": "logo:NOPE"}, "gone")):
        assert words in board.post(odesk, f"/board/draft/{d['id']}", body)["error"]
    assert "not found" in board.get(odesk, "/board/photos/99999")["error"]


def test_uploads_and_library_picks_are_georges(odesk):
    d = card(odesk)
    data = "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()
    assert board.post(odesk, f"/board/draft/{d['id']}/photo/2", {"data": data}).get("ok")
    slot = get_draft(odesk, d["id"])["photos"]["2"]
    assert slot["src"] == "upload" and slot["photoSetBy"] == "george"
    assert board_draft(get_draft(odesk, d["id"]), {})["photoInfo"]["2"]["credit"] == "Your photo"
    board.post(odesk, f"/board/draft/{d['id']}/pick/1", {"kind": "stock", "name": photojobs.stage_photos()[0]["key"]})
    assert get_draft(odesk, d["id"])["photos"]["1"]["photoSetBy"] == "george"


def test_logo_cards_are_served_as_5_7_tiles_and_full_cards(odesk):
    import io
    from PIL import Image
    tile = board.image(odesk, "/board/lib/logo/team/FNATIC")[0]
    full = board.image(odesk, "/board/lib/logo/FNC", {"s": "full"})[0]
    assert Image.open(io.BytesIO(tile[0])).size == (360, 504)
    assert Image.open(io.BytesIO(full[0])).size == (1000, 1400) and full[1] == "image/jpeg"
    assert logos.code_of("Fnatic") == "FNC"


def test_a_team_without_a_logo_card_has_no_logo_option(odesk):
    d = make_draft(odesk, photoSubject="Nobody FC", subjects=[{"kind": "team", "name": "Nobody FC"}])
    opts = board.get(odesk, f"/board/photos/{d['id']}")["options"]
    assert not [o for o in opts if o["kind"] == "logo"]
    assert logos.code_of("Nobody FC") is None


def test_photo_info_marks_a_slot_george_picked_by_hand():
    from desk import photoinfo
    slot = {"key": "img/1-full.jpg", "keys": {"full": "img/1-full.jpg"}, "has": {"full": True},
            "kind": "photo", "caption": "x", "credit": "y", "check": "caption", "subject": "s", "photoSetBy": "george"}
    assert photoinfo.info(slot)["photoSetBy"] == "george"
    slot.pop("photoSetBy")
    assert "photoSetBy" not in photoinfo.info(slot)


def test_photo_options_for_a_rostered_player_obey_the_identity_rule():
    # Draft 473 offered YNG Sharks frames (fra, prozin; May 2021) for XLG's Sharks: the old library search matched
    # the word, and the bank kept 2021 downloads. Options now pass the picker's own rule; George's uploads are left alone.
    import json
    from pathlib import Path
    from desk import photooptions as po
    from news.roster import build_roster_index
    data = Path(__file__).resolve().parents[2] / "data"
    people = json.loads((data / "roster_people.json").read_text("utf-8"))
    teams = json.loads((data / "roster_teams.json").read_text("utf-8"))
    idx = build_roster_index(people, teams)
    idx.update({"people": people, "teams": teams})
    wrong = {"src": "flickr", "caption": 'YNG Sharks, Matheus "fra" Fragozo', "taken_at": "2021-05-24T10:00:00Z"}
    right = {"src": "flickr", "caption": "Sharks of Xi Lai Gaming poses during Features Day on August 1, 2026"}
    assert po.identity_ok(wrong, "Sharks", idx) is False
    assert po.identity_ok(right, "Sharks", idx) is True
    assert po.identity_ok({**wrong, "banked": True}, "Sharks", idx) is False    # banked before the rule existed
    assert po.identity_ok({**right, "banked": True}, "Sharks", idx) is True
    assert po.identity_ok({**wrong, "src": "user"}, "Sharks", idx) is True
    assert po.identity_ok(wrong, "Sharks", None) is True
    assert po._row_day({"shoot": "valorantesports:2021-05-22"}) == "2021-05-22"
    # Riot's 2021 uploads carry the caption in the title only; the panel shows the title, so the rule reads it.
    titled = {"src": "flickr", "title": 'YNG Sharks, Matheus "fra" Fragozo', "shoot": "valorantesports:2021-05-26",
              "banked": True}
    assert po.identity_ok(titled, "Sharks", idx) is False


def test_photo_options_never_offer_a_namesakes_frames():
    # Analysis 18 Dec 2026: the bank and the library keep photos by name, so Sharper's Thai Laz could be offered
    # ZETA DIVISION's Japanese Laz (Koji Ushida). The card's own subject entry picks the person.
    import json
    from pathlib import Path
    from desk import photooptions as po
    from news.roster import build_roster_index
    data = Path(__file__).resolve().parents[2] / "data"
    people = json.loads((data / "roster_people.json").read_text("utf-8"))
    teams = json.loads((data / "roster_teams.json").read_text("utf-8"))
    idx = build_roster_index(people, teams)
    idx.update({"people": people, "teams": teams})
    zeta = {"src": "flickr", "caption": "Laz of ZETA DIVISION poses during VCT Pacific Features Day on March 20, 2026"}
    sharper = {"src": "flickr", "caption": "Laz of Sharper Esports poses during Features Day on August 1, 2026"}
    thai = {"name": "Laz", "handle": "Laz", "kind": "person", "flag": "🇹🇭", "team_code": "SHP"}
    assert po.identity_ok(zeta, "Laz", idx, thai) is False
    assert po.identity_ok(sharper, "Laz", idx, thai) is True
    doc = {"subjects": [thai]}
    assert po.card_subject(doc, "laz") is thai and po.card_subject(doc, "Sharks") is None
