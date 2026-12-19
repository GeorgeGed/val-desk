"""Photos lane hooks (OWNER: photos lane, 13 Dec 2026): what the desk hands news.photos.pick_photos
beyond its original arguments, the visible-desk filter and the Liquipedia cache.

  background  the people a story names beyond its subjects: the news lane's photoPeople (desk/newslane.py
              photo_plan), the copy's background_names and extra_names_with_flags, and the names a post
              lists one per line ("🞄 Surf", "⬆️ autumn 🇦🇺 (from GE)"). Draft 182 listed Xipto's five
              players and still got two arena shots.
  text        title, headline, caption and post: what iconic moments are matched against.
  avoid       every photo already on the visible desk (drafts of the board's 3-day window, and every photo
              recorded in photo_uses over those days): never the same frame twice on George's desk.
  lp_lookup   a person's own VALORANT Liquipedia photo, cached in Firestore for 14 days (cache/lp-<handle>);
              a failed lookup is never cached.
  logo_lookup the team's logo card (desk/logos.py): a team story with no Riot photo of the team itself shows
              it before anyone the post names in passing (George, 18 Dec 2026, #475). Only for the card's
              own subjects: a team the no-subject plan below chose keeps the arena frames.

A card with no subject of its own (Riot's Kickoff brackets, drafts 184 and 185) gets two teams instead:
the ones it names, else its region's best-known teams this season (news/eventteams.py).

One PhotoLane per tick: the desk is read once, every pick adds to it, so two drafts drafted in the same
tick never share a frame either. PhotoLane.pick is the one call the tick makes for every pick (new draft,
New photo, a pick Flickr paused, the admin re-pick). Keyword arguments are only passed when pick_photos accepts them, so a
test's stand-in with the old signature keeps working.
"""
from __future__ import annotations

import inspect
import re
from datetime import datetime, timedelta
from typing import Any, Callable

from news import eventteams, lpphotos
from news.moments import _MOMENTS
from news import photos as news_photos

from . import alternatives, bank, logos, lplogos, vlrlogos
from .context import Desk
from .store import CACHE, DRAFTS
from .util import iso, parse_iso

AVOID_DAYS = 3                 # desk/feed.py: the board shows drafts of the last 3 days
CLIPS_LANE = "clips"           # desk/clips.py LANE (clips imports this module)
LP_CACHE_DAYS = lpphotos.CACHE_DAYS
RETRY_AFTER = timedelta(minutes=6)  # Flickr's pause after a 429 is five minutes (news/photos.py)
RETRY_MAX = 3                  # a draft's photos are picked again at most three times
RETRY_PER_TICK = 2             # and at most two drafts a tick
MAX_NAMES = 6                  # the news lane's photo plan names up to six background people
# One line of a list post: a handle, maybe a flag, maybe "(from GE)". Nothing else on the line.
_LIST_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{1,15}$")
_PAREN_TAIL = re.compile(r"\s*\((?:from|ex|to|formerly|via)\b[^)]*\)\s*$", re.I)
_NOT_NAMES = {"welcome", "congrats", "congratulations", "thanks", "thank", "roster", "lineup", "line-up", "coach",
              "coaches", "staff", "players", "player", "tbd", "tba", "gg", "ggs", "wp", "vct", "valorant", "stage",
              "day", "week", "kickoff", "masters", "champions", "finals", "final", "lcq", "sources", "breaking",
              "official", "update", "rumor", "rumour", "report", "news", "in", "out", "and", "the"}


def _ascii_words(text: str) -> str:
    """The line without emoji, flags and bullet glyphs."""
    return " ".join(re.sub(r"[^A-Za-z0-9_.\-()@'’ ]+", " ", text).split())


def names_in_text(text: Any) -> list[str]:
    """Handles a post lists one per line; none unless the post lists at least two."""
    found: list[str] = []
    for line in str(text or "").splitlines():
        clean = _PAREN_TAIL.sub("", _ascii_words(line)).strip(" .-")
        if not clean or clean.startswith("@") or not _LIST_TOKEN.match(clean):
            continue
        if not re.search(r"[A-Za-z]", clean) or clean.lower() in _NOT_NAMES or clean.isdigit():
            continue
        if clean.lower() not in [f.lower() for f in found]:
            found.append(clean)
    return found if len(found) >= 2 else []


