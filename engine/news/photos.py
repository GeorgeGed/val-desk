"""Riot Flickr search, identity rule, rotation, candidates (NEWS-PORT §8). OWNER: photos lane.
Never downloads image bytes (the CDN 403s Google Cloud); returns URLs only.

Ported from valbot-n8n code/photo-identity.js (caption cast, tag forms, sides, rotation, second image)
and code/flickr-candidates.js (run + runNamed): the identity rule, batch-tag distrust, tiers, the
team-shot fallback and the arena photo. Not ported: the lenient copies (the engine has no face model;
the Mac helper crops and refuses on its own rails).
val-desk differences, per NEWS-PORT: a Flickr refusal never holds the story (a note, then the
fallbacks), `url_c` is requested for thumbnails, and an empty search text is never sent.

Photos lane (Dec 2026), from the Quote Desk's newer rules (worker/hermes_images) and George's notes:
a short or common handle is searched by Riot's tag too ("pho" as text matches "Photo by" in every
caption); a caption with a position marker or two quoted nicknames is never one person's photo; a
player's handle written as a coach, or a namesake's team, is someone else; this season before the
tidier portrait; a shoot is the caption's own date; a shoot used in the last 12 hours goes to the back
and the wrap comes back newest first; team shots must show faces (never "walk onstage", "leaving",
"huddle"); the people a story names are searched when it has no subject; the second image is another
shoot or another subject, never the same frame or the same burst; the person's VALORANT Liquipedia
photo (news/lpphotos.py, through `lp_lookup`) comes before any arena frame; game news gets iconic
trophy lifts (news/moments.py); and nothing already on the visible desk (`avoid`) is used again.
"""
from __future__ import annotations

import html as _html
import re
import time
import unicodedata
from datetime import datetime, timedelta
from typing import Any, Callable

import requests

from ._jsre import js, js_escape
from ._util import iso, parse_when, scrub
from .moments import ICONIC, pick_moments, team_moments
from .roster import _ensure, find_person, find_team, team_codes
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
# A text search this large matched ordinary words, not the handle: "pho" answers 79,837 photos on
# valorantesports because every caption says "Photo by". Riot's own tag finds his six (13 Dec 2026).
DROWNED_TOTAL = 5000
SHORT_HANDLE = 3            # handles this short are searched by tag, never by text
REUSE_COOLDOWN_S = 12 * 3600   # a shoot shown this recently goes behind every older one (Quote Desk rotation)
BACKGROUND_MAX = 5          # people a subjectless story names, searched in turn
PLAYER_ROLES = ("player", "inactive", "sub", "stand-in", "substitute")
# Who may stand in for a card's subject, by George's 14 Dec chain (teammates, then coaches and org staff), current
# only (19 Dec 2026, current_member): a player or sub not benched, a coach or staff member not marked inactive.
STANDIN_ROLES = ("player", "sub", "stand-in", "substitute")
STAFF_ROLES = re.compile(r"coach|manager|analyst|owner|staff|ceo|founder")
# A story about one person with no usable photo of them. False, George's 14 Dec chain: their team's frame, else
# its logo card, beside one current teammate or staff member. True: the logo card and an event frame, nobody
# else's face (19 Dec 2026, #514 "Sharks has left Xi Lai Gaming" showed his teammate NoMan). On since George,
# 19 Dec 2026: "yes switch it to logo - the arena shots suck we need alternatives".
ONE_PERSON_NO_PHOTO_LOGO_ONLY = True
# An event's own art card (its Liquipedia event page's mark on a dark ground, desk/alternatives.py (e)) in place of
# an arena frame. Off: George, 20 Sep 2026: "never a plain graphic", and a KICKOFF or LCQ mark on dark navy is
# one. While it is off the arena stays the last resort (coordinator, photos8, 19 Dec 2026).
EVENT_ART_FRAMES = False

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

# Event frames (photos lane, round 2, 14 Dec 2026). George: "make sure we're always posting with 2 images."
# When nothing of a story's own passes, its images come from the event or league its subject is tied to, then
# from recent VCT events, two different shoots while another is left. Each frame was looked at as a 5:7 centre
# crop: wide arena shots, nobody identifiable, no team's branding filling the frame. Riot's vctpacific uploads
# carry no captions, so those frames are labelled by the account's league and the day they were taken.
# (flickr id, league, label, shoot, url_k, url_c, w, h, owner, global): `global` frames serve every league.
_EVENTS = [
    ("55592675451", "china", "VALORANT Champions Shanghai arena", "valorantesports:2026-10-16", "https://live.staticflickr.com/65535/55592675451_2fa2e025a6_k.jpg", "https://live.staticflickr.com/65535/55592675451_d0186ab7f1_c.jpg", 2048, 1366, "192820496@N05", True),
    ("55592835919", "china", "VALORANT Champions Shanghai arena", "valorantesports:2026-10-16", "https://live.staticflickr.com/65535/55592835919_e146897e66_k.jpg", "https://live.staticflickr.com/65535/55592835919_54f3b32f24_c.jpg", 2048, 1366, "192820496@N05", True),
    ("55593151830", "china", "VALORANT Champions Shanghai arena", "valorantesports:2026-10-16", "https://live.staticflickr.com/65535/55593151830_fde8fa5557_k.jpg", "https://live.staticflickr.com/65535/55593151830_05d3868f46_c.jpg", 2048, 1366, "192820496@N05", True),
    ("55593151750", "china", "VALORANT Champions Shanghai arena", "valorantesports:2026-10-16", "https://live.staticflickr.com/65535/55593151750_ed439897d2_k.jpg", "https://live.staticflickr.com/65535/55593151750_68729e94ea_c.jpg", 2048, 1366, "192820496@N05", True),
    ("55550972667", "china", "VALORANT Champions Shanghai arena", "valorantesports:2026-09-26", "https://live.staticflickr.com/65535/55550972667_aefdba14d4_k.jpg", "https://live.staticflickr.com/65535/55550972667_3fc9a1f0bb_c.jpg", 2048, 1366, "192820496@N05", True),
    ("55527493221", "pacific", "VCT Pacific arena", "vctpacific:2026-09-06", "https://live.staticflickr.com/65535/55527493221_575109f48e_k.jpg", "https://live.staticflickr.com/65535/55527493221_3275f5090b_c.jpg", 2048, 1365, "197987658@N08", False),
    ("55527493211", "pacific", "VCT Pacific arena", "vctpacific:2026-09-06", "https://live.staticflickr.com/65535/55527493211_173aab28d2_k.jpg", "https://live.staticflickr.com/65535/55527493211_6e4fdf8887_c.jpg", 2048, 1365, "197987658@N08", False),
    ("55527644654", "pacific", "VCT Pacific arena", "vctpacific:2026-09-06", "https://live.staticflickr.com/65535/55527644654_7a3088509b_k.jpg", "https://live.staticflickr.com/65535/55527644654_1cd4e62094_c.jpg", 2048, 1365, "197987658@N08", False),
    ("55527594118", "pacific", "VCT Pacific arena", "vctpacific:2026-09-06", "https://live.staticflickr.com/65535/55527594118_7feae042ed_k.jpg", "https://live.staticflickr.com/65535/55527594118_a4bdb20e90_c.jpg", 2048, 1365, "197987658@N08", False),
    ("55480940753", "emea", "VCT EMEA arena, Berlin", "vctemea:2026-08-22", "https://live.staticflickr.com/65535/55480940753_96260ec23e_k.jpg", "https://live.staticflickr.com/65535/55480940753_7a5ff7c00e_c.jpg", 2048, 1365, "191223371@N05", False),
    ("55478874818", "emea", "VCT EMEA arena, Berlin", "vctemea:2026-08-21", "https://live.staticflickr.com/65535/55478874818_9f477808b5_k.jpg", "https://live.staticflickr.com/65535/55478874818_3f070a9eda_c.jpg", 2048, 1365, "191223371@N05", False),
    ("55477379100", "emea", "VCT EMEA arena, Berlin", "vctemea:2026-08-20", "https://live.staticflickr.com/65535/55477379100_de9c8c0ad2_k.jpg", "https://live.staticflickr.com/65535/55477379100_6a7bece833_c.jpg", 2048, 1365, "191223371@N05", False),
    ("55339047479", "", "VALORANT Masters London arena", "valorantesports:2026-06-16", "https://live.staticflickr.com/65535/55339047479_5bcf266a01_k.jpg", "https://live.staticflickr.com/65535/55339047479_2a14a06ef2_c.jpg", 2048, 1366, "192820496@N05", True),
    ("55336929193", "", "VALORANT Masters London arena", "valorantesports:2026-06-15", "https://live.staticflickr.com/65535/55336929193_e04fbf64c7_k.jpg", "https://live.staticflickr.com/65535/55336929193_e2cd48a82e_c.jpg", 2048, 1366, "192820496@N05", True),
    ("55332197641", "", "VALORANT Masters London arena", "valorantesports:2026-06-13", "https://live.staticflickr.com/65535/55332197641_1b90242d69_k.jpg", "https://live.staticflickr.com/65535/55332197641_94377673ed_c.jpg", 2048, 1366, "192820496@N05", True),
    ("55135578507", "", "VALORANT Masters Santiago arena", "valorantesports:2026-03-08", "https://live.staticflickr.com/65535/55135578507_bbcbd63536_k.jpg", "https://live.staticflickr.com/65535/55135578507_f0a1af60ea_c.jpg", 2048, 1366, "192820496@N05", True),
    ("55134919275", "", "VALORANT Masters Santiago arena", "valorantesports:2026-03-07", "https://live.staticflickr.com/65535/55134919275_68af8c4f4c_k.jpg", "https://live.staticflickr.com/65535/55134919275_11dc91abee_c.jpg", 2048, 1366, "192820496@N05", True),
    ("55134914855", "", "VALORANT Masters Santiago arena", "valorantesports:2026-03-07", "https://live.staticflickr.com/65535/55134914855_4386640d13_k.jpg", "https://live.staticflickr.com/65535/55134914855_5ee1d6a879_c.jpg", 2048, 1366, "192820496@N05", True),
]
EVENT_PHOTOS: list[StockPhoto] = [
    {"key": f"event-{pid}", "label": label, "category": "event", "src": "stock", "url": url, "thumb": thumb,
     "flickr_id": pid, "owner": owner, "shoot": shoot, "title": label, "event": label,
     "taken_at": f"{shoot.rsplit(':', 1)[1]}T00:00:00.000Z", "w": w, "h": h, "portrait": False, "frontal": False,
     "subject": "", "lenient": False, "card_type": "stage", "region": region, "global": everywhere}
    for pid, region, label, shoot, url, thumb, w, h, owner, everywhere in _EVENTS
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
    "(?:is|are|was|were|gets|got)\\s+[a-z]\\w*",       # "is seen", "is interviewed", "gets introduced"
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
# An org's Game Changers side in the caption itself: "Xipto GC walk onstage".
GC_NAME = re.compile(r"\bGC\b")
# Someone else is in the frame: "(L)", "(C)", "(left)", ", right," (Quote Desk names_several_people).
_POSITION = re.compile(r"\((?:L-R|R-L|L|R|C|left|right|cent(?:re|er)|front|back)\)"
                       r"|,\s*(?:left|right|cent(?:re|er))\s*,", re.I)
_QUOTED_NAME = re.compile(r"[\"“”]([^\"“”]{1,30})[\"“”]")
# A handle written in a staff or broadcast role belongs to someone else when the subject is a player.
_STAFF_BEFORE = re.compile(r"(?:head\s+coach|assistant\s+coach|coach|analyst|manager|caster|host|"
                           r"commentator|interviewer|observer|referee)\s*[\"“”']?\s*$", re.I)
# A caption's own date: Riot's datetaken can be the processing day (Features Day frames carry several).
_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10,
           "nov": 11, "dec": 12}
