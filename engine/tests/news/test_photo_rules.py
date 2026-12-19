"""Photos lane, 13 Dec 2026: the Quote Desk's identity rails, Riot's tags for drowned handles, season-first
ranking, team-frame verbs, rotation cooldown, background people, Liquipedia, iconic moments, the visible-desk
filter and the second-image chain. Cases are the desk's real failures (drafts 180-183) where they exist."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
import requests

from news import lpphotos as lp
from news import moments as mo
from news import photos as ph
from news.roster import build_roster_index, resolve_subjects
from tests.news.conftest import FakeResponse

NOW = datetime(2026, 12, 13, 22, 0, tzinfo=timezone.utc)
GLOBAL, AMERICAS, EMEA, PACIFIC = "192820496@N05", "197181792@N06", "191223371@N05", "197987658@N08"

TEAMS = [
    {"code": "EG", "name": "Evil Geniuses", "flag": "🇺🇸", "region": "americas", "aliases": ["Evil Geniuses"]},
    {"code": "RRQ", "name": "Rex Regum Qeon", "flag": "🇮🇩", "region": "pacific", "aliases": ["RRQ"]},
    {"code": "GE", "name": "Global Esports", "flag": "🇮🇳", "region": "pacific", "aliases": ["Global Esports"]},
    {"code": "EDG", "name": "EDward Gaming", "flag": "🇨🇳", "region": "china", "aliases": ["EDG", "Edward Gaming"]},
    {"code": "FNC", "name": "FNATIC", "flag": "🇪🇺", "region": "emea", "aliases": ["Fnatic"]},
    # Round 3: a story's people and teams must be on the roster to get photos; Xipto and its players are (seed).
    {"code": "XIP", "name": "Xipto Esports", "flag": "🇹🇭", "region": "pacific", "aliases": ["Xipto", "XIPTO ESPORTS"]},
]
PEOPLE = [
    {"handle": "pho", "team_code": "EG", "role": "staff", "flag": "🇺🇸", "flag_verified": True,
     "real_name": "Mike Panza", "liquipedia_page": "Pho", "aliases": []},
    {"handle": "Faded", "team_code": "EG", "role": "staff", "flag": "🇺🇸", "flag_verified": True, "aliases": []},
    {"handle": "autumn", "team_code": "GE", "role": "player", "flag": "🇦🇺", "flag_verified": True,
     "real_name": "Kale Dunne", "liquipedia_page": "Autumn_(Australian_player)", "aliases": []},
    {"handle": "Autumn", "team_code": "EDG", "role": "staff", "flag": "🇰🇷", "flag_verified": True,
     "real_name": "Yoon Eu-teum", "liquipedia_page": "Autumn", "aliases": []},
    {"handle": "Veqaj", "team_code": "FNC", "role": "player", "flag": "🇫🇷", "flag_verified": True, "aliases": []},
    {"handle": "Boaster", "team_code": "FNC", "role": "player", "flag": "🇬🇧", "flag_verified": True, "aliases": []},
] + [{"handle": h, "team_code": "XIP", "role": "player", "flag": "🇹🇭", "flag_verified": True, "aliases": []}
     for h in ("aLerT", "Canady", "doffy", "endoist", "Surf")]


@pytest.fixture()
def idx():
    return build_roster_index([dict(p) for p in PEOPLE], [dict(t) for t in TEAMS])


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(ph, "_sleep", lambda s: None)


def photo(pid, owner, desc, day, tags="", w=2048, h=1365):
    return {"id": pid, "owner": owner, "url_k": f"https://live.staticflickr.com/65535/{pid}_k.jpg", "width_k": str(w),
            "height_k": str(h), "tags": tags, "description": {"_content": desc}, "title": "x",
            "datetaken": f"{day} 12:00:00"}


class TagFlickr:
    """flickr.photos.search by text or by Riot's tags; `totals` makes a text search drown."""

    def __init__(self, by_text=None, by_tag=None, totals=None):
        self.by_text, self.by_tag, self.totals = by_text or {}, by_tag or {}, totals or {}
        self.calls: list[dict] = []

    def __call__(self, url, params=None, headers=None, timeout=None, **kw):
        self.calls.append(dict(params))
        owner = params["user_id"]
        if "tags" in params:
            got = [p for t in params["tags"].split(",") for p in self.by_tag.get(t, []) if p["owner"] == owner]
            total = len(got)
        else:
            got = [p for p in self.by_text.get(params["text"], []) if p["owner"] == owner]
            total = self.totals.get((params["text"], owner), len(got))
        return FakeResponse(200, {"stat": "ok", "photos": {"page": 1, "pages": 1, "perpage": 100, "total": total,
                                                           "photo": got}})

    def plan(self):
        return [("tags:" + c["tags"]) if "tags" in c else c["text"] for c in self.calls]


