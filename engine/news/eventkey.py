"""Dedupe keys for one real-world event (NEWS-PORT §7, code/dedupe.js). OWNER: news builder.

Roster and team news: topic|subject|bucket. The topic comes from what happened (action, else the
evidence), the subject is the person's roster handle, else the team code, else the bare club name.
Buckets are 14 days for roster topics and 24 hours for result, achievement, comment and kind:*;
the previous bucket is always checked too. Game news keeps its own key (kind|subject|team|leak|bucket).
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from ._jsre import js
from ._text import norm_event as key_norm
from ._util import parse_when
from .roster import find_person, find_team
from .types import RosterIndex, Subject

TOPICS: list[tuple[str, Any]] = [
    ("comment", js("\\b(says?|said|speaks?|spoke|responds?|responded|repl(?:y|ies|ied)|accus\\w*|den(?:y|ies|ied)|slam\\w*|claim\\w*|criticis\\w*|address(?:es|ed)|apolog\\w*|hits? back|calls? out)\\b")),
    ("partner_out", (js("\\bpartner\\w*|\\bfranchis\\w*"),
                     js("\\breject\\w*|\\bnot (?:selected|partnered|be part|been selected|be selected|part of)\\b|\\bwill not\\b|\\bwon'?t\\b|\\bleft (?:off|out)\\b|\\bdenied\\b|\\bno longer\\b|\\bshut(?:ting)? down\\b|\\bdropped from\\b|\\bunsuccessful\\b"))),
    ("partner_in", js("\\bpartner\\w*|\\bfranchis\\w*")),
    ("roster_out", js("\\breleas\\w*|\\bdepart\\w*|\\bleav\\w*|\\bleft\\b|\\bpart(?:ed)? ways\\b|\\bbench\\w*|\\binactive\\b|\\bstep(?:s|ped|ping)? down\\b|\\bexit\\w*|\\bdrop(?:s|ped)?\\b|\\bcut from\\b")),
    ("lft", js("\\blft\\b|\\bfree agent\\b|\\blooking for (?:a )?teams?\\b|\\bexplor\\w*|\\bseek\\w* (?:a )?(?:new )?(?:team|project)")),
    ("tryout", js("\\btrial\\w*|\\btry(?:ing)?[ -]?out\\w*|\\bscrim\\w*|\\bon test\\b")),
    ("contract_expiry", js("\\bexpir\\w*")),
    ("roster_in", js("\\bjoin\\w*|\\bsign\\w*|\\badded to\\b|\\bnamed to\\b|\\bstay\\w*|\\bremain\\w*|\\bextend\\w*|\\bextension\\b|\\bverbal agreement\\b|\\bcoach\\w*|\\bcoaching staff\\b|\\btake(?:s|n)? the spot\\b|\\breplac\\w*|\\bfeature\\b|\\bpromot\\w*")),
    ("achievement", js("\\brecord\\b|\\bmost \\w+|\\bfirst (?:\\w+ )?(?:ever )?to\\b|\\brunners?[ -]?up\\b|\\ball[ -]?time\\b|\\bin (?:vct|valorant) history\\b|\\bbecame the\\b|\\bmilestone\\b|\\b\\d+(?:st|nd|rd|th)\\b")),
    ("result", js("\\beliminat\\w*|\\badvanc\\w*|\\bqualif(?:y|ies|ied|ying)\\b|\\bwon\\b|\\bbeat\\b|\\bdefeat\\w*|\\bknocked out\\b|\\bfinals?\\b|\\bplayoffs?\\b|\\bgroup stage\\b|\\breach\\w*|\\breturn\\w*")),
]
SHORT_WINDOW_TOPICS = {"result", "achievement", "comment"}
ORG_SUFFIX = re.compile(r"\s+(?:e-?sports?|gaming|club|org(?:anisation|anization)?)\Z")
SECOND_SIDE_WORD = re.compile(
    r"^(academy|rising|gc|gozen|blaze|gold|ascend|blue|red|black|white|junior|juniors|next|female|women|youth|b|2|ii)\Z")
DEDUPE_WINDOW_DAYS = 14
RECENT_WINDOW_HOURS = 24
CONFIRM_AFTER_HOURS = 6


def event_topic(kind: str, action: str = "", evidence: str = "") -> str | None:
    if kind in ("GAME_UPDATE", "STATS", "RESULT"):
        return None
    text = key_norm(action or evidence or "")
    for topic, test in TOPICS:
        if not text:
            break
        if isinstance(test, tuple):
            if test[0].search(text) and test[1].search(text):
                return topic
        elif test.search(text):
            return topic
    return "kind:" + str(kind or "NONE")


def topic_window_hours(topic: str) -> int:
    if topic in SHORT_WINDOW_TOPICS or str(topic).startswith("kind:"):
        return RECENT_WINDOW_HOURS
    return DEDUPE_WINDOW_DAYS * 24


def bare_club(name: Any) -> str:
    n = key_norm(name)
    short = ORG_SUFFIX.sub("", n, count=1)
    return short if len(short) >= 3 else n


def same_club(a: Any, b: Any) -> bool:
    x, y = bare_club(a), bare_club(b)
    if not x or not y or x == y:
        return True
    xs, ys = x.split(" "), y.split(" ")
    small, big = (xs, ys) if len(xs) <= len(ys) else (ys, xs)
    if not all(w in big for w in small):
        return False
    return not any(SECOND_SIDE_WORD.match(w) for w in big if w not in small)


def _slots(subjects: list[Subject], idx: RosterIndex, team: str, destination: str) -> dict[str, Any]:
    person = next((s for s in subjects or [] if s.get("kind") == "person"), None)
    teams = [s for s in subjects or [] if s.get("kind") == "team"]
    team_name = team or (teams[0].get("name") if teams else "")
    dest_name = destination or (teams[1].get("name") if len(teams) > 1 and not team else "")
    handle = ""
    if person:
        row = find_person(person.get("handle") or person.get("name"), idx)
        handle = (row or {}).get("handle") or person.get("handle") or person.get("name") or ""
    trow = find_team(team_name, idx) if team_name else None
    return {"person": handle, "team": team_name, "destination": dest_name, "team_row": trow}


def dedupe_parts(kind: str, subjects: list[Subject], idx: RosterIndex, *, now: datetime, action: str = "",
                 evidence: str = "", team: str = "", destination: str = "", game_subject: str = "",
                 certainty: str = "") -> dict[str, Any] | None:
    topic = event_topic(kind, action, evidence)
    if not topic:
        return None
    s = _slots(subjects, idx, team, destination)
    trow = s["team_row"]
    team_code = (trow or {}).get("code") or ""
    person = s["person"]
    subject = key_norm(person) if person else (key_norm(team_code) or bare_club(s["team"] or game_subject or ""))
    names = [key_norm(n) for n in [team_code, (trow or {}).get("name"), s["team"], s["destination"],
                                   *((trow or {}).get("aliases") or [])] if key_norm(n)]
    names += [bare_club(n) for n in list(names)]
    team_names: list[str] = []
    for n in names:
        if n not in team_names and (n != subject or not person):
            team_names.append(n)
    hours = topic_window_hours(topic)
    return {"topic": topic, "subject": subject, "team_names": team_names, "team_code": key_norm(team_code),
            "certainty": certainty or "reported", "bucket": int(now.timestamp() // 3600 // hours),
            "window_hours": hours}


def _keys_from_parts(parts: dict[str, Any]) -> list[str]:
    base = "|".join([parts["topic"], parts["subject"], str(parts["bucket"])])
    prev = "|".join([parts["topic"], parts["subject"], str(parts["bucket"] - 1)])
    keys: list[str] = []
    for b in (base, prev):
        keys.append(b)
        keys += [b + "|t:" + t for t in parts["team_names"]]
        keys.append(b + "|c")
        keys += [b + "|t:" + t + "|c" for t in parts["team_names"]]
    return list(dict.fromkeys(keys))


def _game_keys(subjects: list[Subject], idx: RosterIndex, now: datetime, team: str, game_subject: str,
               is_leak: bool) -> list[str]:
    s = _slots(subjects, idx, team, "")
    trow = s["team_row"]
    subject = key_norm(s["person"] or (trow or {}).get("code") or s["team"] or game_subject)
    team_key = key_norm((trow or {}).get("code") or s["team"] or "")
    bucket = int(now.timestamp() // 86400 // DEDUPE_WINDOW_DAYS)
    certainties = ["leak", "announced"] if is_leak else ["announced"]
    return ["|".join(["GAME_UPDATE", subject, team_key, c, str(b)]) for c in certainties for b in (bucket, bucket - 1)]


def event_key(kind: str, subjects: list[Subject], idx: RosterIndex, *, now: datetime, action: str = "",
              evidence: str = "", team: str = "", destination: str = "", game_subject: str = "",
              is_leak: bool = False) -> str:
    """topic|subject|bucket for the current bucket ("" for results and stats, which are not keyed)."""
    if kind == "GAME_UPDATE":
        return _game_keys(subjects, idx, now, team, game_subject, is_leak)[0]
    parts = dedupe_parts(kind, subjects, idx, now=now, action=action, evidence=evidence, team=team,
                         destination=destination, game_subject=game_subject)
    if not parts:
        return ""
    return "|".join([parts["topic"], parts["subject"], str(parts["bucket"])])


def dedupe_keys(kind: str, subjects: list[Subject], idx: RosterIndex, *, now: datetime, action: str = "",
                evidence: str = "", team: str = "", destination: str = "", game_subject: str = "",
                is_leak: bool = False) -> list[str]:
    """Every key to look up: current and previous bucket, plus the |t: / |c variants."""
    if kind == "GAME_UPDATE":
        return _game_keys(subjects, idx, now, team, game_subject, is_leak)
    parts = dedupe_parts(kind, subjects, idx, now=now, action=action, evidence=evidence, team=team,
                         destination=destination, game_subject=game_subject)
    return _keys_from_parts(parts) if parts else []


def is_follow_up(existing: dict, *, certainty: str, now: datetime,
                 confirm_after_hours: float = CONFIRM_AFTER_HOURS) -> bool:
    """existing = {certainty, created_at}. A confirmation >= 6 h after a report is a follow-up, not a duplicate."""
    if certainty != "confirmed" or not existing:
        return False
    if existing.get("certainty") == "confirmed" or str(existing.get("event_key") or "").endswith("|c"):
        return False
    created = parse_when(existing.get("created_at"))
    if not created:
        return False
    return (now - created).total_seconds() / 3600 >= max(0.0, float(confirm_after_hours))


def dedupe_decision(parts: dict[str, Any] | None, candidates: list[dict[str, Any]], *, certainty: str,
                    now: datetime, confirm_after_hours: float = CONFIRM_AFTER_HOURS) -> dict[str, Any]:
    """dedupeDecision: candidates are stored stories found under dedupe_keys, each {id, event_key, team,
    certainty, created_at, first_line}. outcome "new" | "update" (follow-up of a report) | "duplicate"."""
    rows = [r for r in candidates or [] if r and r.get("id") is not None]
    out: dict[str, Any] = {"outcome": "new", "reason": None, "followup_of": None, "matched_id": None,
                           "event_key": None, "event_keys_to_check": None}
    if not rows or not parts:
        if rows and not parts:
            out.update(outcome="duplicate", matched_id=rows[0]["id"], reason="duplicate event")
        return out
    mine = [key_norm(t) for t in parts.get("team_names") or [] if key_norm(t)]

    def same_team(r: dict[str, Any]) -> bool:
        theirs = key_norm(r.get("team"))
        return not mine or not theirs or any(same_club(m, theirs) for m in mine)

    overlapping = [r for r in rows if same_team(r)]
    if not overlapping:
        team = parts.get("team_code") or mine[0]
        base = "|".join([parts["topic"], parts["subject"], str(parts["bucket"])]) + "|t:" + team
        prev = "|".join([parts["topic"], parts["subject"], str(parts["bucket"] - 1)]) + "|t:" + team
        out.update(event_key=base, event_keys_to_check=[base, prev], other_clubs=[r.get("team") or "(none)" for r in rows])
        return out
    already = any(str(r.get("event_key") or "").endswith("|c") for r in rows)
    report = next((r for r in overlapping if r.get("certainty") != "confirmed"), None)
    created = parse_when(report.get("created_at")) if report else None
    age_hours = (now - created).total_seconds() / 3600 if created else 0.0
    if certainty == "confirmed" and report and not already and age_hours >= max(0.0, float(confirm_after_hours)):
        base = "|".join([parts["topic"], parts["subject"], str(parts["bucket"])]) + "|c"
        out.update(outcome="update", followup_of=report["id"], event_key=base, event_keys_to_check=[base])
        return out
    won = overlapping[0]
    first = str(won.get("first_line") or "").split("\n")[0][:90]
    reason = f'duplicate event: story {won["id"]} "{first}" already covers {parts["topic"]}|{parts["subject"]}'
    if certainty == "confirmed" and report:
        reason += f", reported {round(age_hours)}h ago"
    out.update(outcome="duplicate", matched_id=won["id"], reason=reason)
    return out
