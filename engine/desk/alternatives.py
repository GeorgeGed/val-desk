"""What stands in before an arena or event frame (George, 19 Dec 2026: "the arena shots suck we need alternatives").

A slot the pick left on an arena or event frame (card_type "stage", src "stock") tries these first, in this order:
  (a) the story's own post image, when the post is an official account's own: a team, a player, Riot or the VCT,
      a league or an event (data/sources.json tier "official"). Never an aggregator's or a news account's, whose
      images carry other brands' graphics and watermarks; never a retweet, a video's frame, or media merged from a
      quoted post that is not official; a multi-game org's post only when it names VALORANT or the VCT (#423 was
      JDG's League of Legends roster post). One per card, and only a photograph of people: two or more faces
      YuNet finds (desk/facecrop.py), each POST_FACE_PX wide on the card and skin-toned, so a bracket, a schedule,
      a logo graphic or a drawn agent never stands in (YuNet reads a drawn Chamber at 0.92, the same as a face,
      and one face cannot be told from a drawing). Never on a results or stats card: those take their score from
      vlr.gg, and a post's graphic can show another (#465's "1-2").
  (b) the person's own photos: their banked Riot photos (desk/bank.py), any team or year, face-checked one-person
      crops only, never one the rotation or the other image already used. A person story that only had their
      team's logo card gets their face first and the logo second.
  (c) a team's logo card: photopick.logos_for_arenas, the card's own teams only (never the no-subject plan's).
  (d) team photos and the trophy lifts the lineup rule allows: news.photos.pick_photos already puts them before
      any frame (the one-person switch keeps everyone but the subject off that card).
  (e) the event's own art: its Liquipedia event page's logo as a card (assets/events/manifest.json), for a story
      that names the event (or a result from it), while the event is on. Behind news.photos.EVENT_ART_FRAMES, off:
      George, 20 Sep 2026, "never a plain graphic"; while it is off the arena follows the logo cards.
Only then the arena frame. Every card still ends with two images (George, 14 Dec 2026).

A post's image is fitted whole into the 5:7 slot on a blurred copy of itself (a centre crop would cut its words)
and stored with its bytes, like a logo card, so nothing waits for the Mac helper.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import threading
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from .context import Desk
from .store import CACHE
from .util import iso, safe_id

ENGINE = Path(__file__).resolve().parent.parent
ART_DIR = ENGINE / "assets" / "events"
SIZE = (1000, 1400)                     # the card's 5:7 slot, as the logo cards
THUMB = (360, 504)
MIN_SIDE = 600                          # a post image smaller than this on its long side is not worth a slot
MAX_BYTES = 15 * 1024 * 1024
HTTP_TIMEOUT = 10
UA = "val-desk/1.0 (VALORANT news desk)"
ART_BG = (15, 25, 35)                   # VALORANT's own dark (#0F1923): Liquipedia's darkmode logos are drawn for it
OFFICIAL = "official"
_MEDIA = re.compile(r"^https://pbs\.twimg\.com/media/[A-Za-z0-9_-]+")
_VALORANT = re.compile(r"valorant|\bvct\b|#val\b|\bvcl\b|champions tour", re.I)
_REGIONS = {"americas": r"americas?|amer", "pacific": r"pacific|apac", "emea": r"emea", "china": r"china|cn"}
POST_FACES = 2                          # photographed faces a post image needs: a photo of people (a team, a duo)
POST_FACE_PX = 40                       # each this wide or more on the 1000 px card the image is fitted into
POST_SKIN = 0.5                         # and at least half its middle skin-toned: drawn agents in grey or white are not
NO_POST_LANES = ("results", "stats")    # those cards take their score from vlr.gg, never from a post's graphic
# A card that states a score never takes a post's image either (coordinator, 19 Dec 2026: "a wrong scoreline isn't"
# acceptable): #465 said LEONES beat ELEVATE 2-0 beside @valesportsbr's "VITÓRIA" graphic reading YFP 1-2 LEO.
_SCORE = re.compile(r"(?<![\w.,:/$€£#])\d{1,2}\s?[-–—]\s?\d{1,2}(?![\w:/%])")
_MONTH_BEFORE = re.compile(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*$", re.I)
_MONTH_AFTER = re.compile(r"^\s*(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", re.I)
POST_VERDICTS = "postfaces"             # cache/postfaces: {"<post id>-<n>": {"faces", "ok", "at"}}, kept VERDICT_DAYS
VERDICT_DAYS = 30
_lock = threading.Lock()


def is_frame(c: Any) -> bool:
    """An arena or event frame: what every alternative here comes before."""
    return isinstance(c, dict) and (str(c.get("card_type") or c.get("cardType") or "") == "stage"
                                    or str(c.get("src") or "") == "stock")


# ── (a) the story's own post image ────────────────────────────────────────────
@lru_cache(maxsize=4)
def _source_rows(path: str) -> dict[str, dict]:
    try:
        rows = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    return {str(r.get("handle") or "").lstrip("@").lower(): r for r in rows if isinstance(r, dict) and r.get("handle")}


def sources() -> dict[str, dict]:
    """data/sources.json by lower-case handle."""
    return _source_rows(str(ENGINE / "data" / "sources.json"))


def post_media(item: Any, rows: dict[str, dict] | None = None) -> tuple[str, list[str]]:
    """(author, image urls) of an official account's own post, or ("", [])."""
    if not isinstance(item, dict) or str(item.get("lane") or "") != "x" or item.get("is_retweet"):
        return "", []
    rows = sources() if rows is None else rows
    author = str(item.get("author") or "").lstrip("@")
    row = rows.get(author.lower()) or {}
    if row.get("tier") != OFFICIAL:
        return "", []
    quoted = item.get("quoted")
    if isinstance(quoted, dict):
        qa = str(quoted.get("author") or "").lstrip("@").lower()
        if qa and qa != author.lower() and (rows.get(qa) or {}).get("tier") != OFFICIAL:
            return "", []               # the quoted post's media is merged into this one's (news/x.py tweet_media)
    if str(row.get("filter") or "") == "valorant" and not _VALORANT.search(str(item.get("text") or "")):
        return "", []
    urls = [str(u) for u in item.get("media") or [] if _MEDIA.match(str(u))]
    return author, urls[:4]


