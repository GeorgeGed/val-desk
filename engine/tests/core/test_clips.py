"""The Clips lane (desk/clips.py): X video posts -> judged -> clip drafts with their mp4, served in parts.

X searches, the CDN and Claude are fakes (tests/core/conftest.py FakeNews, and call_tool below); the
roster is the real bundled one, so flags come from the real index.
"""
from __future__ import annotations

import base64
import io
import json
from datetime import datetime, timedelta, timezone

import pytest

import news.claude
from desk import board
from desk import clips as desk_clips
from desk.drafts import get_draft, get_extras, mutate_draft
from desk.ops import spend_rows_today
from desk.store import CURSORS, ERRORS, QUEUE
from desk.tick import run_tick
from desk.videos import GcsVideos, MemoryVideos, video_key, videos_for
from news.roster import build_roster_index as real_roster_index
from tests.core.conftest import T0, make_draft

MP4 = b"\x00\x00\x00\x20ftypisom\x00\x00\x02\x00isomiso2avc1mp41" + bytes(range(256)) * 3000   # ~768 KB
VID = "https://video.twimg.com/amplify_video/2131945300000000000/vid/avc1/1280x720/zj8viKtdSt_bTyMV.mp4?tag=14"
VID_LOW = "https://video.twimg.com/amplify_video/2131945300000000000/vid/avc1/640x360/low.mp4?tag=14"
VID_1080 = "https://video.twimg.com/amplify_video/2131945300000000000/vid/avc1/1920x1080/big.mp4?tag=14"
POSTER = "https://pbs.twimg.com/amplify_video_thumb/2131945300000000000/img/poster.jpg"


def jpeg(w: int = 1280, h: int = 720) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (40, 60, 90)).save(buf, "JPEG", quality=80)
    return buf.getvalue()


