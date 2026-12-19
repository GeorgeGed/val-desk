"""The Results lane: every finished map and series from the events the desk covers. OWNER: results lane.

Ported from the n8n desk's VAL 30 (valbot-n8n code/matches.js, Brain: match-result-crosscheck). Each tick:

  1. the cheap checks: vlr.gg's /matches (live, upcoming) and /matches/results (finished), one request each,
     every tick while a covered series is live, about to start or just finished, else every 10 minutes;
  2. one match page per live covered series, and one per newly finished covered series (at most
     PAGES_PER_TICK, never with under MIN_LEFT_S of the tick left);
  3. a card for each map as it ends while the series is live, and one for the series when it ends (the
     deciding map and the series are one card, as VAL 30 wrote it: "... take Lotus 13-3 against Sentinels" then
     "G2 take the series 2-1", each team by George's name for it (said(): G2, Liquid, Aurora; 19 Dec 2026).
     A map card is live, so it keeps his live posts' present tense ("LOUD take Split 13-7 and go 1-0 up on
     100 Thieves", 6 Sep). A series is over, so its card says it in the past tense he writes results in:
     "G2 took down Sentinels 2-1", and for a grand final "FNATIC won Red Bull Home Ground 🏆" then "FNATIC took
     down G2 3-0 in the grand final" (his "They took down Jinggg's 🇸🇬 All Gamers 🇨🇳 3-2 in the grand final",
     12 Dec). Plain past tense needs no has/have, which his own posts don't agree on (copy4, 19 Dec 2026);
  4. Liquipedia, through the relay, checks a finished series when it can (desk/liquipedia.py): a
     contradiction holds the card with both scores; silence, or no key, ships it on vlr.gg alone.

Coverage: the events VAL 30 called tier one (VCT leagues and Kickoffs, Masters, Champions, the Esports World
Cup) plus Red Bull Home Ground, and any event George adds in Settings -> tier1Events. With tierFilter off, a
match between two partner teams anywhere else is covered too and carries the board's amber TIER 2 tag.
This off-season a Kickoff qualifier or LCQ series with a team from the 2027 Kickoff field is covered as tier 2
(data/kickoff_field_2027.json, round 3). Game Changers, Challengers, other qualifiers and the like never count.

Every card is claimed by key before it is written (map:<vlr id>:<n>, series:<vlr id>) so a slow tick, a second
instance or a re-read never announces a result twice. A series already over when the desk first sees it gets
one series card, never a run of stale map cards; that is also how the first 24 hours are caught up.

Images: slot 1 is the winning side with the result card drawn on it ("MAP 1 / SENTINELS / TAKE BIND 13-10");
slot 2 is the losing side, clean. Each side is fronted by its best-rated player that the roster already has at
that team (face_of), so the shirt matches the team on the card even in the off-season; with nobody like that,
its best-rated player. Both are Riot Flickr photos picked by the news desk's identity rules and rotation,
cropped 5:7 by the Mac helper; the card is drawn when the photo lands (desk/graphics.py).

Cadence: /matches every tick while a covered series is live, about to start or just over, else every 10
minutes; /matches/results every 10 minutes. A live series' own page is read when the list's map count moves
(a map just ended) or every 10 minutes, and once more when it leaves /matches. Newest first when catching up.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Callable

from news import field as news_field
from news import photos as news_photos
from news.copycheck import display_team
from news.prefilter import gc_name
from news.roster import find_person, find_team, is_partner, team_codes

from . import graphics, vlr
from .drafts import GENERIC_MARKET, board_draft, market_title, mutate_draft, new_draft, new_ids, put_draft, set_extras, \
    source_entry
from .liquipedia import Client as LpClient
from .liquipedia import compare as lp_compare
from .liquipedia import find as lp_find
from .photojobs import get_draft, lean_choice, put_stand_ins, ready_slot, record_use, stage_photos, stand_ins, use_subject
from .photopick import accepted
from .store import CURSORS, DRAFTS
from .util import iso, parse_iso

RESULTS = "results"            # one doc per vlr.gg match id
CLAIMS = "resultclaims"        # one doc per announced card key
STATE = "results"              # CURSORS/results: open matches, list polls, the board's manual queue
LOOKBACK = timedelta(hours=24)
QUIET_POLL = timedelta(minutes=10)
LIVE_REFRESH = timedelta(minutes=10)   # a live series' page, when the list's map count has not moved
LISTED_KEEP = timedelta(days=4)
HOT_BEFORE = timedelta(minutes=30)
HOT_AFTER = timedelta(hours=3)
PAGES_PER_TICK = 4
DRAFTS_PER_TICK = 3
MIN_LEFT_S = 45.0
FORGET_AFTER = timedelta(hours=36)
LANE = "results"

TIER1 = [re.compile(p, re.I) for p in (
    r"^VCT \d{4}: (?:Americas?|EMEA|Pacific|China) (?:Kickoff|Stage \d+|League)\b(?!.* - )",
    r"^VCT \d{4}: Masters\b",
    r"^(?:Valorant )?Masters [A-Z]",
    r"^(?:Valorant )?Champions \d{4}$",
    r"^VCT \d{4}: Champions\b",
    r"^Esports World Cup \d{4}",
    r"^Red Bull Home Ground\b",
)]
NEVER = re.compile(r"game ?changers|\bgc\b|challengers|qualifier|last chance|ascension|premier|collegiate|academy|"
                   r"convergence|spike series|\bopen\b|national tournament|showmatch|all[- ]?star", re.I)
GRAND_FINAL = re.compile(r"grand final", re.I)


# ── names, flags, events ──────────────────────────────────────────────────────
def team_row(name: str, idx: Any) -> dict | None:
    return find_team(name, idx) if name else None


def team_name(name: str, idx: Any) -> str:
    row = team_row(name, idx)
    return str(row.get("name") or name) if row else name


def team_flag(name: str, cc: str, idx: Any) -> str:
    """The roster's flag (George's calls win: G2 🇺🇸, Elevate 🇧🇷, news/roster.py TEAM_FLAG_CALLS), else the country
    vlr.gg shows for the team."""
    row = team_row(name, idx)
    if row and row.get("flag"):
        return str(row["flag"])
    return vlr.flag_emoji(cc)


def with_flag(name: str, flag: str) -> str:
    return f"{name} {flag}" if flag else name


def said(side: dict) -> str:
    """A series side as George writes it in a post: his name for the team (news/copycheck.py TEAM_DISPLAY: "G2 🇺🇸",
    "Liquid", "Aurora", "Envy") with the roster's flag. Only the copy: cards, photos, subjects, holds and matching
    keep the roster's name ("G2 Esports")."""
    return with_flag(display_team(side["name"]), side["flag"])