def _strip_flag(name: Any) -> str:
    return " ".join(re.sub(r"[^\w.\-' ]+", " ", str(name or "")).split())


def _item(doc: dict, item: dict | None) -> dict:
    if isinstance(item, dict):
        return item
    return doc.get("item") if isinstance(doc.get("item"), dict) else {}


def story_names(doc: dict, copy: dict | None = None, item: dict | None = None) -> list[str]:
    """The people a story names beyond its subjects, best source first, at most five. `item` is the
    source post (draftx extras); a draft doc does not carry it."""
    copy = copy if isinstance(copy, dict) else {}
    event = copy.get("event") if isinstance(copy.get("event"), dict) else {}
    item = _item(doc, item)
    taken = set()
    for s in doc.get("subjects") or []:
        if isinstance(s, dict):
            taken |= {str(s.get(k) or "").strip().lower() for k in ("name", "handle", "team_code")}
    taken |= {str(doc.get(k) or "").strip().lower() for k in ("photoSubject", "secondSubject")}
    taken.discard("")
    out: list[str] = []
    pools = ([str(n) for n in doc.get("photoPeople") or [] if isinstance(n, str)],
             list(event.get("background_names") or []), [_strip_flag(n) for n in event.get("extra_names_with_flags") or []],
             names_in_text(item.get("text")))
    for pool in pools:
        for name in pool:
            name = str(name or "").strip()
            if not name or len(name) > 24 or name.lower() in taken or name.lower() in [o.lower() for o in out]:
                continue
            out.append(name)
    return out[:MAX_NAMES]


def story_text(doc: dict, copy: dict | None = None, item: dict | None = None) -> str:
    item = _item(doc, item)
    parts = [doc.get("title"), doc.get("headline"), doc.get("caption"), str(item.get("text") or "")[:800]]
    return "\n".join(str(p) for p in parts if p)


def frame_ids(slot_or_choice: dict | None) -> set[str]:
    """Every id a photo is known by: Flickr id, URL, stock key."""
    c = slot_or_choice or {}
    out = {str(c.get(k) or "") for k in ("flickrId", "flickr_id", "url", "key")}
    out.discard("")
    return out


def visible_frames(desk: Desk, now: datetime, uses: list[dict] | None = None, days: int = AVOID_DAYS) -> set[str]:
    """Photos on the drafts of the board's window and photos recorded as used in it."""
    cutoff = iso(now - timedelta(days=days)) or ""
    seen: set[str] = set()
    try:
        for d in desk.store.query(DRAFTS, [("createdAt", ">=", cutoff)], fields=("id", "photos")):
            for slot in ((d.get("photos") or {}).get(s) for s in ("1", "2")):
                if isinstance(slot, dict):
                    seen |= frame_ids(slot)
    except Exception:  # noqa: BLE001 - the filter is a nicety; photo_uses still rotates
        pass
    for u in uses or []:
        if str(u.get("used_at") or "") >= cutoff and u.get("photo_key"):
            seen.add(str(u["photo_key"]))
    return seen


# ── a pick Flickr paused is made again ────────────────────────────────────────
def retry_fields(doc: dict, pick: dict | None, now: datetime) -> dict[str, Any]:
    """Draft fields after a pick: one Flickr paused (HTTP 429) is made again in six minutes, three times at most.
    A None value means the field goes."""
    n = int(doc.get("photoRetries") or 0)
    if isinstance(pick, dict) and pick.get("paused") and n < RETRY_MAX:
        return {"photoRetryAt": iso(now + RETRY_AFTER), "photoRetries": n + 1}
    return {"photoRetryAt": None}


def apply_fields(doc: dict, fields: dict[str, Any]) -> dict:
    for k, v in fields.items():
        if v is None:
            doc.pop(k, None)
        else:
            doc[k] = v
    return doc


def due_retries(desk: Desk, now: datetime, limit: int = RETRY_PER_TICK) -> list[str]:
    """Drafts whose photo pick Flickr paused and whose wait is over, oldest first (never posted ones)."""
    try:
        rows = desk.store.query(DRAFTS, [("photoRetryAt", "<=", iso(now))], fields=("id", "photoRetryAt", "column"))
    except Exception:  # noqa: BLE001 - a retry is a nicety; New photo still works
        return []
    rows = [r for r in rows if r.get("column") not in ("posted", "duplicate")]
    rows.sort(key=lambda r: str(r.get("photoRetryAt") or ""))
    return [str(r["_id"]) for r in rows[:limit]]


