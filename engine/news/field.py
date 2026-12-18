"""The 2027 VCT Kickoff field: George's 18 Dec logo pack, data/kickoff_field_2027.json. OWNER: intake.

ROUND3 contract 7: the 55 teams of the pack (32 partners, 11 qualified, 12 still in contention) count as famous
lineups this off-season. Two rules read it:
  - desk/results.covered: a Kickoff qualifier or LCQ series with a team from the field gets a results card;
  - news/triage: an aggregator's series result in a Kickoff qualifier or LCQ is news, not match chatter, until
    the qualifiers end (`qualifiers_until`, the first Kickoff's start).
File name = team name; `aliases` are the vlr.gg and roster spellings the file name alone would miss.
"""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

FIELD_FILE = Path(__file__).resolve().parent.parent / "data" / "kickoff_field_2027.json"
GROUPS = ("partner", "qualified", "contention")
_SUFFIX = re.compile(r"(?:esports?|gaming|gg)$")


def team_key(name: Any) -> str:
    """'Leviatán Esports' -> 'leviatanesports': accents, case, spaces and punctuation gone."""
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s)


def keys_of(name: Any) -> set[str]:
    """The name's key, and the key without a trailing Esports/Gaming/GG ('LEVIATÁN' = 'Leviatán Esports')."""
    k = team_key(name)
    return {x for x in (k, _SUFFIX.sub("", k)) if x}


@lru_cache(maxsize=4)
def load(path: str = str(FIELD_FILE)) -> dict[str, Any]:
    """{year, qualifiers_until, teams, keys: {key: group}}; an empty field when the file is missing or broken."""
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    keys: dict[str, str] = {}
    teams = [t for t in doc.get("teams") or [] if isinstance(t, dict) and t.get("name")]
    for t in teams:
        for n in [t["name"], *(t.get("aliases") or [])]:
            for k in keys_of(n):
                keys.setdefault(k, str(t.get("group") or ""))
    return {"year": int(doc.get("year") or 0), "qualifiers_until": str(doc.get("qualifiers_until") or ""),
            "teams": teams, "keys": keys}


def group_of(name: Any, idx: Any = None, field: dict[str, Any] | None = None) -> str:
    """'partner' | 'qualified' | 'contention' for a team of the field, by its name, a vlr.gg spelling or the
    roster's aliases for it; '' otherwise."""
    f = field or load()
    names: list[Any] = [name]
    if idx is not None and name:
        from .roster import find_team
        row = find_team(name, idx)
        if row:
            names += [row.get("name"), *(row.get("aliases") or [])]
    for n in names:
        for k in keys_of(n):
            if k in f["keys"]:
                return f["keys"][k]
    return ""


def in_field(name: Any, idx: Any = None, field: dict[str, Any] | None = None) -> bool:
    return bool(group_of(name, idx, field))


def qualifiers_open(when: Any, field: dict[str, Any] | None = None) -> bool:
    """True until the field's qualifiers_until date (UTC). A post with no time counts as open."""
    f = field or load()
    until = f.get("qualifiers_until") or ""
    if not until:
        return bool(f.get("teams"))
    try:
        end = datetime.fromisoformat(until).replace(tzinfo=timezone.utc)
    except ValueError:
        return False
    if isinstance(when, datetime):
        t = when if when.tzinfo else when.replace(tzinfo=timezone.utc)
    else:
        try:
            t = datetime.fromisoformat(str(when).replace("Z", "+00:00")) if when else None
        except ValueError:
            t = None
    return t is None or t < end


def _pattern(name: str) -> re.Pattern[str]:
    """How a team name is looked for in a post: one-word names as written, in capitals or capitalised ("ELEVATE",
    "Elevate", never "elevate" the verb, never "A-Team" from "a team"); longer names in any case."""
    esc = re.escape(name)
    if " " in name or any(ch.isdigit() for ch in name):
        return re.compile(r"(?<![\w])" + esc + r"(?![\w])", re.I)
    forms = sorted({name, name.upper(), name[:1].upper() + name[1:].lower(), name[:1].upper() + name[1:]},
                   key=len, reverse=True)
    return re.compile(r"(?<![\w])(?:" + "|".join(re.escape(x) for x in forms) + r")(?![\w])")


@lru_cache(maxsize=4)
def _patterns(path: str = str(FIELD_FILE)) -> tuple[tuple[str, str, re.Pattern[str]], ...]:
    out: list[tuple[str, str, re.Pattern[str]]] = []
    for t in load(path)["teams"]:
        names = [t["name"], *(t.get("aliases") or [])]
        short = re.sub(r"\s+(?:esports?|gaming)$", "", t["name"], flags=re.I)
        if short != t["name"] and len(short) >= 4:
            names.append(short)                      # "Sharper Esports" is written "Sharper"
        for n in dict.fromkeys(names):
            if len(team_key(n)) >= 2:
                out.append((t["name"], str(t.get("group") or ""), _pattern(n)))
    return tuple(out)


def named_in(text: str, path: str = str(FIELD_FILE)) -> list[tuple[str, str]]:
    """[(team name, group)] for every field team the text names, in the order the text names them, once each
    ("YFP DEFEAT LEONES": YFP first)."""
    hits: dict[str, tuple[int, str]] = {}
    for name, group, pat in _patterns(path):
        m = pat.search(text or "")
        if m and (name not in hits or m.start() < hits[name][0]):
            hits[name] = (m.start(), group)
    return [(name, group) for name, (_, group) in sorted(hits.items(), key=lambda kv: kv[1][0])]