def player_flag(handle: str, cc: str, idx: Any, team: Any = "") -> tuple[str, str]:
    """(flag, where). A verified roster flag first, else the nationality vlr.gg prints beside the player.
    Never a guess: with neither, the flag is empty and the copy builder holds the draft. team: the series side
    the player played for (a code or name), which picks between namesakes; a roster row on another team whose
    flag is not vlr.gg's is someone else of that name, so vlr.gg's flag is used (18 Dec: Sharper's Thai Laz
    became ZETA's Japanese Laz 🇯🇵 on stats card 501)."""
    row = find_person(handle, idx, team_code=team) if handle else None
    flag = vlr.flag_emoji(cc)
    if row and row.get("flag") and row.get("flag_verified") is not False and \
            str(row.get("handle") or "").lower() == handle.lower() and not namesake_elsewhere(row, team, flag, idx):
        return str(row["flag"]), "roster"
    return (flag, "vlr.gg") if flag else ("", "")


def namesake_elsewhere(row: dict | None, team: Any, vlr_flag: str, idx: Any) -> bool:
    """The roster row is not at the team the player played for (a roster team or not), and vlr.gg prints a flag
    the row does not have: another player of the same name, not this one."""
    if not row or not team or not vlr_flag or vlr_flag in str(row.get("flag") or ""):
        return False
    try:
        return str(row.get("team_code") or "").upper() not in team_codes(team, idx)
    except (KeyError, TypeError, AttributeError):     # a bare index: the roster did not build
        return False


def short_event(event: str) -> str:
    """How a fan says it: "Champions", "Masters Toronto", "VCT Pacific Kickoff", "Red Bull Home Ground"."""
    e = str(event or "").strip()
    if qualifier_name(e):
        return qualifier_name(e)
    m = re.match(r"^(?:Valorant )?Champions \d{4}$", e, re.I) or re.match(r"^VCT \d{4}: Champions\b", e, re.I)
    if m:
        return "Champions"
    m = re.match(r"^(?:VCT \d{4}: |Valorant )?Masters ([A-Z][\w-]+(?: [A-Z][\w-]+)?)", e)
    if m:
        return f"Masters {re.sub(r' \d{4}$', '', m.group(1))}"
    m = re.match(r"^VCT \d{4}: (.+)$", e)
    if m:
        return f"VCT {m.group(1)}"
    return re.sub(r"\s+\d{4}$", "", e)


def trophy(event: str) -> str:
    s = short_event(event)
    return " 🏆" if s.startswith(("Champions", "Masters")) else ""


def stage_part(stage: str) -> str:
    """'Main Event–Semifinals' / 'Main Event: Semifinals' -> 'Semifinals'."""
    s = str(stage or "").strip()
    for sep in ("–", ": ", " - "):
        if sep in s:
            s = s.split(sep)[-1]
    return s.strip()


# Game Changers is out everywhere (George, 14 and 18 Dec 2026: "we dont need game changers"). It goes before George's
# tier1Events extras, which match anywhere in a name: "Champions" would let in "Game Changers 2026: Championship
# São Paulo". vlr.gg names every GC event "Game Changers <year>: ..."; a GC side is "<org> GC" (news/prefilter.py).
GAME_CHANGERS = re.compile(r"game ?changers|\bgc\b", re.I)


def game_changers(event: str, teams: Any = ()) -> bool:
    return bool(GAME_CHANGERS.search(str(event or ""))) or any(gc_name(str(t or "")) for t in teams or ())


def is_tier1(event: str, settings: dict) -> bool:
    e = str(event or "")
    if GAME_CHANGERS.search(e):
        return False
    extra = [str(x).strip().lower() for x in settings.get("tier1Events") or [] if str(x).strip()]
    if any(x in e.lower() for x in extra):
        return True
    if NEVER.search(e):
        return False
    return any(p.search(e) for p in TIER1)


# ── the off-season field (intake, round 3) ────────────────────────────────────
# George's 18 Dec logo pack is the 2027 Kickoff field: 32 partners, 11 qualified, 12 still in contention (ROUND3
# contract 7). A Kickoff qualifier or Last Chance Qualifier series is covered when either team is one of those 55,
# whatever tierFilter says: on vlr.gg 14-18 Dec that is the Americas and Pacific LCQs and the LATAM Final, which
# RocketBullets posted map by map while the desk carded none of them. The card carries the amber TIER 2 tag. Game
# Changers, Premier and academy events never match, other Challengers and off-season cups are not Kickoff
# qualifiers, and a qualifier series between two teams outside the field stays out. The field: news/field.py.
KICKOFF_QUALIFIER = re.compile(r"^VCT (\d{4}): (Americas?|EMEA|Pacific|China) Kickoff - (.+)$", re.I)
NOT_THE_FIELD = re.compile(r"game ?changers|\bgc\b|premier|academy|collegiate", re.I)


def qualifier_name(event: str) -> str:
    """'VCT 2027: America Kickoff - Last Chance Qualifier' -> 'VCT Americas Kickoff LCQ'; '' for any other event."""
    m = KICKOFF_QUALIFIER.match(str(event or "").strip())
    if not m or NOT_THE_FIELD.search(m.group(3)):
        return ""
    region = "Americas" if m.group(2).lower().startswith("america") else m.group(2)
    rest = re.sub(r"\blast chance(?: qualifier)?\b", "LCQ", m.group(3), flags=re.I)
    rest = re.sub(r"\s+(?:playoffs|main event|group stage)$", "", rest, flags=re.I).strip()
    return f"VCT {region} Kickoff {rest}".strip()


def field_qualifier(event: str, teams: list[str], idx: Any) -> str:
    """The fan name of a Kickoff qualifier or LCQ series the desk covers, else ''."""
    m = KICKOFF_QUALIFIER.match(str(event or "").strip())
    field = news_field.load()
    if not m or not field["year"] or int(m.group(1)) != field["year"] or not qualifier_name(event):
        return ""
    return qualifier_name(event) if any(t and news_field.in_field(t, idx, field) for t in teams) else ""


def covered(event: str, teams: list[str], settings: dict, idx: Any) -> tuple[bool, str | None]:
    """(covered, tier-2 label or None)."""
    if game_changers(event, teams):
        return False, None
    if is_tier1(event, settings):
        return True, None
    field = field_qualifier(event, teams, idx)
    if field:
        return True, field
    if settings.get("tierFilter", True) or NEVER.search(str(event or "")):
        return False, None
    famous = {str(x).strip().lower() for x in settings.get("famousTeams") or [] if str(x).strip()}
    # partners only: Kickoff qualifiers and contenders are on the roster for news, not for tier-2 results
    known = [t for t in teams if t and (is_partner(team_row(t, idx)) or t.strip().lower() in famous)]
    if len(teams) == 2 and len(known) == 2:
        return True, str(event or "")
    return False, None