MOMENT_IDS = frozenset(m[0] for m in _MOMENTS)


def empty_slot(slot: dict | None) -> bool:
    """No photo at all: no URL, no Flickr id and no bytes."""
    return not isinstance(slot, dict) or not (slot.get("url") or slot.get("flickrId") or
                                              (slot.get("keys") or {}).get("full"))


def upgrades(slot: dict | None, choice: dict | None) -> bool:
    """A pick made again replaces only what stood in for Flickr while it was paused: an empty slot, the arena,
    a trophy lift from the moments table, or a Liquipedia photo (by a Riot photo only). An arena or event frame
    only ever fills an empty slot: every card ends with two photos (George, 14 Dec 2026; drafts 181 and 182
    kept an empty image 2 through the re-pick because this refused every arena frame). A logo card fills an
    empty slot or takes an arena's or an event art's place, never a photo's. A Riot photo George or the first
    pick chose stays."""
    if not isinstance(choice, dict):
        return False
    if isinstance(slot, dict) and slot.get("photoSetBy") == "george":
        return False                                # ROUND3 contract 2: George set this slot by hand
    if str(choice.get("card_type") or "") == "stage":
        return empty_slot(slot)
    if str(choice.get("card_type") or "") == "logo" or str(choice.get("src") or "") == "logo":
        # George, 19 Dec 2026: "yes switch it to logo - the arena shots suck". The order in desk/alternatives.py
        # puts the team's logo before the event's art, and both before an arena.
        return empty_slot(slot) or str(slot.get("src") or "") in ("stock", "art") or \
            str(slot.get("cardType") or "") == "stage"
    if empty_slot(slot):
        return True
    if str(slot.get("src") or "") == "logo":
        # A Riot photo of the subject beats the logo card; someone the post only names in passing never does
        # (George, 18 Dec 2026, #475: the team's logo before Kicks).
        return str(choice.get("src") or "flickr") == "flickr" and not choice.get("passing")
    if str(slot.get("src") or "") == "stock" or str(slot.get("cardType") or "") == "stage":
        return True
    if str(slot.get("src") or "") == "art":
        # An event's own art is the last thing before an arena (desk/alternatives.py): a photo or an official
        # post's own image found later takes its place (a logo card does too, above), a frame never does.
        return str(choice.get("src") or "flickr") in ("flickr", "post") and not choice.get("passing")
    if str(slot.get("flickrId") or "") in MOMENT_IDS:
        return True
    return str(slot.get("src") or "") == "liquipedia" and str(choice.get("src") or "flickr") == "flickr"


def accepted(fn: Callable[..., Any], kwargs: dict[str, Any]) -> dict[str, Any]:
    """The keyword arguments `fn` takes (all of them when it takes **kwargs)."""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return {}
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return dict(kwargs)
    return {k: v for k, v in kwargs.items() if k in params}


