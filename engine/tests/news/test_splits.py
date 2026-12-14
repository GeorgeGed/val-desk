"""news/splits.py and the triage side of "make them into different tweets" (round 2)."""
from __future__ import annotations

import json

import requests

from news import samestory, splits, triage
from tests.news.conftest import FakeClaude
from tests.news.test_triage import item, verdict

SRC = {"key": "x:RRQ", "kind": "x", "handle": "teamrrqofficial", "tier": "official"}
THREE = "RRQ welcome autumn 🇦🇺, xavi8k 🇵🇭 and Faded 🇺🇸 to the Kingdom for 2027!"


def other(**kw):
    base = {"kind": "SIGNING", "person": None, "team": "RRQ", "region": None, "action": "joins RRQ", "new": True}
    base.update(kw)
    return base


def test_each_new_move_in_a_list_becomes_its_own_story(seed_idx):
    raw = verdict("x:1", person="autumn", team="RRQ", score=85,
                  other_stories=[other(person="xavi8k"), other(person="Faded", kind="COACH_CHANGE")])
    v = triage.finish_verdict(raw, item("x:1", "x:RRQ", THREE), SRC, seed_idx, 40)
    assert [(o["kind"], o["person"], o["team"]) for o in v["others"]] == [
        ("SIGNING", "xavi8k", "RRQ"), ("COACH_CHANGE", "Faded", "RRQ")]
    xavi = v["others"][0]["subjects"]
    assert [(s["kind"], s["name"], s["flag"]) for s in xavi] == [("person", "xavi8k", "🇵🇭"),
                                                                ("team", "Rex Regum Qeon", "🇮🇩")]


def test_what_is_not_a_story_of_its_own(seed_idx):
    text = "All 4 RRQ 🇮🇩 changes:\n\n⬆️ autumn 🇦🇺 (from GE)\n⬆️ xavi8k 🇵🇭 (from GE)\n⬆️ pho 🇺🇸 (from EG)"
    raw = verdict("x:1", kind="COACH_CHANGE", person="pho", team="RRQ", score=70, other_stories=[
        other(person="autumn", new=False),                  # an earlier change listed as context
        other(person="pho"),                                # the main story again
        other(person="Chronicle"),                          # not in the post
        other(person="xavi8k", kind="RESULT"),              # not a news kind
        other(person=None, team=None, region="emea"),       # a region the post does not name
        other(person="xavi8k"), other(person="xavi8k", kind="DEPARTURE"),   # the same person twice
    ])
    v = triage.finish_verdict(raw, item("x:1", "x:RocketBullets", text), SRC, seed_idx, 40)
    assert [o["person"] for o in v["others"]] == ["xavi8k"]
    # Not news: no other stories at all.
    v = triage.finish_verdict(dict(raw, is_news=False, reject_reason="other"), item("x:1", "x:R", text), SRC,
                              seed_idx, 40)
    assert v["others"] == []


def test_one_story_per_region_and_at_most_six_cards(seed_idx):
    text = ("The opening matches for every VCT Kickoff are set.\nAmericas: LOUD vs 100T\nEMEA: FNATIC vs NAVI\n"
            "Pacific: Gen.G vs DRX\nChina: EDG vs BLG")
    raw = verdict("x:1", kind="REPORT", person=None, team=None, region="americas", category="official", score=80,
                  other_stories=[other(kind="REPORT", team=None, region=r, action=f"{r} opening matches set")
                                 for r in ("emea", "pacific", "china", "americas")])
    v = triage.finish_verdict(raw, item("x:1", "x:ValorantEsports", text), SRC, seed_idx, 40)
    assert v["region"] == "americas"
    assert [o["region"] for o in v["others"]] == ["emea", "pacific", "china"]
    many = [other(person=p) for p in ("a1", "a2", "a3", "a4", "a5", "a6", "a7")]
    names = "RRQ sign " + ", ".join(o["person"] for o in many)
    v = triage.finish_verdict(verdict("x:2", person="a0", team="RRQ", other_stories=many),
                              item("x:2", "x:RRQ", names + " and a0"), SRC, seed_idx, 40)
    assert len(v["others"]) == splits.MAX_SPLIT == 5


