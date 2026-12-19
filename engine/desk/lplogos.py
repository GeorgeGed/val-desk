"""Liquipedia logo cards for the teams George's pack has no card for (photos8, coordinator 19 Dec 2026).

A team on a card with no card in engine/assets/logos (Kryon, the Turkish teams, Eintracht, Aurora, ...) gets one made
the pack's way: its current mark from Liquipedia, centred on a solid ground the mark reads on, 1000x1400.

  which page   the team's own page on the VALORANT wiki: its name as the card writes it, then a few spellings
               ("LEONES" as Leones, "Dplus KIA" as Dplus, without a trailing "Esports"). Only a page with a team
               infobox whose name is the team's counts.
  which file   a logo file the page itself shows (prop=images) whose name is the page's own name plus only a year
               and "allmode" (the brand-colour mark for any ground), "darkmode" (drawn for a dark ground) or
               "lightmode" (for a light one), in that order. Never "full", the sponsor lockup (memory
               liquipedia-logo-variants); never another name (an old one, "Eternal Fire 2023" on Fire Flux's page,
               or a sister team, "CGN Sakura") or another year than the current logo's: the infobox's own file
               says which, else the newest year. The file's URL comes from Commons, by its spaced title.
  how often    once per team: the card goes to the bucket (logo/lp-<slug>-<v>-{full,thumb}.jpg) and its row to
               cache/lplogos, looked at again after KEEP_DAYS; a team Liquipedia has no page or no usable file for
               is remembered MISS_DAYS. Every request is news/lpphotos.py's paced client (one clock per process,
               2.1 s apart, a 30-minute pause after a 429 or 403): two requests for the pages and files of up to
               FETCH_TEAMS teams, then one download each. A failed request remembers nothing.
  where        everywhere a pack card goes (desk/logos.py hands out "LP-<SLUG>" codes for banked teams): a results
               slot, a team story's own picture, a one-person story under the logo switch, image 2 beside a
               player's only photo, the stand-in while a photo downloads, and the board's photo picker.
  then         a team Liquipedia has no logo for gets its vlr.gg one, by the team id the results lane stored
               (desk/vlrlogos.py, photos9): the same card, banked here with src "vlr". So does a team Liquipedia gave
               no answer for (photos11: paused after a 429, refused or failed; Cloud Run's address is refused often):
               its row carries lpPending, the reason, and is due here at once, so Liquipedia's own answer, when it
               comes, replaces the card or confirms it, as the KEEP_DAYS re-look does.
"""
from __future__ import annotations

import hashlib
import io
import re
from datetime import datetime
from typing import Any

from .context import Desk
from .store import CACHE
from .util import iso

LP_DOC = "lplogos"               # cache/lplogos: {slug: {team, page, file, url, variant, ground, full, thumb, v, at}}
                                 # or {team, page, same: <slug>} / {team, page, file, pack: <code>}: one card a team
PREFIX = "LP-"
COMMONS = "https://liquipedia.net/commons/api.php"
SIZE = (1000, 1400)              # the pack's cards (desk/logos.py)
THUMB = (360, 504)
MARK = (744, 630)                # the mark fits this box, centred, as the pack's do (100 Thieves' is 0.74 wide)
DARK = (18, 18, 20)              # two of the pack's own grounds: 100 Thieves' near-black, Qing Dao's cream
CREAM = (246, 243, 236)
CONTRAST = 3.0                   # a mark's pixel "reads" on a ground at this contrast ratio or more
MAX_UPSCALE = 4.0
KEEP_DAYS = 60
MISS_DAYS = 7
FETCH_TEAMS = 2                  # new teams one photo lane (one tick) looks up
VARIANTS = ("allmode", "darkmode", "lightmode", "")
_GENERIC = {"esports", "esport", "gaming", "team", "gg", "club"}
_YEAR = re.compile(r"^(19|20)\d\d$")
_names: dict[str, str] = {}      # code -> team name as last read: logos.team_name without a desk