# ---- caption rails (the Quote Desk's identity checks) ------------------------------------------------

def test_a_position_marker_or_two_quoted_names_mean_someone_else_is_in_frame():
    assert ph.names_several_people("pho (L) and supamen of Evil Geniuses talk backstage")
    assert ph.names_several_people("(L-R) Coach warbirds, Kushy, Jemkin and crazyguy of Rex Regum Qeon on stage")
    assert ph.names_several_people('Coach "Ewok" and "Jemkin" of Rex Regum Qeon')
    assert ph.names_several_people("Boaster, left, of FNATIC")
    assert not ph.names_several_people('Coach “pho” of Evil Geniuses is seen back stage (Photo by Colin Young-Wolff)')
    assert not ph.names_several_people("Evil Geniuses pho at VCT Americas 2026 Stage 1 Day 10")


def test_a_players_handle_written_as_a_coach_is_a_namesake():
    caption = "Coach Autumn of EDward Gaming looks on during VALORANT Champions Seoul"
    assert ph.role_conflict(caption, "autumn", "player")
    assert not ph.role_conflict(caption, "Autumn", "staff"), "the coach himself"
    assert not ph.role_conflict('Coach "pho" of Evil Geniuses is seen back stage', "pho", ""), "unknown role: no rule"
    assert not ph.role_conflict("autumn of Global Esports reacts", "autumn", "player")


def test_another_rosters_namesake_is_never_our_player(idx):
    autumn_ge = {"handle": "autumn", "team_code": "GE"}
    assert ph.homonym_conflict("Autumn of EDward Gaming at VALORANT Champions Seoul", [], autumn_ge, idx,
                               ["Global Esports", "GE"])
    assert not ph.homonym_conflict("autumn of Global Esports reacts", [], autumn_ge, idx, ["Global Esports", "GE"])


def test_the_shoot_is_the_day_riots_caption_names():
    raw = "Evil Geniuses pho at VCT Americas 2026 Stage 1 Day 10 on May 1, 2026 in Los Angeles (Photo by Riot Games)"
    assert ph.caption_day(raw) == "2026-05-01"
    assert ph.caption_day("BERLIN, GERMANY - APRIL 9: FNATIC at VCT EMEA") == ""
    flickr = {"photos": {"photo": [photo("1", AMERICAS, raw, "2026-05-04", tags="pho")]}}
    x = ph._collect([flickr], True)[0]
    assert ph._choice(x, "pho")["shoot"] == "vctamericas:2026-05-01", "Riot's processing day is not the shoot"


def test_team_frames_backs_out_faces_first_defeats_last():
    assert ph.team_verb_rank("Rex Regum Qeon walk on stage before the match") is None
    assert ph.team_verb_rank("Rex Regum Qeon huddle during the match") is None
    assert ph.team_verb_rank("Rex Regum Qeon leaving the stage") is None
    assert ph.team_verb_rank("Jemkin and xffero of Rex Regum Qeon react onstage") == 0
    assert ph.team_verb_rank("Rex Regum Qeon bow onstage") == 0
    assert ph.team_verb_rank("Rex Regum Qeon are seen on stage") == 1
    assert ph.team_verb_rank("Rex Regum Qeon arrive to compete") == 2
    assert ph.team_verb_rank("Paper Rex bow after being eliminated") == 3


# ---- ranking and rotation ----------------------------------------------------------------------------

