"""vlr.gg, read politely: the match lists and one match page at a time. OWNER: results lane.

What the lane reads:
  /matches/results   finished series, newest first (about two days of them)
  /matches           live and upcoming series
  /<id>/<slug>       one series: event, stage, start, best-of, series score, each map's score, and every
                     player's Rating 2.0 per map and for the series ("All Maps")

vlr.gg prints list times in GMT for a client without a cookie (checked 13 Dec 2026 against the page's own
"Completed 7h 30m" clocks). The match page's data-utc-ts is NOT UTC whatever its name says: it is US
Eastern, so "2026-12-12 22:20:00" is the 3:20 AM GMT semifinal. Both are converted here and nowhere else.

A map is over when one side has 13 or more and leads by 2: Valorant's own rule, so a live map is never
announced because a class name moved. A series is over when the header says "final" or a side has won
more than half its best-of.

Every request carries the desk's User-Agent, goes out at least GAP_S after the last one and counts
against a per-tick budget, so a busy tick never hammers the site.
"""
from __future__ import annotations

import html as _html
import os
import re
import time
from datetime import datetime, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo

import requests

BASE = "https://www.vlr.gg"
UA = "PolymarketVAL-desk/1.0 (news desk; contact via x.com/PolymarketVAL)"
GAP_S = 2.0
TIMEOUT_S = 20.0
PAGE_TZ = ZoneInfo("America/New_York")

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")
_DAY_SPLIT = '<div class="wf-label mod-large">'
_ROW = re.compile(r'<a href="/(\d+)/([^"]+)" class="wf-module-item match-item([^"]*)">(.*?)</a>', re.S)
_TEAM_SPLIT = re.compile(r'<div class="match-item-vs-team(?: [^"]*)?">')
_GAME_SPLIT = re.compile(r'<div class="vm-stats-game[ "]')
_MATCH_URL = re.compile(r"^https?://(?:www\.)?vlr\.gg/(\d+)/([\w-]+)")
_DAY_WORDS = re.compile(r"\s+(?:Today|Yesterday|Tomorrow)$")


class VlrError(Exception):
    pass


def text(s: Any) -> str:
    return _WS.sub(" ", _html.unescape(_TAG.sub(" ", str(s or "")))).strip()


def _int(s: Any) -> int | None:
    t = text(s)
    return int(t) if re.fullmatch(r"\d{1,3}", t) else None


def _num(s: Any) -> float | None:
    t = text(s)
    try:
        return float(t) if re.fullmatch(r"-?\d+(?:\.\d+)?", t) else None
    except ValueError:
        return None


def match_url(match_id: str, slug: str = "") -> str:
    return f"{BASE}/{match_id}/{slug}" if slug else f"{BASE}/{match_id}"


def match_id_of(url: str) -> str | None:
    m = _MATCH_URL.match(str(url or "").strip())
    return m.group(1) if m else None


def flag_emoji(code: Any) -> str:
    """vlr.gg's two-letter country class ("mod-us") as an emoji flag; "" for un, eu-style and unknown codes."""
    c = str(code or "").strip().lower()
    c = {"uk": "gb", "en": "gb"}.get(c, c)
    if not re.fullmatch(r"[a-z]{2}", c) or c in {"un", "xx", "eu"}:
        return ""
    return "".join(chr(0x1F1E6 + ord(ch) - ord("a")) for ch in c)


def map_over(a: int | None, b: int | None) -> bool:
    if a is None or b is None:
        return False
    return max(a, b) >= 13 and abs(a - b) >= 2


# ── fetching ──────────────────────────────────────────────────────────────────
def offline() -> bool:
    """True inside a pytest test unless DESK_LIVE_HTTP=1: no test reaches vlr.gg or Liquipedia by accident
    (the tick tests run every lane on a memory desk). Tests that want pages pass get= instead."""
    return bool(os.environ.get("PYTEST_CURRENT_TEST")) and os.environ.get("DESK_LIVE_HTTP") != "1"


