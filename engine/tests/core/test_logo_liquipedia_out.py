"""vlr.gg first when Liquipedia is out (photos11, coordinator 19 Dec 2026).

At 16:52 on 19 Dec New photo on #498's Kryon slot and #499's MeatZn slot ran in one tick on a fresh instance. The
first Liquipedia request, Kryon's logo lookup, got Cloud Run's usual 429; that started the 30-minute pause, so
MeatZn's lookup never went out. Neither team got a row, vlr.gg waits for Liquipedia's "no", and both slots took
another arena with nothing said but one error row. Now a team Liquipedia gave no answer for (paused, refused,
failed) is asked of vlr.gg in the same tick, its row says Liquipedia is still to answer, and the logo chain's lane
note says what happened. No test here reaches Liquipedia, vlr.gg or Flickr."""
from __future__ import annotations

import time

import pytest

from desk import board, logos, lplogos, photopick, vlrlogos
from desk.drafts import get_draft, set_extras
from desk.ops import lanes
from desk.store import ERRORS
from news import lpphotos
from news import photos as ph
from tests.core.test_lp_logos import FakeLP, png_mark
from tests.core.test_new_photo_stale import ARENA, ARENA2, result_card
from tests.core.test_vlr_logos import KRYON_LOGO, MEATZN_LOGO, FakeVlr, NoLP, stored

KRYON_PAGE = "https://www.vlr.gg/team/21594"
MEATZN_PAGE = "https://www.vlr.gg/team/22234"


@pytest.fixture(autouse=True)
def own_pause(monkeypatch):
    """Each test has its own Liquipedia pause (the real one is per process)."""
    monkeypatch.setattr(lpphotos, "_refused_until", {"t": 0.0})


def pause(minutes=25):
    lpphotos._refused_until["t"] = time.monotonic() + minutes * 60


class RefusedLP(lpphotos.Liquipedia):
    """The real client, with Liquipedia answering 429 to Cloud Run (19 Dec 2026, 16:28 and 16:52 UTC)."""

    def __init__(self):
        self.urls: list[str] = []

        def refuse(url):
            self.urls.append(url)
            raise RuntimeError("HTTP 429")
        super().__init__(fetch=refuse, sleep=lambda s: None)


class SilentLP:
    """Liquipedia must not be asked (it is paused)."""

    errors: list[str] = []

    def _api(self, *a, **k):
        raise AssertionError("Liquipedia asked during its pause")

    def file(self, url):
        raise AssertionError("Liquipedia asked during its pause")

    def lookup(self, people, team=None):
        raise AssertionError("Liquipedia asked during its pause")


@pytest.fixture
def lcq(desk):
    stored(desk, "801737", ("Revenant XSpark", "17180", ""), ("Kryon Esports", "21594", ""))
    stored(desk, "801735", ("Sharper Esports", "623", ""), ("MeatZn", "22234", ""))
    return desk


def lane_with(desk, lp, vlr=None):
    lane = photopick.PhotoLane(desk, desk.now(), [])
    lane._lp, lane._vlr = lp, (vlr or FakeVlr()).client()
    return lane


# ── the photo lane ────────────────────────────────────────────────────────────
def test_a_paused_liquipedia_sends_the_team_to_vlr_the_same_tick(lcq):
    pause(25)
    fake = FakeVlr()
    lane = lane_with(lcq, SilentLP(), fake)
    assert lane.team_logos(["Kryon Esports"], match="801737") == ["LP-KRYONESPORTS"]
    assert fake.asked == [KRYON_PAGE, KRYON_LOGO]
    row = lplogos.bank(lcq)["kryonesports"]
    assert (row["src"], row["vlrId"], row["lpPending"]) == ("vlr", "21594", "Liquipedia paused 25 min after a refusal")
    assert logos.code_of("Kryon Esports", desk=lcq) == "LP-KRYONESPORTS"
    assert lane.errors() == []                                          # a pause is a lane note, not an error
    assert lane.logo_note() == ("Logo cards: Liquipedia paused 25 min after a refusal, no answer for Kryon Esports "
                                "(asked again once it answers); vlr.gg asked about Kryon Esports: 1 card.")


