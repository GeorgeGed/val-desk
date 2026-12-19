"""Team names the way George writes them, and the roster's flag on every name the copy uses (19 Dec 2026).

Draft 372 named TenZ and iZu with no flag: the desk only checked the names the model declared. Now every roster
player or team the copy names carries the roster's flag, never a guessed one, and the copy writes a team the way
George does in his posts (Team Liquid -> Liquid) while the roster, matching and photos keep the full name.
"""
from __future__ import annotations

from datetime import datetime, timezone

import requests

from news import draft
from news.copycheck import TEAM_DISPLAY, check_copy, display_names, with_display_names
from news.roster import build_roster_index, find_team
from tests.news.conftest import FakeClaude

NOW = datetime(2026, 12, 19, 15, 0, tzinfo=timezone.utc)
PEOPLE = [
    {"handle": "TenZ", "flag": "🇨🇦", "flag_verified": True, "team_code": "T1"},
    {"handle": "iZu", "flag": "🇰🇷", "flag_verified": True, "team_code": "T1"},
    {"handle": "Sacy", "flag": "🇧🇷", "flag_verified": True, "team_code": "T1"},
    {"handle": "signed", "flag": "🇳🇿", "flag_verified": True, "team_code": "EDG"},
    {"handle": "Neon", "flag": "🇦🇷", "flag_verified": True, "team_code": "LEV"},
    {"handle": "kamo", "flag": "🇵🇱", "flag_verified": True, "team_code": "TL"},
    {"handle": "nAts", "flag": "🇷🇺", "flag_verified": True, "team_code": "TL"},
    {"handle": "Kicks", "flag": "🇪🇪", "flag_verified": True, "team_code": "TL"},
    {"handle": "BuZz", "flag": "🇰🇷", "flag_verified": True, "team_code": "T1"},
    {"handle": "BuZz", "flag": "🇺🇸", "flag_verified": True, "team_code": "SEN"},
    {"handle": "XyZ", "flag": "🇫🇷", "flag_verified": False, "team_code": "T1"},
    {"handle": "MaKo", "flag": "🇰🇷", "flag_verified": True, "team_code": "DRX"},
    {"handle": "MaKo", "flag": "🇰🇷", "flag_verified": True, "team_code": None},
    {"handle": "JoNo", "flag": "🇯🇵", "flag_verified": True, "team_code": "T1"},
    {"handle": "JoNo", "flag": None, "flag_verified": False, "team_code": None},
]
TEAMS = [
    {"code": "T1", "name": "T1", "aliases": ["T One"], "flag": "🇰🇷"},
    {"code": "TL", "name": "Team Liquid", "aliases": ["Liquid"], "flag": "🇳🇱"},
    {"code": "G2", "name": "G2 Esports", "aliases": ["G2"], "flag": "🇺🇸"},
    {"code": "MIBR", "name": "MIBR", "aliases": ["Made in Brazil"], "flag": "🇧🇷"},
    {"code": "SEN", "name": "Sentinels", "aliases": ["Sen"], "flag": "🇺🇸"},
    {"code": "TS", "name": "Team Secret", "aliases": ["Secret"], "flag": "🇵🇭"},
    {"code": "RRQ", "name": "Rex Regum Qeon", "aliases": ["RRQ"], "flag": "🇮🇩"},
    {"code": "URS", "name": "Unsettled Resentment", "aliases": ["UR"], "flag": "🇨🇳"},
]


def idx():
    return build_roster_index([dict(p) for p in PEOPLE], [dict(t) for t in TEAMS])


def cc(tweet, post, names=(), extras=(), kind="REPORT", attribution=""):
    return check_copy(tweet, idx=idx(), subjects=[], certainty="confirmed", kind=kind, credits=[], poster="T1",
                      post_text=post, account_handle="PolymarketVAL", opener="NEW 🚨:", names_with_flags=list(names),
                      attribution_line=attribution, extra_names_with_flags=list(extras), tier="official")


