"""The Clips lane: VALORANT match clips from X, as drafts George can paste with their video.

Every RUN_EVERY the tick runs this lane (Tick.step "clips", after the news drafts):
  1. X (twitterapi.io advanced search) for posts with a native video:
       league     official VCT and league accounts + Settings "organizerAccounts"
       team       official team accounts (Settings "teamClips")
       clip       Settings "clipAccounts"
       discovery  two keyword searches over the last 24 h, Top order, once an hour
     Account searches pick up where the last run stopped; the first run (or /tick?backfill_h=)
     reads 24 h back.
  2. Posts become candidates (mp4 3-120 s, not a reply or repost, author not blocked), deduped by
     post id, by video media id (a repost of the same video on X shares it) and by the original post
     a repost points at. A post naming another game (CS2, RLCS...) stops here. The rest go to Claude
     (the desk's draftModel) in batches, each post with its video's poster frame, every account's best
     first (judge_order): game + evidence (a kept clip must be VALORANT), keep, a score, and the
     caption with every name in {{braces}}.
  3. Each kept clip becomes a draft, best score first, at most MAX_DRAFTS a run and MAX_PER_ACCOUNT per
     account: names get roster flags here (never guessed), dashes, links, hashtags and @s go,
     "[@source]" goes last. A clip of a play already drafted in the last 48 h (same player, play and
     opponent, or the same player in a video of the same length) is not drafted again. The mp4 (720p
     when it fits) is stored under clips/<draft>/<media>.mp4; image 1 is the video's poster frame;
     image 2 is a Riot Flickr photo of the player or team, filled by the Mac helper through the usual
     photo jobs.
  4. Videos older than VIDEO_DAYS are deleted from storage; their drafts say so.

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
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any, Callable

import requests

from news import claude as news_claude
from news import photos as news_photos
from news import roster as news_roster
from news import x as news_x
from news._text import strip_flags
from news._util import parse_when
from news.copycheck import first_person_word, without_bullets

from . import shrink
from .drafts import (GENERIC_MARKET, get_draft, get_extras, market_title, mutate_draft, new_draft, new_ids,
                     put_draft, set_extras, slot_with_bytes, source_entry)
from .images import slot_key
from .photojobs import assign, event_fallback, lean_choice, ready_slot, record_use
from .photopick import apply_fields, retry_fields
from .store import CURSORS, QUEUE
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
JUDGE_MAX = 36                        # clips sent to Claude per run (the time left decides first)
JUDGE_BATCH = 12
MAX_DRAFTS = 5                        # drafts per run
MAX_PER_ACCOUNT = 2                   # drafts per credited account per run; the rest wait for the next run
MAX_ATTEMPTS = 2                      # downloads per clip before it is given up
MAX_WAITING = 150                     # posts carried to the next run (a backfill reads 100+)
NOISY_AFTER = 3                       # an account with this many other-game posts in 48 h and nothing kept
                                      # is judged after every other account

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
JUDGE_TOKENS = (400, 320)             # the judge's max_tokens: base + per clip (Sonnet 5.5 may write text first)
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
DISCOVER_QUERIES = (
    ("viral", "(valorant OR vct OR #VALORANT OR #VCT) filter:native_video min_faves:400 "
              "-filter:replies -filter:retweets"),
    ("scene", "(ace OR clutch OR 4k OR 1v2 OR 1v3 OR 1v4 OR 1v5 OR vct OR kickoff OR \"home ground\" OR champions "
              "OR masters OR challengers) (valorant OR vct OR #VALORANT OR #VCT) filter:native_video min_faves:100 "
              "-filter:replies -filter:retweets"),
)
ACCOUNT_FILTERS = "filter:native_video -filter:replies -filter:retweets"
GROUP_WEIGHT = {"league": 1.5, "team": 1.25, "clip": 1.25, "discovery": 1.0}
ACCOUNT_LABEL = {"league": "official league account", "team": "official team account",
                 "clip": "clip account George follows", "discovery": "found by search"}

_URL = re.compile(r"https?://\S+", re.I)
_AT = re.compile(r"(?<![\w@])@(\w{1,15})")
_MENTION = re.compile(r"(?<![\w@])@(\w{1,15})")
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
    for group, query, qtype, pages in plan:
        cursor = ""
        for _ in range(max(1, pages)):
            status, data, err = search(api_key, query, qtype, cursor)    # paced; retries a 429 (news.x._get)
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
    spend = [{"purpose": "clips_x", "usd": round((calls + tweets) * news_x.USD_PER_UNIT, 6), "n": calls}] if calls else []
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


def judge_order(cands: list[dict], now: datetime, last: set[str] | frozenset[str] = frozenset()) -> list[dict]:
    """Every account's best clip first, then every account's second best, and so on, each round by
    pre_score: one club posting twenty clips of another game never fills the judge's batch. Posts by
    the accounts in last (other_game_accounts) come after everyone else's."""
    def rounds(group: list[dict]) -> list[dict]:
        by_account: dict[str, list[dict]] = {}
        for c in sorted(group, key=lambda c: pre_score(c, now), reverse=True):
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


