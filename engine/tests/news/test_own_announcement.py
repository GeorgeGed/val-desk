"""A team's (or player's, or league's) own announcement is confirmed news, even when a reporter quotes it.

Draft 180 (13-14 Dec 2026): @RocketBullets quoted RRQ's own post welcoming pho as assistant coach. Beta 1 held it
as "not a source the desk knows"; the round-1 fix (newslane.known_handles) let it through, and the live redraw at
01:56 UTC 14 Dec still came back "SOURCES 🚨: Rex Regum Qeon 🇮🇩 have reportedly appointed pho 🇺🇸 ... He is
reportedly one of four changes". The certainty rules (triage, gate 13) turned the team's own post into a report.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import requests

from desk import newslane
from news import draft, triage
from news._validate import check_event
from news.prompts import EVENT_PROPERTIES
from tests.news.conftest import ENGINE, FakeClaude
from tests.news.test_triage import verdict

NOW = datetime(2026, 12, 14, 1, 56, tzinfo=timezone.utc)
QUOTED = ("WELCOME TO THE KINGDOM, RRQ @phoFPS! \n\nPlease welcome Mike “pho” Panza as RRQ VALORANT's new Assistant "
          "Coach for 2027\n\nNew chapter. New ambitions. Let's make it count! 🖤💛\n\n#RRQ #VCTPACIFIC #RRQVALORANT "
          "https://t.co/vqb6OkJdmS")
# The real item (production ITEMS x:2132186719902687440), as the X intake stored it.
ITEM = {"key": "x:2132186719902687440", "lane": "x", "source_key": "x:RocketBullets", "author": "RocketBullets",
        "url": "https://x.com/RocketBullets/status/2132186719902687440", "posted_at": "2026-12-13T18:51:42.000Z",
        "text": ("All 4 RRQ 🇮🇩 changes:\n\n⬆️ autumn 🇦🇺 (from GE)\n⬆️ xavi8k 🇵🇭 (from GE)\n⬆️ Faded 🇺🇸 (from EG)\n"
                 "⬆️ pho 🇺🇸 (from EG)\n\nI’m noticing a pattern here 😭\n\nQuoting @teamrrqofficial on 2026-12-13 "
                 "(https://x.com/teamrrqofficial/status/2132007619179213299): " + QUOTED),
        "quoted": {"url": "https://x.com/teamrrqofficial/status/2132007619179213299", "at": "2026-12-13T07:00:01.000Z",
                   "text": QUOTED, "author": "teamrrqofficial"},
        "media": [], "is_reply": False, "is_retweet": False, "lang": "en"}
SRC = {"key": "x:RocketBullets", "kind": "x", "handle": "RocketBullets", "tier": "trusted_report", "on": True}
EVIDENCE = "Please welcome Mike “pho” Panza as RRQ VALORANT's new Assistant Coach for 2027"
LIVE_COPY = ("SOURCES 🚨: Rex Regum Qeon 🇮🇩 have reportedly appointed pho 🇺🇸 as their new assistant coach for 2027.\n\n"
             "He is reportedly one of four changes at the Indonesian side.\n\n[@teamrrqofficial]")
FIXED_COPY = "NEW 🚨: Rex Regum Qeon 🇮🇩 have appointed pho 🇺🇸 as their new assistant coach for 2027.\n\n[@teamrrqofficial]"
# George posts a confirmed story as fact, with no credit line and no full stop on the headline (19 Dec 2026).
HOUSE_COPY = "NEW 🚨: Rex Regum Qeon 🇮🇩 have appointed pho 🇺🇸 as their new assistant coach for 2027"


def recs() -> list[dict]:
    rows = json.loads((ENGINE / "data" / "sources.json").read_text())
    return [{**r, "key": r.get("id"), "kind": r.get("lane"), "on": r.get("enabled", True)} for r in rows]


def accounts(idx) -> dict:
    return newslane.official_accounts(recs(), idx)


def event(**over) -> dict:
    ev = {k: None for k in EVENT_PROPERTIES}
    ev.update({"is_news": True, "reject_reason": "none", "kind": "COACH_CHANGE", "person": "pho",
               "person_role": "assistant_coach", "team": "RRQ", "destination_team": None,
               "action": "appointed as assistant coach for 2027", "certainty": "reported", "evidence_quote": EVIDENCE,
               "background_names": [], "credited_sources": ["@teamrrqofficial"], "other_teams": [],
               "related_agents": [], "related_weapons": [], "more_events": [], "is_leak": False,
               "game_subject_type": "none"})
    ev.update(over)
    return ev


def gate(ev: dict, idx, *, item: dict = ITEM, src: dict = SRC, official: dict | None = None):
    body = item["text"]
    return check_event(ev, title="", body=body, tier=src["tier"], author=item["author"], lane="x", url=item["url"],
                       speaker=None, speaker_team=None, posted_at=item["posted_at"], now=NOW, blocked=[],
                       known_handles=newslane.known_handles(recs(), idx), official_accounts=official)


def test_the_round_1_fix_knows_rrq_s_own_account(seed_idx):
    """Gate 18: the claim is only in the quoted post; @teamrrqofficial is a known account, so nothing holds."""
    assert "teamrrqofficial" in newslane.known_handles(recs(), seed_idx)
    out = gate(event(), seed_idx)
    assert out["outcome"] == "continue", out["reason"]
    assert out["credited_sources"][0] == "@teamrrqofficial"


def test_rrq_s_own_announcement_quoted_by_a_reporter_is_confirmed(seed_idx):
    acc = accounts(seed_idx)
    assert acc["teamrrqofficial"]["kind"] == "team" and acc["teamrrqofficial"]["team"] == "RRQ"
    assert "Rex Regum Qeon" in acc["teamrrqofficial"]["names"]
    for said in ("reported", "confirmed"):         # whatever the model said, the team's own post is confirmed
        out = gate(event(certainty=said), seed_idx, official=acc)
        assert out["outcome"] == "continue" and out["certainty"] == "confirmed", (said, out)
        assert out["certainty_note"] == "@teamrrqofficial's own announcement, quoted by @RocketBullets"
    # Without the accounts table the old rule stands: a reporter's post is reported.
    assert gate(event(certainty="confirmed"), seed_idx)["certainty"] == "reported"
    # A claim in the reporter's own words stays the reporter's: autumn's move is not in RRQ's quoted post.
    autumn = event(kind="SIGNING", person="autumn", person_role="player", evidence_quote="autumn 🇦🇺 (from GE)",
                   action="joins from Global Esports")
    assert gate(autumn, seed_idx, official=acc)["certainty"] == "reported"
    # A rumour stays a rumour.
    assert gate(event(certainty="rumour"), seed_idx, official=acc)["certainty"] == "reported"


def test_triage_keeps_the_team_s_own_announcement_confirmed(seed_idx):
    acc = accounts(seed_idx)
    raw = verdict(ITEM["key"], kind="COACH_CHANGE", certainty="reported", person="pho", team="RRQ", score=70)
    v = triage.finish_verdict(raw, ITEM, SRC, seed_idx, 40, acc)
    assert v["certainty"] == "confirmed" and "quotes @teamrrqofficial's own announcement" in v["reason"]
    # The same post without the table, as main scored it on 13 Dec: reported.
    assert triage.finish_verdict(raw, ITEM, SRC, seed_idx, 40)["certainty"] == "reported"


def test_whose_account_counts(seed_idx):
    acc = accounts(seed_idx)

    def quoting(author: str, text: str, own: str = "Big news", **ev) -> str:
        item = dict(ITEM, text=f"{own}\n\nQuoting @{author} on 2026-12-13 (https://x.com/{author}/status/1): {text}",
                    quoted={"author": author, "text": text, "url": f"https://x.com/{author}/status/1"})
        out = gate(event(evidence_quote=text, **ev), seed_idx, item=item, official=acc)
        assert out["outcome"] == "continue", out["reason"]
        return out["certainty"]

    # The person's own account announcing their own move (pho's staff account).
    assert quoting("phoFPS", "Excited to join RRQ as assistant coach for 2027", own="pho to RRQ") == "confirmed"
    # A league account announcing anything.
    assert quoting("vctpacific", "Mike pho Panza joins RRQ as assistant coach", ) == "confirmed"
    # A teammate saying goodbye or welcome is not the person's own announcement.
    assert quoting("Jemkin1", "Welcome to RRQ pho, our assistant coach for 2027") == "reported"
    # Another team's account is not RRQ's.
    assert quoting("100Thieves", "pho joins RRQ as assistant coach for 2027") == "reported"
    # Game news has its own rule (announced vs leaked).
    assert quoting("VALORANT", "Patch 12.0 is live", kind="GAME_UPDATE", person=None, team=None,
                   game_subject="Patch 12.0") == "reported"


def test_the_live_redraw_comes_back_new_and_confirmed(monkeypatch, seed_idx):
    """The live copy of 14 Dec 01:56 UTC, run through the desk: the opener is fixed for free, "reportedly" on a
    confirmed story is a problem, and the one rewrite is told the story is confirmed."""
    acc = accounts(seed_idx)
    ans = event(certainty="reported")
    ans.update({"tweet": LIVE_COPY, "card_kicker": "REPORT", "card_subject": "PHO", "card_verdict": "JOINS RRQ",
                "headline": "RRQ appoint pho as assistant coach", "title": "RRQ appoint pho as assistant coach",
                "label": "REPORT", "photo_subject": "pho", "second_subject": "Rex Regum Qeon", "credits": []})
    fake = FakeClaude(draft_story=[ans], rewrite_copy=[{"tweet": FIXED_COPY, "card_kicker": "OFFICIAL",
                                                       "card_subject": "PHO", "card_verdict": "JOINS RRQ AS COACH",
                                                       "headline": "", "title": ""}])
    monkeypatch.setattr(requests, "post", fake)
    v = triage.finish_verdict(verdict(ITEM["key"], kind="COACH_CHANGE", certainty="confirmed", person="pho",
                                      team="RRQ", score=70), ITEM, SRC, seed_idx, 40, acc)
    cfg = {"draft_model": "claude-sonnet-5-5", "cap_usd": 5.0, "spent_today": 0.0, "draft_min_score": 40,
           "blocked": [], "account_handle": "PolymarketVAL", "official_accounts": acc}
    copy, _spend, _errors = draft.write_draft("k", ITEM, verdict=v, idx=seed_idx, cfg=cfg, source=SRC, now=NOW,
                                              known_handles=newslane.known_handles(recs(), seed_idx))
    assert fake.calls[0]["user"]["triage"]["certainty"] == "confirmed"
    assert fake.tools() == ["draft_story", "rewrite_copy"]
    told = fake.calls[1]["user"]
    assert told["event"]["certainty"] == "confirmed" and told["opener"] == "NEW 🚨:"
    assert "confirmed story is worded as reported" in told["problems"]
    assert copy["hold_reason"] == "", copy["checks"]
    assert copy["caption"] == HOUSE_COPY and "reportedly" not in copy["caption"]
    assert "credit line [@teamrrqofficial] removed" in copy["checks"]
    assert copy["certainty"] == "confirmed" and copy["label"] == "OFFICIAL"
    assert copy["source_reply"] == ""


# ── two people with one name (14 Dec replay: "Autumn 🇰🇷 ... arrived from GE") ──
RRQ_CHANGES = ("All 4 RRQ 🇮🇩 changes:\n\n⬆️ autumn 🇦🇺 (from GE)\n⬆️ xavi8k 🇵🇭 (from GE)\n⬆️ Faded 🇺🇸 (from EG)\n"
               "⬆️ pho 🇺🇸 (from EG)")


def test_the_post_decides_between_two_people_with_one_name(seed_idx):
    from news.roster import find_person
    assert find_person("Autumn", seed_idx)["team_code"] == "EDG"               # no post: the first row, as before
    assert find_person("Autumn", seed_idx, RRQ_CHANGES)["flag"] == "🇦🇺"      # the flag the post writes
    assert find_person("autumn", seed_idx, "EDG part ways with head coach Autumn")["flag"] == "🇰🇷"   # the team named
    assert find_person("xavi8k", seed_idx, RRQ_CHANGES)["team_code"] == "GE"   # one person by the name: unchanged
    # RRQ's own welcome post writes neither flag nor team beside the name, but his full name and his account.
    welcome = ("From former opponent to fellow mate. 🇦🇺 Kale \"Autumn\" Dunne officially joins RRQ VALORANT for our "
               "next chapter. Welcome to the Kingdom, mate! @autumnfps")
    assert find_person("Autumn", seed_idx, welcome)["flag"] == "🇦🇺"
    assert find_person("Autumn", seed_idx, "Welcome @autumnfps")["flag"] == "🇦🇺"
    assert find_person("Autumn", seed_idx, "Kale Dunne joins RRQ")["flag"] == "🇦🇺"
    assert find_person("Autumn", seed_idx, "Yoon Eu-teum stays at EDG")["flag"] == "🇰🇷"


def test_background_names_take_the_flag_of_the_right_person(seed_idx):
    from news._resolve import resolve
    ev = {"is_news": True, "kind": "COACH_CHANGE", "person": "pho", "team": "RRQ", "action": "assistant coach",
          "certainty": "confirmed", "evidence_quote": "pho"}
    out = resolve(ev, body=RRQ_CHANGES, idx=seed_idx, certainty="confirmed", tier="official", lane="x",
                  source_key="x:teamrrqofficial", author="teamrrqofficial", speaker_team=None, credited=[],
                  background_names=["Autumn", "xavi8k", "Faded"])
    assert "autumn 🇦🇺" in out["extra_names_with_flags"]
    assert not any("🇰🇷" in n for n in out["extra_names_with_flags"])


SEN_MARTEEN = ("Rob Moore 🇺🇸 reveals he tried to get marteen 🇨🇿 first:\n\nRob: \"When the season ended, do you know who "
               "the first person we reached out to in the world to join our team? … It is the person who was rated "
               "number one in EMEA on VLR. And do you know that person was? [marteen].\"\n\nCan you imagine a world "
               "with SEN marteen 🇨🇿?")


def test_a_team_named_by_its_code_or_its_account_is_named(seed_idx):
    """18 Dec 2026: three holds said "team is not named in the post" for a post that names the team by its code or
    its X account: RocketBullets' "SEN marteen" (462, Sentinels; George posted the story by hand), "TL snatch
    victory" (490, Team Liquid) and "Team: @EDG_Edward (now @TraceEsports_)" (480). A team the post does not name
    at all still holds, and without the accounts table the check is as before."""
    from news._validate import team_named
    acc = accounts(seed_idx)
    item = {**ITEM, "text": SEN_MARTEEN, "quoted": None}
    ev = event(kind="REPORT", person="marteen", person_role=None, team="Sentinels", credited_sources=[],
               action="tried to sign marteen first", evidence_quote="Can you imagine a world with SEN marteen")
    assert gate(ev, seed_idx, item=item, official=acc)["reason"] != "team is not named in the post"
    assert gate(ev, seed_idx, item=item)["reason"] == "team is not named in the post"
    assert team_named("TL snatch victory from the jaws of defeat BOTH maps", "Team Liquid", acc)
    for team in ("EDward Gaming", "EDG", "Trace Esports"):                # the accounts @EDG_Edward, @TraceEsports_
        assert team_named("Team: @EDG_Edward (now @TraceEsports_)", team, acc), team
    assert not team_named("TL snatch victory from the jaws of defeat BOTH maps", "Sentinels", acc)
