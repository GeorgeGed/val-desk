"""One card per story (round 2, George: "make them into different tweets"). OWNER: desk lane.

Triage lists the other stories a post carries (`other_stories`, news/prompts.py). The desk keeps the ones it
can check: news now (not a change the post lists as context), a kind that is news, and a person, team or VCT
region the post itself names; it drops repeats of the main story and of each other. Each kept story becomes an
item of its own, "<key>#<n>", whose `focus` says which story its card is about. The post's main story gets a
focus too, so its card leaves the others out. Every item then goes through dedupe, drafting and photos alone.
"""
from __future__ import annotations

import re
from typing import Any

from ._text import has_word, norm_event
from ._validate import clean_name, handle_of
from .prompts import OTHER_STORY_SCHEMA

MAX_SPLIT = 5           # the story a post leads with and five more: six cards at most from one post
SEP = "#"
KINDS = set(OTHER_STORY_SCHEMA["properties"]["kind"]["enum"])
REGION_WORDS = {
    "americas": re.compile(r"americas|s[ãa]o paulo", re.I),
    "emea": re.compile(r"\bemea\b|berlin", re.I),
    "pacific": re.compile(r"pacific|bangkok", re.I),
    "china": re.compile(r"\bchina\b|\bcn\b|chinese", re.I),
}


def _flat(x: Any) -> str:
    return re.sub(r"[^0-9a-zÀ-ɏ぀-ヿ一-鿿가-힯]", "", norm_event(x or ""))


def identity(person: Any, team: Any, region: Any) -> str:
    """Which story: a person's, else a team's in a region (either may be empty)."""
    if _flat(person):
        return "p:" + _flat(person)
    return "t:" + _flat(team) + "|r:" + str(region or "")


def region_of(raw: Any, text: str) -> str | None:
    r = str(raw or "").lower()
    return r if r in REGION_WORDS and REGION_WORDS[r].search(text or "") else None


def clean_others(raw: Any, *, text: str, person: Any, team: Any, region: Any) -> list[dict[str, Any]]:
    """The other stories worth a card of their own, in the post's order."""
    out: list[dict[str, Any]] = []
    seen = {identity(person, team, region)}
    for o in raw if isinstance(raw, list) else []:
        if not isinstance(o, dict) or o.get("new") is not True:
            continue                                   # a change listed as context: no card (RRQ, 13 Dec)
        kind = str(o.get("kind") or "")
        if kind not in KINDS:
            continue
        p = handle_of(clean_name(o.get("person")))
        t = clean_name(o.get("team"))
        r = region_of(o.get("region"), text)
        if p and not has_word(text, str(p)):
            continue                                   # a person the post does not name
        if t and not has_word(text, t):
            t = None
        if not (p or t or r):
            continue
        ident = identity(p, t, r)
        if ident in seen:
            continue
        seen.add(ident)
        out.append({"kind": kind, "person": p or None, "team": t or None, "region": r,
                    "action": str(o.get("action") or "").strip()[:160]})
        if len(out) >= MAX_SPLIT:
            break
    return out


def focus_of(verdict: dict[str, Any]) -> dict[str, Any]:
    """The main story's focus, from the verdict."""
    subjects = verdict.get("subjects") or []
    person = next((s.get("name") for s in subjects if isinstance(s, dict) and s.get("kind") == "person"), None)
    team = next((s.get("name") for s in subjects if isinstance(s, dict) and s.get("kind") == "team"), None)
    return {k: v for k, v in {"kind": verdict.get("kind"), "person": person, "team": team,
                              "region": verdict.get("region"), "action": verdict.get("action") or ""}.items() if v}


def focus_id(item: dict[str, Any] | None) -> str:
    """"" for a post that is one story; else the identity of the story this item's card is about."""
    f = (item or {}).get("focus")
    if not isinstance(f, dict) or not f:
        return ""
    return identity(f.get("person"), f.get("team"), f.get("region"))


def child_key(parent_key: str, n: int) -> str:
    return f"{parent_key}{SEP}{n}"


def parent_key(key: str) -> str:
    return str(key or "").split(SEP, 1)[0]


FOCUS_KEYS = ("kind", "person", "team", "region", "action")


def child_item(item: dict[str, Any], other: dict[str, Any], n: int) -> dict[str, Any]:
    return {**item, "key": child_key(str(item.get("key") or ""), n), "parent": item.get("key"),
            "focus": {k: other[k] for k in FOCUS_KEYS if other.get(k)}}


def child_verdict(verdict: dict[str, Any], other: dict[str, Any], key: str) -> dict[str, Any]:
    """The parent's verdict about one other story: its kind and subjects; the post's certainty and score."""
    kind = other["kind"]
    out = {k: v for k, v in verdict.items() if k not in ("others",)}
    out.update({"key": key, "kind": kind, "subjects": list(other.get("subjects") or []), "region": other.get("region"),
                "reason": f"{other.get('action') or kind} (one of the stories in this post)"})
    if kind in ("STATEMENT", "REPORT", "GAME_UPDATE") and out.get("category") == "roster":
        out["category"] = {"STATEMENT": "official", "REPORT": "drama", "GAME_UPDATE": "update"}[kind]
    return out
