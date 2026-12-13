"""POST /ingest/quotes: the Quote Desk's daily cards become board drafts (DESIGN "Quote ingest").

{day, cards: [{id, speaker, text, vod, at, date, subjects, about, notes, photos: [b64 jpeg, b64 jpeg]}]}
-> {created, updated, unchanged, kept, failed}

Idempotent per card id (items/quote:<id> remembers the draft). A changed card updates its draft
only while George has not edited, moved or posted it. Photos (already 5:7) are stored card-size with a thumb.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from news import market as news_market

from . import images as img
from . import shrink
from .context import Desk
from .drafts import (GENERIC_MARKET, get_draft, market_title, mutate_draft, new_draft, new_ids, put_draft,
                     slot_with_bytes, source_entry)
from .ops import record_errors, set_lanes
from .store import ITEMS
from .util import iso, parse_iso, sha1, to_int

MAX_CARDS = 25
CARD_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
QUOTE_SCORE = 50
MAX_PHOTO = 4 * 1024 * 1024


def vod_with_time(vod: str, at: Any) -> str:
    """The VOD link with t=<seconds>s set through the query string (BOARD-CONTRACT §9.7)."""
    vod = str(vod or "").strip()
    if not vod:
        return ""
    if not re.match(r"^https?://", vod, re.I):
        vod = "https://" + vod.lstrip("/")
    seconds = max(0, to_int(at, 0))
    parts = urlsplit(vod)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "t"]
    query.append(("t", f"{seconds}s"))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def vod_lane(vod: str) -> str:
    return "twitch" if "twitch.tv" in (vod or "").lower() else "podcast"


def byline_title(text: str) -> str:
    for line in str(text or "").splitlines():
        line = line.strip()
        if line:
            line = line.replace("🎙️", "").replace("🎙", "").strip()
            return line[:-1].strip() if line.endswith(":") else line
    return ""


def _subjects(card: dict) -> tuple[list[dict], str, str]:
    subs, people, teams = [], [], []
    for s in card.get("subjects") or []:
        s = str(s or "").strip()
        if not s:
            continue
        if s.lower().startswith("team:"):
            name = s.split(":", 1)[1].strip()
            teams.append(name)
            subs.append({"kind": "team", "name": name})
        else:
            people.append(s)
            subs.append({"kind": "person", "name": s, "handle": s})
    first = people[0] if people else (teams[0] if teams else str(card.get("speaker") or ""))
    second = teams[0] if people and teams else (people[1] if len(people) > 1 else "")
    return subs, first, second


def _card_hash(card: dict) -> str:
    photos = [sha1(p if isinstance(p, str) else "") for p in card.get("photos") or []]
    keep = {k: card.get(k) for k in ("speaker", "text", "vod", "at", "date", "subjects", "about", "notes")}
    keep["photos"] = photos
    return sha1(json.dumps(keep, sort_keys=True, ensure_ascii=False, default=str))


def _decode_photos(card: dict) -> tuple[list[tuple[bytes, str]], list[str]]:
    out, problems = [], []
    for i, b64 in enumerate((card.get("photos") or [])[:2], start=1):
        if not isinstance(b64, str) or not b64:
            problems.append(f"photo {i} missing")
            continue
        if b64.startswith("data:") and "," in b64:
            b64 = b64.split(",", 1)[1]
        try:
            data = base64.b64decode(b64, validate=False)
        except (binascii.Error, ValueError):
            problems.append(f"photo {i} is not base64")
            continue
        mime = img.sniff(data)
        if mime not in ("image/jpeg", "image/png", "image/webp"):
            problems.append(f"photo {i} is not an image")
            continue
        if len(data) > MAX_PHOTO:
            problems.append(f"photo {i} is over 4 MB")
            continue
        out.append((data, mime))
    return out, problems


def _put_photos(desk: Desk, card_id: str, photos: list[tuple[bytes, str]],
                version: str = "") -> list[tuple[str, str | None]]:
    """Store the card's photos as a card-size full plus a thumb, so each crosses the connector in one answer.

    A changed card gets new keys (q/<card>-<hash>/<n>.jpg) so caches never mix them. A photo Pillow cannot
    read is kept as sent, with no thumb.
    """
    keys: list[tuple[str, str | None]] = []
    for n, (data, mime) in enumerate(photos[:2], start=1):
        cid = f"{card_id}-{version}" if version else card_id
        try:
            full, thumb = shrink.card(data)
        except Exception:  # noqa: BLE001 - keep the original rather than lose the photo
            key = img.quote_key(cid, n, mime)
            desk.images.put(key, data, mime)
            keys.append((key, None))
            continue
        key, tkey = img.quote_key(cid, n), img.quote_thumb_key(cid, n)
        desk.images.put(key, full, "image/jpeg")
        desk.images.put(tkey, thumb, "image/jpeg")
        keys.append((key, tkey))
    return keys


def _slots(keys: list[tuple[str, str | None]], v: int) -> dict:
    slots: dict[str, Any] = {"1": None, "2": None}
    for n, (key, tkey) in enumerate(keys[:2], start=1):
        slots[str(n)] = slot_with_bytes("quote", v, key, tkey)
    return slots


def _fields(desk: Desk, card: dict, now) -> dict:
    text = str(card.get("text") or "")
    vod = vod_with_time(card.get("vod") or "", card.get("at"))
    subs, first, second = _subjects(card)
    try:
        line, url = news_market.market_line("quote", "")
    except Exception:  # noqa: BLE001 - the generic line until the news port fills market_line
        line, url = GENERIC_MARKET
    if url and not re.match(r"^https?://", url):
        url = "https://" + url
    return {
        "category": "quote", "label": "QUOTE", "format": "two_image", "kind": "new",
        "caption": text, "quoteFull": text, "quoteMode": "full", "quoteTrimmable": True,
        "title": byline_title(text), "headline": "",
        "sources": [source_entry(str(card.get("speaker") or ""), vod_lane(vod), vod)],
        "subjects": subs, "photoSubject": first, "secondSubject": second, "score100": QUOTE_SCORE,
        "marketLine": line or "", "marketUrl": url or "", "marketTitle": market_title(line or ""),
        "detectedAt": iso(now), "sourcePostedAt": None,
        "quoteAbout": str(card.get("about") or "")[:500],
        "quoteNotes": [str(n)[:300] for n in (card.get("notes") or []) if n][:10],
        "quoteDay": str(card.get("date") or ""),
    }


def ingest_quotes(desk: Desk, body: Any) -> tuple[int, dict]:
    if not isinstance(body, dict) or not isinstance(body.get("cards"), list):
        return 400, {"error": "Send {day, cards: [...]}."}
    cards = body["cards"]
    if len(cards) > MAX_CARDS:
        return 413, {"error": f"At most {MAX_CARDS} cards per call."}
    now = desk.now()
    result = {"created": 0, "updated": 0, "unchanged": 0, "kept": 0, "failed": 0, "drafts": {}, "problems": []}
    for card in cards:
        try:
            _one(desk, card, now, result)
        except Exception as exc:  # noqa: BLE001 - one bad card never sinks the batch
            result["failed"] += 1
            cid = str((card or {}).get("id") or "?") if isinstance(card, dict) else "?"
            result["problems"].append(f"{cid}: {desk.error_text(exc)}")
    if result["problems"]:
        record_errors(desk, [{"source": "quotes", "error": p} for p in result["problems"][:10]], now)
    set_lanes(desk, {"quotes": f"Day {body.get('day') or '?'}: {result['created']} new, {result['updated']} updated, "
                               f"{result['unchanged'] + result['kept']} unchanged."}, now)
    return 200, result


def _one(desk: Desk, card: Any, now, result: dict) -> None:
    if not isinstance(card, dict) or not CARD_ID.match(str(card.get("id") or "")):
        result["failed"] += 1
        result["problems"].append("a card without a valid id")
        return
    if not str(card.get("text") or "").strip():
        result["failed"] += 1
        result["problems"].append(f"{card['id']}: no text")
        return
    card_id = str(card["id"])
    item_key = f"quote:{card_id}"
    digest = _card_hash(card)
    item = desk.store.get(ITEMS, item_key)
    if item is None:
        if not desk.store.create(ITEMS, item_key, {"key": item_key, "lane": "quote", "status": "creating",
                                                   "cardHash": digest, "detectedAt": iso(now)}):
            item = desk.store.get(ITEMS, item_key)
    if item is None or (not item.get("draftId") and _stale_create(item, now)):
        _create(desk, card, card_id, item_key, digest, now, result)
        return
    if not item.get("draftId"):
        result["unchanged"] += 1      # another call is creating it right now
        return
    draft_id = int(item["draftId"])
    result["drafts"][card_id] = draft_id
    if item.get("cardHash") == digest:
        result["unchanged"] += 1
        return
    doc = get_draft(desk, draft_id)
    if doc is None:
        _create(desk, card, card_id, item_key, digest, now, result)
        return
    if doc.get("edited") or doc.get("moved") or doc.get("column") != "unsorted" or doc.get("posting"):
        result["kept"] += 1
        desk.store.set(ITEMS, item_key, {**item, "cardHash": digest, "keptAt": iso(now)})
        return
    photos, problems = _decode_photos(card)
    keys = _put_photos(desk, card_id, photos, digest[:8])
    fields = _fields(desk, card, now)

    def fn(d: dict) -> dict | None:
        if d.get("edited") or d.get("moved") or d.get("column") != "unsorted" or d.get("posting"):
            return None
        d.update(fields)
        d["rev"] = int(d.get("rev") or 1) + 1
        if keys:
            v = int(d.get("imgV") or 1) + 1
            d["photos"] = _slots(keys, v)
            d["imgV"] = v
            d["imgMsg"] = ""
        d["cardHash"] = digest
        return d

    new = mutate_draft(desk, draft_id, fn)
    if new and new.get("cardHash") == digest:
        result["updated"] += 1
        desk.store.set(ITEMS, item_key, {**item, "cardHash": digest, "updatedAt": iso(now)})
    else:
        result["kept"] += 1
    result["problems"].extend(f"{card_id}: {p}" for p in problems)


def _stale_create(item: dict, now) -> bool:
    started = parse_iso(item.get("detectedAt"))
    return item.get("status") == "creating" and (started is None or (now - started).total_seconds() > 120)


def _create(desk: Desk, card: dict, card_id: str, item_key: str, digest: str, now, result: dict) -> None:
    photos, problems = _decode_photos(card)
    draft_id, story_id = new_ids(desk)
    slots = _slots(_put_photos(desk, card_id, photos), 1)
    fields = _fields(desk, card, now)
    doc = new_draft(draft_id=draft_id, story_id=story_id, now=now, lane="quote", column="unsorted",
                    itemKey=item_key, cardId=card_id, cardHash=digest, photos=slots,
                    imgMsg="" if photos else "No photo came with this quote card.", **fields)
    put_draft(desk, doc)
    desk.store.set(ITEMS, item_key, {"key": item_key, "lane": "quote", "status": "drafted", "draftId": draft_id,
                                     "cardHash": digest, "detectedAt": iso(now)})
    result["created"] += 1
    result["drafts"][card_id] = draft_id
    result["problems"].extend(f"{card_id}: {p}" for p in problems)
