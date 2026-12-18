"""The news lane's desk-side rules (docs/lanes/news.md). Small helpers the tick calls:

- the 24 h safety sweep schedule and the 24 h stale cutoff,
- which X accounts count as sources the desk knows (NEWS-PORT §4 gate 18),
- story alias keys: one team-level story per team per day, whatever event kind each post got, and one
  announcement per VCT region and event per day (brackets, draws, schedules),
- no story key without a subject (a subject-less key joined unrelated stories),
- the redraw path's dedupe, and
- photo subjects: the main subject, a second one, and the background people of a report.

News drafts carry lane "news" (the board tab) and `via` = x | rss | manual | lead (how they came in).
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from news import splits
from news._text import norm_event
from news.eventkey import bare_club, same_club
from news.roster import find_person, find_team

from .context import Desk
from .drafts import desk_lane
from .store import CACHE, DRAFTS, STORIES
from .util import iso, parse_iso

LANE = "news"
STALE_HOURS = 24.0          # the old intake cutoff; round 2 reads newsMaxAgeHours (default 12) instead
OLD_HOURS = 24.0            # contract 2: an unsorted news draft whose post is older moves to skipped
SAFETY_HOURS = 6.0          # default gap between 24 h safety sweeps (setting xSafetyHours, 0 = off)
DATA = Path(__file__).resolve().parent.parent / "data"
TEAMDAY = "teamday|"
COMPDAY = "compday|"
NO_ALIAS_KINDS = ("", "NONE", "RESULT")   # not news, or the results lane's: such cards hold no story keys

_accounts: list[dict] | None = None


# ── intake ────────────────────────────────────────────────────────────────────
def safety_hours(settings: dict[str, Any] | None) -> float:
    raw = (settings or {}).get("xSafetyHours")
    try:
        return float(SAFETY_HOURS if raw is None else raw)
    except (TypeError, ValueError):
        return SAFETY_HOURS


def safety_due(state: dict[str, Any] | None, settings: dict[str, Any] | None, now: datetime) -> bool:
    """A full sweep re-reads the last 24 h of every X handle when the last such sweep is xSafetyHours old.
    The first full sweep after a deploy runs one, so a deploy needs no manual backfill."""
    hours = safety_hours(settings)
    if hours <= 0:
        return False
    last = parse_iso((state or {}).get("lastSafety"))
    return last is None or now - last >= timedelta(hours=hours)


# ── freshness (round 2: "some of these are yesterday") ────────────────────────
def max_age_hours(cfg: dict[str, Any] | None) -> float:
    try:
        return max(1.0, float((cfg or {}).get("news_max_age_hours") or 12.0))
    except (TypeError, ValueError):
        return 12.0


def posted_time(doc: dict[str, Any] | None) -> datetime | None:
    """When the original post went out: an item's postedAt / item.posted_at, a draft's sourcePostedAt."""
    d = doc or {}
    for raw in (d.get("postedAt"), (d.get("item") or {}).get("posted_at") if isinstance(d.get("item"), dict) else None,
                d.get("sourcePostedAt"), d.get("posted_at")):
        when = parse_iso(raw) if raw else None
        if when is not None:
            return when
    return None


def when_text(when: datetime) -> str:
    return f"{when.day} {when.strftime('%b %H:%M')} UTC"


def news_time(doc: dict[str, Any] | None) -> datetime | None:
    """When the post reached the desk's sources: for a post a trusted aggregator retweeted (news/x.py
    normalize_retweets; an item's via_account / retweeted_at, a draft's viaAccount / retweetedAt), the retweet;
    else posted_time. Freshness counts from it (George, 18 Dec); the post's own age is bounded once, at intake
    (news/prefilter.py RETWEET_ORIGINAL_MAX_HOURS)."""
    d = doc or {}
    item = d.get("item") if isinstance(d.get("item"), dict) else d
    for via, when in ((item.get("via_account"), item.get("retweeted_at")), (d.get("viaAccount"), d.get("retweetedAt"))):
        t = parse_iso(when) if via and when else None
        if t is not None:
            return t
    return posted_time(doc)


def too_old(posted: datetime | None, now: datetime, hours: float) -> bool:
    return posted is not None and now - posted > timedelta(hours=hours)


def older_reason(posted: datetime, hours: float = OLD_HOURS) -> str:
    """skipReason / holdReason for a story whose post is too old (contract 2 starts it "Older than 24 h")."""
    return f"Older than {hours:g} h: the post is from {when_text(posted)}."


# ── sources the desk knows ────────────────────────────────────────────────────
def team_accounts() -> list[dict]:
    """Teams' and staff members' own X accounts. They sit disabled in the n8n sources table (never polled);
    data/team_accounts.json is that table's export, 13 Dec 2026."""
    global _accounts
    if _accounts is None:
        try:
            rows = json.loads((DATA / "team_accounts.json").read_text(encoding="utf-8"))
            _accounts = [r for r in rows if isinstance(r, dict) and r.get("handle")]
        except (OSError, ValueError):
            _accounts = []
    return _accounts


