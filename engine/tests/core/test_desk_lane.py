"""Round 2, desk lane (docs/lanes/desk.md): openers, freshness, one card per story, the same story once."""
from __future__ import annotations

from datetime import timedelta

from desk import board
from desk.drafts import get_draft, get_extras, set_extras
from desk.store import DRAFTS
from desk.util import iso
from tests.core.conftest import make_draft


# ── contract 1: the opener ────────────────────────────────────────────────────
def test_admin_openers_rewrites_sources_to_new_and_nothing_else(desk):
    reported = "SOURCES 🚨: Rex Regum Qeon 🇮🇩 have reportedly appointed pho 🇺🇸 as assistant coach.\n\n[@RocketBullets]"
    a = make_draft(desk, lane="news", caption=reported,
                   captionAlts=["SOURCES 🚨: pho 🇺🇸 is reportedly RRQ's new assistant coach.\n\n[@RocketBullets]"])
    set_extras(desk, a["id"], {"copy": {"caption": reported, "caption_alts": [],
                                        "event": {"opener": "SOURCES 🚨:", "certainty": "reported"}}})
    fine = make_draft(desk, lane="news", caption="NEW 🚨: FNATIC 🇬🇧 sign Boaster 🇬🇧.")
    lead = make_draft(desk, lane="news", via="lead", column="skipped", caption="SOURCES 🚨: someone else's post")
    set_extras(desk, lead["id"], {"copy": None})
    quote = make_draft(desk, lane="quote", category="quote", caption="SOURCES 🚨: a quote card's words stay")

    dry = board.post(desk, "/board/admin/openers", {"dryRun": True})
    assert dry == {"ok": True, "checked": 3, "changed": [a["id"]], "dryRun": True, "days": 30}
    assert get_draft(desk, a["id"])["caption"] == reported

    out = board.post(desk, "/board/admin/openers", {})
    assert out["changed"] == [a["id"]] and out["dryRun"] is False
    doc = get_draft(desk, a["id"])
    assert doc["caption"] == ("NEW 🚨: Rex Regum Qeon 🇮🇩 have reportedly appointed pho 🇺🇸 as assistant coach."
                              "\n\n[@RocketBullets]")
    assert doc["captionAlts"] == ["NEW 🚨: pho 🇺🇸 is reportedly RRQ's new assistant coach.\n\n[@RocketBullets]"]
    assert doc["rev"] == 2 and doc["edited"] is False
    copy = get_extras(desk, a["id"])["copy"]
    assert copy["caption"] == doc["caption"] and copy["event"]["opener"] == "NEW 🚨:"
    assert copy["event"]["certainty"] == "reported"
    assert get_draft(desk, fine["id"])["caption"] == "NEW 🚨: FNATIC 🇬🇧 sign Boaster 🇬🇧."
    assert get_draft(desk, lead["id"])["caption"] == "SOURCES 🚨: someone else's post"
    assert get_draft(desk, quote["id"])["caption"] == "SOURCES 🚨: a quote card's words stay"
    # Run twice: nothing left to change.
    assert board.post(desk, "/board/admin/openers", {})["changed"] == []


def test_admin_openers_looks_back_the_days_asked(desk, clock):
    old = make_draft(desk, lane="news", caption="SOURCES 🚨: an old story.")
    set_extras(desk, old["id"], {"copy": {"caption": "SOURCES 🚨: an old story."}})
    clock.advance(days=5)
    assert board.post(desk, "/board/admin/openers", {"days": 3, "dryRun": True})["changed"] == []
    assert board.post(desk, "/board/admin/openers", {"days": 7, "dryRun": True})["changed"] == [old["id"]]
    assert board.post(desk, "/board/admin/openers", {"days": 999, "dryRun": True})["days"] == 60
    assert "error" in board.post(desk, "/board/admin/nothing", {})
    assert desk.store.query(DRAFTS, [("createdAt", "<", iso(clock() - timedelta(days=4)))])


# ── freshness: newsMaxAgeHours (default 12) and contract 2 (24 h) ─────────────
def _items(desk):
    from desk.store import ITEMS
    return {r["_id"]: r for r in desk.store.query(ITEMS, [])}