_CAPTION_DATE = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})"
                           r"(?:st|nd|rd|th)?,?\s+(20\d{2})\b", re.I)
# Posed solo portraits: the frames George's identity checks trust most (player-identity-ground-truth).
_POSED = re.compile(r"\b(?:features?\s+day|media\s+day|photo\s*shoot|portrait)\b", re.I)
# A team shot's verb is the camera angle (graphics-real-photos, 16-17 Oct 2026).
_TEAM_BACKS = re.compile(r"\b(?:walk(?:s|ed|ing)?\s+(?:on|off|onto|out|in|to)\b|walk(?:s|ed|ing)?\s+(?:on|off)stage"
                         r"|leav(?:e|es|ing)\b|huddl\w*|exit(?:s|ing)?\b)", re.I)
_TEAM_FACES = re.compile(r"\b(?:react\w*|celebrat\w*|victory|victorious|win(?:s|ning)?|won|pos(?:e|es|ed|ing)|"
                         r"lift(?:s|ed|ing)?|rais(?:e|es|ed|ing)|hoist\w*|trophy|smil\w*|cheer\w*|"
                         r"high[ -]?fiv\w*|crowned|bow(?:s|ed|ing)?)\b", re.I)
# "arrive to compete" covers the whole walk-in, some frames all backs (Vitality, 17 Oct): a maybe.
_TEAM_MAYBE = re.compile(r"\barriv\w*\b", re.I)
_TEAM_LOSS = re.compile(r"\b(?:eliminat\w*|defeat\w*|lose|loses|losing|lost|loss)\b", re.I)
# "PARIS, FRANCE - " / "TORONTO, CANADA - JUNE 22: " / "Bangkok, Thailand - March 02 : " before the cast.
_CAPTION_LEAD = re.compile(r"^\s*(?:[A-Z][A-Za-z.'’ ]{1,28},\s*[A-Z][A-Za-z.'’ ]{1,28}\s+[-–—]\s+)?"
                           r"(?:[A-Za-z]{3,9}\.?\s+\d{1,2}(?:,\s*\d{4})?\s*:\s*)?")
_LIST_LR = re.compile(r"\(L-R\)\s*([^()]{3,200}?)\s+of\s+", re.I)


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


def _caption_body(raw_description: Any) -> str:
    """The caption before "(Photo by", tags stripped, entities decoded."""
    text = unescape_html(_HTML_TAG.sub(" ", str(raw_description or "")))
    return _PHOTO_BY_SPLIT.split(text, maxsplit=1)[0].strip()


def names_several_people(raw_description: Any) -> bool:
    """A position marker or two quoted nicknames: whoever the caption leads with, others are in frame."""
    body = _caption_body(raw_description)
    if _POSITION.search(body):
        return True
    quoted = {norm(m.group(1)) for m in _QUOTED_NAME.finditer(body)}
    return len(quoted) >= 2


# ---- who the caption says is in the frame (round 3, George 18 Dec 2026: "100% accurate for the images") ----
# A person photo needs Riot's caption to name that person in its cast: the quoted handle ('Wang "nobody" Senxu of
# EDward Gaming') or the handle right before "of <team>" ("nobody of EDward Gaming", Riot's 2026 style). A word
# that only appears somewhere in the caption is not a name: draft 473's "Sharks" got two "YNG Sharks, Matheus "fra"
# Fragozo" frames, and "nobody" or "Life" match any sentence. The team the caption gives must also be right for the
# day of the shoot (roster `joined`): the current team from the day they joined, any other team before it.

_CAST_CUT = re.compile(r"\s*\((?:L-R|R-L|L|R|C|left|right|cent(?:re|er)|front|back)\)\s*|,\s*(?:and\s+)?|"
                       r"\s+(?:and|with|&)\s+", re.I)
_OF = re.compile(r"\s+(of|at)\s+", re.I)        # "Neon at LEVIATÁN at the ... Media Day": a roster team only
_WORDS = re.compile(r"[^\W_]+(?:[.'’][^\W_]+)*", re.U)


def _fold_words(text: Any) -> list[str]:
    return [w for w in (fold(x) for x in _WORDS.findall(unescape_html(str(text or "")))) if w]


def handle_key(name: Any) -> str:
    """One spelling for a handle: case, accents, punctuation and leet digits folded ("d4v41" = "d4v4i")."""
    return fold(de_leet(str(name or "")))


def _team_forms(idx: RosterIndex) -> list[tuple[list[str], dict[str, Any]]]:
    got = idx.get("_photo_team_forms")
    if got is None:
        got = []
        for t in idx.get("teams") or []:
            for n in [t.get("name"), t.get("code"), *(t.get("aliases") or [])]:
                words = _fold_words(n)
                if words:
                    got.append((words, t))
        got.sort(key=lambda r: -len(r[0]))
        idx["_photo_team_forms"] = got
    return got


def _team_at(text: str, idx: RosterIndex) -> tuple[dict[str, Any] | None, int]:
    """The roster team `text` starts with (longest name or alias) and how many characters it took; (None, n) for
    a name the roster does not know ("YNG Sharks"), n = 0 when nothing like a name follows."""
    found = [(f, m) for f, m in ((fold(m.group(0)), m) for m in _WORDS.finditer(text[:80])) if f]
    words = [f for f, _m in found]
    for form, row in _team_forms(idx):
        if words[:len(form)] == form:
            n = len(form)
            # "NS RedForce": the code, then a word of the full name (Nongshim RedForce) is still the team.
            own = {w for f, r in _team_forms(idx) if r is row for w in f}
            while n < len(found) and n < len(form) + 2 and words[n] in own and len(words[n]) > 2:
                n += 1
            end = found[n - 1][1].end()
            tail = re.match(r"[^\s,;:]*", text[end:])          # "QT DIG∞": the symbol is part of the name
            return row, end + (tail.end() if tail else 0)
    m = re.match(r"\s*((?:[A-Z0-9][\w.'’∞-]*\s?){1,4})", text)
    return None, (m.end() if m else 0)


def caption_cast(raw_description: Any, idx: RosterIndex) -> list[dict[str, Any]]:
    """Everyone Riot's caption names in its cast (the words before the verb), in order: {keys: handle_key forms of
    the name, quoted: bool, around: [word before the quotes, word after], team: roster row or None, team_named:
    bool}. [] when the caption names nobody it can be sure of."""
    body = GETTY_DATELINE.sub("", _caption_body(raw_description), count=1)
    body = FIXTURE_DATELINE.sub("", body, count=1)
    cast_text = DOING.split(AT_EVENT.split(body, maxsplit=1)[0], maxsplit=1)[0].strip()
    if not cast_text or len(cast_text) > 160:
        return []
    chunks: list[tuple[str, dict[str, Any] | None, bool]] = []
    pos = 0
    for m in _OF.finditer(cast_text):
        if m.start() < pos:
            continue
        row, used = _team_at(cast_text[m.end():], idx)
        if not used or (m.group(1).lower() == "at" and row is None):
            continue
        chunks.append((cast_text[pos:m.start()], row, True))
        pos = m.end() + used
    rest = cast_text[pos:].strip(" ,")
    if rest:
        chunks.append((rest, None, False))
    out: list[dict[str, Any]] = []
    for chunk, row, named in chunks:
        for piece in _CAST_CUT.split(chunk):
            piece = (piece or "").strip()
            if not piece or NOT_A_PERSON.search(piece):
                continue
            q = _QUOTED_NAME.search(piece)
            if q:
                before = _fold_words(piece[:q.start()])[-1:]
                after = _fold_words(piece[q.end():])[:1]
                out.append({"keys": {handle_key(q.group(1))}, "quoted": True, "around": before + after,
                            "team": row, "team_named": named, "of": named})
                continue
            words = _WORDS.findall(piece)
            if not words or len(words) > 6:
                continue
            if any(_team_forms_match(words, idx)):
                continue                    # "Team Liquid", "Paper Rex": a team, not a person
            if row is None:
                # Riot's league style puts the team first: "FNATIC Veqaj at VCT EMEA Stage 1".
                trow, used = _team_at(piece, idx)
                rest = _WORDS.findall(piece[used:]) if trow is not None else []
                if 1 <= len(rest) <= 3:
                    out.append({"keys": {k for k in (handle_key("".join(rest[-n:])) for n in (1, 2, 3)
                                                     if len(rest) >= n) if k},
                                "quoted": False, "around": [], "team": trow, "team_named": True, "of": False})
                    continue
            keys = {handle_key("".join(words[-n:])) for n in (1, 2, 3) if len(words) >= n}
            out.append({"keys": {k for k in keys if k}, "quoted": False, "around": [], "team": row,
                        "team_named": named, "of": named})
    return out


