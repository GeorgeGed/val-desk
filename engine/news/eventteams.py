"""Teams for a card that names no one (photos lane, 14 Dec 2026).

Riot's own bracket and schedule posts ("Here is your #VCTAmericas Kickoff São Paulo bracket!", "The 2027 #VCT
Kickoff brackets for Americas, EMEA and Pacific are set!", "EMEA Kickoff starts 14 Jan") name no team, so
beta 1 gave them one arena photo. The rule now: the teams the card names, in the order it names them (a
matchup written in the text is its first two teams); if it names none, the region's best-known teams this
season, one region's top two or the top team of each of the first two regions it names. Two different team
photos; the arena stays the last resort. A bracket image is not read: matchups count only when written.

Best-known this season: an international trophy this season, then last season (news/moments.py; a Champions
title counts twice a Masters one), then the desk's own photo history of the last year (photo_uses: what George
posts about), then the roster's order.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .moments import _MOMENTS

REGIONS = ("americas", "emea", "pacific", "china")
REGION_LABEL = {"americas": "Americas", "emea": "EMEA", "pacific": "Pacific", "china": "China"}
_REGION_RX = {
    "americas": re.compile(r"americas", re.I),          # also #VCTAmericas
    "emea": re.compile(r"emea\b", re.I),                # also #VCTEMEA
    "pacific": re.compile(r"(?<!PCIFIC )pacific(?! esports)", re.I),
    "china": re.compile(r"\bchina\b|\bvct\s*cn\b|#vctcn\b", re.I),
}
# A card about an event: a bracket, a draw, a schedule, a format, the teams taking part (news/prompts.py).
EVENT_WORDS = re.compile(
    r"\b(brackets?|schedules?|kick-?off|kicks? off|stage\s*[12]|masters|champions|playoffs?|group stage|groups|"
    r"swiss|draw|seeding|seeds?|lcq|last chance|qualifiers?|starts?|begins?|format|venue|match-?ups?|"
    r"opening (?:day|matches|match)|teams? (?:taking part|set|confirmed|qualified|invited))\b", re.I)
USES_DAYS = 365
_ACCOUNTS = Path(__file__).resolve().parents[1] / "data" / "team_accounts.json"
_handles: dict[str, str] | None = None


def _team_handles() -> dict[str, str]:
    """@handle (lower case) -> team code, for the teams' own X accounts (data/team_accounts.json)."""
    global _handles
    if _handles is None:
        try:
            rows = json.loads(_ACCOUNTS.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            rows = []
        _handles = {str(r.get("handle") or "").lower(): str(r.get("team_code") or "")
                    for r in rows if isinstance(r, dict) and r.get("kind") == "team" and r.get("handle")}
    return _handles


def _key(team: dict[str, Any]) -> str:
    return str(team.get("code") or team.get("name") or "")


def _maps(idx: Any) -> tuple[dict[str, dict], dict[str, dict]]:
    """Lower-case name -> roster row, for teams (name, code, aliases) and people (handle, aliases). Built from
    the index's own lists, so a bare index (the desk's fallback when the roster fails) works too."""
    teams: dict[str, dict] = {}
    for t in (idx or {}).get("teams") or []:
        for n in [t.get("name"), t.get("code"), *(t.get("aliases") or [])]:
            if n:
                teams.setdefault(str(n).strip().lower(), t)
    people: dict[str, dict] = {}
    for p in (idx or {}).get("people") or []:
        for n in [p.get("handle"), *(p.get("aliases") or [])]:
            if n:
                people.setdefault(str(n).strip().lower(), p)
    return teams, people


def teams_in_text(text: Any, idx: Any) -> list[dict[str, Any]]:
    """Rostered teams the text names, in the order it names them: names and aliases (a one-word name only
    capitalised, so "a loud crowd" is not LOUD), codes as written (PRX, G2), and the teams' @accounts."""
    text = str(text or "")
    hits: dict[str, tuple[int, dict[str, Any]]] = {}

    def hit(team: dict[str, Any] | None, pos: int) -> None:
        if team and (_key(team) not in hits or pos < hits[_key(team)][0]):
            hits[_key(team)] = (pos, team)

    for t in (idx or {}).get("teams") or []:
        for n in [t.get("name"), *(t.get("aliases") or [])]:
            n = str(n or "").strip()
            if len(n) < 3:
                continue
            for m in re.finditer(r"(?<![\w#@])" + re.escape(n) + r"(?!\w)", text, re.I):
                if " " in n or m.group(0)[:1].isupper():
                    hit(t, m.start())
                    break
        code = str(t.get("code") or "")
        if len(code) >= 2:
            m = re.search(r"(?<![\w#@])" + re.escape(code) + r"(?!\w)", text)
            if m:
                hit(t, m.start())
    by_name, _ = _maps(idx)
    for m in re.finditer(r"@(\w{2,30})", text):
        code = _team_handles().get(m.group(1).lower())
        if code:
            hit(by_name.get(code.lower()), m.start())
    return [t for _, t in sorted(hits.values(), key=lambda x: x[0])]


def regions_in_text(text: Any) -> list[str]:
    """VCT regions the text names, in order."""
    text = str(text or "")
    found = [(m.start(), r) for r, rx in _REGION_RX.items() for m in [rx.search(text)] if m]
    return [r for _, r in sorted(found)]


def known_teams(region: str | None, idx: Any, uses: list[dict[str, Any]] | None, now: datetime) -> list[dict[str, Any]]:
    """A region's teams (every region's when None), best known this season first."""
    teams = [t for t in (idx or {}).get("teams") or [] if not region or t.get("region") == region]
    order = {_key(t): i for i, t in enumerate(teams)}
    by_team, by_person = _maps(idx)
    this: Counter[str] = Counter()
    last: Counter[str] = Counter()
    titles = set()
    for m in _MOMENTS:
        season = {now.year: this, now.year - 1: last}.get(int(m[3]))
        if season is None:
            continue
        for name in m[6]:
            t = by_team.get(str(name).lower())
            if t and (_key(t), m[2], m[3]) not in titles:      # one title, however many photos of it
                titles.add((_key(t), m[2], m[3]))
                season[_key(t)] += 2 if m[2] == "champions" else 1
            if t:
                break
    used: Counter[str] = Counter()
    cutoff = (now - timedelta(days=USES_DAYS)).isoformat()
    for u in uses or []:
        if str(u.get("used_at") or "") < cutoff[:19]:
            continue
        subject = str(u.get("subject") or "").strip().lower()
        t = by_team.get(subject)
        if not t:
            p = by_person.get(subject)
            t = by_team.get(str(p.get("team_code") or "").lower()) if p and p.get("team_code") else None
        if t:
            used[_key(t)] += 1
    return sorted(teams, key=lambda t: (-this[_key(t)], -last[_key(t)], -used[_key(t)], order[_key(t)]))


def team_subject(team: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "team", "name": str(team.get("name") or ""), "handle": None,
            "team_code": str(team.get("code") or "") or None, "flag": str(team.get("flag") or ""), "verified": True}


def plan(text: Any, idx: Any, uses: list[dict[str, Any]] | None, now: datetime) -> dict[str, Any] | None:
    """Two teams for a card with no subject of its own, with the reason; None when it is not about teams or
    an event (an agent or a patch keeps its moments or the arena)."""
    named = teams_in_text(text, idx)
    if named:
        teams = named[:2]
        why = "the teams the card names"
    else:
        if not EVENT_WORDS.search(str(text or "")):
            return None
        regions = regions_in_text(text)
        if len(regions) == 1:
            teams = known_teams(regions[0], idx, uses, now)[:2]
            why = f"the card names no team: the best-known {REGION_LABEL[regions[0]]} teams this season"
        elif regions:
            teams = [ts[0] for ts in (known_teams(r, idx, uses, now) for r in regions[:2]) if ts]
            why = ("the card names no team: the best-known " + " and ".join(REGION_LABEL[r] for r in regions[:2])
                   + " team this season")
        else:
            teams, seen = [], set()
            for t in known_teams(None, idx, uses, now):
                if t.get("region") not in seen:
                    seen.add(t.get("region"))
                    teams.append(t)
                if len(teams) == 2:
                    break
            why = "the card names no team or region: the best-known teams this season"
    if not teams:
        return None
    subjects = [team_subject(t) for t in teams]
    names = [s["name"] for s in subjects]
    return {"subjects": subjects, "primary": names[0], "second": names[1] if len(names) > 1 else "",
            "note": f"{why} ({', '.join(names)})"}
