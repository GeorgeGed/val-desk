"""What the desk page needs from the engine (docs/lanes/page.md): `lane` on every feed row, one feed
per lane (/board/feed?lane=), the "copied" and "link" marks, and photos as JSON through board_get
(/board/img64)."""
from __future__ import annotations

import base64
import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

import app as engine_app
from desk import board, feed as desk_feed
from desk.drafts import DESK_LANES, desk_lane, get_draft, lane_name, slot_with_bytes
from desk.util import compact_json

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


# ── one feed per lane ─────────────────────────────────────────────────────────
def two_per_lane(desk) -> dict[str, list[int]]:
    """Two unsorted drafts in every tab."""
    kinds = (("news", {}), ("results", {"lane": "results"}), ("stats", {"lane": "stats"}),
             ("clips", {"lane": "clips"}), ("quotes", {"category": "quote"}))
    return {lane: [make_draft(desk, **fields)["id"] for _ in range(2)] for lane, fields in kinds}


def test_lane_names():
    assert [lane_name(v) for v in ("news", "Quotes", "quote", "result", "stat", "clip")] == [
        "news", "quotes", "quotes", "results", "stats", "clips"]
    assert lane_name("x") == lane_name("") == lane_name(None) == ""


def test_lane_feed_sends_one_lane_and_says_which(desk):
    ids = two_per_lane(desk)
    for lane, want in ids.items():
        out = board.get(desk, "/board/feed", {"days": "2", "lane": lane})
        assert out["lane"] == lane
        assert sorted(d["id"] for d in out["drafts"]) == sorted(want)
        assert {d["lane"] for d in out["drafts"]} == {lane}
        assert out["counts"]["unsorted"] == 2 and sum(out["counts"].values()) == 2
        assert "trimmed" not in out


def test_feed_without_a_lane_is_unchanged(desk):
    ids = two_per_lane(desk)
    out = board.get(desk, "/board/feed", {"days": "2"})
    assert "lane" not in out
    assert sorted(d["id"] for d in out["drafts"]) == sorted(i for v in ids.values() for i in v)
    assert out == desk_feed.build_feed(desk, 2, desk.settings())
    assert board.get(desk, "/board/feed?days=2&lane=") is out          # a blank lane is the whole feed


def test_lane_feed_names_and_unknown_lanes(desk):
    make_draft(desk, category="quote")
    assert board.get(desk, "/board/feed", {"lane": "quote"})["lane"] == "quotes"
    assert board.get(desk, "/board/feed?lane=%20Quotes%20")["lane"] == "quotes"
    assert board.get(desk, "/board/feed", {"lane": "memes"}) == {
        "error": "Unknown lane: memes. Lanes: news, results, stats, clips, quotes."}


def test_quotes_cannot_push_the_news_out(desk, monkeypatch):
    news = [make_draft(desk, caption="y" * 450)["id"] for _ in range(3)]
    for _ in range(40):
        make_draft(desk, category="quote", caption="x" * 400)
    monkeypatch.setattr(desk_feed, "BUDGET_BYTES", 15_000)
    monkeypatch.setattr(desk_feed, "PER_COLUMN_FIRST", 3)
    whole = board.get(desk, "/board/feed", {"days": "2"})
    assert whole["trimmed"] > 0 and not set(news) & {d["id"] for d in whole["drafts"]}    # the old way
    one = board.get(desk, "/board/feed", {"days": "2", "lane": "news"})
    assert sorted(d["id"] for d in one["drafts"]) == sorted(news) and "trimmed" not in one
    quotes = board.get(desk, "/board/feed", {"days": "2", "lane": "quotes"})
    assert 0 < quotes["trimmed"] == 40 - len(quotes["drafts"])
    assert len(compact_json(quotes).encode("utf-8")) <= 15_000 + 300        # the budget holds per lane


def test_lane_feeds_share_one_read_of_the_drafts(desk, monkeypatch):
    two_per_lane(desk)
    reads: list[int] = []
    real = desk_feed._rows
    monkeypatch.setattr(desk_feed, "_rows", lambda d, days: reads.append(days) or real(d, days))
    for lane in DESK_LANES:
        board.get(desk, "/board/feed", {"days": "2", "lane": lane})
    assert reads == [2]
    first = board.get(desk, "/board/feed", {"days": "2", "lane": "news"})
    assert board.get(desk, "/board/feed", {"days": "2", "lane": "news"}) is first      # cached until a change
    make_draft(desk)
    assert len(board.get(desk, "/board/feed", {"days": "2", "lane": "news"})["drafts"]) == 3
    assert reads == [2, 2]
    board.get(desk, "/board/feed", {"days": "2"})                                       # the whole feed reads alone
    assert reads == [2, 2, 2]


def test_lane_feeds_asked_together_read_once(desk, monkeypatch):
    two_per_lane(desk)
    reads: list[int] = []
    real = desk_feed._rows

    def slow(d, days):
        reads.append(days)
        time.sleep(0.05)
        return real(d, days)

    monkeypatch.setattr(desk_feed, "_rows", slow)
    with ThreadPoolExecutor(len(DESK_LANES)) as pool:
        outs = list(pool.map(lambda lane: board.get(desk, "/board/feed", {"days": "2", "lane": lane}), DESK_LANES))
    assert reads == [2]
    assert [o["lane"] for o in outs] == list(DESK_LANES)
    assert all(len(o["drafts"]) == 2 for o in outs)


def test_lane_feed_through_the_connector(client, desk):
    two_per_lane(desk)
    out = payload(call(client, "board_get", {"path": "/board/feed", "query": {"days": "2", "lane": "stats"}}))
    assert out["lane"] == "stats" and len(out["drafts"]) == 2
    out = payload(call(client, "board_get", {"path": "/board/feed?days=2&lane=clips"}))
    assert out["lane"] == "clips" and {d["lane"] for d in out["drafts"]} == {"clips"}
