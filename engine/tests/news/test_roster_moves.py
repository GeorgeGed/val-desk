"""news/rostermoves.py: a confirmed Liquipedia transfer moves the roster rows it names (19 Dec 2026, #514).

The fixture is Liquipedia's Portal:Transfers as read on 19 Dec 2026 at 13:00 UTC, cut to 16 rows. XLG_BEFORE is
XLG's part of engine/data/roster_people.json as it stood on main c88c8ee: Sharks still active a day after the desk
drafted his exit (#514), NoMan still there three days after his, steady still "staff" though head coach since the
17th, Century missing, and WsLeo and happywei without a join date.
"""
from __future__ import annotations

import copy
import json

from news import lptransfers, rostermoves
from tests.news.conftest import FIXTURES

PORTAL = json.loads((FIXTURES / "lp_portal_transfers_1219.json").read_text())
TEAMS = [
    {"code": "XLG", "name": "Xi Lai Gaming", "flag": "🇨🇳", "aliases": ["XLG", "XLG Esports", "Xi Lai"]},
    {"code": "TL", "name": "Team Liquid", "flag": "🇪🇺", "aliases": ["Liquid"]},
    {"code": "TH", "name": "Team Heretics", "flag": "🇪🇸", "aliases": ["Heretics"]},
    {"code": "GS", "name": "Galatasaray Esports", "flag": "🇹🇷", "aliases": ["Galatasaray", "Galatasaray Espor"]},
    {"code": "EF", "name": "Eternal Fire", "flag": "🇹🇷", "aliases": ["Eternal Fire"]},
    {"code": "MIBR", "name": "MIBR", "flag": "🇧🇷", "aliases": ["Made in Brazil"]},
    {"code": "RRQ", "name": "Rex Regum Qeon", "flag": "🇮🇩", "aliases": ["RRQ"]},
    {"code": "GAM", "name": "GAM Esports", "flag": "🇻🇳", "aliases": []},
    {"code": "CR", "name": "Crazy Raccoon", "flag": "🇯🇵", "aliases": []},
    {"code": "DRX", "name": "DRX", "flag": "🇰🇷", "aliases": []},
    {"code": "ZETA", "name": "ZETA DIVISION", "flag": "🇯🇵", "aliases": ["ZETA"]},
    {"code": "SHP", "name": "Sharper Esports", "flag": "🇹🇭", "aliases": []},
]


def person(handle, team, role="player", status=None, page=None, flag="🇨🇳", **kw):
    return {"handle": handle, "team_code": team, "role": role, "flag": flag, "flag_verified": True, "aliases": [],
            "real_name": None, "twitter": None, "liquipedia_page": page, "squad_status": status, "birthdate": None,
            **kw}


XLG_BEFORE = [
    person("NoMan", "XLG", status="inactive", page="NoMan", flag="🇭🇰"),
    person("WsLeo", "XLG", page="WsLeo", flag="🇹🇼"),
    person("ZmjjKK", "XLG", status="active", page="ZmjjKK", joined="2026-12-01"),
    person("d4v41", "XLG", status="active", page="D4v41", flag="🇲🇾", joined="2026-12-05"),
    person("happywei", "XLG", page="Happywei", flag="🇹🇼"),
    person("steady", "XLG", role="staff", page="Steady", flag="🇷🇺"),
    person("Sharks", "XLG", status="active", joined="2026-07-13"),
]


def rows():
    return lptransfers.parse_rows(PORTAL["parse"]["text"])


def portal_moves(people):
    page = rostermoves.from_page(rows(), teams=TEAMS, people=people)
    return rostermoves.reconcile([], page["moves"], page["window"])


def by_handle(rows_, handle):
    [row] = [r for r in rows_ if r.get("handle") == handle]
    return row


def test_a_portal_row_names_the_players_page():
    rs = rows()
    sharks = next(r for r in rs if r["players"][0]["name"] == "Sharks")
    assert sharks["players"] == [{"name": "Sharks", "country": "China", "page": ""}]        # a red link: no page yet
    assert next(r for r in rs if r["players"][0]["name"] == "nAts")["players"][0]["page"] == "NAts"
    two = next(r for r in rs if len(r["players"]) == 2)
    assert [(p["name"], p["page"]) for p in two["players"]] == [("hiro", "Hiro"), ("chloric", "Chloric")]


