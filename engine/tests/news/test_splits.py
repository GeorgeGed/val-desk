"""news/splits.py and the triage side of "make them into different tweets" (round 2)."""
from __future__ import annotations

import json

import requests

from news import samestory, splits, triage
from tests.news.conftest import FakeClaude
from tests.news.test_triage import item, verdict

SRC = {"key": "x:RRQ", "kind": "x", "handle": "teamrrqofficial", "tier": "official"}
THREE = "RRQ welcome autumn 🇦🇺, xavi8k 🇵🇭 and Faded 🇺🇸 to the Kingdom for 2027!"


def other(**kw):
    base = {"kind": "SIGNING", "person": None, "team": "RRQ", "region": None, "action": "joins RRQ", "new": True}
    base.update(kw)
    return base


def test_triage_lists_each_new_move_in_a_list(seed_idx):
    """Triage lists every new move with its team; the desk then makes one card per team (group)."""
    raw = verdict("x:1", person="autumn", team="RRQ", score=85,
                  other_stories=[other(person="xavi8k"), other(person="Faded", kind="COACH_CHANGE")])
    v = triage.finish_verdict(raw, item("x:1", "x:RRQ", THREE), SRC, seed_idx, 40)
    assert [(o["kind"], o["person"], o["team"]) for o in v["others"]] == [
        ("SIGNING", "xavi8k", "RRQ"), ("COACH_CHANGE", "Faded", "RRQ")]
    xavi = v["others"][0]["subjects"]
    assert [(s["kind"], s["name"], s["flag"]) for s in xavi] == [("person", "xavi8k", "🇵🇭"),
                                                                ("team", "Rex Regum Qeon", "🇮🇩")]


def test_what_is_not_a_story_of_its_own(seed_idx):
    text = "All 4 RRQ 🇮🇩 changes:\n\n⬆️ autumn 🇦🇺 (from GE)\n⬆️ xavi8k 🇵🇭 (from GE)\n⬆️ pho 🇺🇸 (from EG)"
    raw = verdict("x:1", kind="COACH_CHANGE", person="pho", team="RRQ", score=70, other_stories=[
        other(person="autumn", new=False),                  # an earlier change listed as context
        other(person="pho"),                                # the main story again
        other(person="Chronicle"),                          # not in the post
        other(person="xavi8k", kind="RESULT"),              # not a news kind
        other(person=None, team=None, region="emea"),       # a region the post does not name
        other(person="xavi8k"), other(person="xavi8k", kind="DEPARTURE"),   # the same person twice
    ])
    v = triage.finish_verdict(raw, item("x:1", "x:RocketBullets", text), SRC, seed_idx, 40)
    assert [o["person"] for o in v["others"]] == ["xavi8k"]
    # Not news: no other stories at all.
    v = triage.finish_verdict(dict(raw, is_news=False, reject_reason="other"), item("x:1", "x:R", text), SRC,
                              seed_idx, 40)
    assert v["others"] == []


def test_one_story_per_region_and_at_most_six_cards(seed_idx):
    text = ("The opening matches for every VCT Kickoff are set.\nAmericas: LOUD vs 100T\nEMEA: FNATIC vs NAVI\n"
            "Pacific: Gen.G vs DRX\nChina: EDG vs BLG")
    raw = verdict("x:1", kind="REPORT", person=None, team=None, region="americas", category="official", score=80,
                  other_stories=[other(kind="REPORT", team=None, region=r, action=f"{r} opening matches set")
                                 for r in ("emea", "pacific", "china", "americas")])
    v = triage.finish_verdict(raw, item("x:1", "x:ValorantEsports", text), SRC, seed_idx, 40)
    assert v["region"] == "americas"
    assert [o["region"] for o in v["others"]] == ["emea", "pacific", "china"]
    # One team's whole list reaches the desk (players and staff are one card); the desk makes six cards at most.
    many = [other(person=f"a{n}") for n in range(1, 12)]
    names = "RRQ sign " + ", ".join(o["person"] for o in many)
    v = triage.finish_verdict(verdict("x:2", person="a0", team="RRQ", other_stories=many),
                              item("x:2", "x:RRQ", names + " and a0"), SRC, seed_idx, 40)
    assert len(v["others"]) == splits.MAX_OTHERS == 9 and splits.MAX_SPLIT == 5
    assert splits.group(v["others"], kind="SIGNING", person="a0", team="Rex Regum Qeon")[1] == [
        f"a{n}" for n in range(1, 10)]


