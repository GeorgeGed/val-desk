"""vlr.gg logo cards for the teams Liquipedia has none for (photos9, coordinator 19 Dec 2026).

LEONES, Kryon Esports and MeatZn have no page on Liquipedia's VALORANT wiki, so their result cards kept an arena.
Once Liquipedia has said no (desk/lplogos.py remembers why), the team's own vlr.gg page gives its current logo, made
into the same card (lplogos.render: the mark centred on the ground it reads on, 1000x1400).

  which team   only the vlr.gg team id the results lane stored for it (results/<match id>: teams[].vlrId): the
               card's own match first, else the recent matches the results lane polled. The card's name must be the
               stored team's own (vlr.gg's name, its list name, or the results lane's name for it), never a search:
               Liquipedia's "LEO" is a Swedish org, not LEONES. A name two stored teams share is left alone.
  which logo   the team page's header logo (vlr.gg/team/<id>), the one the team uses now, from vlr.gg's own image
               host. vlr.gg's placeholder (a team with no logo) is no logo.
  how often    once per team: the card goes to the bucket (logo/vlr-<slug>-<v>-{full,thumb}.jpg) and its row to
               cache/lplogos beside the Liquipedia cards (src "vlr"), so desk/logos.py hands out its "LP-<SLUG>"
               code like theirs. Its page is looked at again after lplogos.KEEP_DAYS (a new logo replaces the card;
               a Liquipedia page found meanwhile replaces it too). A team with no stored id, no logo or no team page
               (vlr.gg's 404) is remembered lplogos.MISS_DAYS. Any other failed request remembers nothing.
  how politely the results lane's way (desk/vlr.py): its User-Agent, vlr.GAP_S between requests and before the first
               (the lane may just have asked), a page and an image for at most FETCH_TEAMS teams a tick.
  Liquipedia out  a team Liquipedia gave no answer for this tick (paused after a refusal, refused, failed: photos11,
               19 Dec 2026, when one 429 left #498 and #499 on arenas) is asked here too, vlr.gg being another host.
               Its row says so (lpPending), so Liquipedia is asked again when it answers, and its answer wins.
"""
from __future__ import annotations

import hashlib
import re
import time
from datetime import timedelta
from typing import Any, Callable

import requests

from . import lplogos, vlr
from .context import Desk
from .store import CACHE
from .util import iso

FETCH_TEAMS = 2                  # teams one photo lane (one tick) asks vlr.gg about: a page and an image each
IDS_DAYS = 30                    # the stored results looked through for a team's id
IDS_LIMIT = 600
MAX_BYTES = 4_000_000
_ID = re.compile(r"^\d{1,9}$")
_HEADER = re.compile(r'<div class="[^"]*\bteam-header-logo\b[^"]*">(.{0,800}?)</div>', re.S)
_IMG = re.compile(r'<img\s[^>]*?src="([^"]+)"')
_NAME = re.compile(r'<div class="team-header-name">\s*<h1[^>]*>(.*?)</h1>', re.S)
_HOSTED = re.compile(r"^https://owcdn\.net/img/[\w.-]+\.(?:png|jpe?g|webp|gif)$", re.I)   # vlr.gg's uploads


def team_url(team_id: Any) -> str:
    return f"{vlr.BASE}/team/{team_id}"


class Client:
    """vlr.gg the results lane's way: its User-Agent, GAP_S apart and GAP_S before the first request, under a call
    budget. Never raises for HTTP trouble: None, and the reason lands in .errors."""

    def __init__(self, budget: int = 2 * FETCH_TEAMS, *, get: Callable[..., Any] | None = None,
                 sleep: Callable[[float], None] = time.sleep, gap_s: float = vlr.GAP_S,
                 timeout: float = vlr.TIMEOUT_S) -> None:
        self.left = max(0, int(budget))
        self.calls = 0
        self.errors: list[str] = []
        self._injected = get is not None
        self._get = get or requests.get
        self._sleep = sleep
        self.gap_s = gap_s
        self.timeout = timeout
        self._last: float | None = None
        self.status = 0                  # the last answer's HTTP status (0: none)

    def _fetch(self, url: str, accept: str) -> Any:
        self.status = 0
        if self.left <= 0 or (not self._injected and vlr.offline()):
            return None
        wait = self.gap_s if self._last is None else self.gap_s - (time.monotonic() - self._last)
        if wait > 0:
            self._sleep(wait)
        self.left -= 1
        self.calls += 1
        try:
            r = self._get(url, headers={"User-Agent": vlr.UA, "Accept": accept}, timeout=self.timeout)
            status = self.status = int(getattr(r, "status_code", 0) or 0)
        except requests.RequestException as exc:
            self.errors.append(f"{url}: {type(exc).__name__}")
            return None
        finally:
            self._last = time.monotonic()
        if status != 200:
            self.errors.append(f"{url}: HTTP {status}")
            return None
        return r

    def page(self, path: str) -> str | None:
        r = self._fetch(vlr.BASE + path, "text/html")
        if r is None:
            return None
        body = str(getattr(r, "text", "") or "")
        if "<html" not in body[:2000].lower():
            self.errors.append(f"{path}: not a page")
            return None
        return body

    def image(self, url: str) -> bytes | None:
        r = self._fetch(url, "image/*")
        if r is None:
            return None
        data = bytes(getattr(r, "content", b"") or b"")
        kind = str((getattr(r, "headers", None) or {}).get("Content-Type") or "")
        if not data or len(data) > MAX_BYTES or (kind and not kind.lower().startswith("image/")):
            self.errors.append(f"{url}: not an image")
            return None
        return data