class Fetcher:
    """GETs vlr.gg pages one at a time, GAP_S apart, under a call budget. Never raises for HTTP trouble:
    page() returns None and the reason lands in .errors."""

    def __init__(self, budget: int = 8, *, get: Callable[..., Any] | None = None,
                 sleep: Callable[[float], None] = time.sleep, gap_s: float = GAP_S, timeout: float = TIMEOUT_S) -> None:
        self.left = max(0, int(budget))
        self.calls = 0
        self.errors: list[dict] = []
        self.waiting: list[str] = []
        self._injected = get is not None
        self._get = get or requests.get
        self._sleep = sleep
        self.gap_s = gap_s
        self.timeout = timeout
        self._last = 0.0

    def page(self, path: str) -> str | None:
        if self.left <= 0:
            self.waiting.append(path)          # next tick: not an error
            return None
        if not self._injected and offline():
            return None
        url = path if path.startswith("http") else BASE + path
        wait = self.gap_s - (time.monotonic() - self._last)
        if self.calls and wait > 0:
            self._sleep(wait)
        self.left -= 1
        self.calls += 1
        try:
            r = self._get(url, headers={"User-Agent": UA, "Accept": "text/html"}, timeout=self.timeout)
            status = int(getattr(r, "status_code", 0) or 0)
            body = str(getattr(r, "text", "") or "")
        except requests.RequestException as exc:
            self.errors.append({"source": "vlr", "error": f"{path}: {type(exc).__name__}"})
            return None
        finally:
            self._last = time.monotonic()
        if status != 200 or "<html" not in body[:2000].lower():
            self.errors.append({"source": "vlr", "error": f"{path}: HTTP {status}"})
            return None
        return body


# ── the lists ─────────────────────────────────────────────────────────────────
def _list_start(day: str, clock: str) -> str | None:
    """'Sun, December 13, 2026' + '3:20 AM' (GMT) -> ISO UTC."""
    try:
        dt = datetime.strptime(f"{day} {clock}", "%a, %B %d, %Y %I:%M %p")
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _event_of(body: str) -> tuple[str, str]:
    i = body.find('class="match-item-event text-of"')
    if i < 0:
        return "", ""
    chunk = body[i:]
    stage = ""
    m = re.search(r'<div class="match-item-event-series text-of">(.*?)</div>', chunk, re.S)
    if m:
        stage = text(m.group(1))
        chunk = chunk[:m.start()] + chunk[m.end():]
    end = chunk.find('<div class="match-item-icon')
    event = text(chunk[chunk.find(">") + 1:end if end > 0 else len(chunk)])
    return event, stage


def parse_list(page: str) -> list[dict]:
    """Every series row on /matches or /matches/results, in page order."""
    out: list[dict] = []
    for part in str(page or "").split(_DAY_SPLIT)[1:]:
        day = _DAY_WORDS.sub("", text(part.split("</div>", 1)[0]))
        for m in _ROW.finditer(part):
            mid, slug, _cls, body = m.groups()
            teams = []
            for chunk in _TEAM_SPLIT.split(body)[1:3]:
                name = re.search(r'<div class="text-of">(.*?)</div>', chunk, re.S)
                flag = re.search(r'class="flag mod-(\w+)"', chunk)
                score = re.search(r'match-item-vs-team-score[^"]*">(.*?)</div>', chunk, re.S)
                teams.append({"name": text(name.group(1)) if name else "",
                              "cc": flag.group(1) if flag else "",
                              "score": _int(score.group(1)) if score else None})
            classes = re.findall(r'<div class="match-item-vs-team((?: [^"]*)?)">', body)[:2]
            for t, cls in zip(teams, classes):
                t["winner"] = "mod-winner" in cls
            status_m = re.search(r'<div class="ml-status">(.*?)</div>', body, re.S)
            status_raw = text(status_m.group(1)).lower() if status_m else ""
            if "live" in status_raw:
                status = "live"
            elif "complet" in status_raw:
                status = "completed"
            elif "upcoming" in status_raw:
                status = "upcoming"
            else:
                status = status_raw or "unknown"
            clock_m = re.search(r'<div class="match-item-time">(.*?)</div>', body, re.S)
            clock = text(clock_m.group(1)) if clock_m else ""
            event, stage = _event_of(body)
            out.append({"id": mid, "slug": slug, "url": match_url(mid, slug), "teams": teams, "status": status,
                        "event": event, "stage": stage, "day": day, "clock": clock,
                        "start": _list_start(day, clock) if clock and clock.upper() != "TBD" else None})
    return out