def x_time(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%a %b %d %H:%M:%S +0000 %Y")


def video_tweet(tid: str, author: str, text: str, *, media: str = "2131945300000000000", ms: int = 40780,
                likes: int = 2101, at: datetime | None = None, source: str = "", source_author: str = "",
                variants: list[dict] | None = None, followers: int = 25000, poster: str = POSTER,
                views: int = 146823) -> dict:
    """Shaped like twitterapi.io's advanced_search answer for a native-video post (13 Dec 2026)."""
    at = at or datetime(2026, 12, 13, 10, 52, 36, tzinfo=timezone.utc)
    m = {"type": "video", "id_str": media, "media_key": f"13_{media}", "media_url_https": poster,
         "expanded_url": (f"https://x.com/{source_author}/status/{source}/video/1" if source
                          else f"https://x.com/{author}/status/{tid}/video/1"),
         "original_info": {"height": 720, "width": 1280, "focus_rects": []},
         "video_info": {"duration_millis": ms, "variants": variants if variants is not None else [
             {"content_type": "application/x-mpegURL", "url": f"https://video.twimg.com/amplify_video/{media}/pl/x.m3u8"},
             {"content_type": "video/mp4", "bitrate": 832000, "url": VID_LOW},
             {"content_type": "video/mp4", "bitrate": 2176000, "url": VID},
             {"content_type": "video/mp4", "bitrate": 10368000, "url": VID_1080}]}}
    if source:
        m["source_status_id_str"] = source
    return {"type": "tweet", "id": tid, "url": f"https://x.com/{author}/status/{tid}", "text": text,
            "retweetCount": 176, "replyCount": 40, "likeCount": likes, "quoteCount": 12, "viewCount": views,
            "createdAt": x_time(at), "lang": "en", "isReply": False, "isRetweet": False, "possiblySensitive": False,
            "author": {"userName": author, "name": author, "followers": followers},
            "extendedEntities": {"media": [m]}}


MARTEEN = video_tweet("2131945353964626429", "FNATIC_JP", "THIS. IS. MARTEEN. @imthemarteen https://t.co/5AB7xToSCB")


class FakeJudge:
    """news.claude.call_tool for the clip_verdicts tool: answers by the post's author."""

    def __init__(self) -> None:
        self.calls: list[list[dict]] = []
        self.by_author: dict[str, dict] = {
            "@FNATIC_JP": {"keep": True, "game": "VALORANT", "evidence": "VALORANT HUD and kill feed", "score": 82,
                           "player": "marteen", "team": "FNATIC", "play": "ace",
                           "event": "Red Bull Home Ground",
                           "caption": "{{marteen}} 🇫🇷 drops an ace for {{FNATIC}} at Red Bull Home Ground 🔥",
                           "why": "pro ace at an event"},
        }
        self.default = {"keep": False, "game": "VALORANT", "evidence": "agent skin", "score": 12,
                        "why": "skin showcase, not a clip"}
        self.frames: list[list[bytes]] = []          # per call: the JPEG frames sent, in order
        self.by_text: dict[str, dict] = {}                # a verdict for one post, by its text
        self.systems: list[str] = []                      # per call: the system prompt

    def __call__(self, api_key, *, model, system, user, tool, max_tokens, timeout=90.0, retries=1):
        assert tool["name"] == "clip_verdicts" and "{{" in system and api_key == "sk-ant-test-key-123456"
        assert isinstance(user, list) and user[0]["type"] == "text"
        rows = json.loads(user[0]["text"].split("\n", 1)[1])
        frames = [base64.b64decode(b["source"]["data"]) for b in user[1:] if b["type"] == "image"]
        labels = [b["text"] for b in user[1:] if b["type"] == "text"]
        assert labels == [f"Frame from the video of post n={r['n']}:" for r in rows if r["frame"]]
        assert all(f[:2] == b"\xff\xd8" for f in frames)
        self.calls.append(rows)
        self.frames.append(frames)
        self.systems.append(system)
        out = [{"n": r["n"], **(self.by_text.get(r["text"]) or self.by_author.get(r["author"], self.default))}
               for r in rows]
        return {"clips": out}, {"usd": 0.02, "input_tokens": 1000, "output_tokens": 300, "model": model}


@pytest.fixture
def judge(monkeypatch) -> FakeJudge:
    j = FakeJudge()
    monkeypatch.setattr(news.claude, "call_tool", j)
    return j


@pytest.fixture
def clipdesk(desk, fake, judge):
    desk._idx = real_roster_index(desk.people, desk.teams)       # the real roster: flags are the real ones
    fake.clip_tweets = [MARTEEN]
    fake.clip_files = {VID: MP4, POSTER: jpeg()}
    return desk


def clip_drafts(desk) -> list[dict]:
    return [d for d in board.get(desk, "/board/feed")["drafts"] if d.get("lane") == "clips"]


def lanes(desk) -> dict:
    return {r["lane"]: r["note"] for r in board.get(desk, "/board/health")["lanes"]}


def whole_video(desk, draft_id: int, **q) -> bytes:
    first = board.get(desk, f"/board/video/{draft_id}", {"part": "0", **q})
    assert set(first) >= {"mime", "parts", "part", "data"} and first["mime"] == "video/mp4"
    data = base64.b64decode(first["data"])
    for n in range(1, first["parts"]):
        got = board.get(desk, f"/board/video/{draft_id}?part={n}", q)
        assert got["part"] == n and got["parts"] == first["parts"]
        data += base64.b64decode(got["data"])
    return data


# ── the whole lane through a real tick ────────────────────────────────────────
def test_tick_drafts_a_clip_with_video_poster_and_flickr_photo(clipdesk, fake, judge):
    desk = clipdesk
    out = run_tick(desk)
    assert out["clips"] == 1
    [d] = clip_drafts(desk)
    assert d["category"] == "clip" and d["format"] == "clip" and d["column"] == "unsorted" and d["hasVideo"] is True
    # Flags from the roster (marteen is Czech, not the model's 🇫🇷), the source credit last.
    assert d["caption"] == "marteen 🇨🇿 drops an ace for FNATIC 🇪🇺 at Red Bull Home Ground 🔥\n\n[@FNATIC_JP]"
    assert d["sourceReply"] == "[@FNATIC_JP]" and d["score"] == 8
    assert d["title"] == "marteen 🇨🇿 drops an ace for FNATIC 🇪🇺 at Red Bull Home Ground 🔥"
    assert d["sources"] == [{"who": "FNATIC_JP", "lane": "x", "url": "https://x.com/FNATIC_JP/status/2131945353964626429",
                             "aggregator": False}]
    assert d["marketLine"] == "Trade on everything VALORANT: polymarket.com/esports/valorant"
    assert d["photoSubject"] == "marteen" and d["secondSubject"] == "FNATIC"
    assert d["video"] == {"bytes": len(MP4), "parts": 3, "partBytes": 255 * 1024, "durationMs": 40780, "w": 1280,
                          "h": 720}
    # The poster is fetched once (the judge saw it, then it became image 1); the 720p file (not 360p,
    # not 1080p) went to storage and comes back whole, part by part.
    assert fake.calls["clip_bytes"] == [POSTER, VID]
    [[frame]] = judge.frames
    from PIL import Image
    assert Image.open(io.BytesIO(frame)).size == (1024, 576)          # 1280x720 poster, shrunk for the judge
    doc = get_draft(desk, d["id"])
    assert doc["lane"] == "clips" and doc["video"]["key"] == video_key(d["id"], "2131945300000000000")
    assert whole_video(desk, d["id"]) == MP4
    assert whole_video(desk, d["id"], kb="100") == MP4
    # Image 1 is the poster frame (bytes on hand); image 2 is a Flickr photo the Mac helper fetches.
    assert d["hasImages"] is True
    got, _ = board.image(desk, f"/board/img/{d['id']}/1")
    assert got and got[1] == "image/jpeg"
    assert doc["photos"]["1"]["src"] == "video" and doc["photos"]["2"]["url"].startswith("https://live.staticflickr")
    assert doc["needsPhotos"] is True
    assert fake.calls["pick_photos"][-1]["primary"] == "marteen"
    assert get_extras(desk, d["id"])["candidates"]
    # The judge saw the handle resolved to the player, and the strongest label among the searches that
    # found the post (the fake answers every search with it, the league one included).
    [rows] = judge.calls
    assert rows[0]["mentions"] == {"@imthemarteen": "marteen (player)"}
    assert rows[0]["account"] == "official league account"
    assert "https://t.co" not in rows[0]["text"]
    # Spend, lane note, cursor.
    spent = {r["purpose"]: r for r in spend_rows_today(desk)}
    assert spent["clips"]["usd"] == 0.02 and spent["clips"]["n"] == 1
    assert spent["clips_x"]["usd"] > 0 and spent["clips_x"]["n"] == len(fake.calls["clip_search"])
    assert lanes(desk)["clips"].endswith("1 clips kept, 0 not clips, 1 drafted.")
    state = desk.store.get(CURSORS, "clips")
    assert state["lastRun"] and state["lastDiscover"] and set(state["since"]) == {"league", "team", "community", "clip"}


def test_searches_cover_league_team_and_discovery_under_the_query_limit(clipdesk, fake):
    run_tick(clipdesk)
    calls = fake.calls["clip_search"]
    assert all(len(c["query"]) <= 512 and "filter:native_video" in c["query"] and "-filter:replies" in c["query"]
               for c in calls)
    asked = " ".join(c["query"] for c in calls)
    for h in ("vctpacific", "ValorantEsports", "valesports_jp", "Sentinels", "G2VALORANT", "zetadivision",
              "VCTScrims", "round_vct", "Esports_stories", "ValorantHQQ"):
        assert f"from:{h}" in asked
    top = [c["query"] for c in calls if c["type"] == "Top"]
    assert len(top) == len(desk_clips.DISCOVER_QUERIES) == 3
    assert any("#VCTKickoff" in q and "champions" in q for q in top)                 # the event clip posts
    assert sum(1 for c in calls if c["type"] == "Latest") >= 4


def test_cadence_second_tick_waits_then_reads_on_from_the_last_run(clipdesk, fake, clock):
    run_tick(clipdesk)
    n = len(fake.calls["clip_search"])
    clock.advance(minutes=2)
    run_tick(clipdesk)
    assert len(fake.calls["clip_search"]) == n                      # every 10 minutes, not every tick
    clock.advance(minutes=9)
    run_tick(clipdesk)
    later = fake.calls["clip_search"][n:]
    assert later and all(c["type"] == "Latest" for c in later)      # search runs hourly
    since = int(later[0]["query"].rsplit("since_time:", 1)[1])
    assert since == int((clock() - timedelta(minutes=11) - timedelta(minutes=10)).timestamp())
    assert len(clip_drafts(clipdesk)) == 1                          # the same clip is never drafted twice


def test_backfill_reads_a_day_back_at_once(clipdesk, fake, clock):
    run_tick(clipdesk)
    n = len(fake.calls["clip_search"])
    clock.advance(minutes=2)
    run_tick(clipdesk, backfill_s=6 * 3600)
    later = fake.calls["clip_search"][n:]
    assert later and any(c["type"] == "Top" for c in later)
    since = int(later[0]["query"].rsplit("since_time:", 1)[1])
    assert since == int((clock() - timedelta(hours=6)).timestamp())


def test_reposts_of_the_same_video_make_one_draft_crediting_the_uploader(clipdesk, fake, judge):
    board.post(clipdesk, "/board/settings", {"clipMoments": True})       # the MVP clips are moments
    original = video_tweet("2131751028605214912", "lukxo019", "Campeão e MVP do Radiant International 2026",
                           media="2131750900000000000", ms=47771, likes=11514)
    repost = video_tweet("2131752668099952756", "PoderValorant", "Radiant Invitational 2026 >>> VCT Champions",
                         media="2131750900000000000", ms=47771, likes=367, source="2131751028605214912",
                         source_author="lukxo019")
    # Another of lukxo019's videos, shown by ClipFan; lukxo019's own post is not in the results.
    lone = video_tweet("2131752668099952999", "ClipFan", "lukxo trophy lift", media="2131750911111111111", ms=21000,
                       likes=900, source="2131751028605214000", source_author="lukxo019")
    # A third upload of the MVP video (its own media id, the same length): the same clip.
    reupload = video_tweet("2131752668099953111", "VALnewsdaily", "lukxo MVP", media="2131750922222222222",
                           ms=47771, likes=300)
    fake.clip_tweets = [repost, original, lone, reupload]
    mvp = {"keep": True, "game": "VALORANT", "evidence": "VALORANT HUD", "score": 75, "player": "lukxo", "team": "",
           "play": "moment", "caption": "{{lukxo}} is the MVP of the Radiant International Invitational",
           "why": "MVP moment"}
    lift = {**mvp, "score": 70, "caption": "{{lukxo}} lifts the Radiant International trophy"}
    judge.by_author = {"@lukxo019": mvp, "@ClipFan": lift, "@VALnewsdaily": {**mvp, "score": 60}}
    run_tick(clipdesk)
    seen_by_judge = [r["author"] for rows in judge.calls for r in rows]
    assert "@PoderValorant" not in seen_by_judge                     # same media id as the original
    drafts = sorted(clip_drafts(clipdesk), key=lambda d: d["id"])
    assert [d["sources"][0]["who"] for d in drafts] == ["lukxo019", "ClipFan"]
    first, second = drafts
    assert first["caption"].endswith("[@lukxo019]") and first["column"] == "unsorted"
    # ClipFan shows lukxo019's video (source_status_id): credited to the uploader.
    assert second["caption"] == "lukxo 🇧🇷 lifts the Radiant International trophy\n\n[@lukxo019]"
    assert second["sources"][1] == {"who": "lukxo019", "lane": "x", "aggregator": False,
                                    "url": "https://x.com/lukxo019/status/2131751028605214000"}
    assert second["sources"][0]["aggregator"] is True
    # The re-upload (same player, same length) is never drafted; the first draft records who else posted it.
    row = clipdesk.store.get(desk_clips.SEEN, "t2131752668099953111")
    assert row["status"] == "same" and row["sameAs"] == first["id"]
    assert get_draft(clipdesk, first["id"])["clip"]["alsoBy"] == ["PoderValorant", "VALnewsdaily"]
    assert "1 the same play as a draft" in lanes(clipdesk)["clips"]


def test_the_same_play_from_another_account_is_not_drafted_again(clipdesk, fake, judge, clock):
    judge.by_author["@FNATIC_JP"] = {**judge.by_author["@FNATIC_JP"], "opponent": "LOUD"}
    run_tick(clipdesk)                                               # FNATIC_JP: marteen's ace against LOUD
    [d] = clip_drafts(clipdesk)
    other_cut = video_tweet("2131950000000000001", "Esports_stories", "FNATIC marteenのとんでもないACE",
                            media="2131950000000000002", ms=57_700, likes=590)
    sliggy = video_tweet("2131950000000000003", "ValorantHQQ", "Sliggy reacts to FNC marteen UNREAL ACE",
                         media="2131950000000000004", ms=48_000, likes=260)
    heroics = video_tweet("2131950000000000005", "FNATIC", "HEROICS FROM MARTEEN TO EQUALISE",
                          media="2131950000000000006", ms=17_300, likes=517)
    ace = {"keep": True, "game": "VALORANT", "evidence": "VALORANT HUD", "score": 85, "player": "marteen",
           "team": "FNATIC", "opponent": "LOUD", "play": "ace", "caption": "{{marteen}} aces LOUD", "why": "ace"}
    judge.by_author.update({"@Esports_stories": ace, "@ValorantHQQ": {**ace, "score": 70},
                            "@FNATIC": {**ace, "play": "clutch", "caption": "{{marteen}} clutches to equalise"}})
    fake.clip_tweets = [other_cut, sliggy, heroics]
    clock.advance(minutes=10)
    run_tick(clipdesk)
    drafts = clip_drafts(clipdesk)
    assert sorted(x["sources"][0]["who"] for x in drafts) == ["FNATIC", "FNATIC_JP"]     # the clutch is new
    for tid in ("2131950000000000001", "2131950000000000003"):
        assert clipdesk.store.get(desk_clips.SEEN, f"t{tid}")["sameAs"] == d["id"]
    assert desk_clips.play_key({"player": "Marteen", "play": "ace", "opponent": "LOUD"}) == "marteen|ace|loud"
    assert desk_clips.play_key({"player": "marteen", "play": "moment"}) == ""


def test_a_kept_clip_must_say_what_shows_it_is_valorant(clipdesk, fake, judge):
    judge.by_author["@FNATIC_JP"] = {**judge.by_author["@FNATIC_JP"], "game": "unclear",
                                     "evidence": "a trophy and confetti"}
    run_tick(clipdesk)
    assert clip_drafts(clipdesk) == []
    row = clipdesk.store.get(desk_clips.SEEN, "t2131945353964626429")
    assert row["status"] == "rejected" and row["why"] == "not clearly VALORANT: a trophy and confetti"


def test_rejected_and_unusable_posts_are_recorded_not_drafted(clipdesk, fake, judge):
    skin = video_tweet("2132197816017576169", "ValorantUpdated", "Finally Tung Tung Sahur Vandal is coming",
                       media="2132197800000000000", ms=6176, likes=4962)
    long_one = video_tweet("2131766023825367258", "ValorantEsports", "26 of the best clutches from #VCT 2026",
                           media="2131766000000000000", ms=907790)
    blocked = video_tweet("2131766023825360000", "spammy", "free skins", media="2131766000000000011")
    reply = dict(video_tweet("2131766023825360001", "someone", "reply", media="2131766000000000012"), isReply=True)
    old = video_tweet("2131766023825360002", "oldnews", "old clip", media="2131766000000000013",
                      at=datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc))
    major = video_tweet("2132197816017570000", "redbullgaming", "FURIA WIN THE PGL SINGAPORE MAJOR! 🏆",
                        media="2132197800000000014", likes=259)
    awp = video_tweet("2132197816017570001", "FURIA", "ele sabe uma coisa ou outra de AWP",
                      media="2132197800000000015", likes=2856)
    fake.clip_tweets = [skin, long_one, blocked, reply, old, major, awp]
    board.post(clipdesk, "/board/settings", {"blockedAccounts": ["spammy"]})
    run_tick(clipdesk)
    assert [r["author"] for rows in judge.calls for r in rows] == ["@ValorantUpdated"]
    assert clip_drafts(clipdesk) == []
    row = clipdesk.store.get(desk_clips.SEEN, "t2132197816017576169")
    assert row["status"] == "rejected" and row["why"] == "skin showcase, not a clip"
    for tid in ("2132197816017570000", "2132197816017570001"):                   # never reached Claude
        assert clipdesk.store.get(desk_clips.SEEN, f"t{tid}")["why"] == "the post names another game"
    assert "0 clips kept, 3 not clips, 0 drafted" in lanes(clipdesk)["clips"]


