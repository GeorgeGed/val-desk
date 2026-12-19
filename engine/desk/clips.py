"""The Clips lane: VALORANT match clips from X, as drafts George can paste with their video.

George, 14 Dec 2026: "ideally we want to be posting the clips that have got the most amount of views".
So views decide what is drafted, and every young clip draft carries its current views.

Every RUN_EVERY the tick runs this lane (Tick.step "clips", after the news drafts):
  1. X (twitterapi.io advanced search) for posts with a native video:
       league     official VCT and league accounts + Settings "organizerAccounts"
       team       official team accounts (Settings "teamClips")
       community  fan clip accounts that re-post pro clips (COMMUNITY_ACCOUNTS)
       clip       Settings "clipAccounts"
       discovery  keyword searches over the last 24 h in Top order (viral VALORANT videos, VCT /
                  Champions / Kickoff event clips, named plays), once an hour
     Account searches pick up where the last run stopped; the first run (or /tick?backfill_h=)
     reads 24 h back.
  2. Views, every REFRESH_EVERY (refresh): one batched lookup (/twitter/tweets, 50 posts a call,
     paced) reads the current views, likes and reposts of the posts behind the clip drafts under 48 h
     old and of the posts still waiting. Each keeps viewsAt, a short viewsHistory, viewsPerHour (the
     climb over the last hour, else the average since the post went up) and rankViews: its views,
     plus LOOKAHEAD_H hours of its climb while it is under FRESH old.
  3. Posts become candidates (mp4 3-120 s, not a reply or repost, author not blocked), deduped by
     post id, by video media id (a repost of the same video on X shares it: the most-viewed post of
     it is kept) and by the original post a repost points at. A post naming another game (CS2,
     RLCS...) stops here. A post under JUDGE_SHARE of the views bar (rankViews) waits unjudged and
     its views are read again; still under it after QUIET_AFTER, it is dropped. The rest go to
     Claude (the desk's draftModel) in batches, most-viewed first, each post with its video's poster
     frame, every account's best first (judge_order): game + evidence (a kept clip must be VALORANT),
     keep, a score, and the caption with every name in {{braces}}.
  4. Kept clips of the same play (same player, play and opponent, or the same player in a video of
     the same length) are one card: the most-viewed post is the source, the others are listed. A
     play already drafted in the last 48 h is not drafted again. A play is drafted once its
     rankViews pass Settings "clipMinViews", or once it is in the top "clipTopN" kept plays of the
     last 24 h (and over the JUDGE_SHARE floor); under that it waits, and a later run drafts it if
     it climbs. At most MAX_DRAFTS a run and MAX_PER_ACCOUNT per account, most-viewed first: names
     get roster flags here (never guessed), dashes, links, hashtags and @s go, "[@source]" goes
     last. The mp4 (720p when it fits) is stored under clips/<draft>/<media>.mp4; image 1 is the
     video's poster frame; image 2 is a Riot Flickr photo of the player or team, filled by the Mac
     helper through the usual photo jobs.
  5. Videos older than VIDEO_DAYS are deleted from storage; their drafts say so.

/board/video/<id>?part=N (board_get) hands the mp4 out in base64 parts (video_part below).
State: cursors/clips (its own doc, so the news intake never races it: cursors, the 48 h tally of
accounts posting other games) and the clipseen collection (one row per post and per video media id;
single-field queries only).
"""
from __future__ import annotations

import base64
import io
import json
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any, Callable

import requests

from news import claude as news_claude
from news import photos as news_photos
from news import roster as news_roster
from news import x as news_x
from news import xapi as news_xapi
from news._text import strip_flags
from news._util import parse_when
from news.copycheck import first_person_word, without_bullets

from . import shrink
from .drafts import (GENERIC_MARKET, get_draft, get_extras, market_title, mutate_draft, new_draft, new_ids,
                     put_draft, set_extras, slot_with_bytes, source_entry)
from .images import slot_key
from .photojobs import assign, event_fallback, lean_choice, ready_slot, record_use
from .photopick import apply_fields, retry_fields
from .settings import DESK_DEFAULTS
from .store import CURSORS, DRAFTS, QUEUE
from .util import first_line, iso, parse_iso, to_int
from .videos import MAX_PART_BYTES, MIME, PART_BYTES, PREFIX, draft_of, video_key, videos_for

CURSOR_DOC = "clips"
SEEN = "clipseen"
LANE = "clips"

RUN_EVERY = timedelta(minutes=10)
DISCOVER_EVERY = timedelta(hours=1)
PRUNE_EVERY = timedelta(hours=1)
WINDOW = timedelta(hours=24)          # clips older than this are never drafted
OVERLAP = timedelta(minutes=10)       # search-index lag on the account searches
SEEN_DAYS = 7
VIDEO_DAYS = 3
DUP_WINDOW = timedelta(hours=48)      # a clip of a play drafted in this window is the same clip
DUP_MS = 500                          # same player and the same length within this: a re-upload
KEYED_PLAYS = {"ace", "clutch", "multikill", "shot"}  # same player, play and opponent: the same play

MIN_START_S = 75.0                    # the lane starts only with this much of the tick's 240 s left
PER_CLIP_S = 25.0                     # and drafts one more clip only with this much left
PHOTO_INLINE_S = 30.0                 # below this, image 2 goes to the queue (a pick makes up to 12 searches)
MAX_PAGES = 3                         # per account search per run
BACKFILL_PAGES = 8                    # when a search reads more than an hour back (a 24 h read of the team
                                      # accounts on 13 Dec was 69 video posts: 4 pages)
JUDGE_MAX = 36                        # clips sent to Claude per run (the time left decides first)
JUDGE_BATCH = 12
MAX_DRAFTS = 5                        # drafts per run
MAX_PER_ACCOUNT = 2                   # drafts per credited account per run; the rest wait for the next run
MAX_ATTEMPTS = 2                      # downloads per clip before it is given up
MAX_WAITING = 400                     # posts carried to the next run (a 24 h read is 170 posts)
NOISY_AFTER = 3                       # an account with this many other-game posts in 48 h and nothing kept
                                      # is judged after every other account

# Views (George, 14 Dec 2026: post "the clips that have got the most amount of views").
REFRESH_EVERY = timedelta(minutes=20)  # views are read again this often (a run lands up to a tick early)
REFRESH_SLACK = timedelta(minutes=2)
REFRESH_DRAFTS = timedelta(hours=48)   # clip drafts this young get their views read again
REFRESH_SKIP = ("skipped", "duplicate")   # clip drafts George skipped keep the views they had
LOOKUP_BATCH = 50                     # /twitter/tweets takes at most 50 ids a call (docs.twitterapi.io, 14 Dec)
LOOKUP_GAP_S = 1.0                    # between lookup calls, on top of news.x's own spacing (the key is shared)
HISTORY_MAX = 12                      # viewsHistory snapshots kept: about 4 h at one every 20 min
RATE_MIN_GAP = timedelta(minutes=10)  # viewsPerHour needs two snapshots at least this far apart,
RATE_SPAN = timedelta(minutes=70)     # read over at most about this long
FRESH = timedelta(hours=6)            # a younger clip is ranked on its views plus LOOKAHEAD_H hours of its climb
LOOKAHEAD_H = 1.0                     # 14 Dec 2026, 37 posts under 6 h old read twice, 66 min apart: their view rate
                                      # halved in about 55 min (median decay time 1.3 h). viewsPerHour averages the
                                      # last hour, a bit above the current rate, so about an hour of it was to come
JUDGE_SHARE = 0.2                     # under this share of clipMinViews (rankViews) a post waits unjudged
QUIET_AFTER = timedelta(hours=12)     # ... and is dropped once it is this old and still under it
SLOW_AFTER = timedelta(hours=3)       # a waiting post older than this has its views read about hourly
SLOW_EVERY = timedelta(minutes=55)
GONE_AFTER = 2                        # lookups that succeeded without the post: it was deleted or made private
MAX_OTHERS = 10                       # other posts of the same play listed on a draft
MAX_SOURCES = 4                       # source links on a draft: the source, the video's owner, then the others

MIN_VIDEO_MS = 3_000
MAX_VIDEO_MS = 120_000
MAX_VIDEO_BYTES = 24 * 1024 * 1024
MAX_BITRATE = 2_500_000               # 720p (2176 kbps) is X's usual best below 1080p
MIN_PART_KB, PART_KB, MAX_PART_KB = 48, PART_BYTES // 1024, MAX_PART_BYTES // 1024    # all multiples of 3
X_TIMEOUT_S = 20.0
HTTP_TIMEOUT = (5.0, 30.0)
UA = "Mozilla/5.0 (compatible; val-desk-clips/1.0)"
MAX_QUERY_CHARS = 480                 # the API refuses queries over 512 characters
FRAME_PX = 1024                       # the judge sees each video's poster frame at most this wide
# The judge's max_tokens: base + per clip (judge_tokens). 400 + 320 cut six answers on 18-19 Dec, all small batches:
# one clip at 720 (five times, 16:40 UTC 19 Dec among them), two at 1040; three or more clips never. What Sonnet 5.5
# writes before its call does not shrink with the batch, so the base carries it (intake phase 10). A lone clip that is
# still cut is asked once more with twice the room, up to JUDGE_TOKENS_MAX.
JUDGE_TOKENS = (1200, 320)
JUDGE_TOKENS_MAX = 8000
FRAME_WORKERS = 6
MAX_POSTER_BYTES = 4 * 1024 * 1024

# Official league and organizer accounts (all checked on X, 13 Dec 2026).
LEAGUE_ACCOUNTS = ("ValorantEsports", "valesportsna", "vct_emea", "vctpacific", "valesports_cn", "valesports_jp",
                   "valesportsbr", "valesports_tr", "redbullgaming")
# Official team accounts -> the team as the roster names it (all checked on X, 13 Dec 2026). Where a club
# has a VALORANT account, that one; multi-game club accounts post other games too, which the judge drops.
TEAM_ACCOUNTS = {
    "Sentinels": "Sentinels", "100T_VAL": "100 Thieves", "C9VAL": "Cloud9", "EvilGeniuses": "Evil Geniuses",
    "G2VALORANT": "G2 Esports", "NRGgg": "NRG", "Envy": "ENVY", "LeviatanGG": "LEVIATÁN", "KRUesports": "KRÜ Esports",
    "LOUDgg": "LOUD", "MIBR": "MIBR", "FURIA": "FURIA", "FNATIC": "FNATIC", "HereticsVal": "Team Heretics",
    "TeamVitality": "Team Vitality", "KarmineCorp": "Karmine Corp", "NAVIValorant": "Natus Vincere",
    "TeamLiquid": "Team Liquid", "GIANTXGG": "GIANTX", "gentlemates": "Gentle Mates", "FUTesportsgg": "FUT Esports",
    "eternalfiregg": "Eternal Fire", "pprxteam": "Paper Rex", "DRX_VALORANT": "KIWOOM DRX", "T1": "T1",
    "T1VALORANT": "T1",
    "GenG": "Gen.G", "teamrrqofficial": "Rex Regum Qeon", "teamsecret": "Team Secret", "zetadivision": "ZETA DIVISION",
    "GlobalEsportsIn": "Global Esports", "FPX_Esports": "FunPlus Phoenix", "WolvesEsports": "Wolves Esports",
}
# Fan clip accounts that re-post pro clips (seen in the round-1 runs, 13-14 Dec 2026). Their posts are judged
# like any other: plays by pros at official events only. The same play from a team account is one card.
COMMUNITY_ACCOUNTS = ("VCTScrims", "round_vct", "Esports_stories", "ValorantHQQ")
# Top-order searches over the last 24 h, once an hour. On 14 Dec "viral" found the most-viewed VALORANT videos
# from accounts the lane does not follow (FNATIC_JP's 151k marteen ace), "events" the VCT, Champions and Kickoff
# clip posts, "plays" named plays (HYUNMIN_yt's own 77k 4K).
DISCOVER_QUERIES = (
    ("viral", "(valorant OR vct OR #VALORANT OR #VCT) filter:native_video min_faves:400 "
              "-filter:replies -filter:retweets"),
    ("events", "(vct OR #VCT OR kickoff OR #VCTKickoff OR champions OR #VALORANTChampions OR masters OR "
               "\"home ground\" OR #RedBullHomeGround OR challengers OR \"game changers\") (valorant OR vct OR "
               "#VALORANT OR #VCT) filter:native_video min_faves:50 -filter:replies -filter:retweets"),
    ("plays", "(ace OR clutch OR 4k OR 5k OR 1v2 OR 1v3 OR 1v4 OR 1v5 OR collat OR \"what a\") (valorant OR vct OR "
              "#VALORANT OR #VCT) filter:native_video min_faves:100 -filter:replies -filter:retweets"),
)
ACCOUNT_FILTERS = "filter:native_video -filter:replies -filter:retweets"
ACCOUNT_GROUPS = ("league", "team", "community", "clip")
GROUP_WEIGHT = {"league": 1.5, "team": 1.25, "clip": 1.25, "community": 1.0, "discovery": 1.0}
ACCOUNT_LABEL = {"league": "official league account", "team": "official team account",
                 "clip": "clip account George follows",
                 "community": "fan clip account: it re-posts other accounts' clips, judge the clip itself",
                 "discovery": "found by search"}

