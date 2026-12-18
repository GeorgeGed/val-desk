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
                   # round 2 (14 Dec): "as much news as possible"; round 3 (18 Dec): Game Changers out again
                   "Challengers and Ascension teams alike", "Game news:", "Drama:", "Records, milestones and awards",
                   "Organisation business", "Never news: Game Changers", "other_stories", "All 4 RRQ changes"):
        assert needle in TRIAGE_SYSTEM
    assert "45 to 70 for Game Changers" not in TRIAGE_SYSTEM and "Game Changers team is" not in DRAFT_SYSTEM
    assert "must not reject them" in DRAFT_SYSTEM and "is a RESULT" in DRAFT_SYSTEM
    assert "Red Bull Home Ground and other off-season events included" in TRIAGE_SYSTEM


# ── xall lane (14 Dec 2026): what news pages like RocketBullets post ─────────────────────────────────────────────────
# A 7-day replay of the news pages' posts (7-13 Dec) through the round 2 triage dropped these as match_chatter.
NOTABLE = [
    "SENTINELS SECURE 1ST SEED AT RED BULL\n\n✅2-0 LOUD 🇧🇷\n❌0-2 ZETA 🇯🇵\n✅2-0 100T 🇺🇸\n✅2-0 SRB 🇺🇸\n\n"
    "They will receive a BYE in Playoffs alongside FNATIC 🇬🇧",
    "🔢 The group stage of Red Bull Home Ground has concluded, with Sentinels and Fnatic finishing at the top of their "
    "respective groups to secure direct spots in the semifinals",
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
                   "does not present as one of these is still match_chatter",
                   "other_stories stays [], never one entry per team in the table",
                   "the table being an image", "a card would have nothing to say"):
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


def test_a_post_that_only_says_the_standings_are_out_stays_chatter(seed_idx):
    """The drafting replay (14 Dec) made "The final group standings for Red Bull Home Ground have reportedly been
    published." out of RocketBullets' post: the table was an image. Called a result, it stays the results lane's."""
    src = {"key": "x:RocketBullets", "kind": "x", "handle": "RocketBullets", "tier": "trusted_report"}
    text = "Final Group Standings of Red Bull Home Ground\n\nDid any team surprise you? https://t.co/XC3jugeNTY"
    v = triage.finish_verdict(verdict("x:1", kind="RESULT", category="other", score=55),
                              item("x:1", "x:RocketBullets", text), src, seed_idx, 40)
    assert not v["is_news"] and v["reject_reason"] == "match_chatter"
    # Triage called it a REPORT about no one even when told it is not news (re-run, 14 Dec): the desk drops it.
    raw = verdict("x:1", kind="REPORT", category="official", score=45, person=None, team=None, region=None)
    v = triage.finish_verdict(raw, item("x:1", "x:RocketBullets", text), src, seed_idx, 40)
    assert not v["is_news"] and v["reject_reason"] == "vague_no_event" and v["score"] <= 19
    off = triage.finish_verdict(raw, item("x:1", "x:RocketBullets", text), src, seed_idx, 40, aggregator_news=False)
    assert off["is_news"] and off["kind"] == "REPORT"
    # Standings in the post's own words, or a table about a named team, are still news.
    for words, team in ((GROUP_STAGE, None), ("LOUD top the table at Red Bull Home Ground", "LOUD"),
                        ("『Red Bull Home Ground』グループステージ最終順位：1位SEN、2位LOUD、3位ZETA", None),
                        ("Final standings\n1. SEN\n2. LOUD\n3. ZETA", None),
                        ("Group A standings: SEN 3-1, LOUD 3-1, ZETA 2-2", None)):
        r = verdict("x:1", kind="REPORT", category="other", score=50, person=None, team=team, region=None)
        assert triage.finish_verdict(r, item("x:1", "x:hotspawnval", words), src, seed_idx, 40)["is_news"]


GROUP_STAGE = ("🔢 The group stage of Red Bull Home Ground has concluded, with Sentinels and Fnatic finishing at the top "
               "of their respective groups to secure direct spots in the semifinals\n\nG2 Esports, ZETA DIVISION, LOUD, "
               "and ENVY also progressed to the playoffs, setting up two quarterfinal matchups to determine the "
               "remaining semifinalists")


