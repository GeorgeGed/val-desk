"""Photos lane hooks (desk/photopick.py): the names a story lists, the visible desk, the Liquipedia cache,
rotation history kept per draft, and the tick handing all of it to pick_photos."""
from __future__ import annotations

from datetime import timedelta

import news.photos
from desk import board, photojobs
from desk.drafts import get_draft, get_extras
from desk.photopick import PhotoLane, accepted, names_in_text, story_names, visible_frames
from desk.store import CACHE, PHOTO_USES
from desk.tick import run_tick
from desk.util import iso

from .conftest import choice, make_draft

POST_182 = ("🇹🇭 XIPTO ESPORTS QUALIFY FOR VCT PACIFIC KICKOFF 2027!\n\n🞄 Surf\n🞄 endoist\n🞄 canady\n🞄 alerT\n"
            "🞄 doffy\n\nThe Thai squad will compete on home soil in Bangkok from January 11–31 after winning the SEA "
            "Qualifier, while runners-up Sharper Esports will have another shot at qualifying through the LCQ.")
POST_180 = ("All 4 RRQ 🇮🇩 changes:\n\n⬆️ autumn 🇦🇺 (from GE)\n⬆️ xavi8k 🇵🇭 (from GE)\n⬆️ Faded 🇺🇸 (from EG)\n"
            "⬆️ pho 🇺🇸 (from EG)\n\nI’m noticing a pattern here 😭")


def uses_rows(desk):
    return list(desk.store.query(PHOTO_USES))


def test_a_post_that_lists_players_one_per_line_names_them():
    assert names_in_text(POST_182) == ["Surf", "endoist", "canady", "alerT", "doffy"]
    assert names_in_text(POST_180) == ["autumn", "xavi8k", "Faded", "pho"]
    assert names_in_text("Sentinels part ways with zekken\n\nThank you for everything") == []
    assert names_in_text("Welcome\nRoster") == [], "two list-shaped lines that are not names"


def test_story_names_come_from_the_copy_then_the_post_never_the_subjects():
    doc = {"subjects": [{"kind": "person", "name": "pho", "handle": "pho"}, {"kind": "team", "name": "RRQ"}],
           "photoSubject": "pho", "secondSubject": "RRQ"}
    assert story_names(doc, {"event": {}}, {"text": POST_180}) == ["autumn", "xavi8k", "Faded"]
    copy = {"event": {"background_names": ["endoist", "doffy"], "extra_names_with_flags": ["canady 🇹🇭", "doffy 🇹🇭"]}}
    team = {"subjects": [{"kind": "team", "name": "Xipto Esports"}], "photoSubject": "Xipto Esports"}
    assert story_names(team, copy, {"text": POST_182}) == ["endoist", "doffy", "canady", "Surf", "alerT"]


def test_the_visible_desk_is_every_photo_on_the_boards_three_days(desk, clock):
    old = make_draft(desk, photos={"1": {"flickrId": "500", "url": "https://live.staticflickr.com/65535/500_k.jpg"}})
    clock.advance(days=4)
    new = make_draft(desk, photos={"1": {"flickrId": "600", "url": "https://live.staticflickr.com/65535/600_k.jpg"},
                                   "2": {"src": "liquipedia", "url": "https://liquipedia.net/commons/images/a/a1/X.jpg"}})
    uses = [{"photo_key": "700", "used_at": iso(clock.t - timedelta(days=1))},
            {"photo_key": "800", "used_at": iso(clock.t - timedelta(days=5))}]
    seen = visible_frames(desk, clock.t, uses)
    assert {"600", "https://live.staticflickr.com/65535/600_k.jpg", "https://liquipedia.net/commons/images/a/a1/X.jpg",
            "700"} <= seen
    assert "500" not in seen and "800" not in seen and old["id"] != new["id"]


def test_keyword_arguments_only_reach_a_pick_photos_that_takes_them():
    def old(api_key, *, subjects, primary, second, uses, now, idx, max_searches=12, item_key=""):
        return None

    def new(api_key, *, subjects, background=None, avoid=None, **kw):
        return None

    assert accepted(old, {"background": ["a"], "avoid": {"1"}}) == {}
    assert accepted(new, {"background": ["a"], "avoid": {"1"}, "text": "x"}) == {"background": ["a"], "avoid": {"1"},
                                                                                "text": "x"}