# ── names and codes ───────────────────────────────────────────────────────────
def slug(name: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name or "").lower())[:40]


def is_code(code: Any) -> bool:
    return str(code or "").upper().startswith(PREFIX)


def code_for_slug(s: str) -> str:
    return PREFIX + s.upper()


def _slug_of(code: Any) -> str:
    return str(code or "")[len(PREFIX):].lower()


def bank(desk: Desk | None) -> dict:
    if desk is None:
        return {}
    try:
        got = desk.store.get(CACHE, LP_DOC) or {}
    except Exception:  # noqa: BLE001 - no bank: no Liquipedia logos, the pack's still stand
        return {}
    return got if isinstance(got, dict) else {}


def _card_row(desk: Desk | None, code: Any) -> dict | None:
    row = bank(desk).get(_slug_of(code)) if is_code(code) else None
    return row if isinstance(row, dict) and row.get("full") and row.get("thumb") else None


def _resolve(desk: Desk | None, s: str) -> str | None:
    """The code a bank row stands for: its own card, the card of the team its page is banked under ("Aurora"
    is Aurora Gaming), or the pack's card of the team Liquipedia files its logo under ("MIBR GC" shows MIBR's)."""
    row = bank(desk).get(s)
    if isinstance(row, dict) and row.get("pack"):
        from . import logos  # noqa: PLC0415 - logos reads this module
        code = str(row["pack"]).upper()
        return code if code in logos.manifest() else None
    if isinstance(row, dict) and row.get("same"):
        s = str(row["same"])
    code = code_for_slug(s)
    got = _card_row(desk, code)
    if not got:
        return None
    _names[code] = str(got.get("team") or "")
    return code


def code_for(desk: Desk | None, name: Any) -> str | None:
    """"LP-<SLUG>" for a team whose Liquipedia logo card is banked (or the pack's code it files under), else None."""
    s = slug(name)
    if len(s) < 2 or desk is None:
        return None
    return _resolve(desk, s)


def name_of(code: Any, desk: Desk | None = None) -> str:
    code = str(code or "").upper()
    row = _card_row(desk, code) if desk is not None else None
    if row:
        _names[code] = str(row.get("team") or "")
    return _names.get(code) or code[len(PREFIX):].title()


def keys(desk: Desk | None, code: Any) -> dict | None:
    row = _card_row(desk, code)
    return {"full": row["full"], "thumb": row["thumb"]} if row else None


def card_bytes(desk: Desk | None, code: Any, kind: str = "full") -> bytes | None:
    k = keys(desk, code)
    if not k or desk is None:
        return None
    try:
        got = desk.images.get(k["thumb" if kind == "thumb" else "full"])
    except Exception:  # noqa: BLE001
        return None
    return got[0] if got else None


def choice(desk: Desk, code: Any) -> dict | None:
    """The banked card as a slot choice, like desk/logos.py's: its bytes are already in the bucket."""
    code = str(code or "").upper()
    row = _card_row(desk, code)
    if not row:
        return None
    name = str(row.get("team") or name_of(code))
    _names[code] = name
    page = str(row.get("page") or "")
    if row.get("src") != "vlr":                     # a vlr.gg card (desk/vlrlogos.py) keeps its team page's URL
        page = f"https://liquipedia.net/valorant/{page.replace(' ', '_')}"
    return {"src": "logo", "key": f"logo:{code}", "subject": f"team:{name.lower()}", "title": f"{name} logo",
            "event": "", "card_type": "logo", "gcs_key": row["full"], "gcs_thumb": row["thumb"], "url": "",
            "thumb": "", "page": page}


# ── which teams a card needs ──────────────────────────────────────────────────
def own_subject(doc: dict) -> bool:
    """The card has a subject of its own (a no-subject card's teams come from a plan, and keep the arena)."""
    return bool(doc.get("photoSubject")) or any(isinstance(s, dict) and s.get("kind") in ("person", "team")
                                                for s in doc.get("subjects") or [])


