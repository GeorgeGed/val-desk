"""Relayed quotes through the tick (round 3, ROUND3 contract 6; desk/relayquotes.py, news/relayquote.py).

RocketBullets posted lukxo on SEN canezerra three times between 23:14 and 23:28 UTC on 17 Dec 2026; triage rejected
all three as interview_without_event. Now the first is a Quotes-tab card and the reposts join it at no model cost."""
from __future__ import annotations

import news.relayquote
import news.roster
from desk.drafts import get_draft
from desk.store import DRAFTS, ITEMS
from desk.tick import run_tick

LUKXO = ('lukxo 🇧🇷 on SEN canezerra 🇺🇸 :\n\n"Makes sense. But I think this... I\'m a Canezerra hater. [unclear] I\'m a '
         "hater, I'm a hater. The team I most want to face is them, because I'm going to trash-talk this guy so much. "
         "Like, man, I hate this guy. Congrats to the team that put him in competitive. Congrats. I'm going to "
         'trash-talk everything. I hate this guy."\n\nshaW: "Has he annoyed you a lot in ranked?"\n\nIs he right?\n\n'
         "clip via @LevialorantBR")
CHOICE = {"usable": True, "reason": "the burn", "speaker": "lukxo", "passage": 1, "first": 4, "last": 9,
          "topic": "on SEN's canezerra", "source": "@LevialorantBR"}
QUOTE_VERDICT = {"quote": True, "is_news": True, "kind": "STATEMENT", "category": "other", "score": 50,
                 "person": "lukxo", "headline": "lukxo says he hates SEN's canezerra",
                 "subjects": [{"kind": "person", "name": "lukxo", "handle": "lukxo"}]}


REAL_INDEX = news.roster.build_roster_index        # the core harness fakes it; the quote byline reads the roster


def _quote_calls(monkeypatch, answer=CHOICE):
    calls = []
    monkeypatch.setattr(news.roster, "build_roster_index", REAL_INDEX)

    def fake_call(api_key, *, model, system, user, tool, max_tokens, **kw):
        calls.append({"model": model, "user": user, "tool": tool["name"]})
        return dict(answer), {"usd": 0.006, "input_tokens": 1500, "output_tokens": 120, "model": model}
    monkeypatch.setattr(news.relayquote, "call_tool", fake_call)
    return calls


def test_a_relayed_quote_is_one_quotes_card_and_its_reposts_join_it(desk, fake, monkeypatch):
    calls = _quote_calls(monkeypatch)
    fake.x_items = [fake.item(n, LUKXO, author="RocketBullets", source_key="x:RocketBullets",
                              posted_at=f"2026-12-13T11:{50 + n}:00.000Z") for n in (1, 2, 3)]
    for n in (1, 2, 3):
        fake.verdicts[f"x:{n}"] = dict(QUOTE_VERDICT)
    out = run_tick(desk)
    assert out["drafted"] == 1 and out["duplicates"] == 2 and len(calls) == 1
    assert fake.calls["write_draft"] == []                      # no news card is written for a quote
    [d] = [d for d in desk.store.query(DRAFTS) if d.get("lane") == "quotes"]
    assert (d["lane"], d["category"], d["via"], d["viaAccount"], d["label"]) == \
        ("quotes", "quote", "xquote", "RocketBullets", "QUOTE")
    assert d["caption"].startswith("🎙️ ") and d["caption"].endswith("[@LevialorantBR, Dec 13]")
    assert "\n\nLike, man, I hate this guy.\n\n" in d["caption"] and d["quoteFull"] == d["caption"]
    assert d["photoSubject"] == d["secondSubject"] == "lukxo" and d["photos"]["1"] and d["photos"]["2"]
    assert d["headline"] == "lukxo says he hates SEN's canezerra" and d["score100"] == 50
    assert fake.calls["pick_photos"][0]["primary"] == "lukxo"
    # the desk drafts newest first: the last repost (RocketBullets' corrected one, on 17 Dec) is the card
    assert [desk.store.get(ITEMS, f"x:{n}")["status"] for n in (1, 2, 3)] == ["duplicate", "duplicate", "drafted"]
    assert d["itemKey"] == "x:3" and desk.store.get(ITEMS, "x:1")["draftId"] == d["id"]
    assert len(d["sources"]) == 1 and d["sources"][0]["aggregator"] is True


