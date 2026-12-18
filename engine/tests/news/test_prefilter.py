"""prefilter.py: code/prefilter.js cases, plus blocked accounts (NEWS-PORT §3)."""
from __future__ import annotations

import pytest

from datetime import datetime, timezone

from news.prefilter import prefilter

NOW = datetime(2026, 9, 13, 15, 0, tzinfo=timezone.utc)
SRC = {"key": "x:LionEsportsGG", "kind": "x", "handle": "LionEsportsGG", "tier": "trusted_report"}


def pf(body, *, posted="2026-09-13T14:00:00Z", source=SRC, blocked=(), **item):
    it = {"key": "x:1", "lane": "x", "author": "LionEsportsGG", "text": body, "posted_at": posted, **item}
    return prefilter(it, now=NOW, blocked=list(blocked), source=source, max_age_hours=6)


def test_rejects_the_real_lion_esports_advertisement():
    keep, reason = pf("We've just released our VCT Spreadsheet & LFT pages! Keep track of every VCT Roster Move, visit our page below")
    assert not keep and "advertisement" in reason


def test_rejects_recruiting_and_database_ads():
    assert not pf("Never miss a VCT Roster Move again. Our LFT database updates daily at lionesports.com")[0]
    assert not pf("Our 2027 VALORANT roster reveal is coming tomorrow. Who do you think signs?")[0]


def test_rejects_throwbacks_questions_other_games_retweets_and_stale_posts():
    assert pf("Throwback: Boaster on why he stepped down from FNATIC back in 2023")[1] == "throwback or old content"
    assert pf("Is FNATIC about to part ways with Boaster? Thoughts?")[1] == "question without a report"
    assert pf("Vitality win the CS2 Major final 2-1")[1] == "other game"
    assert pf("RT @FNATIC: big news")[1] == "retweet"
    assert pf("FNATIC have parted ways with Boaster.", posted="2026-09-12T00:00:00Z") == (False, "stale: 39h old")


def test_lets_real_roster_reports_through():
    assert pf("[LEAK] FNATIC decided to not continue with Veqaj") == (True, "")
    assert pf("After discussions with Veqaj we have decided to move him to the inactive roster while he takes some time away from competition.") == (True, "")
    assert pf("[SOURCES] Fnatic set to not continue with Head Coach Engh ahead of the 2027 VCT season") == (True, "")


def test_a_retry_is_never_stale_and_game_changers_is_out_again():
    it = {"key": "x:1", "lane": "x", "author": "a", "text": "FNATIC have parted ways with Boaster.", "posted_at": "2026-09-01T00:00:00Z"}
    assert prefilter(it, now=NOW, blocked=[], source=SRC, attempts=1) == (True, "")
    # Round 2 let Game Changers in; George, 14 and 18 Dec: "we dont need game changers". The switch still turns it off.
    assert pf("G2 Gozen sign a new player for VCT Game Changers") == (False, "a Game Changers story: not covered")
    it2 = dict(it, posted_at="2026-09-13T14:00:00Z", text="G2 Gozen sign a new player for Game Changers")
    assert prefilter(it2, now=NOW, blocked=[], source=SRC, exclude_game_changers=False) == (True, "")


def test_blocked_author_and_blocked_quoted_author():
    assert pf("FNATIC have parted ways with Boaster.", blocked=["lionesportsgg"]) == (False, "@LionEsportsGG is a blocked account")
    body = "Big if true\n\nQuoting @FakeLeaks on 2026-09-13 (https://x.com/FakeLeaks/status/1): FNATIC sign Boaster"
    keep, reason = pf(body, blocked=["fakeleaks"])
    assert not keep and "@FakeLeaks, a blocked account" in reason
    keep, reason = pf("Look", blocked=["fakeleaks"], quoted={"author": "FakeLeaks", "text": "x"})
    assert not keep and "blocked account" in reason


