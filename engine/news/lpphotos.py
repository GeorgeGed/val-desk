"""A person's photo from their own VALORANT Liquipedia page: the fallback before any arena frame.

George, 20 Sep 2026: "i told you always we need flickr or liquipedia images only as a fallback - never a
plain graphic"; Liquipedia photos are allowed for publishing (liquipedia-photos-allowed). Ported from the
Quote Desk (worker/hermes_images/liquipedia.py and identity.photo_is_valorant_era), with its rules:

  - only the person's OWN VALORANT page: an infobox for a person (player, coach, caster...) whose id (or
    ids, or Twitch) is this handle, whose country is the roster's verified flag, and whose name is the
    roster's real name when both are known. A person the roster does not know (a Thai qualifier squad, say)
    needs the story's team in the file name or on the page, and a flag or a team: never a bare handle;
  - never a file whose own name places it at another game's event or before 2020 (Subroza's "BLAST Pro
    Series Copenhagen 2019" on a VALORANT card: "why are you taking them from when he played cs?");
  - never a file under 480 px wide (the Mac helper would have to enlarge it past 2.5x for a 1000 px card).

Why it matters here: Riot's vctpacific account uploads 2026 frames with no caption and no tags (DSC_3129),
filed only by match album, so no Pacific 2026 player can be verified on Flickr; Liquipedia's editors name
those same Riot photos ("Xipto Canady at VCT Pacific Stage 2 2026.jpg").

Liquipedia's terms ask for a real User-Agent, gzip, one request every two seconds and caching. One lookup
is two requests however many people it covers (pages, then image URLs, 50 titles each); answers are cached
by the caller for 14 days, and a failed lookup is never cached.

Through the relay (photos lane, round 2): Liquipedia refused Cloud Run with 429 on 14 Dec 2026, so when
RELAY_URL and RELAY_KEY are set every request goes through the val-desk-relay Worker on Cloudflare
(news/relay.py), which sends the same User-Agent and asks for gzip. The pacing and the 30-minute pause
after a 429 or 403 are unchanged, and one clock paces every Liquipedia request this process makes (the
API and the photo downloads of desk/photofetch.py alike).
"""
from __future__ import annotations

import gzip
import json
import os
import re
import time
import unicodedata
import urllib.parse
from pathlib import Path
from typing import Any, Callable

import requests

from . import relay
from .types import PhotoChoice

API = "https://liquipedia.net/valorant/api.php"
USER_AGENT = os.environ.get("LIQUIPEDIA_UA") or "val-desk/1.0 (VALORANT news desk photo lookup)"
PAUSE_S = 2.1
# Liquipedia answered 429 to Cloud Run on 14 Dec 2026 (00:42 UTC). Every pick used to ask again; after a 429
# or 403 the desk now leaves Liquipedia alone for 30 minutes (per instance), so the shared Google egress
# that lp-relay also uses is not pushed toward a block.
REFUSED_COOLDOWN_S = 1800.0
_refused_until = {"t": 0.0}


def refused_pause_left() -> float:
    """Seconds left of the pause after Liquipedia refused us (0 when lookups may run)."""
    return max(0.0, _refused_until["t"] - time.monotonic())


def clear_refused_pause() -> None:
    _refused_until["t"] = 0.0


def note_refusal(status: int) -> None:
    """Liquipedia answered `status`: a 429 or 403 starts the 30-minute pause (photo downloads report here too)."""
    if int(status or 0) in (403, 429):
        _refused_until["t"] = time.monotonic() + REFUSED_COOLDOWN_S


_shared_last = {"t": None}


def pace_shared(sleep: Callable[[float], None] | None = None, clock: Callable[[], float] = time.monotonic) -> None:
    """Wait until PAUSE_S after this process's last real Liquipedia request, then count this one."""
    last = _shared_last["t"]
    if last is not None:
        wait = last + PAUSE_S - clock()
        if wait > 0:
            (sleep or _sleep)(wait)
    _shared_last["t"] = clock()


CACHE_DAYS = 14
MIN_WIDTH = 480
MAX_TITLES = 50
VALORANT_FIRST_YEAR = 2020
TIMEOUT_S = 20.0