def known_handles(recs: list[dict], idx: Any = None) -> list[str]:
    """Gate 18 (a claim only in a quoted post) passes when the quoted account is one of these: every enabled
    X source, every team and staff account from the n8n table, and every roster person's own X handle.
    Beta 1 knew only the enabled sources, so it held RRQ's own announcement of pho (draft 180, 13 Dec)
    because @teamrrqofficial was "not a source the desk knows"."""
    out = [r["handle"] for r in recs if r.get("kind") == "x" and r.get("on") and r.get("handle")]
    out += [a["handle"] for a in team_accounts()]
    for p in (idx or {}).get("people") or []:
        if isinstance(p, dict) and p.get("twitter"):
            out.append(str(p["twitter"]))
    return list(dict.fromkeys(h.lstrip("@") for h in out if h))


def official_accounts(recs: list[dict], idx: Any = None) -> dict[str, dict]:
    """Accounts whose own post is an announcement, by lower-case handle: {"kind": "league" | "team" | "person",
    "team": team code, "person": name, "names": the team's or person's other names}. Official-tier X sources
    (leagues and Riot, or a player when the source names a speaker), every team and staff account from the n8n
    table, every roster person's own handle. A post that quotes the account for its claim carries that team's
    or person's own announcement: confirmed news (draft 180, 13-14 Dec 2026)."""
    teams: dict[str, list[str]] = {}
    for t in (idx or {}).get("teams") or []:
        if isinstance(t, dict) and t.get("code"):
            teams[str(t["code"]).upper()] = list(dict.fromkeys(
                str(n) for n in [t.get("code"), t.get("name"), *(t.get("aliases") or [])] if n))
    out: dict[str, dict] = {}

    def add(handle: Any, kind: str, team: Any = None, person: Any = None, names: list[str] | None = None) -> None:
        h = str(handle or "").lstrip("@").strip().lower()
        if not h or h in out:
            return
        code = str(team or "").upper()
        if kind == "team":
            names = teams.get(code) or ([str(team)] if team else [])
        out[h] = {"kind": kind, "team": code or None, "person": str(person) if person else None, "names": names or []}

    for r in recs:
        if r.get("kind") == "x" and r.get("tier") == "official" and r.get("handle"):
            if r.get("speaker"):
                add(r["handle"], "person", r.get("speaker_team"), r["speaker"])
            elif r.get("speaker_team"):
                add(r["handle"], "team", r["speaker_team"])
            else:
                add(r["handle"], "league")
    for a in team_accounts():
        if a.get("kind") == "team":
            add(a["handle"], "team", a.get("team_code"))
        else:
            add(a["handle"], "person", a.get("team_code"), a.get("person"))
    for p in (idx or {}).get("people") or []:
        if isinstance(p, dict) and p.get("twitter") and p.get("handle"):
            add(p["twitter"], "person", p.get("team_code"), p["handle"],
                [str(n) for n in [p.get("real_name"), *(p.get("aliases") or [])] if n])
    return out


# ── one story per team per day ────────────────────────────────────────────────
_ORG_TAIL = re.compile(r"(?:e?sports?|gaming|club)$")


