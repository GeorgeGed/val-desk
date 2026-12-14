"""birthdays.py: n8n's VAL 31 birthday cards from the roster (valbot-n8n/code/birthdays.js)."""
from __future__ import annotations

from datetime import date, datetime, timezone

from news import birthdays

TEAMS = [{"code": "SEN", "name": "Sentinels", "flag": "🇺🇸"}, {"code": "FS", "name": "FULL SENSE", "flag": "🇹🇭"}]


def person(handle, born, **kw):
    return {"handle": handle, "team_code": "SEN", "role": "player", "squad_status": None, "birthdate": born,
            "flag": "🇧🇷", "flag_verified": True, **kw}


def at(y, m, d, h=9, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=timezone.utc)


def test_the_roster_has_birthdays(seed_people, seed_teams):
    """The real roster, the next days: the cards n8n would have sent."""
    assert [b["caption"] for b in birthdays.birthdays_today(seed_people, seed_teams, at(2026, 12, 15))] == \
        ["🎂 FULL SENSE 🇹🇭's thyy 🇹🇭 turns 20 today"]
    assert [b["caption"] for b in birthdays.birthdays_today(seed_people, seed_teams, at(2026, 12, 16))] == \
        ["🎂 Sentinels 🇺🇸's cortezia 🇧🇷 turns 22 today", "🎂 NRG 🇺🇸's mada 🇨🇦 turns 23 today"]
    [delb] = birthdays.birthdays_today(seed_people, seed_teams, at(2026, 9, 10))
    assert delb == {"key": "birthday:delb:2026", "handle": "deLb", "flag": "🇮🇩", "age": 22, "team_code": "TE",
                    "team_name": "Trace Esports", "caption": "🎂 Trace Esports 🇨🇳's deLb 🇮🇩 turns 22 today",
                    "title": "deLb turns 22 today", "born": "2004-09-10", "day": "2026-09-10"}


def test_birthdates_are_london_dates():
    # Liquipedia's dates reached n8n as London midnight in UTC: in summer that is 23:00 the day before
    assert birthdays.birthdate("2004-09-09T23:00:00.000Z") == date(2004, 9, 10)
    assert birthdays.birthdate("2004-12-16T00:00:00.000Z") == date(2004, 12, 16)
    assert birthdays.birthdate("2004-12-16") == date(2004, 12, 16)
    assert birthdays.birthdate("") is None and birthdays.birthdate("soon") is None


def test_the_day_is_londons():
    p = [person("aspas", "2003-06-14T23:00:00.000Z")]
    assert birthdays.birthdays_today(p, TEAMS, at(2026, 6, 14, 23, 30))[0]["age"] == 23     # 00:30 BST on the 15th
    assert birthdays.birthdays_today(p, TEAMS, at(2026, 6, 14, 22, 30)) == []


def test_due_once_a_day_from_nine_london():
    assert not birthdays.due(at(2026, 12, 15, 8, 59), None)
    assert birthdays.due(at(2026, 12, 15, 9, 0), None)
    assert not birthdays.due(at(2026, 12, 15, 9, 0), "2026-12-15")
    assert birthdays.due(at(2026, 12, 16, 9, 0), "2026-12-15")
    assert not birthdays.due(at(2026, 7, 1, 7, 59), None) and birthdays.due(at(2026, 7, 1, 8, 0), None)   # BST


def test_who_gets_a_card():
    people = [person("a", "2004-12-16"), person("coach", "1990-12-16", role="head coach"),
              person("gone", "2001-12-16", squad_status="former"), person("bench", "2002-12-16", squad_status="inactive"),
              person("sub", "2003-12-16", role="sub"), person("noflag", "2005-12-16", flag_verified=False),
              person("free", "2006-12-16", team_code=""), person("A", "2004-12-16")]
    got = birthdays.birthdays_today(people, TEAMS, at(2026, 12, 16))
    assert [b["caption"] for b in got] == ["🎂 Sentinels 🇺🇸's a 🇧🇷 turns 22 today", "🎂 free 🇧🇷 turns 20 today",
                                           "🎂 Sentinels 🇺🇸's noflag turns 21 today",
                                           "🎂 Sentinels 🇺🇸's sub 🇧🇷 turns 23 today"]


def test_leap_day_birthdays_run_on_the_28th():
    p = [person("leap", "2004-02-29")]
    assert birthdays.birthdays_today(p, TEAMS, at(2027, 2, 28))[0]["age"] == 23
    assert birthdays.birthdays_today(p, TEAMS, at(2028, 2, 28)) == []
    assert birthdays.birthdays_today(p, TEAMS, at(2028, 2, 29))[0]["age"] == 24
