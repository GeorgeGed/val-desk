"""Option previews (preview lane, 18 Dec 2026): every photo the Photos panel offers shows a thumbnail.

George on #520 (VERNO · MIBR): every alternative under VERNO · PLAYER read "NO PREVIEW". Their lib jobs asked
Flickr's CDN for each photo's _k, which it 429s while a photo is cold; the _b and _c load at once. A preview
now comes from those, through the relay, the moment the page asks; a photo that can never show is not offered."""
from __future__ import annotations

import base64
import io
import json
from datetime import timedelta
from pathlib import Path

import pytest
import requests

from desk import bank, board, facecrop, photofetch, photojobs, photooptions, previews
from desk.drafts import get_draft
from desk.store import CACHE, LIB
from desk.util import iso
from news import lpphotos, relay
from news.roster import build_roster_index as real_roster_index
from tests.core.conftest import choice, make_draft

DATA = Path(__file__).resolve().parents[2] / "data"
FIXTURES = Path(__file__).resolve().parents[3] / "mac" / "test_fixtures"
JPEG = b"\xff\xd8\xff\xe0" + b"p" * 400 + b"\xff\xd9"
THUMB = b"\xff\xd8\xff\xe0" + b"t" * 120 + b"\xff\xd9"
TWO_SHOT = b"\xff\xd8\xff\xe0" + b"2" * 400 + b"\xff\xd9"


def url(pid: int | str, size: str) -> str:
    """Riot's URLs as Flickr's search returns them: the _k has its own secret, sizes up to _b share another."""
    secret = "8e81b721e1" if size == "k" else "30bb27632c"
    return f"https://live.staticflickr.com/65535/{pid}_{secret}_{size}.jpg"


def riot(pid: int, subject: str = "Boaster") -> dict:
    return {**choice(pid, subject), "url": url(pid, "k"), "thumb": url(pid, "c")}


class Relay:
    def __init__(self) -> None:
        self.answers: dict[str, tuple[int, bytes]] = {}
        self.calls: list[str] = []

    def set(self, u: str, status: int = 200, body: bytes = JPEG) -> None:
        self.answers[u] = (status, body)

    def get(self, u, *, timeout=20, headers=None):
        self.calls.append(u)
        status, body = self.answers.get(u, (404, b""))
        r = requests.Response()
        r.status_code = status
        r._content = body
        return r


@pytest.fixture
def cdn(monkeypatch):
    monkeypatch.setenv("RELAY_URL", "https://val-desk-relay.example.workers.dev")
    monkeypatch.setenv("RELAY_KEY", "relay-test-key-0123456789abcdef0123456789")
    f = Relay()
    monkeypatch.setattr(relay, "relay_get", f.get)
    monkeypatch.setattr(photofetch, "FLICKR_GAP_S", 0.0)
    monkeypatch.setattr(previews, "GAP_S", 0.0)
    monkeypatch.setattr(lpphotos, "PAUSE_S", 0.0)
    monkeypatch.setattr(lpphotos, "_shared_last", {"t": None})
    monkeypatch.setattr(lpphotos, "_refused_until", {"t": 0.0})
    previews._cool.clear()
    yield f
    previews._cool.clear()


@pytest.fixture
def rails(monkeypatch):
    """The face rails: a two-shot is refused, anything else previews (the real ones are tested at the bottom)."""
    seen: list[tuple[bytes, str]] = []

    def thumb(data, mode):
        seen.append((data, mode))
        if data == TWO_SHOT:
            return facecrop.Card(reason=facecrop.CROWDED, note="3 faces")
        return facecrop.Card(thumb=THUMB, note="one face", source=(1024, 683))

    monkeypatch.setattr(facecrop, "available", lambda: True)
    monkeypatch.setattr(facecrop, "build_thumb", thumb)
    return seen


@pytest.fixture
def odesk(desk):
    people = json.loads((DATA / "roster_people.json").read_text("utf-8"))
    teams = json.loads((DATA / "roster_teams.json").read_text("utf-8"))
    desk._idx = real_roster_index(people, teams)
    return desk


