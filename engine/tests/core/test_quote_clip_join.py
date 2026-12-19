"""One card per clip through the tick (intake phase 8; desk/relayquotes.py, news/relayquote.py same_clip).

17 Dec 2026: erafps relayed lukxo on SEN canezerra at 22:32 UTC, a two-sentence excerpt ("original clip from
@LevialorantBR"), and RocketBullets a longer excerpt of the same clip 42 minutes later (quoting LevialorantBR's post).
The phase-7 replay made two Quotes cards of it, #11 and #12. Now the second relay joins the first card, and the card
takes the longer excerpt. The posts are the real ones, moved to the test clock's day."""
from __future__ import annotations

import re

import news.relayquote
import news.roster
from desk.drafts import get_draft, get_extras, mutate_draft
from desk.relayquotes import RECENT_DOC
from desk.store import CACHE, DRAFTS, ITEMS
from desk.tick import run_tick
from tests.core.test_relayed_quotes import QUOTE_VERDICT, REAL_INDEX

ERAFPS = ('Lukxos 🇧🇷 opinion on Canezerra 🇺🇸\n\n"Dude, I hate this guy. Congrats to the team that put him in pro '
          'play."\n\noriginal clip from @LevialorantBR https://t.co/NZRo45bfKw')
QUOTED = "LUKXO sobre SEN Canezerra\n\nLEV x SEN vai ser interessante 👀 https://t.co/x7lqmj6BPs"
CLIP_POST = "https://x.com/LevialorantBR/status/2133633328029044899"
ROCKET = ('lukxo 🇧🇷 on SEN canezerra 🇺🇸 :\n\n"Makes sense. But I think this... I\'m a Canezerra hater. [unclear] I\'m '
          "a hater, I'm a hater. The team I most want to face is them, because I'm going to trash-talk this guy so "
          "much. Like, man, I hate this guy. Congrats to the team that put him in competitive. Congrats. I'm going to "
          'trash-talk everything. I hate this guy."\n\nshaW: "Has he annoyed you a lot in ranked?"\n\n"A lot. This guy '
          'is an animal, bro. He plays just like [name unclear]. He plays just like [name unclear].."\n\nWho do you '
          "think canezerra 🇺🇸 plays like? sinatraa 🇺🇸?\n\nclip via @LevialorantBR\n\nQuoting @LevialorantBR on "
          f"2026-12-13 ({CLIP_POST}): {QUOTED}")
ERAFPS_CHOICE = {"usable": True, "reason": "the burn", "speaker": "Lukxos", "passage": 1, "first": 1, "last": 2,
                 "topic": "on Canezerra", "source": "@LevialorantBR"}
ROCKET_CHOICE = {"usable": True, "reason": "the burn in full", "speaker": "lukxo", "passage": 1, "first": 4,
                 "last": 9, "topic": "on SEN's canezerra", "source": "@LevialorantBR"}
LONG = "The team I most want to face is them, because I'm going to trash-talk this guy so much."


def _writer(monkeypatch, answers: dict) -> list[str]:
    """The quote writer's answers by the relay that posted (the prompt's "POST by @..."); the authors it was asked."""
    asked: list[str] = []
    monkeypatch.setattr(news.roster, "build_roster_index", REAL_INDEX)

    def fake_call(api_key, *, model, system, user, tool, max_tokens, **kw):
        who = re.search(r"POST by @(\w+)", user).group(1)
        asked.append(who)
        return dict(answers[who]), {"usd": 0.006, "input_tokens": 1500, "output_tokens": 120, "model": model}
    monkeypatch.setattr(news.relayquote, "call_tool", fake_call)
    return asked


def _erafps(fake, n=1, posted="2026-12-13T11:20:00.000Z", text=ERAFPS):
    it = fake.item(n, text, author="erafps", source_key="x:erafps", posted_at=posted)
    it["media"] = ["https://pbs.twimg.com/amplify_video_thumb/2133691397605851136/img/Lk5s2XcAg3yLFlPo.jpg"]
    fake.verdicts[it["key"]] = {**QUOTE_VERDICT, "person": "Lukxos"}
    return it