def test_the_intake_cutoff_is_the_news_max_age_setting(desk, fake, clock, monkeypatch):
    seen = []
    real = fake.prefilter

    def spy(item, *, now, blocked, source, max_age_hours=24.0):
        seen.append(max_age_hours)
        return real(item, now=now, blocked=blocked, source=source, max_age_hours=max_age_hours)

    import news.prefilter
    from desk.tick import run_tick
    monkeypatch.setattr(news.prefilter, "prefilter", spy)
    fake.x_items = [fake.item(1, "Fnatic sign Boaster")]
    run_tick(desk)
    assert seen == [12.0]
    assert "error" not in board.post(desk, "/board/settings", {"newsMaxAgeHours": 6})
    fake.x_items = [fake.item(2, "Fnatic sign Chronicle")]
    clock.advance(minutes=10)
    run_tick(desk)
    assert seen[-1] == 6.0
    assert "error" in board.post(desk, "/board/settings", {"newsMaxAgeHours": 0})
    assert "error" in board.post(desk, "/board/settings", {"newsMaxAgeHours": 49})


def test_a_post_older_than_the_setting_is_never_judged_or_written(desk, fake, clock):
    from desk.tick import run_tick
    old = iso(clock() - timedelta(hours=13))
    fake.x_items = [fake.item(1, "Fnatic sign Boaster", posted_at=old), fake.item(2, "Fnatic sign Chronicle")]
    s = run_tick(desk)
    items = _items(desk)
    assert (items["x:1"]["status"], items["x:1"]["reason"]) == ("skipped", "stale: 13h old")
    assert fake.calls["triage"] == [["x:2"]] and [c["key"] for c in fake.calls["write_draft"]] == ["x:2"]
    assert s["drafted"] == 1


def test_a_story_judged_in_time_but_not_written_in_time_becomes_a_lead(desk, fake, clock):
    from desk.tick import run_tick
    assert "error" not in board.post(desk, "/board/settings", {"maxDraftsPerTick": 0})
    fake.x_items = [fake.item(1, "Fnatic sign Boaster", posted_at=iso(clock() - timedelta(hours=1)))]
    run_tick(desk)
    assert _items(desk)["x:1"]["status"] == "ready"
    fake.x_items = []
    clock.advance(hours=11, minutes=30)
    board.post(desk, "/board/settings", {"maxDraftsPerTick": 5})
    run_tick(desk)
    item = _items(desk)["x:1"]
    assert item["status"] == "lead" and fake.calls["write_draft"] == []
    lead = get_draft(desk, item["draftId"])
    assert lead["column"] == "skipped"
    assert lead["holdReason"] == ("Older than 12 h: the post is from 13 Dec 11:00 UTC. "
                                  "Restore it and ask for a redraw to write it.")


