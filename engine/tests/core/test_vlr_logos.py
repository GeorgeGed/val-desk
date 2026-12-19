"""vlr.gg logo cards for the teams Liquipedia has none for (desk/vlrlogos.py, photos9, 19 Dec 2026).

LEONES, Kryon Esports and MeatZn had no Liquipedia page, so their result cards kept an arena. The results lane
stored their vlr.gg team ids with the matches it polled (results/799043: LEONES 23777 against ELEVATE 18622). The
team page header is vlr.gg's own, as it showed on 19 Dec 2026. No test here reaches vlr.gg: the client's get is a
fake, and without one desk/vlr.py's offline() keeps every request inside the test."""
from __future__ import annotations

import io
from datetime import timedelta

import pytest
from PIL import Image

from desk import logos, lplogos, photopick, results, vlr, vlrlogos
from desk.util import iso
from tests.core.conftest import make_draft

LEONES_LOGO = "https://owcdn.net/img/6b08e649e523c.png"
KRYON_LOGO = "https://owcdn.net/img/6a82a3d1c3505.png"
MEATZN_LOGO = "https://owcdn.net/img/6b1dfce0b97a5.png"
ARENA = {"src": "stock", "key": "stage-1", "card_type": "stage", "flickr_id": "900"}
ARENA2 = {"src": "stock", "key": "stage-2", "card_type": "stage", "flickr_id": "901"}


def team_page(name: str, src: str, tag: str = "") -> str:
    return (f'<!DOCTYPE html>\n<html lang="en"><body><div class="team-header">\n'
            f'\t\t<div class="wf-avatar team-header-logo">\n\t\t\t<div>\n'
            f'\t\t\t\t<img src="{src}" alt="{name} team logo">\n\t\t\t</div>\n\t\t</div>\n'
            f'\t\t<div class="team-header-desc">\n\t\t\t<div>\n\t\t\t\t<div class="team-header-name">\n'
            f'\t\t\t\t\t<h1 class="wf-title" style="display: inline-block;">{name}</h1>\n'
            f'\t\t\t\t\t<h2 class="wf-title team-header-tag">{tag}</h2>\n</div></div></div></div></body></html>')


def png(color=(150, 80, 30), size=(200, 200)) -> bytes:
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    im.paste(Image.new("RGBA", (size[0] - 20, size[1] - 20), (*color, 255)), (10, 10))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


class Resp:
    def __init__(self, status=200, text="", content=b"", kind="text/html; charset=UTF-8"):
        self.status_code, self.text, self.content, self.headers = status, text, content, {"Content-Type": kind}


class FakeVlr:
    """vlr.gg's team pages and its image host, as vlrlogos.Client asks them."""

    def __init__(self, pages=None, images=None, status=200):
        self.pages = pages if pages is not None else {
            "23777": team_page("LEONES", "//owcdn.net/img/6b08e649e523c.png", "LEON"),
            "21594": team_page("Kryon Esports", "//owcdn.net/img/6a82a3d1c3505.png", "KRN"),
            "22234": team_page("MeatZn", "//owcdn.net/img/6b1dfce0b97a5.png", "MZN")}
        self.images = images if images is not None else {LEONES_LOGO: png(), KRYON_LOGO: png((200, 20, 30)),
                                                         MEATZN_LOGO: png((240, 150, 30))}
        self.status = status
        self.asked: list[str] = []
        self.headers: list[dict] = []
        self.waits: list[float] = []

    def __call__(self, url, headers=None, timeout=None):
        self.asked.append(url)
        self.headers.append(dict(headers or {}))
        if self.status != 200:
            return Resp(self.status, "busy")
        if url.startswith(vlr.BASE + "/team/"):
            page = self.pages.get(url.rsplit("/", 1)[-1])
            return Resp(200, page) if page else Resp(404, "<html>not found</html>")
        data = self.images.get(url)
        return Resp(200, content=data, kind="image/png") if data else Resp(404)

    def client(self, budget=2 * vlrlogos.FETCH_TEAMS):
        return vlrlogos.Client(budget, get=self, sleep=self.waits.append)


class NoLP:
    """Liquipedia with no page for anyone (what it said for LEONES, Kryon Esports and MeatZn)."""

    def __init__(self):
        self.asked: list[dict] = []
        self.errors: list[str] = []

    def _api(self, _endpoint=None, **params):
        self.asked.append(params)
        return {"query": {"pages": {str(-1 - i): {"title": t, "missing": ""}
                                    for i, t in enumerate(params["titles"].split("|"))}}}

    def file(self, url):
        raise AssertionError("no file without a page")


