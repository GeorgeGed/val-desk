"""Relayed quotes on the board (round 3, ROUND3 contract 6). OWNER: intake.

A post triage marked `quote` (a quote a trusted aggregator relays, or since intake phase 7 a news account in its own
post) becomes a Quotes-tab draft instead of a news card: lane "quotes", category "quote", via "xquote", viaAccount
the aggregator or the news account, the Quote Desk card copy (news/relayquote.py) and two photos of the speaker.

One card per quote: items/<news.relayquote.quote_key> claims it (store.create), so the same quote relayed again,
reposted (RocketBullets posted lukxo on canezerra three times in 14 minutes) or retweeted joins the first card's
sources at no model cost. A quote the writer finds unusable is remembered the same way, so its reposts cost
nothing either.

One card per clip (intake phase 8): another account's excerpt of a clip that has a card joins that card. erafps
relayed lukxo on canezerra at 22:32 UTC on 17 Dec, RocketBullets a longer excerpt of the same clip 42 minutes later,
and the desk made two cards. cache/quoterecent lists the relayed-quote cards of the last 48 hours with what names
their clip (news/relayquote.py same_clip: the same speaker within a day, and the same clip post or video, or eight
words in a row both excerpts have). When nothing shows it but the speaker has a card that day, the desk's same-story
check (news/samestory.py, one haiku call) decides. The card keeps the excerpt the quote rules prefer, while George
has not touched it; a relay whose words cannot beat the card's joins it before any model call.
"""
from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any, Callable

from news import market as news_market
from news import relayquote
from news import samestory as news_samestory

from .drafts import (GENERIC_MARKET, get_extras, market_title, mutate_draft, new_draft, new_ids, put_draft,
                     set_extras, source_entry)
from .store import CACHE, DRAFTS, ITEMS
from .util import iso, parse_iso

if TYPE_CHECKING:  # pragma: no cover
    from .tick import Tick

LANE = "quotes"
VIA = "xquote"
CLAIM_STALE_S = 120
MAX_ATTEMPTS = 3
RECENT_DOC = "quoterecent"       # cache/quoterecent: {"cards": [entry], "at"}, the relayed-quote cards of 48 hours
RECENT_HOURS = 48
RECENT_MAX = 80                  # under 300 KB in one cache doc
SAME_ASK = 5                     # the most cards one same-story check is asked about
MAX_SOURCES = 8                  # as the tick's
TEXT_FIELDS = ("caption", "quoteFull", "quoteMode", "quoteTrimmable", "title", "holdReason", "quoteAbout",
               "quoteNotes")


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
    probe = _entry(t, lambda: relayquote.post_entry(item, verdict, idx=t.idx))
    match = _same_clip(t, probe) if probe else None
    if match and not relayquote.may_beat(probe, match) and _join(t, row_id, doc, key, match, card=None, via=via,
                                                                 entry=probe):
        return                                  # the words of a card at least as good: no model call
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
        if match and _join(t, row_id, doc, key, match, card=None, via=via, entry=probe):
            return                              # no card in its own words, but its clip has one
        reason = str(card.get("reason") or "not a usable quote")[:400]
        t.store.set(ITEMS, key, {"key": key, "lane": VIA, "status": "rejected", "reason": reason,
                                 "itemKey": item.get("key") or "", "detectedAt": iso(t.now)})
        if not _as_news(t, row_id, doc):
            doc.update(status="rejected", reason=reason)
            t.store.set(ITEMS, row_id, doc)
        return
    entry = _entry(t, lambda: relayquote.card_entry(card, item, idx=t.idx))
    match = _same_clip(t, entry, ask=(item, verdict)) if entry else None
    if match and _join(t, row_id, doc, key, match, card=card, via=via, entry=entry):
        return
    draft_id = store_quote(t, item, verdict, card, via=via, detected=doc.get("detectedAt"))
    t.store.set(ITEMS, key, {"key": key, "lane": VIA, "status": "drafted", "draftId": draft_id,
                             "title": card["byline"][:120], "itemKey": item.get("key") or "", "detectedAt": iso(t.now)})
    if entry:
        _remember(t, {**entry, "id": draft_id, "at": iso(t.now)})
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


def quote_sources(item: dict, via: str) -> list[dict]:
    """A relay's sources on its card: the post it quotes (unless the relay's own), the relay, the retweet."""
    quoted = item.get("quoted") if isinstance(item.get("quoted"), dict) else {}
    sources = []
    if quoted.get("url") and str(quoted.get("author") or "").lower() != str(via or "").lower():
        sources.append(source_entry(str(quoted.get("author") or ""), "x", str(quoted.get("url") or "")))
    sources.append(source_entry(str(item.get("author") or via), "x", str(item.get("url") or ""),
                                aggregator=str(item.get("author") or "").lower() == str(via or "").lower()))
    if item.get("via_url"):
        sources.append(source_entry(via, "x", str(item["via_url"]), aggregator=True))
    return sources