def test_a_sweep_keeps_every_row_that_touches_the_roster():
    page = rostermoves.from_page(rows(), teams=TEAMS, people=XLG_BEFORE)
    assert page["window"] == "2026-12-13"
    assert [(m["date"], m["person"]) for m in page["moves"]] == [
        ("2026-12-18", "Verno"), ("2026-12-18", "Sharks"), ("2026-12-17", "Jamelinho213"), ("2026-12-17", "hiro"),
        ("2026-12-17", "chloric"), ("2026-12-17", "windett"), ("2026-12-17", "baroś"), ("2026-12-17", "Century"),
        ("2026-12-17", "steady"), ("2026-12-16", "Spear"), ("2026-12-16", "Kicks"), ("2026-12-16", "Kachoww"),
        ("2026-12-16", "nAts"), ("2026-12-16", "NoMan"), ("2026-12-13", "pho")]
    # GAM's six new streamers are no squad move; Dark Passage is not on the roster and Corp is nobody it knows
    assert not {"Brim Cánh Cụt", "Conk", "Corp"} & {m["person"] for m in page["moves"]}
    sharks = next(m for m in page["moves"] if m["person"] == "Sharks")
    assert (sharks["from"], sharks["to"]) == ("XLG Esports", "")
    assert sharks["ref"] == "https://weibo.com/7885361795/RwuIfbRQM"
    assert sharks["key"] == rostermoves.move_key(sharks) and sharks["key"].startswith("m")


def test_xlg_follows_its_confirmed_moves():
    before = copy.deepcopy(XLG_BEFORE)
    moved, changes = rostermoves.apply(XLG_BEFORE, TEAMS, portal_moves(XLG_BEFORE))
    xlg = [r for r in moved if r.get("team_code") == "XLG"]
    players = sorted(r["handle"] for r in xlg if r["role"] == "player" and (r["squad_status"] or "active") == "active")
    assert players == ["WsLeo", "ZmjjKK", "d4v41", "happywei"]          # Liquipedia's active list
    for gone in ("Sharks", "NoMan"):
        row = by_handle(moved, gone)
        assert (row["team_code"], row["squad_status"], "joined" in row) == (None, None, False)
    steady = by_handle(moved, "steady")
    assert (steady["role"], steady["squad_status"], steady["joined"]) == ("head coach", "active", "2026-12-17")
    century = by_handle(moved, "Century")
    assert {k: century[k] for k in ("team_code", "role", "flag", "flag_verified", "liquipedia_page", "squad_status",
                                    "joined")} == {
        "team_code": "XLG", "role": "assistant coach", "flag": "🇨🇳", "flag_verified": True,
        "liquipedia_page": "Century", "squad_status": "active", "joined": "2026-12-17"}
    assert [c["text"] for c in changes if "XLG" in c["text"]] == [
        "NoMan left XLG Esports (2026-12-16)", "steady at XLG Esports: now head coach (2026-12-17)",
        "Century joined XLG Esports as assistant coach (2026-12-17)", "Sharks left XLG Esports (2026-12-18)"]
    assert XLG_BEFORE == before                                           # the bundle's rows are never changed
    again, more = rostermoves.apply(moved, TEAMS, portal_moves(moved))
    assert again == moved and more == []                                  # every sweep after is a no-op


def test_the_rest_of_the_page():
    bundle = [person("nAts", "TL", status="active", page="NAts", flag="🇷🇺"),
              person("Kicks", None, page="Kicks", flag="🇪🇪"), person("hiro", None, page="Hiro", flag="🇳🇱"),
              person("windett", "GS", status="active", flag="🇹🇷", joined="2024-11-12"),
              person("Spear", "EF", status="inactive", page="Spear", flag="🇹🇷"),
              person("Verno", "MIBR", status="inactive", page="Verno", flag="🇺🇸"),
              person("pho", "RRQ", role="assistant coach", status="active", page="Pho", flag="🇺🇸",
                     joined="2026-12-13")]
    moved, changes = rostermoves.apply(bundle, TEAMS, portal_moves(bundle))
    assert [c["text"] for c in changes] == [
        "nAts at Team Liquid: join date (2026-12-16)", "Kachoww joined Team Liquid (2026-12-16)",
        "Kicks joined Team Liquid (2026-12-16)", "Spear left Eternal Fire (2026-12-16)",
        "steady joined XLG Esports as head coach (2026-12-17)",            # not on this bundle: a new row
        "Century joined XLG Esports as assistant coach (2026-12-17)", "windett left Galatasaray (2026-12-17)",
        "chloric joined Team Heretics (2026-12-17)", "hiro joined Team Heretics (2026-12-17)",
        "Jamelinho213 joined Team Heretics (2026-12-17)", "Verno left MIBR (2026-12-18)"]
    # windett has no Liquipedia page: the handle on the team he left is enough; pho's move is already in the bundle
    assert by_handle(moved, "windett")["team_code"] is None and by_handle(moved, "pho") is bundle[-1]
    assert (by_handle(moved, "Kachoww")["flag"], by_handle(moved, "Jamelinho213")["flag"]) == ("🇹🇷", "🇫🇷")
    assert all(by_handle(moved, h)["team_code"] == "TH" for h in ("hiro", "chloric", "Jamelinho213"))


def move(person_, from_team="", to_team="", *, date="2026-12-18", from_role="", to_role="", page=""):
    mv = {"date": date, "person": person_, "page": page, "country": "", "from": from_team, "from_role": from_role,
          "to": to_team, "to_role": to_role, "ref": ""}
    return {**mv, "key": rostermoves.move_key(mv)}