def test_player_accounts_keep_only_their_own_news():
    player = {"key": "x:Boaster", "kind": "x", "handle": "Boaster", "tier": "official", "speaker": "Boaster", "speaker_team": "FNATIC"}
    assert pf("gg go next", source=player) == (False, "player account, no roster news")
    assert pf("Thank you FNATIC, my time with the team has come to an end. I am now a free agent", source=player) == (True, "")
    assert pf("the servers at this event are unplayable, constant packet loss on stage", source=player) == (True, "")
    it = {"key": "x:2", "lane": "x", "author": "Boaster", "text": "gg go next", "posted_at": "2026-09-13T14:00:00Z"}
    assert prefilter(it, now=NOW, blocked=[], source=player, preset_event=True) == (True, "")


def test_rss_title_is_read_with_the_body_and_empty_posts_are_skipped():
    it = {"key": "rss:1", "lane": "rss", "author": "VLR.gg", "title": "FNATIC part ways with Boaster",
          "text": "FNATIC part ways with Boaster\nThe IGL leaves after five years.", "posted_at": "2026-09-13T14:00:00Z"}
    assert prefilter(it, now=NOW, blocked=[], source={"tier": "trusted_report"}) == (True, "")
    assert pf("   ") == (False, "empty post")


def test_a_prediction_market_is_not_a_prediction():
    # THESPIKE, 9 Dec 2026: Riot's new code of conduct was dropped as hype until the X lane round (xall).
    assert pf("🚨 Riot Games is taking aim at insider trading in esports, explicitly prohibiting players and staff from "
              "leaking roster moves or confidential team information to help others profit on prediction markets") == (True, "")
    assert pf("🚨 Riot Games is cracking down on betting and prediction markets ahead of 2027.") == (True, "")
    assert pf("PREDICTIONS\n\nLEV 2-0 TE\n\nVIT 2-1 AG") == (False, "hype or promo")


def test_a_title_debut_record_or_streak_line_then_a_question_is_a_report():
    # RocketBullets, erafps and nandoshowww, 7-14 Dec 2026: each states news, then asks its followers something.
    assert pf("aspas 🇧🇷 + Wo0t 🇹🇷 will make their debut at Project Blender\n\nPhase 3 Starts on December 18th\n\n"
              "Will they be good?") == (True, "")
    assert pf("FNATIC 🇪🇺 ARE YOUR RBHG WORLD CHAMPIONS! 🏆\n\nHow do you think this team will do during the regular "
              "season?") == (True, "")
    assert pf("A LOUD não vencia a 100 Thieves em uma partida desde JULHO de 2024\n\nFim da zika?") == (True, "")
    # Nothing asserted, or only in the question itself: still a question. "won't" is not "won".
    assert pf("Did you know this Yoru interaction?\n\nWhen Yoru's TP is destroyed while activating Gatecrash, you "
              "won't TP anywhere.")[1] == "question without a report"
    assert pf("Who will be the champions this year?")[1] == "question without a report"


# xall lane (14 Dec 2026): League of Legends and PUBG Mobile leagues the other-game rule did not know. Triage called
# the first one a VALORANT departure (score 80) and the PMGC post a report.
OTHER_LEAGUES = [
    "🚨 LEVIATÁN deixa o CBLOL, LOS vira equipe parceira e KaBuM! assume vaga de convidada",
    "[OFFICIAL] Disguised 🇺🇸 reveal their roster for the 2027 #LCS season, as announced by the organization",
    "İstanbul'da gerçekleşen PMGC 2026 için yerimizi aldık. Tüm Türk takımlarına tekrardan başarılar dileriz! 🇹🇷",
    "Jelly has formed a new BGMI team called Team OK after leaving Team Apex Gaming.",
]


@pytest.mark.parametrize("text", OTHER_LEAGUES, ids=[t[:24] for t in OTHER_LEAGUES])
def test_other_games_leagues_are_other_games_unless_valorant_is_named(text):
    assert pf(text)[1] == "other game"
    assert pf(text + " O time de VALORANT segue na VCT Americas.")[1] != "other game"