FIRE_FLUX = ("🇹🇷 Fire Flux, TESFED VALORANT turnuvasında mücadele edecek REIGNITED kadrosuyla anlaştı.\n\n"
             "🇹🇷 baha\n🇹🇷 deminatiX\n🇹🇷 dRKY\n🇹🇷 Nyanist\n🇹🇷 b0nasera\n\n🇹🇷 Gen1us (HC)\n\n"
             "🔗 @kuulvibes https://t.co/V92WYyo3gZ")


def test_one_team_s_roster_post_is_one_story(seed_idx):
    """Drafts 264-270 (14 Dec): @2COX1NUT's post, word for word. Triage listed baha and five other stories at Fire
    Flux; they are one story, so nothing is split and everyone joins the main story."""
    raw = verdict("x:2132233956409881012", person="baha", team="Fire Flux", score=60, certainty="reported",
                  other_stories=[other(person=p, team="Fire Flux") for p in ("deminatiX", "dRKY", "Nyanist", "b0nasera")]
                  + [other(person="Gen1us", team="Fire Flux", kind="COACH_CHANGE", action="head coach")])
    v = triage.finish_verdict(raw, item("x:2132233956409881012", "x:2COX1NUT", FIRE_FLUX),
                              {"key": "x:2COX1NUT", "tier": "trusted_report"}, seed_idx, 40)
    assert [o["person"] for o in v["others"]] == ["deminatiX", "dRKY", "Nyanist", "b0nasera", "Gen1us"]
    cards, members = splits.group(v["others"], kind=v["kind"], person="baha", team="Fire Flux")
    assert (cards, members) == ([], ["deminatiX", "dRKY", "Nyanist", "b0nasera", "Gen1us"])
    # Who the post names, for a later post's check (desk/tick.py _roster_card).
    assert splits.post_people({"text": FIRE_FLUX}, v) == ["baha", "deminatiX", "dRKY", "Nyanist", "b0nasera", "Gen1us"]
    assert splits.missing_people(["baha", "Gen1us"], "NEW 🚨: Fire Flux 🇹🇷 have signed baha 🇹🇷.") == ["Gen1us"]
    # A move with no team named belongs to the post's team, and the main person never counts twice.
    assert splits.group([other(person="baha", team="Fire Flux"), other(person="x1", team=None)],
                        kind="SIGNING", person="baha", team="Fire Flux") == ([], ["x1"])


