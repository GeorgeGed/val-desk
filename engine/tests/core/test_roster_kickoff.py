"""The 2027 Kickoff roster (roster2 lane, 14 Dec 2026): new teams, the off-season moves, and the rules that must
not move with them. Reads engine/data, not the frozen n8n seed the news tests use."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from desk import results
from news import eventteams, lptransfers, triage
from news import roster as news_roster

DATA = Path(__file__).resolve().parents[2] / "data"

# code: (name, flag, region, tier) — flags are each team's Liquipedia |location= (the org's country), except
# Mix My Miks, which has no Liquipedia page and says "europe" on its own X profile
NEW_TEAMS = {
    "MDR": ("Mandatory", "🇫🇷", "emea", "kickoff"),
    "FCB": ("Barça eSports", "🇪🇸", "emea", "kickoff"),
    "MMM": ("Mix My Miks", "🇪🇺", "emea", "kickoff"),
    "GS": ("Galatasaray Esports", "🇹🇷", "emea", "kickoff"),
    "2G": ("2GAME Esports", "🇧🇷", "americas", "kickoff"),
    "QTD": ("QT DIG∞", "🇯🇵", "pacific", "kickoff"),
    "CR": ("Crazy Raccoon", "🇯🇵", "pacific", "partner"),
    "GAM": ("GAM Esports", "🇻🇳", "pacific", "partner"),
    "WBG": ("Weibo Gaming", "🇨🇳", "china", "partner"),
    "NOVA": ("Nova Esports", "🇭🇰", "china", "partner"),
}
# still playing for an open Kickoff slot on 14 Dec (LATAM final, the Americas and Pacific Last Chance Qualifiers,
# China's Omega slots): on the roster with their own tier, so they count for nothing a partner counts for. Elevate
# is 🇧🇷, not the org's 🇺🇸: George's call of 18 Dec (news/roster.py TEAM_FLAG_CALLS, as for G2's 🇺🇸)
CONTENDERS = {
    "9Z": ("9z Team", "🇦🇷", "americas"), "YFP": ("YFP", "🇺🇸", "americas"), "ELV": ("Elevate", "🇧🇷", "americas"),
    "SHP": ("Sharper Esports", "🇹🇭", "pacific"), "RNTX": ("Revenant XSpark", "🇮🇳", "pacific"),
    "AQ": ("Any Questions Gaming", "🇨🇳", "china"), "URS": ("Unsettled Resentment", "🇨🇳", "china"),
}
# 2026 VCT league teams (Liquipedia VCT/2026/<region> League/Kickoff) and the 2027 partners and guests
PARTNERS = {"100T", "C9", "NV", "EG", "FUR", "G2", "KRU", "LOUD", "LEV", "MIBR", "NRG", "SEN",
            "BBL", "FUT", "FNC", "GX", "M8", "KC", "NAVI", "PCF", "TH", "TL", "VIT",
            "DRX", "DFM", "FS", "GEN", "GE", "NS", "PRX", "RRQ", "T1", "TS", "VARREL", "ZETA",
            "AG", "BLG", "DRG", "EDG", "FPX", "JDG", "TYL", "TEC", "TE", "WOL", "XLG",
            "CR", "GAM", "WBG", "NOVA"}


def _load(name: str):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def teams() -> list[dict]:
    return _load("roster_teams.json")


@pytest.fixture(scope="module")
def people() -> list[dict]:
    return _load("roster_people.json")


@pytest.fixture(scope="module")
def idx(people, teams):
    return news_roster.build_roster_index(people, teams)


# ── teams ─────────────────────────────────────────────────────────────────────
def test_new_kickoff_teams_resolve_with_their_flags(idx):
    for code, (name, flag, region, tier) in NEW_TEAMS.items():
        row = news_roster.find_team(name, idx)
        assert row is not None and row["code"] == code, name
        assert (row["flag"], row["region"], row["tier"]) == (flag, region, tier), name
        assert news_roster.find_team(code, idx) is row
        for alias in row.get("aliases") or []:
            assert news_roster.find_team(alias, idx) is row, (code, alias)
    assert news_roster.find_team("Barca Esports", idx)["code"] == "FCB"        # Riot's spelling
    assert news_roster.find_team("QT DIG", idx)["code"] == "QTD"


def test_contenders_are_on_the_roster_with_their_own_tier(idx):
    for code, (name, flag, region) in CONTENDERS.items():
        row = news_roster.find_team(name, idx)
        assert row is not None and row["code"] == code, name
        assert (row["flag"], row["region"], row["tier"]) == (flag, region, "contender"), name
    assert news_roster.find_team("UR", idx)["code"] == "URS"                 # Liquipedia's short name
    assert news_roster.find_team("9z", idx)["code"] == "9Z"


def test_new_names_stay_out_of_ordinary_words(idx):
    """Codes are matched as written and names in any case when they have a space: no "UR" code, and no
    "Weibo", "Any Questions" or "Your Favorite Player" alias, so these sentences name no team."""
    names = lambda text: [t["code"] for t in eventteams.teams_in_text(text, idx)]
    assert names("UR GOING TO LOVE THIS ONE") == []
    assert names("Any questions? Who is your favorite player?") == []
    assert names("EDG announced it on Weibo") == ["EDG"]
    assert names("Mandatory vs Galatasaray opens the EMEA Kickoff") == ["MDR", "GS"]


def test_every_team_has_a_tier_a_flag_and_a_unique_code(teams):
    codes = [t["code"] for t in teams]
    assert len(codes) == len(set(codes))
    for t in teams:
        assert t.get("tier") in news_roster.TEAM_TIERS, t["code"]
        assert t.get("flag"), t["code"]
    assert {t["code"] for t in teams if t["tier"] == "partner"} == PARTNERS


def test_existing_rows_keep_their_order_and_codes(teams):
    """The roster index keeps the first row, so the 50 rows from before stay first and keep their codes."""
    assert [t["code"] for t in teams[:3]] == ["100T", "AG", "BBL"] and teams[49]["code"] == "ZETA"
    assert all(t["code"] not in NEW_TEAMS for t in teams[:50])
    assert not set(NEW_TEAMS) & triage.FAMOUS_TEAM_CODES


def test_is_partner_reads_the_tier_and_defaults_to_partner():
    assert news_roster.is_partner({"code": "T1", "tier": "partner"})
    assert news_roster.is_partner({"code": "OLD"})                  # rows written before the field existed
    assert not news_roster.is_partner({"code": "MDR", "tier": "kickoff"})
    assert not news_roster.is_partner({"code": "YFP", "tier": "contender"})
    assert not news_roster.is_partner(None)


# ── results: a Kickoff qualifier on the roster does not open tier 2 ───────────
def test_tier_two_event_with_kickoff_teams_stays_uncovered(idx):
    off = {"tierFilter": False}
    assert results.covered("Project Blender 2026", ["Mandatory", "Galatasaray Esports"], off, idx) == (False, None)
    assert results.covered("Project Blender 2026", ["Mandatory", "Team Liquid"], off, idx) == (False, None)
    assert results.covered("Project Blender 2026", ["Team Liquid", "Gentle Mates"], off, idx) == \
        (True, "Project Blender 2026")                                # two partners: as before
    assert results.covered("Project Blender 2026", ["Crazy Raccoon", "Gen.G"], off, idx) == \
        (True, "Project Blender 2026")                                # a 2027 partner counts
    assert results.covered("Project Blender 2026", ["Mandatory", "Team Liquid"],
                           {"tierFilter": False, "famousTeams": ["Mandatory"]}, idx) == (True, "Project Blender 2026")
    # the Kickoff itself is tier one whoever plays
    assert results.covered("VCT 2027: EMEA Kickoff", ["Mandatory", "Galatasaray Esports"], {"tierFilter": True}, idx) == \
        (True, None)


# ── triage: "only famous lineups" did not move, except for the Kickoff field until the qualifiers end ─────────
def test_famous_rule_unchanged(idx):
    assert triage.FAMOUS_TEAM_CODES == frozenset({
        "SEN", "LOUD", "100T", "NRG", "G2", "C9", "LEV", "FNC", "TH", "VIT", "KC", "NAVI", "TL", "PRX", "DRX", "T1",
        "GEN", "ZETA", "EDG", "BLG", "FPX"})
    first = "first time in history: {} win a map at a VCT event"
    after = "2027-01-20T12:00:00.000Z"                # the Kickoff qualifiers are over (data/kickoff_field_2027.json)
    assert not triage.famous_lineup(None, "Mandatory", first.format("Mandatory"), idx, when=after)
    assert not triage.famous_lineup(None, "Crazy Raccoon", first.format("Crazy Raccoon"), idx, when=after)
    assert triage.famous_lineup(None, "T1", first.format("T1"), idx, when=after)
    assert triage.famous_lineup("TenZ", None, "TenZ wins his first map with T1", idx, when=after)
    # Round 3, contract 7: this off-season the 55 teams of the 2027 Kickoff field count as famous lineups.
    during = "2026-12-18T12:00:00.000Z"
    assert triage.famous_lineup(None, "Mandatory", first.format("Mandatory"), idx, when=during)
    assert triage.famous_lineup(None, "Crazy Raccoon", first.format("Crazy Raccoon"), idx, when=during)
    assert not triage.famous_lineup(None, "DFM", first.format("DFM"), idx, when=during)   # not in the field


# ── people ────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("handle, code, role", [
    ("TenZ", "T1", "player"), ("crashies", "T1", "player"), ("Sacy", "T1", "head coach"),
    ("HYUNMIN", "G2", "player"), ("Sato", "G2", "player"), ("kiNgg", "G2", "player"),
    ("Paincakes", "NV", "player"), ("lukxo", "LEV", "player"), ("Meteor", "QTD", "player"),
])
def test_2027_moves(idx, handle, code, role):
    p = news_roster.find_person(handle, idx)
    assert (p["team_code"], p["role"]) == (code, role), handle
    assert p["flag"] and p["flag_verified"]
    assert (p.get("squad_status") or "active") == "active"


def test_moved_people_keep_their_handles_and_new_accounts(idx):
    assert news_roster.find_person("lukxo", idx)["twitter"] == "lukxo019"
    assert news_roster.find_person("TenZ", idx)["twitter"] == "TenZOfficial"
    assert news_roster.find_person("Sacy", idx)["flag"] == "🇧🇷"


def test_new_people_resolve_with_verified_flags(idx):
    for handle, code, flag in [("Larsson", "MDR", "🇫🇷"), ("Veqaj", "MDR", "🇫🇷"), ("MiniBoo", "MDR", "🇱🇹"),
                               ("Meiy", "CR", "🇯🇵"), ("Vorz", "CR", "🇯🇵"), ("crazyguy", "GAM", "🇻🇳"),
                               ("frz", "2G", "🇧🇷"), ("misaya", "QTD", "🇯🇵")]:
        p = news_roster.find_person(handle, idx)
        assert p is not None, handle
        assert (p["team_code"], p["flag"], p["flag_verified"]) == (code, flag, True), handle


def test_mix_my_miks_lineup_and_g2_staff(idx):
    """Mix My Miks has no Liquipedia team page: lineup from @RocketBullets and its coach's posts, flags from each
    player's own Liquipedia page. G2's staff as G2 announced it on 4 Dec."""
    for handle, code, role, flag in [("ip0TT", "MMM", "player", "🇹🇷"), ("Tr0mA", "MMM", "player", "🇲🇦"),
                                     ("nysHAA", "MMM", "player", "🇫🇷"), ("Yuta", "MMM", "player", "🇫🇷"),
                                     ("Neptunee", "MMM", "player", "🇫🇷"), ("fistie", "MMM", "head coach", "🇷🇺"),
                                     ("JoshRT", "G2", "head coach", "🇺🇸"), ("shhhack", "G2", "assistant coach", "🇸🇰"),
                                     ("Yip", "G2", "performance coach", "🇮🇪")]:
        p = news_roster.find_person(handle, idx)
        assert p is not None, handle
        assert (p["team_code"], p["role"], p["flag"], p["flag_verified"]) == (code, role, flag, True), handle


def test_namesakes_keep_the_old_row_first(idx):
    """Sharper's Thai head coach Leaf and player Laz share names with G2's leaf and ZETA's Laz: a post without a
    flag or team still gets the row it got before; Sharper's own post gets Sharper's."""
    assert news_roster.find_person("leaf", idx)["team_code"] == "G2"
    assert news_roster.find_person("Laz", idx)["team_code"] == "ZETA"
    body = "Sharper Esports confirm Leaf 🇹🇭 as head coach and Laz 🇹🇭 for the Pacific LCQ"
    assert news_roster.find_person("Leaf", idx, body)["team_code"] == "SHP"
    assert news_roster.find_person("Laz", idx, body)["team_code"] == "SHP"


KOJI = ('LOS ANGELES, CALIFORNIA - AUGUST 11: Koji "Laz" Ushida of ZETA DIVISION competes at VALORANT Champions Los '
        'Angeles Group Stage at the Shrine Expo Hall on August 11, 2023 in Los Angeles, California')


def test_namesakes_follow_the_team_the_caller_knows(idx):
    """18 Dec 2026: clips 476 and 477 (vctpacific, Pacific LCQ) and stats card 501 named Sharper's Laz with no post
    to read, so he got ZETA's Laz's 🇯🇵 and Koji Ushida's photos. vlr.gg shows Sharper's Laz as Thai. The team the
    caller knows now decides: a code, the team name vlr.gg or the clip judge writes, or a list of them."""
    fp = news_roster.find_person
    assert fp("Laz", idx, team_code="SHP")["flag"] == "🇹🇭"
    assert fp("Laz", idx, team_code="Sharper Esport")["team_code"] == "SHP"
    assert fp("Laz", idx, team_code=["", "MZN", "Sharper Esports"])["team_code"] == "SHP"
    assert fp("Laz", idx, team_code="ZETA")["team_code"] == "ZETA"
    assert fp("Laz", idx, team_code="MZN")["team_code"] == "ZETA"          # no Laz at that team: the first row
    assert fp("Leaf", idx, team_code="SHP")["team_code"] == "SHP"
    assert fp("Boaster", idx, team_code="SHP")["team_code"] == "M8"        # one person by the name: unchanged
    assert news_roster.resolve_name("Laz", idx, team="SHP")["flag"] == "🇹🇭"
    assert news_roster.resolve_name("Laz", idx)["team_code"] == "ZETA"
    assert news_roster.resolve_name("SHP Laz", idx)["team_code"] == "SHP"   # the tag names the team


def test_photos_of_a_namesake_follow_the_subjects_team(idx):
    """The photo picker re-reads a person by handle: with the subject's team it is Sharper's Laz, so Riot's frame
    of Koji "Laz" Ushida of ZETA DIVISION is a namesake's (homonym_conflict) and never fills his slot."""
    from news import photos as news_photos
    sub = {"kind": "person", "name": "Laz", "handle": "Laz", "team_code": "SHP", "flag": "🇹🇭"}
    person = news_photos._person_of("Laz", sub, idx)
    assert (person["team_code"], person["flag"], person["unrostered"]) == ("SHP", "🇹🇭", False)
    assert news_photos.homonym_conflict(KOJI, [], person, idx, ["Sharper Esports", "SHP"])
    zeta = news_photos._person_of("Laz", None, idx)
    assert zeta["team_code"] == "ZETA" and not news_photos.homonym_conflict(KOJI, [], zeta, idx, ["ZETA DIVISION"])
    # A card of another team whose flag is not the roster row's: someone else of that name, so no photos of Koji
    other = news_photos._person_of("Laz", {**sub, "team_code": "MZN", "flag": "🇵🇭"}, idx)
    assert other["unrostered"] and other["team_code"] == "MZN"