class PhotoLane:
    """Per tick: the visible desk (read once, then kept current) and the Liquipedia client and cache."""

    def __init__(self, desk: Desk, now: datetime, uses: list[dict] | None = None) -> None:
        self.desk = desk
        self.now = now
        self.uses = uses if uses is not None else []
        self._visible: set[str] | None = None
        self._lp: lpphotos.Liquipedia | None = None
        self._errors_seen = 0
        self._logo_teams = 0            # teams asked of Liquipedia for a logo card this tick (desk/lplogos.py)
        self._vlr: vlrlogos.Client | None = None
        self._vlr_teams = 0             # and of vlr.gg, the next fallback (desk/vlrlogos.py)
        self._vlr_seen = 0
        # photos11: what the logo chain did this tick, for its lane note, and its own failures, for error rows.
        self._lp_out: dict[str, tuple[str, str]] = {}   # slug -> (team, why Liquipedia gave no answer this tick)
        self._lp_asked: dict[str, str] = {}             # slug -> team: Liquipedia asked this tick (once a team)
        self._vlr_asked: dict[str, str] = {}            # slug -> team: vlr.gg asked this tick (once a team)
        self._vlr_made: dict[str, str] = {}             # slug -> team: and the ones with a card after it
        self._logo_errors: list[dict] = []

    # ── the visible desk ─────────────────────────────────────────────────────
    def visible(self) -> set[str]:
        if self._visible is None:
            self._visible = visible_frames(self.desk, self.now, self.uses)
        return self._visible

    def shown(self, *choices: dict | None) -> None:
        """Photos just put on a card: no later pick in this tick may use them."""
        vis = self.visible()
        for c in choices:
            vis |= frame_ids(c)

    def note_use(self, row: dict | None) -> None:
        """A photo_uses row just written: rotation in this tick sees it too."""
        if isinstance(row, dict) and row.get("photo_key"):
            self.uses.append({k: row.get(k) for k in ("subject", "photo_key", "shoot", "lane", "used_at")})
            self.visible().add(str(row["photo_key"]))

    # ── Liquipedia ───────────────────────────────────────────────────────────
    def _cache_get(self, key: str) -> list[dict] | None:
        try:
            doc = self.desk.store.get(CACHE, f"lp-{key}") or {}
        except Exception:  # noqa: BLE001
            return None
        at = parse_iso(doc.get("at"))
        if not at or self.now - at > timedelta(days=LP_CACHE_DAYS) or not isinstance(doc.get("photos"), list):
            return None
        return [p for p in doc["photos"] if isinstance(p, dict)]

    def _cache_put(self, key: str, photos: list[dict]) -> None:
        try:
            self.desk.store.set(CACHE, f"lp-{key}", {"at": iso(self.now), "photos": photos[:4]})
        except Exception:  # noqa: BLE001 - an uncached answer is asked again next time
            pass

    def lp_lookup(self, people: list[dict], team: dict | None) -> list[dict]:
        if self._lp is None:
            self._lp = lpphotos.Liquipedia()
        return lpphotos.lookup_choices(people, team, client=self._lp, cache_get=self._cache_get,
                                       cache_put=self._cache_put)

    # ── the team's logo card ────────────────────────────────────────────────
    def logo_lookup(self, team: dict) -> dict | None:
        """The team's logo card for a team story with no Riot photo of its own: pick_photos puts it before anyone
        the post names in passing (George, 18 Dec 2026, #475). None when the pack has no card for the team."""
        code = logos.code_of(team, desk=self.desk)
        got = logos.choice(self.desk, code) if code else None
        if not got:
            return None
        return {**got, "why": f"{logos.team_name(code, self.desk)}'s logo card: no Riot photo of the team itself"}

    def team_logos(self, names: list[str], idx: Any = None, league: str = "", match: Any = "") -> list[str]:
        """Liquipedia logo cards for the named teams George's pack has no card for, made once each and banked
        (desk/lplogos.py): at most lplogos.FETCH_TEAMS new teams for this lane (one tick). `league` is the
        card's VCT league, so a page with the same name in another league's region is never taken for them.
        Then, for the teams Liquipedia has none for, or gave no answer for this tick (paused after a refusal,
        refused, failed: photos11), their vlr.gg logo by the team id the results lane stored (desk/vlrlogos.py):
        at most vlrlogos.FETCH_TEAMS teams a tick. `match` is a result card's vlr.gg match. Each source is asked
        about a team once a tick; what happened goes in logo_note(), a failure of the chain itself in errors()."""
        made: list[str] = []
        if not names:
            return made
        try:
            want = lplogos.missing(self.desk, names, idx)
        except Exception as exc:  # noqa: BLE001 - the pack's cards and the arena still stand
            self._logo_failed("which teams need a logo card", exc)
            return made
        out = {s: why for s, (_, why) in self._lp_out.items()}
        ask = [n for n in want if lplogos.slug(n) not in self._lp_asked]
        pause = lpphotos.refused_pause_left()
        if ask and pause > 0:
            why = f"Liquipedia paused {int(pause // 60) + 1} min after a refusal"
            for n in ask:
                self._lp_out[lplogos.slug(n)] = (n, why)
                out[lplogos.slug(n)] = why
        elif ask:
            ask = ask[:max(0, lplogos.FETCH_TEAMS - self._logo_teams)]   # the rest wait for Liquipedia's next tick
            if ask:
                if self._lp is None:
                    self._lp = lpphotos.Liquipedia()
                self._logo_teams += len(ask)
                self._lp_asked.update({lplogos.slug(n): n for n in ask})
                seen = len(getattr(self._lp, "errors", None) or [])
                try:
                    made += lplogos.ensure(self.desk, ask, client=self._lp, idx=idx, limit=len(ask), league=league)
                    still = set(lplogos.missing(self.desk, ask, idx))
                except Exception as exc:  # noqa: BLE001
                    self._logo_failed("the Liquipedia logo lookup", exc)
                    still = set(ask)
                said = (getattr(self._lp, "errors", None) or [])[seen:]
                why = _lp_why(said)
                for n in ask:
                    if n in still:                          # no row written: Liquipedia gave no answer
                        self._lp_out[lplogos.slug(n)] = (n, why)
                        out[lplogos.slug(n)] = why
        left = vlrlogos.FETCH_TEAMS - self._vlr_teams
        if left > 0:
            try:
                want = [n for n in vlrlogos.missing(self.desk, names, idx, out)
                        if lplogos.slug(n) not in self._vlr_asked][:left]
                if want:
                    if self._vlr is None:
                        self._vlr = vlrlogos.Client()
                    self._vlr_teams += len(want)
                    self._vlr_asked.update({lplogos.slug(n): n for n in want})
                    made += vlrlogos.ensure(self.desk, want, client=self._vlr, idx=idx, match=match, limit=left,
                                            waiting=out)
                    self._vlr_made.update({lplogos.slug(n): n for n in want if lplogos.code_for(self.desk, n)})
            except Exception as exc:  # noqa: BLE001
                self._logo_failed("the vlr.gg logo lookup", exc)
        return made

    def _logo_failed(self, what: str, exc: BaseException) -> None:
        self._logo_errors.append({"source": "logos", "error": f"logo cards, {what}: {type(exc).__name__}: "
                                                              f"{str(exc)[:160]}"})

    def logo_note(self) -> str:
        """The logo chain's lane note for this tick ("" when it asked nobody): which teams Liquipedia gave no answer
        for and why, and what vlr.gg made of them."""
        if not (self._lp_asked or self._lp_out or self._vlr_asked):
            return ""
        parts = []
        answered = [t for s, t in self._lp_asked.items() if s not in self._lp_out]
        if answered:
            parts.append(f"Liquipedia answered for {_names(answered)}")
        if self._lp_out:
            why = next(iter(self._lp_out.values()))[1]
            parts.append(f"{why}, no answer for {_names(t for t, _ in self._lp_out.values())} (asked again once it "
                         f"answers)")
        if self._vlr_asked:
            n = len(self._vlr_made)
            parts.append(f"vlr.gg asked about {_names(self._vlr_asked.values())}: {n} card{'s' if n != 1 else ''}")
        return "Logo cards: " + "; ".join(parts) + "."

    def errors(self) -> list[dict]:
        """Liquipedia and vlr.gg failures not reported yet, and the logo chain's own, as the tick's error rows."""
        out: list[dict] = []
        if self._lp is not None:
            new = self._lp.errors[self._errors_seen:]
            self._errors_seen = len(self._lp.errors)
            out += [{"source": "liquipedia", "error": e} for e in new]
        if self._vlr is not None:
            new = self._vlr.errors[self._vlr_seen:]
            self._vlr_seen = len(self._vlr.errors)
            out += [{"source": "vlr", "error": e} for e in new]
        out += self._logo_errors
        self._logo_errors = []
        return out

    # ── the call ─────────────────────────────────────────────────────────────
    def kwargs(self, fn: Callable[..., Any], doc: dict, copy: dict | None = None,
               item: dict | None = None, *, own: bool = False) -> dict[str, Any]:
        """`own`: the draft's own photos are not avoided (a re-pick may keep a photo that is still the best)."""
        avoid = set(self.visible())
        if own:
            for slot in (doc.get("photos") or {}).values():
                avoid -= frame_ids(slot if isinstance(slot, dict) else None)
        return accepted(fn, {"background": story_names(doc, copy, item), "text": story_text(doc, copy, item),
                             "avoid": avoid, "lp_lookup": self.lp_lookup, "logo_lookup": self.logo_lookup})

    def story_args(self, doc: dict, copy: dict | None, item: dict | None, idx: Any) -> dict[str, Any]:
        """subjects, primary and second for pick_photos: the draft's own, or for a card with no subject of its
        own two teams (news/eventteams.py) and the note saying why."""
        args = {"subjects": doc.get("subjects") or [], "primary": doc.get("photoSubject") or "",
                "second": doc.get("secondSubject") or "", "note": ""}
        has_subject = args["primary"] or any(isinstance(s, dict) and s.get("kind") in ("person", "team")
                                             for s in args["subjects"])
        if has_subject or str(doc.get("lane") or "") == "quotes":
            return args
        try:
            got = eventteams.plan(story_text(doc, copy, item), idx, self.uses, self.now)
        except Exception:  # noqa: BLE001 - the plan is a nicety: the pick goes on without it
            got = None
        return got or args

    def pick(self, api_key: str, doc: dict, copy: dict | None, item: dict | None, *, uses: list[dict],
             idx: Any, own: bool = False) -> tuple[dict, list, list]:
        """news.photos.pick_photos for this draft, with everything the lane knows."""
        args = self.story_args(doc, copy, item, idx)
        self.team_logos(lplogos.card_teams(doc, idx), idx, _card_league(doc, idx),     # before the pick
                        match=(doc.get("result") or {}).get("vlrId") if isinstance(doc.get("result"), dict) else "")
        kwargs = self.kwargs(news_photos.pick_photos, doc, copy, item, own=own)
        if args.get("note"):
            # A team the no-subject plan chose keeps the arena: a wrong team's logo is worse than a neutral arena
            # (18 Dec 2026). The logo card is for the card's own subjects only.
            kwargs.pop("logo_lookup", None)
        pick, spend, errors = news_photos.pick_photos(
            api_key, subjects=args["subjects"], primary=args["primary"], second=args["second"], uses=uses,
            now=self.now, idx=idx, item_key=doc.get("itemKey") or "", **kwargs)
        pick = dict(pick or {})
        if args.get("note"):
            pick["notes"] = [args["note"]] + list(pick.get("notes") or [])
        # Before any arena or event frame (George, 19 Dec 2026: "the arena shots suck we need alternatives"):
        # the person's own banked photo and the official post's own image, then the logo cards, then the event's
        # own art (desk/alternatives.py). Each step that fails leaves the pick as it was.
        try:
            pick = alternatives.before_logos(self.desk, doc, pick, args, item, uses)
        except Exception:  # noqa: BLE001 - the plain pick still stands
            pass
        try:
            pick = logos_for_arenas(self.desk, doc, pick, args, idx)
        except Exception:  # noqa: BLE001
            pass
        try:
            from .photojobs import card_region  # noqa: PLC0415 - photojobs imports this module's neighbours
            pick = alternatives.after_logos(self.desk, doc, pick, alternatives.art_texts(doc, copy, item),
                                            card_region(doc, idx), self.now)
        except Exception:  # noqa: BLE001
            pass
        try:
            pick = prefer_banked(self.desk, pick, self.uses)
        except Exception:  # noqa: BLE001
            pass
        return pick, spend, errors