_GROUP_KEYS = {handle_key(w) for w in ("players", "members", "squad", "roster", "starters", "lineup", "teammates",
                                        "coaches", "staff", "team", "teams")}


def _roster_handle_keys(idx: RosterIndex) -> set[str]:
    got = idx.get("_photo_handle_keys")
    if got is None:
        teams = {handle_key(n) for t in idx.get("teams") or [] for n in [t.get("name"), t.get("code"),
                                                                        *(t.get("aliases") or [])] if n}
        got = {handle_key(n) for p in idx.get("people") or [] for n in [p.get("handle"), *(p.get("aliases") or [])]
               if n and handle_key(n)} - teams
        idx["_photo_handle_keys"] = got
    return got


def lone_person(raw_description: Any, idx: RosterIndex) -> bool:
    """Riot's caption names one person and nobody else: a quoted nickname, "<name> of <team>", or a handle the
    roster knows ("FNATIC Veqaj"). That frame is the person's portrait, never the team (round 3, 18 Dec 2026:
    draft 473's team slot could get "NoMan of Xi Lai Gaming" on a Sharks card). A one-word team before its verb
    ("FNATIC bow onstage", "LOUD pose for a photo") and "Players of FNATIC" are not a person."""
    cast = caption_cast(raw_description, idx)
    if len(cast) != 1:
        return False
    c = cast[0]
    if c["keys"] & _GROUP_KEYS:
        return False
    return bool(c["quoted"] or c.get("of") or c["keys"] & _roster_handle_keys(idx))


def _team_forms_match(words: list[str], idx: RosterIndex) -> list[bool]:
    folded = [fold(w) for w in words]
    return [folded == form for form, _row in _team_forms(idx) if len(form) == len(folded) and len(form) > 1]


def _real_name_fits(real_name: Any, around: list[str]) -> bool:
    parts = [fold(w) for w in str(real_name or "").split() if fold(w)]
    return len(parts) >= 2 and {parts[0], parts[-1]} <= set(around)


def caption_person(raw_description: Any, person: dict[str, Any], idx: RosterIndex) -> tuple[dict[str, Any] | None, int]:
    """(this person's entry in the caption's cast or None, how many people the cast names)."""
    cast = caption_cast(raw_description, idx)
    mine = {handle_key(n) for n in [person.get("handle"), *(person.get("aliases") or [])] if handle_key(n)}
    hit = next((c for c in cast if c["keys"] & mine), None)
    if hit is not None:
        hit = {**hit, "real": hit["quoted"] and _real_name_fits(person.get("real_name"), hit["around"])}
    return hit, len(cast)


def team_fits(person: dict[str, Any], entry: dict[str, Any], day: str) -> bool:
    """The caption's team is right for the day of the shoot. From the day they `joined` their current team: that
    team only. Before it (or for a free agent): another roster team in the league of their country or of the team
    they play for now. Without a join date: their current team. Riot's full name round the quoted handle ('Wang "nobody" Senxu') vouches for any
    roster team; a team the roster does not know ("YNG Sharks": a namesake's org) needs that full name too."""
    real = bool(entry.get("real"))
    row = entry.get("team") or {}
    code = str(row.get("code") or "").upper()
    if not entry.get("team_named") or not code:
        return real
    cur = str(person.get("team_code") or "").upper()
    joined = str(person.get("joined") or "")[:10]
    if cur:
        if code == cur:
            # Not before the day they joined: "nobody of Trace" in June is another nobody. A player who rejoins loses
            # the old stint's frames (Zellsis of Sentinels, 2025; re-signed 7 Nov 2026) until the roster has stints.
            return not (joined and day and day < joined)
        if not (joined and day and day < joined):
            return real
    if real:
        return True
    # The league of their country, or of the team they play for now (S1Mon, Taiwanese, plays in China: EDG fits).
    homes = {h for h in (region_of_flag(person.get("flag")), str(person.get("team_region") or "")) if h}
    theirs = str(row.get("region") or "")
    return not homes or not theirs or theirs in homes


def role_conflict(raw_caption: Any, handle: str, role: Any) -> bool:
    """A player's handle written as "Coach X" or "host X": that photo is a namesake (Autumn the EDG coach
    is not autumn the GE player)."""
    if str(role or "").strip().lower() not in PLAYER_ROLES:     # unknown role: no rule to apply
        return False
    text = unescape_html(_HTML_TAG.sub(" ", str(raw_caption or "")))
    needle = norm(handle)
    hay = text.lower()
    if not needle:
        return False
    start = 0
    while True:
        i = hay.find(needle, start)
        if i < 0:
            return False
        j = i + len(needle)
        whole = (i == 0 or not _word_char(hay[i - 1])) and (j == len(hay) or not _word_char(hay[j]))
        if whole and _STAFF_BEFORE.search(text[max(0, i - 30):i]):
            return True
        start = i + 1


def homonym_conflict(caption: str, tags: list[str], person: dict[str, Any], idx: RosterIndex,
                     own_teams: list[str]) -> bool:
    """Another roster person shares this handle: a frame naming their team and none of ours is them."""
    mine = tag_form(person.get("handle"))
    if not mine:
        return False
    teams = {str(t.get("code") or "").upper(): t for t in idx.get("teams") or [] if t.get("code")}
    own = {tag_form(n) for n in own_teams if n}
    for row in idx.get("people") or []:
        if tag_form(row.get("handle")) != mine:
            continue
        code = str(row.get("team_code") or "").upper()
        if not code or code == str(person.get("team_code") or "").upper():
            continue
        team = teams.get(code) or {}
        names = [n for n in [team.get("name"), code, *(team.get("aliases") or [])] if n and len(str(n)) >= 2]
        theirs = any(has_word(caption, n) for n in names) or any(tag_form(n) in tags for n in names)
        ours = any(has_word(caption, n) for n in own_teams if n) or any(t in own for t in tags)
        if theirs and not ours:
            return True
    return False


def caption_day(raw_description: Any) -> str:
    """The day the caption itself names ("on May 1, 2026"), as YYYY-MM-DD, or ""."""
    m = _CAPTION_DATE.search(_caption_body(raw_description))
    if not m:
        return ""
    month, day, year = _MONTHS[m.group(1).lower()[:3]], int(m.group(2)), int(m.group(3))
    try:
        return datetime(year, month, day).strftime("%Y-%m-%d")
    except ValueError:
        return ""


def is_posed(raw_caption: Any) -> bool:
    return bool(_POSED.search(_caption_body(raw_caption)))


def team_verb_rank(raw_description: Any) -> int | None:
    """None = backs to camera (never a team card); 0 faces (react, celebrate, victory, lift, pose, bow);
    1 anything else; 2 maybe (arrive); 3 a defeat or elimination (George turned down Paper Rex's
    elimination-day bow for "a better photo of them"): last, used only when nothing else exists."""
    body = _caption_body(raw_description)
    if _TEAM_BACKS.search(body):
        return None
    if _TEAM_LOSS.search(body):
        return 3
    if _TEAM_MAYBE.search(body):
        return 2
    if _TEAM_FACES.search(body):
        return 0
    return 1


def whole_team(raw_description: Any, team_names: list[str]) -> bool:
    """The caption's subject is the team itself ("Paper Rex lift the trophy") or an (L-R) list of three or more."""
    body = _CAPTION_LEAD.sub("", _caption_body(raw_description), count=1)
    low = norm(body)
    for n in team_names:
        n = norm(n)
        if n and low.startswith(n) and (len(low) == len(n) or not _word_char(low[len(n)])):
            return True
    m = _LIST_LR.search(body)
    return bool(m) and len([p for p in re.split(r",\s*|\s+and\s+", m.group(1)) if p.strip()]) >= 3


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


def rotate_photos(candidates: list[dict[str, Any]], history: list[dict[str, Any]], subject_of=None,
                  now: datetime | None = None) -> list[dict[str, Any]]:
    """Orders candidates for rotation without crossing bands; never drops one.

    Unshown shoots first, in candidate order. With `now`, the shown ones follow the Quote Desk's wrap: a
    shoot last shown over 12 hours ago comes back newest-taken first (George: "modern/updated ones"), and
    one shown in the last 12 hours goes to the very back, least recently shown first, so the newest shoot
    is never the lead on two cards in a row. Without `now`, shown shoots come back least recently shown first."""
    usage = _Usage(history)
    cutoff = iso(now - timedelta(seconds=REUSE_COOLDOWN_S)) if now is not None else ""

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

        def newest(g: str) -> str:
            return max(str(c.get("taken_at") or "") for c in groups[g])

        keys = list(groups)
        fresh = [g for g in keys if not last_shown(g)]
        shown = [g for g in keys if last_shown(g)]
        if not cutoff:
            ordered = fresh + sorted(shown, key=last_shown)
        else:
            cool = sorted([g for g in shown if last_shown(g) <= cutoff], key=newest, reverse=True)
            hot = sorted([g for g in shown if last_shown(g) > cutoff], key=last_shown)
            ordered = fresh + cool + hot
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


# Flickr's API answered 429: nothing more is asked of it from this process for five minutes (the key is
# shared with the Quote Desk, and Flickr allows 3,600 calls an hour across all of them).
THROTTLE_COOLDOWN_S = 300.0
_throttled_until = 0.0


def flickr_paused() -> bool:
    """Flickr answered 429 in the last five minutes: nothing is asked of it until the pause ends."""
    return time.time() < _throttled_until


def _call(api_key: str, params: dict[str, str], timeout: float) -> dict[str, Any]:
    """One REST call; a failure comes back as {"stat": "fail", "message": ...} (the key scrubbed)."""
    global _throttled_until
    if time.time() < _throttled_until:
        return {"stat": "fail", "message": "Flickr asked for a pause (HTTP 429); not asked again yet",
                "throttled": True}
    query = {**params, "api_key": api_key, "format": "json", "nojsoncallback": "1"}
    try:
        r = requests.get(FLICKR_REST, params=query, timeout=timeout)
        if r.status_code == 429:
            _throttled_until = time.time() + THROTTLE_COOLDOWN_S
            return {"stat": "fail", "message": "HTTP 429", "throttled": True}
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