def test_a_failed_download_tries_once_more_then_gives_up(clipdesk, fake, clock):
    fake.clip_files = {POSTER: jpeg()}                              # the mp4 answers 404
    run_tick(clipdesk)
    assert clip_drafts(clipdesk) == []
    row = clipdesk.store.get(desk_clips.SEEN, "t2131945353964626429")
    assert row["status"] == "waiting" and row["attempts"] == 1 and row["verdict"]["keep"] is True
    assert any("2131945353964626429" in r["error"] and "HTTP 404" in r["error"]
               for r in clipdesk.store.query(ERRORS))
    clock.advance(minutes=11)
    run_tick(clipdesk)
    assert clipdesk.store.get(desk_clips.SEEN, "t2131945353964626429")["status"] == "failed"
    clock.advance(minutes=11)
    fake.clip_files = {VID: MP4, POSTER: jpeg()}
    run_tick(clipdesk)
    assert clip_drafts(clipdesk) == []                              # given up: never drafted later


def test_a_waiting_clip_is_drafted_next_run_without_judging_again(clipdesk, fake, judge, clock, monkeypatch):
    monkeypatch.setattr(desk_clips, "MAX_DRAFTS", 0)
    run_tick(clipdesk)
    assert clip_drafts(clipdesk) == [] and len(judge.calls) == 1
    assert "1 waiting" in lanes(clipdesk)["clips"]
    monkeypatch.setattr(desk_clips, "MAX_DRAFTS", 5)
    clock.advance(minutes=10)
    run_tick(clipdesk)
    assert len(clip_drafts(clipdesk)) == 1 and len(judge.calls) == 1


def test_judge_overflow_waits_for_the_next_run(clipdesk, fake, judge, clock, monkeypatch):
    monkeypatch.setattr(desk_clips, "JUDGE_MAX", 1)
    other = video_tweet("2131959024598020401", "Sentinels", "the first @canezerra clutch on the big stage",
                        media="2131958801939238913", ms=15633, likes=3754)
    fake.clip_tweets = [MARTEEN, other]
    run_tick(clipdesk)
    assert sum(len(rows) for rows in judge.calls) == 1
    clock.advance(minutes=10)
    fake.clip_tweets = []
    run_tick(clipdesk)
    assert sum(len(rows) for rows in judge.calls) == 2


def test_lane_switches_and_missing_keys(clipdesk, fake, clock, env):
    board.post(clipdesk, "/board/settings", {"teamClips": False})
    run_tick(clipdesk)
    asked = " ".join(c["query"] for c in fake.calls["clip_search"])
    assert "from:Sentinels" not in asked and "from:vctpacific" in asked
    board.post(clipdesk, "/board/settings", {"autoClips": False, "clipAccounts": ["VCTScrims"]})
    n = len(fake.calls["clip_search"])
    clock.advance(minutes=30)
    run_tick(clipdesk)
    assert len(fake.calls["clip_search"]) == n
    assert lanes(clipdesk)["clips"] == "Off: Clips from matches is switched off in Settings."
    board.post(clipdesk, "/board/settings", {"autoClips": True})
    clock.advance(minutes=30)
    run_tick(clipdesk)
    assert "from:VCTScrims" in " ".join(c["query"] for c in fake.calls["clip_search"][n:])


def test_no_keys_no_searches(desk, fake, judge, env):
    desk.env["TWITTERAPI_KEY"] = ""
    run_tick(desk)
    assert fake.calls["clip_search"] == []
    assert lanes(desk)["clips"] == "Off: X_BEARER_TOKEN is not set."     # twitterapi.io closed: the X API key is due


def test_image_two_goes_to_the_queue_when_the_tick_is_short(clipdesk, fake, monkeypatch):
    monkeypatch.setattr(desk_clips, "PHOTO_INLINE_S", 10_000.0)
    run_tick(clipdesk)
    [d] = clip_drafts(clipdesk)
    q = clipdesk.store.get(QUEUE, f"newphoto-{d['id']}-2")
    assert q["kind"] == "newphoto" and q["slot"] == "2" and q["status"] == "queued"
    assert get_draft(clipdesk, d["id"])["pending"] == {"newphoto": ["2"]}
    assert fake.calls["pick_photos"] == []


def test_videos_are_cleared_after_three_days(clipdesk, fake, clock):
    run_tick(clipdesk)
    [d] = clip_drafts(clipdesk)
    key = get_draft(clipdesk, d["id"])["video"]["key"]
    assert videos_for(clipdesk).listing()[0]["key"] == key
    fake.clip_tweets = []
    clock.advance(days=3, hours=1)
    run_tick(clipdesk)
    assert videos_for(clipdesk).listing() == []
    doc = get_draft(clipdesk, d["id"])
    assert doc["hasVideo"] is False and doc["video"]["deletedAt"] and "cleared" in doc["imgMsg"]
    assert board.get(clipdesk, f"/board/video/{d['id']}?part=0") == {
        "missing": True, "reason": "No video: it was cleared 3 days after the clip came in."}
    assert "Cleared 1 clip videos" in lanes(clipdesk)["clips_prune"]


def test_a_lifecycle_deleted_file_is_noticed_too(clipdesk, fake, clock):
    run_tick(clipdesk)
    [d] = clip_drafts(clipdesk)
    videos_for(clipdesk).files.clear()                              # the bucket rule got there first
    assert board.get(clipdesk, f"/board/video/{d['id']}?part=0") == {
        "missing": True, "reason": "No video: the file is missing from storage."}
    fake.clip_tweets = []
    clock.advance(days=3, hours=1)
    run_tick(clipdesk)
    assert get_draft(clipdesk, d["id"])["hasVideo"] is False


