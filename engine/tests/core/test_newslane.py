"""News lane (docs/lanes/news.md): lane "news", the 24 h safety sweep, one story per team per day,
the redraw dedupe (drafts 181/182, 13 Dec 2026), known team accounts (draft 180) and photo subjects."""
from __future__ import annotations

from datetime import timedelta

from desk import board, newslane
from desk.drafts import get_draft
from desk.store import CURSORS, ITEMS, STORIES
from desk.tick import run_tick

XIPTO = [{"kind": "team", "name": "XIPTO ESPORTS"}]
XIPTO_LOWER = [{"kind": "team", "name": "Xipto Esports"}]


def feed(desk):
    return board.get(desk, "/board/feed")["drafts"]


def stored(desk):
    return {d["id"]: get_draft(desk, d["id"]) for d in feed(desk)}


def item_rows(desk):
    return {r["_id"]: r for r in desk.store.query(ITEMS, [])}


def folded_into(desk, key):
    """Round 2: the same story again makes no card. The item joins the card (its sources) and says which."""
    row = item_rows(desk)[key]
    assert row["status"] == "duplicate", row
    assert row["reason"].startswith(f"Same story as #{row['draftId']}")
    return row["draftId"]


def test_news_drafts_carry_lane_news_and_how_they_came_in(desk, fake):
    fake.x_items = [fake.item(1, "Fnatic sign Boaster"), fake.item(2, "Pizza for the team")]
    fake.verdicts = {"x:2": {"score": 30, "kind": "REPORT", "subjects": XIPTO}}
    run_tick(desk)
    rows = stored(desk).values()
    assert {d["lane"] for d in rows} == {"news"}
    assert sorted(d["via"] for d in rows) == ["lead", "x"]


def test_the_first_full_sweep_reads_24_h_then_every_6_h(desk, fake, clock):
    run_tick(desk)
    assert fake.calls["collect_x"][0]["lookback_s"] == 24 * 3600, "a deploy needs no manual backfill"
    assert desk.store.get(CURSORS, "state")["lastSafety"]
    clock.advance(minutes=10)
    run_tick(desk)
    assert fake.calls["collect_x"][1]["lookback_s"] is None
    clock.advance(hours=6)
    run_tick(desk)
    assert fake.calls["collect_x"][2]["lookback_s"] == 24 * 3600


def test_the_safety_sweep_can_be_turned_off(desk, fake):
    board.post(desk, "/board/settings", {"xSafetyHours": 0})
    run_tick(desk)
    assert fake.calls["collect_x"][0]["lookback_s"] is None


def test_a_failed_safety_sweep_runs_again_next_full_sweep(desk, fake, clock):
    fake.fail = {"collect_x"}
    run_tick(desk)
    assert not (desk.store.get(CURSORS, "state") or {}).get("lastSafety")
    fake.fail = set()
    clock.advance(minutes=10)
    run_tick(desk)
    assert fake.calls["collect_x"][1]["lookback_s"] == 24 * 3600


def test_one_team_level_story_per_team_per_day(desk, fake):
    """13 Dec: VALO2ASIA's and RocketBullets' Xipto Esports posts became drafts 181 and 182."""
    fake.x_items = [fake.item(1, "XIPTO ESPORTS QUALIFY FOR VCT PACIFIC KICKOFF 2027!", author="VALO2ASIA"),
                    fake.item(2, "XIPTO ESPORTS ARE BACK IN VCT PACIFIC", author="RocketBullets")]
    fake.verdicts = {"x:1": {"kind": "STATEMENT", "category": "official", "subjects": XIPTO, "score": 60},
                     "x:2": {"kind": "SIGNING", "subjects": XIPTO_LOWER, "score": 60}}
    fake.same = {"x:1": "first", "x:2": "first"}      # the same-story check (haiku) says it is the same story
    run_tick(desk)
    [card] = stored(desk).values()
    assert card["column"] == "unsorted"
    other = "x:2" if card["itemKey"] == "x:1" else "x:1"
    assert folded_into(desk, other) == card["id"]
    assert {s["who"] for s in card["sources"]} == {"VALO2ASIA", "RocketBullets"}