def test_this_season_beats_a_tidier_portrait_from_last_season(idx):
    r = [{"photos": {"photo": [
        photo("old", EMEA, "FNATIC Veqaj at VCT EMEA Stage 1", "2025-11-20", tags="veqaj fnatic", w=1365, h=2048),
        photo("new", EMEA, "FNATIC Veqaj at VCT EMEA Stage 1", "2026-04-09", tags="veqaj fnatic"),
    ]}}]
    st = ph.story_people(resolve_subjects([{"kind": "person", "name": "Veqaj"}], idx), "Veqaj", idx)
    cands, _ = ph.build_candidates(r, st, idx, now=NOW, item_key="x:1")
    assert [c["flickr_id"] for c in cands if c.get("card_type") != "stage"][:2] == ["new", "old"]
    assert "alone in Riot's caption" in cands[0]["why"]


def test_rotation_a_cool_shoot_comes_back_newest_first_a_hot_one_last():
    shots = [{"flickr_id": i, "shoot": f"vctemea:{d}", "taken_at": f"{d}T12:00:00.000Z", "subject": "veqaj"}
             for i, d in (("a", "2026-04-09"), ("b", "2026-06-01"), ("c", "2026-08-01"), ("d", "2026-09-01"))]
    history = [
        {"subject": "veqaj", "photo_key": "a", "shoot": "vctemea:2026-04-09", "used_at": (NOW - timedelta(days=5)).isoformat()},
        {"subject": "veqaj", "photo_key": "c", "shoot": "vctemea:2026-08-01", "used_at": (NOW - timedelta(days=9)).isoformat()},
        {"subject": "veqaj", "photo_key": "d", "shoot": "vctemea:2026-09-01", "used_at": (NOW - timedelta(hours=2)).isoformat()},
    ]
    got = [c["flickr_id"] for c in ph.rotate_photos(shots, history, lambda c: "veqaj", NOW)]
    # b never shown; c and a cooled down (newest taken first, not least recently shown); d shown two hours ago.
    assert got == ["b", "c", "a", "d"]


# ---- the search: Riot's tag when the text drowns (draft 180) -----------------------------------------

PHO_2026 = photo("55243413711", AMERICAS, "Evil Geniuses pho at VCT Americas 2026 Stage 1 Day 10", "2026-05-01",
                 tags="pho evilgeniuses vctamericas", w=1365, h=2048)
PHO_BACKSTAGE = photo("54418435994", AMERICAS, "Coach “pho” of Evil Geniuses is seen back stage at VCT Americas",
                      "2025-03-29", tags="pho evilgeniuses", w=1365, h=2048)
PHO_ARRIVES = photo("54301122103", AMERICAS, 'Assistant Coach "Pho" of Evil Geniuses arrives at VCT Americas Kickoff',
                    "2025-02-01", tags="pho evilgeniuses")
PHO_DUO = photo("54481167700", AMERICAS, "pho (L) and supamen of Evil Geniuses talk backstage", "2025-04-12",
                tags="pho supamen evilgeniuses")
NOISE = [photo(str(9000 + i), AMERICAS, f"Player {i} of Team {i} (Photo by Colin Young-Wolff/Riot Games)",
               "2026-05-01", tags="vctamericas") for i in range(3)]


def test_a_handle_drowned_by_photo_by_is_asked_by_riots_tag(monkeypatch, idx):
    fake = TagFlickr(by_text={"pho": NOISE}, by_tag={"pho": [PHO_2026, PHO_BACKSTAGE, PHO_ARRIVES, PHO_DUO]},
                     totals={("pho", GLOBAL): 79837, ("pho", AMERICAS): 36338, ("pho", EMEA): 51184})
    monkeypatch.setattr(requests, "get", fake)
    subs = [{"kind": "person", "name": "pho", "handle": "pho", "team_code": None, "verified": False, "flag": None},
            {"kind": "team", "name": "RRQ", "handle": None, "team_code": None, "verified": False, "flag": None}]
    pick, spend, _ = ph.pick_photos("fk", subjects=subs, primary="pho", second="RRQ", uses=[], now=NOW, idx=idx,
                                    item_key="x:2132007619179213299")
    assert fake.plan()[:4] == ["pho"] * 4
    assert fake.plan()[4:7] == ["tags:pho"] * 3, "only the three accounts whose text search drowned"
    assert pick["slot1"]["flickr_id"] == "55243413711" and "pho alone in Riot's caption" in pick["slot1"]["why"]
    assert pick["slot2"]["flickr_id"] == "54418435994", "another day's shoot of the same person"
    assert "54481167700" not in [c.get("flickr_id") for c in pick["candidates"]], "pho (L) and supamen: two people"
    assert spend[0]["n"] == len(fake.calls) <= 12