def quote_fields(item: dict, verdict: dict, card: dict, *, via: str) -> dict[str, Any]:
    """The draft's fields (the Quote Desk's quote fields, desk/ingest.py, plus via / viaAccount)."""
    line, url = _market()
    handle = card.get("handle") or ""
    person = card.get("person") or {}
    subject = {"kind": "person", "name": handle, "handle": person.get("handle") or handle or None,
               "team_code": person.get("team_code") or None, "flag": person.get("flag") or None,
               "verified": bool(person.get("flag_verified"))}
    sources = quote_sources(item, via)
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


# ── one card per clip (intake phase 8) ────────────────────────────────────────
def _entry(t: "Tick", fn: Callable[[], dict]) -> dict | None:
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - the clip check never stops a quote
        t.err("quote", exc)
        return None


def _fresh(entries: list, now: Any) -> list[dict]:
    cutoff = iso(now - timedelta(hours=RECENT_HOURS))
    keep = [e for e in entries if isinstance(e, dict) and e.get("id") and str(e.get("at") or "") >= cutoff]
    return sorted(keep, key=lambda e: str(e.get("at") or ""))[-RECENT_MAX:]


def recent_quotes(t: "Tick") -> list[dict]:
    """The relayed-quote cards of the last 48 hours. The first call after a deploy builds the list from the drafts."""
    doc = t.store.get(CACHE, RECENT_DOC)
    if doc is not None:
        return _fresh(list(doc.get("cards") or []), t.now)
    entries = []
    for d in t.store.query(DRAFTS, [("createdAt", ">=", iso(t.now - timedelta(hours=RECENT_HOURS)))]):
        if d.get("via") != VIA or not d.get("id"):
            continue
        extras = get_extras(t.desk, d["id"])
        quote = (extras.get("copy") or {}).get("quote") or {}
        card = {"handle": d.get("photoSubject"), "passage": quote.get("passage"), "words": quote.get("words"),
                "hold": d.get("holdReason"), "source": quote.get("source") or relayquote.source_of(d.get("caption")),
                "byline": d.get("title"), "caption": d.get("caption")}
        entry = _entry(t, lambda: relayquote.card_entry(card, extras.get("item") or {}, idx=t.idx))
        if entry:
            entries.append({**entry, "id": int(d["id"]), "at": d.get("createdAt")})
    entries = _fresh(entries, t.now)
    t.store.set(CACHE, RECENT_DOC, {"cards": entries, "at": iso(t.now)})
    return entries


def _remember(t: "Tick", entry: dict) -> None:
    entry = {k: v for k, v in entry.items() if k != "why"}
    if t.store.get(CACHE, RECENT_DOC) is None:
        recent_quotes(t)

    def fn(cur: dict | None) -> dict:
        entries = [e for e in (cur or {}).get("cards") or [] if int(e.get("id") or 0) != int(entry["id"])]
        return {"cards": _fresh(entries + [entry], t.now), "at": iso(t.now)}

    t.store.mutate(CACHE, RECENT_DOC, fn)


def _forget(t: "Tick", draft_id: Any) -> None:
    t.store.mutate(CACHE, RECENT_DOC, lambda cur: {**(cur or {}), "cards": [
        e for e in (cur or {}).get("cards") or [] if int(e.get("id") or 0) != int(draft_id or 0)]})


def _same_clip(t: "Tick", entry: dict, ask: tuple[dict, dict] | None = None) -> dict | None:
    """The recent card of this relay's clip, with "why", or None. Without `ask` (before the card is written) only the
    words count. With it, (item, verdict): when nothing shows the clip but the speaker has cards within the day, the
    same-story check is asked about them (one haiku call)."""
    if not entry.get("speaker"):
        return None
    try:
        mine = sorted((e for e in recent_quotes(t) if relayquote.near(entry, e)), key=lambda e: str(e.get("at") or ""),
                      reverse=True)
    except Exception as exc:  # noqa: BLE001 - never blocks a quote
        t.err("quote", exc)
        return None
    for e in mine:
        why = relayquote.same_clip(entry, e, words_only=ask is None)
        if why:
            return {**e, "why": why}
    if ask is None or not mine:
        return None
    item, verdict = ask
    cards = [{"id": int(e["id"]), "title": e.get("title") or "", "text": e.get("text") or "", "at": e.get("at")}
             for e in mine[:SAME_ASK]]
    match, why, spend, errors = news_samestory.same_story(t.claude_key(), item, verdict=verdict, cards=cards,
                                                          cfg=t.cfg())
    t.absorb(spend, errors)
    t.summary["sameChecks"] = int(t.summary.get("sameChecks") or 0) + 1
    hit = next((e for e in mine if int(e["id"]) == match), None) if match else None
    return {**hit, "why": "the same story: " + why if why else "the same story"} if hit else None


