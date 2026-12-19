"""Confirmed Liquipedia transfers move the roster rows they name (19 Dec 2026). OWNER: intake lane.

roster_people.json is baked into the image, and until now only a hand-run roster check changed it (roster2 on
14 Dec). The transfers lane read Liquipedia's portal every 30 minutes and made news of each move, but nothing
moved the person: Sharks left XLG on 18 Dec (#514) and the roster still had him active there, with NoMan (left
16 Dec) beside him and steady still "staff" a day after he became head coach. Now each portal sweep hands its
rows here, the desk keeps them (cursors/roster) and lays them over the bundled rows wherever it reads the roster
(desk/context.py Desk.people), so the sweep that reads a move is the one that moves the row.

    from_page(rows, teams=, people=) -> {"moves": [move], "window": oldest date on the page}
    reconcile(stored, fresh, window) -> [move]       what cursors/roster keeps
    apply(people, teams, moves) -> (rows, changes)  the bundled rows with every move applied, oldest first

A move is the portal's own row, one per player: date, handle, Liquipedia page, nationality, old team and role, new
team and role, the post it cites. What it does to a row:
  - onto a roster team (from anywhere, or a new role on the same team: now head coach, benched, back from
    inactive): team_code, role (the portal's staff role, "sub", "stand-in", else "player"), squad_status
    ("inactive" when the new role says so, else "active") and joined = the move's date, as Liquipedia's own team
    page starts a new entry with its own join date (WsLeo: back from inactive on 25 Nov 2026);
  - to a team off the roster, or to none: team_code and squad_status null, no joined. roster2's rule: the photos
    lane picks a team's people by team_code alone, so a leaver left on the team would front its cards.
Which rows: the one whose liquipedia_page is the portal player's page (its duplicate rows with the same handle on
the same team move with it, as roster2 moved Akame/akame together); without a page match, the rows with that
handle that sit on the old team, the new team or none. A namesake on a third team is never moved: the move is
held and the change list says so. A person the roster lacks gets a row when the move puts them on a roster team,
flag = Liquipedia's nationality as on roster2's rows. A row whose joined date is after the move keeps what it has:
the bundle knows a newer join. Streamer and other content roles are no squad move (the news lane skips them too).
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from .lpphotos import flag_of
from .roster import build_roster_index, find_team

MAX_MOVES = 400            # newest kept in cursors/roster: months of moves; a roster check folds older ones in
SKIP_ROLES = re.compile(r"streamer|content|creator|caster|host|translator|ambassador|influencer|photographer", re.I)
_STAFF = re.compile(r"coach|manager|analyst", re.I)
_INACTIVE = re.compile(r"\binactive\b", re.I)


def norm(s: Any) -> str:
    return " ".join(str(s or "").lower().split())


def page_key(s: Any) -> str:
    """A Liquipedia page title as MediaWiki compares them: underscores are spaces, the first letter's case is free."""
    t = " ".join(str(s or "").replace("_", " ").split())
    return t[:1].upper() + t[1:]


def move_key(mv: dict[str, Any]) -> str:
    ident = "|".join([mv.get("date") or "", norm(mv.get("person")), norm(mv.get("from")), norm(mv.get("to")),
                      norm(mv.get("from_role")), norm(mv.get("to_role"))])
    return "m" + hashlib.sha1(ident.encode("utf-8")).hexdigest()[:16]


def _teams_index(teams: list[dict[str, Any]]) -> dict[str, Any]:
    return build_roster_index([], teams)


def _team(name: Any, tidx: dict[str, Any]) -> dict[str, Any] | None:
    return find_team(name, tidx) if str(name or "").strip() else None


def _code(team: dict[str, Any] | None) -> str:
    return str((team or {}).get("code") or "").upper()


