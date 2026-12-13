"""Quote ingest: draft fields, idempotence, and George's changes are never overwritten."""
from __future__ import annotations

import base64
import re
from urllib.parse import parse_qs, urlsplit

from desk import board
from desk.drafts import get_draft
from desk.ingest import byline_title, ingest_quotes, vod_with_time

from .conftest import JPEG, PNG

TEXT = ('🎙️ zikz 🇺🇸 on Sentinels\' new roster:\n\n"I think this roster can actually win Masters, I really do"'
        '\n\n[zikz Stream, Dec 12]')


def card(cid="a1b2c3d4e5f6", text=TEXT, vod="https://www.twitch.tv/videos/2345678901", at=3725, photos=2):
    return {"id": cid, "speaker": "zikzlol", "text": text, "vod": vod, "at": at, "date": "2026-12-12",
            "subjects": ["zikz", "team:Sentinels"], "about": "roster", "notes": ["good one"],
            "photos": [base64.b64encode(JPEG if i == 0 else PNG).decode() for i in range(photos)]}


def drafts(desk):
    return board.get(desk, "/board/feed")["drafts"]


def test_creates_quote_drafts(desk):
    yt = card("0000000000aa", vod="https://www.youtube.com/watch?v=dQw4w9WgXcQ", at=95)
    status, out = ingest_quotes(desk, {"day": "2026-12-12", "cards": [card(), yt]})
    assert status == 200 and (out["created"], out["updated"], out["unchanged"]) == (2, 0, 0)
    d = [x for x in drafts(desk) if x["id"] == out["drafts"]["a1b2c3d4e5f6"]][0]
    assert d["category"] == "quote" and d["label"] == "QUOTE" and d["format"] == "two_image"
    assert d["caption"] == TEXT and d["quoteMode"] == "full" and d["quoteTrimmable"] is True
    assert d["column"] == "unsorted" and d["kind"] == "new" and d["rev"] == 1
    assert re.search(r'\n\s*\n"[\s\S]{20,}"', d["caption"])           # the board's quote detection
    assert d["title"] == "zikz 🇺🇸 on Sentinels' new roster"
    assert d["photoSubject"] == "zikz" and d["secondSubject"] == "Sentinels"
    assert d["sources"] == [{"who": "zikzlol", "lane": "twitch", "url": "https://www.twitch.tv/videos/2345678901?t=3725s",
                             "aggregator": False}]
    assert d["hasImages"] is True and d["imgV"] == "1" and d.get("imgMsg", "") == ""      # lean feed drops ""
    assert d["marketLine"] == "Trade on everything VALORANT: polymarket.com/esports/valorant"
    assert d["marketUrl"] == "https://polymarket.com/esports/valorant"
    assert isinstance(d["id"], int) and isinstance(d["storyId"], int)
    assert board.image(desk, f"/board/img/{d['id']}/1")[0] == (JPEG, "image/jpeg")
    assert board.image(desk, f"/board/img/{d['id']}/2", {"s": "thumb"})[0] == (PNG, "image/png")
    assert desk.images.exists("q/a1b2c3d4e5f6/1.jpg") and desk.images.exists("q/a1b2c3d4e5f6/2.png")
    y = [x for x in drafts(desk) if x["id"] == out["drafts"]["0000000000aa"]][0]
    url = y["sources"][0]["url"]
    assert y["sources"][0]["lane"] == "podcast"
    assert parse_qs(urlsplit(url).query) == {"v": ["dQw4w9WgXcQ"], "t": ["95s"]}


def test_same_cards_twice_change_nothing(desk):
    ingest_quotes(desk, {"day": "2026-12-12", "cards": [card(), card("bbbbbbbbbbbb")]})
    before = {d["id"]: d for d in drafts(desk)}
    status, out = ingest_quotes(desk, {"day": "2026-12-12", "cards": [card(), card("bbbbbbbbbbbb")]})
    assert (out["created"], out["updated"], out["unchanged"]) == (0, 0, 2)
    after = {d["id"]: d for d in board.get(desk, "/board/feed")["drafts"]}
    assert after == before


def test_changed_card_updates_in_place(desk):
    _, first = ingest_quotes(desk, {"day": "d", "cards": [card()]})
    new_text = TEXT.replace("Masters", "Champions")
    _, out = ingest_quotes(desk, {"day": "d", "cards": [card(text=new_text)]})
    assert out["updated"] == 1 and out["drafts"] == first["drafts"]
    d = drafts(desk)[0]
    assert d["caption"] == new_text and d["rev"] == 2 and d["imgV"] == "2" and len(drafts(desk)) == 1
    assert board.image(desk, f"/board/img/{d['id']}/1")[0] == (JPEG, "image/jpeg")


def test_georges_changes_win(desk):
    _, out = ingest_quotes(desk, {"day": "d", "cards": [card(), card("cccccccccccc")]})
    edited, moved = out["drafts"]["a1b2c3d4e5f6"], out["drafts"]["cccccccccccc"]
    board.post(desk, f"/board/draft/{edited}", {"action": "edit", "caption": "my words"})
    board.post(desk, f"/board/draft/{moved}", {"action": "skip"})
    changed = TEXT.replace("Masters", "Champions")
    _, again = ingest_quotes(desk, {"day": "d", "cards": [card(text=changed), card("cccccccccccc", text=changed)]})
    assert again["kept"] == 2 and again["updated"] == 0
    assert get_draft(desk, edited)["caption"] == "my words"
    assert get_draft(desk, moved)["caption"] == TEXT and get_draft(desk, moved)["column"] == "skipped"
    _, third = ingest_quotes(desk, {"day": "d", "cards": [card(text=changed)]})
    assert third["unchanged"] == 1


def test_limits_and_bad_cards(desk):
    assert ingest_quotes(desk, {"day": "d", "cards": [card(f"{i:012x}") for i in range(26)]})[0] == 413
    assert ingest_quotes(desk, {"cards": "nope"})[0] == 400
    assert ingest_quotes(desk, [])[0] == 400
    status, out = ingest_quotes(desk, {"day": "d", "cards": [{"id": "../etc", "text": "x"}, card(text=""), card("dddddddddddd", photos=0)]})
    assert status == 200 and out["failed"] == 2 and out["created"] == 1
    d = drafts(desk)[0]
    assert d["hasImages"] is False and d["imgMsg"] == "No photo came with this quote card."


def test_vod_helpers():
    assert vod_with_time("https://youtu.be/abc?t=10", "42") == "https://youtu.be/abc?t=42s"
    assert vod_with_time("twitch.tv/videos/1", 7.9) == "https://twitch.tv/videos/1?t=7s"
    assert vod_with_time("", 5) == ""
    assert byline_title("🎙️ aspas 🇧🇷 on Leviatán:\n\n\"...\"") == "aspas 🇧🇷 on Leviatán"