_URL = re.compile(r"https?://\S+", re.I)
_AT = re.compile(r"(?<![\w@])@(\w{1,15})")
_MENTION = re.compile(r"(?<![\w@])@(\w{1,15})")
# Words in a post that say it is VALORANT (unproven_moment): the game, its events and the agent names that
# are not everyday words.
_VAL_TEXT = re.compile(r"valorant|\bvct|kickoff|champions|masters|home ?ground|rbhg|challengers|game changers|"
                       r"ascension|\b(jett|raze|sova|reyna|killjoy|kay/?o|yoru|skye|gekko|cypher|brimstone|neon|"
                       r"tejo|vyse|waylay)\b", re.I)
_DASH = re.compile(r"\s*[–—]\s*")
_BRACES = re.compile(r"\{\{\s*([^{}\n]{1,48}?)\s*\}\}")
_POSSESSIVE = re.compile(r"^['’]s\b")
_SPACES = re.compile(r"[ \t ]{2,}")
_SPACE_PUNCT = re.compile(r"\s+([,.!?:;])")
# Words that only another game's post or caption uses (club accounts post every game they play).
_OTHER_GAMES = re.compile(
    r"\b(cs2|cs:?go|counter[- ]?strike|awp|pgl(?:major)?|dust ?2|mirage|overpass|anubis|vertigo|league of legends|"
    r"lck|lec|lpl|dota ?2?|fortnite|fncs|overwatch|owcs|apex legends|rocket league|rlcs|mobile legends|mlbb|"
    r"free fire|call of duty|cdl|warzone|rainbow six|r6 siege|ea fc|fifa)\b", re.I)
_HANDLE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
_SIZE = re.compile(r"/(\d{2,5})x(\d{2,5})/")
_MEDIA_PATH = re.compile(r"/(?:amplify_video|ext_tw_video|tweet_video)/(\d+)/")
PLAYS = {"ace", "clutch", "multikill", "shot", "round", "win", "moment", "other"}

_sleep = time.sleep                   # between lookup calls; tests replace it


class ClipError(Exception):
    """A sentence about one clip (download refused, file too big, not an mp4)."""


# ── X ─────────────────────────────────────────────────────────────────────────
def search(api_key: str, query: str, query_type: str, cursor: str = "") -> tuple[int | None, Any, str]:
    """One advanced-search page: (status, json, error). Tests replace this."""
    return news_x._get(news_x.SEARCH_URL, api_key,  # noqa: SLF001 - the news port's retrying GET
                       {"query": query, "queryType": query_type, "cursor": cursor}, X_TIMEOUT_S)


def account_queries(handles: list[str], since_s: int, limit: int = MAX_QUERY_CHARS) -> list[str]:
    """(from:a OR from:b ...) + filters + since_time, packed so each query stays under the API's limit."""
    seen: dict[str, str] = {}
    for h in handles:
        h = str(h or "").strip().lstrip("@")
        if _HANDLE.match(h):
            seen.setdefault(h.lower(), h)
    tail = f" {ACCOUNT_FILTERS} since_time:{int(since_s)}"
    out: list[str] = []
    cur: list[str] = []
    for h in sorted(seen.values(), key=str.lower):
        trial = cur + [h]
        q = "(" + " OR ".join(f"from:{x}" for x in trial) + ")" + tail
        if cur and len(q) > limit:
            out.append("(" + " OR ".join(f"from:{x}" for x in cur) + ")" + tail)
            cur = [h]
        else:
            cur = trial
    if cur:
        out.append("(" + " OR ".join(f"from:{x}" for x in cur) + ")" + tail)
    return out


def fetch(api_key: str, plan: list[tuple[str, str, str, int]]) -> tuple[list[tuple[str, dict]], list[dict],
                                                                       list[dict], set[str]]:
    """plan: (group, query, queryType, pages). Returns ([(group, tweet)], spend, errors, groups that failed)."""
    found: list[tuple[str, dict]] = []
    errors: list[dict] = []
    failed: set[str] = set()
    calls = tweets = 0
    billed: float | None = None                                         # the X API's bill (news/xapi.py)
    for group, query, qtype, pages in plan:
        cursor = ""
        for _ in range(max(1, pages)):
            status, data, err = search(api_key, query, qtype, cursor)    # paced; retries a 429 (news.x._get)
            usd = news_xapi.usd_of(data)
            if usd is not None:
                billed = (billed or 0.0) + usd
            if status != 200:                                           # not billed, as news.x counts it
                errors.append({"source": "clips_x", "error": f"{group} search: {err or status}"})
                failed.add(group)
                break
            calls += 1
            got = news_x._tweets_of(data)  # noqa: SLF001
            tweets += len(got)
            found += [(group, t) for t in got]
            cursor = str((data or {}).get("next_cursor") or "")
            if not (data or {}).get("has_next_page") or not cursor:
                break
    usd = billed if billed is not None else (calls + tweets) * news_x.USD_PER_UNIT
    spend = [{"purpose": "clips_x", "usd": round(usd, 6), "n": calls}] if calls or billed else []
    return found, spend, errors, failed


# ── candidates ────────────────────────────────────────────────────────────────
def _num(v: Any) -> int:
    return max(0, to_int(v, 0))


def _variant(v: dict) -> dict | None:
    url = str(v.get("url") or "")
    if v.get("content_type") != "video/mp4" or not url.startswith("https://video.twimg.com/"):
        return None
    m = _SIZE.search(url)
    return {"url": url, "bitrate": _num(v.get("bitrate")), "w": int(m.group(1)) if m else 0,
            "h": int(m.group(2)) if m else 0}


def _original(media: dict, author: str) -> tuple[str, str]:
    """(original post id, original author) when this post shows someone else's video."""
    sid = str(media.get("source_status_id_str") or "")
    if not sid.isdigit():
        return "", ""
    url = str(media.get("expanded_url") or "")
    m = re.match(r"^https?://(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/status/(\d+)", url)
    who = m.group(1) if m and m.group(1).lower() not in ("i", author.lower()) else ""
    return sid, who


def candidate(t: dict, group: str) -> tuple[dict | None, str]:
    """(candidate, "") or (None, why it is not one)."""
    tid = str(t.get("id") or "")
    author = (t.get("author") or {}) if isinstance(t.get("author"), dict) else {}
    handle = str(author.get("userName") or "")
    if not tid.isdigit() or not _HANDLE.match(handle):
        return None, "unreadable post"
    if t.get("isReply") or t.get("isRetweet") or t.get("retweeted_tweet"):
        return None, "reply or repost"
    vids = [m for m in news_x._media_list(t) if isinstance(m, dict) and m.get("type") == "video"]  # noqa: SLF001
    if not vids:
        return None, "no video"
    media = vids[0]
    info = media.get("video_info") or {}
    variants = [v for v in (_variant(x) for x in info.get("variants") or [] if isinstance(x, dict)) if v]
    if not variants:
        return None, "no mp4"
    variants.sort(key=lambda v: v["bitrate"])
    media_id = str(media.get("id_str") or "")
    if not media_id.isdigit():
        m = _MEDIA_PATH.search(variants[0]["url"])
        media_id = m.group(1) if m else ""
    posted = parse_when(t.get("createdAt"))
    if posted is None or not media_id:
        return None, "unreadable post"
    sid, original = _original(media, handle)
    orig = media.get("original_info") or {}
    return {
        "tweetId": tid, "url": str(t.get("url") or f"https://x.com/{handle}/status/{tid}"),
        "author": handle, "authorName": str(author.get("name") or "")[:60], "followers": _num(author.get("followers")),
        "group": group, "postedAt": iso(posted), "text": str(t.get("text") or "")[:700], "lang": str(t.get("lang") or ""),
        "likes": _num(t.get("likeCount")), "reposts": _num(t.get("retweetCount")), "quotes": _num(t.get("quoteCount")),
        "views": _num(t.get("viewCount")), "durationMs": _num(info.get("duration_millis")), "mediaId": media_id,
        "poster": str(media.get("media_url_https") or ""), "variants": variants,
        "w": _num(orig.get("width")), "h": _num(orig.get("height")),
        "sourceStatusId": sid, "originalAuthor": original, "sensitive": bool(t.get("possiblySensitive")),
    }, ""


def usable(c: dict, now: datetime, blocked: set[str]) -> str:
    """"" when the candidate may go to the judge, else why not."""
    posted = parse_iso(c.get("postedAt"))
    if posted is None or now - posted > WINDOW:
        return "older than 24 hours"
    if c["author"].lower() in blocked or (c.get("originalAuthor") or "").lower() in blocked:
        return "blocked account"
    if c.get("sensitive"):
        return "marked sensitive"
    if not MIN_VIDEO_MS <= c["durationMs"] <= MAX_VIDEO_MS:
        return f"video is {c['durationMs'] // 1000} s"
    if pick_variant(c["variants"], c["durationMs"]) is None:
        return "video too big"
    return ""


def pre_score(c: dict, now: datetime) -> float:
    """Engagement, account weight and freshness: the order clips go to the judge in."""
    posted = parse_iso(c.get("postedAt")) or now
    age_h = max(0.0, (now - posted).total_seconds() / 3600.0)
    eng = c["likes"] + 3 * c["reposts"] + 2 * c["quotes"] + c["views"] / 200.0
    return GROUP_WEIGHT.get(c["group"], 1.0) * math.log1p(eng) / (1.0 + age_h / 8.0)


def rank_of(c: dict) -> int:
    """What a clip is ranked on: rankViews (views, plus the climb of a fresh clip), else its views."""
    rv = c.get("rankViews")
    return int(rv) if isinstance(rv, (int, float)) and not isinstance(rv, bool) else _num(c.get("views"))


def judge_order(cands: list[dict], now: datetime, last: set[str] | frozenset[str] = frozenset()) -> list[dict]:
    """Every account's best clip first, then every account's second best, and so on, each round
    most-viewed first (rank_of, then pre_score): one club posting twenty clips of another game never
    fills the judge's batch. Posts by the accounts in last (other_game_accounts) come after everyone
    else's."""
    def rounds(group: list[dict]) -> list[dict]:
        by_account: dict[str, list[dict]] = {}
        for c in sorted(group, key=lambda c: (rank_of(c), pre_score(c, now)), reverse=True):
            by_account.setdefault((c.get("originalAuthor") or c["author"]).lower(), []).append(c)
        queues = list(by_account.values())         # in order of each account's best clip
        out: list[dict] = []
        for depth in range(max((len(q) for q in queues), default=0)):
            out += [q[depth] for q in queues if len(q) > depth]
        return out

    return rounds([c for c in cands if c["author"].lower() not in last]) + \
        rounds([c for c in cands if c["author"].lower() in last])


