"""Shared data shapes between the core (engine/desk) and the news port (engine/news).

Rule of the split: news modules never touch Firestore, GCS or env. The core loads data,
passes plain dicts in, and persists what comes back (including spend and error rows).
Additive changes only: add optional keys or new types; never rename or remove a key.
TypedDicts with total=False mark keys that may be missing.
"""
from __future__ import annotations

from typing import Any, TypedDict


class SourceRec(TypedDict, total=False):
    key: str            # "x:RocketBullets" | "rss:VLR.gg" | "reddit:ValorantCompetitive" | "riot:playvalorant" ...
    kind: str           # "x" | "rss" | "vlrforum" | "reddit" | "riot" | "lptransfers" | "birthday"
    handle: str         # X handle without @, or the feed label
    url: str | None     # feed URL (rss), page URL (vlrforum, riot, reddit, lptransfers)
    tier: str           # official | trusted_report | signal | discovery | stats
    lang: str
    priority: str       # "fast" (every tick) | "normal" (full sweeps only)
    on: bool
    speaker: str | None
    speaker_team: str | None
    keep: str           # optional (rss): a regex; an all-game feed keeps only items whose title, link,
                        # categories or opening words match it (VALORANT/VCT)
    drop: str           # optional (rss): a regex; items whose title, link or categories match it are left out
    filter: str         # optional (x): "valorant" for an org account that posts about every game it plays; a tweet
                        # is read only when it names VALORANT/VCT or reads like a roster move (news/x.py)
    route: str          # optional (reddit): "arctic" (Arctic Shift's archive, the default) | "reddit"


class RawItem(TypedDict, total=False):
    key: str            # "x:<tweet id>" | "rss:<sha1 of link>" | "manual:<n>"
    lane: str           # "x" | "rss" | "manual"
    source_key: str | None
    author: str         # handle without @, or feed label
    url: str
    text: str           # normalised; a quoted post is appended as "\n\nQuoting @X on YYYY-MM-DD (url): ..."
    quoted: dict[str, Any] | None   # {author, url, text, at}
    media: list[str]    # pbs.twimg.com images (?name=large on /media/), max 4
    posted_at: str      # ISO 8601 UTC
    is_reply: bool
    is_retweet: bool
    lang: str
    title: str          # optional: an RSS item's headline (text then starts with it)
    echo_of: list[str]  # optional: keys of items this one repeats (a Liquipedia transfer or a Reddit post that
                        # cites a tweet: ["x:<id>"]); the core skips it when one of them is already read


class Subject(TypedDict, total=False):
    kind: str           # "person" | "team"
    name: str           # as printed: roster handle / roster team name
    handle: str | None  # roster_people.handle
    team_code: str | None
    flag: str | None    # emoji flag from the roster, or written beside the name in the post
    verified: bool      # flag came from a verified roster row


class Verdict(TypedDict, total=False):
    key: str            # RawItem key
    is_news: bool
    reject_reason: str
    category: str       # board vocabulary (BOARD-CONTRACT §2.4): roster | official | drama | update | other | market
    kind: str           # event kind from NEWS-PORT (SIGNING, DEPARTURE, LFT, ...)
    certainty: str      # confirmed | reported | leak
    rumor: bool
    score: int          # 0-100 internally; the board shows round(score/10)
    subjects: list[Subject]
    reason: str
    region: str | None  # americas | emea | pacific | china, for news about one VCT region
    others: list[dict]  # the post's other stories (news/splits.py): kind, person, team, region, action, subjects
    headline: str       # one plain English sentence (round 3): the board's title when no draft writes one
    quote: bool         # an aggregator's relayed interview or stream quote: a Quotes-tab draft (ROUND3 contract 6)
    quote_news: bool    # the post is news without the quote too: an unusable quote drafts as a news card
    qualifier: str      # the winner, when the post is a Kickoff qualifier or LCQ series result (round 3): a REPORT


class DraftCopy(TypedDict, total=False):
    caption: str
    caption_alts: list[str]     # 0-2
    headline: str
    title: str
    label: str                  # OFFICIAL | BREAKING | RUMOR | NEW | REPORT | LEAK ... (board colours only BREAKING/RUMOR/OFFICIAL/RESULT)
    category: str               # board vocabulary (§2.4)
    rumor: bool
    score: int                  # 0-100
    kind: str                   # event kind (not the board's new/update/edit)
    certainty: str
    subjects: list[Subject]
    photo_subject: str
    second_subject: str
    credits: list[str]          # original reporters, handles without @
    source_reply: str           # e.g. "[@ElBarcoTH & @valohabercisi]"
    market_line: str
    event: dict[str, Any]       # the extracted event (NEWS-PORT §4 fields)
    event_key: str
    checks: list[str]           # notes on automatic fixes / rewrite
    hold_reason: str            # "" when fine
    # Added by the news port (optional)
    market_url: str             # https URL for the market line (board marketUrl)
    card_kicker: str            # OFFICIAL | REPORT | "" (cards are not rendered in the beta)
    card_subject: str
    card_verdict: str
    names_with_flags: list[str] # roster names the caption must carry, e.g. "FNATIC 🇪🇺"
    dedupe_keys: list[str]      # every key to look up (eventkey.dedupe_keys)
    source_url: str             # the post the story belongs to (the quoted post when the claim is only there)


