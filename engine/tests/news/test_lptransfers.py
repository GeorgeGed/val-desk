"""lptransfers.py: Liquipedia's transfer portal through the relay (recorded 14 Dec 01:39 UTC, cut to 14 rows)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from urllib.parse import quote

import pytest
import requests

from news import lptransfers
from tests.news.conftest import FIXTURES, FakeResponse, Recorder

PORTAL = json.loads((FIXTURES / "lp_portal_transfers.json").read_text())
SRC = {"key": "lptransfers:portal", "kind": "lptransfers", "handle": "Liquipedia", "url": lptransfers.API,
       "tier": "official", "on": True}
NOW = datetime(2026, 12, 14, 1, 40, tzinfo=timezone.utc)
WEEK_AGO = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
RELAY = "https://relay.example.workers.dev"


@pytest.fixture(autouse=True)
def _relay(monkeypatch):
    monkeypatch.setenv("RELAY_URL", RELAY)
    monkeypatch.setenv("RELAY_KEY", "relay-test-key-0000")
    clock = {"t": 1000.0}
    monkeypatch.setattr(lptransfers, "_clock", lambda: clock["t"])
    monkeypatch.setattr(lptransfers, "_last", {"at": float("-inf")})
    return clock


def rows():
    return lptransfers.parse_rows(PORTAL["parse"]["text"])


def test_rows():
    rs = rows()
    assert len(rs) == 14
    assert rs[0] == {"date": "2026-12-13", "players": [{"name": "pho", "country": "United States", "page": "Pho"}],
                     "from": "", "from_role": "", "to": "Rex Regum Qeon", "to_role": "Assistant Coach",
                     "refs": ["https://x.com/teamrrqofficial/status/2132007619179213299"]}
    two = next(r for r in rs if len(r["players"]) == 2 and r["from"] == "Hertz Esport")
    assert [p["name"] for p in two["players"]] == ["k1ngkappa", "heyNF"] and len(two["refs"]) == 2
    alecks = next(r for r in rs if r["players"][0]["name"] == "Alecks")
    assert (alecks["from"], alecks["from_role"], alecks["to"], alecks["to_role"]) == \
        ("Bitfix Zero", "Assistant Coach", "FULL SENSE", "Analyst")


def test_moves_that_touch_the_desk(seed_teams, seed_people):
    assert [(m["person"], m["action"]) for m in lptransfers.moves(rows(), teams=seed_teams, people=seed_people, now=NOW)] == [
        ("pho", "pho has joined Rex Regum Qeon as assistant coach"), ("xavi8k", "xavi8k has joined Rex Regum Qeon")]
    week = lptransfers.moves(rows(), teams=seed_teams, people=seed_people, now=WEEK_AGO, max_age_days=7)
    assert [(m["person"], m["action"]) for m in week] == [
        ("UVEYS094", "UVEYS094 has joined PCIFIC Esports as coach"),
        ("autumn", "autumn has joined Rex Regum Qeon"),
        ("Alecks", "Alecks has moved from Bitfix Zero to FULL SENSE as analyst"),     # the new role, not the old
        ("Faded", "Faded has joined Rex Regum Qeon as head coach")]
    # Barça eSports GC and MIBR GC are Game Changers; FUT's streamer is not a roster move; Hertz, HAM TIME and
    # Aurora are not partner teams and their players are not on the roster
    left_out = {m["person"] for m in week} & {"Samyyy", "tokameite", "rezq", "pleets", "Thinking Mans Valorant",
                                              "k1ngkappa", "heyNF", "n1zzy", "B1SK", "chiwa"}
    assert left_out == set()


def test_transfer_wording():
    assert lptransfers.transfer_action("B1SK", "Aurora Gaming", "Aurora Gaming", ["Inactive"], "INACTIVE") == \
        "B1SK has been moved to Aurora Gaming's inactive roster"
    assert lptransfers.transfer_action("Kushy", "Rex Regum Qeon", "", ["Inactive"], "DEPARTURE") == \
        "Kushy has left Rex Regum Qeon"
    assert lptransfers.transfer_action("Simpler", "Wolves Esports", "", ["Manager"], "COACH_CHANGE") == \
        "Simpler has left Wolves Esports, where they were manager,"
    assert lptransfers.transfer_action("x", "NRG", "NRG", [], "BENCH") == "x has been benched by NRG"
    assert lptransfers.transfer_kind("NRG", "", ["Head Coach"]) == "COACH_CHANGE"
    assert lptransfers.transfer_kind("", "", []) is None


def test_back_from_inactive_is_not_benched(seed_teams, seed_people):
    # nAts on 16 Dec 2026: "Team Liquid (Inactive) -> Team Liquid" read as "moved to Team Liquid's inactive roster"
    back = {"date": "2026-12-16", "players": [{"name": "nAts", "country": "Russia", "page": "NAts"}],
            "from": "Team Liquid", "from_role": "Inactive", "to": "Team Liquid", "to_role": "",
            "refs": ["https://x.com/LiquidValorant/status/2133155178459324671"]}
    benched = {**back, "from_role": "", "to_role": "Inactive"}
    coach = {**back, "from_role": "Inactive Coach", "to_role": "Coach"}
    now = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
    got = lptransfers.moves([back, benched, coach], teams=seed_teams, people=seed_people, now=now)
    assert [(m["kind"], m["action"]) for m in got] == [
        ("ACTIVE", "nAts is back on Team Liquid's active roster"),
        ("INACTIVE", "nAts has been moved to Team Liquid's inactive roster"),
        ("ACTIVE", "nAts is back on Team Liquid's active roster as coach")]
    assert lptransfers.transfer_kind("Team Liquid", "Team Liquid", ["Inactive"]) == "INACTIVE"     # n8n's call


def test_item(seed_teams, seed_people):
    pho = lptransfers.moves(rows(), teams=seed_teams, people=seed_people, now=NOW)[0]
    it = lptransfers.to_item(pho, SRC, NOW)
    assert it["text"] == ("pho 🇺🇸 has joined Rex Regum Qeon as assistant coach on 13 December 2026.\n"
                          "Announced: https://x.com/teamrrqofficial/status/2132007619179213299")
    assert it["key"].startswith("lptransfers:") and len(it["key"]) == len("lptransfers:") + 20
    assert it == {**it, "lane": "lptransfers", "source_key": "lptransfers:portal", "author": "teamrrqofficial",
                  "url": "https://x.com/teamrrqofficial/status/2132007619179213299", "lang": "en",
                  "posted_at": "2026-12-13T07:00:01.855Z", "echo_of": ["x:2132007619179213299"]}
    assert lptransfers.to_item(pho, SRC, NOW)["key"] == it["key"]                     # the same move, the same key
    unsourced = lptransfers.to_item({**pho, "ref": ""}, SRC, NOW)
    assert (unsourced["author"], unsourced["url"], unsourced["echo_of"]) == ("Liquipedia", lptransfers.PORTAL, [])
    assert unsourced["posted_at"] == "2026-12-13T12:00:00.000Z"


def test_collect_through_the_relay(monkeypatch, seed_teams, seed_people):
    net = Recorder(lambda c: FakeResponse(200, PORTAL))
    monkeypatch.setattr(requests, "get", net)
    out = lptransfers.collect_lptransfers([SRC], now=NOW, cursors={}, teams=seed_teams, people=seed_people)
    assert [c["url"] for c in net.calls] == [f"{RELAY}/fetch?url={quote(lptransfers.API, safe='')}"]
    assert net.calls[0]["headers"] == {"x-relay-key": "relay-test-key-0000", "Accept": "application/json"}
    assert out["errors"] == [] and out["stats"][0]["ok"] and len(out["items"]) == 2
    assert "formatversion=2" in lptransfers.API and "action=parse" in lptransfers.API


def test_never_without_the_relay(monkeypatch, seed_teams, seed_people):
    monkeypatch.delenv("RELAY_URL")
    monkeypatch.setattr(requests, "get", Recorder(lambda c: AssertionError("Liquipedia refuses Cloud Run")))
    out = lptransfers.collect_lptransfers([SRC], now=NOW, cursors={}, teams=seed_teams, people=seed_people)
    assert out["items"] == [] and out["errors"][0]["error"].startswith("NoRelay: the relay is off")


def test_one_parse_request_per_30_seconds(monkeypatch, _relay, seed_teams, seed_people):
    net = Recorder(lambda c: FakeResponse(200, PORTAL))
    monkeypatch.setattr(requests, "get", net)
    lptransfers.collect_lptransfers([SRC], now=NOW, cursors={}, teams=seed_teams, people=seed_people)
    _relay["t"] += 29
    out = lptransfers.collect_lptransfers([SRC], now=NOW, cursors={}, teams=seed_teams, people=seed_people)
    assert len(net.calls) == 1 and out["stats"][0]["error"] == "asked less than 30 s ago (Liquipedia's API terms)"
    _relay["t"] += 1
    lptransfers.collect_lptransfers([SRC], now=NOW, cursors={}, teams=seed_teams, people=seed_people)
    assert len(net.calls) == 2


@pytest.mark.parametrize("status,headers,who", [(429, {"x-relay-upstream": "liquipedia.net"}, "Liquipedia"),
                                                (403, {}, "Liquipedia"),
                                                (429, {"x-relay-error": "rate limited"}, "the relay (rate limited)")])
def test_a_refusal_rests_half_an_hour(monkeypatch, _relay, status, headers, who, seed_teams, seed_people):
    net = Recorder(lambda c: FakeResponse(status, {"error": "slow down"}, headers=headers))
    monkeypatch.setattr(requests, "get", net)
    out = lptransfers.collect_lptransfers([SRC], now=NOW, cursors={}, teams=seed_teams, people=seed_people)
    assert out["cursors"]["lptransfers:pause_until"] == "2026-12-14T02:10:00.000Z"
    assert out["errors"][0]["error"] == f"ValueError: HTTP {status} from {who}; resting 30 min"
    _relay["t"] += 60
    rested = lptransfers.collect_lptransfers([SRC], now=NOW, cursors=out["cursors"], teams=seed_teams, people=seed_people)
    assert len(net.calls) == 1 and rested["errors"] == []
    assert rested["stats"][0]["error"] == "resting until 02:10 UTC after Liquipedia refused the desk"


def test_an_answer_without_rows_is_an_error(monkeypatch, seed_teams, seed_people):
    monkeypatch.setattr(requests, "get", Recorder(lambda c: FakeResponse(200, {"parse": {"text": "<div>moved</div>"}})))
    out = lptransfers.collect_lptransfers([SRC], now=NOW, cursors={}, teams=seed_teams, people=seed_people)
    assert out["errors"][0]["error"] == "ValueError: no transfer rows on the portal (the layout may have changed)"
