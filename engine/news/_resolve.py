"""resolve-flags.js `run`: roster names and flags for an extracted event, the opener and the attribution line.

Returns a plain dict instead of an n8n item:
  outcome  "continue" | "hold" | "reject", reason
  event    the event with the roster's handle / team name written back
  resolved {team, person, person_team, destination, other_teams, background_people}
  names_with_flags, extra_names_with_flags, opener, attribution_line
"""
from __future__ import annotations

import re
from typing import Any, Iterable

from ._text import handle_names, has_word, norm_flags, post_handles
from .roster import SECOND_SIDE, find_person, find_team, split_team_tag, stand_in_team, written_flag
from .types import RosterIndex

SITE_HANDLES = {"rss:vlr": "VLRdotgg", "rss:thespike": "THESPIKEGG"}
ATTRIBUTION_STYLE = "[@{handle}]"


OPENERS = ("NEW 🚨:", "LEAK 🚨:")
# Openers the desk no longer uses (George, 14 Dec 2026: "Remove sources from your vocabulary."). A tweet that
# still starts with one is given the right opener instead (copycheck's automatic fix, the admin openers route).
RETIRED_OPENER = re.compile(r"^\s*(?:SOURCES|REPORT|BREAKING|OFFICIAL|RUMOU?R|UPDATE)\s*🚨\s*:\s*", re.I)


def opener_for(kind: str, certainty: str, is_leak: bool) -> str:
    """Every card opens "NEW 🚨:"; only a datamined game leak opens "LEAK 🚨:" (round 2, contract 1).

    A reported story still reads as reported: "reportedly" in the body and the [@source] credit at the end.
    The opener no longer carries that, so `certainty` no longer changes it."""
    del certainty
    return "LEAK 🚨:" if kind == "GAME_UPDATE" and is_leak else "NEW 🚨:"


def opener_of(caption: str) -> str:
    """The opener a caption uses now: "LEAK 🚨:" or "NEW 🚨:" (a retired opener counts as NEW), else ""."""
    text = str(caption or "").lstrip()
    if text.startswith("LEAK 🚨:"):
        return "LEAK 🚨:"
    if text.startswith("NEW 🚨:") or RETIRED_OPENER.match(text):
        return "NEW 🚨:"
    return ""


def with_opener(caption: str, opener: str = "NEW 🚨:") -> str:
    """The caption with a retired opener ("SOURCES 🚨:" and the like) replaced by `opener`; else unchanged."""
    text = str(caption or "")
    m = RETIRED_OPENER.match(text)
    if not m:
        return text
    return opener + " " + text[m.end():]


# Accounts that relay what teams, Riot and reporters announced: George posts their news without their credit
# (19 Dec 2026, his @PolymarketVAL posts against the drafts he copied: RocketBullets kept 1 of 18, VCTTracker,
# VALO2ASIA, VCTatualizado and 20shwn 0 of 19; where they named the reporter, he credited the reporter). The
# setting trustedAggregators adds to these.
RELAY_ACCOUNTS = ("RocketBullets", "VCTTracker", "VALO2ASIA", "VCTatualizado", "20shwn")


def is_relay(handle: Any, aggregators: Iterable[str] | None = None) -> bool:
    """The account relays other people's news (RELAY_ACCOUNTS or the setting trustedAggregators)."""
    h = str(handle or "").strip().lstrip("@").lower()
    return bool(h) and h in {str(a).strip().lstrip("@").lower() for a in (*RELAY_ACCOUNTS, *(aggregators or ()))}


def attribution_for(*, certainty: str, tier: str | None, credited: list[str], lane: str | None,
                    source_key: str | None, author: str | None, style: str = ATTRIBUTION_STYLE,
                    kind: str | None = None, is_leak: bool = False,
                    aggregators: Iterable[str] | None = None) -> str:
    """The credit line the tweet ends with, or "" for none.

    With `kind` given, George's own rules from his posts (19 Dec 2026) apply on top:
      - confirmed news is stated as fact and carries no credit (he dropped it 18 times of 18), except what
        someone said on the record (STATEMENT), where the interview or stream is credited;
      - Riot's own game news (GAME_UPDATE that is not a leak) carries none (dropped 6 of 7); a leak keeps its leaker;
      - a relay account is never the source: its credit goes, and the reporter it names is credited instead."""
    credited = [c for c in credited or [] if c]
    if certainty != "reported" and (tier == "official" or not tier):
        return ""
    if kind is not None:
        if kind == "GAME_UPDATE" and not is_leak:
            return ""
        if certainty == "confirmed" and kind != "STATEMENT":
            return ""
        credited = [c for c in credited if not is_relay(c, aggregators)]
        if not credited and is_relay(author, aggregators):
            return ""
    if credited:
        return "[" + (" & " if len(credited) == 2 else ", ").join(credited) + "]"
    if lane and lane != "x":
        site = SITE_HANDLES.get(str(source_key or ""))
        if site:
            return style.replace("{handle}", site)
        return "[" + author + "]" if author else ""
    return style.replace("{handle}", author) if author else ""


