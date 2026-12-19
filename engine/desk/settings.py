"""Desk settings: every DeskSettings key the board reads (BOARD-CONTRACT §1c, §6) plus the desk's own.

The board saves one key per change ({"linksOff": true}); lists arrive as string arrays.
Number boxes on the board already refuse values outside the ranges below; the desk checks again.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from .store import SETTINGS, Store
from .util import parse_iso, utcnow

# Board keys, with the beta's values (§6). Whales, results and auto-posting are off in the beta. Clips are on
# (beta 2): autoClips runs the Clips lane (league, organizer and clip accounts, search), teamClips adds team accounts.
BOARD_DEFAULTS: dict[str, Any] = {
    "linksOff": False,
    "tierFilter": True,
    "t2FlagScore": 8,
    "famousTopN": 20,
    "famousTeams": [],
    # Project Blender since the 18 Dec analysis: George posted two of its quarter-final results by hand that day
    # (FUT-Aurora, M8-BBL) while the news lane skipped the same results as "the Results tab posts these", which it
    # did not. It is VCT EMEA's own off-season event, like Red Bull Home Ground. Settings -> tier1Events drops it.
    "tier1Events": ["Project Blender"],
    "autoClips": True,
    "autoResults": False,
    "teamClips": True,
    "whales": False,
    "whaleMin": 200000,
    "whalePayoutMin": 500000,
    "autoWhales": False,
    "clipAccounts": [],
    "organizerAccounts": [],
    "autoMaxPerHour": 0,
    "autoMaxPerDay": 0,
    "originality": True,
    "mapPicks": "off",
    "schedule": "off",
    "hypeStars": 3,
    "ranking": False,
}

# The desk's own keys (DESIGN: models, spend cap, drafting thresholds, pause).
DESK_DEFAULTS: dict[str, Any] = {
    "paused": False,
    "capUsd": 10.0,
    # Round 2 (George, 14 Dec 2026: "as much news as possible"): every story triage calls real news (40+ of 100,
    # 4/10 on the board) is written. 55 left the official Kickoff bracket posts (drafts 184, 185) as leads.
    "draftMinScore": 40,
    "maxDraftsPerTick": 5,
    # Round 2 ("some of these are yesterday"): no news card from a post older than this. Older posts are
    # skipped before triage; a story judged in time but not written by then becomes a lead.
    "newsMaxAgeHours": 12,
    "triageModel": "claude-haiku-5-5",
    "draftModel": "claude-sonnet-5-5",
    "blockedAccounts": [],
    "accountHandle": "PolymarketVAL",
    "xSafetyHours": 6,          # news lane: re-read the last 24 h of every X source this often (0 = off)
    "resultsOn": True,          # desk/results.py: map and series cards from vlr.gg (+ Liquipedia when it answers)
    "statsOn": True,            # desk/stats.py: the top two performers of each match day
    "statsCharts": False,       # a trial top-5 chart card as a held draft (George, 30 Sep: no leaderboards)
    # Intake (round 2 sources lane, docs/lanes/sources.md). X is read every tick (fast accounts) and in full
    # every xFullMinutes; RSS, the VLR forums and Reddit every 5 min, Riot's sites every 15, Liquipedia's
    # transfer portal every 30 (through the relay); birthday cards once a day at 09:00 London.
    "xFullMinutes": 5,
    "vlrForumOn": True,
    "redditOn": True,           # through Arctic Shift's archive: Reddit refuses Cloud Run, the relay and the Mac
    "riotNewsOn": True,
    "lpTransfersOn": True,
    "birthdaysOn": True,
    # desk/clips.py, George 14 Dec 2026: post the clips with the most views. A kept clip is drafted once its views
    # (plus an hour of its climb while it is under 6 h old) reach clipMinViews, or once it is among the
    # clipTopN most-viewed kept plays of the last 24 h. Posts under a fifth of clipMinViews are not judged.
    "clipMinViews": 30000,
    "clipTopN": 5,
    # George 14 Dec 2026, "keep it to plays": walkouts, celebrations and reactions are not drafted. True brings
    # them back (the ones that never say VALORANT then wait in Held, as before).
    "clipMoments": False,
    # xall lane, 14 Dec 2026 ("we need twitter accounts like rocketbullets"). aggregatorNews: triage also takes the
    # posts news pages are made of: interview, podcast and stream quotes they relay (Rob Moore on G2's roster cost),
    # standings and seeding ("SENTINELS SECURE 1ST SEED AT RED BULL") and firsts and streaks ("T1 AND TENZ HAVE WON
    # A GAME"). Off: the round 2 rules alone.
    "aggregatorNews": True,
    # teamDayCheck: two stories about one team on one day are compared by the same-story check instead of being
    # folded into one card by the team-day key (Fnatic's administration and its Red Bull Home Ground title became
    # one card, 14 Dec). Off: they fold as before.
    "teamDayCheck": True,
    # photos3 round 3 (ROUND3 contract 5): faceMatch checks each person photo's face against that person's
    # reference face (two or more agreeing solo portraits in the photo bank) with OpenCV's SFace model, on top of
    # Riot's caption. It does nothing until engine/assets/models/face_recognition_sface_2021dec.onnx is there
    # (desk/facematch.py). Off: the caption rules alone.
    "faceMatch": False,
    # Intake lane, round 3 (18 Dec 2026, George: "we need to be utilizing rocket bullets a lot more"). The native
    # retweets of these X sources are read every tick, each as the post it repeats (news/x.py normalize_retweets);
    # a handle that is not an enabled X source is ignored. VCTTracker since George's yes on 18 Dec (all 8 of its
    # retweets in the intake audit were VALORANT news, docs/lanes/intake.md); one filter:nativeretweets query still
    # reads both: one call a sweep, plus $0.00015 a retweet.
    "trustedAggregators": ["RocketBullets", "VCTTracker"],
    # discoveryDrafts: a Reddit or VLR forum post that reports something is drafted like any other report (from the
    # post it links when the desk can read it). Off: such posts stay leads, capped one point under the drafting bar.
    "discoveryDrafts": True,
    # Intake phase 7 (19 Dec 2026): twitterapi.io closed that morning (410 service_discontinued on every call). X is
    # read through the official X API (news/xapi.py) with George's bearer token, X_BEARER_TOKEN. "auto" takes it
    # whenever it is set and twitterapi.io only without it; "xapi" or "twitterapi" chooses one.
    "xProvider": "auto",
    # newsCatchupUntil (a UTC time, "" = off): until then news up to CATCHUP_HOURS old is drafted whatever
    # newsMaxAgeHours says, then newsMaxAgeHours alone again. For the first day on the X API, when the sweep reads
    # the outage back (up to 24 h, news/x.py CATCHUP_MAX_S) and a 12 h limit would skip most of it as stale.
    "newsCatchupUntil": "",
    # Intake phase 9 (19 Dec 2026): the X spend guard. Once X's bill for the UTC day (news/xapi.py Ledger: each post
    # and user once a UTC day, kept by every instance in cursors/xbill) reaches xDailyCapUsd, X reads stop for the
    # rest of the day (the x and clips lanes say so) and resume at 00:00 UTC. Claude's lanes run on; capUsd stays the
    # desk's cap for everything. 0 stops X reads.
    "xDailyCapUsd": 8.0,
}
CATCHUP_HOURS = 24.0
CATCHUP_MAX_AHEAD = timedelta(days=7)

LIST_KEYS = {"famousTeams", "tier1Events", "clipAccounts", "organizerAccounts", "blockedAccounts", "trustedAggregators"}
BOOL_KEYS = {k for k, v in {**BOARD_DEFAULTS, **DESK_DEFAULTS}.items() if isinstance(v, bool)}
RANGES: dict[str, tuple[float, float]] = {
    "t2FlagScore": (1, 10),
    "famousTopN": (0, 50),
    "autoMaxPerHour": (0, 20),
    "autoMaxPerDay": (0, 100),
    "hypeStars": (1, 5),
    "whaleMin": (0, 1_000_000_000),
    "whalePayoutMin": (0, 1_000_000_000),
    "capUsd": (0, 500),
    "draftMinScore": (0, 100),
    "maxDraftsPerTick": (0, 20),
    "newsMaxAgeHours": (1, 48),
    "xSafetyHours": (0, 24),
    "xFullMinutes": (2, 30),
    "clipMinViews": (0, 900_000),
    "clipTopN": (0, 50),
    "xDailyCapUsd": (0, 50),             # $50 = 10,000 posts: cursors/xbill stays far under a Firestore doc's 1 MiB
}
FLOAT_KEYS = {"capUsd", "xDailyCapUsd"}
ENUMS = {"mapPicks": {"off", "hype", "all"}, "schedule": {"off", "hype", "all"},
         "xProvider": {"auto", "xapi", "twitterapi"}}
STRING_KEYS = {"triageModel", "draftModel", "accountHandle"}

DOC = "desk"


def blocked_from_public(rows: list[dict]) -> list[str]:
    """settings_public.json's blocked_accounts: a comma/space list, lowercased, @ stripped."""
    for row in rows or []:
        if row.get("key") == "blocked_accounts":
            parts = re.split(r"[\s,]+", str(row.get("value") or ""))
            return [p.lstrip("@").lower() for p in parts if p.strip("@ ")]
    return []


