"""The Stats lane: the two best-rated players of each match day, as two 5:7 performer cards. OWNER: results lane.

The n8n desk's VAL 23 read stats accounts' graphics twice with a model and wrote copy from what both reads
agreed on. This lane works from the numbers themselves: every covered series the Results lane has read
(desk/results.py stores vlr.gg's Rating 2.0 per player per map), grouped into match days, so nothing has to be
read off a picture and no stats account has to post first.

A match day is a run of one event's series with less than DAY_GAP between one start and the next (a
Red Bull Home Ground evening runs from 18:00 to 03:00 GMT; the next starts 15 hours later). It is over when
every series in it is final, nothing of that event is live, nothing else of it starts within DAY_GAP of the
day's last series, and SETTLE has passed. Then, once, a draft:

    NEW 🚨: leaf 🇺🇸 is the highest-rated player of the semifinals at Red Bull Home Ground

    keiko 🇬🇧 is second even as Sentinels 🇺🇸 fell to G2 Esports 🇺🇸

with George's three beats (prompts/write-stats-copy.md, 25 Sep 2026): who leads and where, the next name with
the match behind it ("a close second" under 0.10), and the region line only when the top two share one
("NA on top 🇺🇸🇨🇦"). No number in the tweet: the cards carry them. A tie never has a leader. Every named
player carries a flag from the roster or from vlr.gg's own nationality; with neither the draft is held, never
guessed. No [@source] line: no account posted this, the desk worked it out from vlr.gg, which the sources list.

A day's rating is vlr.gg's Rating 2.0 per map weighted by the map's rounds, which is how a rating over several
maps is formed; a player needs at least MIN_ROUNDS that day.

The images are two performer cards (George, 24 Sep 2026: "two 5:7 images showcasing the top 2 performers
with a flickr image with their playername and then their rating"): STATS / LEAF / TOP RATING 1.58 and
STATS / KEIKO / SECOND BEST RATING 1.39, each on that player's own Riot photo. The leaderboard table is not
an acceptable output (30 Sep 2026); the optional chart card (statsCharts, off) is a separate draft for
George to judge, never a replacement.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from . import graphics
from .drafts import GENERIC_MARKET, market_title, mutate_draft, new_draft, new_ids, put_draft, source_entry
from .photojobs import lean_choice
from .results import (CLAIMS, RESULTS, STATE as RESULTS_STATE, _cid, _remember, _side, attach_photos, claim,
                      copy_problem, game_changers, person_subject, pick_for, player_flag, short_event, stage_part,
                      team_subject, trophy, two_photos, with_flag)
from .store import CURSORS
from .util import iso, parse_iso

LANE = "stats"
DAY_GAP = timedelta(hours=8)
SETTLE = timedelta(minutes=30)
LOOKBACK = timedelta(hours=24)
HISTORY = timedelta(days=4)
MIN_ROUNDS = 13
DRAFTS_PER_TICK = 2
CLOSE = 0.10
REGIONS = {
    "NA": ["🇺🇸", "🇨🇦"],
    "BR": ["🇧🇷"],
    "LATAM": ["🇦🇷", "🇨🇱", "🇲🇽", "🇨🇴", "🇵🇪", "🇺🇾"],
    "Pacific": ["🇰🇷", "🇯🇵", "🇸🇬", "🇹🇭", "🇵🇭", "🇮🇩", "🇮🇳", "🇦🇺", "🇳🇿", "🇲🇾", "🇻🇳"],
    "China": ["🇨🇳", "🇭🇰", "🇹🇼"],
    "EMEA": ["🇬🇧", "🇫🇷", "🇩🇪", "🇪🇸", "🇮🇹", "🇹🇷", "🇷🇺", "🇵🇱", "🇸🇪", "🇩🇰", "🇳🇴", "🇫🇮", "🇳🇱", "🇧🇪",
             "🇵🇹", "🇺🇦", "🇨🇿", "🇸🇰", "🇷🇴", "🇭🇺", "🇬🇷", "🇮🇱", "🇪🇬", "🇲🇦", "🇸🇦", "🇦🇪", "🇱🇻", "🇱🇹",
             "🇪🇪", "🇨🇭", "🇦🇹", "🇮🇪", "🇷🇸", "🇭🇷", "🇧🇬", "🇸🇮"],
}


def region_of(flag: str) -> str | None:
    for name, flags in REGIONS.items():
        if flag in flags:
            return name
    return None


def region_line(flags: list[str]) -> str:
    """stats-cards.js regionAngle: only when both of the top two are from one region."""
    if len(flags) < 2 or not all(flags[:2]):
        return ""
    r = [region_of(f) for f in flags[:2]]
    if not r[0] or r[0] != r[1]:
        return ""
    uniq = "".join(dict.fromkeys(flags[:2]))
    return f"{r[0]} on top {uniq}"


# ── match days ────────────────────────────────────────────────────────────────
def sessions(matches: list[dict]) -> list[list[dict]]:
    """One event's series, oldest first, cut wherever DAY_GAP passes between one start and the next."""
    rows = sorted([m for m in matches if parse_iso(m.get("start"))], key=lambda m: m["start"])
    out: list[list[dict]] = []
    for m in rows:
        if out and parse_iso(m["start"]) - parse_iso(out[-1][-1]["start"]) < DAY_GAP:
            out[-1].append(m)
        else:
            out.append([m])
    return out


