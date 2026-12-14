"""The round 2 sources in the tick: each source's clock, the switches, the relay gate, echoes, birthday cards."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from desk import board
from desk.drafts import get_draft, get_extras
from desk.store import ITEMS
from desk.tick import clock_due, run_tick


def lanes(desk):
    return {r["lane"]: r["note"] for r in board.get(desk, "/board/health")["lanes"]}


def feed(desk):
    return board.get(desk, "/board/feed")["drafts"]


def run_hour(desk, clock, minutes=60):
    """Ticks every 2 minutes for an hour from the clock's time (T0 = 12:00 UTC)."""
    for _ in range(minutes // 2):
        run_tick(desk)
        clock.advance(minutes=2)


@pytest.fixture
def relay_on(monkeypatch):
    monkeypatch.setenv("RELAY_URL", "https://relay.example.workers.dev")
    monkeypatch.setenv("RELAY_KEY", "relay-test-key-0000")


def test_clock_due_keeps_the_average():
    t0 = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
    for minutes, runs in ((5, 12), (15, 4), (30, 2), (10, 6)):
        last, n = None, 0
        for i in range(30):                                    # an hour of 2-minute ticks
            now = t0 + timedelta(minutes=2 * i)
            if clock_due(now, last, minutes):
                last, n = now, n + 1
        assert n == runs, (minutes, n)
    assert clock_due(t0, None, 5)
    assert not clock_due(t0 + timedelta(minutes=2), t0, 5)
    assert clock_due(t0 + timedelta(minutes=7), t0, 5)        # a late tick still runs


def test_every_source_on_its_own_clock(desk, fake, clock, relay_on):
    run_hour(desk, clock)
    full = [c["full"] for c in fake.calls["collect_x"]]
    assert len(full) == 30 and sum(full) == 12                # the fast sweep every tick, the full sweep every 5 min
    counts = {k: len(fake.calls[f"collect_{k}"]) for k in ("rss", "vlrforum", "riot", "lptransfers", "reddit")}
    assert counts == {"rss": 12, "vlrforum": 12, "riot": 4, "lptransfers": 2, "reddit": 12}
    assert fake.calls["collect_riot"][0] == 2 and fake.calls["collect_lptransfers"][0] == 1
    assert fake.calls["collect_reddit"][0] == 2
    assert lanes(desk)["riot"] == "0 items from 0 checks."


def test_settings_switch_sources_and_set_the_full_sweep(desk, fake, clock, relay_on):
    board.post(desk, "/board/settings", {"xFullMinutes": 10, "riotNewsOn": False, "vlrForumOn": False,
                                         "redditOn": False})
    run_hour(desk, clock)
    assert sum(c["full"] for c in fake.calls["collect_x"]) == 6
    assert fake.calls["collect_riot"] == [] and fake.calls["collect_vlrforum"] == [] and fake.calls["collect_reddit"] == []
    assert lanes(desk)["riot"] == "Off in settings." and lanes(desk)["reddit"] == "Off in settings."
    assert board.post(desk, "/board/settings", {"xFullMinutes": 1})["error"] == "xFullMinutes must be between 2 and 30."


def test_liquipedia_waits_for_the_relay(desk, fake, monkeypatch):
    monkeypatch.delenv("RELAY_URL", raising=False)
    run_tick(desk)
    assert fake.calls["collect_lptransfers"] == []
    assert lanes(desk)["lptransfers"] == "Waiting for the relay (RELAY_URL, RELAY_KEY): Liquipedia refuses Cloud Run."
    assert board.get(desk, "/board/health")["errors"] == []


def test_a_source_turned_off_on_the_board_is_not_read(desk, fake, clock):
    assert board.post(desk, "/board/sources", {"key": "vlrforum:vlr", "on": False})["ok"]
    run_tick(desk)
    assert fake.calls["collect_vlrforum"] == [] and len(fake.calls["collect_riot"]) == 1


def test_a_failing_source_records_an_error_and_the_rest_go_on(desk, fake):
    fake.fail = {"collect_riot"}
    out = run_tick(desk)
    assert out["ok"] and lanes(desk)["riot"].startswith("Failed: RuntimeError: collect_riot is down")
    assert len(fake.calls["collect_vlrforum"]) == 1 and len(fake.calls["collect_x"]) == 1


def test_an_echo_of_a_post_already_read_is_skipped(desk, fake, clock, relay_on):
    fake.x_items = [fake.item(2132007619179213299, "pho joins RRQ as assistant coach", author="teamrrqofficial",
                              source_key="x:teamrrqofficial")]
    run_tick(desk)
    assert desk.store.get(ITEMS, "x:2132007619179213299")
    fake.x_items = []
    move = {"key": "lptransfers:abc", "lane": "lptransfers", "source_key": "lptransfers:portal",
            "author": "teamrrqofficial", "url": "https://x.com/teamrrqofficial/status/2132007619179213299",
            "text": "pho 🇺🇸 has joined Rex Regum Qeon as assistant coach on 13 December 2026.",
            "posted_at": "2026-12-13T07:00:01.855Z", "echo_of": ["x:2132007619179213299"]}
    thread = {"key": "vlrforum:1", "lane": "vlrforum", "source_key": "vlrforum:vlr", "author": "VLR forums",
              "url": "https://www.vlr.gg/1/x", "text": "Sources: pho to RRQ\nhttps://x.com/a/status/77",
              "posted_at": "2026-12-13T12:20:00.000Z", "echo_of": ["x:77"]}
    same_tick = {**thread, "key": "vlrforum:2", "echo_of": ["vlrforum:1"]}
    fake.source_items["lptransfers"] = [move]
    fake.source_items["vlrforum"] = [thread, same_tick]
    clock.advance(minutes=30)
    run_tick(desk)
    got = desk.store.get(ITEMS, "lptransfers:abc")
    assert (got["status"], got["reason"]) == ("skipped", "already read as x:2132007619179213299")
    assert desk.store.get(ITEMS, "vlrforum:1")["status"] != "skipped"             # x:77 was never read
    assert desk.store.get(ITEMS, "vlrforum:2")["reason"] == "already read as vlrforum:1"


def test_birthday_cards_at_nine_london_once_a_day(desk, fake, clock):
    clock.t = datetime(2026, 12, 16, 8, 58, tzinfo=timezone.utc)
    run_tick(desk)
    assert feed(desk) == []
    clock.t = datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc)
    out = run_tick(desk)
    cards = sorted(feed(desk), key=lambda d: d["caption"])
    # cortezia joined LOUD on 4 Dec 2026 (Liquipedia, the 14 Dec roster check)
    assert [d["caption"] for d in cards] == ["🎂 LOUD 🇧🇷's cortezia 🇧🇷 turns 22 today",
                                             "🎂 NRG 🇺🇸's mada 🇨🇦 turns 23 today"]
    assert out["drafted"] == 2 and lanes(desk)["birthdays"] == "2 birthday cards on 2026-12-16: cortezia, mada."
    card = cards[0]
    stored = get_draft(desk, card["id"])
    assert (stored["lane"], stored["via"]) == ("news", "birthday")
    assert card["column"] == "unsorted" and card["title"] == "cortezia turns 22 today"
    assert stored["photoSubject"] == "cortezia" and stored["photos"]["1"] and stored["photos"]["2"]   # two photos
    assert fake.calls["pick_photos"][-1]["primary"] in ("cortezia", "mada")
    assert card["sources"] == [{"who": "Liquipedia", "lane": "birthday", "url": "https://liquipedia.net/valorant/Cortezia",
                                "aggregator": False}]
    extras = get_extras(desk, card["id"])
    assert extras["item"]["key"] == "birthday:cortezia:2026"
    assert desk.store.get(ITEMS, "birthday:cortezia:2026")["draftId"] == card["id"]
    for minutes in (2, 4, 600):                               # the same London day: nothing new
        clock.t = datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc) + timedelta(minutes=minutes)
        run_tick(desk)
    assert len(feed(desk)) == 2


def test_birthday_cards_can_be_switched_off(desk, fake, clock):
    board.post(desk, "/board/settings", {"birthdaysOn": False})
    clock.t = datetime(2026, 12, 16, 9, 30, tzinfo=timezone.utc)
    run_tick(desk)
    assert feed(desk) == [] and lanes(desk)["birthdays"] == "Off in settings."


def test_a_day_with_no_birthday_says_so(desk, fake, clock):
    clock.t = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
    run_tick(desk)
    assert lanes(desk)["birthdays"] == "No birthday card on 2026-12-14."
    assert feed(desk) == []
