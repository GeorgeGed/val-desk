"""Intake phase 7: a news account's own post that relays an interview quote is a Quotes-tab card, like the trusted
aggregators' (news/triage.py quote_relay, news/relayquote.py source_line). The posts are the desk's own of 16-18 Dec."""
from __future__ import annotations

from news import relayquote, triage
from news.roster import build_roster_index
from tests.news.test_triage import item, verdict

SHEEP = {"key": "x:Sheep_VALORANT", "kind": "x", "handle": "Sheep_VALORANT", "tier": "trusted_report"}
ERA = {"key": "x:erafps", "kind": "x", "handle": "erafps", "tier": "trusted_report"}
AGGS = ["RocketBullets", "VCTTracker"]
BERKE = ("Team Liquid's manager Berke 🇹🇷 addresses the organization's offseason decisions:\n\n\"Kachoww 🇹🇷 was already "
         "on our list before FF's Stage 2 run [...] With so many teams missing out on Champions, waiting was a risk we "
         "couldn't afford\"\n\n\"We didn't bring Kimmie (Kicks) 🇪🇪 back because we ran out of options. When he finished "
         "his tryouts with us, he needed to give MDR an answer. The last thing we wanted was for him to miss out on an "
         "opportunity becase of us\"\n\n\"We made the decision to go with him weeks before the Kickoff qualifiers. I "
         "believe we managed the whole process without putting MDR in a bad spot\"")
LUKXO = ("Lukxos 🇧🇷 opinion on Canezerra 🇺🇸\n\n\"Dude, I hate this guy. Congrats to the team that put him in pro "
         "play.\"\n\noriginal clip from @LevialorantBR https://t.co/NZRo45bfKw")
JERRWIN = ("YFP Jerrwin 🇨🇦🇮🇳: \"It's obviously not easy to get a sub at the last minute, especially because, out of "
           "all people, our IGL is the one who couldn't make it to Brazil with us. But I think Saadhak is the perfect "
           "fit.\n\nSeeing him step forward and put in as much work as he's putting in is super nice. He makes the "
           "games so much fun, and he's one of the best subs we could ask for\"\n\nInterview by @dinizace⬇️\n"
           "https://t.co/EKAhZ42IDs")
DEC16 = "2026-12-16T15:57:48.000Z"


def _sheep(text, **kw):
    return item("x:2133230119401451681", "x:Sheep_VALORANT", text, posted_at=DEC16, lang="en", **kw)


def _fv(raw, it, src, seed_idx):
    return triage.finish_verdict(raw, it, src, seed_idx, 40, aggregators=AGGS)


def test_a_news_accounts_relayed_interview_quote_is_a_quote(seed_idx):
    # Sheep's Berke interview was drafted as a news STATEMENT on 16 Dec
    raw = verdict("x:2133230119401451681", kind="STATEMENT", category="official", score=62, person=None,
                  team="Team Liquid", relayed_quote=True, headline="Team Liquid's Berke explains the offseason")
    v = _fv(raw, _sheep(BERKE), SHEEP, seed_idx)
    assert v["quote"] and v["is_news"] and v["kind"] == "STATEMENT" and v["quote_news"]
    assert "a quote @Sheep_VALORANT relays: a Quotes-tab draft" in v["reason"]
    # erafps' lukxo on canezerra was rejected as interview_without_event on 17 Dec
    raw = verdict("x:2133691887685169312", is_news=False, reject_reason="interview_without_event", kind="NONE",
                  category="other", score=5, person=None, relayed_quote=True)
    era = item("x:2133691887685169312", "x:erafps", LUKXO, posted_at="2026-12-17T22:32:42.000Z", lang="en")
    v = _fv(raw, era, ERA, seed_idx)
    assert v["quote"] and v["is_news"] and not v["quote_news"] and v["score"] == triage.QUOTE_SCORE


def test_a_news_accounts_roster_story_with_a_quote_stays_a_news_card(seed_idx):
    # 18 Dec: Sheep's Jerrwin interview on Saadhak standing in for YFP, a STANDIN the desk had already
    raw = verdict("x:2", kind="STANDIN", person="Saadhak", team="YFP", score=60, relayed_quote=True)
    v = _fv(raw, _sheep(JERRWIN), SHEEP, seed_idx)
    assert not v["quote"] and v["is_news"] and v["kind"] == "STANDIN"
    for kind in ("GAME_UPDATE", "REPORT", "SIGNING", "RESULT"):
        assert not _fv(verdict("x:2", kind=kind, score=60, relayed_quote=True), _sheep(JERRWIN), SHEEP,
                       seed_idx)["quote"]


def test_an_aggregators_game_update_with_a_quote_stays_a_news_card(seed_idx):
    # 16 Dec: RocketBullets' "Riot confirms Neon nerfs are coming in 2027" was a GAME_UPDATE card; the round-3 rule made
    # it a held "🎙️ Riot on upcoming Neon nerfs in 2027" quote card in the 16-18 Dec replay
    neon = ('Riot confirms Neon nerfs are coming in 2027:\n\n"[...] you can also expect some nerfs... cough, looking at '
            'you, Neon. You’ll see these changes slowly take place across Act 1 in the new year."\n\nHow will she be '
            'changed?')
    rb = item("x:3", "x:RocketBullets", neon, posted_at=DEC16, lang="en")
    rb_src = {**SHEEP, "key": "x:RocketBullets", "handle": "RocketBullets"}
    raw = verdict("x:3", kind="GAME_UPDATE", category="update", score=60, relayed_quote=True)
    v = _fv(raw, rb, rb_src, seed_idx)
    assert not v["quote"] and v["is_news"] and v["kind"] == "GAME_UPDATE"
    statement = verdict("x:3", kind="STATEMENT", category="official", score=60, relayed_quote=True)
    assert _fv(statement, rb, rb_src, seed_idx)["quote"]