# ── one match page ────────────────────────────────────────────────────────────
def _page_start(page: str) -> str | None:
    m = re.search(r'data-utc-ts="(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})"', page)
    if not m:
        return None
    dt = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").replace(tzinfo=PAGE_TZ)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _players(block: str) -> list[dict]:
    rows = []
    for r in block.split('<div class="ovw-row">')[1:]:
        name = re.search(r'ovw-player-name[^>]*>(.*?)</div>', r, re.S)
        if not name:
            continue
        tag = re.search(r'ovw-player-tag[^>]*>(.*?)</div>', r, re.S)
        flag = re.search(r'<i class="flag mod-(\w+)"(?: title="([^"]*)")?', r)
        pid = re.search(r'href="/player/(\d+)/', r)
        cells: dict[str, float | None] = {}
        for col in ("rating2", "acs"):
            j = r.find(f'data-col="{col}"')
            if j < 0:
                continue
            seg = r[j:r.find("</div>", j)]
            both = re.search(r'side mod-both">\s*([^<]*?)\s*<', seg)
            cells[col] = _num(both.group(1) if both else seg[seg.find(">") + 1:])
        rows.append({"name": text(name.group(1)), "tag": text(tag.group(1)) if tag else "",
                     "cc": flag.group(1) if flag else "", "country": _html.unescape(flag.group(2) or "") if flag else "",
                     "vlrId": pid.group(1) if pid else "", "rating": cells.get("rating2"), "acs": cells.get("acs")})
    return rows


