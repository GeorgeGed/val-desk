"""Liquipedia logo cards for the teams George's pack has no card for (desk/lplogos.py, photos8, 19 Dec 2026).

The file lists are the team pages' own, as Liquipedia's VALORANT wiki showed them on 19 Dec 2026 (prop=images):
Aurora Gaming's infobox names "Aurora Gaming 2025 full allmode.png" (the sponsor lockup), Keyd Stars keeps a 2017
and a 2022 logo, Fire Flux's page shows Eternal Fire's old mark and its sister teams', CGN's its Sakura and
Youngstars squads'. Kryon Esports, LEONES and MeatZn had no page. No test here reaches liquipedia.net: the client
is a fake (tests/core/conftest.py refuses any real request)."""
from __future__ import annotations

import io
import json

import pytest
from PIL import Image

from desk import logos, lplogos, photojobs, photooptions, photopick, results
from desk.store import CACHE
from news.roster import build_roster_index
from tests.core.conftest import make_draft

AURORA_TEXT = "{{Infobox team\n|name=Aurora Gaming\n|image=Aurora Gaming 2025 full allmode.png\n|location=Serbia\n}}"
AURORA_FILES = ["File:Aurora Gaming 2025 allmode.png", "File:Aurora Gaming 2025 full allmode.png",
                "File:Team Liquid 2024 allmode.png", "File:Serbia hd.png"]
URL = "https://liquipedia.net/commons/images/1/1a/Aurora_Gaming_2025_allmode.png"


def png_mark(color=(230, 40, 40), size=(600, 300), pad=50) -> bytes:
    im = Image.new("RGBA", (size[0] + 2 * pad, size[1] + 2 * pad), (0, 0, 0, 0))
    im.paste(Image.new("RGBA", size, (*color, 255)), (pad, pad))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


class FakeLP:
    """Liquipedia as one page query, one Commons query and the file: what lplogos.ensure sends."""

    def __init__(self, pages=None, commons=None, files=None, fail=False):
        self.pages = pages if pages is not None else {
            "Aurora Gaming": {"text": AURORA_TEXT, "images": AURORA_FILES}}
        self.commons = commons if commons is not None else {"File:Aurora Gaming 2025 allmode.png": URL}
        self.files = files if files is not None else {URL: png_mark()}
        self.fail = fail
        self.asked: list[dict] = []
        self.got: list[str] = []
        self.errors: list[str] = []

    def _api(self, _endpoint=None, **params):
        self.asked.append({"endpoint": _endpoint or "valorant", **params})
        if self.fail:
            return {}
        titles = params["titles"].split("|")
        if _endpoint:
            return {"query": {"pages": {str(i): ({"title": t, "imageinfo": [{"url": self.commons[t]}]}
                                                 if t in self.commons else {"title": t, "missing": ""})
                                        for i, t in enumerate(titles)}}}
        pages = {}
        for i, t in enumerate(titles):
            p = self.pages.get(t)
            pages[str(-1 - i) if p is None else str(i)] = {"title": t, "missing": ""} if p is None else {
                "title": t, "revisions": [{"slots": {"main": {"*": p["text"]}}}],
                "images": [{"title": f} for f in p["images"]]}
        return {"query": {"pages": pages}}

    def file(self, url):
        self.got.append(url)
        return self.files.get(url)


# ── which page and which file ─────────────────────────────────────────────────
def test_the_names_a_team_may_be_filed_under():
    assert lplogos.titles_for("LEONES") == ["LEONES", "Leones", "Leones Esports", "Leones Gaming"]
    assert lplogos.titles_for("Aurora") == ["Aurora", "Aurora Esports", "Aurora Gaming"]    # #452's subject
    assert lplogos.titles_for("Dplus KIA") == ["Dplus KIA", "Dplus"]               # Liquipedia's page is "Dplus"
    assert lplogos.titles_for("KEYD Stars") == ["KEYD Stars", "Keyd Stars"]
    assert lplogos.titles_for("Fire Flux Esports") == ["Fire Flux Esports", "Fire Flux"]   # never "Fire"
    assert lplogos.titles_for("Aurora Gaming") == ["Aurora Gaming", "Aurora"]


