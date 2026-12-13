"""The Clips lane: VALORANT match clips from X, as drafts George can paste with their video.

Every RUN_EVERY the tick runs this lane (Tick.step "clips", after the news drafts):
  1. X (twitterapi.io advanced search) for posts with a native video:
       league     official VCT and league accounts + Settings "organizerAccounts"
       team       official team accounts (Settings "teamClips") + Settings "clipAccounts"
       discovery  two keyword searches over the last 24 h, Top order, once an hour
     Account searches pick up where the last run stopped; the first run (or /tick?backfill_h=)
     reads 24 h back.
  2. Posts become candidates (mp4 3-120 s, not a reply or repost, author not blocked), deduped by
     post id, by video media id (a repost of the same video on X shares it) and by the original post
     a repost points at. The best go to Claude (the desk's draftModel) in batches: keep VALORANT
     pro-scene plays and moments, a score, and the caption with every name in {{braces}}.
  3. Each kept clip becomes a draft: names get roster flags here (never guessed), dashes, links,
     hashtags and @s go, "[@source]" goes last. The mp4 (720p when it fits) is downloaded and stored
     under clips/<draft>/<media>.mp4; image 1 is the video's poster frame; image 2 is a Riot Flickr
     photo of the player or team, filled by the Mac helper through the usual photo jobs. A clip of
     the same player with the same length as one drafted in the last 48 h goes to the duplicate column.
  4. Videos older than VIDEO_DAYS are deleted from storage; their drafts say so.

/board/video/<id>?part=N (board_get) hands the mp4 out in base64 parts (video_part below).
State: cursors/clips (its own doc, so the news intake never races it) and the clipseen collection
(one row per post and per video media id; single-field queries only).
"""
from __future__ import annotations

import base64
import json
import math
import re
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
from .drafts import (GENERIC_MARKET, get_draft, market_title, mutate_draft, new_draft, new_ids, put_draft,
                     set_extras, slot_with_bytes, source_entry)
from .images import slot_key
from .photojobs import lean_choice, ready_slot, record_use
from .store import CURSORS, QUEUE
from .util import first_line, iso, parse_iso, to_int
from .videos import MIME, PART_BYTES, PREFIX, draft_of, video_key, videos_for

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
DUP_WINDOW = timedelta(hours=48)
DUP_MS = 500

MIN_START_S = 75.0                    # the lane starts only with this much of the tick's 240 s left
PER_CLIP_S = 25.0                     # and drafts one more clip only with this much left
PHOTO_INLINE_S = 15.0                 # below this, image 2 goes to the queue for the next tick
MAX_PAGES = 3                         # per account search per run
JUDGE_MAX = 24                        # clips sent to Claude per run
JUDGE_BATCH = 12
MAX_DRAFTS = 5                        # drafts per run
MAX_ATTEMPTS = 2                      # downloads per clip before it is given up
MAX_WAITING = 60

MIN_VIDEO_MS = 3_000
MAX_VIDEO_MS = 120_000
MAX_VIDEO_BYTES = 24 * 1024 * 1024
MAX_BITRATE = 2_500_000               # 720p (2176 kbps) is X's usual best below 1080p
MIN_PART_KB, MAX_PART_KB = 64, PART_BYTES // 1024
X_TIMEOUT_S = 20.0
HTTP_TIMEOUT = (5.0, 30.0)
UA = "Mozilla/5.0 (compatible; val-desk-clips/1.0)"
MAX_QUERY_CHARS = 480                 # the API refuses queries over 512 characters
PHOTO_SEARCHES = 8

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
_OTHER_GAMES = re.compile(r"\b(cs2|cs:?go|counter[- ]?strike|league of legends|dota|fortnite|overwatch|apex legends)\b",
                          re.I)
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
            status, data, err = search(api_key, query, qtype, cursor)
            calls += 1
            if status != 200:
                errors.append({"source": "clips_x", "error": f"{group} search: {err or status}"})
                failed.add(group)
                break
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

You get recent X posts that carry a video, as JSON. Judge every one.