def test_a_refusal_of_the_logo_request_itself_sends_both_teams_to_vlr(lcq):
    lp, fake = RefusedLP(), FakeVlr()
    lane = lane_with(lcq, lp, fake)
    assert lane.team_logos(["Kryon Esports", "MeatZn"]) == ["LP-KRYONESPORTS", "LP-MEATZN"]
    assert len(lp.urls) == 1 and lpphotos.refused_pause_left() > 1700  # one request, then the pause
    assert fake.asked == [KRYON_PAGE, KRYON_LOGO, MEATZN_PAGE, MEATZN_LOGO]
    assert {r["lpPending"] for r in lplogos.bank(lcq).values()} == {"Liquipedia refused, HTTP 429, paused 30 min"}
    assert lane.errors() == [{"source": "liquipedia", "error": "liquipedia: RuntimeError: HTTP 429"}]


def test_any_failed_lookup_counts_and_a_team_waits_only_while_liquipedia_answers(lcq):
    lane = lane_with(lcq, FakeLP(fail=True))                            # answers nothing, starts no pause
    assert lane.team_logos(["Kryon Esports"]) == ["LP-KRYONESPORTS"]
    assert lplogos.bank(lcq)["kryonesports"]["lpPending"] == "Liquipedia gave no answer"
    # The tick's two Liquipedia teams are spent and it answers: a team it was not asked about waits for it.
    lane = lane_with(lcq, NoLP(), fake := FakeVlr())
    lane._logo_teams = lplogos.FETCH_TEAMS
    assert lane.team_logos(["MeatZn"]) == [] and fake.asked == [] and "meatzn" not in lplogos.bank(lcq)


def test_each_source_is_asked_about_a_team_once_a_tick(lcq):
    lp, fake = FakeLP(fail=True), FakeVlr(status=503)                  # both fail, neither starts a pause
    lane = lane_with(lcq, lp, fake)
    assert lane.team_logos(["Kryon Esports"]) == []
    assert lane.team_logos(["Kryon Esports"]) == []                     # results.team_logo after the side's own
    assert len(lp.asked) == 1 and fake.asked == [KRYON_PAGE]
    assert "kryonesports" not in lplogos.bank(lcq)                      # a failure remembers nothing
    assert [e["source"] for e in lane.errors()] == ["vlr"]


def test_vlrs_own_no_is_remembered_while_liquipedia_is_out(lcq):
    pause()
    fake = FakeVlr(pages={})                                            # vlr.gg: no such team page
    lane = lane_with(lcq, SilentLP(), fake)
    assert lane.team_logos(["Kryon Esports"]) == [] and fake.asked == [KRYON_PAGE]
    row = lplogos.bank(lcq)["kryonesports"]
    assert row["vlr"] == "no vlr.gg team page" and row["lpPending"] and not row.get("full")
    lane = lane_with(lcq, SilentLP(), fake)                             # the next tick, still paused
    assert lane.team_logos(["Kryon Esports"]) == [] and fake.asked == [KRYON_PAGE]   # remembered a week
    lpphotos.clear_refused_pause()
    assert lplogos.missing(lcq, ["Kryon Esports"]) == ["Kryon Esports"]   # but Liquipedia is still to answer
    lplogos.ensure(lcq, ["Kryon Esports"], client=NoLP())
    row = lplogos.bank(lcq)["kryonesports"]
    assert row["none"] == "no Liquipedia team page" and "lpPending" not in row and row["vlr"] == "no vlr.gg team page"
    assert vlrlogos.missing(lcq, ["Kryon Esports"]) == []               # vlr.gg's week still counts