def test_a_logo_file_is_the_pages_own_name_with_only_a_year_and_a_mode():
    base = lplogos._base("Aurora Gaming")
    assert lplogos.file_parts("File:Aurora Gaming 2025 allmode.png", base) == \
        {"year": "2025", "variant": "allmode", "full": False}
    assert lplogos.file_parts("File:Aurora Gaming 2025 full allmode.png", base)["full"] is True
    assert lplogos.file_parts("File:CGN Sakura darkmode.png", lplogos._base("CGN Esports")) is None     # a sister
    assert lplogos.file_parts("File:Eternal Fire 2023 allmode.png", lplogos._base("Fire Flux Esports")) is None
    assert lplogos.file_parts("File:Eintracht frankfurt logo.png", lplogos._base("Eintracht Frankfurt")) == \
        {"year": None, "variant": "", "full": False}
    assert lplogos.file_parts("File:VCT 2026 PCIFIC Esports Capsule.jpg", lplogos._base("PCIFIC Esports")) is None


@pytest.mark.parametrize("title, infobox, files, want", [
    ("Aurora Gaming", "Aurora Gaming 2025 full allmode.png", AURORA_FILES, ["File:Aurora Gaming 2025 allmode.png"]),
    ("Keyd Stars", "", ["File:Keyd Stars 2017 allmode.png", "File:Keyd Stars 2022 allmode.png",
                        "File:Keyd stars 2017.png"], ["File:Keyd Stars 2022 allmode.png"]),
    ("Revenant XSpark", "", ["File:Revenant Esports IN darkmode.png", "File:Revenant XSpark 2026 allmode.png",
                             "File:Revenant XSpark darkmode.png", "File:Revenant XSpark lightmode.png"],
     ["File:Revenant XSpark 2026 allmode.png"]),
    ("PCIFIC Esports", "PCIFIC Esports 2025 full allmode.png",
     ["File:BBL PCIFIC allmode.png", "File:PCIFIC Esports 2025 allmode.png", "File:PCIFIC Esports 2025 full allmode.png",
      "File:PCIFIC Esports allmode.png", "File:PCIFIC Waves allmode.png"], ["File:PCIFIC Esports 2025 allmode.png"]),
    ("Eintracht Frankfurt", "Eintracht frankfurt logo.png",
     ["File:Eintracht Frankfurt 1998 allmode.png", "File:Eintracht Frankfurt allmode.png",
      "File:Eintracht frankfurt logo.png"], ["File:Eintracht Frankfurt allmode.png", "File:Eintracht frankfurt logo.png"]),
    ("CGN Esports", "CGN Esports full lightmode.png",
     ["File:CGN Esports darkmode.png", "File:CGN Esports full darkmode.png", "File:CGN Esports lightmode.png",
      "File:CGN Sakura darkmode.png"], ["File:CGN Esports darkmode.png", "File:CGN Esports lightmode.png"]),
    ("MIBR GC", "MIBR 2018 lightmode.png",
     ["File:MIBR 2018 darkmode.png", "File:MIBR 2018 lightmode.png", "File:MIBR GC 2019 Roster.jpg"],
     ["File:MIBR 2018 darkmode.png", "File:MIBR 2018 lightmode.png"]),       # filed under its org's name
    ("Fire Flux Esports", "Fire Flux Esports lightmode full.png",
     ["File:Eternal Fire 2023 allmode.png", "File:Fire Flux Esports allmode.png", "File:Fire Flux Esports full darkmode.png",
      "File:Fire Flux Young allmode.png"], ["File:Fire Flux Esports allmode.png"]),
])
def test_the_current_logo_without_the_sponsor_allmode_first(title, infobox, files, want):
    text = "{{Infobox team\n|name=" + title + ("\n|image=" + infobox if infobox else "") + "\n}}"
    assert lplogos.candidates(title, text, files) == want


