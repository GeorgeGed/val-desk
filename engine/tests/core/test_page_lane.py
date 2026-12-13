"""What the desk page needs from the engine (docs/lanes/page.md): `lane` on every feed row, the
"copied" and "link" marks, and photos as JSON through board_get (/board/img64)."""
from __future__ import annotations

import base64
import json

import pytest

import app as engine_app
from desk import board
from desk.drafts import DESK_LANES, desk_lane, get_draft, slot_with_bytes

from .conftest import JPEG, make_draft
from .test_http import call, payload


def feed_row(desk, draft_id):
    rows = [d for d in board.get(desk, "/board/feed", {"days": "3"})["drafts"] if d["id"] == draft_id]
    assert len(rows) == 1
    return rows[0]


def act(desk, d, **body):
    return board.post(desk, f"/board/draft/{d['id']}", body)


# ── lane ──────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("doc, lane", [
    ({"lane": "results"}, "results"),
    ({"lane": "Stats"}, "stats"),
    ({"lane": "clips", "category": "quote"}, "clips"),        # a data lane's own lane wins
    ({"lane": "news", "category": "quote"}, "news"),
    ({"lane": "quote", "category": "quote"}, "quotes"),       # quote ingest stores lane "quote"
    ({"lane": "result"}, "results"),
    ({"lane": "x", "category": "roster"}, "news"),            # older news drafts keep their source lane
    ({"lane": "rss", "category": "official"}, "news"),
    ({"lane": "manual", "category": "drama"}, "news"),
    ({"lane": "lead", "category": "update"}, "news"),
    ({"lane": "x", "category": "result"}, "results"),
    ({"lane": "x", "category": "schedule"}, "results"),
    ({"lane": "x", "format": "result"}, "results"),
    ({"lane": "x", "category": "stats"}, "stats"),
    ({"lane": "x", "category": "meme"}, "stats"),
    ({"lane": "x", "category": "clip"}, "clips"),
    ({"lane": "x", "hasVideo": True}, "clips"),
    ({"category": "quote"}, "quotes"),
    ({}, "news"),
])
def test_desk_lane(doc, lane):
    assert desk_lane(doc) == lane
    assert lane in DESK_LANES


def test_feed_rows_carry_lane(desk):
    news = make_draft(desk)
    quote = make_draft(desk, lane="quote", category="quote", label="QUOTE")
    result = make_draft(desk, lane="results", category="result")
    assert feed_row(desk, news["id"])["lane"] == "news"
    assert feed_row(desk, quote["id"])["lane"] == "quotes"
    assert feed_row(desk, result["id"])["lane"] == "results"
    assert board.get(desk, f"/board/draft/{news['id']}")["draft"]["lane"] == "news"
    # the marks stay out of the feed until they are set
    row = feed_row(desk, news["id"])
    assert "copiedAt" not in row and "linkLine" not in row and "linkAt" not in row


# ── copied ────────────────────────────────────────────────────────────────────
def test_copied_marks_the_draft_without_moving_it(desk, clock):
    d = make_draft(desk)
    out = act(desk, d, action="copied")
    assert out["ok"] is True and out["draft"]["id"] == d["id"]
    first = out["draft"]["copiedAt"]
    assert first == "2026-12-13T12:00:00.000Z" and out["draft"]["column"] == "unsorted"
    clock.advance(minutes=5)
    again = act(desk, d, action="copied")["draft"]
    assert again["copiedAt"] == "2026-12-13T12:05:00.000Z" and again["rev"] == 1
    stored = get_draft(desk, d["id"])
    assert stored["copies"] == 2 and stored["column"] == "unsorted" and not stored.get("edited")
    assert feed_row(desk, d["id"])["copiedAt"] == "2026-12-13T12:05:00.000Z"


def test_copied_then_posted_then_restore(desk):
    d = make_draft(desk)
    act(desk, d, action="copied")
    assert act(desk, d, action="posted")["draft"]["column"] == "posted"
    back = act(desk, d, action="restore")["draft"]
    assert back["column"] == "unsorted" and back["copiedAt"]


# ── link ──────────────────────────────────────────────────────────────────────
def test_link_is_kept_and_replaced(desk, clock):
    d = make_draft(desk, caption="NEW 🚨: Fnatic sign Boaster\n\n[@FNATIC]")
    line = "Predict roster moves: polymarket.com/r/Ab12Cd3"
    out = act(desk, d, action="link", line=line, url="https://polymarket.com/r/Ab12Cd3",
              destination="https://polymarket.com/esports/valorant/props")
    assert out["ok"] is True
    assert out["draft"]["linkLine"] == line and out["draft"]["linkAt"] == "2026-12-13T12:00:00.000Z"
    assert out["draft"]["caption"] == "NEW 🚨: Fnatic sign Boaster\n\n[@FNATIC]"      # the caption is never touched
    clock.advance(minutes=1)
    newer = "Trade on everything VALORANT: polymarket.com/r/Zz99"
    act(desk, d, action="link", line=newer, url="https://polymarket.com/r/Zz99")
    row = feed_row(desk, d["id"])
    assert row["linkLine"] == newer and row["linkAt"] == "2026-12-13T12:01:00.000Z"
    stored = get_draft(desk, d["id"])
    assert [x["line"] for x in stored["links"]] == [line, newer]
    assert not stored.get("edited")
    cleared = act(desk, d, action="link", line="", url="")["draft"]
    assert "linkLine" not in cleared and "linkAt" not in cleared
    assert len(get_draft(desk, d["id"])["links"]) == 2          # the history keeps every minted link


def test_link_history_keeps_the_last_ten(desk):
    d = make_draft(desk)
    for n in range(14):
        act(desk, d, action="link", line=f"Trade on everything VALORANT: polymarket.com/r/L{n}",
            url=f"https://polymarket.com/r/L{n}")
    links = get_draft(desk, d["id"])["links"]
    assert len(links) == 10 and links[-1]["url"] == "https://polymarket.com/r/L13"