def _squash(name: str) -> str:
    """"Xipto Esports", "XIPTO ESPORTS" and the handle "XiptoEsports" all give "xipto"."""
    flat = re.sub(r"[^0-9a-z\u00c0-\u024f\u0370-\u03ff\u0400-\u04ff\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af∞]", "",
                  norm_event(name or ""))
    short = _ORG_TAIL.sub("", flat)
    return short if len(short) >= 2 else flat


def _club_id(name: str, idx: Any) -> str:
    """One id per club whatever the spelling: the roster's team name when it knows the club, else the squashed
    name."""
    if idx is not None:
        try:
            row = find_team(name, idx)
            if row and row.get("name"):
                return "r:" + str(row["name"]).lower()
        except Exception:  # noqa: BLE001 - a bare index: fall back to the words
            pass
    return "b:" + _squash(name)


def _clubs(subjects: list | None, team: str = "", idx: Any = None) -> list[str]:
    """Every spelling of the one club a team-level story is about. The story's own team (the copy's
    event.team) decides when there is one: "Xipto Esports qualify after beating Sharper" is about Xipto.
    Without it, [] when the subjects name two or more clubs (a final, a bracket, a matchup), so those never
    fold a later story about one of the teams into them."""
    rows = [s for s in subjects or [] if isinstance(s, dict)]
    named = [str(n) for n in [s.get("name") for s in rows if s.get("kind") == "team"] if n and str(n).strip()]
    if str(team or "").strip():
        own = _club_id(team, idx)
        names = [team] + [n for n in named if _club_id(n, idx) == own]
    else:
        names = named
        if len({_club_id(n, idx) for n in names}) != 1:
            return []
    clubs: list[str] = []
    for n in names:
        for c in (norm_event(n or ""), bare_club(n or ""), _squash(n or "")):
            if c and len(c) >= 2 and c not in clubs:
                clubs.append(c)
    return clubs