# ---- background people and Liquipedia (drafts 181 and 182) -------------------------------------------

def lp_choice(handle, file, w=900, h=1200):
    return lp.to_choice({"file": file, "url": f"https://liquipedia.net/commons/images/x/{file.replace(' ', '_')}",
                         "width": w, "height": h, "page": handle}, {"handle": handle})


def test_a_team_without_riot_photos_shows_its_players_from_liquipedia(monkeypatch, idx):
    gc = photo("53000000001", GLOBAL, "Xipto GC celebrate at Game Changers Championship", "2025-11-20",
               tags="xiptogc gamechangers")
    fake = TagFlickr(by_text={"Xipto Esports": [gc]})
    monkeypatch.setattr(requests, "get", fake)
    asked = []

    def lookup(people, team):
        asked.append(([p["handle"] for p in people], team["name"]))
        return [lp_choice("canady", "Xipto Canady at VCT Pacific Stage 2 2026.jpg"),
                lp_choice("doffy", "Xipto doffy at VCT Pacific Stage 2 2026.jpg")]

    subs = [{"kind": "team", "name": "XIPTO ESPORTS", "flag": "🇹🇭", "verified": False, "handle": None, "team_code": None}]
    pick, _, _ = ph.pick_photos("fk", subjects=subs, primary="XIPTO ESPORTS", second="", uses=[], now=NOW, idx=idx,
                                item_key="x:181", background=["endoist", "doffy", "canady", "aLerT", "Surf"],
                                lp_lookup=lookup)
    assert (pick["slot1"]["src"], pick["slot1"]["subject"]) == ("liquipedia", "canady") or \
        (pick["slot1"]["src"], pick["slot1"]["subject"]) == ("liquipedia", "doffy")
    assert pick["slot2"]["src"] == "liquipedia" and pick["slot2"]["subject"] != pick["slot1"]["subject"]
    assert len(asked) == 1 and {h.lower() for h in asked[0][0]} == {"endoist", "doffy", "canady", "alert", "surf"}
    assert "53000000001" not in [c.get("flickr_id") for c in pick["candidates"]], "Game Changers stay out of VCT"
    owners = {c["user_id"] for c in fake.calls if c.get("text") not in ("Xipto Esports", "XIPTO ESPORTS")}
    assert owners <= {GLOBAL, PACIFIC}, "a Thai team's players: valorantesports and vctpacific only"


def test_a_game_changers_side_the_roster_does_not_know_gets_no_guessed_frame(monkeypatch, idx):
    # Round 3 (ROUND3 audit: "Corp GC", "MIBR GC"): a subject is a roster person, a roster team or nothing. A Game
    # Changers side is not its VCT team, so the card gets an event frame, never a search result for the name.
    gc = photo("53000000002", GLOBAL, "Xipto GC celebrate at Game Changers Championship", "2026-11-20",
               tags="xiptogc gamechangers")
    monkeypatch.setattr(requests, "get", TagFlickr(by_text={"Xipto GC": [gc]}))
    subs = [{"kind": "team", "name": "Xipto GC", "flag": "🇹🇭", "verified": False, "handle": None, "team_code": None}]
    pick, _, _ = ph.pick_photos("fk", subjects=subs, primary="Xipto GC", second="", uses=[], now=NOW, idx=idx,
                                text="Xipto GC win the Game Changers Championship")
    assert pick["slot1"]["src"] == "stock" and pick["slot1"].get("flickr_id") != "53000000002"


def test_a_person_with_no_flickr_photo_gets_their_liquipedia_photo_not_the_arena(monkeypatch, idx):
    monkeypatch.setattr(requests, "get", TagFlickr())
    subs = [{"kind": "person", "name": "canady", "handle": "canady", "team_code": None, "flag": "🇹🇭"}]
    pick, _, _ = ph.pick_photos("fk", subjects=subs, primary="canady", second="", uses=[], now=NOW, idx=idx,
                                lp_lookup=lambda people, team: [lp_choice("canady", "Xipto Canady at VCT Pacific Stage 2 2026.jpg")])
    assert pick["slot1"]["src"] == "liquipedia" and pick["slot1"]["card_type"] == ""
    assert pick["slot2"]["card_type"] == "stage", "no second picture of him anywhere: the arena"