def test_an_unusable_quote_is_rejected_once(desk, fake, monkeypatch):
    calls = _quote_calls(monkeypatch, {**CHOICE, "usable": False, "reason": "a joke exchange"})
    fake.x_items = [fake.item(n, LUKXO, author="RocketBullets", source_key="x:RocketBullets") for n in (1, 2)]
    for n in (1, 2):
        fake.verdicts[f"x:{n}"] = dict(QUOTE_VERDICT)
    out = run_tick(desk)
    assert out["drafted"] == 0 and len(calls) == 1
    assert [desk.store.get(ITEMS, f"x:{n}")["status"] for n in (1, 2)] == ["rejected", "rejected"]
    assert desk.store.get(ITEMS, "x:2")["reason"].startswith("not a usable quote: a joke exchange")


def test_an_unusable_quote_in_a_news_post_drafts_as_news(desk, fake, monkeypatch):
    # 16 Dec, S1Mon "VCT CN, I'm coming!": four English words of quote, but his old teammates' new teams are news
    calls = _quote_calls(monkeypatch, {**CHOICE, "usable": False, "reason": "four words"})
    fake.x_items = [fake.item(n, LUKXO, author="RocketBullets", source_key="x:RocketBullets") for n in (1, 2)]
    for n in (1, 2):
        fake.verdicts[f"x:{n}"] = {**QUOTE_VERDICT, "quote_news": True}
    run_tick(desk)
    assert len(calls) == 1 and [w["key"] for w in fake.calls["write_draft"]][:1] in (["x:1"], ["x:2"])
    cards = [d for d in desk.store.query(DRAFTS) if d.get("itemKey") in ("x:1", "x:2")]
    assert len(cards) == 1 and cards[0]["lane"] == "news"                     # the second joins the first
    assert sorted(desk.store.get(ITEMS, f"x:{n}")["status"] for n in (1, 2)) == ["drafted", "duplicate"]


def test_a_retweeted_post_keeps_the_aggregator_on_its_news_card(desk, fake):
    it = fake.item(7, "Fnatic sign Boaster", author="FNATIC", source_key="x:FNATIC")
    it.update(via_account="RocketBullets", via_url="https://x.com/RocketBullets/status/70")
    fake.x_items = [it]
    run_tick(desk)
    [d] = [d for d in desk.store.query(DRAFTS) if d.get("itemKey") == "x:7"]
    assert d["viaAccount"] == "RocketBullets" and d["lane"] == "news"


FNATIC_HACK = ("Recently, Fnatic was the target of a sophisticated, AI-assisted cyber attack which impacted our "
               "systems. We are working with specialists to investigate.")


def test_a_retweet_drafts_while_fresh_from_the_retweet_and_stays_on_the_board(desk, fake, clock):
    # 18 Dec: RocketBullets retweeted FNATIC's statement 26 h after FNATIC posted it; it was skipped as stale
    it = fake.item(9, FNATIC_HACK, author="FNATIC", source_key="x:FNATIC", posted_at="2026-12-12T10:00:00.000Z")
    it.update(via_account="RocketBullets", via_url="https://x.com/RocketBullets/status/90",
              retweeted_at="2026-12-13T11:30:00.000Z")
    fake.x_items = [it]
    run_tick(desk)
    [d] = [d for d in desk.store.query(DRAFTS) if d.get("itemKey") == "x:9"]
    assert d["viaAccount"] == "RocketBullets" and d["retweetedAt"] == "2026-12-13T11:30:00.000Z"
    column = get_draft(desk, d["id"])["column"]
    assert column != "skipped"
    fake.x_items = []
    clock.advance(minutes=45)                          # the old-draft sweep runs: 24 h counts from the retweet too
    run_tick(desk)
    assert get_draft(desk, d["id"])["column"] == column


def test_the_same_post_without_the_retweet_is_still_stale(desk, fake):
    fake.x_items = [fake.item(10, FNATIC_HACK, author="FNATIC", source_key="x:FNATIC",
                              posted_at="2026-12-12T10:00:00.000Z")]
    run_tick(desk)
    assert not [d for d in desk.store.query(DRAFTS) if d.get("itemKey") == "x:10"]
    doc = desk.store.get(ITEMS, "x:10")
    assert doc is None or str(doc.get("reason") or "").startswith("stale")


