"""Two photos on every news, results, stats and clip card (George, 14 Dec 2026: "make sure we're always posting
with 2 images"). Drafts 181 and 182 (Xipto Esports) shipped "No image 2 for this draft": when nothing of a
card's own passes, its images are event frames from the league it is tied to, then recent VCT events, two
shoots while another is left, and a card nothing can fill is logged in health."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from desk import board, photojobs
from desk import clips as desk_clips
from desk import results as results_lane
from desk.drafts import get_draft, set_extras
from desk.photopick import upgrades
from desk.store import ERRORS
from desk.tick import Tick
import news.roster
from news import photos as news_photos
from news.roster import build_roster_index as real_roster_index

from .conftest import make_draft

REAL_EVENTS = [dict(p) for p in news_photos.EVENT_PHOTOS]
XIPTO = [{"kind": "team", "name": "Xipto Esports", "flag": "🇹🇭"}]
PACIFIC = "vctpacific:2026-09-06"


@pytest.fixture(autouse=True)
def no_logo_pack(monkeypatch):
    """These cases are about event frames: the teams here have no logo card. Round 3's logo-first fills are in
    tests/core/test_photo_logos.py."""
    from desk import logos
    monkeypatch.setattr(logos, "manifest", lambda: {})


@pytest.fixture
def events(monkeypatch):
    """The real event frames and roster index (the core fixtures start without them)."""
    monkeypatch.setattr(news_photos, "EVENT_PHOTOS", [dict(p) for p in REAL_EVENTS])
    monkeypatch.setattr(news.roster, "build_roster_index", real_roster_index)


def tick(desk) -> Tick:
    t = Tick(desk, desk.now())
    t.idx, _ = desk.roster_index()
    return t


def slots(desk, draft_id) -> tuple[dict, dict]:
    photos = get_draft(desk, draft_id)["photos"]
    return photos.get("1") or {}, photos.get("2") or {}


# ── the frames ───────────────────────────────────────────────────────────────
def test_event_rows_put_the_league_first_then_recent_vct_events():
    rows = news_photos.event_rows("pacific", "x:181")
    assert {r["shoot"] for r in rows[:4]} == {PACIFIC}
    assert rows[4]["shoot"] == "valorantesports:2026-10-16"         # Champions Shanghai playoffs, newest
    keys = [r["key"] for r in rows]
    assert len(keys) == len(set(keys)) == len(REAL_EVENTS) + len(news_photos.STAGE_PHOTOS)
    assert all(r["card_type"] == "stage" and r["src"] == "stock" for r in rows)
    assert all(r["url"].startswith("https://live.staticflickr.com/") for r in rows)


def test_two_stories_start_on_different_frames_of_the_same_shoot():
    a = news_photos.event_rows("pacific", "x:181")[0]["key"]
    b = [news_photos.event_rows("pacific", f"x:{n}")[0]["key"] for n in range(182, 192)]
    assert any(k != a for k in b)


def test_the_league_comes_from_the_team_never_a_players_nationality():
    assert news_photos.fallback_region(XIPTO) == "pacific"
    assert news_photos.fallback_region([{"kind": "person", "name": "Nobody", "flag": "🇹🇭"}]) == ""


@pytest.mark.parametrize("text,region", [
    ("Xipto Esports qualify for VCT Pacific Kickoff", "pacific"),
    ("VCT EMEA Kickoff opening matches set", "emea"),
    ("Here is your #VCTAmericas Kickoff São Paulo bracket", ""),          # a hashtag is not the word
    ("VCT Americas Kickoff opening bracket set", "americas"),
    ("The 2027 VCT Kickoff brackets for Americas, EMEA and Pacific", ""),  # several leagues: none of them
    ("FNATIC take Abyss 13-11 against G2 Esports", ""),
])
def test_the_league_a_story_names(text, region):
    assert news_photos.region_in_text(text) == region


def test_a_team_with_no_flag_takes_the_league_its_story_names(desk, events):
    d = make_draft(desk, title="Xipto Esports back in VCT Pacific", photoSubject="XIPTO ESPORTS",
                   subjects=[{"kind": "team", "name": "Xipto Esports"}])
    photojobs.fill_gaps(desk, desk.now())
    assert slots(desk, d["id"])[0]["shoot"] == PACIFIC


def test_every_event_frame_is_a_stock_photo_the_desk_can_cache():
    keys = {p["key"] for p in photojobs.stage_photos()}
    assert {p["key"] for p in REAL_EVENTS} <= keys
    assert all(photojobs.stage_photo(p["key"]) for p in REAL_EVENTS)


# ── drafts 181 and 182: nothing on Flickr ────────────────────────────────────
def test_xipto_gets_two_event_frames_from_two_shoots(desk, fake, events):
    fake.no_photos = True
    d = make_draft(desk, title="Xipto Esports back in VCT Pacific", photoSubject="Xipto Esports", subjects=XIPTO,
                   itemKey="x:181")
    tick(desk)._photos_for(get_draft(desk, d["id"]), {}, None)
    s1, s2 = slots(desk, d["id"])
    assert s1["src"] == s2["src"] == "stock"
    assert s1["shoot"] == PACIFIC                                  # their league's arena first
    assert s2["shoot"] != s1["shoot"] and s2["flickrId"] != s1["flickrId"]
    assert get_draft(desk, d["id"])["imgMsg"] == ""
    jobs = {(j["id"], j["slot"]): j for j in photojobs.pending(desk)}
    assert jobs[(str(d["id"]), "1")]["stage"] is True               # cropped as stage frames (centre crop)


def test_a_pick_with_only_image_1_gets_an_event_frame_for_image_2(desk, fake, events, monkeypatch):
    orig = fake.pick_photos

    def one(api_key, *, subjects, primary, second, uses, now, idx, max_searches=12, item_key=""):
        pick, spend, errors = orig(api_key, subjects=subjects, primary=primary, second=second, uses=uses, now=now,
                                   idx=idx, max_searches=max_searches, item_key=item_key)
        return {**pick, "slot2": None, "candidates": []}, spend, errors

    monkeypatch.setattr(news_photos, "pick_photos", one)
    d = make_draft(desk, subjects=XIPTO + [{"kind": "person", "name": "Boaster", "handle": "Boaster"}])
    tick(desk)._photos_for(get_draft(desk, d["id"]), {}, None)
    s1, s2 = slots(desk, d["id"])
    assert s1["src"] == "flickr" and s2["src"] == "stock" and s2["shoot"] == PACIFIC


def test_new_photo_with_nothing_left_shows_an_event_frame(desk, fake, events):
    fake.no_photos = True
    d = make_draft(desk, subjects=XIPTO, photoSubject="Xipto Esports")
    tick(desk).do_newphoto({"draftId": d["id"], "slot": "2"})
    s2 = slots(desk, d["id"])[1]
    assert s2["src"] == "stock" and get_draft(desk, d["id"])["imgMsg"] == ""


def test_new_photo_on_a_performer_card_never_falls_back_to_the_arena(desk, fake, events):
    fake.no_photos = True
    d = make_draft(desk, lane="stats", category="stats", subjects=XIPTO, slotSubjects={"1": "Boaster", "2": "Boaster"},
                   cards={"1": {"kind": "compact"}, "2": {"kind": "compact"}})
    tick(desk).do_newphoto({"draftId": d["id"], "slot": "2"})
    assert not slots(desk, d["id"])[1].get("url")
    assert get_draft(desk, d["id"])["imgMsg"] == "No unused photos of Boaster left."


def test_a_clip_with_no_one_to_look_for_gets_an_event_frame(desk, events):
    d = make_draft(desk, lane="clips", category="clip", photoSubject="", secondSubject="", subjects=XIPTO)
    t = SimpleNamespace(desk=desk, idx={}, now=desk.now())
    desk_clips._second_photo(t, get_draft(desk, d["id"]))
    s2 = slots(desk, d["id"])[1]
    assert s2["src"] == "stock" and s2["shoot"] == PACIFIC


def test_results_image_2_is_the_leagues_arena_from_another_shoot(events):
    first = results_lane.other_stage("", "r:1", XIPTO, {})
    assert first["shoot"] == PACIFIC and first["card_type"] == "stage"
    second = results_lane.other_stage(first["flickr_id"], "r:1", XIPTO, {}, not_shoot=PACIFIC)
    assert second["shoot"] != PACIFIC


def test_every_candidate_refused_ends_on_an_event_frame_and_the_message_names_the_rails(desk, fake, events):
    d = make_draft(desk, subjects=XIPTO, photoSubject="Xipto Esports")
    photojobs.assign(desk, d["id"], "1", {"src": "flickr", "url": "https://live.staticflickr.com/65535/1_k.jpg",
                                          "flickr_id": "1", "subject": "Xipto Esports"})
    set_extras(desk, d["id"], {"candidates": []})
    v = str(get_draft(desk, d["id"])["photos"]["1"]["v"])
    photojobs.reject(desk, str(d["id"]), "1", v, "no face in focus")
    s1 = slots(desk, d["id"])[0]
    assert s1["src"] == "stock" and s1["shoot"] == PACIFIC


# ── the sweep: every card on the board, every tick ───────────────────────────
def test_the_sweep_fills_news_results_and_chart_slots_and_leaves_the_rest(desk, events):
    news = make_draft(desk, subjects=XIPTO)
    posted = make_draft(desk, subjects=XIPTO, column="posted")
    waiting = make_draft(desk, subjects=XIPTO, pending={"newphoto": ["1", "2"]})
    clip = make_draft(desk, lane="clips", category="clip", subjects=XIPTO)
    performer = make_draft(desk, lane="stats", category="stats", subjects=XIPTO,
                           cards={"1": {"kind": "compact"}, "2": {"kind": "compact"}})
    chart = make_draft(desk, lane="stats", category="stat", subjects=XIPTO, cards={"1": {"kind": "chart"}, "2": None})
    quote = make_draft(desk, lane="quote", category="quote", subjects=XIPTO)
    filled, missed = photojobs.fill_gaps(desk, desk.now())
    assert missed == []
    s1, s2 = slots(desk, news["id"])
    assert s1["shoot"] == PACIFIC and s2["shoot"] != PACIFIC
    assert slots(desk, posted["id"]) == ({}, {})
    assert slots(desk, waiting["id"]) == ({}, {})
    assert slots(desk, clip["id"])[0] == {} and slots(desk, clip["id"])[1]["src"] == "stock"
    assert slots(desk, performer["id"]) == ({}, {})
    assert all(s.get("src") == "stock" for s in slots(desk, chart["id"]))
    assert slots(desk, quote["id"]) == ({}, {})
    assert filled == 2 + 1 + 2


def test_the_sweep_never_repeats_a_frame_on_one_card(desk, events):
    d = make_draft(desk, subjects=XIPTO)
    photojobs.fill_gaps(desk, desk.now())
    s1, s2 = slots(desk, d["id"])
    assert s1["key"] != s2["key"]
    photojobs.fill_gaps(desk, desk.now())
    assert slots(desk, d["id"]) == (s1, s2)                         # a full card is left alone


def test_a_refused_event_frame_is_never_offered_again(desk, events):
    first = news_photos.event_rows("pacific", "x:1")[0]
    photojobs.reject(desk, "stock", first["key"], "1", "too small")
    d = make_draft(desk, subjects=XIPTO, itemKey="x:1")
    photojobs.fill_gaps(desk, desk.now())
    assert first["key"] not in {s.get("key") for s in slots(desk, d["id"])}


def test_the_photofetch_step_runs_the_sweep_even_with_the_relay_off(desk, events, monkeypatch):
    monkeypatch.delenv("RELAY_URL", raising=False)
    d = make_draft(desk, subjects=XIPTO)
    from desk import photofetch
    note = photofetch.run(SimpleNamespace(desk=desk, now=desk.now(), idx={}, time_left=lambda: 200))
    assert "2 empty slots given a logo or an event photo" in note
    assert all(s.get("src") == "stock" for s in slots(desk, d["id"]))
    assert not [r for r in desk.store.query(ERRORS, []) if r.get("source") == "photos"]


# ── a re-pick: an event frame only ever fills an empty slot ──────────────────
def test_upgrades_lets_an_event_frame_fill_an_empty_slot_only():
    stage = {"card_type": "stage", "src": "stock", "url": "u", "key": "event-1"}
    riot = {"card_type": "", "src": "flickr", "url": "r", "flickr_id": "9"}
    assert upgrades(None, stage) is True
    assert upgrades({"src": "", "url": "", "keys": {}}, stage) is True
    assert upgrades({"src": "stock", "url": "u2", "cardType": "stage"}, stage) is False
    assert upgrades({"src": "stock", "url": "u2", "cardType": "stage"}, riot) is True      # a Riot photo replaces it
    assert upgrades({"src": "flickr", "url": "r2", "flickrId": "8"}, stage) is False
    assert upgrades({"src": "flickr", "url": "r2", "flickrId": "8"}, None) is False


def test_the_board_view_of_an_event_frame_waiting_for_its_bytes_says_nothing(desk, events):
    d = make_draft(desk, subjects=XIPTO)
    photojobs.fill_gaps(desk, desk.now())
    view = board.get(desk, f"/board/draft/{d['id']}")["draft"]
    assert view["imgMsg"] == ""                                  # ROUND3 contract 2: never "Photo on its way"
    assert view["photoInfo"]["1"]["kind"] == "event" and view["photoInfo"]["1"]["check"] == "event"
    assert view["photoInfo"]["1"]["credit"].startswith("Riot Flickr · ")
