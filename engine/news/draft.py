"""Writing the post, checks, one rewrite (NEWS-PORT §9 step 5). OWNER: news builder.

One sonnet call reads the post into the valorant_event fields and writes the tweet in house style
(extract-event.md + write-copy.md, verbatim and cached). Then, in order:
  1. validate-event's gates (§4) on the extracted event
  2. roster names and flags, the opener and the attribution line (§6)
  3. validate-copy's checks (§5), with the two automatic fixes
  4. when the copy has hard problems, ONE rewrite call with banned_phrases and the problems
A failure at any step becomes hold_reason (the held column); a post is never dropped here.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from ._resolve import is_relay, opener_for, opener_of, resolve
from ._text import has_word, norm_event, norm_flags
from ._validate import check_event
from .claude import ClaudeError, call_tool
from .copycheck import _name_of, check_card, check_copy, display_names
from .discovery import names_discovery
from .eventkey import dedupe_keys, event_key
from .market import ROSTER_KINDS, market_line
from .prefilter import split_title
from .roster import find_person, written_flag
from .prompts import (ALTS_INSTRUCTIONS, ALTS_TOOL, DRAFT_SYSTEM, DRAFT_TOOL, EVENT_PROPERTIES, LABELS,
                      REWRITE_INSTRUCTIONS, REWRITE_TOOL)
from .triage import category_for, fallback_title
from .types import DeskConfig, DraftCopy, ErrorRow, RawItem, RosterIndex, SourceRec, SpendRow, Subject, Verdict

DRAFT_MAX_TOKENS = 3000
REWRITE_MAX_TOKENS = 2500          # Sonnet 5.5 answers in auto mode and may write before calling the tool
EXEC_ROLE = re.compile(r"^(ceo|owner|co-owner|founder|general manager|gm|director|president|chairman)$", re.I)
_BANNED_REASON = re.compile(r"^copy (repeats a phrase|is a close paraphrase|is written in the first person)")
_RUMOR_LABEL = re.compile(r"\brumou?r\b", re.I)
_EMOJI = re.compile("[\U0001F1E6-\U0001F1FF\U0001F300-\U0001FAFF☀-➿️‍\U000E0020-\U000E007F\U0001F3F4]")


class _Budget:
    def __init__(self, cfg: DeskConfig) -> None:
        self.cap = float(cfg.get("cap_usd") or 0)
        self.spent = float(cfg.get("spent_today") or 0)

    def ok(self) -> bool:
        return not self.cap or self.spent < self.cap


def _call(api_key: str, budget: _Budget, spend: list[SpendRow], errors: list[ErrorRow], purpose: str, *,
          model: str, system: str, user: str, tool: dict[str, Any], max_tokens: int) -> dict[str, Any] | None:
    if not budget.ok():
        errors.append({"source": "claude", "error": f"daily Claude cap reached (${budget.cap:.2f})"})
        return None
    try:
        out, meta = call_tool(api_key, model=model, system=system, user=user, tool=tool, max_tokens=max_tokens)
    except ClaudeError as e:
        meta = getattr(e, "meta", None)
        if meta:
            spend.append({"purpose": purpose, "usd": meta["usd"], "n": 1})
            budget.spent += meta["usd"]
        errors.append({"source": "claude", "error": f"{purpose}: {e}"})
        return None
    spend.append({"purpose": purpose, "usd": meta["usd"], "n": 1})
    budget.spent += meta["usd"]
    return out


def _banned(problems: list[str]) -> list[str]:
    out: list[str] = []
    for p in problems:
        if _BANNED_REASON.match(p):
            for q in re.findall(r'"([^"]+)"', p):
                q = q.strip()
                if q and q not in out:
                    out.append(q)
    return out[:4]


def _plain(s: Any, limit: int) -> str:
    t = _EMOJI.sub("", str(s or ""))
    t = re.sub(r"^(NEW|SOURCES|LEAK)\s*:\s*", "", t.strip())
    return re.sub(r"\s+", " ", t).strip()[:limit].strip()


def _subjects(res: dict[str, Any] | None, ev: dict[str, Any]) -> list[Subject]:
    """The story's people and teams, person first, flags only from the roster or the post."""
    out: list[Subject] = []
    r = (res or {}).get("resolved") or {}
    p = r.get("person")
    if p:
        out.append({"kind": "person", "name": p["handle"], "handle": p["handle"], "team_code": p.get("team_code"),
                    "flag": p.get("flag"), "verified": not p.get("unrostered")})
    for key in ("team", "person_team", "destination"):
        t = r.get(key)
        if t:
            out.append({"kind": "team", "name": t["name"], "handle": None, "team_code": t.get("code"),
                        "flag": t.get("flag"), "verified": not t.get("unrostered") and bool(t.get("code"))})
    for t in r.get("other_teams") or []:
        out.append({"kind": "team", "name": t["name"], "handle": None, "team_code": t.get("code"),
                    "flag": t.get("flag"), "verified": bool(t.get("code"))})
    for bp in r.get("background_people") or []:
        out.append({"kind": "person", "name": bp["handle"], "handle": bp["handle"], "team_code": bp.get("team_code"),
                    "flag": bp.get("flag"), "verified": True})
    if not out:
        if ev.get("person"):
            out.append({"kind": "person", "name": ev["person"], "handle": ev["person"], "team_code": None,
                        "flag": None, "verified": False})
        if ev.get("team"):
            out.append({"kind": "team", "name": ev["team"], "handle": None, "team_code": None, "flag": None,
                        "verified": False})
    seen: set[tuple[str, str]] = set()
    uniq: list[Subject] = []
    for s in out:
        k = (s["kind"], norm_event(s["name"]))
        if k not in seen:
            seen.add(k)
            uniq.append(s)
    return uniq