OTHER_GAME_EVENTS = re.compile(
    r"\b(?:blast|iem|intel\s+extreme|esl\s+(?:one|pro)|dreamhack|katowice|cologne|starladder|pgl|"
    r"eleague|epicenter|faceit\s+major|csgo|cs:?go|cs2|counter[-\s]?strike|overwatch|owl|league\s+of\s+legends|"
    r"lcs|lec|worlds|dota|ti\d|apex\s+legends|rocket\s+league|fortnite)\b",
    re.I,
)
_PERSON_BOX = re.compile(r"\{\{\s*Infobox[ _](?:player|commentator|person|coach|talent|streamer|caster)\b", re.I)
_EVENT_IN_FILE = re.compile(r"\bat\s+(.+)$", re.I)

# The quote desk's table (valbot-n8n/code/liquipedia.js): a flag is only ever built from it.
COUNTRY_ISO = {
    "united states": "US", "usa": "US", "canada": "CA", "mexico": "MX", "brazil": "BR", "argentina": "AR",
    "chile": "CL", "colombia": "CO", "peru": "PE", "uruguay": "UY", "paraguay": "PY", "venezuela": "VE",
    "bolivia": "BO", "ecuador": "EC", "costa rica": "CR", "panama": "PA", "dominican republic": "DO",
    "united kingdom": "GB", "england": "GB", "scotland": "GB", "wales": "GB", "northern ireland": "GB",
    "ireland": "IE", "france": "FR", "germany": "DE", "spain": "ES", "portugal": "PT", "italy": "IT",
    "netherlands": "NL", "belgium": "BE", "luxembourg": "LU", "switzerland": "CH", "austria": "AT",
    "sweden": "SE", "norway": "NO", "denmark": "DK", "finland": "FI", "iceland": "IS", "poland": "PL",
    "czech republic": "CZ", "czechia": "CZ", "slovakia": "SK", "hungary": "HU", "slovenia": "SI",
    "croatia": "HR", "serbia": "RS", "bosnia and herzegovina": "BA", "north macedonia": "MK",
    "montenegro": "ME", "albania": "AL", "bulgaria": "BG", "romania": "RO", "greece": "GR", "moldova": "MD",
    "ukraine": "UA", "belarus": "BY", "russia": "RU", "latvia": "LV", "lithuania": "LT", "estonia": "EE",
    "georgia": "GE", "armenia": "AM", "azerbaijan": "AZ", "kazakhstan": "KZ", "uzbekistan": "UZ",
    "turkey": "TR", "türkiye": "TR", "turkiye": "TR", "israel": "IL", "saudi arabia": "SA",
    "united arab emirates": "AE", "qatar": "QA", "kuwait": "KW", "bahrain": "BH", "oman": "OM", "jordan": "JO",
    "lebanon": "LB", "iraq": "IQ", "iran": "IR", "egypt": "EG", "morocco": "MA", "tunisia": "TN",
    "algeria": "DZ", "libya": "LY", "south africa": "ZA", "nigeria": "NG", "kenya": "KE", "south korea": "KR",
    "korea": "KR", "north korea": "KP", "japan": "JP", "china": "CN", "taiwan": "TW", "hong kong": "HK",
    "macau": "MO", "mongolia": "MN", "singapore": "SG", "malaysia": "MY", "indonesia": "ID", "thailand": "TH",
    "philippines": "PH", "vietnam": "VN", "cambodia": "KH", "myanmar": "MM", "laos": "LA", "brunei": "BN",
    "india": "IN", "pakistan": "PK", "bangladesh": "BD", "sri lanka": "LK", "nepal": "NP", "australia": "AU",
    "new zealand": "NZ", "fiji": "FJ", "guatemala": "GT", "honduras": "HN", "el salvador": "SV",
    "nicaragua": "NI", "cuba": "CU", "jamaica": "JM", "trinidad and tobago": "TT", "puerto rico": "PR",
    "haiti": "HT", "belize": "BZ", "guyana": "GY", "suriname": "SR", "cyprus": "CY", "malta": "MT",
    "kosovo": "XK", "monaco": "MC", "kyrgyzstan": "KG", "tajikistan": "TJ", "turkmenistan": "TM",
    "afghanistan": "AF", "syria": "SY", "ghana": "GH", "senegal": "SN", "ivory coast": "CI", "cameroon": "CM",
    "uganda": "UG", "tanzania": "TZ", "zimbabwe": "ZW", "zambia": "ZM", "angola": "AO", "mozambique": "MZ",
    "mauritius": "MU", "papua new guinea": "PG", "maldives": "MV",
}