# ── which team ────────────────────────────────────────────────────────────────
def team_ids(desk: Desk, names: list[str], idx: Any = None, match: Any = "") -> tuple[dict[str, str], dict[str, str]]:
    """({name: vlr.gg team id}, {name: why none}) for the names, from the teams the results lane stored: the card's
    own match (results/<match>) first, then the matches it polled in the last IDS_DAYS. A name counts when it is the
    stored team's vlr.gg name, its list name or the results lane's name for it (the roster's); never a search."""
    from . import results as results_lane  # noqa: PLC0415 - results reads the photo lanes

    def keys_of(team: dict) -> set[str]:
        out = {lplogos.slug(team.get("name")), lplogos.slug(team.get("listName"))}
        try:
            out.add(lplogos.slug(results_lane.team_name(str(team.get("name") or ""), idx)) if idx is not None else "")
        except Exception:  # noqa: BLE001 - vlr.gg's own names still count
            pass
        return {k for k in out if len(k) >= 2}

    want = {lplogos.slug(n): n for n in names if len(lplogos.slug(n)) >= 2}
    groups: list[list[dict]] = []
    if match:
        own = desk.store.get(results_lane.RESULTS, str(match))
        if isinstance(own, dict):
            groups.append([own])
    since = iso(desk.now() - timedelta(days=IDS_DAYS))
    groups.append(desk.store.query(results_lane.RESULTS, [("polledAt", ">=", since)], order_by="polledAt",
                                   desc=True, limit=IDS_LIMIT, fields=("teams", "polledAt")))
    ids: dict[str, str] = {}
    why: dict[str, str] = {}
    for group in groups:
        seen: dict[str, set[str]] = {}
        for doc in group:
            for team in doc.get("teams") or []:
                tid = str((team or {}).get("vlrId") or "") if isinstance(team, dict) else ""
                if _ID.match(tid):
                    for k in keys_of(team) & set(want):
                        seen.setdefault(k, set()).add(tid)
        for k, found in seen.items():
            n = want[k]
            if n in ids:
                continue
            if len(found) == 1:
                ids[n] = next(iter(found))
                why.pop(n, None)
            else:
                why[n] = "two vlr.gg teams in the stored results share the name"
    for n in want.values():
        if n not in ids:
            why.setdefault(n, "no vlr.gg team id in the results lane's stored matches")
    return ids, why


def parse_team(body: str) -> tuple[str, str]:
    """(logo URL, the page's team name) from a vlr.gg team page; ("", name) when its header shows no logo of its own
    (vlr.gg's placeholder, or an image off its own host)."""
    name_m = _NAME.search(body or "")
    name = vlr.text(name_m.group(1)) if name_m else ""
    head = _HEADER.search(body or "")
    img = _IMG.search(head.group(1)) if head else None
    src = vlr.text(img.group(1)) if img else ""
    if src.startswith("//"):
        src = "https:" + src
    return (src if _HOSTED.match(src) else ""), name


# ── which teams, and the bank ─────────────────────────────────────────────────
def missing(desk: Desk, names: list[str], idx: Any = None, waiting: dict[str, str] | None = None) -> list[str]:
    """The names Liquipedia has said no to (their lplogos row says why) or gave no answer for (`waiting`, {slug: why}
    for this tick; lpPending on a row from an earlier one) with no fresh vlr.gg answer, and the vlr.gg cards due
    another look, one per team, in order. A team Liquipedia was not asked about yet, while it answers, waits for it."""
    from . import logos  # noqa: PLC0415 - logos reads lplogos

    rows, now, out, seen, waiting = lplogos.bank(desk), desk.now(), [], set(), waiting or {}
    for n in names:
        s = lplogos.slug(n)
        if len(s) < 2 or s in seen:
            continue
        seen.add(s)
        try:
            if logos.code_of(n, idx):
                continue                                    # George's pack has its card
        except Exception:  # noqa: BLE001
            continue
        row = rows.get(s)
        if not isinstance(row, dict):
            if s in waiting:
                out.append(n)                               # Liquipedia is out: vlr.gg first
            continue
        if row.get("same") or row.get("pack"):
            continue
        age = lplogos._age_days(row.get("vlrAt"), now)
        if row.get("full"):
            if row.get("src") == "vlr" and age >= lplogos.KEEP_DAYS:
                out.append(n)                               # the team may have a new logo
        elif (row.get("none") or row.get("lpPending") or s in waiting) and age >= lplogos.MISS_DAYS:
            out.append(n)
    return out