def tag_params(tags: str, owner: str) -> dict[str, str]:
    """Riot's own tags, exact: "pho" finds his six frames where the text search finds every "Photo by"."""
    return {"method": "flickr.photos.search", "user_id": owner, "tags": tags, "tag_mode": "any", "extras": EXTRAS,
            "per_page": "100", "sort": "date-taken-desc", "content_type": "1", "media": "photos"}


def drowned(response: dict[str, Any]) -> bool:
    """A text search that matched ordinary words: thousands of answers, the handle's own photos buried."""
    return bool(response) and response.get("stat") == "ok" and \
        _num(((response.get("photos") or {}).get("total"))) >= DROWNED_TOTAL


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
        self.plan: list[tuple[str, str, str]] = []      # every query sent, in order
        self.throttled = False                          # Flickr answered 429: nothing more this pick

    def _one(self, text: str, owner: str, gap: float, mode: str = "text") -> dict[str, Any]:
        if self.throttled:
            return {"stat": "fail", "message": "skipped: Flickr asked for a pause", "throttled": True}
        if self.calls and gap:
            _sleep(gap)
        self.calls += 1
        params = tag_params(text, owner) if mode == "tags" else search_params(text, owner)
        r = _call(self.api_key, params, self.timeout)
        if r.get("throttled"):
            self.throttled = True
            self.left = 0
        if r.get("stat") != "ok":
            what = f"tags {text!r}" if mode == "tags" else repr(text)
            self.errors.append({"source": "flickr", "error": f"search {OWNERS.get(owner, owner)} for {what}: "
                                                              f"{r.get('message') or 'refused'}"})
        return r

    def run(self, texts: list[str], *, retry: bool = True) -> list[dict[str, Any]]:
        """Each text on the 4 accounts while the budget lasts; a refused set is asked once more."""
        return self.run_plan([("text", t, o) for t in texts for o in OWNERS], retry=retry)

    def run_plan(self, queries: list[tuple[str, str, str]], *, retry: bool = True) -> list[dict[str, Any]]:
        """(mode, text or tags, owner) in order while the budget lasts; a refused set is asked once more."""
        plan = list(queries)[:max(0, self.left)]
        self.left -= len(plan)
        responses = [self._one(t, o, self.gap_s, m) for m, t, o in plan]
        if retry and plan and flickr_refused(responses) and not self.throttled:
            again = [i for i, r in enumerate(responses) if r.get("stat") != "ok"] or list(range(len(plan)))
            again = again[:self.left]  # the retry counts against the same cap (Flickr allows 3,600 calls an hour)
            self.left -= len(again)
            for i in again:
                r = self._one(plan[i][1], plan[i][2], RETRY_GAP_S, plan[i][0])
                if r.get("stat") == "ok" or responses[i].get("stat") != "ok":
                    responses[i] = r
        self.plan.extend(plan)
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
        photos = [x for x in photos if not is_game_changers_frame(x)]
    return photos


def is_game_changers_frame(x: "_Photo") -> bool:
    return bool(any(GC_TAG.search(t) for t in x.tags) or GC_TEXT.search(x.caption) or GC_NAME.search(x.raw_caption))


CAPTION_MAX = 300


def caption_text(raw_description: Any, title: Any = "") -> str:
    """Riot's caption as a reader sees it: no markup, no photographer credit, at most CAPTION_MAX characters
    (ROUND3 contract 1). The photo's title when the description is empty (Riot's 2021 uploads)."""
    text = _html.unescape(_HTML_TAG.sub(" ", str(raw_description or "")))      # "Jing&#8217;an" reads Jing’an
    text = _PHOTO_BY_SPLIT.split(text, maxsplit=1)[0]
    text = re.split(r"\s*Photo by\b", text, maxsplit=1)[0]
    text = _WS.sub(" ", text).strip(" .,;:-") or _WS.sub(" ", unescape_html(str(title or ""))).strip()
    return text if len(text) <= CAPTION_MAX else text[:CAPTION_MAX - 1].rstrip() + "…"


def _choice(x: _Photo, subject: str, **extra: Any) -> PhotoChoice:
    owner = str(x.p.get("owner") or "")
    day = caption_day(x.raw_description) or (x.taken.strftime("%Y-%m-%d") if x.taken else "")
    out: PhotoChoice = {
        "src": "flickr", "url": x.url, "thumb": x.thumb, "flickr_id": x.id, "owner": owner,
        "shoot": f"{OWNERS.get(owner, owner)}:{day}" if day else f"photo:{x.id or x.url}",
        "title": str(x.p.get("title") or ""), "event": _event_label(x.raw_description, x.p.get("title") or "", x.taken),
        "taken_at": iso(x.taken) if x.taken else "", "w": x.width, "h": x.height, "portrait": x.height > x.width,
        "frontal": bool(x.solo_caption and x.height > x.width), "subject": subject, "lenient": False, "card_type": "",
        "caption": caption_text(x.raw_description, x.p.get("title")),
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
                 subject: str, background: list[dict[str, Any]] | None = None) -> None:
        self.person = person
        self.team = team
        self.named = named                  # the people a subjectless story names, searched in turn
        self.subject = subject
        self.background = background or []  # the other people a person story names (second-image fallback)


def _person_of(name: str, sub: Subject | None, idx: RosterIndex) -> dict[str, Any]:
    team = (sub or {}).get("team_code") or ""      # the subject's own team picks between namesakes (two Laz)
    row = find_person((sub or {}).get("handle") or name, idx, team_code=team) or find_person(name, idx, team_code=team)
    flag = str((sub or {}).get("flag") or "")
    if row and team and flag and flag not in str(row.get("flag") or "") and \
            str(row.get("team_code") or "").upper() not in team_codes(team, idx):
        row = None          # another team and another flag than the card's: someone else of that name
    if row:
        home = find_team(row.get("team_code"), idx) if row.get("team_code") else None
        return {"handle": str(row.get("handle") or name), "team_code": row.get("team_code"),
                "team_region": str((home or {}).get("region") or ""),
                "aliases": list(row.get("aliases") or []), "unrostered": False,
                "role": str(row.get("role") or ""), "flag": str(row.get("flag") or "") if row.get("flag_verified") else "",
                "real_name": str(row.get("real_name") or ""), "liquipedia_page": str(row.get("liquipedia_page") or ""),
                "joined": str(row.get("joined") or "")}
    return {"handle": str(name), "team_code": (sub or {}).get("team_code"), "aliases": [], "unrostered": True,
            "role": "", "flag": "", "real_name": "", "liquipedia_page": "", "joined": ""}


_FLAG_REGION = {
    "pacific": "JP KR TH ID PH SG MY VN IN AU NZ HK TW KH MM LA BN MN PK BD LK NP",
    "americas": "US CA BR AR CL MX CO PE UY PY VE BO EC CR PA DO GT HN SV NI PR",
    "china": "CN",
    "emea": "GB FR DE ES PT IT NL BE LU CH AT SE NO DK FI IS PL CZ SK HU SI HR RS BA MK ME AL BG RO GR MD UA BY "
            "RU LV LT EE GE AM AZ KZ UZ TR IL SA AE QA KW BH OM JO LB IQ IR EG MA TN DZ LY ZA NG KE CY MT XK",
}
_ISO_REGION = {iso: region for region, isos in _FLAG_REGION.items() for iso in isos.split()}


def region_of_flag(flag: Any) -> str:
    """The VCT league of a country flag emoji ("🇹🇭" -> pacific), or ""."""
    letters = [chr(ord(ch) - 0x1F1E6 + 65) for ch in str(flag or "") if 0x1F1E6 <= ord(ch) <= 0x1F1FF]
    return _ISO_REGION.get("".join(letters[:2]), "") if len(letters) >= 2 else ""


def _team_of(name: str, sub: Subject | None, idx: RosterIndex) -> dict[str, Any]:
    row = find_team(name, idx) or (find_team((sub or {}).get("team_code"), idx) if (sub or {}).get("team_code") else None)
    if row:
        return {"name": str(row.get("name") or name), "code": row.get("code"), "aliases": list(row.get("aliases") or []),
                "region": str(row.get("region") or "")}
    return {"name": str(name), "code": (sub or {}).get("team_code"), "aliases": [],
            "region": region_of_flag((sub or {}).get("flag")), "unrostered": True}


def _same(a: Any, b: Any) -> bool:
    return bool(a) and bool(b) and norm(a) == norm(b)


def story_people(subjects: list[Subject], primary: str, idx: RosterIndex,
                 background: list[str] | None = None) -> _Story:
    """Who the card should show (person), the event team, and the people a no-subject story names.
    `background` = further names the story carries (copy.event.background_names): searched in turn when
    there is no person, kept for the second image when there is one."""
    subs = [s for s in subjects or [] if isinstance(s, dict) and s.get("name")]
    people = [s for s in subs if s.get("kind") == "person"]
    teams = [s for s in subs if s.get("kind") == "team"]
    person = team = None
    primary = str(primary or "").strip()

    # Round 3: a subject is a roster person, a roster team or nothing. "Corp GC", "@KryonEsportsGG", "geng_gold",
    # "Team Solid" or an event name searched as a person returned whoever Flickr had; now such a card gets its team's
    # logo or an event frame instead.
    def roster_person(name: str, sub: Subject | None) -> dict[str, Any] | None:
        p = _person_of(name, sub, idx)
        return None if p.get("unrostered") else p

    def roster_team(name: str, sub: Subject | None) -> dict[str, Any] | None:
        t = _team_of(name, sub, idx)
        return None if t.get("unrostered") else t

    if primary:
        hit = next((s for s in people if _same(s.get("name"), primary) or _same(s.get("handle"), primary)), None)
        if hit:
            person = roster_person(str(hit.get("handle") or hit["name"]), hit)
        else:
            thit = next((s for s in teams if _same(s.get("name"), primary) or _same(s.get("team_code"), primary)), None)
            if thit:
                team = roster_team(str(thit["name"]), thit)
            elif find_person(primary, idx):
                person = roster_person(primary, None)
            elif find_team(primary, idx):
                team = roster_team(primary, None)
    elif people:
        person = next((p for p in (roster_person(str(s.get("handle") or s["name"]), s) for s in people) if p), None)
    if team is None and teams:
        team = next((t for t in (roster_team(str(s["name"]), s) for s in teams) if t), None)
    named: list[dict[str, Any]] = []
    if not person:
        for s in people[:3]:
            p = roster_person(str(s.get("handle") or s["name"]), s)
            if p:
                named.append(p)
    extra: list[dict[str, Any]] = []
    seen = {tag_form(p["handle"]) for p in named} | ({tag_form(person["handle"])} if person else set())
    for name in background or []:
        name = str(name or "").strip()
        key = tag_form(name)
        if not key or key in seen or (team and key in {tag_form(team["name"]), tag_form(team.get("code"))}):
            continue
        seen.add(key)
        p = roster_person(name, None)
        if p:
            extra.append({**p, "background": True})
    if not person:
        named = (named + extra)[:BACKGROUND_MAX]
        extra = []
    if person:
        subject = person["handle"].lower()
    elif team:
        subject = "team:" + team["name"].lower()
    else:
        subject = ""
    return _Story(person, team, named, subject, extra[:BACKGROUND_MAX])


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