# ── serving ───────────────────────────────────────────────────────────────────
def test_video_part_errors(clipdesk):
    run_tick(clipdesk)
    [d] = clip_drafts(clipdesk)
    assert board.get(clipdesk, "/board/video/999?part=0") == {"error": "Draft 999 not found."}
    assert board.get(clipdesk, f"/board/video/{d['id']}?part=3") == {
        "error": "Part 3 is out of range: this video has 3 parts, 0 to 2."}
    assert board.get(clipdesk, f"/board/video/{d['id']}?part=-1")["error"].startswith("Part -1 is out of range")
    assert board.get(clipdesk, f"/board/video/{d['id']}?part=x")["error"].startswith("Part x is out of range")
    assert board.get(clipdesk, "/board/video/abc") == {"error": "Draft ids are numbers."}
    small = board.get(clipdesk, f"/board/video/{d['id']}", {"part": "0", "kb": "1"})      # floor: 48 KB parts
    assert small["partBytes"] == 48 * 1024 and small["parts"] == -(-small["bytes"] // (48 * 1024))
    assert board.get(clipdesk, f"/board/video/{d['id']}", {"part": "0", "kb": "100"})["partBytes"] == 99 * 1024
    big = board.get(clipdesk, f"/board/video/{d['id']}", {"part": "0", "kb": "9999"})     # ceiling: 384 KB
    assert big["partBytes"] == 384 * 1024 and len(base64.b64decode(big["data"])) == 384 * 1024
    assert len(big["data"]) == 512 * 1024                           # base64 of a full 384 KB part: 512 KiB
    default = board.get(clipdesk, f"/board/video/{d['id']}", {"part": "1"})
    assert default["partBytes"] == 255 * 1024 and len(json.dumps(default)) < 360_000      # about 350 KB answers
    news_draft = board.get(clipdesk, "/board/feed")["drafts"]
    assert all(x.get("hasVideo") is not True for x in news_draft if x.get("lane") != "clips")


def test_news_drafts_have_no_video(desk):
    from tests.core.conftest import make_draft
    d = make_draft(desk)
    assert board.get(desk, f"/board/video/{d['id']}?part=0") == {"missing": True, "reason": "This draft has no video."}
    view = board.get(desk, f"/board/draft/{d['id']}")["draft"]
    assert view["hasVideo"] is False and "video" not in view and view["lane"] == "news"


def test_board_refuses_redraw_and_alts_for_clips(clipdesk):
    run_tick(clipdesk)
    [d] = clip_drafts(clipdesk)
    for action in ("redraw", "alts"):
        out = board.post(clipdesk, f"/board/draft/{d['id']}", {"action": action})
        assert out == {"error": "Clip posts are written once from the clip's post. Edit the text instead."}
    edited = board.post(clipdesk, f"/board/draft/{d['id']}", {"action": "edit", "caption": "New text\n\n[@FNATIC_JP]"})
    assert edited["draft"]["caption"] == "New text\n\n[@FNATIC_JP]"


# ── pieces ────────────────────────────────────────────────────────────────────
def test_account_queries_pack_every_handle_under_the_limit():
    handles = list(desk_clips.TEAM_ACCOUNTS) + list(desk_clips.LEAGUE_ACCOUNTS) + ["bad handle!", "@Extra_1"]
    qs = desk_clips.account_queries(handles, 1797033600)
    assert len(qs) >= 2 and all(len(q) <= desk_clips.MAX_QUERY_CHARS for q in qs)
    assert all(q.endswith(" filter:native_video -filter:replies -filter:retweets since_time:1797033600") for q in qs)
    joined = " ".join(qs)
    assert "from:Extra_1" in joined and "bad" not in joined
    assert sum(joined.count(f"from:{h} ") + joined.count(f"from:{h})") for h in desk_clips.TEAM_ACCOUNTS) == \
        len(desk_clips.TEAM_ACCOUNTS)


def test_candidate_reads_the_api_shape():
    c, why = desk_clips.candidate(MARTEEN, "team")
    assert why == "" and c["mediaId"] == "2131945300000000000" and c["durationMs"] == 40780
    assert [v["bitrate"] for v in c["variants"]] == [832000, 2176000, 10368000]
    assert c["variants"][1] == {"url": VID, "bitrate": 2176000, "w": 1280, "h": 720}
    assert c["poster"] == POSTER and c["postedAt"] == "2026-12-13T10:52:36.000Z" and c["originalAuthor"] == ""
    no_video = dict(MARTEEN, extendedEntities={"media": [{"type": "photo", "media_url_https": POSTER}]})
    assert desk_clips.candidate(no_video, "team") == (None, "no video")
    gif = video_tweet("1", "a", "gif", variants=[{"content_type": "video/mp4", "bitrate": 0,
                                                  "url": "https://video.twimg.com/tweet_video/abc.mp4"}])
    gif["extendedEntities"]["media"][0]["type"] = "animated_gif"
    assert desk_clips.candidate(gif, "team") == (None, "no video")


def test_pick_variant_prefers_720p_and_respects_the_size_cap():
    c, _ = desk_clips.candidate(MARTEEN, "team")
    assert desk_clips.pick_variant(c["variants"], 40_000)["bitrate"] == 2176000
    assert desk_clips.pick_variant(c["variants"], 110_000)["bitrate"] == 832000       # 720p would pass 24 MB
    only_big = [v for v in c["variants"] if v["bitrate"] > 2_500_000]
    assert desk_clips.pick_variant(only_big, 15_000)["bitrate"] == 10368000           # smallest that fits
    assert desk_clips.pick_variant(only_big, 60_000) is None


@pytest.fixture
def idx(desk):
    return real_roster_index(desk.people, desk.teams)


def test_render_caption_flags_names_once_and_credits_last(idx):
    caption, body, subjects, hold = desk_clips.render_caption(
        "{{Meteor}} drops a 4K — and {{Meteor}} keeps {{QT DIG}} ahead in OT! #VCTPacific https://t.co/x @Meteorvlrt",
        idx, "vctpacific")
    # QT DIG∞ is a rostered team since the 14 Dec 2026 roster check, so it carries its flag too
    assert body == "Meteor 🇰🇷 drops a 4K, and Meteor keeps QT DIG 🇯🇵 ahead in OT! VCTPacific Meteorvlrt"
    assert caption == body + "\n\n[@vctpacific]" and hold == ""
    assert [(s["kind"], s["name"], s["flag"]) for s in subjects] == [("person", "Meteor", "🇰🇷"), ("team", "QT DIG∞", "🇯🇵")]


def test_render_caption_reads_namesakes_in_the_clips_team(idx):
    """Clips 476 and 477 (18 Dec 2026, vctpacific, Pacific LCQ): Sharper's Thai Laz got ZETA's Japanese Laz's
    flag. The judge's team and the teams the caption names now pick the row."""
    raw = "{{Laz}} gets the hero ace for {{Sharper Esport}} against MZN in the VCT Pacific Last Chance Qualifier."
    for team in ("Sharper Esport", ""):
        _, body, subjects, hold = desk_clips.render_caption(raw, idx, "vctpacific", team)
        assert body == ("Laz 🇹🇭 gets the hero ace for Sharper Esport 🇹🇭 against MZN in the VCT Pacific Last "
                        "Chance Qualifier.") and hold == ""
        assert [(s["kind"], s["team_code"], s["flag"]) for s in subjects] == [("person", "SHP", "🇹🇭"),
                                                                             ("team", "SHP", "🇹🇭")]
    assert desk_clips.render_caption("{{Laz}} aces", idx, "x", "ZETA DIVISION")[1] == "Laz 🇯🇵 aces"


def test_render_caption_puts_the_flag_after_a_possessive_and_uses_roster_spelling(idx):
    _, body, _, _ = desk_clips.render_caption("{{MARTEEN}}'s ace for {{fnatic}}", idx, "FNATIC")
    assert body == "marteen's 🇨🇿 ace for fnatic 🇪🇺"


def test_render_caption_holds_what_george_must_fix(idx):
    assert desk_clips.render_caption("We win it in OT for {{FNATIC}}", idx, "FNATIC")[3].startswith(
        "The caption reads first person")
    assert desk_clips.render_caption("{{s1mple}} with a CS2 ace", idx, "x")[3] == (
        "The caption names another game. This account posts VALORANT only.")
    assert "over X's 280" in desk_clips.render_caption("word " * 70, idx, "x")[3]
    assert desk_clips.render_caption("", idx, "x")[3] == "No caption came back for this clip."
    # A name the roster does not know gets no flag, ever.
    assert desk_clips.render_caption("{{Nobody Known}} aces", idx, "x")[1] == "Nobody Known aces"


def test_gcs_videos_range_reads_and_deletes_through_the_client_api():
    from google.api_core.exceptions import NotFound

    class Blob:
        def __init__(self, bucket, name):
            self.bucket, self.name = bucket, name

        @property
        def size(self):
            return len(self.bucket.data[self.name])

        @property
        def time_created(self):
            return self.bucket.created[self.name]

        def upload_from_string(self, data, content_type=None):
            assert content_type == "video/mp4"
            self.bucket.data[self.name] = bytes(data)
            self.bucket.created[self.name] = datetime(2026, 12, 13, tzinfo=timezone.utc)

        def download_as_bytes(self, start=None, end=None):
            if self.name not in self.bucket.data:
                raise NotFound("no such object")
            return self.bucket.data[self.name][start:end + 1]                       # GCS ranges are inclusive

        def delete(self):
            if self.bucket.data.pop(self.name, None) is None:
                raise NotFound("no such object")

    class Bucket:
        def __init__(self):
            self.data, self.created = {}, {}

        def blob(self, name):
            return Blob(self, name)

        def list_blobs(self, prefix=""):
            return [Blob(self, n) for n in sorted(self.data) if n.startswith(prefix)]

    g = GcsVideos("valbot-desk-board")
    g._bucket = Bucket()
    key = video_key(7, "2131945300000000000")
    g.put(key, MP4)
    assert g.read(key, 0, 10) == MP4[:10] and g.read(key, 100, 100) == b""
    assert g.read(key, len(MP4) - 5, len(MP4)) == MP4[-5:]
    assert g.listing() == [{"key": key, "bytes": len(MP4), "created": datetime(2026, 12, 13, tzinfo=timezone.utc)}]
    assert g.delete(key) is True and g.delete(key) is False and g.read(key, 0, 10) is None


def test_memory_videos_is_the_test_store(desk):
    assert isinstance(videos_for(desk), MemoryVideos) and videos_for(desk) is videos_for(desk)


def test_one_account_gets_two_drafts_a_run_and_the_rest_wait(clipdesk, fake, judge, clock):
    fake.clip_tweets = [video_tweet(f"21319453539646264{n:02d}", "FNATIC_JP", f"clip {n}",
                                    media=f"21319453000000000{n:02d}", ms=20_000 + n * 1_000) for n in range(3)]
    for n, player in enumerate(("marteen", "kaajak", "Boaster")):               # three different plays
        judge.by_text[f"clip {n}"] = {**judge.by_author["@FNATIC_JP"], "player": player,
                                      "caption": f"{{{{{player}}}}} drops an ace for {{{{FNATIC}}}}"}
    run_tick(clipdesk)
    assert len(clip_drafts(clipdesk)) == 2 and "1 waiting" in lanes(clipdesk)["clips"]
    clock.advance(minutes=10)
    run_tick(clipdesk)
    assert len(clip_drafts(clipdesk)) == 3 and len(judge.calls) == 1        # judged once, drafted over two runs


def test_a_post_without_a_frame_is_judged_on_its_text(clipdesk, fake, judge):
    fake.clip_files = {VID: MP4}                                    # the poster answers 404
    run_tick(clipdesk)
    [rows] = judge.calls
    assert rows[0]["frame"] is False and judge.frames == [[]]
    [d] = clip_drafts(clipdesk)
    doc = get_draft(clipdesk, d["id"])
    assert doc["photos"]["1"] is None and doc["imgMsg"].startswith("No poster frame")
    assert whole_video(clipdesk, d["id"]) == MP4


def test_call_tool_sends_content_blocks_and_asks_again_with_a_block(monkeypatch):
    """news/claude.py: a list of content blocks (text + images) is the user turn as is; the plain-text retry
    adds its nudge as one more text block instead of formatting the list into a string."""
    from tests.news.conftest import FakeResponse, Recorder, claude_answer
    import requests

    news.claude._NO_FORCED_TOOL.add("m-blocks")
    plain = FakeResponse(200, {"model": "m-blocks", "stop_reason": "end_turn", "usage": {"input_tokens": 9, "output_tokens": 3},
                               "content": [{"type": "text", "text": "That is VALORANT."}]})
    answers = [plain, claude_answer("clip_verdicts", {"clips": []}, model="m-blocks")]
    rec = Recorder(lambda call: answers.pop(0))
    monkeypatch.setattr(requests, "post", rec)
    blocks = [{"type": "text", "text": "Posts with a video:\n[]"},
              {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "AAAA"}}]
    try:
        out, _meta = news.claude.call_tool("sk-ant-test-0123456789", model="m-blocks", system="S", user=blocks,
                                           tool=desk_clips.JUDGE_TOOL, max_tokens=50)
    finally:
        news.claude._NO_FORCED_TOOL.discard("m-blocks")
    assert out == {"clips": []}
    first, second = (json.loads(c["data"])["messages"][0]["content"] for c in rec.calls)
    assert first == blocks and second[:2] == blocks
    assert second[2]["type"] == "text" and "Do not reply in plain text" in second[2]["text"]


def test_judge_order_takes_every_account_before_anyone_s_second_clip():
    now = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
    at = now - timedelta(hours=1)

    def cand(tid, author, likes, group="team"):
        c, _ = desk_clips.candidate(video_tweet(tid, author, "clip", media=f"9{tid}", likes=likes, at=at), group)
        return c

    furia = [cand(f"10{n}", "FURIA", 20_000 - n) for n in range(4)]
    pacific = [cand("201", "vctpacific", 40, "league"), cand("202", "vctpacific", 30, "league")]
    g2 = [cand("301", "G2VALORANT", 700)]
    order = [c["author"] for c in desk_clips.judge_order(furia + pacific + g2, now)]
    # Rounds: each account's best (FURIA's 20k likes, then the league account's weight, then G2), then seconds.
    assert order == ["FURIA", "vctpacific", "G2VALORANT", "FURIA", "vctpacific", "FURIA", "FURIA"]
    assert desk_clips.judge_order([], now) == []


def test_image_two_is_the_team_photo_when_only_the_arena_passed_for_the_player(clipdesk, fake, monkeypatch):
    real = fake.pick_photos

    def arena_first(api_key, *, subjects, primary, second, uses, now, idx, max_searches=12, item_key=""):
        pick, spend, errors = real(api_key, subjects=subjects, primary=primary, second=second, uses=uses, now=now,
                                   idx=idx, max_searches=max_searches, item_key=item_key)
        pick["slot1"] = {**pick["slot1"], "card_type": "stage", "title": "VALORANT Masters London arena"}
        pick["notes"] = ["no Riot photo of marteen passed the identity rules, so image 1 is the arena"]
        return pick, spend, errors

    monkeypatch.setattr(desk_clips.news_photos, "pick_photos", arena_first)
    run_tick(clipdesk)
    [d] = clip_drafts(clipdesk)
    doc = get_draft(clipdesk, d["id"])
    extras = get_extras(clipdesk, d["id"])
    assert doc["photos"]["2"]["flickrId"] == "1002"                  # the picker's team photo, not the arena
    assert extras["photoNotes"] == ["no Riot photo of marteen passed the identity rules, so image 2 shows FNATIC"]
    # Round 3: the team's logo card took the arena's place in the pick; both stay there to pick.
    assert extras["candidates"][0]["src"] == "logo"
    assert "1001" in [c.get("flickr_id") for c in extras["candidates"]]      # the arena is still there to pick


