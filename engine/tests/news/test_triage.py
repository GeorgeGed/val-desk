"""triage.py: one haiku call per batch plus the deterministic rules, Claude mocked."""
from __future__ import annotations

import requests

from news import claude, triage
from news.prompts import TRIAGE_SYSTEM
from tests.news.conftest import FakeClaude, FakeResponse

SOURCES = {
    "x:FNATIC": {"key": "x:FNATIC", "kind": "x", "handle": "FNATIC", "tier": "official"},
    "x:RocketBullets": {"key": "x:RocketBullets", "kind": "x", "handle": "RocketBullets", "tier": "trusted_report"},
    "x:ValorINTEL": {"key": "x:ValorINTEL", "kind": "x", "handle": "ValorINTEL", "tier": "signal"},
    "x:vlrstats": {"key": "x:vlrstats", "kind": "x", "handle": "vlrstats", "tier": "stats"},
    "rss:vlr": {"key": "rss:vlr", "kind": "rss", "handle": "VLR.gg", "tier": "trusted_report"},
}
CFG = {"triage_model": "claude-haiku-5-5", "draft_min_score": 55, "cap_usd": 5.0, "spent_today": 0.0}


def item(key, source_key, text, author=None, lane="x", **kw):
    return {"key": key, "lane": lane, "source_key": source_key, "author": author or source_key.split(":")[1],
            "text": text, "posted_at": "2026-09-13T14:00:00.000Z", **kw}


def verdict(key, **kw):
    base = {"key": key, "is_news": True, "reject_reason": "none", "kind": "SIGNING", "certainty": "confirmed",
            "person": "", "team": "", "category": "roster", "score": 80, "reason": "a signing"}
    base.update(kw)
    return base


def test_one_call_per_batch_with_the_cached_news_prompt(monkeypatch, seed_idx):
    items = [item("x:1", "x:FNATIC", "FNATIC sign Boaster"), item("x:2", "x:RocketBullets", "Sources: Boaster to FNATIC")]
    fake = FakeClaude(triage_posts=[{"verdicts": [
        verdict("x:1", person="@Boaster", team="Fnatic"),
        verdict("x:2", person="Boaster", team="FNATIC", score=70),
    ]}])
    monkeypatch.setattr(requests, "post", fake)
    out, spend, errors = triage.triage_items("k", items, idx=seed_idx, cfg=CFG, sources=SOURCES)
    assert len(fake.calls) == 1
    body = fake.calls[0]["body"]
    assert body["model"] == "claude-haiku-5-5" and body["system"][0]["text"] == TRIAGE_SYSTEM
    assert [p["key"] for p in fake.calls[0]["user"]["posts"]] == ["x:1", "x:2"]
    assert fake.calls[0]["user"]["posts"][0]["source"] == "@FNATIC" and fake.calls[0]["user"]["posts"][0]["source_tier"] == "official"
    assert errors == [] and spend == [{"purpose": "triage", "usd": claude.estimate_usd("claude-haiku-5-5", {
        "input_tokens": 1000, "output_tokens": 200, "cache_read_input_tokens": 4000}), "n": 2}]
    official, reported = out
    assert official["certainty"] == "confirmed" and official["category"] == "roster"
    assert [(s["name"], s["flag"]) for s in official["subjects"]] == [("Boaster", "🇬🇧"), ("FNATIC", "🇪🇺")]
    assert reported["certainty"] == "reported", "a trusted desk can never publish as confirmed"


def test_batches_of_fifteen_and_missing_verdicts(monkeypatch, seed_idx):
    items = [item(f"x:{i}", "x:RocketBullets", f"Sources: move number {i}") for i in range(20)]

    def answer(call):
        keys = [p["key"] for p in call["user"]["posts"]]
        return {"verdicts": [verdict(k, certainty="reported") for k in keys if k != "x:3"]}

    fake = FakeClaude(triage_posts=[answer, answer])
    monkeypatch.setattr(requests, "post", fake)
    out, spend, errors = triage.triage_items("k", items, idx=seed_idx, cfg=CFG, sources=SOURCES)
    assert [len(c["user"]["posts"]) for c in fake.calls] == [15, 5]
    assert len(out) == 19 and [s["n"] for s in spend] == [15, 5]
    assert errors == [{"source": "claude", "error": "triage gave no verdict for x:3"}]