def test_two_teams_the_same_day_are_two_stories(desk, fake):
    fake.x_items = [fake.item(1, "Xipto Esports qualify for Kickoff"), fake.item(2, "QT DIG qualify for Kickoff")]
    fake.verdicts = {"x:1": {"kind": "REPORT", "subjects": XIPTO},
                     "x:2": {"kind": "REPORT", "subjects": [{"kind": "team", "name": "QT DIG∞"}]}}
    run_tick(desk)
    assert sorted(d["column"] for d in feed(desk)) == ["unsorted", "unsorted"]


FNATIC = [{"kind": "team", "name": "FNATIC"}]


def test_two_stories_about_one_team_on_one_day_stay_two_cards(desk, fake, clock):
    """14 Dec (xall): Fnatic's administration (kuulvibes) and its Red Bull Home Ground title (erafps) only shared the
    team and the day, and the title post folded into the administration card. A team-day match is now a candidate
    the same-story check is asked about, and it says these are two stories."""
    fake.x_items = [fake.item(1, "FNATIC could face court-appointed administration over £46.6M of losses",
                              author="kuulvibes")]
    fake.verdicts = {"x:1": {"kind": "REPORT", "subjects": FNATIC, "score": 70}}
    run_tick(desk)
    [first] = feed(desk)
    fake.x_items.append(fake.item(2, "FNATIC beat G2 3-0 to win Red Bull Home Ground", author="erafps"))
    fake.verdicts["x:2"] = {"kind": "REPORT", "subjects": FNATIC, "score": 70}
    run_tick(desk, clock() + timedelta(minutes=2))
    assert sorted(d["column"] for d in feed(desk)) == ["unsorted", "unsorted"]
    asked = [c for c in fake.calls["same_story"] if c["key"] == "x:2"]
    assert asked and asked[0]["cards"][0] == first["id"]            # the team-day card was asked about first
    assert item_rows(desk)["x:2"]["status"] == "drafted"


def test_the_same_story_about_one_team_still_folds_when_the_check_says_so(desk, fake, clock):
    fake.x_items = [fake.item(1, "FNATIC beat G2 3-0 to win Red Bull Home Ground", author="erafps")]
    fake.verdicts = {"x:1": {"kind": "REPORT", "subjects": FNATIC, "score": 70}}
    run_tick(desk)
    [card] = feed(desk)
    fake.x_items.append(fake.item(2, "FNATIC ARE YOUR RED BULL HOME GROUND WORLD CHAMPIONS", author="RocketBullets"))
    fake.verdicts["x:2"] = {"kind": "REPORT", "subjects": FNATIC, "score": 70}
    fake.same = {"x:2": card["id"]}
    calls = len(fake.calls["write_draft"])
    run_tick(desk, clock() + timedelta(minutes=2))
    assert [d["id"] for d in feed(desk)] == [card["id"]]
    assert folded_into(desk, "x:2") == card["id"] and len(fake.calls["write_draft"]) == calls   # no drafting call


def test_team_day_check_off_folds_one_team_day_as_before(desk, fake, clock):
    board.post(desk, "/board/settings", {"teamDayCheck": False})
    fake.x_items = [fake.item(1, "FNATIC could face court-appointed administration", author="kuulvibes")]
    fake.verdicts = {"x:1": {"kind": "REPORT", "subjects": FNATIC, "score": 70}}
    run_tick(desk)
    [first] = feed(desk)
    fake.x_items.append(fake.item(2, "FNATIC beat G2 3-0 to win Red Bull Home Ground", author="erafps"))
    fake.verdicts["x:2"] = {"kind": "REPORT", "subjects": FNATIC, "score": 70}
    run_tick(desk, clock() + timedelta(minutes=2))
    assert [d["id"] for d in feed(desk)] == [first["id"]] and folded_into(desk, "x:2") == first["id"]
    assert not [c for c in fake.calls["same_story"] if c["key"] == "x:2"]