def load_tally(state: dict, now: datetime) -> dict[str, dict]:
    """Per account (lowercase), from cursors/clips: o = posts of another game (or of no clear game) and
    k = clips kept, counted since `since`; a count older than 48 h starts again."""
    out: dict[str, dict] = {}
    for account, t in (state.get("tally") or {}).items():
        since = parse_iso((t or {}).get("since"))
        if since is not None and now - since < DUP_WINDOW:
            out[str(account)] = {"o": to_int(t.get("o"), 0), "k": to_int(t.get("k"), 0), "since": t["since"]}
    return out


def count(tally: dict[str, dict], author: str, key: str, now: datetime) -> None:
    t = tally.setdefault(author.lower(), {"o": 0, "k": 0, "since": iso(now)})
    t[key] = int(t.get(key) or 0) + 1


def other_game_accounts(tally: dict[str, dict]) -> set[str]:
    """Accounts with NOISY_AFTER or more posts of another game in 48 h and nothing kept: a club account on
    another game's big day. Their posts go to the judge after everyone else's."""
    return {a for a, t in tally.items() if t.get("o", 0) >= NOISY_AFTER and not t.get("k")}


def pick_variant(variants: list[dict], duration_ms: int) -> dict | None:
    """The best mp4 at or under MAX_BITRATE that fits MAX_VIDEO_BYTES, else the smallest that fits."""
    secs = max(1.0, duration_ms / 1000.0)

    def est(v: dict) -> int:
        return int(v["bitrate"] / 8 * secs * 1.08) + 150_000

    fits = [v for v in sorted(variants, key=lambda v: v["bitrate"]) if est(v) <= MAX_VIDEO_BYTES]
    good = [v for v in fits if v["bitrate"] <= MAX_BITRATE]
    if good:
        return good[-1]
    return fits[0] if fits else None


def post_ref(c: dict) -> dict:
    """Another post of a draft's play, as the draft lists it."""
    return {"author": c["author"], "tweetId": c["tweetId"], "url": c.get("url") or "", "views": _num(c.get("views"))}


def dedupe(cands: list[dict], now: datetime) -> list[dict]:
    """One candidate per video: the most-viewed post of it (on a tie the original upload, then the best
    pre_score). The others are listed in alsoBy (handles) and dupPosts (post_ref)."""
    by_media: dict[str, list[dict]] = {}
    for c in cands:
        by_media.setdefault(c["mediaId"], []).append(c)
    out = []
    for group in by_media.values():
        ids = {c["tweetId"] for c in group}
        pointed_at = {x.get("sourceStatusId") for x in group}

        def key(c: dict) -> tuple:
            original = c["tweetId"] in pointed_at or not c.get("sourceStatusId")
            return _num(c.get("views")), original, pre_score(c, now), c["tweetId"]

        best = dict(max(group, key=key))
        rest = sorted((c for c in group if c["tweetId"] != best["tweetId"]), key=lambda c: -_num(c.get("views")))
        best["alsoBy"] = sorted({c["author"] for c in rest})[:5]
        best["dupTweetIds"] = sorted(ids - {best["tweetId"]})
        best["dupPosts"] = [post_ref(c) for c in rest][:5]
        out.append(best)
    return out


# ── views ─────────────────────────────────────────────────────────────────────
def counts_of(t: dict) -> dict:
    """{views, likes, reposts} of a post as twitterapi.io answers it."""
    return {"views": _num(t.get("viewCount")), "likes": _num(t.get("likeCount")),
            "reposts": _num(t.get("retweetCount"))}


def per_hour(history: list[dict], posted: datetime | None) -> float | None:
    """Views an hour now: the climb from the oldest snapshot within RATE_SPAN of the newest (at least
    RATE_MIN_GAP before it; else the newest such snapshot), or, with no snapshot that far back, the
    average since the post went up."""
    pts = [(parse_iso(h.get("at")), to_int(h.get("views"), -1)) for h in history or [] if isinstance(h, dict)]
    pts = [(t, v) for t, v in pts if t is not None and v >= 0]
    if not pts:
        return None
    t1, v1 = pts[-1]
    older = [(t, v) for t, v in pts[:-1] if t1 - t >= RATE_MIN_GAP]
    if older:
        within = [p for p in older if t1 - p[0] <= RATE_SPAN]
        t0, v0 = within[0] if within else older[-1]
        return max(0.0, (v1 - v0) / ((t1 - t0).total_seconds() / 3600.0))
    if posted is None:
        return None
    return v1 / max(0.25, (t1 - posted).total_seconds() / 3600.0)


def projected(views: int, vph: float | None, posted: datetime | None, now: datetime) -> int:
    """rankViews: the views, plus LOOKAHEAD_H hours of the current climb while the clip is under FRESH old.
    Views on X mostly come in the first hours, so a fast climber is drafted while it is still fresh."""
    if vph is None or posted is None or now - posted >= FRESH:
        return int(views)
    return int(views + vph * LOOKAHEAD_H)


def track(prev: dict | None, got: dict, posted: datetime | None, now: datetime) -> dict:
    """The views fields after one reading (got: counts_of): views, likes, reposts, viewsAt, viewsHistory,
    viewsPerHour (when known) and rankViews. Views never go down on X: a lower reading keeps the last."""
    prev = prev or {}
    hist = [h for h in prev.get("viewsHistory") or [] if isinstance(h, dict) and h.get("at")]
    last = parse_iso(hist[-1]["at"]) if hist else None
    if last is not None and now - last < timedelta(minutes=5):
        hist = hist[:-1]                         # two readings minutes apart: the newer one stands
    views = max(_num(got.get("views")), _num(prev.get("views")) if prev.get("viewsAt") else 0)
    hist = (hist + [{"at": iso(now), "views": views}])[-HISTORY_MAX:]
    vph = per_hour(hist, posted)
    out = {"views": views, "likes": _num(got.get("likes")) or _num(prev.get("likes")),
           "reposts": _num(got.get("reposts")) or _num(prev.get("reposts")), "viewsAt": iso(now),
           "viewsHistory": hist, "rankViews": projected(views, vph, posted, now)}
    if vph is not None:
        out["viewsPerHour"] = round(vph, 1)
    return out


def start_tracking(c: dict, now: datetime) -> dict:
    """A new candidate's views fields, from the search answer that found it."""
    c.update(track(None, c, parse_iso(c.get("postedAt")), now))
    return c


def views_bar(settings: dict) -> tuple[int, int, int]:
    """(clipMinViews, clipTopN, floor): the views bar, how many of the day's top plays are drafted under
    it, and the floor under which a post is neither judged nor drafted."""
    min_views = max(0, to_int(settings.get("clipMinViews"), DESK_DEFAULTS["clipMinViews"]))
    top_n = max(0, to_int(settings.get("clipTopN"), DESK_DEFAULTS["clipTopN"]))
    return min_views, top_n, int(min_views * JUDGE_SHARE)


def lookup_page(api_key: str, ids: list[str]) -> tuple[int | None, Any, str]:
    """One /twitter/tweets call for up to LOOKUP_BATCH post ids: (status, json, error). Tests replace this.
    On the X API the counts alone are read (no quoted posts, no usernames)."""
    params: dict[str, Any] = {"tweet_ids": ",".join(ids)}
    if isinstance(api_key, news_xapi.XApiKey):
        params["_light"] = True
    return news_x._get(news_x.TWEETS_URL, api_key, params, X_TIMEOUT_S)  # noqa: SLF001


def lookup(api_key: str, ids: list[str]) -> tuple[dict[str, dict], list[dict], list[dict], bool]:
    """Current counts of these posts, LOOKUP_BATCH a call and LOOKUP_GAP_S apart, through news.x's paced and
    retrying GET: ({id: counts_of}, spend, errors, every call answered). A post missing from an answer was
    deleted, made private or its account suspended. twitterapi.io bills 15 credits a post returned, at least
    15 a call; a call that fails is not billed. After a failed call the rest wait for the next refresh."""
    ids = list(dict.fromkeys(str(i) for i in ids if str(i).isdigit()))
    out: dict[str, dict] = {}
    errors: list[dict] = []
    calls = billed = 0
    metered: float | None = None                    # the X API's bill (news/xapi.py: each post once a UTC day)
    complete = True
    for i in range(0, len(ids), LOOKUP_BATCH):
        batch = ids[i:i + LOOKUP_BATCH]
        if i:
            _sleep(LOOKUP_GAP_S)
        status, data, err = lookup_page(api_key, batch)
        usd = news_xapi.usd_of(data)
        if usd is not None:
            metered = (metered or 0.0) + usd
        if status != 200:
            errors.append({"source": "clips_x", "error": f"views lookup: {err or status}"})
            complete = False
            break
        calls += 1
        got = news_x._tweets_of(data)  # noqa: SLF001
        billed += max(1, len(got))
        want = set(batch)
        for t in got:
            tid = str(t.get("id") or "")
            if tid in want:
                out[tid] = counts_of(t)
    usd = metered if metered is not None else billed * news_x.USD_PER_UNIT
    spend = [{"purpose": "clips_views", "usd": round(usd, 6), "n": calls}] if calls else []
    return out, spend, errors, complete


def refresh_due(row: dict, now: datetime) -> bool:
    """A waiting post's views are read every refresh while it is under SLOW_AFTER old, then about hourly
    (views on X come mostly in the first hours; this keeps the lookups cheap)."""
    c = row.get("cand") or {}
    seen = parse_iso(c.get("viewsAt"))
    if seen is None:
        return True
    posted = parse_iso(c.get("postedAt"))
    every = SLOW_EVERY if posted is not None and now - posted >= SLOW_AFTER else REFRESH_EVERY - REFRESH_SLACK
    return now - seen >= every


def _draft_views(got: dict, now: datetime) -> Callable[[dict], dict]:
    def fn(d: dict) -> dict:
        fields = track(d, got, parse_iso(d.get("sourcePostedAt")), now)
        return {**d, **fields}
    return fn


def refresh(tick: Any, x_key: str, drafted: list[dict], waiting: list[dict]) -> dict:
    """Read the current views of the posts behind the clip drafts under REFRESH_DRAFTS old (not skipped) and
    of the waiting posts that are due (refresh_due), in one batched lookup, and write them back: on the draft,
    on its clipseen row (the top-N rank reads it; the dicts in `drafted` are updated in place too) and on the
    waiting rows (likewise). Returns counts for the health note."""
    desk, store, now = tick.desk, tick.store, tick.now
    cutoff = iso(now - REFRESH_DRAFTS)
    young = [r for r in drafted if str(r.get("at") or "") >= cutoff and to_int(r.get("draftId"), 0)]
    docs = store.get_many(DRAFTS, list(dict.fromkeys(str(to_int(r["draftId"], 0)) for r in young))) if young else {}
    want: dict[str, list[tuple[str, Any]]] = {}
    for r in young:
        doc = docs.get(str(to_int(r["draftId"], 0))) or {}
        tid = str((doc.get("clip") or {}).get("tweetId") or r.get("tweetId") or "")
        if doc and doc.get("column") not in REFRESH_SKIP and tid.isdigit():
            want.setdefault(tid, []).append(("draft", r))
    for r in waiting:
        if refresh_due(r, now) and str(r.get("tweetId") or "").isdigit():
            want.setdefault(str(r["tweetId"]), []).append(("seen", r))
    out = {"drafts": 0, "waiting": 0, "gone": 0, "asked": len(want), "failed": False}
    if not want:
        return out
    got, spend, errors, complete = lookup(x_key, list(want))
    tick.absorb(spend, errors)
    out["failed"] = not complete and not got
    for tid, targets in want.items():
        counts = got.get(tid)
        for kind, r in targets:
            if kind == "draft":
                if counts is None:
                    continue                     # deleted or not read this time: the draft keeps its last views
                doc = mutate_draft(desk, to_int(r["draftId"], 0), _draft_views(counts, now))
                if doc:
                    r.update({k: doc.get(k) for k in ("views", "rankViews", "viewsAt")})
                    store.set(SEEN, str(r.get("_id") or f"t{tid}"), {k: v for k, v in r.items() if k != "_id"})
                    out["drafts"] += 1
                continue
            c = r["cand"]
            if counts is None:
                if complete:                     # the lookup answered and the post was not in it
                    r["gone"] = to_int(r.get("gone"), 0) + 1
                    out["gone"] += 1
                    store.set(SEEN, f"t{tid}", {k: v for k, v in r.items() if k != "_id"})
                continue
            c.update(track(c, counts, parse_iso(c.get("postedAt")), now))
            r["gone"] = 0
            store.set(SEEN, f"t{tid}", {k: v for k, v in r.items() if k != "_id"})
            out["waiting"] += 1
    return out