_sleep = time.sleep


def flag_of(country: str) -> str:
    iso = COUNTRY_ISO.get(" ".join(str(country or "").lower().split()))
    return "".join(chr(0x1F1E6 + ord(c) - 65) for c in iso) if iso else ""


def key(text: Any) -> str:
    folded = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", folded.lower())


def _field(wikitext: str, name: str) -> str:
    match = re.search(r"\|\s*" + name + r"\s*=\s*([^\n|}]*)", wikitext)
    return match.group(1).strip() if match else ""


def photo_is_valorant_era(file_name: str) -> bool:
    """False when the file's own name places it in another game or before VALORANT. Silence passes:
    most infobox photos are simply "TSM Subroza.jpg"."""
    name = re.sub(r"[_\-]+", " ", Path(str(file_name or "")).stem)
    if not name:
        return False
    if OTHER_GAME_EVENTS.search(name):
        return False
    return not any(int(y) < VALORANT_FIRST_YEAR for y in re.findall(r"\b(19\d{2}|20\d{2})\b", name))


def read_page(page: dict[str, Any]) -> dict[str, Any] | None:
    """The person infobox of one page, or None when the page is missing or is not about a person."""
    if not page or "missing" in page or "invalid" in page:
        return None
    slot = ((page.get("revisions") or [{}])[0].get("slots") or {}).get("main") or {}
    text = str(slot.get("*") or slot.get("content") or "")
    if not _PERSON_BOX.search(text):
        return None
    ids = [_field(text, "id")] + [s.strip() for s in _field(text, "ids").split(",")]
    return {
        "page": page.get("title") or "",
        "ids": [i for i in ids if i],
        "name": _field(text, "name"),
        "countries": [c for c in (_field(text, "country"), _field(text, "country2"), _field(text, "country3")) if c],
        "files": [f for f in dict.fromkeys((_field(text, "image"), _field(text, "imagedark"))) if f],
        "twitch": _field(text, "twitch"),
        "text": text,
    }


def _team_words(team: dict[str, Any] | None) -> list[str]:
    if not team:
        return []
    words = [team.get("name"), team.get("code"), *(team.get("aliases") or [])]
    first = str(team.get("name") or "").split()
    if first and len(first[0]) >= 4:
        words.append(first[0])          # "Xipto" of "Xipto Esports"
    return [w for w in (key(w) for w in words if w) if len(w) >= 2]


def is_this_person(page: dict[str, Any] | None, person: dict[str, Any], team: dict[str, Any] | None = None) -> bool:
    """The page is the person's own: the same handle, the same nationality, the same real name when known.
    Someone the roster does not know also needs the story's team on the page or in the photo's name."""
    if not page:
        return False
    names = {key(n) for n in [person.get("handle", "")] + list(person.get("aliases") or []) if n}
    if not (names & {key(i) for i in page["ids"]} or (page.get("twitch") and key(page["twitch"]) in names)):
        return False
    flag = person.get("flag") or ""
    if flag and flag not in {flag_of(c) for c in page["countries"]}:
        return False
    real = person.get("real_name") or ""
    if real and page.get("name") and key(page["name"]) != key(real):
        return False
    if person.get("unrostered"):
        words = _team_words(team)
        if not words and not flag:
            return False            # a bare handle is anybody's
        if words:
            hay = key(page.get("text", "")) + " " + " ".join(key(f) for f in page["files"])
            if not any(w in hay for w in words):
                return False
    return True


def event_of(file_name: str) -> str:
    stem = re.sub(r"[_]+", " ", Path(str(file_name or "")).stem)
    m = _EVENT_IN_FILE.search(stem)
    return m.group(1).strip() if m else ""


