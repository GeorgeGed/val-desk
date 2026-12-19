"""What stands in before an arena or event frame (George, 19 Dec 2026: "yes switch it to logo - the arena shots suck
we need alternatives").

In the 72 hours to 19 Dec 2026 14:14 UTC, 90 slots on 65 of 180 cards were an arena or event frame. The order now
(desk/alternatives.py): (a) the official post's own image, (b) the person's own banked photos, (c) a team's logo
card, (d) team photos (news.photos), (e) the event's own art from its Liquipedia page, and only then the arena.
(a) counts only a photograph of people (two faces or more) and never on a results or stats card; (e) is behind
news.photos.EVENT_ART_FRAMES, off (George, 20 Sep 2026: "never a plain graphic").

The posts are the cards' own, as the X sweep stored them on 16-19 Dec 2026: #533 @valesportsbr's São Paulo Kickoff
bracket, #423 @JDGaming's League of Legends roster post, #460 @valesportsbr's "VITÓRIA" for YFP, #466 @VCTatualizado's
(an aggregator's) graphic of Elevate's exit, #489 @LiquidValorant's video. Banked photos and roster rows are made up
unless marked."""
from __future__ import annotations

import io
import json
from datetime import datetime, timezone

import pytest
from PIL import Image

from desk import alternatives, bank, clips, facecrop, logos, photoinfo, photojobs, photooptions, photopick, results
from desk.drafts import get_draft, get_extras, set_extras
from news import photos as ph
from tests.core.conftest import make_draft

NOW = datetime(2026, 12, 19, 14, 14, tzinfo=timezone.utc)
MEDIA = "https://pbs.twimg.com/media/HZ2_8dgWsAAt_f9.jpg?name=large"
ARENA = {"src": "stock", "key": "stage-1", "card_type": "stage", "flickr_id": "900", "label": "Champions stage",
         "url": "https://live.staticflickr.com/65535/900_k.jpg"}
ARENA2 = {"src": "stock", "key": "stage-2", "card_type": "stage", "flickr_id": "901", "label": "Masters London",
          "url": "https://live.staticflickr.com/65535/901_k.jpg"}