def top_cut(drafted: list[dict], reps: list[dict], now: datetime, top_n: int) -> int | None:
    """The rankViews a kept play needs to be among the top_n kept plays of the last 24 h (drafted ones
    included, read from their clipseen rows); None when top_n is 0. With fewer than top_n plays, 0."""
    if top_n <= 0:
        return None
    floor = iso(now - WINDOW)
    values = [rank_of(r) for r in drafted if str(r.get("postedAt") or "") >= floor
              and isinstance(r.get("views"), int)]
    values += [rank_of(c) for c in reps]
    values.sort(reverse=True)
    return values[top_n - 1] if len(values) >= top_n else 0


def passes(c: dict, bar: tuple[int, int, int], cut: int | None) -> str:
    """Why this play is drafted now ("views" over clipMinViews, "top" among the day's top clipTopN), or ""."""
    min_views, _top_n, floor = bar
    rv = rank_of(c)
    if rv >= min_views:
        return "views"
    if cut is not None and rv >= max(cut, floor, 1):
        return "top"
    return ""


# ── the judge (Claude) ────────────────────────────────────────────────────────
JUDGE_SYSTEM = """You pick VALORANT clips for @PolymarketVAL, a VALORANT esports account on X, and write the text that is posted with each video.

You get recent X posts that carry a video, as JSON, and for most of them one frame from the video (the post's thumbnail), labelled with the post's n. Judge every post.

First, is it VALORANT? Team and club accounts post every game they play: Rocket League, League of Legends, Counter-Strike, Fortnite, Mobile Legends, Free Fire, Call of Duty, EA FC and more. Count a post as VALORANT only when the frame or the text shows it: the VALORANT HUD (agent portraits beside the round timer and the two team scores, the kill feed, the spike), a VALORANT agent, map or weapon, VCT or VALORANT event branding, or a player you know plays VALORANT for that team. A car and a ball, a three-player team or a "trio" is not VALORANT. A trophy, confetti, a stage, a crowd, a jersey or a team name is not evidence: every esport has them. Give game (VALORANT, other or unclear) and evidence (what in the frame or the post shows it, in a few words). When you cannot tell, game is unclear and keep is false.

keep is true only for VALORANT esports clips:
- a play from a pro match: an ace, a clutch, a multi-kill, a big shot, a retake, a round or map win, from VCT, Challengers, Game Changers, qualifiers, Red Bull Home Ground or any tournament or showmatch with pro players
- a moment of pro players, teams, coaches or casters at a VALORANT event that fans will share: a celebration, a reaction, a walkout, something funny on stage or in the booth
keep is false for everything else: other games; game updates, agents, maps, skins, bundles, leaks and patch notes; ranked, deathmatch, scrim and stream clips, even of pro players (only official events count); memes, edits, AI videos, montages and compilations; roster announcements, trailers, ads, merch, interviews and podcasts; throwbacks (a clip from an event that ended before this week, posted as a memory, a tribute or a "remember when"); anything you cannot tell is real. Fan clip accounts re-post other accounts' clips: judge the clip itself by these rules, whoever posted it.

score, 0 to 100: how well the clip would do on @PolymarketVAL. 85 and up for a famous player or team with an outstanding play or moment at a big event, 70 to 84 for a strong play at an official event, 50 to 69 for a decent clip, below 50 for a weak one or when neither the post nor the frame shows what happens. Likes, reposts and views show how it is doing so far.

caption, for kept clips: the post, in English.
- One or two short sentences, under 200 characters. Third person, news style: what happened, who did it, for which team, at which event, and against whom or on which map when the post or the frame shows it.
- Name the play and the player: "wins a 1v3 clutch", "drops a 4K with the Operator", never "a crazy play", "is on fire" or "what a moment". Read the player from the post, the mentions or the frame (the kill feed, the player cam caption). Read the event from the post or the frame's branding.
- Put every player and team name in double braces, written the way the post writes it: {{marteen}}, {{FNATIC}}. A handle is the player or team it belongs to: the mentions field resolves the handles the desk knows. No braces around events, maps, agents or weapons. Write "an ace from {{TenTen}}", not "{{TenTen}}'s ace".
- Hype is fine, facts only: nothing the post or the frame does not show. Never invent a score, a stake, an event or a name. When neither names the player, describe the play and the team.
- No flags (the desk adds them), no hashtags, no links, no @handles, no dashes (– or —), no bullets, no first person (I, we, our), no source credit (the desk adds it). At most one emoji, at the end.
- Translate posts written in other languages.
Examples of the voice:
{{s0pp}} closes out the map with an ace and sends {{G2}} home 🔥
{{Kang Kang}} wins a 1v3 clutch on Lotus to keep {{EDG}} alive
{{Sato}} drops a 4K for {{LEVIATÁN}} in the grand final

For kept clips also give player (the main player as in the caption, or ""), team (their team, or ""), opponent (or ""), event (as the post or the frame names it, or ""), and play: ace, clutch, multikill, shot, round, win, moment or other. For every clip give why, in three to eight words."""

# Plays only (George, 14 Dec 2026: "keep it to plays"): the judge keeps no walkouts, celebrations or reactions.
# The clipMoments setting brings JUDGE_SYSTEM's moment rule back.
_JUDGE_PLAYS_ONLY = (
    ("\n- a moment of pro players, teams, coaches or casters at a VALORANT event that fans will share: a celebration, "
     "a reaction, a walkout, something funny on stage or in the booth", ""),
    ("keep is false for everything else: other games; ",
     "keep is false for everything else: moments that show no play (walkouts, celebrations, trophy lifts, reactions, "
     "anything on stage, in the booth or in the crowd); other games; "),
    ("an outstanding play or moment at a big event", "an outstanding play at a big event"),
    ("round, win, moment or other.", "round, win or other."),
)
JUDGE_SYSTEM_PLAYS = JUDGE_SYSTEM
for _old, _new in _JUDGE_PLAYS_ONLY:
    JUDGE_SYSTEM_PLAYS = JUDGE_SYSTEM_PLAYS.replace(_old, _new)
PLAYS_ONLY_WHY = "a moment, not a play (plays only)"


def judge_system(moments: bool) -> str:
    return JUDGE_SYSTEM if moments else JUDGE_SYSTEM_PLAYS

JUDGE_TOOL = {
    "name": "clip_verdicts",
    "description": "Your verdict on every clip you were given, by its n.",
    "input_schema": {
        "type": "object",
        "properties": {"clips": {"type": "array", "items": {"type": "object", "properties": {
            "n": {"type": "integer"}, "keep": {"type": "boolean"}, "score": {"type": "integer"},
            "caption": {"type": "string"}, "player": {"type": "string"}, "team": {"type": "string"},
            "opponent": {"type": "string"}, "event": {"type": "string"}, "play": {"type": "string"},
            "game": {"type": "string", "enum": ["VALORANT", "other", "unclear"]}, "evidence": {"type": "string"},
            "why": {"type": "string"}}, "required": ["n", "game", "evidence", "keep", "score", "why"]}}},
        "required": ["clips"],
    },
}


def mention_names(people: list[dict]) -> dict[str, str]:
    """lowercased X handle -> "<name> (player|team)" for players in the roster and the team accounts."""
    out = {str(h).lower(): f"{team} (team)" for h, team in TEAM_ACCOUNTS.items()}
    for p in people or []:
        tw = str(p.get("twitter") or "").lstrip("@").lower()
        if tw and p.get("handle"):
            out.setdefault(tw, f"{p['handle']} ({p.get('role') or 'player'})")
    return out


def judge_input(n: int, c: dict, mentions: dict[str, str]) -> dict:
    known = {}
    for h in _MENTION.findall(c.get("text") or ""):
        name = mentions.get(h.lower())
        if name:
            known[f"@{h}"] = name
    row = {"n": n, "author": f"@{c['author']}", "author_name": c.get("authorName") or "",
           "followers": c.get("followers") or 0, "account": ACCOUNT_LABEL.get(c["group"], "found by search"),
           "posted": c.get("postedAt"), "video_s": round((c.get("durationMs") or 0) / 1000.0, 1),
           "likes": c["likes"], "reposts": c["reposts"], "views": c["views"], "lang": c.get("lang") or "",
           "text": _URL.sub("", c.get("text") or "").strip()}
    if known:
        row["mentions"] = known
    if c.get("originalAuthor"):
        row["video_from"] = f"@{c['originalAuthor']}"
    author_team = TEAM_ACCOUNTS.get(c["author"]) or next(
        (t for h, t in TEAM_ACCOUNTS.items() if h.lower() == c["author"].lower()), "")
    if author_team:
        row["author_is"] = f"the official account of {author_team}"
    return row


def frame_for_judge(data: bytes) -> bytes | None:
    """The poster as a JPEG at most FRAME_PX wide or tall (fewer image tokens); None when it does not decode."""
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            im = im.convert("RGB")
            im.thumbnail((FRAME_PX, FRAME_PX))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=80)
            return buf.getvalue()
    except Exception:  # noqa: BLE001 - the judge reads the text alone
        return None


def fetch_posters(cands: list[dict], have: dict[str, bytes]) -> None:
    """Download the poster frames of these candidates into have {poster url: bytes}, a few at a time.
    A poster that fails is left out: the judge reads that post's text alone."""
    urls = [c["poster"] for c in cands if c.get("poster") and c["poster"] not in have]
    if not urls:
        return

    def one(url: str) -> tuple[str, bytes | None]:
        try:
            return url, fetch_bytes(url, MAX_POSTER_BYTES)
        except ClipError:
            return url, None

    with ThreadPoolExecutor(max_workers=FRAME_WORKERS) as pool:
        for url, data in pool.map(one, list(dict.fromkeys(urls))):
            if data:
                have[url] = data


def judge_content(rows: list[dict], cands: list[dict], posters: dict[str, bytes],
                  now: datetime | None = None) -> list[dict]:
    """The user turn: today's date and the posts as JSON, then each post's frame labelled with its n."""
    blocks: list[dict] = []
    for row, c in zip(rows, cands):
        frame = frame_for_judge(posters[c["poster"]]) if posters.get(c.get("poster") or "") else None
        row["frame"] = bool(frame)
        if frame:
            blocks += [{"type": "text", "text": f"Frame from the video of post n={row['n']}:"},
                       {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                    "data": base64.b64encode(frame).decode("ascii")}}]
    today = f"Today is {now:%A %d %B %Y} (UTC). " if now else ""
    head = {"type": "text", "text": f"{today}Posts with a video:\n" + json.dumps(rows, ensure_ascii=False, indent=0)}
    return [head, *blocks]