def test_the_persons_liquipedia_file_is_image_two_only_from_another_year(monkeypatch, idx):
    monkeypatch.setattr(requests, "get", TagFlickr(by_text={"Veqaj": [
        photo("31", EMEA, "FNATIC Veqaj at VCT EMEA Stage 1", "2026-04-09", tags="veqaj fnatic")]}))
    subs = resolve_subjects([{"kind": "person", "name": "Veqaj"}], idx)
    same_year = lambda people, team: [lp_choice("Veqaj", "FNATIC Veqaj at VCT EMEA Stage 1 2026.jpg")]  # noqa: E731
    pick, _, _ = ph.pick_photos("fk", subjects=subs, primary="Veqaj", second="", uses=[], now=NOW, idx=idx,
                                lp_lookup=same_year)
    assert pick["slot1"]["flickr_id"] == "31" and pick["slot2"]["card_type"] == "stage", "maybe the same frame"
    other_year = lambda people, team: [lp_choice("Veqaj", "Team Heretics Veqaj at VALORANT Champions 2023.jpg")]  # noqa: E731
    pick, _, _ = ph.pick_photos("fk", subjects=subs, primary="Veqaj", second="", uses=[], now=NOW, idx=idx,
                                lp_lookup=other_year)
    assert pick["slot2"]["src"] == "liquipedia"


# ---- the second image chain and the visible desk ------------------------------------------------------

def test_one_shoot_of_the_person_then_the_second_subjects_team_frame(monkeypatch, idx):
    veqaj = photo("31", EMEA, "FNATIC Veqaj at VCT EMEA Stage 1", "2026-04-09", tags="veqaj fnatic")
    team = [photo("41", EMEA, "FNATIC walk onstage before the match", "2026-04-10", tags="fnatic"),
            photo("42", EMEA, "FNATIC react onstage after their victory", "2026-04-09", tags="fnatic")]
    monkeypatch.setattr(requests, "get", TagFlickr(by_text={"Veqaj": [veqaj], "FNATIC": team}))
    subs = resolve_subjects([{"kind": "person", "name": "Veqaj"}, {"kind": "team", "name": "FNATIC"}], idx)
    pick, _, _ = ph.pick_photos("fk", subjects=subs, primary="Veqaj", second="FNATIC", uses=[], now=NOW, idx=idx)
    assert pick["slot1"]["flickr_id"] == "31"
    assert pick["slot2"]["flickr_id"] == "42" and pick["slot2"]["card_type"] == "group", "faces, never backs"


def test_a_team_with_no_frames_gets_its_own_trophy_lifts(monkeypatch, idx):
    monkeypatch.setattr(requests, "get", TagFlickr())
    subs = resolve_subjects([{"kind": "team", "name": "FNATIC"}], idx)
    pick, _, _ = ph.pick_photos("fk", subjects=subs, primary="FNATIC", second="", uses=[], now=NOW, idx=idx)
    assert {pick["slot1"]["flickr_id"], pick["slot2"]["flickr_id"]} == {"52999744576", "52726542454"}


def test_frames_on_the_visible_desk_are_skipped_but_never_for_the_arena(monkeypatch, idx):
    shots = [photo("31", EMEA, "FNATIC Veqaj at VCT EMEA Stage 1", "2026-04-09", tags="veqaj fnatic"),
             photo("32", EMEA, "FNATIC Veqaj at VCT EMEA Stage 2", "2026-08-09", tags="veqaj fnatic")]
    monkeypatch.setattr(requests, "get", TagFlickr(by_text={"Veqaj": shots}))
    subs = resolve_subjects([{"kind": "person", "name": "Veqaj"}], idx)
    pick, _, _ = ph.pick_photos("fk", subjects=subs, primary="Veqaj", second="", uses=[], now=NOW, idx=idx, avoid={"32"})
    assert pick["slot1"]["flickr_id"] == "31" and pick["slot2"]["card_type"] == "stage"
    pick, _, _ = ph.pick_photos("fk", subjects=subs, primary="Veqaj", second="", uses=[], now=NOW, idx=idx,
                                avoid={"31", "32"})
    assert pick["slot1"]["flickr_id"] in ("31", "32") and "already on the desk" in pick["notes"][-1]