def png(w: int, h: int, color=(200, 30, 60)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


def item(author: str, *, media=(MEDIA,), text="O chaveamento do #VCTAmericas São Paulo Kickoff", quoted=None,
         key="x:2134000000000000533", retweet=False) -> dict:
    return {"key": key, "lane": "x", "author": author, "url": f"https://x.com/{author}/status/{key[2:]}",
            "text": text, "media": list(media), "quoted": quoted, "is_retweet": retweet}


@pytest.fixture
def art_on(monkeypatch):
    monkeypatch.setattr(ph, "EVENT_ART_FRAMES", True)


@pytest.fixture
def faces(monkeypatch):
    """The photographed faces YuNet would count in a post image (OpenCV is not here): a team photo unless set."""
    seen = {"n": 5, "looked": 0}

    def count(data):
        seen["looked"] += 1
        return seen["n"]
    monkeypatch.setattr(alternatives, "post_faces", count)
    return seen


@pytest.fixture
def fetched(monkeypatch):
    got: list[str] = []

    def fetch(url):
        got.append(url)
        return png(2048, 1152)          # #533's bracket is 2048x1152
    monkeypatch.setattr(alternatives, "fetch_image", fetch)
    return got


# ── (a) whose post image may stand in ─────────────────────────────────────────
def test_an_official_accounts_own_post_image_counts():
    assert alternatives.post_media(item("valesportsbr")) == ("valesportsbr", [MEDIA])


def test_an_aggregators_or_news_accounts_image_never_does():
    # #466: @VCTatualizado's graphic of Elevate's exit carries its own brand (sources.json: trusted_report).
    assert alternatives.post_media(item("VCTatualizado")) == ("", [])
    assert alternatives.post_media(item("Sheep_VALORANT")) == ("", [])


def test_a_multi_game_orgs_post_counts_only_when_it_names_valorant():
    # #423: JDG's League of Legends roster post (sources.json: JDGaming, official, filter valorant).
    lol = item("JDGaming", text="【JDG LoL Roster Update】 Xiaoxu re-signed", key="x:2133700000000000423")
    assert alternatives.post_media(lol) == ("", [])
    val = dict(lol, text="【JDG VALORANT Roster Update】")
    assert alternatives.post_media(val)[0] == "JDGaming"


def test_a_retweet_a_videos_frame_or_a_quoted_unofficial_post_never_counts():
    assert alternatives.post_media(item("valesportsbr", retweet=True)) == ("", [])
    # #489: @LiquidValorant's post was a video; its frame is not an image of the post's own.
    thumb = "https://pbs.twimg.com/amplify_video_thumb/2133/img/QgJ5KZUMHSFgRmTi.jpg"
    assert alternatives.post_media(item("LiquidValorant", media=[thumb])) == ("LiquidValorant", [])
    # tweet_media merges a quoted post's media into the post's own: an aggregator's quoted post rules it out.
    quoting = item("valesportsbr", quoted={"author": "VCTatualizado", "url": "", "text": "", "at": None})
    assert alternatives.post_media(quoting) == ("", [])
    assert alternatives.post_media(item("valesportsbr", quoted={"author": "vctpacific"}))[0] == "valesportsbr"


def test_a_post_image_is_fitted_whole_into_the_slot():
    full, thumb = alternatives.fit_card(png(2048, 1152, (250, 120, 0)))
    big, small = Image.open(io.BytesIO(full)), Image.open(io.BytesIO(thumb))
    assert big.size == (1000, 1400) and small.size == (360, 504)
    # 2048x1152 fitted to 1000 wide is 562 tall, in the middle; above and below is a darker blur of it.
    mid, top = big.getpixel((500, 700)), big.getpixel((500, 100))
    assert mid[0] > 230 and top[0] < 150
    with pytest.raises(ValueError):
        alternatives.fit_card(png(320, 240))


# ── the order on a pick ───────────────────────────────────────────────────────
def lane_pick(desk, monkeypatch, doc, pick, it, copy=None):
    monkeypatch.setattr(ph, "pick_photos", lambda *a, **k: (json.loads(json.dumps(pick)), [], []))
    lane = photopick.PhotoLane(desk, NOW, [])
    got, _, _ = lane.pick("key", doc, copy, it, uses=[], idx=None)
    return got


def test_a_no_subject_cards_official_team_photo_leads_and_the_plans_pick_goes_second(desk, monkeypatch, fetched,
                                                                                      faces):
    # A card with no subject of its own (#533's shape: the plan chose LOUD, coach Bati's trophy lift was image 1
    # and the Masters London arena image 2) whose official post is a photograph of the team.
    doc = make_draft(desk, title="VCT Americas São Paulo Kickoff bracket revealed", photoSubject="", subjects=[])
    monkeypatch.setattr(photopick.eventteams, "plan", lambda *a, **k: {
        "subjects": [{"kind": "team", "name": "LOUD", "team_code": "LOUD"}], "primary": "LOUD", "second": "",
        "note": "no subject of its own: LOUD from the bracket"})
    bati = {"src": "flickr", "flickr_id": "55100000001", "subject": "Bati", "card_type": "solo", "title": "Bati"}
    got = lane_pick(desk, monkeypatch, doc, {"slot1": bati, "slot2": ARENA2, "candidates": []},
                    item("valesportsbr"))
    assert got["slot1"]["src"] == "post" and got["slot1"]["key"] == "post:2134000000000000533-0"
    assert got["slot2"]["flickr_id"] == "55100000001"
    assert got["candidates"][0]["key"] == "stage-2"                  # the arena stays for New photo
    assert desk.images.get(got["slot1"]["gcs_key"]) and fetched == [MEDIA]


def test_533s_bracket_has_no_face_so_it_never_stands_in_and_is_fetched_once(desk, monkeypatch, fetched, faces):
    # #533's own post was @valesportsbr's São Paulo Kickoff bracket: a graphic with no face in it.
    faces["n"] = 0
    doc = make_draft(desk, title="VCT Americas São Paulo Kickoff bracket revealed", photoSubject="", subjects=[])
    monkeypatch.setattr(photopick.eventteams, "plan", lambda *a, **k: {
        "subjects": [{"kind": "team", "name": "LOUD", "team_code": "LOUD"}], "primary": "LOUD", "second": "",
        "note": "no subject of its own: LOUD from the bracket"})
    bati = {"src": "flickr", "flickr_id": "55100000001", "subject": "Bati", "card_type": "solo", "title": "Bati"}
    for _ in range(2):
        got = lane_pick(desk, monkeypatch, doc, {"slot1": bati, "slot2": ARENA2, "candidates": []},
                        item("valesportsbr"))
        assert got["slot1"]["flickr_id"] == "55100000001" and got["slot2"]["key"] == "stage-2"
    assert fetched == [MEDIA] and faces["looked"] == 1                # refused once, remembered
    assert not desk.images.exists(alternatives.post_keys("2134000000000000533", 0)["full"])


@pytest.mark.parametrize("n, shown", [(None, False), (0, False), (1, False), (2, True), (7, True)])
def test_a_post_image_needs_two_photographed_faces(desk, monkeypatch, fetched, faces, n, shown):
    # One face cannot be told from a drawn agent: YuNet read #422's Chamber ("TODAY'S MATCHES", @vctpacific) at
    # 0.92. Two or more are a photo of people (#421 9z "CAMPEONES": 7, #460 YFP "VITÓRIA": 5).
    faces["n"] = n
    got = alternatives.post_choice(desk, item("valesportsbr"), 0)
    assert (got is not None) == shown
    again = alternatives.post_choice(desk, item("valesportsbr"), 0)
    assert (again is not None) == shown
    assert len(fetched) == (2 if n is None else 1)                   # nothing looked: tried again, never remembered


def test_post_faces_counts_only_faces_wide_enough_and_skin_toned(monkeypatch):
    # A 2000x1000 post fitted into the 1000x1400 card is halved: an 80 px face is 40 px on the card.
    im = Image.new("RGB", (2000, 1000), (40, 40, 60))
    for x, color in ((100, (224, 172, 140)), (500, (150, 150, 150)), (900, (120, 80, 60)), (1300, (224, 172, 140))):
        im.paste(color, (x, 300, x + 200, 500))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    seen = [facecrop.Face(x=100, y=300, w=200, h=200, score=0.92, eyes_y=360),     # skin
            facecrop.Face(x=500, y=300, w=200, h=200, score=0.92, eyes_y=360),     # grey: a drawn agent in grey
            facecrop.Face(x=900, y=300, w=200, h=200, score=0.91, eyes_y=360),     # darker skin
            facecrop.Face(x=1300, y=300, w=70, h=70, score=0.93, eyes_y=320)]      # 35 px on the card
    monkeypatch.setattr(facecrop, "detect", lambda image: seen)
    assert alternatives.post_faces(buf.getvalue()) == 2
    monkeypatch.setattr(facecrop, "detect", lambda image: None)
    assert alternatives.post_faces(buf.getvalue()) is None           # no detector: refused, never shown blind
    assert alternatives.post_faces(b"not an image") is None


def test_no_post_image_on_a_results_or_stats_card(desk, clock, monkeypatch, fetched, faces):
    # Those cards take their score from vlr.gg; #465's "VITÓRIA" graphic showed 1-2 for a 2-0.
    clock.t = NOW
    for lane in ("results", "stats"):
        doc = make_draft(desk, lane=lane, title="YFP take the series 2-1 against LEONES", photoSubject="YFP",
                         subjects=[{"kind": "team", "name": "YFP", "team_code": "YFP"}])
        set_extras(desk, doc["id"], {"item": item("valesportsbr")})
        doc = get_draft(desk, doc["id"])
        got = alternatives.before_logos(desk, doc, {"slot1": dict(ARENA), "slot2": dict(ARENA2)},
                                        {"primary": "team:YFP"}, item("valesportsbr"))
        assert (got["slot1"]["key"], got["slot2"]["key"]) == ("stage-1", "stage-2")
        assert alternatives.for_empty_slot(desk, doc, "2", phase="before") is None
        assert not [o for o in photooptions.alternative_options(desk, doc, None) if o["key"].startswith("post:")]
        assert photooptions._find_choice(desk, doc, "post:2134000000000000533-0") is None
    assert fetched == []


@pytest.mark.parametrize("field, words", [
    ("headline", "LEONES beat ELEVATE 2-0 and advance to the LCQ final."),     # #465, beside "YFP 1-2 LEO"
    ("title", "YFP win their series 2-1 and reach the final"),                 # #460
    ("caption", "NEW 🚨: LEONES reach the LCQ final\n\nSummit: LEO 13-10\nLotus: LEO 13-8"),
])
def test_no_post_image_on_a_card_that_states_a_score(desk, clock, fetched, faces, field, words):
    # Coordinator, 19 Dec 2026: "a wrong scoreline isn't" acceptable; losing #421's and #460's photos is.
    clock.t = NOW
    fields = {"title": "LEONES reach the LCQ final", "photoSubject": "LEONES", "caption": "NEW 🚨: LEONES reach the LCQ final",
              "subjects": [{"kind": "team", "name": "LEONES"}]}
    fields[field] = words
    doc = make_draft(desk, **fields)
    set_extras(desk, doc["id"], {"item": item("valesportsbr")})
    doc = get_draft(desk, doc["id"])
    assert not alternatives.posts_allowed(doc)
    got = alternatives.before_logos(desk, doc, {"slot1": dict(ARENA), "slot2": dict(ARENA2)},
                                    {"primary": "team:LEONES"}, item("valesportsbr"))
    assert (got["slot1"]["key"], got["slot2"]["key"]) == ("stage-1", "stage-2")
    assert alternatives.for_empty_slot(desk, doc, "2", phase="before") is None
    assert not [o for o in photooptions.alternative_options(desk, doc, None) if o["key"].startswith("post:")]
    assert photooptions._find_choice(desk, doc, "post:2134000000000000533-0") is None
    assert fetched == []


@pytest.mark.parametrize("words, score", [
    ("Kickoff runs 14-16 January", False), ("Kickoff runs Jan 14-16", False), ("the 2026-27 season", False),
    ("a $1-2M buyout", False), ("rating 1.25-1.10", False), ("VCT shares record $96M with teams in 2026", False),
    ("Gentle Mates beat BBL 2-0, face Liquid next", True), ("take Lotus 13-6.", True), ("won 2–1", True),
])
def test_what_counts_as_a_score(words, score):
    assert alternatives.states_score(words) is score


@pytest.mark.parametrize("art", [True, False])
def test_an_aggregators_post_keeps_its_image_off_and_the_event_art_or_the_arena_stands_in(desk, monkeypatch, fetched,
                                                                                        art):
    # #466 "Elevate eliminated from the LCQ" from @VCTatualizado: no logo card for Elevate in this test's pack.
    monkeypatch.setattr(ph, "EVENT_ART_FRAMES", art)
    monkeypatch.setattr(logos, "manifest", lambda: {})
    doc = make_draft(desk, title="Elevate eliminated from the VCT Americas LCQ", photoSubject="Elevate",
                     subjects=[{"kind": "team", "name": "Elevate", "team_code": "ELV"}])
    got = lane_pick(desk, monkeypatch, doc, {"slot1": ARENA, "slot2": ARENA2, "candidates": []},
                    item("VCTatualizado", text="Elevate está eliminada do LCQ"))
    if art:
        assert got["slot1"]["src"] == "art" and got["slot1"]["key"] == "art:VCT27-AMER-LCQ"
    else:
        assert got["slot1"]["key"] == "stage-1"                      # the switch off: the arena stays
    assert got["slot2"]["card_type"] == "stage"                      # one art per card: the arena is last
    assert fetched == []


def test_the_post_image_comes_before_the_teams_logo_and_the_art(desk, monkeypatch, fetched, faces):
    # #460: YFP beat LEONES in the LCQ, @valesportsbr's "VITÓRIA": YFP's photo is image 1, image 2 was an arena.
    doc = make_draft(desk, title="YFP reach the Americas Kickoff LCQ final", photoSubject="YFP",
                     subjects=[{"kind": "team", "name": "YFP", "team_code": "YFP"}])
    yfp = {"src": "flickr", "flickr_id": "55200000001", "subject": "team:YFP", "card_type": "group"}
    got = lane_pick(desk, monkeypatch, doc, {"slot1": yfp, "slot2": ARENA, "candidates": []},
                    item("valesportsbr", key="x:2133900000000000460", text="VITÓRIA! YFP 2-1 LEO #VCTAmericas LCQ"))
    assert got["slot2"]["src"] == "post"


@pytest.mark.parametrize("art", [True, False])
def test_with_no_post_image_the_logo_then_the_art_or_the_arena_fill_the_frames(desk, monkeypatch, fetched, art):
    monkeypatch.setattr(ph, "EVENT_ART_FRAMES", art)
    if not logos.code_of("YFP"):
        pytest.skip("YFP has no card in the pack")
    doc = make_draft(desk, title="YFP win the VCT Americas Kickoff LCQ", photoSubject="YFP",
                     subjects=[{"kind": "team", "name": "YFP", "team_code": "YFP"}])
    got = lane_pick(desk, monkeypatch, doc, {"slot1": ARENA, "slot2": ARENA2, "candidates": []},
                    item("VCTatualizado"))
    assert got["slot1"]["key"] == "logo:YFP" and got["slot2"]["key"] == ("art:VCT27-AMER-LCQ" if art else "stage-2")


def test_nothing_of_the_storys_own_leaves_the_arena_last(desk, monkeypatch, fetched):
    monkeypatch.setattr(logos, "manifest", lambda: {})
    doc = make_draft(desk, title="Riot bans 2.5M VALORANT accounts", photoSubject="", subjects=[])
    monkeypatch.setattr(photopick.eventteams, "plan", lambda *a, **k: None)
    got = lane_pick(desk, monkeypatch, doc, {"slot1": ARENA, "slot2": ARENA2, "candidates": []},
                    item("valohabercisi", text="Riot 2.5M hesap yasakladı"))
    assert (got["slot1"]["key"], got["slot2"]["key"]) == ("stage-1", "stage-2")


# ── (b) the person's own banked photos ────────────────────────────────────────
def banked(desk, handle, pid, shoot, card_type="solo"):
    key = f"bank/{pid}-full.jpg"
    desk.images.put(key, png(1000, 1400), "image/jpeg")
    desk.store.set(bank.BANK, bank.doc_id(handle), {"subject": handle.lower(), "name": handle, "kind": "person",
                                                     "photos": [{"flickr_id": pid, "fullKey": key, "thumbKey": key,
                                                                 "card_type": card_type, "shoot": shoot, "tier": 2,
                                                                 "rails": facecrop.RAILS, "subject": handle}]})


SHARKS = [{"kind": "person", "name": "Sharks", "handle": "Sharks", "team_code": "XLG", "verified": True}]


def test_a_one_person_storys_banked_photo_leads_and_the_logo_goes_second(desk, monkeypatch, fetched):
    # The switch gave #514 "Sharks has left Xi Lai Gaming" XLG's logo and an arena. A banked photo of Sharks
    # (an older shoot, another team: allowed for a person story) is him; the logo moves to image 2.
    banked(desk, "Sharks", "55300000001", "valorantesports:2025-06-10")
    doc = make_draft(desk, title="Sharks has left Xi Lai Gaming", photoSubject="Sharks", subjects=SHARKS)
    logo = {"src": "logo", "key": "logo:XLG", "card_type": "logo", "subject": "team:xi lai gaming"}
    got = lane_pick(desk, monkeypatch, doc, {"slot1": logo, "slot2": ARENA, "candidates": []},
                    item("XLGesports", text="Farewell Sharks"))
    assert got["slot1"]["flickr_id"] == "55300000001" and got["slot1"]["gcs_key"] == "bank/55300000001-full.jpg"
    assert got["slot2"]["key"] == "logo:XLG"


def test_a_banked_photo_the_rotation_used_or_of_an_unverified_name_never_stands_in(desk, monkeypatch, fetched):
    banked(desk, "Sharks", "55300000001", "valorantesports:2025-06-10")
    used = [{"subject": "sharks", "photo_key": "55300000001", "shoot": "valorantesports:2025-06-10"}]
    doc = make_draft(desk, title="Sharks has left Xi Lai Gaming", photoSubject="Sharks", subjects=SHARKS)
    assert alternatives.own_photo(desk, doc, "Sharks", used, None) is None
    unverified = make_draft(desk, title="Sharks has left Xi Lai Gaming", photoSubject="Sharks",
                            subjects=[{**SHARKS[0], "verified": False}])
    assert alternatives.own_photo(desk, unverified, "Sharks", [], None) is None
    banked(desk, "Sharks", "55300000002", "valorantesports:2025-06-11", card_type="group")
    assert alternatives.own_photo(desk, doc, "Sharks", [], None) is None     # a group crop is not him alone


# ── (e) the event's own art ───────────────────────────────────────────────────
def test_the_art_names_its_own_event_and_league_while_it_is_on():
    assert alternatives.art_for(["YFP face LEO for the last Americas Kickoff spot in the LCQ"], "", NOW)["key"] == \
        "VCT27-AMER-LCQ"
    assert alternatives.art_for(["VCT 2027: Pacific Kickoff - Last Chance"], "", NOW)["key"] == "VCT27-PAC-LCQ"
    assert alternatives.art_for(["VCT 2027: America Kickoff - Last Chance Qualifier"], "", NOW)["key"] == \
        "VCT27-AMER-LCQ"                                             # vlr.gg's own spelling of the event
    assert alternatives.art_for(["9z qualify for Kickoff Americas 2027"], "", NOW)["key"] == "VCT27-AMER-KO"
    assert alternatives.art_for(["They reached the LCQ final"], "pacific", NOW)["key"] == "VCT27-PAC-LCQ"
    assert alternatives.art_for(["They reached the LCQ final"], "", NOW) is None       # no league, no art
    assert alternatives.art_for(["Project Blender 2026 quarter final"], "", NOW) is None
    later = datetime(2027, 2, 1, tzinfo=timezone.utc)
    assert alternatives.art_for(["the Americas LCQ"], "", later) is None              # the LCQ is over


def test_a_card_with_no_league_in_the_roster_or_its_words_takes_its_teams_or_its_league_accounts(desk, art_on):
    # #468 "LEONES se clasifica a la final del LCQ": LEONES has no roster row, the Kickoff field has them in Americas.
    leones = {"subjects": [{"kind": "team", "name": "Leones"}], "photoSubject": "", "secondSubject": ""}
    assert alternatives.card_league(leones) == "americas"
    # #524: @vctpacific's clip "in the Last Chance Qualifier" with no league named, KRN not in the roster.
    clip = {"subjects": [], "photoSubject": "Rinan", "secondSubject": "KRN",
            "sources": [{"lane": "x", "who": "vctpacific", "aggregator": False}]}
    assert alternatives.card_league(clip) == "pacific"
    both = {"subjects": [{"kind": "team", "name": "Leones"}, {"kind": "team", "name": "Kryon Esports"}]}
    assert alternatives.card_league(both) == ""                      # two leagues: no guess
    assert alternatives.card_league({"sources": [{"who": "Sheep_VALORANT"}]}) == ""
    frames = {"slot1": dict(ARENA), "slot2": dict(ARENA2), "candidates": []}
    got = alternatives.after_logos(desk, {**leones, "id": 468}, frames, ["LEONES se clasifica a la final del LCQ"],
                                   "", NOW)
    assert got["slot1"]["key"] == "art:VCT27-AMER-LCQ"


def test_every_card_in_the_event_pack_is_there_with_its_source():
    rows = alternatives.art_rows()
    assert {r["key"] for r in rows} >= {"VCT27-AMER-LCQ", "VCT27-PAC-LCQ", "VCT27-AMER-KO", "VCT27"}
    for r in rows:
        with Image.open(alternatives.ART_DIR / r["file"]) as im:
            assert im.size == (1000, 1400), r["key"]
        assert r["page"] and r["lpFile"] and r["url"].startswith("https://liquipedia.net/") and r["until"]


@pytest.mark.parametrize("art", [True, False])
def test_a_result_from_the_lcq_shows_its_art_before_any_arena_while_the_switch_is_on(desk, monkeypatch, art):
    monkeypatch.setattr(ph, "EVENT_ART_FRAMES", art)

    class T:
        def __init__(self):
            self.desk, self.now, self.idx = desk, NOW, None

    monkeypatch.setattr(results, "pick_for", lambda t, subjects, primary, key, lp=False: (None, [], []))
    monkeypatch.setattr(results, "team_logo", lambda t, subjects, not_key="": None)
    monkeypatch.setattr(results, "_remember", lambda *a, **k: None)
    picked = results.two_photos(T(), ([{"kind": "team", "name": "LEONES"}], "LEONES"),
                                ([{"kind": "team", "name": "Elevate"}], "Elevate"), "vlr:799043:s", "result",
                                event="VCT 2027: America Kickoff - Last Chance Qualifier")
    if art:
        assert picked["1"]["key"] == "art:VCT27-AMER-LCQ"
        assert picked["2"]["key"] != "art:VCT27-AMER-LCQ"             # one art per card, then the arena
    else:
        assert not [s for s in ("1", "2") if str((picked[s] or {}).get("src")) == "art"]


def test_the_results_lane_asks_liquipedia_like_the_news_lane(desk, monkeypatch):
    seen = {}

    def fake_pick(api_key, **kw):
        seen.update(kw)
        return {"slot1": None, "candidates": []}, [], []
    monkeypatch.setattr(ph, "pick_photos", fake_pick)

    class T:
        desk, now, idx = None, NOW, None

        def __init__(self, d):
            self.desk = d
            self.lane = photopick.PhotoLane(d, NOW, [])

        def photo_lane(self):
            return self.lane

        def uses(self):
            return []

        def absorb(self, spend, errors):
            pass

    monkeypatch.setattr(desk, "key", lambda name: "k")
    t = T(desk)
    results.pick_for(t, [{"kind": "person", "name": "Rinan"}], "Rinan", "vlr:1:1", lp=True)
    assert seen["lp_lookup"] == t.lane.lp_lookup
    seen.clear()
    results.pick_for(t, [{"kind": "person", "name": "Rinan"}], "Rinan", "vlr:1:1")     # a stats card: Riot only
    assert "lp_lookup" not in seen


# ── an empty slot, the page and a pick made again ─────────────────────────────
def test_an_empty_slot_takes_the_post_image_then_the_logo_then_the_art(desk, clock, monkeypatch, fetched, faces,
                                                                      art_on):
    clock.t = NOW
    monkeypatch.setattr(logos, "manifest", lambda: {})
    doc = make_draft(desk, title="VCT Americas São Paulo Kickoff bracket revealed", photoSubject="", subjects=[])
    set_extras(desk, doc["id"], {"item": item("valesportsbr")})
    got = photojobs.event_fallback(desk, get_draft(desk, doc["id"]), "2")
    assert got["src"] == "post"
    set_extras(desk, doc["id"], {"item": item("VCTatualizado")})
    got = photojobs.event_fallback(desk, get_draft(desk, doc["id"]), "2")
    assert got["key"] == "art:VCT27-AMER-KO"
    monkeypatch.setattr(ph, "EVENT_ART_FRAMES", False)
    got = photojobs.event_fallback(desk, get_draft(desk, doc["id"]), "2")
    assert str((got or {}).get("src")) != "art"                      # the switch off: an event frame, if any


def test_the_page_reads_the_new_kinds():
    post = {"src": "post", "key": "post:2134000000000000533-0", "owner": "valesportsbr", "title": "@valesportsbr"}
    art = {"src": "art", "key": "art:VCT27-AMER-LCQ", "event": "VCT 2027: Americas Kickoff - Last Chance Qualifier"}
    assert photoinfo.derive(post)["credit"] == "Official post · @valesportsbr"
    assert photoinfo.derive(post)["check"] == "post" and photoinfo.derive(art)["kind"] == "event"
    assert photoinfo.option_key(post) == "post:2134000000000000533-0" and photoinfo.option_key(art) == \
        "art:VCT27-AMER-LCQ"


def test_george_can_pick_the_art_or_the_post_image_from_the_panel(desk, clock, monkeypatch, fetched, faces, art_on):
    clock.t = NOW
    doc = make_draft(desk, title="VCT Americas São Paulo Kickoff bracket revealed", photoSubject="", subjects=[])
    set_extras(desk, doc["id"], {"item": item("valesportsbr")})
    keys = [o["key"] for o in photooptions.alternative_options(desk, get_draft(desk, doc["id"]), None)]
    assert keys == ["post:2134000000000000533-0", "art:VCT27-AMER-KO"]
    got, _ = photooptions.option_bytes(desk, "art:VCT27-AMER-KO", thumb=True)
    assert Image.open(io.BytesIO(got[0])).size == (360, 504)
    got, _ = photooptions.option_bytes(desk, "post:2134000000000000533-0", thumb=False)
    assert Image.open(io.BytesIO(got[0])).size == (1000, 1400)
    assert photooptions._find_choice(desk, get_draft(desk, doc["id"]), "post:2134000000000000533-0")["src"] == "post"
    assert photooptions._find_choice(desk, get_draft(desk, doc["id"]), "art:VCT27-PAC-LCQ")["src"] == "art"
    monkeypatch.setattr(ph, "EVENT_ART_FRAMES", False)
    keys = [o["key"] for o in photooptions.alternative_options(desk, get_draft(desk, doc["id"]), None)]
    assert keys == ["post:2134000000000000533-0"]                    # no art option while the switch is off
    assert photooptions._find_choice(desk, get_draft(desk, doc["id"]), "art:VCT27-PAC-LCQ") is None


def test_the_event_art_switch_is_off(desk):
    # George, 20 Sep 2026: "never a plain graphic". A KICKOFF or LCQ mark on dark navy is one.
    assert ph.EVENT_ART_FRAMES is False
    assert alternatives.art_choice(desk, "VCT27-AMER-LCQ") is None
    frames = {"slot1": dict(ARENA), "slot2": dict(ARENA2), "candidates": []}
    leones = {"id": 468, "subjects": [{"kind": "team", "name": "Leones"}]}
    assert alternatives.after_logos(desk, leones, frames, ["LEONES se clasifica a la final del LCQ"], "", NOW) == frames


def test_a_pick_made_again_puts_a_photo_or_a_logo_over_the_art_and_a_logo_over_the_arena():
    art = {"src": "art", "cardType": "art", "key": "art:VCT27-AMER-LCQ", "has": {"full": True},
           "keys": {"full": "art/VCT27-AMER-LCQ-0123456789-full.jpg"}}
    assert photopick.upgrades(art, {"src": "flickr", "flickr_id": "1"})
    assert photopick.upgrades(art, {"src": "post", "card_type": "post", "key": "post:1-0"})
    logo = {"src": "logo", "card_type": "logo", "key": "logo:YFP"}
    assert photopick.upgrades(art, logo), "the team's logo comes before the event's art"
    assert not photopick.upgrades(art, dict(ARENA))
    stage = {"src": "stock", "cardType": "stage", "key": "stage-1", "flickrId": "900", "has": {"full": True},
             "keys": {"full": "stock/1.jpg"}}
    assert photopick.upgrades(stage, logo), "George, 19 Dec: the logo, not the arena"
    riot = {"src": "flickr", "cardType": "solo", "flickrId": "44", "url": "https://x/44_k.jpg", "subject": "kicks"}
    assert not photopick.upgrades(riot, logo), "a photo stays"
    assert not photopick.upgrades({"src": "logo", "cardType": "logo", "key": "logo:LEV", "has": {"full": True},
                                   "keys": {"full": "logos/LEV.jpg"}}, logo)
    assert not photopick.upgrades(art, {"src": "flickr", "flickr_id": "1", "passing": True})
    assert photopick.upgrades({"src": "stock", "cardType": "stage", "key": "stage-1", "flickrId": "900"},
                              {"src": "art", "card_type": "art", "key": "art:VCT27-AMER-LCQ"})


def test_a_clips_one_photo_is_the_logo_before_the_art_and_the_art_before_the_arena():
    logo = {"card_type": "logo", "key": "logo:KRN"}
    art = {"card_type": "art", "key": "art:VCT27-PAC-LCQ"}
    rinsat = {"card_type": "solo", "flickr_id": "1", "subject": "rinsat"}
    assert clips.clip_photo([art, logo]) is logo
    assert clips.clip_photo([dict(ARENA), art]) is art
    assert clips.clip_photo([art, rinsat]) is rinsat
    assert clips.clip_photo([dict(ARENA)])["key"] == "stage-1" and clips.clip_photo([]) is None


@pytest.mark.parametrize("art", [True, False])
def test_new_photo_on_a_result_card_takes_the_events_art_before_the_arena_while_the_switch_is_on(desk, clock,
                                                                                               monkeypatch, art):
    # #500 "LEONES take the series 2-0 against Elevate": no Riot photo of Elevate's player, an arena in image 2.
    from desk.tick import Tick
    clock.t = NOW
    monkeypatch.setattr(ph, "EVENT_ART_FRAMES", art)
    monkeypatch.setattr(logos, "manifest", lambda: {})
    arena = {"src": "stock", "cardType": "stage", "flickrId": "900", "key": "stage-1", "subject": "", "v": 1,
             "url": ARENA["url"], "thumb": "", "has": {"full": True, "thumb": True},
             "keys": {"full": "stock/1.jpg", "thumb": "stock/1t.jpg"}}
    doc = make_draft(desk, lane="results", title="LEONES take the series 2-0 against Elevate", photoSubject="kon4n",
                     secondSubject="Elevate", slotSubjects={"1": "kon4n", "2": "Elevate"},
                     subjects=[{"kind": "team", "name": "LEONES"}, {"kind": "team", "name": "Elevate"}],
                     result={"event": "VCT 2027: America Kickoff - Last Chance Qualifier"}, photos={"2": arena})
    seen = {}

    def fake_pick(api_key, **kw):
        seen.update(kw)
        return {"slot1": dict(ARENA), "slot2": None, "candidates": [dict(ARENA2)]}, [], []
    monkeypatch.setattr(ph, "pick_photos", fake_pick)
    t = Tick(desk, NOW)
    t.idx, t._uses = None, []
    t.do_newphoto({"draftId": doc["id"], "slot": "2"})
    shown = get_draft(desk, doc["id"])["photos"]["2"]
    assert shown["key"] == "art:VCT27-AMER-LCQ" if art else str(shown.get("src")) != "art"
    assert "lp_lookup" in seen                                       # and Liquipedia was asked for the player


def test_new_photo_on_a_result_slot_looks_only_at_that_slots_own_side(desk, clock, monkeypatch):
    # #509 "Team Liquid take the series 2-0 against CGN Esports": New photo on Serial's slot gave TL's kamo.
    from desk.tick import Tick
    clock.t = NOW
    subjects = [{"kind": "person", "handle": "GSR", "name": "GSR", "team_code": "TL", "verified": True},
                {"kind": "person", "handle": "Serial", "name": "Serial", "team_code": "CGN", "verified": False},
                {"kind": "team", "name": "Team Liquid", "team_code": "TL"},
                {"kind": "team", "name": "CGN Esports", "team_code": "CGN"}]
    doc = make_draft(desk, lane="results", title="Team Liquid take the series 2-0 against CGN Esports",
                     photoSubject="GSR", secondSubject="Serial", slotSubjects={"1": "GSR", "2": "Serial"},
                     subjects=subjects, result={"winner": "Team Liquid", "loser": "CGN Esports", "event": ""})
    assert [x["name"] for x in results.side_subjects(doc, "2")] == ["Serial", "CGN Esports"]
    assert [x["name"] for x in results.side_subjects(doc, "1")] == ["GSR", "Team Liquid"]
    teams_only = {**doc, "slotSubjects": {"1": "Team Liquid", "2": "CGN Esports"}}
    assert [x["name"] for x in results.side_subjects(teams_only, "2")] == ["CGN Esports"]
    seen = {}

    def fake_pick(api_key, **kw):
        seen.update(kw)
        return {"slot1": None, "slot2": None, "candidates": []}, [], []
    monkeypatch.setattr(ph, "pick_photos", fake_pick)
    t = Tick(desk, NOW)
    t.idx, t._uses = None, []
    t.do_newphoto({"draftId": doc["id"], "slot": "2"})
    assert [x["name"] for x in seen["subjects"]] == ["Serial", "CGN Esports"] and seen["primary"] == "Serial"


def test_new_photo_on_a_result_slot_takes_its_sides_logo_before_the_art(desk, clock, monkeypatch, art_on):
    # #500 "LEONES take the series 2-0 against Elevate": Elevate's slot gets ELV from George's pack, as the first
    # pick would have (results.two_photos), and the event's art only when the other image already shows that logo.
    from desk.tick import Tick
    clock.t = NOW
    subjects = [{"kind": "team", "name": "LEONES"}, {"kind": "team", "name": "Elevate", "team_code": "ELV"}]
    monkeypatch.setattr(ph, "pick_photos", lambda api_key, **kw: ({"slot1": dict(ARENA), "slot2": None,
                                                                    "candidates": []}, [], []))
    for other, want in ((None, "logo:ELV"), ({"src": "logo", "cardType": "logo", "key": "logo:ELV",
                                              "has": {"full": True}, "keys": {"full": "logo/ELV.jpg"}},
                                             "art:VCT27-AMER-LCQ")):
        doc = make_draft(desk, lane="results", title="LEONES take the series 2-0 against Elevate",
                         photoSubject="LEONES", secondSubject="Elevate", slotSubjects={"1": "LEONES", "2": "Elevate"},
                         subjects=subjects, photos={"1": other} if other else {},
                         result={"winner": "LEONES", "loser": "Elevate",
                                 "event": "VCT 2027: America Kickoff - Last Chance Qualifier"})
        t = Tick(desk, NOW)
        t.idx, t._uses = None, []
        t.do_newphoto({"draftId": doc["id"], "slot": "2"})
        assert get_draft(desk, doc["id"])["photos"]["2"]["key"] == want