def stored(desk, match, *teams, days_ago=0):
    """A results doc as the results lane stores it (desk/results.py store_match)."""
    desk.store.set(results.RESULTS, match, {
        "id": match, "teams": [{"name": n, "vlrId": tid, "tag": "", "cc": "un", "listName": ln or n}
                               for n, tid, ln in teams],
        "polledAt": iso(desk.now() - timedelta(days=days_ago))})


def liquipedia_says_no(desk, *names):
    lplogos.ensure(desk, list(names), client=NoLP(), limit=len(names))
    assert all(lplogos.bank(desk)[lplogos.slug(n)]["none"] for n in names)


@pytest.fixture
def lcq(desk):
    """The Americas LCQ and the Pacific LCQ, as the results lane stored them on 18 Dec 2026."""
    stored(desk, "799043", ("LEONES", "23777", ""), ("ELEVATE", "18622", ""))
    stored(desk, "801737", ("Revenant XSpark", "17180", ""), ("Kryon Esports", "21594", ""))
    stored(desk, "801735", ("Sharper Esports", "623", ""), ("MeatZn", "22234", ""))
    return desk


# ── which team ────────────────────────────────────────────────────────────────
def test_the_team_id_is_the_one_the_results_lane_stored(lcq):
    ids, why = vlrlogos.team_ids(lcq, ["LEONES", "Kryon Esports", "LEO", "Leones Esports", "Kryon"])
    assert ids == {"LEONES": "23777", "Kryon Esports": "21594"}
    # Never a search: Liquipedia's "LEO" is a Swedish org, and a near spelling is not the stored team's name.
    assert set(why) == {"LEO", "Leones Esports", "Kryon"}


def test_a_name_two_stored_teams_share_is_left_alone_unless_the_cards_own_match_says(desk):
    stored(desk, "1", ("Nova", "100", ""), ("A", "1", ""))
    stored(desk, "2", ("Nova", "200", ""), ("B", "2", ""))
    ids, why = vlrlogos.team_ids(desk, ["Nova"])
    assert ids == {} and "share the name" in why["Nova"]
    assert vlrlogos.team_ids(desk, ["Nova"], match="2")[0] == {"Nova": "200"}


def test_the_cards_own_match_counts_however_old(desk):
    stored(desk, "700001", ("MeatZn", "22234", ""), ("Sharper Esports", "623", ""), days_ago=vlrlogos.IDS_DAYS + 5)
    assert vlrlogos.team_ids(desk, ["MeatZn"])[0] == {}
    assert vlrlogos.team_ids(desk, ["MeatZn"], match="700001")[0] == {"MeatZn": "22234"}


def test_the_team_pages_header_logo_and_never_the_placeholder():
    assert vlrlogos.parse_team(team_page("LEONES", "//owcdn.net/img/6b08e649e523c.png")) == (LEONES_LOGO, "LEONES")
    assert vlrlogos.parse_team(team_page("Nobody", "/img/vlr/tmp/vlr.png")) == ("", "Nobody")
    assert vlrlogos.parse_team(team_page("Elsewhere", "https://example.com/logo.png"))[0] == ""
    assert vlrlogos.parse_team("<html>no header</html>") == ("", "")


# ── the card, once ────────────────────────────────────────────────────────────
def test_a_team_liquipedia_lacks_gets_its_vlr_logo_card_once(lcq):
    liquipedia_says_no(lcq, "LEONES")
    fake = FakeVlr()
    assert vlrlogos.ensure(lcq, ["LEONES"], client=fake.client()) == ["LP-LEONES"]
    assert fake.asked == ["https://www.vlr.gg/team/23777", LEONES_LOGO]
    assert all(h["User-Agent"] == vlr.UA for h in fake.headers)           # the results lane's own User-Agent
    assert fake.waits[0] == vlr.GAP_S and fake.waits[1] > vlr.GAP_S - 0.5  # paced, the first request too
    code = logos.code_of("LEONES", desk=lcq)
    got = logos.choice(lcq, code)
    assert code == "LP-LEONES" and got["key"] == "logo:LP-LEONES" and got["page"] == "https://www.vlr.gg/team/23777"
    assert logos.info(code, lcq)["credit"] == "Logo · LEONES"
    full = Image.open(io.BytesIO(lcq.images.get(got["gcs_key"])[0]))
    assert full.size == (1000, 1400) and got["gcs_key"].startswith("logo/vlr-leones-")
    row = lplogos.bank(lcq)["leones"]
    assert (row["src"], row["vlrId"], row["url"], row["lp"]) == ("vlr", "23777", LEONES_LOGO, "no Liquipedia team page")
    assert vlrlogos.ensure(lcq, ["LEONES", "leones"], client=fake.client()) == [] and len(fake.asked) == 2
    assert lplogos.missing(lcq, ["LEONES"]) == []                       # Liquipedia is not asked again either