def card_teams(doc: dict, idx: Any = None) -> list[str]:
    """Every team a card shows or names, by name: its team subjects, its people's teams, a result's two sides and,
    on a card with a subject of its own, the teams its headline names (news/eventteams.py; never the title, which
    on an unwritten card is the post's own words)."""
    from news import eventteams  # noqa: PLC0415
    from news.roster import find_team  # noqa: PLC0415

    out: list[str] = []

    def add(name: Any) -> None:
        name = " ".join(str(name or "").split())
        if len(slug(name)) >= 2 and slug(name) not in {slug(n) for n in out}:
            out.append(name)

    def team_row(code: Any) -> dict | None:
        try:
            return find_team(str(code), idx) if code and idx is not None else None
        except (KeyError, TypeError):
            return None
    def canonical(name: Any, code: Any = "") -> Any:
        """The roster's own name for a team it knows ("PCIFIC" -> "PCIFIC Esports"), else the card's spelling."""
        row = team_row(code) or team_row(name)
        return (row or {}).get("name") or name
    for sub in doc.get("subjects") or []:
        if not isinstance(sub, dict):
            continue
        if sub.get("kind") == "team":
            add(canonical(sub.get("name"), sub.get("team_code")))
        elif sub.get("kind") == "person":
            add((team_row(sub.get("team_code")) or {}).get("name"))
    result = doc.get("result") if isinstance(doc.get("result"), dict) else {}
    add(canonical(result.get("winner")))
    add(canonical(result.get("loser")))
    if own_subject(doc) and idx is not None:
        try:
            for t in eventteams.teams_in_text(str(doc.get("headline") or ""), idx):
                add(t.get("name"))
        except Exception:  # noqa: BLE001 - the subjects still name the card's own teams
            pass
    return out


def missing(desk: Desk, names: list[str], idx: Any = None) -> list[str]:
    """The names with no card in George's pack and no fresh row in the bank, one per team, in order. A row
    Liquipedia has not answered for yet (lpPending: a vlr.gg card or answer made while it was out) is never fresh."""
    from . import logos  # noqa: PLC0415 - logos reads this module

    rows, now, out, seen = bank(desk), desk.now(), [], set()
    for n in names:
        s = slug(n)
        if len(s) < 2 or s in seen:
            continue
        seen.add(s)
        try:
            if logos.code_of(n, idx):
                continue
        except Exception:  # noqa: BLE001
            continue
        row = rows.get(s)
        if isinstance(row, dict) and not row.get("lpPending"):
            age = _age_days(row.get("at"), now)
            have = bool(row.get("full")) or bool(row.get("same") or row.get("pack")) and bool(_resolve(desk, s))
            if have and age < KEEP_DAYS or not have and not (row.get("same") or row.get("pack")) and \
                    age < MISS_DAYS:
                continue
        out.append(n)
    return out


# ── Liquipedia ────────────────────────────────────────────────────────────────
def titles_for(name: Any) -> list[str]:
    """The page titles a team's name may be filed under, the card's own spelling first."""
    name = " ".join(str(name or "").split())
    words = name.split()
    out: list[str] = []

    def add(t: str) -> None:
        t = " ".join(t.split())
        if t and t not in out:
            out.append(t)
    cased = " ".join(w.capitalize() if w.isupper() and len(w) >= 4 else w for w in words)     # LEONES -> Leones
    add(name)
    add(cased)
    if len(words) > 1 and words[-1].lower() in _GENERIC:
        add(" ".join(words[:-1]))
    if len(words) == 1:
        add(f"{cased} Esports")                             # Leones Esports
        add(f"{cased} Gaming")                              # "Aurora" -> Aurora Gaming
    rest = words[1:]
    if rest and len(words[0]) >= 4 and words[0].lower() not in _GENERIC and \
            all(w.isupper() and len(w) <= 4 for w in rest):
        add(words[0])                                       # "Dplus KIA" -> Dplus: a sponsor or squad tag
    return out[:6]