def test_unsorted_news_older_than_24_h_moves_to_skipped_with_a_reason(desk, fake, clock):
    from desk.tick import run_tick
    old = make_draft(desk, lane="news", sourcePostedAt=iso(clock() - timedelta(hours=25)))
    fresh = make_draft(desk, lane="news", sourcePostedAt=iso(clock() - timedelta(hours=23)))
    no_post_time = make_draft(desk, lane="news")                 # falls back to createdAt (now)
    kept = make_draft(desk, lane="news", sourcePostedAt=iso(clock() - timedelta(hours=30)), edited=True)
    moved = make_draft(desk, lane="news", sourcePostedAt=iso(clock() - timedelta(hours=30)), moved=True)
    result = make_draft(desk, lane="results", category="result", sourcePostedAt=iso(clock() - timedelta(hours=30)))
    run_tick(desk)
    from desk.ops import lanes
    notes = {r["lane"]: r["note"] for r in lanes(desk)}
    assert notes["stale"] == "Moved 1 news draft older than 24 h to skipped."      # only the one it moved
    doc = get_draft(desk, old["id"])
    assert doc["column"] == "skipped" and doc["skipReason"] == "Older than 24 h: the post is from 12 Dec 11:00 UTC."
    assert doc["skipReason"].startswith("Older than 24 h")             # the contract's prefix
    feed = {d["id"]: d for d in board.get(desk, "/board/feed", {"days": "3"})["drafts"]}
    assert feed[old["id"]]["skipReason"].startswith("Older than 24 h")
    assert "skipReason" not in feed[fresh["id"]]                       # lean feed: empty fields dropped
    for d in (fresh, no_post_time, kept, moved, result):
        assert get_draft(desk, d["id"])["column"] == "unsorted", d["id"]
    # The sweep runs every 30 minutes, not every 2-minute tick; a draft created without a post time ages by createdAt.
    clock.advance(hours=23, minutes=50)
    run_tick(desk)                                  # sweeps: 23 h 50 old
    assert get_draft(desk, no_post_time["id"])["column"] == "unsorted"
    clock.advance(minutes=20)
    run_tick(desk)                                  # 24 h 10 old, but the last sweep was 20 minutes ago
    assert get_draft(desk, no_post_time["id"])["column"] == "unsorted"
    clock.advance(minutes=15)
    run_tick(desk)
    assert get_draft(desk, no_post_time["id"])["column"] == "skipped"
    assert get_draft(desk, no_post_time["id"])["skipReason"].startswith("Older than 24 h")


# ── one card per story (George: "make them into different tweets") ────────────
def _person(name):
    return {"kind": "person", "name": name, "handle": name}


RRQ = {"kind": "team", "name": "RRQ"}


def _other(person, kind="SIGNING"):
    return {"kind": kind, "person": person, "team": "RRQ", "region": None, "action": f"{person} joins RRQ",
            "subjects": [_person(person), RRQ]}


def test_a_post_with_several_moves_makes_one_card_per_move(desk, fake):
    from desk.tick import run_tick
    fake.x_items = [fake.item(1, "RRQ welcome autumn, xavi8k and Faded for 2027", author="teamrrqofficial")]
    fake.verdicts = {"x:1": {"subjects": [_person("autumn"), RRQ],
                             "others": [_other("xavi8k"), _other("Faded", "COACH_CHANGE")]}}
    s = run_tick(desk)
    assert s["drafted"] == 3 and s["split"] == 2
    calls = {c["key"]: c["focus"] for c in fake.calls["write_draft"]}
    assert calls == {"x:1": {"kind": "SIGNING", "person": "autumn", "team": "RRQ"},
                     "x:1#1": {"kind": "SIGNING", "person": "xavi8k", "team": "RRQ", "action": "xavi8k joins RRQ"},
                     "x:1#2": {"kind": "COACH_CHANGE", "person": "Faded", "team": "RRQ", "action": "Faded joins RRQ"}}
    cards = sorted(board.get(desk, "/board/feed")["drafts"], key=lambda d: d["id"])
    assert [(c["photoSubject"], c["column"]) for c in cards] == [("autumn", "unsorted"), ("xavi8k", "unsorted"),
                                                                ("Faded", "unsorted")]
    assert [p["primary"] for p in fake.calls["pick_photos"]] == ["autumn", "xavi8k", "Faded"]   # photos follow
    items = _items(desk)
    assert items["x:1#2"]["parent"] == "x:1" and items["x:1#2"]["verdict"]["kind"] == "COACH_CHANGE"
    assert {get_draft(desk, c["id"])["sourcePostedAt"] for c in cards} == {"2026-12-13T11:58:00.000Z"}
    # The post's own cards share RRQ but are never compared with each other.
    assert fake.calls["same_story"] == []