def test_a_page_in_another_leagues_region_is_another_team(desk, idx):
    # Liquipedia's "LEO" is a Swedish org (region eu); LATAM's LEONES are "LEO" on their own graphics.
    leo = "{{Infobox team\n|name=LEO\n|image=LEO Esports full lightmode.png\n|location=Sweden\n|region=eu\n}}"
    url = "https://liquipedia.net/commons/images/0/0a/LEO_darkmode.png"

    def lp():
        return FakeLP(pages={"LEO": {"text": leo, "images": ["File:LEO darkmode.png", "File:LEO lightmode.png"]}},
                      commons={"File:LEO darkmode.png": url}, files={url: png_mark()})
    assert [lplogos.page_league(leo), lplogos.page_league(leo.replace("eu", "br")),
            lplogos.page_league(leo.replace("eu", "ap")), lplogos.page_league(leo.replace("eu", "cn")),
            lplogos.page_league(leo.replace("|region=eu", ""))] == ["emea", "americas", "pacific", "china", ""]
    client = lp()
    assert lplogos.ensure(desk, ["LEO"], client=client, league="americas") == [] and client.got == []
    assert lplogos.bank(desk)["leo"]["none"] == "its Liquipedia page is another league's team"
    assert lplogos.ensure(desk, ["LEO"], client=lp(), league="emea") == []             # remembered: not asked again
    desk.store.mutate(CACHE, lplogos.LP_DOC, lambda cur: {})
    assert lplogos.ensure(desk, ["LEO"], client=lp(), league="emea") == ["LP-LEO"]
    desk.store.mutate(CACHE, lplogos.LP_DOC, lambda cur: {})
    assert lplogos.ensure(desk, ["LEO"], client=lp()) == ["LP-LEO"]                       # no league known: the name
    # A team the roster knows goes by its own league, whatever the card's words say.
    desk.store.mutate(CACHE, lplogos.LP_DOC, lambda cur: {})
    pcf = "{{Infobox team\n|name=PCIFIC Esports\n|location=Turkey\n|region=eu\n}}"
    purl = "https://liquipedia.net/commons/images/2/2b/PCIFIC_Esports_2025_allmode.png"
    client = FakeLP(pages={"PCIFIC Esports": {"text": pcf, "images": ["File:PCIFIC Esports 2025 allmode.png"]}},
                    commons={"File:PCIFIC Esports 2025 allmode.png": purl}, files={purl: png_mark()})
    assert lplogos.ensure(desk, ["PCIFIC Esports"], client=client, idx=idx, league="americas") == ["LP-PCIFICESPORTS"]


def test_one_card_a_team_whatever_name_the_card_uses(desk, idx):
    # #452 "Aurora" and #518 "Aurora Gaming" are one page: one download, one code, never the same mark twice.
    lp = FakeLP()
    assert lplogos.ensure(desk, ["Aurora Gaming", "Aurora"], client=lp, limit=2) == ["LP-AURORAGAMING"] * 2
    assert lp.got == [URL] and lplogos.bank(desk)["aurora"]["same"] == "auroragaming"
    assert logos.code_of("Aurora", idx, desk) == logos.code_of("Aurora Gaming", idx, desk) == "LP-AURORAGAMING"
    doc = make_draft(desk, title="Aurora part ways with woxic", photoSubject="woxic",
                     subjects=[{"kind": "team", "name": "Aurora"}, {"kind": "team", "name": "Aurora Gaming"}])
    assert photojobs.logo_codes(doc, "team:Aurora", idx, desk) == ["LP-AURORAGAMING"]
    assert lplogos.missing(desk, ["Aurora"], idx) == []                         # the alias is a fresh row
    # MIBR GC's page files its logo under MIBR, a team the pack has: the pack's card, never a second MIBR mark.
    if "MIBR" not in logos.manifest():
        pytest.skip("the pack has no MIBR card")
    text = "{{Infobox team\n|name=MIBR GC\n|image=MIBR 2018 lightmode.png\n|region=br\n}}"
    lp = FakeLP(pages={"MIBR GC": {"text": text, "images": ["File:MIBR 2018 darkmode.png",
                                                            "File:MIBR 2018 lightmode.png"]}}, commons={}, files={})
    assert lplogos.ensure(desk, ["MIBR GC"], client=lp, idx=idx) == ["MIBR"]
    assert [a["endpoint"] for a in lp.asked] == ["valorant"] and lp.got == []      # no Commons, no download
    assert logos.code_of("MIBR GC", idx, desk) == "MIBR"


