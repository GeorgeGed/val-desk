"""George's own wording on the news drafts (19 Dec 2026).

He asked the desk to read his @PolymarketVAL posts and write the way he does. From his last month of posts against
the drafts he copied: the headline is one sentence on its own line with no full stop, then one short line per fact;
a roster is a list of names; "reportedly" goes on reports, never on confirmed news or on what someone said on the
record; confirmed news, Riot's own game news and anything a relay account (RocketBullets, VALO2ASIA...) passes on
carry no credit line, and the reporter a relay names is credited instead.
"""
from __future__ import annotations

from datetime import datetime, timezone

import requests

from news import draft
from news._resolve import RELAY_ACCOUNTS, attribution_for, is_relay
from news.copycheck import check_copy, house_style, is_name_line, sentences, without_bullets
from news.prompts import DESK_EDITS, DRAFT_BRIDGE, N8N_WRITE_COPY_MD, WRITE_COPY_MD
from tests.news.conftest import VEQAJ_EVENT, VEQAJ_POST, FakeClaude

NOW = datetime(2026, 9, 13, 15, 0, tzinfo=timezone.utc)


def credit(**kw):
    args = dict(certainty="reported", tier="trusted_report", credited=[], lane="x", source_key="x:a", author="a",
                kind="SIGNING")
    args.update(kw)
    return attribution_for(**args)


# ── the credit line ──────────────────────────────────────────────────────────
def test_confirmed_news_carries_no_credit_but_a_statement_keeps_its_interview():
    assert credit(certainty="confirmed", author="Sheep_VALORANT") == ""
    assert credit(certainty="confirmed", credited=["@teamrrqofficial"], author="RocketBullets") == ""
    assert credit(certainty="confirmed", kind="STATEMENT", author="VALORANT4JP") == "[@VALORANT4JP]"
    assert credit(kind="STATEMENT", author="aloTalksEsports") == "[@aloTalksEsports]"
    assert credit(author="Sheep_VALORANT") == "[@Sheep_VALORANT]"          # a reporter's scoop keeps its reporter


def test_a_relay_account_is_never_the_source():
    assert credit(author="RocketBullets") == ""
    assert credit(author="RocketBullets", credited=["@kuulvibes"]) == "[@kuulvibes]"
    assert credit(author="valo2asia") == ""                                 # any case
    assert credit(author="VCTTracker", credited=["@RocketBullets"]) == ""
    assert credit(author="nandoshowww", credited=["@RocketBullets", "@LionEsportsGG"]) == "[@LionEsportsGG]"
    assert credit(kind="STATEMENT", author="RocketBullets") == ""
    # the setting trustedAggregators adds to the list
    assert credit(author="NewRelay") == "[@NewRelay]"
    assert credit(author="NewRelay", aggregators=["@NewRelay"]) == ""
    assert is_relay("@rocketbullets") and not is_relay("") and "VALO2ASIA" in RELAY_ACCOUNTS


def test_riot_game_news_has_no_credit_but_a_leak_keeps_its_leaker():
    assert credit(kind="GAME_UPDATE", author="valohabercisi") == ""
    assert credit(kind="GAME_UPDATE", author="TalkEsport") == ""
    assert credit(kind="GAME_UPDATE", is_leak=True, author="valohabercisi") == "[@valohabercisi]"


def test_without_a_kind_the_old_rule_stands():
    assert attribution_for(certainty="reported", tier="trusted_report", credited=[], lane="x", source_key="x:a",
                           author="RocketBullets") == "[@RocketBullets]"
    assert attribution_for(certainty="confirmed", tier="official", credited=[], lane="x", source_key="x:a",
                           author="FNATIC", kind="STATEMENT") == ""


# ── layout ───────────────────────────────────────────────────────────────────
def style(text, attribution="", on_record=False):
    return house_style(text, attribution_line=attribution, on_record=on_record)[0]


