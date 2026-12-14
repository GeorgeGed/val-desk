"""Same story, other words (round 2: "sometimes you're posting the same tweet twice"). OWNER: desk lane.

Drafts 181 and 182 (13 Dec 2026) were both Xipto Esports going to VCT Pacific Kickoff: "Xipto Esports are
reportedly back in VCT Pacific" (@RocketBullets) and "Xipto Esports qualified for VCT Pacific Kickoff 2027 by
winning the SEA Qualifier" (@valo2asia). Keys built from kind, subject and day miss a pair like that when the two
posts get different kinds. So before a post is written, one cheap haiku call compares it with the desk's cards of
the last 48 hours that share a person, a team or a region with it, and names the card it repeats, if any.
"""
from __future__ import annotations

import json
from typing import Any

from .claude import ClaudeError, call_tool
from .prefilter import split_title
from .types import DeskConfig, ErrorRow, RawItem, SpendRow

MAX_CARDS = 25
MAX_TOKENS = 300
POST_CHARS = 1500

SYSTEM = """You compare one new post from a VALORANT esports source with the news cards a desk already wrote in the last two days. Answer with the id of the card that reports the same story as the post, or 0 when no card does.

The same story: the same event about the same team, person or region, even in other words, from another source, in another language, with more or less detail, or first as a report and then as the official news. "Xipto Esports are reportedly back in VCT Pacific" and "Xipto Esports qualified for VCT Pacific Kickoff 2027 by winning the SEA Qualifier" are the same story. "RRQ have appointed pho as assistant coach" and "pho joins RRQ's staff for 2027" are the same story. "The Berlin Kickoff upper bracket is set" and "Riot revealed the EMEA Kickoff matchups in its draw show" are the same story: a draw, a bracket, seeding or opening matchups of one event in one region are one story. A round-up about several regions at once ("the Kickoff brackets for Americas, EMEA and Pacific are set") repeats the region cards: when a card already reports that announcement for one of its regions, answer that card's id.

Not the same story: a different event about the same team or person (a signing, then a benching; a bracket, then a match result; a trial, then the signing; an event's draw, then its dates or schedule), the same kind of event about another person or team, or the same announcement for another region.

When the input gives `focus`, the post carries several stories and only the one in focus counts: compare that story and ignore the rest of the post. Name a card only when you are sure it is the same event; otherwise answer 0."""

TOOL: dict[str, Any] = {
    "name": "same_story",
    "description": "The card that already reports this post's story, or 0.",
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "match": {"type": "integer", "minimum": 0, "description": "The card's id, or 0 when no card is the same story."},
            "reason": {"type": "string", "description": "One short sentence."},
        },
        "required": ["match", "reason"],
    },
}


def post_payload(item: RawItem, verdict: dict[str, Any] | None) -> dict[str, Any]:
    title, body = split_title(item)
    text = "\n".join(x for x in (title, body) if x).strip()
    v = verdict or {}
    names = [s.get("name") for s in v.get("subjects") or [] if isinstance(s, dict) and s.get("name")]
    out: dict[str, Any] = {"source": "@" + str(item.get("author") or "") if item.get("lane") == "x" else
                           str(item.get("author") or item.get("source_key") or ""),
                           "posted_at": item.get("posted_at") or None, "post": text[:POST_CHARS],
                           "triage": {"kind": v.get("kind"), "certainty": v.get("certainty"), "subjects": names,
                                      "region": v.get("region")}}
    focus = item.get("focus")
    if isinstance(focus, dict) and focus:
        out["focus"] = {k: focus.get(k) for k in ("kind", "person", "people", "team", "region", "action")
                        if focus.get(k)}
    return out


def same_story(api_key: str, item: RawItem, *, verdict: dict[str, Any] | None, cards: list[dict[str, Any]],
               cfg: DeskConfig) -> tuple[int | None, str, list[SpendRow], list[ErrorRow]]:
    """(the id of the card that already has this story or None, why, spend, errors). cards: the candidates,
    each {"id", "title", "text", "at"}. No candidates, no call."""
    cards = [c for c in cards or [] if isinstance(c, dict) and c.get("id")][:MAX_CARDS]
    if not cards or not api_key:
        return None, "", [], []
    cap = float(cfg.get("cap_usd") or 0)
    if cap and float(cfg.get("spent_today") or 0) >= cap:
        return None, "", [], [{"source": "claude", "error": f"daily Claude cap reached (${cap:.2f}); same-story check skipped"}]
    model = cfg.get("triage_model") or "claude-haiku-5-5"
    payload = {"post": post_payload(item, verdict),
               "cards": [{"id": int(c["id"]), "title": str(c.get("title") or "")[:140],
                          "text": str(c.get("text") or "")[:240], "at": c.get("at") or None} for c in cards]}
    try:
        out, meta = call_tool(api_key, model=model, system=SYSTEM, user=json.dumps(payload, ensure_ascii=False),
                              tool=TOOL, max_tokens=MAX_TOKENS)
    except ClaudeError as e:
        meta = getattr(e, "meta", None)
        spend: list[SpendRow] = [{"purpose": "same", "usd": meta["usd"], "n": 1}] if meta else []
        return None, "", spend, [{"source": "claude", "error": f"same-story check failed: {e}"}]
    try:
        match = int(out.get("match") or 0)
    except (TypeError, ValueError):
        match = 0
    ids = {int(c["id"]) for c in cards}
    why = str(out.get("reason") or "").strip()[:300]
    return (match if match in ids else None), why, [{"purpose": "same", "usd": meta["usd"], "n": 1}], []