def test_a_standings_post_is_one_card_however_many_teams_it_names(seed_idx):
    """Hotspawn's group-stage post made six cards in the drafting replay (one per team through); with the news-page
    rules on it is one card. A person's story and a region's own announcement in the same post still split."""
    from tests.news.test_splits import other
    src = {"key": "x:hotspawnval", "kind": "x", "handle": "hotspawnval", "tier": "trusted_report"}
    teams = [other(kind="REPORT", team=t, action=f"{t} progress to the playoffs")
             for t in ("Fnatic", "G2 Esports", "ZETA DIVISION", "LOUD", "ENVY")]
    raw = verdict("x:1", kind="REPORT", category="other", score=50, team="Sentinels", person=None,
                  other_stories=teams + [other(kind="REPORT", team=None, region="americas", action="Americas draw"),
                                         other(kind="STATEMENT", person="zahkriiven", team=None, action="says")])
    body = GROUP_STAGE + "\n\nAmericas Kickoff draw is out\n\n✍️ @zahkriiven"
    v = triage.finish_verdict(raw, item("x:1", "x:hotspawnval", body), src, seed_idx, 40)
    assert v["is_news"] and v["kind"] == "REPORT"
    assert [(o["kind"], o["team"], o["person"], o["region"]) for o in v["others"]] == [
        ("REPORT", None, None, "americas"), ("STATEMENT", None, "zahkriiven", None)]
    off = triage.finish_verdict(raw, item("x:1", "x:hotspawnval", body), src, seed_idx, 40, aggregator_news=False)
    assert [o["team"] for o in off["others"] if o["kind"] == "REPORT" and o["team"]] == [
        "Fnatic", "G2 Esports", "ZETA DIVISION", "LOUD", "ENVY"]
    # A bracket post (GAME_UPDATE) is one card too: the before replay made one card per team knocked out.
    bracket = verdict("x:3", kind="GAME_UPDATE", category="official", score=55, team="LOUD", person=None,
                      other_stories=[other(kind="REPORT", team=t, action=f"{t} eliminated in the group stage")
                                     for t in ("ENVY", "T1", "YFP", "100 Thieves")])
    text = ("ADVERSÁRIO DEFINIDO: A 🇧🇷 LOUD ENFRENTA A 🇺🇸 ENVY NOS PLAYOFFS DO RBHG\n\n"
            "T1, YFP, Shopify Rebellion Black e 100 Thieves foram eliminadas na fase de grupos")
    assert triage.finish_verdict(bracket, item("x:3", "x:nandoshowww", text), src, seed_idx, 40)["others"] == []
    # A roster post's other teams are untouched: the rule is for a list of teams in a table, bracket or draw.
    move = verdict("x:2", kind="SIGNING", person="kiNgg", team="G2 Esports", score=70,
                   other_stories=[other(kind="REPORT", team="LOUD", action="LOUD reach the playoffs")])
    v = triage.finish_verdict(move, item("x:2", "x:hotspawnval", "G2 Esports sign kiNgg. LOUD reach the playoffs."),
                              src, seed_idx, 40)
    assert [o["team"] for o in v["others"]] == ["LOUD"]
    # A report that is not a table, a bracket or a draw keeps its second team story as a card of its own.
    two = verdict("x:4", kind="REPORT", category="other", score=60, team="G2 Esports", person=None,
                  other_stories=[other(kind="REPORT", team="LOUD", action="LOUD reportedly drop their sponsor")])
    text = "G2 Esports have reportedly been sold to a new owner. LOUD have reportedly dropped their main sponsor."
    v = triage.finish_verdict(two, item("x:4", "x:hotspawnval", text), src, seed_idx, 40)
    assert v["is_news"] and [o["team"] for o in v["others"]] == ["LOUD"]



# ── George, 14 Dec 2026: "only famous lineups" ─────────────────────────────────────────────────────────────────────
def _first(idx, text, team=None, person=None, kind="REPORT", **kw):
    src = {"key": "x:RocketBullets", "kind": "x", "handle": "RocketBullets", "tier": "trusted_report"}
    raw = verdict("x:1", kind=kind, category="other", score=50, team=team, person=person, region=None)
    return triage.finish_verdict(raw, item("x:1", "x:RocketBullets", text), src, idx, 40, **kw)