PLAYOFF = re.compile(r"final|semi|quarter|round|upper|lower|elimination|decider|bracket|playoff", re.I)


def day_label(day: list[dict], earlier: list[list[dict]]) -> str:
    parts = [stage_part(m.get("stage") or "") for m in day]
    parts = [p for p in parts if p]
    uniq = list(dict.fromkeys(parts))
    if not uniq:
        return "the day"
    if len(uniq) == 1:
        one = uniq[0]
        m = re.fullmatch(r"(Day|Week)\s*(\d+)", one, re.I)
        if m:
            label = f"{m.group(1).lower()} {m.group(2)}"
            same = sum(1 for s in earlier if [stage_part(x.get("stage") or "") for x in s][:1] == [one])
            return f"{label} day {same + 1}" if m.group(1).lower() == "week" and same else label
        return "the " + one.lower()
    if len(uniq) == 2:
        return f"the {uniq[0].lower()} and {uniq[1].lower()}"
    if all(PLAYOFF.search(p) for p in uniq):
        return "the playoffs"
    return "the day"


def _series_lines(doc: dict) -> list[tuple[dict, int, int]]:
    """(player, rounds, maps) for one series: vlr.gg's own series rating ("All Maps") with the rounds that
    player played, so a one-series day shows exactly the number on vlr.gg. Per map when a page has no
    All Maps table."""
    maps = [m for m in doc.get("maps") or [] if int(m.get("rounds") or 0) > 0 and m.get("winner") is not None]
    played: dict[tuple[str, int], list[int]] = {}
    for m in maps:
        for p in m.get("players") or []:
            if p.get("name") and p.get("team") is not None:
                played.setdefault((p["name"].lower(), p["team"]), []).append(int(m["rounds"]))
    overall = [p for p in doc.get("overall") or [] if p.get("rating") is not None and p.get("team") is not None
               and p.get("name")]
    if overall:
        return [(p, sum(played.get((p["name"].lower(), p["team"]), [])), len(played.get((p["name"].lower(), p["team"]), [])))
                for p in overall]
    out = []
    for m in maps:
        for p in m.get("players") or []:
            if p.get("rating") is not None and p.get("team") is not None and p.get("name"):
                out.append((p, int(m["rounds"]), 1))
    return out


