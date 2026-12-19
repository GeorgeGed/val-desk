"""Names and flags from the roster; never guess a flag (NEWS-PORT §6). OWNER: news builder.

The lookups follow resolve-flags.js: an exact match after norm (lowercase, spaces collapsed) on a
team's name, code or alias / a person's handle or alias, then sameName (squashed letters and digits,
optionally without a gg/val/valorant/official suffix). The first roster row wins both passes.
"""
from __future__ import annotations

import re
from typing import Any

from ._jsre import js, js_escape
from ._text import has_word, name_keys, norm_flags, squash
from .types import RosterIndex, Subject

SECOND_SIDE = re.compile(
    r"^(academy|rising|gc|gozen|blaze|gold|ascend|blue|red|black|white|junior|juniors|next|female|women|youth|b|2|ii)\Z",
    re.I)
_GENERIC_TEAM_WORDS = {"team", "esports", "esport", "gaming", "club", "the", "gg", "academy"}
_WORD_SPLIT = js("[^\\p{L}\\p{N}]+", "u")


def _index(rows: list[dict[str, Any]], fields: list[str], list_field: str) -> tuple[dict[str, int], dict[str, int]]:
    exact: dict[str, int] = {}
    squashed: dict[str, int] = {}
    for i, row in enumerate(rows):
        names = [row.get(f) for f in fields] + list(row.get(list_field) or [])
        for n in names:
            if not n:
                continue
            exact.setdefault(norm_flags(n), i)
            k = squash(n)
            if len(k) >= 2:
                squashed.setdefault(k, i)
    return exact, squashed


# George's team-flag calls, which win over roster_teams.json. A team's flag is otherwise its organisation's country (its
# Liquipedia |location=, docs/lanes/roster2.md), so a rebuild of the roster from Liquipedia writes the org's flag back:
# these are applied wherever the roster is read (build_roster_index, Desk.teams), so it can't undo them. G2 is 🇺🇸,
# not the Berlin org's 🇩🇪 (9 Oct 2026: "use the united states logo for g2"). Elevate is 🇧🇷 as on vlr.gg and
# RocketBullets, not the org's 🇺🇸 (18 Dec 2026). FNATIC and Team Liquid are 🇪🇺 as he posts them, not the orgs'
# 🇬🇧 and 🇳🇱 (19 Dec 2026: "yes switch both to euro flags"). Ask George before adding a team.
TEAM_FLAG_CALLS = {"G2": "🇺🇸", "ELV": "🇧🇷", "FNC": "🇪🇺", "TL": "🇪🇺"}