def test_an_x_search_that_still_fails_after_the_shared_retries_is_read_again_next_run(clipdesk, fake):
    """news.x._get retries a 429 after 1, 2 and 4 s (tests/news/test_x.py); a status that comes back here is
    final: that group keeps its cursor and the next run reads the same window again."""
    run_tick(clipdesk)
    assert len(clip_drafts(clipdesk)) == 1
    fake.clip_statuses = [429]
    clipdesk.store.set(CURSORS, "clips", {**clipdesk.store.get(CURSORS, "clips"), "lastRun": None})
    before = dict(clipdesk.store.get(CURSORS, "clips")["since"])
    run_tick(clipdesk)
    after = clipdesk.store.get(CURSORS, "clips")["since"]
    assert after["league"] == before["league"]                      # the league search failed: read again
    assert any("league search: HTTP 429" in r["error"] for r in clipdesk.store.query(ERRORS))


def test_an_account_posting_another_game_goes_to_the_back_of_the_judge_queue(clipdesk, fake, judge, clock):
    cs = [video_tweet(f"21400000000000000{n}", "FURIA", f"CS clip {n}", media=f"21400000000000010{n}",
                      likes=20_000) for n in range(3)]
    fake.clip_tweets = cs
    judge.by_author["@FURIA"] = {"keep": False, "game": "other", "evidence": "Counter-Strike HUD", "score": 0,
                                 "why": "Counter-Strike, not VALORANT"}
    run_tick(clipdesk)
    tally = desk_clips.load_tally(clipdesk.store.get(CURSORS, "clips"), clock())
    assert tally["furia"]["o"] == 3 and desk_clips.other_game_accounts(tally) == {"furia"}
    clock.advance(minutes=10)
    fake.clip_tweets = [video_tweet("2140000000000000009", "FURIA", "another one", media="2140000000000001009",
                                    likes=30_000, at=clock() - timedelta(minutes=5)), MARTEEN]
    run_tick(clipdesk)
    assert [r["author"] for r in judge.calls[-1]] == ["@FNATIC_JP", "@FURIA"]      # 30k likes, still last
    assert len(clip_drafts(clipdesk)) == 1
    tally = desk_clips.load_tally(clipdesk.store.get(CURSORS, "clips"), clock())
    assert tally["fnatic_jp"]["k"] == 1 and tally["furia"]["o"] == 4
    assert desk_clips.load_tally(clipdesk.store.get(CURSORS, "clips"), clock() + timedelta(hours=49)) == {}


def test_a_cut_off_judge_answer_is_paid_for_and_split_in_two(clipdesk, fake, judge, monkeypatch):
    calls = []

    def cut_off_when_two(api_key, **kw):
        rows = json.loads(kw["user"][0]["text"].split("\n", 1)[1])
        calls.append(len(rows))
        if len(rows) > 1:
            err = news.claude.ClaudeError("Claude stopped at max_tokens (1040) before finishing the clip_verdicts call")
            err.meta = {"usd": 0.03}
            raise err
        return judge(api_key, **kw)

    monkeypatch.setattr(news.claude, "call_tool", cut_off_when_two)
    other = video_tweet("2131959024598020401", "Sentinels", "the first @canezerra clutch on the big stage",
                        media="2131958801939238913", ms=15633, likes=3754)
    fake.clip_tweets = [MARTEEN, other]
    run_tick(clipdesk)
    assert calls == [2, 1, 1] and len(clip_drafts(clipdesk)) == 1
    spent = {r["purpose"]: r for r in spend_rows_today(clipdesk)}
    assert spent["clips"]["usd"] == pytest.approx(0.03 + 0.02 + 0.02)
    assert any("max_tokens" in r["error"] for r in clipdesk.store.query(ERRORS))


def test_the_judge_budget_is_sized_to_the_batch():
    # 18-19 Dec: six answers cut at 400 + 320 a clip, all of one or two clips (720 and 1040); three or more never.
    assert [desk_clips.judge_tokens(n) for n in (1, 2, 3, 12)] == [1520, 1840, 2160, 5040]
    assert desk_clips.judge_tokens(0) == 1520 and desk_clips.judge_tokens(100) == desk_clips.JUDGE_TOKENS_MAX


def _cut(limits: list[int], answer=None, cuts: int = 1):
    """A call_tool that stops at max_tokens for the first `cuts` calls (billed $0.03 each), then answers."""
    def call(api_key, **kw):
        limits.append(kw["max_tokens"])
        if len(limits) <= cuts:
            err = news.claude.ClaudeError(f"Claude stopped at max_tokens ({kw['max_tokens']}) before finishing "
                                          "the clip_verdicts call")
            err.meta = {"usd": 0.03}
            raise err
        return answer(api_key, **kw)
    return call


def test_a_lone_clip_cut_off_is_asked_once_more_with_twice_the_room(clipdesk, fake, judge, monkeypatch):
    # 19 Dec 16:40 UTC: "Claude stopped at max_tokens (720) before finishing the clip_verdicts call", one clip.
    limits: list[int] = []
    monkeypatch.setattr(news.claude, "call_tool", _cut(limits, judge))
    fake.clip_tweets = [MARTEEN]
    run_tick(clipdesk)
    assert limits == [1520, 3040] and len(clip_drafts(clipdesk)) == 1
    spent = {r["purpose"]: r for r in spend_rows_today(clipdesk)}
    assert spent["clips"]["usd"] == pytest.approx(0.03 + 0.02)            # the cut-off answer is paid for too
    assert [r["error"] for r in clipdesk.store.query(ERRORS) if r["source"] == "clips_claude"] == [
        "clip judge: Claude stopped at max_tokens (1520) before finishing the clip_verdicts call"]


def test_a_lone_clip_cut_off_twice_waits_for_the_next_run(clipdesk, fake, judge, monkeypatch):
    limits: list[int] = []
    monkeypatch.setattr(news.claude, "call_tool", _cut(limits, judge, cuts=9))
    fake.clip_tweets = [MARTEEN]
    run_tick(clipdesk)
    assert limits == [1520, 3040] and clip_drafts(clipdesk) == []             # asked twice, never a third time
    assert sorted(r["error"] for r in clipdesk.store.query(ERRORS) if r["source"] == "clips_claude") == [
        f"clip judge: Claude stopped at max_tokens ({n}) before finishing the clip_verdicts call" for n in (1520, 3040)]


def test_the_clips_tab_feed_serves_clip_drafts_only(clipdesk):
    from tests.core.conftest import make_draft
    news = make_draft(clipdesk)
    run_tick(clipdesk)
    [clip] = clip_drafts(clipdesk)
    doc = get_draft(clipdesk, clip["id"])
    assert doc["lane"] == "clips" and doc["via"] == "x" and doc["hasVideo"] is True
    tab = board.get(clipdesk, "/board/feed", {"lane": "clips"})["drafts"]
    assert [d["id"] for d in tab] == [clip["id"]] and tab[0]["hasVideo"] is True and tab[0]["video"]["parts"] == 3
    assert clip["id"] not in [d["id"] for d in board.get(clipdesk, "/board/feed", {"lane": "news"})["drafts"]]
    assert news["id"] in [d["id"] for d in board.get(clipdesk, "/board/feed", {"lane": "news"})["drafts"]]


def test_the_health_note_says_failed_when_x_or_the_judge_is_down(clipdesk, fake, monkeypatch):
    """The page shows a tab as down when its health note starts with Failed (page/src/core.js DOWN_NOTE)."""
    fake.clip_statuses = [503] * 20
    run_tick(clipdesk)
    note = lanes(clipdesk)["clips"]
    assert note == ("Failed: X searches (HTTP 503). 0 video posts read (with search), 0 new: 0 clips kept, "
                    "0 not clips, 0 drafted.")

    def refused(api_key, **kw):
        raise news.claude.ClaudeError("HTTP 400 tool_choice: type \"tool\" and \"any\" are not supported for this model")

    monkeypatch.setattr(news.claude, "call_tool", refused)
    fake.clip_statuses = []
    clipdesk.store.set(CURSORS, "clips", {**clipdesk.store.get(CURSORS, "clips"), "lastRun": None})
    run_tick(clipdesk)
    note = lanes(clipdesk)["clips"]
    assert note == ("Failed: Claude judging (HTTP 400). 7 video posts read (with search), 1 new: 0 clips kept, "
                    "0 not clips, 0 drafted, 1 not judged yet.")
    assert any("not supported for this model" in r["error"] for r in clipdesk.store.query(ERRORS))
    assert len(clip_drafts(clipdesk)) == 0


def test_failed_x_searches_are_not_counted_as_spend(clipdesk, fake):
    fake.clip_statuses = [401] * 20
    run_tick(clipdesk)
    assert "clips_x" not in {r["purpose"] for r in spend_rows_today(clipdesk)}
    assert lanes(clipdesk)["clips"].startswith("Failed: X searches (HTTP 401).")


# ── the photos lane's re-picks (desk/photopick.py, Tick._pick_again) ─────────
def _arena(n: int) -> dict:
    return {"src": "stock", "card_type": "stage", "flickr_id": f"5534780{n}", "key": f"stage-{n}",
            "url": f"https://live.staticflickr.com/65535/5534780{n}_k.jpg", "subject": "marteen"}


def test_flickr_paused_image_two_is_picked_again_and_the_poster_never_moves(clipdesk, fake, clock, monkeypatch):
    from tests.core.conftest import choice
    answers = [(_arena(1), _arena(2), True), (choice(51, "marteen"), choice(52, "FNATIC"), False)]
    calls = []

    def pick(api_key, *, subjects, primary, second, uses, now, idx, max_searches=12, item_key="", **kw):
        s1, s2, paused = answers[min(len(calls), len(answers) - 1)]
        calls.append(primary)
        return {"slot1": s1, "slot2": s2, "candidates": [choice(60 + len(calls), "marteen")], "notes": [],
                "paused": paused}, [], []

    monkeypatch.setattr(news.photos, "pick_photos", pick)
    monkeypatch.setattr(news.photos, "flickr_paused", lambda: False)
    run_tick(clipdesk)
    [d] = clip_drafts(clipdesk)
    doc = get_draft(clipdesk, d["id"])
    poster = doc["photos"]["1"]
    # Round 3: the team's logo card stands where the arena was, until the re-pick finds the player's photo.
    assert poster["src"] == "video" and doc["photos"]["2"]["src"] == "logo" and doc["photoRetryAt"]
    clock.advance(minutes=7)                                        # Flickr's pause is over: tick.retry_photos
    run_tick(clipdesk)
    doc = get_draft(clipdesk, d["id"])
    assert calls == ["marteen", "marteen"] and "photoRetryAt" not in doc
    assert doc["photos"]["1"] == poster                             # the video's frame stays image 1
    assert doc["photos"]["2"]["flickrId"] == "51"                   # the player's photo, not the team's
    board.post(clipdesk, "/board/repick", {"drafts": [d["id"]], "force": True})   # the admin re-pick
    answers.append((choice(71, "marteen"), choice(72, "FNATIC"), False))
    run_tick(clipdesk)
    doc = get_draft(clipdesk, d["id"])
    assert doc["photos"]["1"] == poster and doc["photos"]["2"]["flickrId"] == "71"