# ── copy and cards (VAL 30) ───────────────────────────────────────────────────
def _side(doc: dict, k: int, idx: Any) -> dict:
    t = (doc.get("teams") or [{}, {}])[k] or {}
    name = team_name(str(t.get("name") or ""), idx)
    return {"name": name, "flag": team_flag(str(t.get("name") or ""), str(t.get("cc") or ""), idx),
            "code": str((team_row(str(t.get("name") or ""), idx) or {}).get("code") or t.get("tag") or "")}


def map_copy(doc: dict, m: dict, idx: Any, *, deciding: bool) -> str:
    w, l = _side(doc, m["winner"], idx), _side(doc, 1 - m["winner"], idx)
    high, low = max(m["scores"]), min(m["scores"])
    first = f"NEW 🚨: {said(w)} take {m['map']} {high}-{low} against {said(l)}"
    if deciding and int(doc.get("bo") or 0) > 1 and doc.get("series"):
        s = doc["series"]
        return first + f"\n\n{display_team(w['name'])} take the series {max(s)}-{min(s)}"
    return first


def series_result(mine: int, theirs: int, them: str) -> str:
    """One side's series, as George writes a result: "took down G2 🇺🇸 2-1", "lost 2-0 to G2 🇺🇸", the higher
    score first as in his "They lost 2-1 to Karmine Corp 🇪🇺" and "LOST 13-0 to Heretics"; never "fell to",
    which he doesn't write. A drawn series (a Bo2) "drew 1-1 with"."""
    hi, lo = max(mine, theirs), min(mine, theirs)
    if mine > theirs:
        return f"took down {them} {hi}-{lo}"
    if mine < theirs:
        return f"lost {hi}-{lo} to {them}"
    return f"drew {hi}-{lo} with {them}"


def series_copy(doc: dict, idx: Any) -> str:
    k = doc["winner"]
    w, l = _side(doc, k, idx), _side(doc, 1 - k, idx)
    s = doc.get("series") or [0, 0]
    if GRAND_FINAL.search(str(doc.get("stage") or "")):
        ev = short_event(doc.get("event") or "")
        return (f"NEW 🚨: {said(w)} won {ev} 🏆\n\n"
                f"{display_team(w['name'])} took down {said(l)} {max(s)}-{min(s)} in the grand final")
    return f"NEW 🚨: {said(w)} took down {said(l)} {max(s)}-{min(s)}"


def map_card(doc: dict, m: dict, idx: Any) -> dict:
    w = _side(doc, m["winner"], idx)
    return {"kicker": f"MAP {m['n']}", "subject": w["name"].upper(),
            "verdict": f"TAKE {m['map']} {max(m['scores'])}-{min(m['scores'])}".upper()}


def series_card(doc: dict, idx: Any) -> dict:
    w = _side(doc, doc["winner"], idx)
    s = doc.get("series") or [0, 0]
    gf = bool(GRAND_FINAL.search(str(doc.get("stage") or "")))
    if int(doc.get("bo") or 0) == 1 and doc.get("maps"):
        m = next((x for x in doc["maps"] if x.get("winner") is not None), None)
        if m:
            return {"kicker": short_event(doc.get("event") or "RESULT").upper(), "subject": w["name"].upper(),
                    "verdict": f"TAKE {m['map']} {max(m['scores'])}-{min(m['scores'])}".upper()}
    return {"kicker": short_event(doc.get("event") or "RESULT").upper(), "subject": w["name"].upper(),
            "verdict": (f"WIN THE GRAND FINAL {max(s)}-{min(s)}" if gf else f"TAKE THE SERIES {max(s)}-{min(s)}")}


def copy_problem(caption: str, flags: dict[str, str]) -> str:
    """validate-stats.js / the news validator in miniature: what would make George fix the copy by hand."""
    if any(ch in caption for ch in "–—?") or re.search(r"https?://|www\.", caption):
        return "a dash, question mark or link in the copy"
    if len(caption) > 600:
        return "the copy is over 600 characters"
    missing = [name for name, flag in flags.items() if name and not flag]
    if missing:
        return f"no flag for {', '.join(missing)}: add it to the roster (nationality is never guessed)"
    return ""


# ── photos ────────────────────────────────────────────────────────────────────
def best_player(players: list[dict], team: int) -> dict | None:
    side = [p for p in players or [] if p.get("team") == team and p.get("rating") is not None and p.get("name")]
    side.sort(key=lambda p: (-(p.get("rating") or 0), -(p.get("acs") or 0), str(p.get("name")).lower()))
    return side[0] if side else None


SIGNING_DAYS = 75      # a signing's Riot photos show the old kit until the new season's first event


def new_signing(row: dict, now: datetime | None) -> bool:
    """The roster row joined its team less than SIGNING_DAYS ago ("joined", Liquipedia's join date, on the rows
    the 14 Dec 2026 roster check moved or added): no Riot photo in this team's kit yet."""
    joined = parse_iso(row.get("joined"))
    return bool(joined and now and now - joined < timedelta(days=SIGNING_DAYS))


def face_of(players: list[dict], team: int, code: str, idx: Any, now: datetime | None = None) -> dict | None:
    """Who fronts a team's photo: its best-rated player that the roster lists at this team from before the
    off-season, so the picture shows this team's shirt (VAL 30: "the winning team's active squad"). Off-season
    signings have no Riot photo in their new kit yet, so they come after, whether the roster still has them at
    their old team or already at this one (joined less than SIGNING_DAYS ago); with no such player, the
    best-rated one."""
    side = [p for p in players or [] if p.get("team") == team and p.get("rating") is not None and p.get("name")]
    side.sort(key=lambda p: (-(p.get("rating") or 0), -(p.get("acs") or 0), str(p.get("name")).lower()))
    for p in side:
        row = find_person(p["name"], idx, team_code=code)
        if row and str(row.get("handle") or "").lower() == p["name"].lower() and code and \
                str(row.get("team_code") or "").upper() == code.upper() and not new_signing(row, now):
            return p
    return side[0] if side else None


def person_subject(p: dict, team: dict, idx: Any) -> dict:
    code = team.get("code") or team.get("name") or ""
    row = find_person(p["name"], idx, team_code=code)
    if namesake_elsewhere(row, code, vlr.flag_emoji(p.get("cc") or ""), idx):
        row = None                              # someone else of that name: not his flag, not his photos
    handle = str(row.get("handle")) if row and str(row.get("handle") or "").lower() == p["name"].lower() else p["name"]
    flag, _ = player_flag(p["name"], p.get("cc") or "", idx, code)
    return {"kind": "person", "name": handle, "handle": handle, "team_code": team.get("code") or None,
            "flag": flag or None, "verified": bool(row)}


def team_subject(team: dict) -> dict:
    return {"kind": "team", "name": team["name"], "team_code": team.get("code") or None, "flag": team.get("flag") or None}