def _people_by_key(idx: RosterIndex) -> dict[str, list[dict[str, Any]]]:
    """Roster people by every handle_key form of their handle and aliases (team names left out)."""
    got = idx.get("_photo_people_by_key")
    if got is None:
        teams = {handle_key(n) for t in idx.get("teams") or [] for n in [t.get("name"), t.get("code"),
                                                                        *(t.get("aliases") or [])] if n}
        got = {}
        for p in idx.get("people") or []:
            for n in {handle_key(x) for x in [p.get("handle"), *(p.get("aliases") or [])] if x}:
                if n and n not in teams:
                    got.setdefault(n, []).append(p)
        idx["_photo_people_by_key"] = got
    return got


def lineup_since(team: dict[str, Any] | None, idx: RosterIndex) -> tuple[str, str]:
    """(the day the team's current lineup came together, who joined that day): the newest `joined` among its active
    players on the roster; ("", "") when the roster has no join date for any of them. A team frame from before
    that day shows a lineup that is gone (19 Dec 2026: #544 "won their debut match with the new roster" showed RRQ
    at Champions Paris 2025; xavi8k joined on 12 Dec 2026). Coaches and staff do not count: they are rarely in
    the frame."""
    code = str((team or {}).get("code") or "").upper()
    best = ("", "")
    if not code:
        return best
    for p in idx.get("people") or []:
        if str(p.get("team_code") or "").upper() != code or str(p.get("role") or "").strip().lower() != "player":
            continue
        if str(p.get("squad_status") or "").strip().lower() == "inactive":
            continue
        day = str(p.get("joined") or "")[:10]
        if day > best[0]:
            best = (day, str(p.get("handle") or ""))
    return best


def current_member(row: dict[str, Any] | None, staff: bool = False) -> bool:
    """A roster row of someone with its team now, who may stand in for a card's subject: a player or sub who is not
    benched (staff=False), or a coach or other staff member not marked inactive (staff=True). 19 Dec 2026: #514,
    "Sharks has left Xi Lai Gaming", showed NoMan, benched. A blank squad status counts: Liquipedia has RRQ's
    Jemkin, xffero and monyet active and LOUD's coaches Romanilly and Bati, and the roster leaves theirs blank."""
    row = row or {}
    if str(row.get("squad_status") or "").strip().lower() == "inactive":
        return False
    role = str(row.get("role") or "").strip().lower()
    return bool(STAFF_ROLES.search(role)) if staff else role in STANDIN_ROLES


def left_the_team(raw_description: Any, team: dict[str, Any] | None, idx: RosterIndex) -> str:
    """Someone Riot's caption names whom the roster now has on another team or on none: the frame shows a lineup
    that is gone (19 Dec 2026: #533's "Loud erde, Davih and lukxo", erde and lukxo LEVIATÁN's since 26 Nov; #544's
    "Monyet, Xffero, Kushy, crazyguy, Jemkin, and coach Ewok of Rex Regum Qeon"). A name the roster does not know
    proves nothing; a name it gives to several people counts as ours when any of them is on the team. Returns the
    handle, or ""."""
    code = str((team or {}).get("code") or "").upper()
    if not code:
        return ""
    by_key = _people_by_key(idx)
    for entry in caption_cast(raw_description, idx):
        if entry["keys"] & _GROUP_KEYS:
            continue
        rows = [p for k in entry["keys"] for p in by_key.get(k, [])]
        if rows and not any(str(p.get("team_code") or "").upper() == code for p in rows):
            return str(rows[0].get("handle") or "")
    return ""


def _team_photos(photos: list[_Photo], team: dict[str, Any] | None, idx: RosterIndex, now: datetime,
                 max_age_months: float, max_attempts: int, subject: str,
                 notes: list[str] | None = None, person: dict[str, Any] | None = None) -> list[PhotoChoice]:
    """The team's own Riot frames, best first. A frame stands for the team as it is now (19 Dec 2026): none from
    before its current lineup (lineup_since), none whose caption names someone who has left it (left_the_team).
    A frame whose caption names `person` (a person story's own player, build_candidates) shows that player, in
    whatever lineup they were in that day: team_fits judged that day already, so these two rules leave it be
    ("FNATIC set to part ways with Veqaj" may show Veqaj with his FNATIC teammates)."""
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

    names = team_names + [a for a in team.get("aliases") or [] if a and len(str(a)) >= 2]
    since, newest = lineup_since(team, idx)
    before: list[_Photo] = []
    gone: list[str] = []
    keep: list[tuple[_Photo, int, bool]] = []
    for x in photos:
        if not (recent(x) and names_team(x)) or CROWD.search(x.caption) or names_another(x):
            continue
        # One person in Riot's caption is that person's portrait, not the team: on a player's card it reads as the
        # player, and someone who has since left still "names" the team. Teammates come later in the chain
        # (people_shots(roster_people(...)), George's step 2), checked against the roster and the day of the shoot.
        if lone_person(x.raw_description, idx):
            continue
        verb = team_verb_rank(x.raw_description)
        if verb is None:        # walking on or off, leaving, a huddle: backs to camera
            continue
        # The team as it is now (19 Dec 2026, #544 and #533): never a frame from before its current lineup, nor
        # one whose caption names someone who has since left it.
        shows_person = person is not None and caption_person(x.raw_description, person, idx)[0] is not None
        day = caption_day(x.raw_description) or (x.taken.strftime("%Y-%m-%d") if x.taken else "")
        if since and day and day < since and not shows_person:
            before.append(x)
            continue
        who = "" if shows_person else left_the_team(x.raw_description, team, idx)
        if who:
            gone.append(who)
            continue
        keep.append((x, verb, bool(opens_re.search(x.description)) or whole_team(x.raw_description, names)))
    if notes is not None and before:
        notes.append(f"{len(before)} Riot frame{'s' if len(before) != 1 else ''} of {team['name']} predate its "
                     f"current lineup ({newest} joined on {since}), so {'they were' if len(before) != 1 else 'it was'} "
                     f"not used")
    if notes is not None and gone:
        notes.append(f"a {team['name']} frame names {gone[0]}, who has left the team, so it was not used")
    keep.sort(key=lambda t: (0 if t[2] else 1, -_season(t[0]), t[1], 0 if t[0].width > t[0].height else 1,
                             -_taken_ts(t[0])))
    out = []
    for x, verb, whole in keep[:max_attempts]:
        why = ("the team" if whole else f"names {team['name']}") + \
              {0: ", faces (react, celebrate, lift, bow)", 1: "", 2: ", maybe (arrive)", 3: ", after a defeat"}[verb]
        out.append(_choice(x, subject, card_type="group", why=why))
    return out


def _season(x: _Photo) -> int:
    day = caption_day(x.raw_description) or (x.taken.strftime("%Y-%m-%d") if x.taken else "")
    return int(day[:4]) if day[:4].isdigit() else 0


def _taken_ts(x: _Photo) -> float:
    return x.taken.timestamp() if x.taken else 0.0


def _person_candidates(photos: list[_Photo], person: dict[str, Any], team: dict[str, Any] | None, idx: RosterIndex,
                       now: datetime, max_age_months: float, subject: str) -> tuple[list[PhotoChoice], list[str], set[str], bool]:
    """(found, notes, person tag forms, tag batched)."""
    teams, people = idx.get("teams") or [], idx.get("people") or []
    notes: list[str] = []
    all_handles = [str(p.get("handle")) for p in people if p.get("handle")] + [person["handle"]]
    person_tag = tag_form(person["handle"])
    person_tags = tag_forms_for(person["handle"], all_handles)
    team_names = [n for n in ((team or {}).get("name"), (team or {}).get("code")) if n]
    team_tags = {tag_form(n) for n in team_names}

    def names_team(x: _Photo) -> bool:
        return not team or any(t in team_tags for t in x.tags) or any(has_word(x.caption, n) for n in team_names)

    def recent(x: _Photo) -> bool:
        if x.taken_bad:
            return False
        return not x.taken or (now - x.taken).total_seconds() / (30.44 * 86400) <= max_age_months

    own_team_names = [n for n in ((team or {}).get("name"), (team or {}).get("code")) if n]
    if person.get("team_code"):
        row = next((t for t in teams if str(t.get("code") or "").upper() == str(person["team_code"]).upper()), None)
        own_team_names += [n for n in ((row or {}).get("name"), (row or {}).get("code")) if n]
    matched: list[_Photo] = []
    for x in photos:
        # Round 3: Riot's caption names this person in its cast (quoted handle, or "<handle> of <team>"), alone,
        # in a team that is right for the day of the shoot. A tag or a word elsewhere in the caption is not enough.
        entry, count = caption_person(x.raw_description, person, idx)
        if entry is None or count != 1:
            continue
        day = caption_day(x.raw_description) or (x.taken.strftime("%Y-%m-%d") if x.taken else "")
        if not team_fits(person, entry, day):
            continue
        x.solo_caption = True
        # Quote Desk rails: someone else in frame, or a namesake (a coach, another team's player).
        if names_several_people(x.raw_description) or role_conflict(x.raw_caption, person["handle"], person.get("role")):
            continue
        if homonym_conflict(x.caption, x.tags, person, idx, own_team_names):
            continue
        # A handle the roster does not know is anybody's: Riot's caption naming "Surf" alone is a Surf, not
        # necessarily ours (draft 182 found XERXIA's 2022 Surf for a Xipto story). Such a frame must name the
        # story's team; Riot's own player tag keeps the fixture check below (n8n's Kachoww case).
        if person.get("unrostered") and team and not x.tag_only and not names_team(x):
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
    # Current team and recent first (tier), then this season before an older one even when the old frame is
    # the tidier portrait (George, 28 Sep 2026), then posed solo portraits, then portrait, then newest.
    found.sort(key=lambda t: (t[1], -_season(t[0]), 0 if is_posed(t[0].raw_description) else 1,
                              0 if t[0].height > t[0].width else 1, -_taken_ts(t[0])))
    out = []
    for x, tier in found:
        why = (f"{person['handle']} alone in Riot's caption" if x.solo_caption else
               f"{person['handle']} the only roster tag") + (", current team and recent" if tier == 1 else "")
        out.append(_choice(x, subject, tier=tier, why=why))
    return out, notes, set(person_tags), batched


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
        return _team_photos(photos, team, idx, now, max_age_months, max_attempts, subject, notes) + \
            [stage_photo(item_key, subject)], notes
    failed = sum(1 for r in responses or [] if r and r.get("stat") and r.get("stat") != "ok")
    if failed:
        notes.append(f"Flickr refused {failed} of {len(responses)} lookups, so a photo of {person['handle']} "
                     f"cannot be ruled out")
    found, pnotes, person_tags, batched = _person_candidates(photos, person, team, idx, now, max_age_months, subject)
    notes += pnotes
    ids = {c["flickr_id"] for c in found}

    def frame_names_person(x: _Photo) -> bool:
        """A team frame counts for a person only when its caption's cast names them, in the right team for the day
        (round 3: "YNG Sharks" frames are not Sharks)."""
        entry, _count = caption_person(x.raw_description, person, idx)
        day = caption_day(x.raw_description) or (x.taken.strftime("%Y-%m-%d") if x.taken else "")
        return entry is not None and team_fits(person, entry, day)

    by_id = {x.id: x for x in photos}
    shots = [c for c in _team_photos(photos, team, idx, now, max_age_months, max_attempts, subject, person=person)
             if c["flickr_id"] not in ids and frame_names_person(by_id[c["flickr_id"]])]
    return found[:max_attempts] + shots[:min(6, max_attempts)] + [stage_photo(item_key, subject)], notes


