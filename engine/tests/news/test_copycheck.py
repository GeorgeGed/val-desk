"""Gates (§4), roster flags (§6) and copy checks (§5) on the n8n fixtures (code/test/code.test.mjs)."""
from __future__ import annotations

from datetime import datetime, timezone

from news import draft
from news._resolve import attribution_for, opener_for
from news.copycheck import check_card, check_copy, first_person_word, without_bullets
from tests.news.conftest import VEQAJ_EVENT, VEQAJ_POST

NOW = datetime(2026, 9, 13, 15, 0, tzinfo=timezone.utc)
GOOD = "NEW 🚨: FNATIC 🇪🇺 have moved Veqaj 🇫🇷 to their inactive roster."


def ready(idx, post, ev, tier="official", author="FNATIC", **cfg):
    item = {"key": "x:1", "lane": "x", "author": author, "url": f"https://x.com/{author}/status/1", "text": post,
            "posted_at": "2026-09-13T14:00:00.000Z"}
    src = {"key": "x:" + author, "kind": "x", "handle": author, "tier": tier}
    return draft.gate_event(dict(ev), item, idx=idx, cfg={"account_handle": "PolymarketVAL", **cfg}, source=src,
                            known_handles=None, now=NOW)


def copy(ctx, tweet):
    return check_copy(tweet, **ctx["copy_kwargs"])


def test_flags_come_from_the_roster_and_build_the_opener_and_names(n8n_idx):
    c = ready(n8n_idx, "FNATIC: " + VEQAJ_POST, VEQAJ_EVENT)
    assert c["hold"] == ""
    assert c["names_with_flags"] == ["FNATIC 🇪🇺", "Veqaj 🇫🇷"]
    assert c["opener"] == "NEW 🚨:" and c["attribution_line"] == ""
    assert c["certainty"] == "confirmed"


def test_reported_stories_get_the_attribution_line(n8n_idx):
    ev = {**VEQAJ_EVENT, "kind": "DEPARTURE", "certainty": "reported", "evidence_quote": "FNATIC decided to not continue with Veqaj"}
    c = ready(n8n_idx, "[LEAK] FNATIC decided to not continue with Veqaj", ev, "trusted_report", "valohabercisi")
    assert c["opener"] == "NEW 🚨:" and c["attribution_line"] == "[@valohabercisi]"


def test_a_trusted_desk_can_never_publish_as_confirmed(n8n_idx):
    ev = {**VEQAJ_EVENT, "kind": "DEPARTURE", "evidence_quote": "FNATIC decided to not continue with Veqaj"}
    c = ready(n8n_idx, "FNATIC decided to not continue with Veqaj", ev, "trusted_report", "RocketBullets")
    assert c["certainty"] == "reported" and c["opener"] == "NEW 🚨:"


def test_unverified_flags_and_unknown_teams_hold(n8n_idx):
    ev = {**VEQAJ_EVENT, "kind": "BENCH", "person": "NoFlag", "team": "Sentinels", "evidence_quote": "Sentinels have benched NoFlag"}
    assert "verified flag" in ready(n8n_idx, "Sentinels have benched NoFlag", ev, "official", "Sentinels")["hold"]
    ev = {**VEQAJ_EVENT, "kind": "SIGNING", "team": "Team Nowhere", "evidence_quote": "Team Nowhere have signed Veqaj"}
    assert ready(n8n_idx, "Team Nowhere have signed Veqaj", ev, "official", "TeamNowhere")["hold"]


def test_good_copy_passes(n8n_idx):
    c = ready(n8n_idx, "FNATIC: " + VEQAJ_POST, VEQAJ_EVENT)
    assert copy(c, GOOD) == (GOOD[:-1], [], [])          # George's headlines carry no full stop (19 Dec 2026)
    assert check_card("OFFICIAL", "VEQAJ", "MOVES TO INACTIVE ROSTER", certainty="confirmed", kind="INACTIVE",
                      expected_subject="Veqaj") == []