# ── Liquipedia's answer, when it comes ────────────────────────────────────────
def test_liquipedias_no_confirms_the_vlr_card(lcq):
    pause()
    lane_with(lcq, SilentLP()).team_logos(["Kryon Esports"])
    first = lplogos.bank(lcq)["kryonesports"]["full"]
    lpphotos.clear_refused_pause()
    assert lplogos.missing(lcq, ["Kryon Esports"]) == ["Kryon Esports"]   # due at once, not in 60 days
    lane = lane_with(lcq, NoLP(), fake := FakeVlr())
    assert lane.team_logos(["Kryon Esports"]) == [] and fake.asked == []
    row = lplogos.bank(lcq)["kryonesports"]
    assert (row["full"], row["src"], row["lp"], row.get("lpPending")) == (first, "vlr", "no Liquipedia team page", None)
    assert lplogos.missing(lcq, ["Kryon Esports"]) == [] and logos.code_of("Kryon Esports", desk=lcq) == \
        "LP-KRYONESPORTS"


def test_liquipedias_own_logo_replaces_the_vlr_card(lcq):
    pause()
    lane_with(lcq, SilentLP()).team_logos(["Kryon Esports"])
    lpphotos.clear_refused_pause()
    text = "{{Infobox team\n|name=Kryon Esports\n|location=Thailand\n}}"
    url = "https://liquipedia.net/commons/images/a/ab/Kryon_Esports_allmode.png"
    lp = FakeLP(pages={"Kryon Esports": {"text": text, "images": ["File:Kryon Esports allmode.png"]}},
                commons={"File:Kryon Esports allmode.png": url}, files={url: png_mark()})
    assert lane_with(lcq, lp).team_logos(["Kryon Esports"]) == ["LP-KRYONESPORTS"]
    row = lplogos.bank(lcq)["kryonesports"]
    assert row["url"] == url and "src" not in row and "lpPending" not in row and row["full"].startswith("logo/lp-")


def test_a_second_name_for_the_same_vlr_team_keeps_its_card_when_liquipedia_says_no(desk):
    stored(desk, "801738", ("Sharper Esports", "623", ""), ("Kryon Esports", "21594", "Kryon"))
    pause()
    assert lane_with(desk, SilentLP()).team_logos(["Kryon Esports", "Kryon"]) == ["LP-KRYONESPORTS"] * 2
    assert lplogos.bank(desk)["kryon"]["same"] == "kryonesports" and lplogos.bank(desk)["kryon"]["lpPending"]
    lpphotos.clear_refused_pause()
    lplogos.ensure(desk, ["Kryon"], client=NoLP())
    assert lplogos.bank(desk)["kryon"]["same"] == "kryonesports" and "lpPending" not in lplogos.bank(desk)["kryon"]
    assert logos.code_of("Kryon", desk=desk) == "LP-KRYONESPORTS"


def test_the_logo_chain_failing_is_an_error_row(lcq, monkeypatch):
    def broken(*a, **k):
        raise KeyError("lplogos")
    monkeypatch.setattr(photopick.lplogos, "missing", broken)
    lane = lane_with(lcq, SilentLP())
    assert lane.team_logos(["Kryon Esports"]) == []
    assert lane.errors() == [{"source": "logos",
                              "error": "logo cards, which teams need a logo card: KeyError: 'lplogos'"}]


# ── New photo on a result slot ────────────────────────────────────────────────
@pytest.fixture
def tick(lcq, monkeypatch):
    from desk.tick import Tick
    t = Tick(lcq, lcq.now())
    t.idx, t._uses = None, []
    t.calls, t.ask_player = [], False
    lane = t.photo_lane()
    lane._lp, t.fake_vlr = RefusedLP(), FakeVlr()
    lane._vlr = t.fake_vlr.client()

    def pick(api_key, **kw):
        t.calls.append(("pick", kw.get("primary")))
        if t.ask_player and kw.get("lp_lookup"):
            kw["lp_lookup"]([{"handle": kw.get("primary")}], None)    # the player's own Liquipedia lookup
        return {"slot1": dict(ARENA2), "slot2": None, "candidates": []}, [], []
    monkeypatch.setattr(ph, "pick_photos", pick)
    real = photopick.PhotoLane.team_logos

    def logged(self, names, *a, **k):
        t.calls.append(("logos", list(names)))
        return real(self, names, *a, **k)
    monkeypatch.setattr(photopick.PhotoLane, "team_logos", logged)
    return t


