"""End to end for the Clips lane: the REAL tick, news port, Claude client, Flickr picker, Mac helper client
and MCP endpoint, with only the network faked (tests/e2e/test_tick_e2e.py's Net, plus X video posts,
X's video CDN and the clip judge's Claude answers).

What George does with a clip card, over the wire: read the feed, fetch every part of the video through
board_get the way the artifact does (MCP tools/call over HTTP), and get image 2 from the Mac helper.
"""
from __future__ import annotations

import base64
import io
import json
import re
from datetime import timedelta

import pytest
import requests

import app as engine_app
import news.claude
import news.lpphotos
import news.photos
import news.x
from desk.context import Desk
from desk.drafts import get_draft
from desk.images import MemoryImages
from desk.store import MemoryStore
from desk.tick import run_tick
from tests.e2e import test_tick_e2e as base
from tests.news.conftest import FakeResponse, claude_answer

MEDIA = "2098100000000000001"
VIDEO_URL = f"https://video.twimg.com/amplify_video/{MEDIA}/vid/avc1/1280x720/clutch720.mp4?tag=14"
LOW_URL = f"https://video.twimg.com/amplify_video/{MEDIA}/vid/avc1/640x360/clutch360.mp4?tag=14"
POSTER_URL = f"https://pbs.twimg.com/amplify_video_thumb/{MEDIA}/img/clutch.jpg"
MP4 = b"\x00\x00\x00\x20ftypisom\x00\x00\x02\x00isomiso2avc1mp41" + bytes(range(256)) * 4500     # ~1.15 MB
CLIP_ID = "2098100000000000777"


def poster_jpeg() -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (1280, 720), (200, 40, 60)).save(buf, "JPEG", quality=85)
    return buf.getvalue()


class Stream:
    """requests' streamed response: headers, iter_content, close."""

    def __init__(self, status: int, body: bytes) -> None:
        self.status_code = status
        self._body = self.content = body
        self.headers = {"content-length": str(len(body)), "content-type": "video/mp4"}

    def iter_content(self, chunk_size: int = 1):
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i:i + chunk_size]

    def close(self) -> None:
        pass


class ClipNet(base.Net):
    def __init__(self, clock) -> None:
        super().__init__(clock)
        at = clock() - timedelta(minutes=50)
        self.clip_tweets = [{
            "type": "tweet", "id": CLIP_ID, "url": f"https://x.com/FNATIC/status/{CLIP_ID}",
            "text": "VEQAJ 1V3 TO CLOSE IT OUT 🤯 @VeqajVLR https://t.co/abc", "likeCount": 4100, "retweetCount": 380,
            "quoteCount": 60, "viewCount": 210000, "createdAt": base.x_time(at), "lang": "en", "isReply": False,
            "isRetweet": False, "author": {"userName": "FNATIC", "name": "FNATIC", "followers": 1655575},
            "extendedEntities": {"media": [{
                "type": "video", "id_str": MEDIA, "media_url_https": POSTER_URL,
                "expanded_url": f"https://x.com/FNATIC/status/{CLIP_ID}/video/1",
                "original_info": {"width": 1280, "height": 720},
                "video_info": {"duration_millis": 21478, "variants": [
                    {"content_type": "application/x-mpegURL", "url": f"https://video.twimg.com/amplify_video/{MEDIA}/pl/a.m3u8"},
                    {"content_type": "video/mp4", "bitrate": 832000, "url": LOW_URL},
                    {"content_type": "video/mp4", "bitrate": 2176000, "url": VIDEO_URL}]}}]}}]
        self.cdn = {VIDEO_URL: MP4, POSTER_URL: poster_jpeg()}
        self.views = {CLIP_ID: (210000, 4100, 380)}      # what the views lookup answers: views, likes, reposts

    def get(self, url, params=None, headers=None, timeout=None, **kw):
        if url.startswith(("https://video.twimg.com/", "https://pbs.twimg.com/")):
            self.log.append(("cdn", url))
            assert kw.get("stream") is True and timeout
            body = self.cdn.get(url)
            return Stream(200, body) if body is not None else Stream(404, b"")
        if url.startswith(news.lpphotos.API):                         # the photos lane's stand-in lookup
            self.log.append(("liquipedia", url))
            return Stream(200, json.dumps({"query": {"pages": {}}}).encode())   # no page: no stand-in photo
        return super().get(url, params=params, headers=headers, timeout=timeout, **kw)

    def _x(self, url, params, headers):
        if url == news.x.TWEETS_URL and set(str(params.get("tweet_ids") or "").split(",")) <= set(self.views):
            return self._x_views(url, params, headers)
        return super()._x(url, params, headers)

    def _x_views(self, url, params, headers):
        """The Clips lane's views lookup (desk/clips.py lookup): at most 50 ids a call, comma-separated."""
        ids = params["tweet_ids"].split(",")
        self.log.append(("x_views", params["tweet_ids"]))
        assert headers.get("X-API-Key") == base.ENV["TWITTERAPI_KEY"] and 1 <= len(ids) <= 50
        got = [{"type": "tweet", "id": i, "viewCount": self.views[i][0], "likeCount": self.views[i][1],
                "retweetCount": self.views[i][2]} for i in ids if i in self.views]
        return FakeResponse(200, {"tweets": got, "status": "success", "msg": "success"})

    def _x_clips(self, url, params, headers):
        super()._x_clips(url, params, headers)                     # logs, checks the key, the URL and the size
        query = params["query"]
        since = int(re.search(r"since_time:(\d+)", query).group(1))
        handles = {h.lower() for h in re.findall(r"from:(\w+)", query)}
        got = [t for t in self.clip_tweets if base.created(t) >= since
               and (not handles or t["author"]["userName"].lower() in handles)]
        return FakeResponse(200, {"tweets": got, "has_next_page": False, "next_cursor": ""})

    def post(self, url, data=None, headers=None, timeout=None, **kw):
        if url == news.claude.API_URL:
            body = json.loads(data)
            if [t["name"] for t in body["tools"]] == ["clip_verdicts"]:
                assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
                content = body["messages"][0]["content"]
                rows = json.loads(content[0]["text"].split("\n", 1)[1])
                frames = [b for b in content if b["type"] == "image"]
                assert len(frames) == sum(1 for r in rows if r["frame"])
                assert all(b["source"]["media_type"] == "image/jpeg" for b in frames)
                self.claude.append(("clip_verdicts", rows))
                self.log.append(("claude", "clip_verdicts"))
                out = [{"n": r["n"], "game": "VALORANT", "evidence": "VALORANT HUD", "keep": True, "score": 88,
                        "player": "Veqaj", "team": "FNATIC", "play": "clutch",
                        "event": "", "why": "pro clutch on the main stage",
                        "caption": "{{Veqaj}} closes it out with a 1v3 clutch for {{FNATIC}} 🤯"} for r in rows]
                return claude_answer("clip_verdicts", {"clips": out}, model=body["model"])
        return super().post(url, data=data, headers=headers, timeout=timeout, **kw)