def parse_match(page: str, match_id: str = "", url: str = "") -> dict:
    """One series as the desk stores it. Raises VlrError when the page is not a match page."""
    page = str(page or "")
    i = page.find("match-header-vs")
    if i < 0:
        raise VlrError("not a vlr.gg match page")
    ev = re.search(r'<a href="/event/(\d+)/([^"/]+)[^"]*" class="match-header-event">(.*?)</a>', page, re.S)
    event = stage = event_id = ""
    if ev:
        event_id = ev.group(1)
        title = re.search(r'<div style="font-weight: 700;">(.*?)</div>', ev.group(3), re.S)
        series = re.search(r'<div class="match-header-event-series">(.*?)</div>', ev.group(3), re.S)
        event = text(title.group(1)) if title else ""
        stage = text(series.group(1)) if series else ""
    names = [text(m.group(1)) for m in
             re.finditer(r'<div class="match-header-link-name mod-[12]">\s*<div class="wf-title-med[^"]*">(.*?)</div>',
                         page, re.S)][:2]
    team_ids = re.findall(r'class="match-header-link wf-link-hover mod-[12]"\s+href="/team/(\d+)/', page)[:2]
    head = page[i:page.find('class="match-header-note"', i) if page.find('class="match-header-note"', i) > 0 else i + 4000]
    notes = [text(n) for n in re.findall(r'<div class="match-header-vs-note">(.*?)</div>', head, re.S)]
    status_note = (notes[0] if notes else "").lower()
    bo_m = re.search(r"\bBo(\d)\b", " ".join(notes), re.I)
    bo = int(bo_m.group(1)) if bo_m else 0
    sc = re.search(r'<div class="sp-hide">(.*?)</div>', head, re.S)
    series = None
    if sc:
        nums = re.findall(r"\d+", text(sc.group(1)))
        if len(nums) == 2:
            series = [int(nums[0]), int(nums[1])]
    nav = re.findall(r'vm-stats-gamesnav-item[^"]*"[^>]*data-game-id="([^"]+)"', page)
    blocks: dict[str, str] = {}
    for b in _GAME_SPLIT.split(page)[1:]:
        gid = re.search(r'data-game-id="([^"]+)"', b[:400])
        if gid and gid.group(1) not in blocks:
            blocks[gid.group(1)] = b
    order = [g for g in nav if g != "all" and g in blocks] or [g for g in blocks if g != "all"]
    maps = []
    tag_team: dict[str, int] = {}
    for n, gid in enumerate(order, start=1):
        b = blocks[gid]
        head_b = b.split('<div style="text-align: center; margin-top: 15px;">')[0]
        scores = [int(x) for x in re.findall(r'<div class="score[^"]*"[^>]*>\s*(\d+)', head_b)][:2]
        wins = ["mod-win" in c for c in re.findall(r'<div class="score([^"]*)"', head_b)][:2]
        mname = re.search(r'<div class="map-name">\s*<span[^>]*>\s*([^<]+?)\s*<', head_b, re.S)
        tnames = [text(x) for x in re.findall(r'<div class="team-name">(.*?)</div>', head_b, re.S)][:2]
        players = _players(b)
        for p in players:
            if p["tag"] and p["tag"] not in tag_team and len(tag_team) < 2:
                tag_team[p["tag"]] = len(tag_team)
        a, c = (scores + [None, None])[:2]
        over = map_over(a, c)
        winner = None
        if over:
            winner = 0 if a > c else 1
        maps.append({"n": n, "gameId": gid, "map": text(mname.group(1)) if mname else "", "scores": [a, c],
                     "teams": tnames, "over": over, "winner": winner, "markedWin": wins,
                     "rounds": (a or 0) + (c or 0), "players": players})
    final = status_note.startswith("final")
    live = status_note.startswith("live")
    need = bo // 2 + 1 if bo else 0
    won = [sum(1 for m in maps if m["winner"] == k) for k in (0, 1)]
    if bo > 1 and maps and (series is None or won[0] > series[0] or won[1] > series[1]):
        series = [max(won[0], (series or [0, 0])[0]), max(won[1], (series or [0, 0])[1])]   # the header lags the maps
    if series is None and maps:
        series = won
    over = final or (bool(need) and series is not None and max(series) >= need)
    if over and series is not None and series[0] != series[1]:
        swinner = 0 if series[0] > series[1] else 1
    else:
        swinner = None
    if final:
        for m in maps:
            if m["winner"] is None and m["scores"][0] is not None and m["scores"][1] is not None \
                    and m["scores"][0] != m["scores"][1]:
                m["winner"] = 0 if m["scores"][0] > m["scores"][1] else 1
                m["over"] = True
    for p_list in [m["players"] for m in maps] + [_players(blocks["all"]) if "all" in blocks else []]:
        for p in p_list:
            p["team"] = tag_team.get(p["tag"])
    overall = _players(blocks["all"]) if "all" in blocks else []
    for p in overall:
        p["team"] = tag_team.get(p["tag"])
    tags = [None, None]
    for tag, k in tag_team.items():
        tags[k] = tag
    teams = []
    for k in range(2):
        teams.append({"name": names[k] if k < len(names) else "", "vlrId": team_ids[k] if k < len(team_ids) else "",
                      "tag": tags[k] or ""})
    mid = match_id or (match_id_of(url) or "")
    return {"id": mid, "url": url or (match_url(mid) if mid else ""), "event": event, "eventId": event_id,
            "stage": stage, "start": _page_start(page), "bo": bo, "status": "final" if over else ("live" if live else
                                                                                                    status_note or "upcoming"),
            "series": series, "winner": swinner, "teams": teams, "maps": maps, "overall": overall}
