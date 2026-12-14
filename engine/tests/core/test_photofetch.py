"""Photos lane, round 2: the relay client (news/relay.py), the engine's own downloads (desk/photofetch.py),
the face rails on Cloud Run (desk/facecrop.py) and the Mac helper as the fallback (photojobs.jobs)."""
from __future__ import annotations

import io
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from desk import facecrop, photofetch, photojobs
from desk.drafts import get_draft, has_images, needs_photos
from desk.images import MemoryImages
from desk.store import CACHE, ERRORS
from desk.util import iso
from news import lpphotos, relay
from news import photos as news_photos

from .conftest import make_draft

FIXTURES = Path(__file__).resolve().parents[3] / "mac" / "test_fixtures"
SOLO = FIXTURES / "solo-55335073920.jpg"
DUO = FIXTURES / "duo-53053019562.jpg"
CARD = facecrop.Card(thumb=b"\xff\xd8\xff\xe0thumb" + b"t" * 64, full=b"\xff\xd8\xff\xe0full" + b"f" * 64,
                     note="one face", source=(3000, 2000))
PHOTO = b"\xff\xd8\xff\xe0" + b"p" * 300
KEY = "relay-test-key-0123456789abcdef0123456789"


# ── the relay client ─────────────────────────────────────────────────────────
@pytest.fixture
def relay_env(monkeypatch):
    monkeypatch.setenv("RELAY_URL", "https://val-desk-relay.example.workers.dev/")
    monkeypatch.setenv("RELAY_KEY", KEY)


def test_relay_is_off_until_both_values_are_set(monkeypatch):
    monkeypatch.delenv("RELAY_URL", raising=False)
    monkeypatch.delenv("RELAY_KEY", raising=False)
    assert relay.relay_on() is False
    with pytest.raises(relay.RelayOff):
        relay.relay_get("https://live.staticflickr.com/65535/1_abcdef12_k.jpg")
    monkeypatch.setenv("RELAY_URL", "https://val-desk-relay.example.workers.dev")
    assert relay.relay_on() is False
    monkeypatch.setenv("RELAY_KEY", KEY)
    assert relay.relay_on() is True


def test_relay_get_sends_the_key_in_a_header_only(relay_env, monkeypatch):
    seen = {}

    def fake_get(url, headers=None, timeout=None, allow_redirects=None):
        seen.update(url=url, headers=dict(headers or {}), timeout=timeout, allow_redirects=allow_redirects)
        r = requests.Response()
        r.status_code = 200
        r._content = PHOTO
        return r

    monkeypatch.setattr(relay.requests, "get", fake_get)
    target = "https://live.staticflickr.com/65535/55347806562_0a1b2c3d4e_k.jpg?x=1&y=2"
    r = relay.relay_get(target, timeout=7, headers={"Accept": "image/*", "Cookie": "no", "User-Agent": "no"})
    assert r.status_code == 200 and relay.relay_error(r) == ""
    assert seen["url"] == ("https://val-desk-relay.example.workers.dev/fetch?url="
                           "https%3A%2F%2Flive.staticflickr.com%2F65535%2F55347806562_0a1b2c3d4e_k.jpg%3Fx%3D1%26y%3D2")
    assert KEY not in seen["url"]
    assert seen["headers"] == {"x-relay-key": KEY, "Accept": "image/*"}      # no cookie, no user agent
    assert seen["timeout"] == 7 and seen["allow_redirects"] is False


@pytest.mark.parametrize("url,ok", [
    ("https://live.staticflickr.com/65535/1_ab_k.jpg", True),
    ("https://farm66.staticflickr.com/65535/1_ab_k.jpg", True),
    ("https://liquipedia.net/commons/images/a/ab/Boaster.jpg", True),
    ("https://www.reddit.com/r/ValorantCompetitive/new.json", True),
    ("http://live.staticflickr.com/65535/1_ab_k.jpg", False),
    ("https://staticflickr.com/1.jpg", False),
    ("https://live.staticflickr.com.evil.example/1.jpg", False),
    ("https://evilstaticflickr.com/1.jpg", False),
    ("https://user:pw@live.staticflickr.com/1.jpg", False),
    ("https://live.staticflickr.com:8443/1.jpg", False),
    ("https://10.0.0.1/1.jpg", False),
    ("not a url", False),
])
def test_allowed_matches_the_worker_allowlist(url, ok):
    assert relay.allowed(url) is ok