def judge_tokens(n: int) -> int:
    """max_tokens for a batch of n clips: JUDGE_TOKENS' base and n per-clip shares, at most JUDGE_TOKENS_MAX."""
    return min(JUDGE_TOKENS_MAX, JUDGE_TOKENS[0] + JUDGE_TOKENS[1] * max(1, int(n)))


def judge(api_key: str, model: str, cands: list[dict], mentions: dict[str, str],
          posters: dict[str, bytes] | None = None, now: datetime | None = None,
          moments: bool = False, tokens: int | None = None) -> tuple[dict[str, dict], list, list]:
    """{tweetId: verdict} for the clips Claude answered for, spend rows, error rows.
    posters {url: bytes}: frames already downloaded; the rest are fetched here and added to it.
    moments: keep walkouts, celebrations and reactions too (the clipMoments setting); off, they are rejected.
    tokens: max_tokens for this call (judge_tokens of the batch when None)."""
    posters = {} if posters is None else posters
    fetch_posters(cands, posters)
    rows = [judge_input(i + 1, c, mentions) for i, c in enumerate(cands)]
    user = judge_content(rows, cands, posters, now)
    limit = int(tokens or judge_tokens(len(cands)))
    try:
        ans, meta = news_claude.call_tool(api_key, model=model, system=judge_system(moments), user=user,
                                          tool=JUDGE_TOOL, max_tokens=limit, timeout=120.0)
    except news_claude.ClaudeError as exc:
        paid = getattr(exc, "meta", None) or {}           # a cut-off answer is still billed
        spend = [{"purpose": "clips", "usd": float(paid.get("usd") or 0.0), "n": len(cands)}] if paid else []
        error = [{"source": "clips_claude", "error": f"clip judge: {exc}"}]
        if "max_tokens" in str(exc) and len(cands) > 1:   # too many clips for one answer: each half on its own
            half = len(cands) // 2
            out: dict[str, dict] = {}
            for part in (cands[:half], cands[half:]):
                got, more, errs = judge(api_key, model, part, mentions, posters, now, moments)
                out.update(got)
                spend += more
                error += errs
            return out, spend, error
        if "max_tokens" in str(exc) and tokens is None and limit < JUDGE_TOKENS_MAX:   # one clip: once more, room
            got, more, errs = judge(api_key, model, cands, mentions, posters, now, moments,   # to finish its verdict
                                    tokens=min(JUDGE_TOKENS_MAX, 2 * limit))
            return got, spend + more, error + errs
        return {}, spend, error
    spend = [{"purpose": "clips", "usd": float(meta.get("usd") or 0.0), "n": len(cands)}]
    out = {}
    for v in (ans or {}).get("clips") or []:
        if not isinstance(v, dict):
            continue
        n = to_int(v.get("n"), 0)
        if not 1 <= n <= len(cands):
            continue
        play = str(v.get("play") or "").strip().lower()
        caption = str(v.get("caption") or "").strip()
        game = str(v.get("game") or "").strip()
        why = str(v.get("why") or "").strip()[:120]
        moment = play == "moment" and not moments                # plays only: a kept moment is rejected
        if v.get("keep") and game.upper() != "VALORANT":       # a kept clip must name what shows it is VALORANT
            why = f"not clearly VALORANT: {str(v.get('evidence') or '').strip()[:80]}".rstrip(": ")
        elif v.get("keep") and moment:
            why = PLAYS_ONLY_WHY
        out[cands[n - 1]["tweetId"]] = {
            "keep": bool(v.get("keep")) and bool(caption) and game.upper() == "VALORANT" and not moment,
            "game": game[:12], "evidence": str(v.get("evidence") or "").strip()[:120],
            "score": max(0, min(100, to_int(v.get("score"), 0))),
            "caption": caption[:600], "player": str(v.get("player") or "").strip()[:48],
            "team": str(v.get("team") or "").strip()[:48], "opponent": str(v.get("opponent") or "").strip()[:48],
            "event": str(v.get("event") or "").strip()[:80], "play": play if play in PLAYS else "other",
            "why": why or ("no caption" if v.get("keep") else ""), "model": model,
        }
    return out, spend, []


# ── copy ──────────────────────────────────────────────────────────────────────
def _resolve(name: str, idx: Any, teams: Any = "") -> dict | None:
    """The roster person or team by this name; teams (the clip's team, the teams its caption names) pick between
    namesakes: 18 Dec, Sharper's Thai Laz aced in the Pacific LCQ and clips 476 and 477 gave him ZETA's Japanese
    Laz's flag and photos."""
    try:
        return news_roster.resolve_name(name, idx, team=teams) if idx is not None else None
    except Exception:  # noqa: BLE001 - an index without the lookup tables: no flags, never a guess
        return None


def x_length(text: str) -> int:
    """X's count, near enough: characters outside the basic plane (emoji, flags) count twice."""
    return sum(2 if ord(ch) > 0xFFFF else 1 for ch in text)


def render_caption(raw: str, idx: Any, credit: str, team: str = "") -> tuple[str, str, list[dict], str]:
    """(caption, body, subjects, hold reason). Names in {{braces}} get the roster flag on first mention. team (the
    judge's) and the teams in braces are the context a player's name resolves in."""
    text = strip_flags(str(raw or ""))
    text = _URL.sub("", text)
    text = text.replace("#", "")
    text = _AT.sub(r"\1", text)
    text = _DASH.sub(", ", text)
    subjects: list[dict] = []
    flagged: set[str] = set()
    out: list[str] = []
    pos = 0
    named = [m.group(1).strip() for m in _BRACES.finditer(text)]
    teams = [team] + [n for n in named if (_resolve(n, idx) or {}).get("kind") == "team"]
    for m in _BRACES.finditer(text):
        out.append(text[pos:m.start()])
        name = m.group(1).strip()
        subj = _resolve(name, idx, teams)
        shown = name
        flag = ""
        if subj:
            if subj.get("kind") == "person" and subj.get("handle"):
                shown = str(subj["handle"])
            key = f"{subj.get('kind')}:{(subj.get('handle') or subj.get('name') or '').lower()}"
            if key not in {f"{s.get('kind')}:{(s.get('handle') or s.get('name') or '').lower()}" for s in subjects}:
                subjects.append(dict(subj))
            if subj.get("flag") and key not in flagged:
                flag = str(subj["flag"])
                flagged.add(key)
        pos = m.end()
        rest = _POSSESSIVE.match(text[pos:])
        if flag and rest:
            out.append(f"{shown}{rest.group(0)} {flag}")
            pos += rest.end()
        else:
            out.append(f"{shown} {flag}" if flag else shown)
    out.append(text[pos:])
    body = "".join(out).replace("{", "").replace("}", "")
    lines = [_SPACE_PUNCT.sub(r"\1", _SPACES.sub(" ", ln)).strip() for ln in body.split("\n")]
    body = without_bullets("\n".join(lines)).strip()
    caption = f"{body}\n\n[@{credit}]" if body else ""
    hold = ""
    if not body:
        hold = "No caption came back for this clip."
    elif first_person_word(body):
        hold = f"The caption reads first person (\"{first_person_word(body)}\"). Fix it before posting."
    elif _OTHER_GAMES.search(body):
        hold = "The caption names another game. This account posts VALORANT only."
    elif x_length(caption) > 280:
        hold = f"The caption is {x_length(caption)} characters, over X's 280."
    return caption, body, subjects, hold


# ── downloads ─────────────────────────────────────────────────────────────────
def fetch_bytes(url: str, max_bytes: int) -> bytes:
    """GET a video or poster from X's CDN, refusing anything over max_bytes. Tests replace this."""
    try:
        r = requests.get(url, stream=True, timeout=HTTP_TIMEOUT, headers={"User-Agent": UA})
    except requests.RequestException as exc:
        raise ClipError(f"{_host(url)}: {type(exc).__name__}") from None
    try:
        if r.status_code != 200:
            raise ClipError(f"{_host(url)} answered HTTP {r.status_code}")
        size = to_int(r.headers.get("content-length"), 0)
        if size > max_bytes:
            raise ClipError(f"the file is {size / 1e6:.1f} MB, over the {max_bytes / 1e6:.0f} MB cap")
        buf = bytearray()
        for chunk in r.iter_content(chunk_size=256 * 1024):
            buf += chunk
            if len(buf) > max_bytes:
                raise ClipError(f"the file is over the {max_bytes / 1e6:.0f} MB cap")
        return bytes(buf)
    except requests.RequestException as exc:
        raise ClipError(f"{_host(url)}: {type(exc).__name__}") from None
    finally:
        r.close()


def _host(url: str) -> str:
    m = re.match(r"^https?://([^/]+)", url or "")
    return m.group(1) if m else "the CDN"


def is_mp4(data: bytes) -> bool:
    return len(data) > 12 and data[4:8] == b"ftyp"


# ── serving (/board/video/<id>?part=N) ────────────────────────────────────────
def video_part(desk: Any, draft_id: int, q: dict) -> dict:
    """{mime, parts, part, data (base64), bytes, partBytes, name}; {missing, reason} when the draft has no
    video (as /board/img64 answers); {error} for an unknown draft or a part out of range."""
    doc = get_draft(desk, draft_id)
    if not doc:
        return {"error": f"Draft {draft_id} not found."}
    v = doc.get("video") if isinstance(doc.get("video"), dict) else {}
    if v.get("deletedAt"):
        return {"missing": True, "reason": f"No video: it was cleared {VIDEO_DAYS} days after the clip came in."}
    size = to_int(v.get("bytes"), 0)
    if not doc.get("hasVideo") or not v.get("key") or size <= 0:
        return {"missing": True, "reason": "This draft has no video."}
    kb = max(MIN_PART_KB, min(MAX_PART_KB, to_int(q.get("kb"), PART_KB))) // 3 * 3   # whole base64 groups
    part_bytes = kb * 1024
    parts = max(1, math.ceil(size / part_bytes))
    raw = str(q.get("part", "0")).strip() or "0"
    part = int(raw) if raw.isdigit() else -1
    if not 0 <= part < parts:
        return {"error": f"Part {raw} is out of range: this video has {parts} parts, 0 to {parts - 1}."}
    start = part * part_bytes
    data = videos_for(desk).read(str(v["key"]), start, min(size, start + part_bytes))
    if data is None:
        return {"missing": True, "reason": "No video: the file is missing from storage."}
    return {"mime": str(v.get("mime") or MIME), "parts": parts, "part": part, "bytes": size, "partBytes": part_bytes,
            "name": f"val-clip-{int(draft_id)}.mp4", "data": base64.b64encode(data).decode("ascii")}


# ── housekeeping ──────────────────────────────────────────────────────────────
def _cleared(key: str, now: datetime) -> Callable[[dict], dict | None]:
    def fn(d: dict) -> dict | None:
        v = d.get("video") if isinstance(d.get("video"), dict) else None
        if not v or v.get("deletedAt") or (key and v.get("key") != key):
            return None
        d["video"] = {**v, "deletedAt": iso(now)}
        d["hasVideo"] = False
        d["imgMsg"] = f"The video was cleared {VIDEO_DAYS} days after the clip came in."
        return d
    return fn


