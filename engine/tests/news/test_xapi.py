"""news/xapi.py: X through the official X API v2, behind news/x.py and desk/clips.py. HTTP mocked.

fixtures/xapi_live.json holds X's own answers to scripts/xapi_canary.py (19 Dec 2026): the field names X took and one
search page and users answer as X sent them. fixtures/xapi_news.json and xapi_clips.json are the desk's real posts of
18 Dec 2026 in the shapes the X API docs give, for the cases the canary's two posts did not have (replies, quotes,
retweets, long posts, the clip lane, the fallback field names, errors). No test calls X."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
import requests

from news import x, xapi
from tests.news.conftest import FakeResponse, Recorder, fixture

NOW = datetime(2026, 12, 18, 15, 30, 0, tzinfo=timezone.utc)
KEY = xapi.XApiKey("x-bearer-test-token-0123456789")
NEWS = fixture("xapi_news.json")
CLIPS = fixture("xapi_clips.json")
LIVE = fixture("xapi_live.json")["answers"]          # X's own: [search, users], 19 Dec 2026 16:06 UTC
TOOK = LIVE[0]["params"]                              # the field names X took
ERR = NEWS["errors"]
SOURCES = [
    {"key": "x:RocketBullets", "kind": "x", "handle": "RocketBullets", "tier": "trusted_report", "priority": "fast"},
    {"key": "x:erafps", "kind": "x", "handle": "erafps", "tier": "trusted_report", "priority": "fast"},
    {"key": "x:VCTCNPosting", "kind": "x", "handle": "VCTCNPosting", "tier": "signal", "priority": "fast"},
    {"key": "x:ElevateGG_BR", "kind": "x", "handle": "ElevateGG_BR", "tier": "official", "priority": "fast"},
    {"key": "x:teamrrqofficial", "kind": "x", "handle": "teamrrqofficial", "tier": "official", "priority": "fast",
     "filter": "valorant"},
    {"key": "x:vctpacific", "kind": "x", "handle": "vctpacific", "tier": "official", "priority": "fast"},
]
TWO = [s for s in SOURCES if s["handle"] in ("RocketBullets", "erafps")]


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    def offline(*a, **kw):
        raise AssertionError(f"a real request in a test: {a[:1]}")
    monkeypatch.setattr(requests, "get", offline)      # each test fakes X itself; nothing reaches the real one
    xapi.reset()
    monkeypatch.setattr(xapi, "_now", lambda: NOW)
    monkeypatch.setattr(x, "_sleep", lambda s: None)
    monkeypatch.setattr(x, "_wall", lambda: 30.0)
    yield
    xapi.reset()


def ok(body):
    return FakeResponse(200, body)


def users(call):
    """GET /2/users as X answers it: the asked-for ids only."""
    ids = set(call["params"]["ids"].split(","))
    every = NEWS["users_others"]["data"] + NEWS["users_official"]["data"] + CLIPS["users"]["data"]
    return ok({"data": [u for u in every if u["id"] in ids]})


def news_router(call):
    """The fast sweep of SOURCES: two queries (the official handles, then the rest without replies), the quoted
    posts of the second, and the usernames of each page's new authors."""
    url, p = call["url"], call["params"]
    if url == xapi.SEARCH_URL and "from:vctpacific" in p["query"]:
        return ok(NEWS["official_page"])
    if url == xapi.SEARCH_URL:
        return ok(NEWS["others_page2"] if p.get("next_token") else NEWS["others_page1"])
    if url == xapi.TWEETS_URL:
        return ok(NEWS["quoted_lookup"])
    if url == xapi.USERS_URL:
        return users(call)
    raise AssertionError(url)