# ── flags ────────────────────────────────────────────────────────────────────
SACY_POST = ('🇧🇷 Sacy sobre mudanças de funções da 🇰🇷 T1 durante o RBHG:\n\n"Eu já ia jogar com essas funções '
             '[TenZ controlador; iZu flex, etc]. Não nesse bootcamp, mas é parte do processo."')


def test_every_roster_name_in_the_copy_carries_its_flag():
    # Draft 372 (16 Dec, replayed 19 Dec): George posted "the switch for TenZ 🇨🇦 to controller".
    fixed, notes, problems = cc("NEW 🚨: Sacy 🇧🇷 says T1 🇰🇷 moved TenZ to controller and iZu to flex after RBHG",
                                SACY_POST, names=["Sacy 🇧🇷", "T1 🇰🇷"], kind="STATEMENT")
    assert fixed == "NEW 🚨: Sacy 🇧🇷 says T1 🇰🇷 moved TenZ 🇨🇦 to controller and iZu 🇰🇷 to flex after RBHG"
    assert "roster flags added: TenZ 🇨🇦, iZu 🇰🇷" in notes and problems == []
    # Once is enough: a later mention keeps its plain name, as George's "He says marteen was..."
    fixed = cc("NEW 🚨: TenZ 🇨🇦 moves to controller\n\nTenZ played duelist before.", "TenZ moves to controller")[0]
    assert fixed == "NEW 🚨: TenZ 🇨🇦 moves to controller\n\nTenZ played duelist before."


def test_a_name_that_is_also_a_word_needs_the_post_to_flag_it():
    post = "Riot: Neon is getting a nerf. EDG have signed a new player."
    tweet = "NEW 🚨: Riot says Neon is getting a nerf\n\nEDG have signed a new player."
    assert cc(tweet, post)[0] == tweet                         # the agent, and the verb: no flags
    assert cc("NEW 🚨: Neon has renewed with LEVIATÁN", "Neon 🇦🇷 renews with LEVIATÁN")[0] == \
        "NEW 🚨: Neon 🇦🇷 has renewed with LEVIATÁN"
    # A name the post never writes is not this story's name.
    assert cc("NEW 🚨: TenZ moves to controller", "T1 change roles")[0] == "NEW 🚨: TenZ moves to controller"


def test_quotes_credits_handles_and_other_teams_are_left_alone():
    tweet = 'NEW 🚨: Sacy 🇧🇷 says "TenZ is our controller now"\n\n[@TenZ]'
    assert cc(tweet, SACY_POST, names=["Sacy 🇧🇷"], kind="STATEMENT", attribution="[@TenZ]")[0] == tweet
    assert cc("NEW 🚨: MIBR GC have signed a new player", "MIBR GC sign a new player")[0] == \
        "NEW 🚨: MIBR GC have signed a new player"
    assert cc("NEW 🚨: MIBR have signed a new player", "MIBR sign a new player")[0] == \
        "NEW 🚨: MIBR 🇧🇷 have signed a new player"
    buffs = "NEW 🚨: Riot says Sentinels and Controllers get buffs next year"
    assert cc(buffs, "Sentinels and Controllers get buffs")[0] == buffs          # the agent class
    assert cc("NEW 🚨: Sentinels have won the event", "Sentinels win")[0] == "NEW 🚨: Sentinels 🇺🇸 have won the event"
    # An alias that is a word ("Secret") needs the post to write it with a flag.
    secret = "NEW 🚨: Secret talks continue"
    assert cc(secret, "Secret talks continue with Team Secret")[0] == secret


def test_a_name_that_runs_on_or_an_agent_class_gets_no_flag():
    # 19 Dec scan of 184 stored drafts: "UR Esports" is not the roster's UR (Unsettled Resentment).
    ur = "NEW 🚨: Any Questions and UR Esports play for the other spot"
    assert cc(ur, "Any Questions and UR Esports will face off")[0] == ur
    # A patch story's Sentinels are the agent class, even on a line that names no other class.
    patch = "NEW 🚨: Riot says Sentinels are getting changes in the next update"
    assert cc(patch, "Patch 12.0: Sentinels get buffs across the board")[0] == patch
    # A Japanese post still names RRQ ("RRQが出場").
    assert cc("NEW 🚨: QTD and RRQ are entered", "QTD / RRQが出場")[0] == "NEW 🚨: QTD and RRQ 🇮🇩 are entered"