def test_deterministic_rules(seed_idx):
    fnc = SOURCES["x:FNATIC"]
    v = triage.finish_verdict(verdict("x:1", kind="RESULT", category="other"), item("x:1", "x:FNATIC", "FNATIC beat G2 2-1"), fnc, seed_idx, 55)
    assert not v["is_news"] and v["kind"] == "RESULT" and v["reject_reason"] == "match_chatter" and v["score"] <= 19
    v = triage.finish_verdict(verdict("x:1", kind="NONE"), item("x:1", "x:FNATIC", "gg"), fnc, seed_idx, 55)
    assert not v["is_news"] and v["reject_reason"] == "vague_no_event" and v["kind"] == "NONE"
    v = triage.finish_verdict(verdict("x:1", kind="GAME_UPDATE", certainty="rumour"), item("x:1", "x:RocketBullets", "a new agent soon?"), SOURCES["x:RocketBullets"], seed_idx, 55)
    assert not v["is_news"] and v["reject_reason"] == "question_or_speculation"
    v = triage.finish_verdict(verdict("x:1", certainty="rumour", person="Boaster"), item("x:1", "x:RocketBullets", "Rumour: Boaster to G2"), SOURCES["x:RocketBullets"], seed_idx, 55)
    assert v["is_news"] and v["rumor"] and v["certainty"] == "reported"
    v = triage.finish_verdict(verdict("x:1"), item("x:1", "x:vlrstats", "Boaster's ACS"), SOURCES["x:vlrstats"], seed_idx, 55)
    assert not v["is_news"]
    # a trusted reporter relaying the official announcement keeps confirmed
    relay = item("x:1", "x:RocketBullets", "OFFICIAL: FNATIC have announced the signing of Boaster")
    assert triage.finish_verdict(verdict("x:1"), relay, SOURCES["x:RocketBullets"], seed_idx, 55)["certainty"] == "confirmed"


def test_a_signal_source_is_a_lead_not_a_source(seed_idx):
    sig = SOURCES["x:ValorINTEL"]
    v = triage.finish_verdict(verdict("x:1", certainty="reported", score=90), item("x:1", "x:ValorINTEL", "Boaster to G2 next year"), sig, seed_idx, 55)
    assert v["is_news"] and v["score"] == 54 and "a lead, not a source" in v["reason"]
    v = triage.finish_verdict(verdict("x:1", certainty="reported", score=90), item("x:1", "x:ValorINTEL", "Boaster to G2 next year, according to @RocketBullets"), sig, seed_idx, 55)
    assert v["score"] == 90
    assert triage.relays_report("Look\n\nQuoting @RocketBullets: FNATIC sign Boaster")
    assert triage.relays_report("https://x.com/RocketBullets/status/123")
    assert not triage.relays_report("just vibes")


def test_categories():
    assert triage.category_for("SIGNING", "drama") == "roster"
    assert triage.category_for("STATEMENT") == "official"
    assert triage.category_for("REPORT") == "drama"
    assert triage.category_for("GAME_UPDATE") == "update"
    assert triage.category_for("STATEMENT", "drama") == "drama"
    assert triage.category_for("RESULT") == "other"


def test_failed_calls_and_the_daily_cap(monkeypatch, seed_idx):
    monkeypatch.setattr(claude, "_sleep", lambda s: None)
    fake = FakeClaude(triage_posts=[FakeResponse(500, {"type": "error", "error": {"type": "api_error", "message": "x"}}),
                                    FakeResponse(500, {"type": "error", "error": {"type": "api_error", "message": "x"}})])
    monkeypatch.setattr(requests, "post", fake)
    out, spend, errors = triage.triage_items("k", [item("x:1", "x:FNATIC", "a")], idx=seed_idx, cfg=CFG, sources=SOURCES)
    assert out == [] and spend == [] and "triage of 1 posts failed: HTTP 500" in errors[0]["error"]
    capped = dict(CFG, spent_today=5.0)
    out, spend, errors = triage.triage_items("k", [item("x:1", "x:FNATIC", "a")], idx=seed_idx, cfg=capped, sources=SOURCES)
    assert out == [] and "daily Claude cap reached" in errors[0]["error"]