# ── the sweep ─────────────────────────────────────────────────────────────────
def test_fast_sweep_reads_the_x_api_in_the_desks_own_shape(monkeypatch):
    rec = Recorder(news_router)
    monkeypatch.setattr(requests, "get", rec)
    out = x.collect_x(KEY, SOURCES, full=False, now=NOW, cursors={}, settle_s=0)
    assert out["errors"] == []
    searches = [c for c in rec.calls if c["url"] == xapi.SEARCH_URL]
    assert [c["params"]["query"] for c in searches] == [
        "(from:ElevateGG_BR OR from:teamrrqofficial OR from:vctpacific) -is:retweet",
        "(from:erafps OR from:RocketBullets OR from:VCTCNPosting) -is:reply -is:retweet",
        "(from:erafps OR from:RocketBullets OR from:VCTCNPosting) -is:reply -is:retweet"]
    first = searches[0]
    assert first["headers"] == {"Authorization": "Bearer x-bearer-test-token-0123456789"}
    assert first["params"]["start_time"] == "2026-12-17T15:30:00Z"        # no watermark yet: the last 24 h
    assert "end_time" not in first["params"] and first["params"]["max_results"] == 100
    assert first["params"]["sort_order"] == "recency"
    for name in ("tweet.fields", "expansions", "media.fields"):               # the names X took on 19 Dec
        assert first["params"][name] == TOOK[name]
    assert first["params"]["expansions"] == "attachments.media_keys"         # no author or reference expansion
    assert "user.fields" not in first["params"]
    assert searches[2]["params"]["next_token"] == "b26v89c19zqg8o3fpdy5vqnbkp7ecqz2dk8bu0ee0dm"
    lookups = [c for c in rec.calls if c["url"] == xapi.TWEETS_URL]
    assert [c["params"]["ids"] for c in lookups] == ["2133714046960472375,2133573481497506212"]
    assert lookups[0]["params"]["expansions"] == "attachments.media_keys,referenced_tweets.id"
    users = [c["params"]["ids"] for c in rec.calls if c["url"] == xapi.USERS_URL]
    assert users == ["1329124077458452480,1402744285627924480,731377012585713664",
                     "1013546742427402240,1709348526018736128"]    # the quoted authors' names come from the links

    by = {it["key"]: it for it in out["items"]}
    assert set(by) == {"x:2133881394174787913", "x:2133879976688853040", "x:2133714553338728868",
                       "x:2133721410388607009", "x:2133717912989102187", "x:2133714046960472375"}
    pac = by["x:2133881394174787913"]
    assert pac["author"] == "vctpacific" and pac["is_reply"] is True       # an official account's reply stays
    rrq = by["x:2133879976688853040"]
    assert "our upcoming Q&A video" in rrq["text"] and "&amp;" not in rrq["text"]
    assert rrq["media"] == ["https://pbs.twimg.com/media/HZ0O1uNasAAViop.jpg?name=large"]
    assert rrq["url"] == "https://x.com/teamrrqofficial/status/2133879976688853040"
    assert rrq["posted_at"] == "2026-12-18T11:00:06.000Z" and rrq["lang"] == "en"
    cn = by["x:2133717912989102187"]
    article = "https://lionesports.com/article/qpert-is-set-to-join-weibo-gaming-as-assistant-coach"
    ari = NEWS["quoted_lookup"]["data"][1]["text"].replace("https://t.co/iHz5qd7e2l", article)
    assert cn["quoted"] == {"author": "ariiii", "url": "https://x.com/ariiii/status/2133573481497506212",
                            "text": ari, "at": "2026-12-17T14:42:12.000Z"}      # its link written out (phase 9)
    assert cn["text"].startswith("This guy? https://twitter.com/ariiii/status/2133573481497506212\n\nQuoting @ariiii "
                                 "on 2026-12-17 (https://x.com/ariiii/status/2133573481497506212): [SOURCES] qpert")
    era = by["x:2133721410388607009"]
    assert era["quoted"]["author"] == "RocketBullets"
    assert era["media"] == ["https://pbs.twimg.com/media/HZx5nIVXwAAgtpJ.jpg?name=large",
                            "https://pbs.twimg.com/media/HZx5nUGWMAAdjdm.jpg?name=large"]   # the quoted post's photos

    # 7 posts (the quoted RocketBullets post read twice, billed once) and 5 authors looked up.
    assert out["spend"] == [{"purpose": "x", "usd": 0.085, "n": 3}]
    assert out["billed"] == {"day": "2026-12-18", "posts": 7, "users": 5, "usd": 0.085}
    cur = out["cursors"]
    assert all(cur["x:" + s["handle"].lower()] == str(int(NOW.timestamp())) for s in SOURCES)
    assert cur["xapi:scheme"] == "tweet" and "xapi:billed" not in cur          # the bill: cursors/xbill (phase 9)
    assert '"1286388069590568960":["RocketBullets",null,""]' in cur["xapi:users"]
    assert '"1013546742427402240":["erafps",61570,"Era"]' in cur["xapi:users"]