@pytest.mark.parametrize("text,team,person,kind", [
    ("T1 🇰🇷 AND TENZ 🇨🇦 HAVE WON A GAME", "T1", None, "RESULT"),
    ("Sacy's debut as T1's coach ends in defeat", None, "Sacy", "REPORT"),
    ("🧑🏻‍🦲❌ Sacy estreia com DERROTA como novo TREINADOR da T1", "T1", "Sacy", "RESULT"),
    ("LOUD win their first match with the new roster", "LOUD", None, "RESULT"),
    ("aspas wins his first match with MIBR", "MIBR", "aspas", "REPORT"),
    ("Xipto Esports beat Paper Rex for the first time", "Xipto Esports", None, "REPORT"),
    ("ZETA DIVISION、新体制で初勝利！", "ZETA DIVISION", None, "REPORT"),
], ids=["t1-tenz", "sacy", "sacy-pt", "loud", "aspas-star", "famous-opponent", "zeta-ja"])
def test_a_first_for_a_famous_lineup_is_news(text, team, person, kind, seed_idx):
    v = _first(seed_idx, text, team=team, person=person, kind=kind)
    assert v["is_news"] and v["kind"] == "REPORT"


# Round 3 (ROUND3 contract 7): until the 2027 qualifiers end, every team of the Kickoff field is a famous lineup.
# 2GAME Esports, Mix My Miks and Galatasaray qualified for Kickoff, so their firsts are news this off-season and
# match_chatter again once the qualifiers are over; DetonatioN FocusMe is not in the field.
FIELD_FIRSTS = [
    ("2GAME Esports win their first game with the new roster", "2GAME Esports", "RESULT"),
    ("Mix My Miks are on a five-game winning streak", "Mix My Miks", "REPORT"),
    ("Galatasaray ilk galibiyetini aldı! 2-0", "Galatasaray", "REPORT"),
]


@pytest.mark.parametrize("text,team,kind", FIELD_FIRSTS, ids=["2game", "streak", "tr"])
def test_a_first_for_a_kickoff_field_team_is_news_until_the_qualifiers_end(text, team, kind, seed_idx):
    assert _first(seed_idx, text, team=team, kind=kind)["is_news"]
    after = {"key": "x:1", "lane": "x", "source_key": "x:RocketBullets", "author": "RocketBullets", "text": text,
             "posted_at": "2027-01-20T10:00:00.000Z"}
    src = {"key": "x:RocketBullets", "kind": "x", "handle": "RocketBullets", "tier": "trusted_report"}
    raw = verdict("x:1", kind=kind, category="other", score=50, team=team, person=None, region=None)
    v = triage.finish_verdict(raw, after, src, seed_idx, 40)
    assert not v["is_news"] and v["reject_reason"] == "match_chatter"


@pytest.mark.parametrize("text,team,kind", [
    ("DetonatioN FocusMe's new lineup wins its first match of the season", "DetonatioN FocusMe", "REPORT"),
    ("DFM、新体制で初勝利！", "DetonatioN FocusMe", "REPORT"),
    ("Sakura Esports win their first game with the new roster", "Sakura Esports", "RESULT"),
], ids=["dfm", "dfm-ja", "outside-the-field"])
def test_a_first_for_any_other_lineup_is_match_chatter(text, team, kind, seed_idx):
    v = _first(seed_idx, text, team=team, kind=kind)
    assert not v["is_news"] and v["reject_reason"] == "match_chatter" and v["score"] <= 19
    assert "only famous lineups" in v["reason"]
    # The setting famousTeams makes a team famous.
    assert _first(seed_idx, text, team=team, kind=kind, famous_teams=[team])["is_news"]
    # With the news-page rules off, round 2 is unchanged: a first called a result is chatter, a report stays news.
    assert _first(seed_idx, text, team=team, kind=kind, aggregator_news=False)["is_news"] is (kind == "REPORT")


def test_seeds_qualifying_and_non_match_firsts_stay_news_for_every_team(seed_idx):
    for text, team in (("2GAME Esports secure the 1st seed for the first time", "2GAME Esports"),
                       ("Mix My Miks finish top of Group A with a 3-0 record", "Mix My Miks"),
                       ("Xipto Esports qualify for VCT Pacific Kickoff for the first time", "Xipto Esports"),
                       ("2GAME Esports sign their first ever Japanese player", "2GAME Esports")):
        assert _first(seed_idx, text, team=team)["is_news"], text
    # A first about an event, with no team or person, is not a lineup's story.
    assert _first(seed_idx, "VCT Pacific comes to India for the first time, with matches in Mumbai")["is_news"]


def test_the_triage_prompt_says_famous_lineups_only():
    assert "Firsts and streaks count only for a famous lineup" in TRIAGE_SYSTEM
    assert "a new or famous lineup" not in TRIAGE_SYSTEM


def test_the_desk_config_carries_famous_teams():
    from desk.settings import desk_config
    cfg = desk_config({"famousTeams": ["MIBR", " "], "aggregatorNews": True}, 0.0)
    assert cfg["famous_teams"] == ["MIBR"]