def test_copy_without_flags_with_dashes_copied_text_or_generic_cards_never_ships(n8n_idx):
    c = ready(n8n_idx, "FNATIC: " + VEQAJ_POST, VEQAJ_EVENT)
    # A name the desk resolved gets its roster flag in code (19 Dec 2026: every name carries its flag)...
    fixed, notes, problems = copy(c, "NEW 🚨: FNATIC have moved Veqaj to their inactive roster.")
    assert fixed == "NEW 🚨: FNATIC 🇪🇺 have moved Veqaj 🇫🇷 to their inactive roster" and problems == []
    assert "roster flags added: FNATIC 🇪🇺, Veqaj 🇫🇷" in notes
    # ...and a copy that leaves the story's names out still goes back for a rewrite.
    assert copy(c, "NEW 🚨: The team have moved a player to their inactive roster.")[2] == [
        'copy is missing "FNATIC 🇪🇺"', 'copy is missing "Veqaj 🇫🇷"']
    assert copy(c, "NEW 🚨: FNATIC 🇪🇺 have moved Veqaj 🇫🇷 to inactive — big news.")[2] == ["copy contains an en or em dash"]
    lifted = copy(c, "NEW 🚨: FNATIC 🇪🇺 and Veqaj 🇫🇷: after discussions with Veqaj we have decided to move him to the inactive roster.")[2]
    assert any(p.startswith("copy repeats a phrase from the post") for p in lifted)
    assert copy(c, "NEW 🚨: @FNATIC reports: FNATIC 🇪🇺 Veqaj 🇫🇷 inactive")[2] == ["copy is a source wrapper, not original copy"]
    assert check_card("OFFICIAL", "VEQAJ", "VALORANT UPDATE", certainty="confirmed", kind="INACTIVE") == ["card verdict is generic"]
    assert check_card("OFFICIAL", "VEQAJ", "JOINS SENTINELS", certainty="confirmed", kind="INACTIVE")


def test_a_reported_story_worded_as_fact_is_rejected(n8n_idx):
    ev = {**VEQAJ_EVENT, "kind": "DEPARTURE", "certainty": "reported", "evidence_quote": "FNATIC decided to not continue with Veqaj"}
    c = ready(n8n_idx, "[LEAK] FNATIC decided to not continue with Veqaj", ev, "trusted_report", "valohabercisi")
    assert copy(c, "NEW 🚨: FNATIC 🇪🇺 have released Veqaj 🇫🇷.\n\n[@valohabercisi]")[2] == ["reported story is worded as confirmed"]
    good = "NEW 🚨: FNATIC 🇪🇺 are reportedly set to part ways with Veqaj 🇫🇷.\n\n[@valohabercisi]"
    assert copy(c, good)[2] == []


def test_names_and_roles_do_not_count_as_copied_words_but_a_close_paraphrase_is_held(n8n_idx):
    post = ("[SOURCES] Fnatic set to not continue with Head Coach Engh ahead of the 2027 VCT season. "
            "Fnatic are currently exploring options for the position.")
    ev = {**VEQAJ_EVENT, "kind": "DEPARTURE", "person": "Engh", "team": "Fnatic", "person_role": "head_coach",
          "certainty": "reported", "evidence_quote": "Fnatic set to not continue with Head Coach Engh"}
    c = ready(n8n_idx, post, ev, "trusted_report", "Sheep_VALORANT")
    assert c["names_with_flags"] == ["FNATIC 🇪🇺", "ENGH 🇷🇺"]
    rewrite = ("NEW 🚨: FNATIC 🇪🇺 are reportedly parting ways with head coach ENGH 🇷🇺 ahead of the 2027 VCT season. "
               "They are reportedly exploring replacements for the role.\n\n[@Sheep_VALORANT]")
    assert copy(c, rewrite)[2] == []
    para = copy(c, "NEW 🚨: FNATIC 🇪🇺 are reportedly set to not continue with head coach ENGH 🇷🇺 ahead of the 2027 VCT season.\n\n[@Sheep_VALORANT]")[2]
    assert len(para) == 1 and para[0].startswith("copy is a close paraphrase of the post")
    assert draft._banned(para) == ["set to not continue", "to not continue with", "ahead of the 2027"]
    assert draft._banned(["Flickr refused 3 of 8 lookups"]) == []