def _photo_subjects(subjects: list[Subject], ans: dict[str, Any], kind: str) -> tuple[str, str]:
    if kind == "GAME_UPDATE":
        return "", ""
    names = [s["name"] for s in subjects]
    first = names[0] if names else ""
    second = names[1] if len(names) > 1 else ""
    if not first:
        first = _plain(ans.get("photo_subject"), 40)
        second = _plain(ans.get("second_subject"), 40)
    return first, second


def _label(certainty: str, is_leak: bool, rumour: bool, suggested: str) -> str:
    if is_leak:
        return "LEAK"
    if rumour:
        return "RUMOR"
    if certainty == "confirmed":
        return "BREAKING" if suggested == "BREAKING" else "OFFICIAL"
    return "REPORT"


def _pre_inputs(verdict: Verdict | None, *, text: str, idx: RosterIndex, tier: str | None, lane: str | None,
                source_key: str | None, author: str | None, speaker_team: str | None,
                aggregators: list[str] | None = None) -> dict[str, Any]:
    """opener / names_with_flags / attribution worked out from the triage verdict, before the call."""
    if not verdict:
        return {"opener": "", "names_with_flags": [], "attribution_line": ""}
    person = next((s["name"] for s in verdict.get("subjects") or [] if s.get("kind") == "person"), None)
    team = next((s["name"] for s in verdict.get("subjects") or [] if s.get("kind") == "team"), None)
    pre = resolve({"kind": verdict.get("kind"), "person": person, "team": team, "is_leak": False}, body=text, idx=idx,
                  certainty=verdict.get("certainty") or "reported", tier=tier, lane=lane, source_key=source_key,
                  author=author, speaker_team=speaker_team, credited=[], background_names=[], aggregators=aggregators)
    names = pre["names_with_flags"] if pre["outcome"] == "continue" else []
    return {"opener": pre["opener"], "names_with_flags": names, "attribution_line": pre["attribution_line"]}


PEOPLE_NOTE = ("This card is one team's moves for every person in `people` (players, a coach or staff), and the desk "
               "makes no other card for them. Write the tweet about the team and name every one of them, each exactly "
               "as `people` writes it (with the flag given, and none when none is given), with their role when the "
               "post gives one (for example head coach). Part 1's person is the first of them; the rest may go in "
               "background_names.")
# 19 Dec: one post makes one card (news/splits.py), so a card's `people` are not always one team's moves: the lineup
# a qualification post lists, a team's players inducted into a hall of fame, the player a GM says the team wanted.
STORY_PEOPLE_NOTE = ("This card is the post's one story, and the desk makes no other card for anyone in `people`. "
                     "Name every one of them as the post tells it, each exactly as `people` writes it (with the flag "
                     "given, and none when none is given), with their role when the post gives one (for example "
                     "duelist or head coach). Say only what the post says about each of them. Part 1's person is the "
                     "first of them; the rest may go in background_names.")


