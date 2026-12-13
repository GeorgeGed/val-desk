"""Riot Flickr search, identity rule, rotation, candidates (NEWS-PORT §8). OWNER: news builder.
Never downloads image bytes (the CDN 403s Google Cloud); returns URLs only.

Ported from valbot-n8n code/photo-identity.js (caption cast, tag forms, sides, rotation, second image)
and code/flickr-candidates.js (run + runNamed): the identity rule, batch-tag distrust, tiers, the
team-shot fallback and the arena photo. Not ported: Liquipedia photos (out of beta) and the lenient
copies (the engine has no face model; the Mac helper crops and refuses on its own rails).
val-desk differences, per NEWS-PORT: a Flickr refusal never holds the story (a note, then the
fallbacks), `url_c` is requested for thumbnails, and an empty search text is never sent.
"""
from __future__ import annotations

import re
import time
import unicodedata
from datetime import datetime, timedelta
from typing import Any

import requests

from ._jsre import js, js_escape
from ._util import iso, parse_when, scrub
from .roster import _ensure, find_person, find_team
from .types import ErrorRow, PhotoChoice, PhotoPick, PhotoUse, RosterIndex, SpendRow, StockPhoto, Subject

FLICKR_REST = "https://api.flickr.com/services/rest/"
OWNERS = {
    "192820496@N05": "valorantesports",
    "197181792@N06": "vctamericas",
    "191223371@N05": "vctemea",
    "197987658@N08": "vctpacific",
}
EXTRAS = "description,tags,date_taken,url_k,url_l,url_c,owner_name"
PHOTO_MAX_AGE_MONTHS = 18
PHOTO_MAX_ATTEMPTS = 24
SEARCH_GAP_S = 0.4
RETRY_GAP_S = 1.2
HISTORY_DAYS = 365
CLAIM_MINUTES = 10
TIMEOUT_S = 20.0

_sleep = time.sleep

_STAGE = [
    ("55347806562", "https://live.staticflickr.com/65535/55347806562_fdb61229e4_k.jpg"),
    ("55347806792", "https://live.staticflickr.com/65535/55347806792_b02c30eefc_k.jpg"),
    ("55347806472", "https://live.staticflickr.com/65535/55347806472_40d868ccbd_k.jpg"),
    ("55348491838", "https://live.staticflickr.com/65535/55348491838_1dfd42b78d_k.jpg"),
]
STAGE_LABEL = "VALORANT Masters London arena"
# Only `_k` URLs exist for these (a `_c` built from the `_k` secret answers 410), so thumb = url.
STAGE_PHOTOS: list[StockPhoto] = [
    {"key": f"stage-{pid}", "label": STAGE_LABEL, "category": "event", "src": "stock", "url": url, "thumb": url,
     "flickr_id": pid, "owner": "192820496@N05", "shoot": "valorantesports:2026-06-21", "title": STAGE_LABEL,
     "event": STAGE_LABEL, "taken_at": "2026-06-21T00:00:00.000Z", "w": 2048, "h": 1152, "portrait": False,
     "frontal": False, "subject": "", "lenient": False, "card_type": "stage"}
    for pid, url in _STAGE
]