def _join(t: "Tick", row_id: str, doc: dict, key: str, match: dict, *, card: dict | None, via: str,
          entry: dict) -> bool:
    """This relay is the clip of card `match`: it joins the card's sources and makes no card. Its own card (when
    written) becomes the card's text if the quote rules prefer it (news/relayquote.py better) and George has not
    touched the card; a card that can be posted never turns into a held one. Two relays of one clip share the
    source the one names. False when the card is gone."""
    item = doc.get("item") or {}
    verdict = doc.get("verdict") or {}
    have = t._card({"draftId": match["id"]})
    if not have:
        _forget(t, match["id"])
        return False
    old_src = relayquote.source_of(have.get("caption"))
    new = quote_fields(item, verdict, card, via=via) if card is not None and relayquote.better(entry, match) else None
    if new and not relayquote.named(card.get("source")) and relayquote.named(old_src):
        new["caption"] = new["quoteFull"] = relayquote.with_source(new["caption"], old_src)
        new["holdReason"] = relayquote.drop_hold(new["holdReason"], relayquote.SOURCE_HOLD)
    if new and new["holdReason"] and not have.get("holdReason"):
        new = None
    fill = card["source"] if (new is None and card is not None and relayquote.named(card.get("source"))
                              and not relayquote.named(old_src)) else ""
    add = quote_sources(item, via)
    done = {"text": False, "fill": False}

    def fn(d: dict) -> dict | None:
        done.update(text=False, fill=False)     # a transaction may run this again: the last run decides
        out = dict(d)
        if new and t._untouched(d):
            out.update({k: new[k] for k in TEXT_FIELDS})
            out.update(viaAccount=via, itemKey=item.get("key") or "", sourceKey=item.get("source_key") or "",
                       sourcePostedAt=item.get("posted_at") or None, column="held" if new["holdReason"] else "unsorted",
                       rev=int(d.get("rev") or 1) + 1)
            done["text"] = True
        elif fill and t._untouched(d):
            out["caption"] = relayquote.with_source(str(d.get("caption") or ""), fill)
            out["quoteFull"] = relayquote.with_source(str(d.get("quoteFull") or out["caption"]), fill)
            out["holdReason"] = relayquote.drop_hold(d.get("holdReason"), relayquote.SOURCE_HOLD)
            if not out["holdReason"] and d.get("column") == "held":
                out["column"] = "unsorted"
            out["rev"] = int(d.get("rev") or 1) + 1
            done["fill"] = True
        have_src = [x for x in d.get("sources") or [] if isinstance(x, dict)]
        seen = {str(x.get("url") or "").lower() for x in have_src if x.get("url")}
        extra = [x for x in add if str(x.get("url") or "").lower() not in seen]
        if extra:
            out["sources"] = (have_src + extra)[:MAX_SOURCES]
        return out if (done["text"] or done["fill"] or extra) else None

    mutate_draft(t.desk, have["id"], fn)
    if done["text"] and card is not None and new is not None:
        quote = {k: card.get(k) for k in ("passage", "sentences", "words")}
        quote["source"] = relayquote.source_of(new["caption"])
        set_extras(t.desk, have["id"], {"copy": {"quote": quote, "choice": card.get("choice") or {}}, "item": item,
                                        "verdict": verdict})
    title = str((new or {}).get("title") if done["text"] else have.get("title") or "")
    doc.update(status="duplicate", draftId=have["id"],
               reason=f"Same clip as #{have['id']} ({match.get('why') or 'the same clip'}): {title}"[:400])
    if card is not None and not done["text"]:
        doc["foldedCaption"] = str(card.get("caption") or "")[:600]
    t.store.set(ITEMS, row_id, doc)
    t.store.set(ITEMS, key, {"key": key, "lane": VIA, "status": "drafted", "draftId": have["id"], "title": title[:120],
                             "itemKey": item.get("key") or "", "detectedAt": iso(t.now)})
    joined = {**match, "refs": list(dict.fromkeys([*(match.get("refs") or []), *(entry.get("refs") or [])]))[:40],
              "words": [*(entry.get("words") or []), *(match.get("words") or [])][:4],
              "by": list(dict.fromkeys([*(match.get("by") or []), *(entry.get("by") or [])])),
              "post": max(str(match.get("post") or ""), str(entry.get("post") or "")), "at": iso(t.now)}
    if done["text"]:
        joined.update({k: entry.get(k) for k in ("n", "gap", "title", "text")}, src=quote["source"])
    elif done["fill"]:
        joined["src"] = fill
    _remember(t, joined)
    t.summary["duplicates"] += 1
    t.summary["quoteJoins"] = int(t.summary.get("quoteJoins") or 0) + 1
    return True