def leaderboard(day: list[dict]) -> list[dict]:
    """Every player of the day: each series' Rating 2.0 weighted by the rounds played in it."""
    acc: dict[tuple[str, str], dict] = {}
    for doc in day:
        for p, rounds, maps in _series_lines(doc):
            if rounds <= 0:
                continue
            team = (doc.get("teams") or [{}, {}])[p["team"]] or {}
            key = (p["name"].lower(), str(team.get("name") or "").lower())
            row = acc.setdefault(key, {"name": p["name"], "cc": p.get("cc") or "", "team": str(team.get("name") or ""),
                                       "teamCc": team.get("cc") or "", "sum": 0.0, "rounds": 0, "maps": 0,
                                       "acs": 0.0, "matches": []})
            row["sum"] += float(p["rating"]) * rounds
            row["acs"] += float(p.get("acs") or 0) * rounds
            row["rounds"] += rounds
            row["maps"] += maps
            if doc["id"] not in row["matches"]:
                row["matches"].append(doc["id"])
    out = []
    for row in acc.values():
        if row["rounds"] < MIN_ROUNDS:
            continue
        row["rating"] = round(row["sum"] / row["rounds"], 2)
        row["acsAvg"] = round(row["acs"] / row["rounds"], 1)
        out.append(row)
    out.sort(key=lambda r: (-r["rating"], -r["acsAvg"], r["name"].lower()))
    return out


def _team_result(day: list[dict], team_name: str, idx: Any) -> dict | None:
    """The series this player's team played that day: a win first (the best margin), else the loss."""
    best = None
    for doc in day:
        names = [str((t or {}).get("name") or "") for t in doc.get("teams") or []]
        if team_name not in names or doc.get("winner") is None:
            continue
        k = names.index(team_name)
        me, them = _side(doc, k, idx), _side(doc, 1 - k, idx)
        s = doc.get("series") or [0, 0]
        row = {"won": doc["winner"] == k, "me": me, "them": them, "score": f"{s[k]}-{s[1 - k]}",
               "margin": s[k] - s[1 - k]}
        if best is None or (row["won"], row["margin"]) > (best["won"], best["margin"]):
            best = row
    return best


def stats_copy(day: list[dict], board: list[dict], label: str, idx: Any) -> tuple[str, list[str], str]:
    """(tweet, flags of the named players, hold reason)."""
    event = short_event(day[0].get("event") or "")
    top = board[0]
    tied = [r for r in board if r["rating"] == top["rating"]][:4]
    named = tied if len(tied) > 1 else board[:2]
    flags = []
    for r in named:
        f, _ = player_flag(r["name"], r["cc"], idx, r.get("team") or "")
        flags.append(f)
    missing = [r["name"] for r, f in zip(named, flags) if not f]
    hold = f"held: no flag for {', '.join(missing)} in the roster or on vlr.gg" if missing else ""
    where = f"{label} at {event}{trophy(day[0].get('event') or '')}"
    lines = []
    if len(tied) > 1:
        who = [with_flag(r["name"], f) for r, f in zip(tied, flags)]
        joined = ", ".join(who[:-1]) + " and " + who[-1]
        lines.append(f"NEW 🚨: {joined} share the top rating of {where}")
        teams = {r["team"] for r in tied}
        if len(teams) == 1:
            res = _team_result(day, tied[0]["team"], idx)
            if res and res["won"] and res["me"]["flag"] and res["them"]["flag"]:
                lines.append(f"{with_flag(res['me']['name'], res['me']['flag'])} took down "
                             f"{with_flag(res['them']['name'], res['them']['flag'])}")
    else:
        lines.append(f"NEW 🚨: {with_flag(top['name'], flags[0])} is the highest-rated player of {where}")
        if len(board) > 1:
            second = board[1]
            place = "a close second" if round(top["rating"] - second["rating"], 2) < CLOSE else "second"
            res = _team_result(day, second["team"], idx)
            line = f"{with_flag(second['name'], flags[1])} is {place}"
            if res and res["me"]["flag"] and res["them"]["flag"]:
                me = with_flag(res["me"]["name"], res["me"]["flag"])
                them = with_flag(res["them"]["name"], res["them"]["flag"])
                line += f" after {me} took down {them}" if res["won"] else f" even as {me} fell to {them}"
            lines.append(line)
    angle = region_line(flags[:2]) if len(tied) < 3 else ""
    if angle:
        lines.append(angle)
    return "\n\n".join(lines), flags, hold or left_out(board, named)