def _base(title: str) -> list[str]:
    return re.sub(r"\s*\(.*?\)\s*$", "", str(title or "")).replace("_", " ").lower().split()


def file_parts(file_title: Any, base: list[str]) -> dict | None:
    """{year, variant, full} of a logo file named for the team (`base`: its page's words), else None: a file whose
    name has any other word is another team's, an old name's or not a logo."""
    stem = re.sub(r"^(file|image):", "", str(file_title or "").strip(), flags=re.I)
    stem = re.sub(r"\.(png|jpe?g|svg|webp|gif)$", "", stem, flags=re.I)
    words = stem.replace("_", " ").lower().split()
    if not base or words[:len(base)] != base:
        return None
    year, variant, full = None, "", False
    for w in words[len(base):]:
        if _YEAR.match(w) and year is None:
            year = w
        elif w in VARIANTS[:3] and not variant:
            variant = w
        elif w == "full":
            full = True
        elif w != "logo":
            return None
    return {"year": year, "variant": variant, "full": full}


def _infobox(text: str) -> str:
    m = re.search(r"\{\{\s*Infobox[ _]team\b(.*?)\n\}\}", str(text or ""), re.S | re.I)
    return m.group(1) if m else ""


def _field(box: str, name: str) -> str:
    m = re.search(r"^\|\s*" + name + r"\s*=\s*(.*?)\s*$", box, re.M)
    return m.group(1).strip() if m else ""


# Liquipedia's region codes, by VCT league. A page filed under another league's region is another team:
# Liquipedia's "LEO" is a Swedish org, while LATAM's LEONES are "LEO" on their own graphics (#460, #465).
_LEAGUES = {"americas": ("na", "br", "latam", "las", "lan", "north america", "south america", "brazil", "americas"),
            "emea": ("eu", "europe", "emea", "mena", "cis", "tr", "turkey", "middle east", "africa"),
            "pacific": ("ap", "apac", "asia", "asia-pacific", "pacific", "kr", "korea", "jp", "japan", "sea",
                        "southeast asia", "south asia", "oce", "oceania"),
            "china": ("cn", "china")}
_LEAGUE_OF = {code: league for league, codes in _LEAGUES.items() for code in codes}


def page_league(text: str) -> str:
    """The VCT league a team page's infobox region belongs to; "" for a region this does not know."""
    box = _infobox(text)
    return _LEAGUE_OF.get(_field(box, "region").lower(), "") if box else ""


def _roster_league(name: str, idx: Any) -> str:
    from news.roster import find_team  # noqa: PLC0415
    try:
        return str((find_team(name, idx) or {}).get("region") or "") if idx is not None else ""
    except (KeyError, TypeError):
        return ""


def is_team_page(text: str, name: str, title: str) -> bool:
    """A team infobox whose name (else the page's title) is the team's: the same letters, or one the start of the
    other ("Dplus" for "Dplus KIA")."""
    box = _infobox(text)
    if not box:
        return False
    a, b, t = slug(_field(box, "name") or title), slug(name), slug(re.sub(r"\s*\(.*?\)\s*$", "", title))
    return bool(a and b) and any(x == b or b.startswith(x) or x.startswith(b) for x in (a, t) if x)


def _file_base(file_name: str) -> list[str]:
    """The name an infobox's logo file is filed under, without its year, mode, "full" or "logo"."""
    stem = re.sub(r"\.(png|jpe?g|svg|webp|gif)$", "", re.sub(r"^(file|image):", "", str(file_name or "").strip(),
                                                              flags=re.I), flags=re.I)
    words = stem.replace("_", " ").lower().split()
    while words and (_YEAR.match(words[-1]) or words[-1] in ("allmode", "darkmode", "lightmode", "full", "logo")):
        words.pop()
    return words