CROWD = js("\\b(fans?|booths?|crowds?|audience|cosplay\\w*|merch\\w*|attendees?|fan ?fest|viewing party|watch party)\\b", "i")
EVENT_TAG = js("^(vct|valorant|riotgames|masters|champions|gamechangers|esports?|lockin|kickoff|americas|emea|pacific|china|week\\d|day\\d|stage\\d|group|play|regular|knockout|final|semi|upper|lower|grand|opening|show|\\d+$|(january|february|march|april|may|june|july|august|september|october|november|december)\\d)")
COLOUR_TAG = js("^(czerwony|niebieski|zielony|żółty|pomarańczowy|fioletowy|różowy|biały|czarny|szary|red|blue|green|yellow|orange|purple|pink)$")
GC_TAG = js("gamechangers|vctgc\\b|gozen")
GC_TEXT = js("\\bgame ?changers\\b")
AT_EVENT = js("\\s+at\\s+(?:VCT|VALORANT|Riot|the\\s|\\d{4}\\s|Week\\s|Day\\s|Masters\\s|Champions\\s|Stage\\s|Game\\s+Changers)", "i")
FIXTURE_DATELINE = js("^[^:]{0,80}?\\s[–—-]\\s[A-Z][A-Za-z]+\\s\\d{1,2}[^:]{0,25}:\\s*")
GETTY_DATELINE = js("^\\p{Lu}[\\p{Lu}\\p{M}.'’ -]{1,28},\\s*\\p{Lu}[\\p{Lu}\\p{M}.'’ -]{1,28}\\s+[-–—]\\s+", "u")
DOING = js("\\s+(?:" + "|".join([
    "(?:is|are|was|were)\\s+(?:seen|being)",
    "(?:react|celebrat|pose|compet|play|speak|walk|meet|greet|wave|talk|hug|embrac|shak|smil|lift|hold|arriv|enter|prepar|look|stretch|cheer|clap|interview|bump|point|rais|sit|stand|kiss|win|watch|wait|engag|tak|sign|chat|laugh|applaud|attend|interact|mingl|leav|film|practic|train|receiv|hoist|present)(?:e|es|s|ed|ing)?",
    "fist ?bump\\w*",
    "high[ -]?five\\w*",
    "warm\\w* up",
    "during",
    "on ?stage",
]) + ")\\b", "i")
NOT_A_PERSON = js("^(?:the\\s+|a\\s+|an\\s+)?(?:fans?|crowd|audience|staff|media|press|fan ?fest|supporters?|spectators?|teams?)$", "i")
_PHOTO_BY_SPLIT = js("\\(Photo by")
_CAST_SPLIT = js(",\\s*|\\s+(?:gets\\s+)?interviewed\\s+by\\s+|\\s+interviews\\s+|\\s+reacts\\s+with\\s+|\\s+(?:and|with|&)\\s+")
_LR = js("\\((?:L-R|L|R)\\)")
_ENDS_OPEN = js("\\b(?:and|with|&)$|,$", "i")
_YEAR = js("\\d{4}")
_SPACED_DASH = js("[–—-]\\s")
_DURING = js(" during ", "i")
_PHOTOGRAPHER = js("Photo by ([^/()\\n]{3,40}?)\\s*(?:\\/|\\)|$)", "gi")
_MATCHUP = js("\\(([A-Za-z0-9]{1,6})\\)\\s+(?:faces|vs\\.?|versus|takes on|plays)\\s+[^()]{1,80}?\\(([A-Za-z0-9]{1,6})\\)", "i")
_VS_TAG = js("^(.+)vs(.+)$")
_EVENT_PHRASE = re.compile(r"\bduring (?:the )?(.+?)(?:\s+at\s+|\s+on\s+[A-Z][a-z]+\s+\d|\s+in\s+[A-Z]|\s*\(Photo by|\.\s|$)")
_HTML_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")
LEET = {"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "$": "s"}
_LEET_RE = re.compile(r"[013457$]")


# ---- text and tags (photo-identity.js) --------------------------------------------------------

def norm(s: Any) -> str:
    t = str("" if s is None else s).lower()
    t = _HTML_TAG.sub(" ", t).replace("&amp;", "&")
    return _WS.sub(" ", t).strip()


def _word_char(ch: str) -> bool:
    return ch == "_" or unicodedata.category(ch)[0] in "LN"


def has_word(text: Any, word: Any) -> bool:
    """Whole word, never a fragment: "navi" inside "vctemeavctemea2026" is not the team."""
    hay, needle = norm(text), norm(word)
    if not needle:
        return False
    start = 0
    while True:
        i = hay.find(needle, start)
        if i < 0:
            return False
        j = i + len(needle)
        if (i == 0 or not _word_char(hay[i - 1])) and (j == len(hay) or not _word_char(hay[j])):
            return True
        start = i + 1


def tag_form(s: Any) -> str:
    """Riot write tags without punctuation: "Paper Rex" is tagged "paperrex"."""
    return "".join(ch for ch in norm(s) if unicodedata.category(ch)[0] in "LN")


def fold(s: Any) -> str:
    """Accents folded, so "michałkonkol" matches "Photo by Michal Konkol"."""
    t = unicodedata.normalize("NFD", tag_form(s))
    t = "".join(ch for ch in t if not unicodedata.category(ch).startswith("M"))
    return t.replace("ł", "l").replace("ø", "o").replace("ß", "ss")


def de_leet(s: Any) -> str:
    return _LEET_RE.sub(lambda m: LEET[m.group(0)], str(s or ""))


def _digit_inside(h: str) -> bool:
    """Only a digit standing in for a letter inside the name: "77even" is not "tteven"."""
    return bool(re.search(r"[0-9]", h)) and not re.match(r"[0-9]", h) and not re.search(r"[0-9]{2}", h)


def spoken(h: Any) -> str | None:
    """How Riot write a digit handle in captions and tags: s0m -> som; d4v41 has no spoken form."""
    h = str(h or "")
    return de_leet(h) if h and _digit_inside(h) else None


def tag_forms_for(handle: str, all_handles: list[str]) -> list[str]:
    own = tag_form(handle)
    if not own:
        return []
    if not _digit_inside(own):
        return [own]
    sp = de_leet(own)
    if sp == own:
        return [own]
    taken = any(h != handle and tag_form(h) == sp for h in all_handles or [])
    return [own] if taken else [own, sp]


def tag_tokens(tags: list[str]) -> set[str]:
    return {t for t in (tag_form(x) for x in tags or []) if t}


def unescape_html(s: Any) -> str:
    return (str(s or "").replace("&quot;", '"').replace("&#39;", "'").replace("&amp;", "&")
            .replace("&lt;", "<").replace("&gt;", ">"))


def names_person(text: Any, handle: Any) -> bool:
    if has_word(text, handle):
        return True
    h = str(handle or "")
    if not _digit_inside(h):
        return False
    return has_word(de_leet(text), de_leet(h))


# ---- who is named in a caption ------------------------------------------------------------------

def people_in_caption(text: Any) -> list[str]:
    subject = AT_EVENT.split(_PHOTO_BY_SPLIT.split(str(text or ""), maxsplit=1)[0], maxsplit=1)[0]
    return [p.strip() for p in _CAST_SPLIT.split(subject) if p and p.strip()]


def getty_cast(text: str) -> list[str] | None:
    body = GETTY_DATELINE.sub("", text, count=1)
    subject = AT_EVENT.split(body, maxsplit=1)[0]
    cast = DOING.split(subject, maxsplit=1)[0].strip()
    if not cast or len(cast) >= len(subject.strip()):
        return None
    if _ENDS_OPEN.search(cast):
        return None
    if len(cast) > 100 or _YEAR.search(cast) or _SPACED_DASH.search(cast):
        return None
    people = [x for x in people_in_caption(cast) if not NOT_A_PERSON.search(x.strip())]
    if not people:
        return None
    if len(people) == 1 and _LR.search(cast):
        return people + ["(unnamed)"]
    return people


def caption_people(description: Any) -> list[str] | None:
    """The cast list Riot wrote, or None when the caption describes a fixture and names nobody."""
    text = unescape_html(_HTML_TAG.sub(" ", str(description or ""))).strip()
    if not text:
        return None
    text = _PHOTO_BY_SPLIT.split(text, maxsplit=1)[0]
    if not FIXTURE_DATELINE.search(text):
        cast = getty_cast(text)
        if cast:
            return cast
    text = FIXTURE_DATELINE.sub("", text, count=1)
    subject = AT_EVENT.split(text, maxsplit=1)[0]
    if _LR.search(subject):
        people = people_in_caption(text)
        return people if len(people) > 1 else (people or ["(unnamed)"]) + ["(unnamed)"]
    if len(subject) > 100 or _YEAR.search(subject) or _SPACED_DASH.search(subject) or _DURING.search(subject):
        return None
    people = people_in_caption(text)
    return people or None


def caption_word_forms(text: Any) -> set[str]:
    """Every word the caption spells out, alone and run together with up to three neighbours, folded."""
    raw = unescape_html(_HTML_TAG.sub(" ", str(text or "")))
    words: list[str] = []
    cur: list[str] = []
    for ch in raw:
        if unicodedata.category(ch)[0] in "LN":
            cur.append(ch)
        elif cur:
            words.append("".join(cur))
            cur = []
    if cur:
        words.append("".join(cur))
    folded = [w for w in (fold(w) for w in words) if w]
    out: set[str] = set()
    for i in range(len(folded)):
        run = ""
        for j in range(i, min(len(folded), i + 4)):
            run += folded[j]
            out.add(run)
    return out


def matchup_of(raw_description: Any) -> list[str] | None:
    m = _MATCHUP.search(str(raw_description or ""))
    return [m.group(1).upper(), m.group(2).upper()] if m else None


# ---- sides (team photos) ------------------------------------------------------------------------

def _first_named_at(text: Any, names: list[str]) -> int:
    hay = norm(text)
    found = -1
    for name in names or []:
        needle = norm(name)
        if not needle:
            continue
        start = 0
        while True:
            i = hay.find(needle, start)
            if i < 0:
                break
            j = i + len(needle)
            before = hay[i - 1] if i > 0 else ""
            after = hay[j] if j < len(hay) else ""
            if not (before.isascii() and before.isalnum()) and not (after.isascii() and after.isalnum()):
                if found < 0 or i < found:
                    found = i
                break
            start = i + 1
    return found


def other_side_marks(team_code: str | None, teams: list[dict[str, Any]], people: list[dict[str, Any]]) -> dict[str, Any]:
    tags: set[str] = set()
    names: list[str] = []
    for team in teams or []:
        if not team or team.get("code") == team_code:
            continue
        for name in [team.get("name")] + list(team.get("aliases") or []):
            if not name or len(str(name)) < 3:
                continue
            tags.add(tag_form(name))
            names.append(str(name))
    for person in people or []:
        if not person or not person.get("handle") or not person.get("team_code"):
            continue
        if team_code and person.get("team_code") == team_code:
            continue
        if len(str(person["handle"])) >= 3:
            tags.add(tag_form(person["handle"]))
            names.append(str(person["handle"]))
    return {"tags": tags, "names": names}


def own_side_marks(team_code: str | None, teams: list[dict[str, Any]], people: list[dict[str, Any]]) -> dict[str, Any]:
    tags: set[str] = set()
    names: list[str] = []
    squad: list[str] = []
    for team in teams or []:
        if not team or team.get("code") != team_code:
            continue
        for name in [team.get("name"), team.get("code")] + list(team.get("aliases") or []):
            if not name or len(str(name)) < 2:
                continue
            tags.add(tag_form(name))
            names.append(str(name))
    for person in people or []:
        if not person or not person.get("handle") or person.get("team_code") != team_code:
            continue
        if len(str(person["handle"])) < 3:
            continue
        tags.add(tag_form(person["handle"]))
        names.append(str(person["handle"]))
        squad.append(str(person["handle"]))
    return {"tags": tags, "names": names, "squad": squad}


def own_side_leads(caption: str, ours: dict[str, Any], others: dict[str, Any]) -> bool:
    mine = _first_named_at(caption, ours.get("names") or [])
    if mine < 0:
        return False
    theirs = _first_named_at(caption, others.get("names") or [])
    if theirs < 0:
        return True
    if mine > theirs:
        return False
    return _first_named_at(caption, ours.get("squad") or []) >= 0


def mentions_another_side(tags: list[str], marks: dict[str, Any], caption: str) -> bool:
    other_tags = marks.get("tags") or set()
    if any(t in other_tags for t in tag_tokens(tags)):
        return True
    return any(has_word(caption, n) for n in marks.get("names") or [])


# ---- rotation (photo-identity.js rotatePhotos / lineUpSecondPhotos) -----------------------------

def photo_key(c: dict[str, Any]) -> str:
    return str(c.get("flickr_id") or c.get("url") or "")


def shoot_key(c: dict[str, Any]) -> str:
    if c.get("shoot"):
        return str(c["shoot"])
    day = str(c.get("taken_at") or "")[:10]
    owner = OWNERS.get(str(c.get("owner") or ""), str(c.get("owner") or ""))
    return f"{owner}:{day}" if day else f"photo:{photo_key(c)}"


def recent_history(uses: list[PhotoUse], now: datetime) -> list[dict[str, str]]:
    """The n8n history query: 365 days, and a 'story claim' row only for its first 10 minutes."""
    out: list[dict[str, str]] = []
    oldest = now - timedelta(days=HISTORY_DAYS)
    claim_since = now - timedelta(minutes=CLAIM_MINUTES)
    for r in uses or []:
        at = parse_when((r or {}).get("used_at"))
        if not at or at <= oldest:
            continue
        if r.get("lane") == "story claim" and at <= claim_since:
            continue
        out.append({"subject": str(r.get("subject") or ""), "photo_key": str(r.get("photo_key") or ""),
                    "shoot": str(r.get("shoot") or ""), "used_at": iso(at)})
    return out


class _Usage:
    """The exact photo counts as used whoever it fronted; a shoot only for the subject it showed."""

    def __init__(self, history: list[dict[str, Any]]) -> None:
        self.photo: dict[str, str] = {}
        self.shoot: dict[str, str] = {}
        for r in history or []:
            at = str(r.get("used_at") or "")
            key = str(r.get("photo_key") or "")
            if key and at > self.photo.get(key, ""):
                self.photo[key] = at
            sk = str(r.get("subject") or "").lower() + "|" + str(r.get("shoot") or "")
            if r.get("shoot") and at > self.shoot.get(sk, ""):
                self.shoot[sk] = at

    def photo_used(self, c: dict[str, Any]) -> str:
        return self.photo.get(photo_key(c), "")

    def shoot_used(self, c: dict[str, Any], subject: str) -> str:
        a = self.shoot.get(str(subject or "").lower() + "|" + shoot_key(c), "")
        b = self.photo_used(c)
        return a if a > b else b


def rotate_photos(candidates: list[dict[str, Any]], history: list[dict[str, Any]], subject_of=None) -> list[dict[str, Any]]:
    """Orders candidates for rotation without crossing bands; never drops one."""
    usage = _Usage(history)

    def subject(c: dict[str, Any]) -> str:
        return str((subject_of(c) if subject_of else "") or "").lower()

    def band(c: dict[str, Any]) -> str:
        return "|".join([str(c.get("card_type") or ""), "lenient" if c.get("lenient") else "",
                         str(c.get("source") or ""), str(c.get("tier") or 0)])

    def rotate(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        groups: dict[str, list[dict[str, Any]]] = {}
        for c in items:
            groups.setdefault(subject(c) + "|" + shoot_key(c), []).append(c)

        def last_shown(g: str) -> str:
            m = ""
            for c in groups[g]:
                u = usage.shoot_used(c, subject(c))
                if u > m:
                    m = u
            return m

        keys = list(groups)
        ordered = [g for g in keys if not last_shown(g)] + sorted([g for g in keys if last_shown(g)], key=last_shown)
        buckets = []
        for g in ordered:
            m = groups[g]
            buckets.append([c for c in m if not usage.photo_used(c)]
                           + sorted([c for c in m if usage.photo_used(c)], key=usage.photo_used))
        out: list[dict[str, Any]] = []
        depth = 0
        while any(depth < len(b) for b in buckets):
            for b in buckets:
                if depth < len(b):
                    out.append(b[depth])
            depth += 1
        return out

    lst = list(candidates or [])
    out: list[dict[str, Any]] = []
    i = 0
    while i < len(lst):
        j = i
        while j < len(lst) and band(lst[j]) == band(lst[i]):
            j += 1
        out.extend(rotate(lst[i:j]))
        i = j
    return out


def line_up_second_photos(candidates: list[dict[str, Any]], used: dict[str, Any] | None, max_n: int = 4,
                          history: list[dict[str, Any]] | None = None, subject: str = "") -> list[dict[str, Any]]:
    """Another verified photo of the same subject: never the card's own frame, never the arena, a
    group shot for a group card; a fresh shoot first, then another face, then another day."""
    u = used or {}

    def day(p: dict[str, Any]) -> str:
        return str(p.get("taken_at") or "")[:10]

    group = u.get("card_type") == "group"
    seen = {str(x) for x in (u.get("url"), u.get("flickr_id")) if x}
    out: list[dict[str, Any]] = []
    for c in candidates or []:
        if not c or not c.get("url"):
            continue
        if c.get("card_type") and c.get("card_type") != "group":
            continue
        if group != (c.get("card_type") == "group"):
            continue
        if str(c["url"]) in seen or (c.get("flickr_id") and str(c["flickr_id"]) in seen):
            continue
        seen.add(str(c["url"]))
        if c.get("flickr_id"):
            seen.add(str(c["flickr_id"]))
        p = dict(c)
        p.pop("lenient", None)
        p.pop("rules", None)
        out.append(p)
    usage = _Usage(history or [])

    def shown(p: dict[str, Any]) -> str:
        return usage.shoot_used(p, p.get("who") or subject)

    def rank(p: dict[str, Any]) -> int:
        return ((4 if shown(p) else 0) + (2 if u.get("who") and p.get("who") and p["who"] == u["who"] else 0)
                + (1 if day(u) and day(p) == day(u) else 0))

    order = sorted(enumerate(out), key=lambda t: (rank(t[1]), shown(t[1]), t[0]))
    return [p for _, p in order][:4 if max_n is None else max_n]


# ---- Flickr --------------------------------------------------------------------------------------

def _num(v: Any) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def _call(api_key: str, params: dict[str, str], timeout: float) -> dict[str, Any]:
    """One REST call; a failure comes back as {"stat": "fail", "message": ...} (the key scrubbed)."""
    query = {**params, "api_key": api_key, "format": "json", "nojsoncallback": "1"}
    try:
        r = requests.get(FLICKR_REST, params=query, timeout=timeout)
        if r.status_code != 200:
            return {"stat": "fail", "message": f"HTTP {r.status_code}"}
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        return {"stat": "fail", "message": scrub(f"{type(e).__name__}: {e}", api_key)}
    if not isinstance(data, dict):
        return {"stat": "fail", "message": "not a JSON object"}
    if data.get("stat") != "ok":
        return {"stat": str(data.get("stat") or "fail"),
                "message": scrub(f"code {data.get('code')}: {data.get('message') or 'no message'}", api_key)}
    return data


def search_params(text: str, owner: str) -> dict[str, str]:
    return {"method": "flickr.photos.search", "user_id": owner, "text": text, "extras": EXTRAS, "per_page": "100",
            "sort": "date-taken-desc", "content_type": "1", "media": "photos"}


def flickr_refused(responses: list[dict[str, Any]]) -> bool:
    rows = [r for r in responses or [] if r]
    if not rows:
        return False
    if any(r.get("stat") and r.get("stat") != "ok" for r in rows):
        return True
    return all(r.get("stat") == "ok" and r.get("photos") and _num(r["photos"].get("total")) == 0 for r in rows)


class _Searcher:
    """Runs Flickr searches one at a time, 400 ms apart, under one call budget."""

    def __init__(self, api_key: str, budget: int, *, timeout: float, gap_s: float) -> None:
        self.api_key = api_key
        self.left = max(0, int(budget))
        self.calls = 0
        self.timeout = timeout
        self.gap_s = gap_s
        self.errors: list[ErrorRow] = []

    def _one(self, text: str, owner: str, gap: float) -> dict[str, Any]:
        if self.calls and gap:
            _sleep(gap)
        self.calls += 1
        r = _call(self.api_key, search_params(text, owner), self.timeout)
        if r.get("stat") != "ok":
            self.errors.append({"source": "flickr", "error": f"search {OWNERS.get(owner, owner)} for {text!r}: "
                                                              f"{r.get('message') or 'refused'}"})
        return r

    def run(self, texts: list[str], *, retry: bool = True) -> list[dict[str, Any]]:
        """Each text on the 4 accounts while the budget lasts; a refused set is asked once more."""
        plan: list[tuple[str, str]] = []
        for text in texts:
            for owner in OWNERS:
                if len(plan) >= self.left:
                    break
                plan.append((text, owner))
        self.left -= len(plan)
        responses = [self._one(t, o, self.gap_s) for t, o in plan]
        if retry and plan and flickr_refused(responses):
            again = [i for i, r in enumerate(responses) if r.get("stat") != "ok"] or list(range(len(plan)))
            again = again[:self.left]  # the retry counts against the same cap (Flickr allows 3,600 calls an hour)
            self.left -= len(again)
            for i in again:
                r = self._one(plan[i][0], plan[i][1], RETRY_GAP_S)
                if r.get("stat") == "ok" or responses[i].get("stat") != "ok":
                    responses[i] = r
        return responses


# ---- candidates (flickr-candidates.js run / runNamed) --------------------------------------------

def _event_label(desc: str, title: str, taken: datetime | None) -> str:
    text = unescape_html(_HTML_TAG.sub(" ", desc or "")).strip()
    text = _PHOTO_BY_SPLIT.split(text, maxsplit=1)[0]
    m = _EVENT_PHRASE.search(text)
    label = (m.group(1).strip(" ,.") if m else "") or str(title or "").strip() or STAGE_LABEL
    label = _WS.sub(" ", label)[:70].strip()
    return f"{label} · {taken.strftime('%Y-%m-%d')}" if taken else label


class _Photo:
    __slots__ = ("p", "id", "url", "thumb", "raw_description", "description", "caption", "raw_caption", "tags",
                 "taken", "taken_bad", "width", "height", "tag_only", "matchup", "solo_caption")

    def __init__(self, p: dict[str, Any]) -> None:
        self.p = p
        self.id = str(p.get("id") or "")
        self.url = str(p.get("url_k") or p.get("url_l") or "")
        self.thumb = str(p.get("url_c") or p.get("url_l") or self.url)
        self.raw_description = str(((p.get("description") or {}).get("_content") if isinstance(p.get("description"), dict)
                                    else p.get("description")) or "")
        self.description = norm(self.raw_description)
        self.caption = self.description + " " + norm(p.get("title") or "")
        self.raw_caption = unescape_html(self.raw_description + " " + str(p.get("title") or ""))
        self.tags = [t for t in str(p.get("tags") or "").split() if t]
        taken_raw = str(p.get("datetaken") or "")
        self.taken = parse_when(taken_raw.replace(" ", "T") + "Z") if taken_raw else None
        self.taken_bad = bool(taken_raw) and self.taken is None
        self.width = _num(p.get("width_k") if p.get("url_k") else p.get("width_l"))
        self.height = _num(p.get("height_k") if p.get("url_k") else p.get("height_l"))
        self.tag_only = False
        self.matchup: list[str] | None = None
        self.solo_caption = False


def _collect(responses: list[dict[str, Any]], exclude_game_changers: bool) -> list[_Photo]:
    seen: set[str] = set()
    photos: list[_Photo] = []
    for r in responses or []:
        for p in ((r or {}).get("photos") or {}).get("photo") or []:
            pid = str(p.get("id") or "")
            if pid in seen:
                continue
            seen.add(pid)
            if p.get("owner") not in OWNERS:
                continue
            x = _Photo(p)
            if not x.url:
                continue
            photos.append(x)
    if exclude_game_changers:
        photos = [x for x in photos if not (any(GC_TAG.search(t) for t in x.tags) or GC_TEXT.search(x.caption))]
    return photos


def _choice(x: _Photo, subject: str, **extra: Any) -> PhotoChoice:
    owner = str(x.p.get("owner") or "")
    day = x.taken.strftime("%Y-%m-%d") if x.taken else ""
    out: PhotoChoice = {
        "src": "flickr", "url": x.url, "thumb": x.thumb, "flickr_id": x.id, "owner": owner,
        "shoot": f"{OWNERS.get(owner, owner)}:{day}" if day else f"photo:{x.id or x.url}",
        "title": str(x.p.get("title") or ""), "event": _event_label(x.raw_description, x.p.get("title") or "", x.taken),
        "taken_at": iso(x.taken) if x.taken else "", "w": x.width, "h": x.height, "portrait": x.height > x.width,
        "frontal": bool(x.solo_caption and x.height > x.width), "subject": subject, "lenient": False, "card_type": "",
    }
    out.update(extra)  # type: ignore[typeddict-item]
    return out


def stage_photo(item_key: str, subject: str = "") -> PhotoChoice:
    """The arena photo for this story: always the same one for the same post."""
    n = 0
    for ch in str(item_key or ""):
        n = (n + ord(ch)) % 9973
    p = dict(STAGE_PHOTOS[n % len(STAGE_PHOTOS)])
    p["subject"] = subject
    return p  # type: ignore[return-value]


class _Story:
    def __init__(self, person: dict[str, Any] | None, team: dict[str, Any] | None, named: list[dict[str, Any]],
                 subject: str) -> None:
        self.person = person
        self.team = team
        self.named = named
        self.subject = subject


def _person_of(name: str, sub: Subject | None, idx: RosterIndex) -> dict[str, Any]:
    row = find_person((sub or {}).get("handle") or name, idx) or find_person(name, idx)
    if row:
        return {"handle": str(row.get("handle") or name), "team_code": row.get("team_code"),
                "aliases": list(row.get("aliases") or []), "unrostered": False}
    return {"handle": str(name), "team_code": (sub or {}).get("team_code"), "aliases": [], "unrostered": True}


def _team_of(name: str, sub: Subject | None, idx: RosterIndex) -> dict[str, Any]:
    row = find_team(name, idx) or (find_team((sub or {}).get("team_code"), idx) if (sub or {}).get("team_code") else None)
    if row:
        return {"name": str(row.get("name") or name), "code": row.get("code"), "aliases": list(row.get("aliases") or [])}
    return {"name": str(name), "code": (sub or {}).get("team_code"), "aliases": []}


def _same(a: Any, b: Any) -> bool:
    return bool(a) and bool(b) and norm(a) == norm(b)


def story_people(subjects: list[Subject], primary: str, idx: RosterIndex) -> _Story:
    """Who the card should show (person), the event team, and the people a no-subject story names."""
    subs = [s for s in subjects or [] if isinstance(s, dict) and s.get("name")]
    people = [s for s in subs if s.get("kind") == "person"]
    teams = [s for s in subs if s.get("kind") == "team"]
    person = team = None
    primary = str(primary or "").strip()
    if primary:
        hit = next((s for s in people if _same(s.get("name"), primary) or _same(s.get("handle"), primary)), None)
        if hit:
            person = _person_of(str(hit.get("handle") or hit["name"]), hit, idx)
        else:
            thit = next((s for s in teams if _same(s.get("name"), primary) or _same(s.get("team_code"), primary)), None)
            if thit:
                team = _team_of(str(thit["name"]), thit, idx)
            elif find_person(primary, idx):
                person = _person_of(primary, None, idx)
            elif find_team(primary, idx):
                team = _team_of(primary, None, idx)
            else:
                person = _person_of(primary, None, idx)
    elif people:
        person = _person_of(str(people[0].get("handle") or people[0]["name"]), people[0], idx)
    if team is None and teams:
        first = teams[0]
        team = _team_of(str(first["name"]), first, idx)
    named: list[dict[str, Any]] = []
    if not person:
        for s in people[:3]:
            named.append(_person_of(str(s.get("handle") or s["name"]), s, idx))
    if person:
        subject = person["handle"].lower()
    elif team:
        subject = "team:" + team["name"].lower()
    else:
        subject = ""
    return _Story(person, team, named, subject)


def search_texts(person: dict[str, Any] | None, team: dict[str, Any] | None, named: list[dict[str, Any]]) -> list[str]:
    texts = [person and person["handle"], spoken(person and person["handle"]), team and team["name"]]
    if not person:
        for p in named[:3]:
            texts += [p["handle"], spoken(p["handle"])]
    out: list[str] = []
    for t in texts:
        t = str(t or "").strip()
        if t and t.lower() not in [o.lower() for o in out]:
            out.append(t)
    return out


def _team_photos(photos: list[_Photo], team: dict[str, Any] | None, idx: RosterIndex, now: datetime,
                 max_age_months: float, max_attempts: int, subject: str) -> list[PhotoChoice]:
    if not team:
        return []
    teams, people = idx.get("teams") or [], idx.get("people") or []
    team_names = [n for n in (team.get("name"), team.get("code")) if n]
    team_tags = {tag_form(n) for n in team_names}
    other = other_side_marks(team.get("code"), teams, people)
    own = own_side_marks(team.get("code"), teams, people)
    opens_re = js("^\\W*" + js_escape(norm(team["name"])) + "\\b", "u")

    def recent(x: _Photo) -> bool:
        if x.taken_bad:
            return False
        return not x.taken or (now - x.taken).total_seconds() / (30.44 * 86400) <= max_age_months

    def names_team(x: _Photo) -> bool:
        return any(t in team_tags for t in x.tags) or any(has_word(x.caption, n) for n in team_names)

    def names_another(x: _Photo) -> bool:
        return mentions_another_side(x.tags, other, x.caption) and not own_side_leads(x.caption, own, other)

    keep = [x for x in photos if recent(x) and names_team(x) and not CROWD.search(x.caption) and not names_another(x)]
    keep.sort(key=lambda x: str(x.p.get("datetaken") or ""), reverse=True)
    keep.sort(key=lambda x: (0 if opens_re.search(x.description) else 1, 0 if x.width > x.height else 1))
    return [_choice(x, subject, card_type="group") for x in keep[:max_attempts]]


def _person_candidates(photos: list[_Photo], person: dict[str, Any], team: dict[str, Any] | None, idx: RosterIndex,
                       now: datetime, max_age_months: float, subject: str) -> tuple[list[PhotoChoice], list[str], set[str], bool]:
    """(found, notes, person tag forms, tag batched)."""
    teams, people = idx.get("teams") or [], idx.get("people") or []
    notes: list[str] = []
    all_handles = [str(p.get("handle")) for p in people if p.get("handle")] + [person["handle"]]
    handle_index: dict[str, str] = {}
    for h in all_handles:
        k = tag_form(h)
        if k and k not in handle_index:
            handle_index[k] = h
    person_tag = tag_form(person["handle"])
    person_tags = tag_forms_for(person["handle"], all_handles)
    names = [person["handle"]] + list(person.get("aliases") or [])
    team_tag_forms = {tag_form(n) for t in teams for n in [t.get("name"), t.get("code"), *(t.get("aliases") or [])] if n}
    photographers = {fold(m.group(1)) for x in photos for m in _PHOTOGRAPHER.finditer(x.raw_description)}
    team_names = [n for n in ((team or {}).get("name"), (team or {}).get("code")) if n]
    team_tags = {tag_form(n) for n in team_names}

    def names_team(x: _Photo) -> bool:
        return not team or any(t in team_tags for t in x.tags) or any(has_word(x.caption, n) for n in team_names)

    def recent(x: _Photo) -> bool:
        if x.taken_bad:
            return False
        return not x.taken or (now - x.taken).total_seconds() / (30.44 * 86400) <= max_age_months

    def is_solo(x: _Photo) -> bool:
        cast = caption_people(x.raw_description)
        if cast is None:
            words = caption_word_forms(x.raw_description + " " + str(x.p.get("title") or ""))
            tagged: list[str] = []
            for t in x.tags:
                if not (t in person_tags or fold(t) not in words):
                    continue
                who = handle_index.get(t) or (person["handle"] if t in person_tags else None)
                if who and who not in tagged:
                    tagged.append(who)
            if not (len(tagged) == 1 and tag_form(tagged[0]) == person_tag):
                return False
            explained = fold(x.raw_description + " " + str(x.p.get("title") or ""))
            for t in x.tags:
                if (t in person_tags or EVENT_TAG.search(t) or COLOUR_TAG.search(t) or t in team_tag_forms
                        or fold(t) in photographers or fold(t) in explained):
                    continue
                vs = _VS_TAG.search(fold(t))
                if vs and vs.group(1) in explained and vs.group(2) in explained:
                    continue
                return False
            x.tag_only = True
            return True
        if len(cast) == 1 and any(names_person(cast[0], n) for n in names):
            x.solo_caption = True
            return True
        return False

    quoted = re.compile('"' + re.escape(person["handle"]) + '"', re.I)
    matched: list[_Photo] = []
    for x in photos:
        exact = any(t in person_tags for t in x.tags)
        if not (exact or quoted.search(x.raw_caption) or has_word(x.caption, person["handle"])):
            continue
        if not is_solo(x):
            continue
        x.matchup = matchup_of(x.raw_description)
        matched.append(x)

    roster_row = next((p for p in people if tag_form(p.get("handle")) == person_tag), None)
    home = None
    if roster_row and roster_row.get("team_code"):
        home = next((t for t in teams if t.get("code") and str(t["code"]).upper() == str(roster_row["team_code"]).upper()), None)
    home_forms = [n for n in ((home or {}).get("name"), (home or {}).get("code")) if n]
    home_tags = {tag_form(n) for n in home_forms}

    def names_home(x: _Photo) -> bool:
        return bool(home_forms) and (any(t in home_tags for t in x.tags) or any(has_word(x.caption, n) for n in home_forms))

    home_codes: set[str] = set()
    if not person.get("unrostered") and roster_row and roster_row.get("team_code"):
        home_codes.add(str(roster_row["team_code"]).upper())
    fixtures = [x for x in matched if x.tag_only and x.matchup]
    if fixtures:
        counts: dict[str, int] = {}
        for x in fixtures:
            for c in x.matchup or []:
                counts[c] = counts.get(c, 0) + 1
        best = max(counts.values())
        home_codes.add(next(c for c, n in counts.items() if n == best))

    def at_home(x: _Photo) -> bool:
        return bool(x.matchup) and any(c in home_codes for c in x.matchup or [])

    batched = any(not at_home(x) for x in fixtures)
    if batched:
        notes.append(f"Riot's {person['handle']} tag is also on fixtures without their team, so photos identified "
                     f"only by that tag were not used")
    found: list[tuple[_Photo, int]] = []
    for x in matched:
        if x.tag_only and batched:
            continue
        own_team = at_home(x) or (not person.get("unrostered") and (names_team(x) or names_home(x)))
        found.append((x, 1 if own_team and recent(x) else 2))
    found.sort(key=lambda t: str(t[0].p.get("datetaken") or ""), reverse=True)
    found.sort(key=lambda t: (t[1], 0 if t[0].height > t[0].width else 1))
    return [_choice(x, subject, tier=tier) for x, tier in found], notes, set(person_tags), batched


def build_candidates(responses: list[dict[str, Any]], story: _Story, idx: RosterIndex, *, now: datetime,
                     item_key: str = "", exclude_game_changers: bool = True,
                     max_age_months: float = PHOTO_MAX_AGE_MONTHS,
                     max_attempts: int = PHOTO_MAX_ATTEMPTS) -> tuple[list[PhotoChoice], list[str]]:
    """flickr-candidates.js run(): the person's photos, up to 6 team shots naming them, one arena photo.
    No person: team shots, then the arena."""
    notes: list[str] = []
    photos = _collect(responses, exclude_game_changers)
    person, team, subject = story.person, story.team, story.subject
    if not person:
        return _team_photos(photos, team, idx, now, max_age_months, max_attempts, subject) + [stage_photo(item_key, subject)], notes
    failed = sum(1 for r in responses or [] if r and r.get("stat") and r.get("stat") != "ok")
    if failed:
        notes.append(f"Flickr refused {failed} of {len(responses)} lookups, so a photo of {person['handle']} "
                     f"cannot be ruled out")
    found, pnotes, person_tags, batched = _person_candidates(photos, person, team, idx, now, max_age_months, subject)
    notes += pnotes
    ids = {c["flickr_id"] for c in found}

    def frame_names_person(x: _Photo) -> bool:
        return (not batched and any(t in person_tags for t in x.tags[:40])) or has_word(x.caption[:300], person["handle"])

    by_id = {x.id: x for x in photos}
    shots = [c for c in _team_photos(photos, team, idx, now, max_age_months, max_attempts, subject)
             if c["flickr_id"] not in ids and frame_names_person(by_id[c["flickr_id"]])]
    return found[:max_attempts] + shots[:min(6, max_attempts)] + [stage_photo(item_key, subject)], notes


def _real(cands: list[PhotoChoice]) -> bool:
    return any(c.get("card_type") != "stage" for c in cands)


# ---- public API -----------------------------------------------------------------------------------

def _spend(calls: int) -> list[SpendRow]:
    return [{"purpose": "flickr", "usd": 0.0, "n": calls}] if calls else []


def pick_photos(api_key: str, *, subjects: list[Subject], primary: str, second: str, uses: list[PhotoUse],
                now: datetime, idx: RosterIndex, max_searches: int = 12, item_key: str = "",
                exclude_game_changers: bool = True, timeout: float = TIMEOUT_S,
                gap_s: float = SEARCH_GAP_S) -> tuple[PhotoPick, list[SpendRow], list[ErrorRow]]:
    """slot1 = the rotated best candidate (the arena when nothing else passes); slot2 = another verified
    photo of the same subject (lineUpSecondPhotos), else the best photo of `second`; candidates = the
    rest, ranked. Every Flickr search counts against max_searches (a refused set is asked once more)."""
    idx = _ensure(idx)
    history = recent_history(uses, now)
    story = story_people(subjects, primary, idx)
    item_key = item_key or primary or story.subject
    searcher = _Searcher(api_key, max_searches, timeout=timeout, gap_s=gap_s)
    notes: list[str] = []
    texts = search_texts(story.person, story.team, story.named)
    responses = searcher.run(texts, retry=bool(story.person and not story.person.get("unrostered"))) if texts else []
    cands, cnotes = build_candidates(responses, story, idx, now=now, item_key=item_key,
                                     exclude_game_changers=exclude_game_changers)
    notes += cnotes
    if not story.person and not _real(cands):
        for p in story.named:
            alt = _Story(p, story.team, [], p["handle"].lower())
            got, gnotes = build_candidates(responses, alt, idx, now=now, item_key=item_key,
                                           exclude_game_changers=exclude_game_changers)
            if _real(got):
                cands, story = got, alt
                notes += gnotes
                notes.append(f"no subject of its own, so the card shows {p['handle']}, who the story names")
                break
    rotated = rotate_photos(cands, history, lambda c: story.subject)
    slot1 = rotated[0] if rotated else None
    seconds = line_up_second_photos(rotated, slot1, 4, history, story.subject) if slot1 else []
    slot2 = seconds[0] if seconds else None
    if slot2 is None and second and slot1 is not None and not _same(second, primary) and searcher.left > 0:
        other = story_people(subjects, second, idx)
        if other.subject and other.subject != story.subject:
            more = searcher.run(search_texts(other.person, other.team, []), retry=False)
            got, _ = build_candidates(more, other, idx, now=now, item_key=item_key,
                                      exclude_game_changers=exclude_game_changers)
            got = [c for c in rotate_photos(got, history, lambda c: other.subject)
                   if c.get("card_type") != "stage" and c.get("flickr_id") != (slot1 or {}).get("flickr_id")]
            if got:
                slot2 = got[0]
                notes.append(f"the second image shows {second}: no second photo of {primary or story.subject} passed")
    if slot1 is not None and slot1.get("card_type") == "stage":
        notes.append(f"no Riot photo of {primary or story.subject or 'the subject'} passed the identity rules, "
                     f"so image 1 is the arena")
    used = {photo_key(c) for c in (slot1, slot2) if c}
    rest = [c for c in rotated if photo_key(c) not in used]
    pick: PhotoPick = {"slot1": slot1, "slot2": slot2, "candidates": rest, "notes": notes}
    return pick, _spend(searcher.calls), searcher.errors


def search_player_photos(api_key: str, name: str, idx: RosterIndex, *, now: datetime,
                         limit: int = 40, timeout: float = TIMEOUT_S,
                         gap_s: float = SEARCH_GAP_S) -> tuple[list[PhotoChoice], list[SpendRow], list[ErrorRow]]:
    """The picker's player tiles: identity-checked photos of one person (or group shots of one team),
    tier then portrait then newest. Up to 8 searches (handle and spoken form on the 4 accounts)."""
    idx = _ensure(idx)
    name = str(name or "").strip()
    if not name:
        return [], [], []
    story = story_people([], name, idx)
    story.team = None if story.person else story.team
    searcher = _Searcher(api_key, 8, timeout=timeout, gap_s=gap_s)
    texts = search_texts(story.person, story.team, [])
    responses = searcher.run(texts, retry=bool(story.person and not story.person.get("unrostered")))
    photos = _collect(responses, True)
    if story.person:
        found, _notes, _tags, _b = _person_candidates(photos, story.person, None, idx, now, PHOTO_MAX_AGE_MONTHS,
                                                      story.subject)
    else:
        found = _team_photos(photos, story.team, idx, now, PHOTO_MAX_AGE_MONTHS, max(1, limit), story.subject)
    return found[:max(0, limit)], _spend(searcher.calls), searcher.errors


_SIZE_FULL = ("Large 2048", "Large 1600", "Large", "Medium 800")
_SIZE_THUMB = ("Medium 800", "Medium 640", "Large")


def photo_by_id(api_key: str, photo_id: str, *, timeout: float = TIMEOUT_S) -> tuple[PhotoChoice | None, list[SpendRow], list[ErrorRow]]:
    """One photo by Flickr id: flickr.photos.getSizes for the URLs (the 2048 size, the 800 size as the
    thumb), flickr.photos.getInfo for owner, date and caption. None when Flickr has no such photo."""
    pid = str(photo_id or "").strip()
    if not re.fullmatch(r"[0-9]{5,20}", pid):
        return None, [], [{"source": "flickr", "error": f"not a Flickr photo id: {pid[:40]!r}"}]
    errors: list[ErrorRow] = []
    sizes_resp = _call(api_key, {"method": "flickr.photos.getSizes", "photo_id": pid}, timeout)
    calls = 1
    if sizes_resp.get("stat") != "ok":
        errors.append({"source": "flickr", "error": f"getSizes {pid}: {sizes_resp.get('message') or 'refused'}"})
        return None, _spend(calls), errors
    sizes = [s for s in ((sizes_resp.get("sizes") or {}).get("size") or []) if isinstance(s, dict) and s.get("source")]
    by_label = {str(s.get("label") or ""): s for s in sizes}
    full = next((by_label[label] for label in _SIZE_FULL if label in by_label), None)
    if full is None:
        fitting = [s for s in sizes if 0 < _num(s.get("width")) <= 2048 and str(s.get("label")) != "Original"]
        full = max(fitting, key=lambda s: _num(s.get("width")), default=None)
    if full is None:
        errors.append({"source": "flickr", "error": f"getSizes {pid}: no usable size"})
        return None, _spend(calls), errors
    thumb = next((by_label[label] for label in _SIZE_THUMB if label in by_label), full)
    w, h = _num(full.get("width")), _num(full.get("height"))
    out: PhotoChoice = {"src": "flickr", "url": str(full["source"]), "thumb": str(thumb["source"]), "flickr_id": pid,
                        "owner": "", "shoot": f"photo:{pid}", "title": "", "event": "", "taken_at": "", "w": w, "h": h,
                        "portrait": h > w, "frontal": False, "subject": "", "lenient": False, "card_type": ""}
    info = _call(api_key, {"method": "flickr.photos.getInfo", "photo_id": pid}, timeout)
    calls += 1
    photo = info.get("photo") if info.get("stat") == "ok" else None
    if isinstance(photo, dict):
        owner = photo.get("owner") or {}
        nsid = str(owner.get("nsid") or "") if isinstance(owner, dict) else ""
        title = (photo.get("title") or {}).get("_content", "") if isinstance(photo.get("title"), dict) else ""
        desc = (photo.get("description") or {}).get("_content", "") if isinstance(photo.get("description"), dict) else ""
        taken_raw = str((photo.get("dates") or {}).get("taken") or "") if isinstance(photo.get("dates"), dict) else ""
        taken = parse_when(taken_raw.replace(" ", "T") + "Z") if taken_raw else None
        name = OWNERS.get(nsid) or (str(owner.get("path_alias") or owner.get("username") or nsid)
                                    if isinstance(owner, dict) else nsid)
        out.update({"owner": nsid, "title": str(title or ""), "event": _event_label(desc, title, taken),
                    "taken_at": iso(taken) if taken else ""})
        if taken and name:
            out["shoot"] = f"{name}:{taken.strftime('%Y-%m-%d')}"
    else:
        errors.append({"source": "flickr", "error": f"getInfo {pid}: {info.get('message') or 'no photo'}"})
    return out, _spend(calls), errors