def dedupe(cands: list[dict], now: datetime) -> list[dict]:
    """One candidate per video: the original post when it is here, else the best scored."""
    by_media: dict[str, list[dict]] = {}
    for c in cands:
        by_media.setdefault(c["mediaId"], []).append(c)
    out = []
    for group in by_media.values():
        ids = {c["tweetId"] for c in group}
        originals = [c for c in group if c["tweetId"] in {x.get("sourceStatusId") for x in group} or
                     not c.get("sourceStatusId")]
        pool = originals or group
        best = max(pool, key=lambda c: (pre_score(c, now), c["tweetId"]))
        best = dict(best)
        best["alsoBy"] = sorted({c["author"] for c in group if c["tweetId"] != best["tweetId"]})[:5]
        best["dupTweetIds"] = sorted(ids - {best["tweetId"]})
        out.append(best)
    return out


# ── the judge (Claude) ────────────────────────────────────────────────────────
JUDGE_SYSTEM = """You pick VALORANT clips for @PolymarketVAL, a VALORANT esports account on X, and write the text that is posted with each video.

You get recent X posts that carry a video, as JSON, and for most of them one frame from the video (the post's thumbnail), labelled with the post's n. Judge every post.

First, is it VALORANT? Team and club accounts post every game they play: Rocket League, League of Legends, Counter-Strike, Fortnite, Mobile Legends, Free Fire, Call of Duty, EA FC and more. Count a post as VALORANT only when the frame or the text shows it: the VALORANT HUD (agent portraits beside the round timer and the two team scores, the kill feed, the spike), a VALORANT agent, map or weapon, VCT or VALORANT event branding, or a player you know plays VALORANT for that team. A car and a ball, a three-player team or a "trio" is not VALORANT. A trophy, confetti, a stage, a crowd, a jersey or a team name is not evidence: every esport has them. Give game (VALORANT, other or unclear) and evidence (what in the frame or the post shows it, in a few words). When you cannot tell, game is unclear and keep is false.

keep is true only for VALORANT esports clips:
- a play from a pro match: an ace, a clutch, a multi-kill, a big shot, a retake, a round or map win, from VCT, Challengers, Game Changers, qualifiers, Red Bull Home Ground or any tournament or showmatch with pro players
- a moment of pro players, teams, coaches or casters at a VALORANT event that fans will share: a celebration, a reaction, a walkout, something funny on stage or in the booth
keep is false for everything else: other games; game updates, agents, maps, skins, bundles, leaks and patch notes; ranked, deathmatch and stream clips of people who are not pro players; memes, edits, AI videos, montages and compilations; roster announcements, trailers, ads, merch, interviews and podcasts; throwbacks (a clip from an event that ended before this week, posted as a memory, a tribute or a "remember when"); anything you cannot tell is real.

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


def judge(api_key: str, model: str, cands: list[dict], mentions: dict[str, str],
          posters: dict[str, bytes] | None = None, now: datetime | None = None) -> tuple[dict[str, dict], list, list]:
    """{tweetId: verdict} for the clips Claude answered for, spend rows, error rows.
    posters {url: bytes}: frames already downloaded; the rest are fetched here and added to it."""
    posters = {} if posters is None else posters
    fetch_posters(cands, posters)
    rows = [judge_input(i + 1, c, mentions) for i, c in enumerate(cands)]
    user = judge_content(rows, cands, posters, now)
    try:
        ans, meta = news_claude.call_tool(api_key, model=model, system=JUDGE_SYSTEM, user=user, tool=JUDGE_TOOL,
                                          max_tokens=JUDGE_TOKENS[0] + JUDGE_TOKENS[1] * len(cands), timeout=120.0)
    except news_claude.ClaudeError as exc:
        paid = getattr(exc, "meta", None) or {}           # a cut-off answer is still billed
        spend = [{"purpose": "clips", "usd": float(paid.get("usd") or 0.0), "n": len(cands)}] if paid else []
        error = [{"source": "clips_claude", "error": f"clip judge: {exc}"}]
        if "max_tokens" in str(exc) and len(cands) > 1:   # too many clips for one answer: each half on its own
            half = len(cands) // 2
            out: dict[str, dict] = {}
            for part in (cands[:half], cands[half:]):
                got, more, errs = judge(api_key, model, part, mentions, posters, now)
                out.update(got)
                spend += more
                error += errs
            return out, spend, error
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
        if v.get("keep") and game.upper() != "VALORANT":       # a kept clip must name what shows it is VALORANT
            why = f"not clearly VALORANT: {str(v.get('evidence') or '').strip()[:80]}".rstrip(": ")
        out[cands[n - 1]["tweetId"]] = {
            "keep": bool(v.get("keep")) and bool(caption) and game.upper() == "VALORANT",
            "game": game[:12], "evidence": str(v.get("evidence") or "").strip()[:120],
            "score": max(0, min(100, to_int(v.get("score"), 0))),
            "caption": caption[:600], "player": str(v.get("player") or "").strip()[:48],
            "team": str(v.get("team") or "").strip()[:48], "opponent": str(v.get("opponent") or "").strip()[:48],
            "event": str(v.get("event") or "").strip()[:80], "play": play if play in PLAYS else "other",
            "why": why or ("no caption" if v.get("keep") else ""), "model": model,
        }
    return out, spend, []


# ── copy ──────────────────────────────────────────────────────────────────────
def _resolve(name: str, idx: Any) -> dict | None:
    try:
        return news_roster.resolve_name(name, idx) if idx is not None else None
    except Exception:  # noqa: BLE001 - an index without the lookup tables: no flags, never a guess
        return None


def x_length(text: str) -> int:
    """X's count, near enough: characters outside the basic plane (emoji, flags) count twice."""
    return sum(2 if ord(ch) > 0xFFFF else 1 for ch in text)