def test_a_skipped_draft_s_title_is_triage_s_english_headline(desk, fake):
    pt = fake.item(8, "Mago na Team Solid.\n\nO mid laner deve retornar ao competitivo", author="maisesportsbr",
                   source_key="x:maisesportsbr")
    pt["lang"] = "pt"
    fake.x_items = [pt]
    fake.verdicts["x:8"] = {"headline": "Mago joins Team Solid"}
    fake.copies["x:8"] = {"caption": "", "title": "", "headline": "", "hold_reason": "not news: other_game"}
    run_tick(desk)
    [d] = [d for d in desk.store.query(DRAFTS) if d.get("itemKey") == "x:8"]
    assert d["title"] == "Mago joins Team Solid" and get_draft(desk, d["id"])["column"] == "skipped"


# ── Reddit and the VLR forum draft from the source they link (round 3, news/discovery.py) ───────
def _thread(n, text, lane="vlrforum"):
    return {"key": f"{lane}:{n}", "lane": lane, "source_key": "vlrforum:vlr" if lane == "vlrforum" else
            "reddit:ValorantCompetitive", "author": "VLR forums" if lane == "vlrforum" else "r/ValorantCompetitive",
            "url": f"https://www.vlr.gg/{n}/x" if lane == "vlrforum" else f"https://www.reddit.com/comments/{n}/",
            "text": text, "posted_at": "2026-12-13T11:50:00.000Z", "lang": ""}


def test_a_forum_post_is_drafted_from_the_post_it_links(desk, fake):
    fake.source_items["vlrforum"] = [_thread(802557, "yfp visa issues\nhttps://x.com/1flyuh/status/2132953499034104047")]
    run_tick(desk)
    assert fake.calls["fetch_tweet"] == ["https://x.com/1flyuh/status/2132953499034104047"]
    [w] = fake.calls["write_draft"]
    assert w["key"] == "vlrforum:802557" and w["text"] == "Sentinels part ways with zekken"   # the X post's words
    [d] = [d for d in desk.store.query(DRAFTS) if d.get("itemKey") == "vlrforum:802557"]
    assert d["via"] == "vlrforum" and d["sources"][-1] == {"who": "VLR forums", "lane": "vlrforum",
                                                           "url": "https://www.vlr.gg/802557/x", "aggregator": True}
    assert d["sources"][0]["who"] == "Sentinels" and "VLR" not in d["caption"]


def test_a_reddit_post_is_drafted_from_the_article_it_links_else_as_reported(desk, fake):
    url = "https://www.talkesport.com/business/fnatic-sold-administration-pre-pack"
    fake.articles[url] = {"title": "Fnatic sold in pre-pack deal, Anna Baumann named CEO", "site": "TalkEsport",
                          "summary": "The British organisation was bought out of administration.", "published": ""}
    fake.source_items["reddit"] = [_thread(1, f"Fnatic Sold in Pre-Pack Deal\nLink: {url}", lane="reddit"),
                                   _thread(2, "Team Liquid 2027 Roster Reveal\nnAts\n\nGSR\n\nKicks", lane="reddit")]
    fake.verdicts["reddit:1"] = {"kind": "REPORT", "subjects": [{"kind": "team", "name": "FNATIC"}]}
    fake.verdicts["reddit:2"] = {"kind": "SIGNING", "subjects": [{"kind": "team", "name": "Team Liquid"}]}
    run_tick(desk)
    by_key = {w["key"]: w for w in fake.calls["write_draft"]}
    assert by_key["reddit:1"]["text"].startswith("Fnatic sold in pre-pack deal, Anna Baumann named CEO\n")
    assert by_key["reddit:2"]["text"].startswith("Team Liquid 2027 Roster Reveal")
    assert fake.calls["read_article"] == [url]
    drafts = {d["itemKey"]: d for d in desk.store.query(DRAFTS) if str(d.get("itemKey")).startswith("reddit:")}
    assert drafts["reddit:1"]["sources"][0]["who"] == "TalkEsport"
    assert [x["who"] for x in drafts["reddit:2"]["sources"]] == ["r/ValorantCompetitive"]   # reported: no credit
    assert all(d["sources"][-1]["aggregator"] for d in drafts.values())


def test_the_board_row_carries_via_for_the_page_chip():
    # ROUND3 contract 6: page/src/core.js viaLabel reads viaAccount, else via "xquote".
    from desk.drafts import page_fields
    assert page_fields({"lane": "quotes", "via": "xquote", "viaAccount": "RocketBullets"})["viaAccount"] == "RocketBullets"
    assert page_fields({"lane": "quotes", "via": "xquote"})["via"] == "xquote"
    news = page_fields({"lane": "news", "via": "x"})
    assert "via" not in news and "viaAccount" not in news
