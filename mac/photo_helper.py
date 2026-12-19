#!/usr/bin/env python3
"""VAL desk photo helper: Flickr photos in, 5:7 card JPEGs out, on George's Mac.

Flickr's image CDN (live.staticflickr.com) answers 403 to Google Cloud, so the desk
engine on Cloud Run only stores Flickr photo URLs. launchd runs this script every
minute on George's Mac, and each run is one pass:

  GET  /photos/jobs                            slots that have a photo URL but no bytes
  download each photo; when the CDN throttles a URL (429, or 403/404/410), ask
      flickr.photos.getSizes for the same photo in another size: 3K, 4K, 1600, 2048,
      5K, Original, first that answers (the throttle is per URL, not per account)
  crop it to 5:7 through the Quote Desk's face rails (worker/cardcrop.py card())
  POST /photos/upload/<draft>/<slot>?kind=thumb|full&v=<imgV>   the JPEG bytes
  POST /photos/reject/<draft>/<slot>?v=<imgV>  {reason}         when the rails say no

Usage:
  photo_helper.py                         one pass (what launchd runs)
  photo_helper.py --check                 check config, face rails, token and engine; changes nothing
  photo_helper.py --crop PHOTO OUTDIR     crop one local photo through the rails, no network
                  [--group | --stage]

Run it with the quote bot's Python, which has OpenCV and the YuNet face model:
  /Users/georgegeddes/valorant-quote-bot-n8n/.venv/bin/python

The ingest token and the Flickr key come from the environment (INGEST_TOKEN,
FLICKR_KEY) or from Secret Manager through gcloud. They are never printed or logged.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import io
import json
import logging
import logging.handlers
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

try:
    from PIL import Image, ImageOps
except ImportError:  # the wrong Python: load_rails() says so plainly
    Image = ImageOps = None  # type: ignore[assignment]

HERE = Path(__file__).resolve().parent
DEFAULT_WORKER = Path.home() / "valorant-quote-bot-n8n" / "worker"

GCP_PROJECT = "valbot-desk"
INGEST_SECRET = "val-desk-ingest-token"
FLICKR_SECRET = "flickr-api-key"
FLICKR_API = "https://api.flickr.com/services/rest/"
ALLOWED_HOSTS = ("staticflickr.com", "flickr.com", "liquipedia.net")
# A person's own VALORANT Liquipedia photo is the engine's fallback before any arena frame (photos lane,
# 13 Dec 2026). Liquipedia asks for one request every two seconds, and its refusals are its own: they
# never cool Flickr down, and Flickr's never stop Liquipedia.
LIQUIPEDIA_HOSTS = ("liquipedia.net",)
LIQUIPEDIA_GAP_S = 2.1
LOOPBACK = ("127.0.0.1", "localhost", "::1")
USER_AGENT = "val-desk-photo-helper/1.0"

MAX_JOBS = 20               # jobs looked at per run
MAX_ROUNDS = 3              # ask again after rejections, so a slot's next candidate lands this run
RUN_BUDGET_S = 240          # stop starting new jobs after this long
FULL_SIZE = (1000, 1400)    # 5:7
THUMB_SIZE = (360, 504)     # 5:7
JPEG_QUALITY = 90
# The n8n desk's lenient MAX_UPSCALE. A photo that would need more than this to fill
# 1000x1400 (a 800px url_c, Flickr's "unavailable" placeholder) is rejected as too small.
MAX_UPSCALE = 2.5
# A one-person card must show a face (19 Dec 2026, #546: "Meteor of T1 is seen onstage" was T1 walking on, backs
# to the camera). Nobody found, or a subject's face under this share of the card's width, is not the caption's
# person: a back, a wide shot, someone in the crowd. The engine's rule (engine/desk/facecrop.py MIN_FACE_SHARE).
MIN_FACE_SHARE = 0.08
NO_FACE = "no face found, the caption's person cannot be seen"
NOT_LOOKED = "the face detector could not read this photo, so the caption's person cannot be checked"
SMALL_FACE = "the face is too small to be the caption's person (a wide shot, or someone in the crowd)"

# The getSizes walk, in the order the 15 Oct throttle was beaten (Brain: flickr-cdn-blocks-gcp).
WALK = ("3K", "4K", "1600", "2048", "5K", "Original")
SUFFIX_TOKEN = {"3k": "3K", "4k": "4K", "h": "1600", "k": "2048", "5k": "5K", "o": "Original"}
GONE = (404, 410)
REFUSED = (403, 429)
FLICKR_GAP_S = 1.0          # between any two Flickr requests; Flickr asks for politeness
# Round 3 (18 Dec 2026, measured): Flickr's CDN refuses per PHOTO, not per Mac. A photo the origin is throttling
# answers 429 on its large sizes for 5 minutes to 4.6 hours while every other photo comes down. So one photo's
# refusals hold back that photo only, and the whole CDN cools down only when photo after photo is refused.
CDN_STREAK = 6              # different photos refused in a row before this Mac stops asking...
CDN_COOLDOWN_S = 300        # ...for this long
LP_STREAK = 5               # Liquipedia: refused files in a row (one file per photo, no sizes to walk)
PHOTO_REFUSALS = 3          # a photo's walk stops after this many refused sizes...
PHOTO_COOL_S = 600          # ...and the photo is not asked for again for this long
DOWNLOAD_TIMEOUT_S = 30     # per socket operation
DOWNLOAD_DEADLINE_S = 120   # per file
MAX_DOWNLOAD_BYTES = 60 * 1024 * 1024   # Riot originals reach 22 MB
API_TIMEOUT_S = 20
CACHE_MAX_BYTES = 600 * 1024 * 1024

ENGINE_TIMEOUT_S = 30
UPLOAD_TIMEOUT_S = 60
MAX_ENGINE_BODY = 8 * 1024 * 1024

LOCK_STALE_S = 30 * 60
LOG_MAX_BYTES = 1_000_000
LOG_BACKUPS = 3
ERROR_REPEAT_S = 30 * 60    # the same error is logged at most twice an hour
GCLOUD_TIMEOUT_S = 60


# --------------------------------------------------------------------------- errors

class HelperError(Exception):
    """Stops the whole run. The message is safe to log."""


class ConfigError(HelperError):
    pass


class SecretError(HelperError):
    pass


class RailsError(HelperError):
    pass


class EngineError(HelperError):
    pass


class EngineAuthError(EngineError):
    pass


class Gone(Exception):
    """Flickr no longer has this photo: reject it so the slot moves to its next candidate."""


class Transient(Exception):
    """Not fetched this run; the job stays queued for the next one."""

    def __init__(self, message: str, waiting: bool = False):
        super().__init__(message)
        self.waiting = waiting  # True while the CDN cool-down runs: counted, not logged per job


class NoKey(Exception):
    """No Flickr key, so no getSizes walk."""


class Unreadable(Exception):
    """The download is not a photo PIL can decode."""


# --------------------------------------------------------------------------- secrets

_SECRETS: set[str] = set()


def _remember(value: str) -> str:
    if value and len(value) >= 4:
        _SECRETS.add(value)
    return value


def redact(text: object) -> str:
    out = str(text)
    for secret in _SECRETS:
        if secret in out:
            out = out.replace(secret, "[secret]")
    return out


class _Redact(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        clean = redact(message)
        if clean != message:
            record.msg, record.args = clean, None
        return True


def find_gcloud() -> str | None:
    found = shutil.which("gcloud")
    if found:
        return found
    for candidate in ("/opt/homebrew/bin/gcloud", str(Path.home() / ".local/bin/gcloud"),
                      "/usr/local/bin/gcloud", str(Path.home() / "google-cloud-sdk/bin/gcloud")):
        if os.access(candidate, os.X_OK):
            return candidate
    return None


def read_secret(env: str, secret: str, project: str) -> str:
    """The environment variable, else `gcloud secrets versions access latest`. Never logged."""
    value = os.environ.get(env, "").strip()
    if value:
        return _remember(value)
    gcloud = find_gcloud()
    if not gcloud:
        raise SecretError(f"{env} is not set and gcloud is not on PATH, so the {secret} secret cannot be read")
    command = [gcloud, "secrets", "versions", "access", "latest",
               f"--secret={secret}", f"--project={project}", "--quiet"]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=GCLOUD_TIMEOUT_S,
                              stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise SecretError(f"gcloud took over {GCLOUD_TIMEOUT_S}s to read the {secret} secret") from None
    except OSError as exc:
        raise SecretError(f"could not run gcloud ({exc.strerror})") from None
    value = (done.stdout or "").strip()
    if done.returncode != 0 or not value:
        raise SecretError(f"gcloud could not read the {secret} secret (exit {done.returncode}): "
                          f"{_gcloud_reason(done.stderr)}")
    return _remember(value)


def _gcloud_reason(stderr: str | None) -> str:
    lines = [line.strip() for line in (stderr or "").splitlines() if line.strip()]
    errors = [line for line in lines if line.startswith("ERROR")]
    return redact((errors or lines or ["no message"])[0])[:240]


# --------------------------------------------------------------------------- config

@dataclass(frozen=True)
class Paths:
    base: Path

    @property
    def config(self) -> Path:
        return self.base / "config.json"

    @property
    def logs(self) -> Path:
        return self.base / "logs"

    @property
    def lock(self) -> Path:
        return self.base / "run.lock"

    @property
    def cache(self) -> Path:
        return self.base / "cache" / "src"

    @property
    def state(self) -> Path:
        return self.base / "state.json"


@dataclass(frozen=True)
class Config:
    engine_url: str
    project: str = GCP_PROJECT
    max_jobs: int = MAX_JOBS
    worker: Path = DEFAULT_WORKER
    allowed_hosts: tuple[str, ...] = ALLOWED_HOSTS


def _read_config_file(paths: Paths) -> dict:
    if not paths.config.exists():
        return {}
    try:
        data = json.loads(paths.config.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"{paths.config} is not valid JSON ({exc})") from None
    if not isinstance(data, dict):
        raise ConfigError(f"{paths.config} must hold a JSON object")
    return data


def load_config(paths: Paths) -> Config:
    data = _read_config_file(paths)
    url = (os.environ.get("ENGINE_URL") or str(data.get("engine_url") or "")).strip().rstrip("/")
    if not url or "<" in url or "REPLACE" in url.upper():
        raise ConfigError(
            f"no engine URL: {paths.config} is missing or has no engine_url. The deployer writes it once the "
            'engine is live, e.g. {"engine_url": "https://val-desk-....run.app"} (or set ENGINE_URL for one run)')
    parts = urllib.parse.urlsplit(url)
    if not parts.hostname or not (parts.scheme == "https"
                                  or (parts.scheme == "http" and parts.hostname in LOOPBACK)):
        raise ConfigError(f"engine_url must be an https address, not {url!r}")
    try:
        max_jobs = max(1, min(100, int(data.get("max_jobs", MAX_JOBS))))
    except (TypeError, ValueError):
        raise ConfigError("max_jobs in config.json must be a number") from None
    hosts = data.get("allowed_hosts") or ALLOWED_HOSTS
    if isinstance(hosts, str) or not all(isinstance(h, str) for h in hosts):
        raise ConfigError("allowed_hosts in config.json must be a list of host names")
    return Config(
        engine_url=url,
        project=str(data.get("project") or GCP_PROJECT),
        max_jobs=max_jobs,
        worker=_worker_path(data),
        allowed_hosts=tuple(h.strip().lower().lstrip(".") for h in hosts if h.strip()),
    )


def _worker_path(data: dict) -> Path:
    return Path(os.path.expanduser(str(data.get("quote_bot_worker") or DEFAULT_WORKER)))


def host_allowed(url: str, allowed: tuple[str, ...]) -> bool:
    """https on an allowed host (plain http only on this machine, for tests)."""
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    if not host or parts.scheme not in ("http", "https"):
        return False
    if parts.scheme == "http" and host not in LOOPBACK:
        return False
    return any(host == a or host.endswith("." + a) for a in allowed)


# --------------------------------------------------------------------------- jobs

@dataclass(frozen=True)
class Job:
    draft: str
    slot: str
    url: str
    v: object           # imgV exactly as the engine sent it
    mode: str           # solo | group | stage
    subject: str = ""
    flickr_id: str = ""

    @property
    def key(self) -> tuple:
        return (self.draft, self.slot, str(self.v), self.url)

    def label(self) -> str:
        who = f" ({self.subject})" if self.subject else ""
        return f"draft {self.draft} slot {self.slot} v{self.v}{who}"


def _first(item: dict, *keys: str) -> object:
    for key in keys:
        if item.get(key) is not None:
            return item[key]
    return None


def _flag(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value == 1
    return isinstance(value, str) and value.strip().lower() in ("true", "yes", "1")


def parse_job(item: object) -> Job | None:
    """One entry of GET /photos/jobs, or None when it lacks an id, slot, url or imgV."""
    if not isinstance(item, dict):
        return None
    draft = _first(item, "id", "draft", "draftId", "draft_id")
    slot = item.get("slot")
    url = item.get("url")
    version = _first(item, "imgV", "img_v", "v")
    if draft in (None, "") or slot in (None, "") or version in (None, ""):
        return None
    if not isinstance(url, str) or not url.strip():
        return None
    card_type = str(item.get("card_type") or item.get("cardType") or "").lower()
    if _flag(item.get("stage")) or card_type == "stage" or str(item.get("src") or "").lower() == "stock":
        mode = "stage"
    elif _flag(item.get("group")) or card_type == "group":
        mode = "group"
    else:
        mode = "solo"
    subject = item.get("subject")
    if isinstance(subject, dict):
        subject = subject.get("name") or subject.get("handle") or ""
    flickr = str(item.get("flickr_id") or item.get("flickrId") or "")
    return Job(draft=str(draft), slot=str(slot), url=url.strip(), v=version, mode=mode,
               subject=str(subject or "")[:60], flickr_id=flickr if flickr.isdigit() else "")


# --------------------------------------------------------------------------- engine

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the bearer token or the API key somewhere else."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


NO_REDIRECTS = urllib.request.build_opener(_NoRedirect)
FOLLOW_REDIRECTS = urllib.request.build_opener()


def _short(exc: BaseException) -> str:
    reason = getattr(exc, "reason", None)
    text = str(reason if reason is not None else exc) or type(exc).__name__
    return redact(f"{type(exc).__name__}: {text}")[:200]


def _seg(value: object) -> str:
    return urllib.parse.quote(str(value), safe="")


def _body_hint(body: bytes) -> str:
    try:
        payload = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, AttributeError):
        return ""
    if isinstance(payload, dict) and payload.get("error"):
        return f" ({redact(payload['error'])[:120]})"
    return ""


def _outcome(status: int, body: bytes) -> str:
    if 200 <= status < 300:
        return "ok"
    if status in (404, 409, 410):
        return "stale"      # the draft is gone or the slot has moved on to another imgV
    return f"HTTP {status}{_body_hint(body)}"


class Engine:
    def __init__(self, base: str, token: str):
        self.base = base.rstrip("/")
        self.token = token

    def _call(self, method: str, path: str, *, query: dict | None = None, data: bytes | None = None,
              ctype: str | None = None, timeout: float = ENGINE_TIMEOUT_S) -> tuple[int, bytes]:
        url = self.base + path + (f"?{urllib.parse.urlencode(query)}" if query else "")
        headers = {"Authorization": f"Bearer {self.token}", "User-Agent": USER_AGENT,
                   "Accept": "application/json"}
        if ctype:
            headers["Content-Type"] = ctype
        request = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with NO_REDIRECTS.open(request, timeout=timeout) as response:
                return response.status, response.read(MAX_ENGINE_BODY)
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read(2048)
            except Exception:  # noqa: BLE001
                body = b""
            finally:
                exc.close()
            if exc.code in (401, 403):
                raise EngineAuthError(
                    f"the engine refused {method} {path} with HTTP {exc.code}: check the ingest token "
                    f"({INGEST_SECRET}){_body_hint(body)}") from None
            return exc.code, body
        except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
            raise EngineError(f"could not reach the engine for {method} {path}: {_short(exc)}") from None

    def jobs(self) -> tuple[list[Job], int]:
        """(jobs, how many entries were malformed)."""
        status, body = self._call("GET", "/photos/jobs")
        if status != 200:
            raise EngineError(f"GET /photos/jobs answered HTTP {status}{_body_hint(body)}")
        try:
            payload = json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise EngineError("GET /photos/jobs did not answer JSON") from None
        items = payload.get("jobs") if isinstance(payload, dict) else payload
        if not isinstance(items, list):
            raise EngineError("GET /photos/jobs answered JSON without a jobs list")
        jobs = [job for job in (parse_job(item) for item in items) if job is not None]
        return jobs, len(items) - len(jobs)

    def upload(self, job: Job, kind: str, data: bytes) -> str:
        status, body = self._call("POST", f"/photos/upload/{_seg(job.draft)}/{_seg(job.slot)}",
                                  query={"kind": kind, "v": str(job.v)}, data=data,
                                  ctype="image/jpeg", timeout=UPLOAD_TIMEOUT_S)
        return _outcome(status, body)

    def reject(self, job: Job, reason: str) -> str:
        payload = json.dumps({"reason": reason, "v": job.v, "url": job.url}).encode("utf-8")
        status, body = self._call("POST", f"/photos/reject/{_seg(job.draft)}/{_seg(job.slot)}",
                                  query={"v": str(job.v)}, data=payload, ctype="application/json")
        return _outcome(status, body)


# --------------------------------------------------------------------------- flickr

@dataclass(frozen=True)
class Fetched:
    status: int | None      # HTTP status; None when the network failed
    body: bytes | None      # the photo, when it arrived
    note: str               # short reason, for the log


def size_suffix(url: str) -> str:
    """Flickr's size letter in a photo URL: "k" for ..._k.jpg, "3k", "o"; "" for none."""
    match = re.search(r"_([a-z0-9]{1,3})\.(?:jpe?g|png|gif)$", urllib.parse.urlsplit(url).path, re.I)
    return match.group(1).lower() if match else ""


