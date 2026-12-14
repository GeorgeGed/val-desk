"""Draft actions and the other writes (BOARD-CONTRACT §1b, §3, §9.13)."""
from __future__ import annotations

from datetime import timedelta

from desk import board
from desk.board import POST_OFF
from desk.drafts import get_draft
from desk.store import QUEUE
from desk.util import iso

from .conftest import make_draft


def act(desk, d, **body):
    return board.post(desk, f"/board/draft/{d['id']}", body)


def test_edit_is_verbatim_and_never_bumps_rev(desk):
    d = make_draft(desk)
    text = "  Fnatic sign Boaster\n\n🇬🇧 big move  \n"
    out = act(desk, d, action="edit", caption=text, sourceReply="[@FNATIC] ", marketLine="")
    assert out["ok"] is True and out["draft"]["id"] == d["id"]
    assert out["draft"]["caption"] == text and out["draft"]["sourceReply"] == "[@FNATIC] "
    assert out["draft"]["rev"] == 1
    stored = get_draft(desk, d["id"])
    assert stored["caption"] == text and stored["edited"] is True


def test_edit_swap_rule(desk):
    d = make_draft(desk, caption="one", captionAlts=["two", "three"])
    out = act(desk, d, action="edit", caption="three")
    assert out["draft"]["caption"] == "three" and out["draft"]["captionAlts"] == ["two", "one"]
    out = act(desk, d, action="edit", caption="four")
    assert out["draft"]["captionAlts"] == ["two", "one"]
    d2 = make_draft(desk, caption="", captionAlts=["alt"])
    out = act(desk, d2, action="edit", caption="alt")
    assert out["draft"]["caption"] == "alt" and out["draft"]["captionAlts"] == []


def test_edit_include_merges(desk):
    d = make_draft(desk, sourceReply="[@FNATIC]", marketLine="Trade on everything VALORANT: polymarket.com/esports/valorant")
    assert board.get(desk, f"/board/draft/{d['id']}")["draft"]["include"] == {"source": True, "market": True}
    out = act(desk, d, action="edit", include={"market": False})
    assert out["draft"]["include"] == {"source": True, "market": False}
    out = act(desk, d, action="edit", include={"source": False})
    assert out["draft"]["include"] == {"source": False, "market": False}
    assert "error" in act(desk, d, action="edit", include={"market": "no"})
    assert act(desk, d, action="edit") == {"error": "Nothing to save."}
    assert "error" in act(desk, d, action="edit", caption=5)


def test_alts_queue_and_pending(desk):
    d = make_draft(desk)
    assert act(desk, d, action="alts") == {"ok": True, "pending": True}
    q = desk.store.get(QUEUE, f"alts-{d['id']}")
    assert q["kind"] == "alts" and q["status"] == "queued"
    assert get_draft(desk, d["id"])["pending"]["alts"] is True


def test_redraw_queues_note_and_cancels_schedule(desk, clock):
    d = make_draft(desk, column="scheduled",
                   posting={"via": "board", "status": "scheduled", "at": iso(clock() + timedelta(hours=1)), "url": ""})
    assert act(desk, d, action="redraw", note="Say it is a loan") == {"ok": True, "pending": True}
    q = desk.store.get(QUEUE, f"redraw-{d['id']}")
    assert q["note"] == "Say it is a loan" and q["status"] == "queued"
    stored = get_draft(desk, d["id"])
    assert stored["column"] == "unsorted" and stored["posting"] is None and stored["rev"] == 1


def test_redraw_and_alts_refused_for_quotes_paused_or_keyless(desk):
    q = make_draft(desk, lane="quote", category="quote")
    assert "error" in act(desk, q, action="redraw")
    assert "error" in act(desk, q, action="alts")
    d = make_draft(desk)
    board.post(desk, "/board/settings", {"paused": True})
    assert "paused" in act(desk, d, action="redraw")["error"]
    board.post(desk, "/board/settings", {"paused": False})
    desk.env["ANTHROPIC_API_KEY"] = ""
    assert "ANTHROPIC_API_KEY" in act(desk, d, action="alts")["error"]


def test_quote_modes(desk):
    full = 'zikz 🇺🇸 on his stream:\n\n"I think this roster can win Masters, honestly no doubt"\n\n[zikz Stream, Dec 12]'
    q = make_draft(desk, lane="quote", category="quote", caption=full, quoteFull=full, quoteMode="full",
                   quoteTrimmable=True)
    act(desk, q, action="edit", caption="short version")
    out = act(desk, q, action="quote", mode="full")
    assert out["draft"]["caption"] == full and out["draft"]["quoteMode"] == "full"
    assert "error" in act(desk, q, action="quote", mode="trim")
    assert "error" in act(desk, q, action="quote")
    assert act(desk, make_draft(desk), action="quote", mode="full") == {"error": "This post has no quote to trim."}