def test_new_photo_asks_the_sides_logo_before_the_players_liquipedia_photo(lcq, tick):
    doc = result_card(lcq)
    tick.ask_player = True
    tick.do_newphoto({"draftId": doc["id"], "slot": "1"})
    assert tick.calls[:2] == [("logos", ["Kryon Esports"]), ("pick", "r1seN")]
    assert "Kryon" in tick.photo_lane()._lp.urls[0]                       # the 429 fell on the logo lookup
    assert get_draft(lcq, doc["id"])["photos"]["1"]["key"] == "logo:LP-KRYONESPORTS"


def test_the_1652_tick_again_both_slots_get_their_logo_and_it_says_why(lcq, tick):
    # #498 and #499 pressed at 16:50, one tick, Liquipedia's first answer a 429: both logos, from vlr.gg. (Neither
    # player was looked up on Liquipedia then: the replay of that tick asked only for Kryon's logo.)
    kryon = result_card(lcq)
    meatzn = result_card(
        lcq, title="MeatZn take the series 2-0 against Sharper Esports", photoSubject="Swifty",
        secondSubject="Apinya", slotSubjects={"1": "Swifty", "2": "Apinya"},
        subjects=[{"kind": "person", "handle": "Swifty", "name": "Swifty", "team_code": "MZN"},
                  {"kind": "person", "handle": "Apinya", "name": "Apinya", "team_code": "SHP"},
                  {"kind": "team", "name": "MeatZn", "team_code": "MZN"},
                  {"kind": "team", "name": "Sharper Esports", "team_code": "SHP"}],
        result={"vlrId": "801735", "winner": "MeatZn", "loser": "Sharper Esports", "kind": "series"})
    for doc in (kryon, meatzn):
        set_extras(lcq, doc["id"], {"slotCandidates": {"1": [dict(ARENA)], "2": []}})
        assert board.post(lcq, f"/board/draft/{doc['id']}/newphoto/1") == {"ok": True, "pending": True}
    tick.process_queue()
    assert get_draft(lcq, kryon["id"])["photos"]["1"]["key"] == "logo:LP-KRYONESPORTS"
    assert get_draft(lcq, meatzn["id"])["photos"]["1"]["key"] == "logo:LP-MEATZN"
    assert len(tick.photo_lane()._lp.urls) == 1                           # one refused request, then the pause
    tick.finish()
    rows = [r for r in lcq.store.query(ERRORS) if r.get("source") == "liquipedia"]
    assert [r["error"] for r in rows] == ["liquipedia: RuntimeError: HTTP 429"]
    note = next(r["note"] for r in lanes(lcq) if r["lane"] == "logos")
    assert "no answer for Kryon Esports, MeatZn" in note and "vlr.gg asked about Kryon Esports, MeatZn: 2 cards" in note


def test_the_results_lanes_own_logo_lookup_is_written_down_at_the_end_of_the_tick(lcq, tick):
    # The results lane asks for a side's logo when it makes a card (results.team_logo) and never reads the photo
    # lane's errors; a 429 there, or in a tick's last job, was never written down. The tick's end now takes them.
    from desk import results
    got = results.team_logo(tick, [{"kind": "team", "name": "Kryon Esports", "team_code": "KRN"}])
    assert got["key"] == "logo:LP-KRYONESPORTS"
    tick.finish()
    assert [r["error"] for r in lcq.store.query(ERRORS)] == ["liquipedia: RuntimeError: HTTP 429"]
    assert any(r["lane"] == "logos" and "HTTP 429" in r["note"] for r in lanes(lcq))