def prune(desk: Any, now: datetime) -> int:
    """Delete videos older than VIDEO_DAYS (and tell their drafts), and clipseen rows older than SEEN_DAYS."""
    store = desk.store
    videos = videos_for(desk)
    cutoff = now - timedelta(days=VIDEO_DAYS)
    n = 0
    for f in videos.listing(PREFIX):
        created = f.get("created")
        if not isinstance(created, datetime):
            continue
        if created.tzinfo is None:
            created = created.replace(tzinfo=now.tzinfo)
        if created >= cutoff:
            continue
        videos.delete(f["key"])
        n += 1
        draft_id = draft_of(f["key"])
        if draft_id:
            mutate_draft(desk, draft_id, _cleared(f["key"], now))
    # Drafts whose file went some other way (the bucket's lifecycle rule) say so too.
    for row in store.query(SEEN, [("storedAt", "<", iso(cutoff))], limit=200):
        if row.get("draftId"):
            mutate_draft(desk, row["draftId"], _cleared(str(row.get("videoKey") or ""), now))
        keep = {k: v for k, v in row.items() if k not in ("_id", "storedAt")}
        store.set(SEEN, row["_id"], {**keep, "clearedAt": iso(now)})
    for row in store.query(SEEN, [("at", "<", iso(now - timedelta(days=SEEN_DAYS)))], limit=400):
        store.delete(SEEN, row["_id"])
    return n


# ── the lane ──────────────────────────────────────────────────────────────────
def _due(stamp: Any, now: datetime, every: timedelta) -> bool:
    last = parse_iso(stamp)
    return last is None or now - last >= every


def _save_state(store: Any, patch: dict) -> dict:
    return store.mutate(CURSORS, CURSOR_DOC, lambda cur: {**(cur or {}), **patch}) or patch


def _settings_handles(settings: dict, key: str) -> list[str]:
    return [str(h).strip().lstrip("@") for h in settings.get(key) or [] if _HANDLE.match(str(h).strip().lstrip("@"))]


def plan(settings: dict, state: dict, now: datetime, backfill_s: int) -> tuple[list[tuple[str, str, str, int]], bool]:
    """The searches for this run, and whether discovery is in it."""
    since = state.get("since") or {}
    floor = now - WINDOW
    if backfill_s > 0:
        floor = now - min(WINDOW, timedelta(seconds=backfill_s))

    def since_s(group: str) -> int:
        last = parse_iso(since.get(group)) if backfill_s <= 0 else None
        start = max(floor, last - OVERLAP) if last else floor
        return int(start.timestamp())

    out: list[tuple[str, str, str, int]] = []
    groups = {"league": list(LEAGUE_ACCOUNTS) + _settings_handles(settings, "organizerAccounts"),
              "team": list(TEAM_ACCOUNTS) if settings.get("teamClips", True) else [],
              "community": list(COMMUNITY_ACCOUNTS),
              "clip": _settings_handles(settings, "clipAccounts")}
    for group, handles in groups.items():
        start = since_s(group)
        pages = MAX_PAGES if now.timestamp() - start <= 3600 else BACKFILL_PAGES
        for q in account_queries(handles, start):
            out.append((group, q, "Latest", pages))
    discover = backfill_s > 0 or _due(state.get("lastDiscover"), now, DISCOVER_EVERY)
    if discover:
        for _name, q in DISCOVER_QUERIES:
            out.append(("discovery", f"{q} since_time:{int(floor.timestamp())}", "Top", 1))
    return out, discover


def _seen_row(c: dict, now: datetime, status: str, **extra: Any) -> dict:
    return {"tweetId": c["tweetId"], "mediaId": c["mediaId"], "author": c["author"], "group": c["group"],
            "postedAt": c.get("postedAt"), "durationMs": c.get("durationMs") or 0, "at": iso(now), "status": status,
            **extra}


def _mark(store: Any, c: dict, now: datetime, status: str, **extra: Any) -> None:
    row = _seen_row(c, now, status, **extra)
    store.set(SEEN, f"t{c['tweetId']}", row)
    # Only the post's own row carries "status": the waiting and drafted queries read that field.
    store.set(SEEN, f"m{c['mediaId']}", {"kind": "media", "tweetId": c["tweetId"], "at": iso(now), "state": status})
    for dup in c.get("dupTweetIds") or []:
        store.set(SEEN, f"t{dup}", {"kind": "repost", "tweetId": dup, "of": c["tweetId"], "at": iso(now)})


def _wait(store: Any, c: dict, now: datetime, verdict: dict | None = None, attempts: int = 0, gone: int = 0) -> None:
    """A post carried to the next run: unjudged (no verdict) or kept and waiting for its views or a slot."""
    extra: dict[str, Any] = {"cand": c}
    if verdict is not None:
        extra.update(verdict={k: verdict[k] for k in verdict if k != "attempts"}, attempts=int(attempts or 0))
    if gone:
        extra["gone"] = int(gone)
    _mark(store, c, now, "waiting", **extra)


def same_clip(a: tuple[dict, dict], b: tuple[dict, dict]) -> bool:
    """Two kept posts show the same play: the same play_key, or the same player in a video of the same length
    posted by two accounts (see same_play)."""
    (c1, v1), (c2, v2) = a, b
    key = play_key(v1)
    if key and key == play_key(v2):
        return True
    p1, p2 = (v1.get("player") or "").strip().lower(), (v2.get("player") or "").strip().lower()
    return bool(p1) and p1 == p2 and c1["author"].lower() != c2["author"].lower() and \
        abs(_num(c1.get("durationMs")) - _num(c2.get("durationMs"))) <= DUP_MS


def play_groups(ready: list[tuple[dict, dict]]) -> list[list[tuple[dict, dict]]]:
    """Kept posts grouped by play, each group most-viewed first (on a tie the original upload, then the
    judge's score): the first is the card's source, the rest are listed on it. Groups come out in order of
    their best rankViews."""
    def views_first(cv: tuple[dict, dict]) -> tuple:
        c, v = cv
        return _num(c.get("views")), not c.get("originalAuthor"), to_int(v.get("score"), 0), rank_of(c)

    groups: list[list[tuple[dict, dict]]] = []
    for cv in sorted(ready, key=views_first, reverse=True):
        home = next((g for g in groups if any(same_clip(cv, x) for x in g)), None)
        if home is None:
            groups.append([cv])
        else:
            home.append(cv)
    groups.sort(key=lambda g: (max(rank_of(c) for c, _ in g), to_int(g[0][1].get("score"), 0)), reverse=True)
    return groups