def candidates(title: str, text: str, images: list[str]) -> list[str]:
    """The page's own current logo files, best first (as the page lists them: "File:<spaced name>"). Filed under
    the page's own name, else under the name its infobox's logo is filed under (MIBR GC shows "MIBR 2018")."""
    box = _infobox(text)
    shown = [f for f in (_field(box, "image"), _field(box, "imagedark"), _field(box, "imagelight")) if f]
    bases = [_base(title)]
    for f in shown:
        b = _file_base(f)
        if b and b not in bases:
            bases.append(b)
    for base in bases:
        anchored, year = False, None
        for f in shown:
            got = file_parts(f, base)
            if got is not None:
                anchored, year = True, got["year"]
                break
        rows = [(f, p) for f in images for p in [file_parts(f, base)] if p is not None and not p["full"]]
        if anchored:
            rows = [r for r in rows if r[1]["year"] == year]
        else:
            years = [r[1]["year"] for r in rows if r[1]["year"]]
            if years:
                rows = [r for r in rows if r[1]["year"] == max(years)]
        if rows:
            rows.sort(key=lambda r: VARIANTS.index(r[1]["variant"]))
            return [f for f, _ in rows][:3]
    return []


def _pages(data: dict) -> tuple[dict[str, str], dict[str, dict]]:
    """(asked title -> final title, final title -> {text, images}) from one action=query answer."""
    q = data.get("query") or {}
    hop: dict[str, str] = {}
    for kind in ("normalized", "redirects"):
        for r in q.get(kind) or []:
            if isinstance(r, dict) and r.get("from") and r.get("to"):
                hop[str(r["from"])] = str(r["to"])
    pages: dict[str, dict] = {}
    for p in (q.get("pages") or {}).values():
        if not isinstance(p, dict) or "missing" in p or "invalid" in p:
            continue
        revs = p.get("revisions") or [{}]
        slot = ((revs[0].get("slots") or {}).get("main") or {}) if isinstance(revs[0], dict) else {}
        text = str(slot.get("*") or slot.get("content") or revs[0].get("*") or "")
        pages[str(p.get("title"))] = {"text": text, "images": [str(i.get("title")) for i in p.get("images") or []
                                                                if isinstance(i, dict) and i.get("title")]}
    return hop, pages


def _final(title: str, hop: dict[str, str]) -> str:
    seen = set()
    while title in hop and title not in seen:
        seen.add(title)
        title = hop[title]
    return title


