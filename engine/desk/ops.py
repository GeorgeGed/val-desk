"""Bookkeeping rows: spend per London day, error rows, lanes, the tick record."""
from __future__ import annotations

import secrets as _secrets
import time
from datetime import datetime, timedelta
from typing import Any, Iterable

from .context import Desk
from .store import ERRORS, LANES, SPEND
from .util import iso, london_day

LANES_DOC = "all"


def new_id(prefix: str = "") -> str:
    return f"{prefix}{int(time.time() * 1000):013d}-{_secrets.token_hex(3)}"


# ── errors ────────────────────────────────────────────────────────────────────
def record_errors(desk: Desk, rows: Iterable[dict], now: datetime | None = None) -> int:
    """ErrorRow dicts ({source, error}) to the errors collection, scrubbed. Returns how many."""
    at = iso(now or desk.now())
    n = 0
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        source = desk.scrub(row.get("source") or "desk", 80)
        error = desk.scrub(row.get("error") or "", 400)
        if not error:
            continue
        try:
            desk.store.set(ERRORS, new_id(), {"source": source, "error": error, "at": at})
            n += 1
        except Exception:  # noqa: BLE001 - bookkeeping must never break the caller
            pass
    return n


def record_error(desk: Desk, source: str, exc_or_text: Any, now: datetime | None = None) -> str:
    text = desk.error_text(exc_or_text) if isinstance(exc_or_text, BaseException) else desk.scrub(exc_or_text)
    record_errors(desk, [{"source": source, "error": text}], now)
    return text


def recent_errors(desk: Desk, limit: int = 40) -> list[dict]:
    rows = desk.store.query(ERRORS, order_by="at", desc=True, limit=limit)
    return [{"source": str(r.get("source") or ""), "at": str(r.get("at") or ""), "error": str(r.get("error") or "")}
            for r in rows]


# ── spend ─────────────────────────────────────────────────────────────────────
def clean_spend(rows: Iterable[dict]) -> list[dict]:
    out = []
    for row in rows or []:
        try:
            usd = float(row.get("usd") or 0.0)
            n = int(row.get("n") or 0)
        except (TypeError, ValueError, AttributeError):
            continue
        purpose = str(row.get("purpose") or "other")[:40]
        if usd or n:
            out.append({"purpose": purpose, "usd": max(usd, 0.0), "n": max(n, 0)})
    return out


def add_spend(desk: Desk, rows: Iterable[dict], now: datetime | None = None) -> float:
    """Add SpendRow dicts to today's London-day total (in a transaction). Returns the new total."""
    rows = clean_spend(rows)
    if not rows:
        return spent_today(desk, now)
    day = london_day(now or desk.now())

    def fn(cur: dict | None) -> dict:
        doc = dict(cur or {"day": day, "usd": 0.0, "by": {}})
        by = dict(doc.get("by") or {})
        total = float(doc.get("usd") or 0.0)
        for r in rows:
            prev = by.get(r["purpose"]) or {"usd": 0.0, "n": 0}
            by[r["purpose"]] = {"usd": float(prev.get("usd") or 0.0) + r["usd"], "n": int(prev.get("n") or 0) + r["n"]}
            total += r["usd"]
        doc.update({"day": day, "usd": total, "by": by})
        return doc

    doc = desk.store.mutate(SPEND, day, fn) or {}
    return float(doc.get("usd") or 0.0)


def spent_today(desk: Desk, now: datetime | None = None) -> float:
    doc = desk.store.get(SPEND, london_day(now or desk.now())) or {}
    return float(doc.get("usd") or 0.0)


def spend_rows_today(desk: Desk, now: datetime | None = None) -> list[dict]:
    doc = desk.store.get(SPEND, london_day(now or desk.now())) or {}
    rows = [{"purpose": k, "usd": round(float(v.get("usd") or 0.0), 4), "n": int(v.get("n") or 0)}
            for k, v in (doc.get("by") or {}).items()]
    return sorted(rows, key=lambda r: -r["usd"])


class Meter:
    """Spend inside one tick: what was spent before it, plus what each call reports."""

    def __init__(self, desk: Desk, cap: float, now: datetime) -> None:
        self.desk = desk
        self.cap = float(cap)
        self.now = now
        self.spent = spent_today(desk, now)
        self._pending: list[dict] = []

    def add(self, rows: Iterable[dict]) -> None:
        rows = clean_spend(rows)
        self._pending.extend(rows)
        self.spent += sum(r["usd"] for r in rows)

    def over(self) -> bool:
        return self.spent >= self.cap

    def flush(self) -> None:
        if not self._pending:
            return
        rows, self._pending = self._pending, []
        try:
            self.spent = max(self.spent, add_spend(self.desk, rows, self.now))
        except Exception:  # noqa: BLE001 - keep the in-memory total; try again next flush
            self._pending = rows + self._pending


# ── lanes ─────────────────────────────────────────────────────────────────────
def set_lanes(desk: Desk, notes: dict[str, str], now: datetime | None = None) -> None:
    if not notes:
        return
    at = iso(now or desk.now())

    def fn(cur: dict | None) -> dict:
        rows = dict((cur or {}).get("rows") or {})
        for lane, note in notes.items():
            rows[lane] = {"lane": lane, "at": at, "note": desk.scrub(note, 200)}
        return {"rows": rows}

    try:
        desk.store.mutate(LANES, LANES_DOC, fn)
    except Exception:  # noqa: BLE001
        pass


def lanes(desk: Desk) -> list[dict]:
    rows = ((desk.store.get(LANES, LANES_DOC) or {}).get("rows") or {}).values()
    return sorted(({"lane": str(r.get("lane") or ""), "at": str(r.get("at") or ""), "note": str(r.get("note") or "")}
                   for r in rows), key=lambda r: r["lane"])


def key_lane_notes(desk: Desk) -> dict[str, str]:
    """A missing key turns its lane off and shows in health (one row per key, rewritten every tick)."""
    from .context import LANE_KEYS
    missing = desk.missing_keys()
    out = {}
    for name, label in LANE_KEYS.items():
        out[f"key_{name.lower()}"] = (f"Off: {name} is not set, so {label} is off." if name in missing
                                      else f"On: {label}.")
    return out


def days_ago(now: datetime, days: float) -> str:
    return iso(now - timedelta(days=days)) or ""
