"""draft.py: one draft call, the gates and copy checks, at most one rewrite, holds never drops."""
from __future__ import annotations

from datetime import datetime, timezone

import requests

from news import claude, draft
from news.prompts import DRAFT_SYSTEM, EVENT_PROPERTIES
from tests.news.conftest import VEQAJ_EVENT, VEQAJ_POST, FakeClaude, FakeResponse

NOW = datetime(2026, 9, 13, 15, 0, tzinfo=timezone.utc)
CFG = {"draft_model": "claude-sonnet-5-5", "cap_usd": 5.0, "spent_today": 0.0, "draft_min_score": 55,
       "blocked": [], "account_handle": "PolymarketVAL"}
GOOD = "NEW 🚨: FNATIC 🇪🇺 have moved Veqaj 🇫🇷 to their inactive roster"   # house style: no full stop
FNC_SRC = {"key": "x:FNATIC", "kind": "x", "handle": "FNATIC", "tier": "official"}
FNC_ITEM = {"key": "x:2001", "lane": "x", "source_key": "x:FNATIC", "author": "FNATIC",
            "url": "https://x.com/FNATIC/status/2001", "text": "FNATIC: " + VEQAJ_POST,
            "posted_at": "2026-09-13T14:00:00.000Z", "media": []}
VERDICT = {"key": "x:2001", "is_news": True, "reject_reason": "none", "category": "roster", "kind": "INACTIVE",
           "certainty": "confirmed", "rumor": False, "score": 82, "reason": "official roster move",
           "subjects": [{"kind": "person", "name": "Veqaj"}, {"kind": "team", "name": "FNATIC"}]}


def answer(tweet=GOOD, **over):
    ev = {k: None for k in EVENT_PROPERTIES}
    ev.update(VEQAJ_EVENT)
    ev.update({"background_names": [], "credited_sources": [], "other_teams": [], "related_agents": [],
               "related_weapons": [], "more_events": [], "is_leak": False, "game_subject_type": "none"})
    ev.update({"tweet": tweet, "card_kicker": "OFFICIAL", "card_subject": "VEQAJ",
               "card_verdict": "MOVES TO INACTIVE ROSTER", "headline": "FNATIC move Veqaj to the inactive roster",
               "title": "Veqaj moves to FNATIC's inactive roster", "label": "OFFICIAL", "photo_subject": "Veqaj",
               "second_subject": "FNATIC", "credits": []})
    ev.update(over)
    return ev


def run(monkeypatch, idx, fake, **kw):
    monkeypatch.setattr(requests, "post", fake)
    args = dict(verdict=VERDICT, idx=idx, cfg=CFG, source=FNC_SRC, now=NOW, known_handles=["FNATIC"])
    args.update(kw)
    item = args.pop("item", FNC_ITEM)
    return draft.write_draft("k", item, **args)


def test_good_copy_ships_without_a_rewrite(monkeypatch, n8n_idx):
    fake = FakeClaude(draft_story=[answer()])
    copy, spend, errors = run(monkeypatch, n8n_idx, fake)
    assert fake.tools() == ["draft_story"] and errors == []
    body = fake.calls[0]["body"]
    assert body["system"][0]["text"] == DRAFT_SYSTEM and body["system"][0]["cache_control"] == {"type": "ephemeral"}
    sent = fake.calls[0]["user"]
    assert sent["opener"] == "NEW 🚨:" and sent["names_with_flags"] == ["FNATIC 🇪🇺", "Veqaj 🇫🇷"]
    assert sent["source"] == "@FNATIC" and sent["source_tier"] == "official" and sent["banned_phrases"] == []
    assert copy["caption"] == GOOD and copy["hold_reason"] == "" and copy["checks"] == []
    assert copy["label"] == "OFFICIAL" and copy["category"] == "roster" and copy["kind"] == "INACTIVE"
    assert copy["certainty"] == "confirmed" and copy["source_reply"] == ""
    assert copy["market_line"] == "Predict roster moves: polymarket.com/esports/valorant/props"
    assert copy["market_url"] == "https://polymarket.com/esports/valorant/props"
    assert copy["event_key"].startswith("roster_out|veqaj|") and copy["event_key"] in copy["dedupe_keys"]
    assert (copy["photo_subject"], copy["second_subject"]) == ("Veqaj", "FNATIC")
    assert copy["names_with_flags"] == ["FNATIC 🇪🇺", "Veqaj 🇫🇷"]
    assert copy["source_url"] == "https://x.com/FNATIC/status/2001"
    assert copy["headline"] == "FNATIC move Veqaj to the inactive roster" and len(copy["title"]) <= 60
    assert spend == [{"purpose": "draft", "usd": claude.estimate_usd("claude-sonnet-5-5", {
        "input_tokens": 1000, "output_tokens": 200, "cache_read_input_tokens": 4000}), "n": 1}]