def people_note(verdict: Verdict | None) -> str:
    """PEOPLE_NOTE for one team's roster moves, STORY_PEOPLE_NOTE for any other story that names several people."""
    return PEOPLE_NOTE if str((verdict or {}).get("kind") or "") in ROSTER_KINDS else STORY_PEOPLE_NOTE


def card_people(item: RawItem) -> list[str]:
    """The people one card covers when it is one team's moves for several of them (desk/tick.py sets item.people
    for one team's roster post and for a card that later posts joined; a split card's focus.people)."""
    focus = item.get("focus") if isinstance(item.get("focus"), dict) else {}
    names = item.get("people") or focus.get("people") or []
    out: list[str] = []
    for n in names if isinstance(names, list) else []:
        n = str(n or "").strip()
        if n and all(norm_flags(n) != norm_flags(x) for x in out):
            out.append(n)
    return out if len(out) > 1 else []


def _people_with_flags(people: list[str], *, text: str, idx: RosterIndex) -> tuple[list[str], list[str]]:
    """(every person as the card writes them, "name flag" or the bare name; the names with no flag the desk can
    verify). The flag is the roster's verified one, else the one the post writes beside the name; never a guess."""
    out: list[str] = []
    bare: list[str] = []
    for name in people:
        p = find_person(name, idx, text)
        flag = (p.get("flag") if p and p.get("flag_verified") else None) or written_flag(name, text)
        label = str(p.get("handle") or name) if p else name
        out.append(f"{label} {flag}" if flag else label)
        if not flag:
            bare.append(label)
    return out, bare


def _empty_copy(item: RawItem, verdict: Verdict | None, reason: str) -> DraftCopy:
    kind = (verdict or {}).get("kind") or "NONE"
    category = (verdict or {}).get("category") or category_for(kind)
    line, url = market_line(category, kind)
    head = _plain(fallback_title(verdict, item), 120)       # round 3: English (the verdict's headline)
    return {"caption": "", "caption_alts": [], "headline": head or "(no draft)", "title": head[:60],
            "label": "", "category": category, "rumor": bool((verdict or {}).get("rumor")),
            "score": int((verdict or {}).get("score") or 0), "kind": kind,
            "certainty": (verdict or {}).get("certainty") or "", "subjects": list((verdict or {}).get("subjects") or []),
            "photo_subject": "", "second_subject": "", "credits": [], "source_reply": "", "market_line": line,
            "market_url": url, "event": {}, "event_key": "", "dedupe_keys": [], "checks": [], "hold_reason": reason,
            "card_kicker": "", "card_subject": "", "card_verdict": "", "names_with_flags": [],
            "source_url": item.get("url") or ""}