def test_x_s_own_answers_come_through_the_sweep_as_the_canary_read_them(monkeypatch):
    """X's answers to the canary, unedited: the desk asks with the names X took and keeps what X sent."""
    search, named = LIVE
    now = datetime(2026, 12, 19, 16, 6, 51, tzinfo=timezone.utc)
    monkeypatch.setattr(xapi, "_now", lambda: now)

    def router(call):
        answer = {xapi.SEARCH_URL: search, xapi.USERS_URL: named}[call["url"]]
        return FakeResponse(answer["status"], answer["body"], headers=answer["headers"])

    rec = Recorder(router)
    monkeypatch.setattr(requests, "get", rec)
    pac = [s for s in SOURCES if s["handle"] == "vctpacific"]
    out = x.collect_x(KEY, pac, full=False, now=now, cursors={}, settle_s=0)
    assert out["errors"] == []
    assert [c["url"] for c in rec.calls] == [xapi.SEARCH_URL, xapi.USERS_URL]
    asked, looked = rec.calls[0]["params"], rec.calls[1]["params"]
    assert asked["query"] == "(from:vctpacific) -is:retweet"
    assert {k: v for k, v in asked.items() if k not in ("query", "start_time")} == \
        {k: v for k, v in TOOK.items() if k not in ("query", "start_time")}
    assert looked == named["params"]

    by = {it["key"]: it for it in out["items"]}
    assert set(by) == {"x:2134317850534044015", "x:2134289559144038832"}
    bday, clip = by["x:2134317850534044015"], by["x:2134289559144038832"]
    assert bday["author"] == "vctpacific" and bday["url"] == "https://x.com/vctpacific/status/2134317850534044015"
    assert bday["posted_at"] == "2026-12-19T16:00:03.000Z" and bday["lang"] == "en"
    assert bday["text"] == ("Pacific’s resident dancer gets a birthday shoutout 🕺 Happy birthday, "
                            "@Akame_o3!")                                      # the photos' link X adds is out
    assert search["body"]["data"][0]["text"].endswith("@Akame_o3! https://t.co/N7JxFL1x3c")
    assert clip["text"] == "@Karonvlrt took on the entire site by himself 😮\u200d💨"     # and the video's
    assert bday["media"] == ["https://pbs.twimg.com/media/HZ6DmL2aEAAuELc.jpg?name=large",
                             "https://pbs.twimg.com/media/HZ6DmvAaUAEe4_M.jpg?name=large"]
    assert clip["media"] == ["https://pbs.twimg.com/amplify_video_thumb/2134289151336034305/img/KW9ohbK4NsNXLa9w.jpg"]
    assert clip["is_reply"] is False and clip["is_retweet"] is False          # opens with @Karonvlrt, not a reply
    assert out["billed"] == {"day": "2026-12-19", "posts": 2, "users": 1, "usd": 0.02}   # the canary's own bill
    assert out["spend"] == [{"purpose": "x", "usd": 0.02, "n": 1}]
    assert out["cursors"]["xapi:scheme"] == "tweet"
    assert out["cursors"]["xapi:users"] == '{"1329124077458452480":["vctpacific",151723,"VCT Pacific"]}'


def test_the_next_sweep_pays_only_for_new_posts_and_authors_and_survives_a_restart(monkeypatch):
    monkeypatch.setattr(requests, "get", Recorder(news_router))
    first = x.collect_x(KEY, SOURCES, full=False, now=NOW, cursors={}, settle_s=0)
    bill = xapi.merge_bill(None)                            # the tick's sync after the step: cursors/xbill
    assert bill["day"] == "2026-12-18" and (bill["posts"], bill["users"], bill["usd"]) == (7, 5, 0.085)
    xapi.reset()                                            # a new instance: what cursors/x and /xbill kept is all
    assert xapi.merge_bill(bill) is None                    # it knows, and it holds nothing the doc lacks: no write
    rec = Recorder(news_router)
    monkeypatch.setattr(requests, "get", rec)
    later = NOW + timedelta(minutes=2)
    again = x.collect_x(KEY, SOURCES, full=False, now=later, cursors=first["cursors"], settle_s=0)
    assert [c for c in rec.calls if c["url"] == xapi.USERS_URL] == []       # usernames kept for good
    assert again["spend"] == [{"purpose": "x", "usd": 0.0, "n": 3}]          # same UTC day: nothing new is billed
    assert len(again["items"]) == 6
    monkeypatch.setattr(xapi, "_now", lambda: datetime(2026, 12, 19, 0, 5, tzinfo=timezone.utc))
    tomorrow = x.collect_x(KEY, SOURCES, full=False, now=datetime(2026, 12, 19, 0, 5, tzinfo=timezone.utc),
                           cursors=again["cursors"], settle_s=0)
    assert tomorrow["spend"] == [{"purpose": "x", "usd": 0.035, "n": 3}]     # a new UTC day bills each post again
    assert tomorrow["billed"]["day"] == "2026-12-19"