def test_never_a_guessed_flag():
    # Two people called BuZz with different flags: only the story's team can say which one this is.
    assert cc("NEW 🚨: BuZz is back", "BuZz is back")[0] == "NEW 🚨: BuZz is back"
    assert cc("NEW 🚨: T1 🇰🇷 bring BuZz back", "T1 bring BuZz back", names=["T1 🇰🇷"])[0] == \
        "NEW 🚨: T1 🇰🇷 bring BuZz 🇰🇷 back"
    # A flag the roster has not verified is not used.
    assert cc("NEW 🚨: XyZ joins T1 🇰🇷", "XyZ joins T1", names=["T1 🇰🇷"])[0] == "NEW 🚨: XyZ joins T1 🇰🇷"
    # Namesakes who carry the same flag are no doubt; a namesake with no flag on record is.
    assert cc("NEW 🚨: MaKo is back", "MaKo is back")[0] == "NEW 🚨: MaKo 🇰🇷 is back"
    assert cc("NEW 🚨: JoNo is back", "JoNo is back")[0] == "NEW 🚨: JoNo is back"
    assert cc("NEW 🚨: T1 🇰🇷 bring JoNo back", "T1 bring JoNo back", names=["T1 🇰🇷"])[0] == \
        "NEW 🚨: T1 🇰🇷 bring JoNo 🇯🇵 back"


def test_where_the_flag_sits():
    # A possessive takes it after the 's, as George writes "Derke's 🇫🇮 team" (9 of 9 drafts with "T1 🇰🇷's" rewritten).
    fixed, _notes, problems = cc("NEW 🚨: T1 🇰🇷's new roles start with TenZ's move", SACY_POST, names=["T1 🇰🇷"])
    assert fixed == "NEW 🚨: T1's 🇰🇷 new roles start with TenZ's 🇨🇦 move" and problems == []
    # In a list, first when the other names have theirs first ("🇵🇱 kamo"), else after.
    post = "Liquid roster:\n🇵🇱 kamo\n🇷🇺 nAts\n🇪🇪 Kicks"
    fixed = cc("NEW 🚨: Liquid 🇳🇱 have announced their roster\n\n🇵🇱 kamo\n🇷🇺 nAts\nKicks", post,
               names=["Team Liquid 🇳🇱"])[0]
    assert fixed == "NEW 🚨: Liquid 🇳🇱 have announced their roster\n\n🇵🇱 kamo\n🇷🇺 nAts\n🇪🇪 Kicks"
    fixed = cc("NEW 🚨: Liquid 🇳🇱 have announced their roster\n\nkamo 🇵🇱\nnAts 🇷🇺\nKicks", post,
               names=["Team Liquid 🇳🇱"])[0]
    assert fixed == "NEW 🚨: Liquid 🇳🇱 have announced their roster\n\nkamo 🇵🇱\nnAts 🇷🇺\nKicks 🇪🇪"
    # Every lineup entry carries its flag even when a sentence already gave it, and the other way round, as George's
    # "Kicks 🇪🇪 is reportedly close ... Kicks 🇪🇪" (sentences: the first mention only, 34 of his posts to 15).
    fixed = cc("NEW 🚨: Kicks 🇪🇪 rejoins Liquid 🇳🇱\n\nkamo 🇵🇱\nnAts 🇷🇺\nKicks", post, names=["Team Liquid 🇳🇱"])[0]
    assert fixed == "NEW 🚨: Kicks 🇪🇪 rejoins Liquid 🇳🇱\n\nkamo 🇵🇱\nnAts 🇷🇺\nKicks 🇪🇪"
    fixed = cc("NEW 🚨: Kicks rejoins Liquid 🇳🇱\n\nkamo 🇵🇱\nnAts 🇷🇺\nKicks 🇪🇪", post, names=["Team Liquid 🇳🇱"])[0]
    assert fixed == "NEW 🚨: Kicks 🇪🇪 rejoins Liquid 🇳🇱\n\nkamo 🇵🇱\nnAts 🇷🇺\nKicks 🇪🇪"
    # Bullets go, and two names short of a flag in a flag-first list both get theirs first.
    fixed = cc("NEW 🚨: Liquid 🇳🇱 have announced their roster\n\n- 🇵🇱 kamo\n- nAts\n- Kicks", post,
               names=["Team Liquid 🇳🇱"])[0]
    assert fixed == "NEW 🚨: Liquid 🇳🇱 have announced their roster\n\n🇵🇱 kamo\n🇷🇺 nAts\n🇪🇪 Kicks"