def gate_event(ev: dict[str, Any], item: RawItem, *, idx: RosterIndex, cfg: DeskConfig, source: SourceRec | None,
               known_handles: list[str] | None, now: datetime, fallback_attribution: str = "",
               fallback_kind: str = "") -> dict[str, Any]:
    """validate-event's gates (§4) then roster names, flags, opener and attribution (§6) for an extracted
    event. Returns the context check_copy needs (copy_kwargs) plus hold ("" when the story may go on)."""
    src = source or {}
    title, body = split_title(item)
    text = "\n".join([title or "", body])
    tier = src.get("tier") or None
    lane = item.get("lane") or "x"
    source_key = item.get("source_key") or src.get("key")
    author = item.get("author") or ""
    speaker = src.get("speaker") or None
    speaker_team = src.get("speaker_team") or None
    checks: list[str] = []
    hold = ""
    chk = check_event(ev, title=title, body=body, tier=tier, author=author, lane=lane, url=item.get("url"),
                      speaker=speaker, speaker_team=speaker_team, posted_at=item.get("posted_at"), now=now,
                      blocked=list(cfg.get("blocked") or []), known_handles=known_handles,
                      official_accounts=cfg.get("official_accounts") or None)
    if chk["outcome"] != "continue":
        hold = chk["reason"]
    if chk.get("certainty_note"):
        checks.append(chk["certainty_note"])
    ev2 = chk["event"]
    certainty = chk.get("certainty") or ev2.get("certainty") or "reported"
    kind = str(ev2.get("kind") or fallback_kind or "NONE")
    credited = list(chk.get("credited_sources") or [])
    aggregators = list(cfg.get("trusted_aggregators") or [])
    res = None
    if not hold:
        res = resolve(ev2, body=text, idx=idx, certainty=certainty, tier=tier, lane=lane, source_key=source_key,
                      author=author, speaker_team=speaker_team, credited=credited,
                      background_names=chk.get("background_names") or [], aggregators=aggregators,
                      official_accounts=cfg.get("official_accounts") or None)
        if res["outcome"] != "continue":
            hold = res["reason"]
        else:
            ev2 = res["event"]
    opener = (res or {}).get("opener") or opener_for(kind, certainty, bool(ev2.get("is_leak")))
    names = list((res or {}).get("names_with_flags") or [])
    attribution = res.get("attribution_line", fallback_attribution) if res else fallback_attribution
    extras = list((res or {}).get("extra_names_with_flags") or [])
    subjects = _subjects(res, ev2)
    rsv: dict[str, Any] = (res or {}).get("resolved") or {}
    copy_kwargs = dict(idx=idx, subjects=subjects, certainty=certainty, kind=kind, credits=credited, poster=author,
                       post_text=body, account_handle=str(cfg.get("account_handle") or "PolymarketVAL"),
                       opener=opener, names_with_flags=names, attribution_line=attribution,
                       extra_names_with_flags=extras, event=ev2, resolved=rsv,
                       background_names=chk.get("background_names") or [], speaker=speaker or "", title=title,
                       tier=tier, lane=lane, source_key=source_key, aggregators=aggregators)
    return {"chk": chk, "res": res, "hold": hold, "checks": checks, "event": ev2, "certainty": certainty,
            "kind": kind, "credited": credited, "opener": opener, "names_with_flags": names,
            "attribution_line": attribution, "extras": extras, "subjects": subjects, "resolved": rsv,
            "copy_kwargs": copy_kwargs}