keep is true only for VALORANT esports clips:
- a play from a pro match: an ace, a clutch, a multi-kill, a big shot, a retake, a round or map win, from VCT, Challengers, Game Changers, qualifiers, Red Bull Home Ground or any tournament or showmatch with pro players
- a moment of pro players, teams, coaches or casters at an event that fans will share: a celebration, a reaction, a hug, a walkout, something funny on stage or in the booth
keep is false for everything else: other games; game updates, agents, maps, skins, bundles, leaks and patch notes; ranked, deathmatch and stream clips of people who are not pro players; memes, edits, AI videos, montages and compilations; roster announcements, trailers, ads, merch, interviews and podcasts; anything you cannot tell is real.

score, 0 to 100: how well the clip would do on @PolymarketVAL. 85 and up for a famous player or team with an outstanding play or moment at a big event, 70 to 84 for a strong play at an official event, 50 to 69 for a decent clip, below 50 for a weak one. Likes, reposts and views show how it is doing so far.

caption, for kept clips: the post, in English.
- One or two short sentences, under 200 characters. Third person, news style: what happened, who did it, for which team, at which event, and against whom or on which map when the post says so.
- Put every player and team name in double braces, written the way the post writes it: {{marteen}}, {{FNATIC}}. A handle is the player or team it belongs to: the mentions field resolves the handles the desk knows. No braces around events, maps, agents or weapons. Write "an ace from {{TenTen}}", not "{{TenTen}}'s ace".
- Hype is fine, facts only: nothing the post does not say. Never invent a score, a stake, an event or a name. When the post does not name the player, describe the play and the team.
- No flags (the desk adds them), no hashtags, no links, no @handles, no dashes (– or —), no bullets, no first person (I, we, our), no source credit (the desk adds it). At most one emoji, at the end.
- Translate posts written in other languages.
Examples of the voice:
{{s0pp}} closes out the map with an ace and sends {{G2}} home 🔥
{{Kang Kang}} wins a 1v3 clutch to keep {{EDG}} alive
{{Sato}} is fragging out for {{LEVIATÁN}} in the grand final

