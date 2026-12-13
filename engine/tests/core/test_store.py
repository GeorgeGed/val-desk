"""MemoryStore semantics the core relies on (the Firestore store mirrors them), plus util helpers."""
from __future__ import annotations

from datetime import datetime, timezone

from desk.images import MemoryImages, mime_for_key, quote_key, slot_key, sniff
from desk.ops import Meter, add_spend, spend_rows_today, spent_today
from desk.store import MemoryStore, acquire_lock, release_lock
from desk.util import iso, london_day, parse_iso, same_secret, scrub, slug

from .conftest import JPEG, PNG


def test_documents_are_copies():
    s = MemoryStore()
    doc = {"a": [1]}
    s.set("c", "1", doc)
    doc["a"].append(2)
    got = s.get("c", "1")
    got["a"].append(3)
    assert s.get("c", "1") == {"a": [1]}


def test_create_once_and_merge():
    s = MemoryStore()
    assert s.create("c", "1", {"a": 1}) is True
    assert s.create("c", "1", {"a": 2}) is False
    s.set("c", "1", {"b": 2}, merge=True)
    assert s.get("c", "1") == {"a": 1, "b": 2}
    s.delete("c", "1")
    assert s.get("c", "1") is None and s.get_many("c", ["1", "2"]) == {}


def test_query_filters_order_limit_fields():
    s = MemoryStore()
    for i in range(5):
        s.set("c", str(i), {"n": i, "tag": "even" if i % 2 == 0 else "odd", "big": "x" * 10})
    assert [r["n"] for r in s.query("c", [("tag", "==", "even")], order_by="n", desc=True)] == [4, 2, 0]
    assert [r["_id"] for r in s.query("c", [("n", ">=", 3)])] == ["3", "4"]
    assert [r["n"] for r in s.query("c", [("n", "in", [1, 3, 9])])] == [1, 3]
    assert s.query("c", order_by="n", limit=2, fields=["n"]) == [{"n": 0, "_id": "0"}, {"n": 1, "_id": "1"}]


def test_counters_and_mutate():
    s = MemoryStore()
    assert [s.next_id("draft") for _ in range(3)] == [1, 2, 3]
    assert s.next_id("story") == 1
    s.incr("counters", "feed", "n")
    s.incr("counters", "feed", "n")
    assert s.get("counters", "feed")["n"] == 2
    assert s.mutate("c", "x", lambda cur: None) is None
    assert s.mutate("c", "x", lambda cur: {"v": 1}) == {"v": 1}


def test_lock_expires_and_only_the_owner_releases():
    s = MemoryStore()
    assert acquire_lock(s, "tick", "a", 540, 1000.0)
    assert not acquire_lock(s, "tick", "b", 540, 1100.0)
    release_lock(s, "tick", "b")
    assert not acquire_lock(s, "tick", "b", 540, 1200.0)
    assert acquire_lock(s, "tick", "b", 540, 1541.0)
    release_lock(s, "tick", "b")
    assert acquire_lock(s, "tick", "c", 540, 1542.0)


def test_spend_is_per_london_day(desk):
    t = datetime(2026, 7, 1, 23, 30, tzinfo=timezone.utc)       # 00:30 BST on 2 July
    assert london_day(t) == "2026-07-02"
    assert london_day(datetime(2026, 12, 13, 23, 30, tzinfo=timezone.utc)) == "2026-12-13"
    add_spend(desk, [{"purpose": "triage", "usd": 0.5, "n": 1}, {"purpose": "draft", "usd": 1.0, "n": 1}], t)
    add_spend(desk, [{"purpose": "triage", "usd": 0.25, "n": 2}, {"purpose": "bad", "usd": "x", "n": 1}], t)
    assert spent_today(desk, t) == 1.75
    assert spend_rows_today(desk, t) == [{"purpose": "draft", "usd": 1.0, "n": 1}, {"purpose": "triage", "usd": 0.75, "n": 3}]
    m = Meter(desk, 2.0, t)
    m.add([{"purpose": "draft", "usd": 0.3, "n": 1}])
    assert m.over() and spent_today(desk, t) == 1.75
    m.flush()
    assert spent_today(desk, t) == 2.05


def test_util_helpers():
    assert iso(datetime(2026, 12, 13, 10, 0, 0, 123456, tzinfo=timezone.utc)) == "2026-12-13T10:00:00.123Z"
    assert parse_iso("2026-12-13T10:00:00Z") == datetime(2026, 12, 13, 10, tzinfo=timezone.utc)
    assert parse_iso("nope") is None and parse_iso(None) is None
    assert same_secret("abc", "abc") and not same_secret("abc", "abd") and not same_secret("", "") \
        and not same_secret("x", "")
    assert scrub("failed with key sk-123456789 and api_key=zzz", ["sk-123456789"]) == "failed with key *** and api_key=***"
    assert slug("aspas") == "aspas" and slug("Aspas!").startswith("aspas-")


def test_images_and_keys():
    assert sniff(JPEG) == "image/jpeg" and sniff(PNG) == "image/png" and sniff(b"hello world!") is None
    assert slot_key(12, 1, 3, "full") == "img/12/1-3-full.jpg"
    assert slot_key(12, 2, 3, "thumb", "image/png") == "img/12/2-3-thumb.png"
    assert quote_key("abc123", 1) == "q/abc123/1.jpg" and mime_for_key("q/a/1.png") == "image/png"
    im = MemoryImages()
    im.put("a", JPEG, "image/jpeg")
    assert im.get("a") == (JPEG, "image/jpeg") and im.exists("a") and not im.exists("b")
    assert im.copy("a", "b") and im.get("b") == (JPEG, "image/jpeg") and not im.copy("zz", "c")
