"""Which relays are one clip, and which excerpt a clip's card keeps (intake phase 8, news/relayquote.py).

The posts are the real ones of 17 Dec 2026: erafps' lukxo excerpt at 22:32 UTC and RocketBullets' at 23:14, and
saadhak's two clips of 17 and 18 Dec (another clip, 36 hours apart)."""
from __future__ import annotations

from news import relayquote as rq
from tests.core.test_quote_clip_join import CLIP_POST, ERAFPS, QUOTED, ROCKET

ERA_ITEM = {"key": "x:2133691887685169312", "lane": "x", "author": "erafps", "text": ERAFPS, "quoted": None,
            "url": "https://x.com/erafps/status/2133691887685169312", "posted_at": "2026-12-17T22:32:42.000Z",
            "media": ["https://pbs.twimg.com/amplify_video_thumb/2133691397605851136/img/Lk5s2XcAg3yLFlPo.jpg"]}
RB_ITEM = {"key": "x:2133702329144885606", "lane": "x", "author": "RocketBullets", "text": ROCKET,
           "url": "https://x.com/RocketBullets/status/2133702329144885606", "posted_at": "2026-12-17T23:14:12.000Z",
           "quoted": {"text": QUOTED, "url": CLIP_POST, "author": "LevialorantBR", "at": "2026-12-17T18:40:01.000Z"},
           "media": ["https://pbs.twimg.com/media/HZxt50nWkAEUEcq.jpg?name=large",
                     "https://pbs.twimg.com/amplify_video_thumb/2133632897512792064/img/Q5JKfoefgWdsoyCZ.jpg"]}


def test_what_names_a_clip():
    assert rq.clip_refs(RB_ITEM) == ["x:2133702329144885606", "x:2133633328029044899", "v:2133632897512792064"]
    assert rq.clip_refs(ERA_ITEM) == ["x:2133691887685169312", "v:2133691397605851136"]   # its own upload
    linked = {**ERA_ITEM, "text": "lukxo on canezerra https://x.com/LevialorantBR/status/2133633328029044899"}
    assert "x:2133633328029044899" in rq.clip_refs(linked)


def test_the_two_lukxo_relays_share_twelve_words_in_a_row(seed_idx):
    era = rq.post_entry(ERA_ITEM, {"person": "Lukxos"}, idx=seed_idx)
    rb = rq.post_entry(RB_ITEM, {"person": "lukxo"}, idx=seed_idx)
    assert era["speaker"] == rb["speaker"] == "lukxo"            # the roster's lukxo, possessive or not
    assert (era["bound"], rb["bound"]) == (15, 60)                # shaW's lines are not lukxo's
    assert len(rb["words"]) == 2 and rq.word_run("I'm a hater") == "im a hater"   # lukxo's two passages
    # "i hate this guy congrats to the team that put him in"
    assert rq.longest_run(era["words"][0], rb["words"][0]) == 12
    assert rq.same_clip(rb, era, words_only=True) == "the same words, 12 in a row"


def test_the_same_clip_post_or_video_is_the_same_clip_but_not_another_speaker_or_day():
    base = {"speaker": "lukxo", "refs": ["x:1", "x:9"], "words": ["a b c"], "post": "2026-12-17T22:32:42Z"}
    assert rq.same_clip({**base, "refs": ["x:2", "x:9"]}, base) == "the same clip post"
    assert rq.same_clip({**base, "refs": ["x:2", "v:7"]}, {**base, "refs": ["v:7"]}) == "the same video"
    assert rq.same_clip({**base, "refs": ["x:2", "x:9"]}, base, words_only=True) == ""
    assert rq.same_clip({**base, "speaker": "shaw"}, base) == ""
    assert rq.same_clip({**base, "post": "2026-12-18T22:32:43Z"}, base) == ""      # 24 hours and a second later
    assert rq.same_clip({**base, "post": "2026-12-18T22:32:42Z"}, base) == "the same clip post"
    assert rq.same_clip({**base, "speaker": ""}, {**base, "speaker": ""}) == ""


def test_saadhak_s_two_clips_are_two_cards(seed_idx):
    sa17 = {"author": "RocketBullets", "posted_at": "2026-12-17T04:59:56.000Z", "url": "https://x.com/RB/status/1",
            "text": '🚨 saadhak 🇦🇷 on LEVIATÁN:\n\n"We\'ve seen star teams get put together and said, man, they\'re '
                    'going to win everything, my God. They never won anything."\n\nvia @valesportsbr'}
    sa18 = {"author": "RocketBullets", "posted_at": "2026-12-18T17:18:45.000Z", "url": "https://x.com/RB/status/2",
            "text": '🚨saadhak 🇦🇷 says he does NOT want to retire:\n\n"I get countless comments. \'Retire, become a '
                    'coach.\' I don\'t want that, man."\n\nvia @nandoshowww'}
    a, b = (rq.post_entry(x, {"person": "saadhak"}, idx=seed_idx) for x in (sa17, sa18))
    assert a["speaker"] == b["speaker"] and not rq.near(a, b) and rq.same_clip(b, a) == ""


def test_the_card_keeps_the_excerpt_the_quote_rules_prefer():
    era, rb = {"n": 15, "gap": False, "src": "[@LevialorantBR, Dec 17]"}, {"n": 43, "gap": False, "src": ""}
    assert rq.better(rb, era) and not rq.better(era, rb)        # 35-80 words beats a two-line card
    assert rq.better({"n": 40}, {"n": 50, "gap": True})          # no [unclear] beats a longer card with one
    assert rq.better({"n": 60}, {"n": 43}) and not rq.better({"n": 120}, {"n": 80})   # up to 80 words, then a tie
    assert not rq.better({"n": 43}, {"n": 43})                   # a tie keeps the card's own words
    # before the writer is asked: only a relay that could beat the card is written
    complete = {"n": 43, "gap": False, "src": "[@LevialorantBR, Dec 17]"}
    assert not rq.may_beat({"bound": 15}, complete) and not rq.may_beat({"bound": 43}, complete)
    assert rq.may_beat({"bound": 60}, complete) and rq.may_beat({"bound": 60}, era)
    assert rq.may_beat({"bound": 20}, {**complete, "src": "[Source, Dec 17]"})   # it may name the source
    assert rq.may_beat({"bound": 20}, {**complete, "gap": True})
    assert not rq.may_beat({"bound": 11}, era)                   # too short for any card: it only joins


def test_source_lines():
    cap = "🎙️ LEV Lukxo 🇧🇷 on Canezerra:\n\n\"Dude, I hate this guy.\n\nCongrats.\"\n\n[Source, Dec 17]"
    assert rq.source_of(cap) == "[Source, Dec 17]" and not rq.named(rq.source_of(cap))
    assert rq.with_source(cap, "[@LevialorantBR, Dec 17]").endswith("Congrats.\"\n\n[@LevialorantBR, Dec 17]")
    assert rq.quote_body(cap) == "\"Dude, I hate this guy.\n\nCongrats.\""
    assert rq.named("[@LevialorantBR, Dec 17]") and rq.with_source("no source line", "[@x, Dec 1]") == "no source line"
    hold = f"The roster has no verified flag for X: add it before posting. {rq.SOURCE_HOLD}"
    assert rq.drop_hold(hold, rq.SOURCE_HOLD) == "The roster has no verified flag for X: add it before posting."