def test_aggregator_retweets_become_the_original_posts_with_their_video_and_long_text(monkeypatch):
    def route(call):
        url, p = call["url"], call["params"]
        if url == xapi.SEARCH_URL and p["query"] == "(from:RocketBullets) -is:reply -is:retweet":
            return ok({"meta": {"result_count": 0}})          # its own posts: none in this answer
        if url == xapi.SEARCH_URL:
            assert p["query"] == "(from:RocketBullets) is:retweet"
            return ok(NEWS["retweets_page"])
        if url == xapi.TWEETS_URL:
            assert p["ids"] == "2133940776115527745,2133877107461640260"
            return ok(NEWS["originals_lookup"])
        assert p["ids"] == "1286388069590568960"           # the originals' authors come from "RT @name:"
        return ok(NEWS["users_rocketbullets"])
    rec = Recorder(route)
    monkeypatch.setattr(requests, "get", rec)
    rb = [dict(SOURCES[0], priority="signal")]
    out = x.collect_x(KEY, rb, full=False, now=NOW, cursors={}, settle_s=0, aggregators=["RocketBullets"])
    by = {it["key"]: it for it in out["items"]}
    assert set(by) == {"x:2133877107461640260", "x:2133940776115527745"}
    fut = by["x:2133877107461640260"]
    assert fut["author"] == "FUTesportsgg" and fut["text"] == "ASPAS'S FIRST ACE https://t.co/IToiPSYjvi"
    assert fut["via_account"] == "RocketBullets"
    assert fut["via_url"] == "https://x.com/RocketBullets/status/2133935604064739646"
    assert fut["retweeted_at"] == "2026-12-18T14:41:09.000Z"
    assert fut["media"] == ["https://pbs.twimg.com/amplify_video_thumb/2133876883683004416/img/gVU23rHyJq7SNoGd.jpg"]
    unk = by["x:2133940776115527745"]
    assert unk["author"] == "notunked" and unk["text"].endswith("Vlr & Liquidpedia linked bellow")   # note_tweet
    assert len(unk["text"]) > 500
    assert out["cursors"]["xrt:rocketbullets"] == str(int(NOW.timestamp()))
    assert out["spend"] == [{"purpose": "x", "usd": 0.03, "n": 2}]          # 4 posts and 1 author, 2 searches


# ── field names ───────────────────────────────────────────────────────────────
def test_field_names_fall_back_to_the_api_references_expansions(monkeypatch):
    answers = [FakeResponse(400, ERR["tweet_fields_unknown"]), FakeResponse(400, ERR["author_id_not_a_field"]),
               ok(NEWS["post_scheme_page"])]
    rec = Recorder(lambda call: answers.pop(0))
    monkeypatch.setattr(requests, "get", rec)
    out = x.collect_x(KEY, TWO, full=False, now=NOW, cursors={}, settle_s=0)
    assert [sorted(k for k in c["params"] if k.endswith(".fields")) for c in rec.calls] == [
        ["media.fields", "tweet.fields"], ["media.fields", "post.fields"],
        ["media.fields", "post.fields", "user.fields"]]
    third = rec.calls[2]["params"]
    assert third["expansions"] == "author_id,referenced_posts,attachments.media_keys"
    assert "author_id" not in third["post.fields"]
    assert out["errors"] == []
    by = {it["key"]: it for it in out["items"]}
    assert by["x:2133721410388607009"]["author"] == "erafps"
    assert by["x:2133721410388607009"]["quoted"]["author"] == "RocketBullets"
    assert by["x:2133714046960472375"]["media"][0] == "https://pbs.twimg.com/media/HZx5nIVXwAAgtpJ.jpg?name=large"
    assert out["spend"] == [{"purpose": "x", "usd": 0.03, "n": 1}]          # 2 posts and their 2 authors
    assert out["cursors"]["xapi:scheme"] == "post+expansions"
    rec2 = Recorder(lambda call: ok(NEWS["post_scheme_page"]))
    monkeypatch.setattr(requests, "get", rec2)
    x.collect_x(KEY, TWO, full=False, now=NOW, cursors=out["cursors"], settle_s=0)
    assert len(rec2.calls) == 1 and "post.fields" in rec2.calls[0]["params"]   # the names that worked stay


