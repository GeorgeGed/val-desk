"""One card per team and per region in a post (round 2, George 14 Dec: "make them into different tweets").
OWNER: desk lane; intake lane since 19 Dec.

Triage lists the other stories a post carries (`other_stories`, news/prompts.py). The desk keeps the ones it
can check: news now (not a change the post lists as context), a kind that is news, and a person, team or VCT
region the post itself names; it drops repeats of the main story and of each other. A former team is no story:
another team's story goes when the post names its people only as someone's former teammates or its team only as
someone's former team (16 Dec: S1Mon's "His 2024 EDG teammates will be there on new teams" made drafts 389-391).
`group` then decides the cards. Every story about the post's own team, whatever its kind and whoever it names,
is the main story, and its people are named on that one card: Fire Flux signing the REIGNITED roster (14 Dec,
drafts 264-270) and Any Questions Gaming qualifying with its five players listed (19 Dec, drafts 538-543) are one
card each. Another team's stories are one card per team, and another region's announcement one per region. Each
of those becomes an item, "<key>#<n>", whose `focus` says which story its card is about; the post's main story
gets a focus too, so its card leaves the others out. Every item then goes through dedupe (a card that already
has its story takes it), drafting and photos alone.
"""
from __future__ import annotations

import re
from typing import Any

from ._text import has_word, norm_event
from ._validate import clean_name, handle_of
from .market import ROSTER_KINDS
from .prompts import OTHER_STORY_SCHEMA

MAX_SPLIT = 5           # the story a post leads with and five more: six cards at most from one post
MAX_OTHERS = 9          # other stories triage may list: one team's players and staff are one card, however many
SEP = "#"
KINDS = set(OTHER_STORY_SCHEMA["properties"]["kind"]["enum"])
# Which way a roster move goes: a team taking people in, keeping them, or letting them go. One team's moves the
# same way, posted within a few hours, are one card (desk/tick.py _roster_card). Talks (NEGOTIATION) are reports
# of their own and never join.
JOINING = {"SIGNING", "COACH_CHANGE", "STANDIN", "TRYOUT"}
STAYING = {"EXTENSION", "CONTRACT"}
LEAVING = {"DEPARTURE", "BENCH", "INACTIVE", "LFT"}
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


# A former team is no story (19 Dec). Someone's former teammates: a possessive, then "former", "ex", "old" or a year,
# then "teammates" ("His 2024 EDG teammates will be there on new teams:", "S1Mon's former teammates"). "Former
# teammates TenZ and Sick reunite" has no possessive: those two are the story.
_FORMER_MATES = re.compile(
    r"(?<![\w@#])(?:his|her|their|[\w.-]+['’]s?)\s+(?:(?:former|ex|old|one-?time)[\s-]+|(?:19|20)\d\d\s+)"
    r"(?:[^\s:;,.!?]+\s+){0,3}?(?:team|squad)-?\s?mates?\b", re.I)
# Someone's former team, right before the name: "ex-Global Esports", "former Sentinels", "formerly of FUT",
# "(from GE)"; or right after it: "Sentinels' former coach".
_FORMER_BEFORE = re.compile(r"(?:\bex[\s-]+|\bformer\s+|\bformerly\s+(?:of|with|at|on|in)\s+|\(\s*from\s+)$", re.I)
_FORMER_AFTER = re.compile(r"^['’]s?\s+(?:former|ex[\s-])", re.I)


def _spans(text: str, name: str) -> list[tuple[int, int]]:
    return [m.span() for m in re.finditer(r"(?<![\w])" + re.escape(name) + r"(?![\w])", text, re.I)]


def former_mates(text: str) -> list[tuple[int, int]]:
    """Where a post names people as someone's former teammates: the sentence that says so, and the list under it
    when the sentence ends with a colon (S1Mon's three lines "ZmjjKK 🇨🇳 → XLG", 16 Dec)."""
    t = str(text or "")
    out: list[tuple[int, int]] = []
    for m in _FORMER_MATES.finditer(t):
        start = max([t.rfind("\n", 0, m.start())] + [x.end() - 1 for x in re.finditer(r"[.!?]\s", t[:m.start()])]) + 1
        stop = re.search(r"\n|[.!?](?:\s|$)", t[m.end():])
        end = m.end() + stop.start() if stop else len(t)
        if t[start:end].rstrip().endswith(":"):
            block = re.match(r"\s*\n((?:[^\n]*\S[^\n]*(?:\n|$))+)", t[end:])
            end = end + block.end() if block else end
        out.append((start, end))
    return out