def test_posted_skip_restore_and_schedule_lifecycle(desk, clock):
    d = make_draft(desk)
    at = iso(clock() + timedelta(hours=2))
    out = act(desk, d, action="schedule", at=at)
    assert out["draft"]["column"] == "scheduled"
    assert out["draft"]["posting"] == {"via": "board", "status": "scheduled", "at": at, "url": ""}
    out = act(desk, d, action="unschedule")
    assert out["draft"]["column"] == "unsorted" and out["draft"]["posting"] is None
    act(desk, d, action="schedule", at=at)
    out = act(desk, d, action="posted")
    assert out["draft"]["column"] == "posted" and out["draft"]["posting"]["status"] == "posted"
    out = act(desk, d, action="restore")
    assert out["draft"]["column"] == "unsorted" and out["draft"]["posting"] is None
    act(desk, d, action="schedule", at=at)
    out = act(desk, d, action="skip")
    assert out["draft"]["column"] == "skipped" and out["draft"]["posting"] is None
    assert get_draft(desk, d["id"])["moved"] is True
    assert out["draft"]["rev"] == 1


def test_schedule_checks_the_time(desk, clock):
    d = make_draft(desk)
    assert "error" in act(desk, d, action="schedule", at="tomorrow")
    assert "error" in act(desk, d, action="schedule")
    assert "passed" in act(desk, d, action="schedule", at=iso(clock() - timedelta(hours=1)))["error"]
    ok = act(desk, d, action="schedule", at="2026-12-13T13:30:00+01:00")
    assert ok["draft"]["posting"]["at"] == "2026-12-13T12:30:00.000Z"


def test_post_now_inwork_unknown(desk):
    d = make_draft(desk)
    assert act(desk, d, action="post_now") == {"error": POST_OFF}
    assert act(desk, d, action="inwork")["draft"]["inWorkSince"] == iso(desk.now())
    assert act(desk, d, action="unwork")["draft"]["inWorkSince"] is None
    assert act(desk, d, action="fly") == {"error": "Unknown action: fly."}
    assert board.post(desk, "/board/draft/12345", {"action": "skip"}) == {"error": "Draft 12345 not found."}
    assert board.post(desk, f"/board/draft/{d['id']}", {}) == {"error": "Send {action}."}


def test_compose(desk):
    out = board.post(desk, "/board/compose", {"text": "Sentinels bench zekken, per sources"})
    assert out["ok"] is True and out["pending"] is True and out["since"] == iso(desk.now())
    queued = desk.store.query(QUEUE, [("status", "==", "queued")])
    assert len(queued) == 1 and queued[0]["kind"] == "compose"
    assert "error" in board.post(desk, "/board/compose", {"text": "short"})
    assert "error" in board.post(desk, "/board/compose", {})


def test_small_writes(desk):
    assert board.post(desk, "/board/login", {"email": "g@example.com", "password": "x"}) == {"token": "val-desk"}
    assert board.post(desk, "/board/trimall") == {"ok": True, "queued": 0, "waiting": 0}
    assert board.post(desk, "/board/results", {"url": "https://www.vlr.gg/1/a"}) == {"ok": True, "queued": True}
    assert "error" in board.post(desk, "/board/results", {"url": "https://example.com/1/a"})
    assert board.post(desk, "/board/tier2", {"storyId": 1}) == {"ok": False, "note": "Tier 2 is off in this beta."}
    assert board.post(desk, "/board/playbook", {"notes": "n"}) == {"ok": True, "notes": "n", "playbook": None}
    assert "error" in board.post(desk, "/board/playbook", {})
    assert "error" in board.post(desk, "/board/sources", {"key": "x:VALORANT"})
    assert "error" in board.post(desk, "/board/sources", {"key": "x:nobody", "on": True})


def test_settings_writes(desk):
    out = board.post(desk, "/board/settings", {"linksOff": True})
    assert out["settings"]["linksOff"] is True
    out = board.post(desk, "/board/settings", {"famousTeams": ["Fnatic", " Sentinels ", ""]})
    assert out["settings"]["famousTeams"] == ["Fnatic", "Sentinels"]
    assert "error" in board.post(desk, "/board/settings", {"hypeStars": 9})
    assert "error" in board.post(desk, "/board/settings", {"mapPicks": "sometimes"})
    assert "error" in board.post(desk, "/board/settings", {"nope": 1})
    out = board.post(desk, "/board/settings", {"capUsd": 2.5})
    assert out["settings"]["capUsd"] == 2.5
    assert board.get(desk, "/board/health")["cap"] == 2.5