def test_new_photo_on_a_clip_asks_for_the_player_first(clipdesk, fake, monkeypatch):
    from tests.core.conftest import choice
    monkeypatch.setattr(desk_clips, "PHOTO_INLINE_S", 10_000.0)     # image 2 goes to the queue
    run_tick(clipdesk)
    [d] = clip_drafts(clipdesk)

    def pick(api_key, *, subjects, primary, second, uses, now, idx, max_searches=12, item_key="", **kw):
        return {"slot1": choice(81, primary), "slot2": choice(82, second), "candidates": [], "notes": []}, [], []

    monkeypatch.setattr(news.photos, "pick_photos", pick)
    run_tick(clipdesk)                                              # the queued newphoto-<id>-2 job
    doc = get_draft(clipdesk, d["id"])
    assert doc["photos"]["2"]["flickrId"] == "81" and doc["photos"]["1"]["src"] == "video"


# ── views (George, 14 Dec 2026: post the clips with the most views) ───────────
OLD = T0 - timedelta(hours=7)                     # past FRESH: ranked on its views alone


def ace_for(player: str, team: str = "FNATIC", **kw) -> dict:
    return {"keep": True, "game": "VALORANT", "evidence": "VALORANT HUD", "score": 80, "player": player, "team": team,
            "play": "ace", "caption": f"{{{{{player}}}}} drops an ace", "why": "pro ace", **kw}


def test_clip_drafts_carry_their_views_and_a_refresh_reads_them_again(clipdesk, fake, clock):
    """ROUND2 contract 3: views, likes, reposts, viewsAt, viewsPerHour at top level in board_draft and feed rows."""
    run_tick(clipdesk)
    [d] = clip_drafts(clipdesk)
    assert (d["views"], d["likes"], d["reposts"]) == (146823, 2101, 176) and d["viewsAt"] == "2026-12-13T12:00:00.000Z"
    posted_h = (T0 - datetime(2026, 12, 13, 10, 52, 36, tzinfo=timezone.utc)).total_seconds() / 3600
    assert d["viewsPerHour"] == round(146823 / posted_h, 1)            # the average since the post went up
    assert board.get(clipdesk, f"/board/draft/{d['id']}")["draft"]["views"] == 146823
    assert fake.calls["clip_lookup"] == []                             # a new draft's views come from the search

    fake.clip_views[MARTEEN["id"]] = {"views": 200000, "likes": 2500, "reposts": 210}
    clock.advance(minutes=10)
    run_tick(clipdesk)
    assert fake.calls["clip_lookup"] == []                             # every 20 minutes, not every run
    clock.advance(minutes=10)
    run_tick(clipdesk)
    assert fake.calls["clip_lookup"] == [[MARTEEN["id"]]]
    [d] = clip_drafts(clipdesk)
    assert (d["views"], d["likes"], d["reposts"]) == (200000, 2500, 210) and d["viewsAt"] == "2026-12-13T12:20:00.000Z"
    assert d["viewsPerHour"] == round((200000 - 146823) * 3, 1)        # the climb over the last 20 minutes
    doc = get_draft(clipdesk, d["id"])
    assert [h["views"] for h in doc["viewsHistory"]] == [146823, 200000]
    assert clipdesk.store.get(desk_clips.SEEN, f"t{MARTEEN['id']}")["views"] == 200000
    spent = {r["purpose"]: r for r in spend_rows_today(clipdesk)}
    assert spent["clips_views"]["n"] == 1 and spent["clips_views"]["usd"] == round(0.00015, 4)   # 1 post read
    assert lanes(clipdesk)["clips_views"] == "Views read for 1 clip drafts and 0 waiting clips."

    # Views never go down on X: a lower reading keeps the last. A skipped draft is not read again; nor is one
    # older than 48 h.
    fake.clip_views[MARTEEN["id"]] = {"views": 150000, "likes": 2500, "reposts": 210}
    clock.advance(minutes=20)
    run_tick(clipdesk)
    assert clip_drafts(clipdesk)[0]["views"] == 200000
    mutate_draft(clipdesk, d["id"], lambda x: {**x, "column": "skipped"})
    clock.advance(minutes=20)
    run_tick(clipdesk)
    assert len(fake.calls["clip_lookup"]) == 2
    mutate_draft(clipdesk, d["id"], lambda x: {**x, "column": "unsorted"})
    clock.advance(hours=48)
    run_tick(clipdesk)
    assert len(fake.calls["clip_lookup"]) == 2


def test_a_clip_under_the_views_bar_waits_and_is_drafted_once_it_climbs(clipdesk, fake, judge, clock):
    board.post(clipdesk, "/board/settings", {"clipMinViews": 50000, "clipTopN": 0})
    post = video_tweet(MARTEEN["id"], "FNATIC_JP", MARTEEN["text"], at=OLD, views=20000)
    fake.clip_tweets = [post]
    run_tick(clipdesk)
    assert clip_drafts(clipdesk) == [] and len(judge.calls) == 1
    row = clipdesk.store.get(desk_clips.SEEN, f"t{post['id']}")
    assert row["status"] == "waiting" and row["verdict"]["keep"] is True and row["cand"]["rankViews"] == 20000
    assert lanes(clipdesk)["clips"].endswith("1 clips kept, 0 not clips, 0 drafted, 1 under the views bar.")

    fake.clip_tweets = []
    fake.clip_views[post["id"]] = {"views": 61000, "likes": 3000, "reposts": 300}
    clock.advance(minutes=20)
    run_tick(clipdesk)                     # a post over 3 h old has its views read about hourly
    assert fake.calls["clip_lookup"] == [] and clip_drafts(clipdesk) == []
    clock.advance(minutes=40)
    run_tick(clipdesk)
    assert fake.calls["clip_lookup"] == [[post["id"]]]
    [d] = clip_drafts(clipdesk)
    assert d["views"] == 61000 and len(judge.calls) == 1                    # drafted without judging again
    assert get_draft(clipdesk, d["id"])["clip"]["rule"] == "views"


def test_the_day_s_top_plays_are_drafted_under_the_bar(clipdesk, fake, judge, clock):
    board.post(clipdesk, "/board/settings", {"clipMinViews": 40000, "clipTopN": 2})
    posts = [video_tweet(f"21319600000000000{n}1", f"Team{n}", f"play {n}", media=f"21319600000000000{n}2",
                         ms=20000 + n * 1000, at=OLD, views=views)
             for n, views in ((1, 30000), (2, 20000), (3, 10000), (4, 5000))]
    judge.by_text = {p["text"]: ace_for(f"player{n}", team=f"Team{n}") for n, p in enumerate(posts, 1)}
    fake.clip_tweets = posts
    run_tick(clipdesk)
    drafts = clip_drafts(clipdesk)
    assert sorted(d["views"] for d in drafts) == [20000, 30000]               # the top 2 of the day
    assert sum(len(rows) for rows in judge.calls) == 3                         # 5,000 is under the 8,000 floor
    assert "1 under the views bar" in lanes(clipdesk)["clips"] and "1 too few views" in lanes(clipdesk)["clips"]
    assert {get_draft(clipdesk, d["id"])["clip"]["rule"] for d in drafts} == {"top"}
    # A better play later in the day is in the top 2 with the 30,000 one; the 10,000 one still is not.
    late = video_tweet("2131960000000000051", "Team5", "play 5", media="2131960000000000052", ms=26000, at=OLD,
                       views=25000)
    judge.by_text[late["text"]] = ace_for("player5", team="Team5")
    fake.clip_tweets = [late]
    clock.advance(minutes=10)
    run_tick(clipdesk)
    assert sorted(d["views"] for d in clip_drafts(clipdesk)) == [20000, 25000, 30000]
    assert clipdesk.store.get(desk_clips.SEEN, f"t{posts[2]['id']}")["status"] == "waiting"


def test_posts_with_few_views_wait_unjudged_then_are_judged_or_dropped(clipdesk, fake, judge, clock):
    """The default bar is 30,000 views: a post under 6,000 (views plus an hour of its climb) is not judged."""
    climber = video_tweet("2131970000000000011", "Team1", "climber", media="2131970000000000012", ms=21000,
                          at=T0 - timedelta(hours=1), views=800)
    quiet = video_tweet("2131970000000000021", "Team2", "quiet", media="2131970000000000022", ms=22000,
                        at=T0 - timedelta(hours=11, minutes=30), views=500)
    judge.by_text = {"climber": ace_for("player1", team="Team1")}
    fake.clip_tweets = [climber, quiet]
    run_tick(clipdesk)
    assert judge.calls == [] and clip_drafts(clipdesk) == []
    assert lanes(clipdesk)["clips"].endswith("0 drafted, 2 too few views.")
    assert clipdesk.store.get(desk_clips.SEEN, f"t{climber['id']}")["cand"]["rankViews"] == 800 + 800  # + 1 h

    fake.clip_tweets = []
    fake.clip_views[climber["id"]] = {"views": 9000, "likes": 400, "reposts": 30}
    clock.advance(minutes=20)
    run_tick(clipdesk)
    assert [r["author"] for rows in judge.calls for r in rows] == ["@Team1"]
    [d] = clip_drafts(clipdesk)
    assert d["views"] == 9000 and d["viewsPerHour"] == (9000 - 800) * 3      # fast enough for the 30,000 bar
    assert clipdesk.store.get(desk_clips.SEEN, f"t{quiet['id']}")["status"] == "waiting"
    clock.advance(minutes=20)
    run_tick(clipdesk)                                                          # 12 h old and still under
    row = clipdesk.store.get(desk_clips.SEEN, f"t{quiet['id']}")
    assert row["status"] == "quiet" and row["why"] == "500 views after 12 h, under 6,000"