def test_liquipedia_first_and_the_pack_before_both(lcq):
    assert vlrlogos.missing(lcq, ["LEONES"]) == []                      # Liquipedia was not asked yet
    liquipedia_says_no(lcq, "LEONES")
    assert vlrlogos.missing(lcq, ["LEONES"]) == ["LEONES"]
    pack = next(iter(logos.manifest()), None)
    if pack:
        assert vlrlogos.missing(lcq, [pack]) == []


def test_only_the_stored_id_never_a_name_search(lcq, clock):
    liquipedia_says_no(lcq, "LEO")
    fake = FakeVlr()
    assert vlrlogos.ensure(lcq, ["LEO"], client=fake.client()) == [] and fake.asked == []
    assert lplogos.bank(lcq)["leo"]["vlr"] == "no vlr.gg team id in the results lane's stored matches"
    assert vlrlogos.missing(lcq, ["LEO"]) == []                         # remembered a week
    clock.t = clock.t + timedelta(days=lplogos.MISS_DAYS + 1)
    assert vlrlogos.missing(lcq, ["LEO"]) == ["LEO"]


def test_a_page_with_vlrs_placeholder_gives_no_card(lcq):
    liquipedia_says_no(lcq, "LEONES")
    fake = FakeVlr(pages={"23777": team_page("LEONES", "/img/vlr/tmp/vlr.png")})
    assert vlrlogos.ensure(lcq, ["LEONES"], client=fake.client()) == []
    assert fake.asked == ["https://www.vlr.gg/team/23777"]              # no image asked for
    row = lplogos.bank(lcq)["leones"]
    assert row["vlr"].startswith("no logo of its own") and row["none"] == "no Liquipedia team page"


def test_a_failed_request_remembers_nothing(lcq):
    liquipedia_says_no(lcq, "LEONES")
    fake = FakeVlr(status=503)
    client = fake.client()
    assert vlrlogos.ensure(lcq, ["LEONES"], client=client) == []
    assert "vlrAt" not in lplogos.bank(lcq)["leones"] and client.errors == ["https://www.vlr.gg/team/23777: HTTP 503"]
    assert vlrlogos.missing(lcq, ["LEONES"]) == ["LEONES"]              # asked again next time


def test_a_team_page_vlr_does_not_have_is_remembered_a_week(lcq):
    liquipedia_says_no(lcq, "LEONES")
    fake = FakeVlr(pages={})
    assert vlrlogos.ensure(lcq, ["LEONES"], client=fake.client()) == []
    assert lplogos.bank(lcq)["leones"]["vlr"] == "no vlr.gg team page" and vlrlogos.missing(lcq, ["LEONES"]) == []


def test_one_card_a_team_whatever_name_the_card_uses(desk):
    stored(desk, "801738", ("Sharper Esports", "623", ""), ("Kryon Esports", "21594", "Kryon"))
    liquipedia_says_no(desk, "Kryon Esports", "Kryon")
    fake = FakeVlr()
    assert vlrlogos.ensure(desk, ["Kryon Esports", "Kryon"], client=fake.client()) == ["LP-KRYONESPORTS"] * 2
    assert fake.asked == ["https://www.vlr.gg/team/21594", KRYON_LOGO]  # one page, one download
    assert logos.code_of("Kryon", desk=desk) == "LP-KRYONESPORTS" and lplogos.bank(desk)["kryon"]["same"] == \
        "kryonesports"


def test_a_new_logo_replaces_the_card_after_two_months(lcq, clock):
    liquipedia_says_no(lcq, "LEONES")
    fake = FakeVlr()
    vlrlogos.ensure(lcq, ["LEONES"], client=fake.client())
    first = lplogos.bank(lcq)["leones"]["full"]
    clock.t = clock.t + timedelta(days=lplogos.KEEP_DAYS + 1)
    assert vlrlogos.ensure(lcq, ["LEONES"], client=fake.client()) == ["LP-LEONES"]
    assert fake.asked[2:] == ["https://www.vlr.gg/team/23777"]          # the same logo: no download
    assert lplogos.bank(lcq)["leones"]["full"] == first
    new = "https://owcdn.net/img/7c00000000001.png"
    fake.pages["23777"] = team_page("LEONES", "//owcdn.net/img/7c00000000001.png")
    fake.images[new] = png((30, 60, 200))
    clock.t = clock.t + timedelta(days=lplogos.KEEP_DAYS + 1)
    vlrlogos.ensure(lcq, ["LEONES"], client=fake.client())
    row = lplogos.bank(lcq)["leones"]
    assert row["url"] == new and row["full"] != first                   # the team's current logo only