def from_page(rows: list[dict[str, Any]], *, teams: list[dict[str, Any]],
              people: list[dict[str, Any]]) -> dict[str, Any]:
    """Every portal row that touches the roster (a roster team on either side, or a person the roster knows by
    handle or page), one move per player, and the page's window: its oldest date."""
    tidx = _teams_index(teams)
    handles = {norm(p.get("handle")) for p in people or [] if p.get("handle")}
    pages = {page_key(p.get("liquipedia_page")) for p in people or [] if p.get("liquipedia_page")}
    out: list[dict[str, Any]] = []
    for r in rows or []:
        roles = [x for x in (r.get("to_role"), r.get("from_role")) if x]
        if any(SKIP_ROLES.search(x) for x in roles):
            continue
        on_roster = bool(_team(r.get("from"), tidx) or _team(r.get("to"), tidx))
        refs = r.get("refs") or []
        for i, p in enumerate(r.get("players") or []):
            name = str(p.get("name") or "").strip()
            page = str(p.get("page") or "").strip()
            if not name or not (on_roster or norm(name) in handles or (page and page_key(page) in pages)):
                continue
            mv = {"date": r.get("date") or "", "person": name, "page": page, "country": p.get("country") or "",
                  "from": r.get("from") or "", "from_role": r.get("from_role") or "", "to": r.get("to") or "",
                  "to_role": r.get("to_role") or "", "ref": refs[min(i, len(refs) - 1)] if refs else ""}
            mv["key"] = move_key(mv)
            out.append(mv)
    return {"moves": out, "window": min((str(r.get("date") or "") for r in rows or [] if r.get("date")), default="")}


def _order(mv: dict[str, Any]) -> tuple[str, int]:
    return (str(mv.get("date") or ""), -int(mv.get("pos") or 0))


def reconcile(stored: list[dict[str, Any]], fresh: list[dict[str, Any]], window: str,
              limit: int = MAX_MOVES) -> list[dict[str, Any]]:
    """The moves to keep: this page's, plus stored ones from before the page's window (they scrolled off it). A
    stored move dated inside the window that the page no longer shows was corrected or removed on Liquipedia, so it
    goes. The page's oldest day may be cut short, so moves on that day stay. Oldest first, at most `limit`. With no
    window (no page) the stored moves stay as they are."""
    if not window:
        return sorted(stored or [], key=_order)
    page = [{**mv, "pos": pos} for pos, mv in enumerate(fresh or [])]   # the portal lists the newest first
    keys = {mv["key"] for mv in page}
    kept = [mv for mv in stored or [] if mv.get("key") not in keys and str(mv.get("date") or "") <= window]
    out = sorted(kept + page, key=_order)
    return out[-limit:] if limit else out


def version(moves: list[dict[str, Any]]) -> str:
    """Changes whenever the stored moves do ("" for none)."""
    if not moves:
        return ""
    ident = "|".join(f"{m.get('key') or ''}:{page_key(m.get('page'))}" for m in moves)
    return hashlib.sha1(ident.encode("utf-8")).hexdigest()[:16]


def new_role(text: str, current: str = "") -> str:
    """The roster role a portal role reads as: its staff role ("assistant coach"), "sub", "stand-in", else a
    player. "Inactive" alone keeps the role the row has."""
    t = norm(_INACTIVE.sub(" ", text or ""))
    if _STAFF.search(t):
        return t
    if "substitute" in t:
        return "sub"
    if re.search(r"stand-?in", t):
        return "stand-in"
    if not t and _INACTIVE.search(text or "") and current:
        return current
    return "player"


def _team_of(row: dict[str, Any]) -> str:
    return str(row.get("team_code") or "").upper()


def _rows_for(mv: dict[str, Any], rows: list[dict[str, Any]], codes: set[str]) -> list[int] | None:
    """The positions of the roster rows this move is about ([] for none, None when only a namesake on a third team
    has the handle and no Liquipedia page tells them apart)."""
    page = page_key(mv.get("page"))
    handle = norm(mv.get("person"))
    same = [i for i, r in enumerate(rows) if norm(r.get("handle")) == handle]
    if page:
        hit = [i for i, r in enumerate(rows) if page_key(r.get("liquipedia_page")) == page]
        if hit:
            teams = {_team_of(rows[i]) for i in hit}
            return hit + [i for i in same if i not in hit and not rows[i].get("liquipedia_page")
                          and _team_of(rows[i]) in teams]
        same = [i for i in same if not rows[i].get("liquipedia_page")]   # a row with another page is someone else
    if not same:
        return []
    on = [i for i in same if _team_of(rows[i]) in codes]
    if on:
        return on
    free = [i for i in same if not _team_of(rows[i])]
    return free or None