class Liquipedia:
    """Two paced requests per lookup, however many people: their pages, then their photos' URLs."""

    def __init__(self, fetch: Callable[[str], bytes] | None = None, sleep: Callable[[float], None] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._fetch = fetch or self._http
        self._sleep = sleep or (lambda s: _sleep(s))
        self._clock = clock
        self._last = None
        self.calls = 0
        self.errors: list[str] = []
        self.rejected: list[str] = []

    @staticmethod
    def _http(url: str) -> bytes:
        pace_shared()
        if relay.relay_on():
            r = relay.relay_get(url, timeout=TIMEOUT_S, headers={"Accept": "application/json"})
            refused = relay.relay_error(r)
            if refused:             # the relay's own answer, not Liquipedia's: never starts the pause
                raise RuntimeError(f"relay refused ({r.status_code}): {refused}")
        else:
            r = requests.get(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"}, timeout=TIMEOUT_S)
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}")
        body = r.content
        if body[:2] == b"\x1f\x8b":
            body = gzip.decompress(body)
        return body

    def _api(self, _endpoint: str = API, **params: str) -> dict[str, Any]:
        """One paced action=query (or opensearch) request: the game wiki by default, Commons for team logo files
        (desk/lplogos.py), whose titles are spaced."""
        if refused_pause_left() > 0:
            self.errors.append(f"liquipedia: paused for {int(refused_pause_left() // 60) + 1} min after a refusal")
            return {}
        if self._last is not None:
            wait = self._last + PAUSE_S - self._clock()
            if wait > 0:
                self._sleep(wait)
        self._last = self._clock()
        self.calls += 1
        url = _endpoint + "?" + urllib.parse.urlencode({**params, "format": "json"})
        try:
            data = json.loads(self._fetch(url))
        except Exception as exc:  # noqa: BLE001 - a failed lookup is reported, never fatal, never cached
            self.errors.append(f"liquipedia: {type(exc).__name__}: {str(exc)[:120]}")
            if any(code in str(exc) for code in ("HTTP 429", "HTTP 403")):
                _refused_until["t"] = time.monotonic() + REFUSED_COOLDOWN_S
            return {}
        if not isinstance(data, dict) or "error" in data:
            self.errors.append(f"liquipedia: {str((data or {}).get('error') if isinstance(data, dict) else data)[:120]}")
            return {}
        return data

    def file(self, url: str) -> bytes | None:
        """One paced download of a Liquipedia file (desk/lplogos.py: a team's logo), or None. A 429 or 403 starts
        the same pause as a refused query."""
        if refused_pause_left() > 0:
            self.errors.append(f"liquipedia: paused for {int(refused_pause_left() // 60) + 1} min after a refusal")
            return None
        if self._last is not None:
            wait = self._last + PAUSE_S - self._clock()
            if wait > 0:
                self._sleep(wait)
        self._last = self._clock()
        self.calls += 1
        try:
            return self._fetch(url)
        except Exception as exc:  # noqa: BLE001 - a failed download is reported, never fatal, never cached
            self.errors.append(f"liquipedia: {type(exc).__name__}: {str(exc)[:120]}")
            if any(code in str(exc) for code in ("HTTP 429", "HTTP 403")):
                _refused_until["t"] = time.monotonic() + REFUSED_COOLDOWN_S
            return None

    def lookup(self, people: list[dict[str, Any]], team: dict[str, Any] | None = None) -> dict[str, list[dict[str, Any]]]:
        """{key(handle): [{file, url, width, height, page}]}. A person missing from the answer was not looked
        up (the request failed): never read that as "no photo"."""
        people = [p for p in people if p.get("handle")][:MAX_TITLES]
        if not people:
            return {}
        titles = {}
        for p in people:
            title = str(p.get("liquipedia_page") or p["handle"]).replace("_", " ").strip()
            titles[title[:1].upper() + title[1:]] = p
        resp = self._api(action="query", titles="|".join(titles), prop="revisions", rvprop="content",
                         rvslots="main", redirects="1")
        if not resp:
            return {}
        q = resp.get("query") or {}
        back: dict[str, set[str]] = {}      # a page's title -> every title we asked that led to it
        for row in (q.get("normalized") or []) + (q.get("redirects") or []):
            src, dst = str(row.get("from") or ""), str(row.get("to") or "")
            back[dst] = back.get(dst, set()) | {src} | back.get(src, set())
        out: dict[str, list[dict[str, Any]]] = {key(p["handle"]): [] for p in people}
        wanted: dict[str, list[tuple[str, dict[str, Any]]]] = {}
        for page in (q.get("pages") or {}).values():
            title = str(page.get("title") or "")
            p = titles.get(title) or next((titles[t] for t in sorted(back.get(title, ())) if t in titles), None)
            if p is None:
                continue
            info = read_page(page)
            if not is_this_person(info, p, team):
                continue
            for f in info["files"]:
                if photo_is_valorant_era(f):
                    wanted.setdefault(f, []).append((info["page"], p))
                else:
                    self.rejected.append(f)
        if not wanted:
            return out
        files = list(wanted)[:MAX_TITLES]
        info = self._api(action="query", prop="imageinfo", iiprop="url|size",
                         titles="|".join("File:" + f for f in files))
        if not info:
            return {}
        urls: dict[str, dict[str, Any]] = {}
        for page in ((info.get("query") or {}).get("pages") or {}).values():
            ii = (page.get("imageinfo") or [{}])[0]
            if ii.get("url"):
                urls[key(str(page.get("title") or "").split(":", 1)[-1])] = ii
        for f, owners in wanted.items():
            ii = urls.get(key(f))
            if not ii:
                continue
            w, h = int(ii.get("width") or 0), int(ii.get("height") or 0)
            if w and w < MIN_WIDTH:
                self.rejected.append(f"{f} ({w}px wide)")
                continue
            for page_title, p in owners:
                out[key(p["handle"])].append({"file": f, "url": str(ii["url"]), "width": w, "height": h,
                                              "page": page_title})
        return out


def to_choice(photo: dict[str, Any], person: dict[str, Any]) -> PhotoChoice:
    handle = str(person.get("handle") or "")
    w, h = int(photo.get("width") or 0), int(photo.get("height") or 0)
    event = event_of(photo.get("file", ""))
    return {"src": "liquipedia", "url": photo["url"], "thumb": photo["url"], "flickr_id": "", "owner": "liquipedia",
            "shoot": f"liquipedia:{key(photo.get('file'))}", "title": Path(str(photo.get("file") or "")).stem,
            "event": event or "Liquipedia", "taken_at": "", "w": w, "h": h, "portrait": h > w, "frontal": False,
            "subject": handle.lower(), "lenient": False, "card_type": "",
            "why": f"{handle}'s own VALORANT Liquipedia photo ({photo.get('file')})"}


def lookup_choices(people: list[dict[str, Any]], team: dict[str, Any] | None, *, client: Liquipedia,
                   cache_get: Callable[[str], list[dict[str, Any]] | None] | None = None,
                   cache_put: Callable[[str, list[dict[str, Any]]], None] | None = None,
                   want: int = 2) -> list[PhotoChoice]:
    """Each person's photos in story order (up to `want` each), from the cache when it has them.
    Only answers Liquipedia actually gave are cached, and a cached file is re-checked for its era."""
    have: dict[str, list[dict[str, Any]]] = {}
    ask: list[dict[str, Any]] = []
    for p in people:
        k = key(p.get("handle"))
        if not k or k in have:
            continue
        hit = cache_get(k) if cache_get else None
        if hit is not None:
            have[k] = [f for f in hit if photo_is_valorant_era(f.get("file", ""))]
        else:
            ask.append(p)
    if ask:
        got = client.lookup(ask, team)
        for p in ask:
            k = key(p["handle"])
            if k in got:
                have[k] = got[k]
                if cache_put:
                    cache_put(k, got[k])
    out: list[PhotoChoice] = []
    for p in people:
        for photo in have.get(key(p.get("handle")), [])[:want]:
            out.append(to_choice(photo, p))
    return out