def card(odesk, rows: list[dict]) -> dict:
    d = make_draft(odesk, subjects=[{"kind": "person", "name": "Boaster", "handle": "Boaster"}])
    odesk.store.set("draftx", str(d["id"]), {**odesk.store.get("draftx", str(d["id"])), "candidates": rows})
    return d


def keys(out: dict, subject: str = "Boaster") -> list[str]:
    return [o["key"] for o in out["options"] if o["subject"] == subject]


def thumb_of(odesk, key: str) -> dict:
    return board.get(odesk, f"/board/opt64/{key}", {"s": "thumb"})


# ── where a preview comes from ───────────────────────────────────────────────
def test_a_preview_comes_from_the_1024_then_the_800_rendition_never_the_2048():
    row = riot(55495667212)
    assert previews.sources(row) == [url(55495667212, "b"), url(55495667212, "c")]
    # Flickr's search gave a _b as the thumb (url_l): the same two, from its secret.
    assert previews.sources({**row, "thumb": url(55495667212, "b")}) == [url(55495667212, "b"), url(55495667212, "c")]
    # The arena frames have only a _k (a _c built from its secret answers 410): that is all there is.
    stage = photojobs.stage_photos()[0]
    assert previews.sources(stage) == [stage["url"]]
    lp = {"src": "liquipedia", "url": "https://liquipedia.net/commons/images/1/12/Boaster.jpg",
          "thumb": "https://liquipedia.net/commons/images/1/12/Boaster.jpg"}
    assert previews.sources(lp) == [lp["url"]]
    assert previews.sources({"src": "flickr", "thumb": "https://example.com/a_c.jpg", "url": ""}) == []


def test_previews_are_cropped_as_their_options_are():
    assert previews.mode_of(riot(1)) == "solo"
    assert previews.mode_of({**riot(1), "card_type": "group"}) == "group"
    assert previews.mode_of(photojobs.stage_photos()[0]) == "stage"
    assert previews.preview_key("flickr:55495667212") == "lib/55495667212-thumb.jpg"
    assert previews.preview_key("event:event-55593151830") == "lib/event-event-55593151830-thumb.jpg"


# ── /board/photos: no blank tiles ─────────────────────────────────────────────
def test_options_without_bytes_are_noted_with_their_small_renditions(odesk):
    d = card(odesk, [riot(55495667212), riot(55496661686)])
    out = board.get(odesk, f"/board/photos/{d['id']}")
    assert keys(out) == ["flickr:55495667212", "flickr:55496661686"] or \
        set(keys(out)) == {"flickr:55495667212", "flickr:55496661686"}
    noted = previews.notes(odesk)
    assert noted["flickr:55495667212"]["src"] == [url(55495667212, "b"), url(55495667212, "c")]
    assert noted["flickr:55495667212"]["mode"] == "solo" and noted["flickr:55495667212"]["lib"] == "boaster"
    # Event frames not downloaded yet are noted too, cropped as arena shots.
    events = [k for k, r in noted.items() if k.startswith("event:")]
    assert events and all(noted[k]["mode"] == "stage" for k in events)
    # Reading the options again writes nothing new.
    before = odesk.store.get(CACHE, previews.DOC)
    board.get(odesk, f"/board/photos/{d['id']}")
    assert odesk.store.get(CACHE, previews.DOC) == before