def _real(cands: list[PhotoChoice]) -> bool:
    return any(c.get("card_type") != "stage" for c in cands)


# ---- public API -----------------------------------------------------------------------------------

def _spend(calls: int) -> list[SpendRow]:
    return [{"purpose": "flickr", "usd": 0.0, "n": calls}] if calls else []


GLOBAL_OWNER = "192820496@N05"
REGIONAL_OWNER = {"americas": "197181792@N06", "emea": "191223371@N05", "pacific": "197987658@N08"}


def _owners_for(region: str, narrow: bool) -> list[str]:
    """Every account; narrowed to valorantesports plus the team's own league when the region is known."""
    region = str(region or "").lower()
    if narrow and region in REGIONAL_OWNER:
        return [GLOBAL_OWNER, REGIONAL_OWNER[region]]
    if narrow and region == "china":
        return [GLOBAL_OWNER]
    return list(OWNERS)


class _Lookups:
    """Every Flickr answer of one pick by query, so the second subject never repeats a search, and the
    handle a text search drowns is asked again by Riot's own tag on that account."""

    def __init__(self, searcher: _Searcher, idx: RosterIndex) -> None:
        self.searcher = searcher
        self.done: dict[tuple[str, str, str], dict[str, Any]] = {}
        self.handles = [str(p.get("handle")) for p in idx.get("people") or [] if p.get("handle")]

    def run(self, queries: list[tuple[str, str, str]], *, retry: bool) -> list[dict[str, Any]]:
        todo, seen = [], set()
        for m, t, o in queries:
            k = (m, t.lower(), o)
            if k not in self.done and k not in seen:
                seen.add(k)
                todo.append((m, t, o))
        got = self.searcher.run_plan(todo, retry=retry) if todo else []
        for (m, t, o), r in zip(todo, got):
            self.done[(m, t.lower(), o)] = r
        return [self.done[(m, t.lower(), o)] for m, t, o in queries if (m, t.lower(), o) in self.done]

    def person(self, p: dict[str, Any], owners: list[str], *, retry: bool) -> list[dict[str, Any]]:
        handle = str(p.get("handle") or "").strip()
        if not handle:
            return []
        texts = [handle] + ([spoken(handle)] if spoken(handle) and spoken(handle).lower() != handle.lower() else [])
        out = self.run([("text", t, o) for t in texts for o in owners], retry=retry)
        forms = ",".join(tag_forms_for(handle, self.handles + [handle]))
        sunk = [o for o in owners if drowned(self.done.get(("text", handle.lower(), o)) or {})]
        if forms and sunk:
            out += self.run([("tags", forms, o) for o in sunk], retry=False)
        return out


def is_game_changers_story(story: _Story, text: str) -> bool:
    names = " ".join(str(n or "") for n in [(story.team or {}).get("name"), *((story.team or {}).get("aliases") or [])])
    return bool(GC_NAME.search(names) or re.search(r"\bgozen\b", names, re.I) or GC_TEXT.search(norm(text)))


def _key_of(c: dict[str, Any] | None) -> str:
    return str((c or {}).get("flickr_id") or (c or {}).get("url") or (c or {}).get("key") or "")