def resolve(ev_in: dict[str, Any], *, body: str, idx: RosterIndex, certainty: str, tier: str | None,
            lane: str | None, source_key: str | None, author: str | None, speaker_team: str | None,
            credited: list[str], background_names: list[str],
            style: str = ATTRIBUTION_STYLE, aggregators: Iterable[str] | None = None,
            official_accounts: dict[str, dict] | None = None) -> dict[str, Any]:
    ev = dict(ev_in or {})
    out: dict[str, Any] = {"outcome": "continue", "reason": None, "event": ev, "names_with_flags": [],
                           "extra_names_with_flags": [], "opener": "", "attribution_line": "",
                           "resolved": {"team": None, "person": None, "person_team": None, "destination": None,
                                        "other_teams": [], "background_people": []}}

    def gate(outcome: str, reason: str) -> dict[str, Any]:
        out["outcome"], out["reason"] = outcome, reason
        return out

    # Slot swap (a team in the person slot, a tagged player in the team slot).
    tag_on_team_slot = (split_team_tag(ev.get("team"), idx)
                        if ev.get("team") and not find_team(ev.get("team"), idx) and not find_person(ev.get("team"), idx)
                        else None)
    team_slot_is_tagged_player = bool(tag_on_team_slot) and not SECOND_SIDE.match(tag_on_team_slot["handle"])
    person_slot_is_team = bool(ev.get("person") and find_team(ev.get("person"), idx) and not find_person(ev.get("person"), idx))
    if person_slot_is_team or (team_slot_is_tagged_player and not (ev.get("person") and find_person(ev.get("person"), idx))):
        team_slot_is_player = bool(ev.get("team") and not find_team(ev.get("team"), idx)
                                   and (find_person(ev.get("team"), idx) or team_slot_is_tagged_player))
        if team_slot_is_player:
            swapped = ev.get("team")
            ev["team"] = ev.get("person") or None
            ev["person"] = swapped
        elif person_slot_is_team:
            return gate("hold", f'"{ev.get("person")}" is a team, not a person — the extraction put it in the person slot')

    resolved = out["resolved"]
    names: list[str] = out["names_with_flags"]

    if ev.get("team"):
        t = find_team(ev["team"], idx)
        if t:
            if not t.get("flag"):
                return gate("hold", f"team {t.get('name')} has no flag in roster_teams")
            # its own X handle names it too: the roster's name, alone or with a common word around it
            # (@NovaEsportsTeam, draft 523), or an alias alone (an alias with a word around it may be someone else),
            # or an account the desk's own table gives this team, as check_event reads it (@G2VALORANT, draft 287)
            handles = post_handles(body)
            own = [(official_accounts or {}).get(h.lower()) or {} for h in handles]
            mentioned = (any(n and has_word(body, n, norm_flags) for n in [t.get("name"), t.get("code"), *(t.get("aliases") or [])])
                         or any(handle_names(h, t.get("name")) for h in handles)
                         or any(handle_names(h, a, affixes=False) for h in handles for a in t.get("aliases") or [] if a)
                         or any(a.get("kind") == "team" and str(a.get("team") or "").upper() == str(t.get("code") or "").upper()
                                for a in own if t.get("code")))
            speakers_team = bool(speaker_team) and norm_flags(speaker_team) == norm_flags(t.get("code"))
            if not mentioned and not speakers_team:
                return gate("reject", f"team {t.get('name')} is not named in the post")
            resolved["team"] = {"code": t.get("code"), "name": t.get("name"), "flag": t.get("flag"),
                                "logo_url": t.get("logo_url") or None, "aliases": list(t.get("aliases") or [])}
        else:
            only = stand_in_team(ev["team"], body, idx)
            if only:
                resolved["team"] = {"code": only.get("code"), "name": only.get("name"), "flag": only.get("flag"),
                                    "logo_url": only.get("logo_url") or None, "aliases": list(only.get("aliases") or [])}
            else:
                flag = written_flag(ev["team"], body)
                if not flag:
                    return gate("hold", f'team "{ev["team"]}" is not in roster_teams and the post gives no flag')
                if not has_word(body, ev["team"], norm_flags) and not any(handle_names(h, ev["team"])
                                                                         for h in post_handles(body)):
                    return gate("reject", f"team {ev['team']} is not named in the post")
                resolved["team"] = {"code": None, "name": ev["team"], "flag": flag, "logo_url": None,
                                    "aliases": [], "unrostered": True}
        names.append(f"{resolved['team']['name']} {resolved['team']['flag']}")

    for name in ev.get("other_teams") or []:
        found = find_team(name, idx)
        o = ({"code": found.get("code"), "name": found.get("name"), "flag": found.get("flag")} if found
             else ({"code": None, "name": name, "flag": written_flag(name, body)} if written_flag(name, body) else None))
        if not o:
            return gate("hold", f'team "{name}" is not in roster_teams and the post gives no flag')
        if not o["flag"]:
            return gate("hold", f"team {o['name']} has no flag in roster_teams")

        def same(x: dict[str, Any] | None, o: dict[str, Any] = o) -> bool:
            if not x:
                return False
            return x.get("code") == o["code"] if o["code"] else norm_flags(x.get("name")) == norm_flags(o["name"])

        if same(resolved["team"]) or any(same(x) for x in resolved["other_teams"]):
            continue
        resolved["other_teams"].append(o)
        names.append(f"{o['name']} {o['flag']}")

    if ev.get("person"):
        person_name = ev["person"]
        p = find_person(person_name, idx, body)
        tagged = split_team_tag(person_name, idx) if not p else None
        if tagged:
            person_name = tagged["handle"]
            p = find_person(person_name, idx, body)
            t = tagged["team"]
            cur = resolved["team"]
            same_team = bool(cur) and ((cur.get("code") == t.get("code")) if t.get("code")
                                       else norm_flags(cur.get("name")) == norm_flags(t.get("name")))
            if t.get("flag") and not same_team:
                resolved["person_team"] = {"code": t.get("code"), "name": t.get("name"), "flag": t.get("flag")}
                names.append(f"{t.get('name')} {t.get('flag')}")
        written = (written_flag(person_name, body) or written_flag(ev["person"], body)) if not p else None
        if not p and not written:
            return gate("hold", f'person "{ev["person"]}" is not in roster_people and the post gives no flag')
        if p and (not p.get("flag") or not p.get("flag_verified")):
            return gate("hold", f"{p.get('handle')} has no verified flag in roster_people")
        resolved["person"] = ({"handle": p.get("handle"), "flag": p.get("flag"), "role": p.get("role") or None,
                               "team_code": p.get("team_code") or None, "aliases": list(p.get("aliases") or [])}
                              if p else {"handle": person_name, "flag": written, "role": None, "team_code": None,
                                         "aliases": [], "unrostered": True})
        names.append(f"{resolved['person']['handle']} {resolved['person']['flag']}")

    if ev.get("destination_team"):
        d = find_team(ev["destination_team"], idx)
        if d and d.get("flag"):
            resolved["destination"] = {"code": d.get("code"), "name": d.get("name"), "flag": d.get("flag")}
            names.append(f"{d.get('name')} {d.get('flag')}")
        elif not d and written_flag(ev["destination_team"], body):
            resolved["destination"] = {"code": None, "name": ev["destination_team"],
                                       "flag": written_flag(ev["destination_team"], body)}
            names.append(f"{ev['destination_team']} {resolved['destination']['flag']}")

    if resolved["person"]:
        ev["person"] = resolved["person"]["handle"]
    if resolved["team"]:
        ev["team"] = resolved["team"]["name"]

    already = {norm_flags(n.split(" ")[0]) for n in names}
    extras: list[str] = []
    for name in background_names or []:
        t = find_team(name, idx)
        p = find_person(name, idx, body)
        flag = (t and t.get("flag")) or (p and p.get("flag_verified") and p.get("flag")) or written_flag(name, body)
        label = t.get("name") if t else (p.get("handle") if p else name)
        if flag and norm_flags(label) not in already and norm_flags(name) not in already:
            extras.append(f"{label} {flag}")
    out["extra_names_with_flags"] = extras[: 5 if ev.get("kind") == "REPORT" else 3]

    people: list[dict[str, Any]] = []
    for name in background_names or []:
        p = find_person(name, idx, body)
        if not p or not p.get("flag") or not p.get("flag_verified"):
            continue
        if any(norm_flags(x["handle"]) == norm_flags(p.get("handle")) for x in people):
            continue
        if resolved["person"] and norm_flags(p.get("handle")) == norm_flags(resolved["person"]["handle"]):
            continue
        people.append({"handle": p.get("handle"), "flag": p.get("flag"), "role": p.get("role") or None,
                       "team_code": p.get("team_code") or None, "aliases": list(p.get("aliases") or [])})
    resolved["background_people"] = people[:3]

    out["opener"] = opener_for(str(ev.get("kind") or ""), certainty, bool(ev.get("is_leak")))
    out["attribution_line"] = attribution_for(certainty=certainty, tier=tier, credited=credited, lane=lane,
                                              source_key=source_key, author=author, style=style,
                                              kind=str(ev.get("kind") or ""), is_leak=bool(ev.get("is_leak")),
                                              aggregators=aggregators)
    return out