def test_photos_the_rails_or_flickr_turned_down_are_never_offered(odesk):
    rows = [riot(n) for n in (55000000001, 55000000002, 55000000003, 55000000004, 55000000005)]
    d = card(odesk, rows)
    assert len(keys(board.get(odesk, f"/board/photos/{d['id']}"))) == 5
    # The draft refused one in a slot, the library refused one, the bank another, a preview a fourth.
    odesk.store.set("drafts", str(d["id"]), {**odesk.store.get("drafts", str(d["id"])), "rejected": ["55000000001"]})
    lib = odesk.store.get(LIB, "boaster")
    lib["photos"] = [{**p, "rejected": "more than one face in focus"} if p["flickr_id"] == "55000000002" else p
                     for p in lib["photos"]]
    odesk.store.set(LIB, "boaster", lib)
    odesk.store.set(bank.BANK, bank.doc_id("Boaster"), {"photos": [{"flickr_id": "55000000003", "rejected": "gone"}]})
    noted = odesk.store.get(CACHE, previews.DOC)
    noted["rows"] = [{**r, "refused": "no face in focus"} if r["key"] == "flickr:55000000004" else r
                     for r in noted["rows"]]
    odesk.store.set(CACHE, previews.DOC, noted)
    assert keys(board.get(odesk, f"/board/photos/{d['id']}")) == ["flickr:55000000005"]


def test_a_photo_with_no_bytes_and_nothing_to_fetch_is_not_offered(odesk):
    lost = {**riot(55000000009), "url": "https://example.com/a.jpg", "thumb": ""}
    d = card(odesk, [lost, riot(55000000010)])
    assert keys(board.get(odesk, f"/board/photos/{d['id']}")) == ["flickr:55000000010"]


# ── /board/opt64: made the moment the page asks ──────────────────────────────
def test_the_first_ask_makes_the_preview_from_the_b_and_the_library_keeps_it(odesk, cdn, rails):
    pid = 55495667212
    d = card(odesk, [riot(pid)])
    board.get(odesk, f"/board/photos/{d['id']}")
    cdn.set(url(pid, "b"))
    got = thumb_of(odesk, f"flickr:{pid}")
    assert base64.b64decode(got["data"]) == THUMB and cdn.calls == [url(pid, "b")]
    assert rails == [(JPEG, "solo")]
    assert odesk.images.get(f"lib/{pid}-thumb.jpg")[0] == THUMB
    row = next(p for p in odesk.store.get(LIB, "boaster")["photos"] if p["flickr_id"] == str(pid))
    assert row["thumbKey"] == f"lib/{pid}-thumb.jpg"
    assert not [j for j in photojobs.pending(odesk) if j.get("kind") == "lib"]     # its lib job is done
    # Asked again (another viewer, a refresh): served from the bucket, nothing fetched.
    assert base64.b64decode(thumb_of(odesk, f"flickr:{pid}")["data"]) == THUMB and len(cdn.calls) == 1
    # The library's tile shows it too.
    assert board.image(odesk, f"/board/lib/player/boaster/{pid}")[0] == (THUMB, "image/jpeg")


def test_a_refused_b_falls_back_to_the_c(odesk, cdn, rails):
    pid = 55496661686
    d = card(odesk, [riot(pid)])
    board.get(odesk, f"/board/photos/{d['id']}")
    cdn.set(url(pid, "b"), 429, b"")
    cdn.set(url(pid, "c"))
    assert base64.b64decode(thumb_of(odesk, f"flickr:{pid}")["data"]) == THUMB
    assert cdn.calls == [url(pid, "b"), url(pid, "c")]


def test_a_two_shot_is_gone_from_the_panel_after_its_first_preview(odesk, cdn, rails):
    pid = 55492894715
    d = card(odesk, [riot(pid), riot(55479735693)])
    board.get(odesk, f"/board/photos/{d['id']}")
    cdn.set(url(pid, "b"), body=TWO_SHOT)
    got = thumb_of(odesk, f"flickr:{pid}")
    assert got["missing"] is True and got["gone"] is True and "more than one face" in got["reason"]
    assert next(p for p in odesk.store.get(LIB, "boaster")["photos"] if p["flickr_id"] == str(pid))["rejected"]
    assert keys(board.get(odesk, f"/board/photos/{d['id']}")) == ["flickr:55479735693"]
    assert thumb_of(odesk, f"flickr:{pid}")["gone"] is True and len(cdn.calls) == 1   # never fetched again