def test_only_news_accounts_own_english_x_posts(seed_idx):
    raw = verdict("x:1", kind="STATEMENT", category="official", score=62, relayed_quote=True)
    assert not _fv(raw, _sheep(BERKE), {**SHEEP, "tier": "signal"}, seed_idx)["quote"]
    assert not _fv(raw, _sheep(BERKE), {**SHEEP, "tier": "official"}, seed_idx)["quote"]
    assert not _fv(raw, {**_sheep(BERKE), "lang": "pt"}, SHEEP, seed_idx)["quote"]             # English only
    assert not _fv(raw, {**_sheep(BERKE), "lane": "rss"}, SHEEP, seed_idx)["quote"]            # X posts only
    assert not _fv({**raw, "relayed_quote": False}, _sheep(BERKE), SHEEP, seed_idx)["quote"]
    short = _sheep('Berke on Kicks: "we ran out of options"')                                   # under 12 words
    assert not _fv(raw, short, SHEEP, seed_idx)["quote"]


def test_a_news_accounts_own_post_is_the_source_when_it_names_none():
    sheep = {"key": "x:1", "author": "Sheep_VALORANT", "posted_at": DEC16, "quoted": None, "text": BERKE}
    assert relayquote.source_line("", AGGS, sheep) == ("[@Sheep_VALORANT, Dec 16]", "")
    assert relayquote.source_line("@dinizace", AGGS, sheep) == ("[@dinizace, Dec 16]", "")
    clip = {**sheep, "author": "erafps", "quoted": {"author": "LevialorantBR", "posted_at": "2026-12-17T14:40:00Z"}}
    assert relayquote.source_line("", AGGS, clip) == ("[@LevialorantBR, Dec 17]", "")
    # an account that only relays (news._resolve.RELAY_ACCOUNTS) is never the source, nor is an aggregator
    relay = {**sheep, "author": "VALO2ASIA"}
    assert relayquote.source_line("", AGGS, relay)[0] == "[Source, Dec 16]"
    assert relayquote.source_line("@VALO2ASIA", AGGS, sheep) == ("[@Sheep_VALORANT, Dec 16]", "")
    assert relayquote.source_line("@RocketBullets", AGGS, {**sheep, "author": "RocketBullets"})[0] == "[Source, Dec 16]"


IDX = build_roster_index(
    [{"handle": "lukxo", "team_code": "LEV", "role": "player", "squad_status": "active", "flag": "🇧🇷",
      "flag_verified": True, "aliases": []}],
    [{"code": "LEV", "name": "LEVIATÁN", "flag": "🇦🇷", "aliases": ["Leviatán"]},
     {"code": "SEN", "name": "Sentinels", "flag": "🇺🇸", "aliases": ["SEN"]}])


def test_a_possessive_speaker_is_the_roster_player():
    assert relayquote.speaker_row("Lukxos", IDX)["handle"] == "lukxo"
    assert relayquote.speaker_row("lukxo's", IDX)["handle"] == "lukxo"
    assert relayquote.speaker_row("Berkes", IDX) is None


def test_the_card_credits_the_news_account():
    lead, ps = relayquote.passages(BERKE)
    choice = {"usable": True, "reason": "why Kicks left", "speaker": "Berke", "passage": 2, "first": 1, "last": 3,
              "topic": "on Kicks", "source": ""}
    card = relayquote.build_card(choice, item=_sheep(BERKE), verdict={"person": None}, lead=lead, ps=ps, idx=IDX,
                                 aggregators=AGGS)
    assert card["ok"] and card["caption"].endswith("\n\n[@Sheep_VALORANT, Dec 16]")
    assert "We didn't bring Kimmie (Kicks) 🇪🇪 back because we ran out of options." in card["caption"]
    assert "Name the interview" not in card["hold"]          # held only for the flag the roster lacks
    era = item("x:9", "x:erafps", LUKXO, posted_at="2026-12-17T22:32:42.000Z", lang="en")
    lead, ps = relayquote.passages(LUKXO)
    choice = {"usable": True, "reason": "", "speaker": "Lukxos", "passage": 1, "first": 1, "last": 2,
              "topic": "on SEN's canezerra", "source": "@LevialorantBR"}           # as the replay's writer chose
    card = relayquote.build_card(choice, item=era, verdict={"person": "lukxo"}, lead=lead, ps=ps, idx=IDX,
                                 aggregators=AGGS)
    assert card["ok"] and card["hold"] == "" and card["caption"] == (
        "🎙️ LEV Lukxo 🇧🇷 on SEN's canezerra:\n\n\"Dude, I hate this guy.\n\nCongrats to the team that put him in pro "
        "play.\"\n\n[@LevialorantBR, Dec 17]")