def run(tick: Any) -> None:
    """One pass of the lane inside a tick (tick: desk.tick.Tick)."""
    desk, store, now, settings = tick.desk, tick.store, tick.now, tick.settings
    state = store.get(CURSORS, CURSOR_DOC) or {}
    if _due(state.get("lastPrune"), now, PRUNE_EVERY):
        cleared = prune(desk, now)
        state = _save_state(store, {"lastPrune": iso(now)})
        if cleared:
            tick.lanes["clips_prune"] = f"Cleared {cleared} clip videos older than {VIDEO_DAYS} days."
    if not settings.get("autoClips", True):
        tick.lanes[LANE] = "Off: Clips from matches is switched off in Settings."
        return
    backfill_s = int(getattr(tick, "backfill_s", 0) or 0)
    if backfill_s <= 0 and not _due(state.get("lastRun"), now, RUN_EVERY):
        return
    if tick.time_left() < MIN_START_S:
        tick.lanes[LANE] = "Waiting for a tick with time to spare."
        return
    x_key, claude_key = desk.x_key(settings), desk.key("ANTHROPIC_API_KEY")
    if not x_key or not claude_key:
        tick.lanes[LANE] = f"Off: {desk.x_key_name(settings) if not x_key else 'ANTHROPIC_API_KEY'} is not set."
        return
    pause = news_xapi.paused_for(x_key)
    if pause:                                    # X's bill is at xDailyCapUsd: no searches, no views until 00:00 UTC
        tick.lanes[LANE] = tick.lanes["clips_views"] = pause + "."
        return
    tick.check_cap()

    searches, discover = plan(settings, state, now, backfill_s)
    found, spend, errors, failed = fetch(x_key, searches)
    tick.absorb(spend, errors)
    down = ""                                    # the health note's "Failed: ..." (the page shows the tab down)
    if searches and failed >= {s[0] for s in searches} and errors:
        down = f"Failed: X searches ({_brief(errors[0]['error'])}). "
    stamp = iso(now)
    since = dict(state.get("since") or {})
    for group in ACCOUNT_GROUPS:
        if group not in failed:
            since[group] = stamp
    patch: dict[str, Any] = {"lastRun": stamp, "since": since}
    if discover and "discovery" not in failed:
        patch["lastDiscover"] = stamp
    refresh_now = backfill_s > 0 or _due(state.get("lastRefresh"), now, REFRESH_EVERY - REFRESH_SLACK)
    if refresh_now:
        patch["lastRefresh"] = stamp
    _save_state(store, patch)

    blocked = {str(b).lstrip("@").lower() for b in settings.get("blockedAccounts") or []}
    moments = bool(settings.get("clipMoments"))     # off: plays only (George, 14 Dec 2026)
    bar = views_bar(settings)
    floor = bar[2]
    stats = {"posts": len(found), "new": 0, "kept": 0, "drafted": 0, "same": 0, "waiting": 0, "failed": 0,
             "rejected": 0, "unjudged": 0, "under": 0, "low": 0, "quiet": 0}
    drafted = store.query(SEEN, [("status", "==", "drafted")], limit=1000)
    waiting = [r for r in store.query(SEEN, [("status", "==", "waiting")], limit=MAX_WAITING)
               if isinstance(r.get("cand"), dict)]
    if refresh_now:                              # views of the young drafts and the waiting posts
        tick.lanes["clips_views"] = _views_note(refresh(tick, x_key, drafted, waiting))

    parsed: dict[str, dict] = {}
    for group, t in found:
        c, _why = candidate(t, group)
        if not c:
            continue
        prev = parsed.get(c["tweetId"])
        if prev is None:
            parsed[c["tweetId"]] = c
        elif GROUP_WEIGHT.get(group, 1.0) > GROUP_WEIGHT.get(prev["group"], 1.0):
            prev["group"] = group
    cands = [c for c in parsed.values() if not usable(c, now, blocked)]
    ids = [f"t{c['tweetId']}" for c in cands] + [f"m{c['mediaId']}" for c in cands] + \
          [f"t{c['sourceStatusId']}" for c in cands if c.get("sourceStatusId")]
    seen = store.get_many(SEEN, list(dict.fromkeys(ids))) if ids else {}
    fresh = [c for c in cands if f"t{c['tweetId']}" not in seen and f"m{c['mediaId']}" not in seen
             and not (c.get("sourceStatusId") and f"t{c['sourceStatusId']}" in seen)]
    fresh = [start_tracking(c, now) for c in dedupe(fresh, now)]
    stats["new"] = len(fresh)
    tally = load_tally(state, now)
    for c in [c for c in fresh if _OTHER_GAMES.search(c.get("text") or "")]:
        _mark(store, c, now, "rejected", why="the post names another game", game="other")     # no Claude call
        count(tally, c["author"], "o", now)
        stats["rejected"] += 1
        fresh.remove(c)

    ready: list[tuple[dict, dict]] = []          # (candidate, verdict): kept clips
    unjudged: list[dict] = []
    gone: dict[str, int] = {}                    # lookups in a row that did not find the post
    for r in waiting:
        c = r["cand"]
        why = usable(c, now, blocked)
        if not why and to_int(r.get("gone"), 0) >= GONE_AFTER:
            why = "the post is gone: deleted, made private or its account suspended"
        if why:
            _mark(store, c, now, "expired", why=why, views=_num(c.get("views")))
            continue
        if r.get("gone"):
            gone[c["tweetId"]] = to_int(r["gone"], 0)
        verdict = r.get("verdict")
        if isinstance(verdict, dict) and not moments and str(verdict.get("play") or "").lower() == "moment":
            _mark(store, c, now, "rejected", why=PLAYS_ONLY_WHY, score=verdict.get("score"),
                  game=verdict.get("game") or "", views=_num(c.get("views")))      # kept before plays only
            stats["rejected"] += 1
            continue
        if isinstance(verdict, dict):
            ready.append((c, {**verdict, "attempts": to_int(r.get("attempts"), 0)}))
        else:
            unjudged.append(c)

    # A post under the floor is not worth a Claude call yet: it waits, its views are read again, and it is
    # dropped if it is still under the floor after QUIET_AFTER.
    fresh_ids = {c["tweetId"] for c in fresh}
    pending: list[dict] = []
    for c in unjudged + fresh:
        if rank_of(c) >= floor:
            pending.append(c)
            continue
        posted = parse_iso(c.get("postedAt")) or now
        if now - posted >= QUIET_AFTER:
            _mark(store, c, now, "quiet", views=_num(c.get("views")),
                  why=f"{rank_of(c):,} views after {int(QUIET_AFTER.total_seconds() // 3600)} h, under {floor:,}")
            stats["quiet"] += 1
        else:
            if c["tweetId"] in fresh_ids:
                _wait(store, c, now)
            stats["low"] += 1
    queue = judge_order(pending, now, other_game_accounts(tally))
    to_judge, overflow = queue[:JUDGE_MAX], queue[JUDGE_MAX:]
    mentions = mention_names(desk.people)
    model = str(settings.get("draftModel") or "claude-sonnet-5-5")
    posters: dict[str, bytes] = {}               # poster url -> bytes, for the judge and then image 1
    judged = 0                                   # verdicts Claude gave this run
    for i in range(0, len(to_judge), JUDGE_BATCH):
        batch = to_judge[i:i + JUDGE_BATCH]
        if tick.time_left() < MIN_START_S / 2 or tick.meter.over():
            overflow = batch + overflow
            continue
        verdicts, spend, errors = judge(claude_key, model, batch, mentions, posters, now, moments)
        tick.absorb(spend, errors)
        judged += len(verdicts)
        if errors and not verdicts and not down:
            down = f"Failed: Claude judging ({_brief(errors[0]['error'])}). "
        for c in batch:
            v = verdicts.get(c["tweetId"])
            if v is None:
                overflow.append(c)
                continue
            if v["keep"]:
                stats["kept"] += 1
                ready.append((c, {**v, "attempts": 0}))
            else:
                stats["rejected"] += 1
                _mark(store, c, now, "rejected", why=v["why"], score=v["score"], game=v.get("game") or "",
                      views=_num(c.get("views")))
                if (v.get("game") or "").upper() != "VALORANT":
                    count(tally, c["author"], "o", now)
    for c in overflow[:MAX_WAITING]:
        _wait(store, c, now, gone=gone.get(c["tweetId"], 0))
    stats["unjudged"] = len(overflow[:MAX_WAITING])

    # One card per play, most-viewed post first; drafted once over the views bar or among the day's top plays.
    cutoff = iso(now - DUP_WINDOW)
    recent = [r for r in drafted if str(r.get("at") or "") >= cutoff]
    groups = [(g, next((s for s in (same_play(x, y, recent) for x, y in g) if s), None)) for g in play_groups(ready)]
    cut = top_cut(drafted, [max((c for c, _ in g), key=rank_of) for g, same in groups if not same], now, bar[1])
    made = 0
    per_account: dict[str, int] = {}
    for g, same in groups:
        c, v = g[0]
        best = max((x for x, _ in g), key=rank_of)
        account = (c.get("originalAuthor") or c["author"]).lower()
        if same:
            for x, y in g:
                _mark(store, x, now, "same", sameAs=same, why=f"the same play as draft {same}", score=y.get("score"),
                      views=_num(x.get("views")))
                count(tally, x["author"], "k", now)
                stats["same"] += 1
            mutate_draft(desk, same, _add_others([x for x, _ in g]))
            continue
        rule = passes(best, bar, cut)
        capped = (made >= MAX_DRAFTS or per_account.get(account, 0) >= MAX_PER_ACCOUNT
                  or tick.time_left() < PER_CLIP_S or tick.meter.over())
        if not rule or capped:
            for x, y in g:
                _wait(store, x, now, verdict=y, attempts=y.get("attempts", 0), gone=gone.get(x["tweetId"], 0))
            stats["under" if not rule else "waiting"] += 1
            continue
        try:
            draft_id = make_draft(tick, c, v, posters, others=[x for x, _ in g[1:]], rule=rule, rank=rank_of(best))
        except Exception as exc:  # noqa: BLE001 - one clip's trouble never costs the others; it tries again
            text = str(exc) if isinstance(exc, ClipError) else desk.error_text(exc)
            tick.err("clips", f"@{c['author']} {c['tweetId']}: {text}")
            tries = int(v.get("attempts") or 0) + 1
            if tries >= MAX_ATTEMPTS:
                _mark(store, c, now, "failed", why=text[:200])
                stats["failed"] += 1
            else:
                _wait(store, c, now, verdict=v, attempts=tries, gone=gone.get(c["tweetId"], 0))
                stats["waiting"] += 1
            for x, y in g[1:]:                   # the rest of the play waits: one of them may be drafted next run
                _wait(store, x, now, verdict=y, attempts=y.get("attempts", 0), gone=gone.get(x["tweetId"], 0))
            continue
        made += 1
        per_account[account] = per_account.get(account, 0) + 1
        count(tally, c["author"], "k", now)
        stats["drafted"] += 1
        row = _seen_row(c, now, "drafted", draftId=draft_id, player=(v.get("player") or "").lower(),
                        playKey=play_key(v), score=v.get("score"), storedAt=iso(now),
                        videoKey=video_key(draft_id, c["mediaId"]), views=_num(c.get("views")),
                        rankViews=rank_of(best), viewsAt=c.get("viewsAt") or iso(now))
        recent.append(row)
        _mark(store, c, now, "drafted", **{k: row[k] for k in ("draftId", "player", "playKey", "score", "storedAt",
                                                               "videoKey", "views", "rankViews", "viewsAt")})
        for x, y in g[1:]:
            _mark(store, x, now, "same", sameAs=draft_id, why=f"the same play as draft {draft_id}",
                  score=y.get("score"), views=_num(x.get("views")))
            count(tally, x["author"], "k", now)
            stats["same"] += 1
    _save_state(store, {"tally": tally})
    tick.summary["clips"] = stats["drafted"]
    if down.startswith("Failed: Claude") and judged:
        down = ""                                # one batch failed, another answered: not down
    tick.lanes[LANE] = down + _note(stats, discover)


def _brief(error: str) -> str:
    """A few words for the health note (lane notes keep 200 characters; the whole error is in errors[])."""
    text = " ".join(str(error or "").split())
    m = re.search(r"HTTP \d{3}|max_tokens|timed? ?out|Timeout|ConnectionError", text)
    return m.group(0) if m else (text if len(text) <= 40 else text[:39].rstrip() + "…")


def _note(s: dict, discover: bool) -> str:
    out = f"{s['posts']} video posts read{' (with search)' if discover else ''}, {s['new']} new: "
    out += f"{s['kept']} clips kept, {s['rejected']} not clips, {s['drafted']} drafted"
    for key, word in (("same", "the same play as a draft"), ("under", "under the views bar"), ("waiting", "waiting"),
                      ("low", "too few views"), ("unjudged", "not judged yet"), ("quiet", "dropped"),
                      ("failed", "failed")):
        if s[key]:
            out += f", {s[key]} {word}"
    return out + "."


def _views_note(r: dict) -> str:
    """The clips_views health row: what the last refresh read."""
    if r.get("failed"):
        return "Failed: the views lookup did not answer; the cards keep their last views."
    if not r.get("asked"):
        return "No clip drafts or waiting clips to read views for."
    out = f"Views read for {r['drafts']} clip drafts and {r['waiting']} waiting clips"
    if r.get("gone"):
        out += f"; {r['gone']} posts were not found"
    return out + "."


# ── one draft ─────────────────────────────────────────────────────────────────
def play_key(v: dict) -> str:
    """player|play|opponent for a named player's ace, clutch, multi-kill or shot; "" for anything vaguer."""
    player, play = (v.get("player") or "").strip().lower(), (v.get("play") or "").strip().lower()
    if not player or play not in KEYED_PLAYS:
        return ""
    return f"{player}|{play}|{(v.get('opponent') or '').strip().lower()}"


def same_play(c: dict, v: dict, recent: list[dict]) -> int | None:
    """The draft this clip repeats: the same play (play_key), or the same player in a video of the same
    length from another account (its upload of the same cut). Different uploads have different media ids, so
    the media-id dedupe never sees these. One account's own posts of a player are different plays: on 14 Dec
    2026 three new FNATIC Minny clips were held back as a day-old Minny round of the same length."""
    key, player = play_key(v), (v.get("player") or "").strip().lower()
    for r in recent:
        if key and r.get("playKey") == key:
            return to_int(r.get("draftId"), 0) or None
        if player and r.get("player") == player and str(r.get("author") or "").lower() != c["author"].lower() \
                and abs(to_int(r.get("durationMs"), -10**9) - c["durationMs"]) <= DUP_MS:
            return to_int(r.get("draftId"), 0) or None
    return None


def others_of(c: dict, others: list[dict]) -> list[dict]:
    """The other posts of a draft's play (post_ref), most-viewed first: the same-play posts (others) and the
    reposts of the same video (dupPosts), without the source itself."""
    refs: dict[str, dict] = {}
    for ref in [post_ref(o) for o in others] + [r for r in c.get("dupPosts") or [] if isinstance(r, dict)]:
        if ref.get("tweetId") and ref["tweetId"] != c["tweetId"]:
            refs.setdefault(str(ref["tweetId"]), ref)
    return sorted(refs.values(), key=lambda r: -_num(r.get("views")))[:MAX_OTHERS]


def _listed(doc: dict, refs: list[dict]) -> dict:
    """The draft with these other posts of its play listed: clip.others (with their views), clip.alsoBy (handles)
    and, while there is room (MAX_SOURCES), its source links, one per account."""
    clip = dict(doc.get("clip") or {})
    have = {str(r.get("tweetId")): r for r in clip.get("others") or [] if isinstance(r, dict)}
    for ref in refs:
        if str(ref["tweetId"]) != str(clip.get("tweetId")):
            have[str(ref["tweetId"])] = ref
    clip["others"] = sorted(have.values(), key=lambda r: -_num(r.get("views")))[:MAX_OTHERS]
    clip["alsoBy"] = sorted(set(clip.get("alsoBy") or []) | {r["author"] for r in refs if r.get("author")})[:12]
    sources = [s for s in doc.get("sources") or [] if isinstance(s, dict)]
    linked = {str(s.get("who") or "").lower() for s in sources}       # one link per account
    for ref in clip["others"]:
        if len(sources) >= MAX_SOURCES:
            break
        if ref.get("url") and ref["author"].lower() not in linked:
            sources.append(source_entry(ref["author"], "x", ref["url"], aggregator=True))
            linked.add(ref["author"].lower())
    return {**doc, "clip": clip, "sources": sources}


def _add_others(posts: list[dict]) -> Callable[[dict], dict]:
    """mutate_draft: list more posts of a drafted play on its draft (the first post stays the source)."""
    refs = [post_ref(p) for p in posts]

    def fn(d: dict) -> dict:
        return _listed(d, refs)
    return fn


def club_player_named(c: dict, idx: Any) -> bool:
    """A club's own post names one of its VALORANT players or staff by their handle (the roster at that club):
    18 Dec 2026, "KOZZY LE PRODIGE #M8WIN" (@gentlemates, draft 497) and "Wo0t 🤝aspas again..." (@FUTesportsgg,
    draft 487), two Project Blender plays held as "Check it is VALORANT". The club's Rocket League or Fortnite
    players are not on the roster, and a handle under three letters proves nothing."""
    author = str(c.get("author") or "")
    club = TEAM_ACCOUNTS.get(author) or next((t for h, t in TEAM_ACCOUNTS.items() if h.lower() == author.lower()), "")
    if not club or idx is None:
        return False
    try:
        codes = news_roster.team_codes(club, idx)
    except Exception:  # noqa: BLE001 - an index without the lookup tables proves nothing
        return False
    text = str(c.get("text") or "")
    for row in idx.get("people") or []:
        if not codes or str(row.get("team_code") or "").upper() not in codes:
            continue
        for n in [row.get("handle"), *(row.get("aliases") or [])]:
            if n and len(str(n)) >= 3 and re.search(r"(?<![\w])" + re.escape(str(n)) + r"(?![\w])", text, re.I):
                return True
    return False


