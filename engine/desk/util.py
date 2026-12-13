"""Small helpers shared by the core: time, ids, secrets hygiene."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable

UTC = timezone.utc


def utcnow() -> datetime:
    return datetime.now(UTC)


def iso(dt: datetime | None) -> str | None:
    """UTC ISO-8601 with milliseconds and a Z, the form the board parses with Date.parse."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    dt = dt.astimezone(UTC)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def parse_iso(value: Any) -> datetime | None:
    """ISO-8601 (with Z or an offset, or a bare date) to an aware UTC datetime; None when unreadable."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if not isinstance(value, str) or not value.strip():
        return None
    s = value.strip()
    if s.endswith("Z") or s.endswith("z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def epoch_minute(dt: datetime) -> int:
    return int(dt.timestamp() // 60)


def _last_sunday(year: int, month: int) -> date:
    d = date(year, month + 1, 1) - timedelta(days=1) if month < 12 else date(year, 12, 31)
    return d - timedelta(days=(d.weekday() + 1) % 7)


def london_now(now: datetime) -> datetime:
    """Europe/London wall time. Uses the system zone data, else the UK rule
    (BST from 01:00 UTC on the last Sunday of March to 01:00 UTC on the last Sunday of October)."""
    try:
        from zoneinfo import ZoneInfo
        return now.astimezone(ZoneInfo("Europe/London"))
    except Exception:  # no tz database in the image
        start = datetime.combine(_last_sunday(now.year, 3), datetime.min.time(), UTC) + timedelta(hours=1)
        end = datetime.combine(_last_sunday(now.year, 10), datetime.min.time(), UTC) + timedelta(hours=1)
        offset = timedelta(hours=1) if start <= now.astimezone(UTC) < end else timedelta(0)
        return now.astimezone(timezone(offset))


def london_day(now: datetime) -> str:
    return london_now(now).date().isoformat()


def same_secret(given: str | None, expected: str | None) -> bool:
    """Constant-time compare; an unset expected secret never matches."""
    if not expected or not given:
        return False
    return hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))


_KEYISH = re.compile(r"(?i)\b(api[_-]?key|key|token|secret|password|authorization|x-api-key)(\s*[=:]\s*|=)([^\s&\"',;]+)")


def scrub(text: Any, secrets: Iterable[str] = (), limit: int = 400) -> str:
    """A message safe to store or show: known secret values and key=... pairs masked, length capped."""
    s = str(text if text is not None else "")
    for secret in secrets:
        if secret and len(secret) >= 6:
            s = s.replace(secret, "***")
    s = _KEYISH.sub(lambda m: f"{m.group(1)}{m.group(2)}***", s)
    s = " ".join(s.split())
    return s if len(s) <= limit else s[: limit - 1] + "…"


def error_text(exc: BaseException, secrets: Iterable[str] = ()) -> str:
    if isinstance(exc, NotImplementedError):
        return scrub(f"not built yet: {exc}", secrets)
    msg = str(exc) or type(exc).__name__
    return scrub(f"{type(exc).__name__}: {msg}", secrets)


_SLUG = re.compile(r"[^a-z0-9_-]+")


def slug(value: str, limit: int = 60) -> str:
    """A Firestore- and GCS-safe id: lowercase [a-z0-9_-], plus a short hash when that changed it."""
    raw = str(value or "").strip().lower()
    s = _SLUG.sub("-", raw).strip("-")[:limit] or "x"
    if s != raw:
        s = f"{s}-{sha1(raw)[:8]}"
    return s


def safe_id(value: Any, limit: int = 64) -> str:
    """Keep [A-Za-z0-9_-] only (photo ids travel unencoded in board URLs)."""
    return re.sub(r"[^A-Za-z0-9_-]", "", str(value or ""))[:limit]


def sha1(value: str | bytes) -> str:
    data = value if isinstance(value, bytes) else str(value).encode("utf-8")
    return hashlib.sha1(data).hexdigest()


def first_line(text: str, limit: int = 140) -> str:
    for line in str(text or "").splitlines():
        line = line.strip()
        if line:
            return line if len(line) <= limit else line[: limit - 1] + "…"
    return ""


def to_int(value: Any, default: int) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def compact_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str)
