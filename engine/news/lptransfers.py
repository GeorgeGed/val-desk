"""Liquipedia's VALORANT transfer portal (liquipedia.net/valorant/Portal:Transfers). OWNER: sources lane.

One MediaWiki action=parse request (api.php needs no key) returns the portal's last ~30 moves as HTML rows:
date, player(s) with nationality, old team and role, new team and role, and the post that announced it.
Liquipedia refuses Cloud Run, so the request only ever goes through the relay (ROUND2 contract 4), with the
relay's Liquipedia User-Agent. The tick asks at most every 30 minutes; this module also keeps Liquipedia's
API terms by itself: never two parse requests within MIN_GAP_S, and after a 429 or 403 it rests PAUSE_MIN
minutes (cursor "lptransfers:pause_until").

Each player on a row becomes one item (a row naming two players is two moves), worded the way n8n's VAL 10
worded them ("pho has joined Rex Regum Qeon as assistant coach on 13 December 2026."), with the post it
cites. Only moves that touch the desk are kept: a rostered team on either side, or a player the roster
knows; Game Changers teams and streamer or creator roles are left out. Every row on the page also goes back to
the tick as result["roster"] (news/rostermoves.py), which moves the roster rows it names (19 Dec 2026: Sharks
was still XLG's a day after the desk read his exit). Rostered means any roster_teams tier:
since 14 Dec 2026 the 2027 Kickoff qualifiers and contenders count too, on purpose (their moves are VCT news);
only results.covered asks for a partner (news/roster.is_partner). When the cited post is a tweet,
the item's time is the tweet's own (its id carries it) and echo_of names it, so a move the desk already read
on X is not read twice. Tier "official": the portal lists announced moves, each with its reference.
"""
from __future__ import annotations

import hashlib
import html
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from . import relay, rostermoves, web
from ._util import iso, scrub
from .lpphotos import flag_of
from .types import CollectResult, RawItem, SourceRec, SourceStat
from .x import source_kind, source_on

API = ("https://liquipedia.net/valorant/api.php?action=parse&page=Portal:Transfers&format=json&prop=text"
       "&formatversion=2")
PORTAL = "https://liquipedia.net/valorant/Portal:Transfers"
MIN_GAP_S = 30.0
PAUSE_MIN = 30
MAX_AGE_DAYS = 3
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
TWITTER_EPOCH_MS = 1288834974657
SKIP_ROLES = re.compile(r"streamer|content|creator|caster|host|translator|ambassador|influencer|photographer", re.I)
GC_TEAM = re.compile(r"\bGC\b|game\s*changers", re.I)

_clock = time.monotonic
_last = {"at": float("-inf")}

_ROW = re.compile(r'<div class="divRow ([^"]*)">')
_DATE = re.compile(r'divCell Date">\s*(\d{4}-\d{2}-\d{2})\s*<')
_NAME_CELL = re.compile(r'divCell Name">(.*?)<div class="divCell Team OldTeam', re.S)
_PLAYER = re.compile(r'<div class="block-player"[^>]*>(.*?)</span></div>', re.S)
_FLAG = re.compile(r'<span class="flag"><img alt="([^"]*)"')
_NAME = re.compile(r'<span class="name"[^>]*>(.*)$', re.S)
_PAGE = re.compile(r'<a href="/valorant/(?!index\.php)[^"]*" title="([^"]+)"')     # a red link (no page) has none
_OLD = re.compile(r'divCell Team OldTeam">(.*?)<div class="divCell Icon', re.S)
_NEW = re.compile(r'divCell Team NewTeam">(.*?)<div class="divCell Ref', re.S)
_TEAM = re.compile(r'data-highlighting-class="([^"]+)"')
_ROLE = re.compile(r'font-size:85%">\(([^)]+)\)<')
_REF = re.compile(r'class="external text" href="([^"]+)"')
_X_REF = re.compile(r"^https?://(?:www\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/status/(\d{5,25})")