def test_one_rewrite_with_the_problems_and_banned_phrases(monkeypatch, n8n_idx):
    lifted = "NEW 🚨: FNATIC 🇪🇺 and Veqaj 🇫🇷: after discussions with Veqaj we have decided to move him to the inactive roster."
    fake = FakeClaude(draft_story=[answer(lifted)], rewrite_copy=[{"tweet": GOOD, "card_kicker": "OFFICIAL",
                                                                    "card_subject": "VEQAJ", "card_verdict": "MOVES TO INACTIVE ROSTER",
                                                                    "headline": "h2", "title": "t2"}])
    copy, spend, errors = run(monkeypatch, n8n_idx, fake)
    assert fake.tools() == ["draft_story", "rewrite_copy"]
    sent = fake.calls[1]["user"]
    assert sent["previous_tweet"] == lifted.rstrip(".") and any("first person" in p for p in sent["problems"])
    assert sent["banned_phrases"][0] == "we" and "we have decided to move him to the" in sent["banned_phrases"]
    assert copy["caption"] == GOOD and copy["hold_reason"] == ""
    assert copy["checks"][0].startswith("rewritten once: copy is written in the first person")
    assert copy["headline"] == "h2" and [s["purpose"] for s in spend] == ["draft", "draft"]


def test_still_failing_after_one_rewrite_is_held_not_dropped(monkeypatch, n8n_idx):
    bad = "NEW 🚨: FNATIC have moved Veqaj to their inactive roster"
    fake = FakeClaude(draft_story=[answer(bad)], rewrite_copy=[{"tweet": bad, "card_kicker": "", "card_subject": "",
                                                                 "card_verdict": "", "headline": "", "title": ""}])
    copy, _spend, _errors = run(monkeypatch, n8n_idx, fake)
    assert len(fake.calls) == 2, "never a second rewrite"
    assert copy["caption"] == bad
    assert copy["hold_reason"] == 'copy still fails after one rewrite: copy is missing "FNATIC 🇪🇺"; copy is missing "Veqaj 🇫🇷"'


def test_a_failed_gate_holds_without_a_rewrite(monkeypatch, n8n_idx):
    item = dict(FNC_ITEM, author="Sentinels", source_key="x:Sentinels", text="Sentinels have benched NoFlag")
    src = {"key": "x:Sentinels", "kind": "x", "handle": "Sentinels", "tier": "official"}
    ans = answer("NEW 🚨: Sentinels 🇺🇸 have benched NoFlag.", kind="BENCH", person="NoFlag", team="Sentinels",
                 action="benched", evidence_quote="Sentinels have benched NoFlag")
    fake = FakeClaude(draft_story=[ans])
    copy, _spend, _errors = run(monkeypatch, n8n_idx, fake, item=item, source=src, verdict=None, known_handles=None)
    assert fake.tools() == ["draft_story"]
    assert "verified flag" in copy["hold_reason"] and copy["caption"]


def test_a_failed_draft_call_still_returns_a_held_draft(monkeypatch, n8n_idx):
    monkeypatch.setattr(claude, "_sleep", lambda s: None)
    err = FakeResponse(529, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}})
    fake = FakeClaude(draft_story=[err, err])
    copy, spend, errors = run(monkeypatch, n8n_idx, fake)
    assert copy["caption"] == "" and copy["hold_reason"].startswith("draft call failed: draft: HTTP 529 overloaded_error")
    assert copy["headline"].startswith("FNATIC: After discussions with Veqaj") and copy["kind"] == "INACTIVE"
    assert copy["market_line"].startswith("Predict roster moves") and spend == [] and errors


