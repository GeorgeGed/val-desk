"""Intake phase 7: newsCatchupUntil, the first day on the X API (news up to 24 h old is drafted until then)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from desk import board
from desk.settings import clean_value, desk_config, news_max_age
from desk.store import ITEMS
from desk.util import iso, utcnow


def test_the_setting_takes_a_utc_time_or_nothing():
    assert clean_value("newsCatchupUntil", "2026-12-20T18:00:00Z") == ("2026-12-20T18:00:00Z", None)
    assert clean_value("newsCatchupUntil", "2026-12-20T19:00:00+01:00") == ("2026-12-20T18:00:00Z", None)
    assert clean_value("newsCatchupUntil", "") == ("", None)
    assert clean_value("newsCatchupUntil", None) == ("", None)
    for bad in ("tomorrow", "2026-12-20", 24, True):
        assert clean_value("newsCatchupUntil", bad)[1] == ("newsCatchupUntil must be a UTC time like "
                                                           "2026-12-20T18:00:00Z, or empty for off.")
    far = (utcnow() + timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert clean_value("newsCatchupUntil", far)[1] == "newsCatchupUntil must be within 7 days."


def test_the_age_limit_is_24_hours_until_the_time_then_the_setting_again():
    now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
    on = {"newsMaxAgeHours": 12, "newsCatchupUntil": "2026-12-20T18:00:00Z"}
    assert news_max_age(on, now) == 24.0
    assert news_max_age(on, now + timedelta(hours=6)) == 12.0              # the time itself: over
    assert news_max_age({**on, "newsMaxAgeHours": 36}, now) == 36.0      # never shorter than the setting
    assert news_max_age({**on, "newsCatchupUntil": ""}, now) == 12.0
    assert news_max_age(on) == 12.0                                       # no clock: the setting alone
    assert desk_config(on, 0.0, now)["news_max_age_hours"] == 24.0
    assert desk_config(on, 0.0)["news_max_age_hours"] == 12.0


def test_a_tick_in_the_catch_up_drafts_a_20_hour_old_post_and_one_after_it_does_not(desk, fake, clock):
    from desk.tick import run_tick
    until = clock() + timedelta(hours=24)
    got = board.post(desk, "/board/settings", {"newsCatchupUntil": iso(until)})
    assert got["settings"]["newsCatchupUntil"] == until.strftime("%Y-%m-%dT%H:%M:%SZ")
    fake.x_items = [fake.item(1, "Fnatic sign Boaster", posted_at=iso(clock() - timedelta(hours=20))),
                    fake.item(2, "Fnatic sign Chronicle", posted_at=iso(clock() - timedelta(hours=25)))]
    run_tick(desk)
    items = {r["_id"]: r for r in desk.store.query(ITEMS, [])}
    assert items["x:2"]["reason"] == "stale: 25h old"
    assert fake.calls["triage"] == [["x:1"]] and [c["key"] for c in fake.calls["write_draft"]] == ["x:1"]
    clock.advance(hours=25)
    fake.x_items = [fake.item(3, "Fnatic sign Alfajer", posted_at=iso(clock() - timedelta(hours=13)))]
    run_tick(desk)
    items = {r["_id"]: r for r in desk.store.query(ITEMS, [])}
    assert (items["x:3"]["status"], items["x:3"]["reason"]) == ("skipped", "stale: 13h old")
    assert board.get(desk, "/board/settings")["settings"]["newsCatchupUntil"] == until.strftime("%Y-%m-%dT%H:%M:%SZ")