# ── a fake relay and Flickr ──────────────────────────────────────────────────
class FakeRelay:
    def __init__(self) -> None:
        self.answers: dict[str, tuple[int, bytes, dict]] = {}
        self.calls: list[str] = []

    def set(self, url: str, status: int = 200, body: bytes = PHOTO, headers: dict | None = None) -> None:
        self.answers[url] = (status, body, headers or {})

    def get(self, url, *, timeout=20, headers=None):
        self.calls.append(url)
        status, body, extra = self.answers.get(url, (404, b"", {}))
        r = requests.Response()
        r.status_code = status
        r._content = body
        r.headers.update(extra)
        return r


@pytest.fixture
def fake_relay(relay_env, monkeypatch) -> FakeRelay:
    f = FakeRelay()
    monkeypatch.setattr(relay, "relay_get", f.get)
    monkeypatch.setattr(photofetch, "FLICKR_GAP_S", 0.0)       # the 1 s Flickr spacing is tested below
    monkeypatch.setattr(lpphotos, "_shared_last", {"t": None})
    lpphotos.clear_refused_pause()
    yield f
    lpphotos.clear_refused_pause()


@pytest.fixture
def sizes(monkeypatch):
    """flickr.photos.getSizes answers, by photo id."""
    table: dict[str, dict] = {}
    asked: list[str] = []

    def call(api_key, params, timeout):
        assert params["method"] == "flickr.photos.getSizes"
        asked.append(params["photo_id"])
        return table.get(params["photo_id"], {"stat": "fail", "message": "code 1: Photo not found"})

    monkeypatch.setattr(news_photos, "_call", call)
    monkeypatch.setattr(news_photos, "_throttled_until", 0.0)
    table["asked"] = asked          # type: ignore[assignment]
    return table


def fetcher(**kw) -> photofetch.Fetcher:
    return photofetch.Fetcher("fl-test-key-123456", sleep=lambda s: None, **kw)


def flickr(pid: str, suffix: str = "k") -> str:
    return f"https://live.staticflickr.com/65535/{pid}_0a1b2c3d4e_{suffix}.jpg"


# ── downloads: the getSizes walk, refusals, Liquipedia ───────────────────────
def test_a_photo_comes_through_the_relay(fake_relay, sizes):
    fake_relay.set(flickr("101"))
    data, served = fetcher().fetch(flickr("101"), "101")
    assert data == PHOTO and served == "_k"
    assert fake_relay.calls == [flickr("101")] and sizes["asked"] == []


def test_a_refused_size_walks_get_sizes_to_the_first_that_loads(fake_relay, sizes):
    fake_relay.set(flickr("102"), 429, b"")
    fake_relay.set(flickr("102", "3k"), 403, b"")
    fake_relay.set(flickr("102", "4k"))
    sizes["102"] = {"stat": "ok", "sizes": {"size": [
        {"label": "Large 2048", "source": flickr("102")},
        {"label": "X-Large 3K", "source": flickr("102", "3k")},
        {"label": "X-Large 4K", "source": flickr("102", "4k")},
        {"label": "Original", "source": flickr("102", "o")}]}}
    f = fetcher()
    data, served = f.fetch(flickr("102"), "102")
    assert data == PHOTO and served == "4K via getSizes"
    assert fake_relay.calls == [flickr("102"), flickr("102", "3k"), flickr("102", "4k")]
    assert f.api_calls == 1


def test_a_photo_flickr_no_longer_has_is_gone(fake_relay, sizes):
    fake_relay.set(flickr("103"), 410, b"")
    with pytest.raises(photofetch.Gone):
        fetcher().fetch(flickr("103"), "103")


def test_the_unavailable_placeholder_is_gone(fake_relay, sizes):
    fake_relay.set(flickr("104"), 302, b"", {"x-relay-redirect": "https://s.yimg.com/pw/images/en-us/photo_unavailable.png"})
    sizes["104"] = {"stat": "ok", "sizes": {"size": []}}
    with pytest.raises(photofetch.Gone):
        fetcher().fetch(flickr("104"), "104")