def size_name(url: str) -> str:
    suffix = size_suffix(url)
    return f"_{suffix}" if suffix else "url"


def flickr_id(url: str) -> str:
    name = urllib.parse.urlsplit(url).path.rsplit("/", 1)[-1]
    match = re.match(r"(\d{5,})_[0-9a-f]{6,}(?:_[a-z0-9]{1,3})?\.(?:jpe?g|png|gif)$", name, re.I)
    return match.group(1) if match else ""


def size_token(entry: dict) -> str:
    """Which WALK size a getSizes entry is: by its label ("X-Large 3K"), else by its URL suffix."""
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


def _looks_like_image(body: bytes) -> bool:
    return (body[:3] == b"\xff\xd8\xff" or body[:8] == b"\x89PNG\r\n\x1a\n"
            or body[:6] in (b"GIF87a", b"GIF89a") or (body[:4] == b"RIFF" and body[8:12] == b"WEBP"))


def _read_capped_iter(chunks_in) -> bytes:  # noqa: ANN001
    """_read_capped for an iterator of chunks (requests' iter_content)."""
    deadline = time.monotonic() + DOWNLOAD_DEADLINE_S
    chunks, total = [], 0
    for chunk in chunks_in:
        if not chunk:
            continue
        total += len(chunk)
        if total > MAX_DOWNLOAD_BYTES:
            raise ValueError(f"larger than {MAX_DOWNLOAD_BYTES // 2**20} MB")
        if time.monotonic() > deadline:
            raise TimeoutError(f"took over {DOWNLOAD_DEADLINE_S}s")
        chunks.append(chunk)
    return b"".join(chunks)