def _note(desk: Desk, name: str, pending: dict | None = None, **fields: Any) -> None:
    """vlr.gg's answer on the team's row, the rest of the row kept (Liquipedia's reason, a card it has). A team
    Liquipedia gave no answer for (`pending`: {"lpPending": why}) gets a row for it."""
    s, now = lplogos.slug(name), iso(desk.now())

    def fn(cur: dict | None) -> dict | None:
        doc = dict(cur or {})
        if not isinstance(doc.get(s), dict):
            if not pending:
                return None
            doc[s] = {"team": name}
        doc[s] = {**doc[s], **(pending or {}), **fields, "vlrAt": now}
        return doc
    try:
        desk.store.mutate(CACHE, lplogos.LP_DOC, fn)
    except Exception:  # noqa: BLE001 - asked again next time
        pass


def ensure(desk: Desk, names: list[str], client: Client | None = None, idx: Any = None, match: Any = "",
           limit: int = FETCH_TEAMS, waiting: dict[str, str] | None = None) -> list[str]:
    """Bank vlr.gg logo cards for up to `limit` of the named teams Liquipedia has none for, or gave no answer for
    (`waiting`, {slug: why}): the codes made (or kept). `match` is the card's vlr.gg match id when it is a result.
    Never raises: trouble lands in the client's errors."""
    client = client if client is not None else Client()
    try:
        want = missing(desk, names, idx, waiting)[:max(0, int(limit))]
        if not want:
            return []
        ids, why = team_ids(desk, want, idx, match)
    except Exception as exc:  # noqa: BLE001 - the arena still stands
        client.errors.append(f"vlr.gg logos: {type(exc).__name__}: {str(exc)[:120]}")
        return []
    made: list[str] = []
    for n in want:
        try:
            code = _one(desk, n, ids.get(n, ""), why.get(n, ""), client, (waiting or {}).get(lplogos.slug(n), ""))
        except Exception as exc:  # noqa: BLE001 - one team's trouble is not the next one's
            client.errors.append(f"vlr.gg logo for {n}: {type(exc).__name__}: {str(exc)[:120]}")
            code = None
        if code:
            made.append(code)
    return made


def _one(desk: Desk, n: str, tid: str, why: str, client: Client, waiting: str = "") -> str | None:
    s = lplogos.slug(n)
    rows = lplogos.bank(desk)
    row = rows.get(s) if isinstance(rows.get(s), dict) else {}
    # Liquipedia has not answered for this team (`waiting` says why, or the row already does): the row says so, and
    # lplogos.missing asks Liquipedia again, whose own answer replaces the card or confirms it.
    said = bool(row.get("none") or row.get("lp") or row.get("checked"))
    pend = {} if said else {"lpPending": str(row.get("lpPending") or waiting or "Liquipedia has not answered")}
    if not tid and row.get("src") == "vlr" and _ID.match(str(row.get("vlrId") or "")):
        tid = str(row["vlrId"])                         # its card's own id: the team's, however long since it played
    if not tid:
        _note(desk, n, pend, vlr=why or "no vlr.gg team id")
        return None
    twin = next((k for k, r in rows.items() if k != s and isinstance(r, dict) and r.get("src") == "vlr"
                 and str(r.get("vlrId") or "") == tid and r.get("full")), "")
    if twin and not row.get("full"):                    # one card a team, whatever name the card uses
        lplogos._remember(desk, n, row={"src": "vlr", "vlrId": tid, "page": team_url(tid), "same": twin,
                                        "vlrAt": iso(desk.now()), **pend})
        return lplogos.code_for_slug(twin)
    body = client.page(f"/team/{tid}")
    if body is None:
        if client.status == 404:                        # vlr.gg has no such team page: an answer, not a failure
            _note(desk, n, pend, vlr="no vlr.gg team page", vlrId=tid)
        return None                                     # anything else: nothing remembered, asked again next time
    logo, page_name = parse_team(body)
    if not logo:
        _note(desk, n, pend, vlr="no logo of its own on its vlr.gg page", vlrId=tid)
        return None
    if row.get("full") and row.get("src") == "vlr" and str(row.get("url") or "") == logo:
        _note(desk, n, vlrName=page_name)               # the same logo: the card stands
        return lplogos.code_for_slug(s)
    raw = client.image(logo)
    if raw is None:
        return None
    try:
        full, thumb, ground = lplogos.render(raw, "")
    except Exception:  # noqa: BLE001 - a file PIL cannot read is no logo
        _note(desk, n, vlr="the logo file would not open", vlrId=tid)
        return None
    v = hashlib.sha1(full).hexdigest()[:10]
    k = {kind: f"logo/vlr-{s}-{v}-{kind}.jpg" for kind in ("full", "thumb")}
    desk.images.put(k["full"], full, "image/jpeg")
    desk.images.put(k["thumb"], thumb, "image/jpeg")
    lplogos._remember(desk, n, row={"src": "vlr", "vlrId": tid, "vlrName": page_name, "page": team_url(tid),
                                    "file": logo.rsplit("/", 1)[-1], "url": logo, "variant": "",
                                    "ground": list(ground), "v": v, "vlrAt": iso(desk.now()),
                                    "lp": str(row.get("none") or row.get("lp") or ""), **pend, **k})
    return lplogos.code_for_slug(s)