def write_draft(api_key: str, item: RawItem, *, verdict: Verdict | None, idx: RosterIndex, cfg: DeskConfig,
                source: SourceRec | None, note: str = "", previous: DraftCopy | None = None,
                related: list[RawItem] | None = None, known_handles: list[str] | None = None,
                now: datetime | None = None) -> tuple[DraftCopy, list[SpendRow], list[ErrorRow]]:
    """Extract + write in house style; event_key filled; hold_reason set when checks still fail.
    known_handles: every enabled X source handle (the quoted-account rule, §4 gate 18); None skips that rule."""
    now = now or datetime.now(timezone.utc)
    spend: list[SpendRow] = []
    errors: list[ErrorRow] = []
    budget = _Budget(cfg)
    purpose = "redraw" if (note or previous) else "draft"
    model = cfg.get("draft_model") or "claude-sonnet-5-5"
    src = source or {}
    title, body = split_title(item)
    text = "\n".join([title or "", body])
    tier = src.get("tier") or None
    lane = item.get("lane") or "x"
    source_key = item.get("source_key") or src.get("key")
    author = item.get("author") or ""
    speaker = src.get("speaker") or None
    speaker_team = src.get("speaker_team") or None
    aggregators = list(cfg.get("trusted_aggregators") or [])
    pre = _pre_inputs(verdict, text=text, idx=idx, tier=tier, lane=lane, source_key=source_key, author=author,
                      speaker_team=speaker_team, aggregators=aggregators)
    v_person = next((s["name"] for s in (verdict or {}).get("subjects") or [] if s.get("kind") == "person"), None)
    payload: dict[str, Any] = {
        "source": "@" + author if lane == "x" and author else (src.get("handle") or author or source_key),
        "source_tier": tier, "speaker": speaker, "speaker_team": speaker_team,
        "published_at": item.get("posted_at") or None, "title": title or None, "post": body,
        "opener": pre["opener"], "names_with_flags": display_names(pre["names_with_flags"]),
        "attribution_line": pre["attribution_line"], "extra_names_with_flags": [],
        "speaker_role": speaker if speaker and EXEC_ROLE.match(str(speaker).strip()) else None,
        "self_post": bool(speaker and v_person and str(speaker).lower() == str(v_person).lower()),
        "banned_phrases": [],
    }
    if is_relay(author, aggregators):
        payload["source_role"] = "relay"
    if verdict:
        payload["triage"] = {k: verdict.get(k) for k in ("kind", "certainty", "reason")}
    people, bare = _people_with_flags(card_people(item), text=text, idx=idx)
    people_extras: list[str] = []           # the roster's full names: the writer is shown George's (display_names)
    if people:
        payload["people"] = people
        payload["people_note"] = people_note(verdict)
        have = {norm_flags(_name_of(n)) for n in pre["names_with_flags"]}
        people_extras = [n for n in people if n not in bare and norm_flags(_name_of(n)) not in have]
        payload["extra_names_with_flags"] = display_names(people_extras)
    focus = item.get("focus")
    if isinstance(focus, dict) and focus:
        payload["focus"] = {k: focus.get(k) for k in ("kind", "person", "people", "team", "region", "action")
                            if focus.get(k)}
    if note:
        payload["editor_note"] = note
    if previous:
        payload["previous"] = {"tweet": previous.get("caption") or "", "title": previous.get("title") or ""}
    if related:
        payload["related_posts"] = [{"source": "@" + str(r.get("author") or ""), "post": r.get("text") or ""}
                                    for r in related[:3]]
        payload["related_note"] = "Other posts about the same story, for context only: the event and the tweet come from `post`."
    ans = _call(api_key, budget, spend, errors, purpose, model=model, system=DRAFT_SYSTEM,
                user=json.dumps(payload, ensure_ascii=False), tool=DRAFT_TOOL, max_tokens=DRAFT_MAX_TOKENS)
    if ans is None:
        why = errors[-1]["error"] if errors else "draft call failed"
        return _empty_copy(item, verdict, f"draft call failed: {why}"), spend, errors

    ev_in = {k: ans.get(k) for k in EVENT_PROPERTIES}
    ctx = gate_event(ev_in, item, idx=idx, cfg=cfg, source=source,
                     known_handles=known_handles, now=now, fallback_attribution=pre["attribution_line"],
                     fallback_kind=str((verdict or {}).get("kind") or ""))
    chk, hold, checks, ev2 = ctx["chk"], ctx["hold"], ctx["checks"], ctx["event"]
    certainty, kind, credited = ctx["certainty"], ctx["kind"], ctx["credited"]
    opener, names, attribution, extras = ctx["opener"], ctx["names_with_flags"], ctx["attribution_line"], ctx["extras"]
    subjects, rsv, copy_kwargs = ctx["subjects"], ctx["resolved"], ctx["copy_kwargs"]
    if people:              # one team's several moves: every flagged name is checked for its flag like the rest
        named = {norm_flags(_name_of(n)) for n in names + extras}
        extras = extras + [n for n in people_extras if norm_flags(_name_of(n)) not in named]
        copy_kwargs = {**copy_kwargs, "extra_names_with_flags": extras}
    tweet = str(ans.get("tweet") or "")
    card = {k: str(ans.get(k) or "") for k in ("card_kicker", "card_subject", "card_verdict")}
    headline, head_title = ans.get("headline"), ans.get("title")
    fixed, notes, problems = check_copy(tweet, **copy_kwargs)
    checks += notes
    if problems and not hold:
        banned = _banned(problems)
        rewrite_payload = {
            "instructions": REWRITE_INSTRUCTIONS,
            "opener": opener, "names_with_flags": display_names(names), "attribution_line": attribution,
            "speaker_role": payload["speaker_role"],
            "self_post": bool(speaker and ev2.get("person") and str(speaker).lower() == str(ev2["person"]).lower()),
            "event": {
                "kind": kind, "person": ev2.get("person"), "person_role": ev2.get("person_role"),
                "team": ev2.get("team"), "destination_team": (rsv.get("destination") or {}).get("name"),
                "action": ev2.get("action"), "certainty": certainty,
                "other_teams": [t["name"] for t in rsv.get("other_teams") or []],
                "person_current_team": (rsv.get("person_team") or {}).get("name"),
                "game_subject": ev2.get("game_subject"), "game_subject_type": ev2.get("game_subject_type"),
                "is_leak": bool(ev2.get("is_leak")), "price_credits": ev2.get("price_credits"),
            },
            "background": chk.get("background"), "extra_names_with_flags": display_names(extras),
            "source_text": text.strip(), "banned_phrases": banned, "previous_tweet": fixed, "problems": problems,
        }
        if payload.get("source_role"):
            rewrite_payload["source_role"] = payload["source_role"]
        if people:
            rewrite_payload.update(people=people, people_note=people_note(verdict))
        re_ans = _call(api_key, budget, spend, errors, purpose, model=model, system=DRAFT_SYSTEM,
                       user=json.dumps(rewrite_payload, ensure_ascii=False), tool=REWRITE_TOOL,
                       max_tokens=REWRITE_MAX_TOKENS)
        if re_ans is not None:
            fixed2, notes2, problems2 = check_copy(str(re_ans.get("tweet") or ""), **copy_kwargs)
            checks.append("rewritten once: " + "; ".join(problems))
            fixed, problems = fixed2, problems2
            checks += [n for n in notes2 if n not in checks]
            card = {k: str(re_ans.get(k) or card[k]) for k in card}
            headline = re_ans.get("headline") or headline
            head_title = re_ans.get("title") or head_title
        if problems:
            hold = "copy still fails after one rewrite: " + "; ".join(problems) if re_ans is not None else \
                "copy fails its checks and the rewrite call failed: " + "; ".join(problems)
    elif problems:
        checks.append("copy problems: " + "; ".join(problems))
    if people:
        left_out = [_name_of(n) for n in people if not has_word(fixed, _name_of(n))]
        if left_out:
            checks.append("people left out: " + ", ".join(left_out))
        unflagged = [n for n in bare if has_word(fixed, n)]
        if unflagged and not hold:
            hold = f"{unflagged[0]} has no verified flag in roster_people and the post writes none"
    expected_subject = (subjects[0]["name"] if subjects else "")
    for n in check_card(card["card_kicker"], card["card_subject"], card["card_verdict"], certainty=certainty, kind=kind,
                        expected_subject=expected_subject,
                        evidence=" ".join([str(ev2.get("evidence_quote") or ""), str(ev2.get("action") or "")])):
        checks.append("card: " + n)

    named = names_discovery(fixed)          # round 3: never Reddit or the forum in the copy
    if named and not hold:
        hold = f'The copy names "{named}": credit the source the post links, never Reddit or the forum.'
    rumour = bool(chk.get("rumour") or (verdict or {}).get("rumor") or _RUMOR_LABEL.search(text.split("\n\nQuoting @")[0]))
    category = category_for(kind, str((verdict or {}).get("category") or ""))
    line, url = market_line(category, kind)
    first, second = _photo_subjects(subjects, ans, kind)
    team_name = rsv.get("team") or {}
    dest = rsv.get("destination") or {}
    key_args = dict(now=now, action=str(ev2.get("action") or ""), evidence=str(ev2.get("evidence_quote") or ""),
                    team=str(team_name.get("name") or ev2.get("team") or ""), destination=str(dest.get("name") or ev2.get("destination_team") or ""),
                    game_subject=str(ev2.get("game_subject") or ""), is_leak=bool(ev2.get("is_leak")))
    key_subjects = [s for s in subjects if s["kind"] == "person"][:1] + [s for s in subjects if s["kind"] == "team"]
    score = int((verdict or {}).get("score") or 0) if verdict else 60
    event = dict(ev2)
    event.update({
        "certainty": certainty, "credited_sources": credited, "background": chk.get("background"),
        "background_names": chk.get("background_names") or [], "more_events": chk.get("more_events") or [],
        "source_handle": chk.get("source_handle"), "opener": opener, "attribution_line": attribution,
        "extra_names_with_flags": extras,
    })
    copy: DraftCopy = {
        "caption": fixed.strip(),
        "caption_alts": [],
        "headline": _plain(headline, 120) or _plain(fixed.split("\n")[0], 120),
        "title": _plain(head_title, 60) or _plain(headline, 60) or _plain(fixed.split("\n")[0], 60),
        "label": _label(certainty, bool(ev2.get("is_leak")), rumour, str(ans.get("label") or "")),
        "category": category,
        "rumor": rumour,
        "score": score,
        "kind": kind,
        "certainty": certainty,
        "subjects": subjects,
        "photo_subject": first,
        "second_subject": second,
        "credits": [c.lstrip("@") for c in credited],
        "source_reply": attribution,
        "market_line": line,
        "market_url": url,
        "event": event,
        "event_key": event_key(kind, key_subjects, idx, **key_args) if kind not in ("NONE", "RESULT") else "",
        "dedupe_keys": dedupe_keys(kind, key_subjects, idx, **key_args) if kind not in ("NONE", "RESULT") else [],
        "checks": checks,
        "hold_reason": hold,
        "card_kicker": card["card_kicker"], "card_subject": card["card_subject"], "card_verdict": card["card_verdict"],
        "names_with_flags": names,
        "source_url": chk.get("source_url") or item.get("url") or "",
    }
    if copy["label"] not in LABELS:
        copy["label"] = ""
    return copy, spend, errors


