"""Photo bytes on Cloud Run, through the relay (photos lane, round 2). OWNER: photos lane.

Flickr's image CDN answers 403 to every Google address, so until 14 Dec 2026 George's Mac downloaded every
card photo (mac/photo_helper.py) and cards waited whenever it slept. Each tick now ends with this step:

  1. fill_gaps     a news, results, stats or clip card with an empty slot gets an event frame there
                   (desk/photojobs.py), so every card ends with two photos.
  2. the jobs      the same queue the Mac reads (photojobs.pending): draft slots newest first, slot 1 first,
                   then picker tiles and stock frames. Each photo comes through the val-desk-relay Worker
                   (news/relay.py). When the CDN refuses a URL (403/429/404/410), flickr.photos.getSizes
                   names the same photo in other sizes (3K, 4K, 1600, 2048, 5K, Original) and the first that
                   loads is used: the throttle is per URL. Liquipedia files keep the 2.1 s pacing and the
                   30-minute pause after a 429 or 403 (news/lpphotos.py). A picker tile ("lib" job) is only a
                   preview: its 1024 or 800 px rendition and the thumb alone (desk/previews.py), never a _k.
  3. the card      desk/facecrop.py: the Quote Desk's face rails, ported; a two-shot, a frame with no face in
                   focus or a photo too small is refused and the slot moves to its next candidate.
  4. the bytes     uploaded in-process (photojobs.upload: thumb, then full), exactly as the Mac's POSTs land.

A job that fails for a passing reason (the network, a pause, every size refused) waits 2, 6, 20, then 60
minutes before the engine asks again; after ENGINE_TRIES failures the Mac helper may take it too, and when
the engine has not fetched for ten minutes the Mac gets every job, as before. Nothing runs without the relay
(RELAY_URL, RELAY_KEY) and the face rails (OpenCV and the YuNet model).
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable
from urllib.parse import urlsplit

import requests

from news import lpphotos, relay
from news import photos as news_photos

from . import bank, facecrop, photojobs, previews
from .ops import record_errors
from .store import CACHE
from .util import iso, parse_iso

WALK = ("3K", "4K", "1600", "2048", "5K", "Original")
SUFFIX_TOKEN = {"3k": "3K", "4k": "4K", "h": "1600", "k": "2048", "5k": "5K", "o": "Original"}
GONE = (404, 410)
REFUSED = (403, 429)
FLICKR_GAP_S = 1.0              # between two requests to Flickr's CDN or API (mac/photo_helper.py)
DOWNLOAD_TIMEOUT_S = 25
MIN_LEFT_S = 25.0               # stop starting jobs with this little of the tick left
JOB_COST_S = 12.0               # what one job may take: no new job when the budget has less than this left
BUDGET_S = 60.0                 # the most one tick spends downloading: ticks start every two minutes
MAX_JOBS = 30                   # jobs per tick
MAX_ROUNDS = 3                  # a refusal moves a slot to its next candidate: fetch that one in the same tick
BACKOFF_MIN = (2, 6, 20, 60)
FAILS_KEEP = 300


class Gone(Exception):
    """Flickr or Liquipedia no longer serves this photo: refuse it, the slot moves on."""


class Transient(Exception):
    """Not this time (the network, a pause, every size refused): ask again later."""


@dataclass
class Fetched:
    status: int | None
    body: bytes | None
    note: str
    seconds: float = 0.0


def size_suffix(url: str) -> str:
    match = re.search(r"_([a-z0-9]{1,3})\.(?:jpe?g|png|gif)$", urlsplit(url).path, re.I)
    return match.group(1).lower() if match else ""


def size_name(url: str) -> str:
    suffix = size_suffix(url)
    return f"_{suffix}" if suffix else "url"


def flickr_id(url: str) -> str:
    name = urlsplit(url).path.rsplit("/", 1)[-1]
    match = re.match(r"(\d{5,})_[0-9a-f]{6,}(?:_[a-z0-9]{1,3})?\.(?:jpe?g|png|gif)$", name, re.I)
    return match.group(1) if match else ""


def size_token(entry: dict) -> str:
    label = str(entry.get("label") or "").strip().lower()
    last = label.split()[-1] if label else ""
    for token in WALK:
        if last == token.lower():
            return token
    return SUFFIX_TOKEN.get(size_suffix(str(entry.get("source") or "")), "")


def walk(sizes: list[dict], skip: str = "") -> list[tuple[str, str]]:
    """getSizes entries to try, in WALK order, without the URL that already failed."""
    found: dict[str, str] = {}
    for entry in sizes:
        token = size_token(entry)
        source = str(entry.get("source") or "")
        if token and source and source != skip:
            found.setdefault(token, source)
    return [(token, found[token]) for token in WALK if token in found]


def looks_like_image(body: bytes) -> bool:
    return (body[:3] == b"\xff\xd8\xff" or body[:8] == b"\x89PNG\r\n\x1a\n"
            or body[:6] in (b"GIF87a", b"GIF89a") or (body[:4] == b"RIFF" and body[8:12] == b"WEBP"))


def family(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return "liquipedia" if host == "liquipedia.net" else "flickr"


class Fetcher:
    """Downloads through the relay, paced, with the getSizes walk. Counts Flickr API calls and timings."""

    def __init__(self, flickr_key: str = "", *, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic, deadline: float | None = None,
                 timeout: float = DOWNLOAD_TIMEOUT_S) -> None:
        self.flickr_key = flickr_key
        self.sleep = sleep
        self.clock = clock
        self.deadline = deadline
        self.timeout = timeout
        self._last = None
        self.api_calls = 0
        self.timings: list[float] = []
        self.relay_refused = ""         # the relay's own refusal (a wrong key, the Worker unconfigured)

    def _left(self) -> float:
        return float("inf") if self.deadline is None else self.deadline - self.clock()

    def _pace(self, fam: str) -> None:
        if fam == "liquipedia":
            lpphotos.pace_shared(self.sleep, self.clock)
            return
        if self._last is not None:
            wait = self._last + FLICKR_GAP_S - self.clock()
            if wait > 0:
                self.sleep(wait)
        self._last = self.clock()

    def get(self, url: str) -> Fetched:
        """One download through the relay. Never retried here: a refused URL walks to another size."""
        fam = family(url)
        if fam == "liquipedia" and lpphotos.refused_pause_left() > 0:
            return Fetched(None, None, "Liquipedia refused us lately; paused")
        self._pace(fam)
        started = self.clock()
        try:
            r = relay.relay_get(url, timeout=self.timeout, headers={"Accept": "image/*"})
        except relay.RelayOff as exc:
            return Fetched(None, None, str(exc))
        except requests.RequestException as exc:
            return Fetched(None, None, f"the relay did not answer ({type(exc).__name__})")
        took = self.clock() - started
        own = relay.relay_error(r)
        if own:
            if r.status_code in (401, 503):     # the key or the Worker, not this photo: no job can work
                self.relay_refused = f"{r.status_code}: {own}"
            return Fetched(None, None, f"the relay refused ({r.status_code}): {own}", took)
        if "photo_unavailable" in str(r.headers.get("x-relay-redirect") or r.headers.get("x-relay-final-url") or ""):
            return Fetched(410, None, "Flickr's photo-unavailable placeholder", took)
        if r.status_code != 200:
            if fam == "liquipedia":
                lpphotos.note_refusal(r.status_code)
            return Fetched(r.status_code, None, f"HTTP {r.status_code}", took)
        body = r.content
        if not looks_like_image(body):
            return Fetched(200, None, "not an image", took)
        self.timings.append(took)
        return Fetched(200, body, "200", took)

    def sizes(self, photo_id: str) -> list[dict]:
        """flickr.photos.getSizes through the Flickr API (Google may call it). Raises Gone or Transient."""
        if not self.flickr_key:
            raise Transient("no Flickr key for the getSizes walk")
        if news_photos.flickr_paused():
            raise Transient("Flickr asked for a pause (HTTP 429)")
        self._pace("flickr")
        self.api_calls += 1
        r = news_photos._call(self.flickr_key, {"method": "flickr.photos.getSizes", "photo_id": photo_id},
                              news_photos.TIMEOUT_S)
        if r.get("stat") != "ok":
            message = str(r.get("message") or "no message")[:160]
            if r.get("throttled"):
                raise Transient("Flickr asked for a pause (HTTP 429)")
            if message.startswith("code 1:") or "not found" in message.lower():
                raise Gone(f"Flickr has no photo {photo_id} any more ({message})")
            raise Transient(f"getSizes refused: {message}")
        return [e for e in ((r.get("sizes") or {}).get("size") or []) if isinstance(e, dict)]

    def fetch(self, url: str, photo_id: str = "") -> tuple[bytes, str]:
        """The photo and which size served it. Raises Gone or Transient."""
        first = self.get(url)
        if first.body is not None:
            return first.body, size_name(url)
        if first.status is None or first.status == 200:
            raise Transient(first.note)
        if family(url) == "liquipedia":
            if first.status in GONE:
                raise Gone(f"Liquipedia answered {first.note} for this photo")
            raise Transient(f"Liquipedia answered {first.note}")
        photo_id = photo_id if str(photo_id).isdigit() else flickr_id(url)
        if not photo_id:
            raise (Gone if first.status in GONE else Transient)(f"the photo URL answered {first.note}")
        try:
            sizes = self.sizes(photo_id)
        except Transient as exc:
            if first.status in GONE and "no Flickr key" in str(exc):
                raise Gone(f"Flickr answered {first.note} for this photo") from None
            raise Transient(f"{first.note}; {exc}") from None
        tried, statuses = [f"{size_name(url)} {first.note}"], [first.status]
        for token, source in walk(sizes, skip=url):
            if not relay.allowed(source) or self._left() < 8:
                continue
            got = self.get(source)
            tried.append(f"{token} {got.note}")
            if got.body is not None:
                return got.body, f"{token} via getSizes"
            statuses.append(got.status)
            if got.status is None:
                break
        trail = ", ".join(tried)
        if all(s in GONE for s in statuses):
            raise Gone(f"Flickr no longer serves this photo ({trail})")
        raise Transient(f"Flickr would not serve it this time ({trail})")


def mode_of(job: dict) -> str:
    if job.get("stage") or str(job.get("card_type") or "") == "stage" or str(job.get("src") or "") == "stock":
        return "stage"
    return "group" if job.get("group") or str(job.get("card_type") or "") == "group" else "solo"


def _crop_errors() -> tuple[type[BaseException], ...]:
    errors: list[type[BaseException]] = [OSError, ValueError, SyntaxError, ArithmeticError, MemoryError]
    try:
        import cv2  # noqa: PLC0415
        if isinstance(getattr(cv2, "error", None), type):
            errors.append(cv2.error)
    except ImportError:
        pass
    return tuple(errors)


class Run:
    """One tick's downloads."""

    def __init__(self, desk: Any, now: datetime, fetcher: Fetcher, time_left: Callable[[], float]) -> None:
        self.desk = desk
        self.now = now
        self.fetcher = fetcher
        self.time_left = time_left
        self.state = photojobs.fetch_state(desk)
        self.fails: dict[str, dict] = dict(self.state.get("fails") or {})
        self.counts = dict.fromkeys(("ok", "rejected", "retry", "waiting", "stale", "skipped"), 0)
        self.log: list[str] = []

    def due(self, job: dict) -> bool:
        nxt = parse_iso((self.fails.get(photojobs.job_key(job)) or {}).get("next"))
        return nxt is None or nxt <= self.now

    def failed(self, job: dict, why: str) -> None:
        key = photojobs.job_key(job)
        n = int((self.fails.get(key) or {}).get("n") or 0) + 1
        wait = BACKOFF_MIN[min(n, len(BACKOFF_MIN)) - 1]
        self.fails[key] = {"n": n, "next": iso(self.now + timedelta(minutes=wait)), "why": why[:200],
                           "at": iso(self.now)}

    def preview(self, job: dict) -> str:
        """A picker tile (lib job): the photo option's preview from a small rendition, the thumb only."""
        jid, slot, v = str(job.get("id")), str(job.get("slot")), str(job.get("v"))
        urls = previews.sources(job)
        if not urls:
            return "skipped"
        made = previews.make(urls, mode_of(job), self.fetcher.get)
        if made.gone:
            photojobs.reject(self.desk, jid, slot, v, made.reason)
            self.log.append(f"refused {jid}/{slot}: {made.reason}" + (f" [{made.note}]" if made.note else ""))
            return "rejected"
        if not made.thumb:
            self.failed(job, made.reason)
            return "waiting" if "pause" in made.reason else "retry"
        code, body = photojobs.upload(self.desk, jid, slot, "thumb", v, made.thumb)
        if code in (404, 409):
            return "stale"
        if code != 200:
            self.failed(job, f"the thumb upload failed ({code}: {body.get('error') if isinstance(body, dict) else ''})")
            return "retry"
        self.fails.pop(photojobs.job_key(job), None)
        self.log.append(f"ok {jid}/{slot}: preview from {size_name(made.served)}, {made.note}")
        return "ok"

    def process(self, job: dict) -> str:
        if job.get("kind") == "lib":
            return self.preview(job)
        url = str(job.get("url") or "")
        if not relay.allowed(url):
            return "skipped"
        jid, slot, v = str(job.get("id")), str(job.get("slot")), str(job.get("v"))
        try:
            data, served = self.fetcher.fetch(url, str(job.get("flickrId") or ""))
        except Gone as exc:
            photojobs.reject(self.desk, jid, slot, v, str(exc))
            self.log.append(f"refused {jid}/{slot}: {exc}")
            return "rejected"
        except Transient as exc:
            self.failed(job, str(exc))
            return "waiting" if "pause" in str(exc) else "retry"
        try:
            card = facecrop.build_card(data, mode_of(job))
        except facecrop.Unreadable as exc:
            self.failed(job, f"not a readable photo ({exc})")
            return "retry"
        except _crop_errors() as exc:
            photojobs.reject(self.desk, jid, slot, v, f"could not crop it: {type(exc).__name__}: {exc}")
            return "rejected"
        if card.reason == facecrop.BLIND:
            self.failed(job, card.reason)
            return "retry"
        if card.reason:
            photojobs.reject(self.desk, jid, slot, v, card.reason)
            self.log.append(f"refused {jid}/{slot}: {card.reason} [{card.note}]")
            return "rejected"
        want = [k for k in ("thumb", "full") if k in (job.get("want") or ["full", "thumb"])] or ["thumb", "full"]
        for kind in want:
            code, body = photojobs.upload(self.desk, jid, slot, kind, v, card.thumb if kind == "thumb" else card.full)
            if code in (404, 409):
                return "stale"
            if code != 200:
                self.failed(job, f"the {kind} upload failed ({code}: {body.get('error') if isinstance(body, dict) else ''})")
                return "retry"
        self.fails.pop(photojobs.job_key(job), None)
        self.log.append(f"ok {jid}/{slot}: {served} {card.source[0]}x{card.source[1]}, {card.note}")
        return "ok"

    def work(self) -> None:
        seen: set[str] = set()
        for _round in range(MAX_ROUNDS):
            jobs = [j for j in photojobs.pending(self.desk) if photojobs.job_key(j) not in seen and self.due(j)
                    and j.get("kind") != "bank"]     # the bank is the Mac's, at its polite pace (desk/bank.py)
            jobs.sort(key=lambda j: (j.get("kind") != "draft", j.get("kind") == "stock", str(j.get("slot")) != "1"))
            if not jobs:
                return
            refused = False
            for job in jobs:
                if len(seen) >= MAX_JOBS or self.time_left() < MIN_LEFT_S + JOB_COST_S or \
                        self.fetcher._left() < JOB_COST_S:
                    return
                seen.add(photojobs.job_key(job))
                outcome = self.process(job)
                self.counts[outcome] += 1
                refused = refused or outcome == "rejected"
                if self.fetcher.relay_refused:
                    return
            if not refused:
                return

    def save(self, ok: bool) -> None:
        fails = dict(sorted(self.fails.items(), key=lambda kv: str(kv[1].get("at") or ""))[-FAILS_KEEP:])

        def fn(cur: dict | None) -> dict:
            doc = dict(cur or {})
            doc.update({"ranAt": iso(self.now), "ok": ok, "fails": fails,
                        "last": {k: v for k, v in self.counts.items() if v}})
            return doc
        try:
            self.desk.store.mutate(CACHE, photojobs.FETCH_DOC, fn)
        except Exception:  # noqa: BLE001 - the state is a nicety; the next tick starts fresh
            pass