For kept clips also give player (the main player as in the caption, or ""), team (their team, or ""), opponent (or ""), event (as the post names it, or ""), and play: ace, clutch, multikill, shot, round, win, moment or other. For every clip give why, in three to eight words."""

JUDGE_TOOL = {
    "name": "clip_verdicts",
    "description": "Your verdict on every clip you were given, by its n.",
    "input_schema": {
        "type": "object",
        "properties": {"clips": {"type": "array", "items": {"type": "object", "properties": {
            "n": {"type": "integer"}, "keep": {"type": "boolean"}, "score": {"type": "integer"},
            "caption": {"type": "string"}, "player": {"type": "string"}, "team": {"type": "string"},
            "opponent": {"type": "string"}, "event": {"type": "string"}, "play": {"type": "string"},
            "why": {"type": "string"}}, "required": ["n", "keep", "score", "why"]}}},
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


def judge(api_key: str, model: str, cands: list[dict], mentions: dict[str, str]) -> tuple[dict[str, dict], list, list]:
    """{tweetId: verdict} for the clips Claude answered for, spend rows, error rows."""
    rows = [judge_input(i + 1, c, mentions) for i, c in enumerate(cands)]
    user = "Posts with a video:\n" + json.dumps(rows, ensure_ascii=False, indent=0)
    try:
        ans, meta = news_claude.call_tool(api_key, model=model, system=JUDGE_SYSTEM, user=user, tool=JUDGE_TOOL,
                                          max_tokens=300 + 220 * len(cands), timeout=120.0)
    except news_claude.ClaudeError as exc:
        return {}, [], [{"source": "clips_claude", "error": f"clip judge: {exc}"}]
    spend = [{"purpose": "clips", "usd": float(meta.get("usd") or 0.0), "n": len(cands)}]
    out: dict[str, dict] = {}
    for v in (ans or {}).get("clips") or []:
        if not isinstance(v, dict):
            continue
        n = to_int(v.get("n"), 0)
        if not 1 <= n <= len(cands):
            continue
        play = str(v.get("play") or "").strip().lower()
        caption = str(v.get("caption") or "").strip()
        out[cands[n - 1]["tweetId"]] = {
            "keep": bool(v.get("keep")) and bool(caption), "score": max(0, min(100, to_int(v.get("score"), 0))),
            "caption": caption[:600], "player": str(v.get("player") or "").strip()[:48],
            "team": str(v.get("team") or "").strip()[:48], "opponent": str(v.get("opponent") or "").strip()[:48],
            "event": str(v.get("event") or "").strip()[:80], "play": play if play in PLAYS else "other",
            "why": str(v.get("why") or "").strip()[:120] or ("no caption" if v.get("keep") else ""),
            "model": model,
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
    """{mime, parts, part, data (base64), bytes, partBytes, name} or {error}."""
    doc = get_draft(desk, draft_id)
    if not doc:
        return {"error": f"Draft {draft_id} not found."}
    v = doc.get("video") if isinstance(doc.get("video"), dict) else {}
    if v.get("deletedAt"):
        return {"error": f"No video: it was cleared {VIDEO_DAYS} days after the clip came in."}
    size = to_int(v.get("bytes"), 0)
    if not doc.get("hasVideo") or not v.get("key") or size <= 0:
        return {"error": "No video"}
    kb = max(MIN_PART_KB, min(MAX_PART_KB, to_int(q.get("kb"), MAX_PART_KB)))
    part_bytes = kb * 1024
    parts = max(1, math.ceil(size / part_bytes))
    raw = str(q.get("part", "0")).strip() or "0"
    part = int(raw) if raw.isdigit() else -1
    if not 0 <= part < parts:
        return {"error": f"Part {raw} is out of range: this video has {parts} parts, 0 to {parts - 1}."}
    start = part * part_bytes
    data = videos_for(desk).read(str(v["key"]), start, min(size, start + part_bytes))
    if data is None:
        return {"error": "No video: the file is missing from storage."}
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
    store.set(SEEN, f"m{c['mediaId']}", {"kind": "media", "tweetId": c["tweetId"], "at": iso(now), "status": status})
    for dup in c.get("dupTweetIds") or []:
        store.set(SEEN, f"t{dup}", {"kind": "repost", "tweetId": dup, "of": c["tweetId"], "at": iso(now),
                                    "status": "repost"})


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
    stats = {"posts": len(found), "new": 0, "kept": 0, "drafted": 0, "dupes": 0, "waiting": 0, "failed": 0,
             "rejected": 0}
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
    queue = sorted(unjudged + fresh, key=lambda c: pre_score(c, now), reverse=True)
    to_judge, overflow = queue[:JUDGE_MAX], queue[JUDGE_MAX:]
    mentions = mention_names(desk.people)
    model = str(settings.get("draftModel") or "claude-sonnet-5-5")
    for i in range(0, len(to_judge), JUDGE_BATCH):
        batch = to_judge[i:i + JUDGE_BATCH]
        if tick.time_left() < MIN_START_S / 2 or tick.meter.over():
            overflow = batch + overflow
            continue
        verdicts, spend, errors = judge(claude_key, model, batch, mentions)
        tick.absorb(spend, errors)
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
                _mark(store, c, now, "rejected", why=v["why"], score=v["score"])
    for c in overflow[:MAX_WAITING]:
        _mark(store, c, now, "waiting", cand=c)

    ready.sort(key=lambda cv: (cv[1].get("score") or 0, pre_score(cv[0], now)), reverse=True)
    recent = [r for r in store.query(SEEN, [("at", ">=", iso(now - DUP_WINDOW))], limit=1000)
              if r.get("status") == "drafted"]
    made = 0
    for c, v in ready:
        if made >= MAX_DRAFTS or tick.time_left() < PER_CLIP_S or tick.meter.over():
            _mark(store, c, now, "waiting", cand=c, verdict={k: v[k] for k in v if k != "attempts"},
                  attempts=v.get("attempts", 0))
            stats["waiting"] += 1
            continue
        try:
            draft_id, dup_of = make_draft(tick, c, v, recent)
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
        stats["drafted"] += 1
        if dup_of:
            stats["dupes"] += 1
        row = _seen_row(c, now, "drafted", draftId=draft_id, player=(v.get("player") or "").lower(),
                        score=v.get("score"), storedAt=iso(now), videoKey=video_key(draft_id, c["mediaId"]))
        recent.append(row)
        _mark(store, c, now, "drafted", draftId=draft_id, player=row["player"], score=v.get("score"),
              storedAt=row["storedAt"], videoKey=row["videoKey"])
    tick.summary["clips"] = stats["drafted"]
    tick.lanes[LANE] = _note(stats, discover)


def _note(s: dict, discover: bool) -> str:
    out = f"{s['posts']} video posts read{' (with search)' if discover else ''}, {s['new']} new: "
    out += f"{s['kept']} clips kept, {s['rejected']} not clips, {s['drafted']} drafted"
    for key, word in (("dupes", "possible repeats"), ("waiting", "waiting"), ("failed", "failed")):
        if s[key]:
            out += f", {s[key]} {word}"
    return out + "."


# ── one draft ─────────────────────────────────────────────────────────────────
def _is_dup(c: dict, v: dict, recent: list[dict]) -> int | None:
    player = (v.get("player") or "").lower()
    if not player:
        return None
    for r in recent:
        if r.get("player") == player and abs(to_int(r.get("durationMs"), -10**9) - c["durationMs"]) <= DUP_MS:
            return to_int(r.get("draftId"), 0) or None
    return None


def _subject_names(v: dict, subjects: list[dict], idx: Any) -> tuple[str, str]:
    """(photoSubject, secondSubject): the player, else the team; then the team."""
    person = next((s for s in subjects if s.get("kind") == "person"), None)
    team = _resolve(v.get("team") or "", idx) if v.get("team") else None
    team_name = (team or {}).get("name") if (team or {}).get("kind") == "team" else (v.get("team") or "")
    primary = (person or {}).get("handle") or v.get("player") or team_name or ""
    return str(primary), str(team_name if team_name and team_name != primary else "")


def make_draft(tick: Any, c: dict, v: dict, recent: list[dict]) -> tuple[int, int | None]:
    """Download, store and draft one kept clip. Raises ClipError before anything is written."""
    desk, now = tick.desk, tick.now
    variant = pick_variant(c["variants"], c["durationMs"])
    if variant is None:
        raise ClipError("no mp4 of this clip fits the size cap")
    data = fetch_bytes(variant["url"], MAX_VIDEO_BYTES)
    if not is_mp4(data):
        raise ClipError("the video file is not an mp4")
    credit = c.get("originalAuthor") or c["author"]
    caption, body, subjects, hold = render_caption(v.get("caption") or "", tick.idx, credit)
    dup_of = _is_dup(c, v, recent)
    draft_id, story_id = new_ids(desk)
    key = video_key(draft_id, c["mediaId"])
    videos_for(desk).put(key, data, MIME)

    poster_slot, poster_msg = None, ""
    if c.get("poster"):
        try:
            full, thumb = shrink.card(fetch_bytes(c["poster"], 4 * 1024 * 1024))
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
    column = "duplicate" if dup_of else ("held" if hold else "unsorted")
    clip_meta = {k: c.get(k) for k in ("tweetId", "mediaId", "author", "group", "likes", "reposts", "views",
                                       "followers", "sourceStatusId", "originalAuthor", "alsoBy")}
    clip_meta.update({k: v.get(k) for k in ("event", "player", "team", "opponent", "play", "why")})
    doc = new_draft(
        draft_id=draft_id, story_id=story_id, now=now, lane=LANE, column=column, category="clip", format="clip",
        title=first_line(body, 120), caption=caption, sourceReply=f"[@{credit}]",
        marketLine=GENERIC_MARKET[0], marketUrl=GENERIC_MARKET[1], marketTitle=market_title(GENERIC_MARKET[0]),
        score100=int(v.get("score") or 0), holdReason=(f"Same clip as #{dup_of}?" if dup_of else hold)[:400],
        photoSubject=primary, secondSubject=second, sources=sources, sourcePostedAt=c.get("postedAt"),
        detectedAt=iso(now), itemKey=f"clip:{c['tweetId']}", sourceKey=f"x:{c['author']}", eventKind="CLIP",
        certainty="confirmed", subjects=subjects, duplicateOf=dup_of, imgMsg=poster_msg,
        photos={"1": poster_slot, "2": None}, hasVideo=True, clip=clip_meta,
        video={"key": key, "bytes": len(data), "mime": MIME, "durationMs": c["durationMs"], "w": variant["w"],
               "h": variant["h"], "bitrate": variant["bitrate"], "mediaId": c["mediaId"], "tweetId": c["tweetId"],
               "storedAt": iso(now), "deletedAt": None})
    cand = {k: val for k, val in c.items() if k != "variants"}
    put_draft(desk, doc, {"clip": cand, "verdict": v, "copy": {"caption": caption, "raw": v.get("caption")},
                          "candidates": [], "photoNotes": []})
    _second_photo(tick, doc)
    return draft_id, dup_of


def _second_photo(tick: Any, doc: dict) -> None:
    """Image 2: a Riot Flickr photo of the player or team for the Mac helper, now or from the queue."""
    desk = tick.desk
    who = doc.get("photoSubject") or doc.get("secondSubject") or ""
    api_key = desk.key("FLICKR_KEY")
    if not who:
        mutate_draft(desk, doc["id"], lambda d: {**d, "imgMsg": d.get("imgMsg") or "No player or team to find a photo of."})
        return
    if not api_key:
        mutate_draft(desk, doc["id"], lambda d: {**d, "imgMsg": "No photo: FLICKR_KEY is not set."})
        return
    if tick.time_left() < PHOTO_INLINE_S:
        qid = f"newphoto-{doc['id']}-2"
        stamp = iso(desk.now())
        desk.store.set(QUEUE, qid, {"kind": "newphoto", "draftId": doc["id"], "slot": "2", "id": qid,
                                    "status": "queued", "queuedAt": stamp, "createdAt": stamp, "attempts": 0})
        mutate_draft(desk, doc["id"], lambda d: {**d, "pending": {**(d.get("pending") or {}), "newphoto": ["2"]},
                                                 "imgMsg": f"Looking for a photo of {who}."})
        return
    try:
        pick, spend, errors = news_photos.pick_photos(api_key, subjects=doc.get("subjects") or [],
                                                      primary=doc.get("photoSubject") or "",
                                                      second=doc.get("secondSubject") or "", uses=tick.uses(),
                                                      now=tick.now, idx=tick.idx, max_searches=PHOTO_SEARCHES,
                                                      item_key=doc.get("itemKey") or "")
        tick.absorb(spend, errors)
    except Exception as exc:  # noqa: BLE001 - the clip stays; New photo can try again
        text = tick.err("photos", exc)
        mutate_draft(desk, doc["id"], lambda d: {**d, "imgMsg": f"No photo yet: {text}"[:200]})
        return
    pick = pick or {}
    choice = pick.get("slot1") if isinstance(pick.get("slot1"), dict) else None
    notes = [str(n) for n in pick.get("notes") or []][:10]
    rest = [lean_choice(x) for x in [pick.get("slot2")] + list(pick.get("candidates") or []) if isinstance(x, dict)]

    def fn(d: dict) -> dict:
        photos = dict(d.get("photos") or {})
        if choice:
            photos["2"] = ready_slot(desk, choice, int(d.get("imgV") or 1))
            cid = str(choice.get("flickr_id") or choice.get("key") or choice.get("url") or "")
            d["shown"] = list(d.get("shown") or []) + ([cid] if cid else [])
        elif not d.get("imgMsg"):
            d["imgMsg"] = f"No photo found for {who}." + (f" {notes[0]}" if notes else "")
        d["photos"] = photos
        return d

    mutate_draft(desk, doc["id"], fn)
    set_extras(desk, doc["id"], {"candidates": rest[:40], "photoNotes": notes})
    record_use(desk, choice, "clip", doc.get("subjects") or [], tick.now)
