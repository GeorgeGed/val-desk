"""Small shared helpers for the news port (dates, HTTP error text)."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

UTC = timezone.utc


def aware(dt: datetime) -> datetime:
    """A naive datetime is taken as UTC."""
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


def iso(dt: datetime) -> str:
    """JS Date.toISOString(): 2026-09-13T14:26:46.000Z."""
    d = aware(dt).astimezone(UTC)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?)?(Z|[+-]\d{2}:?\d{2})?$", re.I)


def parse_when(value: Any) -> datetime | None:
    """ISO 8601, X's "Thu Sep 10 12:13:03 +0000 2026", or RFC 822. None when unreadable."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return aware(value)
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value), UTC)
    s = str(value).strip()
    if _ISO.match(s):
        t = s.replace(" ", "T", 1)
        if t.endswith(("Z", "z")):
            t = t[:-1] + "+00:00"
        m = re.search(r"([+-]\d{2})(\d{2})$", t)
        if m and ":" not in t[-6:]:
            t = t[: m.start()] + m.group(1) + ":" + m.group(2)
        frac = re.search(r"\.(\d+)", t)
        if frac and len(frac.group(1)) > 6:
            t = t.replace(frac.group(0), "." + frac.group(1)[:6])
        try:
            return aware(datetime.fromisoformat(t))
        except ValueError:
            return None
    try:
        return aware(datetime.strptime(s, "%a %b %d %H:%M:%S %z %Y"))
    except ValueError:
        pass
    from .rss import parse_feed_date  # RFC 822 with zone names

    return parse_feed_date(s)


def scrub(text: str, *secrets: str) -> str:
    """Error text with every secret removed and trimmed for a board row."""
    out = str(text or "")
    for s in secrets:
        if s:
            out = out.replace(s, "***")
    out = re.sub(r"\s+", " ", out).strip()
    return out[:300]


def js_round(x: float) -> int:
    """Math.round: halves go up."""
    import math

    return int(math.floor(x + 0.5))
