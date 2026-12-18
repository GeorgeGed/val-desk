"""Photos: Mac helper jobs -> upload -> hasImages and imgV; reject -> next candidate; new photo; picks; images."""
from __future__ import annotations

import base64

import pytest

from desk import board, photojobs
from desk.drafts import PHOTO_WAIT, get_draft
from desk.store import QUEUE
from desk.tick import run_tick

from .conftest import JPEG, PNG, make_draft
from .conftest import choice as fake_choice


def draft_from_tick(desk, fake) -> dict:
    fake.x_items = [fake.item(1, "Fnatic sign Boaster")]
    run_tick(desk)
    return board.get(desk, "/board/feed")["drafts"][0]


def view(desk, draft_id):
    return board.get(desk, f"/board/draft/{draft_id}")["draft"]


def test_job_upload_then_images_show(desk, fake):
    d = draft_from_tick(desk, fake)
    # Round 3 (ROUND3 contract 2): never "Photo on its way"; the feed row drops an empty imgMsg.
    assert d["hasImages"] is False and d.get("imgMsg", "") == "" and d["imgV"] == "1"
    jobs = photojobs.jobs(desk)["jobs"]
    mine = [j for j in jobs if j["kind"] == "draft" and j["id"] == str(d["id"])]
    assert [j["slot"] for j in mine] == ["1", "2"]
    j1 = mine[0]
    assert j1["url"].endswith("_k.jpg") and j1["thumb"].endswith("_c.jpg") and j1["want"] == ["full", "thumb"]
    assert j1["upload"]["full"] == f"/photos/upload/{d['id']}/1?kind=full&v=1"
    assert j1["reject"] == f"/photos/reject/{d['id']}/1?v=1"
    assert photojobs.upload(desk, str(d["id"]), "1", "full", "1", JPEG)[0] == 200
    after = view(desk, d["id"])
    assert after["hasImages"] is True and after["imgV"] == "2"
    assert after["imgMsg"] == "" != PHOTO_WAIT   # slot 2 still waiting, and no wait message
    got, _ = board.image(desk, f"/board/img/{d['id']}/1", {"s": "thumb"})
    assert got == (JPEG, "image/jpeg")          # no thumb yet: the full stands in
    assert photojobs.upload(desk, str(d["id"]), "1", "thumb", "1", PNG)[0] == 200
    assert board.image(desk, f"/board/img/{d['id']}/1", {"s": "thumb"})[0] == (PNG, "image/png")
    assert board.image(desk, f"/board/img/{d['id']}/1", {"v": "1.3"})[0] == (JPEG, "image/jpeg")
    photojobs.upload(desk, str(d["id"]), "2", "full", "1", JPEG)
    photojobs.upload(desk, str(d["id"]), "2", "thumb", "1", JPEG)
    done = view(desk, d["id"])
    assert done["imgMsg"] == "" and done["imgV"] == "5"
    assert not [j for j in photojobs.jobs(desk)["jobs"] if j["kind"] == "draft"]


def test_upload_rules(desk, fake):
    d = draft_from_tick(desk, fake)
    assert photojobs.upload(desk, str(d["id"]), "1", "full", "7", JPEG)[0] == 409
    assert photojobs.upload(desk, str(d["id"]), "1", "full", None, JPEG)[0] == 409
    assert photojobs.upload(desk, str(d["id"]), "1", "full", "1", b"not an image at all")[0] == 400
    assert photojobs.upload(desk, str(d["id"]), "1", "huge", "1", JPEG)[0] == 400
    assert photojobs.upload(desk, str(d["id"]), "3", "full", "1", JPEG)[0] == 400
    assert photojobs.upload(desk, "999", "1", "full", "1", JPEG)[0] == 404