# ── round 3: logo cards and the bank ──────────────────────────────────────────
def _lp_why(said: list[str]) -> str:
    """Why Liquipedia gave no answer, from its client's new errors ("liquipedia: RuntimeError: HTTP 429")."""
    text = str(said[-1]) if said else ""
    code = re.search(r"HTTP (\d{3})", text)
    if code and code.group(1) in ("403", "429"):
        return f"Liquipedia refused, HTTP {code.group(1)}, paused {int(lpphotos.REFUSED_COOLDOWN_S // 60)} min"
    if text:
        return "Liquipedia failed: " + re.sub(r"^liquipedia:\s*", "", text)[:80]
    return "Liquipedia gave no answer"


def _names(teams: Any, most: int = 3) -> str:
    teams = list(dict.fromkeys(str(t) for t in teams))
    return ", ".join(teams[:most]) + (f" and {len(teams) - most} more" if len(teams) > most else "")


def _card_league(doc: dict, idx: Any) -> str:
    """The card's VCT league for its Liquipedia lookups ("" when its teams and words name none)."""
    from .photojobs import card_region  # noqa: PLC0415 - photojobs imports this module's neighbours
    try:
        return card_region(doc, idx)
    except Exception:  # noqa: BLE001 - a lookup with no league still checks the page's name
        return ""