def _read_capped(response) -> bytes:  # noqa: ANN001
    deadline = time.monotonic() + DOWNLOAD_DEADLINE_S
    chunks, total = [], 0
    while True:
        chunk = response.read(256 * 1024)
        if not chunk:
            return b"".join(chunks)
        total += len(chunk)
        if total > MAX_DOWNLOAD_BYTES:
            raise ValueError(f"larger than {MAX_DOWNLOAD_BYTES // 2**20} MB")
        if time.monotonic() > deadline:
            raise TimeoutError(f"took over {DOWNLOAD_DEADLINE_S}s")
        chunks.append(chunk)


class SourceCache:
    """Downloads by URL, so a stage photo, a re-used photo or a failed upload costs Flickr nothing."""

    def __init__(self, root: Path, max_bytes: int = CACHE_MAX_BYTES):
        self.root = root
        self.max_bytes = max_bytes

    def _path(self, url: str) -> Path:
        return self.root / (hashlib.sha256(url.encode("utf-8")).hexdigest()[:32] + ".img")

    def get(self, url: str) -> Path | None:
        path = self._path(url)
        try:
            if path.stat().st_size > 0:
                os.utime(path)
                return path
        except OSError:
            pass
        return None

    def put(self, url: str, body: bytes) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        path = self._path(url)
        part = path.with_name(f"{path.name}.{os.getpid()}.part")
        part.write_bytes(body)
        os.replace(part, path)
        return path

    def evict(self, url: str) -> None:
        try:
            self._path(url).unlink()
        except OSError:
            pass

    def prune(self) -> None:
        files = []
        for path in self.root.glob("*.img"):
            try:
                stat = path.stat()
            except OSError:
                continue
            files.append((stat.st_mtime, stat.st_size, path))
        total = sum(size for _, size, _ in files)
        if total <= self.max_bytes:
            return
        for _, size, path in sorted(files):
            try:
                path.unlink()
            except OSError:
                continue
            total -= size
            if total <= self.max_bytes * 0.8:
                return