def test_the_most_viewed_post_of_a_play_is_the_card_and_the_others_are_listed(clipdesk, fake, judge):
    fnatic = video_tweet("2131980000000000011", "FNATIC", "MARTEEN IN OVERTIME", media="2131980000000000012",
                         ms=17300, views=244000)
    jp = video_tweet("2131980000000000021", "FNATIC_JP", "marteen ACE", media="2131980000000000022", ms=40780,
                     views=151000)
    stories = video_tweet("2131980000000000031", "Esports_stories", "FNATIC marteenのACE", media="2131980000000000032",
                          ms=57700, views=68000)
    fake.clip_tweets = [stories, jp, fnatic]
    ace = ace_for("marteen", opponent="LOUD", caption="{{marteen}} aces LOUD in overtime")
    judge.by_author = {"@FNATIC": ace, "@FNATIC_JP": {**ace, "score": 90}, "@Esports_stories": {**ace, "score": 95}}
    run_tick(clipdesk)
    [d] = clip_drafts(clipdesk)
    assert d["views"] == 244000 and d["caption"].endswith("[@FNATIC]")
    assert [(s["who"], s["aggregator"]) for s in d["sources"]] == [
        ("FNATIC", False), ("FNATIC_JP", True), ("Esports_stories", True)]
    assert d["sources"][2]["url"] == "https://x.com/Esports_stories/status/2131980000000000031"
    clip = get_draft(clipdesk, d["id"])["clip"]
    assert [(o["author"], o["views"]) for o in clip["others"]] == [("FNATIC_JP", 151000), ("Esports_stories", 68000)]
    assert clip["alsoBy"] == ["Esports_stories", "FNATIC_JP"]
    for post in (jp, stories):
        row = clipdesk.store.get(desk_clips.SEEN, f"t{post['id']}")
        assert row["status"] == "same" and row["sameAs"] == d["id"]
    assert "2 the same play as a draft" in lanes(clipdesk)["clips"]


def test_a_repost_of_the_same_video_with_more_views_is_the_source(clipdesk, fake, judge):
    original = video_tweet("2131990000000000011", "FNATIC", "MARTEEN", media="2131990000000000099", views=50000)
    repost = video_tweet("2131990000000000021", "FNATIC_JP", "marteen ACE", media="2131990000000000099",
                         views=151000, source="2131990000000000011", source_author="FNATIC")
    fake.clip_tweets = [original, repost]
    judge.by_author = {"@FNATIC_JP": ace_for("marteen")}
    run_tick(clipdesk)
    [d] = clip_drafts(clipdesk)
    assert d["views"] == 151000 and d["caption"].endswith("[@FNATIC]")         # credited to the uploader
    assert [s["who"] for s in d["sources"]] == ["FNATIC_JP", "FNATIC"]
    clip = get_draft(clipdesk, d["id"])["clip"]
    assert clip["tweetId"] == repost["id"] and [(o["author"], o["views"]) for o in clip["others"]] == [("FNATIC", 50000)]


def test_a_later_post_of_a_drafted_play_is_listed_on_its_card(clipdesk, fake, judge, clock):
    judge.by_author["@FNATIC_JP"] = {**judge.by_author["@FNATIC_JP"], "opponent": "LOUD"}
    run_tick(clipdesk)
    [d] = clip_drafts(clipdesk)
    later = video_tweet("2131990000000000031", "VCTScrims", "marteen ace vs LOUD", media="2131990000000000032",
                        ms=30000, views=300000)
    judge.by_author["@VCTScrims"] = ace_for("marteen", opponent="LOUD")
    fake.clip_tweets = [later]
    clock.advance(minutes=10)
    run_tick(clipdesk)
    [again] = clip_drafts(clipdesk)
    assert again["id"] == d["id"] and again["caption"] == d["caption"]       # the card keeps its source
    assert get_draft(clipdesk, d["id"])["clip"]["others"][0] == {
        "author": "VCTScrims", "tweetId": later["id"], "url": later["url"], "views": 300000}
    assert again["sources"][-1]["who"] == "VCTScrims"


def test_a_waiting_post_gone_from_x_is_dropped(clipdesk, fake, judge, clock):
    board.post(clipdesk, "/board/settings", {"clipMinViews": 50000, "clipTopN": 0})
    post = video_tweet(MARTEEN["id"], "FNATIC_JP", MARTEEN["text"], views=12000, at=OLD)
    fake.clip_tweets = [post]
    run_tick(clipdesk)
    assert clipdesk.store.get(desk_clips.SEEN, f"t{post['id']}")["status"] == "waiting"
    fake.clip_tweets = []                                    # deleted: the lookup answers without it
    clock.advance(minutes=60)
    run_tick(clipdesk)
    assert clipdesk.store.get(desk_clips.SEEN, f"t{post['id']}")["gone"] == 1
    clock.advance(minutes=60)
    run_tick(clipdesk)
    row = clipdesk.store.get(desk_clips.SEEN, f"t{post['id']}")
    assert row["status"] == "expired" and row["why"].startswith("the post is gone")
    assert lanes(clipdesk)["clips_views"] == "Views read for 0 clip drafts and 0 waiting clips; 1 posts were not found."


def test_a_failed_views_lookup_keeps_the_last_views_and_says_so(clipdesk, fake, clock):
    run_tick(clipdesk)
    fake.lookup_statuses = [429]
    clock.advance(minutes=20)
    run_tick(clipdesk)
    [d] = clip_drafts(clipdesk)
    assert d["views"] == 146823 and d["viewsAt"] == "2026-12-13T12:00:00.000Z"
    assert lanes(clipdesk)["clips_views"].startswith("Failed: the views lookup did not answer")
    assert "clips_views" not in {r["purpose"] for r in spend_rows_today(clipdesk)}


def test_lookup_asks_fifty_posts_a_call_paced_and_bills_what_comes_back(monkeypatch):
    asked: list[list[str]] = []
    slept: list[float] = []

    def page(api_key, ids):
        asked.append(list(ids))
        if len(asked) == 3:
            return 503, None, "HTTP 503"
        return 200, {"tweets": [{"id": i, "viewCount": 10, "likeCount": 2, "retweetCount": 1} for i in ids[:-1]]
                     + [{"id": ""}]}, ""

    monkeypatch.setattr(desk_clips, "lookup_page", page)
    monkeypatch.setattr(desk_clips, "_sleep", slept.append)
    ids = [str(10**18 + n) for n in range(130)] + ["not-an-id", str(10**18)]
    got, spend, errors, complete = desk_clips.lookup("k", ids)
    assert [len(a) for a in asked] == [50, 50, 30] and slept == [1.0, 1.0]
    assert len(got) == 98 and got[str(10**18)] == {"views": 10, "likes": 2, "reposts": 1}
    assert spend == [{"purpose": "clips_views", "usd": round(100 * 0.00015, 6), "n": 2}]
    assert errors == [{"source": "clips_x", "error": "views lookup: HTTP 503"}] and complete is False


def test_views_per_hour_and_the_rank_of_a_fresh_clip():
    t = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
    at = lambda m: desk_clips.iso(t + timedelta(minutes=m))                     # noqa: E731
    posted = t - timedelta(hours=1)
    # No earlier reading: the average since the post went up (at least a quarter of an hour).
    assert desk_clips.per_hour([{"at": at(0), "views": 6000}], posted) == 6000
    assert desk_clips.per_hour([{"at": at(0), "views": 600}], t - timedelta(minutes=2)) == 2400
    # Readings: the climb from the oldest one within 70 minutes, at least 10 minutes back.
    hist = [{"at": at(-90), "views": 1000}, {"at": at(-60), "views": 4000}, {"at": at(-5), "views": 9000},
            {"at": at(0), "views": 10000}]
    assert desk_clips.per_hour(hist, posted) == 6000                           # (10,000 - 4,000) in an hour
    assert desk_clips.per_hour(hist[:1] + hist[-1:], posted) == 6000           # only one, 90 min back
    assert desk_clips.per_hour([], posted) is None
    assert desk_clips.projected(10000, 6000.0, posted, t) == 16000             # an hour of the climb
    assert desk_clips.projected(10000, 6000.0, t - timedelta(hours=6), t) == 10000
    # track: a reading minutes after the last replaces it; views never go down; 12 readings at most.
    prev = desk_clips.track(None, {"views": 5000, "likes": 50, "reposts": 5}, posted, t)
    again = desk_clips.track(prev, {"views": 5200, "likes": 51, "reposts": 5}, posted, t + timedelta(minutes=2))
    assert [h["views"] for h in again["viewsHistory"]] == [5200]
    lower = desk_clips.track(again, {"views": 100, "likes": 51, "reposts": 5}, posted, t + timedelta(minutes=30))
    assert lower["views"] == 5200 and lower["viewsPerHour"] == 0.0
    for n in range(20):
        lower = desk_clips.track(lower, {"views": 6000 + n}, posted, t + timedelta(minutes=60 + 20 * n))
    assert len(lower["viewsHistory"]) == desk_clips.HISTORY_MAX


def test_board_draft_serves_views_only_on_clip_drafts(desk):
    from desk.drafts import board_draft, clip_counts
    news_doc = make_draft(desk, views=1000, viewsAt="2026-12-13T12:00:00.000Z")
    assert "views" not in board_draft(news_doc, {}, lean=True)
    # A clip drafted before views were read again (round 1): the counts its post had when it was found.
    old = {"lane": "clips", "hasVideo": True, "detectedAt": "2026-12-13T11:00:00.000Z",
           "clip": {"views": 67723, "likes": 900, "reposts": 40}}
    assert clip_counts(old) == {"views": 67723, "likes": 900, "reposts": 40, "viewsAt": "2026-12-13T11:00:00.000Z"}
    new = {**old, "views": 80000, "likes": 1000, "reposts": 50, "viewsAt": "2026-12-13T12:00:00.000Z",
           "viewsPerHour": 12000, "viewsHistory": [{"at": "2026-12-13T12:00:00.000Z", "views": 80000}]}
    assert clip_counts(new) == {"views": 80000, "likes": 1000, "reposts": 50, "viewsAt": "2026-12-13T12:00:00.000Z",
                                "viewsPerHour": 12000.0}
    assert clip_counts({"lane": "clips", "clip": {}}) == {}