def left_out(board: list[dict], named: list[dict]) -> str:
    """A player level with the last one named would be dropped (George, 30 Sep: the post that left out Derke)."""
    last = named[-1]["rating"]
    kept = [r["name"] for r in named if r["rating"] == last]
    left = [r["name"] for r in board if r["rating"] == last and r["name"] not in kept]
    if not left:
        return ""
    return f"held: {' and '.join(left)} tied with {' and '.join(kept)} on {last:.2f} but the copy names only " \
           f"{' and '.join(kept)}"


def performer_cards(board: list[dict]) -> tuple[dict, dict | None]:
    top = board[0]
    tied = len(board) > 1 and board[1]["rating"] == top["rating"]
    first = {"kicker": "STATS", "subject": top["name"].upper()[:18],
             "verdict": f"{'JOINT TOP' if tied else 'TOP'} RATING {top['rating']:.2f}"}
    second = None
    if len(board) > 1:
        r = board[1]
        second = {"kicker": "STATS", "subject": r["name"].upper()[:18],
                  "verdict": f"{'JOINT TOP' if tied else 'SECOND BEST'} RATING {r['rating']:.2f}"}
    return first, second


def own_photo(c: dict | None) -> bool:
    """A photo of the player themself: a performer card is never drawn on the arena, a team shot or a teammate or
    coach standing in for them (news.photos marks a stand-in's choice "crew"; George, 30 Sep)."""
    return bool(c) and str(c.get("src") or "flickr") == "flickr" and c.get("card_type") not in ("stage", "group") \
        and not c.get("crew")


def performer_photos(t: Any, first: tuple[list[dict], str], second: tuple[list[dict], str], item_key: str) -> dict:
    """Slot 1 is the leader's own photo, slot 2 the runner-up's. Neither falls back to the arena or to the
    other player: a slot with no photo of its player stays empty and the draft is held (George, 30 Sep:
    a stats post is a photo card with the player's name and number on it, or it is held until it can be)."""
    c1, rest1, notes1 = pick_for(t, first[0], first[1], item_key + ":1")
    c2, rest2, notes2 = pick_for(t, second[0], second[1], item_key + ":2")
    own1 = [c for c in [c1] + rest1 if own_photo(c)]
    p1 = own1[0] if own1 else None
    own2 = [c for c in [c2] + rest2 if own_photo(c) and _cid(c) != _cid(p1)]
    p2 = own2[0] if own2 else None
    _remember(t, p1, "stats", first[0])
    _remember(t, p2, "stats second", second[0])
    return {"1": p1, "2": p2, "cands": {"1": [lean_choice(c) for c in own1[1:]][:30],
                                       "2": [lean_choice(c) for c in own2[1:]][:30]},
            "notes": (notes1 + notes2)[:10]}


def chart_spec(day: list[dict], board: list[dict], label: str) -> dict:
    return {"kind": "chart", "kicker": short_event(day[0].get("event") or "").upper(),
            "title": f"TOP RATING · {label.replace('the ', '').upper()}",
            "rows": [{"name": r["name"], "value": f"{r['rating']:.2f}", "note": r["team"]} for r in board[:5]]}


# ── the lane ──────────────────────────────────────────────────────────────────
def _names(d: dict) -> list[str]:
    return [str(x.get("name") or "") for x in d.get("teams") or [] if isinstance(x, dict)]


def _known(t: Any) -> tuple[dict[str, list[dict]], dict[str, list[dict]], datetime | None]:
    """(series the Results lane has read, by event; what the lists say is live or coming, by event;
    the oldest start the results list has ever shown, before which a series may exist unseen)."""
    since = iso(t.now - HISTORY)
    docs = t.store.query(RESULTS, [("start", ">", since)], limit=400)
    by_event: dict[str, list[dict]] = {}
    for d in docs:                                     # never Game Changers (George, 14 and 18 Dec 2026)
        if d.get("id") and d.get("event") and not game_changers(str(d["event"]), _names(d)):
            by_event.setdefault(str(d["event"]), []).append(d)
    st = t.store.get(CURSORS, RESULTS_STATE) or {}
    listed: dict[str, list[dict]] = {}
    for mid, m in (st.get("listed") or {}).items():
        if m.get("event") and not game_changers(str(m["event"])):
            listed.setdefault(str(m["event"]), []).append({**m, "id": mid})
    for m in (st.get("open") or {}).values():          # a board request can open a series no list showed
        if m.get("event") and m["id"] not in (st.get("listed") or {}) and not game_changers(str(m["event"]), _names(m)):
            listed.setdefault(str(m["event"]), []).append(m)
    return by_event, listed, parse_iso(st.get("listFloor"))


