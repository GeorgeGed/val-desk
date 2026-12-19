"""The desk's runtime: store, images, env, bundled data and the clock, in one object.

app.py builds one Desk from the environment; tests build one over MemoryStore and MemoryImages.
Nothing here talks to Google Cloud until a store or image method is called.
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from news import xapi
from news.xapi import XApiKey

from . import settings as desk_settings
from .images import GcsImages, Images, MemoryImages
from .store import CURSORS, SOURCES, FirestoreStore, MemoryStore, Store
from .util import error_text, iso, scrub, utcnow

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# Env names (DESIGN.md "Env"). Values are never logged or returned.
SECRET_NAMES = ("PATH_TOKEN", "INGEST_TOKEN", "ANTHROPIC_API_KEY", "TWITTERAPI_KEY", "X_BEARER_TOKEN", "FLICKR_KEY",
                "LP_RELAY_KEY", "RELAY_KEY")
PLAIN_NAMES = ("BUCKET", "GOOGLE_CLOUD_PROJECT", "LP_RELAY_URL", "RELAY_URL")
LANE_KEYS = {"ANTHROPIC_API_KEY": "Claude (triage, drafts, redraws, captions)",
             "X_BEARER_TOKEN": "X through the X API (intake, clips, the day plan)",
             "TWITTERAPI_KEY": "X through twitterapi.io (closed 19 Dec 2026)",
             "FLICKR_KEY": "Flickr photo search"}
SOURCES_STATE = "state"
ROSTER_DOC = "roster"           # cursors/roster: {moves, at}, the confirmed Liquipedia moves (news/rostermoves.py)
ROSTER_TTL_S = 300.0            # how stale another instance's copy of the moves may get before it reads them again


def _readable(doc: dict | None) -> list[dict]:
    """cursors/roster's moves that apply can read. Only absorb_moves writes the doc, but a hand edit there must not
    take the roster (and every tick) down with it."""
    return [m for m in (doc or {}).get("moves") or [] if isinstance(m, dict) and m.get("key") and m.get("person")]


class Desk:
    def __init__(self, store: Store, images: Images, env: dict[str, str] | None = None,
                 data_dir: Path | str | None = None, clock: Callable[[], datetime] | None = None) -> None:
        self.store = store
        self.images = images
        source = env if env is not None else os.environ
        self.env = {k: str(source.get(k) or "") for k in SECRET_NAMES + PLAIN_NAMES}
        self.data_dir = Path(data_dir) if data_dir else DATA_DIR
        self._clock = clock or utcnow
        self._data: dict[str, Any] = {}
        self._idx: Any = None
        self._lock = threading.RLock()
        self._moves: list[dict] = []            # cursors/roster as last read; laid over roster_people.json
        self._moves_v = ""                      # rostermoves.version of the moves `people` was built with
        self._moves_read: float | None = None   # monotonic time of the last read
        self._moves_error: str | None = None
        self.feed_cache: dict[Any, Any] = {}
        self.feed_lock = threading.Lock()

    # ── construction ──────────────────────────────────────────────────────
    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Desk":
        env = dict(os.environ if env is None else env)
        project = env.get("GOOGLE_CLOUD_PROJECT") or None
        bucket = env.get("BUCKET") or ""
        images: Images = GcsImages(bucket, project) if bucket else MemoryImages()
        return cls(FirestoreStore(project=project), images, env)

    @classmethod
    def memory(cls, env: dict[str, str] | None = None, clock: Callable[[], datetime] | None = None) -> "Desk":
        return cls(MemoryStore(), MemoryImages(), env or {}, clock=clock)

    # ── clock, keys, hygiene ──────────────────────────────────────────────
    def now(self) -> datetime:
        return self._clock()

    def key(self, name: str) -> str:
        return (self.env.get(name) or "").strip()

    def secrets(self) -> list[str]:
        return [v for k, v in self.env.items() if k in SECRET_NAMES and v]

    def scrub(self, text: Any, limit: int = 400) -> str:
        return scrub(text, self.secrets(), limit)

    def error_text(self, exc: BaseException) -> str:
        return error_text(exc, self.secrets())

    def missing_keys(self) -> dict[str, str]:
        return {k: label for k, label in LANE_KEYS.items() if not self.key(k)}

    def x_key_name(self, settings: dict[str, Any] | None = None) -> str:
        """The env name of the key the X reads use. Settings xProvider: "auto" (the default) takes the X API
        (X_BEARER_TOKEN, George's pay-per-use app; Secret Manager x-api-bearer-token) whenever its token is set, and
        twitterapi.io (TWITTERAPI_KEY) only without it; "xapi" and "twitterapi" choose one."""
        choice = str((settings if settings is not None else self.settings()).get("xProvider") or "auto")
        if choice == "twitterapi" or (choice == "auto" and not self.key("X_BEARER_TOKEN")
                                      and self.key("TWITTERAPI_KEY")):
            return "TWITTERAPI_KEY"
        return "X_BEARER_TOKEN"

    def x_key(self, settings: dict[str, Any] | None = None) -> str:
        """The key news/x.py and desk/clips.py read X with: an XApiKey for the X API (news/xapi.py), carrying
        Settings xDailyCapUsd (the spend guard), the plain key for twitterapi.io, "" when the chosen one is not set."""
        settings = settings if settings is not None else self.settings()
        name = self.x_key_name(settings)
        value = self.key(name)
        if not value:
            return ""
        if name != "X_BEARER_TOKEN":
            return value
        cap = settings.get("xDailyCapUsd")
        return XApiKey(value, cap_usd=float(cap) if isinstance(cap, (int, float)) and not isinstance(cap, bool)
                       else xapi.DAILY_CAP_USD)

    def sync_x_bill(self, force: bool = True) -> dict[str, Any]:
        """Share the day's X bill with every instance (intake phase 9): lay the ids cursors/xbill keeps under this
        process's (news/xapi.py LEDGER) and store the ones it lacks, in one transaction. force=False does nothing
        unless LEDGER has gained ids since the last sync (the tick calls it after every step). Returns the day's
        bill as this process now knows it. Never raises: a failed sync is tried again at the next call."""
        if force or xapi.bill_changed():
            mark = xapi.LEDGER.grew
            try:
                self.store.mutate(CURSORS, xapi.BILL_DOC, xapi.merge_bill)
                xapi.bill_synced(mark)
            except Exception:  # noqa: BLE001 - the next step's sync tries again; the ledger stays in memory
                pass
        return xapi.LEDGER.today()

    # ── bundled data ──────────────────────────────────────────────────────
    def _json(self, name: str) -> Any:
        with self._lock:
            if name not in self._data:
                path = self.data_dir / name
                self._data[name] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
            return self._data[name]

    @property
    def people(self) -> list[dict]:
        """roster_people.json with every confirmed Liquipedia move the transfers lane stored laid over it
        (news/rostermoves.py): a move moves its person in the sweep that reads it, without a new image."""
        with self._lock:
            self._read_moves()
            if "people:moved" not in self._data:
                from news import rostermoves
                rows, changes = rostermoves.apply(self._json("roster_people.json"), self.teams, self._moves)
                self._data["people:moved"], self._data["people:changes"] = rows, changes
            return self._data["people:moved"]

    def roster_changes(self) -> list[dict]:
        """What the stored moves changed in the bundled rows (rostermoves.apply), for notes and checks."""
        with self._lock:
            _ = self.people
            return list(self._data.get("people:changes") or [])

    def _read_moves(self) -> None:
        """Read cursors/roster again once ROSTER_TTL_S has passed; new moves rebuild the people list and the
        roster index. A failed read keeps the moves already in use."""
        t = time.monotonic()
        if self._moves_read is not None and t - self._moves_read < ROSTER_TTL_S:
            return
        self._moves_read = t
        try:
            doc = self.store.get(CURSORS, ROSTER_DOC) or {}
        except Exception as exc:  # noqa: BLE001 - the roster still works from the bundle and the last moves
            self._moves_error = self.error_text(exc)
            return
        self._moves_error = None
        self._use_moves(_readable(doc))

    def _use_moves(self, moves: list[dict]) -> None:
        from news import rostermoves
        v = rostermoves.version(moves)
        if v == self._moves_v:
            return
        self._moves, self._moves_v = moves, v
        for name in ("people:moved", "people:changes", "people:speakers"):
            self._data.pop(name, None)
        self._idx = None

    def absorb_moves(self, page: dict | None) -> list[str]:
        """A transfers sweep's rows (news/lptransfers.py result["roster"]: {moves, window}) into cursors/roster,
        and in use at once. Returns what they change that the stored moves did not: one line per row
        ("Sharks left XLG Esports (2026-12-18)"), held namesakes included."""
        from news import rostermoves
        if not page or not page.get("window"):
            return []
        before: list[dict] = []

        def fn(cur: dict | None) -> dict | None:
            nonlocal before
            before = _readable(cur)
            moves = rostermoves.reconcile(before, page.get("moves") or [], str(page.get("window") or ""))
            if rostermoves.version(moves) == rostermoves.version(before):
                return None                     # nothing new: no write
            return {"moves": moves, "at": iso(self.now())}

        doc = self.store.mutate(CURSORS, ROSTER_DOC, fn) or {}
        with self._lock:
            self._moves_read = time.monotonic()
            self._use_moves(_readable(doc))
            after = self.roster_changes()
        bundle = self._json("roster_people.json")
        old = {c["text"] for c in rostermoves.apply(bundle, self.teams, before)[1]}
        return [c["text"] for c in after if c["text"] not in old]

    @property
    def teams(self) -> list[dict]:
        """roster_teams.json with George's flag calls (news/roster.py TEAM_FLAG_CALLS: G2 🇺🇸, Elevate 🇧🇷)."""
        with self._lock:
            if "teams:calls" not in self._data:
                from news.roster import flag_calls
                self._data["teams:calls"] = flag_calls(self._json("roster_teams.json"))
            return self._data["teams:calls"]

    @property
    def sources(self) -> list[dict]:
        return self._json("sources.json")

    @property
    def seed_uses(self) -> list[dict]:
        return self._json("photo_uses.json")

    @property
    def public_settings(self) -> list[dict]:
        return self._json("settings_public.json")

    def settings(self) -> dict[str, Any]:
        return desk_settings.load(self.store, self.public_settings)

    def roster_index(self) -> tuple[Any, str | None]:
        """(RosterIndex, error). Built by the news port once per process and again whenever the stored
        Liquipedia moves change (people); a bare index when it fails."""
        with self._lock:
            people = self.people                # re-reads cursors/roster when it is due, which can drop _idx
            if self._idx is not None:
                return self._idx, self._moves_error
        from news import roster as news_roster
        try:
            idx = news_roster.build_roster_index(people, self.teams)
        except Exception as exc:  # noqa: BLE001 - a lane error, recorded by the caller
            return {"people": people, "teams": self.teams, "by_person": {}, "by_team": {}}, self.error_text(exc)
        with self._lock:
            if self._data.get("people:moved") is people:
                self._idx = idx
        return idx, self._moves_error

    # ── sources ───────────────────────────────────────────────────────────
    def source_state(self) -> dict[str, Any]:
        return self.store.get(SOURCES, SOURCES_STATE) or {}

    def source_recs(self, state: dict[str, Any] | None = None) -> list[dict]:
        """Bundled sources as SourceRec dicts (news/types.py), with George's on/off applied.
        The seed's own keys (id, lane, enabled, notes) ride along. A person's own account speaks for the team
        the stored Liquipedia moves put them on (moved_speakers)."""
        state = self.source_state() if state is None else state
        toggles = state.get("toggles") or {}
        speakers = self.moved_speakers()
        out = []
        for row in self.sources:
            key = row.get("id") or ""
            on = toggles.get(key, bool(row.get("enabled", True)))
            handle = str(row.get("handle") or "").lower()
            team = speakers[handle] if row.get("speaker") and handle in speakers else row.get("speaker_team")
            out.append({
                **row,
                "key": key,
                "kind": row.get("lane") or key.split(":", 1)[0],
                "handle": row.get("handle") or "",
                "url": row.get("url"),
                "tier": row.get("tier") or "",
                "lang": row.get("lang") or "",
                "priority": row.get("priority") or "normal",
                "on": bool(on),
                "speaker": row.get("speaker"),
                "speaker_team": team,
            })
        return out

    def moved_speakers(self) -> dict[str, str | None]:
        """X handle (lower case) -> team code (None for no team) for every person a stored Liquipedia move changed:
        their own account speaks for the team they are on now, as roster2 moved 77 accounts with their people by
        hand (sources.json speaker_team)."""
        with self._lock:
            people = self.people
            if "people:speakers" not in self._data:
                bundle = {id(r) for r in self._json("roster_people.json")}
                self._data["people:speakers"] = {
                    str(r["twitter"]).lstrip("@").lower(): (r.get("team_code") or None)
                    for r in people if id(r) not in bundle and r.get("twitter")}
            return self._data["people:speakers"]

    def sources_by_key(self, recs: list[dict] | None = None) -> dict[str, dict]:
        return {r["key"]: r for r in (recs if recs is not None else self.source_recs())}

    def source_for_handle(self, handle: str, recs: list[dict] | None = None) -> dict | None:
        h = (handle or "").lstrip("@").lower()
        for r in recs if recs is not None else self.source_recs():
            if r.get("kind") == "x" and (r.get("handle") or "").lower() == h:
                return r
        return None
