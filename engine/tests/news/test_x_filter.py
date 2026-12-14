"""x.py's org-account filter (sources.json "filter": "valorant"), on tweets the accounts posted on 13-14 Dec 2026.

The texts are real (the sources lane's run of 14 Dec, 02:50 UTC); the tweet envelope is the recorded search page's.
"""
from __future__ import annotations

import copy
import json
from datetime import datetime, timezone

import pytest

from news import x
from tests.news.conftest import FIXTURES

BASE = json.loads((FIXTURES / "x_search_page.json").read_text())["tweets"][0]


def tweet(handle: str, tid: str, text: str, *, reply: bool = False) -> dict:
    t = copy.deepcopy(BASE)
    t["author"]["userName"] = handle
    t.update(id=tid, text=text, quoted_tweet=None, retweeted_tweet=None, isReply=reply, inReplyToId=None,
             inReplyToUsername=None, url=f"https://x.com/{handle}/status/{tid}",
             createdAt=datetime(2026, 12, 14, 2, 0, tzinfo=timezone.utc).strftime("%a %b %d %H:%M:%S +0000 %Y"))
    t.pop("extendedEntities", None)
    return t


def src(handle: str, **kw) -> dict:
    return {"key": f"x:{handle}", "kind": "x", "handle": handle, "tier": "official", "on": True, "speaker": None,
            **kw}


ORGS = [src(h, filter="valorant") for h in ("teamrrqofficial", "natusvincere", "FURIA", "ShopifyRebels", "LOUDgg",
                                            "KRUesports", "Sentinels", "LeviatanGG", "FNATIC", "TeamVitality",
                                            "gentlemates", "DRX_GLOBAL")]

REAL = [
    ("teamrrqofficial", "WELCOME TO THE KINGDOM, RRQ @phoFPS!   Please welcome Mike “pho” Panza as RRQ VALORANT's "
                        "new Assistant Coach for 2027", True),
    ("LOUDgg", "Eles levaram a melhor hoje.  A LOUD Valorant se despede do Red Bull Home Ground por aqui.", True),
    ("KRUesports", "YA ESTÁ EL BRACKET DE #VCTAmericas KICKOFF! \U0001f525  Tenemos que esperar al LCQ para conocer a "
                   "nuestro rival", True),
    ("LeviatanGG", "Oi @MIBR  Nos vemos em breve \U0001f44b  Quoting @ValorantEsports on 2026-12-13 "
                   "(https://x.com/ValorantEsports/status/2132252799338901789): VCT Americas Kickoff bracket", True),
    ("natusvincere", "We close out the season with a 7th-place finish at PGC 2026.  Thank you to the boys for their hard "
                     "work throughout the year and to our fans", False),                                        # PUBG
    ("FURIA", "@LuppiCSGO @yuurih @kscerato 53 segundos caso a primeira partida tenha começado pontualmente", False),
    ("ShopifyRebels", "That's a wrap on Halo Fest \U0001f389 Started the weekend with one goal, ended with a trophy "
                      "\U0001f3c6   #ArmTheRebels", False),
    ("Sentinels", "get you someone that looks at you like oxy looks at cane https://t.co/m2wVMJVU3g", False),
    ("FNATIC", ". @minnyfn is just built different man... https://t.co/qczFp5gfZQ", False),
    # Words other games share. Both "Kickoff" posts were Rocket League; the replay drafted Vitality's as VCT news.
    ("TeamVitality", "C’est la fin de notre aventure Kickoff LAN London \U0001f494\n\nAvec très peu de préparation "
                     "ensemble, ce nouveau roster a déjà montré de très belles choses et posé ses bases pour le reste "
                     "de la saison.", False),
    ("gentlemates", "Vice-Champions du Kick Off Classic !\n\nÇa annonce de très belles choses pour le Major de Paris",
     False),
    ("DRX_GLOBAL", "Happy Moon day \U0001f382\n\n12월 14일인 오늘은 KIWOOM DRX Moon, 장재호 선수의 생일입니다!\nPlease join "
                   "us in wishing KIWOOM DRX Moon a happy birthday! \U0001f973", False),                # Warcraft III
    ("natusvincere", "\U0001f1ec\U0001f1e7 Official broadcast: https://t.co/71M2WMKVX4\n\U0001f4f0 About: "
                     "https://t.co/9QkQvf11Rj", False),
]


def test_org_accounts_keep_valorant_and_roster_tweets_only():
    page = {"tweets": [tweet(h, str(2132300000000000000 + n), text) for n, (h, text, _) in enumerate(REAL)]}
    kept = {i["author"] for i in x.normalize_x([page], ORGS)}
    assert kept == {h for h, _, want in REAL if want}


@pytest.mark.parametrize("text", [t for _, t, want in REAL if not want])
def test_the_same_tweets_from_an_unfiltered_account_are_all_read(text):
    g2 = src("G2VALORANT")                                      # a VALORANT-only account: no filter
    items = x.normalize_x([{"tweets": [tweet("G2VALORANT", "2132305520224833704", text)]}], [g2])
    assert [i["key"] for i in items] == ["x:2132305520224833704"]