def ensure(desk: Desk, names: list[str], client: Any = None, idx: Any = None, limit: int = FETCH_TEAMS,
           league: str = "") -> list[str]:
    """Bank logo cards for up to `limit` of the named teams that have none (no pack card, no fresh row): the codes
    made. `league` is the card's VCT league ("" unknown); a team the roster knows goes by its own. A page in
    another league's region is not the team. Never raises; a failed request remembers nothing, so the next pick
    asks again."""
    from news import lpphotos  # noqa: PLC0415

    try:
        want = missing(desk, names, idx)[:max(0, int(limit))]
    except Exception:  # noqa: BLE001
        return []
    if not want or lpphotos.refused_pause_left() > 0:
        return []
    client = client if client is not None else lpphotos.Liquipedia()
    if not hasattr(client, "_api") or not hasattr(client, "file"):
        return []
    asked: list[str] = []
    for n in want:
        asked += [t for t in titles_for(n) if t not in asked]
    data = client._api(action="query", titles="|".join(asked[:50]), prop="revisions|images", rvprop="content",
                       rvslots="main", imlimit="max", redirects="1")
    if not data:
        return []
    whole = "continue" not in data                  # every page's files are in this answer
    hop, pages = _pages(data)
    found: dict[str, tuple[str, list[str]]] = {}
    elsewhere: dict[str, str] = {}
    for n in want:
        lg = _roster_league(n, idx) or str(league or "")
        for t in titles_for(n):
            final = _final(t, hop)
            page = pages.get(final)
            if not page or not is_team_page(page["text"], n, final):
                continue
            if lg and page_league(page["text"]) not in ("", lg):
                elsewhere.setdefault(n, final)              # the same name, another league's team
                continue
            found[n] = (final, candidates(final, page["text"], page["images"]))
            break
    made: list[str] = []
    aliased: set[str] = set()

    def alias(n: str, page: str, fs: list[str]) -> bool:
        """One card a team: a page already banked for another name, or a logo Liquipedia files under a team
        George's pack has a card for (MIBR GC's infobox shows "MIBR 2018 lightmode.png")."""
        from . import logos  # noqa: PLC0415 - logos reads this module

        twin = next((k for k, r in bank(desk).items() if k != slug(n) and isinstance(r, dict) and r.get("full")
                     and r.get("page") == page), "")
        pack, filed = "", (_file_base(fs[0]) if fs else [])
        if not twin and filed and filed != _base(page):
            try:
                pack = logos.code_of(" ".join(filed), idx) or ""
            except Exception:  # noqa: BLE001 - its own card, then
                pack = ""
        if not (twin or pack):
            return False
        _remember(desk, n, row={"page": page, "same": twin} if twin else
                  {"page": page, "file": fs[0].split(":", 1)[-1], "pack": pack})
        made.append(code_for_slug(twin) if twin else pack)
        aliased.add(n)
        return True
    for n in [n for n in want if n in found]:
        if alias(n, *found[n]):
            del found[n]
    files = [f for _, fs in found.values() for f in fs]
    info: dict[str, dict] = {}
    if files:
        got = client._api(_endpoint=COMMONS, action="query", titles="|".join(files[:50]), prop="imageinfo",
                          iiprop="url|size|mime")
        if not got:
            return []
        hop2, _ = _pages(got)
        for p in ((got.get("query") or {}).get("pages") or {}).values():
            ii = (p.get("imageinfo") or [{}])[0] if isinstance(p, dict) and "missing" not in p else {}
            if ii.get("url"):
                info[str(p.get("title"))] = ii
        info.update({a: info[b] for a, b in hop2.items() if b in info})
    for n in want:
        if n in aliased:
            continue
        if n not in found:
            if whole:
                _remember(desk, n, none="its Liquipedia page is another league's team" if n in elsewhere
                          else "no Liquipedia team page", page=elsewhere.get(n, ""))
            continue
        page, fs = found[n]
        usable = [f for f in fs if f in info]
        if not usable:
            if whole:
                _remember(desk, n, none="no current logo file of its own (only the sponsor lockup, another "
                                        "name or an old year)", page=page)
            continue
        f = usable[0]
        if alias(n, page, fs):                      # the same page, banked for a name earlier in this call
            continue
        raw = client.file(str(info[f]["url"]))
        if raw is None:
            continue
        variant = (file_parts(f, _base(page)) or file_parts(f, _file_base(f)) or {}).get("variant") or ""
        try:
            full, thumb, ground = render(raw, variant)
        except Exception:  # noqa: BLE001 - a file PIL cannot read is no logo
            _remember(desk, n, none="the logo file would not open", page=page)
            continue
        s, v = slug(n), hashlib.sha1(full).hexdigest()[:10]
        k = {kind: f"logo/lp-{s}-{v}-{kind}.jpg" for kind in ("full", "thumb")}
        desk.images.put(k["full"], full, "image/jpeg")
        desk.images.put(k["thumb"], thumb, "image/jpeg")
        _remember(desk, n, row={"page": page, "file": f.split(":", 1)[-1], "url": str(info[f]["url"]),
                                "variant": variant, "ground": list(ground), "v": v, **k})
        made.append(code_for_slug(s))
    return made


VLR_FIELDS = ("vlr", "vlrId", "vlrAt", "vlrName")      # vlr.gg's own answer on a row (desk/vlrlogos.py)


