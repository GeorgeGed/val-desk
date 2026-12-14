"""Liquipedia's match database, through the lp-relay on Cloud Run (europe-west1). OWNER: results lane.

The n8n desk's VAL 30 read results from Liquipedia and checked them against vlr.gg. The engine turns that
round: vlr.gg is the card's source (it is faster, and it has every map and every player's rating), and LPDB
checks each finished series when it can. A contradiction holds the card in "held" with both scores; silence
(no row yet, no key, a refusal, the hourly budget spent) never holds anything, and the draft and the lane note
say which it was. When both answer they agree, so which one is called the source changes nothing on the card.

Why the relay: Liquipedia refuses europe-west2 egress outright and limits every address to 60 LPDB calls an
hour, and mixing LPDB with wiki traffic on one address gets it blocked (Brain: liquipedia-limit-is-per-ip,
valbot-liquipedia-relay). The relay sits on its own address, caps itself at 48 an hour and buckets its cache
to 10 minutes. It checks the caller's Authorization header against a SHA-256 it holds; the key itself lives
in the n8n "Liquipedia" credential today, so the engine needs LP_RELAY_KEY (Secret Manager: lp-relay-key)
before any of this runs. Until then the lane says "Liquipedia: no relay key" and carries on with vlr.gg.

Budget: at most HOURLY_MAX calls an hour from the engine, counted in Firestore so every instance shares it,
one call per tick that finds a newly finished series, and none while nothing has finished.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from urllib.parse import quote

import requests

from .store import COUNTERS

RELAY_URL = "https://lp-relay-1073325624151.europe-west1.run.app"
HOURLY_MAX = 12
TIMEOUT_S = 25.0
LOOKBACK_MIN = 360
_NORM = re.compile(r"[^a-z0-9]")


def norm(s: Any) -> str:
    return _NORM.sub("", str(s or "").lower())


def lp_stamp(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def finished_path(now: datetime, since_min: int = LOOKBACK_MIN) -> str:
    """LPDB v3 /match for finished series that started inside the window. Booleans are stored as 1/0:
    [[finished::true]] matches nothing at all (VAL 30, 20 Sep 2026)."""
    frm = now - timedelta(minutes=since_min)
    cond = f"[[date::>{lp_stamp(frm)}]] AND [[date::<{lp_stamp(now)}]] AND [[finished::1]]"
    q = {"wiki": "valorant", "limit": "40", "order": "date DESC", "conditions": cond}
    return "/lpdb/match?" + "&".join(f"{k}={quote(v, safe='')}" for k, v in q.items())


def parse_matches(payload: Any) -> list[dict]:
    """matches.js parseMatches: one shape for every LPDB row."""
    rows = (payload or {}).get("result") if isinstance(payload, dict) else None
    out = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        opp = []
        for o in row.get("match2opponents") or []:
            try:
                score = int(float(o.get("score")))
            except (TypeError, ValueError):
                score = None
            opp.append({"name": str(o.get("name") or "").strip(), "template": str(o.get("template") or "").strip(),
                        "score": score})
        games = []
        for g in row.get("match2games") or []:
            try:
                scores = [int(float(s)) for s in (g.get("scores") or [])]
                winner = int(float(g.get("winner")))
            except (TypeError, ValueError):
                continue
            if g.get("map") and len(scores) == 2 and winner in (1, 2):
                games.append({"map": str(g["map"]).strip(), "scores": scores, "winner": winner})
        if len(opp) == 2 and all(o["name"] for o in opp):
            out.append({"id": str(row.get("match2id") or row.get("objectname") or ""), "date": str(row.get("date") or ""),
                        "tournament": str(row.get("tournament") or row.get("parent") or "").strip(),
                        "tier": str(row.get("liquipediatier") or ""), "bestOf": int(row.get("bestof") or 0),
                        "finished": row.get("finished") in (1, True, "1"), "teams": opp, "games": games})
    return out


def find(rows: list[dict], names_a: list[str], names_b: list[str]) -> tuple[dict | None, bool]:
    """(row, flipped): the LPDB row with these two teams, in either order."""
    a = {norm(n) for n in names_a if norm(n)}
    b = {norm(n) for n in names_b if norm(n)}
    for r in rows:
        t0 = {norm(r["teams"][0]["name"]), norm(r["teams"][0]["template"])} - {""}
        t1 = {norm(r["teams"][1]["name"]), norm(r["teams"][1]["template"])} - {""}
        if a & t0 and b & t1:
            return r, False
        if a & t1 and b & t0:
            return r, True
    return None, False


def compare(match: dict, row: dict | None, flipped: bool) -> dict:
    """{state: agree | disagree | silent, note}. Only a contradiction holds; silence ships."""
    if not row:
        return {"state": "silent", "note": "Liquipedia has no row for this series yet"}
    lp = [row["teams"][0]["score"], row["teams"][1]["score"]]
    if flipped:
        lp = lp[::-1]
    ours = list(match.get("series") or [])
    if None in lp or len(ours) != 2:
        return {"state": "silent", "note": "Liquipedia has no series score yet"}
    if lp != ours:
        return {"state": "disagree",
                "note": f"Liquipedia has the series {lp[0]}-{lp[1]}, vlr.gg has {ours[0]}-{ours[1]}"}
    by_map = {norm(g["map"]): g for g in row.get("games") or []}
    for m in match.get("maps") or []:
        g = by_map.get(norm(m.get("map")))
        if not g or None in (m.get("scores") or [None]):
            continue
        theirs = g["scores"][::-1] if flipped else g["scores"]
        if list(theirs) != list(m["scores"]):
            return {"state": "disagree", "note": f"Liquipedia has {g['map']} {theirs[0]}-{theirs[1]}, "
                                                 f"vlr.gg has {m['scores'][0]}-{m['scores'][1]}"}
    return {"state": "agree", "note": f"Liquipedia agrees: series {ours[0]}-{ours[1]}"}


class Client:
    """One relay caller with a shared hourly budget. get() is injectable for tests."""

    def __init__(self, desk: Any, *, key: str, url: str = "", get: Callable[..., Any] | None = None,
                 hourly_max: int = HOURLY_MAX) -> None:
        self.desk = desk
        self.key = key
        self.url = (url or RELAY_URL).rstrip("/")
        self._injected = get is not None
        self._get = get or requests.get
        self.hourly_max = hourly_max
        self.calls = 0
        self.refused = ""

    def available(self) -> tuple[bool, str]:
        if not self.key:
            return False, "Liquipedia: no relay key (LP_RELAY_KEY), so results run on vlr.gg alone"
        if self.refused:
            return False, self.refused
        return True, ""

    def _spend(self, now: datetime) -> bool:
        doc_id = "lp-" + now.astimezone(timezone.utc).strftime("%Y%m%d%H")
        ok = {"yes": False}

        def fn(cur: dict | None) -> dict:
            n = int((cur or {}).get("n") or 0)
            if n >= self.hourly_max:
                return cur or {"n": n}
            ok["yes"] = True
            return {"n": n + 1, "at": now.isoformat()}

        self.desk.store.mutate(COUNTERS, doc_id, fn)
        return ok["yes"]

    def finished(self, now: datetime, since_min: int = LOOKBACK_MIN) -> tuple[list[dict] | None, str]:
        """(rows, note). rows None means "no answer" (no key, budget, refusal), never "no matches"."""
        ok, why = self.available()
        if not ok:
            return None, why
        from .vlr import offline
        if not self._injected and offline():
            return None, "Liquipedia: offline in tests"
        if not self._spend(now):
            return None, f"Liquipedia: the engine's {self.hourly_max} calls this hour are spent"
        self.calls += 1
        try:
            r = self._get(self.url + finished_path(now, since_min),
                          headers={"Authorization": f"Apikey {self.key}", "Accept-Encoding": "gzip",
                                   "User-Agent": "PolymarketVAL-desk/1.0 (val-desk engine)"},
                          timeout=TIMEOUT_S)
        except requests.RequestException as exc:
            return None, f"Liquipedia relay: {type(exc).__name__}"
        status = int(getattr(r, "status_code", 0) or 0)
        if status in (401, 403):
            self.refused = f"Liquipedia refused the key (HTTP {status}); results run on vlr.gg alone"
            return None, self.refused
        if status == 429:
            return None, "Liquipedia relay: over budget (429), trying again next hour"
        if status != 200:
            return None, f"Liquipedia relay: HTTP {status}"
        try:
            payload = r.json()
        except ValueError:
            return None, "Liquipedia relay: not JSON"
        if isinstance(payload, dict) and payload.get("error"):
            return None, f"Liquipedia: {str(payload.get('error'))[:120]}"
        return parse_matches(payload), ""