def test_a_reply_from_an_org_account_needs_the_words_too():
    rows = [tweet("FURIA", "1", "@lelorena Vocês são sempre bem-vindos!", reply=True),
            tweet("FURIA", "2", "@FalleNCS GG", reply=True)]
    assert [i["key"] for i in x.normalize_x([{"tweets": rows}], ORGS)] == ["x:1"]


def test_the_filter_rows_in_sources_json():
    rows = json.loads((FIXTURES.parent.parent.parent / "data" / "sources.json").read_text())
    filtered = {r["handle"] for r in rows if r.get("filter") == "valorant"}
    assert {"natusvincere", "FURIA", "TeamVitality", "FNATIC", "Sentinels", "XiptoEsports"} <= filtered
    assert not any("val" in h.lower() for h in filtered)        # G2VALORANT, SRVAL, the leagues: every tweet
    # 45, then 13 multi-game team accounts of the 2027 Kickoff teams (roster2 lane, 14 Dec 2026)
    assert len(filtered) == 58 and all(r["tier"] == "official" for r in rows if r.get("filter") == "valorant")
    # xall lane (14 Dec 2026): all-games news outlets are read only for posts that name VALORANT.
    outlets = {r["handle"] for r in rows if r.get("filter") == "valorant_only"}
    assert outlets == {"Sheep_Esports", "SheepEsportsBR", "negitaku", "fistbump_news", "Smurfistcom", "esporincom",
                       "TalkEsport", "E4EQUIP"}
    assert {r.get("filter") for r in rows} == {None, "valorant", "valorant_only"}
    assert all(r["lane"] == "x" and r["tier"] in ("official", "trusted_report") and not r.get("speaker")
               for r in rows if r.get("filter"))


# Sheep Esports and TalkEsport, 7-14 Dec 2026: their roster moves are mostly League of Legends and BGMI.
OTHER_GAMES_MOVES = [
    "[OFFICIAL] Head Coach GrabbZ 🇩🇪 parts ways with Fnatic 🇬🇧 after two years, as announced by the organization",
    "[OFFICIAL] Ackerman 🇦🇷 joins Team Liquid 🇺🇸 as their Support for the 2027 #LCS season, as announced by the org",
    "[SOURCES] XnS 🇹🇷 set to renew with Movistar KOI Fénix 🇪🇸 for the 2027 Season. The Turkish jungler extends his "
    "contract",
    "Jelly has formed a new BGMI team called Team OK after leaving Team Apex Gaming.",
]


def test_an_all_games_outlet_keeps_its_valorant_posts_only():
    sheep = [src("Sheep_Esports", tier="trusted_report", filter="valorant_only")]
    rows = [tweet("Sheep_Esports", "1", "[BREAKING] Watch the first trailer for Riot Games' upcoming VALORANT short "
                                        "film"),
            tweet("Sheep_Esports", "2", "FURIA are the PGL Major Singapore 2026 champions!"),            # CS2
            tweet("Sheep_Esports", "3", "Gumayusi opens up about the hardest year of his career"),       # LoL
            tweet("Sheep_Esports", "4", "[BREAKING] #VCTEMEA Kickoff opens with these four matchups")]
    rows += [tweet("Sheep_Esports", str(10 + i), text) for i, text in enumerate(OTHER_GAMES_MOVES)]
    assert [i["key"] for i in x.normalize_x([{"tweets": rows}], sheep)] == ["x:1", "x:4"]


@pytest.mark.parametrize("text", OTHER_GAMES_MOVES, ids=[t[:24] for t in OTHER_GAMES_MOVES])
def test_a_move_in_another_game_needs_valorant_named_from_an_outlet_not_from_an_org(text):
    assert not x.passes_filter({"filter": "valorant_only"}, text)
    assert x.passes_filter({"filter": "valorant"}, text)          # an org account: triage tells the games apart
    assert x.passes_filter({"filter": "valorant_only"}, text + " #VALORANT")
    assert x.passes_filter({}, text)


def test_game_changers_alone_is_not_valorant_from_an_outlet():
    """Sheep Esports, 10 Dec 2026: League of Legends has a Game Changers scene too."""
    lol = ("[OFFICIAL] Team Vitality 🇫🇷 shut down their League of Legends Game Changers project, Rising Bees, after "
           "more than three years")
    assert not x.passes_filter({"filter": "valorant_only"}, lol)
    assert x.passes_filter({"filter": "valorant"}, lol)                                  # org accounts unchanged
    assert x.passes_filter({"filter": "valorant_only"}, "#VCTGameChangers Championship: the bracket is out")
    assert x.OUTLET_VALORANT.pattern != x.ORG_VALORANT.pattern and "changers" not in x.OUTLET_VALORANT.pattern