def test_reject_moves_to_the_next_candidate(desk, fake):
    d = draft_from_tick(desk, fake)
    status, out = photojobs.reject(desk, str(d["id"]), "2", "1", "no face")
    assert status == 200 and out["next"]["url"].endswith("1003_k.jpg")
    after = view(desk, d["id"])
    assert after["imgV"] == "2"
    job2 = [j for j in photojobs.jobs(desk)["jobs"] if j["id"] == str(d["id"]) and j["slot"] == "2"][0]
    assert job2["flickrId"] == "1003" and job2["v"] == 2
    assert photojobs.upload(desk, str(d["id"]), "2", "full", "1", JPEG)[0] == 409   # the old version is stale
    assert photojobs.reject(desk, str(d["id"]), "2", "1", "late")[0] == 409
    photojobs.reject(desk, str(d["id"]), "2", "2", "blurry")
    photojobs.reject(desk, str(d["id"]), "2", None, "blurry")
    stored = get_draft(desk, d["id"])
    assert set(stored["rejected"]) == {"1002", "1003", "1004"}
    # Every candidate refused: image 2 is an event frame, never nothing (George, 14 Dec 2026).
    assert (stored["photos"]["2"]["src"], stored["photos"]["2"]["flickrId"]) == ("stock", "900")
    assert view(desk, d["id"])["imgMsg"] == ""                # its bytes are coming: no wait message
    # And when the event frames are refused too, the slot says so and health has a row about it.
    photojobs.reject(desk, str(d["id"]), "2", str(stored["photos"]["2"]["v"]), "too small")
    stored = get_draft(desk, d["id"])
    assert not (stored["photos"]["2"] or {}).get("url")
    assert view(desk, d["id"])["imgMsg"].startswith("No usable photo of Boaster left")
    assert any("has no image 2" in r["error"] for r in desk.store.query("errors", []))


def test_new_photo_keeps_old_bytes_until_new_ones_land(desk, fake):
    d = draft_from_tick(desk, fake)
    photojobs.upload(desk, str(d["id"]), "1", "full", "1", JPEG)
    out = board.post(desk, f"/board/draft/{d['id']}/newphoto/1")
    assert out == {"ok": True, "pending": True}
    now = view(desk, d["id"])
    assert now["hasImages"] is True and now["imgMsg"] == ""
    assert board.image(desk, f"/board/img/{d['id']}/1")[0] == (JPEG, "image/jpeg")
    v = get_draft(desk, d["id"])["photos"]["1"]["v"]
    photojobs.upload(desk, str(d["id"]), "1", "full", str(v), PNG)
    assert board.image(desk, f"/board/img/{d['id']}/1")[0] == (PNG, "image/png")


def test_new_photo_queues_a_search_when_candidates_run_out(desk, fake):
    d = make_draft(desk)
    board.post(desk, f"/board/draft/{d['id']}/newphoto/1")
    board.post(desk, f"/board/draft/{d['id']}/newphoto/1")
    out = board.post(desk, f"/board/draft/{d['id']}/newphoto/1")
    assert out == {"ok": True, "pending": True}
    assert desk.store.get(QUEUE, f"newphoto-{d['id']}-1")["status"] == "queued"
    assert view(desk, d["id"])["imgMsg"] == "Looking for more photos of Boaster."
    run_tick(desk)
    stored = get_draft(desk, d["id"])
    assert stored["photos"]["1"]["flickrId"] == "1001" and stored["pending"]["newphoto"] == []
    assert desk.store.get(QUEUE, f"newphoto-{d['id']}-1")["status"] == "done"


def test_new_photo_without_flickr_says_so(desk):
    desk.env["FLICKR_KEY"] = ""
    d = make_draft(desk)
    board.post(desk, f"/board/draft/{d['id']}/newphoto/2")
    board.post(desk, f"/board/draft/{d['id']}/newphoto/2")
    out = board.post(desk, f"/board/draft/{d['id']}/newphoto/2")
    assert out["error"].startswith("No unused photos of Boaster left.")
    assert view(desk, d["id"])["imgMsg"] == "No unused photos of Boaster left."
    assert board.post(desk, f"/board/draft/{d['id']}/newphoto/3") == {"error": "Image slot must be 1 or 2."}