def test_liquipedia_answers_are_cached_for_a_fortnight(desk, clock, monkeypatch):
    asked = []

    def lookup(people, team, *, client, cache_get, cache_put, want=2):
        out = []
        for p in people:
            hit = cache_get(p["handle"].lower())
            if hit is None:
                asked.append(p["handle"])
                cache_put(p["handle"].lower(), [{"file": f"{p['handle']}.jpg", "url": "u", "width": 900, "height": 1200}])
        return out

    monkeypatch.setattr("news.lpphotos.lookup_choices", lookup)
    lane = PhotoLane(desk, clock.t)
    lane.lp_lookup([{"handle": "canady"}], None)
    lane.lp_lookup([{"handle": "canady"}], None)
    assert asked == ["canady"] and desk.store.get(CACHE, "lp-canady")["photos"][0]["file"] == "canady.jpg"
    clock.advance(days=15)
    PhotoLane(desk, clock.t).lp_lookup([{"handle": "canady"}], None)
    assert asked == ["canady", "canady"], "a fortnight on, Liquipedia is asked again"


def test_the_tick_hands_pick_photos_the_lane_and_two_drafts_never_share_a_frame(desk, fake, monkeypatch):
    calls = []

    def pick(api_key, *, subjects, primary, second, uses, now, idx, max_searches=12, item_key="", background=None,
             text="", avoid=None, lp_lookup=None):
        calls.append({"avoid": set(avoid or ()), "background": background, "text": text, "lp": callable(lp_lookup)})
        pool = [choice(n, primary) for n in (41, 42, 43, 44)]
        free = [c for c in pool if c["flickr_id"] not in (avoid or ())]
        return {"slot1": free[0], "slot2": free[1], "candidates": free[2:], "notes": [],
                "why": {"1": "Boaster alone in Riot's caption", "2": "another day"}}, [], []

    monkeypatch.setattr(news.photos, "pick_photos", pick)
    fake.x_items = [fake.item(1, "Fnatic sign Boaster\n\n🞄 Boaster\n🞄 Chronicle\n🞄 Alfajer"),
                    fake.item(2, "Boaster extends with Fnatic")]
    fake.verdicts["x:2"] = {"kind": "EXTENSION"}
    run_tick(desk)
    assert len(calls) == 2
    assert calls[0]["background"] == ["Chronicle", "Alfajer"] and calls[0]["lp"]
    assert "Fnatic sign Boaster" in calls[0]["text"]
    assert {"41", "42"} <= calls[1]["avoid"], "the first draft's photos are on the desk"
    rows = uses_rows(desk)
    assert sorted(r["photo_key"] for r in rows) == ["41", "42", "43", "44"]
    assert all(r.get("draft") for r in rows)
    d = board.get(desk, "/board/feed")["drafts"]
    assert len(d) == 2 and get_extras(desk, d[0]["id"])["photoWhy"]["1"] == "Boaster alone in Riot's caption"


def test_a_refused_photo_gives_its_reservation_back_and_the_replacement_is_recorded(desk, fake):
    fake.x_items = [fake.item(1, "Fnatic sign Boaster")]
    run_tick(desk)
    d = board.get(desk, "/board/feed")["drafts"][0]
    assert sorted(r["photo_key"] for r in uses_rows(desk)) == ["1001", "1002"]
    status, out = photojobs.reject(desk, str(d["id"]), "2", "1", "no face")
    assert status == 200 and out["next"]["url"].endswith("1003_k.jpg")
    rows = {r["photo_key"]: r for r in uses_rows(desk)}
    assert sorted(rows) == ["1001", "1003"] and rows["1003"]["draft"] == str(d["id"])
    assert rows["1003"]["lane"] == "story second"


