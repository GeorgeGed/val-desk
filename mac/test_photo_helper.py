"""Tests for the VAL desk photo helper.

Run them with the quote bot's Python, which has OpenCV and the YuNet face model, so the real
face rails crop the photos (nothing is mocked except the network):

    /Users/georgegeddes/valorant-quote-bot-n8n/.venv/bin/python -m pytest -q -p no:cacheprovider \
        /Users/georgegeddes/val-desk/mac/test_photo_helper.py

A fake engine and a fake Flickr (CDN + REST API) run as http.server threads on 127.0.0.1.
The photos are two real Riot frames from the quote bot's cache (~/vqd-images/cache/photos),
shrunk to 1600 px: one player alone with his face at 78% of the width, so a centre crop would
cut him out, and a two-shot that the one-face rail must refuse.
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from PIL import Image, ImageChops, ImageStat

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import photo_helper as ph  # noqa: E402

SOLO = HERE / "test_fixtures" / "solo-55335073920.jpg"
DUO = HERE / "test_fixtures" / "duo-53053019562.jpg"
TOKEN = "test-ingest-token-5f2c81"
FLICKR_KEY = "test-flickr-key-9a1b77"
K = "/65535/55335073920_abcdef1234_k.jpg"
K3 = "/65535/55335073920_1111111111_3k.jpg"
K4 = "/65535/55335073920_2222222222_4k.jpg"
KO = "/65535/55335073920_3333333333_o.jpg"
DUO_K = "/65535/53053019562_aaaaaa1111_k.jpg"


# --------------------------------------------------------------------------- fakes

class _Server:
    def __init__(self, handler: type[BaseHTTPRequestHandler]):
        self.lock = threading.Lock()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.httpd.owner = self  # type: ignore[attr-defined]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # noqa: ANN002
        pass

    def _send(self, status: int, body: bytes, ctype: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: object) -> None:
        self._send(status, json.dumps(payload).encode())


class EngineHandler(_Handler):
    def do_GET(self):  # noqa: N802
        eng = self.server.owner
        eng.requests.append(("GET", self.path, self.headers.get("Authorization")))
        if self.headers.get("Authorization") != f"Bearer {eng.token}":
            return self._json(401, {"error": "bad token"})
        if urllib.parse.urlsplit(self.path).path != "/photos/jobs":
            return self._json(404, {"error": "no route"})
        with eng.lock:
            jobs = list(eng.jobs)
        self._json(200, {"jobs": jobs})

    def do_POST(self):  # noqa: N802
        eng = self.server.owner
        parts = urllib.parse.urlsplit(self.path)
        query = dict(urllib.parse.parse_qsl(parts.query))
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        eng.requests.append(("POST", self.path, self.headers.get("Authorization")))
        if self.headers.get("Authorization") != f"Bearer {eng.token}":
            return self._json(401, {"error": "bad token"})
        seg = parts.path.strip("/").split("/")
        if seg[:2] == ["photos", "upload"] and len(seg) == 4:
            if eng.upload_status != 200:
                return self._json(eng.upload_status, {"error": "storage is down"})
            with eng.lock:
                eng.uploads.append({"draft": seg[2], "slot": seg[3], "kind": query.get("kind"),
                                    "v": query.get("v"), "type": self.headers.get("Content-Type"), "body": body})
                kinds = {u["kind"] for u in eng.uploads if (u["draft"], u["slot"], u["v"]) == (seg[2], seg[3], query.get("v"))}
                if {"thumb", "full"} <= kinds:
                    eng.jobs = [j for j in eng.jobs if (str(j["id"]), str(j["slot"])) != (seg[2], seg[3])]
            return self._json(200, {"ok": True})
        if seg[:2] == ["photos", "reject"] and len(seg) == 4:
            data = json.loads(body or b"{}")
            with eng.lock:
                eng.rejects.append({"draft": seg[2], "slot": seg[3], "v": query.get("v"), "body": data})
                if eng.on_reject:
                    eng.on_reject(eng, seg[2], seg[3], data)
            return self._json(200, {"ok": True})
        self._json(404, {"error": "no route"})


class FakeEngine(_Server):
    def __init__(self):
        self.token = TOKEN
        self.jobs: list[dict] = []
        self.uploads: list[dict] = []
        self.rejects: list[dict] = []
        self.requests: list[tuple] = []
        self.upload_status = 200
        self.on_reject = None
        super().__init__(EngineHandler)


class FlickrHandler(_Handler):
    def do_GET(self):  # noqa: N802
        fl = self.server.owner
        parts = urllib.parse.urlsplit(self.path)
        if parts.path == "/services/rest/":
            query = dict(urllib.parse.parse_qsl(parts.query))
            fl.api_calls.append(query)
            if fl.api_status != 200:
                return self._json(fl.api_status, {"stat": "fail", "message": "server error"})
            if query.get("api_key") != FLICKR_KEY:
                return self._json(200, {"stat": "fail", "code": 100, "message": "Invalid API Key (Key has invalid format)"})
            sizes = fl.sizes.get(query.get("photo_id"))
            if sizes is None:
                return self._json(200, {"stat": "fail", "code": 1, "message": "Photo not found"})
            return self._json(200, {"sizes": {"canblog": 0, "canprint": 0, "candownload": 1, "size": sizes}, "stat": "ok"})
        fl.cdn.append(parts.path)
        status = fl.status.get(parts.path, 200 if parts.path in fl.files else 404)
        if status != 200:
            return self._send(status, b"Too Many Requests" if status == 429 else b"no", "text/plain")
        self._send(200, fl.files[parts.path], "image/jpeg")


class FakeFlickr(_Server):
    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.status: dict[str, int] = {}
        self.sizes: dict[str, list[dict]] = {}
        self.cdn: list[str] = []
        self.api_calls: list[dict] = []
        self.api_status = 200
        super().__init__(FlickrHandler)

    def size(self, label: str, path: str, width: int, height: int) -> dict:
        return {"label": label, "width": width, "height": height, "source": self.base + path,
                "url": "https://www.flickr.com/photos/vctpacific/55335073920/sizes/", "media": "photo"}


# --------------------------------------------------------------------------- fixtures and helpers

@pytest.fixture(autouse=True)
def no_real_gcloud(monkeypatch):
    """No test may reach the real gcloud or Secret Manager."""
    monkeypatch.setattr(ph, "find_gcloud", lambda: None)
    for name in ("INGEST_TOKEN", "FLICKR_KEY", "ENGINE_URL"):
        monkeypatch.delenv(name, raising=False)
    ph._SECRETS.clear()


@pytest.fixture
def engine():
    fake = FakeEngine()
    yield fake
    fake.close()


@pytest.fixture
def flickr():
    fake = FakeFlickr()
    yield fake
    fake.close()


@pytest.fixture
def desk(tmp_path, engine, flickr, monkeypatch):
    """A mac/ folder whose config.json points at the fake engine, with the fake Flickr API."""
    base = tmp_path / "mac"
    base.mkdir()
    (base / "config.json").write_text(json.dumps({"engine_url": engine.base, "allowed_hosts": ["127.0.0.1"]}))
    monkeypatch.setenv("INGEST_TOKEN", TOKEN)
    monkeypatch.setenv("FLICKR_KEY", FLICKR_KEY)
    monkeypatch.setattr(ph, "FLICKR_API", flickr.base + "/services/rest/")
    monkeypatch.setattr(ph, "FLICKR_GAP_S", 0.0)
    return base


def job(draft: int, slot: int, url: str, v: int = 1, **extra) -> dict:
    return {"id": draft, "slot": slot, "url": url, "thumb": url.replace("_k.jpg", "_c.jpg"), "imgV": v, **extra}


def run(base: Path, *args: str) -> int:
    return ph.main(list(args), base=base)


def helper_log(base: Path) -> str:
    path = base / "logs" / "helper.log"
    return path.read_text() if path.exists() else ""


def status(base: Path) -> dict:
    return json.loads((base / "logs" / "status.json").read_text())


def size_of(data: bytes) -> tuple[int, int]:
    with Image.open(io.BytesIO(data)) as image:
        assert image.format == "JPEG"
        return image.size


def faces_in(data: bytes, tmp_path: Path) -> list:
    path = tmp_path / f"check-{time.monotonic_ns()}.jpg"
    path.write_bytes(data)
    return ph.load_rails(ph.DEFAULT_WORKER).faces.detect(path)


# --------------------------------------------------------------------------- the face rails, end to end

def test_solo_photo_is_cropped_on_his_face_and_uploaded_thumb_then_full(desk, engine, flickr, tmp_path):
    flickr.files[K] = SOLO.read_bytes()
    engine.jobs = [job(12, 1, flickr.base + K, v=3, subject="player")]

    assert run(desk) == 0

    assert not engine.rejects
    assert [u["kind"] for u in engine.uploads] == ["thumb", "full"]
    assert all((u["draft"], u["slot"], u["v"], u["type"]) == ("12", "1", "3", "image/jpeg") for u in engine.uploads)
    sizes = {u["kind"]: size_of(u["body"]) for u in engine.uploads}
    assert sizes == {"thumb": (360, 504), "full": (1000, 1400)}
    # His face sits at 78% of the source's width; on the card it must be near the middle.
    seen = faces_in(engine.uploads[1]["body"], tmp_path)
    assert seen and 0.3 < seen[0].centre_x / 1000 < 0.7
    log = helper_log(desk)
    assert "ok      draft 12 slot 1 v3 (player): _k 1600x1067, one face" in log
    assert TOKEN not in log
    assert status(desk)["ok"] == 1 and status(desk)["error"] == ""


def test_two_shot_is_rejected_and_reported_to_the_engine(desk, engine, flickr):
    flickr.files[DUO_K] = DUO.read_bytes()
    engine.jobs = [job(7, 2, flickr.base + DUO_K, v=4)]

    assert run(desk) == 0

    assert not engine.uploads
    assert engine.rejects == [{"draft": "7", "slot": "2", "v": "4", "body": {
        "reason": "more than one face in focus, cannot tell which is the subject",
        "v": 4, "url": flickr.base + DUO_K}}]
    assert "REJECT  draft 7 slot 2 v4: more than one face in focus" in helper_log(desk)


def test_group_job_skips_the_one_face_rule(desk, engine, flickr):
    flickr.files[DUO_K] = DUO.read_bytes()
    engine.jobs = [job(8, 1, flickr.base + DUO_K, group=True)]

    assert run(desk) == 0

    assert not engine.rejects
    assert [size_of(u["body"]) for u in engine.uploads] == [(360, 504), (1000, 1400)]


def test_stage_job_is_a_plain_centre_crop(desk, engine, flickr):
    flickr.files[K] = SOLO.read_bytes()
    engine.jobs = [job(9, 1, flickr.base + K, src="stock")]

    assert run(desk) == 0

    full = Image.open(io.BytesIO(engine.uploads[1]["body"])).convert("RGB")
    with Image.open(SOLO) as source:
        source = source.convert("RGB")
        cw, ch = ph.card_size(*source.size)
        left, top = (source.width - cw) // 2, (source.height - ch) // 2
        expected = source.crop((left, top, left + cw, top + ch)).resize((1000, 1400), Image.Resampling.LANCZOS)
    assert max(ImageStat.Stat(ImageChops.difference(full, expected)).mean) < 6
    assert "stage photo, centre crop" in helper_log(desk)


def test_a_photo_too_small_for_a_card_is_rejected(desk, engine, flickr):
    small = io.BytesIO()
    Image.open(SOLO).convert("RGB").resize((600, 400)).save(small, "JPEG")
    flickr.files[K] = small.getvalue()
    engine.jobs = [job(3, 1, flickr.base + K)]

    assert run(desk) == 0

    assert not engine.uploads
    assert engine.rejects[0]["body"]["reason"] == "too small for a card: 600x400 would need 3.5x enlargement"


def _shrunk(scale: float) -> bytes:
    """The solo frame shrunk into the middle of a dark 1600x1067 frame: the same player, ever further away."""
    with Image.open(SOLO) as image:
        image = image.convert("RGB")
        canvas = Image.new("RGB", image.size, (18, 18, 24))
        small = image.resize((round(image.width * scale), round(image.height * scale)))
        canvas.paste(small, ((image.width - small.width) // 2, (image.height - small.height) // 2))
    out = io.BytesIO()
    canvas.save(out, "JPEG", quality=92)
    return out.getvalue()


def test_a_frame_with_nobody_in_it_is_rejected_not_cropped_on_edges(desk, engine, flickr):
    # 19 Dec 2026, #546: "Meteor of T1 is seen onstage" was T1 walking on, backs to the camera; cardcrop kept an
    # edge-energy crop of it. A one-person card must show a face.
    out = io.BytesIO()
    Image.new("RGB", (1600, 1067), (40, 60, 90)).save(out, "JPEG")
    flickr.files[K] = out.getvalue()
    engine.jobs = [job(4, 2, flickr.base + K)]

    assert run(desk) == 0

    assert not engine.uploads
    assert engine.rejects[0]["body"]["reason"] == ph.NO_FACE


def test_a_frame_the_detector_choked_on_is_not_cropped_blind():
    assert ph.portrait_refusal(None, 1000.0, None) == ph.NOT_LOOKED
    assert ph.portrait_refusal([], 1000.0, None) == ph.NO_FACE


def test_a_face_too_small_to_be_the_subject_is_rejected(desk, engine, flickr):
    flickr.files[K] = _shrunk(0.12)         # his face is 7% of the card's width: a wide shot
    engine.jobs = [job(5, 1, flickr.base + K)]

    assert run(desk) == 0

    assert not engine.uploads
    assert engine.rejects[0]["body"]["reason"] == ph.SMALL_FACE


def test_a_face_a_little_further_away_still_makes_the_card(desk, engine, flickr):
    flickr.files[K] = _shrunk(0.25)         # 13% of the card's width
    engine.jobs = [job(6, 1, flickr.base + K)]

    assert run(desk) == 0

    assert not engine.rejects
    assert [u["kind"] for u in engine.uploads] == ["thumb", "full"]


def test_a_rejected_slot_gets_its_next_candidate_in_the_same_run(desk, engine, flickr):
    flickr.files[DUO_K] = DUO.read_bytes()
    flickr.files[K] = SOLO.read_bytes()
    engine.jobs = [job(9, 1, flickr.base + DUO_K, v=1)]

    def next_candidate(eng, draft, slot, body):
        eng.jobs = [job(9, 1, flickr.base + K, v=2)]
    engine.on_reject = next_candidate

    assert run(desk) == 0

    assert [r["v"] for r in engine.rejects] == ["1"]
    assert [(u["kind"], u["v"]) for u in engine.uploads] == [("thumb", "2"), ("full", "2")]


# --------------------------------------------------------------------------- Flickr: the getSizes walk

def test_a_throttled_url_walks_get_sizes_to_the_first_size_that_loads(desk, engine, flickr):
    flickr.status[K] = 429
    flickr.status[K3] = 429
    flickr.files[K4] = SOLO.read_bytes()
    flickr.files[KO] = SOLO.read_bytes()
    flickr.sizes["55335073920"] = [
        flickr.size("Medium 800", "/65535/55335073920_abcdef1234_c.jpg", 800, 533),
        flickr.size("Large 2048", K, 2048, 1366),
        flickr.size("X-Large 3K", K3, 3072, 2048),
        flickr.size("X-Large 4K", K4, 4096, 2731),
        flickr.size("Original", KO, 6000, 4000),
    ]
    engine.jobs = [job(5, 1, flickr.base + K, v=2)]

    assert run(desk) == 0

    assert flickr.cdn == [K, K3, K4]
    assert [(c["method"], c["photo_id"]) for c in flickr.api_calls] == [("flickr.photos.getSizes", "55335073920")]
    assert [u["kind"] for u in engine.uploads] == ["thumb", "full"]
    log = helper_log(desk)
    assert "4K via getSizes" in log
    assert FLICKR_KEY not in log and TOKEN not in log


def test_walk_order_reads_labels_or_url_suffixes():
    sizes = [
        {"source": "https://live.staticflickr.com/65535/1234567_aaaaaa_o.jpg"},
        {"label": "Large 1600", "source": "https://live.staticflickr.com/65535/1234567_bbbbbb_h.jpg"},
        {"source": "https://live.staticflickr.com/65535/1234567_cccccc_k.jpg"},
        {"label": "X-Large 5K", "source": "https://live.staticflickr.com/65535/1234567_dddddd_5k.jpg"},
        {"label": "X-Large 3K", "source": "https://live.staticflickr.com/65535/1234567_eeeeee_3k.jpg"},
        {"label": "Medium 800", "source": "https://live.staticflickr.com/65535/1234567_ffffff_c.jpg"},
    ]
    order = ph.walk(sizes, skip="https://live.staticflickr.com/65535/1234567_cccccc_k.jpg")
    assert [token for token, _ in order] == ["3K", "1600", "5K", "Original"]
    assert ph.flickr_id("https://live.staticflickr.com/65535/55347806562_fdb61229e4_k.jpg") == "55347806562"
    assert ph.flickr_id("https://example.com/photo.jpg") == ""


def test_a_photo_flickr_no_longer_has_is_rejected(desk, engine, flickr):
    flickr.status[K] = 410
    engine.jobs = [job(6, 2, flickr.base + K)]

    assert run(desk) == 0

    assert not engine.uploads
    assert engine.rejects[0]["body"]["reason"] == "Flickr has no photo 55335073920 any more (Photo not found)"


def test_a_failing_get_sizes_leaves_the_job_queued(desk, engine, flickr):
    flickr.status[K] = 429
    flickr.api_status = 500
    engine.jobs = [job(6, 1, flickr.base + K)]

    assert run(desk) == 0

    assert not engine.uploads and not engine.rejects
    assert "retry   draft 6 slot 1 v1: HTTP 429; getSizes answered HTTP 500" in helper_log(desk)


def test_throttled_without_a_flickr_key_waits_for_the_next_run(desk, engine, flickr, monkeypatch):
    monkeypatch.delenv("FLICKR_KEY")
    flickr.status[K] = 429
    engine.jobs = [job(6, 1, flickr.base + K)]

    assert run(desk) == 0

    assert not engine.uploads and not engine.rejects
    assert "retry   draft 6 slot 1 v1: HTTP 429; no Flickr key for the getSizes walk" in helper_log(desk)


def test_six_photos_refused_in_a_row_cool_the_cdn_down_across_runs(desk, engine, flickr, monkeypatch):
    monkeypatch.delenv("FLICKR_KEY")       # no walk: every job costs exactly one refused download
    paths = [f"/65535/5533507392{i}_abcdef1234_k.jpg" for i in range(8)]
    for path in paths:
        flickr.status[path] = 429
    engine.jobs = [job(20 + i, 1, flickr.base + path) for i, path in enumerate(paths)]

    assert run(desk) == 0
    assert len(flickr.cdn) == ph.CDN_STREAK == 6
    state = json.loads((desk / "state.json").read_text())
    assert state["cdn_until"] > time.time() and len(state["cool"]) == 6
    assert status(desk)["waiting"] == 2

    assert run(desk) == 0                  # a minute later: still cooling down, nothing asked
    assert len(flickr.cdn) == 6
    assert not engine.uploads and not engine.rejects


def test_a_photo_flickr_holds_back_waits_alone_and_the_next_photos_still_come_down(desk, engine, flickr):
    # Round 3, measured 18 Dec 2026: the CDN's 429 is per photo. Its walk stops after PHOTO_REFUSALS sizes, it
    # waits PHOTO_COOL_S, and the photos after it are downloaded in the same run.
    held = "/65535/55335073999_abcdef1234_k.jpg"
    flickr.status[held] = 429
    flickr.status["/65535/55335073999_abcdef1234_3k.jpg"] = 429
    flickr.status["/65535/55335073999_abcdef1234_4k.jpg"] = 429
    flickr.status["/65535/55335073999_abcdef1234_o.jpg"] = 429
    flickr.sizes["55335073999"] = [
        flickr.size("Large 2048", held, 2048, 1366),
        flickr.size("X-Large 3K", "/65535/55335073999_abcdef1234_3k.jpg", 3072, 2048),
        flickr.size("X-Large 4K", "/65535/55335073999_abcdef1234_4k.jpg", 4096, 2731),
        flickr.size("Original", "/65535/55335073999_abcdef1234_o.jpg", 6000, 4000),
    ]
    flickr.files[K] = SOLO.read_bytes()
    engine.jobs = [job(40, 1, flickr.base + held), job(41, 1, flickr.base + K)]

    assert run(desk) == 0
    assert flickr.cdn == [held, "/65535/55335073999_abcdef1234_3k.jpg", "/65535/55335073999_abcdef1234_4k.jpg", K]
    assert [u["kind"] for u in engine.uploads] == ["thumb", "full"]          # job 41 came down
    assert "55335073999" in json.loads((desk / "state.json").read_text())["cool"]

    engine.uploads.clear()
    assert run(desk) == 0                  # the held photo is not asked for again yet
    assert flickr.cdn.count(held) == 1 and status(desk)["waiting"] >= 1


def test_a_non_flickr_address_is_skipped_untouched(desk, engine, flickr):
    engine.jobs = [job(4, 1, "https://example.com/photo.jpg")]

    assert run(desk) == 0

    assert not engine.uploads and not engine.rejects and not flickr.cdn
    assert "skip    draft 4 slot 1 v1: example.com is not on the allowed list" in helper_log(desk)


def test_a_photo_downloaded_once_is_not_downloaded_again(desk, engine, flickr):
    flickr.files[K] = SOLO.read_bytes()
    engine.jobs = [job(30, 1, flickr.base + K, src="stock"), job(31, 1, flickr.base + K, src="stock")]

    assert run(desk) == 0

    assert flickr.cdn == [K]
    assert len(engine.uploads) == 4


# --------------------------------------------------------------------------- run limits, lock, failures

def test_at_most_twenty_jobs_per_run(desk, engine, flickr):
    flickr.files[K] = SOLO.read_bytes()
    engine.jobs = [job(100 + i, 1, flickr.base + K, src="stock") for i in range(25)]

    assert run(desk) == 0

    assert len({u["draft"] for u in engine.uploads}) == 20
    assert len(engine.jobs) == 5


def test_slot_one_goes_first(desk, engine, flickr):
    flickr.files[K] = SOLO.read_bytes()
    engine.jobs = [job(40, 2, flickr.base + K, src="stock"), job(41, 1, flickr.base + K, src="stock")]

    assert run(desk) == 0

    assert [u["slot"] for u in engine.uploads] == ["1", "1", "2", "2"]


def test_the_lock_keeps_a_second_run_out(desk, engine, flickr):
    lock = desk / "run.lock"
    lock.mkdir()
    (lock / "owner").write_text(f"{os.getpid()} {int(time.time())}\n")
    engine.jobs = [job(1, 1, flickr.base + K)]

    assert run(desk) == 0

    assert engine.requests == []
    assert lock.exists()                   # still its owner's
    assert "busy    another run holds" in helper_log(desk)


def test_a_lock_left_by_a_dead_run_is_broken(desk, engine):
    finished = subprocess.Popen(["/usr/bin/true"])
    finished.wait()
    lock = desk / "run.lock"
    lock.mkdir()
    (lock / "owner").write_text(f"{finished.pid} {int(time.time())}\n")

    assert run(desk) == 0

    assert [r[:2] for r in engine.requests] == [("GET", "/photos/jobs")]
    assert not lock.exists()               # this run took it and gave it back


def test_a_failed_upload_leaves_the_job_queued(desk, engine, flickr):
    flickr.files[K] = SOLO.read_bytes()
    engine.upload_status = 500
    engine.jobs = [job(2, 1, flickr.base + K)]

    assert run(desk) == 0

    assert not engine.rejects
    assert "retry   draft 2 slot 1 v1: the thumb upload failed (HTTP 500 (storage is down))" in helper_log(desk)
    assert status(desk)["retry"] == 1


def test_a_wrong_token_stops_the_run_and_is_logged_once(desk, engine, flickr):
    engine.token = "the-engine-wants-another-token"
    engine.jobs = [job(1, 1, flickr.base + K)]

    assert run(desk) == 4
    assert run(desk) == 4

    log = helper_log(desk)
    assert log.count("the engine refused GET /photos/jobs with HTTP 401") == 1
    assert TOKEN not in log
    assert "HTTP 401" in status(desk)["error"]


def test_missing_config_fails_with_a_clear_message(tmp_path, capsys):
    assert ph.main([], base=tmp_path) == 2
    err = capsys.readouterr().err
    assert "config.json is missing or has no engine_url" in err


def test_malformed_jobs_are_skipped_not_rejected(desk, engine, flickr):
    engine.jobs = [{"id": 1, "slot": 1}, {"draft": 2, "url": flickr.base + K}]

    assert run(desk) == 0

    assert not engine.rejects and not flickr.cdn
    assert status(desk)["malformed"] == 2


# --------------------------------------------------------------------------- secrets

def test_the_token_from_gcloud_is_used_and_never_logged(desk, engine, tmp_path, monkeypatch):
    monkeypatch.delenv("INGEST_TOKEN")
    fake = tmp_path / "bin" / "gcloud"
    fake.parent.mkdir()
    fake.write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        '  "secrets versions access latest --secret=val-desk-ingest-token --project=valbot-desk --quiet")\n'
        "    echo gcloud-token-77aa01 ;;\n"
        "  *) echo \"ERROR: (gcloud) unexpected: $*\" >&2; exit 7 ;;\n"
        "esac\n")
    fake.chmod(0o755)
    monkeypatch.setattr(ph, "find_gcloud", lambda: str(fake))
    engine.token = "gcloud-token-77aa01"

    assert run(desk) == 0

    assert engine.requests[0][2] == "Bearer gcloud-token-77aa01"
    assert "gcloud-token-77aa01" not in helper_log(desk)
    assert "gcloud-token-77aa01" not in (desk / "logs" / "status.json").read_text()


def test_secrets_are_redacted_from_any_log_line(desk):
    ph._remember("a-secret-value-123")
    log = ph._setup_logging(ph.Paths(desk), console=False)
    log.info("oops a-secret-value-123 leaked")
    ph._close_logging(log)
    assert "oops [secret] leaked" in helper_log(desk)


# --------------------------------------------------------------------------- commands

def test_crop_command_on_real_photos(tmp_path, capsys):
    out = tmp_path / "out"
    assert ph.main(["--crop", str(SOLO), str(out)], base=tmp_path) == 0
    assert Image.open(out / f"{SOLO.stem}-full.jpg").size == (1000, 1400)
    assert Image.open(out / f"{SOLO.stem}-thumb.jpg").size == (360, 504)
    assert ph.main(["--crop", str(DUO), str(out)], base=tmp_path) == 1
    assert ph.main(["--crop", str(DUO), str(out), "--group"], base=tmp_path) == 0
    printed = capsys.readouterr().out
    assert "REJECT duo-53053019562.jpg: more than one face in focus" in printed


def test_check_command_reports_ready_without_showing_secrets(desk, engine, capsys):
    assert run(desk, "--check") == 0
    printed = capsys.readouterr().out
    assert "result  ready" in printed
    assert "GET /photos/jobs answered: 0 job(s)" in printed
    assert TOKEN not in printed and FLICKR_KEY not in printed


# --------------------------------------------------------------------------- Liquipedia (photos lane, 13 Dec 2026)

def _liquipedia(desk: Path, flickr, monkeypatch) -> str:
    """The fake Flickr server, reached as "localhost", stands in for liquipedia.net."""
    (desk / "config.json").write_text(json.dumps({"engine_url": json.loads((desk / "config.json").read_text())["engine_url"],
                                                  "allowed_hosts": ["127.0.0.1", "localhost"]}))
    monkeypatch.setattr(ph, "LIQUIPEDIA_HOSTS", ("localhost",))
    monkeypatch.setattr(ph, "LIQUIPEDIA_GAP_S", 0.0)
    return flickr.base.replace("127.0.0.1", "localhost")


def test_liquipedia_is_allowed_by_default_and_has_its_own_family():
    assert ph.host_allowed("https://liquipedia.net/commons/images/3/3a/Xipto_Canady.jpg", ph.ALLOWED_HOSTS)
    assert ph.host_family("https://liquipedia.net/commons/images/3/3a/Xipto_Canady.jpg") == "liquipedia"
    assert ph.host_family("https://live.staticflickr.com/65535/55335073920_abcdef1234_k.jpg") == "flickr"
    assert not ph.host_allowed("https://liquipedia.net.example.com/x.jpg", ph.ALLOWED_HOSTS)


def test_a_liquipedia_photo_is_cropped_and_never_walks_get_sizes(desk, engine, flickr, monkeypatch):
    lp = _liquipedia(desk, flickr, monkeypatch)
    path = "/commons/images/3/3a/Xipto_Canady_at_VCT_Pacific_Stage_2_2026.jpg"
    flickr.files[path] = SOLO.read_bytes()
    gone = "/commons/images/0/00/Gone_player.jpg"
    engine.jobs = [job(30, 1, lp + path, subject="canady", src="liquipedia"),
                   job(31, 1, lp + gone, subject="gone", src="liquipedia")]

    assert run(desk) == 0

    assert [u["kind"] for u in engine.uploads if u["draft"] == "30"] == ["thumb", "full"]
    assert [r["draft"] for r in engine.rejects] == ["31"]
    assert "Liquipedia answered HTTP 404" in engine.rejects[0]["body"]["reason"]
    assert not flickr.api_calls, "a Liquipedia file has no Flickr sizes to walk"


def test_liquipedia_refusals_never_cool_flickr_down(desk, engine, flickr, monkeypatch):
    lp = _liquipedia(desk, flickr, monkeypatch)
    monkeypatch.delenv("FLICKR_KEY")
    paths = [f"/commons/images/a/a{i}/Player_{i}.jpg" for i in range(6)]
    for path in paths:
        flickr.status[path] = 429
    flickr.files[K] = SOLO.read_bytes()
    engine.jobs = [job(40 + i, 1, lp + path) for i, path in enumerate(paths)] + [job(12, 1, flickr.base + K)]

    assert run(desk) == 0

    state = json.loads((desk / "state.json").read_text())
    assert state["lp_until"] > time.time() and "cdn_until" not in state
    assert len([p for p in flickr.cdn if p.startswith("/commons/")]) == 5, "the sixth waits for the cooldown"
    assert [u["kind"] for u in engine.uploads if u["draft"] == "12"] == ["thumb", "full"]


def test_liquipedia_is_paced_at_two_seconds_without_slowing_flickr(tmp_path, monkeypatch):
    clock, slept = [100.0], []

    class Clock:
        @staticmethod
        def monotonic():
            return clock[0]

        @staticmethod
        def sleep(s):
            slept.append(round(s, 2))
            clock[0] += s

        time = staticmethod(time.time)

    monkeypatch.setattr(ph, "time", Clock)
    import logging
    f = ph.Flickr(ph.Config(engine_url="https://example.invalid"), ph.SourceCache(tmp_path), {}, logging.getLogger("t"))
    for family in ("liquipedia", "flickr", "liquipedia", "flickr"):
        f._pace(family)
    assert slept == [ph.LIQUIPEDIA_GAP_S]
