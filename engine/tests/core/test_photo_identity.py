"""Photos lane, round 3: who a photo shows (George, 18 Dec 2026: "we need to make sure that we are 100% accurate for
the images"). Captions are Riot's own, read from Flickr on 18 Dec 2026, unless marked as made up."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from news import photos as ph
from news.roster import build_roster_index

DATA = Path(__file__).resolve().parents[2] / "data"


@pytest.fixture(scope="module")
def idx():
    people = json.loads((DATA / "roster_people.json").read_text("utf-8"))
    teams = json.loads((DATA / "roster_teams.json").read_text("utf-8"))
    out = build_roster_index(people, teams)
    out.update({"people": people, "teams": teams})
    return out


def verdict(idx, handle, caption, day=""):
    person = ph._person_of(handle, None, idx)
    entry, count = ph.caption_person(caption, person, idx)
    day = day or ph.caption_day(caption)
    return bool(entry), count, bool(entry) and ph.team_fits(person, entry, day)


def test_a_team_name_that_contains_the_handle_is_not_the_player(idx):
    # Draft 473: XLG's Sharks got two YNG Sharks frames of other players.
    named, count, ok = verdict(idx, "Sharks", 'YNG Sharks, Matheus "fra" Fragozo', "2021-05-24")
    assert not ok and count == 2
    # Made up: a namesake on an org the roster does not know, years before our Sharks joined XLG.
    assert verdict(idx, "Sharks", "Sharks of YNG Sharks reacts during VCT on May 24, 2021")[2] is False
    assert verdict(idx, "Sharks", "Sharks of Xi Lai Gaming poses during Features Day on August 1, 2026")[2] is True


def test_a_common_word_handle_needs_the_cast_to_name_the_player(idx):
    stage = ("nobody of EDward Gaming reacts onstage at the VALORANT Masters London held at the Copper Box Arena on "
             "June 19, 2026 in London, England (Photo by Colin Young Wolff/Riot Games)")
    assert verdict(idx, "nobody", stage) == (True, 1, True), "EDG in June 2026: before he joined Trace (20 Nov)"
    portrait = ("nobody of EDward Gaming during VALORANT Champions Shanghai Features Day on September 20, 2026 in "
                "Shanghai, China (Photo by Lee Aiksoon/Riot Games)")
    assert verdict(idx, "nobody", portrait) == (True, 1, True)
    # Made up: Trace in June 2026 is the wrong team for that day.
    assert verdict(idx, "nobody", "nobody of Trace Esports poses during VCT China Media Day on June 1, 2026")[2] is False
    # Made up: a sentence with the word in it names nobody.
    assert verdict(idx, "Life", "Fans enjoy life at the VALORANT Masters London fan fest on June 05, 2026")[2] is False
    life = ("Life of Dragon Ranger Gaming at VALORANT Masters London on set during Features Day on June 05, 2026 in "
            "London, England (Photo by Jianhua Chen/Riot Games)")
    assert verdict(idx, "Life", life) == (True, 1, True)


def test_two_people_in_the_cast_is_never_one_players_photo(idx):
    two = ("PatMen (L) of Global Esports and nobody of EDward Gaming arrive to compete during VALORANT Champions "
           "Shanghai Group Stage Day 8 at Jing’an Sports Center on October 02, 2026 in Shanghai, China")
    named, count, _ok = verdict(idx, "nobody", two)
    assert named and count == 2
    three = "Smoggy, Jieni7, and nobody of EDward Gaming are seen onstage at the VALORANT Masters London"
    assert verdict(idx, "nobody", three)[:2] == (True, 3)


def test_the_full_name_round_the_quoted_handle_vouches_for_an_old_team(idx):
    # Made up in Riot's Getty style. TenZ joined T1 on 12 Nov 2026.
    assert verdict(idx, "TenZ", 'Tyson "TenZ" Ngo of Sentinels poses during VCT Americas Media Day on Feb 1, 2026')[2]
    assert verdict(idx, "TenZ", 'Tyson "TenZ" Ngo of T1 poses during VCT Pacific Media Day on Dec 1, 2026')[2]
    # T1 before he joined is wrong whatever the caption says.
    assert not verdict(idx, "TenZ", 'Tyson "TenZ" Ngo of T1 poses during VCT Pacific Media Day on Feb 1, 2026')[2]


def test_the_league_style_puts_the_team_first(idx):
    assert verdict(idx, "Life", "Dragon Ranger Gaming Life at VCT China Stage 1 on May 1, 2026")[2] is True


@pytest.mark.parametrize("name", ["Corp GC", "Karmine Corp GC", "@KryonEsportsGG", "geng_gold", "MIBR GC", "Team Solid",
                                  "Kickoff Americas 2027", "TESFED Türkiye Kupası 2026"])
def test_a_subject_off_the_roster_resolves_to_nothing(idx, name):
    for kind in ("person", "team"):
        st = ph.story_people([{"kind": kind, "name": name}], name, idx)
        assert st.person is None and st.team is None and st.subject == "", (kind, name)


def test_roster_people_and_teams_still_resolve(idx):
    st = ph.story_people([{"kind": "person", "name": "Sharks", "team_code": "XLG"},
                          {"kind": "team", "name": "Xi Lai Gaming", "team_code": "XLG"}], "Sharks", idx)
    # Sharks left XLG on 18 Dec 2026 (Liquipedia): his row has no team or join date since, the story keeps XLG
    assert st.person["handle"] == "Sharks" and st.person["flag"] == "🇨🇳" and st.team["code"] == "XLG"
    assert st.person["team_code"] is None and not st.person.get("joined")


def test_the_rest_of_a_team_name_and_an_is_verb_are_not_a_second_person(idx):
    # Riot's captions read from Flickr on 18 Dec 2026 (audit drafts 376, 355 and 348): one person each, not two.
    dambi = ("Dambi of NS RedForce reacts onstage during VALORANT Champions Shanghai Group Stage Day 9 at Jing’an "
             "Sports Center on October 03, 2026 in Shanghai, China (Photo by Colin Young-Wolff/Riot Games)")
    assert verdict(idx, "Dambi", dambi)[:2] == (True, 1)
    francis = "Francis of NS RedForce during VALORANT Champions Shanghai Features Day on September 20, 2026"
    assert verdict(idx, "Francis", francis) == (True, 1, True)
    xavi = ("xavi8k of Global Esports is interviewed backstage during VALORANT Champions Shanghai Group Stage Day 8 "
            "at Jing’an Sports Center on October 02, 2026 in Shanghai, China")
    assert verdict(idx, "xavi8k", xavi)[:2] == (True, 1)


def test_at_a_roster_team_is_their_team_and_at_a_place_is_not(idx):
    # Draft 328: "Neon at LEVIATÁN at the ... Media Day" is Neon of LEVIATÁN.
    neon = ("Neon at LEVIATÁN at the VCT Americas 2026 Stage 1 Media Day at Riot Games Arena in April 2026. "
            "(Christian Betancourt/Riot Games)")
    assert verdict(idx, "Neon", neon, "2026-04-01") == (True, 1, True)
    # A place after "at" is not a team: the cast stays "Laz" with no team, which needs Riot's full name.
    laz = "Esports costreamer Laz is seen at the VALORANT Masters London held at the Copper Box Arena on June 19, 2026"
    named, count, ok = verdict(idx, "Laz", laz)
    assert named and count == 1 and not ok


def test_an_old_team_in_the_league_they_play_in_now_fits(idx):
    # Draft 388: S1Mon (Taiwanese flag) plays in China for Any Questions Gaming since August 2025; Riot's February
    # 2025 caption has him at EDward Gaming, a China team. The league of the team he plays for now counts.
    s1mon = ("Bangkok, Thailand - February 18 : S1Mon of EDward Gaming at VALORANT Masters Bangkok Features Day on "
             "February 18, 2025 in Bangkok, Thailand")
    assert verdict(idx, "S1Mon", s1mon) == (True, 1, True)