def pick_photos(api_key: str, *, subjects: list[Subject], primary: str, second: str, uses: list[PhotoUse],
                now: datetime, idx: RosterIndex, max_searches: int = 12, item_key: str = "",
                exclude_game_changers: bool = True, timeout: float = TIMEOUT_S,
                gap_s: float = SEARCH_GAP_S, background: list[str] | None = None, text: str = "",
                avoid: Any = None, lp_lookup: Callable[..., list[PhotoChoice]] | None = None,
                logo_lookup: Callable[[dict[str, Any]], PhotoChoice | None] | None = None,
                ) -> tuple[PhotoPick, list[SpendRow], list[ErrorRow]]:
    """Two different, verified photos for one story; candidates = the rest, ranked.

    Image 1, first that exists: the person alone (Riot caption or their only roster tag; current team and
    this season first), their own VALORANT Liquipedia photo, a team frame naming them, their team's own
    shot; for a story with no person: the team's shots that show faces, then the people the story names
    (`background` too) in turn, their Liquipedia photos, iconic trophy lifts the story fits (`text`), the
    team's current players and then its current coaches and staff standing in, and only then the arena.
    Image 2: another shoot of the same subject (another day, never the same burst), the `second` subject,
    the story's team, the people it names, a current teammate, then a current coach or staff member standing
    in (George's 14 Dec chain), Liquipedia, a moment, and last a different arena frame. Nothing in `avoid`
    (photo ids and URLs already on the visible desk) is used.
    Every Flickr search counts against max_searches (a refused set is asked once more); `lp_lookup(people,
    team)` is called at most once, only when Flickr has nothing for the people concerned.

    A team story whose team has no Riot frame of its own left: its own trophy lifts, then its logo card
    (`logo_lookup(team)`, None when the pack has no card for it), and only then the people the post names
    in passing; image 2 then goes on to the `second` subject before them (George, 18 Dec 2026, #475). A team
    without a logo card keeps the order above. Someone the post only names in passing (not the card's own
    subject, not the `second` subject) never fills both images. A stand-in is current (current_member: never a
    benched player or former staff), seen in the team's colours in the last 18 months (tier 1), and one per card:
    never in both images, never beside another stand-in (19 Dec 2026: #514 showed NoMan, benched, for Xi Lai
    Gaming; #533 showed LOUD's coaches Bati and Romanilly together). ONE_PERSON_NO_PHOTO_LOGO_ONLY keeps a story
    about one person with no usable photo of them to their team's logo card and an event frame."""
    idx = _ensure(idx)
    history = recent_history(uses, now)
    story = story_people(subjects, primary, idx, background=background)
    orig_person = story.person          # the story's own person; a team story may borrow a named one below
    # The copy's second subject, and the people the post only names in passing: the ones a story with no person
    # of its own searches in turn, and the background names. The second subject is never "in passing".
    second_story = story_people(subjects, second, idx) if second and not _same(second, primary) else None
    passing = {norm(p.get("handle")) for p in [*story.named, *story.background] if p.get("handle")}
    if second_story is not None and second_story.person:
        passing.discard(norm(second_story.person.get("handle")))
    item_key = item_key or primary or story.subject
    exclude = exclude_game_changers and not is_game_changers_story(story, text)
    searcher = _Searcher(api_key, max_searches, timeout=timeout, gap_s=gap_s)
    look = _Lookups(searcher, idx)
    notes: list[str] = []
    why: dict[str, str] = {}
    skip = {str(a) for a in (avoid or []) if a}
    retry = bool(story.person and not story.person.get("unrostered"))
    had_person = story.person is not None
    region = str((story.team or {}).get("region") or "")

    def avoided(c: dict[str, Any]) -> bool:
        if str(c.get("card_type") or "") == "logo":
            return False        # a logo card is the team's mark, not a frame: two of its cards may both show it
        return bool(skip) and (_key_of(c) in skip or str(c.get("url") or "") in skip)

    # 1. Flickr: the person (text, then Riot's tag where the text drowned), the team, the people it names.
    responses: list[dict[str, Any]] = []
    if story.person:
        responses += look.person(story.person, list(OWNERS), retry=retry)
    if story.team:
        responses += look.run([("text", story.team["name"], o) for o in OWNERS], retry=retry)
    if not story.person:
        for p in story.named:
            responses += look.person(p, _owners_for(region, bool(p.get("background"))), retry=retry)
    named_people = list(story.named)
    cands, cnotes = build_candidates(responses, story, idx, now=now, item_key=item_key, exclude_game_changers=exclude)
    notes += cnotes
    # George, 18 Dec 2026 (#475 "troizyyy stands in for Kicks"): Mandatory had no photo of its own, so both images
    # went to Kicks, whom the post only names. A team story with no Riot frame of the team left shows the team's
    # logo card before anyone the post names in passing. A team with no card in the pack keeps today's order.
    team_logo: PhotoChoice | None = None
    if logo_lookup and story.team and not story.person and \
            not [c for c in cands if c.get("card_type") == "group" and not avoided(c)]:
        try:
            got = logo_lookup(story.team)
        except Exception as exc:  # noqa: BLE001 - the logo is a nicety: the order below still fills the card
            got = None
            notes.append(f"the logo lookup failed ({type(exc).__name__})")
        if isinstance(got, dict) and got:
            team_logo = {**got, "card_type": "logo", "subject": str(got.get("subject") or story.subject),  # type: ignore[typeddict-item]
                         "why": str(got.get("why") or f"{story.team['name']}'s logo card: no Riot photo of the "
                                                      f"team itself")}
    if not story.person and not _real(cands) and team_logo is None:
        for p in story.named:
            alt = _Story(p, story.team, [], p["handle"].lower())
            got, gnotes = build_candidates(responses, alt, idx, now=now, item_key=item_key,
                                           exclude_game_changers=exclude)
            if _real(got):
                cands, story = got, alt
                notes += gnotes
                notes.append(f"no subject of its own, so the card shows {p['handle']}, who the story names")
                break
    stage = [c for c in cands if c.get("card_type") == "stage"]
    real = [c for c in cands if c.get("card_type") != "stage"]
    photos = _collect(responses, exclude)
    other = second_story
    if other is not None and (not other.subject or other.subject == story.subject):
        other = None

    lp_cache: dict[str, list[PhotoChoice]] = {}
    lp_asked = False

    def liquipedia(people: list[dict[str, Any]]) -> list[PhotoChoice]:
        """Everyone this story could need, asked once (one request covers 50 people)."""
        nonlocal lp_asked
        people = [p for p in people if p and p.get("handle")]
        if not lp_lookup or not people:
            return []
        if not lp_asked:
            lp_asked = True
            everyone, seen_h = [], set()
            for p in people + ([story.person] if story.person else []) + ([other.person] if other and other.person else []) \
                    + list(story.background) + named_people:
                h = str((p or {}).get("handle") or "").lower()
                if h and h not in seen_h:
                    seen_h.add(h)
                    everyone.append(p)
            try:
                for c in lp_lookup(everyone, story.team) or []:
                    if isinstance(c, dict) and c.get("url"):
                        lp_cache.setdefault(str(c.get("subject") or "").lower(), []).append(c)
            except Exception as exc:  # noqa: BLE001 - Liquipedia is a fallback; the story never waits for it
                notes.append(f"Liquipedia lookup failed ({type(exc).__name__})")
        return [c for p in people for c in lp_cache.get(p["handle"].lower(), [])]

    def team_shots(team: dict[str, Any] | None) -> list[PhotoChoice]:
        if not team:
            return []
        subject = "team:" + str(team["name"]).lower()
        return rotate_photos(_team_photos(photos, team, idx, now, PHOTO_MAX_AGE_MONTHS, PHOTO_MAX_ATTEMPTS, subject),
                             history, lambda c: subject, now)

    def people_shots(people: list[dict[str, Any]]) -> list[PhotoChoice]:
        out: list[PhotoChoice] = []
        for p in people:
            got, _n, _t, _b = _person_candidates(photos, p, story.team, idx, now, PHOTO_MAX_AGE_MONTHS,
                                                 p["handle"].lower())
            out += rotate_photos(got, history, lambda c, s=p["handle"].lower(): s, now)
        return out

    def roster_people(team: dict[str, Any] | None, staff: bool) -> list[dict[str, Any]]:
        """The team's current players (staff=False) or its current coaches and other staff (staff=True), from the
        roster (current_member), never the story's own person, its second subject or the people it names: image
        2's next steps (George, 14 Dec 2026)."""
        code = str((team or {}).get("code") or "").upper()
        if not code:
            return []
        taken = {str(p.get("handle") or "").lower() for p in [story.person, other.person if other else None,
                                                              *named_people, *story.background] if p}
        out: list[dict[str, Any]] = []
        for row in idx.get("people") or []:
            handle = str(row.get("handle") or "")
            if str(row.get("team_code") or "").upper() != code or not handle or handle.lower() in taken:
                continue
            if current_member(row, staff):
                out.append(_person_of(handle, None, idx))
        return out[:8]

    crew_subjects = {norm(p.get("handle")) for p in roster_people(story.team, False) + roster_people(story.team, True)
                     if p.get("handle")}

    def standin_shots(staff: bool) -> list[PhotoChoice]:
        """Photos of the team's current players or staff standing in, only in the team's colours and recent (tier
        1): never in an old team's shirt or a lineup that is gone."""
        return [c for c in people_shots(roster_people(story.team, staff)) if c.get("tier") == 1]

    lifts_noted: set[str] = set()

    def moments(team: dict[str, Any] | None = None) -> list[PhotoChoice]:
        """A team's own trophy lifts; for a story with no one in it, the iconic moments it fits. A lift shows the
        lineup that won it, so one from before the team's current lineup (lineup_since) is only for a story
        about the game's history (moments.ICONIC). 19 Dec 2026: with LOUD's frames gone, #533's Kickoff bracket
        got LOUD's 2022 Champions lift, a team whose five players all joined since."""
        team = team or story.team
        if team:
            subject = "team:" + str(team["name"]).lower()
            lifts = [{**m, "subject": subject} for m in team_moments([team["name"], team.get("code"),
                                                                      *(team.get("aliases") or [])])]
            since, newest = lineup_since(team, idx)
            old = [m for m in lifts if since and str(m.get("taken_at") or "")[:10] < since]
            if old and not ICONIC.search(str(text or "")):
                if team["name"] not in lifts_noted:
                    lifts_noted.add(team["name"])
                    n = len(old)
                    notes.append(f"{team['name']}'s trophy lift{'s' if n != 1 else ''} predate{'' if n != 1 else 's'} "
                                 f"its current lineup ({newest} joined on {since}), so "
                                 f"{'they were' if n != 1 else 'it was'} not used")
                lifts = [m for m in lifts if m not in old]
            return lifts
        return [] if story.person or named_people else pick_moments(text, item_key)

    # The switch: a story about one person with no usable photo of them shows nobody else (seconds below).
    logo_only = ONE_PERSON_NO_PHOTO_LOGO_ONLY and orig_person is not None

    # 2. Image 1's pool, best first.
    if story.person:
        solo = [c for c in real if not c.get("card_type")]
        shots = [c for c in real if c.get("card_type") == "group"]
        lp = liquipedia([story.person]) if not [c for c in solo if not avoided(c)] else []
        # Nothing of the person: their team's own frame (George's chain), unless the switch keeps the card to the
        # team's logo (desk/photopick.py logos_for_arenas turns the arena into it) and an event frame.
        own = team_shots(story.team) if not logo_only and not [c for c in solo + lp + shots if not avoided(c)] else []
        pool = solo + lp + shots + own
    elif team_logo is not None:
        # The team's own pictures first (frames on the desk already, then its own trophy lifts), then its logo
        # card, and only then the people the post names in passing (candidates for New photo and the panel).
        group = [c for c in real if c.get("card_type") == "group"]
        pool = group + moments() + [team_logo] + people_shots(named_people)
    else:
        group = [c for c in real if c.get("card_type") == "group"]
        free_group = [c for c in group if not avoided(c)]
        named = people_shots(named_people) if not free_group else []
        lp = liquipedia(named_people) if not free_group and len([c for c in named if not avoided(c)]) < 2 else []
        lifts = moments() if not [c for c in free_group + named + lp if not avoided(c)] else []
        # Nothing of the team itself: its current players, then its current coaches and staff, before any arena.
        crew = (standin_shots(staff=False) + standin_shots(staff=True)
                if not [c for c in free_group + named + lp + lifts if not avoided(c)] else [])
        pool = group + named + lp + lifts + crew
    # A stand-in from the roster is no more the card's subject than someone the post names in passing, so never
    # in both images either (19 Dec 2026: with LOUD's old-lineup frames gone, #533's Kickoff bracket would have
    # shown DaviH twice), and two stand-ins never fill the two images (differs).
    passing |= crew_subjects
    ranked = rotate_photos(pool, history, lambda c: c.get("subject") or story.subject, now)
    rotated = [c for c in ranked if not avoided(c)]
    # Event frames serve every story that has nothing else (event_rows): its own league's arena first, then
    # recent VCT events; the ones off the desk first, and when all are on it, still two different ones.
    league = region or fallback_region(subjects, idx, primary)
    stage_all = rotate_photos(event_rows(league, item_key, story.subject), history, lambda c: "stage", now)
    # Off the desk first, but another league's arena only after every frame that fits, on the desk or not
    # (18 Dec 2026: Elevate's #467, an Americas card, got the VCT Pacific arena because every recent VCT event
    # frame was already on the desk).
    fits = [c for c in stage_all if event_fits(c, league)]
    wrong = [c for c in stage_all if not event_fits(c, league)]
    stage_free = ([c for c in fits if not avoided(c)] + [c for c in fits if avoided(c)] +
                  [c for c in wrong if not avoided(c)] + [c for c in wrong if avoided(c)])
    if rotated:
        slot1 = rotated[0]
    elif ranked:
        # Every real photo is already on the desk: the least recently shown one, never the arena
        # instead of a person (or team) Riot did photograph.
        slot1 = ranked[0]
        notes.append(f"every photo of {primary or story.subject} is already on the desk; image 1 repeats the one "
                     f"shown longest ago")
    else:
        slot1 = stage_free[0] if stage_free else None

    # 3. Image 2: never the same frame, never the same subject's same shoot.
    def differs(c: dict[str, Any]) -> bool:
        if not slot1 or not c or _key_of(c) == _key_of(slot1) or c.get("url") == slot1.get("url"):
            return False
        if avoided(c) and c.get("card_type") != "stage":
            return False
        same_subject = norm(c.get("subject")) == norm(slot1.get("subject"))
        if same_subject and norm(slot1.get("subject")) in passing and c.get("card_type") not in ("stage", "logo"):
            return False        # someone the post only names in passing never fills both images (#475: Kicks twice)
        if norm(c.get("subject")) in crew_subjects and norm(slot1.get("subject")) in crew_subjects and \
                c.get("card_type") not in ("stage", "logo"):
            return False        # one stand-in per card, never a second beside the first (#533: Bati, Romanilly)
        if c.get("src") == "liquipedia" and same_subject:
            # Liquipedia's editors upload Riot's own frames: the person's file is another picture only when
            # its name places it in another year than image 1.
            years = re.findall(r"\b(20\d{2})\b", str(c.get("event") or "") + " " + str(c.get("title") or ""))
            day = str(slot1.get("shoot") or "").rsplit(":", 1)[-1][:4]
            return bool(years) and day.isdigit() and day not in years and slot1.get("src") != "liquipedia"
        return not same_subject or shoot_key(c) != shoot_key(slot1) or c.get("card_type") == "stage"

    def shows_person(c: PhotoChoice | None) -> bool:
        """The choice is the story's own person: their photo, their Liquipedia file or a team frame naming them."""
        return bool(c) and c.get("card_type") not in ("stage", "logo") and norm(c.get("subject")) == norm(story.subject)

    def seconds():
        if logo_only and not shows_person(slot1):
            # ONE_PERSON_NO_PHOTO_LOGO_ONLY: no usable photo of the story's own person, so their team's logo goes on
            # image 1 (logos_for_arenas) and an event frame on image 2, nobody else's face (#514).
            yield [c for c in stage_free if shoot_key(c) != shoot_key(slot1)]
            yield stage_free
            return
        if str((slot1 or {}).get("card_type") or "") != "logo":
            # A logo card has no other shoot: image 2 goes on to the second subject, then the people the post names.
            yield line_up_second_photos(rotated or ranked, slot1, 8, history, story.subject)
        if other is not None:
            if other.person:
                more = look.person(other.person, list(OWNERS), retry=False)
                got, _ = build_candidates(responses + more, other, idx, now=now, item_key=item_key,
                                          exclude_game_changers=exclude)
                yield rotate_photos([c for c in got if c.get("card_type") != "stage"], history,
                                    lambda c: other.subject, now)
            elif other.team:
                more = look.run([("text", other.team["name"], o) for o in OWNERS], retry=False)
                photos.extend(_collect(more, exclude))
                yield team_shots(other.team)
        if had_person:
            yield team_shots(story.team)
            yield people_shots(story.background)
        else:
            yield people_shots([p for p in named_people if p["handle"].lower() != story.subject])
        # One stand-in, current only: a teammate (George's step 2), then a coach or org staff member (step 3).
        yield standin_shots(staff=False)
        yield standin_shots(staff=True)
        people = ([story.person] if story.person else []) + ([other.person] if other and other.person else []) + \
            (story.background if had_person else named_people)
        yield liquipedia(people)
        if not had_person:
            yield moments()
        elif other is not None and other.team:
            # A person story shows a trophy lift only when the copy chose the team as its second image.
            yield moments(other.team)
        # The league's event, then recent VCT events (steps 4 and 5): another shoot than image 1 first.
        yield [c for c in stage_free if shoot_key(c) != shoot_key(slot1)]
        yield stage_free

    slot2 = None
    if slot1 is not None:
        for group in seconds():
            slot2 = next((c for c in group or [] if differs(c)), None)
            if slot2 is not None:
                break

    for n, c in (("1", slot1), ("2", slot2)):
        if c:
            why[n] = str(c.get("why") or (f"the arena ({c.get('label') or STAGE_LABEL}): nothing else passed"
                                          if c.get("card_type") == "stage" else ""))
    if slot1 is not None and slot1.get("card_type") == "stage":
        notes.append(f"no Riot photo of {primary or story.subject or 'the subject'} passed the identity rules, "
                     f"so image 1 is the arena ({slot1.get('label') or STAGE_LABEL})")
    elif slot1 is not None and slot1.get("card_type") == "logo" and story.team:
        notes.append(f"no Riot photo of {story.team['name']} itself, so image 1 is its logo card, before anyone "
                     f"the post names in passing")
    used = {_key_of(c) for c in (slot1, slot2) if c}
    rest, seen = [], set(used)
    for c in rotated + (stage_free[:2] or stage):
        k = _key_of(c)
        if k and k not in seen:
            seen.add(k)
            rest.append(c)
    # A stand-in's choice says so ("passing") and names every stand-in of this pick ("crew"), on any story, and so
    # does a choice of someone a story with no person of its own names only in passing: a pick made again
    # (desk/photopick.upgrades, photojobs.same_shoot) or New photo never puts that person in both images, nor over
    # the team's logo card, nor a second stand-in beside the first.
    everyone_standing_in = sorted(crew_subjects)

    def mark(c: PhotoChoice | None) -> PhotoChoice | None:
        if c is None or c.get("card_type") in ("stage", "logo"):
            return c
        if norm(c.get("subject")) in crew_subjects:
            return {**c, "passing": True, "crew": everyone_standing_in}  # type: ignore[typeddict-unknown-key]
        if not orig_person and norm(c.get("subject")) in passing:
            return {**c, "passing": True}  # type: ignore[typeddict-unknown-key]
        return c
    slot1, slot2 = mark(slot1), mark(slot2)
    rest = [mark(c) or c for c in rest]
    pick: PhotoPick = {"slot1": slot1, "slot2": slot2, "candidates": rest, "notes": notes}
    pick["why"] = why  # type: ignore[typeddict-unknown-key]
    # Flickr asked for a pause during this pick: the desk asks again later (desk/photopick.py retry_fields).
    pick["paused"] = searcher.throttled  # type: ignore[typeddict-unknown-key]
    return pick, _spend(searcher.calls), searcher.errors