def test_reported_story_from_a_trusted_desk(monkeypatch, n8n_idx):
    item = {"key": "x:3001", "lane": "x", "source_key": "x:valohabercisi", "author": "valohabercisi",
            "url": "https://x.com/valohabercisi/status/3001", "text": "[LEAK] FNATIC decided to not continue with Veqaj",
            "posted_at": "2026-09-13T14:00:00.000Z"}
    src = {"key": "x:valohabercisi", "kind": "x", "handle": "valohabercisi", "tier": "trusted_report"}
    # The model still opens with the retired "SOURCES 🚨:": the desk swaps in "NEW 🚨:" without a rewrite call,
    # and the story still reads as reported ("reportedly", the [@source] line).
    tweet = "SOURCES 🚨: FNATIC 🇪🇺 are reportedly set to part ways with Veqaj 🇫🇷.\n\n[@valohabercisi]"
    ans = answer(tweet, kind="DEPARTURE", certainty="confirmed", action="parting ways",
                 evidence_quote="FNATIC decided to not continue with Veqaj", card_kicker="REPORT",
                 card_verdict="SET TO PART WAYS")
    fake = FakeClaude(draft_story=[ans])
    copy, _spend, _errors = run(monkeypatch, n8n_idx, fake, item=item, source=src, verdict=None, known_handles=None)
    assert copy["hold_reason"] == "", copy["checks"]
    assert fake.tools() == ["draft_story"]
    assert copy["certainty"] == "reported" and copy["label"] == "REPORT"
    assert copy["event"]["opener"] == "NEW 🚨:"
    assert copy["source_reply"] == "[@valohabercisi]"
    assert copy["caption"] == "NEW 🚨: FNATIC 🇪🇺 are reportedly set to part ways with Veqaj 🇫🇷\n\n[@valohabercisi]"
    assert 'opener "SOURCES 🚨:" replaced by "NEW 🚨:"' in copy["checks"]


def test_redraw_with_a_note_and_the_cap(monkeypatch, n8n_idx):
    fake = FakeClaude(draft_story=[answer()])
    copy, spend, _ = run(monkeypatch, n8n_idx, fake, note="shorter please", previous={"caption": "old", "title": "t"})
    assert fake.calls[0]["user"]["editor_note"] == "shorter please"
    assert fake.calls[0]["user"]["previous"] == {"tweet": "old", "title": "t"}
    assert spend[0]["purpose"] == "redraw"
    fake = FakeClaude()
    copy, spend, errors = run(monkeypatch, n8n_idx, fake, cfg=dict(CFG, spent_today=9.0))
    assert fake.calls == [] and "daily Claude cap reached" in copy["hold_reason"]


def test_alternative_captions_pass_the_same_checks(monkeypatch, n8n_idx):
    fake = FakeClaude(draft_story=[answer()])
    copy, _, _ = run(monkeypatch, n8n_idx, fake)
    alt_ok = "NEW 🚨: Veqaj 🇫🇷 has been moved to the inactive roster by FNATIC 🇪🇺"
    fake = FakeClaude(alternative_captions=[{"captions": [alt_ok, "NEW 🚨: Veqaj moves to inactive."]}])
    monkeypatch.setattr(requests, "post", fake)
    alts, spend, errors = draft.write_alts("k", copy, FNC_ITEM, idx=n8n_idx, cfg=CFG)
    assert alts == [alt_ok] and spend[0]["purpose"] == "alts"
    assert errors and errors[0]["error"].startswith("alts: dropped one caption")
    assert fake.calls[0]["user"]["current_tweet"] == GOOD


# ── one team's moves for several people (14 Dec: drafts 264-270, Fire Flux's six cards) ──
FF_POST = ("🇹🇷 Fire Flux, TESFED VALORANT turnuvasında mücadele edecek REIGNITED kadrosuyla anlaştı.\n\n"
           "🇹🇷 baha\n🇹🇷 deminatiX\n🇹🇷 dRKY\n🇹🇷 Nyanist\n🇹🇷 b0nasera\n\n🇹🇷 Gen1us (HC)\n\n"
           "🔗 @kuulvibes https://t.co/V92WYyo3gZ")
FF_SRC = {"key": "x:2COX1NUT", "kind": "x", "handle": "2COX1NUT", "tier": "trusted_report"}
FF_SIX = ["baha", "deminatiX", "dRKY", "Nyanist", "b0nasera", "Gen1us"]
FF_ITEM = {"key": "x:2132233956409881012", "lane": "x", "source_key": "x:2COX1NUT", "author": "2COX1NUT",
           "url": "https://x.com/2COX1NUT/status/2132233956409881012", "text": FF_POST,
           "posted_at": "2026-12-13T21:59:24.000Z", "media": [], "people": FF_SIX}
FF_VERDICT = {"key": FF_ITEM["key"], "is_news": True, "reject_reason": "none", "category": "roster",
              "kind": "SIGNING", "certainty": "reported", "rumor": False, "score": 60, "reason": "roster pickup",
              "subjects": [{"kind": "person", "name": "baha"}, {"kind": "team", "name": "Fire Flux"}]}
FF_TWEET = ("NEW 🚨: Fire Flux 🇹🇷 have reportedly signed the REIGNITED roster for the TESFED Turkey Cup\n\n"
            "The roster is baha 🇹🇷, deminatiX 🇹🇷, dRKY 🇹🇷, Nyanist 🇹🇷 and b0nasera 🇹🇷, with Gen1us 🇹🇷 as "
            "head coach.\n\n[@2COX1NUT]")