def flag_calls(teams: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The team rows with George's flag calls applied (new rows; the list given is not changed)."""
    out = []
    for row in teams or []:
        flag = TEAM_FLAG_CALLS.get(str(row.get("code") or "").upper()) if isinstance(row, dict) else None
        out.append({**row, "flag": flag} if flag and row.get("flag") != flag else row)
    return out


def build_roster_index(people: list[dict[str, Any]], teams: list[dict[str, Any]]) -> RosterIndex:
    people = list(people or [])
    teams = flag_calls(list(teams or []))
    p_exact, p_squash = _index(people, ["handle"], "aliases")
    t_exact, t_squash = _index(teams, ["name", "code"], "aliases")
    by_person: dict[str, dict[str, Any]] = {}
    for row in people:
        for n in [row.get("handle"), *(row.get("aliases") or []), row.get("real_name"), row.get("twitter")]:
            if n:
                by_person.setdefault(norm_flags(n), row)
                if squash(n):
                    by_person.setdefault(squash(n), row)
    by_team: dict[str, dict[str, Any]] = {}
    for row in teams:
        for n in [row.get("code"), row.get("name"), *(row.get("aliases") or [])]:
            if n:
                by_team.setdefault(norm_flags(n), row)
                if squash(n):
                    by_team.setdefault(squash(n), row)
    return {
        "people": people, "teams": teams, "by_person": by_person, "by_team": by_team,
        "person_exact": p_exact, "person_squash": p_squash, "team_exact": t_exact, "team_squash": t_squash,
    }


def _find(name: Any, rows: list[dict[str, Any]], exact: dict[str, int], squashed: dict[str, int]) -> dict[str, Any] | None:
    if not name:
        return None
    i = exact.get(norm_flags(name))
    if i is not None:
        return rows[i]
    hits = [squashed[k] for k in name_keys(name) if k in squashed]
    return rows[min(hits)] if hits else None


def find_team(name: Any, idx: RosterIndex) -> dict[str, Any] | None:
    _ensure(idx)
    return _find(name, idx.get("teams") or [], idx["team_exact"], idx["team_squash"])


def _namesakes(name: Any, idx: RosterIndex) -> list[dict[str, Any]]:
    """Every roster person whose handle or alias is exactly this name (two "autumn"s: EDG's Korean coach and
    GE's Australian player)."""
    same = idx.get("person_same")
    if same is None:
        same = {}
        for i, row in enumerate(idx.get("people") or []):
            for n in [row.get("handle"), *(row.get("aliases") or [])]:
                if n and i not in same.setdefault(norm_flags(n), []):
                    same[norm_flags(n)].append(i)
        idx["person_same"] = same
    rows = idx.get("people") or []
    return [rows[i] for i in same.get(norm_flags(name), [])]


def _team_named(row: dict[str, Any], idx: RosterIndex, body: str) -> bool:
    code = str(row.get("team_code") or "")
    if not code:
        return False
    team = next((t for t in idx.get("teams") or [] if str(t.get("code") or "") == code), None)
    names = [code] + ([team.get("name"), *(team.get("aliases") or [])] if team else [])
    for n in names:
        if n and js("(?<![\\p{L}\\p{N}_])" + js_escape(str(n)) + "(?![\\p{L}\\p{N}_])", "iu").search(body):
            return True
    return False


def team_codes(team: Any, idx: RosterIndex) -> set[str]:
    """The roster team codes a caller's team context names: a code, a team name or alias, or a list of them."""
    out: set[str] = set()
    for t in ([team] if isinstance(team, str) else list(team or [])):
        t = str(t or "").strip()
        if not t:
            continue
        if any(str(x.get("code") or "").upper() == t.upper() for x in idx.get("teams") or []):
            out.add(t.upper())
            continue
        row = find_team(t, idx)
        if row and row.get("code"):
            out.add(str(row["code"]).upper())
    return out


def find_person(name: Any, idx: RosterIndex, body: str = "", team_code: Any = "") -> dict[str, Any] | None:
    """The roster person by this name. When several share it, the team the caller already knows decides first
    (team_code: a vlr.gg series side, a clip's team, a subject's own team; a code, name or list of them), then the
    post: the flag it writes beside the name, else the team it names (14 Dec replay: RRQ's "autumn 🇦🇺 (from GE)"
    got EDG's Korean coach Autumn's 🇰🇷), else the person's own X account or full name (RRQ's welcome post: 'Kale
    "Autumn" Dunne ... @autumnfps'). 18 Dec: with no post to read, Sharper's Thai Laz got ZETA's Japanese Laz,
    his flag and his photos, on clips 476 and 477 and stats card 501; their team was known all along."""
    _ensure(idx)
    if body or team_code:
        same = _namesakes(name, idx)
        codes = team_codes(team_code, idx) if team_code and len(same) > 1 else set()
        on_team = [r for r in same if str(r.get("team_code") or "").upper() in codes]
        if len(on_team) == 1:
            return on_team[0]
        if body and len(same) > 1:
            flag = written_flag(name, body)
            hit = ([r for r in same if flag and r.get("flag") == flag] or [r for r in same if _team_named(r, idx, body)]
                   or [r for r in same if _self_named(r, body)])
            if len(hit) == 1 or (hit and flag):
                return hit[0]
    return _find(name, idx.get("people") or [], idx["person_exact"], idx["person_squash"])


def _self_named(row: dict[str, Any], body: str) -> bool:
    """The post tags the person's X account, or writes their first and last name."""
    handle = str(row.get("twitter") or "").lstrip("@")
    if handle and js("@" + js_escape(handle) + "(?![\\p{L}\\p{N}_])", "iu").search(body):
        return True
    words = [w for w in str(row.get("real_name") or "").split() if len(w) >= 2]
    return len(words) >= 2 and all(js("(?<![\\p{L}\\p{N}_])" + js_escape(w) + "(?![\\p{L}\\p{N}_])", "iu").search(body)
                                   for w in (words[0], words[-1]))


def split_team_tag(name: Any, idx: RosterIndex) -> dict[str, Any] | None:
    """"BBL KEY": the first word is a rostered team's tag, the rest is the handle."""
    words = str(name or "").strip().split()
    if len(words) < 2:
        return None
    team = find_team(words[0], idx)
    if not team:
        return None
    handle = " ".join(words[1:])
    return {"team": team, "handle": handle} if handle else None


_FLAGS = "((?:[\\u{1F1E6}-\\u{1F1FF}]{2})+)"


def written_flag(name: Any, body: str) -> str | None:
    """The flag the post writes right beside a name (the first one only), resolve-flags writtenFlag. Beside means
    on the same line: in a list written flag first ("🇹🇷 baha\n🇧🇷 dRKY") the flag after a name's line break is the
    next person's (14 Dec: a roster card names everyone in such a list)."""
    if not name:
        return None
    n = js_escape(str(name))
    for src in (
        "(?:^|[^\\p{L}\\p{N}_])" + n + "[ \\t]*" + _FLAGS,
        _FLAGS + n + "(?![\\p{L}\\p{N}_])",
        "(?:^|\\n|[(/:,&]\\s*)" + _FLAGS + "[ \\t]+" + n + "(?![\\p{L}\\p{N}_])",
    ):
        m = js(src, "iu").search(body or "")
        if m:
            return m.group(1)[:2]
    return None


def team_words(x: Any) -> list[str]:
    return [w for w in _WORD_SPLIT.split(norm_flags(x)) if w and w not in _GENERIC_TEAM_WORDS]


def raw_words(x: Any) -> list[str]:
    return [w for w in _WORD_SPLIT.split(norm_flags(x)) if w]


def team_names_of(t: dict[str, Any]) -> list[str]:
    return [n for n in [t.get("name"), t.get("code"), *(t.get("aliases") or [])] if n]


# roster_teams "tier" (roster2 lane, 14 Dec 2026): "partner" = a 2026 VCT league team or a 2027 partner or guest;
# "kickoff" = a 2027 Kickoff qualifier; "contender" = still playing for an open Kickoff slot on 14 Dec;
# "challenger" = neither. Only partners count where a rule means "a partner team" (desk/results.covered).
PARTNER = "partner"
TEAM_TIERS = ("partner", "kickoff", "contender", "challenger")


def is_partner(team: dict[str, Any] | None) -> bool:
    """A partner team. A row without a tier is one: the roster held only league teams when the rules that ask
    were written, and the tests' own small rosters carry no tier."""
    return bool(team) and str(team.get("tier") or PARTNER).strip().lower() == PARTNER


def stand_in_team(name: str, body: str, idx: RosterIndex) -> dict[str, Any] | None:
    """An off-roster team name that is really another way of writing exactly one rostered team named in the post."""
    if written_flag(name, body):
        return None
    ev_words = set(team_words(name))

    def same_team(x: dict[str, Any]) -> bool:
        return any(any(w in ev_words for w in team_words(n)) for n in team_names_of(x))

    def second_side_of(x: dict[str, Any]) -> bool:
        theirs = {w for n in team_names_of(x) for w in raw_words(n)}
        return any(w not in theirs and SECOND_SIDE.match(w) for w in raw_words(name))

    named = [x for x in idx.get("teams") or [] if same_team(x) and not second_side_of(x)
             and any(has_word(body, n, norm_flags) for n in team_names_of(x))]
    return named[0] if len(named) == 1 and named[0].get("flag") else None


def _person_subject(row: dict[str, Any]) -> Subject:
    verified = bool(row.get("flag") and row.get("flag_verified"))
    return {"kind": "person", "name": row.get("handle") or "", "handle": row.get("handle"),
            "team_code": row.get("team_code") or None, "flag": row.get("flag") if verified else None,
            "verified": verified}


def _team_subject(row: dict[str, Any]) -> Subject:
    return {"kind": "team", "name": row.get("name") or "", "handle": None, "team_code": row.get("code") or None,
            "flag": row.get("flag") or None, "verified": bool(row.get("flag"))}


def _ensure(idx: RosterIndex) -> RosterIndex:
    if "person_exact" not in idx or "team_exact" not in idx:
        idx.update(build_roster_index(idx.get("people") or [], idx.get("teams") or []))
    return idx


def resolve_name(name: str, idx: RosterIndex, team: Any = "") -> Subject | None:
    """A person or team from the roster (exact before squashed, person before team), else None. team: the team
    context the caller knows (find_person's team_code), which picks between namesakes."""
    if not name or not str(name).strip():
        return None
    _ensure(idx)
    n = norm_flags(name)
    if n in idx["person_exact"]:
        return _person_subject(find_person(name, idx, team_code=team) if team else idx["people"][idx["person_exact"][n]])
    if n in idx["team_exact"]:
        return _team_subject(idx["teams"][idx["team_exact"][n]])
    p = find_person(name, idx, team_code=team)
    if p:
        return _person_subject(p)
    t = find_team(name, idx)
    if t:
        return _team_subject(t)
    tag = split_team_tag(name, idx)
    if tag:
        p = find_person(tag["handle"], idx, team_code=tag["team"].get("code") or team)
        if p:
            return _person_subject(p)
    return None


def resolve_subjects(subjects: list[Subject], idx: RosterIndex, *, post_text: str = "") -> list[Subject]:
    """Canonical names + flags from verified roster rows, or a flag written beside the name in post_text.
    A person without a verified roster flag keeps flag None (the draft holds); nothing is guessed."""
    out: list[Subject] = []
    seen: set[tuple[str, str]] = set()
    for s in subjects or []:
        name = str((s or {}).get("name") or (s or {}).get("handle") or "").strip()
        if not name:
            continue
        kind = (s or {}).get("kind") or ""
        res: Subject | None = None
        if kind == "team":
            t = find_team(name, idx)
            if not t and post_text:
                t = stand_in_team(name, post_text, idx)
            if t:
                res = _team_subject(t)
            else:
                flag = written_flag(name, post_text)
                res = {"kind": "team", "name": name, "handle": None, "team_code": None, "flag": flag, "verified": False}
        else:
            p = find_person(name, idx, post_text)
            if not p:
                tag = split_team_tag(name, idx)
                if tag:
                    p = find_person(tag["handle"], idx)
                    if not p:
                        name = tag["handle"]
            if not p and kind != "person":
                t = find_team(name, idx)
                if t:
                    res = _team_subject(t)
            if res is None:
                if p:
                    res = _person_subject(p)
                else:
                    flag = written_flag(name, post_text) or written_flag((s or {}).get("name"), post_text)
                    res = {"kind": "person", "name": name, "handle": name, "team_code": None, "flag": flag,
                           "verified": False}
        key = (res["kind"], norm_flags(res["name"]))
        if key in seen:
            continue
        seen.add(key)
        out.append(res)
    return out