def render_caption(raw: str, idx: Any, credit: str) -> tuple[str, str, list[dict], str]:
    """(caption, body, subjects, hold reason). Names in {{braces}} get the roster flag on first mention."""
    text = strip_flags(str(raw or ""))
    text = _URL.sub("", text)
    text = text.replace("#", "")
    text = _AT.sub(r"\1", text)
    text = _DASH.sub(", ", text)
    subjects: list[dict] = []
    flagged: set[str] = set()
    out: list[str] = []
    pos = 0
    for m in _BRACES.finditer(text):
        out.append(text[pos:m.start()])
        name = m.group(1).strip()
        subj = _resolve(name, idx)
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
              "clip": _settings_handles(settings, "clipAccounts")}
    for group, handles in groups.items():
        for q in account_queries(handles, since_s(group)):
            out.append((group, q, "Latest", MAX_PAGES))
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
    x_key, claude_key = desk.key("TWITTERAPI_KEY"), desk.key("ANTHROPIC_API_KEY")
    if not x_key or not claude_key:
        tick.lanes[LANE] = f"Off: {'TWITTERAPI_KEY' if not x_key else 'ANTHROPIC_API_KEY'} is not set."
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
    for group in ("league", "team", "clip"):
        if group not in failed:
            since[group] = stamp
    patch: dict[str, Any] = {"lastRun": stamp, "since": since}
    if discover and "discovery" not in failed:
        patch["lastDiscover"] = stamp
    _save_state(store, patch)

    blocked = {str(b).lstrip("@").lower() for b in settings.get("blockedAccounts") or []}
    stats = {"posts": len(found), "new": 0, "kept": 0, "drafted": 0, "same": 0, "waiting": 0, "failed": 0,
             "rejected": 0, "unjudged": 0}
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
    fresh = dedupe(fresh, now)
    stats["new"] = len(fresh)
    tally = load_tally(state, now)
    for c in [c for c in fresh if _OTHER_GAMES.search(c.get("text") or "")]:
        _mark(store, c, now, "rejected", why="the post names another game", game="other")     # no Claude call
        count(tally, c["author"], "o", now)
        stats["rejected"] += 1
        fresh.remove(c)

    waiting = [r for r in store.query(SEEN, [("status", "==", "waiting")], limit=MAX_WAITING) if r.get("cand")]
    ready: list[tuple[dict, dict]] = []          # (candidate, verdict) to draft
    unjudged: list[dict] = []
    for r in waiting:
        c = r["cand"]
        if usable(c, now, blocked):
            _mark(store, c, now, "expired", why=usable(c, now, blocked))
        elif isinstance(r.get("verdict"), dict):
            ready.append((c, {**r["verdict"], "attempts": to_int(r.get("attempts"), 0)}))
        else:
            unjudged.append(c)
    queue = judge_order(unjudged + fresh, now, other_game_accounts(tally))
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
        verdicts, spend, errors = judge(claude_key, model, batch, mentions, posters, now)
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
                _mark(store, c, now, "rejected", why=v["why"], score=v["score"], game=v.get("game") or "")
                if (v.get("game") or "").upper() != "VALORANT":
                    count(tally, c["author"], "o", now)
    for c in overflow[:MAX_WAITING]:
        _mark(store, c, now, "waiting", cand=c)
    stats["unjudged"] = len(overflow[:MAX_WAITING])

    ready.sort(key=lambda cv: (cv[1].get("score") or 0, GROUP_WEIGHT.get(cv[0]["group"], 1.0), pre_score(cv[0], now)),
               reverse=True)
    cutoff = iso(now - DUP_WINDOW)
    recent = [r for r in store.query(SEEN, [("status", "==", "drafted")], limit=1000) if str(r.get("at") or "") >= cutoff]
    made = 0
    per_account: dict[str, int] = {}
    for c, v in ready:
        account = (c.get("originalAuthor") or c["author"]).lower()
        same = same_play(c, v, recent)
        if same:
            _mark(store, c, now, "same", sameAs=same, why=f"the same play as draft {same}", score=v.get("score"))
            mutate_draft(desk, same, _also_by(c["author"]))
            count(tally, c["author"], "k", now)
            stats["same"] += 1
            continue
        if (made >= MAX_DRAFTS or per_account.get(account, 0) >= MAX_PER_ACCOUNT or tick.time_left() < PER_CLIP_S
                or tick.meter.over()):
            _mark(store, c, now, "waiting", cand=c, verdict={k: v[k] for k in v if k != "attempts"},
                  attempts=v.get("attempts", 0))
            stats["waiting"] += 1
            continue
        try:
            draft_id = make_draft(tick, c, v, posters)
        except Exception as exc:  # noqa: BLE001 - one clip's trouble never costs the others; it tries again
            text = str(exc) if isinstance(exc, ClipError) else desk.error_text(exc)
            tick.err("clips", f"@{c['author']} {c['tweetId']}: {text}")
            tries = int(v.get("attempts") or 0) + 1
            if tries >= MAX_ATTEMPTS:
                _mark(store, c, now, "failed", why=text[:200])
                stats["failed"] += 1
            else:
                _mark(store, c, now, "waiting", cand=c, verdict={k: v[k] for k in v if k != "attempts"},
                      attempts=tries)
                stats["waiting"] += 1
            continue
        made += 1
        per_account[account] = per_account.get(account, 0) + 1
        count(tally, c["author"], "k", now)
        stats["drafted"] += 1
        row = _seen_row(c, now, "drafted", draftId=draft_id, player=(v.get("player") or "").lower(),
                        playKey=play_key(v), score=v.get("score"), storedAt=iso(now),
                        videoKey=video_key(draft_id, c["mediaId"]))
        recent.append(row)
        _mark(store, c, now, "drafted", **{k: row[k] for k in ("draftId", "player", "playKey", "score", "storedAt",
                                                               "videoKey")})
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
    for key, word in (("same", "the same play as a draft"), ("waiting", "waiting"), ("unjudged", "not judged yet"),
                      ("failed", "failed")):
        if s[key]:
            out += f", {s[key]} {word}"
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
    length (another account's upload of the same cut). Different uploads have different media ids, so the
    media-id dedupe never sees these."""
    key, player = play_key(v), (v.get("player") or "").strip().lower()
    for r in recent:
        if key and r.get("playKey") == key:
            return to_int(r.get("draftId"), 0) or None
        if player and r.get("player") == player and \
                abs(to_int(r.get("durationMs"), -10**9) - c["durationMs"]) <= DUP_MS:
            return to_int(r.get("draftId"), 0) or None
    return None


def _also_by(author: str) -> Callable[[dict], dict]:
    def fn(d: dict) -> dict:
        clip = dict(d.get("clip") or {})
        clip["alsoBy"] = sorted(set(clip.get("alsoBy") or []) | {author})[:12]
        return {**d, "clip": clip}
    return fn


def _subject_names(v: dict, subjects: list[dict], idx: Any) -> tuple[str, str]:
    """(photoSubject, secondSubject): the player, else the team; then the team."""
    person = next((s for s in subjects if s.get("kind") == "person"), None)
    team = _resolve(v.get("team") or "", idx) if v.get("team") else None
    team_name = (team or {}).get("name") if (team or {}).get("kind") == "team" else (v.get("team") or "")
    primary = (person or {}).get("handle") or v.get("player") or team_name or ""
    return str(primary), str(team_name if team_name and team_name != primary else "")


def make_draft(tick: Any, c: dict, v: dict, posters: dict[str, bytes] | None = None) -> int:
    """Download, store and draft one kept clip. Raises ClipError before anything is written.
    posters: frames the judge already downloaded (poster url -> bytes)."""
    desk, now = tick.desk, tick.now
    variant = pick_variant(c["variants"], c["durationMs"])
    if variant is None:
        raise ClipError("no mp4 of this clip fits the size cap")
    data = fetch_bytes(variant["url"], MAX_VIDEO_BYTES)
    if not is_mp4(data):
        raise ClipError("the video file is not an mp4")
    credit = c.get("originalAuthor") or c["author"]
    caption, body, subjects, hold = render_caption(v.get("caption") or "", tick.idx, credit)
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
    doc = new_draft(
        draft_id=draft_id, story_id=story_id, now=now, lane=LANE, via="x", column=column, category="clip",
        format="clip",
        title=first_line(body, 120), caption=caption, sourceReply=f"[@{credit}]",
        marketLine=GENERIC_MARKET[0], marketUrl=GENERIC_MARKET[1], marketTitle=market_title(GENERIC_MARKET[0]),
        score100=int(v.get("score") or 0), holdReason=hold[:400],
        photoSubject=primary, secondSubject=second, sources=sources, sourcePostedAt=c.get("postedAt"),
        detectedAt=iso(now), itemKey=f"clip:{c['tweetId']}", sourceKey=f"x:{c['author']}", eventKind="CLIP",
        certainty="confirmed", subjects=subjects, duplicateOf=None, imgMsg=poster_msg,
        photos={"1": poster_slot, "2": None}, hasVideo=True, clip=clip_meta,
        video={"key": key, "bytes": len(data), "mime": MIME, "durationMs": c["durationMs"], "w": variant["w"],
               "h": variant["h"], "bitrate": variant["bitrate"], "mediaId": c["mediaId"], "tweetId": c["tweetId"],
               "storedAt": iso(now), "deletedAt": None})
    cand = {k: val for k, val in c.items() if k != "variants"}
    put_draft(desk, doc, {"clip": cand, "verdict": v, "copy": {"caption": caption, "raw": v.get("caption")},
                          "candidates": [], "photoNotes": []})
    _second_photo(tick, doc)
    return draft_id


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
    # The player's photo; when only the arena passed for them, the team's photo (the picker's second image);
    # the arena last.
    choice = next((x for x in picks if x.get("card_type") != "stage"), picks[0] if picks else None)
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
