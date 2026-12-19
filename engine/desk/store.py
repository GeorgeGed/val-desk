"""The desk's data: a small document-store interface, Firestore in production, memory in tests.

Every query here needs only Firestore's automatic single-field indexes: one equality or
range filter, or an order on that same field. Anything finer is sorted in Python.

Collections
    items       one per RawItem key (x:<id>, rss:<sha1>, manual:<n>, quote:<card id>)
    stories     one per draft (eventKey for dedupe; live=False for duplicates)
    drafts      one per board draft, keyed by its integer id
    settings    "desk": every setting the board and the desk read
    sources     "state": per-source on/off and stats, one document
    photo_uses  new uses (the bundled seed holds the older ones)
    spend       one per London day: {usd, by: {purpose: {usd, n}}}
    ticks       one per tick minute
    errors      one per error row
    lanes       "all": {rows: {lane: {lane, at, note}}}
    cursors     "x", "rss": the news lanes' opaque cursors; "roster": the confirmed Liquipedia moves laid over
                roster_people.json (news/rostermoves.py, desk/context.py Desk.people)
    counters    "draft", "story", "manual", "feed": {n}
    queue       board work the tick does (compose, redraw, alts, newphoto)
    locks       "tick": {owner, until}
    lib         player photo searches for the image picker, one per name
    cache       short-lived answers (day plan, perf)
"""
from __future__ import annotations

import copy
import threading
import time
from typing import Any, Callable, Iterable, Protocol

ITEMS = "items"
STORIES = "stories"
DRAFTS = "drafts"
SETTINGS = "settings"
SOURCES = "sources"
PHOTO_USES = "photo_uses"
SPEND = "spend"
TICKS = "ticks"
ERRORS = "errors"
LANES = "lanes"
CURSORS = "cursors"
COUNTERS = "counters"
QUEUE = "queue"
LOCKS = "locks"
LIB = "lib"
CACHE = "cache"

Where = Iterable[tuple[str, str, Any]]
Mutator = Callable[[dict | None], dict | None]


class Store(Protocol):
    def get(self, coll: str, doc_id: str) -> dict | None: ...
    def get_many(self, coll: str, ids: Iterable[str]) -> dict[str, dict]: ...
    def set(self, coll: str, doc_id: str, data: dict, merge: bool = False) -> None: ...
    def create(self, coll: str, doc_id: str, data: dict) -> bool: ...
    def delete(self, coll: str, doc_id: str) -> None: ...
    def query(self, coll: str, where: Where = (), order_by: str | None = None, desc: bool = False,
              limit: int | None = None, fields: Iterable[str] | None = None) -> list[dict]: ...
    def mutate(self, coll: str, doc_id: str, fn: Mutator) -> dict | None: ...
    def next_id(self, name: str) -> int: ...
    def incr(self, coll: str, doc_id: str, field: str, by: int = 1) -> None: ...


# ── locks and counters, written once over the interface ───────────────────────
def acquire_lock(store: Store, name: str, owner: str, ttl_s: float, now_ts: float | None = None) -> bool:
    """Take the lock unless someone else holds an unexpired one. Runs in a transaction."""
    now_ts = time.time() if now_ts is None else now_ts

    def fn(cur: dict | None) -> dict | None:
        if cur and cur.get("owner") and cur.get("owner") != owner and float(cur.get("until") or 0) > now_ts:
            return None
        return {"owner": owner, "until": now_ts + ttl_s, "since": now_ts}

    held = store.mutate(LOCKS, name, fn) or {}
    return held.get("owner") == owner


def release_lock(store: Store, name: str, owner: str) -> None:
    def fn(cur: dict | None) -> dict | None:
        if not cur or cur.get("owner") != owner:
            return None
        return {"owner": "", "until": 0, "since": cur.get("since", 0)}

    store.mutate(LOCKS, name, fn)


def counter(store: Store, name: str) -> int:
    return int((store.get(COUNTERS, name) or {}).get("n") or 0)


# ── memory ────────────────────────────────────────────────────────────────────
def _field(doc: dict, path: str) -> Any:
    cur: Any = doc
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return _MISSING
        cur = cur[part]
    return cur