def test_the_next_candidate_is_never_the_other_images_shoot(desk):
    slot1 = choice(10)
    same = {**choice(19), "shoot": slot1["shoot"]}          # Boaster, the same day
    d = make_draft(desk, photos={"1": {"flickrId": "10", "url": slot1["url"], "shoot": slot1["shoot"],
                                       "subject": "Boaster"}})
    photojobs.set_extras(desk, d["id"], {"candidates": [same, choice(21)]})
    got = photojobs.next_candidate(desk, get_draft(desk, d["id"]), "2")
    assert got["flickr_id"] == "21"
    assert [c["flickr_id"] for c in get_extras(desk, d["id"])["candidates"]] == ["19"], "kept for later"


def test_a_picked_riot_photo_counts_for_rotation(desk, fake):
    d = make_draft(desk)
    board.get(desk, "/board/lib/player", {"name": "aspas", "find": "1"})
    board.post(desk, f"/board/draft/{d['id']}/pick/1", {"kind": "player", "name": "aspas", "photo": "2002"})
    rows = uses_rows(desk)
    assert [(r["photo_key"], r["lane"], r["draft"]) for r in rows] == [("2002", "manual", str(d["id"]))]


def _arena(n):
    return {"src": "stock", "card_type": "stage", "flickr_id": f"5534780{n}", "key": f"stage-{n}",
            "url": f"https://live.staticflickr.com/65535/5534780{n}_k.jpg", "subject": "Boaster"}


def _paused_picker(monkeypatch, answers):
    """pick_photos answering from a list: (slot1, slot2, paused), the last answer repeating."""
    calls = []

    def pick(api_key, *, subjects, primary, second, uses, now, idx, max_searches=12, item_key="", **kw):
        s1, s2, paused = answers[min(len(calls), len(answers) - 1)]
        calls.append(now)
        return {"slot1": s1, "slot2": s2, "candidates": [choice(60 + len(calls))], "notes": [], "paused": paused}, [], []

    monkeypatch.setattr(news.photos, "pick_photos", pick)
    monkeypatch.setattr(news.photos, "flickr_paused", lambda: False)
    return calls


def test_a_pick_flickr_paused_is_made_again_and_only_the_arena_moves(desk, fake, clock, monkeypatch):
    arena = [_arena(1), _arena(2)]
    calls = _paused_picker(monkeypatch, [(arena[0], choice(44), True), (choice(51), choice(52), False)])
    fake.x_items = [fake.item(1, "Fnatic sign Boaster")]
    run_tick(desk)
    d = board.get(desk, "/board/feed")["drafts"][0]
    doc = get_draft(desk, d["id"])
    assert doc["photos"]["1"]["src"] == "stock" and doc["photoRetries"] == 1 and doc["photoRetryAt"]
    run_tick(desk)
    assert len(calls) == 1, "not before the six minutes are up"
    clock.advance(minutes=7)
    run_tick(desk)
    doc = get_draft(desk, d["id"])
    assert len(calls) == 2
    assert doc["photos"]["1"]["flickrId"] == "51", "the arena gave way to a Riot photo"
    assert doc["photos"]["2"]["flickrId"] == "44", "the photo already chosen stays"
    assert "photoRetryAt" not in doc
    rows = {r["photo_key"]: r for r in uses_rows(desk)}
    assert rows["51"]["draft"] == str(d["id"]) and rows["51"]["lane"] == "story"
    clock.advance(minutes=7)
    run_tick(desk)
    assert len(calls) == 2, "done: nothing is picked again"


def test_a_pick_flickr_keeps_pausing_is_given_up_after_three_tries(desk, fake, clock, monkeypatch):
    arena = [_arena(1), _arena(2)]
    calls = _paused_picker(monkeypatch, [(arena[0], arena[1], True)])
    fake.x_items = [fake.item(1, "Fnatic sign Boaster")]
    run_tick(desk)
    for _ in range(5):
        clock.advance(minutes=7)
        run_tick(desk)
    assert len(calls) == 4, "the first pick and three more"
    d = board.get(desk, "/board/feed")["drafts"][0]
    assert "photoRetryAt" not in get_draft(desk, d["id"])


