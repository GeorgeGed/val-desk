"""Confirmed Liquipedia moves reach the roster in the sweep that reads them (news/rostermoves.py; desk/context.py
Desk.people and absorb_moves; desk/tick.py roster_moves). 19 Dec 2026: the photos lane found Sharks still active
on XLG's roster a day after the desk drafted his exit (#514), because nothing but a hand-run roster check ever
changed roster_people.json. The move here is made up, on the bundled roster's own Boaster row."""
from __future__ import annotations

import time

import pytest

import news.lptransfers
import news.triage
from desk import board
from desk import context as desk_context
from desk.context import ROSTER_DOC, Desk
from desk.images import MemoryImages
from desk.store import CURSORS, ITEMS, MemoryStore
from desk.tick import run_tick
from news import rostermoves
from news.roster import find_person

ROW = {"date": "2026-12-13", "players": [{"name": "Boaster", "country": "United Kingdom", "page": "Boaster"}],
       "from": "Gentle Mates", "from_role": "", "to": "", "to_role": "", "refs": ["https://x.com/GentleMates/status/1"]}


@pytest.fixture
def relay_on(monkeypatch):
    monkeypatch.setenv("RELAY_URL", "https://relay.example.workers.dev")
    monkeypatch.setenv("RELAY_KEY", "relay-test-key-0000")


def boaster(people):
    [row] = [p for p in people if p.get("handle") == "Boaster"]
    return row


def page(desk, rows=(ROW,)):
    return rostermoves.from_page(list(rows), teams=desk.teams, people=desk.people)


def lanes(desk):
    return {r["lane"]: r["note"] for r in board.get(desk, "/board/health")["lanes"]}


def test_the_sweep_that_reads_a_move_moves_the_row(desk, fake, clock, relay_on, monkeypatch):
    assert boaster(desk.people)["team_code"] == "M8"

    def collect(sources, *, now, cursors, teams, people, timeout=25.0):
        out = fake.collect_lptransfers(sources, now=now, cursors=cursors, teams=teams, people=people)
        out["roster"] = rostermoves.from_page([ROW], teams=teams, people=people)
        return out

    seen = []
    triage = news.triage.triage_items           # the fake's, from the fixture

    def watch(api_key, items, *, idx, cfg, sources):
        seen.append(boaster(idx["people"])["team_code"])     # the core fake's index is the bare rows
        return triage(api_key, items, idx=idx, cfg=cfg, sources=sources)

    monkeypatch.setattr(news.lptransfers, "collect_lptransfers", collect)
    monkeypatch.setattr(news.triage, "triage_items", watch)
    fake.x_items = [fake.item(1, "Boaster leaves Gentle Mates")]
    run_tick(desk)
    assert boaster(desk.people)["team_code"] is None and "joined" not in boaster(desk.people)
    assert seen == [None]                           # this tick's triage already read the moved row
    [drafted] = fake.calls["write_draft"]            # and its draft, Boaster's own account included
    assert drafted["official"]["officialboaster"]["team"] is None
    assert boaster(desk.roster_index()[0]["people"])["team_code"] is None
    doc = desk.store.get(CURSORS, ROSTER_DOC)
    assert [m["person"] for m in doc["moves"]] == ["Boaster"] and doc["at"] == "2026-12-13T12:00:00.000Z"
    assert lanes(desk)["roster"] == "Liquipedia transfers moved 1 roster row: Boaster left Gentle Mates (2026-12-13)."
    # his own account speaks for no team now (sources.json still says M8, as roster2 would have changed by hand)
    assert desk.source_for_handle("OfficialBoaster")["speaker_team"] is None
    assert desk.source_for_handle("Crashies")["speaker_team"] == "T1"
    # half an hour later the portal still shows the move: nothing new, nothing written
    clock.advance(minutes=30)
    run_tick(desk)
    assert desk.store.get(CURSORS, ROSTER_DOC) == doc