def test_one_sentence_per_line_and_no_full_stop_on_the_headline():
    # Draft 451 (17 Dec), as George posted it: the headline on its own line.
    d451 = ("NEW 🚨: Weibo Gaming 🇨🇳 and BABYBAY 🇺🇸 are reportedly at a standstill over whether he plays Kick-off. "
            "The organisation wants him on stage, but the coaches and the player do not.\n\n[@LionEsportsGG]")
    assert style(d451, "[@LionEsportsGG]") == (
        "NEW 🚨: Weibo Gaming 🇨🇳 and BABYBAY 🇺🇸 are reportedly at a standstill over whether he plays Kickoff\n\n"
        "The organisation wants him on stage, but the coaches and the player do not.\n\n[@LionEsportsGG]")
    assert style("NEW 🚨: Valyn 🇺🇸 has officially joined Fnatic 🇪🇺.") == "NEW 🚨: Valyn 🇺🇸 has officially joined Fnatic 🇪🇺"
    assert style("NEW 🚨: Mandatory 🇫🇷 have QUALIFIED...") == "NEW 🚨: Mandatory 🇫🇷 have QUALIFIED..."
    assert style("NEW 🚨: Who wins the event? The draw is set.") == "NEW 🚨: Who wins the event?\n\nThe draw is set."


def test_sentences_are_never_cut_inside_a_quote_or_after_an_abbreviation():
    assert sentences('Boaster said "We are ready. We will win." The team agrees.') == [
        'Boaster said "We are ready. We will win."', "The team agrees."]
    assert sentences("Sentinels vs. LOUD opens the event. It starts at 5 PM.") == [
        "Sentinels vs. LOUD opens the event.", "It starts at 5 PM."]
    assert sentences("TenZ has a 0.57 rating. Gen.G won.") == ["TenZ has a 0.57 rating.", "Gen.G won."]
    assert sentences("Miniboo almost dropped 100... What a game.") == ["Miniboo almost dropped 100... What a game."]
    assert sentences("He joins in 2027. marteen stays.") == ["He joins in 2027. marteen stays."]
    assert sentences("The coach is J. Smith now.") == ["The coach is J. Smith now."]
    assert sentences("It runs Jan. 14 to Feb. 7. Tickets sold out.") == ["It runs Jan. 14 to Feb. 7.", "Tickets sold out."]


def test_a_lineup_stays_one_block_of_names():
    # Draft 444 (17 Dec): George posted Aurora's roster as a list, one name per line.
    tweet = ("NEW 🚨: Aurora 🇷🇸 have officially announced their new roster.\n\nDerke 🇫🇮\n- trexx 🇷🇺\nBoo 🇱🇹\n"
             "Rarga 🇷🇺\nd3nZ 🇷🇺\nmepeezy 🇹🇷\n\nJoshRT 🇺🇸 Head Coach")
    assert style(tweet) == ("NEW 🚨: Aurora 🇷🇸 have officially announced their new roster\n\n"
                            "Derke 🇫🇮\ntrexx 🇷🇺\nBoo 🇱🇹\nRarga 🇷🇺\nd3nZ 🇷🇺\nmepeezy 🇹🇷\n\nJoshRT 🇺🇸 Head Coach")
    # Draft 542 (19 Dec): the staff block after a lineup stays a block too.
    assert style("NEW 🚨: AQG 🇨🇳 have QUALIFIED\n\n5CM 🇨🇳\nkoalanoob 🇨🇦\nS1Mon 🇹🇼\n\nSunshine 🇨🇳 Head Coach\n"
                 "ED101 🇨🇳 Staff") == ("NEW 🚨: AQG 🇨🇳 have QUALIFIED\n\n5CM 🇨🇳\nkoalanoob 🇨🇦\nS1Mon 🇹🇼\n\n"
                                       "Sunshine 🇨🇳 Head Coach\nED101 🇨🇳 Staff")
    assert is_name_line("🇵🇱 kamo") and is_name_line("Gentle Mates 🇫🇷 BEAT BBL 🇹🇷")
    assert not is_name_line("He joined NRG 🇺🇸 before the 2025 season.") and not is_name_line("Derke")
    # Two lines are details, not a lineup: a blank line between them, as before.
    assert style("NEW 🚨: Two moves\n\nKeiko 🇬🇧 is BACK\nOXY 🇺🇸 starts") == \
        "NEW 🚨: Two moves\n\nKeiko 🇬🇧 is BACK\n\nOXY 🇺🇸 starts"
    # Everyone else (the clips lane) keeps the old blank line between every line.
    assert without_bullets("Derke 🇫🇮\ntrexx 🇷🇺\nBoo 🇱🇹") == "Derke 🇫🇮\n\ntrexx 🇷🇺\n\nBoo 🇱🇹"