def pick_for(t: Any, subjects: list[dict], primary: str, item_key: str,
             lp: bool = False) -> tuple[dict | None, list[dict], list[str]]:
    """(best choice, other candidates, notes) for one person, by the news desk's rules and rotation. `lp`: a result
    card may show the player's Liquipedia photo (a stats card keeps to Riot's photos, George 30 Sep)."""
    api_key = t.desk.key("FLICKR_KEY")
    if not api_key:
        return None, [], ["FLICKR_KEY is not set"]
    try:
        # A player with no Riot photo may have a Liquipedia one (photos8, George 19 Dec 2026: "the arena shots
        # suck"): the news lane's lookup, with its cache and the shared pace (news/lpphotos.py).
        lane = t.photo_lane() if lp and callable(getattr(t, "photo_lane", None)) else None
        extra = accepted(news_photos.pick_photos, {"lp_lookup": lane.lp_lookup}) if lane is not None else {}
        pick, spend, errors = news_photos.pick_photos(api_key, subjects=subjects, primary=primary, second="",
                                                      uses=t.uses(), now=t.now, idx=t.idx, item_key=item_key,
                                                      **extra)
        t.absorb(spend, errors)
    except Exception as exc:  # noqa: BLE001 - a card without a photo still lands; New photo can try again
        return None, [], [t.err("photos", exc)]
    pick = pick or {}
    rest = [c for c in [pick.get("slot2")] + list(pick.get("candidates") or []) if isinstance(c, dict)]
    return pick.get("slot1"), rest, [str(n) for n in pick.get("notes") or []]


def _cid(c: dict | None) -> str:
    return str((c or {}).get("flickr_id") or (c or {}).get("key") or (c or {}).get("url") or "")


def _remember(t: Any, choice: dict | None, lane: str, subjects: list[dict]) -> None:
    record_use(t.desk, choice, lane, subjects, t.now)
    if choice and choice.get("src", "flickr") == "flickr" and _cid(choice):
        t.uses().append({"subject": use_subject(choice, subjects), "photo_key": _cid(choice),
                         "shoot": str(choice.get("shoot") or f"photo:{_cid(choice)}"), "lane": lane,
                         "used_at": iso(t.now)})


def other_stage(not_id: str, item_key: str, subjects: list[dict] | None = None, idx: Any = None,
                not_shoot: str = "") -> dict | None:
    """An event frame for image 2 when the second side has no photo: the teams' own league first, then recent
    VCT events (news.photos.event_rows), another shoot than image 1 while one is left (photos lane, round 2)."""
    try:
        rows = news_photos.event_rows(news_photos.fallback_region(subjects or [], idx), item_key)
    except Exception:  # noqa: BLE001 - the plain stock list still serves
        rows = [dict(p) for p in stage_photos()]
    rows = [p for p in rows if str(p.get("flickr_id") or "") != not_id and str(p.get("key") or "") != not_id]
    best = next((p for p in rows if not not_shoot or str(p.get("shoot") or "") != not_shoot), None) or \
        (rows[0] if rows else None)
    if best is None:
        return None
    choice = dict(best)
    choice["src"] = "stock"
    choice["card_type"] = "stage"
    return choice


def team_logo(t: Any, subjects: list[dict], not_key: str = "") -> dict | None:
    """The side's logo card (photos3, round 3): a team with no Riot photo of its player shows its logo in front
    of the arena (tier-2 teams most of all). A team George's pack has no card for shows its Liquipedia logo card,
    made once and banked (desk/lplogos.py, photos8). None when neither has one."""
    from . import logos  # noqa: PLC0415
    teams = [sub for sub in subjects or [] if isinstance(sub, dict) and sub.get("kind") == "team"]
    lane = t.photo_lane() if teams and callable(getattr(t, "photo_lane", None)) else None
    if lane is not None and callable(getattr(lane, "team_logos", None)):
        try:
            from news.photos import fallback_region  # noqa: PLC0415
            league = fallback_region(teams, t.idx)          # the sides' league: roster, else their flags
        except Exception:  # noqa: BLE001 - the page's name is still checked
            league = ""
        lane.team_logos([str(x.get("name") or x.get("team_code") or "") for x in teams], t.idx, league)
    for sub in teams:
        code = logos.code_of(sub, t.idx, t.desk)
        if code and f"logo:{code}" != not_key:
            return logos.choice(t.desk, code)
    return None


def event_art(t: Any, event: str, not_key: str = "") -> dict | None:
    """The event's own art card (desk/alternatives.py) for a result from it, before any arena: vlr.gg's event name
    says which ("VCT 2027: America Kickoff - Last Chance Qualifier"). None when the pack has no card for it."""
    from . import alternatives  # noqa: PLC0415
    row = alternatives.art_for([event], "", t.now) if event else None
    if not row or f"art:{row['key']}" == not_key:
        return None
    return alternatives.art_choice(t.desk, row["key"])


def side_subjects(doc: dict, slot: Any) -> list[dict]:
    """One slot's side of a result or stats card, as its first pick saw it (two_photos): the slot's own person and
    their team, never the other side's. New photo with every subject on the card put Team Liquid's kamo in #509's
    CGN slot, and with Liquipedia RNTX's Hoax in #498's Kryon slot (photos8 replay, 19 Dec 2026)."""
    slot = str(slot)
    who = str((doc.get("slotSubjects") or {}).get(slot) or "").strip().lower()
    subs = [x for x in doc.get("subjects") or [] if isinstance(x, dict)]
    me = next((x for x in subs if x.get("kind") == "person" and who and
               who in (str(x.get("handle") or "").lower(), str(x.get("name") or "").lower())), None)
    code = str((me or {}).get("team_code") or "").upper()
    side = str((doc.get("result") or {}).get("winner" if slot == "1" else "loser") or "").strip().lower()
    out = []
    for x in subs:
        if x is me:
            out.append(x)
        elif x.get("kind") == "team":
            name = str(x.get("name") or "").strip().lower()
            if me is None and name == who or code and str(x.get("team_code") or "").upper() == code or \
                    not code and side and name == side:
                out.append(x)
    return out