class _Missing:
    pass


_MISSING = _Missing()


def _match(doc: dict, field: str, op: str, value: Any) -> bool:
    got = _field(doc, field)
    if got is _MISSING:
        return False
    try:
        if op == "==":
            return got == value
        if op == "!=":
            return got != value
        if op == "<":
            return got is not None and got < value
        if op == "<=":
            return got is not None and got <= value
        if op == ">":
            return got is not None and got > value
        if op == ">=":
            return got is not None and got >= value
        if op == "in":
            return got in value
        if op == "not-in":
            return got not in value
        if op == "array_contains":
            return isinstance(got, list) and value in got
        if op == "array_contains_any":
            return isinstance(got, list) and any(v in got for v in value)
    except TypeError:
        return False
    raise ValueError(f"unsupported operator {op}")


class MemoryStore:
    """The same interface over dicts, deep-copied in and out like a real database."""

    def __init__(self) -> None:
        self._data: dict[str, dict[str, dict]] = {}
        self._lock = threading.RLock()

    def _coll(self, coll: str) -> dict[str, dict]:
        return self._data.setdefault(coll, {})

    def get(self, coll: str, doc_id: str) -> dict | None:
        with self._lock:
            doc = self._coll(coll).get(str(doc_id))
            return copy.deepcopy(doc) if doc is not None else None

    def get_many(self, coll: str, ids: Iterable[str]) -> dict[str, dict]:
        with self._lock:
            out = {}
            for i in ids:
                doc = self._coll(coll).get(str(i))
                if doc is not None:
                    out[str(i)] = copy.deepcopy(doc)
            return out

    def set(self, coll: str, doc_id: str, data: dict, merge: bool = False) -> None:
        with self._lock:
            docs = self._coll(coll)
            if merge and str(doc_id) in docs:
                docs[str(doc_id)].update(copy.deepcopy(data))
            else:
                docs[str(doc_id)] = copy.deepcopy(data)

    def create(self, coll: str, doc_id: str, data: dict) -> bool:
        with self._lock:
            docs = self._coll(coll)
            if str(doc_id) in docs:
                return False
            docs[str(doc_id)] = copy.deepcopy(data)
            return True

    def delete(self, coll: str, doc_id: str) -> None:
        with self._lock:
            self._coll(coll).pop(str(doc_id), None)

    def query(self, coll: str, where: Where = (), order_by: str | None = None, desc: bool = False,
              limit: int | None = None, fields: Iterable[str] | None = None) -> list[dict]:
        with self._lock:
            rows = []
            for doc_id, doc in self._coll(coll).items():
                if all(_match(doc, f, op, v) for f, op, v in where):
                    row = copy.deepcopy(doc)
                    if fields is not None:
                        keep = set(fields)
                        row = {k: v for k, v in row.items() if k in keep}
                    row["_id"] = doc_id
                    rows.append(row)
            if order_by:
                rows = [r for r in rows if _field(r, order_by) is not _MISSING]
                rows.sort(key=lambda r: (_field(r, order_by) is None, _field(r, order_by)), reverse=desc)
            return rows[:limit] if limit else rows

    def mutate(self, coll: str, doc_id: str, fn: Mutator) -> dict | None:
        with self._lock:
            cur = self.get(coll, doc_id)
            new = fn(copy.deepcopy(cur) if cur is not None else None)
            if new is None:
                return cur
            self.set(coll, doc_id, new)
            return copy.deepcopy(new)

    def next_id(self, name: str) -> int:
        doc = self.mutate(COUNTERS, name, lambda cur: {"n": int((cur or {}).get("n") or 0) + 1})
        return int(doc["n"])

    def incr(self, coll: str, doc_id: str, field: str, by: int = 1) -> None:
        self.mutate(coll, doc_id, lambda cur: {**(cur or {}), field: int((cur or {}).get(field) or 0) + by})