def _rocket(fake, n=2, posted="2026-12-13T12:02:00.000Z", text=ROCKET, quoted=True):
    it = fake.item(n, text, author="RocketBullets", source_key="x:RocketBullets", posted_at=posted)
    it["media"] = ["https://pbs.twimg.com/amplify_video_thumb/2133632897512792064/img/Q5JKfoefgWdsoyCZ.jpg"]
    if quoted:
        it["quoted"] = {"text": QUOTED, "url": CLIP_POST, "author": "LevialorantBR", "at": "2026-12-13T07:40:01.000Z"}
    fake.verdicts[it["key"]] = dict(QUOTE_VERDICT)
    return it


def _quote_cards(desk) -> list[dict]:
    return [d for d in desk.store.query(DRAFTS) if d.get("lane") == "quotes"]


def test_two_relays_of_one_clip_make_one_card_with_the_longer_excerpt(desk, fake, clock, monkeypatch):
    asked = _writer(monkeypatch, {"erafps": ERAFPS_CHOICE, "RocketBullets": ROCKET_CHOICE})
    fake.x_items = [_erafps(fake)]
    run_tick(desk)
    [card] = _quote_cards(desk)
    assert card["caption"].startswith("🎙️ LEV Lukxo 🇧🇷 on Canezerra:\n\n\"Dude, I hate this guy.")
    assert desk.store.get(CACHE, RECENT_DOC)["cards"][0]["speaker"] == "lukxo"
    clock.advance(minutes=42)
    fake.x_items = [_rocket(fake)]
    out = run_tick(desk)
    assert asked == ["erafps", "RocketBullets"] and out["duplicates"] == 1
    [d] = _quote_cards(desk)                                  # still one card: RocketBullets joined erafps' card
    assert d["id"] == card["id"] and d["viaAccount"] == "RocketBullets" and d["itemKey"] == "x:2"
    assert d["caption"] == (f"🎙️ LEV Lukxo 🇧🇷 on SEN's canezerra:\n\n\"{LONG}\n\nLike, man, I hate this guy.\n\n"
                            "Congrats to the team that put him in competitive.\n\nCongrats.\n\nI'm going to trash-talk "
                            "everything.\n\nI hate this guy.\"\n\n[@LevialorantBR, Dec 13]")
    assert d["quoteFull"] == d["caption"] and d["column"] == "unsorted" and not d["holdReason"] and d["rev"] == 2
    assert [s["url"] for s in d["sources"]] == ["https://x.com/erafps/status/1", CLIP_POST,
                                                "https://x.com/RocketBullets/status/2"]
    row = desk.store.get(ITEMS, "x:2")
    assert row["status"] == "duplicate" and row["draftId"] == d["id"]
    assert row["reason"] == f"Same clip as #{d['id']} (the same words, 12 in a row): LEV Lukxo 🇧🇷 on SEN's canezerra"
    assert get_extras(desk, d["id"])["item"]["key"] == "x:2"          # the card's words are RocketBullets' post now
    assert desk.store.get(ITEMS, "x:1")["status"] == "drafted"
    # RocketBullets posted it again 2 and 14 minutes later: the repost joins through the claim, at no cost
    clock.advance(minutes=3)
    fake.x_items = [_rocket(fake, n=3, posted="2026-12-13T12:04:30.000Z")]
    run_tick(desk)
    assert asked == ["erafps", "RocketBullets"] and len(_quote_cards(desk)) == 1
    assert desk.store.get(ITEMS, "x:3")["reason"] == f"Same quote as #{d['id']}: LEV Lukxo 🇧🇷 on SEN's canezerra"


def test_a_shorter_excerpt_of_the_clip_joins_before_any_model_call(desk, fake, clock, monkeypatch):
    asked = _writer(monkeypatch, {"erafps": ERAFPS_CHOICE, "RocketBullets": ROCKET_CHOICE})
    fake.x_items = [_rocket(fake, posted="2026-12-13T11:30:00.000Z")]
    run_tick(desk)
    clock.advance(minutes=10)
    fake.x_items = [_erafps(fake, posted="2026-12-13T11:40:00.000Z")]
    run_tick(desk)
    assert asked == ["RocketBullets"]                         # erafps' 15 words cannot beat a 43-word card
    [d] = _quote_cards(desk)
    assert d["viaAccount"] == "RocketBullets" and d["caption"].startswith("🎙️ LEV Lukxo 🇧🇷 on SEN's canezerra:")
    assert d["sources"][-1]["url"] == "https://x.com/erafps/status/1"
    row = desk.store.get(ITEMS, "x:1")
    assert row["status"] == "duplicate" and row["draftId"] == d["id"] and "foldedCaption" not in row


