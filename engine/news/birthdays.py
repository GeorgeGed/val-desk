"""Daily birthday cards (the n8n desk's VAL 31, switched off on 14 Dec 2026). OWNER: sources lane.

At 09:00 London time, one card per active VCT player born that day, from the roster (roster_people.json).
The copy is n8n's, "🎂 {Team}'s {team flag} {handle} {flag} turns {age} today" (or without the team when the
player has none), with the possessive as George writes it since 19 Dec 2026: the team's flag after the apostrophe
("🎂 QT DIG∞'s 🇯🇵 Meteor 🇰🇷", not n8n's "QT DIG∞ 🇯🇵's"), a bare apostrophe after a final s ("🎂 Sentinels' 🇺🇸
zekken 🇺🇸"), and his name for the team (news/copycheck.py TEAM_DISPLAY: "Liquid's", "G2's").
Born on 29 February: the card runs on 28 February in other years.
Staff are left out (n8n's rule), and so is anyone whose squad status is former or inactive.

The roster keeps birthdates the way Liquipedia's database gave them to n8n: midnight London time written
in UTC ("2003-06-14T23:00:00.000Z" is 15 June 2003, BST), so the date is read in London time.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from .copycheck import display_team, possessive

LONDON = ZoneInfo("Europe/London")
HOUR = 9                    # London time
PLAYER_ROLES = {"player", "sub", "substitute", "stand-in", "standin", "igl"}


def london_today(now: datetime) -> date:
    return now.astimezone(LONDON).date()


def due(now: datetime, last_day: str | None) -> bool:
    """09:00 London has passed today and today's cards are not made yet."""
    local = now.astimezone(LONDON)
    return local.hour >= HOUR and str(last_day or "") != local.date().isoformat()


def birthdate(value: Any) -> date | None:
    s = str(value or "").strip()
    if not s:
        return None
    try:
        if "T" in s:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if d.tzinfo is not None:
                return d.astimezone(LONDON).date()
            return d.date()
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def falls_on(born: date, day: date) -> bool:
    if born.month == 2 and born.day == 29:
        leap = day.year % 4 == 0 and (day.year % 100 != 0 or day.year % 400 == 0)
        return (day.month, day.day) == ((2, 29) if leap else (2, 28))
    return (born.month, born.day) == (day.month, day.day)


def age_on(born: date, day: date) -> int:
    if falls_on(born, day):                 # the card's day, 28 February included for a leap-day birthday
        return day.year - born.year
    return day.year - born.year - ((day.month, day.day) < (born.month, born.day))


def is_player(p: dict[str, Any]) -> bool:
    role = str(p.get("role") or "").strip().lower()
    status = str(p.get("squad_status") or "active").strip().lower()
    return role in PLAYER_ROLES and status == "active"


def copy_line(handle: str, flag: str, age: int, team: dict[str, Any] | None) -> str:
    """n8n's birthdays.js caption, with George's possessive and team name (see above)."""
    who = f"{handle}{' ' + flag if flag else ''}"
    if team and team.get("name"):
        return f"🎂 {possessive(display_team(team['name']), team.get('flag'))} {who} turns {age} today"
    return f"🎂 {who} turns {age} today"


def birthdays_today(people: list[dict[str, Any]], teams: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """Every active player born on today's London date, sorted by handle."""
    day = london_today(now)
    by_code = {str(t.get("code") or ""): t for t in teams or []}
    out = []
    seen: set[str] = set()
    for p in people or []:
        handle = str(p.get("handle") or "").strip()
        born = birthdate(p.get("birthdate"))
        if not handle or not born or not is_player(p) or not falls_on(born, day) or handle.lower() in seen:
            continue
        seen.add(handle.lower())
        team = by_code.get(str(p.get("team_code") or ""))
        flag = str(p.get("flag") or "") if p.get("flag_verified", True) else ""
        age = age_on(born, day)
        out.append({
            "key": f"birthday:{handle.lower()}:{day.year}", "handle": handle, "flag": flag, "age": age,
            "team_code": str(p.get("team_code") or ""), "team_name": str((team or {}).get("name") or ""),
            "caption": copy_line(handle, flag, age, team), "title": f"{handle} turns {age} today",
            "born": born.isoformat(), "day": day.isoformat(),
        })
    out.sort(key=lambda b: b["handle"].lower())
    return out