def test_an_answer_without_authors_moves_to_the_next_field_names(monkeypatch):
    answers = [ok(NEWS["no_fields_page"]), FakeResponse(400, ERR["author_id_not_a_field"]),
               ok(NEWS["post_scheme_page"])]
    rec = Recorder(lambda call: answers.pop(0))
    monkeypatch.setattr(requests, "get", rec)
    out = x.collect_x(KEY, TWO, full=False, now=NOW, cursors={}, settle_s=0)
    assert len(rec.calls) == 3 and len(out["items"]) == 2 and out["errors"] == []


def test_a_bad_query_is_not_a_field_name_problem(monkeypatch):
    rec = Recorder(lambda call: FakeResponse(400, ERR["bad_operator"]))
    monkeypatch.setattr(requests, "get", rec)
    status, data, err = xapi.get("search", KEY, {"query": "(valorant) min_faves:400", "queryType": "Top"}, 5)
    assert status == 400 and len(rec.calls) == 1
    assert err.startswith("X API HTTP 400 Invalid Request There were errors processing your request")
    assert rec.calls[0]["params"]["query"] == "(valorant) min_likes:400 -is:retweet"


# ── stops and retries ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("status,body,words", [
    (401, "unauthorized", "X API HTTP 401 Unauthorized Unauthorized — X lane off"),
    (402, "credits_depleted", "X API HTTP 402 CreditsDepleted Your enrolled account does not have any credits to "
                              "fulfill this request. — X lane off"),
    (403, "client_forbidden", "X API HTTP 403 Client Forbidden When authenticating requests"),
    (429, "rate_window", "X API HTTP 429 Too Many Requests Too Many Requests (resets at 15:39 UTC); the X sweep stops "
                         "here and the next one reads the gap"),
])
def test_a_stop_status_ends_the_sweep_at_once_and_keeps_every_watermark(monkeypatch, status, body, words):
    rec = Recorder(lambda call: FakeResponse(status, ERR[body]))
    monkeypatch.setattr(requests, "get", rec)
    cur = {"x:erafps": "1797600000", "x:rocketbullets": "1797600000"}
    out = x.collect_x(KEY, SOURCES, full=False, now=NOW, cursors=cur, settle_s=0)
    assert len(rec.calls) == 1
    assert out["errors"][0]["error"].startswith(words) and len(out["errors"]) == 1
    assert out["cursors"]["x:erafps"] == "1797600000" and out["spend"] == []
    assert KEY not in str(out["errors"])


def test_a_per_second_429_is_tried_again_after_its_retry_after(monkeypatch):
    slept = []
    monkeypatch.setattr(x, "_sleep", lambda s: slept.append(s))
    answers = [FakeResponse(429, ERR["rate_second"], headers={"retry-after": "2"}), ok(NEWS["others_page2"]),
               ok(NEWS["users_rocketbullets"])]
    monkeypatch.setattr(requests, "get", Recorder(lambda call: answers.pop(0)))
    out = x.collect_x(KEY, [SOURCES[0]], full=False, now=NOW, cursors={}, settle_s=0)
    assert slept == [2.0] and out["errors"] == [] and [it["author"] for it in out["items"]] == ["RocketBullets"]


def test_a_failed_quote_lookup_fails_the_page_but_keeps_its_bill(monkeypatch):
    def route(call):
        if call["url"] == xapi.SEARCH_URL:
            return ok(NEWS["others_page1"])
        return FakeResponse(500, {"title": "Internal Server Error"})
    monkeypatch.setattr(requests, "get", Recorder(route))
    status, data, err = xapi.get("search", KEY, {"query": "(from:erafps OR from:VCTCNPosting) since_time:1797500000",
                                                 "queryType": "Latest"}, 5, waits_503=())
    assert status == 503 and data == {"_usd": 0.01}                         # the two posts read are billed
    assert err.startswith("X API: the quoted and retweeted posts could not be read (X API HTTP 500")
    assert status in x.RETRYABLE