def test_picks(desk, fake):
    d = make_draft(desk)
    board.get(desk, "/board/lib/player", {"name": "aspas", "find": "1"})
    assert board.post(desk, f"/board/draft/{d['id']}/pick/1", {"kind": "player", "name": "aspas", "photo": "2002"}) == {"ok": True}
    assert get_draft(desk, d["id"])["photos"]["1"]["flickrId"] == "2002"
    assert board.post(desk, f"/board/draft/{d['id']}/pick/2", {"kind": "player", "name": "aspas"}) == {"ok": True}
    assert get_draft(desk, d["id"])["photos"]["2"]["flickrId"] == "2001"
    assert board.post(desk, f"/board/draft/{d['id']}/pick/2", {"kind": "player", "name": "Boaster", "photo": "777"}) == {"ok": True}
    assert fake.calls["photo_by_id"] == ["777"]
    assert "error" in board.post(desk, f"/board/draft/{d['id']}/pick/1", {"kind": "player", "name": "x", "photo": "abc"})
    assert "error" in board.post(desk, f"/board/draft/{d['id']}/pick/1", {"kind": "team", "name": "Fnatic"})
    assert "error" in board.post(desk, f"/board/draft/{d['id']}/pick/1", {"kind": "maps", "name": "https://vlr.gg/1/x"})
    assert "error" in board.post(desk, f"/board/draft/{d['id']}/pick/1", {"kind": "stock", "name": "nope"})


def test_stock_pick_uses_cached_bytes(desk, fake):
    d = make_draft(desk)
    job = [j for j in photojobs.jobs(desk)["jobs"] if j["kind"] == "stock"][0]
    assert job["id"] == "stock" and job["slot"] == "stage-1"
    assert board.image(desk, "/board/lib/stock/stage-1")[0] is None
    photojobs.upload(desk, "stock", "stage-1", "full", None, JPEG)
    photojobs.upload(desk, "stock", "stage-1", "thumb", None, PNG)
    assert not [j for j in photojobs.jobs(desk)["jobs"] if j["kind"] == "stock"]
    assert board.image(desk, "/board/lib/stock/stage-1")[0] == (PNG, "image/png")
    assert board.post(desk, f"/board/draft/{d['id']}/pick/1", {"kind": "stock", "name": "stage-1"}) == {"ok": True}
    v = view(desk, d["id"])
    assert v["hasImages"] is True and v["imgMsg"] == ""
    assert board.image(desk, f"/board/img/{d['id']}/1")[0] == (JPEG, "image/jpeg")


def test_board_upload_and_player_add(desk):
    d = make_draft(desk)
    b64 = base64.b64encode(PNG).decode()
    out = board.post(desk, f"/board/draft/{d['id']}/photo/1", {"base64": b64, "mime": "image/png"})
    assert out["ok"] is True
    v = view(desk, d["id"])
    assert v["hasImages"] is True and v["imgV"] == "2"
    assert board.image(desk, f"/board/img/{d['id']}/1")[0] == (PNG, "image/png")
    assert "error" in board.post(desk, f"/board/draft/{d['id']}/photo/1", {"base64": "!!!", "mime": "image/png"})
    assert "error" in board.post(desk, f"/board/draft/{d['id']}/photo/1",
                                 {"base64": base64.b64encode(b"hello world, not a picture").decode()})
    added = board.post(desk, "/board/lib/player/aspas/add", {"base64": base64.b64encode(JPEG).decode(), "mime": "image/jpeg"})
    assert added["name"] == "aspas" and added["photos"][0]["g"] == "mine"
    pid = added["photos"][0]["id"]
    assert board.image(desk, f"/board/lib/player/aspas/{pid}")[0] == (JPEG, "image/jpeg")
    assert board.post(desk, f"/board/draft/{d['id']}/pick/2", {"kind": "player", "name": "aspas", "photo": pid}) == {"ok": True}
    assert board.image(desk, f"/board/img/{d['id']}/2")[0] == (JPEG, "image/jpeg")