def _bank_step(tick: Any) -> str:
    """Plan the photo bank's next subjects on full-sweep ticks (every 10 minutes) with time to spare (desk/bank.py)."""
    if not (getattr(tick, "summary", None) or {}).get("full", True) or tick.time_left() < MIN_LEFT_S + 45:
        return ""
    try:
        note, spend, errors = bank.plan(tick.desk, tick.now, tick.idx,
                                        time_left=lambda: tick.time_left() - MIN_LEFT_S)
    except Exception as exc:  # noqa: BLE001 - the bank waits for the next tick
        return f"Bank: {type(exc).__name__}. "
    if spend or errors:
        tick.absorb(spend, errors)
    return f"{note} " if note else ""


def _bank_faces_step(tick: Any) -> str:
    """One-person crops banked before the current face rails: a few looked at per tick (desk/bank.recheck)."""
    budget = min(bank.FACE_SWEEP_S, tick.time_left() - MIN_LEFT_S - BUDGET_S / 2)
    if budget <= 1:
        return ""
    try:
        note = bank.recheck(tick.desk, tick.now, budget_s=budget)
    except Exception as exc:  # noqa: BLE001 - the sweep waits for the next tick
        return f"Bank faces: {type(exc).__name__}. "
    return f"{note} " if note else ""