def defaults(public_rows: list[dict] | None = None) -> dict[str, Any]:
    out = {**BOARD_DEFAULTS, **DESK_DEFAULTS}
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in out.items()}
    out["blockedAccounts"] = blocked_from_public(public_rows or [])
    return out


def board_defaults() -> dict[str, Any]:
    return {k: (list(v) if isinstance(v, list) else v) for k, v in BOARD_DEFAULTS.items()}


def load(store: Store, public_rows: list[dict] | None = None) -> dict[str, Any]:
    """Defaults merged with what was saved; lists always lists."""
    out = defaults(public_rows)
    saved = store.get(SETTINGS, DOC) or {}
    for key, value in saved.items():
        if key in out:
            out[key] = value
    for key in LIST_KEYS:
        if not isinstance(out.get(key), list):
            out[key] = []
    return out


def clean_value(key: str, value: Any) -> tuple[Any, str | None]:
    """(value to store, error sentence)."""
    if key in LIST_KEYS:
        if isinstance(value, str):
            value = [v for v in re.split(r"[\n,]+", value)]
        if not isinstance(value, list):
            return None, f"{key} must be a list of names."
        items = [str(v).strip() for v in value if str(v).strip()]
        if key == "blockedAccounts":
            items = [v.lstrip("@").lower() for v in items]
        if key == "trustedAggregators":
            items = [v.lstrip("@") for v in items if v.lstrip("@")]
        return list(dict.fromkeys(items)), None
    if key in BOOL_KEYS:
        if isinstance(value, bool):
            return value, None
        if value in ("true", "false"):
            return value == "true", None
        return None, f"{key} must be on or off."
    if key in RANGES:
        if isinstance(value, bool):
            return None, f"{key} must be a number."
        try:
            num = float(value)
        except (TypeError, ValueError):
            return None, f"{key} must be a number."
        lo, hi = RANGES[key]
        if not lo <= num <= hi:
            return None, f"{key} must be between {lo:g} and {hi:g}."
        return (num if key in FLOAT_KEYS else int(num)), None
    if key in ENUMS:
        if value not in ENUMS[key]:
            return None, f"{key} must be one of {', '.join(sorted(ENUMS[key]))}."
        return value, None
    if key in STRING_KEYS:
        if not isinstance(value, str) or not value.strip():
            return None, f"{key} must be a name."
        return value.strip(), None
    if key == "newsCatchupUntil":
        if value is None or (isinstance(value, str) and not value.strip()):
            return "", None
        when = parse_iso(value) if isinstance(value, str) and "T" in value else None
        if when is None:
            return None, "newsCatchupUntil must be a UTC time like 2026-12-20T18:00:00Z, or empty for off."
        if when > utcnow() + CATCHUP_MAX_AHEAD:
            return None, "newsCatchupUntil must be within 7 days."
        return when.strftime("%Y-%m-%dT%H:%M:%SZ"), None
    return None, f"Unknown setting: {key}."