def write_alts(api_key: str, copy: DraftCopy, item: RawItem, *, idx: RosterIndex,
               cfg: DeskConfig) -> tuple[list[str], list[SpendRow], list[ErrorRow]]:
    """Two alternative captions for an existing draft (each passes the same copy checks, else it is dropped)."""
    spend: list[SpendRow] = []
    errors: list[ErrorRow] = []
    caption = str(copy.get("caption") or "")
    if not caption:
        return [], spend, [{"source": "claude", "error": "alts: the draft has no caption yet"}]
    title, body = split_title(item)
    opener = opener_of(caption)          # an old "SOURCES 🚨:" caption gets "NEW 🚨:" alternatives
    ev = dict(copy.get("event") or {})
    names = list(copy.get("names_with_flags") or [])
    if not names:
        names = [f"{s['name']} {s['flag']}" for s in copy.get("subjects") or [] if s.get("flag") and s["name"] in caption]
    attribution = str(copy.get("source_reply") or "")
    if attribution and not caption.rstrip().endswith(attribution):
        attribution = ""
    payload = {
        "instructions": ALTS_INSTRUCTIONS, "current_tweet": caption, "opener": opener,
        "names_with_flags": display_names(names), "attribution_line": attribution,
        "extra_names_with_flags": display_names(ev.get("extra_names_with_flags")),
        "event": {k: ev.get(k) for k in ("kind", "person", "team", "destination_team", "action", "certainty",
                                          "other_teams", "game_subject", "is_leak") if k in ev},
        "background": ev.get("background"), "source_text": "\n".join([title or "", body]).strip(),
    }
    aggregators = list(cfg.get("trusted_aggregators") or [])
    if is_relay(item.get("author"), aggregators):
        payload["source_role"] = "relay"
    budget = _Budget(cfg)
    out = _call(api_key, budget, spend, errors, "alts", model=cfg.get("draft_model") or "claude-sonnet-5-5",
                system=DRAFT_SYSTEM, user=json.dumps(payload, ensure_ascii=False), tool=ALTS_TOOL, max_tokens=2500)
    if out is None:
        return [], spend, errors
    alts: list[str] = []
    for cap in (out.get("captions") or [])[:2]:
        fixed, _notes, problems = check_copy(
            str(cap or ""), idx=idx, subjects=list(copy.get("subjects") or []), certainty=str(copy.get("certainty") or ""),
            kind=str(copy.get("kind") or ""), credits=[("@" + c) for c in copy.get("credits") or []],
            poster=str(item.get("author") or ""), post_text=body, account_handle=str(cfg.get("account_handle") or ""),
            opener=opener or None, names_with_flags=names, attribution_line=attribution,
            extra_names_with_flags=list(ev.get("extra_names_with_flags") or []), event=ev,
            background_names=list(ev.get("background_names") or []), title=title, aggregators=aggregators)
        fixed = fixed.strip()
        if problems:
            errors.append({"source": "claude", "error": "alts: dropped one caption: " + "; ".join(problems)})
            continue
        if fixed and fixed != caption and fixed not in alts:
            alts.append(fixed)
    return alts, spend, errors