def ff_answer(tweet=FF_TWEET):
    return answer(tweet, kind="SIGNING", person="baha", person_role="player", team="Fire Flux",
                  action="signed with the REIGNITED roster", certainty="reported",
                  evidence_quote="Fire Flux, TESFED VALORANT turnuvasında mücadele edecek REIGNITED kadrosuyla anlaştı",
                  background_names=["deminatiX", "dRKY"], card_subject="FIRE FLUX", photo_subject="baha",
                  second_subject="Fire Flux", label="REPORT", card_kicker="REPORT")


def test_one_team_s_roster_card_names_everyone_with_their_flags(monkeypatch, n8n_idx):
    fake = FakeClaude(draft_story=[ff_answer()])
    copy, _spend, errors = run(monkeypatch, n8n_idx, fake, item=FF_ITEM, verdict=FF_VERDICT, source=FF_SRC,
                               known_handles=["2COX1NUT", "kuulvibes"],
                               now=datetime(2026, 12, 14, 3, 26, tzinfo=timezone.utc))
    sent = fake.calls[0]["user"]
    assert sent["people"] == [f"{n} 🇹🇷" for n in FF_SIX] and sent["people_note"] == draft.PEOPLE_NOTE
    assert sent["names_with_flags"] == ["Fire Flux 🇹🇷", "baha 🇹🇷"]
    assert sent["extra_names_with_flags"] == [f"{n} 🇹🇷" for n in FF_SIX[1:]]
    assert errors == [] and fake.tools() == ["draft_story"], copy["checks"]
    assert copy["caption"] == FF_TWEET and copy["hold_reason"] == "", copy["checks"]
    # One person's card is told nothing new: its request is the same as before.
    fake = FakeClaude(draft_story=[answer()])
    run(monkeypatch, n8n_idx, fake)
    assert "people" not in fake.calls[0]["user"] and fake.calls[0]["user"]["extra_names_with_flags"] == []
    assert draft.card_people({"people": ["baha"]}) == [] and draft.card_people({"focus": {"people": ["a", "b"]}}) == [
        "a", "b"]


def test_a_roster_name_without_its_flag_is_rewritten_and_one_with_no_flag_holds(monkeypatch, n8n_idx):
    no_flag = FF_TWEET.replace("dRKY 🇹🇷", "dRKY")
    fake = FakeClaude(draft_story=[ff_answer(no_flag)], rewrite_copy=[{"tweet": no_flag, "card_kicker": "REPORT",
                                                                     "card_subject": "FIRE FLUX", "card_verdict": "",
                                                                     "headline": "", "title": ""}])
    copy, _spend, _errors = run(monkeypatch, n8n_idx, fake, item=FF_ITEM, verdict=FF_VERDICT, source=FF_SRC,
                                known_handles=["2COX1NUT"], now=datetime(2026, 12, 14, 3, 26, tzinfo=timezone.utc))
    told = fake.calls[1]["user"]
    assert '"dRKY" is missing its flag' in told["problems"]
    assert told["people"] == [f"{n} 🇹🇷" for n in FF_SIX] and "dRKY 🇹🇷" in told["extra_names_with_flags"]
    assert copy["hold_reason"].startswith("copy still fails after one rewrite")
    # The post gives Nyanist no flag and the roster has none: never guessed, so a card naming him holds.
    post = FF_POST.replace("🇹🇷 Nyanist", "Nyanist")
    tweet = FF_TWEET.replace("Nyanist 🇹🇷", "Nyanist")
    fake = FakeClaude(draft_story=[ff_answer(tweet)])
    copy, _spend, _errors = run(monkeypatch, n8n_idx, fake, item={**FF_ITEM, "text": post}, verdict=FF_VERDICT,
                                source=FF_SRC, known_handles=["2COX1NUT"],
                                now=datetime(2026, 12, 14, 3, 26, tzinfo=timezone.utc))
    assert "Nyanist" in fake.calls[0]["user"]["people"]
    assert "Nyanist" not in " ".join(fake.calls[0]["user"]["extra_names_with_flags"])
    assert copy["hold_reason"] == "Nyanist has no verified flag in roster_people and the post writes none"
    # A card that leaves someone out says so in its checks.
    fake = FakeClaude(draft_story=[ff_answer(FF_TWEET.replace("dRKY 🇹🇷, ", ""))])
    copy, _spend, _errors = run(monkeypatch, n8n_idx, fake, item=FF_ITEM, verdict=FF_VERDICT, source=FF_SRC,
                                known_handles=["2COX1NUT"], now=datetime(2026, 12, 14, 3, 26, tzinfo=timezone.utc))
    assert "people left out: dRKY" in copy["checks"] and copy["hold_reason"] == ""