def _cooldown_note(until: float, family: str = "flickr") -> str:
    who = "Liquipedia" if family == "liquipedia" else "Flickr's CDN"
    what = f"{LP_STREAK} times" if family == "liquipedia" else f"{CDN_STREAK} photos"
    return (f"{who} refused this Mac {what} in a row; no downloads until "
            f"{datetime.fromtimestamp(until).strftime('%H:%M')}")


def _photo_note(until: float) -> str:
    return f"Flickr is holding this photo back; asked again after {datetime.fromtimestamp(until).strftime('%H:%M')}"


def host_family(url: str) -> str:
    """Whose servers a URL is on, for pacing and cooldowns: "liquipedia" or "flickr"."""
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return "flickr"
    return "liquipedia" if any(host == h or host.endswith("." + h) for h in LIQUIPEDIA_HOSTS) else "flickr"


_STATE_UNTIL = {"flickr": "cdn_until", "liquipedia": "lp_until"}


class Flickr:
    def __init__(self, cfg: Config, cache: SourceCache, state: dict, log: logging.Logger):
        self.project = cfg.project
        self.allowed = cfg.allowed_hosts
        self.cache = cache
        self.state = state
        self.log = log
        self._last: dict[str, float] = {}
        self._refusals = 0              # Flickr's streak (kept by this name: the tests read it)
        self._streak: dict[str, int] = {}
        self._key = ""
        self._key_error = ""
        self.cooling: dict[str, str] = {}
        for family, field in _STATE_UNTIL.items():
            try:
                until = float(state.get(field) or 0)
            except (TypeError, ValueError):
                until = 0.0
            if until > time.time():
                self.cooling[family] = _cooldown_note(until, family)
        now = time.time()
        cool = state.get("cool") if isinstance(state.get("cool"), dict) else {}
        self.photo_cool: dict[str, float] = {}
        for pid, until in cool.items():
            try:
                if float(until) > now:
                    self.photo_cool[str(pid)] = float(until)
            except (TypeError, ValueError):
                continue
        self.state["cool"] = dict(self.photo_cool)

    @property
    def blocked(self) -> str:
        """Flickr's cooldown note ("" when Flickr may be asked)."""
        return self.cooling.get("flickr", "")

    def _pace(self, family: str = "flickr") -> None:
        need = LIQUIPEDIA_GAP_S if family == "liquipedia" else FLICKR_GAP_S
        gap = time.monotonic() - self._last.get(family, 0.0)
        if gap < need:
            time.sleep(need - gap)
        self._last[family] = time.monotonic()

    def _refused(self, family: str = "flickr") -> None:
        """One refused download. Flickr's are counted per photo in fetch() (_photo_refused)."""
        if family == "flickr":
            return
        self._count_refusal(family)

    def _count_refusal(self, family: str) -> None:
        streak = self._streak.get(family, 0) + 1
        self._streak[family] = streak
        if family == "flickr":
            self._refusals = streak
        if streak >= (LP_STREAK if family == "liquipedia" else CDN_STREAK) and not self.cooling.get(family):
            until = time.time() + CDN_COOLDOWN_S
            self.state[_STATE_UNTIL[family]] = until
            self.cooling[family] = _cooldown_note(until, family)
            self.log.info(f"{family:<7} {self.cooling[family]}")

    def _served(self, family: str) -> None:
        self._streak[family] = 0
        if family == "flickr":
            self._refusals = 0

    def _photo_refused(self, photo_id: str) -> None:
        """Flickr refused this photo: it waits PHOTO_COOL_S, and it counts towards the CDN's streak."""
        if photo_id:
            until = time.time() + PHOTO_COOL_S
            self.photo_cool[photo_id] = until
            self.state["cool"] = dict(self.photo_cool)
        self._count_refusal("flickr")

    def photo_cooling(self, photo_id: str) -> str:
        until = self.photo_cool.get(photo_id or "", 0.0)
        return _photo_note(until) if until > time.time() else ""

    def get(self, url: str) -> Fetched:
        """One download. Never retried here: the throttle is per URL, so the walk asks for another.

        Through requests when it is installed (the quote bot's venv has it). On 13 Dec 2026
        live.staticflickr.com answered every urllib download from this Mac with 429, whatever the
        headers, while the same URL came down 200 through requests and through curl."""
        family = host_family(url)
        self._pace(family)
        try:
            import requests
        except ImportError:
            return self._get_urllib(url)
        try:
            with requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=DOWNLOAD_TIMEOUT_S,
                              stream=True, allow_redirects=True) as response:
                final = response.url or url
                if "photo_unavailable" in final:
                    return Fetched(410, None, "Flickr's photo-unavailable placeholder")
                if not host_allowed(final, self.allowed):
                    host = urllib.parse.urlsplit(final).hostname
                    return Fetched(None, None, f"redirected away from Flickr ({host})")
                if response.status_code != 200:
                    if response.status_code in REFUSED:
                        self._refused(family)
                    return Fetched(response.status_code, None, f"HTTP {response.status_code}")
                body = _read_capped_iter(response.iter_content(256 * 1024))
        except (requests.RequestException, OSError, ValueError) as exc:
            return Fetched(None, None, _short(exc))
        if not _looks_like_image(body):
            return Fetched(200, None, "not an image")
        self._served(family)
        return Fetched(200, body, "200")

    def _get_urllib(self, url: str) -> Fetched:
        family = host_family(url)
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "image/*"})
        try:
            with FOLLOW_REDIRECTS.open(request, timeout=DOWNLOAD_TIMEOUT_S) as response:
                final = response.geturl() or url
                if "photo_unavailable" in final:
                    return Fetched(410, None, "Flickr's photo-unavailable placeholder")
                if not host_allowed(final, self.allowed):
                    host = urllib.parse.urlsplit(final).hostname
                    return Fetched(None, None, f"redirected away from Flickr ({host})")
                body = _read_capped(response)
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code in REFUSED:
                self._refused(family)
            return Fetched(exc.code, None, f"HTTP {exc.code}")
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as exc:
            return Fetched(None, None, _short(exc))
        if not _looks_like_image(body):
            return Fetched(200, None, "not an image")
        self._served(family)
        return Fetched(200, body, "200")

    def key(self) -> str:
        if self._key:
            return self._key
        if self._key_error:
            raise NoKey(self._key_error)
        try:
            self._key = read_secret("FLICKR_KEY", FLICKR_SECRET, self.project)
        except SecretError as exc:
            self._key_error = f"no Flickr key for the getSizes walk ({exc})"
            raise NoKey(self._key_error) from None
        return self._key

    def sizes(self, photo_id: str) -> list[dict]:
        """flickr.photos.getSizes: [{label, width, height, source, ...}]. Raises Gone or Transient."""
        key = self.key()
        self._pace()
        query = urllib.parse.urlencode({"method": "flickr.photos.getSizes", "api_key": key,
                                        "photo_id": photo_id, "format": "json", "nojsoncallback": "1"})
        request = urllib.request.Request(f"{FLICKR_API}?{query}", headers={"User-Agent": USER_AGENT})
        try:
            with NO_REDIRECTS.open(request, timeout=API_TIMEOUT_S) as response:
                payload = json.loads(response.read(2_000_000).decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            exc.close()
            raise Transient(f"getSizes answered HTTP {exc.code}") from None
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as exc:
            raise Transient(f"getSizes failed ({type(exc).__name__})") from None
        if not isinstance(payload, dict):
            raise Transient("getSizes did not answer a JSON object")
        if payload.get("stat") != "ok":
            message = redact(payload.get("message") or "no message")[:160]
            if str(payload.get("code")) == "1" or "not found" in message.lower():
                raise Gone(f"Flickr has no photo {photo_id} any more ({message})")
            raise Transient(f"getSizes refused: {message}")
        sizes = (payload.get("sizes") or {}).get("size") or []
        return [entry for entry in sizes if isinstance(entry, dict)]

    def fetch(self, job: Job) -> tuple[Path, str]:
        """The photo on disk and which size served it. Raises Gone or Transient."""
        hit = self.cache.get(job.url)
        if hit:
            return hit, "cached"
        family = host_family(job.url)
        if self.cooling.get(family):
            raise Transient(self.cooling[family], waiting=True)
        held = self.photo_cooling(job.flickr_id or flickr_id(job.url)) if family == "flickr" else ""
        if held:
            raise Transient(held, waiting=True)
        first = self.get(job.url)
        if first.body is not None:
            return self.cache.put(job.url, first.body), size_name(job.url)
        try:
            return self._walk(job, first)
        except Transient:
            if family == "flickr" and first.status in REFUSED:
                self._photo_refused(job.flickr_id or flickr_id(job.url))
            raise

    def _walk(self, job: Job, first: Fetched) -> tuple[Path, str]:
        family = host_family(job.url)
        if first.status is None or first.status == 200:
            raise Transient(first.note)   # the network, or not an image: try again next run
        if family == "liquipedia":        # one file, one size: nothing to walk
            if first.status in GONE:
                raise Gone(f"Liquipedia answered {first.note} for this photo")
            raise Transient(f"Liquipedia answered {first.note}")
        tried = [f"{size_name(job.url)} {first.note}"]
        photo_id = job.flickr_id or flickr_id(job.url)
        if not photo_id:
            if first.status in GONE:
                raise Gone(f"the photo URL answered {first.note}")
            raise Transient(f"the photo URL answered {first.note}")
        try:
            sizes = self.sizes(photo_id)
        except NoKey as exc:
            if first.status in GONE:
                raise Gone(f"Flickr answered {first.note} for this photo") from None
            raise Transient(f"{first.note}; {exc}") from None
        except Transient as exc:
            raise Transient(f"{first.note}; {exc}") from None
        statuses = [first.status]
        refused = 1 if first.status in REFUSED else 0
        for token, url in walk(sizes, skip=job.url):
            if self.blocked or refused >= PHOTO_REFUSALS:
                break                       # the throttle is the photo's: its other sizes are refused too
            if not host_allowed(url, self.allowed):
                continue
            got = self.get(url)
            tried.append(f"{token} {got.note}")
            if got.body is not None:
                return self.cache.put(job.url, got.body), f"{token} via getSizes"
            statuses.append(got.status)
            if got.status in REFUSED:
                refused += 1
            if got.status is None:
                break   # the network went away mid-walk
        trail = ", ".join(tried)
        if all(status in GONE for status in statuses):
            raise Gone(f"Flickr no longer serves this photo ({trail})")
        raise Transient(f"Flickr would not serve it this run ({trail})")


# --------------------------------------------------------------------------- face rails and the card

@dataclass(frozen=True)
class Rails:
    card: object        # worker/cardcrop.py card(src, dest, group=False) -> "" or the reason
    faces: object       # hermes_images.faces
    where: str


def load_rails(worker: Path) -> Rails:
    """The Quote Desk's own rails, imported from the quote bot's worker folder."""
    if Image is None:
        raise RailsError(f"Pillow is not installed in {sys.executable}; run this with the quote bot's Python")
    if not (worker / "cardcrop.py").is_file() or not (worker / "hermes_images" / "faces.py").is_file():
        raise RailsError(f"the Quote Desk face rails are not at {worker} (cardcrop.py and hermes_images/)")
    before = list(sys.path)
    sys.path.append(str(worker))
    try:
        import cardcrop  # noqa: PLC0415
        from hermes_images import faces  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        raise RailsError(f"could not import the face rails from {worker} with {sys.executable}: "
                         f"{type(exc).__name__}: {exc}") from None
    finally:
        # cardcrop.py puts its folder first on sys.path. Keep it last instead, so none of the
        # worker's modules can shadow anything this script imports later.
        drop = {str(worker), str(worker.resolve())}
        sys.path[:] = [p for p in before if p not in drop] + [str(worker)]
    if not faces.available():
        raise RailsError(f"the face detector is unavailable in {sys.executable} (OpenCV or the YuNet "
                         "model is missing); refusing to crop blind")
    return Rails(card=cardcrop.card, faces=faces, where=str(worker))


@dataclass
class Card:
    reason: str = ""            # not empty: the photo is not usable, and why
    thumb: bytes = b""
    full: bytes = b""
    note: str = ""              # what the rails saw, for the log
    source: tuple[int, int] = (0, 0)


def card_size(w: int, h: int) -> tuple[int, int]:
    """The 5:7 window crop_to_card cuts from a w x h photo (the same arithmetic)."""
    cw = min(w, round(h * 5 / 7))
    ch = round(cw * 7 / 5)
    if ch > h:
        ch = h
        cw = round(ch * 5 / 7)
    return max(cw, 1), max(ch, 1)


def open_photo(path: Path, work: Path) -> tuple[Path, tuple[int, int], bytes | None]:
    """Decode it fully and stand it upright: (path to crop, size, ICC profile).

    OpenCV applies the EXIF orientation when it reads a file and PIL does not, so a
    rotated original would have its face found in one frame and cropped in another.
    Anything that is not an upright JPEG is re-saved as one first.
    """
    try:
        with Image.open(path) as image:
            image.load()
            icc = image.info.get("icc_profile")
            orientation = image.getexif().get(0x0112, 1)
            if orientation in (None, 1) and image.format == "JPEG":
                return path, image.size, icc
            upright = ImageOps.exif_transpose(image).convert("RGB")
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise Unreadable(f"{type(exc).__name__}: {exc}") from None
    out = work / "upright.jpg"
    upright.save(out, "JPEG", quality=95, **({"icc_profile": icc} if icc else {}))
    return out, upright.size, icc


def centre_card(src: Path, dest: Path) -> None:
    """A stage photo has nobody to frame: the plain 5:7 middle of it."""
    with Image.open(src) as image:
        image = image.convert("RGB")
        w, h = image.size
        cw, ch = card_size(w, h)
        left, top = (w - cw) // 2, (h - ch) // 2
        image.crop((left, top, left + cw, top + ch)).save(dest, "JPEG", quality=95)


def face_note(seen: list | None, mode: str) -> str:
    if seen is None:
        return "faces not looked at"
    if not seen:
        return "no face found" + (", edge-energy crop" if mode == "group" else "")
    return "one face" if len(seen) == 1 else f"{len(seen)} faces"


MAX_JPEG_BYTES = 280 * 1024   # the board fetches each photo through the claude.ai connector in one answer


def _jpeg(image, icc: bytes | None) -> bytes:  # noqa: ANN001
    """JPEG_QUALITY, stepping down until the file fits MAX_JPEG_BYTES (a busy arena shot can pass 400 KB)."""
    out = b""
    for quality in (JPEG_QUALITY, 85, 80, 74, 68):
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=quality, optimize=True, **({"icc_profile": icc} if icc else {}))
        out = buffer.getvalue()
        if len(out) <= MAX_JPEG_BYTES:
            break
    return out