def test_only_a_team_infobox_with_the_teams_name_counts():
    assert lplogos.is_team_page("{{Infobox team\n|name=Dplus\n}}", "Dplus KIA", "Dplus")
    assert not lplogos.is_team_page("{{Infobox player\n|id=Aurora\n}}", "Aurora", "Aurora")
    assert not lplogos.is_team_page("{{Infobox team\n|name=Fire Flux Esports\n}}", "Kryon Esports", "Fire Flux")


# ── once per team ─────────────────────────────────────────────────────────────
def test_a_team_without_a_pack_card_gets_its_liquipedia_logo_card_once(desk):
    lp = FakeLP()
    assert logos.code_of("Aurora Gaming", desk=desk) is None
    assert lplogos.ensure(desk, ["Aurora Gaming"], client=lp) == ["LP-AURORAGAMING"]
    assert [a["endpoint"] for a in lp.asked] == ["valorant", lplogos.COMMONS] and lp.got == [URL]
    assert lp.asked[1]["titles"] == "File:Aurora Gaming 2025 allmode.png"          # never the full lockup
    assert lplogos.ensure(desk, ["Aurora Gaming", "aurora gaming"], client=lp) == [] and len(lp.asked) == 2
    code = logos.code_of("Aurora Gaming", desk=desk)
    assert code == "LP-AURORAGAMING" and logos.code_of({"name": "Aurora Gaming"}, desk=desk) == code
    assert logos.code_of("Aurora Gaming") is None                    # no desk, no bank: the pack only
    got = logos.choice(desk, code)
    assert (got["src"], got["key"], got["card_type"], got["subject"]) == \
        ("logo", "logo:LP-AURORAGAMING", "logo", "team:aurora gaming")
    full = Image.open(io.BytesIO(desk.images.get(got["gcs_key"])[0]))
    assert full.size == (1000, 1400) and Image.open(io.BytesIO(logos.card_bytes(code, "thumb", desk))).size == (360, 504)
    assert logos.team_name(code, desk) == "Aurora Gaming" and logos.info(code, desk)["credit"] == "Logo · Aurora Gaming"
    row = lplogos.bank(desk)["auroragaming"]
    assert row["file"] == "Aurora Gaming 2025 allmode.png" and row["page"] == "Aurora Gaming"


def test_no_page_is_remembered_for_a_week_and_a_failed_request_not_at_all(desk, clock):
    lp = FakeLP(fail=True)
    assert lplogos.ensure(desk, ["Kryon Esports"], client=lp) == []
    assert lplogos.bank(desk) == {}                                  # nothing remembered: asked again next time
    lp = FakeLP(pages={})
    assert lplogos.ensure(desk, ["Kryon Esports"], client=lp) == []
    assert lplogos.bank(desk)["kryonesports"]["none"] == "no Liquipedia team page"
    assert lplogos.ensure(desk, ["Kryon Esports"], client=lp) == [] and len(lp.asked) == 1
    clock.t = clock.t + __import__("datetime").timedelta(days=lplogos.MISS_DAYS + 1)
    lplogos.ensure(desk, ["Kryon Esports"], client=lp)
    assert len(lp.asked) == 2                                        # a week on: Liquipedia may have a page now


def test_a_page_with_only_the_sponsor_lockup_gives_no_card(desk):
    full = "File:Aurora Gaming 2025 full allmode.png"
    lp = FakeLP(pages={"Aurora Gaming": {"text": AURORA_TEXT, "images": [full]}}, commons={full: URL})
    assert lplogos.ensure(desk, ["Aurora Gaming"], client=lp) == [] and lp.got == []
    assert "sponsor" in lplogos.bank(desk)["auroragaming"]["none"]