def test_new_teams_people_have_a_verified_flag_or_none(people):
    """A flag on a new team's person is Liquipedia's nationality (flag_verified); without one it stays empty and
    unverified, so the card holds rather than guessing."""
    on_new = [p for p in people if p.get("team_code") in {*NEW_TEAMS, *CONTENDERS}]
    assert len(on_new) >= 100
    for p in on_new:
        assert bool(p.get("flag_verified")) == bool(p.get("flag")), p["handle"]


# ── accounts ──────────────────────────────────────────────────────────────────
def test_new_teams_have_their_official_x_accounts():
    src = {r["id"]: r for r in _load("sources.json")}
    accounts = {(r["handle"].lower(), r["team_code"]) for r in _load("team_accounts.json") if r["kind"] == "team"}
    for handle, code, filt in [("MandatoryGG", "MDR", "valorant"), ("FCBeSports", "FCB", "valorant"),
                               ("MIXMYMIKS", "MMM", None), ("GSEsports", "GS", "valorant"), ("2GAMEgg", "2G", None),
                               ("QT_DIG", "QTD", "valorant"), ("crazyraccoon406", "CR", "valorant"),
                               ("GAMValorant", "GAM", None), ("WBGEsports", "WBG", "valorant"),
                               ("NovaEsportsTeam", "NOVA", "valorant")]:
        row = src["x:" + handle]
        assert (row["tier"], row["speaker"], row["speaker_team"], row.get("filter"), row["enabled"]) == \
            ("official", None, code, filt, True), handle
        assert (handle.lower(), code) in accounts, handle