def test_two_statements_by_one_person_on_one_day_are_asked_about(desk, fake, clock):
    """A relayed quote is a STATEMENT keyed kind:STATEMENT|<speaker>: two different quotes by Rob Moore that day
    share it, so the same-story check decides; a kind that names the event (DEPARTURE) still matches alone."""
    rob = [{"kind": "person", "name": "Rob Moore"}]
    fake.x_items = [fake.item(1, "Rob Moore: Sentinels' roster costs substantially less than G2's",
                              author="RocketBullets")]
    fake.verdicts = {"x:1": {"kind": "STATEMENT", "subjects": rob, "score": 60}}
    run_tick(desk)
    fake.x_items.append(fake.item(2, "Rob Moore on Kyu: we tried to sign him twice", author="RocketBullets"))
    fake.verdicts["x:2"] = {"kind": "STATEMENT", "subjects": rob, "score": 60}
    run_tick(desk, clock() + timedelta(minutes=2))
    assert sorted(d["column"] for d in feed(desk)) == ["unsorted", "unsorted"]
    assert [c for c in fake.calls["same_story"] if c["key"] == "x:2"]


def test_a_redraw_that_turns_into_a_story_on_the_board_moves_to_duplicate(desk, fake):
    """13 Dec: George redrew 181 and 182; the redraw path skipped the dedupe and the story rows kept the
    first draft's keys, so both stayed on the board."""
    fake.x_items = [fake.item(1, "Xipto Esports qualify for Kickoff", author="VALO2ASIA"),
                    fake.item(2, "Sharper Esports are back", author="RocketBullets")]
    fake.verdicts = {"x:1": {"kind": "REPORT", "subjects": XIPTO},
                     "x:2": {"kind": "SIGNING", "subjects": [{"kind": "team", "name": "Sharper Esports"}]}}
    run_tick(desk)
    first, second = sorted(feed(desk), key=lambda d: d["id"])
    assert first["column"] == second["column"] == "unsorted"
    fake.copies["x:2"] = {"kind": "REPORT", "subjects": XIPTO_LOWER, "event": {"team": "Xipto Esports"}}
    board.post(desk, f"/board/draft/{second['id']}", {"action": "redraw"})
    run_tick(desk, desk.now() + timedelta(minutes=2))
    after = {d["id"]: d for d in stored(desk).values()}
    assert after[first["id"]]["column"] == "unsorted"
    assert after[second["id"]]["column"] == "duplicate" and after[second["id"]]["duplicateOf"] == first["id"]


def test_a_redraw_keeps_the_board_copy_george_already_scheduled(desk, fake):
    fake.x_items = [fake.item(1, "Xipto Esports qualify for Kickoff"), fake.item(2, "Sharper Esports are back")]
    fake.verdicts = {"x:1": {"kind": "REPORT", "subjects": XIPTO},
                     "x:2": {"kind": "REPORT", "subjects": [{"kind": "team", "name": "Sharper Esports"}]}}
    run_tick(desk)
    first, second = sorted(feed(desk), key=lambda d: d["id"])
    board.post(desk, f"/board/draft/{second['id']}", {"action": "schedule", "at": (desk.now() + timedelta(hours=1)).isoformat()})
    fake.copies["x:1"] = {"kind": "REPORT", "subjects": [{"kind": "team", "name": "Sharper Esports"}],
                          "event": {"team": "Sharper Esports"}}
    board.post(desk, f"/board/draft/{first['id']}", {"action": "redraw"})
    run_tick(desk, desk.now() + timedelta(minutes=2))
    after = {d["id"]: d for d in stored(desk).values()}
    assert after[second["id"]]["column"] != "duplicate"
    assert after[first["id"]]["column"] == "duplicate" and after[first["id"]]["duplicateOf"] == second["id"]


def test_a_redraw_moves_the_story_to_its_new_key(desk, fake):
    fake.x_items = [fake.item(1, "Xipto Esports qualify for Kickoff")]
    fake.verdicts = {"x:1": {"kind": "STATEMENT", "subjects": XIPTO}}
    run_tick(desk)
    [d] = feed(desk)
    fake.copies["x:1"] = {"kind": "REPORT", "event_key": "result|xipto|20800"}
    board.post(desk, f"/board/draft/{d['id']}", {"action": "redraw"})
    run_tick(desk, desk.now() + timedelta(minutes=2))
    keys = {r["eventKey"] for r in desk.store.query(STORIES, [("draftId", "==", d["id"])])}
    assert "result|xipto|20800" in keys and "kind:STATEMENT|xipto esports|7" in keys, keys