def test_nothing_at_all_is_two_different_arena_frames(monkeypatch, idx):
    monkeypatch.setattr(requests, "get", TagFlickr())
    pick, _, _ = ph.pick_photos("fk", subjects=[], primary="", second="", uses=[], now=NOW, idx=idx,
                                item_key="x:185", text="VCT 2027 Kickoff brackets revealed")
    assert pick["slot1"]["card_type"] == pick["slot2"]["card_type"] == "stage"
    assert pick["slot1"]["flickr_id"] != pick["slot2"]["flickr_id"]


def test_game_news_gets_two_iconic_moments(monkeypatch, idx):
    monkeypatch.setattr(requests, "get", TagFlickr())
    pick, _, _ = ph.pick_photos("fk", subjects=[], primary="", second="", uses=[], now=NOW, idx=idx,
                                item_key="x:9", text="Riot are replaying the greatest Champions grand finals")
    one, two = pick["slot1"]["moment"], pick["slot2"]["moment"]
    assert one["event"] == "champions" and (one["event"], one["year"]) != (two["event"], two["year"])


# ---- moments ------------------------------------------------------------------------------------------

def test_moments_are_two_different_trophies_and_only_when_the_story_fits():
    got = mo.pick_moments("Masters Santiago 2027 bracket revealed", "x:1")
    assert got[0]["moment"]["place"] == "Santiago" and got[1]["moment"]["place"] != "Santiago"
    assert mo.pick_moments("Xipto Esports qualify for VCT Pacific Kickoff", "x:1") == []
    assert [m["flickr_id"] for m in mo.team_moments(["LOUD"])] == ["55595809232", "52367433551"]
    assert all(m["url"].endswith("_k.jpg") and m["thumb"] == m["url"] for m in mo.moment_photos())
    assert len({m["flickr_id"] for m in mo.moment_photos()}) == len(mo.moment_photos())


def test_a_year_or_a_grand_final_is_no_fit_for_a_trophy():
    """18 Dec 2026: an LCQ result (478, "GRAND FINAL"), a League of Legends post (481), a Game Changers staff move
    (485) and Riot's revenue letter (493, "In 2026, we shared $96 million") each got two random trophy lifts."""
    assert mo.pick_moments("MEATZN ARE GOING TO THE PACIFIC LCQ GRAND FINAL! 🔥", "x:478") == []
    assert mo.pick_moments("LEONES 🌐 beats ELEVATE 🇧🇷 2-0. LEONES 🌐 goes to the Grand Final.", "x:469") == []
    assert mo.pick_moments("Another record-breaking year for the VCT. In 2026, we shared $96 million with teams "
                           "from digital goods alone.", "x:493") == []
    # A team or the event still fits; so does the game's history with a year
    assert mo.pick_moments("Masters London set a VCT record of 10.2M peak viewers", "x:495")[0]["moment"]["place"] \
        == "London"
    assert mo.pick_moments("LOUD re-sign their 2026 world champions", "x:486")[0]["moment"]["teams"] == ["LOUD"]
    assert len(mo.pick_moments("A look back at the history of 2026", "x:1")) == 2


# ---- Liquipedia ---------------------------------------------------------------------------------------

def page(title, text):
    return {"pageid": abs(hash(title)) % 10 ** 6, "title": title,
            "revisions": [{"slots": {"main": {"contentmodel": "wikitext", "*": text}}}]}


CANADY = ("{{Infobox player\n|id=Canady\n|name=Canady\n|country=Thailand\n|team=Xipto Esports\n"
          "|image=Xipto Canady at VCT Pacific Stage 2 2026.jpg\n}}")
DOFFY = ("{{Infobox player\n|id=doffy\n|country=Thailand\n|team=Xipto Esports\n"
         "|image=Xipto doffy at VCT Pacific Stage 2 2026.jpg\n}}")
SUBROZA = ("{{Infobox player\n|id=Subroza\n|country=Canada\n|image=Subroza at BLAST Pro Series Copenhagen 2019.jpg\n}}")