def test_every_size_refused_waits_for_a_later_tick(fake_relay, sizes):
    fake_relay.set(flickr("105"), 429, b"")
    fake_relay.set(flickr("105", "3k"), 429, b"")
    sizes["105"] = {"stat": "ok", "sizes": {"size": [{"label": "X-Large 3K", "source": flickr("105", "3k")}]}}
    with pytest.raises(photofetch.Transient):
        fetcher().fetch(flickr("105"), "105")


def test_the_relay_refusing_is_never_read_as_flickr(fake_relay, sizes):
    fake_relay.set(flickr("106"), 401, b"", {"x-relay-error": "missing or wrong x-relay-key"})
    with pytest.raises(photofetch.Transient, match="the relay refused"):
        fetcher().fetch(flickr("106"), "106")
    assert sizes["asked"] == []


def test_a_page_that_is_not_an_image_is_not_used(fake_relay, sizes):
    fake_relay.set(flickr("107"), 200, b"<html>nope</html>")
    with pytest.raises(photofetch.Transient):
        fetcher().fetch(flickr("107"), "107")


def test_liquipedia_is_paced_and_a_refusal_pauses_it(fake_relay, sizes):
    t = {"now": 1000.0}
    waits: list[float] = []
    f = photofetch.Fetcher("fl-test-key-123456", sleep=lambda s: (waits.append(s), t.update(now=t["now"] + s)),
                           clock=lambda: t["now"])
    a, b = "https://liquipedia.net/commons/images/a/aa/A.jpg", "https://liquipedia.net/commons/images/b/bb/B.jpg"
    fake_relay.set(a)
    fake_relay.set(b, 429, b"")
    assert f.fetch(a)[0] == PHOTO
    with pytest.raises(photofetch.Transient):
        f.fetch(b)
    assert waits and abs(sum(waits) - lpphotos.PAUSE_S) < 1e-6         # 2.1 s between the two
    assert lpphotos.refused_pause_left() > 1700                         # the 30-minute pause
    fake_relay.calls.clear()
    with pytest.raises(photofetch.Transient):
        f.fetch(a)
    assert fake_relay.calls == []                                       # paused: never asked
    assert sizes["asked"] == []                                         # Liquipedia never walks getSizes


def test_walk_reads_labels_then_url_suffixes():
    got = photofetch.walk([{"label": "Original", "source": "o"}, {"label": "Large 1600", "source": "h"},
                           {"label": "", "source": flickr("1", "3k")}, {"label": "Medium", "source": "m"}])
    assert got == [("3K", flickr("1", "3k")), ("1600", "h"), ("Original", "o")]


# ── the tick step: jobs, uploads, refusals, backoff ──────────────────────────
@pytest.fixture
def rails(monkeypatch):
    """The face rails, answering what the test says (the real ones are tested at the bottom)."""
    answers: dict[bytes, facecrop.Card] = {}
    modes: list[str] = []

    def build(data, mode):
        modes.append(mode)
        return answers.get(data, CARD)

    monkeypatch.setattr(facecrop, "available", lambda: True)
    monkeypatch.setattr(facecrop, "build_card", build)
    return SimpleNamespace(answers=answers, modes=modes)


def tick_for(desk, left: float = 200.0):
    absorbed = []
    return SimpleNamespace(desk=desk, now=desk.now(), idx={}, time_left=lambda: left,
                           absorb=lambda spend, errors: absorbed.append(spend), absorbed=absorbed)


def with_photos(desk, **slots):
    """A news draft whose slots wait for bytes: slot -> (flickr id, card type)."""
    photos = {}
    for name, (pid, card_type) in slots.items():
        photos[name[-1]] = {"src": "flickr", "url": flickr(pid), "thumb": flickr(pid, "m"), "flickrId": pid,
                            "subject": "Boaster", "cardType": card_type, "v": 1, "has": {"full": False, "thumb": False},
                            "keys": {}, "at": iso(desk.now())}
    d = make_draft(desk, photos=photos)
    return get_draft(desk, d["id"])