def post_id(item: dict) -> str:
    key = str(item.get("key") or "")
    return safe_id(key.split(":", 1)[1] if key.startswith("x:") else key, 40)


def fetch_image(url: str) -> bytes:
    """GET one image from X's CDN (the clips lane downloads from it on Cloud Run too). Tests replace this."""
    import requests  # noqa: PLC0415 - only a pick that needs a post image pays for the import

    r = requests.get(url, stream=True, timeout=HTTP_TIMEOUT, headers={"User-Agent": UA})
    try:
        if r.status_code != 200:
            raise OSError(f"HTTP {r.status_code}")
        buf = bytearray()
        for chunk in r.iter_content(chunk_size=256 * 1024):
            buf += chunk
            if len(buf) > MAX_BYTES:
                raise OSError("over the size cap")
        return bytes(buf)
    finally:
        r.close()


def _encode(im: Any, box: tuple[int, int]) -> bytes:
    from PIL import Image  # noqa: PLC0415

    im = im if im.size == box else im.resize(box, Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=88 if box == SIZE else 84, optimize=True, progressive=True)
    return buf.getvalue()


def fit_card(data: bytes) -> tuple[bytes, bytes]:
    """(full, thumb) JPEGs: the whole image fitted into 1000x1400 on a blurred, darker copy of itself. Raises when
    the bytes are not an image or the image is too small to fill a slot."""
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps  # noqa: PLC0415

    with Image.open(io.BytesIO(data)) as src:
        im = ImageOps.exif_transpose(src).convert("RGB")
    if max(im.size) < MIN_SIDE:
        raise ValueError(f"the image is only {im.width}x{im.height}")
    w, h = SIZE
    cover = max(w / im.width, h / im.height)
    bg = im.resize((max(w, round(im.width * cover)), max(h, round(im.height * cover))), Image.Resampling.LANCZOS)
    left, top = (bg.width - w) // 2, (bg.height - h) // 2
    bg = bg.crop((left, top, left + w, top + h)).filter(ImageFilter.GaussianBlur(40))
    bg = ImageEnhance.Brightness(bg).enhance(0.5)
    fit = min(w / im.width, h / im.height)
    fg = im.resize((round(im.width * fit), round(im.height * fit)), Image.Resampling.LANCZOS)
    bg.paste(fg, ((w - fg.width) // 2, (h - fg.height) // 2))
    return _encode(bg, SIZE), _encode(bg, THUMB)


def states_score(*texts: Any) -> bool:
    """A score in the words ("beat BBL 2-0", "take Lotus 13-6"); a date range ("14-16 January") is not one."""
    for t in texts:
        t = str(t or "")
        for m in _SCORE.finditer(t):
            if not (_MONTH_BEFORE.search(t[max(0, m.start() - 12):m.start()]) or
                    _MONTH_AFTER.match(t[m.end():m.end() + 6])):
                return True
    return False


def posts_allowed(doc: dict | None) -> bool:
    """A post's image may stand in on this card: never on a results or stats card, and never on one whose title,
    headline or copy states a score, since the post's graphic may show another (#465)."""
    doc = doc or {}
    if str(doc.get("lane") or "") in NO_POST_LANES:
        return False
    return not states_score(doc.get("title"), doc.get("headline"), doc.get("caption"))


def post_faces(data: bytes) -> int | None:
    """How many photographed faces a post's image shows: YuNet's faces (desk/facecrop.py) at least POST_FACE_PX wide
    once the image is fitted into the 1000x1400 card, whose middle (eyes to mouth) is at least POST_SKIN skin-toned
    (YCbCr). None when nothing could look (no detector, unreadable bytes): such an image is refused, never shown blind."""
    from PIL import Image, ImageChops, ImageOps  # noqa: PLC0415

    from . import facecrop  # noqa: PLC0415 - OpenCV loads only when a post image is looked at

    try:
        with Image.open(io.BytesIO(data)) as src:
            im = ImageOps.exif_transpose(src).convert("RGB")
    except Exception:  # noqa: BLE001 - not an image
        return None
    faces = facecrop.detect(im)
    if faces is None:
        return None
    scale = min(SIZE[0] / im.width, SIZE[1] / im.height)
    n = 0
    for f in faces:
        if f.score < facecrop.MIN_SCORE or f.w * scale < POST_FACE_PX:
            continue
        box = (max(0, int(f.x + f.w * 0.2)), max(0, int(f.y + f.h * 0.25)),
               min(im.width, int(f.x + f.w * 0.8)), min(im.height, int(f.y + f.h * 0.85)))
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        y, cb, cr = im.crop(box).convert("YCbCr").split()
        skin = ImageChops.multiply(ImageChops.multiply(y.point(lambda v: 255 if v > 30 else 0),
                                                       cr.point(lambda v: 255 if 135 <= v <= 180 else 0)),
                                   cb.point(lambda v: 255 if 85 <= v <= 135 else 0))
        if skin.histogram()[255] >= POST_SKIN * skin.width * skin.height:
            n += 1
    return n


def _verdict(desk: Desk, vid: str) -> dict | None:
    got = (desk.store.get(CACHE, POST_VERDICTS) or {}).get(vid)
    return got if isinstance(got, dict) else None


def _remember_verdict(desk: Desk, vid: str, faces: int, ok: bool) -> None:
    now = desk.now()

    def fn(cur: dict | None) -> dict:
        doc = {k: v for k, v in (cur or {}).items()
               if isinstance(v, dict) and _age_days(v.get("at"), now) < VERDICT_DAYS}
        doc[vid] = {"faces": int(faces), "ok": bool(ok), "at": iso(now)}
        return doc
    try:
        desk.store.mutate(CACHE, POST_VERDICTS, fn)
    except Exception:  # noqa: BLE001 - the image is only looked at again next time
        pass


def _age_days(at: Any, now: datetime) -> float:
    try:
        then = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
        return (now - then).total_seconds() / 86400
    except (TypeError, ValueError):
        return 1e9


def post_keys(pid: str, n: int) -> dict[str, str]:
    return {k: f"post/{safe_id(pid, 40)}-{int(n)}-{k}.jpg" for k in ("full", "thumb")}


def post_choice(desk: Desk, item: dict, n: int, subject: str = "") -> dict | None:
    """The post's n-th image as a slot choice with its bytes in the bucket (fetched, looked at and fitted once),
    else None: one with fewer than POST_FACES photographed faces is remembered as refused and never fetched again."""
    author, urls = post_media(item)
    pid = post_id(item) if author else ""
    if not pid or not 0 <= int(n) < len(urls):
        return None
    keys = post_keys(pid, n)
    vid = f"{pid}-{int(n)}"
    try:
        if not desk.images.exists(keys["full"]):      # stored only once it passed
            seen = _verdict(desk, vid)
            if seen is not None and not seen.get("ok"):
                return None
            data = fetch_image(urls[n])
            faces = post_faces(data)
            if faces is None:
                return None                             # nothing looked: tried again next time, never shown blind
            ok = faces >= POST_FACES
            _remember_verdict(desk, vid, faces, ok)
            if not ok:
                return None
            full, thumb = fit_card(data)
            desk.images.put(keys["full"], full, "image/jpeg")
            desk.images.put(keys["thumb"], thumb, "image/jpeg")
    except Exception:  # noqa: BLE001 - a post image that will not load is skipped; the next alternative stands
        return None
    return {"src": "post", "key": f"post:{pid}-{int(n)}", "card_type": "post", "subject": subject,
            "title": f"@{author}", "event": "", "owner": author, "url": urls[n], "thumb": "",
            "page": str(item.get("url") or ""), "gcs_key": keys["full"], "gcs_thumb": keys["thumb"],
            "label": f"@{author}'s post", "check": "post"}


def post_bytes(desk: Desk, rest: str, want: str) -> tuple[bytes, str] | None:
    """The stored bytes for option key post:<rest> (desk/photooptions.py)."""
    pid, _, n = str(rest or "").rpartition("-")
    if not pid or not n.isdigit():
        return None
    keys = post_keys(pid, int(n))
    return desk.images.get(keys.get(want) or keys["full"]) or desk.images.get(keys["full"])


# ── (b) the person's own banked photos ────────────────────────────────────────
CHOICE_KEYS = ("flickr_id", "url", "thumb", "owner", "shoot", "title", "event", "taken_at", "w", "h", "portrait",
               "frontal", "caption", "tier", "card_type")


def _used(uses: list[dict] | None) -> tuple[set[str], set[tuple[str, str]]]:
    keys, shoots = set(), set()
    for u in uses or []:
        keys.add(str(u.get("photo_key") or ""))
        shoots.add((str(u.get("subject") or "").lower(), str(u.get("shoot") or "")))
    return keys, shoots


def verified_person(doc: dict, name: Any) -> dict | None:
    """The card's own subject row for this person, when the desk verified who they are."""
    low = str(name or "").strip().lower()
    if not low:
        return None
    for s in doc.get("subjects") or []:
        if isinstance(s, dict) and s.get("kind") == "person" and s.get("verified") and \
                low in {str(s.get("handle") or "").lower(), str(s.get("name") or "").lower()}:
            return s
    return None


def own_photo(desk: Desk, doc: dict, handle: str, uses: list[dict] | None, other: dict | None,
              avoid: set[str] | None = None) -> dict | None:
    """(b): a banked one-person crop of this verified person, any team or year, face-checked under today's rails,
    never one the rotation used or the other image's photo or shoot."""
    from . import bank  # noqa: PLC0415 - bank imports the face rails

    sub = verified_person(doc, handle)
    if not sub:
        return None
    who = str(sub.get("handle") or sub.get("name") or handle)
    view = bank.View(desk, check=True)
    used_keys, used_shoots = _used(uses)
    other = other if isinstance(other, dict) else {}
    o_id = str(other.get("flickr_id") or other.get("flickrId") or "")
    o_shoot = str(other.get("shoot") or "")
    for p in view.photos(who):
        pid, shoot = str(p.get("flickr_id") or ""), str(p.get("shoot") or "")
        if not pid or str(p.get("card_type") or "") == "group" or pid in used_keys or pid in (avoid or set()):
            continue
        if (who.lower(), shoot) in used_shoots or pid == o_id or (shoot and shoot == o_shoot):
            continue
        choice = {**{k: p[k] for k in CHOICE_KEYS if k in p}, "src": "flickr", "subject": who}
        keys = view.keys(choice)
        if keys:
            return {**choice, "gcs_key": keys["full"], "gcs_thumb": keys["thumb"], "banked": True}
    return None


# ── (e) the event's own art ───────────────────────────────────────────────────
@lru_cache(maxsize=1)
def art_manifest() -> dict:
    try:
        return json.loads((ART_DIR / "manifest.json").read_text())
    except (OSError, ValueError):
        return {}


def art_rows() -> list[dict]:
    return [r for r in art_manifest().get("events") or [] if isinstance(r, dict) and r.get("key")]


def art_row(key: str) -> dict | None:
    key = str(key or "").upper()
    return next((r for r in art_rows() if str(r["key"]).upper() == key), None)


def region_of(text: str) -> str:
    found = {r for r, words in _REGIONS.items() if re.search(rf"\b(?:{words})\b", text, re.I)}
    return found.pop() if len(found) == 1 else ""


# The league an official league account posts for (data/sources.json, tier official): @vctpacific's clip from
# "the Last Chance Qualifier" is the Pacific LCQ (#524).
_LEAGUE_ACCOUNTS = {"vctpacific": "pacific", "vct_emea": "emea", "valesportsbr": "americas"}


@lru_cache(maxsize=1)
def _field_regions() -> dict[str, str]:
    """Team name (lower case) -> league, for the 2027 Kickoff field (data/kickoff_field_2027.json), which holds
    teams the roster has no row for (LEONES, #468)."""
    try:
        rows = json.loads((ENGINE / "data" / "kickoff_field_2027.json").read_text("utf-8")).get("teams") or []
    except (OSError, ValueError, AttributeError):
        return {}
    return {str(r.get("name") or "").strip().lower(): str(r.get("region") or "") for r in rows
            if isinstance(r, dict) and r.get("name") and r.get("region")}


def card_league(doc: dict) -> str:
    """A card's league when neither the roster nor its words name one: its teams' league in the 2027 Kickoff field,
    else the official league account it came from. "" when they say nothing or disagree."""
    names = [doc.get("photoSubject"), doc.get("secondSubject")]
    names += [s.get("name") for s in doc.get("subjects") or [] if isinstance(s, dict) and s.get("kind") == "team"]
    found = {_field_regions().get(str(n or "").strip().lower(), "") for n in names} - {""}
    if not found:
        found = {_LEAGUE_ACCOUNTS.get(str(s.get("who") or "").lower(), "") for s in doc.get("sources") or []
                 if isinstance(s, dict)} - {""}
    return found.pop() if len(found) == 1 else ""


_KIND_ORDER = {"lcq": 0, "masters": 1, "event": 2, "kickoff": 3, "vct": 4}


def art_for(texts: list[Any], region: str = "", now: datetime | None = None) -> dict | None:
    """The manifest row for the event the words name, while it is on: an LCQ or a Kickoff needs its league (named in
    the words, else the card's own), Masters its city, other events their own words. None when nothing matches."""
    text = " ".join(str(t or "") for t in texts if t)
    if not text.strip():
        return None
    named = region_of(text)
    day = (now.date().isoformat() if now else "")
    rows = sorted(art_rows(), key=lambda r: _KIND_ORDER.get(str(r.get("kind")), 9))
    for r in rows:
        if day and str(r.get("until") or "9999") < day or day and str(r.get("from") or "") > day:
            continue
        kind, league = str(r.get("kind") or ""), str(r.get("region") or "")
        in_league = (named or region) == league
        if kind == "lcq" and re.search(r"\blcq\b|last chance", text, re.I) and in_league:
            return r
        if kind == "kickoff" and re.search(r"\bkick-?off\b", text, re.I) and in_league:
            return r
        if kind in ("masters", "event", "vct") and r.get("words") and re.search(str(r["words"]), text, re.I):
            return r
    return None


def art_card(data: bytes, bg: tuple[int, int, int] = ART_BG) -> tuple[bytes, bytes]:
    """(full, thumb) JPEGs: an event's logo (a transparent PNG) on VALORANT's dark, its middle at 40% of the
    height so a results card's type sits under it (desk/graphics.py: textTop 0.68 for logo and art cards)."""
    from PIL import Image  # noqa: PLC0415

    with Image.open(io.BytesIO(data)) as src:
        logo = src.convert("RGBA")
    w, h = SIZE
    box_w, box_h = 840, 520
    s = min(box_w / logo.width, box_h / logo.height)
    logo = logo.resize((max(1, round(logo.width * s)), max(1, round(logo.height * s))), Image.Resampling.LANCZOS)
    card = Image.new("RGB", SIZE, bg)
    card.paste(logo, ((w - logo.width) // 2, round(h * 0.40 - logo.height / 2)), logo)
    return _encode(card, SIZE), _encode(card, THUMB)


def art_bytes(key: str, kind: str = "full") -> bytes | None:
    """The card's JPEG from the pack: full (1000x1400), thumb (360x504) made from it."""
    row = art_row(key)
    if not row:
        return None
    try:
        full = (ART_DIR / str(row["file"])).read_bytes()
    except (OSError, KeyError):
        return None
    if kind != "thumb":
        return full
    from PIL import Image  # noqa: PLC0415

    with Image.open(io.BytesIO(full)) as im:
        return _encode(im.convert("RGB"), THUMB)


def art_keys(desk: Desk, key: str) -> dict[str, str] | None:
    """{"full", "thumb"} in the bucket for this event's card, put there on first use."""
    row = art_row(key)
    data = art_bytes(key) if row else None
    if not data:
        return None
    v = hashlib.sha1(data).hexdigest()[:10]
    code = safe_id(row["key"], 40)
    out = {k: f"art/{code}-{v}-{k}.jpg" for k in ("full", "thumb")}
    with _lock:
        if not desk.images.exists(out["full"]):
            desk.images.put(out["full"], data, "image/jpeg")
            desk.images.put(out["thumb"], art_bytes(key, "thumb") or data, "image/jpeg")
    return out


def art_on() -> bool:
    """news.photos.EVENT_ART_FRAMES, read when asked (George's "never a plain graphic": off)."""
    from news import photos as news_photos  # noqa: PLC0415

    return bool(news_photos.EVENT_ART_FRAMES)


def art_choice(desk: Desk, key: str) -> dict | None:
    """The event's art card as a slot choice, while EVENT_ART_FRAMES is on; else None."""
    if not art_on():
        return None
    row = art_row(key)
    keys = art_keys(desk, key) if row else None
    if not keys:
        return None
    name = str(row.get("name") or row["key"])
    return {"src": "art", "key": f"art:{row['key']}", "card_type": "art", "subject": f"event:{name}",
            "title": name, "event": name, "owner": "", "url": str(row.get("url") or ""), "thumb": "",
            "page": str(row.get("page") or ""), "gcs_key": keys["full"], "gcs_thumb": keys["thumb"],
            "label": name, "check": "event"}


def art_texts(doc: dict, copy: dict | None = None, item: dict | None = None, extras: dict | None = None) -> list[str]:
    """The words an event's art is matched on: the card's own, its post's, a result's or a clip's event."""
    out = [doc.get("title"), doc.get("headline"), doc.get("caption")]
    if isinstance(copy, dict):
        out += [copy.get("caption"), copy.get("headline")]
    if isinstance(item, dict):
        out.append(item.get("text"))
    result = doc.get("result")
    if isinstance(result, dict):
        out.append(result.get("event"))
    clip = (extras or {}).get("clip") if isinstance(extras, dict) else None
    if isinstance(clip, dict):
        out.append(clip.get("event"))
    return [str(t) for t in out if t]


# ── the chain on a pick ───────────────────────────────────────────────────────
def _key(c: Any) -> str:
    from .photoinfo import option_key  # noqa: PLC0415

    return option_key(c) if isinstance(c, dict) else ""


def _swap_in(out: dict, cands: list, slot_key: str, choice: dict, why: str) -> None:
    old = out.get(slot_key)
    if isinstance(old, dict):
        cands.insert(0, old)                            # the frame stays for New photo
    out[slot_key] = {**choice, "why": why}


def _slot_person(doc: dict, args: dict, slot_key: str) -> str:
    """Whose photo a slot is: slot 1 the card's primary, slot 2 its second subject (else the primary)."""
    if slot_key == "slot1":
        return str(args.get("primary") or "")
    return str(args.get("second") or args.get("primary") or "")


def before_logos(desk: Desk, doc: dict, pick: dict, args: dict, item: dict | None, uses: list[dict] | None = None,
                 subject: str = "") -> dict:
    """(b) the person's own banked photo, then (a) the official post's own image, on the pick's frames (and a
    person story's logo card gives way to the person's face). Runs before photopick.logos_for_arenas."""
    out = dict(pick or {})
    cands = [c for c in out.get("candidates") or [] if isinstance(c, dict)]
    primary = str(args.get("primary") or "")
    # (b) a story about one verified person whose first image is not them (their team's logo, a frame)
    first = out.get("slot1")
    if verified_person(doc, primary) and (first is None or is_frame(first) or str((first or {}).get("src")) == "logo"):
        got = own_photo(desk, doc, primary, uses, out.get("slot2"))
        if got:
            second = out.get("slot2")
            if isinstance(first, dict) and not is_frame(first) and (second is None or is_frame(second)):
                if isinstance(second, dict):
                    cands.insert(0, second)
                out["slot2"] = first                    # the logo card moves to image 2
            elif isinstance(first, dict):
                cands.insert(0, first)
            out["slot1"] = {**got, "why": f"{got['subject']}'s own banked photo instead of an event frame"}
    for slot_key in ("slot1", "slot2"):
        c = out.get(slot_key)
        if not is_frame(c):
            continue
        who = _slot_person(doc, args, slot_key)
        if who and verified_person(doc, who):
            got = own_photo(desk, doc, who, uses, out.get("slot2" if slot_key == "slot1" else "slot1"))
            if got:
                _swap_in(out, cands, slot_key, got, f"{got['subject']}'s own banked photo instead of an event frame")
    # (a) the official post's own image: one per card, never on a results or stats card
    author, urls = post_media(item) if posts_allowed(doc) else ("", [])
    if author and not any(str((out.get(s) or {}).get("src")) == "post" for s in ("slot1", "slot2")):
        frames = [s for s in ("slot1", "slot2") if is_frame(out.get(s))]
        plan = bool(args.get("note"))
        if frames:
            got = post_choice(desk, item, 0, subject or str(doc.get("photoSubject") or ""))
            if got:
                why = f"@{author}'s own post image instead of an event frame"
                if plan and frames == ["slot2"] and isinstance(out.get("slot1"), dict):
                    # A card with no subject of its own: the post is the story, the plan's pick goes second.
                    cands.insert(0, out["slot2"])
                    out["slot2"] = out["slot1"]
                    out["slot1"] = {**got, "why": why}
                else:
                    _swap_in(out, cands, frames[0], got, why)
    out["candidates"] = cands
    return out


def after_logos(desk: Desk, doc: dict, pick: dict, texts: list[str], region: str = "",
                now: datetime | None = None) -> dict:
    """(e) the event's own art on a frame the logo cards left, one per card, while EVENT_ART_FRAMES is on."""
    out = dict(pick or {})
    if not art_on():
        return out
    frames = [s for s in ("slot1", "slot2") if is_frame(out.get(s))]
    if not frames or any(str((out.get(s) or {}).get("src")) == "art" for s in ("slot1", "slot2")):
        return out
    row = art_for(texts, region or card_league(doc), now)
    got = art_choice(desk, row["key"]) if row else None
    if not got:
        return out
    cands = [c for c in out.get("candidates") or [] if isinstance(c, dict)]
    _swap_in(out, cands, frames[0], got, f"{got['title']}'s own art instead of an event frame")
    out["candidates"] = cands
    return out


def for_empty_slot(desk: Desk, doc: dict, slot_no: str, idx: Any = None, *, phase: str,
                   region: str = "") -> dict | None:
    """photojobs.event_fallback's alternatives for one empty slot: phase "before" the logo card is (b) and (a),
    phase "after" it (e). Never what the card shows, refused or already showed."""
    from .drafts import get_extras  # noqa: PLC0415
    from .photojobs import excluded_ids, recent_uses  # noqa: PLC0415 - photojobs calls this module

    photos = doc.get("photos") or {}
    other = photos.get("2" if str(slot_no) == "1" else "1") or None
    skip = excluded_ids(doc) | {_key(other)}
    try:
        extras = get_extras(desk, doc["id"]) or {} if doc.get("id") is not None else {}
    except Exception:  # noqa: BLE001 - without extras the card's own words still match an event
        extras = {}
    item = extras.get("item") if isinstance(extras.get("item"), dict) else None
    if phase == "before":
        subs = doc.get("slotSubjects") or {}
        who = str(subs.get(str(slot_no)) or "") or \
            (str(doc.get("secondSubject") or "") if str(slot_no) == "2" else "") or str(doc.get("photoSubject") or "")
        if who and verified_person(doc, who):
            try:
                uses = recent_uses(desk, desk.now())
            except Exception:  # noqa: BLE001 - the card's own refusals still hold
                uses = []
            got = own_photo(desk, doc, who, uses, other if isinstance(other, dict) else None, skip)
            if got and str(got.get("flickr_id")) not in skip:
                return {**got, "why": f"{got['subject']}'s own banked photo: nothing else of the card's own was left"}
        author, urls = post_media(item) if posts_allowed(doc) else ("", [])
        if author and str((other or {}).get("src")) != "post":
            for n in range(len(urls)):
                if f"post:{post_id(item)}-{n}" in skip:
                    continue
                got = post_choice(desk, item, n, str(doc.get("photoSubject") or ""))
                if got:
                    return {**got, "why": f"@{author}'s own post image: nothing of the card's own was left"}
        return None
    if not art_on() or str((other or {}).get("src")) == "art":
        return None
    row = art_for(art_texts(doc, extras.get("copy"), item, extras), region or card_league(doc), desk.now())
    if not row or f"art:{row['key']}" in skip:
        return None
    got = art_choice(desk, row["key"])
    return {**got, "why": f"{got['title']}'s own art: nothing of the card's own was left"} if got else None