def test_player_tile_thumbnails_come_from_the_mac(desk, fake):
    board.get(desk, "/board/lib/player", {"name": "aspas", "find": "1"})
    lib_jobs = [j for j in photojobs.jobs(desk)["jobs"] if j["kind"] == "lib"]
    assert {j["slot"] for j in lib_jobs} == {"2001", "2002"} and lib_jobs[0]["want"] == ["thumb"]
    job = lib_jobs[0]
    got, reason = board.image(desk, f"/board/lib/player/aspas/{job['slot']}")
    assert got is None and reason == "Thumbnail on its way."
    assert photojobs.upload(desk, job["id"], job["slot"], "thumb", None, JPEG)[0] == 200
    assert board.image(desk, f"/board/lib/player/aspas/{job['slot']}")[0] == (JPEG, "image/jpeg")
    other = [j for j in lib_jobs if j["slot"] != job["slot"]][0]
    assert photojobs.reject(desk, other["id"], other["slot"], None, "no face")[0] == 200
    assert not [j for j in photojobs.jobs(desk)["jobs"] if j["kind"] == "lib"]
    tiles = board.get(desk, "/board/lib/player", {"name": "aspas"})["photos"]
    assert [t["id"] for t in tiles] == [job["slot"]]


def test_missing_images_explain_themselves(desk):
    d = make_draft(desk)
    assert board.image(desk, f"/board/img/{d['id']}/1") == (None, "No image 1 for this draft.")
    assert board.image(desk, "/board/img/999/1") == (None, "Draft 999 not found.")
    assert board.image(desk, "/board/video/1") == (None, "No video.")
    # Round 3: George's logo cards are on (contract 4); a team without a card has none.
    got, _ = board.image(desk, "/board/lib/logo/team/Fnatic")
    assert got is not None and got[1] == "image/jpeg" and got[0][:2] == b"\xff\xd8"
    assert board.image(desk, "/board/lib/logo/team/Nobody%20FC") == (None, "No logo card for that team.")
    assert board.image(desk, "/board/lib/plate/event/Masters") == (None, "Event plates are off in this beta.")
    assert board.image(desk, "/nowhere")[0] is None


def _helper():
    """mac/photo_helper.py's own job parser, when the helper sits beside the engine (stdlib-only import)."""
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[3] / "mac" / "photo_helper.py"
    if not path.is_file():
        pytest.skip("mac/photo_helper.py is not here")
    import sys

    name = "val_photo_helper"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod             # dataclasses look their module up while the class is built
    spec.loader.exec_module(mod)
    return mod


def test_every_job_parses_in_the_mac_helper(desk, fake):
    fake.x_items = [fake.item(1, "Fnatic sign Boaster")]
    run_tick(desk)
    d = board.get(desk, "/board/feed")["drafts"][0]
    photojobs.assign(desk, d["id"], "2", {**fake_choice(77, "Fnatic"), "card_type": "group"})
    board.get(desk, "/board/lib/player", {"name": "aspas", "find": "1"})
    listed = photojobs.jobs(desk)["jobs"]
    # Round 3: the photo bank's downloads ride the same queue, and today's helper reads them as it is.
    assert {j["kind"] for j in listed} == {"draft", "lib", "stock", "bank"}
    helper = _helper()
    parsed = [helper.parse_job(j) for j in listed]
    assert all(p is not None for p in parsed), [j for j, p in zip(listed, parsed) if p is None]
    modes = {(j["kind"], j["slot"]): p.mode for j, p in zip(listed, parsed)}
    assert modes[("draft", "1")] == "solo" and modes[("draft", "2")] == "group" and modes[("stock", "stage-1")] == "stage"
    for j, p in zip(listed, parsed):
        assert str(p.v) == str(j["v"]) and p.draft == j["id"]
        path = f"/photos/upload/{p.draft}/{p.slot}?kind=thumb&v={p.v}"
        assert path == j["upload"]["thumb"]
    # The helper sends the thumb first, then the full, with the same v.
    one = [j for j in listed if j["kind"] == "draft" and j["slot"] == "1"][0]
    assert photojobs.upload(desk, one["id"], "1", "thumb", str(one["v"]), PNG)[0] == 200
    assert view(desk, d["id"])["hasImages"] is True
    assert photojobs.upload(desk, one["id"], "1", "full", str(one["v"]), JPEG)[0] == 200
    lib = [j for j in listed if j["kind"] == "lib"][0]
    assert photojobs.upload(desk, lib["id"], lib["slot"], "thumb", str(lib["v"]), JPEG)[0] == 200
    assert photojobs.upload(desk, lib["id"], lib["slot"], "full", str(lib["v"]), JPEG)[0] == 200