def test_nothing_is_picked_again_while_flickr_is_still_paused(desk, fake, clock, monkeypatch):
    arena = [_arena(1), _arena(2)]
    calls = _paused_picker(monkeypatch, [(arena[0], arena[1], True), (choice(51), choice(52), False)])
    fake.x_items = [fake.item(1, "Fnatic sign Boaster")]
    run_tick(desk)
    monkeypatch.setattr(news.photos, "flickr_paused", lambda: True)
    clock.advance(minutes=7)
    run_tick(desk)
    assert len(calls) == 1
    monkeypatch.setattr(news.photos, "flickr_paused", lambda: False)
    run_tick(desk)
    d = get_draft(desk, board.get(desk, "/board/feed")["drafts"][0]["id"])
    assert len(calls) == 2 and d["photos"]["1"]["flickrId"] == "51" and d["photos"]["2"]["flickrId"] == "52"


def test_a_pick_made_again_replaces_what_stood_in_for_flickr_only():
    from desk.photopick import upgrades
    riot, lp = choice(51), {**choice(70), "src": "liquipedia", "flickr_id": "", "card_type": ""}
    stage = {"src": "stock", "cardType": "stage", "flickrId": "55347806562", "url": "https://x/a_k.jpg"}
    assert upgrades(None, riot) and upgrades({"src": "", "url": "", "keys": {"full": ""}}, riot)
    assert upgrades(stage, riot) and upgrades(stage, lp), "the arena gives way to anything real"
    assert upgrades({"src": "liquipedia", "url": "https://liquipedia.net/a.jpg"}, riot)
    assert not upgrades({"src": "liquipedia", "url": "https://liquipedia.net/a.jpg"}, lp)
    assert not upgrades({"src": "flickr", "flickrId": "44", "url": "https://x/44_k.jpg"}, riot), "a Riot photo stays"
    assert not upgrades(stage, {"src": "stock", "card_type": "stage", "flickr_id": "55348491838"})
    lift = {"src": "flickr", "flickrId": "52367433551", "cardType": "group", "url": "https://x/52367433551_k.jpg"}
    assert upgrades(lift, riot), "a trophy lift that stood in (draft 184 under a 429: LOUD 2022 for LEVIATÁN)"


# ── admin re-pick and cards with no subject (coordinator, 14 Dec) ───────────────────────────────────────────
def _arena_slot(n):
    return {"src": "stock", "cardType": "stage", "flickrId": f"5534780{n}", "key": f"stage-{n}",
            "url": f"https://live.staticflickr.com/65535/5534780{n}_k.jpg", "thumb": "", "v": 1,
            "has": {"full": True, "thumb": True}, "keys": {"full": f"stock/{n}.jpg", "thumb": f"stock/{n}t.jpg"}}


def _riot_slot(n):
    c = choice(n)
    return {"src": "flickr", "flickrId": str(n), "url": c["url"], "thumb": c["thumb"], "shoot": c["shoot"],
            "subject": "Boaster", "cardType": "", "v": 1, "has": {"full": True, "thumb": True},
            "keys": {"full": f"photos/{n}.jpg", "thumb": f"photos/{n}t.jpg"}}


def _avoiding_picker(monkeypatch, ids=(51, 52, 53, 54, 55, 56)):
    calls = []

    def pick(api_key, *, subjects, primary, second, uses, now, idx, max_searches=12, item_key="", background=None,
             text="", avoid=None, lp_lookup=None):
        calls.append({"subjects": subjects, "primary": primary, "second": second, "avoid": set(avoid or ())})
        free = [choice(n, primary or "Boaster") for n in ids if str(n) not in (avoid or ())]
        return {"slot1": free[0], "slot2": free[1], "candidates": free[2:], "notes": [], "why": {}}, [], []

    monkeypatch.setattr(news.photos, "pick_photos", pick)
    return calls