def test_a_card_george_has_touched_keeps_its_words(desk, fake, clock, monkeypatch):
    asked = _writer(monkeypatch, {"erafps": ERAFPS_CHOICE, "RocketBullets": ROCKET_CHOICE})
    fake.x_items = [_erafps(fake)]
    run_tick(desk)
    [card] = _quote_cards(desk)
    mutate_draft(desk, card["id"], lambda d: {**d, "copiedAt": "2026-12-13T12:01:00.000Z"})
    clock.advance(minutes=42)
    fake.x_items = [_rocket(fake)]
    run_tick(desk)
    assert asked == ["erafps", "RocketBullets"]
    [d] = _quote_cards(desk)
    assert d["caption"] == card["caption"] and d["viaAccount"] == "erafps"
    assert d["sources"][-1]["url"] == "https://x.com/RocketBullets/status/2"
    assert LONG in desk.store.get(ITEMS, "x:2")["foldedCaption"]


def test_a_relay_that_names_no_source_takes_the_clip_s_source(desk, fake, clock, monkeypatch):
    # RocketBullets' own post without "clip via" or the quoted post: its card alone is "[Source, Dec 13]" and held
    bare = ROCKET.split("\n\nclip via")[0]
    asked = _writer(monkeypatch, {"erafps": ERAFPS_CHOICE, "RocketBullets": {**ROCKET_CHOICE, "source": ""}})
    fake.x_items = [_erafps(fake)]
    run_tick(desk)
    clock.advance(minutes=42)
    fake.x_items = [_rocket(fake, text=bare, quoted=False)]
    run_tick(desk)
    assert asked == ["erafps", "RocketBullets"]
    [d] = _quote_cards(desk)
    assert LONG in d["caption"] and d["caption"].endswith("\n\n[@LevialorantBR, Dec 13]")
    assert not d["holdReason"] and d["column"] == "unsorted"
    assert get_extras(desk, d["id"])["copy"]["quote"]["source"] == "[@LevialorantBR, Dec 13]"


def test_a_kept_card_takes_the_source_a_later_relay_names(desk, fake, clock, monkeypatch):
    bare = ROCKET.split("\n\nclip via")[0]
    _writer(monkeypatch, {"erafps": ERAFPS_CHOICE, "RocketBullets": {**ROCKET_CHOICE, "source": ""}})
    fake.x_items = [_rocket(fake, text=bare, quoted=False, posted="2026-12-13T11:30:00.000Z")]
    run_tick(desk)
    [card] = _quote_cards(desk)
    assert card["caption"].endswith("[Source, Dec 13]") and get_draft(desk, card["id"])["column"] == "held"
    clock.advance(minutes=10)
    fake.x_items = [_erafps(fake, posted="2026-12-13T11:40:00.000Z")]
    run_tick(desk)
    [d] = _quote_cards(desk)
    assert LONG in d["caption"] and d["caption"].endswith("\n\n[@LevialorantBR, Dec 13]")
    assert not d["holdReason"] and d["column"] == "unsorted"


OTHER = ('lukxo 🇧🇷 on his 2027 goals:\n\n"I want to win Champions with this team. We have the players, we have the '
         'coach, and nobody in the Americas wants to face us when we are playing our game."\n\nvia @valesportsbr')
OTHER_TOO = ('lukxo 🇧🇷 on the new season:\n\n"This year we are going to show everyone what this roster can do, and I '
             'promise the fans a trophy before Champions."\n\nvia @valesportsbr')
OTHER_CHOICE = {"usable": True, "reason": "goals", "speaker": "lukxo", "passage": 1, "first": 1, "last": 2,
                "topic": "on his 2027 goals", "source": "@valesportsbr"}


