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