def test_liquipedia_reads_the_persons_own_page_and_vets_the_file():
    info = lp.read_page(page("Canady", CANADY))
    assert info["ids"] == ["Canady"] and info["countries"] == ["Thailand"]
    canady = {"handle": "canady", "unrostered": True, "flag": ""}
    assert lp.is_this_person(info, canady, {"name": "Xipto Esports"})
    assert not lp.is_this_person(info, canady, None), "a bare handle nobody vouched for is anybody's"
    assert not lp.is_this_person(info, {"handle": "canady", "flag": "🇵🇭"}, None), "another country"
    assert not lp.photo_is_valorant_era("Subroza at BLAST Pro Series Copenhagen 2019.jpg")
    assert lp.photo_is_valorant_era("Xipto Canady at VCT Pacific Stage 2 2026.jpg")
    assert lp.flag_of("Thailand") == "🇹🇭"


def test_liquipedia_lookup_is_two_paced_requests_for_everyone():
    sent, slept, clock = [], [], [0.0]

    def fetch(url):
        sent.append(url)
        if "prop=revisions" in url:
            return json.dumps({"query": {"normalized": [{"from": "canady", "to": "Canady"}],
                                         "pages": {"1": page("Canady", CANADY), "2": page("Doffy", DOFFY),
                                                   "3": page("Subroza", SUBROZA), "-1": {"title": "Endoist", "missing": ""}}}}).encode()
        return json.dumps({"query": {"pages": {
            "-1": {"title": "File:Xipto Canady at VCT Pacific Stage 2 2026.jpg",
                   "imageinfo": [{"url": "https://liquipedia.net/commons/images/3/3a/Xipto_Canady.jpg", "width": 900, "height": 1200}]},
            "-2": {"title": "File:Xipto doffy at VCT Pacific Stage 2 2026.jpg",
                   "imageinfo": [{"url": "https://liquipedia.net/commons/images/d/d0/Xipto_doffy.jpg", "width": 300, "height": 400}]},
        }}}).encode()

    client = lp.Liquipedia(fetch=fetch, sleep=lambda s: (slept.append(round(s, 1)), clock.__setitem__(0, clock[0] + s)),
                           clock=lambda: clock[0])
    team = {"name": "Xipto Esports"}
    people = [{"handle": "canady", "unrostered": True}, {"handle": "Doffy", "unrostered": True},
              {"handle": "Subroza", "flag": "🇨🇦"}, {"handle": "Endoist", "unrostered": True}]
    cached = {}
    got = lp.lookup_choices(people, team, client=client, cache_get=cached.get,
                            cache_put=lambda k, v: cached.__setitem__(k, v))
    assert len(sent) == 2 and slept == [lp.PAUSE_S]
    assert [(c["subject"], c["src"]) for c in got] == [("canady", "liquipedia")], \
        "doffy's file is 300 px wide; Subroza's is from CS:GO; Endoist has no page"
    assert set(cached) == {"canady", "doffy", "subroza", "endoist"} and cached["endoist"] == []
    # Cached: no request at all the second time.
    again = lp.lookup_choices(people, team, client=client, cache_get=cached.get, cache_put=lambda k, v: None)
    assert len(sent) == 2 and [c["subject"] for c in again] == ["canady"]


def test_a_failed_liquipedia_lookup_is_never_cached():
    client = lp.Liquipedia(fetch=lambda url: (_ for _ in ()).throw(OSError("timed out")), sleep=lambda s: None)
    cached = {}
    got = lp.lookup_choices([{"handle": "canady", "unrostered": True}], {"name": "Xipto Esports"}, client=client,
                            cache_get=cached.get, cache_put=lambda k, v: cached.__setitem__(k, v))
    assert got == [] and cached == {} and client.errors and "timed out" in client.errors[0]


def test_an_unknown_handle_in_another_teams_caption_is_not_our_player(monkeypatch, idx):
    # Draft 182: Riot's 2022 "Surf of XERXIA" for a Xipto story. Liquipedia's file names Xipto: that one.
    xerxia = photo("52331265318", GLOBAL, "Surf of XERXIA Esports poses during VALORANT Champions 2022 Features Day",
                   "2022-08-27", w=1365, h=2048)
    monkeypatch.setattr(requests, "get", TagFlickr(by_text={"Surf": [xerxia]}))
    subs = [{"kind": "team", "name": "Xipto Esports", "flag": "🇹🇭", "verified": False, "handle": None, "team_code": None}]
    pick, _, _ = ph.pick_photos("fk", subjects=subs, primary="Xipto Esports", second="", uses=[], now=NOW, idx=idx,
                                background=["Surf"],
                                lp_lookup=lambda people, team: [lp_choice("Surf", "Xipto Surf at VCT Pacific Stage 2 2026.jpg")])
    assert pick["slot1"]["src"] == "liquipedia" and "52331265318" not in [c.get("flickr_id") for c in pick["candidates"]]