def test_twitterapi_io_closed_stops_the_old_lane_with_a_plain_sentence(monkeypatch):
    rec = Recorder(lambda call: FakeResponse(410, {"error": "service_discontinued"}))
    monkeypatch.setattr(requests, "get", rec)
    out = x.collect_x("tk", SOURCES, full=False, now=NOW, cursors={}, settle_s=0)
    assert len(rec.calls) == 1
    assert out["errors"] == [{"source": "x", "error": "410 twitterapi.io has closed its API (19 Dec 2026) — X lane "
                                                     "off until the X API token is set"}]


# ── queries ───────────────────────────────────────────────────────────────────
def test_twitterapi_queries_translate_to_x_api_operators():
    now_s = int(NOW.timestamp())
    q, p, empty = xapi.translate("(from:a OR from:b) filter:nativeretweets since_time:1797500000", "Latest", now_s)
    assert (q, p["start_time"], empty) == ("(from:a OR from:b) is:retweet", "2026-12-17T09:33:20Z", False)
    q, p, _ = xapi.translate("(from:a) -filter:replies since_time:1797500000 until_time:1797590000", "Latest", now_s)
    assert q == "(from:a) -is:reply -is:retweet" and p["end_time"] == "2026-12-18T10:33:20Z"
    q, p, _ = xapi.translate("(valorant OR vct) filter:native_video min_faves:400 -filter:replies -filter:retweets "
                             "since_time:1797500000", "Top", now_s)
    assert q == "(valorant OR vct) has:video_link min_likes:400 -is:reply -is:retweet"
    assert p["sort_order"] == "relevancy" and p["max_results"] == 20
    _, p, _ = xapi.translate("(from:a) since_time:1790000000", "Latest", now_s)
    assert p["start_time"] == "2026-12-11T15:40:00Z"                         # recent search reaches back 7 days
    _, p, empty = xapi.translate("(from:a) since_time:1797600000 until_time:1797640000", "Latest", now_s)
    assert p["end_time"] == "2026-12-18T15:29:45Z" and empty is False        # ends at least 15 s ago
    assert xapi.translate("(from:a) since_time:1797700000", "Latest", now_s)[2] is True


def test_seed_sources_fit_the_x_api_query_limit_with_officials_apart(seed_sources):
    xs = x._x_sources(seed_sources)
    official = {s["handle"].lower() for s in xs if s.get("tier") == "official"}
    packs = x.sweep_packs(xs, {}, full=True, apart=official)
    assert len(packs) == 12 and sorted(h for p in packs for h in p) == sorted(s["handle"] for s in xs)
    assert all({h.lower() in official for h in p} in ({True}, {False}) for p in packs)   # never mixed
    now_s = int(NOW.timestamp())
    for p in packs:
        query = x.build_query(p, now_s - 86400, now_s - 60, replies=p[0].lower() in official)
        assert len(xapi.translate(query, "Latest", now_s)[0]) <= xapi.MAX_QUERY_CHARS


def test_the_safety_sweep_rereads_today_only_unless_a_gap_reaches_further(monkeypatch):
    rec = Recorder(lambda call: ok({"meta": {"result_count": 0}}))
    monkeypatch.setattr(requests, "get", rec)
    one = [SOURCES[0]]
    x.collect_x(KEY, one, full=True, now=NOW, cursors={"x:rocketbullets": str(int(NOW.timestamp()) - 600)},
                settle_s=0, lookback_s=x.SAFETY_LOOKBACK_S)
    assert rec.calls[0]["params"]["start_time"] == "2026-12-18T00:00:00Z"   # midnight UTC, not 24 h back
    rec.calls.clear()
    x.collect_x(KEY, one, full=True, now=NOW, cursors={"x:rocketbullets": str(int(NOW.timestamp()) - 20 * 3600)},
                settle_s=0, lookback_s=x.SAFETY_LOOKBACK_S)
    assert rec.calls[0]["params"]["start_time"] == "2026-12-17T19:27:00Z"   # a gap since yesterday is still read