def test_at_most_two_new_teams_a_tick(desk):
    lane = photopick.PhotoLane(desk, desk.now(), [])
    lane._lp = FakeLP(pages={})
    lane.team_logos(["Kryon Esports", "LEONES", "MeatZn"])
    assert lane._lp.asked[0]["titles"].split("|") == ["Kryon Esports", "Kryon", "LEONES", "Leones", "Leones Esports",
                                                      "Leones Gaming"]
    lane.team_logos(["MeatZn"])
    assert len(lane._lp.asked) == 1                                  # the tick's two are spent


# ── the card ──────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("color, variant, ground", [
    ((20, 20, 30), "allmode", lplogos.CREAM),          # a dark mark reads on the cream
    ((250, 250, 250), "allmode", lplogos.DARK),        # a white one on the dark
    ((250, 250, 250), "darkmode", lplogos.DARK),       # drawn for a dark ground
    ((20, 20, 30), "lightmode", lplogos.CREAM),        # drawn for a light one
])
def test_the_mark_sits_in_the_middle_on_a_ground_it_reads_on(color, variant, ground):
    full, thumb, got = lplogos.render(png_mark(color), variant)
    assert got == ground
    im = Image.open(io.BytesIO(full)).convert("RGB")
    assert im.size == (1000, 1400) and Image.open(io.BytesIO(thumb)).size == (360, 504)
    corner, middle = im.getpixel((10, 10)), im.getpixel((500, 700))
    assert max(abs(a - b) for a, b in zip(corner, ground)) < 8 and max(abs(a - b) for a, b in zip(middle, color)) < 12
    # 600x300 mark: as wide as the pack's marks (744 px), centred
    row = [im.getpixel((x, 700)) for x in range(1000)]
    inside = [x for x, p in enumerate(row) if max(abs(a - b) for a, b in zip(p, color)) < 40]
    assert abs(inside[0] - (1000 - inside[-1])) <= 4 and 700 <= inside[-1] - inside[0] <= 750


# ── where the cards go ────────────────────────────────────────────────────────
TEAMS = [{"code": "BBL", "name": "BBL Esports", "flag": "🇹🇷", "region": "emea", "aliases": ["BBL"]},
         {"code": "M8", "name": "Gentle Mates", "flag": "🇫🇷", "region": "emea", "aliases": ["M8"]},
         {"code": "TL", "name": "Team Liquid", "flag": "🇳🇱", "region": "emea", "aliases": ["Liquid"]},
         {"code": "PCF", "name": "PCIFIC Esports", "flag": "🇹🇷", "region": "emea", "aliases": ["PCIFIC"]},
         {"code": "YFP", "name": "YFP", "flag": "", "region": "americas", "aliases": []},
         {"code": "NOVA", "name": "Nova Esports", "flag": "", "region": "china", "aliases": ["NOVA"]}]
ARENA = {"src": "stock", "key": "stage-1", "card_type": "stage", "flickr_id": "900"}
ARENA2 = {"src": "stock", "key": "stage-2", "card_type": "stage", "flickr_id": "901"}


@pytest.fixture
def idx():
    return build_roster_index([], [dict(t) for t in TEAMS])


def banked(desk, name="Aurora Gaming"):
    lp = FakeLP(pages={name: {"text": AURORA_TEXT.replace("Aurora Gaming", name),
                              "images": [f"File:{name} 2025 allmode.png"]}},
                commons={f"File:{name} 2025 allmode.png": URL})
    return lplogos.ensure(desk, [name], client=lp)[0]