def render(card_path: Path, icc: bytes | None) -> tuple[bytes, bytes]:
    """(thumb, full) JPEGs from the 5:7 crop."""
    with Image.open(card_path) as image:
        image = image.convert("RGB")
        thumb = image.resize(THUMB_SIZE, Image.Resampling.LANCZOS)
        full = image.resize(FULL_SIZE, Image.Resampling.LANCZOS)
    return _jpeg(thumb, icc), _jpeg(full, icc)


def portrait_refusal(seen: list | None, card_w: float, rails: Rails) -> str:
    """Nobody in the frame, or a subject too small to be the caption's person: the reason, else "". A two-shot
    or a smear is cardcrop's to refuse (rails.card), with its own words. None is a frame the detector choked on
    (faces.detect): not cropped blind either."""
    if seen is None:
        return NOT_LOOKED
    if not seen:
        return NO_FACE
    main = rails.faces.primary(seen)
    if main is None:
        return ""
    return SMALL_FACE if card_w <= 0 or main.w / card_w < MIN_FACE_SHARE else ""


def build_card(path: Path, mode: str, rails: Rails, work: Path) -> Card:
    """The photo as a 5:7 card, through cardcrop.card()'s rails:

    solo   one face in focus, or rejected as crowded (a two-shot) or faceless (focus on hardware);
           unlike cardcrop, a frame where nothing is detected, or whose subject's face is under
           MIN_FACE_SHARE of the card's width, is rejected too (portrait_refusal)
    group  a team shot: no one-face rule, centred on the biggest face nearest the middle
    stage  an arena photo: no faces involved, the plain centre
    """
    photo, size, icc = open_photo(path, work)
    w, h = size
    cw, _ = card_size(w, h)
    if FULL_SIZE[0] / cw > MAX_UPSCALE:
        return Card(reason=f"too small for a card: {w}x{h} would need {FULL_SIZE[0] / cw:.1f}x enlargement",
                    source=size)
    dest = work / "card.jpg"
    if mode == "stage":
        centre_card(photo, dest)
        note = "stage photo, centre crop"
    else:
        seen = rails.faces.detect(photo)
        note = face_note(seen, mode)
        why = portrait_refusal(seen, cw, rails) if mode != "group" else ""
        if why:
            return Card(reason=why, note=note, source=size)
        why = rails.card(photo, dest, group=(mode == "group"))
        if why:
            return Card(reason=why, note=note, source=size)
    thumb, full = render(dest, icc)
    return Card(thumb=thumb, full=full, note=note, source=size)


