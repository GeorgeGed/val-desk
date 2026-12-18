"""photos.py: Riot Flickr search, identity rule, tiers, fallbacks, rotation, second image.
Cases ported from code/test/code.test.mjs (flickr-candidates.js, photo-identity.js)."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
import requests

from news import photos as ph
from news.roster import build_roster_index, resolve_subjects
from tests.news.conftest import N8N_PEOPLE, N8N_TEAMS, FakeResponse, Recorder

NOW = datetime(2026, 9, 13, 15, 0, tzinfo=timezone.utc)
EMEA = "191223371@N05"


def mk(pid, **extra):
    p = {"id": pid, "owner": EMEA, "url_k": f"https://live.staticflickr.com/{pid}_k.jpg", "width_k": "2048",
         "height_k": "1365", "tags": "fnatic veqaj", "description": {"_content": "FNATIC Veqaj at VCT EMEA Stage 1"},
         "title": "x", "datetaken": "2026-04-09 12:00:00"}
    p.update(extra)
    return p


def resp(*photos):
    return [{"photos": {"photo": list(photos)}}]


def story(idx, person=None, team=None, primary=None, raw=None):
    subs = raw if raw is not None else resolve_subjects(
        ([{"kind": "person", "name": person}] if person else []) + ([{"kind": "team", "name": team}] if team else []), idx)
    return ph.story_people(subs, primary if primary is not None else (person or team or ""), idx)


def ids(cands, tiers=False):
    out = []
    for c in cands:
        if c.get("card_type") == "stage":
            out.append("stage")
        elif tiers:
            out.append([c["flickr_id"], c.get("tier")])
        else:
            out.append(c["flickr_id"] + (":" + c["card_type"] if c.get("card_type") else ""))
    return out


def run(responses, st, idx, **kw):
    return ph.build_candidates(responses, st, idx, now=NOW, item_key="x:1", **kw)


# ---- candidates (flickr-candidates.js) -------------------------------------------------------------

def test_the_person_alone_first_then_team_shots_naming_them_then_the_arena(n8n_idx):
    r = resp(
        mk("31"),
        mk("32", datetaken="2022-02-01 12:00:00", tags="teamheretics veqaj",
           description={"_content": "Team Heretics Veqaj at VCT EMEA 2022"}),
        # two roster players tagged: never his solo photo, only a team photo
        mk("33", tags="fnatic engh veqaj",
           description={"_content": "Berlin, Germany – April 9, 2026: FNATIC faces Team Vitality during Week 2 of VCT EMEA Stage 1"}),
        # a caption listing two people is a group shot
        mk("34", description={"_content": "Veqaj and Boaster of FNATIC at VCT EMEA Stage 1"}),
    )
    cands, notes = run(r, story(n8n_idx, "Veqaj", "FNATIC"), n8n_idx)
    # Round 3: 32 ("Team Heretics Veqaj", 2022) is his old team and the roster has no join date to vouch for it;
    # 33 names Veqaj only by Riot's tag. Neither is his photo any more.
    assert ids(cands) == ["31", "34:group", "stage"] and notes == []
    assert cands[0]["tier"] == 1
    assert cands[0]["url"] == "https://live.staticflickr.com/31_k.jpg" and cands[0]["shoot"] == "vctemea:2026-04-09"
    assert cands[0]["src"] == "flickr" and cands[0]["owner"] == EMEA and cands[0]["taken_at"] == "2026-04-09T12:00:00.000Z"


def test_current_team_first_portrait_first_within_a_tier_up_to_max_attempts(n8n_idx):
    r = resp(
        mk("10", datetaken="2026-04-09 18:00:00"),
        mk("11", width_k="1365", height_k="2048", datetaken="2026-04-01 12:00:00"),
        mk("12", datetaken="2026-04-09 19:00:00"),
        mk("13", owner="99999999@N01"),
        mk("14", tags="fnatic crashies", description={"_content": "FNATIC Crashies at VCT EMEA Stage 1"}),
    )
    cands, _ = run(r, story(n8n_idx, "Veqaj", "FNATIC"), n8n_idx, max_attempts=2)
    assert [x for x in ids(cands, tiers=True) if x != "stage" and not str(x).endswith(":group")][:2] == [["11", 1], ["12", 1]]
    assert sum(1 for c in cands if not c.get("card_type")) == 2


def test_no_riot_photo_means_the_arena_never_a_logo(n8n_idx):
    cands, _ = run(resp(), story(n8n_idx, "Veqaj", "FNATIC"), n8n_idx)
    assert ids(cands) == ["stage"] and cands[0]["url"] in [p["url"] for p in ph.STAGE_PHOTOS]
    cands, _ = run([], story(n8n_idx, team="FNATIC"), n8n_idx)
    assert ids(cands) == ["stage"]


def test_getty_captions_name_their_cast():
    paris = lambda t: f"PARIS, FRANCE - {t} at Les Arènes de Grand Paris Sud on September 15, 2025 in Paris, France (Photo by Colin Young-Wolff/Riot Games)"  # noqa: E731
    assert ph.caption_people(paris("Veqaj of Fnatic is seen on stage during VALORANT Champions Paris Group Stage Day 4")) == ["Veqaj of Fnatic"]
    assert ph.caption_people("Veqaj of Fnatic is seen meeting fans during VALORANT Masters Santiago Swiss Stage Day 3 held at Espacio Riesco on March 2, 2026 in Santiago, Chile") == ["Veqaj of Fnatic"]
    assert ph.caption_people(paris("(L-R) kaajak, Veqaj, and Boaster of Fnatic are seen on stage during VALORANT Champions Paris Group Stage Day 4")) == ["(L-R) kaajak", "Veqaj", "and Boaster of Fnatic"]
    assert ph.caption_people(paris("Veqaj (L) and crashies of Fnatic are seen on stage during VALORANT Champions Paris Group Stage Day 4")) == ["Veqaj (L)", "crashies of Fnatic"]
    assert ph.caption_people(paris("Fnatic react onstage at VALORANT Champions Paris Playoffs Stage Day 1")) == ["Fnatic"]
    assert ph.caption_people("Gentle Mates (L) and NRG are seen walking on stage during VALORANT Masters Santiago Swiss Stage Day 3 held at Espacio Riesco on March 2, 2026 in Santiago, Chile") == ["Gentle Mates (L)", "NRG"]
    assert ph.getty_cast("Boaster and Shake of Fnatic are seen on stage during VALORANT Champions Paris") is None
    assert ph.names_person("forsakeN of Paper Rex", "f0rsakeN") is True
    assert ph.names_person("woot of Natus Vincere", "wo0t") is True
    assert ph.names_person("Cloud of GIANTX", "Ethan") is False
    assert ph.caption_people("Veqaj of Fnatic engages with fans during meet and greet at the VALORANT Masters London Fan Fest") == ["Veqaj of Fnatic"]
    assert ph.caption_people("Veqaj of Fnatic takes a selfie with a fan at the VALORANT Masters London held at the Copper Box Arena") == ["Veqaj of Fnatic"]
    assert ph.caption_people("Veqaj (L) and Temet of Team Chaos react onstage during Show Match at the VALORANT Masters London") == ["Veqaj (L)", "Temet of Team Chaos"]
    assert ph.caption_people("Berlin, Germany – April 30, 2026: BBL Esports (BBL) faces Fnatic (FNC) during Week 5 Day 2 of VCT EMEA Stage 1 at the Riot Games Arena in Berlin. Photo by Wojciech Wandzel/Riot Games") is None


def test_on_a_transfer_photos_in_the_current_shirt_come_first(n8n_idx):
    getty = lambda pid, desc, taken: mk(pid, tags="", datetaken=taken, description={"_content": f"PARIS, FRANCE - {desc} at Les Arènes de Grand Paris Sud on September 15, 2026 in Paris, France (Photo by Colin Young-Wolff/Riot Games)"})  # noqa: E731
    r = resp(
        getty("41", "Veqaj of Fnatic is seen on stage during VALORANT Champions Paris Group Stage Day 4", "2026-09-01 12:00:00"),
        getty("42", "(L-R) Veqaj and Boaster of Fnatic are seen on stage during VALORANT Champions Paris Group Stage Day 4", "2026-09-02 12:00:00"),
        getty("43", "Veqaj of Team Heretics is seen on stage during VALORANT Champions Paris Group Stage Day 4", "2026-09-03 12:00:00"),
    )
    cands, notes = run(r, story(n8n_idx, "Veqaj", "Sentinels"), n8n_idx)
    # 43 ("Veqaj of Team Heretics") needs his join date at FNATIC to be right for its day (round 3).
    assert [x for x in ids(cands, tiers=True) if isinstance(x, list)] == [["41", 1]]
    assert notes == []
    assert cands[0]["frontal"] is False and cands[0]["event"] == "VALORANT Champions Paris Group Stage Day 4 · 2026-09-01"


def test_a_team_only_story_shows_the_team_never_fans_old_photos_or_another_team(n8n_idx):
    mk2 = lambda pid, desc, w=2048, h=1366, taken="2026-06-19 12:00:00": {  # noqa: E731
        "id": pid, "owner": EMEA, "url_k": f"https://live.staticflickr.com/{pid}_k.jpg", "width_k": str(w), "height_k": str(h),
        "tags": "vctemea", "description": {"_content": desc}, "title": "VCT EMEA", "datetaken": taken}
    r = resp(mk2("41", "Boaster of FNATIC walks onstage", 1366, 2048), mk2("42", "FNATIC bow onstage at VCT EMEA"),
             mk2("43", "FNATIC fans cheer at the fan fest"), mk2("44", "FNATIC faces Sentinels onstage"),
             mk2("45", "FNATIC bow onstage in 2023", 2048, 1366, "2023-02-01 12:00:00"))
    st = story(n8n_idx, team="FNATIC")
    assert ph.search_texts(st.person, st.team, st.named) == ["FNATIC"]
    cands, _ = run(r, st, n8n_idx)
    # 41 "walks onstage" is a back to camera (graphics-real-photos, 16 Oct 2026): never a team card.
    assert [c["flickr_id"] for c in cands if c["card_type"] != "stage"] == ["42"]
    assert cands[0]["card_type"] == "group" and cands[-1]["card_type"] == "stage"


def test_a_game_changers_photo_never_backs_a_vct_story(n8n_idx):
    mk2 = lambda pid, desc, tags: {"id": pid, "owner": EMEA, "url_k": f"https://live.staticflickr.com/{pid}_k.jpg",  # noqa: E731
                                   "width_k": "2048", "height_k": "1366", "tags": tags, "description": {"_content": desc},
                                   "title": "VCT EMEA", "datetaken": "2026-06-19 12:00:00"}
    st = story(n8n_idx, team="FNATIC")
    r = resp(mk2("61", "FNATIC vs G2 Gozen during VCT Game Changers EMEA 2026", "fnatic g2gozen vctgamechangersemea2026"),
             mk2("62", "FNATIC bow onstage at VCT EMEA", "fnatic vctemea"))
    assert [c["flickr_id"] for c in run(r, st, n8n_idx)[0] if c["card_type"] != "stage"] == ["62"]
    only_gc = resp(mk2("63", "Gentle Mates vs G2 Gozen, VCT Game Changers EMEA", "gentlemates vctgamechangers"))
    assert ids(run(only_gc, st, n8n_idx)[0]) == ["stage"]


def _fixture(pid, tags, desc):
    return {"id": pid, "owner": EMEA, "url_k": f"https://live.staticflickr.com/{pid}_k.jpg", "width_k": "1365",
            "height_k": "2048", "title": "VCT EMEA 2026 Stage 2 Playoffs Day 1", "datetaken": "2026-08-20 12:00:00",
            "tags": tags, "description": {"_content": desc}}


VIT_EP = ("Berlin, Germany – August 20, 2026: FNATIC (FNC) faces Enterprise Esports (EP) during VCT EMEA Stage 2 Playoffs "
          "at the Riot Games Arena in Berlin. Photo by Sasha Safronova/Riot Games.")
TWO = _fixture("61", "czerwony koshmaras vctemea vctemea2026 vctemeastage2 vctemeastage22026 esports valorant riotgamesarena "
                     "berlin berlingermany germany riotgames riotgamesberlin riotgamesesports sashasafronova playoffs "
                     "stage2playoffs august202026 2026 fnatic fnc enterpriseesports ep fncvsep veqaj", VIT_EP)
ONE = _fixture("62", "vctemea vctemea2026 vctemeastage2 vctemeastage22026 esports valorant riotgamesarena berlin berlingermany "
                     "germany riotgames riotgamesberlin riotgamesesports michałkonkol groupstage stage2groupstage week2 "
                     "july232026 2026 fnatic fnc natusvincere navi fncvsnavi veqaj",
               "Berlin, Germany – July 23, 2026: FNATIC (FNC) faces Natus Vincere (NAVI) during Week 2 of VCT EMEA Stage 2 "
               "Group Stage at the Riot Games Arena in Berlin. Photo by Michał Konkol/Riot Games.")


def solo_ids(cands):
    return [c["flickr_id"] for c in cands if not c.get("card_type")]


def test_a_frame_only_riots_tag_names_is_never_one_players_photo(n8n_idx):
    # Round 3 (George, 18 Dec 2026: "100% accurate"): Riot's caption must name the person; a fixture frame that
    # names two teams and carries the player's tag shows whoever was nearest the camera.
    st = story(n8n_idx, "Veqaj", "FNATIC")
    assert solo_ids(run(resp(TWO, ONE), st, n8n_idx)[0]) == []
    colour = dict(TWO, id="63", tags=TWO["tags"].replace(" koshmaras", ""))
    assert solo_ids(run(resp(colour), st, n8n_idx)[0]) == []


def _emea_caption(a, a_code, b, b_code, day="August 7"):
    return {"_content": f"Berlin, Germany – {day}, 2026: {a} ({a_code}) faces {b} ({b_code}) during VCT EMEA Stage 2 "
                        f"Play-Ins at the Riot Games Arena in Berlin. Photo by Michał Konkol/Riot Games."}


def _emea_tags(extra):
    return ("vctemea vctemea2026 vctemeastage2 esports valorant riotgamesarena berlin berlingermany germany riotgames "
            "riotgamesberlin michałkonkol playins stage2playins august72026 2026 " + extra)


def emea_photo(pid, a, a_code, b, b_code, **extra):
    sq = lambda s: s.lower().replace(" ", "")  # noqa: E731
    p = mk(pid, description=_emea_caption(a, a_code, b, b_code),
           tags=_emea_tags(f"{sq(a)} {a_code.lower()} {sq(b)} {b_code.lower()} {a_code.lower()}vs{b_code.lower()} kachoww"),
           title="VCT EMEA 2026 Stage 2 Play-Ins Day 2", datetaken="2026-08-07 18:33:03")
    p.update(extra)
    return p


@pytest.fixture()
def berlin_idx():
    people = [dict(p) for p in N8N_PEOPLE] + [{"handle": "BerLIN", "team_code": "JDG", "role": "player", "flag": "🇨🇳",
                                              "flag_verified": True, "aliases": []}]
    return build_roster_index(people, [dict(t) for t in N8N_TEAMS])


def kachoww(idx):
    subs = [{"kind": "person", "name": "Kachoww", "handle": "Kachoww", "team_code": None, "flag": "🇹🇷", "verified": False},
            {"kind": "team", "name": "Gentle Mates", "handle": None, "team_code": "M8", "flag": "🇫🇷", "verified": True}]
    return ph.story_people(subs, "Kachoww", idx)


def test_a_handle_the_roster_does_not_know_gets_no_frames(berlin_idx):
    # Round 3: an unrostered subject resolves to nothing (ROUND3 audit: "Corp GC", "@KryonEsportsGG"), so
    # Kachoww's tag on two fixtures no longer makes them his photos.
    r = resp(emea_photo("51", "PCIFIC Esports", "PCF", "Fire Flux Esports", "FF"),
             emea_photo("52", "Fire Flux Esports", "FF", "Team Heretics", "TH", width_k="1365", height_k="2048"))
    st = kachoww(berlin_idx)
    assert st.person is None
    cands, notes = ph.build_candidates(r, st, berlin_idx, now=NOW, item_key="x:2100922550398152724")
    assert ids(cands) == ["stage"] and notes == []


def test_a_batch_applied_tag_is_not_trusted(berlin_idx):
    r = resp(emea_photo("61", "PCIFIC Esports", "PCF", "Fire Flux Esports", "FF"),
             emea_photo("62", "Fire Flux Esports", "FF", "Joblife", "JL"),
             emea_photo("63", "Enterprise Esports", "EP", "Gentle Mates", "M8"))
    cands, notes = ph.build_candidates(r, kachoww(berlin_idx), berlin_idx, now=NOW, item_key="x:2100922550398152724")
    assert ids(cands) == ["stage"]


def test_an_unrostered_player_gets_no_solo_photos(berlin_idx):
    r = resp(emea_photo("71", "Fire Flux Esports", "FF", "Team Vitality", "VIT"),
             emea_photo("72", "Fire Flux Esports", "FF", "BBL Esports", "BBL"))
    cands, _ = ph.build_candidates(r, kachoww(berlin_idx), berlin_idx, now=NOW, item_key="x:1")
    assert solo_ids(cands) == []


def test_caption_words_and_matchups():
    words = ph.caption_word_forms("Los Angeles, United States: Riot Games Arena in Berlin, Germany")
    assert {"berlin", "berlingermany", "riotgamesarena"} <= words and "ange" not in words
    assert ph.matchup_of(_emea_caption("PCIFIC Esports", "PCF", "Fire Flux Esports", "FF")["_content"]) == ["PCF", "FF"]
    assert ph.matchup_of("FNATIC Veqaj at VCT EMEA Stage 1") is None


def test_tag_forms_and_text_helpers():
    assert ph.tag_forms_for("sh1n", ["sh1n"]) == ["sh1n", "shin"]
    assert ph.tag_forms_for("sh1n", ["sh1n", "shin"]) == ["sh1n"]
    assert ph.tag_forms_for("77even", ["77even"]) == ["77even"]
    assert ph.tag_form("Paper Rex") == "paperrex" and ph.fold("Michał Konkol") == "michalkonkol"
    assert ph.spoken("s0m") == "som" and ph.spoken("d4v41") is None
    assert ph.has_word("FNATIC bow onstage", "fnatic") and not ph.has_word("FNATICS", "fnatic")


def test_flickr_refuses_in_two_shapes():
    assert ph.flickr_refused([{"stat": "fail", "code": 201, "message": "x"}, {"stat": "ok", "photos": {"total": 3, "photo": []}}])
    assert ph.flickr_refused([{"stat": "ok", "photos": {"total": 0, "photo": []}}, {"stat": "ok", "photos": {"total": "0", "photo": []}}])
    assert not ph.flickr_refused([{"stat": "ok", "photos": {"total": 0, "photo": []}}, {"stat": "ok", "photos": {"total": 2, "photo": []}}])
    assert not ph.flickr_refused([])


def test_a_refused_lookup_is_noted_and_the_fallbacks_still_run(n8n_idx):
    failure = {"stat": "fail", "code": 201, "message": "Sorry, the Flickr API service is not currently available."}
    cands, notes = run([failure, {"stat": "ok", "photos": {"photo": []}}], story(n8n_idx, "Veqaj", "FNATIC"), n8n_idx)
    assert notes == ["Flickr refused 1 of 2 lookups, so a photo of Veqaj cannot be ruled out"]
    assert ids(cands) == ["stage"]


def test_an_audience_frame_never_fronts_a_team_card(n8n_idx):
    crowd = mk("81", tags="vctemea", description={"_content": "FNATIC engages with the audience"}, title="VCT EMEA")
    stage = mk("82", tags="vctemea", description={"_content": "FNATIC bow onstage"}, title="VCT EMEA")
    cands, _ = run(resp(crowd, stage), story(n8n_idx, team="FNATIC"), n8n_idx)
    assert ids(cands) == ["82:group", "stage"]


# ---- rotation and the second image (photo-identity.js) ----------------------------------------------

def shot(pid, day, **extra):
    p = {"url": f"https://x/{pid}.jpg", "flickr_id": pid, "owner": "vctamericas", "taken_at": f"{day}T12:00:00.000Z"}
    p.update(extra)
    return p


def fids(lst):
    return [p["flickr_id"] for p in lst]


def test_rotation_a_shown_shoot_goes_behind_every_fresh_shoot():
    lst = [shot("p1", "2026-09-13", tier=1), shot("p2", "2026-09-13", tier=1), shot("p3", "2026-07-30", tier=1),
           shot("p4", "2026-08-15", tier=1)]
    hist = [{"subject": "johnqt", "photo_key": "p1", "shoot": "vctamericas:2026-09-13", "used_at": "2026-09-16T05:30:00"}]
    assert fids(ph.rotate_photos(lst, hist, lambda c: "johnqt")) == ["p3", "p4", "p2", "p1"]


def test_rotation_least_recently_shown_comes_back_first():
    lst = [shot("a", "2026-07-01", tier=1), shot("b", "2026-07-02", tier=1)]
    hist = [{"subject": "curry", "photo_key": "a", "shoot": "vctamericas:2026-07-01", "used_at": "2026-09-21T05:30:00"},
            {"subject": "curry", "photo_key": "b", "shoot": "vctamericas:2026-07-02", "used_at": "2026-09-19T05:30:00"}]
    assert fids(ph.rotate_photos(lst, hist, lambda c: "curry")) == ["b", "a"]


def test_rotation_never_crosses_bands_and_never_drops_a_photo():
    lst = [shot("now", "2026-08-28", tier=1), shot("old", "2024-06-01", tier=2), shot("team", "2026-08-01", card_type="group")]
    hist = [{"subject": "vora", "photo_key": "now", "shoot": "vctamericas:2026-08-28", "used_at": "2026-09-20T10:00:00"}]
    assert fids(ph.rotate_photos(lst, hist, lambda c: "vora")) == ["now", "old", "team"]


def test_rotation_the_exact_photo_counts_whoever_it_fronted_a_shoot_only_for_its_subject():
    lst = [shot("huddle", "2026-08-28"), shot("solo", "2026-08-28"), shot("other", "2026-08-29")]
    hist = [{"subject": "team:100 thieves", "photo_key": "huddle", "shoot": "vctamericas:2026-08-28", "used_at": "2026-09-21T20:00:00"}]
    assert fids(ph.rotate_photos(lst, hist, lambda c: "asuna")) == ["other", "solo", "huddle"]


def test_rotation_each_player_keeps_their_own_history():
    lst = [shot("z1", "2026-08-28", who="zekken"), shot("j1", "2026-08-28", who="johnqt")]
    hist = [{"subject": "zekken", "photo_key": "z0", "shoot": "vctamericas:2026-08-28", "used_at": "2026-09-20T10:00:00"}]
    assert fids(ph.rotate_photos(lst, hist, lambda c: c["who"])) == ["j1", "z1"]


def test_second_photo_never_the_card_frame_another_day_first():
    used = {"url": "https://live.staticflickr.com/a_k.jpg", "flickr_id": "55483270976", "taken_at": "2026-08-28T14:00:00.000Z"}
    lst = [dict(used),
           {"url": "https://live.staticflickr.com/b_k.jpg", "flickr_id": "55483270977", "taken_at": "2026-08-28T14:01:00.000Z"},
           {"url": "https://live.staticflickr.com/c_k.jpg", "flickr_id": "55478759151", "taken_at": "2026-08-21T12:00:00.000Z"},
           {"url": "https://live.staticflickr.com/d_k.jpg", "flickr_id": "55466227075", "taken_at": "2026-08-15T12:00:00.000Z"},
           {"url": "https://live.staticflickr.com/c_k.jpg", "flickr_id": "55478759151", "taken_at": "2026-08-21T12:00:00.000Z", "lenient": True},
           {"url": "https://liquipedia.net/commons/images/0/0a/EP_paTiTek.jpg", "source": "liquipedia"},
           {"url": "https://live.staticflickr.com/team_k.jpg", "flickr_id": "1", "card_type": "group"},
           {"url": "https://live.staticflickr.com/arena_k.jpg", "flickr_id": "2", "card_type": "stage"}]
    out = ph.line_up_second_photos(lst, used, 10)
    assert [p.get("flickr_id") or p.get("source") for p in out] == ["55478759151", "55466227075", "liquipedia", "55483270977"]
    assert all(not p.get("lenient") for p in out)
    assert len(ph.line_up_second_photos(lst, used)) == 4


def test_second_photo_a_team_card_gets_another_team_shot():
    used = {"url": "https://x/team1.jpg", "flickr_id": "10", "card_type": "group", "taken_at": "2026-08-20"}
    lst = [used, {"url": "https://x/p1.jpg", "flickr_id": "11", "taken_at": "2026-08-19"},
           {"url": "https://x/team2.jpg", "flickr_id": "12", "card_type": "group", "taken_at": "2026-08-12"},
           {"url": "https://x/arena.jpg", "card_type": "stage"}]
    assert fids(ph.line_up_second_photos(lst, used)) == ["12"]
    assert ph.line_up_second_photos([used], used) == []


def test_second_photo_a_teammate_before_another_frame_of_the_same_player():
    used = {"url": "https://x/1.jpg", "flickr_id": "1", "who": "f0rsaken", "taken_at": "2026-09-01"}
    lst = [used, {"url": "https://x/2.jpg", "flickr_id": "2", "who": "jinggg", "taken_at": "2026-08-01", "rules": {}},
           {"url": "https://x/3.jpg", "flickr_id": "3", "who": "f0rsaken", "taken_at": "2026-09-01"},
           {"url": "https://x/4.jpg", "flickr_id": "4", "who": "f0rsaken", "taken_at": "2026-07-01"}]
    out = ph.line_up_second_photos(lst, used)
    assert fids(out) == ["2", "4", "3"] and all("rules" not in p for p in out)


def test_second_photo_a_shown_shoot_goes_behind_a_fresh_one():
    used = shot("card", "2026-08-28")
    lst = [used, shot("s1", "2026-08-21"), shot("s2", "2026-08-15")]
    hist = [{"subject": "patitek", "photo_key": "x", "shoot": "vctamericas:2026-08-21", "used_at": "2026-09-20T10:00:00"}]
    assert fids(ph.line_up_second_photos(lst, used, 4, hist, "patitek")) == ["s2", "s1"]


def test_recent_history_keeps_a_year_and_only_fresh_claims():
    uses = [{"subject": "a", "photo_key": "1", "shoot": "s", "lane": "story", "used_at": "2026-09-01T00:00:00Z"},
            {"subject": "a", "photo_key": "2", "shoot": "s", "lane": "story", "used_at": "2025-09-01T00:00:00Z"},
            {"subject": "a", "photo_key": "3", "shoot": "s", "lane": "story claim", "used_at": "2026-09-13T14:55:00Z"},
            {"subject": "a", "photo_key": "4", "shoot": "s", "lane": "story claim", "used_at": "2026-09-13T14:00:00Z"}]
    assert [r["photo_key"] for r in ph.recent_history(uses, NOW)] == ["1", "3"]


def test_seed_photo_uses_shape_matches_the_shoot_key():
    from tests.news.conftest import seed
    uses = seed("photo_uses.json")
    assert len(uses) > 1000
    flickr_rows = [u for u in uses if not str(u["shoot"]).startswith("photo:")]
    owner, _, day = flickr_rows[0]["shoot"].partition(":")
    assert owner in ph.OWNERS.values() and len(day) == 10


# ---- stage photos ------------------------------------------------------------------------------------

def test_stage_photos_are_stock_rows_with_k_urls():
    assert len(ph.STAGE_PHOTOS) == 4
    for p in ph.STAGE_PHOTOS:
        assert p["key"] == "stage-" + p["flickr_id"] and p["label"] == "VALORANT Masters London arena"
        assert p["category"] == "event" and p["src"] == "stock" and p["card_type"] == "stage"
        assert p["url"].endswith("_k.jpg") and p["thumb"] == p["url"]
    a = ph.stage_photo("x:2100922550398152724", "veqaj")
    assert a == {**ph.stage_photo("x:2100922550398152724"), "subject": "veqaj"}
    n = sum(ord(c) for c in "x:2100922550398152724") % 9973
    assert a["flickr_id"] == ph.STAGE_PHOTOS[n % 4]["flickr_id"]


# ---- the Flickr API, mocked --------------------------------------------------------------------------

class FakeFlickr:
    """flickr.photos.search answered per (text, owner); getSizes/getInfo per photo id."""

    def __init__(self, by_text=None, fail_first=0):
        self.by_text = by_text or {}
        self.fail_first = fail_first
        self.calls: list[dict] = []

    def __call__(self, url, params=None, headers=None, timeout=None, **kw):
        assert url == ph.FLICKR_REST
        self.calls.append(dict(params))
        if self.fail_first > 0:
            self.fail_first -= 1
            return FakeResponse(200, {"stat": "fail", "code": 105, "message": "Service currently unavailable"})
        if params["method"] == "flickr.photos.search":
            got = [p for p in self.by_text.get(params["text"], []) if p["owner"] == params["user_id"]]
            return FakeResponse(200, {"stat": "ok", "photos": {"page": 1, "pages": 1, "perpage": 100,
                                                               "total": len(got), "photo": got}})
        raise AssertionError(params["method"])


def test_search_request_follows_the_n8n_request(monkeypatch, n8n_idx):
    monkeypatch.setattr(ph, "_sleep", lambda s: None)
    fake = FakeFlickr({})
    monkeypatch.setattr(requests, "get", fake)
    ph.search_player_photos("fk", "Veqaj", n8n_idx, now=NOW)
    assert fake.calls[0] == {"method": "flickr.photos.search", "user_id": "192820496@N05", "text": "Veqaj",
                             "per_page": "100", "sort": "date-taken-desc", "content_type": "1", "media": "photos",
                             "extras": "description,tags,date_taken,url_k,url_l,url_c,owner_name",
                             "api_key": "fk", "format": "json", "nojsoncallback": "1"}
    assert [c["user_id"] for c in fake.calls[:4]] == list(ph.OWNERS)


def test_pick_photos_slots_spend_and_search_plan(monkeypatch, n8n_idx):
    monkeypatch.setattr(ph, "_sleep", lambda s: None)
    veqaj = [mk("31", url_c="https://live.staticflickr.com/31_c.jpg"),
             mk("35", datetaken="2026-03-01 12:00:00", width_k="1365", height_k="2048")]
    fake = FakeFlickr({"Veqaj": veqaj, "FNATIC": [mk("90", tags="fnatic vctemea", description={"_content": "Veqaj and Boaster of FNATIC bow onstage"})]})
    monkeypatch.setattr(requests, "get", fake)
    subs = resolve_subjects([{"kind": "person", "name": "Veqaj"}, {"kind": "team", "name": "FNATIC"}], n8n_idx)
    pick, spend, errors = ph.pick_photos("fk", subjects=subs, primary="Veqaj", second="FNATIC", uses=[], now=NOW, idx=n8n_idx)
    searches = [c for c in fake.calls if c["method"] == "flickr.photos.search"]
    assert [(c["text"], c["user_id"]) for c in searches] == [(t, o) for t in ("Veqaj", "FNATIC") for o in ph.OWNERS]
    assert all(c["api_key"] == "fk" and c["extras"] == ph.EXTRAS for c in searches)
    assert spend == [{"purpose": "flickr", "usd": 0.0, "n": 8}] and errors == []
    assert pick["slot1"]["flickr_id"] == "35", "portrait first within a tier"
    assert pick["slot2"]["flickr_id"] == "31" and pick["slot2"]["thumb"] == "https://live.staticflickr.com/31_c.jpg"
    assert pick["slot1"]["thumb"] == pick["slot1"]["url"], "no url_c: the thumb is the _k itself, never a derived _c"
    # Two arena frames at the back, so a refused photo is never replaced by the arena frame already on the card.
    assert [c.get("card_type") or c["flickr_id"] for c in pick["candidates"]] == ["group", "stage", "stage"]
    assert pick["candidates"][1]["flickr_id"] != pick["candidates"][2]["flickr_id"]
    assert pick["notes"] == []


def test_pick_photos_rotates_away_from_a_used_photo(monkeypatch, n8n_idx):
    monkeypatch.setattr(ph, "_sleep", lambda s: None)
    monkeypatch.setattr(requests, "get", FakeFlickr({"Veqaj": [mk("31"), mk("32", datetaken="2026-03-02 12:00:00")]}))
    subs = resolve_subjects([{"kind": "person", "name": "Veqaj"}], n8n_idx)
    uses = [{"subject": "veqaj", "photo_key": "31", "shoot": "vctemea:2026-04-09", "lane": "story", "used_at": "2026-09-10T00:00:00Z"}]
    pick, _, _ = ph.pick_photos("fk", subjects=subs, primary="Veqaj", second="", uses=uses, now=NOW, idx=n8n_idx)
    assert pick["slot1"]["flickr_id"] == "32" and pick["slot2"]["flickr_id"] == "31"


def test_a_refused_set_is_asked_once_more_within_the_cap(monkeypatch, n8n_idx):
    slept = []
    monkeypatch.setattr(ph, "_sleep", lambda s: slept.append(s))
    fake = FakeFlickr({"Veqaj": [mk("31")]}, fail_first=4)
    monkeypatch.setattr(requests, "get", fake)
    subs = resolve_subjects([{"kind": "person", "name": "Veqaj"}], n8n_idx)
    pick, spend, errors = ph.pick_photos("fk", subjects=subs, primary="Veqaj", second="", uses=[], now=NOW, idx=n8n_idx,
                                         max_searches=8)
    assert len(fake.calls) == 8 and spend == [{"purpose": "flickr", "usd": 0.0, "n": 8}]
    assert slept.count(1.2) == 4 and slept.count(0.4) == 3, "400 ms apart, the retry 1200 ms apart"
    assert pick["slot1"]["flickr_id"] == "31" and len(errors) == 4
    # the cap is hard: with room for 6, only 2 of the 4 refused calls are asked again
    fake = FakeFlickr({"Veqaj": [mk("31")]}, fail_first=4)
    monkeypatch.setattr(requests, "get", fake)
    pick, spend, _ = ph.pick_photos("fk", subjects=subs, primary="Veqaj", second="", uses=[], now=NOW, idx=n8n_idx,
                                    max_searches=6)
    assert len(fake.calls) == 6 and spend[0]["n"] == 6
    assert "Flickr refused 2 of 4 lookups, so a photo of Veqaj cannot be ruled out" in pick["notes"]


def test_pick_photos_with_nothing_found_is_the_arena(monkeypatch, n8n_idx):
    monkeypatch.setattr(ph, "_sleep", lambda s: None)
    monkeypatch.setattr(requests, "get", FakeFlickr({}))
    subs = resolve_subjects([{"kind": "team", "name": "Sentinels"}], n8n_idx)
    pick, spend, _ = ph.pick_photos("fk", subjects=subs, primary="Sentinels", second="", uses=[], now=NOW, idx=n8n_idx,
                                    item_key="x:7")
    # Nothing anywhere: two different arena frames (news-second-image), never one picture twice.
    assert pick["slot1"]["card_type"] == "stage" and pick["slot2"]["card_type"] == "stage"
    assert pick["slot1"]["flickr_id"] != pick["slot2"]["flickr_id"]
    assert "image 1 is the arena" in pick["notes"][-1]
    assert spend[0]["n"] == 4, "a team-only story is never retried"


def test_pick_photos_never_searches_empty_text(monkeypatch, n8n_idx):
    fake = FakeFlickr({})
    monkeypatch.setattr(requests, "get", fake)
    pick, spend, _ = ph.pick_photos("fk", subjects=[], primary="", second="", uses=[], now=NOW, idx=n8n_idx)
    assert fake.calls == [] and spend == [] and pick["slot1"]["card_type"] == "stage"


def test_flickr_errors_are_scrubbed(monkeypatch, n8n_idx):
    monkeypatch.setattr(ph, "_sleep", lambda s: None)
    monkeypatch.setattr(requests, "get", Recorder(lambda call: requests.ConnectionError("boom api_key=fk-secret")))
    subs = resolve_subjects([{"kind": "person", "name": "Veqaj"}], n8n_idx)
    pick, _, errors = ph.pick_photos("fk-secret", subjects=subs, primary="Veqaj", second="", uses=[], now=NOW, idx=n8n_idx)
    assert errors and all("fk-secret" not in e["error"] for e in errors)
    assert pick["slot1"]["card_type"] == "stage"


def test_search_player_photos(monkeypatch, n8n_idx):
    monkeypatch.setattr(ph, "_sleep", lambda s: None)
    fake = FakeFlickr({"Veqaj": [mk("31"), mk("34", description={"_content": "Veqaj and Boaster of FNATIC"})]})
    monkeypatch.setattr(requests, "get", fake)
    got, spend, errors = ph.search_player_photos("fk", "veqaj", n8n_idx, now=NOW)
    assert [c["flickr_id"] for c in got] == ["31"] and spend[0]["n"] == 4 and errors == []


def test_photo_by_id(monkeypatch):
    sizes = {"stat": "ok", "sizes": {"size": [
        {"label": "Medium 800", "width": 800, "height": 533, "source": "https://live.staticflickr.com/1/5547_ab_c.jpg"},
        {"label": "Large 2048", "width": 2048, "height": 1365, "source": "https://live.staticflickr.com/1/5547_cd_k.jpg"},
        {"label": "Original", "width": 6000, "height": 4000, "source": "https://live.staticflickr.com/1/5547_o.jpg"}]}}
    info = {"stat": "ok", "photo": {"id": "55470001", "owner": {"nsid": EMEA, "username": "VCT EMEA"},
                                    "title": {"_content": "VCT EMEA 2026"},
                                    "description": {"_content": "FNATIC Veqaj during VCT EMEA Stage 2 at the Riot Games Arena"},
                                    "dates": {"taken": "2026-08-07 18:33:03"}}}

    def handler(call):
        return FakeResponse(200, sizes if call["params"]["method"] == "flickr.photos.getSizes" else info)

    monkeypatch.setattr(requests, "get", Recorder(handler))
    p, spend, errors = ph.photo_by_id("fk", "55470001")
    assert p["url"].endswith("_k.jpg") and p["thumb"].endswith("_c.jpg") and (p["w"], p["h"]) == (2048, 1365)
    assert p["owner"] == EMEA and p["shoot"] == "vctemea:2026-08-07" and p["taken_at"] == "2026-08-07T18:33:03.000Z"
    assert p["event"] == "VCT EMEA Stage 2 · 2026-08-07" and spend == [{"purpose": "flickr", "usd": 0.0, "n": 2}]
    assert errors == []
    assert ph.photo_by_id("fk", "not-an-id")[0] is None


# ---- sides (photo-identity.js) ------------------------------------------------------------------------

SIDES_TEAMS = [{"code": "NAVI", "name": "Natus Vincere", "flag": "🇺🇦", "aliases": ["NAVI"]},
               {"code": "TH", "name": "Team Heretics", "flag": "🇪🇸", "aliases": ["Heretics"]}]
SIDES_PEOPLE = [{"handle": "wo0t", "team_code": "TH", "flag": "🇵🇹", "flag_verified": True, "aliases": []},
                {"handle": "ANGE1", "team_code": "NAVI", "flag": "🇺🇦", "flag_verified": True, "aliases": []}]
TH_VS_NAVI_TAGS = "teamheretics th natusvincere navi thvsnavi wo0t".split()
TH_VS_NAVI_CAPTION = "vct emea 2026 stage 2 play-ins day 5"


def test_a_photo_tagged_with_the_opponent_is_never_a_team_photo():
    idx = build_roster_index([{"handle": "hiro", "team_code": "NAVI"}, {"handle": "wo0t", "team_code": "TH"}],
                             [dict(t) for t in SIDES_TEAMS])
    shot2 = lambda pid, tags, desc: {"id": pid, "owner": EMEA, "url_k": f"https://live.staticflickr.com/{pid}_k.jpg",  # noqa: E731
                                     "width_k": "2048", "height_k": "1366", "tags": tags, "description": {"_content": desc},
                                     "title": "VCT EMEA", "datetaken": "2026-08-12 12:00:00"}
    r = resp(shot2("55459816731", "vctemea valorant natusvincere navi teamheretics th thvsnavi wo0t", TH_VS_NAVI_CAPTION),
             shot2("900", "vctemea valorant natusvincere navi", "Natus Vincere onstage at VCT EMEA"),
             shot2("901", "vctemea natusvincere wo0t", "vct emea play-ins"))
    cands, _ = run(r, story(idx, team="Natus Vincere"), idx)
    assert [c["flickr_id"] for c in cands if c["card_type"] == "group"] == ["900"]


def test_identity_sides():
    other = lambda code: ph.other_side_marks(code, SIDES_TEAMS, SIDES_PEOPLE)  # noqa: E731
    assert ph.mentions_another_side(TH_VS_NAVI_TAGS, other("NAVI"), TH_VS_NAVI_CAPTION)
    assert ph.mentions_another_side(TH_VS_NAVI_TAGS, other("TH"), TH_VS_NAVI_CAPTION)
    assert not ph.mentions_another_side("vctemea natusvincere ange1".split(), other("NAVI"), "vct emea 2026 stage 2")
    assert ph.mentions_another_side(["vctemea", "2026"], other("NAVI"), "Natus Vincere celebrate against Team Heretics")
    # tags match as whole tokens, never as substrings
    assert not ph.mentions_another_side("vctemea vctemea2026stage2 hypoc caster".split(), other("TH"), "")
    teams = [{"code": "T1", "name": "T1", "aliases": ["T1"]}, {"code": "BOOM", "name": "BOOM Esports", "aliases": ["BOOM"]}]
    people = [{"handle": "BuZz", "team_code": "T1"}, {"handle": "NcSlasher", "team_code": "BOOM"}]
    ours, theirs = ph.own_side_marks("T1", teams, people), ph.other_side_marks("T1", teams, people)
    warm = 'T1 Yu "BuZz" Byung-chul in the warm-up room before their match against BOOM Esports'
    assert ph.mentions_another_side(["t1", "vct", "vctpacific"], theirs, warm)
    assert ph.own_side_leads(warm, ours, theirs)
    assert not ph.own_side_leads('BOOM Esports Sheldon "NcSlasher" Andersen seen discussing the game with T1', ours, theirs)
    navi_ours = ph.own_side_marks("NAVI", SIDES_TEAMS, SIDES_PEOPLE)
    assert not ph.own_side_leads(TH_VS_NAVI_CAPTION, navi_ours, other("NAVI"))


def test_a_caption_naming_one_person_is_never_the_team_photo(n8n_idx):
    # Round 3 (18 Dec 2026, "100% accurate for the images"): draft 473's team slot could get "NoMan of Xi Lai
    # Gaming" on a Sharks card. One person in Riot's caption is that person's portrait; teammates come later in the
    # chain (people_shots), checked against the roster. Two or more named players, or the team itself, stay.
    mk2 = lambda pid, desc: {  # noqa: E731
        "id": pid, "owner": EMEA, "url_k": f"https://live.staticflickr.com/{pid}_k.jpg", "width_k": "2048",
        "height_k": "1366", "tags": "vctemea", "description": {"_content": desc}, "title": "VCT EMEA",
        "datetaken": "2026-06-19 12:00:00"}
    r = resp(mk2("71", "Veqaj of FNATIC celebrates onstage at VCT EMEA"),
             mk2("72", 'Pontus "Chronicle" Eek of FNATIC celebrates onstage at VCT EMEA'),
             mk2("73", "Someone New of FNATIC celebrates onstage at VCT EMEA"),
             mk2("74", "FNATIC celebrate onstage at VCT EMEA"),
             mk2("75", "Veqaj and ENGH of FNATIC celebrate onstage at VCT EMEA"))
    cands, _ = run(r, story(n8n_idx, team="FNATIC"), n8n_idx)
    assert sorted(c["flickr_id"] for c in cands if c["card_type"] == "group") == ["74", "75"]
    for desc in ("FNATIC bow onstage at VCT EMEA", "Players of FNATIC pose for a photo at VCT EMEA",
                 "Sentinels celebrate at VALORANT Champions", "FNATIC celebrate onstage at VCT EMEA"):
        assert ph.lone_person(desc, n8n_idx) is False, desc
    assert ph.lone_person("FNATIC Veqaj at VCT EMEA Stage 1", n8n_idx) is True