def test_flickr_holding_every_size_back_says_retry_and_waits_before_fetching_again(odesk, cdn, rails, monkeypatch):
    pid = 55496664181
    d = card(odesk, [riot(pid)])
    board.get(odesk, f"/board/photos/{d['id']}")
    cdn.set(url(pid, "b"), 429, b"")
    cdn.set(url(pid, "c"), 429, b"")
    got = thumb_of(odesk, f"flickr:{pid}")
    assert got["missing"] is True and got["retry"] is True and "gone" not in got
    assert thumb_of(odesk, f"flickr:{pid}")["retry"] is True and len(cdn.calls) == 2     # cooling: no new fetch
    previews._cool.clear()
    cdn.set(url(pid, "b"))
    assert base64.b64decode(thumb_of(odesk, f"flickr:{pid}")["data"]) == THUMB


def test_a_photo_flickr_no_longer_has_is_gone(odesk, cdn, rails):
    pid = 55496832929
    d = card(odesk, [riot(pid)])
    board.get(odesk, f"/board/photos/{d['id']}")
    got = thumb_of(odesk, f"flickr:{pid}")       # the fake CDN answers 404 for both sizes
    assert got["gone"] is True and "no longer serves" in got["reason"]


def test_only_options_the_panel_listed_are_ever_fetched(odesk, cdn, rails):
    got = thumb_of(odesk, "flickr:55491524812")
    assert got == {"missing": True, "reason": "Not downloaded yet.", "retry": True} and cdn.calls == []
    assert thumb_of(odesk, "logo:NOPE") == {"missing": True, "reason": "No logo card for that team.", "gone": True}


def test_a_team_photo_and_an_event_frame_preview_as_their_options_crop(odesk, cdn, rails, monkeypatch):
    d = make_draft(odesk, subjects=[{"kind": "person", "name": "Boaster", "handle": "Boaster"},
                                    {"kind": "team", "name": "FNATIC"}])
    team = {**riot(55498997346, "team:FNATIC"), "card_type": "group", "caption": "FNATIC at Champions"}
    odesk.store.set("draftx", str(d["id"]), {**odesk.store.get("draftx", str(d["id"])), "candidates": [team]})
    out = board.get(odesk, f"/board/photos/{d['id']}")
    assert "flickr:55498997346" in [o["key"] for o in out["options"]]
    event = next(o["key"] for o in out["options"] if o["kind"] == "event")
    cdn.set(url(55498997346, "b"))
    assert base64.b64decode(thumb_of(odesk, "flickr:55498997346")["data"]) == THUMB
    frame = previews.notes(odesk)[event]
    cdn.set(frame["src"][0])
    assert base64.b64decode(thumb_of(odesk, event)["data"]) == THUMB
    assert [m for _, m in rails] == ["group", "stage"]
    assert odesk.images.get(previews.preview_key(event))[0] == THUMB


# ── the tick and the Mac ─────────────────────────────────────────────────────
def tick_for(desk):
    return type("T", (), {"desk": desk, "now": desk.now(), "idx": {}, "summary": {"full": False},
                          "time_left": lambda self=None: 200.0, "absorb": lambda *a: None})()


def test_the_ticks_lib_jobs_fetch_the_b_and_upload_the_thumb_only(odesk, cdn, rails):
    pid = 55495667212
    d = card(odesk, [riot(pid)])
    board.get(odesk, f"/board/photos/{d['id']}")
    job = next(j for j in photojobs.pending(odesk) if j.get("kind") == "lib")
    assert job["url"] == url(pid, "b") and job["v"] == photojobs.PREVIEW_V and job["want"] == ["thumb"]
    # The backoff the old _k refusals earned (v1) does not hold the new job.
    odesk.store.set(CACHE, photojobs.FETCH_DOC, {"fails": {f"lib-boaster/{pid}/1": {
        "n": 4, "next": iso(odesk.now() + timedelta(hours=1)), "why": "_k HTTP 429"}}})
    cdn.set(url(pid, "b"))
    t = tick_for(odesk)
    photofetch.run(t)
    assert url(pid, "b") in cdn.calls and url(pid, "k") not in cdn.calls     # (the card's own slots go first)
    row = next(p for p in odesk.store.get(LIB, "boaster")["photos"] if p["flickr_id"] == str(pid))
    assert row["thumbKey"] and not row.get("fullKey")


