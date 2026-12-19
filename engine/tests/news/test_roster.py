"""roster.py and market.py: names and flags from the real seed rows (seed/roster_*.json)."""
from __future__ import annotations

from news.market import market_line
from news.roster import find_person, find_team, resolve_name, resolve_subjects, stand_in_team, written_flag


def flagged(s):
    return (s["kind"], s["name"], s["flag"], s["verified"], s["team_code"])


def test_seed_roster_loads(seed_people, seed_teams, seed_idx):
    assert len(seed_people) == 539 and len(seed_teams) == 49
    assert len(seed_idx["people"]) == 539


def test_people_resolve_by_handle_alias_case_and_team_tag(seed_idx):
    assert flagged(resolve_name("Boaster", seed_idx)) == ("person", "Boaster", "🇬🇧", True, "FNC")
    assert flagged(resolve_name("boester", seed_idx)) == ("person", "Boaster", "🇬🇧", True, "FNC")
    assert flagged(resolve_name("BOASTER", seed_idx)) == ("person", "Boaster", "🇬🇧", True, "FNC")
    assert flagged(resolve_name("FNC Boaster", seed_idx)) == ("person", "Boaster", "🇬🇧", True, "FNC")
    assert flagged(resolve_name("forsaken", seed_idx)) == ("person", "f0rsakeN", "🇮🇩", True, "PRX")
    assert flagged(resolve_name("Тимофей Хромов", seed_idx)) == ("person", "Chronicle", "🇷🇺", True, "VIT")
    assert flagged(resolve_name("TenZ", seed_idx)) == ("person", "TenZ", "🇨🇦", True, None)
    assert resolve_name("Nobody Here", seed_idx) is None


def test_teams_resolve_with_their_roster_flag(seed_idx):
    assert flagged(resolve_name("Fnatic", seed_idx)) == ("team", "FNATIC", "🇪🇺", True, "FNC")
    assert flagged(resolve_name("KCorp", seed_idx)) == ("team", "Karmine Corp", "🇫🇷", True, "KC")
    assert flagged(resolve_name("Na'Vi", seed_idx)) == ("team", "Natus Vincere", "🇺🇦", True, "NAVI")
    assert flagged(resolve_name("RRQ", seed_idx)) == ("team", "Rex Regum Qeon", "🇮🇩", True, "RRQ")
    # G2 carries the US flag on cards, never the org's German one
    assert flagged(resolve_name("G2", seed_idx)) == ("team", "G2 Esports", "🇺🇸", True, "G2")
    assert find_team("Heretics", seed_idx)["code"] == "TH"


def test_a_person_without_a_verified_flag_keeps_none(seed_idx):
    # Fluctra (M80) has no flag and Shao (NAVI) has no flag in the seed: nothing is guessed
    for name in ("Fluctra", "Shao"):
        s = resolve_name(name, seed_idx)
        assert s["kind"] == "person" and s["flag"] is None and s["verified"] is False
    assert find_person("Rob Moore", seed_idx)["team_code"] == "SEN"


def test_unrostered_names_take_the_flag_written_beside_them(seed_idx):
    post = "Team Nowhere 🇩🇪 sign NewGuy 🇵🇱 for 2027"
    subs = resolve_subjects([{"kind": "person", "name": "NewGuy"}, {"kind": "team", "name": "Team Nowhere"}], seed_idx, post_text=post)
    assert [(s["kind"], s["name"], s["flag"], s["verified"]) for s in subs] == [
        ("person", "NewGuy", "🇵🇱", False), ("team", "Team Nowhere", "🇩🇪", False)]
    assert written_flag("NewGuy", "NewGuy signs") is None
    subs = resolve_subjects([{"kind": "person", "name": "NewGuy"}], seed_idx, post_text="NewGuy signs")
    assert subs[0]["flag"] is None


def test_resolve_subjects_dedupes_and_canonicalises(seed_idx):
    subs = resolve_subjects([{"kind": "person", "name": "boester"}, {"kind": "person", "name": "Boaster"},
                             {"kind": "team", "name": "fnatic"}, {"kind": "team", "name": "FNC"}], seed_idx)
    assert [(s["name"], s["flag"]) for s in subs] == [("Boaster", "🇬🇧"), ("FNATIC", "🇪🇺")]


def test_stand_in_team_needs_one_flagged_roster_team_named_in_the_post(seed_idx):
    assert stand_in_team("PRX Esports", "Paper Rex have signed Jinggg", seed_idx)["code"] == "PRX"
    assert stand_in_team("Team Heretics Valorant", "Team Heretics sign a new IGL", seed_idx)["code"] == "TH"
    # an academy or second side is a different team, never the main roster's flag
    assert stand_in_team("Paper Rex Academy", "Paper Rex sign a player for the academy", seed_idx) is None
    assert stand_in_team("Karmine Corp Blue", "Karmine Corp Blue sign", seed_idx) is None
    assert stand_in_team("Random Org", "nothing rostered here", seed_idx) is None


def test_market_line():
    assert market_line("roster", "SIGNING") == ("Predict roster moves: polymarket.com/esports/valorant/props",
                                                "https://polymarket.com/esports/valorant/props")
    assert market_line("other", "BENCH")[0].startswith("Predict roster moves")
    assert market_line("update", "GAME_UPDATE") == ("Trade on everything VALORANT: polymarket.com/esports/valorant",
                                                    "https://polymarket.com/esports/valorant")
    assert market_line("drama", "REPORT")[0].startswith("Trade on everything VALORANT")


def test_a_written_flag_is_on_the_name_s_own_line():
    """14 Dec: in a list written flag first, the flag after a line break is the next person's, never this one's."""
    from news.roster import written_flag
    listing = "🇹🇷 baha\n🇧🇷 dRKY\nNyanist\n🇹🇷 b0nasera"
    assert [written_flag(n, listing) for n in ("baha", "dRKY", "Nyanist", "b0nasera")] == ["🇹🇷", "🇧🇷", None, "🇹🇷"]
    assert written_flag("autumn", "⬆️ autumn 🇦🇺 (from GE)\n⬆️ xavi8k 🇵🇭 (from GE)") == "🇦🇺"
    assert written_flag("Fire Flux", "🇹🇷 Fire Flux, TESFED") == "🇹🇷"