def test_each_story_of_a_post_is_deduped_on_its_own(desk, fake, clock):
    from desk.tick import run_tick
    fake.x_items = [fake.item(1, "xavi8k joins RRQ as IGL", author="RocketBullets")]
    fake.verdicts = {"x:1": {"subjects": [_person("xavi8k"), RRQ]}}
    run_tick(desk)
    [xavi] = board.get(desk, "/board/feed")["drafts"]
    clock.advance(minutes=4)
    fake.x_items = [fake.item(2, "RRQ welcome autumn and xavi8k for 2027", author="teamrrqofficial")]
    fake.verdicts["x:2"] = {"subjects": [_person("autumn"), RRQ], "others": [_other("xavi8k")]}
    run_tick(desk)
    items = _items(desk)
    assert items["x:2"]["status"] == "drafted"
    assert items["x:2#1"]["status"] == "duplicate" and items["x:2#1"]["draftId"] == xavi["id"]
    assert [c["key"] for c in fake.calls["write_draft"]] == ["x:1", "x:2"]       # the copy cost no call
    assert {s["who"] for s in get_draft(desk, xavi["id"])["sources"]} == {"RocketBullets", "teamrrqofficial"}


def test_at_most_six_cards_from_one_post_and_only_from_real_news(desk, fake):
    from desk.tick import run_tick
    names = ["p1", "p2", "p3", "p4", "p5", "p6", "p7"]
    fake.x_items = [fake.item(1, "RRQ sign " + ", ".join(names)), fake.item(2, "RRQ maybe sign p8 and p9")]
    fake.verdicts = {"x:1": {"subjects": [_person("p0"), RRQ], "others": [_other(n) for n in names]},
                     "x:2": {"subjects": [_person("p8"), RRQ], "others": [_other("p9")], "score": 30}}
    run_tick(desk)
    keys = sorted(k for k in _items(desk) if k.startswith("x:1"))
    assert keys == ["x:1", "x:1#1", "x:1#2", "x:1#3", "x:1#4", "x:1#5"]
    assert not [k for k in _items(desk) if k.startswith("x:2#")]       # a lead is not split


# ── the same story in other words, and the same tweet twice ───────────────────
XIPTO = [{"kind": "team", "name": "XIPTO ESPORTS"}]


def test_the_same_story_in_other_words_joins_the_card(desk, fake, clock):
    """Drafts 181 and 182 (13 Dec): @RocketBullets and @valo2asia, both Xipto Esports going to VCT Pacific."""
    from desk.tick import run_tick
    fake.x_items = [fake.item(1, "Xipto Esports are reportedly back in VCT Pacific", author="RocketBullets")]
    fake.verdicts = {"x:1": {"kind": "SIGNING", "certainty": "reported", "subjects": XIPTO}}
    run_tick(desk)
    [card] = board.get(desk, "/board/feed")["drafts"]
    clock.advance(minutes=4)
    fake.x_items = [fake.item(2, "Xipto Esports qualified for VCT Pacific Kickoff 2027 by winning the SEA Qualifier",
                              author="valo2asia")]
    # A person among the subjects: no team-day key, and another kind: no event key in common either.
    fake.verdicts["x:2"] = {"kind": "REPORT", "certainty": "reported",
                            "subjects": [_person("Surf"), {"kind": "team", "name": "Xipto Esports"}]}
    fake.same = {"x:2": card["id"]}
    s = run_tick(desk)
    assert fake.calls["same_story"] == [{"key": "x:2", "cards": [card["id"]]}]
    assert [c["key"] for c in fake.calls["write_draft"]] == ["x:1"]
    row = _items(desk)["x:2"]
    assert (row["status"], row["draftId"]) == ("duplicate", card["id"])
    assert row["reason"].startswith(f"Same story as #{card['id']}")
    assert [d["id"] for d in board.get(desk, "/board/feed")["drafts"]] == [card["id"]]
    assert [x["who"] for x in get_draft(desk, card["id"])["sources"]] == ["RocketBullets", "valo2asia"]
    assert s["sameChecks"] == s["sameMatches"] == 1


def test_no_card_in_common_no_same_story_call(desk, fake, clock):
    from desk.tick import run_tick
    fake.x_items = [fake.item(1, "Xipto Esports are back in VCT Pacific")]
    fake.verdicts = {"x:1": {"kind": "REPORT", "subjects": XIPTO}}
    run_tick(desk)
    clock.advance(minutes=4)
    fake.x_items = [fake.item(2, "FNATIC sign Boaster")]
    run_tick(desk)
    assert fake.calls["same_story"] == [] and len(fake.calls["write_draft"]) == 2