def _remember(desk: Desk, name: str, row: dict | None = None, none: str = "", page: str = "") -> None:
    """A team's row: `row` as given (a card, or an alias), else Liquipedia's `none`, its reason for no card. Liquipedia's
    answer clears lpPending; vlr.gg's card or alias, or its own answer, stays beside it."""
    s, now = slug(name), iso(desk.now())

    def fn(cur: dict | None) -> dict:
        doc = dict(cur or {})
        old = doc.get(s) if isinstance(doc.get(s), dict) else {}
        if row:
            doc[s] = {**row, "team": name, "at": now}
        elif old.get("full") or old.get("src") == "vlr" and old.get("same"):
            kept = {k: v for k, v in old.items() if k != "lpPending"}
            doc[s] = {**kept, "at": now, "checked": none,     # a logo it had stays until a better answer
                      **({"lp": none} if old.get("src") == "vlr" else {})}
        else:
            doc[s] = {**{k: old[k] for k in VLR_FIELDS if k in old}, "team": name, "none": none, "page": page,
                      "at": now}
        return doc
    try:
        desk.store.mutate(CACHE, LP_DOC, fn)
    except Exception:  # noqa: BLE001 - asked again next time
        pass


def _age_days(at: Any, now: datetime) -> float:
    try:
        return (now - datetime.fromisoformat(str(at).replace("Z", "+00:00"))).total_seconds() / 86400
    except (TypeError, ValueError):
        return 1e9


# ── the card ──────────────────────────────────────────────────────────────────
def _lum(c: tuple) -> float:
    def ch(v: float) -> float:
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(c[0]) + 0.7152 * ch(c[1]) + 0.0722 * ch(c[2])


def _reads(lum: float, ground: float) -> bool:
    return (max(lum, ground) + 0.05) / (min(lum, ground) + 0.05) >= CONTRAST


def best_ground(mark: Any) -> tuple[int, int, int]:
    """DARK or CREAM, whichever more of the mark's own pixels read on (dark when even)."""
    small = mark.copy()
    small.thumbnail((160, 160))
    seen: dict[tuple, float] = {}
    on_dark = on_cream = 0
    ld, lc = _lum(DARK), _lum(CREAM)
    pixels = small.get_flattened_data() if hasattr(small, "get_flattened_data") else small.getdata()
    for p in pixels:
        if p[3] <= 128:
            continue
        lum = seen.get(p[:3])
        if lum is None:
            lum = seen[p[:3]] = _lum(p)
        on_dark += _reads(lum, ld)
        on_cream += _reads(lum, lc)
    return CREAM if on_cream > on_dark else DARK


def render(data: bytes, variant: str = "") -> tuple[bytes, bytes, tuple[int, int, int]]:
    """(full, thumb, ground): the mark cropped to itself and centred on its ground, as George's pack cards. A
    darkmode mark goes on the dark ground, a lightmode one on the cream, an allmode one on whichever it reads on; a
    logo with no transparency keeps its own corner colour as the ground."""
    from PIL import Image  # noqa: PLC0415

    with Image.open(io.BytesIO(data)) as src:
        src.load()
        im = src.convert("RGBA")
    alpha = im.getchannel("A")
    box = alpha.point(lambda v: 255 if v > 16 else 0).getbbox()
    if box is None:
        raise ValueError("the logo is empty")
    mark = im.crop(box)
    if alpha.getextrema()[0] >= 250:
        ground = tuple(mark.getpixel((0, 0))[:3])
    elif variant == "darkmode":
        ground = DARK
    elif variant == "lightmode":
        ground = CREAM
    else:
        ground = best_ground(mark)
    s = min(MARK[0] / mark.width, MARK[1] / mark.height, MAX_UPSCALE)
    mark = mark.resize((max(1, round(mark.width * s)), max(1, round(mark.height * s))), Image.Resampling.LANCZOS)
    card = Image.new("RGB", SIZE, ground)
    card.paste(mark, ((SIZE[0] - mark.width) // 2, (SIZE[1] - mark.height) // 2), mark)
    return _jpeg(card, SIZE, 90), _jpeg(card, THUMB, 85), (int(ground[0]), int(ground[1]), int(ground[2]))


def _jpeg(card: Any, box: tuple[int, int], quality: int) -> bytes:
    from PIL import Image  # noqa: PLC0415

    im = card if card.size == box else card.resize(box, Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality, optimize=True, progressive=True)
    return buf.getvalue()