def test_team_and_staff_accounts_are_sources_the_desk_knows(desk, fake):
    """Draft 180 (13 Dec): RRQ's own announcement of pho was held as 'not a source the desk knows'."""
    fake.x_items = [fake.item(1, "RRQ sign pho")]
    run_tick(desk)
    known = fake.calls["write_draft"][0]["known_handles"]
    assert "teamrrqofficial" in known and "VALORANT" in known


def test_photo_plan_fills_the_second_subject_and_background_people():
    copy = {"kind": "REPORT", "event": {"team": "XIPTO ESPORTS", "person": None,
                                        "background_names": ["endoist", "doffy", "canady", "aLerT", "Surf"]}}
    fields = {"photoSubject": "XIPTO ESPORTS", "secondSubject": "", "eventKind": "REPORT",
              "subjects": [{"kind": "team", "name": "XIPTO ESPORTS"}]}
    plan = newslane.photo_plan(copy, fields, None)
    assert plan["photoSubject"] == "XIPTO ESPORTS"
    assert plan["secondSubject"] == "endoist"
    assert plan["photoPeople"] == ["doffy", "canady", "aLerT", "Surf"]
    person = newslane.photo_plan({"kind": "COACH_CHANGE", "event": {"person": "pho", "team": "RRQ",
                                                                   "background_names": ["Faded", "EG"]}},
                                 {"photoSubject": "pho", "secondSubject": "", "eventKind": "COACH_CHANGE",
                                  "subjects": [{"kind": "person", "name": "pho"}]}, None)
    assert person["photoSubject"] == "pho" and person["secondSubject"] == "RRQ"


def test_team_day_keys_skip_person_stories(clock):
    assert newslane.team_day_keys([{"kind": "person", "name": "pho"}, {"kind": "team", "name": "RRQ"}], "RRQ",
                                  clock()) == []
    keys = newslane.team_day_keys(XIPTO, "", clock())
    assert any(k.startswith("teamday|xipto esports|") for k in keys) and any(k.startswith("teamday|xipto|") for k in keys)