class PhotoChoice(TypedDict, total=False):
    src: str                    # "flickr" | "stock" | "gcs"
    url: str                    # full: url_k (or the largest size the API gave)
    thumb: str                  # url_c from the API extras (never derived from url)
    flickr_id: str
    owner: str                  # Flickr account nsid
    shoot: str                  # "<owner>:<YYYY-MM-DD taken>"
    title: str
    event: str                  # album/event label for the picker
    taken_at: str
    w: int
    h: int
    portrait: bool
    frontal: bool               # guess only (portrait + solo caption); never a face model
    subject: str                # who it was chosen for
    lenient: bool
    # Added by the news port (optional)
    card_type: str              # "" (the person) | "group" (team shot) | "stage" (arena fallback); the Mac helper reads it
    tier: int                   # person photos: 1 recent + their team, 2 anything else
    caption: str                # Riot's caption without the photographer credit (ROUND3 contract 1)


class StockPhoto(PhotoChoice, total=False):
    key: str
    label: str
    category: str


class PhotoPick(TypedDict, total=False):
    slot1: PhotoChoice | None
    slot2: PhotoChoice | None
    candidates: list[PhotoChoice]   # unused, ranked, for "New photo"
    notes: list[str]


class PhotoUse(TypedDict, total=False):
    subject: str
    photo_key: str              # flickr id
    shoot: str
    lane: str
    used_at: str                # ISO


class SpendRow(TypedDict):
    purpose: str                # triage | draft | redraw | alts | x | flickr
    usd: float                  # estimate
    n: int


class ErrorRow(TypedDict):
    source: str                 # "x:RocketBullets", "claude", "flickr", ...
    error: str                  # never contains a key


class SourceStat(TypedDict, total=False):
    key: str
    ok: bool
    at: str
    error: str | None
    items: int


class DeskConfig(TypedDict, total=False):
    triage_model: str           # "claude-haiku-5-5"
    draft_model: str            # "claude-sonnet-5-5"
    cap_usd: float
    spent_today: float
    draft_min_score: int        # 0-100, default 40 (round 2; 55 before)
    max_drafts_per_tick: int    # default 5
    news_max_age_hours: float   # default 12: no news card from an older post (round 2)
    blocked: list[str]          # lower-case handles, no @
    account_handle: str         # "PolymarketVAL"
    official_accounts: dict[str, dict]  # lower-case handle -> {kind: league|team|person, team, person, names}:
                                        # a quoted post of theirs is that team's or person's own announcement
    aggregator_news: bool       # default True (xall): relayed quotes, standings and seeding, firsts are news
    famous_teams: list[str]     # setting famousTeams: teams whose firsts and streaks are news on top of the code's list
    trusted_aggregators: list[str]  # setting trustedAggregators (round 3): their retweets are read, their quotes drafted
    discovery_drafts: bool      # setting discoveryDrafts (round 3, default on): Reddit and VLR forum posts may draft


class CollectResult(TypedDict):
    items: list[RawItem]
    stats: list[SourceStat]
    spend: list[SpendRow]
    errors: list[ErrorRow]
    cursors: dict[str, str]     # opaque per-lane state; the core stores it and passes it back


class AccountPost(TypedDict, total=False):
    id: str
    at: str
    text: str
    views: int | None
    likes: int | None
    is_reply: bool
    media: str                  # photo | video | none
    img: str | None


class RosterIndex(TypedDict, total=False):
    people: list[dict[str, Any]]    # seed rows (roster_people.json)
    teams: list[dict[str, Any]]     # seed rows (roster_teams.json)
    by_person: dict[str, dict[str, Any]]   # lower/squashed handle, alias, real name, twitter -> person row
    by_team: dict[str, dict[str, Any]]     # lower/squashed code, name, alias -> team row
    # Added by the news port (optional): resolve-flags' two-pass lookup, first roster row wins.
    person_exact: dict[str, int]    # norm(handle | alias) -> index in people
    person_squash: dict[str, int]   # squash(handle | alias) -> index in people
    team_exact: dict[str, int]      # norm(name | code | alias) -> index in teams
    team_squash: dict[str, int]     # squash(name | code | alias) -> index in teams
    person_same: dict[str, list[int]]   # norm(handle | alias) -> every person by that name (built on first use)