def test_speaker_rows_follow_their_players():
    src = {r["id"]: r for r in _load("sources.json")}
    for sid, code in [("x:Crashies", "T1"), ("x:HyunminVAL", "G2"), ("x:Meteorvlrt", "QTD"), ("x:XiptoEsports", "XIP")]:
        assert src[sid]["speaker_team"] == code, sid
    accounts = {(r["handle"].lower(), r["team_code"]) for r in _load("team_accounts.json") if r["kind"] == "team"}
    assert {("sentinels", "SEN"), ("xiptoesports", "XIP")} <= accounts


# ── transfers: a Kickoff team's move is desk news ─────────────────────────────
def test_lptransfers_keeps_a_kickoff_teams_move(people, teams):
    row = {"date": "2026-12-13", "players": [{"name": "SomeNewPlayer", "country": "France"}], "from": "",
           "from_role": "", "to": "Mandatory", "to_role": "", "refs": ["https://x.com/MandatoryGG/status/1"]}
    now = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
    moved = lptransfers.moves([row], teams=teams, people=people, now=now)
    assert [m["person"] for m in moved] == ["SomeNewPlayer"]
    other = {**row, "to": "Some Open Qualifier Team"}
    assert lptransfers.moves([other], teams=teams, people=people, now=now) == []


