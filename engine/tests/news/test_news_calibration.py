"""News lane calibration (docs/lanes/news.md), from real posts of 11-13 Dec 2026 that beta 1 or the n8n desk
dropped although they were news, plus junk that must stay out."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from news import prefilter, triage
from news.prompts import DRAFT_SYSTEM, TRIAGE_SYSTEM
from tests.news.conftest import fixture
from tests.news.test_triage import item, verdict

NOW = datetime(2026, 12, 13, 23, 30, tzinfo=timezone.utc)
ITEMS = fixture("news_calibration_items.json")


def _src(row: dict) -> dict:
    return {"key": f"x:{row['author']}", "kind": "x", "handle": row["author"], "tier": row["tier"],
            "speaker": row["speaker"], "speaker_team": row["speaker_team"], "on": True}


@pytest.mark.parametrize("row", ITEMS, ids=[r["text"][:40] for r in ITEMS])
def test_prefilter_on_real_posts(row):
    it = {"key": row["key"], "lane": "x", "author": row["author"], "text": row["text"], "posted_at": NOW.isoformat()}
    keep, reason = prefilter.prefilter(it, now=NOW, blocked=[], source=_src(row))
    assert (keep, reason) == (row["keep"], row["reason"])


def test_stale_cutoff_is_24_hours():
    src = {"key": "rss:vlr", "kind": "rss", "handle": "VLR.gg", "tier": "trusted_report"}
    base = {"key": "rss:1", "lane": "rss", "author": "VLR.gg", "title": "Rex Regum Qeon picks up Autumn",
            "text": "Rex Regum Qeon picks up Autumn\nThe Australian joins the Indonesian side."}
    fresh = prefilter.prefilter({**base, "posted_at": "2026-12-12T23:45:00Z"}, now=NOW, blocked=[], source=src)
    stale = prefilter.prefilter({**base, "posted_at": "2026-12-12T23:15:00Z"}, now=NOW, blocked=[], source=src)
    assert fresh == (True, "") and stale[0] is False and stale[1].startswith("stale: 24")


QUALIFIED = [
    ("x:vctpacific", "And they made it look easy 🙂‍↕️\n\n@XiptoEsports are officially headed to #VCTPacific Kickoff!"),
    ("x:Sheep_VALORANT", "Xipto Esports 🇹🇭 are heading to VCT Pacific Kickoff after taking down Sharper 🇹🇭 3-0 in the "
                         "SEA Qualifier Final!"),
    ("x:VALO2ASIA", "🇹🇭 XIPTO ESPORTS QUALIFY FOR VCT PACIFIC KICKOFF 2027!"),
    ("x:RocketBullets", "LEVIATÁN 🇦🇷 won the title at the Radiant Invitational"),
    ("x:Sacy", "T1 🇰🇷 can no longer qualify for Champions"),
]


@pytest.mark.parametrize("source_key,text", QUALIFIED)
def test_a_qualification_result_is_a_report_not_chatter(source_key, text, seed_idx):
    src = {"key": source_key, "kind": "x", "handle": source_key[2:], "tier": "trusted_report"}
    v = triage.finish_verdict(verdict("x:1", kind="RESULT", category="other", score=65, team="Xipto Esports"),
                              item("x:1", source_key, text), src, seed_idx, 55)
    assert v["is_news"] and v["kind"] == "REPORT" and v["score"] == 65


def test_a_plain_score_stays_with_the_results_lane(seed_idx):
    src = {"key": "x:erafps", "kind": "x", "handle": "erafps", "tier": "trusted_report"}
    for text in ("G2 Esports 🇺🇸 takes map 2 from Sentinels 🇺🇸\n\n1-1.",
                 "G2 🇺🇸 DEFEAT SENTINELS 🇺🇸\n\n❌10-13 Bind\n✅13-7 Summit\n✅13-3 Lotus",
                 # 13 Dec replay: Red Bull Home Ground semifinals came back as news cards
                 "FNATIC 🇬🇧 DEFEAT LOUD 🇧🇷\n✅13-8 Lotus\n✅14-12 Sunset\nTHEY ARE GOING TO GRAND FINALS OF RED BULL HOME GROUND",
                 "LOUD have been knocked out of Red Bull Home Ground after a 2-0 loss to FNATIC",
                 "G2 Esports advance to the Grand Final after beating Sentinels 2-1"):
        v = triage.finish_verdict(verdict("x:1", kind="RESULT", category="other"), item("x:1", "x:erafps", text), src,
                                  seed_idx, 55)
        assert not v["is_news"] and v["reject_reason"] == "match_chatter"


def test_the_prompts_carry_the_calibration():
    for needle in ("Qualifying and going out", "Tournament and league announcements", "Statements:", "LFT c0m",
                   "Still not news on this desk",
                   # round 2 (14 Dec): "as much news as possible"
                   "Challengers, Ascension and Game Changers", "Game news:", "Drama:", "Records, milestones and awards",
                   "Organisation business", "Never news:", "other_stories", "All 4 RRQ changes"):
        assert needle in TRIAGE_SYSTEM
    assert "must not reject them" in DRAFT_SYSTEM and "is a RESULT" in DRAFT_SYSTEM
    assert "Red Bull Home Ground and other off-season events included" in TRIAGE_SYSTEM


# ── xall lane (14 Dec 2026): what news pages like RocketBullets post ─────────────────────────────────────────────────
# A 7-day replay of the news pages' posts (7-13 Dec) through the round 2 triage dropped these as match_chatter.
NOTABLE = [
    "SENTINELS SECURE 1ST SEED AT RED BULL\n\n✅2-0 LOUD 🇧🇷\n❌0-2 ZETA 🇯🇵\n✅2-0 100T 🇺🇸\n✅2-0 SRB 🇺🇸\n\n"
    "They will receive a BYE in Playoffs alongside FNATIC 🇬🇧",
    "Final Group Standings of Red Bull Home Ground\n\nDid any team surprise you?",
    "T1 🇰🇷 AND TENZ 🇨🇦 HAVE WON A GAME",
    "🇧🇷 LOUD have secured the second seed in Group Sage at Red Bull Home Ground 2026, finishing 3-1",
    "Depois de mais de DOIS ANOS, a LOUD enfim volta a vencer a 100 Thieves pela primeira vez desde 2024!",
    "🧑🏻‍🦲❌ Sacy estreia com DERROTA como novo TREINADOR da T1",
]


@pytest.mark.parametrize("text", NOTABLE, ids=[t[:30] for t in NOTABLE])
def test_standings_seeding_and_firsts_called_a_result_are_reports(text, seed_idx):
    src = {"key": "x:RocketBullets", "kind": "x", "handle": "RocketBullets", "tier": "trusted_report"}
    raw = verdict("x:1", kind="RESULT", category="other", score=55, team="Sentinels")
    v = triage.finish_verdict(raw, item("x:1", "x:RocketBullets", text), src, seed_idx, 40)
    assert v["is_news"] and v["kind"] == "REPORT" and v["score"] == 55
    off = triage.finish_verdict(raw, item("x:1", "x:RocketBullets", text), src, seed_idx, 40, aggregator_news=False)
    assert not off["is_news"] and off["reject_reason"] == "match_chatter"


def test_the_news_page_rules_are_in_the_triage_prompt_only_when_on():
    from news.prompts import AGGREGATOR_RULES, TRIAGE_SYSTEM_NARROW, triage_system
    for needle in ("Relayed quotes:", "person = the person quoted (never the news page)", "Standings and seeding:",
                   "SENTINELS SECURE 1ST SEED AT RED BULL", "Firsts and streaks:", "T1 AND TENZ HAVE WON A GAME",
                   "We sat down with T1, full interview below",
                   "does not present as one of these is still match_chatter"):
        assert needle in AGGREGATOR_RULES and needle in TRIAGE_SYSTEM and needle not in TRIAGE_SYSTEM_NARROW
    assert triage_system(True) == TRIAGE_SYSTEM and triage_system(False) == TRIAGE_SYSTEM_NARROW
    assert TRIAGE_SYSTEM.startswith(TRIAGE_SYSTEM_NARROW.rstrip())         # the round 2 rules come first, unchanged
    assert "Red Bull Home Ground and other off-season events included" in TRIAGE_SYSTEM_NARROW
    # the drafting call must not reject what triage now passes, nor call it a RESULT
    assert "Posts from news pages count too" in DRAFT_SYSTEM and "These are never RESULT" in DRAFT_SYSTEM


def test_triage_sends_the_prompt_the_setting_asks_for(monkeypatch, seed_idx):
    import requests
    from news.prompts import TRIAGE_SYSTEM_NARROW
    from tests.news.conftest import FakeClaude
    from tests.news.test_triage import CFG, SOURCES
    for on, want in ((True, TRIAGE_SYSTEM), (False, TRIAGE_SYSTEM_NARROW)):
        fake = FakeClaude(triage_posts=[{"verdicts": [verdict("x:1", kind="RESULT", category="other", score=55)]}])
        monkeypatch.setattr(requests, "post", fake)
        out, _, _ = triage.triage_items("k", [item("x:1", "x:RocketBullets", "T1 🇰🇷 AND TENZ 🇨🇦 HAVE WON A GAME")],
                                        idx=seed_idx, cfg={**CFG, "aggregator_news": on}, sources=SOURCES)
        assert fake.calls[0]["body"]["system"][0]["text"] == want
        assert out[0]["is_news"] is on


def test_a_knock_out_inside_an_off_season_event_stays_chatter_with_the_news_page_rules(seed_idx):
    src = {"key": "x:RocketBullets", "kind": "x", "handle": "RocketBullets", "tier": "trusted_report"}
    for text in ("T1 🇰🇷 can no longer qualify for Playoffs of Red Bull Home Ground\n\n❌1-2 G2\n❌0-2 NV\n❌0-2 FNC",
                 "SENTINELS 🇺🇸 DEFEAT LOUD 🇧🇷\n\n✅13-11 Summit\n✅19-17 Corrode\n\nNot even close 😅"):
        v = triage.finish_verdict(verdict("x:1", kind="RESULT", category="other"), item("x:1", "x:RocketBullets", text),
                                  src, seed_idx, 40)
        assert not v["is_news"] and v["reject_reason"] == "match_chatter"