def logos_for_arenas(desk: Desk, doc: dict, pick: dict, args: dict, idx: Any) -> dict:
    """The team's logo card instead of a generic arena or event frame on a team story, and as image 2 when a
    player has only one good photo (George, 18 Dec 2026). A team without a card in the pack keeps the frame."""
    from .photojobs import _own_image, logo_codes, option_key  # noqa: PLC0415 - photojobs imports this module's neighbours
    out = dict(pick)
    cands = list(out.get("candidates") or [])
    plan = bool(args.get("note"))                       # a no-subject card: the plan's teams keep the arena
    second = args.get("second")
    if second and str(doc.get("lane") or "") == CLIPS_LANE and ":" not in str(second):
        # A clip's second subject is its team (desk/clips.py _subject_names): #472 "rinsat puts up a big round for
        # Kryon Esports" has no roster subjects, and its team's banked card was read as a person's name (photos9).
        second = f"team:{second}"
    for slot_key, who in (("slot1", args.get("primary")), ("slot2", second or args.get("primary"))):
        c = out.get(slot_key)
        if isinstance(c, dict) and str(c.get("card_type") or "") != "stage":
            continue
        other = out.get("slot2" if slot_key == "slot1" else "slot1")
        taken = {option_key(other)}
        headline = slot_key == "slot2" and _own_image(out.get("slot1"))    # never an opponent's logo alone
        for code in logo_codes(doc, "" if plan else who, idx, desk, headline=headline):
            if f"logo:{code}" in taken:
                continue
            got = logos.choice(desk, code)
            if got:
                if isinstance(c, dict):
                    cands.insert(0, c)                      # the frame stays for New photo
                out[slot_key] = {**got, "why": f"{logos.team_name(code, desk)}'s logo card instead of an event "
                                               f"frame"}
                break
    out["candidates"] = cands
    return out