def test_the_tick_step_downloads_crops_and_uploads_both_images(desk, fake_relay, sizes, rails):
    d = with_photos(desk, s1=("201", "solo"), s2=("202", "group"))
    fake_relay.set(flickr("201"))
    fake_relay.set(flickr("202"))
    note = photofetch.run(tick_for(desk))
    stored = get_draft(desk, d["id"])
    for s in ("1", "2"):
        slot = stored["photos"][s]
        assert slot["has"] == {"full": True, "thumb": True}
        assert desk.images.get(slot["keys"]["full"])[0] == CARD.full
        assert desk.images.get(slot["keys"]["thumb"])[0] == CARD.thumb
    assert has_images(stored) and not needs_photos(stored)
    assert rails.modes == ["solo", "group"]
    assert "2 ok" in note and "relay" in note
    state = desk.store.get(CACHE, photojobs.FETCH_DOC)
    assert state["ok"] is True and state["ranAt"] == iso(desk.now()) and state["fails"] == {}


def test_a_two_shot_is_refused_and_the_next_candidate_is_fetched_in_the_same_tick(desk, fake_relay, sizes, rails):
    d = with_photos(desk, s1=("301", "solo"))
    photojobs.assign(desk, d["id"], "2", None)
    from desk.drafts import set_extras
    set_extras(desk, d["id"], {"candidates": [{"flickr_id": "302", "url": flickr("302"), "thumb": flickr("302", "m"),
                                               "subject": "Boaster", "card_type": "solo", "src": "flickr"}]})
    crowded = b"\xff\xd8\xff\xe0crowded" + b"c" * 64
    fake_relay.set(flickr("301"), 200, crowded)
    fake_relay.set(flickr("302"))
    rails.answers[crowded] = facecrop.Card(reason=facecrop.CROWDED, note="2 faces")
    photofetch.run(tick_for(desk))
    stored = get_draft(desk, d["id"])
    assert "301" in stored["rejected"]
    assert stored["photos"]["1"]["flickrId"] == "302" and stored["photos"]["1"]["has"]["full"] is True
    assert any(n["reason"] == facecrop.CROWDED for n in stored["rejectNotes"])


def test_a_passing_failure_backs_off_and_hands_the_job_to_the_mac_after_two(desk, fake_relay, sizes, rails, clock):
    d = with_photos(desk, s1=("401", "solo"))
    photojobs.assign(desk, d["id"], "2", photojobs.event_fallback(desk, get_draft(desk, d["id"]), "2"))
    fake_relay.set(flickr("401"), 429, b"")
    sizes["401"] = {"stat": "fail", "message": "Flickr is busy"}
    photofetch.run(tick_for(desk))
    state = desk.store.get(CACHE, photojobs.FETCH_DOC)
    key = f"{d['id']}/1/1"
    assert state["fails"][key]["n"] == 1
    mac = [(j["id"], j["slot"]) for j in photojobs.jobs(desk)["jobs"] if j["kind"] == "draft"]
    assert (str(d["id"]), "1") not in mac                  # the engine has it, and the slot is new
    fake_relay.calls.clear()
    photofetch.run(tick_for(desk))
    assert flickr("401") not in fake_relay.calls            # backing off: not asked again within 2 minutes
    clock.advance(minutes=3)
    photofetch.run(tick_for(desk))
    assert desk.store.get(CACHE, photojobs.FETCH_DOC)["fails"][key]["n"] == 2
    mac = [(j["id"], j["slot"]) for j in photojobs.jobs(desk)["jobs"] if j["kind"] == "draft"]
    assert (str(d["id"]), "1") in mac                       # two failures: the Mac may take it too


def test_the_mac_gets_a_slot_after_its_grace_and_everything_when_the_engine_stops(desk, fake_relay, sizes, rails, clock):
    photofetch.run(tick_for(desk))                          # the engine is fetching (nothing waiting)
    d = with_photos(desk, s1=("501", "solo"), s2=("502", "solo"))
    ids = lambda: {(j["id"], j["slot"]) for j in photojobs.jobs(desk)["jobs"] if j["kind"] == "draft"}  # noqa: E731
    assert ids() == set()
    clock.advance(minutes=7)
    assert ids() == {(str(d["id"]), "1"), (str(d["id"]), "2")}      # waited longer than MAC_GRACE
    d2 = with_photos(desk, s1=("503", "solo"))
    assert (str(d2["id"]), "1") not in ids()
    clock.advance(minutes=4)                                        # no engine run for 11 minutes
    assert (str(d2["id"]), "1") in ids()