# ── results photos: a signing waits for a Riot photo in the new kit ───────────
def _side(*rows):
    return [{"team": 1, "name": n, "rating": r, "acs": 200} for n, r in rows]


def test_signings_carry_their_join_date(people):
    joined = {p["handle"]: p.get("joined") for p in people}
    assert (joined["keiko"], joined["TenZ"], joined["kiNgg"], joined["cortezia"]) == \
        ("2026-11-16", "2026-11-12", "2026-12-04", "2026-12-04")
    assert joined["johnqt"] is None and joined["leaf"] is None              # nobody new: no date
    assert all(datetime.strptime(d, "%Y-%m-%d") for d in joined.values() if d)


def test_results_face_skips_a_new_signing_until_his_new_kit_is_photographed(idx):
    players = _side(("keiko", 1.39), ("johnqt", 1.10))           # both at Sentinels on the roster
    dec = datetime(2026, 12, 13, 5, 30, tzinfo=timezone.utc)      # keiko joined on 16 Nov
    assert results.face_of(players, 1, "SEN", idx, dec)["name"] == "johnqt"
    feb = datetime(2027, 2, 15, tzinfo=timezone.utc)              # 91 days on: Kickoff photos exist
    assert results.face_of(players, 1, "SEN", idx, feb)["name"] == "keiko"
    assert results.face_of(players, 1, "SEN", idx)["name"] == "keiko"           # no clock: the old rule
    only_new = _side(("keiko", 1.39))
    assert results.face_of(only_new, 1, "SEN", idx, dec)["name"] == "keiko"     # nobody else: the best one


def test_new_signing_reads_the_date():
    now = datetime(2026, 12, 13, tzinfo=timezone.utc)
    assert results.new_signing({"joined": "2026-11-16"}, now)
    assert not results.new_signing({"joined": "2026-09-01"}, now)
    assert not results.new_signing({}, now) and not results.new_signing({"joined": "soon"}, now)
    assert not results.new_signing({"joined": "2026-11-16"}, None)