def _status(row: dict[str, Any]) -> str | None:
    """A row's squad status as its readers take it: no status on a team is an active one (news/birthdays.py)."""
    if not _team_of(row):
        return None
    return str(row.get("squad_status") or "active").strip().lower()


def _state(row: dict[str, Any]) -> tuple[Any, ...]:
    return (_team_of(row), str(row.get("role") or ""), _status(row), str(row.get("joined") or "")[:10] or None)


def _describe(handle: str, mv: dict[str, Any], before: dict[str, Any], after: dict[str, Any]) -> str:
    day = str(mv.get("date") or "")
    if not _team_of(after):
        return f"{handle} left {mv.get('from') or _team_of(before) or 'their team'} ({day})"
    team = mv.get("to") or _team_of(after)
    if _team_of(before) != _team_of(after):
        role = str(after.get("role") or "")
        return f"{handle} joined {team}" + (f" as {role}" if role and role != "player" else "") + f" ({day})"
    bits = []
    if str(before.get("role") or "") != str(after.get("role") or ""):
        bits.append(f"now {after.get('role')}")
    if _status(before) != _status(after):
        bits.append("inactive" if _status(after) == "inactive" else "back on the active roster")
    return f"{handle} at {team}: " + (", ".join(bits) or "join date") + f" ({day})"


def apply(people: list[dict[str, Any]], teams: list[dict[str, Any]],
          moves: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The roster rows with every move applied, oldest first (new dicts for the rows that change; the bundle's
    list and rows are left as they are), and one change per row a move changed: {handle, text, key, held}. A move
    held for a namesake is a change with held=True and no row touched."""
    tidx = _teams_index(teams)
    rows = list(people or [])
    changes: list[dict[str, Any]] = []
    for mv in sorted(moves or [], key=_order):
        day = str(mv.get("date") or "")
        src, dst = _team(mv.get("from"), tidx), _team(mv.get("to"), tidx)
        codes = {c for c in (_code(src), _code(dst)) if c}
        found = _rows_for(mv, rows, codes)
        if found is None:
            changes.append({"handle": mv.get("person"), "key": mv.get("key"), "held": True,
                            "text": f"{mv.get('person')}: held, the roster has a namesake on another team ({day})"})
            continue
        if not found:
            if not dst:
                continue                         # a stranger leaving a team off the roster: nothing to keep
            flag = flag_of(mv.get("country") or "")
            row = {"handle": mv.get("person"), "team_code": _code(dst), "role": new_role(mv.get("to_role") or ""),
                   "flag": flag or None, "flag_verified": bool(flag), "aliases": [], "real_name": None,
                   "twitter": None, "liquipedia_page": page_key(mv.get("page")) or None,
                   "squad_status": "inactive" if _INACTIVE.search(mv.get("to_role") or "") else "active",
                   "birthdate": None, "joined": day}
            rows.append(row)
            changes.append({"handle": row["handle"], "key": mv.get("key"), "held": False,
                            "text": _describe(row["handle"], mv, {}, row)})
            continue
        for i in found:
            old = rows[i]
            if str(old.get("joined") or "")[:10] > day:
                continue                         # the bundle knows a later join
            new = dict(old)
            if dst:
                new.update(team_code=_code(dst), role=new_role(mv.get("to_role") or "", str(old.get("role") or "")),
                           squad_status="inactive" if _INACTIVE.search(mv.get("to_role") or "") else "active",
                           joined=day)
            else:
                new["team_code"] = None              # the bundle's teamless rows say null, as roster2 left them
                new["squad_status"] = None
                new.pop("joined", None)
            if _state(new) == _state(old):
                continue
            rows[i] = new
            changes.append({"handle": new.get("handle"), "key": mv.get("key"), "held": False,
                            "text": _describe(str(new.get("handle") or ""), mv, old, new)})
    return rows, changes