@pytest.fixture
def net(monkeypatch) -> ClipNet:
    n = ClipNet(base.Clock(base.T1))
    monkeypatch.setattr(requests, "get", n.get)
    monkeypatch.setattr(requests, "post", n.post)
    monkeypatch.setattr(news.x, "_sleep", n.sleep)
    monkeypatch.setattr(news.x, "_wall", lambda: 1_789_000_050.0)
    monkeypatch.setattr(news.photos, "_sleep", n.sleep)
    monkeypatch.setattr(news.claude, "_sleep", n.sleep)
    return n


@pytest.fixture
def desk(net):
    d = Desk(MemoryStore(), MemoryImages(), dict(base.ENV), clock=net.clock)
    engine_app.set_desk(d)
    yield d
    engine_app.set_desk(None)


def tools_call(client, name: str, args: dict) -> tuple[dict, int]:
    """One MCP tools/call over HTTP, as the artifact sends it: (the JSON payload, bytes on the wire)."""
    r = client.post(f"/mcp/{engine_app.TOKEN}", headers=base.MCP_HEADERS, json={
        "jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": name, "arguments": args}})
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert result["isError"] is False
    [block] = result["content"]
    assert block["type"] == "text"
    return json.loads(block["text"]), len(r.content)


def test_a_clip_post_becomes_a_card_george_can_save_and_paste(net, desk, engine_http):
    client = engine_http
    out = run_tick(desk)
    assert out["clips"] == 1 and out["errors"] == 0
    assert [w for s, w in net.log if s == "cdn"] == [POSTER_URL, VIDEO_URL]  # the frame for the judge, then 720p
    [rows] = [r for t, r in net.claude if t == "clip_verdicts"]
    assert rows[0]["author"] == "@FNATIC" and rows[0]["mentions"] == {"@VeqajVLR": "Veqaj (player)"}
    assert rows[0]["frame"] is True
    assert rows[0]["author_is"] == "the official account of FNATIC" and rows[0]["account"] == "official team account"

    feed, _ = tools_call(client, "board_get", {"path": "/board/feed", "query": {"days": "3"}})
    [card] = [d for d in feed["drafts"] if d.get("lane") == "clips"]
    base.assert_board_draft(card)
    assert card["caption"] == "Veqaj 🇫🇷 closes it out with a 1v3 clutch for FNATIC 🇪🇺 🤯\n\n[@FNATIC]"
    assert card["hasVideo"] is True and card["category"] == "clip" and card["column"] == "unsorted"
    assert card["video"]["bytes"] == len(MP4) and card["video"]["parts"] == 5 and card["video"]["durationMs"] == 21478

    # Save video: every part through board_get, reassembled byte for byte. A full part is 255 KiB of mp4,
    # about 350 KB of base64 on the wire.
    got, sizes = b"", []
    first, size = tools_call(client, "board_get", {"path": f"/board/video/{card['id']}", "query": {"part": "0"}})
    assert {k: first[k] for k in ("mime", "parts", "part", "bytes", "name")} == {
        "mime": "video/mp4", "parts": 5, "part": 0, "bytes": len(MP4), "name": f"val-clip-{card['id']}.mp4"}
    got += base64.b64decode(first["data"])
    sizes.append(size)
    for n in range(1, first["parts"]):
        part, size = tools_call(client, "board_get", {"path": f"/board/video/{card['id']}?part={n}"})
        got += base64.b64decode(part["data"])
        sizes.append(size)
    assert got == MP4 and max(sizes) < 360_000             # under docs/DESIGN.md's "about 400 KB" an answer
    # The page (page/src/core.js joinParts) joins the parts' base64 text and decodes it once, as atob would:
    # strict decoding fails if any part but the last ends in padding.
    texts = [first["data"]] + [tools_call(client, "board_get", {"path": f"/board/video/{card['id']}",
                                                                "query": {"part": str(n)}})[0]["data"]
                               for n in range(1, first["parts"])]
    assert all("=" not in t for t in texts[:-1])
    assert base64.b64decode("".join(texts), validate=True) == MP4

    # Image 1 is the poster frame, already on hand; image 2 is a Riot Flickr photo of Veqaj that the Mac
    # helper downloads, crops 5:7 and uploads through the photo-job API it already uses.
    assert base.image(f"/board/img/{card['id']}/1")[1] == "image/jpeg"
    helper, engine = base.helper_engine(client)
    jobs, malformed = engine.jobs()
    assert malformed == 0
    mine = {j.slot: j for j in jobs if j.draft == str(card["id"])}
    # The Veqaj news card drafted in the same tick holds PHOTO_A and PHOTO_B: the photos lane never shows a
    # frame twice on the desk (desk/photopick.py), so the clip gets the next photo Veqaj passes in, PHOTO_C.
    on_desk = {(s or {}).get("url") for d in desk.store.query("drafts") if d["id"] != card["id"]
               for s in (d.get("photos") or {}).values()}
    assert {base.PHOTO_A["url_k"], base.PHOTO_B["url_k"]} <= on_desk
    assert set(mine) == {"2"} and mine["2"].url == base.PHOTO_C["url_k"]
    assert engine.upload(mine["2"], "thumb", base.THUMB_JPEG) == "ok"
    assert engine.upload(mine["2"], "full", base.FULL_JPEG) == "ok"
    assert base.image(f"/board/img/{card['id']}/2") == (base.FULL_JPEG, "image/jpeg")
    assert get_draft(desk, card["id"])["needsPhotos"] is False

    # The next tick inside ten minutes does not search for clips again; the one after reads on from here.
    n_x = len([1 for s, _ in net.log if s == "x_clips"])
    net.clock.advance(minutes=2)
    run_tick(desk)
    assert len([1 for s, _ in net.log if s == "x_clips"]) == n_x
    net.clock.advance(minutes=9)
    run_tick(desk)
    assert len([1 for s, _ in net.log if s == "x_clips"]) > n_x
    feed, _ = tools_call(client, "board_get", {"path": "/board/feed"})
    assert len([d for d in feed["drafts"] if d.get("lane") == "clips"]) == 1       # never drafted twice
    assert not [1 for s, _ in net.log if s == "x_views"]                          # views: every 20 minutes

    # Twenty minutes on, the views are read again in one lookup, and the card shows them (ROUND2 contract 3).
    first_at = card["viewsAt"]
    assert card["views"] == 210000 and card["likes"] == 4100 and card["reposts"] == 380
    net.views[CLIP_ID] = (262000, 5000, 420)
    net.clock.advance(minutes=11)
    run_tick(desk)
    assert [w for s, w in net.log if s == "x_views"] == [CLIP_ID]
    feed, _ = tools_call(client, "board_get", {"path": "/board/feed", "query": {"lane": "clips"}})
    [card] = feed["drafts"]
    base.assert_board_draft(card)
    assert (card["views"], card["likes"], card["reposts"]) == (262000, 5000, 420)
    assert card["viewsAt"] > first_at and card["viewsPerHour"] > 0
    for coll, docs in desk.store._data.items():
        for doc_id, data in docs.items():
            base.assert_firestore_safe(data, f"{coll}/{doc_id}")