def test_a_held_card_gives_way_and_a_late_confirmation_is_a_follow_up(desk, fake, clock):
    from desk.tick import run_tick
    fake.x_items = [fake.item(1, "Xipto Esports back in VCT Pacific HOLD", author="RocketBullets")]
    fake.verdicts = {"x:1": {"kind": "SIGNING", "certainty": "reported", "subjects": XIPTO}}
    run_tick(desk)
    [held] = board.get(desk, "/board/feed")["drafts"]
    assert held["column"] == "held"
    clock.advance(minutes=4)
    fake.x_items = [fake.item(2, "Xipto Esports qualify for VCT Pacific", author="valo2asia")]
    fake.verdicts["x:2"] = {"kind": "REPORT", "certainty": "reported",
                            "subjects": [_person("Surf"), {"kind": "team", "name": "Xipto Esports"}]}
    fake.same = {"x:2": held["id"]}
    run_tick(desk)
    new = get_draft(desk, _items(desk)["x:2"]["draftId"])
    assert new["column"] == "unsorted"
    old = get_draft(desk, held["id"])
    assert old["column"] == "duplicate" and old["duplicateOf"] == new["id"]
    assert old["holdReason"] == f"Same story as #{new['id']}, which can be posted as it is"
    assert [x["who"] for x in get_draft(desk, new["id"])["sources"]] == ["valo2asia", "RocketBullets"]
    # George posts it. Seven hours later the league confirms it: a follow-up card, not a copy.
    board.post(desk, f"/board/draft/{new['id']}", {"action": "posted"})
    clock.advance(hours=7)
    fake.x_items = [fake.item(3, "OFFICIAL: Xipto Esports are in VCT Pacific Kickoff", author="vctpacific",
                              posted_at=iso(clock()))]
    fake.verdicts["x:3"] = {"kind": "STATEMENT", "certainty": "confirmed",
                            "subjects": [_person("Patiphan"), {"kind": "team", "name": "Xipto Esports"}]}
    fake.same = {"x:3": new["id"]}
    run_tick(desk)
    follow = get_draft(desk, _items(desk)["x:3"]["draftId"])
    assert follow["kind"] == "update" and follow["followupOf"] == new["id"] and follow["column"] == "unsorted"


def test_the_confirmed_news_replaces_a_report_nobody_touched(desk, fake, clock):
    """Drafts 181 and 182: the report came first, then the confirmed news. The board keeps the confirmed card."""
    from desk.tick import run_tick
    fake.x_items = [fake.item(1, "Xipto Esports are reportedly back in VCT Pacific", author="RocketBullets"),
                    fake.item(2, "FNATIC are reportedly signing Boaster", author="RocketBullets")]
    fake.verdicts = {"x:1": {"kind": "SIGNING", "certainty": "reported", "subjects": XIPTO},
                     "x:2": {"kind": "SIGNING", "certainty": "reported",
                             "subjects": [_person("Boaster"), {"kind": "team", "name": "FNATIC"}]}}
    run_tick(desk)
    report = get_draft(desk, _items(desk)["x:1"]["draftId"])
    edited = get_draft(desk, _items(desk)["x:2"]["draftId"])
    board.post(desk, f"/board/draft/{edited['id']}", {"action": "edit", "caption": "NEW 🚨: FNATIC are signing Boaster"})
    clock.advance(minutes=30)
    fake.x_items = [fake.item(3, "Xipto Esports qualified for VCT Pacific Kickoff 2027 by winning the SEA Qualifier",
                              author="valo2asia"),
                    fake.item(4, "Boaster joins FNATIC", author="FNATIC")]
    fake.verdicts["x:3"] = {"kind": "REPORT", "certainty": "confirmed",
                            "subjects": [_person("Surf"), {"kind": "team", "name": "Xipto Esports"}]}
    fake.verdicts["x:4"] = {"kind": "STATEMENT", "certainty": "confirmed",
                            "subjects": [_person("Leo"), {"kind": "team", "name": "FNATIC"}]}
    fake.same = {"x:3": report["id"], "x:4": edited["id"]}
    run_tick(desk)
    confirmed = get_draft(desk, _items(desk)["x:3"]["draftId"])
    assert confirmed["column"] == "unsorted" and confirmed["certainty"] == "confirmed"
    old = get_draft(desk, report["id"])
    assert old["column"] == "duplicate" and old["duplicateOf"] == confirmed["id"]
    assert old["holdReason"] == f"Same story as #{confirmed['id']}, now confirmed"
    assert [x["who"] for x in confirmed["sources"]] == ["valo2asia", "RocketBullets"]
    # A card George edited stays: the confirmed post joins it.
    row = _items(desk)["x:4"]
    assert (row["status"], row["draftId"]) == ("duplicate", edited["id"])
    assert get_draft(desk, edited["id"])["column"] == "unsorted"
    assert [c["key"] for c in fake.calls["write_draft"]] == ["x:1", "x:2", "x:3"]