def test_different_teams_and_regions_still_split():
    """A round-up of three teams' moves: a card per team, and one team's two moves stay one card."""
    others = [other(person="Derke", team="Team Vitality", kind="DEPARTURE"),
              other(person="Chronicle", team="Vitality", kind="DEPARTURE"),
              other(person="Leo", team="BBL Esports")]
    same = lambda a, b: a.replace("Team ", "") == b.replace("Team ", "")       # noqa: E731 - the desk's same_org
    cards, members = splits.group(others, kind="COACH_CHANGE", person="Boaster", team="FNATIC", same=same)
    assert members == [] and [(c["team"], c["people"]) for c in cards] == [
        ("Team Vitality", ["Derke", "Chronicle"]), ("BBL Esports", ["Leo"])]
    child = splits.child_item({"key": "x:5", "text": "round-up"}, cards[0], 1)
    assert child["focus"] == {"kind": "DEPARTURE", "team": "Team Vitality", "action": "joins RRQ",
                              "people": ["Derke", "Chronicle"]}
    assert splits.focus_id(child) == "t:teamvitality|r:"
    # Three regions' draws (THESPIKE, 13 Dec) are three stories, as before.
    regions = [other(kind="GAME_UPDATE", team=None, region=r) for r in ("emea", "pacific")]
    assert [c["region"] for c in splits.group(regions, kind="GAME_UPDATE", person=None, team=None)[0]] == [
        "emea", "pacific"]
    # The main story's focus with several people is the team's.
    v = {"kind": "SIGNING", "subjects": [{"kind": "person", "name": "baha"}, {"kind": "team", "name": "Fire Flux"}]}
    assert splits.focus_of(v, people=["dRKY"]) == {"kind": "SIGNING", "team": "Fire Flux", "people": ["baha", "dRKY"]}
    assert splits.focus_of(v) == {"kind": "SIGNING", "person": "baha", "team": "Fire Flux"}
    # One card per other team, whatever the kinds: Rob Moore's words and a report about Sentinels are one card.
    assert [(c["team"], c["people"]) for c in splits.group(
        [other(kind="STATEMENT", person="Rob Moore", team="Sentinels"), other(kind="REPORT", team="Sentinels")],
        kind="SIGNING", person="Boaster", team="FNATIC")[0]] == [("Sentinels", ["Rob Moore"])]
    assert [splits.direction(k) for k in ("SIGNING", "EXTENSION", "BENCH", "NEGOTIATION", "REPORT")] == [
        "in", "stay", "out", "", ""]


def test_every_story_about_the_post_s_own_team_is_its_one_card():
    """Not only roster moves: the lineup a qualification post lists (19 Dec, #538-#543), a team's players inducted
    into a hall of fame together (16 Dec, #354-#357), a team's coach's words (17 Dec, #461-#462) and a stand-in's
    story at the team the post is about (18 Dec, #531) each made a card per person. They join the post's story."""
    lineup = [other(kind="REPORT", person=p, team="Gaming", region="china", action=f"qualified for VCT China as {p}")
              for p in ("Juicy", "Yanggg", "5CM", "koalanoob", "S1Mon")]
    assert splits.group(lineup, kind="REPORT", person=None, team="Gaming") == (
        [], ["Juicy", "Yanggg", "5CM", "koalanoob", "S1Mon"])
    inducted = [other(kind="REPORT", person=p, team="Nongshim RedForce") for p in ("Francis", "Ivy", "UdoTan")]
    assert splits.group(inducted, kind="REPORT", person=None, team="Nongshim RedForce") == (
        [], ["Francis", "Ivy", "UdoTan"])
    same = lambda a, b: {a, b} <= {"SEN", "Sentinels"} or a == b                # noqa: E731 - the desk's same_org
    assert splits.group([other(kind="STATEMENT", person="marteen", team="SEN")], kind="STATEMENT", person="valyn",
                        team="Sentinels", same=same) == ([], ["marteen"])
    assert splits.group([other(kind="STANDIN", person="Saadhak", team="YFP")], kind="REPORT", person="flyuh",
                        team="YFP") == ([], ["Saadhak"])
    # A person with no team named is the post's team's, whatever the kind; with no team at all, a card of its own.
    assert splits.group([other(kind="STATEMENT", person="x1", team=None)], kind="REPORT", person=None,
                        team="YFP") == ([], ["x1"])
    assert [c["people"] for c in splits.group([other(kind="STATEMENT", person="x1", team=None)], kind="REPORT",
                                              person=None, team=None)[0]] == [["x1"]]


def test_child_items_and_verdicts():
    parent = {"key": "x:9", "lane": "x", "text": THREE, "author": "teamrrqofficial"}
    v = {"key": "x:9", "kind": "SIGNING", "certainty": "confirmed", "score": 85, "category": "roster",
         "subjects": [{"kind": "person", "name": "autumn"}], "others": [{"kind": "x"}]}
    o = {"kind": "COACH_CHANGE", "person": "Faded", "team": "RRQ", "region": None, "action": "head coach",
         "subjects": [{"kind": "person", "name": "Faded"}]}
    child = splits.child_item(parent, o, 2)
    assert child["key"] == "x:9#2" and child["parent"] == "x:9" and child["text"] == THREE
    assert child["focus"] == {"kind": "COACH_CHANGE", "person": "Faded", "team": "RRQ", "action": "head coach"}
    cv = splits.child_verdict(v, o, child["key"])
    assert (cv["key"], cv["kind"], cv["certainty"], cv["score"]) == ("x:9#2", "COACH_CHANGE", "confirmed", 85)
    assert cv["subjects"] == [{"kind": "person", "name": "Faded"}] and "others" not in cv
    assert splits.focus_id(child) == "p:faded" and splits.focus_id(parent) == ""
    assert splits.parent_key("x:9#2") == "x:9"