# ── team names ───────────────────────────────────────────────────────────────
def test_teams_are_written_the_way_george_writes_them():
    assert display_names(["Team Liquid 🇳🇱", "Veqaj 🇫🇷", "G2 Esports 🇺🇸", "AURORA 🇷🇸", "Team Heretics 🇪🇸"]) == \
        ["Liquid 🇳🇱", "Veqaj 🇫🇷", "G2 🇺🇸", "Aurora 🇷🇸", "Team Heretics 🇪🇸"]
    fixed, notes, problems = cc("NEW 🚨: Team Liquid 🇳🇱 have signed kamo 🇵🇱", "Team Liquid sign kamo",
                                names=["Team Liquid 🇳🇱", "kamo 🇵🇱"])
    assert fixed == "NEW 🚨: Liquid 🇳🇱 have signed kamo 🇵🇱" and problems == []
    assert "team names as George writes them: Team Liquid -> Liquid" in notes
    # Not inside a quote, not the credit line, not another team ("Team Liquid Brazil").
    for text in ('NEW 🚨: kamo 🇵🇱 says "Team Liquid is home"', "NEW 🚨: Team Liquid Brazil sign a player",
                 "NEW 🚨: A move\n\n[Team Liquid]", "NEW 🚨: G2 Esports Gozen sign a player",
                 "NEW 🚨: G2 Esports gc sign a player", "NEW 🚨: @TeamLiquid confirm it"):
        assert with_display_names(text) == (text, [])


def test_the_short_names_are_his_and_still_find_the_team(seed_idx):
    # Only names he writes: never a rule. Any Questions Gaming stays whole ("Gaming" is how it broke on 19 Dec).
    assert "Any Questions Gaming" not in TEAM_DISPLAY and "Team Heretics" not in TEAM_DISPLAY
    assert all(short.lower() not in ("gaming", "esports", "team") for short in TEAM_DISPLAY.values())
    # The short name finds the same roster team, so an event that uses it still matches.
    for full, short in TEAM_DISPLAY.items():
        team = find_team(full, seed_idx)
        if team:
            assert (find_team(short, seed_idx) or {}).get("code") == team.get("code"), (full, short)