def run(tick: Any) -> str:
    """The tick's photo step: two photos on every card, stand-ins on slots still downloading, the bank's next
    subject, then the downloads. Returns the lane note. The sweep for empty slots runs on full-sweep ticks
    (every 10 minutes): every pick fills its own gaps."""
    desk = tick.desk
    gaps = ""
    if (getattr(tick, "summary", None) or {}).get("full", True):
        filled, missed = photojobs.fill_gaps(desk, tick.now, tick.idx)
        gaps = f"{filled} empty slot{'s' if filled != 1 else ''} given a logo or an event photo. " if filled else ""
        if missed:
            gaps += f"Still one image: {', '.join(missed[:4])}. "
    try:
        from_bank, stood = photojobs.sweep_stand_ins(desk, tick.idx)
    except Exception:  # noqa: BLE001 - the next tick sweeps again
        from_bank, stood = 0, 0
    if from_bank:
        gaps += f"{from_bank} photo{'s' if from_bank != 1 else ''} taken from the bank. "
    if stood:
        gaps += f"{stood} stand-in{'s' if stood != 1 else ''} put up while photos download. "
    gaps += _bank_step(tick)
    gaps += _bank_faces_step(tick)
    if not relay.relay_on():
        return gaps + "Relay off (RELAY_URL, RELAY_KEY): the Mac helper downloads every photo."
    if not facecrop.available():
        Run(desk, tick.now, Fetcher(), tick.time_left).save(False)
        return gaps + "Face rails unavailable (OpenCV or the YuNet model is missing): the Mac helper crops."
    deadline = time.monotonic() + max(0.0, min(BUDGET_S, tick.time_left() - MIN_LEFT_S))
    fetcher = Fetcher(desk.key("FLICKR_KEY"), deadline=deadline)
    job_run = Run(desk, tick.now, fetcher, tick.time_left)
    try:
        job_run.work()
    finally:
        job_run.save(not fetcher.relay_refused)
        if fetcher.api_calls:
            tick.absorb([{"purpose": "flickr", "usd": 0.0, "n": fetcher.api_calls}], [])
    if fetcher.relay_refused:
        if job_run.state.get("ok", True):       # once, when it starts: not on every tick
            record_errors(desk, [{"source": "photos", "error": f"The relay refused the engine ({fetcher.relay_refused}): "
                                                               f"check RELAY_KEY against the Worker's secret."}])
        return gaps + f"Relay refused ({fetcher.relay_refused}): the Mac helper downloads every photo."
    c = job_run.counts
    done = ", ".join(f"{v} {k}" for k, v in c.items() if v) or "nothing waiting"
    speed = ""
    if fetcher.timings:
        speed = f" (relay {sum(fetcher.timings) / len(fetcher.timings):.1f} s a photo)"
    return gaps + f"Engine photos through the relay: {done}{speed}."