def test_holes_are_read_again_with_end_time_and_officials_apart(monkeypatch):
    rec = Recorder(lambda call: ok({"meta": {"result_count": 0}}))
    monkeypatch.setattr(requests, "get", rec)
    now_s = int(NOW.timestamp())
    cur = {"x:" + s["handle"].lower(): str(now_s - 300) for s in SOURCES}
    cur["xhole:erafps"] = cur["xhole:vctpacific"] = f"{now_s - 7200}:{now_s - 3600}:0"
    out = x.collect_x(KEY, SOURCES, full=True, now=NOW, cursors=cur, settle_s=0)
    holes = [c["params"] for c in rec.calls if "end_time" in c["params"]]
    assert [(h["query"], h["start_time"], h["end_time"]) for h in holes] == [
        ("(from:vctpacific) -is:retweet", "2026-12-18T13:30:00Z", "2026-12-18T14:30:01Z"),
        ("(from:erafps) -is:reply -is:retweet", "2026-12-18T13:30:00Z", "2026-12-18T14:30:01Z")]
    assert "xhole:erafps" not in out["cursors"] and out["errors"] == []


def test_no_second_of_the_minute_pause_on_the_x_api(monkeypatch):
    slept = []
    monkeypatch.setattr(x, "_sleep", lambda s: slept.append(s))
    monkeypatch.setattr(x, "_wall", lambda: 5.0)                # 5 s past the minute: twitterapi.io waited 7 s
    monkeypatch.setattr(requests, "get", Recorder(lambda call: ok({"meta": {"result_count": 0}})))
    x.collect_x(KEY, [SOURCES[0]], full=False, now=NOW, cursors={}, settle_s=12)
    assert slept == []


def test_a_query_over_the_limit_is_refused_before_any_call(monkeypatch):
    rec = Recorder(lambda call: ok({}))
    monkeypatch.setattr(requests, "get", rec)
    status, _, err = xapi.get("search", KEY, {"query": "(" + " OR ".join(f"from:h{i:012d}" for i in range(30)) + ")"},
                              5)
    assert status == 400 and rec.calls == [] and "over the 512" in err


# ── one post, an account's posts ──────────────────────────────────────────────
def test_fetch_tweet_reads_one_post_with_its_quote(monkeypatch):
    def route(call):
        if call["url"] == xapi.TWEETS_URL and call["params"]["ids"] == "2133721410388607009":
            return ok({"data": [NEWS["others_page1"]["data"][0]]})
        if call["url"] == xapi.TWEETS_URL:
            return ok({"data": [NEWS["quoted_lookup"]["data"][0]],
                       "includes": NEWS["quoted_lookup"]["includes"]})
        return ok({"data": [u for u in NEWS["users_others"]["data"] if u["username"] in ("erafps", "RocketBullets")]})
    monkeypatch.setattr(requests, "get", Recorder(route))
    item, spend, errors = x.fetch_tweet(KEY, "https://x.com/erafps/status/2133721410388607009?s=20")
    assert errors == [] and item["author"] == "erafps" and item["quoted"]["author"] == "RocketBullets"
    assert spend == [{"purpose": "x", "usd": 0.03, "n": 1}]


def test_account_posts_leave_out_replies_and_retweets_in_the_query(monkeypatch):
    rec = Recorder(lambda call: ok(NEWS["account_page"]))
    monkeypatch.setattr(requests, "get", rec)
    posts, spend, errors = x.account_posts(KEY, "@PolymarketVAL", hours=30, now=NOW)
    p = rec.calls[0]["params"]
    assert p["query"] == "from:PolymarketVAL -is:reply -is:retweet" and p["max_results"] == 20
    assert p["start_time"] == "2026-12-17T09:30:00Z"
    assert p["tweet.fields"] == "attachments,created_at,entities,public_metrics"      # his posts' links (phase 9)
    assert [(q["id"], q["media"], q["views"]) for q in posts] == [("2133950011112223334", "video", 18230),
                                                                  ("2133921112223334445", "none", 40110)]
    assert errors == [] and spend == [{"purpose": "x", "usd": 0.01, "n": 1}]
    assert [c for c in rec.calls if c["url"] == xapi.USERS_URL] == []