def test_the_same_story_check_asks_haiku_once_and_trusts_only_a_listed_card(monkeypatch):
    fake = FakeClaude(same_story=[{"match": 181, "reason": "both are Xipto going to Kickoff"},
                                  {"match": 999, "reason": "made up"}])
    monkeypatch.setattr(requests, "post", fake)
    post = {"key": "x:182", "lane": "x", "author": "valo2asia", "posted_at": "2026-12-13T10:16:00Z",
            "text": "Xipto Esports qualified for VCT Pacific Kickoff 2027 by winning the SEA Qualifier"}
    cards = [{"id": 181, "title": "Xipto Esports back in VCT Pacific", "at": "2026-12-13T10:20:00Z",
              "text": "Xipto Esports 🇹🇭 are reportedly back in VCT Pacific."}]
    cfg = {"triage_model": "claude-haiku-5-5", "cap_usd": 5.0, "spent_today": 0.0}
    v = {"kind": "REPORT", "certainty": "reported", "subjects": [{"kind": "team", "name": "Xipto Esports"}]}
    match, why, spend, errors = samestory.same_story("k", post, verdict=v, cards=cards, cfg=cfg)
    assert (match, errors) == (181, []) and why.startswith("both are Xipto")
    assert spend[0]["purpose"] == "same" and spend[0]["usd"] > 0
    sent = fake.calls[0]["user"]
    assert sent["cards"] == [{"id": 181, "title": "Xipto Esports back in VCT Pacific",
                              "text": "Xipto Esports 🇹🇭 are reportedly back in VCT Pacific.", "at": "2026-12-13T10:20:00Z"}]
    assert sent["post"]["source"] == "@valo2asia" and sent["post"]["triage"]["subjects"] == ["Xipto Esports"]
    assert fake.calls[0]["body"]["model"] == "claude-haiku-5-5"
    assert samestory.same_story("k", post, verdict=v, cards=cards, cfg=cfg)[0] is None     # 999 is not a card
    # No candidate, no call; over the cap, no call.
    assert samestory.same_story("k", post, verdict=v, cards=[], cfg=cfg) == (None, "", [], [])
    capped = samestory.same_story("k", post, verdict=v, cards=cards, cfg=dict(cfg, spent_today=5.0))
    assert capped[0] is None and "cap" in capped[3][0]["error"] and len(fake.calls) == 2
    # A split post: the focus goes with it.
    focused = dict(post, focus={"kind": "SIGNING", "person": "xavi8k", "team": "RRQ"})
    assert samestory.post_payload(focused, v)["focus"] == {"kind": "SIGNING", "person": "xavi8k", "team": "RRQ"}
    assert json.dumps(samestory.TOOL["input_schema"])


def test_the_writer_is_told_what_a_card_s_people_are():
    """One team's roster moves keep PEOPLE_NOTE; a lineup, inductees or a player a GM talks about is the post's one
    story (news/draft.py STORY_PEOPLE_NOTE), never "one team's moves"."""
    from news import draft
    assert draft.people_note({"kind": "REPORT"}) == draft.people_note({"kind": "STATEMENT"}) == draft.STORY_PEOPLE_NOTE
    assert draft.people_note({"kind": "SIGNING"}) == draft.people_note({"kind": "COACH_CHANGE"}) == draft.PEOPLE_NOTE
    assert draft.people_note(None) == draft.STORY_PEOPLE_NOTE and "one team's moves" not in draft.STORY_PEOPLE_NOTE