def test_relay_off_leaves_every_job_to_the_mac(desk, monkeypatch, rails):
    monkeypatch.delenv("RELAY_URL", raising=False)
    monkeypatch.delenv("RELAY_KEY", raising=False)
    d = with_photos(desk, s1=("601", "solo"), s2=("602", "solo"))
    note = photofetch.run(tick_for(desk))
    assert "Relay off" in note
    assert {(j["id"], j["slot"]) for j in photojobs.jobs(desk)["jobs"] if j["kind"] == "draft"} == \
        {(str(d["id"]), "1"), (str(d["id"]), "2")}


def test_no_face_rails_leaves_the_cropping_to_the_mac(desk, fake_relay, monkeypatch):
    monkeypatch.setattr(facecrop, "available", lambda: False)
    d = with_photos(desk, s1=("701", "solo"))
    note = photofetch.run(tick_for(desk))
    assert "Face rails unavailable" in note and fake_relay.calls == []
    assert (str(d["id"]), "1") in {(j["id"], j["slot"]) for j in photojobs.jobs(desk)["jobs"]}


def test_the_step_stops_when_the_tick_is_short_of_time(desk, fake_relay, sizes, rails):
    with_photos(desk, s1=("801", "solo"))
    fake_relay.set(flickr("801"))
    photofetch.run(tick_for(desk, left=20.0))
    assert fake_relay.calls == []


def test_stock_and_picker_tiles_are_fetched_after_drafts(desk, fake_relay, sizes, rails, monkeypatch):
    monkeypatch.setattr(news_photos, "EVENT_PHOTOS", [])
    stock = photojobs.stage_photos()[0]
    fake_relay.set(stock["url"])
    d = with_photos(desk, s1=("901", "solo"))
    fake_relay.set(flickr("901"))
    photofetch.run(tick_for(desk))
    assert fake_relay.calls[0] == flickr("901")
    assert photojobs.stock_keys(desk, stock["key"])["full"]
    assert "stage" in rails.modes


def test_a_url_off_the_allowlist_is_never_fetched(desk, fake_relay, sizes, rails):
    d = make_draft(desk, photos={"1": {"src": "flickr", "url": "https://example.com/a.jpg", "flickrId": "",
                                       "v": 1, "has": {}, "keys": {}}})
    photofetch.run(tick_for(desk))
    assert "https://example.com/a.jpg" not in fake_relay.calls
    assert get_draft(desk, d["id"])["photos"]["1"]["url"] == "https://example.com/a.jpg"


# ── the real face rails (the Mac helper's fixtures) ──────────────────────────
real = pytest.mark.skipif(not (facecrop.available() and SOLO.exists() and DUO.exists()),
                          reason="OpenCV, the YuNet model or the Mac fixtures are missing")


@real
def test_the_rails_crop_a_solo_photo_to_a_5_7_card():
    from PIL import Image
    card = facecrop.build_card(SOLO.read_bytes(), "solo")
    assert card.reason == "" and card.note == "one face"
    assert Image.open(io.BytesIO(card.full)).size == facecrop.FULL_SIZE
    assert Image.open(io.BytesIO(card.thumb)).size == facecrop.THUMB_SIZE
    assert len(card.full) <= facecrop.MAX_JPEG_BYTES


@real
def test_the_rails_refuse_a_two_shot_unless_it_is_a_team_photo():
    assert facecrop.build_card(DUO.read_bytes(), "solo").reason == facecrop.CROWDED
    assert facecrop.build_card(DUO.read_bytes(), "group").reason == ""
    assert facecrop.build_card(DUO.read_bytes(), "stage").note == "stage photo, centre crop"