def test_with_every_arena_frame_on_the_desk_two_different_ones_still(monkeypatch, idx):
    monkeypatch.setattr(requests, "get", TagFlickr())
    every = {p["flickr_id"] for p in ph.STAGE_PHOTOS}
    pick, _, _ = ph.pick_photos("fk", subjects=[], primary="", second="", uses=[], now=NOW, idx=idx, item_key="x:184",
                                avoid=every)
    assert pick["slot1"]["card_type"] == pick["slot2"]["card_type"] == "stage"
    assert pick["slot1"]["flickr_id"] != pick["slot2"]["flickr_id"]


@pytest.mark.parametrize("logo_only", [True, False], ids=["switch on", "switch off"])
def test_a_429_stops_every_flickr_search_for_five_minutes(monkeypatch, idx, logo_only):
    monkeypatch.setattr(ph, "_throttled_until", 0.0)
    monkeypatch.setattr(ph, "ONE_PERSON_NO_PHOTO_LOGO_ONLY", logo_only)
    calls = []

    def throttled(url, params=None, headers=None, timeout=None, **kw):
        calls.append(dict(params))
        return FakeResponse(429, None, text="Too Many Requests")

    monkeypatch.setattr(requests, "get", throttled)
    subs = resolve_subjects([{"kind": "person", "name": "Veqaj"}, {"kind": "team", "name": "FNATIC"}], idx)
    pick, spend, errors = ph.pick_photos("fk", subjects=subs, primary="Veqaj", second="FNATIC", uses=[], now=NOW, idx=idx)
    assert len(calls) == 1 and spend[0]["n"] == 1, "no retry, no second subject, no team: Flickr asked for a pause"
    assert [e["error"] for e in errors] == ["search valorantesports for 'Veqaj': HTTP 429"]
    # Nothing from Flickr: the arena on image 1 (the desk makes it FNATIC's logo card). Veqaj plays for FNATIC: by
    # George's 14 Dec chain (the switch off) his team's own trophy lift stands in on image 2, as the copy chose
    # FNATIC for it; with the switch on (19 Dec) nobody stands in for him, so an event frame.
    assert pick["slot1"]["card_type"] == "stage"
    if logo_only:
        assert pick["slot2"]["card_type"] == "stage" and pick["slot2"]["flickr_id"] != pick["slot1"]["flickr_id"]
    else:
        assert pick["slot2"]["moment"]["teams"][0] == "FNATIC"
    pick, _, _ = ph.pick_photos("fk", subjects=subs, primary="Veqaj", second="", uses=[], now=NOW, idx=idx)
    assert pick["slot2"]["card_type"] == "stage", "no second subject: no trophy lift on a player's card"
    assert len(calls) == 1, "the next story inside five minutes asks nothing"


def test_an_americas_card_never_gets_another_leagues_arena_while_a_vct_event_frame_is_left(monkeypatch, idx):
    # 18 Dec 2026: Elevate's #467 got the VCT Pacific arena because every recent VCT event frame was on the desk.
    # Americas has no arena of its own on Riot's accounts, so Champions and Masters frames repeat before that.
    monkeypatch.setattr(requests, "get", TagFlickr())
    on_desk = {p["flickr_id"] for p in ph.STAGE_PHOTOS} | {p["flickr_id"] for p in ph.EVENT_PHOTOS if p["global"]}
    pick, _, _ = ph.pick_photos("fk", subjects=[], primary="", second="", uses=[], now=NOW, idx=idx, item_key="x:467",
                                text="VCT Americas Kickoff LCQ brackets revealed", avoid=on_desk)
    assert pick["slot1"]["card_type"] == pick["slot2"]["card_type"] == "stage"
    assert pick["slot1"]["flickr_id"] != pick["slot2"]["flickr_id"]
    for slot in ("slot1", "slot2"):
        assert pick[slot].get("region") in ("", "china") and pick[slot].get("global"), pick[slot].get("label")
    assert ph.event_fits({"region": "pacific", "global": False}, "pacific")
    assert not ph.event_fits({"region": "pacific", "global": False}, "americas")