# --------------------------------------------------------------------------- one job

def _crop_errors() -> tuple[type[BaseException], ...]:
    """Errors that mean the photo cannot be cropped. Anything else is a bug here and must not
    cost the slot its candidate: it stops the run and the job stays queued."""
    errors: list[type[BaseException]] = [OSError, ValueError, SyntaxError, ArithmeticError, MemoryError]
    cv2 = sys.modules.get("cv2")
    if cv2 is not None and isinstance(getattr(cv2, "error", None), type):
        errors.append(cv2.error)
    if Image is not None:
        errors.append(Image.DecompressionBombError)
    return tuple(errors)


def _reject(job: Job, reason: str, engine: Engine, log: logging.Logger, note: str = "") -> str:
    reason = reason[:300]
    result = engine.reject(job, reason)
    extra = f" [{note}]" if note else ""
    if result == "ok":
        log.info(f"REJECT  {job.label()}: {reason}{extra}")
        return "rejected"
    if result == "stale":
        log.info(f"stale   {job.label()}: the engine had already moved this slot on ({reason})")
        return "stale"
    log.info(f"retry   {job.label()}: could not report the rejection ({result}): {reason}")
    return "retry"


def process(job: Job, engine: Engine, flickr: Flickr, rails: Rails, log: logging.Logger) -> tuple[str, str]:
    """(outcome, note). Outcomes: ok, rejected, retry, waiting, skipped, stale."""
    started = time.monotonic()
    if not host_allowed(job.url, flickr.allowed):
        host = urllib.parse.urlsplit(job.url).hostname or job.url[:40]
        log.info(f"skip    {job.label()}: {host} is not on the allowed list (allowed_hosts in config.json)")
        return "skipped", ""
    try:
        path, served = flickr.fetch(job)
    except Gone as exc:
        return _reject(job, str(exc), engine, log), ""
    except Transient as exc:
        if exc.waiting:
            return "waiting", str(exc)
        log.info(f"retry   {job.label()}: {exc}")
        return "retry", ""
    with tempfile.TemporaryDirectory(prefix="valdesk-photo-") as tmp:
        try:
            card = build_card(path, job.mode, rails, Path(tmp))
        except Unreadable as exc:
            flickr.cache.evict(job.url)
            log.info(f"retry   {job.label()}: the download is not a readable photo ({exc}); fetching it again")
            return "retry", ""
        except _crop_errors() as exc:   # the photo's fault, as cardcrop.py's command line also judges it
            return _reject(job, f"could not crop it: {type(exc).__name__}: {exc}", engine, log), ""
    if card.reason:
        return _reject(job, card.reason, engine, log, card.note), ""
    # The thumb goes first, so a full image never sits in the bucket without its thumb.
    for kind, data in (("thumb", card.thumb), ("full", card.full)):
        result = engine.upload(job, kind, data)
        if result == "stale":
            log.info(f"stale   {job.label()}: the engine moved this slot on before the {kind} upload")
            return "stale", ""
        if result != "ok":
            log.info(f"retry   {job.label()}: the {kind} upload failed ({result})")
            return "retry", ""
    w, h = card.source
    log.info(f"ok      {job.label()}: {served} {w}x{h}, {card.note}; full {FULL_SIZE[0]}x{FULL_SIZE[1]} "
             f"{len(card.full) // 1024} KB, thumb {THUMB_SIZE[0]}x{THUMB_SIZE[1]} ({time.monotonic() - started:.1f}s)")
    return "ok", ""