def test_bullets_become_plain_lines():
    assert without_bullets("NEW 🚨: Pets have arrived\n\n• Players got eggs\n• Not in the patch notes\n\n[@Dust2dk]") == \
        "NEW 🚨: Pets have arrived\n\nPlayers got eggs\n\nNot in the patch notes\n\n[@Dust2dk]"
    assert without_bullets("NEW 🚨: One thing\n- A dash detail\n* A star detail") == "NEW 🚨: One thing\n\nA dash detail\n\nA star detail"
    assert without_bullets("NEW 🚨: Something\n\n18-round magazine") == "NEW 🚨: Something\n\n18-round magazine"


def test_first_person_is_caught_third_person_and_quotes_are_not():
    assert first_person_word("NEW 🚨: I'm LFT and looking for a team (tex 🇺🇸). I'm still contracted to MIBR 🇧🇷.") == "I'm"
    assert first_person_word("NEW 🚨: We are parting ways with our coach.") == "We"
    assert first_person_word("NEW 🚨: tex 🇺🇸 is looking for a team after MIBR 🇧🇷 gave him permission.") is None
    assert first_person_word('NEW 🚨: tex 🇺🇸 says "I want to win" as he looks for a team.') is None
    assert first_person_word("NEW 🚨: The US 🇺🇸 roster is set.") is None


def test_openers_and_attribution():
    assert opener_for("SIGNING", "confirmed", False) == "NEW 🚨:"
    assert opener_for("SIGNING", "reported", False) == "NEW 🚨:"         # round 2: no SOURCES opener
    assert opener_for("REPORT", "rumour", False) == "NEW 🚨:"
    assert opener_for("GAME_UPDATE", "reported", True) == "LEAK 🚨:"
    assert opener_for("GAME_UPDATE", "confirmed", False) == "NEW 🚨:"
    assert attribution_for(certainty="confirmed", tier="official", credited=[], lane="x", source_key="x:FNATIC", author="FNATIC") == ""
    assert attribution_for(certainty="reported", tier="trusted_report", credited=[], lane="x", source_key="x:a", author="RocketBullets") == "[@RocketBullets]"
    assert attribution_for(certainty="reported", tier="trusted_report", credited=["@a", "@b"], lane="x", source_key=None, author="x") == "[@a & @b]"


def test_a_retired_opener_is_swapped_for_new_and_noted(n8n_idx):
    """Round 2, contract 1: "NEW 🚨:" for every card, "LEAK 🚨:" for a datamined leak, nothing else."""
    ev = {**VEQAJ_EVENT, "kind": "DEPARTURE", "certainty": "reported", "evidence_quote": "FNATIC decided to not continue with Veqaj"}
    c = ready(n8n_idx, "[LEAK] FNATIC decided to not continue with Veqaj", ev, "trusted_report", "valohabercisi")
    body = "FNATIC 🇪🇺 are reportedly set to part ways with Veqaj 🇫🇷\n\n[@valohabercisi]"
    for old in ("SOURCES 🚨:", "BREAKING 🚨:", "REPORT 🚨:"):
        fixed, notes, problems = copy(c, f"{old} {body}")
        assert fixed == f"NEW 🚨: {body}" and problems == []
        assert notes == [f'opener "{old}" replaced by "NEW 🚨:"']
    # A leak keeps LEAK; a NEW opener on a leak is still a hard problem (the copy may say Riot announced it).
    assert opener_for("GAME_UPDATE", "reported", True) == "LEAK 🚨:"
    leak = dict(c["copy_kwargs"], kind="GAME_UPDATE", opener="LEAK 🚨:", names_with_flags=[], attribution_line="",
                event={"is_leak": True})
    assert check_copy("NEW 🚨: A new agent has leaked.", **leak)[2] == ['copy must start with "LEAK 🚨:"']


def test_opener_helpers():
    from news._resolve import opener_of, with_opener
    assert opener_of("SOURCES 🚨: FNATIC are reportedly...") == "NEW 🚨:"
    assert opener_of("LEAK 🚨: A new agent") == "LEAK 🚨:" and opener_of("Hand-written caption") == ""
    assert with_opener("SOURCES 🚨: FNATIC 🇪🇺 are reportedly...") == "NEW 🚨: FNATIC 🇪🇺 are reportedly..."
    assert with_opener("NEW 🚨: unchanged") == "NEW 🚨: unchanged"
    assert with_opener("[SOURCES] the source's own label stays") == "[SOURCES] the source's own label stays"