def test_back_from_inactive_and_benched():
    nats = [person("nAts", "TL", status="inactive", page="NAts", flag="🇷🇺")]
    moved, changes = rostermoves.apply(nats, TEAMS, [move("nAts", "Team Liquid", "Team Liquid", from_role="Inactive",
                                                          page="NAts", date="2026-12-16")])
    assert (moved[0]["squad_status"], moved[0]["role"], moved[0]["joined"]) == ("active", "player", "2026-12-16")
    assert [c["text"] for c in changes] == ["nAts at Team Liquid: back on the active roster (2026-12-16)"]
    benched, changes = rostermoves.apply(moved, TEAMS, [move("nAts", "Team Liquid", "Team Liquid", to_role="Inactive",
                                                             page="NAts", date="2026-12-19")])
    assert (benched[0]["squad_status"], benched[0]["role"]) == ("inactive", "player")
    assert [c["text"] for c in changes] == ["nAts at Team Liquid: inactive (2026-12-19)"]


def test_a_namesake_on_a_third_team_is_held():
    laz = [person("Laz", "ZETA", role="staff", page="Laz", flag="🇯🇵"),
           person("Laz", "SHP", status="active", page="Laz_(Thai_player)", flag="🇹🇭")]
    same, changes = rostermoves.apply(laz, TEAMS, [move("Laz", "", "Rex Regum Qeon")])
    assert same == laz and [c["held"] for c in changes] == [True]
    assert changes[0]["text"] == "Laz: held, the roster has a namesake on another team (2026-12-18)"
    thai = move("Laz", "Sharper Esports", "Rex Regum Qeon", page="Laz (Thai player)")
    moved, _ = rostermoves.apply(laz, TEAMS, [thai])
    assert [(r["team_code"], r["flag"]) for r in moved] == [("ZETA", "🇯🇵"), ("RRQ", "🇹🇭")]
    other, _ = rostermoves.apply(laz, TEAMS, [move("Laz", "", "Rex Regum Qeon", page="Laz (Korean player)")])
    assert len(other) == 3 and other[:2] == laz and other[2]["team_code"] == "RRQ"     # a third Laz: a new row


def test_duplicate_rows_move_together():
    dupes = [person("Akame", "CR", status="active", page="Akame", flag="🇰🇷"),
             person("akame", "CR", status="active", flag="🇰🇷"),
             person("Akame", "DRX", status="active", page="Akame_(Japanese_player)", flag="🇯🇵")]
    moved, changes = rostermoves.apply(dupes, TEAMS, [move("Akame", "Crazy Raccoon", "", page="Akame")])
    assert [r["team_code"] for r in moved] == [None, None, "DRX"] and len(changes) == 2


def test_a_later_join_in_the_bundle_wins():
    row = [person("X", "TL", status="active", joined="2026-12-20")]
    assert rostermoves.apply(row, TEAMS, [move("X", "Team Liquid", "")]) == (row, [])


def test_a_stranger_off_the_roster_is_not_added():
    strangers = [move("Nobody", "Some Academy", ""), move("Corp", "", "Dark Passage")]
    rows_, changes = rostermoves.apply([], TEAMS, strangers)
    assert rows_ == [] and changes == []


def test_reconcile_keeps_what_scrolled_off_and_drops_what_liquipedia_took_back():
    old, edge, gone, new = (move("A", "Team Liquid", "", date="2026-12-05"), move("B", "MIBR", "", date="2026-12-13"),
                            move("C", "MIBR", "", date="2026-12-15"), move("D", "", "MIBR", date="2026-12-18"))
    kept = rostermoves.reconcile([old, edge, gone], [new], "2026-12-13")
    assert [m["person"] for m in kept] == ["A", "B", "D"]
    assert rostermoves.reconcile([old, gone], [], "") == [old, gone]                  # no page: nothing moves
    assert [m["person"] for m in rostermoves.reconcile([old, edge], [new], "2026-12-13", limit=2)] == ["B", "D"]
    v = rostermoves.version(kept)
    assert v and v == rostermoves.version([dict(m) for m in kept]) and rostermoves.version([]) == ""
    assert rostermoves.version([*kept[:2], {**kept[2], "page": "D"}]) != v           # a red link became a page


def test_a_day_applies_in_the_portals_order():
    # the portal lists the newest first within a day too: joined, then moved on the same day
    joined = move("Y", "", "Team Liquid", date="2026-12-18")
    moved_on = move("Y", "Team Liquid", "MIBR", date="2026-12-18")
    kept = rostermoves.reconcile([], [moved_on, joined], "2026-12-18")
    rows_, _ = rostermoves.apply([], TEAMS, kept)
    assert [r["team_code"] for r in rows_] == ["MIBR"]


def test_portal_roles():
    assert [rostermoves.new_role(r) for r in ("Assistant Coach", "Head Coach", "Substitute", "Stand-in", "Loan", "",
                                              "Inactive Coach")] == [
        "assistant coach", "head coach", "sub", "stand-in", "player", "player", "coach"]
    assert rostermoves.new_role("Inactive", "head coach") == "head coach"
