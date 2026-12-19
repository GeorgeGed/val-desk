"""Intake phase 8: an official marker opening a line ("[OFFICIAL]", "OFFICIAL:") counts in Spanish, Portuguese, French
and Turkish too (news/_validate.py OFFICIAL_MARKERS; triage and gate 13 use it). The posts are the desk's own of 16 Dec:
Smurfistcom's Team Liquid roster and nandoshowww's Kickoff Americas field."""
from __future__ import annotations

import unicodedata

import pytest

from news import triage
from news._validate import _OFFICIAL_RELAY, check_event
from tests.news.test_own_announcement import NOW, event
from tests.news.test_triage import item, verdict

SMURF = ("🐴 RESMİ: Team Liquid, VCT 2027 kadrosunu duyurdu.  \n\nKadro hakkındaki düşünceleriniz neler? "
         "https://t.co/NB4cIYuV9M")
NANDO = ("🚨OFICIAL: AS 12 EQUIPES QUE VÃO DISPUTAR O KICKOFF AMERICAS 2027 ESTÃO DEFINIDAS:\n\n🇧🇷 LOUD\n🇧🇷 MIBR\n"
         "🇧🇷 FURIA")
NEWS = {"key": "x:Smurfistcom", "kind": "x", "handle": "Smurfistcom", "tier": "trusted_report"}


@pytest.mark.parametrize("text", [
    SMURF, NANDO, "RESMI: x", "Resmi: x", "resmi: x", "resmî: x", "RESMÎ: x", "[RESMİ] x", "RESMİ : x", "resmı: x",
    unicodedata.normalize("NFD", "RESMİ: x"), unicodedata.normalize("NFD", "resmî: x"),
    "[OFICIAL] x", "Oficial: x", "OFFICIEL : x", "[Officiel] x", "OFFICIAL: x", "[OFFICIAL] x", "OFFİCİAL: x",
    "A first line\n🚨 OFICIAL: the second line"])
def test_the_markers_in_each_language(text):
    assert _OFFICIAL_RELAY.search(text)


@pytest.mark.parametrize("text", [
    "🇹🇷 FUT, yeni kadrosuyla ilk resmi maçında TESFED turnuvasına", "RESMİYET: x", "OFICIALMENTE: x",
    "C'est officiel, @TeamHeretics a complété son roster", "FUUU OFICIALMENTE NA KEYD", "Officially a free agent!",
    "Team official: x", "Our new RRQ VALORANT Gaming House in Jakarta officially opens"])
def test_a_word_in_a_sentence_is_no_marker(text):
    assert not _OFFICIAL_RELAY.search(text)


def test_triage_keeps_a_relayed_official_post_confirmed(seed_idx):
    raw = verdict("x:1", kind="SIGNING", certainty="confirmed", team="Team Liquid", score=60)
    for text in (SMURF, NANDO):
        it = item("x:1", "x:Smurfistcom", text, lang="tr")
        assert triage.finish_verdict(raw, it, NEWS, seed_idx, 40)["certainty"] == "confirmed", text[:20]
    plain = item("x:1", "x:Smurfistcom", SMURF.replace("RESMİ: ", ""), lang="tr")
    assert triage.finish_verdict(raw, plain, NEWS, seed_idx, 40)["certainty"] == "reported"


def test_gate_13_confirms_a_reporter_relaying_an_official_post(seed_idx):
    ev = event(kind="REPORT", person=None, person_role="none", team="Team Liquid", certainty="reported",
               action="announced their VCT 2027 roster", evidence_quote="Team Liquid, VCT 2027 kadrosunu duyurdu",
               credited_sources=[])

    def gate(text):
        return check_event(ev, title="", body=text, tier="trusted_report", author="Smurfistcom", lane="x",
                           url="https://x.com/Smurfistcom/status/1", speaker=None, speaker_team=None,
                           posted_at="2026-12-14T01:00:00.000Z", now=NOW, blocked=[], known_handles=[])
    out = gate(SMURF)
    assert out["outcome"] == "continue" and out["certainty"] == "confirmed", out["reason"]
    assert out["certainty_note"] == "official announcement relayed by a trusted reporter"
    assert gate(SMURF.replace("RESMİ: ", ""))["certainty"] == "reported"
