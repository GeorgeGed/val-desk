"""Round 3 (intake): the posts George's 18 Dec audit found the desk dropping, from the real items of 14-18 Dec 2026.

Kickoff qualifier and LCQ series results (news/field.py, triage.qualifier_series), relayed quotes (triage.relays_quote,
news/relayquote.py), Reddit and VLR-forum posts (setting discoveryDrafts), English titles, and the prefilter rules for
League posts, Deadlock the agent, claims, leaks and reporters' series results."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from desk import results
from news import field, prefilter, relayquote, triage
from news.roster import build_roster_index
from tests.news.test_triage import item, verdict

NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
RB = {"key": "x:RocketBullets", "kind": "x", "handle": "RocketBullets", "tier": "trusted_report"}
VC = {"key": "reddit:ValorantCompetitive", "kind": "reddit", "handle": "ValorantCompetitive", "tier": "discovery"}
DEC18 = "2026-12-18T02:03:44.000Z"
AFTER = "2027-01-20T12:00:00.000Z"

YFP_ELEVATE = "YFP 🇺🇸 DEFEAT ELEVATE 🇧🇷\n\n❌12-14 Lotus\n✅C13-7 Haven\n✅13-10 Corrode\n\nThe supersub is FRYING"
YFP_LEONES = "YFP 🇺🇸 DEFEAT LEONES 🇲🇽\n\n❌ 7-13 Haven\n✅ 13-10 Lotus\n✅ 13-4 Abyss\n\nTHEY ARE IN GRAND FINALS"
LEONES_ELEVATE = "LEONES 🇲🇽 DEFEAT ELEVATE 🇧🇷\n\n13-10 Summit\n13-8 Lotus\n\nLATAM NORTH IS GOING TO GRAND FINALS"
NINEZ_MAP1 = "9Z GLOBANT 🇦🇷 TAKE MAP 1 OF LATAM FINALS\n\n16-14 on Lotus. Triple Overtime on Map 1 😵‍💫"
FUT_EF = ("FUT 🇹🇷 DEFEAT ETERNAL FIRE 🇹🇷\n\nAfter dropping map 1, they managed to reverse sweep the series and are in "
          "Upper Finals of TESFED Turkish Cup 2026\n\nWill they remain undefeated?")
SAADHAK = ('🚨 2022 World Champion saadhak 🇦🇷 on whether LEVIATÁN 2027 will dominate the Americas:\n\n" I don\'t think '
           "so. Controversial, controversial. Look, let's be honest. We've seen star teams get put together and said, "
           "man, they're going to win everything, my God. They never won anything. \n\nCould this be different? For "
           "sure. But history tells us it's hard, man. When you have a lot of star players, it's hard, it's very hard, "
           'but so far it looks like they\'re making it work."\n\nIs saadhak right? 👀\n\nvia @valesportsbr')
LUKXO = ('lukxo 🇧🇷 on SEN canezerra 🇺🇸 :\n\n"Makes sense. But I think this... I\'m a Canezerra hater. [unclear] I\'m a '
         "hater, I'm a hater. The team I most want to face is them, because I'm going to trash-talk this guy so much. "
         "Like, man, I hate this guy. Congrats to the team that put him in competitive. Congrats. I'm going to "
         'trash-talk everything. I hate this guy."\n\nshaW: "Has he annoyed you a lot in ranked?"\n\n"A lot. This guy '
         'is an animal, bro. He plays just like ranked. He plays just like ranked.."\n\nshaW: I know, I saw it, I saw '
         'it."\n\n"That\'s what disgusts me even more. Exactly, he plays just like ranked."\n\nIs he right?\n\nclip via '
         "@LevialorantBR\n\nQuoting @LevialorantBR on 2026-12-17 (https://x.com/LevialorantBR/status/2133633328029044899):"
         " LUKXO sobre SEN Canezerra\n\nLEV x SEN vai ser interessante 👀")


def _rb(text, posted_at=DEC18, **kw):
    return item("x:1", "x:RocketBullets", text, posted_at=posted_at, **kw)


# ── the 2027 Kickoff field ────────────────────────────────────────────────────
def test_the_field_is_george_s_logo_pack():
    f = field.load()
    groups = [t["group"] for t in f["teams"]]
    assert len(f["teams"]) == 55 and groups.count("partner") == 32 and groups.count("qualified") == 11 \
        and groups.count("contention") == 12
    assert field.group_of("YFP") == "contention" and field.group_of("Sharper Esports") == "contention"
    assert field.group_of("Xipto Esports") == "qualified" and field.group_of("LEVIATÁN") == "partner"
    assert field.group_of("Leviatan") == "partner" and field.group_of("Eternal Fire") == ""
    assert field.qualifiers_open("2026-12-18T00:00:00Z") and not field.qualifiers_open(AFTER)


def test_named_in_reads_names_as_written():
    assert field.named_in(YFP_LEONES) == [("YFP", "contention"), ("LEONES", "contention")]
    assert field.named_in("Sharper beat MeatZn") == [("Sharper Esports", "contention"), ("MeatZn", "contention")]
    assert field.named_in("a yfp jersey and some leones") == []         # one-word names: as a name is written


# ── Results: qualifier and LCQ series of the field are covered (contract 7) ───
@pytest.mark.parametrize("event,teams,label", [
    ("VCT 2027: Pacific Kickoff - Last Chance", ["Sharper Esports", "MeatZn"], "VCT Pacific Kickoff LCQ"),
    ("VCT 2027: America Kickoff - Last Chance Qualifier", ["LEONES", "ELEVATE"], "VCT Americas Kickoff LCQ"),
    ("VCT 2027: America Kickoff - LATAM Final", ["9z Team", "LEONES"], "VCT Americas Kickoff LATAM Final"),
    ("VCT 2027: Pacific Kickoff - SEA Qualifier Playoffs", ["Xipto Esports", "Fancy United Esports"],
     "VCT Pacific Kickoff SEA Qualifier"),
    ("VCT 2027: Pacific Kickoff - Japan Qualifier", ["QT DIG∞", "Murash Gaming"], "VCT Pacific Kickoff Japan Qualifier"),
])
def test_a_field_team_s_qualifier_series_is_covered(event, teams, label, seed_idx):
    assert results.covered(event, teams, {"tierFilter": True}, seed_idx) == (True, label)
    assert results.short_event(event) == label


@pytest.mark.parametrize("event,teams", [
    ("VCT 2027: Pacific Kickoff - Japan Qualifier", ["Murash Gaming", "SCARZ"]),          # no team of the field
    ("Game Changers 2026 Championship", ["Team Liquid Brazil", "Shopify Rebellion GC"]),
    ("Project Blender 2026", ["Team Liquid", "CGN Esports"]),
    ("TESFED Türkiye Kupası 2026", ["FUT Esports", "Eternal Fire"]),
    ("VCT 2026: Pacific Kickoff - Last Chance", ["Sharper Esports", "MeatZn"]),           # last season's
])
def test_other_series_stay_out(event, teams, seed_idx):
    assert results.covered(event, teams, {"tierFilter": True}, seed_idx) == (False, None)


# ── Triage: a news page's qualifier or LCQ series is the Results tab's ───────
# George, 18 Dec evening: qualifier and LCQ series get the Results card only.
@pytest.mark.parametrize("text,winner", [(YFP_ELEVATE, "YFP"), (YFP_LEONES, "YFP"), (LEONES_ELEVATE, "LEONES")])
def test_a_reporter_s_lcq_series_result_is_the_results_tab_s(text, winner, seed_idx):
    assert triage.qualifier_series(text, DEC18) == winner
    # the model's answers on the replay (match_chatter, NONE) and a REPORT it might give instead
    for raw in (verdict("x:1", is_news=False, reject_reason="match_chatter", kind="NONE", category="other", score=10),
                verdict("x:1", kind="REPORT", category="official", score=62, team=winner)):
        v = triage.finish_verdict(raw, _rb(text), RB, seed_idx, 40)
        assert not v["is_news"] and v["reject_reason"] == triage.RESULTS_TAB
        assert "the Results tab's card" in v["reason"]
    off = triage.finish_verdict(verdict("x:1", is_news=False, reject_reason="match_chatter", kind="RESULT"),
                                _rb(text, posted_at=AFTER), RB, seed_idx, 40)
    assert not off["is_news"] and off["reject_reason"] == "match_chatter"     # after the qualifiers: chatter


NINEZ_QUALIFIED = ("9Z GLOBANT 🇦🇷 HAVE QUALIFIED FOR VCT AMERICAS KICKOFF\n\nTacolilla 🇨🇱 Duelist\ndantedeu5 🇦🇷 Flex\n"
                   "They beat LEONES 3-0 in the LATAM Final")


def test_qualifying_rosters_and_drama_at_the_qualifiers_stay_news(seed_idx):
    qualified = verdict("x:1", kind="REPORT", category="official", score=75, team="9z Team")
    v = triage.finish_verdict(qualified, _rb(NINEZ_QUALIFIED), RB, seed_idx, 40)
    assert v["is_news"] and v["kind"] == "REPORT"                              # going through to Kickoff: news
    signing = verdict("x:1", kind="SIGNING", category="roster", score=70, person="Saadhak", team="YFP")
    stand_in = "YFP 🇺🇸 DEFEAT ELEVATE 🇧🇷 with Saadhak 🇦🇷 standing in for flyuh 🇺🇸, who has no visa for the LCQ"
    assert triage.finish_verdict(signing, _rb(stand_in), RB, seed_idx, 40)["is_news"]
    person = verdict("x:1", kind="REPORT", category="drama", score=60, person="flyuh", team="YFP")
    assert triage.finish_verdict(person, _rb(stand_in), RB, seed_idx, 40)["is_news"]
    protest = verdict("x:1", kind="REPORT", category="drama", score=58, team="ELEVATE")
    pause = "LEONES 🇲🇽 DEFEAT ELEVATE 🇧🇷 2-1 after a 40-minute pause; ELEVATE's protest to Riot was denied"
    assert triage.qualifier_series(pause, DEC18) == "LEONES"
    assert triage.finish_verdict(protest, _rb(pause), RB, seed_idx, 40)["is_news"]       # drama at the LCQ
    # notunked's own LCQ gameday post, as RocketBullets retweeted it: the model said "other"
    notunked = _rb("Kickoff LCQ Gameday.\n\nI'd be lying if I said it didn't hurt knowing I won't be present at the "
                   "first international LAN I've qualified for. It's disappointing that no efforts were made by the "
                   "organizers to make it possible.\n\nvs YFP at 18 GMT\n\nvs LEONES at aprox 21 GMT\n\n#ElevateVAL")
    notunked.update(author="notunked", via_account="RocketBullets", retweeted_at=DEC18)
    other = verdict("x:1", is_news=False, reject_reason="other", kind="NONE", category="other", score=10)
    v = triage.finish_verdict(other, notunked, RB, seed_idx, 40, aggregators=["RocketBullets"])
    assert v["is_news"] and v["kind"] == "STATEMENT" and v["score"] >= 45
    assert [x["name"] for x in v["subjects"] if x["kind"] == "person"] == ["notunked"]        # not RocketBullets
    assert not triage.finish_verdict(other, notunked, RB, seed_idx, 40)["is_news"]   # not a trusted aggregator's
    more = verdict("x:1", kind="REPORT", category="official", score=60, team="YFP",
                   other_stories=[{"kind": "SIGNING", "person": "Saadhak", "team": "YFP", "region": "americas",
                                   "action": "stands in for flyuh", "new": True}])
    assert triage.finish_verdict(more, _rb(stand_in), RB, seed_idx, 40)["is_news"]


@pytest.mark.parametrize("text", [NINEZ_MAP1, FUT_EF, "SEN 🇺🇸 DEFEAT G2 🇺🇸 in the LCQ"])
def test_a_map_another_tournament_or_a_partner_is_not(text):
    assert triage.qualifier_series(text, DEC18) == ""


# ── Triage: relayed quotes are Quotes-tab cards (contract 6) ──────────────────
def test_a_quote_an_aggregator_relays_is_a_quote(seed_idx):
    raw = verdict("x:1", is_news=False, reject_reason="interview_without_event", kind="NONE", category="other",
                  score=20, person="saadhak", relayed_quote=True, headline="saadhak doubts LEVIATÁN 2027 will dominate")
    v = triage.finish_verdict(raw, _rb(SAADHAK, lang="en"), RB, seed_idx, 40, aggregators=["RocketBullets"])
    assert v["is_news"] and v["quote"] and v["kind"] == "STATEMENT" and v["score"] == 50
    assert v["headline"] == "saadhak doubts LEVIATÁN 2027 will dominate"
    # with no aggregator set, RocketBullets is still a news account (intake phase 7); a signal account is not
    assert triage.finish_verdict(raw, _rb(SAADHAK, lang="en"), RB, seed_idx, 40, aggregators=[])["quote"]
    assert not triage.finish_verdict(raw, _rb(SAADHAK, lang="en"), {**RB, "tier": "signal"}, seed_idx, 40,
                                     aggregators=[])["quote"]
    pt = triage.finish_verdict(raw, _rb(SAADHAK, lang="pt"), RB, seed_idx, 40, aggregators=["RocketBullets"])
    assert not pt["quote"]                                                    # a Portuguese post: not a card
    short = _rb('aspas 🇧🇷 on LOUD: "they were the best"', lang="en")
    assert not triage.finish_verdict(raw, short, RB, seed_idx, 40, aggregators=["RocketBullets"])["quote"]


def test_a_quote_counts_when_the_model_names_no_speaker(seed_idx):
    # 17 Dec, lukxo on canezerra (three posts) and 14 Dec, Ludwig on overtime: relayed_quote true, person null
    raw = verdict("x:1", is_news=False, reject_reason="question_or_speculation", kind="NONE", person=None,
                  relayed_quote=True, score=15)
    v = triage.finish_verdict(raw, _rb(SAADHAK, lang="en"), RB, seed_idx, 40, aggregators=["RocketBullets"])
    assert v["quote"] and v["is_news"] and not v["quote_news"]          # not news without its quote
    news = verdict("x:1", kind="STATEMENT", category="official", score=50, person="S1Mon", relayed_quote=True)
    assert triage.finish_verdict(news, _rb(SAADHAK, lang="en"), RB, seed_idx, 40,
                                 aggregators=["RocketBullets"])["quote_news"]


def test_a_players_complaint_about_an_event_is_news(seed_idx):
    # 17 Dec, @totallynotbalax: triage called it "opinion" (question_or_speculation, 10)
    text = ("i hope this is not true\nafter riot preaching and financially rewarding teams and players for qualifying "
            "to cups\ni crunched the numbers below and it doesnt look good for the players: after visas and flights "
            "the LCQ prize money is not even paying rent")
    balax = {"key": "x:totallynotbalax", "kind": "x", "handle": "totallynotbalax", "tier": "official",
             "speaker": "player"}
    raw = verdict("x:1", is_news=False, reject_reason="question_or_speculation", kind="NONE", person=None, score=10)
    it = item("x:1", "x:totallynotbalax", text, author="totallynotbalax", posted_at=DEC18)
    v = triage.finish_verdict(raw, it, balax, seed_idx, 40)
    assert v["is_news"] and v["kind"] == "STATEMENT" and v["score"] == 45
    assert [s["name"] for s in v["subjects"] if s["kind"] == "person"] == ["totallynotbalax"]
    banter = item("x:2", "x:totallynotbalax", "gg wp, what a game tonight", author="totallynotbalax", posted_at=DEC18)
    assert not triage.finish_verdict(raw, banter, balax, seed_idx, 40)["is_news"]


def test_a_retweeted_quote_counts_through_the_aggregator(seed_idx):
    raw = verdict("x:1", is_news=False, reject_reason="interview_without_event", kind="NONE", person="saadhak",
                  relayed_quote=True)
    rt = item("x:9", "x:valesportsbr", SAADHAK, author="valesportsbr", lang="en", via_account="RocketBullets",
              posted_at=DEC18)
    assert triage.finish_verdict(raw, rt, RB, seed_idx, 40, aggregators=["RocketBullets"])["quote"]


# ── Triage: Reddit and the forum may draft (setting discoveryDrafts) ──────────
def test_discovery_posts_draft_unless_the_setting_is_off(seed_idx):
    # 15 Dec, r/ValorantCompetitive: scored 39 (one under the draft bar) like every Reddit lead of 14-18 Dec
    text = "Team Liquid 2027 Roster Reveal\nnAts\n\nGSR\n\nKicks\n\nKamo\n\nKachoww\n\nCould be worse I suppose 🥀"
    raw = verdict("x:1", kind="SIGNING", category="roster", score=70, team="Team Liquid")
    it = item("reddit:1", "reddit:ValorantCompetitive", text, author="r/ValorantCompetitive", lane="reddit",
              posted_at=DEC18)
    on = triage.finish_verdict(raw, it, VC, seed_idx, 40)
    off = triage.finish_verdict(raw, it, VC, seed_idx, 40, discovery_drafts=False)
    assert on["score"] == 70 and off["score"] <= 39


def test_every_verdict_has_an_english_title(seed_idx):
    pt = item("x:2", "x:maisesportsbr", "Mago na Team Solid.\n\nO mid laner deve retornar", lang="pt")
    assert triage.fallback_title({"headline": "Mago joins Team Solid"}, pt) == "Mago joins Team Solid"
    # 16 Dec #415: triage's headline ends on the Portuguese quote; an English post keeps its quote
    pt_quote = {"headline": "artzin says he feels no pressure replacing erde at LOUD: 'Não me importa'"}
    assert triage.fallback_title(pt_quote, pt) == "artzin says he feels no pressure replacing erde at LOUD"
    en = dict(pt, lang="en")
    assert triage.fallback_title({"headline": 'aspas: "LOUD 2022 would 3-0 LEV 2027"'}, en) == \
        'aspas: "LOUD 2022 would 3-0 LEV 2027"'
    assert triage.fallback_title({}, pt) == "Post by @maisesportsbr"
    tr = item("x:3", "x:kuulvibes", "🇹🇷 FUT Esports, VESSENK'i 2-1 yenerek", lang="tr")
    assert triage.fallback_title(None, tr) == "Post by @kuulvibes"
    en = item("x:4", "x:RocketBullets", "FUT 🇹🇷 DEFEAT ETERNAL FIRE 🇹🇷\n\nAfter dropping map 1", lang="en")
    assert triage.fallback_title({}, en) == "FUT 🇹🇷 DEFEAT ETERNAL FIRE 🇹🇷"


# ── Prefilter ─────────────────────────────────────────────────────────────────
PLAYER = {"key": "x:totallynotbalax", "kind": "x", "handle": "totallynotbalax", "tier": "official", "speaker": "player"}


@pytest.mark.parametrize("text,source,keep", [
    ("【JDG LoL Roster Update】\nTop Laner Xiaoxu has officially extended his contract with JDG", None, False),
    ("Mago na Team Solid.\n\nO mid laner deve retornar ao competitivo ao lado de Aegis", None, False),
    ("The LEAST picked agents at Champions 2026\n\nInitiator: Gekko (0%), Breach (0.6%)\nSentinel: Deadlock (0.3%)",
     RB, True),
    ("Deadlock patch notes: new hero and items", None, False),
    ("aspas claims LOUD 🇧🇷 2022 would 3-0 LEVIATÁN 🇦🇷 2027\n\naspas 🇧🇷 vs spikeziN 🇦🇷\n\nWho wins?", RB, True),
    (FUT_EF, RB, True),
    ("GAM roster leaked\nSo crazyguy \"accidentally\" leaked the entire roster on his latest stream", None, True),
    ("2027 VALORANT ROSTER REVEAL\n\nSlide to meet everyone ➡️", None, False),
    ("i hope this is not true\nafter riot preaching and financially rewarding teams and players for qualifying to "
     "cups, LCQ prize money after costs is basically nothing", PLAYER, True),
    ("gg's today, love the fans in são paulo", PLAYER, False),
])
def test_prefilter_round3(text, source, keep):
    it = {"key": "x:1", "lane": "x", "author": (source or {}).get("handle") or "someone", "text": text,
          "posted_at": NOW.isoformat()}
    assert prefilter.prefilter(it, now=NOW, blocked=[], source=source, attempts=1)[0] is keep


# ── Relayed quotes: the card (news/relayquote.py) ─────────────────────────────
def test_passages_keep_each_speaker_s_words_apart():
    lead, ps = relayquote.passages(LUKXO)
    assert lead == "lukxo 🇧🇷 on SEN canezerra 🇺🇸 :"
    assert [p["label"] for p in ps] == [None, "shaW", None, "shaW", None]
    assert [s["text"] for s in relayquote.sentences(ps[0])][3:6] == [
        "The team I most want to face is them, because I'm going to trash-talk this guy so much.",
        "Like, man, I hate this guy.", "Congrats to the team that put him in competitive."]
    lead, ps = relayquote.passages(SAADHAK)
    assert len(ps) == 1 and ps[0]["label"] is None and len(ps[0]["paras"]) == 2


def test_one_key_for_a_reposted_quote():
    v = {"person": "lukxo"}
    edited = LUKXO.replace("He plays just like ranked.", "He plays just like [name unclear].")
    assert relayquote.quote_key(_rb(LUKXO), v) == relayquote.quote_key(item("x:7", "x:RocketBullets", edited), v)
    assert relayquote.quote_key(_rb(LUKXO), v) != relayquote.quote_key(_rb(SAADHAK), {"person": "saadhak"})


QUOTE_IDX = build_roster_index(
    [{"handle": "lukxo", "team_code": "LEV", "role": "player", "squad_status": "active", "flag": "🇧🇷",
      "flag_verified": True, "aliases": []},
     {"handle": "Saadhak", "team_code": None, "role": "player", "flag": "🇦🇷", "flag_verified": True, "aliases": []},
     {"handle": "shaW", "team_code": None, "role": "staff", "flag": "🇧🇷", "flag_verified": True, "aliases": []},
     {"handle": "tarik", "team_code": "SEN", "role": "staff", "flag": "🇺🇸", "flag_verified": True, "aliases": []},
     {"handle": "canezerra", "team_code": "SEN", "role": "player", "squad_status": "active", "flag": "🇺🇸",
      "flag_verified": True, "aliases": []}],
    [{"code": "LEV", "name": "LEVIATÁN", "flag": "🇦🇷", "aliases": ["Leviatán"]},
     {"code": "SEN", "name": "Sentinels", "flag": "🇺🇸", "aliases": ["SEN"]}])


def _card(text, choice, seed_idx=None, **kw):
    lead, ps = relayquote.passages(text)
    return relayquote.build_card(choice, item=_rb(text, **kw), verdict={"person": choice.get("speaker")}, lead=lead,
                                 ps=ps, idx=QUOTE_IDX, aggregators=["RocketBullets"])


def test_the_card_is_the_quote_desk_format(seed_idx):
    choice = {"usable": True, "reason": "the burn", "speaker": "lukxo", "passage": 1, "first": 4, "last": 9,
              "topic": "on SEN's canezerra", "source": "@LevialorantBR"}
    card = _card(LUKXO, choice, seed_idx, quoted={"author": "LevialorantBR", "posted_at": "2026-12-17T14:40:00Z"})
    assert card["ok"] and card["hold"] == ""
    assert card["caption"] == (
        "🎙️ LEV Lukxo 🇧🇷 on SEN's canezerra:\n\n"
        "\"The team I most want to face is them, because I'm going to trash-talk this guy so much.\n\n"
        "Like, man, I hate this guy.\n\nCongrats to the team that put him in competitive.\n\nCongrats.\n\n"
        "I'm going to trash-talk everything.\n\nI hate this guy.\"\n\n[@LevialorantBR, Dec 17]")
    assert card["byline"] == "LEV Lukxo 🇧🇷 on SEN's canezerra" and card["words"] == 43


def test_a_card_never_crosses_a_speaker_turn(seed_idx):
    choice = {"usable": True, "reason": "", "speaker": "lukxo", "passage": 2, "first": 1, "last": 1,
              "topic": "on canezerra", "source": ""}
    assert not _card(LUKXO, choice, seed_idx)["ok"]


def test_no_named_source_or_a_gap_holds_the_card(seed_idx):
    free_agent = {"usable": True, "reason": "", "speaker": "saadhak", "passage": 1, "first": 4, "last": 11,
                  "topic": "on LEVIATÁN 2027", "source": "@RocketBullets"}       # the aggregator is never the source
    card = _card(SAADHAK, free_agent, seed_idx)
    assert card["ok"] and card["caption"].startswith("🎙️ Saadhak 🇦🇷 on LEVIATÁN 2027:\n\n\"We've seen star teams")
    assert card["caption"].endswith("[Source, Dec 18]") and card["hold"].startswith("Name the interview or stream")
    gap = {"usable": True, "reason": "", "speaker": "lukxo", "passage": 1, "first": 3, "last": 9, "topic": "on him",
           "source": "@LevialorantBR"}
    assert "[unclear]" in _card(LUKXO, gap, seed_idx)["hold"]


def test_a_speaker_the_roster_lacks_is_held_not_flagged(seed_idx):
    text = ('Ludwig 🇺🇸, iiTzTimmy 🇺🇸, and Tarik 🇺🇸 compare Overtime in CS2 and VALORANT:\n\niiTzTimmy: "I kinda '
            "like how VALORANT is. I think getting momentum in general is a very important thing. And it causes you "
            'to make more mistakes playing perfect. I think it\'s more fair."')
    choice = {"usable": True, "reason": "", "speaker": "iiTzTimmy", "passage": 1, "first": 1, "last": 4,
              "topic": "on overtime in VALORANT and CS2", "source": ""}
    card = _card(text, choice, seed_idx)
    assert card["ok"] and card["caption"].startswith("🎙️ iiTzTimmy on overtime in VALORANT and CS2:")
    assert "not in the roster" in card["hold"]


SAADHAK_LONG = SAADHAK.replace('making it work."', "making it work. But the game has to be played, right? It really "
                               "has to be played. One day you wake up bad, you whiff, then you lose, and then what "
                               "happens to your confidence? You say, damn, we weren't supposed to lose that. And "
                               'that\'s where it all starts."')


def test_a_long_run_is_trimmed_at_whole_sentences(seed_idx):
    choice = {"usable": True, "reason": "", "speaker": "saadhak", "passage": 1, "first": 1, "last": 16,
              "topic": "on LEVIATÁN 2027", "source": "@valesportsbr"}
    card = _card(SAADHAK_LONG, choice, seed_idx)
    assert card["ok"] and 35 <= card["words"] <= 80 and card["notes"][0].startswith("trimmed to sentence")
    assert card["caption"].endswith("[@valesportsbr, Dec 18]")


def test_the_quoted_interview_post_is_the_source_when_the_post_names_none():
    trent = {"key": "x:2131599928891687302", "author": "RocketBullets", "posted_at": "2026-12-13T03:56:00.000Z",
             "text": 'G2 @trentFPS on 2027 rebuild:\n\n"We were looking for an IGL."',
             "quoted": {"author": "hotspawnval", "posted_at": "2026-12-12T22:10:00.000Z", "text": "trent on G2"}}
    assert relayquote.source_line("", ["RocketBullets"], trent) == ("[@hotspawnval, Dec 12]", "")
    own = {**trent, "quoted": {**trent["quoted"], "author": "RocketBullets"}}
    assert relayquote.source_line("", ["RocketBullets"], own)[0] == "[Source, Dec 12]"   # never the aggregator
    retweeted = {"key": "x:2131599928891687302", "author": "hotspawnval", "via_account": "RocketBullets",
                 "posted_at": "2026-12-12T04:00:00.000Z", "quoted": None, "text": trent["text"]}
    assert relayquote.source_line("", ["RocketBullets"], retweeted) == ("[@hotspawnval, Dec 12]", "")
    assert relayquote.source_line("", ["RocketBullets"], {**retweeted, "via_account": None, "author": "RocketBullets"}
                                  )[0] == "[Source, Dec 12]"


# ── George's answers, 18 Dec evening ──────────────────────────────────────────
def test_vcttracker_is_a_trusted_aggregator_by_default():
    import json
    from pathlib import Path
    from desk.settings import DESK_DEFAULTS
    assert DESK_DEFAULTS["trustedAggregators"] == ["RocketBullets", "VCTTracker"]
    rows = json.loads((Path(__file__).resolve().parents[2] / "data" / "sources.json").read_text(encoding="utf-8"))
    on = {str(r.get("handle")) for r in rows if r.get("enabled") and str(r.get("id", "x:")).startswith("x:")}
    assert set(DESK_DEFAULTS["trustedAggregators"]) <= on     # an aggregator that is not an enabled X source is ignored


NOW = datetime(2026, 12, 13, 22, 0, tzinfo=timezone.utc)


def _rt(posted_at, retweeted_at):
    it = item("x:2133300000000000001", "x:FNATIC", "Recently, Fnatic was the target of a sophisticated, AI-assisted "
              "cyber attack which impacted our systems.", author="FNATIC", posted_at=posted_at)
    it.update(via_account="RocketBullets", via_url="https://x.com/RocketBullets/status/9", retweeted_at=retweeted_at)
    return it


def test_a_retweet_counts_its_freshness_from_the_retweet():
    team = {"key": "x:FNATIC", "kind": "x", "handle": "FNATIC", "tier": "official"}
    # 12 Dec 21:30 statement, retweeted 26 h later: fresh from the retweet
    keep, why = prefilter.prefilter(_rt("2026-12-12T20:00:00.000Z", "2026-12-13T21:30:00.000Z"), now=NOW, blocked=[],
                                    source=team, max_age_hours=12)
    assert keep, why
    old, why = prefilter.prefilter(_rt("2026-12-11T20:00:00.000Z", "2026-12-13T21:30:00.000Z"), now=NOW, blocked=[],
                                   source=team, max_age_hours=12)
    assert not old and why.startswith("stale: the post @RocketBullets retweeted is 50h old")
    late, why = prefilter.prefilter(_rt("2026-12-13T08:00:00.000Z", "2026-12-13T09:00:00.000Z"), now=NOW, blocked=[],
                                    source=team, max_age_hours=12)
    assert not late and why == "stale: 13h old since the retweet"
    plain = {**_rt("2026-12-12T20:00:00.000Z", ""), "via_account": None}
    assert prefilter.prefilter(plain, now=NOW, blocked=[], source=team, max_age_hours=12) == (False, "stale: 26h old")


def test_the_retweet_bound_is_the_same_story_window():
    from desk import newslane
    assert prefilter.RETWEET_ORIGINAL_MAX_HOURS == newslane.RECENT_HOURS
    doc = {"postedAt": "2026-12-12T20:00:00.000Z", "item": _rt("2026-12-12T20:00:00.000Z", "2026-12-13T21:30:00.000Z")}
    assert newslane.news_time(doc) == datetime(2026, 12, 13, 21, 30, tzinfo=timezone.utc)
    assert newslane.news_time({"postedAt": "2026-12-12T20:00:00.000Z", "item": {"posted_at": "x"}}) == \
        datetime(2026, 12, 12, 20, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def desk_idx():
    """The roster the desk runs on (engine/data; the repo's seed/ copy is the beta-1 baseline)."""
    import json
    from pathlib import Path
    data = Path(__file__).resolve().parents[2] / "data"
    return build_roster_index(json.loads((data / "roster_people.json").read_text(encoding="utf-8")),
                              json.loads((data / "roster_teams.json").read_text(encoding="utf-8")))


def test_a_quote_speaker_is_found_by_their_x_account(desk_idx):
    # 13 Dec, @hotspawnval's trentFPS interview: the roster knows him as trent (twitter trentFPS), verified 🇺🇸
    person = relayquote.speaker_row("trentFPS", desk_idx)
    assert person and person["handle"] == "trent"
    assert relayquote.byline_for(person, "trentFPS", desk_idx) == ("G2 Trent 🇺🇸", "trent", "")
    assert relayquote.speaker_row("nobody_at_all_123", desk_idx) is None


@pytest.mark.parametrize("handle,shown", [("saadhak", "Saadhak"), ("lukxo", "Lukxo"), ("trent", "Trent"),
                                          ("iiTzTimmy", "iiTzTimmy"), ("Rob Moore", "Rob Moore")])
def test_bylines_title_case_a_lower_case_handle(handle, shown):
    # George, 18 Dec: "Saadhak", as the Quote Desk's cards write it (ROUND3 contract 6)
    assert relayquote.display_handle(handle) == shown


def test_the_roster_flags_from_liquipedia(desk_idx):
    from news.roster import find_person
    rob = find_person("Rob Moore", desk_idx)
    assert rob["flag"] == "🇺🇸" and rob["flag_verified"]          # Liquipedia, Sentinels organisation: flag=us
    timmy = find_person("iiTzTimmy", desk_idx)
    assert timmy["flag"] == "🇺🇸" and timmy["flag_verified"]      # Liquipedia (Apex Legends wiki): United States
    assert relayquote.byline_for(rob, "Rob Moore", desk_idx) == ("Rob Moore 🇺🇸", "Rob Moore", "")
    assert relayquote.byline_for(timmy, "iiTzTimmy", desk_idx) == ("iiTzTimmy 🇺🇸", "iiTzTimmy", "")


# ── Board analysis, 18 Dec: official VCT figures and own LFT posts ────────────
LEAKS = {"key": "x:VALORANTLeaksEN", "kind": "x", "handle": "VALORANTLeaksEN", "tier": "signal"}
NANDO = {"key": "x:nandoshowww", "kind": "x", "handle": "nandoshowww", "tier": "trusted_report"}
FARIA = {"key": "x:lhfaria", "kind": "x", "handle": "lhfaria", "tier": "official"}
LEAGUES = {"lhfaria": {"kind": "league", "team": None, "person": None, "names": []},
           "fnatic": {"kind": "team", "team": "FNC", "person": None, "names": ["FNATIC"]}}
RECORD_495 = ("Riot announced that Masters London set a VCT viewership record with 10.2 million peak viewers. // "
              "#VALORANT https://t.co/IibF4UDox6")
NANDO_ARTICLE = ("Segundo o artigo publicado por Leo Faria, o 🇬🇧 VALORANT Masters Londres 2026, que terminou com "
                 "título da 🇦🇷 Leviatán, teve o maior pico de audiência da história do VCT: 10.2 milhões de pessoas."
                 "\n\nA antiga marca era do Champions Seoul 2024, com 9,1 milhões de aparelhos conectados.")


def test_riot_s_own_figures_are_news_and_draft():
    # #495 stayed a lead at 35 (signal source, under the bar of 40); George posted the story himself
    lead = verdict("x:1", kind="REPORT", category="other", score=35, certainty="reported")
    v = triage.finish_verdict(lead, item("x:1", "x:VALORANTLeaksEN", RECORD_495), LEAKS, {}, 40, LEAGUES)
    assert v["is_news"] and v["kind"] == "REPORT" and v["score"] == triage.OFFICIAL_FIGURES_SCORE
    assert v["category"] == "official" and "signal source" not in v["reason"]      # not capped as a lead
    old = verdict("x:2", is_news=False, reject_reason="throwback_or_old", kind="NONE", category="other", score=15)
    v = triage.finish_verdict(old, item("x:2", "x:nandoshowww", NANDO_ARTICLE), NANDO, {}, 40, LEAGUES)
    assert v["is_news"] and v["reject_reason"] == "none" and v["score"] >= 40
    own = verdict("x:3", is_news=False, reject_reason="other", kind="NONE", category="other", score=20)
    shared = "In November, more than 2,500 teams registered for our Kickoff open qualifiers."
    assert triage.finish_verdict(own, item("x:3", "x:lhfaria", shared), FARIA, {}, 40, LEAGUES)["is_news"]


def test_figures_nobody_at_riot_gave_stay_as_the_model_said():
    chatter = verdict("x:4", is_news=False, reject_reason="other", kind="NONE", category="other", score=20)
    team = item("x:4", "x:FNATIC", "Our Masters London watch party peaked at 120K viewers, a record for us!")
    assert not triage.finish_verdict(chatter, team, {"tier": "official"}, {}, 40, LEAGUES)["is_news"]
    charts = item("x:5", "x:VALORANTLeaksEN", "The LCQ grand final peaked at 1.2 million viewers (Esports Charts)")
    lead = verdict("x:5", kind="REPORT", category="other", score=35, certainty="reported")
    assert triage.finish_verdict(lead, charts, LEAKS, {}, 40, LEAGUES)["score"] == 35
    bare = item("x:6", "x:VALORANTLeaksEN", "Riot announced a record: 13 agents were picked at Masters London")
    assert triage.finish_verdict(lead, bare, LEAKS, {}, 40, LEAGUES)["score"] == 35          # no sum or count


NOTUNKED_LFT = ("LFT F/A\n\nAfter a successful run with Elevate once again ending up top 2 in Brazil and qualifying to "
                "LCQ I am still not under contract so I am open for offers in any region.\n\n- Open to all coaching "
                "positions ( AC / HC / Analyst )\n- Open to ALL regions\n- Have both 🇧🇷 Brazil & 🇪🇺 EU passports\n\n"
                "📩For inquiries, DM me or reach out to @999albe or @AFoxxxxxx\nDiscord: notunked\n\nReferences:\n"
                "@zapvlr @FLSHgg")


def test_a_coach_s_own_lft_post_is_roster_news_not_an_ad():
    ad = verdict("x:7", is_news=False, reject_reason="advertisement", kind="NONE", category="other", score=10)
    lft = _rb(NOTUNKED_LFT)
    lft.update(author="notunked", via_account="RocketBullets", retweeted_at=DEC18)
    v = triage.finish_verdict(ad, lft, RB, {}, 40, LEAGUES, aggregators=["RocketBullets"])
    assert v["is_news"] and v["kind"] == "LFT" and v["category"] == "roster" and v["score"] >= 40
    assert [x["name"] for x in v["subjects"] if x["kind"] == "person"] == ["notunked"]
    player = {"key": "x:1artzin", "kind": "x", "handle": "1artzin", "tier": "official", "speaker": "artzin"}
    mine = item("x:8", "x:1artzin", "I'm officially a free agent! Open to offers, DMs open 🙏")
    assert triage.finish_verdict(ad, mine, player, {}, 40, LEAGUES)["kind"] == "LFT"


def test_recruiting_calls_and_reporters_lft_posts_are_left_alone():
    ad = verdict("x:9", is_news=False, reject_reason="advertisement", kind="NONE", category="other", score=10)
    team = item("x:9", "x:RocketBullets", "LFT F/A? We are LFT an IGL for 2027. Apply here, DM us", author="FNATIC",
                via_account="RocketBullets", retweeted_at=DEC18)
    assert not triage.finish_verdict(ad, team, RB, {}, 40, LEAGUES, aggregators=["RocketBullets"])["is_news"]
    reporter = item("x:10", "x:RocketBullets", "LFT: c0m 🇺🇸 is now a free agent after leaving EG",
                    author="somereporter", via_account="RocketBullets", retweeted_at=DEC18)
    assert not triage.finish_verdict(ad, reporter, RB, {}, 40, LEAGUES, aggregators=["RocketBullets"])["is_news"]
    ask = verdict("x:11", is_news=False, reject_reason="question_or_speculation", kind="NONE", score=10)
    player = {"key": "x:1artzin", "kind": "x", "handle": "1artzin", "tier": "official", "speaker": "artzin"}
    asked = item("x:11", "x:1artzin", "Should I go LFT? I am looking for a team that wants me")
    assert not triage.finish_verdict(ask, asked, player, {}, 40, LEAGUES)["is_news"]