def test_image_2_counts_the_teams_the_headline_names(desk, idx):
    # #503 "Gentle Mates beat BBL 2-0, face Liquid next": Gentle Mates its only subject, an arena beside its logo.
    if not {"M8", "BBL", "YFP", "NOVA"} <= set(logos.manifest()):
        pytest.skip("the pack has no Gentle Mates, BBL, YFP or Nova card")
    doc = make_draft(desk, title="Gentle Mates beat BBL 2-0, face Liquid next", photoSubject="Gentle Mates",
                     headline="Gentle Mates beat BBL 2-0 in Project Blender Phase 3 and will face Liquid in the "
                              "semifinal.",
                     subjects=[{"kind": "team", "name": "Gentle Mates", "team_code": "M8"}])
    got = photopick.logos_for_arenas(desk, doc, {"slot1": dict(ARENA), "slot2": dict(ARENA2), "candidates": []},
                                     {"primary": "team:Gentle Mates", "second": "", "note": ""}, idx)
    assert (got["slot1"]["key"], got["slot2"]["key"]) == ("logo:M8", "logo:BBL")
    assert photojobs.logo_codes(doc, "team:Gentle Mates", idx) == ["M8"]                  # image 1: its own only
    # A card with no subject of its own keeps the arena (18 Dec 2026): its teams came from a plan.
    bare = make_draft(desk, title="BBL face Gentle Mates on Friday", photoSubject="", subjects=[])
    got = photopick.logos_for_arenas(desk, bare, {"slot1": dict(ARENA), "slot2": dict(ARENA2), "candidates": []},
                                     {"primary": "team:BBL Esports", "second": "team:Gentle Mates",
                                      "note": "the teams the card names (BBL Esports, Gentle Mates)"}, idx)
    assert (got["slot1"]["key"], got["slot2"]["key"]) == ("stage-1", "stage-2")
    # The desk's own headline only: an unwritten card's title is the post's words. #435 "A NOVA KEYD STARS" is
    # Portuguese for "the new Keyd Stars", not Nova Esports.
    keyd = make_draft(desk, title="A NOVA KEYD STARS", headline="", photoSubject="Guigo",
                      subjects=[{"kind": "person", "name": "Guigo"}, {"kind": "team", "name": "KEYD Stars"}])
    assert photojobs.logo_codes(keyd, "KEYD Stars", idx, desk, headline=True) == []
    # Never an opponent's logo alone: #468, LEONES (no card) "se clasifica... contra de YFP", keeps its frames
    # rather than leading with YFP's logo; the same headline beside the card's own image 1 does count.
    leo = make_draft(desk, title="LEONES reach the LCQ final", photoSubject="LEONES",
                     headline="LEONES reach the LCQ final and face YFP tomorrow.",
                     subjects=[{"kind": "team", "name": "LEONES"}])
    got = photopick.logos_for_arenas(desk, leo, {"slot1": dict(ARENA), "slot2": dict(ARENA2), "candidates": []},
                                     {"primary": "team:LEONES", "second": "", "note": ""}, idx)
    assert (got["slot1"]["key"], got["slot2"]["key"]) == ("stage-1", "stage-2")
    leo["photos"] = {"1": {"src": "flickr", "flickrId": "77", "cardType": "group", "subject": "team:leones"}}
    assert photojobs.logo_fallback(desk, leo, "2", idx)["key"] == "logo:YFP"
    leo["photos"] = {"1": {"src": "stock", "key": "event:x", "cardType": "stage"}}
    assert photojobs.logo_fallback(desk, leo, "2", idx) is None