def former_only(text: str, person: Any, team: Any) -> bool:
    """Another team's story that is only background: its person is named as someone's former teammate, or every
    time the post names its team it is someone's former team or a former teammate's (16 Dec: drafts 389-391)."""
    t = str(text or "")
    mates = former_mates(t)
    inside = lambda a, b: any(s <= a and b <= e for s, e in mates)     # noqa: E731
    if person and any(inside(a, b) for a, b in _spans(t, str(person))):
        return True
    hits = _spans(t, str(team)) if team else []
    return bool(hits) and all(inside(a, b) or _FORMER_BEFORE.search(t[max(0, a - 24):a])
                              or _FORMER_AFTER.search(t[b:b + 12]) for a, b in hits)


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
        if not (t and _flat(t) == _flat(team)) and former_only(text, p, t):
            continue                                   # a former team is no story (16 Dec: S1Mon's EDG teammates)
        if not (p or t or r):
            continue
        ident = identity(p, t, r)
        if ident in seen:
            continue
        seen.add(ident)
        out.append({"kind": kind, "person": p or None, "team": t or None, "region": r,
                    "action": str(o.get("action") or "").strip()[:160]})
        if len(out) >= MAX_OTHERS:
            break
    return out


def direction(kind: Any) -> str:
    """"in" for a move that brings someone to a team, "stay" for a new contract, "out" for one that lets someone
    go, "" for other news."""
    k = str(kind or "")
    return "in" if k in JOINING else "stay" if k in STAYING else "out" if k in LEAVING else ""


def team_of(story: dict[str, Any]) -> str:
    """A story's team: the roster's name for it when triage resolved one, else as written."""
    for s in story.get("subjects") or []:
        if isinstance(s, dict) and s.get("kind") == "team" and s.get("name"):
            return str(s["name"])
    return str(story.get("team") or "")


def group(others: list[dict[str, Any]], *, kind: Any, person: Any, team: Any,
          same: Any = None) -> tuple[list[dict[str, Any]], list[str]]:
    """Which of a post's other stories get a card of their own: (those stories, the people who join the main
    story). Every story about the post's own team joins the main story, whatever its kind: a roster pickup, players
    and a coach, a coaching staff, the lineup a qualification post lists (19 Dec: AQG and its five players made six
    cards), a team's players inducted together. So does a story that names a person and no team, when the post's
    story has a team, and a roster move with no team named in a roster post. Each other team's stories are one card
    (its `people`), whatever their kinds; each other region's announcement is one card. `same(a, b)` says whether
    two team names are one club."""
    same = same or (lambda a, b: bool(_flat(a)) and _flat(a) == _flat(b))
    roster_main = str(kind or "") in ROSTER_KINDS
    main_team = str(team or "")
    members: list[str] = []
    cards: list[dict[str, Any]] = []
    for o in others or []:
        if not isinstance(o, dict):
            continue
        p = str(o.get("person") or "").strip()
        t = team_of(o)
        if (t and main_team and same(t, main_team)) or (not t and p and (
                main_team or (roster_main and str(o.get("kind") or "") in ROSTER_KINDS))):
            if p and _flat(p) != _flat(person) and all(_flat(p) != _flat(m) for m in members):
                members.append(p)
            continue
        host = next((c for c in cards if t and team_of(c) and same(t, team_of(c))), None)
        if host is not None:
            if p and all(_flat(p) != _flat(m) for m in host["people"]):
                host["people"].append(p)
            continue
        cards.append({**o, "people": [p] if p else []})
    return cards, members