def test_another_clip_of_the_speaker_that_day_is_the_same_story_check_s_call(desk, fake, clock, monkeypatch):
    _writer(monkeypatch, {"erafps": ERAFPS_CHOICE, "VCTTracker": OTHER_CHOICE})
    fake.x_items = [_erafps(fake)]
    run_tick(desk)
    [card] = _quote_cards(desk)
    clock.advance(minutes=30)
    other = fake.item(4, OTHER, author="VCTTracker", source_key="x:VCTTracker", posted_at="2026-12-13T12:20:00.000Z")
    fake.verdicts["x:4"] = dict(QUOTE_VERDICT)
    fake.x_items = [other]
    run_tick(desk)
    assert fake.calls["same_story"] == [{"key": "x:4", "cards": [card["id"]]}]
    assert len(_quote_cards(desk)) == 2                       # the check names no card: a card of its own
    # another of his quotes that day, which the check names as a card's story: it joins that card
    fake.same["x:5"] = "first"
    fake.x_items = [fake.item(5, OTHER_TOO, author="20shwn", source_key="x:20shwn",
                              posted_at="2026-12-13T12:25:00.000Z")]
    fake.verdicts["x:5"] = dict(QUOTE_VERDICT)
    _writer(monkeypatch, {"20shwn": OTHER_CHOICE})
    clock.advance(minutes=5)
    run_tick(desk)
    assert len(_quote_cards(desk)) == 2 and desk.store.get(ITEMS, "x:5")["status"] == "duplicate"
    assert desk.store.get(ITEMS, "x:5")["reason"].startswith("Same clip as #2 (the same story: fake)")
    assert fake.calls["same_story"][-1] == {"key": "x:5", "cards": [2, card["id"]]}


def test_another_speaker_or_another_day_makes_its_own_card(desk, fake, clock, monkeypatch):
    shaw = ('shaW on lukxo:\n\n"He has been talking about canezerra all week, honestly I think he just wants the '
            'matchup more than anyone else in the league right now."')
    _writer(monkeypatch, {"erafps": ERAFPS_CHOICE, "RocketBullets": ROCKET_CHOICE,
                          "VCTTracker": {**ROCKET_CHOICE, "speaker": "shaW", "first": 1, "last": 1, "topic": "on lukxo",
                                         "source": ""}})
    fake.x_items = [_erafps(fake)]
    run_tick(desk)
    clock.advance(minutes=20)
    sh = fake.item(6, shaw, author="VCTTracker", source_key="x:VCTTracker", posted_at="2026-12-13T12:10:00.000Z")
    sh["quoted"] = {"text": QUOTED, "url": CLIP_POST, "author": "LevialorantBR", "at": "2026-12-13T07:40:01.000Z"}
    fake.verdicts["x:6"] = {**QUOTE_VERDICT, "person": "lukxo"}         # triage names the subject, not the speaker
    fake.x_items = [sh]
    run_tick(desk)
    assert len(_quote_cards(desk)) == 2 and fake.calls["same_story"] == []
    clock.advance(hours=26)
    fake.x_items = [_rocket(fake, n=7, posted="2026-12-14T14:30:00.000Z")]
    run_tick(desk)
    assert len(_quote_cards(desk)) == 3                       # more than a day after erafps' relay
    assert desk.store.get(ITEMS, "x:7")["status"] == "drafted"


def test_the_list_is_built_from_the_drafts_after_a_deploy(desk, fake, clock, monkeypatch):
    asked = _writer(monkeypatch, {"erafps": ERAFPS_CHOICE, "RocketBullets": ROCKET_CHOICE})
    fake.x_items = [_rocket(fake, posted="2026-12-13T11:30:00.000Z")]
    run_tick(desk)
    desk.store.delete(CACHE, RECENT_DOC)                      # a new revision starts without the list
    clock.advance(minutes=10)
    fake.x_items = [_erafps(fake, posted="2026-12-13T11:40:00.000Z")]
    run_tick(desk)
    assert asked == ["RocketBullets"] and len(_quote_cards(desk)) == 1
    [entry] = desk.store.get(CACHE, RECENT_DOC)["cards"]
    assert entry["by"] == ["rocketbullets", "erafps"] and entry["n"] == 43
