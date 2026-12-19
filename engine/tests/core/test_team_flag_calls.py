"""George's team-flag calls (news/roster.py TEAM_FLAG_CALLS) win over roster_teams.json, so a roster rebuild that
writes each org's Liquipedia country back cannot undo them: G2 🇺🇸 (9 Oct 2026) and Elevate 🇧🇷 (18 Dec 2026, as on
vlr.gg and RocketBullets, not the org's 🇺🇸). No other team has one."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from desk import results
from desk.context import DATA_DIR, Desk
from desk.images import MemoryImages
from desk.store import MemoryStore
from news import birthdays
from news import roster as news_roster

ORG_FLAGS = {"G2": "🇩🇪", "ELV": "🇺🇸"}            # what a rebuild from each org's Liquipedia |location= writes


def rebuilt(tmp_path: Path) -> Path:
    """A copy of engine/data whose G2 and Elevate rows carry the org's flag again."""
    out = tmp_path / "data"
    shutil.copytree(DATA_DIR, out)
    teams = json.loads((out / "roster_teams.json").read_text("utf-8"))
    for row in teams:
        if row.get("code") in ORG_FLAGS:
            row["flag"] = ORG_FLAGS[row["code"]]
    (out / "roster_teams.json").write_text(json.dumps(teams, ensure_ascii=False), "utf-8")
    return out


def test_only_georges_calls_are_set():
    assert news_roster.TEAM_FLAG_CALLS == {"G2": "🇺🇸", "ELV": "🇧🇷", "FNC": "🇪🇺", "TL": "🇪🇺"}
    data = {r["code"]: r["flag"] for r in json.loads((DATA_DIR / "roster_teams.json").read_text("utf-8"))}
    assert data["ELV"] == "🇧🇷" and data["G2"] == "🇺🇸"


def test_a_rebuilt_roster_cannot_undo_the_calls(tmp_path):
    desk = Desk(MemoryStore(), MemoryImages(), {}, data_dir=rebuilt(tmp_path))
    raw = {r["code"]: r["flag"] for r in json.loads((desk.data_dir / "roster_teams.json").read_text("utf-8"))}
    assert (raw["G2"], raw["ELV"]) == ("🇩🇪", "🇺🇸")
    teams = {r["code"]: r for r in desk.teams}
    assert (teams["G2"]["flag"], teams["ELV"]["flag"], teams["YFP"]["flag"]) == ("🇺🇸", "🇧🇷", "🇺🇸")
    idx, err = desk.roster_index()
    assert err is None
    assert news_roster.find_team("Elevate", idx)["flag"] == "🇧🇷"
    assert news_roster.find_team("ElevateGG", idx)["flag"] == "🇧🇷"
    assert news_roster.find_team("G2 Esports", idx)["flag"] == "🇺🇸"
    # the Results card George held on 18 Dec (#500 said "Elevate 🇺🇸"); vlr.gg's own country is never asked first
    doc = {"winner": 0, "series": [2, 0], "stage": "Main Event–Round Robin",
           "teams": [{"name": "LEONES", "cc": "mx"}, {"name": "Elevate", "cc": "us"}]}
    assert results.series_copy(doc, idx).endswith("took down Elevate 🇧🇷 2-0")
    assert results.team_flag("Elevate", "us", idx) == "🇧🇷" and results.team_flag("G2 Esports", "de", idx) == "🇺🇸"
    # birthdays read the team rows themselves
    assert birthdays.copy_line("someone", "🇧🇷", 21, teams["ELV"]) == "🎂 Elevate's 🇧🇷 someone 🇧🇷 turns 21 today"


def test_the_calls_never_change_the_rows_given():
    rows = [{"code": "ELV", "name": "Elevate", "flag": "🇺🇸"}, {"code": "LOUD", "name": "LOUD", "flag": "🇧🇷"}]
    out = news_roster.flag_calls(rows)
    assert [r["flag"] for r in out] == ["🇧🇷", "🇧🇷"] and rows[0]["flag"] == "🇺🇸" and out[1] is rows[1]
    idx = news_roster.build_roster_index([], rows)
    assert news_roster.find_team("Elevate", idx)["flag"] == "🇧🇷" and rows[0]["flag"] == "🇺🇸"