def test_the_repick_route_queues_drafts_and_the_tick_replaces_only_stand_ins(desk, fake, monkeypatch):
    calls = _avoiding_picker(monkeypatch)
    arena = make_draft(desk, photos={"1": _arena_slot(1), "2": _arena_slot(2)})
    upload = make_draft(desk, photos={"1": {**_riot_slot(9), "src": "user", "flickrId": ""}, "2": _arena_slot(3)})
    riot = make_draft(desk, photos={"1": _riot_slot(44)})
    out = board.post(desk, "/board/repick", {"drafts": [arena["id"], upload["id"], riot["id"], 999]})
    assert out == {"ok": True, "queued": 3, "drafts": sorted([arena["id"], upload["id"], riot["id"]]),
                   "missing": [999], "force": False}
    run_tick(desk)
    assert len(calls) == 3
    a, u, r = (get_draft(desk, d["id"]) for d in (arena, upload, riot))
    assert (a["photos"]["1"]["flickrId"], a["photos"]["2"]["flickrId"]) == ("51", "52"), "the arena gave way"
    assert u["photos"]["1"]["src"] == "user", "George's upload stays"
    assert u["photos"]["2"]["flickrId"] == "53", "never a frame another draft just got"
    assert r["photos"]["1"]["flickrId"] == "44", "a Riot photo stays without force"
    assert r["photos"]["2"]["flickrId"] == "55"
    rows = {(r_["photo_key"], r_["draft"]) for r_ in uses_rows(desk)}
    assert ("51", str(arena["id"])) in rows and ("55", str(riot["id"])) in rows


def test_a_forced_repick_replaces_an_old_riot_photo_but_never_a_quote_card(desk, fake, monkeypatch):
    _avoiding_picker(monkeypatch)
    old = make_draft(desk, photos={"1": _riot_slot(44), "2": _riot_slot(45)})
    quote = make_draft(desk, lane="quotes", photos={"1": {**_riot_slot(46), "src": "quote"},
                                                     "2": {**_riot_slot(47), "src": "quote"}})
    board.post(desk, "/board/repick", {"drafts": [old["id"], quote["id"]], "force": True})
    run_tick(desk)
    o, q = get_draft(desk, old["id"]), get_draft(desk, quote["id"])
    assert (o["photos"]["1"]["flickrId"], o["photos"]["2"]["flickrId"]) == ("51", "52")
    assert (q["photos"]["1"]["src"], q["photos"]["2"]["src"]) == ("quote", "quote")


def test_repick_by_days_skips_posted_duplicates_and_quotes(desk, fake):
    keep = make_draft(desk)
    make_draft(desk, column="posted")
    make_draft(desk, column="duplicate")
    make_draft(desk, lane="quotes")
    out = board.post(desk, "/board/repick", {"days": 3})
    assert out["drafts"] == [keep["id"]]
    assert "error" in board.post(desk, "/board/repick", {})


def test_a_bracket_with_no_team_is_picked_as_its_regions_best_known_teams(desk, fake, monkeypatch):
    calls = _avoiding_picker(monkeypatch)
    text = "Here is your #VCTAmericas Kickoff São Paulo bracket! https://t.co/mUXWaWpZL2"
    lead = make_draft(desk, lane="lead", column="skipped", title=text, caption=text, subjects=[], photoSubject="")
    board.post(desk, "/board/repick", {"drafts": [lead["id"]]})
    run_tick(desk)
    assert [s["name"] for s in calls[0]["subjects"]] == ["LOUD", "LEVIATÁN"]
    assert (calls[0]["primary"], calls[0]["second"]) == ("LOUD", "LEVIATÁN")
    notes = get_extras(desk, lead["id"])["photoNotes"]
    assert notes[0] == "the card names no team: the best-known Americas teams this season (LOUD, LEVIATÁN)"


def test_news_lane_photo_people_are_the_background_first():
    doc = {"subjects": [{"kind": "team", "name": "Xipto Esports"}], "photoSubject": "Xipto Esports",
           "photoPeople": ["Surf", "endoist", "canady", "alerT", "doffy", "Kaiz"]}
    assert story_names(doc, {"event": {"background_names": ["Surf", "Sushiboys"]}}, {"text": ""}) == \
        ["Surf", "endoist", "canady", "alerT", "doffy", "Kaiz"]
