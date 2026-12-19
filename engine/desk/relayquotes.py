"""Relayed quotes on the board (round 3, ROUND3 contract 6). OWNER: intake.

A post triage marked `quote` (a quote a trusted aggregator relays, or since intake phase 7 a news account in its own
post) becomes a Quotes-tab draft instead of a news card: lane "quotes", category "quote", via "xquote", viaAccount
the aggregator or the news account, the Quote Desk card copy (news/relayquote.py) and two photos of the speaker.

One card per quote: items/<news.relayquote.quote_key> claims it (store.create), so the same quote relayed again,
reposted (RocketBullets posted lukxo on canezerra three times in 14 minutes) or retweeted joins the first card's
sources at no model cost. A quote the writer finds unusable is remembered the same way, so its reposts cost
nothing either.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from news import market as news_market
from news import relayquote

from .drafts import GENERIC_MARKET, market_title, new_draft, new_ids, put_draft, source_entry
from .store import ITEMS
from .util import iso, parse_iso

if TYPE_CHECKING:  # pragma: no cover
    from .tick import Tick

LANE = "quotes"
VIA = "xquote"
CLAIM_STALE_S = 120
MAX_ATTEMPTS = 3


def _market() -> tuple[str, str]:
    try:
        line, url = news_market.market_line("quote", "")
    except Exception:  # noqa: BLE001 - the generic line until the news port fills market_line
        line, url = GENERIC_MARKET
    if url and not url.startswith("http"):
        url = "https://" + url
    return line or GENERIC_MARKET[0], url or GENERIC_MARKET[1]


def _claim(t: "Tick", key: str, item: dict) -> dict | None:
    """None when this tick owns the quote now; else the claim another post made first."""
    data = {"key": key, "lane": VIA, "status": "creating", "itemKey": item.get("key") or "", "detectedAt": iso(t.now)}
    if t.store.create(ITEMS, key, data):
        return None
    have = t.store.get(ITEMS, key) or {}
    started = parse_iso(have.get("detectedAt"))
    if have.get("status") == "creating" and (started is None or (t.now - started).total_seconds() > CLAIM_STALE_S):
        t.store.set(ITEMS, key, data)          # a claim left by a tick that died: take it over
        return None
    return have


def draft_quote(t: "Tick", row_id: str, doc: dict) -> None:
    """Draft one relayed quote (doc = the stored item row: item, verdict, status)."""
    item = doc.get("item") or {}
    verdict = doc.get("verdict") or {}
    via = item.get("via_account") or relayquote_via(item, t.cfg().get("trusted_aggregators") or [])
    key = relayquote.quote_key(item, verdict)
    have = _claim(t, key, item)
    if have is not None:
        if have.get("draftId"):
            t._fold(doc, {"draftId": have["draftId"], "title": have.get("title") or ""},
                    why=f"Same quote as #{have['draftId']}: {have.get('title') or ''}".strip())
        elif have.get("status") == "rejected":
            if not _as_news(t, row_id, doc):
                doc.update(status="rejected", reason=str(have.get("reason") or "not a usable quote")[:400])
                t.store.set(ITEMS, row_id, doc)
        return                                  # "creating": another post of it is being written right now
    try:
        card, spend, errors = relayquote.write_relayed_quote(t.claude_key(), item, verdict, idx=t.idx,
                                                             cfg=t.news_cfg())
    except Exception as exc:  # noqa: BLE001 - one bad post never stops the tick's other drafts
        card, spend, errors = {"ok": False, "retry": True, "reason": t.err("quote", exc)}, [], []
    t.absorb(spend, errors)
    if not card.get("ok"):
        if card.get("retry"):
            t.store.delete(ITEMS, key)          # a failed call or the cap: the next tick tries again
            doc["attempts"] = int(doc.get("attempts") or 0) + 1
            doc["lastError"] = str(card.get("reason") or "")[:300]
            if doc["attempts"] >= MAX_ATTEMPTS:
                doc.update(status="failed", reason=f"Could not write this quote after {MAX_ATTEMPTS} tries.")
            t.store.set(ITEMS, row_id, doc)
            return
        reason = str(card.get("reason") or "not a usable quote")[:400]
        t.store.set(ITEMS, key, {"key": key, "lane": VIA, "status": "rejected", "reason": reason,
                                 "itemKey": item.get("key") or "", "detectedAt": iso(t.now)})
        if not _as_news(t, row_id, doc):
            doc.update(status="rejected", reason=reason)
            t.store.set(ITEMS, row_id, doc)
        return
    draft_id = store_quote(t, item, verdict, card, via=via, detected=doc.get("detectedAt"))
    t.store.set(ITEMS, key, {"key": key, "lane": VIA, "status": "drafted", "draftId": draft_id,
                             "title": card["byline"][:120], "itemKey": item.get("key") or "", "detectedAt": iso(t.now)})
    doc.update(status="drafted", draftId=draft_id)
    t.store.set(ITEMS, row_id, doc)
    if item.get("source_key"):
        t.used_sources[item["source_key"]] = t.used_sources.get(item["source_key"], 0) + 1


def _as_news(t: "Tick", row_id: str, doc: dict) -> bool:
    """A post that is news without its quote (S1Mon's "VCT CN, I'm coming!" with his old teammates' new teams, 16 Dec:
    four English words of quote) drafts as a news card when no quote card can be made from it. False otherwise."""
    verdict = doc.get("verdict") or {}
    if not verdict.get("quote_news"):
        return False
    doc["verdict"] = {**verdict, "quote": False, "quote_news": False}
    t._draft_one({**doc, "_id": row_id})
    return True


def relayquote_via(item: dict, aggregators: list[str]) -> str:
    """The account that relayed the quote: the aggregator that retweeted it, else the post's own author (the
    aggregator or the news account)."""
    from news.triage import via_aggregator
    return via_aggregator(item, aggregators) or str(item.get("author") or "")


def quote_fields(item: dict, verdict: dict, card: dict, *, via: str) -> dict[str, Any]:
    """The draft's fields (the Quote Desk's quote fields, desk/ingest.py, plus via / viaAccount)."""
    line, url = _market()
    handle = card.get("handle") or ""
    person = card.get("person") or {}
    subject = {"kind": "person", "name": handle, "handle": person.get("handle") or handle or None,
               "team_code": person.get("team_code") or None, "flag": person.get("flag") or None,
               "verified": bool(person.get("flag_verified"))}
    quoted = item.get("quoted") if isinstance(item.get("quoted"), dict) else {}
    sources = []
    if quoted.get("url") and str(quoted.get("author") or "").lower() != str(via or "").lower():
        sources.append(source_entry(str(quoted.get("author") or ""), "x", str(quoted.get("url") or "")))
    sources.append(source_entry(str(item.get("author") or via), "x", str(item.get("url") or ""),
                                aggregator=str(item.get("author") or "").lower() == str(via or "").lower()))
    if item.get("via_url"):
        sources.append(source_entry(via, "x", str(item["via_url"]), aggregator=True))
    hold = str(card.get("hold") or "")
    return {
        "category": "quote", "label": "QUOTE", "format": "two_image", "kind": "new", "via": VIA, "viaAccount": via,
        "caption": card["caption"], "quoteFull": card["caption"], "quoteMode": "full", "quoteTrimmable": True,
        "title": card["byline"][:160], "headline": str(verdict.get("headline") or "")[:140],
        "sources": sources, "subjects": [subject], "photoSubject": handle, "secondSubject": handle,
        "score100": relayquote.QUOTE_SCORE, "holdReason": hold, "certainty": "confirmed", "eventKind": "QUOTE",
        "marketLine": line, "marketUrl": url, "marketTitle": market_title(line),
        "quoteAbout": str(card.get("topic") or "")[:200], "quoteNotes": [str(n)[:300] for n in card.get("notes") or []],
    }


def store_quote(t: "Tick", item: dict, verdict: dict, card: dict, *, via: str, detected: str | None) -> int:
    fields = quote_fields(item, verdict, card, via=via)
    draft_id, story_id = new_ids(t.desk)
    doc = new_draft(draft_id=draft_id, story_id=story_id, now=t.now, lane=LANE,
                    column="held" if fields["holdReason"] else "unsorted", itemKey=item.get("key") or "",
                    sourceKey=item.get("source_key") or "", sourcePostedAt=item.get("posted_at") or None,
                    detectedAt=detected or iso(t.now), **fields)
    put_draft(t.desk, doc, {"copy": {"quote": {k: card.get(k) for k in ("passage", "sentences", "words", "source")},
                                     "choice": card.get("choice") or {}}, "item": item, "verdict": verdict,
                            "candidates": [], "photoNotes": []})
    handle = fields["photoSubject"]
    t._photos_for(doc, {"event": {"person": handle}, "photo_subject": handle, "second_subject": handle,
                        "subjects": fields["subjects"]}, item)
    t.summary["drafted"] += 1
    if fields["holdReason"]:
        t.summary["held"] += 1
    return draft_id