# ── the clip lane ─────────────────────────────────────────────────────────────
def test_clip_search_and_views_through_the_x_api(monkeypatch):
    from desk import clips

    def route(call):
        if call["url"] == xapi.SEARCH_URL:
            return ok(CLIPS["search_page"])
        if call["url"] == xapi.USERS_URL:
            return ok(CLIPS["users"])
        return ok(CLIPS["views"])
    rec = Recorder(route)
    monkeypatch.setattr(requests, "get", rec)
    q = clips.account_queries(["FUTesportsgg"], int(NOW.timestamp()) - 3600)[0]
    found, spend, errors, failed = clips.fetch(KEY, [("team", q, "Latest", 3)])
    assert rec.calls[0]["params"]["query"] == "(from:FUTesportsgg) has:video_link -is:reply -is:retweet"
    assert errors == [] and failed == set() and spend == [{"purpose": "clips_x", "usd": 0.015, "n": 1}]
    cand, why = clips.candidate(found[0][1], "team")
    assert why == "" and cand["tweetId"] == "2133877107461640260" and cand["author"] == "FUTesportsgg"
    assert cand["views"] == 51234 and cand["followers"] == 402118
    assert [v["bitrate"] for v in cand["variants"]] == [832000, 2176000]
    assert cand["variants"][-1]["url"].endswith("/vid/avc1/1280x720/Qm9vYXN0ZXIxMjM0.mp4?tag=14")
    assert (cand["durationMs"], cand["w"], cand["h"], cand["mediaId"]) == (14850, 1280, 720, "2133876883683004416")
    got, spend, errors, complete = clips.lookup(KEY, ["2133877107461640260", "2133000000000000001"])
    views = [c for c in rec.calls if c["url"] == xapi.TWEETS_URL][0]["params"]
    assert views == {"ids": "2133877107461640260,2133000000000000001", "tweet.fields": "public_metrics"}
    assert got == {"2133877107461640260": {"views": 96402, "likes": 5210, "reposts": 702}} and complete
    assert spend == [{"purpose": "clips_views", "usd": 0.0, "n": 1}]          # read today already: not billed again


# ── keys ──────────────────────────────────────────────────────────────────────
def test_the_token_never_shows_in_an_error(monkeypatch):
    def boom(*a, **kw):
        raise requests.ConnectionError(f"pool failed for Bearer {KEY}")
    monkeypatch.setattr(requests, "get", boom)
    status, _, err = xapi.get("tweets", KEY, {"tweet_ids": "1"}, 5)
    assert status is None and str(KEY) not in err and err.startswith("X API ConnectionError")


def test_the_desk_picks_the_x_provider_from_settings_and_the_keys():
    from desk.context import Desk
    env = {"TWITTERAPI_KEY": "tw-key-123456", "X_BEARER_TOKEN": "x-bearer-123456"}
    desk = Desk.memory(env)
    k = desk.x_key({})
    assert isinstance(k, xapi.XApiKey) and k == "x-bearer-123456" and desk.x_key_name({}) == "X_BEARER_TOKEN"
    assert desk.x_key({"xProvider": "twitterapi"}) == "tw-key-123456"
    assert not isinstance(desk.x_key({"xProvider": "twitterapi"}), xapi.XApiKey)
    old = Desk.memory({"TWITTERAPI_KEY": "tw-key-123456"})
    assert old.x_key({}) == "tw-key-123456" and old.x_key({"xProvider": "xapi"}) == ""
    assert old.x_key_name({"xProvider": "xapi"}) == "X_BEARER_TOKEN"
    assert Desk.memory({}).x_key_name({}) == "X_BEARER_TOKEN"
    assert "x-bearer-123456" not in desk.scrub("Bearer x-bearer-123456 failed")


def test_a_renamed_author_is_looked_up_again(monkeypatch):
    xapi.NAMES.put("1286388069590568960", "OldRocketName")
    users = []

    def route(call):
        if call["url"] == xapi.USERS_URL:
            users.append(call["params"]["ids"])
            return ok(NEWS["users_rocketbullets"])
        return ok(NEWS["others_page2"])
    monkeypatch.setattr(requests, "get", Recorder(route))
    out = x.collect_x(KEY, [SOURCES[0]], full=False, now=NOW, cursors={}, settle_s=0)
    assert users == ["1286388069590568960"] and [it["author"] for it in out["items"]] == ["RocketBullets"]


def test_x_provider_is_a_setting_with_three_values():
    from desk import settings
    assert settings.clean_value("xProvider", "xapi") == ("xapi", None)
    assert settings.clean_value("xProvider", "nitter")[1] == "xProvider must be one of auto, twitterapi, xapi."
    assert settings.defaults()["xProvider"] == "auto"