def focus_of(verdict: dict[str, Any], people: list[str] | None = None) -> dict[str, Any]:
    """The main story's focus, from the verdict. With several people (one team's moves), the story is the team's:
    no person, and `people` lists them all."""
    subjects = verdict.get("subjects") or []
    person = next((s.get("name") for s in subjects if isinstance(s, dict) and s.get("kind") == "person"), None)
    team = next((s.get("name") for s in subjects if isinstance(s, dict) and s.get("kind") == "team"), None)
    crowd = [str(x) for x in dict.fromkeys(([person] if person else []) + list(people or [])) if x]
    return {k: v for k, v in {"kind": verdict.get("kind"), "person": None if len(crowd) > 1 else person, "team": team,
                              "region": verdict.get("region"), "action": verdict.get("action") or "",
                              "people": crowd if len(crowd) > 1 else None}.items() if v}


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


FOCUS_KEYS = ("kind", "person", "team", "region", "action", "people")


def child_item(item: dict[str, Any], other: dict[str, Any], n: int) -> dict[str, Any]:
    focus = {k: other[k] for k in FOCUS_KEYS if other.get(k)}
    if len(focus.get("people") or []) > 1:
        focus.pop("person", None)              # another team's several moves: that team's story
    else:
        focus.pop("people", None)
    return {**item, "key": child_key(str(item.get("key") or ""), n), "parent": item.get("key"), "focus": focus}


# ── who a roster post names (desk/tick.py: may a later post's names join an open card?) ─────────────────
_FLAG = r"(?:[\U0001F1E6-\U0001F1FF]{2})"
_HANDLE = r"([^\W_][\w.\-]{1,19})"
_FLAG_THEN_NAME = re.compile(_FLAG + r"[ \t]*" + _HANDLE + r"(?=[ \t]*(?:\(|,|;|/|$))", re.M)
_NAME_THEN_FLAG = re.compile(r"(?<![\w@#])" + _HANDLE + r"[ \t]?" + _FLAG)


def post_people(item: dict[str, Any], verdict: dict[str, Any], *, flagged: bool = True) -> list[str]:
    """The people a roster post is about: its focus, else the verdict's person and other stories' people and
    (flagged) every name the post writes beside a flag ("🇹🇷 baha" on a line of its own, "autumn 🇦🇺,"), which
    catches a list triage cut short but also names the post only mentions."""
    focus = item.get("focus") if isinstance(item.get("focus"), dict) else {}
    if focus:
        names = list(focus.get("people") or []) + ([focus["person"]] if focus.get("person") else [])
    else:
        names = [s.get("name") for s in verdict.get("subjects") or [] if isinstance(s, dict) and s.get("kind") == "person"]
        names += [o.get("person") for o in verdict.get("others") or [] if isinstance(o, dict)]
        text = str(item.get("text") or "")
        own = re.split(r"\n\nQuoting @", text, maxsplit=1)[0]
        if flagged:
            names += [m.group(1) for m in _FLAG_THEN_NAME.finditer(own)] + [m.group(1) for m in _NAME_THEN_FLAG.finditer(own)]
    # "Fire Flux 🇹🇷 have signed" writes the team beside a flag too: a word of a team's name is not a person.
    teams = [s.get("name") for s in verdict.get("subjects") or [] if isinstance(s, dict) and s.get("kind") == "team"]
    teams += [focus.get("team")] + [o.get("team") for o in verdict.get("others") or [] if isinstance(o, dict)]
    team_words = {_flat(w) for t in teams if t for w in [t, *str(t).split()]}
    out: list[str] = []
    for n in names:
        n = str(n or "").strip()
        if len(n) >= 2 and _flat(n) not in team_words and all(_flat(n) != _flat(x) for x in out):
            out.append(n)
    return out


def missing_people(people: list[str], caption: str) -> list[str]:
    """The people a card's caption does not name yet."""
    return [p for p in people if not has_word(caption or "", p)]


def child_verdict(verdict: dict[str, Any], other: dict[str, Any], key: str) -> dict[str, Any]:
    """The parent's verdict about one other story: its kind and subjects; the post's certainty and score."""
    kind = other["kind"]
    out = {k: v for k, v in verdict.items() if k not in ("others",)}
    out.update({"key": key, "kind": kind, "subjects": list(other.get("subjects") or []), "region": other.get("region"),
                "reason": f"{other.get('action') or kind} (one of the stories in this post)"})
    if kind in ("STATEMENT", "REPORT", "GAME_UPDATE") and out.get("category") == "roster":
        out["category"] = {"STATEMENT": "official", "REPORT": "drama", "GAME_UPDATE": "update"}[kind]
    return out