def save(store: Store, patch: dict[str, Any], public_rows: list[dict] | None = None) -> tuple[dict[str, Any] | None, str | None]:
    """Validate every key first; store nothing if one is wrong. Returns (merged settings, error)."""
    if not isinstance(patch, dict) or not patch:
        return None, "Send at least one setting."
    clean: dict[str, Any] = {}
    for key, value in patch.items():
        val, err = clean_value(key, value)
        if err:
            return None, err
        clean[key] = val

    def fn(cur: dict | None) -> dict:
        out = dict(cur or {})
        out.update(clean)
        return out

    store.mutate(SETTINGS, DOC, fn)
    return load(store, public_rows), None


def news_max_age(settings: dict[str, Any], now: datetime | None = None) -> float:
    """newsMaxAgeHours, or at least CATCHUP_HOURS while newsCatchupUntil is still ahead of now."""
    hours = float(settings.get("newsMaxAgeHours") if settings.get("newsMaxAgeHours") is not None
                  else DESK_DEFAULTS["newsMaxAgeHours"])
    until = parse_iso(settings.get("newsCatchupUntil"))
    if now is not None and until is not None and now < until:
        return max(hours, CATCHUP_HOURS)
    return hours


def desk_config(settings: dict[str, Any], spent_today: float, now: datetime | None = None) -> dict[str, Any]:
    """The DeskConfig the news functions take (news/types.py). now: the tick's time (newsCatchupUntil)."""
    return {
        "triage_model": settings.get("triageModel") or DESK_DEFAULTS["triageModel"],
        "draft_model": settings.get("draftModel") or DESK_DEFAULTS["draftModel"],
        "cap_usd": float(settings.get("capUsd") if settings.get("capUsd") is not None else DESK_DEFAULTS["capUsd"]),
        "spent_today": float(spent_today or 0.0),
        "draft_min_score": int(settings.get("draftMinScore") if settings.get("draftMinScore") is not None
                               else DESK_DEFAULTS["draftMinScore"]),
        "max_drafts_per_tick": int(settings.get("maxDraftsPerTick") if settings.get("maxDraftsPerTick") is not None else 5),
        "news_max_age_hours": news_max_age(settings, now),
        "blocked": [str(b).lstrip("@").lower() for b in settings.get("blockedAccounts") or []],
        "account_handle": settings.get("accountHandle") or "PolymarketVAL",
        "aggregator_news": bool(settings.get("aggregatorNews", DESK_DEFAULTS["aggregatorNews"])),
        "famous_teams": [str(t) for t in settings.get("famousTeams") or [] if str(t).strip()],
        "trusted_aggregators": [str(h).lstrip("@") for h in (settings.get("trustedAggregators")
                                                             if isinstance(settings.get("trustedAggregators"), list)
                                                             else DESK_DEFAULTS["trustedAggregators"]) if str(h).strip("@ ")],
        "discovery_drafts": bool(settings.get("discoveryDrafts", DESK_DEFAULTS["discoveryDrafts"])),
    }