def test_check_copy_keeps_the_lineup_the_model_wrote(n8n_idx):
    # Drafts 444 and 450 (17 Dec, replayed 19 Dec): the model wrote the roster one name per line, and the bullet
    # pass put a blank line between every name. George posts it as one block.
    post = "OFFICIAL: FNATIC have signed Veqaj\n\nVeqaj 🇫🇷\nENGH 🇷🇺\nBoaster 🇬🇧\nkaajak 🇵🇱\nAlfajer 🇹🇷"
    c = ctx(n8n_idx, post, {**SIGNED, "certainty": "confirmed"}, tier="official", author="FNATIC")
    tweet = "NEW 🚨: FNATIC 🇪🇺 have announced their roster\n\nVeqaj 🇫🇷\nENGH 🇷🇺\nBoaster 🇬🇧\nkaajak 🇵🇱\nAlfajer 🇹🇷"
    assert check_copy(tweet, **c["copy_kwargs"]) == (tweet, [], [])
    fixed, notes, _ = check_copy(tweet.replace("\nENGH", "\n- ENGH"), **c["copy_kwargs"])
    assert fixed == tweet and notes == ["bullets removed: each detail on its own line"]


def test_money_and_counts_are_short():
    assert style("NEW 🚨: Riot shared $96 million with teams. That makes $390 million since 2021.") == \
        "NEW 🚨: Riot shared $96M with teams\n\nThat makes $390M since 2021."
    assert style("NEW 🚨: Riot banned 2.5 million accounts this year.") == "NEW 🚨: Riot banned 2.5M accounts this year"


def test_the_credit_line_is_the_one_the_desk_worked_out():
    text, notes = house_style("NEW 🚨: AURORA 🇷🇸 have announced their roster.\n\n[@RocketBullets]",
                              attribution_line="", on_record=False)
    assert text == "NEW 🚨: AURORA 🇷🇸 have announced their roster" and notes == ["credit line [@RocketBullets] removed"]
    text, notes = house_style("NEW 🚨: A move.\n\n[@RocketBullets]", attribution_line="[@kuulvibes]", on_record=False)
    assert text == "NEW 🚨: A move\n\n[@kuulvibes]" and notes == ["credit line [@RocketBullets] replaced by [@kuulvibes]"]
    assert style("NEW 🚨: A move.", "[@kuulvibes]") == "NEW 🚨: A move\n\n[@kuulvibes]"
    assert style("NEW 🚨: A move.\n\n[@kuulvibes]\n\nMore to come.", "[@kuulvibes]") == \
        "NEW 🚨: A move\n\nMore to come.\n\n[@kuulvibes]"
    assert style("NEW 🚨: A move. He joins. [@kuulvibes]", "[@kuulvibes]") == "NEW 🚨: A move\n\nHe joins.\n\n[@kuulvibes]"


def test_what_was_said_on_the_record_is_not_reportedly_said():
    # Draft 372 (16 Dec): "Sacy reportedly says" -> George: "Sacy said".
    text, notes = house_style("NEW 🚨: Sacy 🇧🇷 reportedly says T1 🇰🇷 changed roles.", attribution_line="",
                              on_record=True)
    assert text == "NEW 🚨: Sacy 🇧🇷 says T1 🇰🇷 changed roles" and notes
    assert style("NEW 🚨: He reportedly told teammates he is leaving.", on_record=True) == \
        "NEW 🚨: He reportedly told teammates he is leaving"           # hearsay keeps its hedge
    assert style("NEW 🚨: Sacy reportedly says no.") == "NEW 🚨: Sacy reportedly says no"


# ── the hedge check ──────────────────────────────────────────────────────────
def ctx(idx, post, ev, tier="trusted_report", author="RocketBullets", **cfg):
    item = {"key": "x:1", "lane": "x", "author": author, "url": f"https://x.com/{author}/status/1", "text": post,
            "posted_at": "2026-09-13T14:00:00.000Z"}
    src = {"key": "x:" + author, "kind": "x", "handle": author, "tier": tier}
    return draft.gate_event(dict(ev), item, idx=idx, cfg={"account_handle": "PolymarketVAL", **cfg}, source=src,
                            known_handles=None, now=NOW)


SIGNED = {**VEQAJ_EVENT, "kind": "SIGNING", "action": "signed", "certainty": "reported",
          "evidence_quote": "FNATIC have signed Veqaj"}