def two_photos(t: Any, first: tuple[list[dict], str], second: tuple[list[dict], str], item_key: str,
               lane: str, event: str = "") -> dict:
    """Slot 1 for the first subject, slot 2 for the second, never the same picture twice. A side with no Riot
    photo of its player shows its team's logo card before any arena (photos3, round 3), then the event's own art
    (photos8, George 19 Dec 2026: "the arena shots suck we need alternatives")."""
    lp = lane == "result"
    c1, rest1, notes1 = pick_for(t, first[0], first[1], item_key + ":1", lp)
    c2, rest2, notes2 = pick_for(t, second[0], second[1], item_key + ":2", lp) if second[1] else (None, [], [])
    if c1 is None or c1.get("card_type") == "stage":
        c1 = team_logo(t, first[0]) or c1
    if c1 is None or c1.get("card_type") == "stage":
        c1 = event_art(t, event) or c1
    if c2 is not None and _cid(c2) == _cid(c1):
        c2 = next((c for c in rest2 if _cid(c) != _cid(c1)), None)
    if c2 is not None and c2.get("card_type") == "stage" or c2 is None and second[0]:
        c2 = team_logo(t, second[0], str((c1 or {}).get("key") or "")) or c2
    if c2 is None:
        c2 = next((c for c in rest1 if _cid(c) != _cid(c1) and c.get("card_type") != "stage"), None)
    if c2 is None or c2.get("card_type") == "stage":
        c2 = event_art(t, event, str((c1 or {}).get("key") or "")) or c2
    if c2 is None:
        c2 = other_stage(_cid(c1), item_key, list(first[0]) + list(second[0]), t.idx, str((c1 or {}).get("shoot") or ""))
    _remember(t, c1, lane, first[0])
    _remember(t, c2, lane + " second", second[0] or first[0])
    return {"1": c1, "2": c2, "cands": {"1": [lean_choice(c) for c in rest1][:30],
                                       "2": [lean_choice(c) for c in rest2][:30]},
            "notes": (notes1 + notes2)[:10]}


def attach_photos(t: Any, draft_id: int, picked: dict) -> None:
    standing = stand_ins(t.desk, get_draft(t.desk, draft_id) or {}, {s: picked.get(s) for s in ("1", "2")}, t.idx)

    def fn(d: dict) -> dict:
        v = int(d.get("imgV") or 1)
        photos = dict(d.get("photos") or {})
        shown = list(d.get("shown") or [])
        for s in ("1", "2"):
            c = picked.get(s)
            if isinstance(c, dict):
                photos[s] = ready_slot(t.desk, c, v)
                if _cid(c):
                    shown.append(_cid(c))
        d["photos"] = put_stand_ins(photos, standing)          # photos3 round 3: bytes at storage
        d["shown"] = shown
        if not photos.get("1"):
            d["imgMsg"] = f"No photo found for {d.get('photoSubject') or 'this result'}."
        return d

    mutate_draft(t.desk, draft_id, fn)
    set_extras(t.desk, draft_id, {"candidates": picked["cands"]["1"], "slotCandidates": picked["cands"],
                                  "photoNotes": picked["notes"]})
    graphics.compose_all(t.desk, draft_id)       # a stage photo already in the bucket gets its card now


# ── the drafts ────────────────────────────────────────────────────────────────
def claim(store: Any, key: str, now: datetime) -> bool:
    return store.create(CLAIMS, key.replace("/", "_"), {"key": key, "at": iso(now)})


def unclaim(store: Any, key: str) -> None:
    """A draft that failed to write gives its key back, so the next tick tries again."""
    try:
        store.delete(CLAIMS, key.replace("/", "_"))
    except Exception:  # noqa: BLE001 - the original error is the one worth reporting
        pass


def make_draft(t: Any, doc: dict, *, key: str, caption: str, card: dict, winner_side: int | None,
               map_n: int | None, hold: str = "", note: str = "", manual: bool = False) -> int:
    idx = t.idx
    players = doc.get("overall") or []
    if map_n is not None:
        m = next((x for x in doc.get("maps") or [] if x.get("n") == map_n), None)
        players = (m or {}).get("players") or players
    k = winner_side if winner_side is not None else 0
    w, l = _side(doc, k, idx), _side(doc, 1 - k, idx)
    pw, pl = face_of(players, k, w["code"], idx, t.now), face_of(players, 1 - k, l["code"], idx, t.now)
    sw = [person_subject(pw, w, idx)] if pw else []
    sl = [person_subject(pl, l, idx)] if pl else []
    subjects = sw + sl + [team_subject(w), team_subject(l)]
    gf = bool(GRAND_FINAL.search(str(doc.get("stage") or "")))
    score = 95 if gf else (80 if map_n is None else 65)
    if doc.get("tier2"):
        score -= 20
    problem = copy_problem(caption, {w["name"]: w["flag"], l["name"]: l["flag"]})
    if problem and not hold:
        hold = f"held: {problem}"
    draft_id, story_id = new_ids(t.desk)
    first = caption.split("\n", 1)[0].replace("NEW 🚨: ", "")
    title = re.sub(r"\s[\U0001F1E6-\U0001F1FF]{2}", "", first)
    result = {"vlrId": doc["id"], "url": doc["url"], "event": doc.get("event") or "", "stage": doc.get("stage") or "",
              "kind": "map" if map_n is not None else "series", "map": map_n, "series": doc.get("series"),
              "winner": w["name"], "loser": l["name"], "bo": doc.get("bo")}
    if map_n is not None:
        m = next((x for x in doc.get("maps") or [] if x.get("n") == map_n), {})
        result.update({"mapName": m.get("map"), "scores": m.get("scores")})
    new = new_draft(draft_id=draft_id, story_id=story_id, now=t.now, lane=LANE,
                    column="held" if hold else "unsorted", category="result", label="RESULT", format="card",
                    title=title[:120], caption=caption, score100=score, holdReason=hold[:400],
                    marketLine=GENERIC_MARKET[0], marketUrl=GENERIC_MARKET[1],
                    marketTitle=market_title(GENERIC_MARKET[0]),
                    photoSubject=(sw[0]["name"] if sw else w["name"]), secondSubject=(sl[0]["name"] if sl else l["name"]),
                    slotSubjects={"1": sw[0]["name"] if sw else w["name"], "2": sl[0]["name"] if sl else l["name"]},
                    sources=[source_entry("vlr.gg", "vlr", doc["url"])], sourcePostedAt=iso(t.now),
                    detectedAt=iso(t.now), itemKey=f"vlr:{doc['id']}:{key.split(':')[0]}:{map_n or 0}",
                    eventKey=f"result:{key}", eventKind="RESULT", certainty="confirmed", subjects=subjects,
                    tier2=doc.get("tier2") or None, cards={"1": card, "2": None}, result=result,
                    resultNote=note[:300], manual=manual)
    put_draft(t.desk, new, {"copy": {"caption": caption, "card": card}, "item": {"url": doc["url"]},
                            "verdict": None, "candidates": []})
    picked = two_photos(t, (sw + [team_subject(w)], sw[0]["name"] if sw else w["name"]),
                        (sl + [team_subject(l)], sl[0]["name"] if sl else ""), f"vlr:{doc['id']}:{key}", "result",
                        event=str(doc.get("event") or ""))
    attach_photos(t, draft_id, picked)
    return draft_id


# ── state ─────────────────────────────────────────────────────────────────────
def _row_summary(r: dict, tier2: str | None) -> dict:
    return {"id": r["id"], "url": r["url"], "event": r.get("event") or "", "stage": r.get("stage") or "",
            "status": r.get("status") or "", "start": r.get("start"), "tier2": tier2,
            "teams": [t.get("name") for t in r.get("teams") or []]}