def _day_done(day: list[dict], listed: list[dict], now: datetime) -> tuple[bool, str]:
    if any(d.get("status") != "final" or d.get("winner") is None for d in day):
        return False, "a series is still being played"
    ids = {d["id"] for d in day}
    last = parse_iso(day[-1]["start"])
    for m in listed:
        start = parse_iso(m.get("start"))
        if m["id"] in ids or not start:
            continue
        if m.get("status") == "live" and start < last + DAY_GAP:
            return False, "a series of this event is live"
        if last <= start < last + DAY_GAP and start <= now + DAY_GAP:
            return False, "more series that day"
    if now - last < SETTLE:
        return False, "settling"
    return True, ""


def run(t: Any) -> str:
    s = t.settings
    if not s.get("statsOn", True):
        return "Off in settings (statsOn)."
    by_event, listed, floor = _known(t)
    made: list[int] = []
    waiting: list[str] = []
    for event, docs in by_event.items():
        known = {d["id"]: d for d in docs}
        all_rows = list(docs) + [m for m in listed.get(event, []) if m.get("id") not in known and m.get("start")]
        days = sessions(all_rows)
        for i, day_rows in enumerate(days):
            day = [known[m["id"]] for m in day_rows if m["id"] in known]
            last = parse_iso(day_rows[-1]["start"])
            if not day or t.now - last > LOOKBACK + DAY_GAP:
                continue
            if floor is None or parse_iso(day_rows[0]["start"]) - DAY_GAP < floor:
                continue                       # the day may have begun before the list reached: never a partial day
            unread = [m for m in day_rows if m["id"] not in known]
            if unread:                         # never a partial leaderboard
                if any(m.get("status") in ("upcoming", "live") for m in unread):
                    waiting.append(f"{short_event(event)}: more series that day")
                elif any(t.now - parse_iso(m["start"]) <= LOOKBACK for m in unread):
                    waiting.append(f"{short_event(event)}: a series that day is not read yet")
                continue
            key = f"stats:{day[0].get('eventId') or event}:{day[0]['id']}"
            if t.store.get(CLAIMS, key.replace("/", "_")):
                continue
            done, why = _day_done(day, listed.get(event, []), t.now)
            if not done:
                waiting.append(f"{short_event(event)}: {why}")
                continue
            if len(made) >= DRAFTS_PER_TICK or t.time_left() < 45:
                waiting.append(f"{short_event(event)}: next tick")
                continue
            board = leaderboard(day)
            if len(board) < 2:
                continue
            if not claim(t.store, key, t.now):
                continue
            label = day_label(day, days[:i])
            made += _draft(t, day, board, label, key)
            if s.get("statsCharts"):
                made += _chart_draft(t, day, board, label, key)
    t.summary["stats"] = len(made)
    note = f"{len(made)} new stats card{'s' if len(made) != 1 else ''}"
    if waiting:
        note += ". Waiting: " + "; ".join(dict.fromkeys(waiting))[:300]
    return note + "."