def test_the_rails_refuse_a_photo_too_small_and_bytes_that_are_not_a_photo():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (300, 200), (90, 90, 90)).save(buf, "JPEG")
    assert facecrop.build_card(buf.getvalue(), "stage").reason.startswith("too small for a card")
    with pytest.raises(facecrop.Unreadable):
        facecrop.build_card(b"\xff\xd8\xff\xe0 not really a jpeg", "solo")


# ── health: a card left with one image is logged ─────────────────────────────
def test_a_card_nothing_can_fill_is_logged_once(desk, monkeypatch):
    monkeypatch.setattr(news_photos, "STAGE_PHOTOS", [])
    monkeypatch.setattr(news_photos, "EVENT_PHOTOS", [])
    d = with_photos(desk, s1=("1001", "solo"))
    tick = tick_for(desk)
    filled, missed = photojobs.fill_gaps(desk, tick.now)
    assert filled == 0 and missed == [f"#{d['id']} image 2"]
    photojobs.fill_gaps(desk, tick.now)
    rows = [r for r in desk.store.query(ERRORS, []) if "has no image 2" in r.get("error", "")]
    assert len(rows) == 1 and rows[0]["source"] == "photos"


def test_backoff_steps(desk):
    run = photofetch.Run(desk, desk.now(), fetcher(), lambda: 200)
    job = {"id": "5", "slot": "1", "v": 1}
    waits = []
    for _ in range(5):
        run.failed(job, "busy")
        nxt = run.fails["5/1/1"]["next"]
        waits.append(int((desk.now().__class__.fromisoformat(nxt.replace("Z", "+00:00")) - desk.now()) /
                         timedelta(minutes=1)))
    assert waits == [2, 6, 20, 60, 60]


def test_flickr_requests_are_spaced_a_second_apart(fake_relay, sizes, monkeypatch):
    monkeypatch.setattr(photofetch, "FLICKR_GAP_S", 1.0)
    t = {"now": 50.0}
    waits: list[float] = []
    f = photofetch.Fetcher("fl-test-key-123456", sleep=lambda s: (waits.append(s), t.update(now=t["now"] + s)),
                           clock=lambda: t["now"])
    fake_relay.set(flickr("1101"))
    fake_relay.set(flickr("1102"))
    f.fetch(flickr("1101"), "1101")
    t["now"] += 0.25
    f.fetch(flickr("1102"), "1102")
    assert waits == [pytest.approx(0.75)]


def test_a_relay_refusing_the_key_hands_every_job_to_the_mac_and_says_so_once(desk, fake_relay, sizes, rails):
    d = with_photos(desk, s1=("1201", "solo"), s2=("1202", "solo"))
    for pid in ("1201", "1202"):
        fake_relay.set(flickr(pid), 401, b"", {"x-relay-error": "missing or wrong x-relay-key"})
    note = photofetch.run(tick_for(desk))
    assert "Relay refused (401" in note
    assert len(fake_relay.calls) == 1                       # no point asking for the rest
    assert desk.store.get(CACHE, photojobs.FETCH_DOC)["ok"] is False
    assert {(j["id"], j["slot"]) for j in photojobs.jobs(desk)["jobs"] if j["kind"] == "draft"} == \
        {(str(d["id"]), "1"), (str(d["id"]), "2")}
    photofetch.run(tick_for(desk))
    rows = [r for r in desk.store.query(ERRORS, []) if "relay refused the engine" in r.get("error", "")]
    assert len(rows) == 1 and "x-relay-key" in rows[0]["error"]


def test_the_sweep_runs_on_full_ticks_only(desk, fake_relay, sizes, rails):
    d = make_draft(desk, subjects=[{"kind": "team", "name": "Xipto Esports", "flag": "\U0001F1F9\U0001F1ED"}])
    fake_relay.set(photojobs.stage_photos()[0]["url"])
    fast = tick_for(desk)
    fast.summary = {"full": False}
    photofetch.run(fast)
    assert not (get_draft(desk, d["id"])["photos"].get("1") or {}).get("url")
    full = tick_for(desk)
    full.summary = {"full": True}
    photofetch.run(full)
    assert get_draft(desk, d["id"])["photos"]["1"]["src"] == "stock"