def test_a_report_that_does_not_hedge_keeps_its_card(desk, fake, clock):
    """14 Dec replay: THESPIKE's write-up of Riot's draw show (a "reported" card that never says "reportedly")
    gave way to vct_emea's bare "THE BERLIN KICKOFF UPPER BRACKET IS SET". The richer card stays."""
    from desk.tick import run_tick
    fake.x_items = [fake.item(1, "Riot revealed the EMEA Kickoff matchups: Fnatic vs BBL, Heretics vs Barca",
                              author="THESPIKE")]
    fake.verdicts = {"x:1": {"kind": "REPORT", "certainty": "reported", "subjects": [], "region": "emea"}}
    run_tick(desk)
    [card] = board.get(desk, "/board/feed")["drafts"]
    clock.advance(minutes=10)
    fake.x_items = [fake.item(2, "THE BERLIN KICKOFF UPPER BRACKET IS SET", author="vct_emea")]
    fake.verdicts["x:2"] = {"kind": "STATEMENT", "certainty": "confirmed", "subjects": [], "region": "emea"}
    fake.same = {"x:2": card["id"]}
    run_tick(desk)
    assert [d["id"] for d in board.get(desk, "/board/feed")["drafts"]] == [card["id"]]
    row = _items(desk)["x:2"]
    assert (row["status"], row["draftId"]) == ("duplicate", card["id"])
    assert [c["key"] for c in fake.calls["write_draft"]] == ["x:1"]       # nothing to fix: no drafting call


def test_a_post_the_writer_finds_no_news_in_goes_to_skipped_not_held(desk, fake):
    from desk.tick import run_tick
    fake.x_items = [fake.item(1, "Top 3 rookies of the year are in", author="VALO2ASIA")]
    fake.copies = {"x:1": {"kind": "NONE", "caption": "", "hold_reason": "not news: vague_no_event"}}
    run_tick(desk)
    [d] = [get_draft(desk, x["id"]) for x in board.get(desk, "/board/feed")["drafts"]]
    assert d["column"] == "skipped" and d["holdReason"] == "not news: vague_no_event"


def _quote(n, author, quoted_n, quoted_author, own, claim):
    item = {"key": f"x:{n}", "lane": "x", "source_key": f"x:{author}", "author": author,
            "url": f"https://x.com/{author}/status/{n}",
            "text": f"{own}\n\nQuoting @{quoted_author} on 2026-12-13 (https://x.com/{quoted_author}/status/{quoted_n}): "
                    f"{claim}",
            "quoted": {"url": f"https://x.com/{quoted_author}/status/{quoted_n}", "author": quoted_author,
                       "text": claim, "at": "2026-12-13T11:50:00.000Z"},
            "media": [], "posted_at": "2026-12-13T11:59:00.000Z", "is_reply": False, "is_retweet": False, "lang": "en"}
    return item