def test_the_writer_is_given_his_names_and_the_desk_keeps_the_full_one(monkeypatch):
    item = {"key": "x:9", "lane": "x", "source_key": "x:TeamLiquid", "author": "TeamLiquid",
            "url": "https://x.com/TeamLiquid/status/9", "text": "Team Liquid have signed kamo for 2027",
            "posted_at": "2026-12-19T14:00:00.000Z"}
    src = {"key": "x:TeamLiquid", "kind": "x", "handle": "TeamLiquid", "tier": "official"}
    verdict = {"key": "x:9", "is_news": True, "reject_reason": "none", "category": "roster", "kind": "SIGNING",
               "certainty": "confirmed", "rumor": False, "score": 80, "reason": "official signing",
               "subjects": [{"kind": "person", "name": "kamo"}, {"kind": "team", "name": "Team Liquid"}]}
    ev = {k: None for k in draft.EVENT_PROPERTIES}
    ev.update({"is_news": True, "reject_reason": "none", "kind": "SIGNING", "person": "kamo", "person_role": "player",
               "team": "Team Liquid", "action": "signed", "certainty": "confirmed",
               "evidence_quote": "Team Liquid have signed kamo", "background_names": [], "credited_sources": [],
               "other_teams": [], "related_agents": [], "related_weapons": [], "more_events": [], "is_leak": False,
               "game_subject_type": "none", "tweet": "NEW 🚨: Team Liquid 🇳🇱 have signed kamo 🇵🇱 for 2027",
               "card_kicker": "OFFICIAL", "card_subject": "KAMO", "card_verdict": "JOINS TEAM LIQUID",
               "headline": "h", "title": "t", "label": "OFFICIAL", "photo_subject": "kamo",
               "second_subject": "Team Liquid", "credits": []})
    fake = FakeClaude(draft_story=[ev])
    monkeypatch.setattr(requests, "post", fake)
    cfg = {"draft_model": "claude-sonnet-5-5", "cap_usd": 5.0, "spent_today": 0.0, "account_handle": "PolymarketVAL"}
    copy, _spend, errors = draft.write_draft("k", item, verdict=verdict, idx=idx(), cfg=cfg, source=src, now=NOW,
                                             known_handles=None)
    assert "Liquid 🇳🇱" in fake.calls[0]["user"]["names_with_flags"]
    assert errors == [] and copy["caption"] == "NEW 🚨: Liquid 🇳🇱 have signed kamo 🇵🇱 for 2027"
    assert copy["event"]["team"] == "Team Liquid" and "Team Liquid 🇳🇱" in copy["names_with_flags"]


# ── 19 Dec redraws ───────────────────────────────────────────────────────────
def test_a_team_written_in_another_case_is_still_that_team(seed_idx):
    # Draft 494, redrawn 19 Dec: the post lists "Fnatic", the roster's name is FNATIC (alias "Fnatic"), and the
    # copy's Fnatic was the one team left without its flag.
    post = "Sen City Classic 2026: times, jogos, formato e mais\nTimes do Sen City Classic 2026\nSentinels\nFnatic\n100 Thieves\nLOUD"
    fixed, notes, _ = check_copy(
        "NEW 🚨: The SEN City Classic 2026 runs December 18 to 20 in Los Angeles with Sentinels, Fnatic, 100 Thieves and LOUD",
        idx=seed_idx, subjects=[], certainty="confirmed", kind="REPORT", credits=[], poster="THESPIKEGG",
        post_text=post, account_handle="PolymarketVAL", opener="NEW 🚨:", names_with_flags=[], attribution_line="",
        tier="official")
    fnc = find_team("FNATIC", seed_idx)["flag"]                    # the roster's (George's 🇪🇺 call, 19 Dec)
    assert fixed == ("NEW 🚨: The SEN City Classic 2026 runs December 18 to 20 in Los Angeles with Sentinels 🇺🇸, "
                     f"Fnatic {fnc}, 100 Thieves 🇺🇸 and LOUD 🇧🇷")
    assert f"Fnatic {fnc}" in next(n for n in notes if n.startswith("roster flags added"))
    # an alias that is not the name in another case still needs the post's flag ("Sen" is a word too)
    assert "Sen 🇺🇸" not in cc("NEW 🚨: Sen are back", "Sentinels are back")[0]


def test_a_name_ending_in_s_takes_its_flag_after_the_apostrophe():
    # George: "Sentinels' 🇺🇸 new team went 50-22", "100 Thieves' current roster"
    fixed = cc("NEW 🚨: Sentinels' new team won its first match", "The new Sentinels roster has won a match")[0]
    assert fixed == "NEW 🚨: Sentinels' 🇺🇸 new team won its first match"
    fixed, _, problems = cc("NEW 🚨: Sentinels' 🇺🇸 new team won its first match", "Sentinels won a match",
                            names=["Sentinels 🇺🇸"])
    assert fixed == "NEW 🚨: Sentinels' 🇺🇸 new team won its first match" and problems == []