def _hot(open_: dict, now: datetime) -> bool:
    """A covered series is live, starts within HOT_BEFORE, or has finished without its card yet."""
    for m in open_.values():
        st = m.get("status")
        start = parse_iso(m.get("start"))
        if st in ("live", "ended") or (m.get("manual") and not m.get("done")):
            return True
        if st == "upcoming" and start and now >= start - HOT_BEFORE:
            return True
        if st == "completed" and not m.get("done") and start and now - start <= HOT_AFTER:
            return True
    return False


def _failed(m: dict, now: datetime) -> None:
    m["failedAt"] = iso(now)
    m["fails"] = int(m.get("fails") or 0) + 1


def _due(m: dict, now: datetime) -> bool:
    """Is this series' own page worth a request this tick?"""
    if m.get("done"):
        return False
    failed = parse_iso(m.get("failedAt"))           # a page that failed waits 2, 4, 8 … up to 60 minutes
    if failed and now - failed < min(timedelta(minutes=2 ** min(int(m.get("fails") or 1), 6)), timedelta(hours=1)):
        return False
    st = m.get("status")
    if st in ("completed", "ended") or m.get("manual"):
        return True
    if st != "live":
        return False
    if m.get("pageScore") != m.get("listScore"):
        return True                                       # the list's map count moved: a map just ended
    last = parse_iso(m.get("fetchedAt"))
    return not last or now - last >= LIVE_REFRESH


def store_match(t: Any, parsed: dict, summary: dict) -> dict:
    prev = t.store.get(RESULTS, parsed["id"]) or {}
    prev_teams = prev.get("teams") or []
    rows = summary.get("rowTeams") or []
    teams = []
    for k, tm in enumerate(parsed.get("teams") or []):
        row = next((r for r in rows if vlr.text(r.get("name")).lower() == str(tm.get("name") or "").lower()), None)
        if row is None and k < len(rows):
            row = rows[k]
        cc = (row or {}).get("cc") or (prev_teams[k].get("cc", "") if k < len(prev_teams) else "")
        teams.append({**tm, "cc": cc, "listName": (row or {}).get("name") or ""})
    doc = {**prev, **{k: v for k, v in parsed.items() if k != "teams"}, "teams": teams,
           "url": summary.get("url") or parsed.get("url"), "tier2": summary.get("tier2"),
           "firstStatus": prev.get("firstStatus") or parsed.get("status"), "polledAt": iso(t.now),
           "announced": prev.get("announced") or {}}
    for m in doc.get("maps") or []:
        m.pop("markedWin", None)
    t.store.set(RESULTS, parsed["id"], doc)
    return doc


def _announce(t: Any, doc: dict, lp_rows: list | None, lp_note: str, budget: dict) -> list[int]:
    """New cards for this series. Map cards only while the series is live; the series card once it is over."""
    made: list[int] = []
    final = doc.get("status") == "final" and doc.get("winner") is not None
    maps_over = [m for m in doc.get("maps") or [] if m.get("winner") is not None and m.get("map")]
    announced = dict(doc.get("announced") or {})
    if final:
        key = f"series:{doc['id']}"
        if key in announced or budget["left"] <= 0:
            return made
        hold, note = "", ""
        if lp_rows is not None:
            row, flipped = lp_find(lp_rows, [doc["teams"][0]["name"], doc["teams"][0].get("listName", "")],
                                   [doc["teams"][1]["name"], doc["teams"][1].get("listName", "")])
            verdict = lp_compare(doc, row, flipped)
            note = verdict["note"]
            if verdict["state"] == "disagree":
                hold = f"held: {verdict['note']}. Check the score before posting."
        else:
            note = lp_note or "vlr.gg only"
        if not claim(t.store, key, t.now):
            return made
        seen_live = any(k.startswith("map:") for k in announced) or doc.get("firstStatus") == "live"
        last = maps_over[-1] if maps_over else None
        if int(doc.get("bo") or 0) == 1 and last:
            caption = map_copy(doc, last, t.idx, deciding=False)
            if GRAND_FINAL.search(str(doc.get("stage") or "")):
                caption = series_copy(doc, t.idx)
        elif seen_live and last and last.get("winner") == doc["winner"] and \
                f"map:{doc['id']}:{last['n']}" not in announced and \
                not GRAND_FINAL.search(str(doc.get("stage") or "")):
            caption = map_copy(doc, last, t.idx, deciding=True)
        else:
            caption = series_copy(doc, t.idx)
        try:
            draft_id = make_draft(t, doc, key=key, caption=caption, card=series_card(doc, t.idx),
                                  winner_side=doc["winner"], map_n=None, hold=hold, note=note)
        except Exception:
            unclaim(t.store, key)
            raise
        announced[key] = draft_id
        made.append(draft_id)
        budget["left"] -= 1
    elif doc.get("status") == "live":
        for m in maps_over:
            key = f"map:{doc['id']}:{m['n']}"
            if key in announced or budget["left"] <= 0 or t.time_left() < MIN_LEFT_S:
                continue
            if not claim(t.store, key, t.now):
                continue
            try:
                draft_id = make_draft(t, doc, key=key, caption=map_copy(doc, m, t.idx, deciding=False),
                                      card=map_card(doc, m, t.idx), winner_side=m["winner"], map_n=m["n"],
                                      note="vlr.gg live map score")
            except Exception:
                unclaim(t.store, key)
                raise
            announced[key] = draft_id
            made.append(draft_id)
            budget["left"] -= 1
    if made:
        def fn(cur: dict | None) -> dict | None:
            if not cur:
                return None
            cur["announced"] = {**(cur.get("announced") or {}), **announced}
            return cur
        t.store.mutate(RESULTS, doc["id"], fn)
        doc["announced"] = announced
    return made


def _score_key(r: dict) -> str:
    return ":".join("" if x.get("score") is None else str(x.get("score")) for x in r.get("teams") or [])