def test_the_same_tweet_never_makes_two_cards(desk, fake, clock):
    from desk.tick import run_tick
    fake.x_items = [fake.item(1, "Fnatic sign Boaster", author="RocketBullets")]
    run_tick(desk)
    [card] = board.get(desk, "/board/feed")["drafts"]
    clock.advance(minutes=4)
    # A quote tweet that only reacts: the story is the quoted post's, caught before any drafting call.
    fake.x_items = [_quote(2, "FNATICfan", 1, "RocketBullets", "HUGE 🚨🚨", "Fnatic sign Boaster")]
    fake.verdicts["x:2"] = {"subjects": [_person("Chronicle")]}       # even with other subjects
    run_tick(desk)
    assert _items(desk)["x:2"]["status"] == "duplicate" and _items(desk)["x:2"]["draftId"] == card["id"]
    assert len(fake.calls["write_draft"]) == 1
    # A quote with words of its own whose claim is the quoted post's: the written copy says so (source_url).
    clock.advance(minutes=4)
    fake.x_items = [_quote(3, "ValoUpdates", 1, "RocketBullets",
                           "Another big move this offseason for the European side, more to come soon",
                           "Fnatic sign Boaster")]
    fake.verdicts["x:3"] = {"subjects": [_person("Derke")]}
    fake.copies["x:3"] = {"source_url": "https://x.com/RocketBullets/status/1"}
    run_tick(desk)
    assert _items(desk)["x:3"]["status"] == "duplicate" and _items(desk)["x:3"]["draftId"] == card["id"]
    assert [d["id"] for d in board.get(desk, "/board/feed")["drafts"]] == [card["id"]]


def test_two_accounts_quoting_one_post_make_one_card(desk, fake, clock):
    from desk.tick import run_tick
    claim = "Please welcome Mike pho Panza as RRQ VALORANT's new Assistant Coach for 2027"
    fake.x_items = [_quote(1, "RocketBullets", 77, "teamrrqofficial", "pho to RRQ, the 4th change", claim)]
    fake.verdicts = {"x:1": {"kind": "COACH_CHANGE", "subjects": [_person("pho"), RRQ]}}
    fake.copies["x:1"] = {"source_url": "https://x.com/teamrrqofficial/status/77"}
    run_tick(desk)
    [card] = board.get(desk, "/board/feed")["drafts"]
    clock.advance(minutes=4)
    fake.x_items = [_quote(2, "VALO2ASIA", 77, "teamrrqofficial", "LET'S GO 🇮🇩", claim)]
    fake.verdicts["x:2"] = {"kind": "SIGNING", "subjects": [_person("Mike Panza")]}
    run_tick(desk)
    assert _items(desk)["x:2"]["status"] == "duplicate" and _items(desk)["x:2"]["draftId"] == card["id"]
    assert len(fake.calls["write_draft"]) == 1


def test_the_news_cfg_carries_the_accounts_that_make_a_quote_official(desk, fake):
    from desk.tick import run_tick
    fake.x_items = [fake.item(1, "RRQ sign pho")]
    run_tick(desk)
    acc = fake.calls["write_draft"][0]["official"]
    assert acc["teamrrqofficial"] == {"kind": "team", "team": "RRQ", "person": None, "names": ["RRQ", "Rex Regum Qeon"]}
    assert acc["phofps"]["kind"] == "person" and acc["phofps"]["person"] == "pho"
    assert acc["valorant"]["kind"] == "league"


def test_the_recent_cards_list_starts_from_the_drafts_after_a_deploy(desk, fake, clock):
    """The first card after a deploy (no "newsrecent" doc yet) still sees the cards made before it."""
    from desk import newslane
    from desk.tick import run_tick
    before = make_draft(desk, lane="news", caption="NEW 🚨: Xipto Esports 🇹🇭 are reportedly back in VCT Pacific.",
                        title="Xipto Esports back in VCT Pacific", subjects=XIPTO, itemKey="x:181")
    make_draft(desk, lane="news", via="lead", column="skipped", caption="a lead", subjects=XIPTO)
    make_draft(desk, lane="quote", category="quote", caption="a quote card", subjects=XIPTO)
    old = make_draft(desk, lane="news", caption="NEW 🚨: an old card", subjects=XIPTO)
    desk.store.mutate(DRAFTS, str(old["id"]), lambda d: {**d, "createdAt": iso(clock() - timedelta(hours=49))})
    assert desk.store.get("cache", newslane.RECENT_DOC) is None
    fake.x_items = [fake.item(1, "FNATIC sign Boaster", author="RocketBullets")]
    run_tick(desk)                       # an "update"-free, candidate-free story: no same-story call before it
    [new] = [d for d in desk.store.query(DRAFTS, []) if d.get("itemKey") == "x:1"]
    cards = newslane.recent_cards(desk, clock(), None)
    assert [c["id"] for c in cards] == [before["id"], new["id"]]
    assert cards[0]["names"] == ["b:xipto", "reg:pacific"] and cards[0]["src"] == "x:181"
    assert cards[0]["text"] == "Xipto Esports 🇹🇭 are reportedly back in VCT Pacific."