def _text(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def norm(s: Any) -> str:
    return " ".join(str(s or "").lower().split())


def _side(cell: str) -> tuple[str, str]:
    t = _TEAM.search(cell or "")
    r = _ROLE.search(cell or "")
    return (html.unescape(t.group(1)).strip() if t else "", r.group(1).strip() if r else "")


def parse_rows(page_html: str) -> list[dict[str, Any]]:
    """Every portal row: date, players [{name, country, page}], from/to team and role, refs."""
    rows: list[dict[str, Any]] = []
    starts = [m.start() for m in _ROW.finditer(page_html or "")] + [len(page_html or "")]
    for a, b in zip(starts, starts[1:]):
        chunk = page_html[a:b]
        d = _DATE.search(chunk)
        if not d:
            continue
        cell = _NAME_CELL.search(chunk)
        players = []
        for p in _PLAYER.findall(cell.group(1) if cell else ""):
            f = _FLAG.search(p)
            n = _NAME.search(p)
            name = _text(n.group(1)) if n else ""
            page = _PAGE.search(n.group(1)) if n else None
            if name:
                players.append({"name": name, "country": f.group(1) if f else "",
                                "page": html.unescape(page.group(1)) if page else ""})
        old = _OLD.search(chunk)
        new = _NEW.search(chunk)
        from_team, from_role = _side(old.group(1) if old else "")
        to_team, to_role = _side(new.group(1) if new else "")
        refs = [html.unescape(u) for u in _REF.findall(chunk)]
        rows.append({"date": d.group(1), "players": players, "from": from_team, "from_role": from_role,
                     "to": to_team, "to_role": to_role, "refs": refs})
    return rows


def transfer_kind(from_team: str, to_team: str, roles: list[str], new_role: str | None = None) -> str | None:
    """n8n's transferKind (valbot-n8n/code/liquipedia.js). Given new_role (the new side's own role), a same-team
    row takes its direction from it: "Team Liquid (Inactive) -> Team Liquid" is a player back from inactive, not
    one moved there (19 Dec 2026: nAts's return on 16 Dec read "moved to Team Liquid's inactive roster")."""
    f, t = norm(from_team), norm(to_team)
    rs = [norm(r) for r in roles if r]
    coach = any(re.search(r"coach|manager|analyst", r) for r in rs)
    inactive = any("inactive" in r for r in rs)
    loan = any("loan" in r for r in rs)
    if f and t and f == t:
        if inactive and new_role is not None and "inactive" not in norm(new_role):
            return "ACTIVE"
        return "INACTIVE" if inactive else "COACH_CHANGE" if coach else "BENCH"
    if not f and t:
        return "COACH_CHANGE" if coach else "SIGNING"
    if f and not t:
        return "COACH_CHANGE" if coach else "DEPARTURE"
    if f and t:
        return "SIGNING" if loan else "COACH_CHANGE" if coach else "SIGNING"
    return None


def _poss(name: str) -> str:
    return f"{name}'" if re.search(r"s$", name, re.I) else f"{name}'s"


def transfer_action(person: str, from_team: str, to_team: str, roles: list[str], kind: str) -> str:
    """n8n's transferAction: what happened, in the words a reader would use."""
    loan = any(re.search(r"loan", r, re.I) for r in roles)
    staff = next((re.sub(r"\binactive\b", "", r, flags=re.I).strip() for r in roles
                  if re.search(r"coach|manager|analyst", r, re.I)), "")
    same = from_team and to_team and norm(from_team) == norm(to_team)
    if kind == "INACTIVE" and same:
        return (f"{person} has moved to an inactive role as {_poss(to_team)} {staff.lower()}" if staff
                else f"{person} has been moved to {_poss(to_team)} inactive roster")
    if kind == "ACTIVE" and same:
        return f"{person} is back on {_poss(to_team)} active roster" + (f" as {staff.lower()}" if staff else "")
    if kind == "BENCH" and same:
        return f"{person} has been benched by {to_team}"
    if kind == "COACH_CHANGE" and same:
        return f"{person} is now {_poss(to_team)} {(staff or 'coach').lower()}"
    if not from_team and to_team:
        return f"{person} has joined {to_team}{' on loan' if loan else ''}{' as ' + staff.lower() if staff else ''}"
    if from_team and not to_team:
        return f"{person} has left {from_team}{', where they were ' + staff.lower() + ',' if staff else ''}"
    if from_team and to_team:
        return (f"{person} has moved from {from_team} to {to_team}{' on loan' if loan else ''}"
                f"{' as ' + staff.lower() if staff else ''}")
    return f"{person} has a roster change at {to_team or from_team}"


def date_words(d: str) -> str:
    y, m, day = (int(x) for x in d.split("-"))
    return f"{day} {MONTHS[m - 1]} {y}"


def tweet_time(tweet_id: str) -> datetime | None:
    try:
        ms = (int(tweet_id) >> 22) + TWITTER_EPOCH_MS
    except (TypeError, ValueError):
        return None
    return datetime.fromtimestamp(ms / 1000, timezone.utc)


def team_names(teams: list[dict]) -> set[str]:
    out: set[str] = set()
    for t in teams or []:
        for n in [t.get("name"), t.get("code"), *(t.get("aliases") or [])]:
            if n:
                out.add(norm(n))
    return out


def moves(rows: list[dict[str, Any]], *, teams: list[dict], people: list[dict], now: datetime,
          max_age_days: int = MAX_AGE_DAYS) -> list[dict[str, Any]]:
    """One move per player on a row that touches the desk (n8n's touchesUs), newest first."""
    names = team_names(teams)
    known = {norm(p.get("handle")) for p in people or [] if p.get("handle")}
    oldest = (now - timedelta(days=max_age_days)).strftime("%Y-%m-%d")
    out = []
    for r in rows:
        if r["date"] < oldest or r["date"] > now.strftime("%Y-%m-%d"):
            continue
        if GC_TEAM.search(r["from"]) or GC_TEAM.search(r["to"]):
            continue
        # The role a move is worded with is the new one ("moved from Bitfix Zero to FULL SENSE as analyst"),
        # or the old one when the person leaves.
        roles = [x for x in ((r["to_role"], r["from_role"]) if r["to"] else (r["from_role"], r["to_role"])) if x]
        if any(SKIP_ROLES.search(x) for x in roles):
            continue
        kind = transfer_kind(r["from"], r["to"], roles, new_role=r["to_role"])
        if not kind:
            continue
        team_hit = norm(r["from"]) in names or norm(r["to"]) in names
        for i, p in enumerate(r["players"]):
            if not team_hit and norm(p["name"]) not in known:
                continue
            ref = r["refs"][min(i, len(r["refs"]) - 1)] if r["refs"] else ""
            out.append({**r, "person": p["name"], "country": p["country"], "kind": kind, "roles": roles,
                        "ref": ref, "action": transfer_action(p["name"], r["from"], r["to"], roles, kind)})
    return out


def to_item(mv: dict[str, Any], src: SourceRec, now: datetime) -> RawItem:
    ref = mv.get("ref") or ""
    x = _X_REF.match(ref)
    when = tweet_time(x.group(2)) if x else None
    if when is None or when.strftime("%Y-%m-%d") != mv["date"]:
        when = min(now, datetime.strptime(mv["date"], "%Y-%m-%d").replace(hour=12, tzinfo=timezone.utc))
    flag = flag_of(mv.get("country") or "")
    person = mv["person"] + (f" {flag}" if flag else "")
    action = mv["action"].replace(mv["person"], person, 1)
    text = f"{action} on {date_words(mv['date'])}."
    if ref:
        text += f"\nAnnounced: {ref}"
    ident = "|".join([mv["date"], norm(mv["person"]), norm(mv["from"]), norm(mv["to"]), norm(" ".join(mv["roles"]))])
    return {
        "key": "lptransfers:" + hashlib.sha1(ident.encode("utf-8")).hexdigest()[:20], "lane": "lptransfers",
        "source_key": src.get("key") or src.get("id"), "author": x.group(1) if x else "Liquipedia",
        "url": ref or PORTAL, "text": text, "title": "", "quoted": None, "media": [], "posted_at": iso(when),
        "is_reply": False, "is_retweet": False, "lang": "en", "echo_of": [f"x:{x.group(2)}"] if x else [],
    }


def collect_lptransfers(sources: list[SourceRec], *, now: datetime, cursors: dict[str, str], teams: list[dict],
                        people: list[dict], timeout: float = 25.0) -> CollectResult:
    srcs = [s for s in sources or [] if source_kind(s) == "lptransfers" and source_on(s)]
    result: CollectResult = {"items": [], "stats": [], "spend": [], "errors": [], "cursors": dict(cursors or {})}
    if not srcs:
        return result
    src = srcs[0]
    key = src.get("key") or src.get("id") or "lptransfers:portal"
    at = iso(now)
    stat: SourceStat = {"key": key, "ok": False, "at": at, "error": None, "items": 0}
    result["stats"].append(stat)
    paused = str((cursors or {}).get("lptransfers:pause_until") or "")
    if paused and paused > at:
        stat["error"] = f"resting until {paused[11:16]} UTC after Liquipedia refused the desk"
        return result
    if _clock() - _last["at"] < MIN_GAP_S:
        stat["error"] = "asked less than 30 s ago (Liquipedia's API terms)"
        return result
    try:
        _last["at"] = _clock()
        r = web.get(src.get("url") or API, timeout=timeout, relay_only=True,
                    headers={"Accept": "application/json"})
        if r.status_code in (403, 429):
            result["cursors"]["lptransfers:pause_until"] = iso(now + timedelta(minutes=PAUSE_MIN))
            who = relay.relay_error(r)              # the relay's own refusal, or Liquipedia's answer passed on
            raise ValueError(f"HTTP {r.status_code} from " + (f"the relay ({who})" if who else "Liquipedia")
                             + f"; resting {PAUSE_MIN} min")
        if r.status_code != 200:
            raise ValueError(f"HTTP {r.status_code}")
        body = r.json()
        page = (body.get("parse") or {}).get("text") if isinstance(body, dict) else None
        if isinstance(page, dict):
            page = page.get("*")
        if not page:
            raise ValueError("no page text in the answer")
        rows = parse_rows(str(page))
        if not rows:
            raise ValueError("no transfer rows on the portal (the layout may have changed)")
    except (requests.RequestException, ValueError, web.NoRelay) as e:
        stat["error"] = scrub(f"{type(e).__name__}: {e}")
        result["errors"].append({"source": key, "error": stat["error"]})
        return result
    items = [to_item(mv, src, now) for mv in moves(rows, teams=teams, people=people, now=now)]
    stat.update(ok=True, items=len(items))
    result["items"] = items
    # Every row on the page, whatever its age or its news fate (a move already read on X is still a move): the
    # tick stores them and moves the roster rows they name in this sweep (news/rostermoves.py).
    result["roster"] = rostermoves.from_page(rows, teams=teams, people=people)
    return result