def test_a_relay_passing_on_a_fact_is_written_as_fact(n8n_idx):
    c = ctx(n8n_idx, "FNATIC have signed Veqaj for 2027", SIGNED)
    assert c["certainty"] == "reported" and c["attribution_line"] == ""
    tweet = "NEW 🚨: FNATIC 🇪🇺 have signed Veqaj 🇫🇷 for next season"
    assert check_copy(tweet, **c["copy_kwargs"]) == (tweet, [], [])
    # The relay names its reporter: it is the reporter's scoop, credited and worded as reported.
    c = ctx(n8n_idx, "FNATIC have signed Veqaj, per @kuulvibes", {**SIGNED, "credited_sources": ["@kuulvibes"]})
    assert c["attribution_line"] == "[@kuulvibes]"
    fixed, _notes, problems = check_copy(tweet, **c["copy_kwargs"])
    assert fixed == tweet + "\n\n[@kuulvibes]" and problems == ["reported story is worded as confirmed"]
    # Its post says it is a report: still worded as reported.
    c = ctx(n8n_idx, "SOURCES: FNATIC have signed Veqaj", SIGNED)
    assert check_copy(tweet, **c["copy_kwargs"])[2] == ["reported story is worded as confirmed"]
    c = ctx(n8n_idx, "FNATIC HAVE SIGNED VEQAJ?\n\nMore soon", SIGNED)
    assert check_copy(tweet, **c["copy_kwargs"])[2] == ["reported story is worded as confirmed"]
    # The question a relay ends on asks its readers; it does not make the news a report.
    c = ctx(n8n_idx, "FNATIC have signed Veqaj for 2027\n\nThoughts?", SIGNED)
    assert check_copy(tweet, **c["copy_kwargs"]) == (tweet, [], [])
    # A reporter's own post is a report whatever it says.
    c = ctx(n8n_idx, "FNATIC have signed Veqaj for 2027", SIGNED, author="Sheep_VALORANT")
    assert check_copy(tweet, **c["copy_kwargs"])[2] == ["reported story is worded as confirmed"]


def test_a_statement_needs_no_hedge_unless_the_post_is_hearsay(n8n_idx):
    ev = {**VEQAJ_EVENT, "kind": "STATEMENT", "action": "said he wants to stay", "certainty": "reported",
          "evidence_quote": "Veqaj said he wants to stay at FNATIC"}
    c = ctx(n8n_idx, "Veqaj said he wants to stay at FNATIC", ev, author="aloTalksEsports")
    assert c["attribution_line"] == "[@aloTalksEsports]"
    fixed, notes, problems = check_copy("NEW 🚨: Veqaj 🇫🇷 reportedly says he wants to stay at FNATIC 🇪🇺.\n\n"
                                        "[@aloTalksEsports]", **c["copy_kwargs"])
    assert fixed == "NEW 🚨: Veqaj 🇫🇷 says he wants to stay at FNATIC 🇪🇺\n\n[@aloTalksEsports]" and problems == []
    assert notes == ['"reportedly" cut before what was said on the record']
    # A rumour in a post it quotes does not make the interview hearsay (draft 310, cortezia).
    c = ctx(n8n_idx, "Veqaj said he wants to stay at FNATIC\n\nQuoting @RocketBullets on 2026-11-30 "
                     "(https://x.com/RocketBullets/status/1): Veqaj is now rumored to leave", ev, author="aloTalksEsports")
    assert check_copy("NEW 🚨: Veqaj 🇫🇷 says he wants to stay at FNATIC 🇪🇺\n\n[@aloTalksEsports]",
                      **c["copy_kwargs"])[2] == []
    c = ctx(n8n_idx, "Sources: Veqaj said he wants to stay at FNATIC", ev, author="aloTalksEsports")
    assert check_copy("NEW 🚨: Veqaj 🇫🇷 says he wants to stay at FNATIC 🇪🇺\n\n[@aloTalksEsports]",
                      **c["copy_kwargs"])[2] == ["reported story is worded as confirmed"]


def test_a_confirmed_story_may_hedge_a_part_it_does_not_confirm(n8n_idx):
    ev = {**VEQAJ_EVENT, "kind": "DEPARTURE", "action": "left", "evidence_quote": "Veqaj has left FNATIC"}
    c = ctx(n8n_idx, "Veqaj has left FNATIC", ev, tier="official", author="FNATIC")
    ok = "NEW 🚨: Veqaj 🇫🇷 has left FNATIC 🇪🇺\n\nHe is reportedly joining a new team."
    assert check_copy(ok, **c["copy_kwargs"])[2] == []
    bad = "NEW 🚨: Veqaj 🇫🇷 has reportedly left FNATIC 🇪🇺"
    assert check_copy(bad, **c["copy_kwargs"])[2] == ["confirmed story is worded as reported"]