def test_child_items_and_verdicts():
    parent = {"key": "x:9", "lane": "x", "text": THREE, "author": "teamrrqofficial"}
    v = {"key": "x:9", "kind": "SIGNING", "certainty": "confirmed", "score": 85, "category": "roster",
         "subjects": [{"kind": "person", "name": "autumn"}], "others": [{"kind": "x"}]}
    o = {"kind": "COACH_CHANGE", "person": "Faded", "team": "RRQ", "region": None, "action": "head coach",
         "subjects": [{"kind": "person", "name": "Faded"}]}
    child = splits.child_item(parent, o, 2)
    assert child["key"] == "x:9#2" and child["parent"] == "x:9" and child["text"] == THREE
    assert child["focus"] == {"kind": "COACH_CHANGE", "person": "Faded", "team": "RRQ", "action": "head coach"}
    cv = splits.child_verdict(v, o, child["key"])
    assert (cv["key"], cv["kind"], cv["certainty"], cv["score"]) == ("x:9#2", "COACH_CHANGE", "confirmed", 85)
    assert cv["subjects"] == [{"kind": "person", "name": "Faded"}] and "others" not in cv
    assert splits.focus_id(child) == "p:faded" and splits.focus_id(parent) == ""
    assert splits.parent_key("x:9#2") == "x:9"


def test_the_same_story_check_asks_haiku_once_and_trusts_only_a_listed_card(monkeypatch):
    fake = FakeClaude(same_story=[{"match": 181, "reason": "both are Xipto going to Kickoff"},
                                  {"match": 999, "reason": "made up"}])
    monkeypatch.setattr(requests, "post", fake)
    post = {"key": "x:182", "lane": "x", "author": "valo2asia", "posted_at": "2026-12-13T10:16:00Z",
            "text": "Xipto Esports qualified for VCT Pacific Kickoff 2027 by winning the SEA Qualifier"}
    cards = [{"id": 181, "title": "Xipto Esports back in VCT Pacific", "at": "2026-12-13T10:20:00Z",
              "text": "Xipto Esports 🇹🇭 are reportedly back in VCT Pacific."}]
    cfg = {"triage_model": "claude-haiku-5-5", "cap_usd": 5.0, "spent_today": 0.0}
    v = {"kind": "REPORT", "certainty": "reported", "subjects": [{"kind": "team", "name": "Xipto Esports"}]}
    match, why, spend, errors = samestory.same_story("k", post, verdict=v, cards=cards, cfg=cfg)
    assert (match, errors) == (181, []) and why.startswith("both are Xipto")
    assert spend[0]["purpose"] == "same" and spend[0]["usd"] > 0
    sent = fake.calls[0]["user"]
    assert sent["cards"] == [{"id": 181, "title": "Xipto Esports back in VCT Pacific",
                              "text": "Xipto Esports 🇹🇭 are reportedly back in VCT Pacific.", "at": "2026-12-13T10:20:00Z"}]
    assert sent["post"]["source"] == "@valo2asia" and sent["post"]["triage"]["subjects"] == ["Xipto Esports"]
    assert fake.calls[0]["body"]["model"] == "claude-haiku-5-5"
    assert samestory.same_story("k", post, verdict=v, cards=cards, cfg=cfg)[0] is None     # 999 is not a card
    # No candidate, no call; over the cap, no call.
    assert samestory.same_story("k", post, verdict=v, cards=[], cfg=cfg) == (None, "", [], [])
    capped = samestory.same_story("k", post, verdict=v, cards=cards, cfg=dict(cfg, spent_today=5.0))
    assert capped[0] is None and "cap" in capped[3][0]["error"] and len(fake.calls) == 2
    # A split post: the focus goes with it.
    focused = dict(post, focus={"kind": "SIGNING", "person": "xavi8k", "team": "RRQ"})
    assert samestory.post_payload(focused, v)["focus"] == {"kind": "SIGNING", "person": "xavi8k", "team": "RRQ"}
    assert json.dumps(samestory.TOOL["input_schema"])