def test_who_a_story_is_compared_with():
    from desk import newslane
    cards = [{"id": 1, "names": ["b:xipto", "reg:pacific"], "at": "1", "src": "x:1"},
             {"id": 2, "names": ["reg:emea"], "at": "2", "src": "x:2"},
             {"id": 3, "names": [], "at": "3", "src": "x:3"},
             {"id": 4, "names": ["p:pho", "r:rex regum qeon"], "at": "4", "src": "x:4"},
             {"id": 5, "names": ["reg:emea"], "at": "5", "src": "rss:a"}]
    ids = lambda names, key="": [c["id"] for c in newslane.candidates(cards, names, item_key=key)]  # noqa: E731
    assert ids(["b:xipto"]) == [1]
    assert ids(["reg:emea"]) == [5, 2]                     # newest first; never the round-up card 3
    assert ids([]) == [5, 3, 2]                            # a round-up meets the region cards and the other round-ups
    assert ids(["p:pho"]) == [4]
    assert ids(["reg:emea"], "rss:a#2") == [2]             # the post's own cards are left out
    assert newslane.names_of([{"kind": "person", "name": "pho"}, {"kind": "team", "name": "Xipto Esports"}],
                             region="pacific") == ["p:pho", "b:xipto", "reg:pacific"]


SPIKE = ("VCT 2027 Kickoff: Regional matchups revealed\nRiot Games hosted a draw show to reveal the VCT 2027 Kickoff "
         "matchups across all regions.\nVCT 2027 Americas Kickoff matchups\nLEVIATÁN vs MIBR\n"
         "VCT 2027 EMEA Kickoff matchups\nFnatic vs BBL Esports\nVCT 2027 Pacific Kickoff matchups\n"
         "The Pacific LCQ runs December 17-20.")


def test_a_region_card_from_a_round_up_article_meets_the_league_s_own_post(clock):
    """14 Dec replay: THESPIKE's all-regions article named the Pacific LCQ, so its EMEA card was keyed as an LCQ
    story and vct_emea's "THE BERLIN KICKOFF UPPER BRACKET IS SET" became a second EMEA bracket card."""
    from desk import newslane
    now = clock()
    day = int(now.timestamp() // 86400)
    spike = {"key": "rss:a", "text": SPIKE, "author": "THESPIKE.GG"}
    emea = {**spike, "key": "rss:a#1", "focus": {"kind": "GAME_UPDATE", "region": "emea",
                                                  "action": "VCT EMEA Kickoff Berlin matchups and format revealed"}}
    americas = {**spike, "focus": {"kind": "GAME_UPDATE", "region": "americas"}}     # the main story: no action
    league = {"key": "x:9", "text": "THE BERLIN KICKOFF UPPER BRACKET IS SET. https://t.co/x", "author": "vct_emea"}
    keys = lambda it: [k for k in newslane.alias_keys("GAME_UPDATE", [], "", it, now, lookup=False)  # noqa: E731
                       if k.startswith("compday")]
    assert keys(emea) == keys(league) == [f"compday|emea|main|bracket|{day}"]
    assert keys(americas) == [f"compday|americas|main|bracket|{day}"]
    assert newslane.focus_scope(americas) == "VCT 2027 Kickoff: Regional matchups revealed"
    assert keys(spike) == []                     # the article itself is a round-up: no region key