def unproven_moment(c: dict, v: dict, mentions: dict[str, str], idx: Any = None) -> str:
    """A hold reason for a kept clip that shows no play (a celebration, a walkout, a reaction) when neither the
    post nor its account says VALORANT, else "". Clubs post the same moments for every game they play; on 14 Dec
    2026 the judge kept two Gentle Mates Rocket League posts (a title celebration and a walkout) as Red Bull
    Home Ground moments, though the rules say a stage or a celebration is not evidence. Plays show the HUD. A
    club's post that names its own VALORANT player is VALORANT (club_player_named)."""
    if str(v.get("play") or "").lower() not in ("moment", "other", ""):
        return ""
    if c.get("group") == "league" or any("valorant" in str(a or "").lower()
                                         for a in (c.get("author"), c.get("originalAuthor"))):
        return ""
    text = c.get("text") or ""
    if _VAL_TEXT.search(text):
        return ""
    if any(not str(mentions.get(h.lower()) or "(team)").endswith("(team)") for h in _MENTION.findall(text)):
        return ""                                # it names a VALORANT player, coach or caster from the roster
    if club_player_named(c, idx):
        return ""
    return "Check it is VALORANT: the clip shows no play and the post does not say VALORANT."


def _subject_names(v: dict, subjects: list[dict], idx: Any) -> tuple[str, str]:
    """(photoSubject, secondSubject): the player, else the team; then the team."""
    person = next((s for s in subjects if s.get("kind") == "person"), None)
    team = _resolve(v.get("team") or "", idx) if v.get("team") else None
    team_name = (team or {}).get("name") if (team or {}).get("kind") == "team" else (v.get("team") or "")
    primary = (person or {}).get("handle") or v.get("player") or team_name or ""
    return str(primary), str(team_name if team_name and team_name != primary else "")


def make_draft(tick: Any, c: dict, v: dict, posters: dict[str, bytes] | None = None, others: list[dict] | None = None,
               rule: str = "", rank: int | None = None) -> int:
    """Download, store and draft one kept clip. Raises ClipError before anything is written.
    posters: frames the judge already downloaded (poster url -> bytes). others: other posts of the same play,
    listed on the draft. rule: why it was drafted now ("views" over the bar, "top" among the day's top plays)."""
    desk, now = tick.desk, tick.now
    variant = pick_variant(c["variants"], c["durationMs"])
    if variant is None:
        raise ClipError("no mp4 of this clip fits the size cap")
    data = fetch_bytes(variant["url"], MAX_VIDEO_BYTES)
    if not is_mp4(data):
        raise ClipError("the video file is not an mp4")
    credit = c.get("originalAuthor") or c["author"]
    caption, body, subjects, hold = render_caption(v.get("caption") or "", tick.idx, credit, str(v.get("team") or ""))
    hold = hold or unproven_moment(c, v, mention_names(desk.people), tick.idx)
    draft_id, story_id = new_ids(desk)
    key = video_key(draft_id, c["mediaId"])
    videos_for(desk).put(key, data, MIME)

    poster_slot, poster_msg = None, ""
    if c.get("poster"):
        try:
            full, thumb = shrink.card((posters or {}).get(c["poster"]) or fetch_bytes(c["poster"], MAX_POSTER_BYTES))
            fk, tk = slot_key(draft_id, 1, 1, "full"), slot_key(draft_id, 1, 1, "thumb")
            desk.images.put(fk, full, "image/jpeg")
            desk.images.put(tk, thumb, "image/jpeg")
            poster_slot = slot_with_bytes("video", 1, fk, tk, title="Video frame", subject=v.get("player") or "",
                                          event=v.get("event") or "")
        except Exception as exc:  # noqa: BLE001 - the clip goes out without a poster; the video still plays
            poster_msg = f"No poster frame: {desk.scrub(exc)}"[:200]
    primary, second = _subject_names(v, subjects, tick.idx)
    sources = [source_entry(c["author"], "x", c["url"], aggregator=bool(c.get("originalAuthor")))]
    if c.get("originalAuthor"):
        sources.append(source_entry(c["originalAuthor"], "x",
                                    f"https://x.com/{c['originalAuthor']}/status/{c['sourceStatusId']}"))
    column = "held" if hold else "unsorted"
    clip_meta = {k: c.get(k) for k in ("tweetId", "mediaId", "author", "group", "likes", "reposts", "views",
                                       "followers", "sourceStatusId", "originalAuthor", "alsoBy")}
    clip_meta.update({k: v.get(k) for k in ("event", "player", "team", "opponent", "play", "why")})
    clip_meta.update(rule=rule, rankViews=int(rank if rank is not None else rank_of(c)))
    counts = {k: c[k] for k in ("views", "likes", "reposts", "viewsAt", "viewsHistory", "viewsPerHour", "rankViews")
              if c.get(k) is not None}
    if "viewsAt" not in counts:                  # a candidate that never had its views tracked
        counts = track(None, c, parse_iso(c.get("postedAt")), now)
    doc = new_draft(
        draft_id=draft_id, story_id=story_id, now=now, lane=LANE, via="x", column=column, category="clip",
        format="clip",
        title=first_line(body, 120), caption=caption, sourceReply=f"[@{credit}]",
        marketLine=GENERIC_MARKET[0], marketUrl=GENERIC_MARKET[1], marketTitle=market_title(GENERIC_MARKET[0]),
        score100=int(v.get("score") or 0), holdReason=hold[:400],
        photoSubject=primary, secondSubject=second, sources=sources, sourcePostedAt=c.get("postedAt"),
        detectedAt=iso(now), itemKey=f"clip:{c['tweetId']}", sourceKey=f"x:{c['author']}", eventKind="CLIP",
        certainty="confirmed", subjects=subjects, duplicateOf=None, imgMsg=poster_msg,
        photos={"1": poster_slot, "2": None}, hasVideo=True, clip=clip_meta, **counts,
        video={"key": key, "bytes": len(data), "mime": MIME, "durationMs": c["durationMs"], "w": variant["w"],
               "h": variant["h"], "bitrate": variant["bitrate"], "mediaId": c["mediaId"], "tweetId": c["tweetId"],
               "storedAt": iso(now), "deletedAt": None})
    doc = _listed(doc, others_of(c, others or []))
    cand = {k: val for k, val in c.items() if k != "variants"}
    put_draft(desk, doc, {"clip": cand, "verdict": v, "copy": {"caption": caption, "raw": v.get("caption")},
                          "candidates": [], "photoNotes": []})
    _second_photo(tick, doc)
    return draft_id


def clip_photo(picks: list[dict]) -> dict | None:
    """The clip's one photo from a pick: the player's photo; when only the arena passed for them, the team's photo
    (the picker's second image) or the post's own image; then the team's logo card (photos3, round 3); then the
    event's own art (photos8); the arena last."""
    for ok in (lambda t: t not in ("stage", "logo", "art"), lambda t: t == "logo", lambda t: t == "art"):
        got = next((x for x in picks if ok(str(x.get("card_type") or ""))), None)
        if got is not None:
            return got
    return picks[0] if picks else None


def _second_photo(tick: Any, doc: dict) -> None:
    """Image 2: a Riot Flickr photo of the player or team for the Mac helper, now or from the queue."""
    desk = tick.desk
    who = doc.get("photoSubject") or doc.get("secondSubject") or ""
    api_key = desk.key("FLICKR_KEY")
    if not who or not api_key:
        # No one to look for (or no Flickr key): image 2 is an event frame, never nothing (George, 14 Dec 2026).
        event = event_fallback(desk, doc, "2", tick.idx)
        if event is not None:
            assign(desk, doc["id"], "2", event)
            record_use(desk, event, "story second", doc.get("subjects") or [], tick.now, draft=doc["id"])
            return
        msg = "No player or team to find a photo of." if not who else "No photo: FLICKR_KEY is not set."
        mutate_draft(desk, doc["id"], lambda d: {**d, "imgMsg": d.get("imgMsg") or msg})
        return
    if tick.time_left() < PHOTO_INLINE_S:
        qid = f"newphoto-{doc['id']}-2"
        stamp = iso(desk.now())
        desk.store.set(QUEUE, qid, {"kind": "newphoto", "draftId": doc["id"], "slot": "2", "id": qid,
                                    "status": "queued", "queuedAt": stamp, "createdAt": stamp, "attempts": 0})
        mutate_draft(desk, doc["id"], lambda d: {**d, "pending": {**(d.get("pending") or {}), "newphoto": ["2"]},
                                                 "imgMsg": f"Looking for a photo of {who}."})
        return
    lane = tick.photo_lane()                  # the photos lane's rules: rotation, the visible desk, Liquipedia
    extras = get_extras(desk, doc["id"]) or {}
    item = {"text": str((extras.get("clip") or {}).get("text") or "")}
    try:
        pick, spend, errors = lane.pick(api_key, doc, extras.get("copy"), item, uses=tick.uses(), idx=tick.idx)
        tick.absorb(spend, errors)
        tick.absorb([], lane.errors())
    except Exception as exc:  # noqa: BLE001 - the clip stays; New photo can try again
        text = tick.err("photos", exc)
        mutate_draft(desk, doc["id"], lambda d: {**d, "imgMsg": f"No photo yet: {text}"[:200]})
        return
    pick = pick or {}
    picks = [x for x in (pick.get("slot1"), pick.get("slot2")) if isinstance(x, dict)]
    choice = clip_photo(picks)
    notes = [str(n) for n in pick.get("notes") or []][:10]
    if choice is not None and choice is not pick.get("slot1"):
        notes = [n for n in notes if "is the arena" not in n and "second image shows" not in n]
        notes.append(f"no Riot photo of {doc.get('photoSubject')} passed the identity rules, so image 2 shows "
                     f"{doc.get('secondSubject') or 'the team'}")
    notes = [n.replace("image 1", "image 2") for n in notes]        # the picker numbers a news card's images
    rest = [lean_choice(x) for x in picks + list(pick.get("candidates") or []) if x is not choice]

    def fn(d: dict) -> dict:
        photos = dict(d.get("photos") or {})
        if choice:
            photos["2"] = ready_slot(desk, choice, int(d.get("imgV") or 1))
            cid = str(choice.get("flickr_id") or choice.get("key") or choice.get("url") or "")
            d["shown"] = list(d.get("shown") or []) + ([cid] if cid else [])
        elif not d.get("imgMsg"):
            d["imgMsg"] = f"No photo found for {who}." + (f" {notes[0]}" if notes else "")
        d["photos"] = photos
        apply_fields(d, retry_fields(d, pick, tick.now))      # Flickr paused: tick.retry_photos fills image 2
        return d

    stored = mutate_draft(desk, doc["id"], fn) or doc
    set_extras(desk, doc["id"], {"candidates": rest[:40], "photoNotes": notes})
    lane.shown(choice)
    lane.note_use(record_use(desk, choice, "story second", doc.get("subjects") or [], tick.now, draft=doc["id"]))
    if choice is None:                  # nothing passed for them: an event frame (a Flickr pause re-picks it)
        event = event_fallback(desk, stored, "2", tick.idx)
        if event is not None:
            assign(desk, doc["id"], "2", event)
            lane.note_use(record_use(desk, event, "story second", doc.get("subjects") or [], tick.now,
                                     draft=doc["id"]))