def _used(uses: list[dict] | None) -> tuple[set[str], set[tuple[str, str]]]:
    keys, shoots = set(), set()
    for u in uses or []:
        subject = str(u.get("subject") or "").lower()
        keys.add(str(u.get("photo_key") or ""))
        shoots.add((subject, str(u.get("shoot") or "")))
    return keys, shoots


def prefer_banked(desk: Desk, pick: dict, uses: list[dict] | None = None) -> dict:
    """Banked photos win the pick (photos lane, round 3): a slot's photo that is not banked gives way to the first
    banked candidate of the same subject, kind of crop and tier, which the rules and rotation already allowed and
    which is not the other image's photo or shoot. The card is then stored with its bytes. A one-person crop is
    looked at for a face before it is used (bank.View(check=True)): one that fails is never stored on a card,
    and the slot's own photo then downloads through the face rails like any other."""
    view = bank.View(desk, check=True)
    used_keys, used_shoots = _used(uses)
    out = dict(pick)
    cands = [c for c in out.get("candidates") or [] if isinstance(c, dict)]
    for slot_key in ("slot1", "slot2"):
        c = out.get(slot_key)
        if not isinstance(c, dict) or str(c.get("src") or "flickr") != "flickr" or view.keys(c):
            continue
        other = out.get("slot2" if slot_key == "slot1" else "slot1") or {}
        subject = str(c.get("subject") or "").lower()
        fam = "group" if c.get("card_type") == "group" else "solo"
        for i, x in enumerate(cands):
            if str(x.get("src") or "flickr") != "flickr" or str(x.get("subject") or "").lower() != subject:
                continue
            if ("group" if x.get("card_type") == "group" else "solo") != fam or x.get("tier") != c.get("tier"):
                continue
            pid = str(x.get("flickr_id") or "")
            if pid in used_keys or (subject, str(x.get("shoot") or "")) in used_shoots:
                continue
            if pid == str(other.get("flickr_id") or "") or (x.get("shoot") and x.get("shoot") == other.get("shoot")):
                continue
            if view.keys(x):
                cands[i] = c
                out[slot_key] = {**x, "why": str(x.get("why") or "") + " (banked: ready at once)"}
                break
    out["candidates"] = cands
    return out