def test_clip_views_settings_are_checked(clipdesk):
    assert board.post(clipdesk, "/board/settings", {"clipMinViews": "45000"})["settings"]["clipMinViews"] == 45000
    for bad, why in (({"clipMinViews": -1}, "clipMinViews must be between 0 and 900000."),
                     ({"clipTopN": 51}, "clipTopN must be between 0 and 50."),
                     ({"clipMinViews": True}, "clipMinViews must be a number.")):
        assert board.post(clipdesk, "/board/settings", bad) == {"error": why}
    assert desk_clips.views_bar({"clipMinViews": 45000, "clipTopN": 3}) == (45000, 3, 9000)
    assert desk_clips.views_bar({}) == (30000, 5, 6000)


def test_a_day_back_reads_more_pages_than_ten_minutes_back():
    now = T0
    searches, discover = desk_clips.plan({"teamClips": True}, {}, now, 0)
    assert discover and {g for g, *_ in searches} == {"league", "team", "community", "discovery"}
    assert all(pages == desk_clips.BACKFILL_PAGES for g, _, qtype, pages in searches if qtype == "Latest")
    since = {g: desk_clips.iso(now - timedelta(minutes=10)) for g in desk_clips.ACCOUNT_GROUPS}
    state = {"since": since, "lastDiscover": desk_clips.iso(now - timedelta(minutes=10))}
    searches, discover = desk_clips.plan({"teamClips": True}, state, now, 0)
    assert not discover and all(pages == desk_clips.MAX_PAGES for *_, pages in searches)


def test_a_kept_moment_that_never_says_valorant_is_held_for_george():
    """14 Dec 2026: two Gentle Mates Rocket League posts (a title celebration, a walkout) were kept as VALORANT."""
    mentions = desk_clips.mention_names([{"handle": "marteen", "twitter": "imthemarteen", "role": "player"}])
    trio = {"author": "gentlemates", "group": "team", "text": "Notre premier titre inter avec ce trio 🩷"}
    moment = {"play": "moment"}
    assert desk_clips.unproven_moment(trio, moment, mentions).startswith("Check it is VALORANT")
    assert desk_clips.unproven_moment({**trio, "text": "We are unstoppable ! @FNATIC"}, moment, mentions)
    for ok in ({**trio, "text": "Champions run starts here #VCT"}, {**trio, "group": "league"},
               {**trio, "text": "they're calling it the slowest neon peek of all time"},
               {**trio, "author": "G2VALORANT"}, {**trio, "text": "@imthemarteen walks out"}):
        assert desk_clips.unproven_moment(ok, moment, mentions) == ""
    assert desk_clips.unproven_moment(trio, {"play": "ace"}, mentions) == ""          # a play shows the HUD


def test_a_clubs_post_naming_its_own_valorant_player_is_valorant(idx):
    """18 Dec 2026, Project Blender: @gentlemates' "KOZZY LE PRODIGE #M8WIN" (497) and @FUTesportsgg's "Wo0t
    🤝aspas again..." (487) were held as "Check it is VALORANT" though each names the club's own rostered
    player. George posted the kozzy play himself. Another club's player, a Rocket League post and a club the
    desk has no account for stay held."""
    mentions = desk_clips.mention_names([])
    other = {"play": "other"}
    kozzy = {"author": "gentlemates", "group": "team", "text": "KOZZY LE PRODIGE #M8WIN https://t.co/uxFlL4rJYH"}
    fut = {"author": "FUTesportsgg", "group": "team", "text": "Wo0t 🤝aspas again... https://t.co/aqiComj1kF"}
    assert desk_clips.unproven_moment(kozzy, other, mentions, idx) == ""
    assert desk_clips.unproven_moment(fut, other, mentions, idx) == ""
    held = "Check it is VALORANT"
    assert desk_clips.unproven_moment(kozzy, other, mentions).startswith(held)                  # no roster to read
    assert desk_clips.unproven_moment({**kozzy, "text": "aspas LE PRODIGE"}, other, mentions, idx).startswith(held)
    assert desk_clips.unproven_moment({**kozzy, "text": "Notre premier titre inter avec ce trio 🩷"}, other,
                                      mentions, idx).startswith(held)
    assert desk_clips.unproven_moment({**kozzy, "author": "someclub"}, other, mentions, idx).startswith(held)


def test_the_held_moment_goes_to_the_held_column(clipdesk, fake, judge, monkeypatch):
    board.post(clipdesk, "/board/settings", {"clipMoments": True})
    walkout = video_tweet("2131990000000000041", "gentlemates", "We are unstoppable !", media="2131990000000000042",
                          ms=30000, views=52905)
    fake.clip_tweets = [walkout]

    def team_search_only(api_key, query, query_type, cursor=""):           # found by the team accounts' search
        status, data, err = fake.clip_search(api_key, query, query_type, cursor)
        return status, (data if "from:gentlemates" in query else {**data, "tweets": []}), err

    monkeypatch.setattr(desk_clips, "search", team_search_only)
    judge.by_author = {"@gentlemates": ace_for("", team="Gentle Mates", play="moment",
                                               caption="{{Gentle Mates}} walk out at Red Bull Home Ground")}
    run_tick(clipdesk)
    [d] = clip_drafts(clipdesk)
    assert d["column"] == "held" and d["holdReason"].startswith("Check it is VALORANT")


def test_plays_only_by_default_a_kept_moment_is_rejected(clipdesk, fake, judge):
    """George, 14 Dec 2026: "keep it to plays". The judge is told so, and a moment it keeps anyway is rejected."""
    walkout = video_tweet("2131990000000000051", "FNATIC", "Walking out at Red Bull Home Ground #VALORANT",
                          media="2131990000000000052", ms=30000, views=90000)
    fake.clip_tweets = [walkout]
    judge.by_author = {"@FNATIC": ace_for("", play="moment", caption="{{FNATIC}} walk out at Red Bull Home Ground")}
    run_tick(clipdesk)
    assert clip_drafts(clipdesk) == []
    assert judge.systems and all(sys == desk_clips.JUDGE_SYSTEM_PLAYS for sys in judge.systems)
    row = clipdesk.store.get(desk_clips.SEEN, f"t{walkout['id']}")
    assert row["status"] == "rejected" and row["why"] == desk_clips.PLAYS_ONLY_WHY


def test_a_moment_waiting_under_the_bar_from_before_plays_only_is_rejected(clipdesk, fake, judge, clock):
    board.post(clipdesk, "/board/settings", {"clipMinViews": 50000, "clipTopN": 0, "clipMoments": True})
    post = video_tweet("2131990000000000061", "FNATIC", "Celebration #VALORANT", media="2131990000000000062",
                       ms=25000, at=OLD, views=20000)
    fake.clip_tweets = [post]
    judge.by_author = {"@FNATIC": ace_for("", play="moment", caption="{{FNATIC}} celebrate the win")}
    run_tick(clipdesk)
    assert judge.systems == [desk_clips.JUDGE_SYSTEM]                       # moments on: the moment rule is in
    assert clipdesk.store.get(desk_clips.SEEN, f"t{post['id']}")["status"] == "waiting"

    board.post(clipdesk, "/board/settings", {"clipMoments": False})
    fake.clip_tweets = []
    fake.clip_views[post["id"]] = {"views": 80000, "likes": 3000, "reposts": 300}
    clock.advance(hours=1)
    run_tick(clipdesk)
    assert clip_drafts(clipdesk) == [] and len(judge.calls) == 1             # its old verdict is not drafted
    row = clipdesk.store.get(desk_clips.SEEN, f"t{post['id']}")
    assert row["status"] == "rejected" and row["why"] == desk_clips.PLAYS_ONLY_WHY


def test_the_plays_only_prompt_drops_the_moment_rule():
    plays, full = desk_clips.JUDGE_SYSTEM_PLAYS, desk_clips.JUDGE_SYSTEM
    for old, new in desk_clips._JUDGE_PLAYS_ONLY:                            # noqa: SLF001
        assert old in full and old not in plays and new in plays
    assert "a walkout, something funny" not in plays and "moments that show no play" in plays
    assert desk_clips.judge_system(False) == plays and desk_clips.judge_system(True) == full


def test_other_posts_are_listed_with_one_source_link_per_account():
    doc = {"clip": {"tweetId": "1", "author": "FNATIC", "alsoBy": []},
           "sources": [{"who": "FNATIC", "lane": "x", "url": "https://x.com/FNATIC/status/1", "aggregator": False}]}
    refs = [{"author": "FNATIC", "tweetId": "2", "url": "https://x.com/FNATIC/status/2", "views": 5321},
            {"author": "redbullgaming", "tweetId": "3", "url": "https://x.com/redbullgaming/status/3", "views": 11677},
            {"author": "FNATIC", "tweetId": "1", "url": "https://x.com/FNATIC/status/1", "views": 49900}]
    out = desk_clips._listed(doc, refs)                                     # noqa: SLF001
    assert [(o["author"], o["views"]) for o in out["clip"]["others"]] == [("redbullgaming", 11677), ("FNATIC", 5321)]
    assert [s["who"] for s in out["sources"]] == ["FNATIC", "redbullgaming"]
    assert out["clip"]["alsoBy"] == ["FNATIC", "redbullgaming"]


def test_one_account_s_clips_of_a_player_are_different_plays_unless_the_play_matches():
    """14 Dec 2026: three new FNATIC Minny clips were held back as a day-old Minny round of the same length."""
    def post(author, ms):
        return {"author": author, "durationMs": ms}
    round_ = {"player": "Minny", "play": "round", "opponent": "LOUD"}
    recent = [{"draftId": 12, "author": "FNATIC", "player": "minny", "playKey": "", "durationMs": 21000}]
    assert desk_clips.same_play(post("FNATIC", 21200), round_, recent) is None
    assert desk_clips.same_play(post("FNATIC_JP", 21200), round_, recent) == 12         # a re-upload of the cut
    ace = {"player": "Minny", "play": "ace", "opponent": "LOUD"}
    keyed = [{**recent[0], "playKey": desk_clips.play_key(ace)}]
    assert desk_clips.same_play(post("FNATIC", 30000), ace, keyed) == 12               # the same ace again
    assert not desk_clips.same_clip((post("FNATIC", 21000), round_), (post("FNATIC", 21200), round_))
    assert desk_clips.same_clip((post("FNATIC", 21000), round_), (post("Esports_stories", 21200), round_))


def test_the_judge_is_told_only_official_events_count_and_fan_accounts_re_post():
    prompt = " ".join(desk_clips.JUDGE_SYSTEM.split())
    assert "only official events count" in prompt
    assert "Fan clip accounts re-post other accounts' clips" in prompt
