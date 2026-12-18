"""Game Changers is out again (George, 14 Dec 2026: "we dont need game changers"; confirmed 18 Dec, when it was 4 of
the 9 held news cards). The narrow name match (news/prefilter.py game_changers), triage, and the posts of 18 Dec."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from news import prefilter, triage
from tests.news.test_triage import verdict

NOW = datetime(2026, 12, 18, 22, tzinfo=timezone.utc)
SPIKE = {"key": "x:THESPIKEBR", "kind": "x", "handle": "THESPIKEBR", "tier": "trusted_report"}
OUT = prefilter.GAME_CHANGERS_OUT


def post(text: str, **kw) -> dict:
    return {"key": "x:1", "lane": "x", "source_key": "x:THESPIKEBR", "author": "THESPIKEBR", "text": text,
            "posted_at": "2026-12-18T15:01:00.000Z", **kw}


def article(title: str, body: str) -> dict:
    return {"key": "rss:1", "lane": "rss", "source_key": "rss:thespike", "author": "THESPIKE.GG", "title": title,
            "text": f"{title}\n{body}", "posted_at": "2026-12-18T15:00:00.000Z"}


# 18 Dec, as posted (cut short): the four held cards' posts and the Cash Cup match-day posts.
GC_POSTS = [
    "🤝 MIBR tem acordo com staff campeã mundial do Game Changers pela KRÜ\n\nConfira todos os detalhes na nossa "
    "reportagem exclusiva ⤵️\nhttps://t.co/6gVF0VrFv2",                                                   # #483
    "🚨 MIBR GC deve contar com bonzitt e Mizu, campeões mundiais pela KRÜ, na comissão técnica de 2027.",  # #485
    "✖️ MIBR decide dispensar conir da lineup inclusiva de VALORANT\n\nSaiba todos os detalhes na nossa reportagem "
    "exclusiva ⤵️ https://t.co/KJKxqnSUhH",                                         # #488: the GC side, unnamed
    "Avengers: Gameday! 🔥\n\nVCT 2026: Game Changers EMEA: Cash Cup 10’da rakibimiz potygabeach.",
    "O MIBR comunicou a saída de Conir da organização\n\nQuoting @MIBR on 2026-12-18 (https://x.com/MIBR/status/"
    "2133970840706273450): Você sempre terá um lugar na nossa história, @conir0! 💙\n\n#MIBRVALGC #VCTGameChangers",
    "Big news for the circuit\n\nQuoting @THESPIKEBR on 2026-12-18 (https://x.com/THESPIKEBR/status/1): 🤝 MIBR tem "
    "acordo com staff campeã mundial do Game Changers pela KRÜ",                                 # the quoted lead
    "G2 Gozen have signed a new player for VCT GC 2027, the team announced on Friday",
    "Xipto GC win the GC Championship after a reverse sweep in the grand final",
    "🚨 GAME CHANGERS: KRÜ Blaze are your 2026 world champions",
    "Riot announce the GameChangers 2027 calendar",
]
NOT_GC = [
    "Tejo's new kit is a game changer for the meta, and every team is picking him",
    "These buffs are game changers. Jett is back in the pro meta this Kickoff",
    # nandoshowww, 18 Dec: LEONES's LCQ final, with Game Changers only in a comparison
    "A 🇲🇽 LEONES é a primeira equipe do LATAM a chegar em uma decisão do tier 2 desde 2023\n\nNo Ascension, apenas "
    "equipes norte-americanas e brasileiras foram finalistas. No Game Changers LCQ Americas, a final sempre foi entre "
    "Brasil e NA.",
    "Saudi teams from the GCC split are through to the Challengers MENA playoffs",
    "the gc is going crazy after FNATIC sign Boaster for the 2027 season",
    "Our GC when FNATIC finally announce the 2027 roster after three weeks of leaks",
    "FNATIC have signed Boaster as their head coach for 2027\n\nHe won Masters Tokyo with the team in 2023 #VCT",
    "FNATIC say they are building an inclusive team culture for the 2027 season",
]


@pytest.mark.parametrize("text", GC_POSTS)
def test_the_circuit_by_name_is_out(text):
    assert prefilter.game_changers(post(text))
    assert prefilter.prefilter(post(text), now=NOW, blocked=[], source=SPIKE) == (False, OUT)


@pytest.mark.parametrize("text", NOT_GC)
def test_never_the_phrase_or_a_passing_mention(text):
    assert not prefilter.game_changers(post(text))


def test_an_article_s_lead_is_its_title_and_first_paragraph():
    # THESPIKE, 18 Dec: the Verno story lists "MIBR GC tem acordo..." under LEIA MAIS; the conir story's title only
    # says "lineup inclusiva", its first paragraph names MIBR GC.
    verno = article("MIBR oficializa saída de Verno do elenco de VALORANT",
                    "Chegou ao fim a passagem de Verno pelo MIBR. Isso porque a organização oficializou a saída.\n"
                    "LEIA MAIS\n* MIBR decide manter Mazino na lineup de VALORANT para 2027\n"
                    "* MIBR GC tem acordo com staff campeã mundial pela KRÜ\n"
                    "Verno, no caso, já havia sido colocado na reserva pelo MIBR há cerca de dois meses.")
    conir = article("MIBR decide dispensar conir da lineup inclusiva de VALORANT",
                    "Depois de renovar com bstrdd, o MIBR GC decidiu dispensar a outra jogadora chilena que fazia "
                    "parte do elenco inclusivo de VALORANT.\nLEIA MAIS\n* KRÜ muda de postura com MIBR")
    assert not prefilter.game_changers(verno) and prefilter.game_changers(conir)
    assert prefilter.game_changers(article("Game Changers 2026: EMEA Cash Cup December results", "Four teams."))


def test_a_team_the_model_calls_a_gc_side():
    text = "MIBR set to sign bonzitt and Mizu as coaches for 2027, per THESPIKEBR sources"
    assert not prefilter.game_changers(post(text))
    assert prefilter.game_changers(post(text), teams=["MIBR GC"])
    assert not prefilter.game_changers(post(text), teams=["MIBR", None, ""])


def test_triage_rejects_a_game_changers_story_whatever_the_model_said(seed_idx):
    text = "MIBR set to sign bonzitt and Mizu as coaches for 2027, per THESPIKEBR sources"
    raw = verdict("x:1", person="bonzitt", team="MIBR GC", kind="SIGNING", certainty="reported", score=60)
    v = triage.finish_verdict(raw, post(text), SPIKE, seed_idx, 40)
    assert (v["is_news"], v["reject_reason"], v["score"], v["others"]) == (False, OUT, 19, [])
    assert "does not cover Game Changers" in v["reason"]
    # the same post about the main roster is news
    main = triage.finish_verdict(dict(raw, team="MIBR"), post(text), SPIKE, seed_idx, 40)
    assert main["is_news"] and main["reject_reason"] == "none"


def test_a_gc_side_s_story_in_a_main_scene_post_gets_no_card(seed_idx):
    text = ("FNATIC have signed Boaster as their head coach for the 2027 season\n\n"
            "Elsewhere, MIBR GC have signed Mizu as their assistant coach")
    other = {"kind": "SIGNING", "person": "Mizu", "team": "MIBR GC", "action": "signs Mizu", "new": True}
    raw = verdict("x:1", person="Boaster", team="FNATIC", kind="COACH_CHANGE", other_stories=[other])
    v = triage.finish_verdict(raw, post(text), SPIKE, seed_idx, 40)
    assert v["is_news"] and v["others"] == []
    kept = triage.finish_verdict(dict(raw, other_stories=[dict(other, team="LOUD")]),
                                 post(text.replace("MIBR GC", "LOUD")), SPIKE, seed_idx, 40)
    assert [o["team"] for o in kept["others"]] == ["LOUD"]