@pytest.mark.parametrize("kind", ["group", "solo"])
def test_team_photos_and_allowed_lifts_stay_ahead_of_the_liquipedia_card(desk, idx, kind):
    # photos4: a current-lineup team photo or a lift the lineup rule allows keeps its slot; the card only takes
    # the place of a frame.
    code = banked(desk, "Aurora Gaming")
    doc = make_draft(desk, title="Aurora Gaming name their 2027 roster", photoSubject="Aurora Gaming",
                     subjects=[{"kind": "team", "name": "Aurora Gaming"}])
    photo = {"src": "flickr", "flickr_id": "55", "card_type": kind, "subject": "team:aurora gaming"}
    got = photopick.logos_for_arenas(desk, doc, {"slot1": dict(photo), "slot2": dict(ARENA), "candidates": []},
                                     {"primary": "team:Aurora Gaming", "second": "", "note": ""}, idx)
    assert got["slot1"]["flickr_id"] == "55" and got["slot2"]["key"] == f"logo:{code}"
    got = photopick.logos_for_arenas(desk, doc, {"slot1": dict(photo), "slot2": dict(photo, flickr_id="56"),
                                                 "candidates": []},
                                     {"primary": "team:Aurora Gaming", "second": "", "note": ""}, idx)
    assert (got["slot1"]["flickr_id"], got["slot2"]["flickr_id"]) == ("55", "56")


def test_a_rostered_team_the_pack_lacks_takes_its_liquipedia_card_by_its_code(desk, idx):
    code = banked(desk, "PCIFIC Esports")
    assert code == "LP-PCIFICESPORTS"
    assert logos.code_of("PCF", idx, desk) == code and logos.code_of({"code": "PCF", "name": "PCIFIC"}, idx, desk) == code
    doc = make_draft(desk, title="PCIFIC reach the TESFED playoffs", photoSubject="Lar0k",
                     subjects=[{"kind": "person", "name": "Lar0k", "handle": "Lar0k", "team_code": "PCF"}])
    assert photojobs.logo_codes(doc, "Lar0k", idx, desk) == [code]
    got = photojobs.logo_fallback(desk, doc, "2", idx)
    assert got["key"] == f"logo:{code}" and got["why"].startswith("PCIFIC Esports's logo card")


def test_a_result_side_the_pack_lacks_shows_its_liquipedia_card(desk):
    banked(desk, "CGN Esports")

    class T:
        def __init__(self):
            self.desk, self.idx, self.asked = desk, None, []

        def photo_lane(self):
            t = self

            class Lane:
                def team_logos(self, names, idx=None, league=""):
                    t.asked.append(names)
                    t.league = league
                    return []
            return Lane()
    t = T()
    got = results.team_logo(t, [{"kind": "team", "name": "CGN Esports"}])
    assert got["key"] == "logo:LP-CGNESPORTS" and t.asked == [["CGN Esports"]] and t.league == ""
    assert results.team_logo(t, [{"kind": "team", "name": "CGN Esports"}], "logo:LP-CGNESPORTS") is None


def test_the_photo_panel_offers_and_serves_the_liquipedia_card(desk):
    code = banked(desk, "Eintracht Frankfurt")
    got, why = photooptions.option_bytes(desk, f"logo:{code}", thumb=True)
    assert why == "" and Image.open(io.BytesIO(got[0])).size == (360, 504)
    assert photooptions._find_choice(desk, {"id": 1}, f"logo:{code}")["gcs_key"].startswith("logo/lp-eintrachtfrankfurt-")


def test_a_pick_asks_liquipedia_for_the_cards_own_teams_first(desk, monkeypatch):
    # A team story about Aurora Gaming (no pack card): the logo card is made before the pick looks for one.
    seen = {}

    def fake_pick(api_key, **kw):
        seen["code"] = logos.code_of("Aurora Gaming", desk=desk)
        return {"slot1": dict(ARENA), "slot2": dict(ARENA2), "candidates": []}, [], []
    monkeypatch.setattr(photopick.news_photos, "pick_photos", fake_pick)
    lane = photopick.PhotoLane(desk, desk.now(), [])
    lane._lp = FakeLP()
    doc = make_draft(desk, title="Aurora Gaming name Project Blender roster", photoSubject="Aurora Gaming",
                     subjects=[{"kind": "team", "name": "Aurora Gaming"}])
    got, _, _ = lane.pick("k", doc, None, None, uses=[], idx=None)
    assert seen["code"] == "LP-AURORAGAMING"
    assert got["slot1"]["key"] == "logo:LP-AURORAGAMING" and got["slot2"]["key"] == "stage-2"
    assert json.dumps(got)                                           # a pick stays JSON