# ── the prompt and the call ──────────────────────────────────────────────────
def test_the_desk_edits_apply_once_each_and_say_his_rules():
    for old, new in DESK_EDITS["write-copy.md"]:
        assert N8N_WRITE_COPY_MD.count(old) == 1 and WRITE_COPY_MD.count(new) == 1
    assert "with no full stop at the end" in WRITE_COPY_MD and 'never "reportedly says"' in WRITE_COPY_MD
    assert "one name per line" in WRITE_COPY_MD and "$96M" in WRITE_COPY_MD
    assert "Two or three short sentences" not in WRITE_COPY_MD
    assert '`source_role` "relay"' in DRAFT_BRIDGE


def test_a_relay_post_is_drafted_without_its_credit(monkeypatch, n8n_idx):
    """Draft 444 (17 Dec): RocketBullets relayed Aurora's roster; George posted it without [@RocketBullets]."""
    item = {"key": "x:44", "lane": "x", "source_key": "x:RocketBullets", "author": "RocketBullets",
            "url": "https://x.com/RocketBullets/status/44", "text": "OFFICIAL: FNATIC have signed Veqaj",
            "posted_at": "2026-09-13T14:00:00.000Z"}
    src = {"key": "x:RocketBullets", "kind": "x", "handle": "RocketBullets", "tier": "trusted_report"}
    verdict = {"key": "x:44", "is_news": True, "reject_reason": "none", "category": "roster", "kind": "SIGNING",
               "certainty": "confirmed", "rumor": False, "score": 80, "reason": "relayed announcement",
               "subjects": [{"kind": "person", "name": "Veqaj"}, {"kind": "team", "name": "FNATIC"}]}
    ev = {k: None for k in draft.EVENT_PROPERTIES}
    ev.update({**SIGNED, "certainty": "confirmed", "background_names": [], "credited_sources": [], "other_teams": [],
               "related_agents": [], "related_weapons": [], "more_events": [], "is_leak": False,
               "game_subject_type": "none", "tweet": "NEW 🚨: FNATIC 🇪🇺 have signed Veqaj 🇫🇷.\n\n[@RocketBullets]",
               "card_kicker": "OFFICIAL", "card_subject": "VEQAJ", "card_verdict": "JOINS FNATIC", "headline": "h",
               "title": "t", "label": "OFFICIAL", "photo_subject": "Veqaj", "second_subject": "FNATIC", "credits": []})
    fake = FakeClaude(draft_story=[ev])
    monkeypatch.setattr(requests, "post", fake)
    cfg = {"draft_model": "claude-sonnet-5-5", "cap_usd": 5.0, "spent_today": 0.0, "account_handle": "PolymarketVAL"}
    copy, _spend, errors = draft.write_draft("k", item, verdict=verdict, idx=n8n_idx, cfg=cfg, source=src, now=NOW,
                                             known_handles=None)
    sent = fake.calls[0]["user"]
    assert sent["source_role"] == "relay" and sent["attribution_line"] == ""
    assert fake.tools() == ["draft_story"] and errors == []
    assert copy["caption"] == "NEW 🚨: FNATIC 🇪🇺 have signed Veqaj 🇫🇷" and copy["source_reply"] == ""
    assert copy["certainty"] == "confirmed" and "credit line [@RocketBullets] removed" in copy["checks"]
    # A post from anyone else is told nothing new.
    fake = FakeClaude(draft_story=[{**ev, "tweet": "NEW 🚨: FNATIC 🇪🇺 have signed Veqaj 🇫🇷"}])
    monkeypatch.setattr(requests, "post", fake)
    item = dict(item, source_key="x:FNATIC", author="FNATIC", text="FNATIC: " + VEQAJ_POST)
    draft.write_draft("k", item, verdict=verdict, idx=n8n_idx, cfg=cfg, now=NOW, known_handles=None,
                      source={"key": "x:FNATIC", "kind": "x", "handle": "FNATIC", "tier": "official"})
    assert "source_role" not in fake.calls[0]["user"]