def team_day_keys(subjects: list | None, team: str, now: datetime, *, lookup: bool = True,
                  idx: Any = None) -> list[str]:
    """Alias keys for a story about one team and no person: teamday|<club>|<UTC day>, for every spelling of
    the club; a lookup also checks the day before. On 13 Dec the Xipto Esports qualification became drafts
    181 (kind SIGNING, then REPORT) and 182 (STATEMENT, then a result key): their topic keys never met."""
    rows = [s for s in subjects or [] if isinstance(s, dict)]
    if any(s.get("kind") == "person" for s in rows):
        return []
    day = int(now.timestamp() // 86400)
    days = (day, day - 1) if lookup else (day,)
    return [f"{TEAMDAY}{c}|{d}" for c in _clubs(rows, team, idx) for d in days]


def keyed(keys: list[str] | None) -> list[str]:
    """Story keys that name a subject. With no person, team or game subject a key reads "kind:REPORT||20800",
    and every subject-less story of the day shared it: in the 13 Dec replay four VCT Kickoff brackets and the
    Pacific LCQ field all became copies of the Red Bull Home Ground semifinal line-up."""
    out = []
    for k in keys or []:
        parts = str(k or "").split("|")
        if len(parts) > 2 and parts[1].strip():
            out.append(str(k))
    return out


# ── one announcement per VCT region and event per day ─────────────────────────
_REGIONS = (("americas", re.compile(r"(?:\b|vct)(?:americas)\b|\bs[ãa]o paulo\b", re.I)),
            ("emea", re.compile(r"(?:\b|vct)emea\b|\bberlin\b", re.I)),
            ("pacific", re.compile(r"(?:\b|vct)pacific\b|\bbangkok\b", re.I)),
            ("china", re.compile(r"(?:\b|vct)(?:china|cn)\b", re.I)))
# League accounts whose posts are about their own region (the post may only say "Berlin Kickoff").
_REGION_HANDLES = {"vct_emea": "emea", "vctemea": "emea", "valesportsna": "americas", "vctamericas": "americas",
                   "vct_americas": "americas", "vctpacific": "pacific", "vct_pacific": "pacific", "vctcn": "china",
                   "vct_cn": "china", "valorantesportscn": "china"}
# Within a region: the Last Chance Qualifier or the main event ("LCQ winner" is a bracket slot, not the LCQ),
# and what was announced. A post can be several: the first type that matches wins.
_LCQ = re.compile(r"(?<![/\w])(?<!vs )(?<!vs\. )(lcq|last chance(?: qualifier)?)\b(?!/)"
                  r"(?!\s+(?:winner|team|spot|slot|qualifier winner|vs\b))", re.I)
_TYPES = (("bracket", re.compile(r"\b(brackets?|draw|seed(s|ed|ing)?|groups?|match-?ups?|first matches|"
                                 r"opening (round|matches|match))\b", re.I)),
          ("field", re.compile(r"\b(teams? (at|in|for|competing|heading|qualified|confirmed|will|taking part)|"
                               r"these teams|line-?ups?|field|participants|invited)\b", re.I)),
          ("schedule", re.compile(r"\b(schedules?|scheduled|dates?|begins?|starts?|kicks? off|runs? from|"
                                  r"(from )?(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* \d{1,2}"
                                  r"(st|nd|rd|th)?( ?(-|–|to) ?\d{1,2})?)\b", re.I)),
          ("venue", re.compile(r"\b(venue|tickets?|arena|host city|hosted in)\b", re.I)))


def comp_day_keys(text: str, author: str, subjects: list | None, now: datetime, *, lookup: bool = True,
                  idx: Any = None, team: str = "", region: str = "", scope: str = "") -> list[str]:
    """compday|<region>|<lcq or main>|<bracket|field|schedule|venue>|<UTC day> for an announcement about one
    VCT region (its bracket or draw, the teams in it, its dates, its venue) that is not about one team or a
    person. The 13 Dec Kickoff bracket reveals came from Riot, the leagues and three reporters and made eleven
    cards in the replay. A post naming two or more regions (a round-up) gets no key, unless the card is about one
    of them (`region`: one card per region, news/splits.py); then `scope`, the words about that region's story,
    decides what was announced and whether it is the LCQ (14 Dec replay: THESPIKE's article on every region's
    draw named the Pacific LCQ, which made its EMEA card an "lcq" story that vct_emea's bracket post missed)."""
    rows = [s for s in subjects or [] if isinstance(s, dict)]
    if any(s.get("kind") == "person" for s in rows) or _clubs(rows, team, idx):
        return []
    body = str(text or "")
    words = str(scope or "") or body
    kind = next((name for name, rx in _TYPES if rx.search(words)), "") or \
        next((name for name, rx in _TYPES if rx.search(body)), "")
    if not kind:
        return []
    regions = {region} if region else {name for name, rx in _REGIONS if rx.search(body)}
    if not regions:
        handle = str(author or "").lstrip("@").lower()
        regions = {_REGION_HANDLES[handle]} if handle in _REGION_HANDLES else set()
    if len(regions) != 1:
        return []
    region = next(iter(regions))
    part = "lcq" if _LCQ.search(words) else "main"
    day = int(now.timestamp() // 86400)
    days = (day, day - 1) if lookup else (day,)
    return [f"{COMPDAY}{region}|{part}|{kind}|{d}" for d in days]


_QUOTING = re.compile(r"\n\nQuoting @")
_URL = re.compile(r"https?://\S+")


def text_keys(item: dict | None) -> list[str]:
    """text|<hash> of the post's own words: the same text posted twice (RocketBullets deleted and reposted its
    Rob Moore post 51 s apart on 13 Dec) or copied word for word by another account is one story, whatever
    subjects each draft got. A post split into one card per story keys each card by its story as well."""
    own = _QUOTING.split(str((item or {}).get("text") or ""), maxsplit=1)[0]
    words = re.sub(r"[^0-9a-z]+", " ", _URL.sub(" ", own.lower())).strip()
    if len(words) < 40:
        return []
    focus = splits.focus_id(item)
    return ["text|" + hashlib.sha1(words.encode()).hexdigest()[:16] + (f"|{focus}" if focus else "")]


def focus_region(item: dict | None) -> str:
    f = (item or {}).get("focus")
    return str(f.get("region") or "") if isinstance(f, dict) and not f.get("person") and not f.get("team") else ""


def focus_scope(item: dict | None) -> str:
    """The words about the one region story a split card is about: its action, else the post's first line."""
    it = item or {}
    if not focus_region(it):
        return ""
    action = str((it.get("focus") or {}).get("action") or "").strip()
    return action or str(it.get("text") or "").strip().split("\n", 1)[0]


_STATUS = re.compile(r"^https?://(?:www\.)?(?:x|twitter)\.com/\w{1,15}/status/(\d+)", re.I)
_NOT_WORDS = re.compile(r"https?://\S+|[@#]\w+|[^A-Za-z\u00c0-\u024f]+")
THIN_WORDS = 30          # a quote tweet whose own words are shorter than this adds nothing of its own


def thin_quote(item: dict | None) -> bool:
    """A quote tweet that only reacts ("HUGE 🚨", "W", "let's go @RRQ"): its story is the quoted post's."""
    it = item or {}
    if not isinstance(it.get("quoted"), dict):
        return False
    own = _QUOTING.split(str(it.get("text") or ""), maxsplit=1)[0]
    return len(_NOT_WORDS.sub("", own)) < THIN_WORDS


def post_keys(item: dict | None, copy: dict | None = None) -> list[str]:
    """src|<status id> of the X posts a story comes from: the post itself, and the post it quotes when the claim
    is that quoted post's (copy.source_url) or, before the draft is written, when the quote adds almost nothing.
    The same tweet never makes two cards: a post and a quote of it, two accounts quoting one post, or a post copied
    by several accounts (text_keys) are one story. A post split into several cards keys each by its story."""
    it = item or {}
    ids: list[str] = []
    for url in (it.get("url"), (copy or {}).get("source_url") if copy is not None else None):
        m = _STATUS.match(str(url or ""))
        if m:
            ids.append(m.group(1))
    if copy is None and thin_quote(it):
        m = _STATUS.match(str((it.get("quoted") or {}).get("url") or ""))
        if m:
            ids.append(m.group(1))
    focus = splits.focus_id(it)
    return [f"src|{i}" + (f"|{focus}" if focus else "") for i in dict.fromkeys(ids)]


def alias_keys(kind: str, subjects: list | None, team: str, item: dict | None, now: datetime, *,
               lookup: bool = True, idx: Any = None, copy: dict | None = None) -> list[str]:
    """Every alias key of a story: the team-day keys, else the region-day keys, the post's text key and the
    keys of the X posts it comes from. None for cards that are not news or are a match result (they would pull
    later real stories into them)."""
    if lookup is False and str(kind or "") in NO_ALIAS_KINDS:
        return []
    keys = team_day_keys(subjects, team, now, lookup=lookup, idx=idx)
    if not keys:
        it = item or {}
        keys = comp_day_keys(str(it.get("text") or ""), str(it.get("author") or ""), subjects, now, lookup=lookup,
                             idx=idx, team=team, region=focus_region(it), scope=focus_scope(it))
    return keys + text_keys(item) + post_keys(item, copy)


def put_aliases(desk: Desk, *, story_id: int, draft_id: int, keys: list[str], certainty: str, title: str,
                news_kind: str, now: datetime, team: str = "") -> None:
    """Extra story rows pointing at the same draft (find_stories reads them like the main row)."""
    for k in dict.fromkeys(k for k in keys if k):
        doc_id = f"{int(story_id)}~{hashlib.sha1(k.encode()).hexdigest()[:10]}"
        desk.store.set(STORIES, doc_id, {
            "storyId": int(story_id), "draftId": int(draft_id), "eventKey": k, "certainty": certainty or "",
            "live": True, "title": title or "", "kind": news_kind or "", "team": team or "", "createdAt": iso(now),
            "alias": True})


# ── photo subjects ────────────────────────────────────────────────────────────
def _is_team(name: str, idx: Any) -> bool:
    if not name:
        return False
    try:
        return bool(find_team(name, idx)) and not find_person(name, idx)
    except Exception:  # noqa: BLE001 - a bare index: guess from the words
        return bool(bare_club(name) != norm_event(name))


def photo_plan(copy: dict | None, fields: dict, idx: Any) -> dict:
    """photoSubject, secondSubject and photoPeople for the photo job.

    Beta 1 left the second subject empty for every team-level story (draft 181: "XIPTO ESPORTS" and nothing),
    so the card had one photo. The second subject is now, in order: the given one; the other side of the
    move (destination team, the person's team); the first person the post names behind the story; the team.
    photoPeople lists everyone else the report names (background people), so the photo job can fill a slot
    with one of them when there is no photo of the main subject."""
    copy = copy or {}
    ev = copy.get("event") or {}
    main = str(fields.get("photoSubject") or "").strip()
    second = str(fields.get("secondSubject") or "").strip()
    subjects = [s for s in fields.get("subjects") or [] if isinstance(s, dict)]
    people: list[str] = []
    teams: list[str] = []

    def add(name: Any, kind: str = "") -> None:
        n = str(name or "").strip()
        if not n or len(n) > 40:
            return
        team = kind == "team" or (kind != "person" and _is_team(n, idx))
        bucket = teams if team else people
        if all(norm_event(n) != norm_event(x) for x in bucket):
            bucket.append(n)

    for s in subjects:
        add(s.get("name"), str(s.get("kind") or ""))
    add(ev.get("person"), "person")
    add(ev.get("team"), "team")
    add(ev.get("destination_team"), "team")
    for m in ev.get("more_events") or []:
        if isinstance(m, dict):
            add(m.get("person"), "person")
            add(m.get("team"), "team")
    for n in ev.get("background_names") or []:
        add(n)
    for n in ev.get("other_teams") or []:
        add(n, "team")
    kind = str(fields.get("eventKind") or copy.get("kind") or "")
    if kind != "GAME_UPDATE":
        if not main:
            main = (people or teams or [""])[0]
        if not second or norm_event(second) == norm_event(main):
            pool = ([t for t in teams if norm_event(t) != norm_event(main)]
                    if main in people else [p for p in people if norm_event(p) != norm_event(main)])
            pool += [x for x in people + teams if norm_event(x) != norm_event(main)]
            second = pool[0] if pool else ""
    used = {norm_event(main), norm_event(second)}
    background = [p for p in people if norm_event(p) not in used][:6]
    return {"photoSubject": main, "secondSubject": second, "photoPeople": background}


# ── the same story in other words (news/samestory.py) ─────────────────────────
RECENT_DOC = "newsrecent"
RECENT_HOURS = 48
RECENT_MAX = 400
LIVE_COLUMNS = ("unsorted", "scheduled", "posted", "held", "skipped")


def _person_id(name: Any) -> str:
    flat = re.sub(r"[^0-9a-z\u00c0-\u024f\u0370-\u03ff\u0400-\u04ff\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]", "",
                  norm_event(name or ""))
    return "p:" + flat if len(flat) >= 2 else ""


def names_of(subjects: list | None, *, team: str = "", region: str = "", focus: dict | None = None,
             idx: Any = None) -> list[str]:
    """What a story is about, one spelling each: a club id per team, a person id per person, the region."""
    out: list[str] = []
    rows = [s for s in subjects or [] if isinstance(s, dict) and s.get("name")]
    f = focus if isinstance(focus, dict) else {}
    for name in [s["name"] for s in rows if s.get("kind") == "person"] + [f.get("person")] + list(f.get("people") or []):
        if name:
            out.append(_person_id(name))
    for name in [s["name"] for s in rows if s.get("kind") != "person"] + [team, f.get("team")]:
        if name and str(name).strip():
            out.append(_club_id(str(name), idx))
    for r in (region, f.get("region")):
        if r:
            out.append("reg:" + str(r).lower())
    return list(dict.fromkeys(n for n in out if n and len(n) > 3))


def _one_region(text: str) -> str:
    found = [name for name, rx in _REGIONS if rx.search(text or "")]
    return found[0] if len(found) == 1 else ""


def card_entry(doc: dict, *, names: list[str], org: str = "") -> dict:
    """kind and org (the team a roster card is about, as written) let a later post of that team's moves find the
    card without reading it (desk/tick.py _roster_card)."""
    caption = str(doc.get("caption") or "")
    text = re.sub(r"^\s*(?:NEW|LEAK|SOURCES)\s*🚨\s*:\s*", "", caption).strip()
    return {"id": int(doc["id"]), "title": str(doc.get("title") or doc.get("headline") or "")[:140],
            "text": text.split("\n\n")[0][:240], "names": names, "at": doc.get("createdAt") or "",
            "post": doc.get("sourcePostedAt") or "", "src": splits.parent_key(str(doc.get("itemKey") or "")),
            "kind": str(doc.get("eventKind") or ""), "org": org or ""}


def org_of(verdict: dict | None, item: dict | None = None) -> str:
    """The team a story is about, as written: the item's focus team, else the verdict's team."""
    f = (item or {}).get("focus")
    if isinstance(f, dict) and f.get("team"):
        return str(f["team"])
    return next((str(s.get("name")) for s in (verdict or {}).get("subjects") or []
                 if isinstance(s, dict) and s.get("kind") == "team" and s.get("name")), "")


def same_org(a: str, b: str, idx: Any = None) -> bool:
    """One club, whatever the spelling ("Fire Flux", "Fire Flux Esports")."""
    if not str(a or "").strip() or not str(b or "").strip():
        return False
    return _club_id(a, idx) == _club_id(b, idx) or same_club(a, b)


def _fresh(entries: list[dict], now: datetime) -> list[dict]:
    cutoff = iso(now - timedelta(hours=RECENT_HOURS))
    keep = [e for e in entries if isinstance(e, dict) and str(e.get("at") or "") >= cutoff]
    return sorted(keep, key=lambda e: str(e.get("at") or ""))[-RECENT_MAX:]


def remember_card(desk: Desk, doc: dict, *, names: list[str], now: datetime, idx: Any = None, org: str = "") -> None:
    """Add a news card the desk just made to the last 48 hours' list (one cache doc), or update its entry. The
    first card after a deploy builds the list from the drafts first, so the cards made before it are in it too."""
    entry = card_entry(doc, names=names, org=org)
    if desk.store.get(CACHE, RECENT_DOC) is None:
        recent_cards(desk, now, idx)

    def fn(cur: dict | None) -> dict:
        entries = [e for e in (cur or {}).get("cards") or [] if int(e.get("id") or 0) != entry["id"]]
        return {"cards": _fresh(entries + [entry], now), "at": iso(now)}

    desk.store.mutate(CACHE, RECENT_DOC, fn)


def recent_cards(desk: Desk, now: datetime, idx: Any = None) -> list[dict]:
    """The news cards of the last 48 hours. The first call after a deploy builds the list from the drafts."""
    doc = desk.store.get(CACHE, RECENT_DOC)
    if doc is not None:
        return _fresh(list(doc.get("cards") or []), now)
    entries = []
    since = iso(now - timedelta(hours=RECENT_HOURS))
    for d in desk.store.query(DRAFTS, [("createdAt", ">=", since)]):
        if (desk_lane(d) != LANE or d.get("via") == "lead" or d.get("lane") == "lead"
                or d.get("column") not in LIVE_COLUMNS or not d.get("id")):
            continue
        text = " ".join(str(d.get(k) or "") for k in ("title", "headline", "caption"))
        entries.append(card_entry(d, names=names_of(d.get("subjects"), region=_one_region(text), idx=idx)))
    entries = _fresh(entries, now)
    desk.store.set(CACHE, RECENT_DOC, {"cards": entries, "at": iso(now)})
    return entries


def candidates(entries: list[dict], names: list[str], *, limit: int = 25, item_key: str = "") -> list[dict]:
    """The recent cards that share a person, a team or a region with a story, newest first. A story about no one
    in particular is compared with the cards about no person or team (a round-up meets the region cards; a region
    card never meets a round-up, so a round-up made first never swallows the cards per region). The other cards
    of the same post are left out: a post split into one card per story never folds one of them into another."""
    src = splits.parent_key(item_key)
    if src:
        entries = [e for e in entries if e.get("src") != src]
    want = set(names)
    if want:
        hits = [e for e in entries if want & set(e.get("names") or [])]
    else:                   # a round-up ("the brackets are set in every region") meets the region cards too
        hits = [e for e in entries if all(str(n).startswith("reg:") for n in e.get("names") or [])]
    return sorted(hits, key=lambda e: str(e.get("at") or ""), reverse=True)[:limit]