def _draft(t: Any, day: list[dict], board: list[dict], label: str, key: str) -> list[int]:
    idx = t.idx
    caption, flags, hold = stats_copy(day, board, label, idx)
    problem = copy_problem(caption, {})
    if problem and not hold:
        hold = f"held: {problem}"
    c1, c2 = performer_cards(board)
    tier2 = day[0].get("tier2") or None
    p1, p2 = board[0], board[1]

    def subj(p: dict) -> dict:
        doc = next(d for d in day if d["id"] in p["matches"])
        k = [str((x or {}).get("name") or "") for x in doc.get("teams") or []].index(p["team"])
        return person_subject({"name": p["name"], "cc": p["cc"]}, _side(doc, k, idx), idx), _side(doc, k, idx)

    s1, team1 = subj(p1)
    s2, team2 = subj(p2)
    draft_id, story_id = new_ids(t.desk)
    event = short_event(day[0].get("event") or "")
    new = new_draft(draft_id=draft_id, story_id=story_id, now=t.now, lane=LANE, column="held" if hold else "unsorted",
                    category="stats", label="STATS", format="card",
                    title=f"Top rating of {label} at {event}: {p1['name']} {p1['rating']:.2f}, {p2['name']} {p2['rating']:.2f}",
                    caption=caption, score100=(55 if tier2 else 72), holdReason=hold,
                    marketLine=GENERIC_MARKET[0], marketUrl=GENERIC_MARKET[1], marketTitle=market_title(GENERIC_MARKET[0]),
                    photoSubject=s1["name"], secondSubject=s2["name"], slotSubjects={"1": s1["name"], "2": s2["name"]},
                    sources=[source_entry("vlr.gg", "vlr", d["url"]) for d in day][:6], sourcePostedAt=iso(t.now),
                    detectedAt=iso(t.now), itemKey=key, eventKey=key, eventKind="STATS", certainty="confirmed",
                    subjects=[s1, s2, team_subject(team1), team_subject(team2)], tier2=tier2,
                    cards={"1": c1, "2": c2},
                    stats={"event": day[0].get("event") or "", "label": label, "matches": [d["id"] for d in day],
                           "top": [{k: r[k] for k in ("name", "team", "rating", "rounds", "maps")} for r in board[:5]]})
    put_draft(t.desk, new, {"copy": {"caption": caption, "cards": [c1, c2]}, "item": {"urls": [d["url"] for d in day]},
                            "verdict": None, "candidates": []})
    picked = performer_photos(t, ([s1, team_subject(team1)], s1["name"]), ([s2, team_subject(team2)], s2["name"]),
                              key)
    attach_photos(t, draft_id, picked)
    missing = [p["name"] for p, s in ((p1, "1"), (p2, "2")) if not picked.get(s)]
    if missing:
        reason = f"held: no Riot photo of {' or '.join(missing)} passed the identity rules (New photo or upload one)"

        def hold_it(d: dict) -> dict:
            if d.get("column") != "held":
                d["column"] = "held"
            d["holdReason"] = d.get("holdReason") or reason
            d["imgMsg"] = reason[len("held: "):]
            return d

        mutate_draft(t.desk, draft_id, hold_it)
    return [draft_id]


def _chart_draft(t: Any, day: list[dict], board: list[dict], label: str, key: str) -> list[int]:
    idx = t.idx
    p1 = board[0]
    doc = next(d for d in day if d["id"] in p1["matches"])
    k = [str((x or {}).get("name") or "") for x in doc.get("teams") or []].index(p1["team"])
    s1 = person_subject({"name": p1["name"], "cc": p1["cc"]}, _side(doc, k, idx), idx)
    caption, _, hold = stats_copy(day, board, label, idx)
    draft_id, story_id = new_ids(t.desk)
    spec = chart_spec(day, board, label)
    new = new_draft(draft_id=draft_id, story_id=story_id, now=t.now, lane=LANE, column="held",
                    category="stat", label="STATS", format="card", title=f"Chart: top 5 of {label}",
                    caption=caption, score100=40,
                    holdReason="held: chart card for George to judge (statsCharts is a trial)" if not hold else hold,
                    photoSubject=s1["name"], slotSubjects={"1": s1["name"], "2": ""},
                    sources=[source_entry("vlr.gg", "vlr", d["url"]) for d in day][:6], sourcePostedAt=iso(t.now),
                    detectedAt=iso(t.now), itemKey=key + ":chart", eventKey=key + ":chart", eventKind="STATS",
                    subjects=[s1], cards={"1": spec, "2": None})
    put_draft(t.desk, new, {"copy": {"caption": caption}, "item": {}, "verdict": None, "candidates": []})
    picked = two_photos(t, ([s1], s1["name"]), ([], ""), key + ":chart", "stats")
    attach_photos(t, draft_id, picked)
    return [draft_id]