def _lists(t: Any, st: dict, open_: dict, f: vlr.Fetcher) -> tuple[list[dict], list[str], set[str]]:
    """Read the lists that are due. /matches (live and upcoming) every tick while hot, else every QUIET_POLL;
    /matches/results every QUIET_POLL, since a series the desk saw live is followed on its own page."""
    now = t.now
    hot = _hot(open_, now)
    rows: list[dict] = []
    polled: list[str] = []
    seen_now: set[str] = set()
    for path, at_key in (("/matches", "schedAt"), ("/matches/results", "resAt")):
        last = parse_iso(st.get(at_key))
        if (hot and path == "/matches") or not last or now - last >= QUIET_POLL:
            before = len(f.errors)
            page = f.page(path)
            if page is None:
                if len(f.errors) > before:
                    t.summary.setdefault("vlrFailed", []).append(f"{path} {f.errors[-1]['error'].split(': ')[-1]}")
                continue
            got = vlr.parse_list(page)
            if not got:
                t.summary.setdefault("vlrFailed", []).append(f"{path} read as 0 matches")
                t.err("results", f"vlr.gg {path} read as 0 matches: has the page changed?")
            rows += got
            st[at_key] = iso(now)
            polled.append(f"{path} {len(got)}")
            starts = [parse_iso(r.get("start")) for r in got if path == "/matches/results"]
            starts = [x for x in starts if x]
            if starts:                  # how far back the desk has ever seen every result (stats.run needs it)
                floor = parse_iso(st.get("listFloor"))
                st["listFloor"] = iso(min(starts + ([floor] if floor else [])))
            if path == "/matches":
                seen_now = {r["id"] for r in got}
                seen_now.add("__read__")
    return rows, polled, seen_now


def run(t: Any, *, fetcher: vlr.Fetcher | None = None, lp: LpClient | None = None) -> str:
    """One pass of the lane inside a tick. Returns the lane note."""
    s = t.settings
    if not s.get("resultsOn", True):
        return "Off in settings (resultsOn)."
    now = t.now
    st = t.store.get(CURSORS, STATE) or {}
    open_: dict[str, dict] = dict(st.get("open") or {})
    listed: dict[str, dict] = dict(st.get("listed") or {})
    f = fetcher or vlr.Fetcher(budget=PAGES_PER_TICK + 2)
    rows, polled, on_matches = _lists(t, st, open_, f)
    for r in rows:
        ok, tier2 = covered(r.get("event") or "", [x.get("name") or "" for x in r.get("teams") or []], s, t.idx)
        if not ok:
            continue
        start = parse_iso(r.get("start"))
        if start and r.get("status") in ("completed", "live") and start > now + timedelta(minutes=5):
            continue                                       # a page newer than the desk's clock (replays only)
        listed[r["id"]] = {"start": r.get("start"), "status": r.get("status"), "event": r.get("event") or "",
                           "stage": r.get("stage") or ""}
        if r.get("status") == "completed" and start and now - start > LOOKBACK and r["id"] not in open_:
            continue
        if r.get("status") == "upcoming" and start and start - now > timedelta(hours=48):
            continue
        cur = open_.get(r["id"]) or {}
        summ = _row_summary(r, tier2)
        summ["rowTeams"] = [{"name": x.get("name"), "cc": x.get("cc")} for x in r.get("teams") or []]
        if r.get("status") == "live":
            summ["listScore"] = _score_key(r)
        if cur.get("done"):
            summ["status"] = "completed"
        elif cur.get("status") == "ended" and summ["status"] == "upcoming":
            summ["status"] = "ended"
        open_[r["id"]] = {**cur, **summ, "done": bool(cur.get("done"))}
    if "__read__" in on_matches:
        for m in open_.values():                           # live a moment ago, gone from /matches now: it ended
            if m.get("status") == "live" and m["id"] not in on_matches and not m.get("done"):
                m["status"] = "ended"
    # The board's own requests (POST /board/results): a result post, or a bad-game card for one player.
    queue = list(st.get("queue") or [])
    keep: list[dict] = []
    stinkers: list[tuple[str, dict]] = []
    for q in queue:
        mid = vlr.match_id_of(q.get("url") or "")
        if not mid:
            continue
        if q.get("stinker"):
            stinkers.append((mid, q))
            keep.append(q)
            continue
        if mid in open_ and open_[mid].get("done"):
            continue                                       # announced already: nothing more to post
        if mid not in open_:
            open_[mid] = {"id": mid, "url": q["url"], "status": "completed", "start": None, "teams": [],
                          "tier2": None, "done": False}
        open_[mid]["manual"] = True
        keep.append(q)
    due = [m for m in open_.values() if _due(m, now)]
    due.sort(key=lambda m: str(m.get("start") or ""), reverse=True)      # catching up: the newest result first
    due.sort(key=lambda m: 0 if m.get("status") in ("live", "ended") else 1 if m.get("manual") else 2)
    budget = {"left": DRAFTS_PER_TICK}
    lp_rows: list | None = None
    lp_note = ""
    lp_asked = False
    client = lp if lp is not None else LpClient(t.desk, key=t.desk.key("LP_RELAY_KEY"), url=t.desk.key("LP_RELAY_URL"))
    made: list[int] = []
    pages = 0

    def fetch(m: dict) -> dict | None:
        nonlocal pages
        before = len(f.errors)
        page = f.page(m["url"])
        pages += 1
        if page is None:
            if len(f.errors) > before:
                _failed(m, now)
            return None
        doc = store_match(t, vlr.parse_match(page, m["id"], m["url"]), m)
        m.pop("failedAt", None)
        m.pop("fails", None)
        return doc

    for m in due:
        if pages >= PAGES_PER_TICK or t.time_left() < MIN_LEFT_S or budget["left"] <= 0:
            break
        try:
            doc = fetch(m)
            if doc is None:
                continue
            m["fetchedAt"] = iso(now)
            m["pageScore"] = m.get("listScore")
            if doc.get("status") == "final" and not lp_asked and f"series:{doc['id']}" not in (doc.get("announced") or {}):
                lp_rows, lp_note = client.finished(now)
                lp_asked = True
            mine = _announce(t, doc, lp_rows, lp_note, budget)
            made += mine
            if doc.get("status") == "live":
                m["status"] = "live"
            elif doc.get("status") == "final":
                m["status"] = "completed"
            if doc.get("status") == "final" and f"series:{doc['id']}" in (doc.get("announced") or {}):
                m["done"] = True
                if m.get("manual"):
                    keep = [q for q in keep if q.get("stinker") or vlr.match_id_of(q.get("url") or "") != m["id"]]
            if mine:
                st["last"] = f"{iso(now)} {m['id']}: draft {mine[-1]}"
        except Exception as exc:  # noqa: BLE001 - one odd page or failed write must not stop the rest
            _failed(m, now)
            t.err("results", f"{m.get('url') or m.get('id')}: {type(exc).__name__}: {exc}"[:300])
    for mid, q in stinkers:
        if pages >= PAGES_PER_TICK or t.time_left() < MIN_LEFT_S or budget["left"] <= 0:
            break
        try:
            doc = t.store.get(RESULTS, mid)
            if not doc or doc.get("status") != "final":
                doc = fetch({"id": mid, "url": q["url"], "rowTeams": []})
            if doc is None or doc.get("status") != "final":
                continue                                       # still being played: ask again next tick
            mine = _stinker(t, doc, str(q.get("stinker") or ""), budget)
            made += mine
            keep = [x for x in keep if x is not q]
            if mine:
                st["last"] = f"{iso(now)} {mid}: draft {mine[-1]}"
        except Exception as exc:  # noqa: BLE001
            t.err("results", f"bad game card {mid}: {type(exc).__name__}: {exc}"[:300])
    for mid in list(open_):
        m = open_[mid]
        start = parse_iso(m.get("start"))
        if m.get("done") and (not start or now - start > LOOKBACK):
            open_.pop(mid)
        elif start and now - start > FORGET_AFTER:
            open_.pop(mid)
    for mid in list(listed):
        start = parse_iso(listed[mid].get("start"))
        if not start or now - start > LISTED_KEEP:
            listed.pop(mid)
    st.update({"open": open_, "listed": listed, "queue": keep,
               "lastPoll": f"{iso(now)} " + ("; ".join(polled) or "lists not due")})
    t.store.set(CURSORS, STATE, st)
    t.absorb([], f.errors)
    live = sum(1 for m in open_.values() if m.get("status") == "live")
    _, why = client.available()
    waiting = sum(1 for m in open_.values() if not m.get("done") and m.get("status") in ("completed", "ended"))
    parts = [f"{len(made)} new card{'s' if len(made) != 1 else ''}", f"{live} live"]
    if waiting:
        parts.append(f"{waiting} finished, card to come")
    parts.append(f"vlr.gg {f.calls} call{'s' if f.calls != 1 else ''}")
    if why:
        parts.append(why)
    elif client.calls:
        parts.append(f"Liquipedia {client.calls} call")
    t.summary["results"] = len(made)
    failed = t.summary.pop("vlrFailed", [])
    if failed:                      # the page shows the Results tab as down on a note that starts "Failing"
        parts.insert(0, f"Failing: vlr.gg {', '.join(failed)}")
    return ". ".join(parts) + "."