def test_a_failed_write_keeps_the_sweeps_items(desk, fake, clock, relay_on, monkeypatch):
    def collect(sources, *, now, cursors, teams, people, timeout=25.0):
        out = fake.collect_lptransfers(sources, now=now, cursors=cursors, teams=teams, people=people)
        out["roster"] = rostermoves.from_page([ROW], teams=teams, people=people)
        return out

    def down(*_a, **_k):
        raise RuntimeError("Firestore is unavailable")

    move = {"key": "lptransfers:abc", "lane": "lptransfers", "source_key": "lptransfers:portal",
            "author": "Liquipedia", "url": "https://x.com/GentleMates/status/1",
            "posted_at": "2026-12-13T11:00:00.000Z", "text": "Boaster 🇬🇧 has left Gentle Mates on 13 December 2026."}
    fake.source_items["lptransfers"] = [move]
    monkeypatch.setattr(news.lptransfers, "collect_lptransfers", collect)
    monkeypatch.setattr(desk, "absorb_moves", down)
    run_tick(desk)
    assert desk.store.get(ITEMS, "lptransfers:abc")                 # the move is still news
    assert boaster(desk.people)["team_code"] == "M8"                 # and the next sweep moves the row
    assert any(e["source"] == "roster" and "Firestore is unavailable" in e["error"]
               for e in board.get(desk, "/board/health")["errors"])


def test_a_second_instance_catches_up_within_five_minutes(desk, monkeypatch):
    other = Desk(desk.store, MemoryImages(), {}, clock=desk.now)
    assert boaster(other.people)["team_code"] == "M8"           # it read cursors/roster: nothing stored yet
    assert desk.absorb_moves(page(desk)) == ["Boaster left Gentle Mates (2026-12-13)"]
    assert boaster(desk.people)["team_code"] is None
    assert boaster(other.people)["team_code"] == "M8"           # its copy is not five minutes old
    later = time.monotonic() + desk_context.ROSTER_TTL_S + 1
    monkeypatch.setattr(desk_context.time, "monotonic", lambda: later)
    assert boaster(other.people)["team_code"] is None
    assert other.roster_index()[0]["people"] is other.people


def test_the_same_page_twice_writes_once(desk, clock):
    assert desk.absorb_moves(page(desk)) == ["Boaster left Gentle Mates (2026-12-13)"]
    first = desk.store.get(CURSORS, ROSTER_DOC)
    clock.advance(minutes=30)
    assert desk.absorb_moves(page(desk)) == []
    assert desk.store.get(CURSORS, ROSTER_DOC) == first
    assert desk.absorb_moves(None) == [] and desk.absorb_moves({"moves": [], "window": ""}) == []


def test_a_move_liquipedia_takes_back_is_undone(desk):
    older = {**ROW, "date": "2026-12-10", "players": [{"name": "Nobody", "country": "", "page": ""}],
             "from": "Some Academy"}                  # the page reaches back further than the edited row
    desk.absorb_moves(page(desk, [ROW, older]))
    edited = {**ROW, "from": "Gentle Mates", "to": "Gentle Mates", "to_role": "Inactive"}    # benched, not gone
    assert desk.absorb_moves(page(desk, [edited, older])) == ["Boaster at Gentle Mates: inactive (2026-12-13)"]
    row = boaster(desk.people)
    assert (row["team_code"], row["squad_status"], row["joined"]) == ("M8", "inactive", "2026-12-13")


def test_no_stored_moves_keeps_a_test_index():
    d = Desk.memory()
    marker = {"people": [], "teams": []}
    d._idx = marker                                  # tests hand the desk an index of their own
    assert d.roster_index() == (marker, None) and d.people == d._json("roster_people.json")


def test_a_hand_edited_doc_keeps_the_moves_it_can_read():
    d = Desk.memory()
    [mv] = rostermoves.from_page([ROW], teams=d.teams, people=d._json("roster_people.json"))["moves"]
    d.store.set(CURSORS, ROSTER_DOC, {"moves": ["Boaster left", {"date": "2026-12-13"}, None, mv]})
    assert boaster(d.people)["team_code"] is None and len(d.roster_changes()) == 1
    assert d.absorb_moves({"moves": [mv], "window": "2026-12-13"}) == []      # the next sweep reads it too
    later = {**mv, "date": "2026-12-14", "key": "m-later"}
    assert d.absorb_moves({"moves": [later, mv], "window": "2026-12-13"}) == []   # and writes it clean
    assert [m["key"] for m in d.store.get(CURSORS, ROSTER_DOC)["moves"]] == [mv["key"], "m-later"]


def test_a_failed_read_keeps_the_bundle_and_says_so():
    class Down(MemoryStore):
        def get(self, coll, doc_id):
            if (coll, doc_id) == (CURSORS, ROSTER_DOC):
                raise RuntimeError("Firestore is unavailable")
            return super().get(coll, doc_id)

    d = Desk(Down(), MemoryImages(), {})
    assert boaster(d.people)["team_code"] == "M8"
    idx, problem = d.roster_index()
    assert find_person("Boaster", idx)["team_code"] == "M8" and "Firestore is unavailable" in problem
    assert d.roster_index()[1] == problem                # said again until a read works