def test_no_test_reaches_vlr():
    client = vlrlogos.Client()
    assert client.page("/team/23777") is None and client.calls == 0


# ── where the cards go ────────────────────────────────────────────────────────
def test_the_photo_lane_asks_vlr_after_liquipedia_two_teams_a_tick(lcq):
    lane = photopick.PhotoLane(lcq, lcq.now(), [])
    lane._lp, fake = NoLP(), FakeVlr()
    lane._vlr = fake.client()
    made = lane.team_logos(["Kryon Esports", "LEONES", "MeatZn"])
    assert made == ["LP-KRYONESPORTS", "LP-LEONES"]
    assert fake.asked == ["https://www.vlr.gg/team/21594", KRYON_LOGO, "https://www.vlr.gg/team/23777", LEONES_LOGO]
    assert lane.team_logos(["MeatZn"]) == [] and len(fake.asked) == 4   # the tick's two are spent
    assert lane.errors() == []


def test_a_result_side_shows_its_vlr_card_through_the_results_lane(lcq):
    # results.team_logo is the results lane's: it asks the photo lane, which now ends with vlr.gg.
    lane = photopick.PhotoLane(lcq, lcq.now(), [])
    lane._lp, fake = NoLP(), FakeVlr()
    lane._vlr = fake.client()

    class T:
        desk, idx = lcq, None

        def photo_lane(self):
            return lane
    got = results.team_logo(T(), [{"kind": "team", "name": "MeatZn", "team_code": "MZN"}])
    assert got["key"] == "logo:LP-MEATZN" and fake.asked == ["https://www.vlr.gg/team/22234", MEATZN_LOGO]


def test_a_result_card_asks_by_its_own_match(desk, monkeypatch):
    # The card's own match is in the store however long ago the lane polled it.
    stored(desk, "799043", ("LEONES", "23777", ""), ("ELEVATE", "18622", ""), days_ago=vlrlogos.IDS_DAYS + 2)
    liquipedia_says_no(desk, "LEONES")
    seen = {}

    def fake_pick(api_key, **kw):
        seen["code"] = logos.code_of("LEONES", desk=desk)
        return {"slot1": dict(ARENA), "slot2": dict(ARENA2), "candidates": []}, [], []
    monkeypatch.setattr(photopick.news_photos, "pick_photos", fake_pick)
    lane = photopick.PhotoLane(desk, desk.now(), [])
    lane._lp, fake = NoLP(), FakeVlr()
    lane._vlr = fake.client()
    doc = make_draft(desk, lane="results", title="LEONES take the series 2-0 against Elevate", photoSubject="LEONES",
                     subjects=[{"kind": "team", "name": "LEONES", "team_code": "LEON"}],
                     result={"vlrId": "799043", "winner": "LEONES", "loser": "Elevate", "kind": "series"})
    lane.pick("k", doc, None, None, uses=[], idx=None)
    assert seen["code"] == "LP-LEONES" and fake.asked[0] == "https://www.vlr.gg/team/23777"


@pytest.mark.parametrize("lane, want", [("clips", "logo:LP-KRYONESPORTS"), ("x", "stage-2")])
def test_a_clips_team_shows_its_banked_card_beside_the_clip(lcq, lane, want):
    # #472 "rinsat puts up a big round for Kryon Esports against MZN": no roster subjects; the clip lane names the
    # team as the second subject, which was read as a person's name. A news card's second subject stays a person.
    liquipedia_says_no(lcq, "Kryon Esports")
    vlrlogos.ensure(lcq, ["Kryon Esports"], client=FakeVlr().client())
    doc = make_draft(lcq, lane=lane, title="rinsat puts up a big round for Kryon Esports against MZN",
                     photoSubject="rinsat", secondSubject="Kryon Esports", subjects=[])
    args = {"subjects": [], "primary": "rinsat", "second": "Kryon Esports", "note": ""}
    got = photopick.logos_for_arenas(lcq, doc, {"slot1": dict(ARENA), "slot2": dict(ARENA2), "candidates": []},
                                     args, None)
    assert got["slot1"]["key"] == "stage-1" and got["slot2"]["key"] == want