def test_team_day_keys_follow_the_story_s_own_team(clock):
    final = [{"kind": "team", "name": "QT DIG∞"}, {"kind": "team", "name": "Murash Gaming"}]
    assert newslane.team_day_keys(final, "", clock()) == [], "two clubs and no team of its own: no key"
    day = int(clock().timestamp() // 86400)
    # "Xipto Esports qualify after beating Sharper": the copy's own team decides
    beat = [{"kind": "team", "name": "XIPTO ESPORTS"}, {"kind": "team", "name": "Sharper Esports"}]
    keys = newslane.team_day_keys(beat, "Xipto Esports", clock(), lookup=False)
    assert f"teamday|xipto|{day}" in keys and not any("sharper" in k for k in keys)
    # the league wrote the handle (13 Dec replay: "XiptoEsports"); the squashed spelling still meets
    assert f"teamday|xipto|{day}" in newslane.team_day_keys([], "XiptoEsports", clock(), lookup=False)


def test_the_same_text_twice_is_one_story(desk, fake):
    """13 Dec: RocketBullets deleted and reposted its Rob Moore post 51 s apart; the replay drafted both
    because the two drafts named different people first."""
    text = ("For anyone curious, 2023 was the MOST EXPENSIVE year for Sentinels: \"The most expensive roster was "
            "2023, because we paid buyouts\" - Rob Moore https://t.co/{}")
    fake.x_items = [fake.item(1, text.format("8i6IFDcSI3"), author="RocketBullets"),
                    fake.item(2, text.format("1zuwCtf2ej"), author="RocketBullets")]
    fake.verdicts = {"x:1": {"kind": "STATEMENT", "subjects": [{"kind": "person", "name": "brawk"}], "score": 70},
                     "x:2": {"kind": "STATEMENT", "subjects": [{"kind": "person", "name": "Rob Moore"}], "score": 60}}
    run_tick(desk)
    cards = {d["itemKey"]: d for d in stored(desk).values()}
    assert list(cards) == ["x:1"] and cards["x:1"]["column"] == "unsorted"
    assert folded_into(desk, "x:2") == cards["x:1"]["id"]


def test_story_keys_without_a_subject_are_dropped():
    keys = ["kind:REPORT||20800", "kind:REPORT||20800|t:fnatic", "roster_in|boaster|7",
            "GAME_UPDATE||announced|1485", "GAME_UPDATE|operation nightfall||announced|1485"]
    assert newslane.keyed(keys) == ["roster_in|boaster|7", "GAME_UPDATE|operation nightfall||announced|1485"]


PACIFIC = "VCT PACIFIC BRACKET HAS BEEN REVEALED\n\nFirst Matches:\nQT DIG∞ 🇯🇵 vs GEN.G 🇰🇷\nLCQ Winner vs Xipto Esports 🇹🇭\n\nPredictions?"


def test_region_announcement_keys(clock):
    now = clock()
    key = lambda text, author="RocketBullets": newslane.comp_day_keys(text, author, [], now, lookup=False)  # noqa: E731
    day = int(now.timestamp() // 86400)
    assert key(PACIFIC) == [f"compday|pacific|main|bracket|{day}"]
    assert key("The opening round draw for VCT Pacific Kickoff 2027: Xipto Esports await the LCQ winner.",
               "VALO2ASIA") == [f"compday|pacific|main|bracket|{day}"]
    assert key("The matchups for the Berlin Kickoff upper bracket are locked in", "vct_emea") == \
        [f"compday|emea|main|bracket|{day}"]
    assert key("The 4 Team in Pacific LCQ:\nMeatZn\nKryon Esports") == [f"compday|pacific|lcq|field|{day}"]
    # 13 Dec replay: VALO2ASIA's draw names "XIP/LCQ" as a bracket slot; the league's LCQ post says "these teams"
    assert key("🏆 The official opening matchups for VCT Pacific Kickoff 2027:\n- 🇹🇭 Xipto Esports vs. LCQ winner\n"
               "- 🇹🇭 FULL SENSE vs. XIP/LCQ", "VALO2ASIA") == [f"compday|pacific|main|bracket|{day}"]
    assert key("One last chance to make it to #VCTPacific Kickoff in Bangkok\n\nThese teams will be battling it out "
               "in the Pacific Kickoff LCQ from December 17-20!", "vctpacific") == [f"compday|pacific|lcq|field|{day}"]
    assert key("The VCT EMEA Berlin Kickoff will begin on January 14th.", "vct_emea") == \
        [f"compday|emea|main|schedule|{day}"]
    assert key("The brackets for #VCTAmericas, #VCTEMEA and #VCTPacific Kickoff are set", "ValorantEsports") == []
    assert key("Red Bull Home Ground semifinals: FNATIC vs LOUD", "Sheep_VALORANT") == []
    assert newslane.comp_day_keys(PACIFIC, "RocketBullets", XIPTO, now) == []      # about one team: team-day keys


def test_one_card_per_region_announcement_a_day(desk, fake):
    """13 Dec: the VCT Kickoff brackets came from Riot, the leagues and three reporters; the replay made
    eleven cards of them and folded four into an unrelated Red Bull Home Ground card."""
    fake.x_items = [fake.item(1, PACIFIC, author="RocketBullets"),
                    fake.item(2, "The opening round draw for VCT Pacific Kickoff 2027 has been set: QT DIG∞ face Gen.G",
                              author="VALO2ASIA"),
                    fake.item(3, "The full draw for #VCTEMEA Kickoff is here", author="vct_emea"),
                    fake.item(4, "Red Bull Home Ground semifinals are set: FNATIC vs LOUD, Sentinels vs G2",
                              author="Sheep_VALORANT")]
    fake.verdicts = {f"x:{n}": {"kind": "REPORT", "subjects": [], "score": 90 - n} for n in range(1, 5)}
    fake.copies = {f"x:{n}": {"kind": "REPORT", "subjects": []} for n in range(1, 5)}
    run_tick(desk)
    cards = {d["itemKey"]: d for d in stored(desk).values()}
    assert {k: d["column"] for k, d in cards.items()} == {"x:1": "unsorted", "x:3": "unsorted", "x:4": "unsorted"}
    assert folded_into(desk, "x:2") == cards["x:1"]["id"]


def test_a_held_card_gives_way_to_a_version_that_can_be_posted(desk, fake, clock):
    """13 Dec replay: the first Xipto Esports post (no team name in its text) was held, and the five posts
    that named the team all became its duplicates, so the story never reached the board."""
    fake.x_items = [fake.item(1, "HOLD The perfect road to Kickoff", author="vctpacific")]
    fake.verdicts = {"x:1": {"kind": "REPORT", "subjects": XIPTO, "score": 74}}
    run_tick(desk)
    [held] = feed(desk)
    assert held["column"] == "held"
    fake.x_items.append(fake.item(2, "Xipto Esports are heading to VCT Pacific Kickoff", author="Sheep_VALORANT"))
    fake.verdicts["x:2"] = {"kind": "REPORT", "subjects": XIPTO_LOWER, "score": 68}
    fake.same = {"x:2": "first", "x:3": "first"}      # the same-story check says each repeats the Xipto card
    run_tick(desk, clock() + timedelta(minutes=2))
    fake.x_items.append(fake.item(3, "XIPTO ESPORTS ARE BACK IN VCT PACIFIC", author="RocketBullets"))
    fake.verdicts["x:3"] = {"kind": "SIGNING", "subjects": XIPTO, "score": 65}
    run_tick(desk, clock() + timedelta(minutes=4))
    by_item = {d["itemKey"]: d for d in stored(desk).values()}
    good = by_item["x:2"]
    assert good["column"] == "unsorted"
    assert by_item["x:1"]["column"] == "duplicate" and by_item["x:1"]["duplicateOf"] == good["id"]
    assert "x:3" not in by_item and folded_into(desk, "x:3") == good["id"]


def test_a_card_george_edited_is_kept_even_when_held(desk, fake, clock):
    fake.x_items = [fake.item(1, "HOLD Xipto Esports qualify", author="vctpacific")]
    fake.verdicts = {"x:1": {"kind": "REPORT", "subjects": XIPTO}}
    run_tick(desk)
    [held] = feed(desk)
    board.post(desk, f"/board/draft/{held['id']}", {"action": "edit", "caption": "NEW 🚨: Xipto Esports qualify for Kickoff"})
    fake.x_items.append(fake.item(2, "Xipto Esports are heading to Kickoff", author="Sheep_VALORANT"))
    fake.verdicts["x:2"] = {"kind": "REPORT", "subjects": XIPTO_LOWER}
    fake.same = {"x:2": "first"}
    run_tick(desk, clock() + timedelta(minutes=2))
    by_item = {d["itemKey"]: d for d in stored(desk).values()}
    assert by_item["x:1"]["column"] == "held"
    assert "x:2" not in by_item and folded_into(desk, "x:2") == held["id"]


def test_a_match_result_goes_to_the_side_not_to_held(desk, fake):
    fake.x_items = [fake.item(1, "FNATIC swept LOUD 2-0", author="erafps")]
    fake.verdicts = {"x:1": {"kind": "REPORT", "subjects": [{"kind": "team", "name": "FNATIC"}]}}
    fake.copies = {"x:1": {"kind": "RESULT", "hold_reason": "a match result: the Results tab posts these"}}
    run_tick(desk)
    [d] = stored(desk).values()
    assert d["column"] == "skipped" and d["holdReason"].startswith("a match result")
    assert not [s for s in desk.store.query(STORIES, []) if s.get("draftId") == d["id"]]   # pulls no story into it


def test_at_the_same_score_the_confirmed_post_makes_the_card(desk, fake):
    """13 Dec replay: VALO2ASIA's "reportedly" Xipto post (10:16) made the card and the league's own post
    (10:15) became its duplicate."""
    fake.x_items = [fake.item(1, "MAKE WAY FOR THE HOMETOWN HEROES, Xipto Esports", author="vctpacific",
                              posted_at="2026-12-13T10:15:00.000Z"),
                    fake.item(2, "XIPTO ESPORTS QUALIFY FOR VCT PACIFIC KICKOFF 2027!", author="VALO2ASIA",
                              posted_at="2026-12-13T10:16:00.000Z")]
    fake.verdicts = {"x:1": {"kind": "REPORT", "certainty": "confirmed", "subjects": XIPTO, "score": 75},
                     "x:2": {"kind": "REPORT", "certainty": "reported", "subjects": XIPTO_LOWER, "score": 75}}
    fake.same = {"x:2": "first"}
    run_tick(desk)
    cards = {d["itemKey"]: d for d in stored(desk).values()}
    assert list(cards) == ["x:1"] and cards["x:1"]["column"] == "unsorted"
    assert folded_into(desk, "x:2") == cards["x:1"]["id"]