def stage_rows(item_key: str, subject: str = "") -> list[PhotoChoice]:
    """Every arena frame, this story's own first (stage_photo), so two images are two different frames."""
    first = stage_photo(item_key, subject)
    rest = [dict(p, subject=subject) for p in STAGE_PHOTOS if p.get("flickr_id") != first.get("flickr_id")]
    return [first] + rest  # type: ignore[list-item]


def _turn(rows: list[dict[str, Any]], item_key: str) -> list[dict[str, Any]]:
    """The same frames, starting at this story's own (the stage_photo hash), so two stories differ."""
    if len(rows) < 2:
        return list(rows)
    n = 0
    for ch in str(item_key or ""):
        n = (n + ord(ch)) % 9973
    k = n % len(rows)
    return rows[k:] + rows[:k]


def event_rows(region: str, item_key: str = "", subject: str = "") -> list[PhotoChoice]:
    """Every stock event frame, best first for a story with nothing else (photos lane, round 2): the league
    its subject is tied to (`region`), then recent VCT events newest first (Champions Shanghai, Masters London
    and its arena, Masters Santiago), then the other leagues' arenas. One shoot's frames stay together, this
    story's own frame first, so image 1 and image 2 come from two shoots whenever two exist."""
    region = str(region or "").lower()
    every = [dict(p) for p in EVENT_PHOTOS] + [dict(p, region="", **{"global": True}) for p in STAGE_PHOTOS]
    own = [p for p in every if region and p.get("region") == region]
    wide = [p for p in every if p not in own and p.get("global")]
    rest = [p for p in every if p not in own and p not in wide]
    out: list[dict[str, Any]] = []
    for band in (own, wide, rest):
        shoots: dict[str, list[dict[str, Any]]] = {}
        for p in band:
            shoots.setdefault(shoot_key(p), []).append(p)
        for shoot in sorted(shoots, key=lambda s: -max(_taken_ts_choice(p) for p in shoots[s])):
            out += _turn(shoots[shoot], item_key)
    return [dict(p, subject=subject) for p in out]  # type: ignore[misc]


def event_fits(c: dict[str, Any], league: str) -> bool:
    """An event frame fits a story of `league`: that league's own arena, or a recent VCT event that serves every
    league (Champions, Masters). Another league's arena never does."""
    return bool(c.get("global")) or (bool(league) and str(c.get("region") or "") == str(league).lower())


def _taken_ts_choice(c: dict[str, Any]) -> float:
    at = parse_when(c.get("taken_at"))
    return at.timestamp() if at else 0.0


def fallback_region(subjects: list[Subject] | None, idx: RosterIndex | None = None, primary: str = "") -> str:
    """The VCT league a card's event frames come from: its team's (roster region, else the team's flag), else
    the league of the team a person subject plays for. A person's own flag is a nationality, not a league."""
    idx = _ensure(idx or {})
    subs = [s for s in subjects or [] if isinstance(s, dict) and s.get("name")]
    teams = [s for s in subs if s.get("kind") == "team"]
    people = [s for s in subs if s.get("kind") == "person"]
    if primary:
        teams.sort(key=lambda s: 0 if _same(s.get("name"), primary) or _same(s.get("team_code"), primary) else 1)
        people.sort(key=lambda s: 0 if _same(s.get("name"), primary) or _same(s.get("handle"), primary) else 1)
    for s in teams:
        region = _team_of(str(s["name"]), s, idx).get("region")
        if region:
            return str(region)
    for s in people:
        code = s.get("team_code") or (find_person(str(s.get("handle") or s["name"]), idx) or {}).get("team_code")
        row = find_team(code, idx) if code else None
        if row and row.get("region"):
            return str(row["region"])
    return ""


_LEAGUE_WORDS = {"pacific": r"pacific", "emea": r"emea", "americas": r"americas", "china": r"china|vct\s*cn"}


def region_in_text(*texts: Any) -> str:
    """The one VCT league a story's words name ("Xipto Esports qualify for VCT Pacific Kickoff" -> pacific),
    or "" when they name none or several (a post about every league's brackets)."""
    text = " ".join(str(t or "") for t in texts)
    found = {region for region, words in _LEAGUE_WORDS.items() if re.search(rf"\b(?:{words})\b", text, re.I)}
    return found.pop() if len(found) == 1 else ""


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
    retry = bool(story.person and not story.person.get("unrostered"))
    if story.person:
        responses = _Lookups(searcher, idx).person(story.person, list(OWNERS), retry=retry)
    else:
        responses = searcher.run(search_texts(None, story.team, []), retry=retry)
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
                    "taken_at": iso(taken) if taken else "", "caption": caption_text(desc, title)})
        if taken and name:
            out["shoot"] = f"{name}:{taken.strftime('%Y-%m-%d')}"
    else:
        errors.append({"source": "flickr", "error": f"getInfo {pid}: {info.get('message') or 'no photo'}"})
    return out, _spend(calls), errors