# ── the bad-game card (POST /board/results with a stinker) ────────────────────
def _stinker(t: Any, doc: dict, nick: str, budget: dict) -> list[int]:
    key = f"stinker:{doc['id']}:{nick.lower()}"
    p = next((x for x in doc.get("overall") or [] if str(x.get("name") or "").lower() == nick.lower()), None)
    if not p or p.get("team") is None or budget["left"] <= 0 or not claim(t.store, key, t.now):
        if not p:
            t.err("results", f"bad game card: {nick} is not in {doc['url']}")
        return []
    idx = t.idx
    me, them = _side(doc, p["team"], idx), _side(doc, 1 - p["team"], idx)
    flag, _ = player_flag(p["name"], p.get("cc") or "", idx, me.get("code") or me.get("name") or "")
    s = doc.get("series") or [0, 0]
    caption = (f"NEW 🚨: {with_flag(p['name'], flag)} finished on a {p['rating']:.2f} rating as "
               f"{said(me)} {series_result(s[p['team']], s[1 - p['team']], said(them))}")
    card = {"kicker": short_event(doc.get("event") or "").upper(), "subject": p["name"].upper(),
            "verdict": f"RATING {p['rating']:.2f}"}
    problem = copy_problem(caption, {p["name"]: flag, me["name"]: me["flag"], them["name"]: them["flag"]})
    hold = f"held: {problem}" if problem else ""
    draft_id, story_id = new_ids(t.desk)
    subj = person_subject(p, me, idx)
    new = new_draft(draft_id=draft_id, story_id=story_id, now=t.now, lane="stats", column="held" if hold else "unsorted",
                    category="stat", label="STATS", format="card", title=f"{p['name']} bad game: {me['name']} vs {them['name']}",
                    caption=caption, score100=60, holdReason=hold, marketLine=GENERIC_MARKET[0], marketUrl=GENERIC_MARKET[1],
                    photoSubject=subj["name"], secondSubject=them["name"], slotSubjects={"1": subj["name"], "2": ""},
                    sources=[source_entry("vlr.gg", "vlr", doc["url"])], sourcePostedAt=iso(t.now), detectedAt=iso(t.now),
                    marketTitle=market_title(GENERIC_MARKET[0]),
                    itemKey=f"vlr:{doc['id']}:stinker:{nick.lower()}", eventKey=f"stats:{key}", eventKind="STATS",
                    certainty="confirmed", subjects=[subj, team_subject(me)], cards={"1": card, "2": None}, manual=True)
    put_draft(t.desk, new, {"copy": {"caption": caption, "card": card}, "item": {"url": doc["url"]}, "verdict": None,
                            "candidates": []})
    picked = two_photos(t, ([subj, team_subject(me)], subj["name"]), ([], ""), f"vlr:{doc['id']}:{key}", "stats")
    attach_photos(t, draft_id, picked)
    budget["left"] -= 1
    return [draft_id]


# ── the board ─────────────────────────────────────────────────────────────────
URL_OK = re.compile(r"^https?://(www\.)?vlr\.gg/\d+/[\w-]+", re.I)


def queue_post(desk: Any, url: str, stinker: str = "") -> dict:
    url = str(url or "").strip()
    if not URL_OK.match(url):
        raise ValueError("That is not a vlr.gg match link.")

    def fn(cur: dict | None) -> dict:
        st = dict(cur or {})
        q = [x for x in st.get("queue") or [] if x.get("url") != url or (x.get("stinker") or "") != stinker]
        q.append({"url": url, "since": iso(desk.now()), "manual": True, "stinker": str(stinker or "")[:40]})
        st["queue"] = q[-20:]
        return st

    desk.store.mutate(CURSORS, STATE, fn)
    return {"ok": True, "queued": True}


def board_results(desk: Any, lane: str = LANE) -> dict:
    """GET /board/results (and /board/stats): the board's queue and the last 48 hours of the lane's drafts."""
    st = desk.store.get(CURSORS, STATE) or {}
    settings = desk.settings()
    since = iso(desk.now() - timedelta(hours=48))
    rows = [d for d in desk.store.query(DRAFTS, [("createdAt", ">=", since)]) if d.get("lane") == lane]
    rows.sort(key=lambda d: str(d.get("createdAt") or ""), reverse=True)
    recent = [board_draft(d, settings, True) for d in rows[:40]]
    queue = [{"url": q.get("url") or "", "since": q.get("since") or "", "manual": bool(q.get("manual"))}
             for q in st.get("queue") or []]
    return {"queue": queue, "recent": recent, "last": st.get("last"), "lastPoll": st.get("lastPoll")}


def library_results(desk: Any, now: datetime) -> list[dict]:
    since = iso(now - timedelta(days=7))
    rows = [d for d in desk.store.query(DRAFTS, [("createdAt", ">=", since)]) if d.get("lane") == LANE]
    out = []
    for d in sorted(rows, key=lambda d: str(d.get("createdAt") or ""), reverse=True):
        if not ((d.get("photos") or {}).get("1") or {}).get("has", {}).get("full"):
            continue
        out.append({"id": int(d["id"]), "title": str(d.get("title") or ""), "at": str(d.get("createdAt") or "")})
    return out[:60]