# ── Firestore ─────────────────────────────────────────────────────────────────
class FirestoreStore:
    """google-cloud-firestore, (default) database. The client is created on first use."""

    def __init__(self, project: str | None = None, database: str | None = None) -> None:
        self._project = project
        self._database = database
        self._client = None
        self._lock = threading.Lock()

    @property
    def client(self):
        if self._client is None:
            with self._lock:
                if self._client is None:
                    from google.cloud import firestore
                    self._client = firestore.Client(project=self._project, database=self._database)
        return self._client

    @staticmethod
    def _enc(doc_id: str) -> str:
        """A '/' in an id (an item key from a feed, say) would make a subcollection path."""
        return str(doc_id).replace("/", "%2F")

    @staticmethod
    def _dec(doc_id: str) -> str:
        return str(doc_id).replace("%2F", "/")

    def _ref(self, coll: str, doc_id: str):
        return self.client.collection(coll).document(self._enc(doc_id))

    def get(self, coll: str, doc_id: str) -> dict | None:
        snap = self._ref(coll, doc_id).get()
        return snap.to_dict() if snap.exists else None

    def get_many(self, coll: str, ids: Iterable[str]) -> dict[str, dict]:
        refs = [self._ref(coll, i) for i in dict.fromkeys(str(i) for i in ids)]
        out: dict[str, dict] = {}
        for start in range(0, len(refs), 100):
            for snap in self.client.get_all(refs[start:start + 100]):
                if snap.exists:
                    out[self._dec(snap.id)] = snap.to_dict() or {}
        return out

    def set(self, coll: str, doc_id: str, data: dict, merge: bool = False) -> None:
        self._ref(coll, doc_id).set(data, merge=merge)

    def create(self, coll: str, doc_id: str, data: dict) -> bool:
        from google.api_core.exceptions import AlreadyExists, Conflict
        try:
            self._ref(coll, doc_id).create(data)
            return True
        except (AlreadyExists, Conflict):
            return False

    def delete(self, coll: str, doc_id: str) -> None:
        self._ref(coll, doc_id).delete()

    def query(self, coll: str, where: Where = (), order_by: str | None = None, desc: bool = False,
              limit: int | None = None, fields: Iterable[str] | None = None) -> list[dict]:
        where = list(where)
        # Firestore caps an "in" list at 30 values; ask in chunks of 10 and merge.
        for i, (f, op, v) in enumerate(where):
            if op in ("in", "array_contains_any") and len(v) > 10:
                seen: dict[str, dict] = {}
                values = list(v)
                for start in range(0, len(values), 10):
                    part = where[:i] + [(f, op, values[start:start + 10])] + where[i + 1:]
                    for row in self.query(coll, part, order_by, desc, None, fields):
                        seen[row["_id"]] = row
                rows = list(seen.values())
                if order_by:
                    rows.sort(key=lambda r: (_field(r, order_by) is None, _field(r, order_by)), reverse=desc)
                return rows[:limit] if limit else rows
            if op in ("in", "array_contains_any") and not v:
                return []
        from google.cloud.firestore_v1.base_query import FieldFilter
        q = self.client.collection(coll)
        for f, op, v in where:
            q = q.where(filter=FieldFilter(f, op, v))
        if order_by:
            q = q.order_by(order_by, direction="DESCENDING" if desc else "ASCENDING")
        if limit:
            q = q.limit(limit)
        if fields is not None:
            q = q.select(list(fields))
        out = []
        for snap in q.stream():
            row = snap.to_dict() or {}
            row["_id"] = self._dec(snap.id)
            out.append(row)
        return out

    def mutate(self, coll: str, doc_id: str, fn: Mutator) -> dict | None:
        from google.cloud import firestore
        ref = self._ref(coll, doc_id)

        @firestore.transactional
        def run(tx):
            snap = ref.get(transaction=tx)
            cur = snap.to_dict() if snap.exists else None
            new = fn(copy.deepcopy(cur) if cur is not None else None)
            if new is None:
                return cur
            tx.set(ref, new)
            return new

        return run(self.client.transaction())

    def next_id(self, name: str) -> int:
        doc = self.mutate(COUNTERS, name, lambda cur: {"n": int((cur or {}).get("n") or 0) + 1})
        return int(doc["n"])

    def incr(self, coll: str, doc_id: str, field: str, by: int = 1) -> None:
        from google.cloud import firestore
        self._ref(coll, doc_id).set({field: firestore.Increment(by)}, merge=True)