# --------------------------------------------------------------------------- one run

class Lock:
    """mkdir is atomic, so the directory is the lock; owner holds "pid started"."""

    def __init__(self, path: Path):
        self.path = path
        self.held = False

    def acquire(self) -> bool:
        for attempt in (1, 2):
            try:
                self.path.mkdir()
            except FileExistsError:
                if attempt == 1 and self._stale():
                    shutil.rmtree(self.path, ignore_errors=True)
                    continue
                return False
            (self.path / "owner").write_text(f"{os.getpid()} {int(time.time())}\n", encoding="utf-8")
            self.held = True
            return True
        return False

    def _stale(self) -> bool:
        try:
            pid_text, started_text = (self.path / "owner").read_text(encoding="utf-8").split()[:2]
            pid, started = int(pid_text), int(started_text)
        except (OSError, ValueError):
            try:   # no owner yet: a run that has only just made the directory, unless it is old
                return time.time() - self.path.stat().st_mtime > 120
            except OSError:
                return False
        if time.time() - started > LOCK_STALE_S:
            return True
        return not _pid_alive(pid)

    def release(self) -> None:
        if self.held:
            shutil.rmtree(self.path, ignore_errors=True)
            self.held = False


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _load_state(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_json(path: Path, data: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        part.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(part, path)
    except OSError:
        pass


def _note_error(state: dict, log: logging.Logger, error: str) -> None:
    """Log an error when it is new, then at most every ERROR_REPEAT_S while it lasts."""
    now = time.time()
    if error:
        if error != state.get("error") or now - float(state.get("error_at") or 0) >= ERROR_REPEAT_S:
            log.error(f"ERROR   {error}")
            state["error"], state["error_at"] = error, now
    elif state.get("error"):
        log.info(f"fixed   this error has cleared: {state['error']}")
        state.pop("error", None)
        state.pop("error_at", None)


def run_pass(cfg: Config, paths: Paths, log: logging.Logger) -> int:
    started = time.monotonic()
    state = _load_state(paths.state)
    counts = dict.fromkeys(("listed", "ok", "rejected", "retry", "waiting", "skipped", "stale", "malformed"), 0)
    cache = SourceCache(paths.cache)
    error, code, waiting_note = "", 0, ""
    try:
        engine = Engine(cfg.engine_url, read_secret("INGEST_TOKEN", INGEST_SECRET, cfg.project))
        flickr = Flickr(cfg, cache, state, log)
        rails: Rails | None = None
        seen: set[tuple] = set()
        for round_no in range(1, MAX_ROUNDS + 1):
            jobs, malformed = engine.jobs()
            if round_no == 1:
                counts["listed"], counts["malformed"] = len(jobs) + malformed, malformed
                if malformed:
                    log.info(f"skip    {malformed} job(s) from GET /photos/jobs had no id, slot, url or imgV")
            fresh = sorted((job for job in jobs if job.key not in seen), key=lambda job: job.slot != "1")
            if not fresh:
                break
            if rails is None:
                rails = load_rails(cfg.worker)
            rejected = False
            for job in fresh:
                if len(seen) >= cfg.max_jobs or time.monotonic() - started > RUN_BUDGET_S:
                    break
                seen.add(job.key)
                outcome, note = process(job, engine, flickr, rails, log)
                counts[outcome] += 1
                waiting_note = note or waiting_note
                rejected = rejected or outcome == "rejected"
            # A rejection moves the slot to its next candidate: fetch that one now, not in a minute.
            if not rejected or len(seen) >= cfg.max_jobs or time.monotonic() - started > RUN_BUDGET_S:
                break
        if counts["waiting"]:
            log.info(f"wait    {counts['waiting']} job(s): {waiting_note}")
    except RailsError as exc:
        error, code = str(exc), 3
    except HelperError as exc:      # the token, or the engine
        error, code = str(exc), 4
    except Exception as exc:  # noqa: BLE001 - a bug here: say where, keep every job queued
        error, code = f"unexpected {type(exc).__name__}: {exc}", 5
        log.error(redact(f"crash   {traceback.format_exc()}").rstrip())
    finally:
        elapsed = time.monotonic() - started
        _note_error(state, log, redact(error))
        worked = {key: value for key, value in counts.items() if value and key != "listed"}
        if counts["listed"]:
            done = ", ".join(f"{value} {key}" for key, value in worked.items()) or "nothing done"
            log.info(f"run     {counts['listed']} listed: {done} ({elapsed:.1f}s)")
        cache.prune()
        _write_json(paths.state, state)
        _write_json(paths.logs / "status.json", {
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **counts,
            "error": redact(error), "seconds": round(elapsed, 1), "python": sys.executable})
    return code


# --------------------------------------------------------------------------- commands

def check_command(cfg: Config) -> int:
    """Is this Mac ready? Reads the secrets but never shows them, and uploads nothing."""
    ok = True

    def say(label: str, text: str) -> None:
        print(f"{label:<7} {redact(text)}")

    say("python", f"{sys.executable} ({sys.version.split()[0]})")
    try:
        rails = load_rails(cfg.worker)
        import cv2  # noqa: PLC0415 - loaded already by the rails
        say("rails", f"ok: OpenCV {cv2.__version__}, YuNet face model, cardcrop.card() from {rails.where}")
    except RailsError as exc:
        say("rails", f"FAILED: {exc}")
        ok = False
    say("engine", cfg.engine_url)
    try:
        where = "INGEST_TOKEN" if os.environ.get("INGEST_TOKEN") else f"Secret Manager {INGEST_SECRET}"
        token = read_secret("INGEST_TOKEN", INGEST_SECRET, cfg.project)
        say("token", f"read from {where} (not shown)")
        jobs, malformed = Engine(cfg.engine_url, token).jobs()
        say("jobs", f"GET /photos/jobs answered: {len(jobs)} job(s)" + (f", {malformed} malformed" if malformed else ""))
    except HelperError as exc:
        say("engine", f"FAILED: {exc}")
        ok = False
    try:
        read_secret("FLICKR_KEY", FLICKR_SECRET, cfg.project)
        say("flickr", "key readable for the getSizes walk (not shown)")
    except SecretError as exc:
        say("flickr", f"warning, only the getSizes walk needs it: {exc}")
    say("result", "ready" if ok else "NOT ready")
    return 0 if ok else 1


def crop_command(src: Path, outdir: Path, mode: str, worker: Path) -> int:
    """Crop one local photo through the rails into OUTDIR/<name>-full.jpg and -thumb.jpg."""
    try:
        rails = load_rails(worker)
    except RailsError as exc:
        print(f"photo helper: {exc}", file=sys.stderr)
        return 3
    with tempfile.TemporaryDirectory(prefix="valdesk-crop-") as tmp:
        try:
            card = build_card(src, mode, rails, Path(tmp))
        except Unreadable as exc:
            print(f"REJECT {src.name}: not a readable photo ({exc})")
            return 1
    if card.reason:
        print(f"REJECT {src.name}: {card.reason}" + (f" [{card.note}]" if card.note else ""))
        return 1
    outdir.mkdir(parents=True, exist_ok=True)
    full, thumb = outdir / f"{src.stem}-full.jpg", outdir / f"{src.stem}-thumb.jpg"
    full.write_bytes(card.full)
    thumb.write_bytes(card.thumb)
    w, h = card.source
    print(f"ok     {src.name} {w}x{h}, {card.note} -> {full} ({FULL_SIZE[0]}x{FULL_SIZE[1]}), "
          f"{thumb} ({THUMB_SIZE[0]}x{THUMB_SIZE[1]})")
    return 0


def _setup_logging(paths: Paths, console: bool) -> logging.Logger:
    paths.logs.mkdir(parents=True, exist_ok=True)
    log = logging.getLogger("valdesk.photos")
    _close_logging(log)
    log.setLevel(logging.INFO)
    log.propagate = False
    handlers: list[logging.Handler] = [logging.handlers.RotatingFileHandler(
        paths.logs / "helper.log", maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8")]
    if console:
        handlers.append(logging.StreamHandler(sys.stderr))
    for handler in handlers:
        handler.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%d %H:%M:%S"))
        handler.addFilter(_Redact())
        log.addHandler(handler)
    return log


def _close_logging(log: logging.Logger) -> None:
    for handler in list(log.handlers):
        log.removeHandler(handler)
        try:
            handler.close()
        except Exception:  # noqa: BLE001
            pass


def _trim_launchd_logs(paths: Paths) -> None:
    """launchd appends stdout/stderr forever; roll them like helper.log."""
    for name in ("launchd.out.log", "launchd.err.log"):
        path = paths.logs / name
        try:
            if path.stat().st_size > LOG_MAX_BYTES:
                os.replace(path, path.with_name(name + ".1"))
        except OSError:
            pass


def _sigterm(signum, frame):  # noqa: ANN001, ARG001 - launchctl bootout: unwind so the lock is released
    raise SystemExit(143)


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="photo_helper.py",
        description="VAL desk photo helper: Flickr photos -> 5:7 cards (face rails) -> the engine.")
    parser.add_argument("--check", action="store_true",
                        help="check config, face rails, token and engine; uploads nothing")
    parser.add_argument("--crop", nargs=2, metavar=("PHOTO", "OUTDIR"),
                        help="crop one local photo through the face rails (no network)")
    kind = parser.add_mutually_exclusive_group()
    kind.add_argument("--group", action="store_true", help="with --crop: a team shot, no one-face rule")
    kind.add_argument("--stage", action="store_true", help="with --crop: a stage photo, plain centre crop")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None, base: Path = HERE) -> int:
    args = _parse_args(argv)
    paths = Paths(base)
    if args.crop:
        try:
            worker = _worker_path(_read_config_file(paths))
        except ConfigError:
            worker = DEFAULT_WORKER
        mode = "stage" if args.stage else "group" if args.group else "solo"
        return crop_command(Path(args.crop[0]), Path(args.crop[1]), mode, worker)
    log = _setup_logging(paths, console=sys.stderr.isatty() and not args.check)
    try:
        try:
            cfg = load_config(paths)
        except ConfigError as exc:
            print(f"photo helper: {exc}", file=sys.stderr)
            log.error(f"ERROR   {exc}")
            return 2
        if args.check:
            return check_command(cfg)
        _trim_launchd_logs(paths)
        lock = Lock(paths.lock)
        if not lock.acquire():
            log.info(f"busy    another run holds {paths.lock}; this one stops")
            return 0
        try:
            previous = signal.signal(signal.SIGTERM, _sigterm)
        except ValueError:      # not the main thread
            previous = None
        try:
            return run_pass(cfg, paths, log)
        finally:
            lock.release()
            if previous is not None:
                signal.signal(signal.SIGTERM, previous)
    finally:
        _close_logging(log)


if __name__ == "__main__":
    raise SystemExit(main())