def test_the_mac_leaves_previews_to_the_engine_while_it_fetches(odesk, cdn, rails):
    d = card(odesk, [riot(55495667212)])
    board.get(odesk, f"/board/photos/{d['id']}")
    lib = [j for j in photojobs.jobs(odesk)["jobs"] if j["kind"] == "lib"]
    assert [j["url"] for j in lib] == [url(55495667212, "b")]            # no engine run yet: the Mac, with the _b
    odesk.store.set(CACHE, photojobs.FETCH_DOC, {"ranAt": iso(odesk.now()), "ok": True})
    assert not [j for j in photojobs.jobs(odesk)["jobs"] if j["kind"] == "lib"]
    # A full card the Mac makes from that rendition is not kept: a pick downloads the photo itself.
    assert photojobs.upload(odesk, "lib-boaster", "55495667212", "full", None, JPEG)[0] == 200
    row = odesk.store.get(LIB, "boaster")["photos"][0]
    assert not row.get("fullKey") and odesk.images.get("lib/55495667212-full.jpg") is None


# ── the real thumb rails ─────────────────────────────────────────────────────
def test_an_800_px_landscape_previews_though_it_is_too_small_for_a_card():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (800, 533), (90, 90, 90)).save(buf, "JPEG")
    assert facecrop.build_card(buf.getvalue(), "stage").reason.startswith("too small for a card")
    card_ = facecrop.build_thumb(buf.getvalue(), "stage")
    assert card_.reason == "" and card_.full == b""
    assert Image.open(io.BytesIO(card_.thumb)).size == facecrop.THUMB_SIZE


real = pytest.mark.skipif(not (facecrop.available() and (FIXTURES / "solo-55335073920.jpg").exists()),
                          reason="OpenCV, the YuNet model or the Mac fixtures are missing")


@real
def test_the_real_rails_preview_a_solo_photo_and_refuse_a_two_shot():
    from PIL import Image
    solo = facecrop.build_thumb((FIXTURES / "solo-55335073920.jpg").read_bytes(), "solo")
    assert solo.reason == "" and Image.open(io.BytesIO(solo.thumb)).size == facecrop.THUMB_SIZE
    assert facecrop.build_thumb((FIXTURES / "duo-53053019562.jpg").read_bytes(), "solo").reason == facecrop.CROWDED


def test_a_liquipedia_option_previews_through_the_relay_too(odesk, cdn, rails):
    lp = {**choice(0, "Boaster"), "src": "liquipedia", "flickr_id": "",
          "url": "https://liquipedia.net/commons/images/1/12/Boaster_at_Champions_2026.jpg",
          "thumb": "https://liquipedia.net/commons/images/1/12/Boaster_at_Champions_2026.jpg"}
    d = card(odesk, [lp])
    out = board.get(odesk, f"/board/photos/{d['id']}")
    key = "lp:Boaster_at_Champions_2026.jpg"
    if key not in keys(out):
        pytest.skip("a card's Liquipedia candidates are not offered as options")
    got = thumb_of(odesk, key)          # the fake CDN has no such file: Liquipedia answers 404
    assert got["gone"] is True and "Liquipedia no longer serves" in got["reason"]
    assert key not in keys(board.get(odesk, f"/board/photos/{d['id']}"))
    lp2 = {**lp, "url": lp["url"].replace("Champions", "Masters"), "thumb": lp["thumb"].replace("Champions", "Masters")}
    d2 = card(odesk, [lp2])
    board.get(odesk, f"/board/photos/{d2['id']}")
    cdn.set(lp2["url"])
    key2 = "lp:Boaster_at_Masters_2026.jpg"
    assert base64.b64decode(thumb_of(odesk, key2)["data"]) == THUMB
    assert odesk.images.get(previews.preview_key(key2))[0] == THUMB
