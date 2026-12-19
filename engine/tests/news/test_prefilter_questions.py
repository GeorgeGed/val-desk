"""Intake phase 7: a news account's statement that ends by asking its followers something goes on to triage.
The posts are the desk's own, of 15-18 Dec 2026, that the prefilter dropped as "question without a report"."""
from __future__ import annotations

from datetime import datetime, timezone

from news.prefilter import prefilter, statement_then_question

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
NEWS = {"key": "x:THESPIKEGG", "kind": "x", "handle": "THESPIKEGG", "tier": "trusted_report"}
SIGNAL = {"key": "x:VCTCNPosting", "kind": "x", "handle": "VCTCNPosting", "tier": "signal"}
BUFFS = ("🚨 Agent buffs are on the horizon for 2027! \n\nRiot is looking to buff several Initiators, Sentinels and "
         "Controllers, with changes rolling out gradually throughout Act 1.\n\nWhich agent needs a buff the most? 👀 "
         "https://t.co/TvhOTVLBx1")


def pf(text, source=NEWS, **item):
    it = {"key": "x:1", "lane": "x", "author": source["handle"], "text": text, "posted_at": "2026-12-18T10:00:00Z",
          **item}
    return prefilter(it, now=NOW, blocked=[], source=source, max_age_hours=12)


def test_a_news_accounts_statement_then_question_goes_to_triage():
    assert pf(BUFFS) == (True, "")
    assert pf("🐴 RESMİ: Team Liquid, VCT 2027 kadrosunu duyurdu.  \n\nKadro hakkındaki düşünceleriniz neler? "
              "https://t.co/NB4cIYuV9M", {**NEWS, "handle": "Smurfistcom"}) == (True, "")
    assert pf("🚫 Riot Games, 2026 yılında yaklaşık 2.5 milyon VALORANT hesabının banlandığını açıkladı.\n\nBu "
              "hesapların stream sniping, boosting, smurfing ve hile yaptığı açıklandı.\n\nSizce Riot'ın anti-hile "
              "sistemi Vanguard, hileleri tespit etme konusunda iyi iş çıkarıyor mu? https://t.co/o7LGdGaSTC",
              {**NEWS, "handle": "Smurfistcom"}) == (True, "")


def test_a_player_post_an_aggregator_retweeted_counts_as_a_news_accounts():
    player = {"key": "x:artzin", "kind": "x", "handle": "1artzin", "tier": "official", "speaker": "artzin"}
    text = "Leaving LOUD after two years and looking for a new team for the 2027 season. Who needs a duelist?"
    assert pf(text, player, via_account="RocketBullets") == (True, "")


def test_questions_with_nothing_stated_still_stop_here():
    q = "question without a report"
    assert pf("With Masters Valencia 🇪🇸 this year, will we get a Spanish agent? https://t.co/PSyY6vB35P") == (False, q)
    assert pf("Huge news today. What do you think?") == (False, q)               # under STATEMENT_WORDS
    assert pf("Our 2027 VALORANT roster reveal is coming tomorrow. Who do you think signs?") == (False, q)  # a teaser
    assert pf("Is FNATIC about to part ways with Boaster? Thoughts?") == (False, q)
    # a poll that ends by saying what happens to the answers does not end in a question
    assert pf("🇹🇷 VALORANT Türkiye'nin EN'leri | Gün 8\n\nSizce en başarılı oyuncu kim?\n\nEn çok yoruma yazılan "
              "isimler tabloya işlenecek. https://t.co/GZbfAYiYba") == (False, q)


def test_only_news_accounts():
    assert pf(BUFFS, SIGNAL) == (False, "question without a report")


def test_the_shape_itself():
    assert statement_then_question(["Riot is looking to buff several Initiators this act.", "Which agent?👀"])
    assert not statement_then_question(["Riot is looking to buff several Initiators this act."])
    assert not statement_then_question(["Which agent needs a buff the most?", "Riot will buff several agents soon."])
    assert not statement_then_question(["Big news today.", "Who wins?"])          # under STATEMENT_WORDS
    assert not statement_then_question(["@THESPIKEGG @RocketBullets @VCTTracker @vlrdotgg @Liquipedia @riot", "Why?"])