@pytest.mark.parametrize("body", [
    {},
    {"line": 5, "url": "https://polymarket.com/r/A"},
    {"line": "Trade on everything VALORANT: polymarket.com/esports/valorant", "url": "https://polymarket.com/esports"},
    {"line": "Trade on everything VALORANT:\npolymarket.com/r/A", "url": "https://polymarket.com/r/A"},
    {"line": "x" * 290 + " polymarket.com/r/A", "url": "https://polymarket.com/r/A"},
    {"line": "Trade: polymarket.com/r/A", "url": None},
])
def test_link_refuses_what_is_not_a_link_line(desk, body):
    d = make_draft(desk)
    out = act(desk, d, action="link", **body)
    assert set(out) == {"error"}
    assert "linkLine" not in get_draft(desk, d["id"])


def test_marks_on_a_missing_draft(desk):
    assert board.post(desk, "/board/draft/999", {"action": "copied"}) == {"error": "Draft 999 not found."}


# ── photos as JSON ────────────────────────────────────────────────────────────
def draft_with_photos(desk, full: bytes, thumb: bytes | None = None):
    d = make_draft(desk)
    did = d["id"]
    fk, tk = f"img/{did}/1-1-full.jpg", f"img/{did}/1-1-thumb.jpg"
    desk.images.put(fk, full, "image/jpeg")
    if thumb is not None:
        desk.images.put(tk, thumb, "image/jpeg")
    photos = {"1": slot_with_bytes("upload", 1, fk, tk if thumb is not None else fk), "2": None}
    stored = get_draft(desk, did)
    stored["photos"] = photos
    desk.store.set("drafts", str(did), stored)
    return d


def joined(desk, draft_id, slot="1", **q):
    first = board.get(desk, f"/board/img64/{draft_id}/{slot}", q)
    parts = [first]
    for n in range(1, first["parts"]):
        parts.append(board.get(desk, f"/board/img64/{draft_id}/{slot}", {**q, "part": str(n)}))
    assert [p["part"] for p in parts] == list(range(first["parts"]))
    return first, base64.b64decode("".join(p["data"] for p in parts))


def test_img64_thumb_is_one_part(desk):
    thumb = JPEG + b"t" * 40_000
    d = draft_with_photos(desk, JPEG + b"f" * 100_000, thumb)
    first, data = joined(desk, d["id"], s="thumb")
    assert first["parts"] == 1 and first["mime"] == "image/jpeg" and first["bytes"] == len(thumb)
    assert data == thumb


def test_img64_full_comes_in_parts_that_decode_alone(desk, monkeypatch):
    full = JPEG + bytes(range(256)) * 1000                 # ~256 KB: more than one 300,000-character part
    d = draft_with_photos(desk, full, JPEG)
    first, data = joined(desk, d["id"])
    assert first["parts"] == 2 and data == full
    for part in range(2):
        got = board.get(desk, f"/board/img64/{d['id']}/1", {"part": str(part)})
        assert len(got["data"]) <= board.IMG64_PART and len(got["data"]) % 4 == 0
        base64.b64decode(got["data"], validate=True)       # every part decodes on its own
    monkeypatch.setattr(board, "IMG64_PART", 40_000)
    first, data = joined(desk, d["id"])
    assert first["parts"] == 9 and data == full


def test_img64_answers_stay_under_the_connector_budget(desk):
    full = JPEG + b"\x7f" * (300 * 1024 - len(JPEG))       # the largest full photo shrink.serve sends as stored
    d = draft_with_photos(desk, full, JPEG)
    for part in range(2):
        answer = json.dumps(board.get(desk, f"/board/img64/{d['id']}/1", {"part": str(part)}))
        assert len(answer.encode()) < 310_000


def test_img64_missing_and_bad_parts(desk):
    d = make_draft(desk)
    assert board.get(desk, f"/board/img64/{d['id']}/1") == {"missing": True, "reason": "No image 1 for this draft."}
    assert board.get(desk, "/board/img64/999/1") == {"missing": True, "reason": "Draft 999 not found."}
    assert board.get(desk, f"/board/img64/{d['id']}/3") == {"missing": True, "reason": "Image slot must be 1 or 2."}
    p = draft_with_photos(desk, JPEG, JPEG)
    assert "error" in board.get(desk, f"/board/img64/{p['id']}/1", {"part": "1"})
    assert "error" in board.get(desk, f"/board/img64/{p['id']}/1", {"part": "-1"})
    # the page's cache-buster is ignored
    assert board.get(desk, f"/board/img64/{p['id']}/1", {"v": "1.2"})["data"] == base64.b64encode(JPEG).decode()


@pytest.fixture
def client(engine_http, desk):
    engine_app.set_desk(desk)
    yield engine_http
    engine_app.set_desk(None)


def test_img64_and_marks_through_the_connector(client, desk):
    d = draft_with_photos(desk, JPEG + b"f" * 1000, JPEG + b"t" * 100)
    got = payload(call(client, "board_get", {"path": f"/board/img64/{d['id']}/1", "query": {"s": "thumb"}}))
    assert base64.b64decode(got["data"]) == JPEG + b"t" * 100 and got["parts"] == 1
    out = payload(call(client, "board_post", {"path": f"/board/draft/{d['id']}", "body": {"action": "copied"}}))
    assert out["ok"] is True and out["draft"]["copiedAt"] and out["draft"]["lane"] == "news"
    feed = payload(call(client, "board_get", {"path": "/board/feed", "query": {"days": "2"}}))
    assert {r["lane"] for r in feed["drafts"]} == {"news"}
