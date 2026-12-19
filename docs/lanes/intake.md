# Intake lane, round 3 (branch lane/intake)

George's round-3 ask: the desk should catch far more real news. That means RocketBullets' retweets, what news pages
report, Reddit and the VLR forum, the off-season qualifiers and players' complaints, plus X searches that hold up.
Copy rules and the news card format are unchanged. Everything below was measured on real posts, in memory, with
nothing written to production.

## Headline numbers

| What | Before | After |
|---|---|---|
| Cards from 217 real posts of 12-18 Dec (RocketBullets, its retweets, every Reddit and VLR-forum audit post, balax, two League accounts) | 23, 2 of them League of Legends cards | 53, of which 7 are Quotes-tab cards and 12 are held for a check |
| Leads from those posts that never drafted (capped at score 39) | 20 | 1 |
| vlr.gg series of 10-18 Dec that get a results card | 25 of 50 | 38 of 50 |
| Prefilter verdicts that change across all 1,957 audit posts | | 14: 8 League of Legends posts now skipped, 6 news posts now pass |
| Two real X sweeps each at 1 request a second, 18 Dec | 534 of 534 handles; a 503 stalls the sweep 15 s | 534 of 534 handles plus RocketBullets' retweets; a timed-out query retried and recovered |
| Model spend for those 217 posts | | $2.50 over 6 days, about $0.42 a day |

Projected desk spend: about +$0.5 a day, so $6 to $9 a day against the $15 target (13-18 Dec ran $5.21 to $8.46).
`maxDraftsPerTick` stays at 5.

"Before" is what production did with these posts: the audit export of 14-18 Dec plus the drafts it made. The 19
retweet originals from before 14 Dec 11:36 have no production row, so they count as neither.

## What changed

### 1. RocketBullets' retweets (`news/x.py`, setting `trustedAggregators`)

- twitterapi.io's search leaves native retweets out, and `include:nativeretweets` returns nothing (3 tries on
  18 Dec). `filter:nativeretweets` returns only retweets, so the desk now sends one such query per sweep for the
  trusted aggregators. It has its own watermarks (`xrt:<handle>`).
- Each retweet becomes the original post, keyed on the original tweet id, with `via_account` / `viaAccount` set to
  the aggregator and `via_url` set to the retweet. A post the desk also reads from its author stays one item and
  keeps the `via`.
- Trust is the higher of the two accounts: the player-account prefilter rule does not apply to a post an aggregator
  chose to retweet.
- On the replay, 59 RocketBullets retweets went from 6 cards and 5 joined cards to 12 cards (1 of them a quote card)
  and 14 joined. Examples:
  - RRQ's xavi8k and pho;
  - FNATIC's Red Bull Home Ground post;
  - Neon's extension [@ScanVCT];
  - NoMan leaving XLG;
  - the Kickoff tickets selling out [@nandoshowww];
  - qpert to Weibo [@ariiii];
  - Team Heretics;
  - trentFPS on G2's rebuild, a quote card [@hotspawnval].
- Cost: one call per sweep. There were 706 sweeps on 17 Dec, so this is $0.11 a day, plus $0.00015 for each
  retweet (about 10 a day).
- Other aggregators George could add (not added):
  - **VCTTracker**: all 8 of its retweets in the audit were VALORANT news.
  - **VCTCNPosting**: 21 items. Its XLG and Nova coach moves were held back as signal-tier leads.
  - ariiii stays signal tier, and her posts stay capped as leads.

### 2. News pages are reporters (`news/triage.py`, `news/prompts.py`, `news/relayquote.py`, `desk/relayquotes.py`)

**Relayed quotes become Quotes-tab drafts (contract 6).**
- Fields: `lane: "quotes"`, `category: "quote"`, `via: "xquote"`, `viaAccount`. Both photo slots show the speaker.
- The model only chooses sentences (passage, first, last), 35 to 80 words.
- The byline is TEAM, Handle and flag, with the flag from the roster only.
- The source is the interview or stream the post names, else the author of the quoted or retweeted post, never
  the aggregator. With no source the card holds with "Name the interview or stream".
- A quote reposted three times (lukxo on canezerra) makes one card; the reposts join it.
- When a quote can't make a card but the post is news without it, the post drafts as a news card. Example: S1Mon's
  "VCT CN, I'm coming!", which has four English words of quote.
- The replay's 7 quote cards:
  - Cortezia on why he joined LOUD [@aloTalksEsports, Dec 15];
  - Cortezia on Sentinels releasing him [@nandoshowww, Dec 16];
  - Saadhak on LEVIATÁN 2027 [@valesportsbr, Dec 17];
  - Lukxo on canezerra [@LevialorantBR, Dec 17];
  - trentFPS, held (no roster flag);
  - iiTzTimmy, held (no flag, no source named);
  - Rob Moore, held (no flag, no source named).

  Example card:

  > 🎙️ LOUD Cortezia 🇧🇷 on Sentinels releasing him:
  >
  > "I don't think it was a good deed by Sentinels for cortezia.
  >
  > I think it was the best thing for both sides...
  >
  > Maybe LOUD wouldn't have paid my buyout, maybe not even MIBR."
  >
  > [@nandoshowww, Dec 16]

**Other news-page posts.**
- These are news now: Kickoff qualifier and LCQ series results (REPORT, score 55; since phase 2 the Results tab's
  only, see below), qualifications, standings,
  tickets, events, roster reveals and stats.
- The 55-team Kickoff field counts as famous (contract 7, `data/kickoff_field_2027.json`, `news/field.py`).
- On the replay, RocketBullets' own 55 posts went from 9 cards to 23 (8 quote rows, among them two reposts that
  joined a quote card). Its rejections fell from 25 to 14.
- New cards:
  - YFP DEFEAT ELEVATE, YFP DEFEAT LEONES and LEONES DEFEAT ELEVATE (all three were match chatter before);
  - the Kickoff tickets selling out in seven minutes (rejected before);
  - valyn revealing LYON's roster (rejected before);
  - Team Liquid's reveal as a card of its own.
- The 14 posts still rejected are real noise: highlights, map-by-map scores, jokes, "who wins?" questions, and a
  bare link.
- TESFED results stay out: FUT DEFEAT ETERNAL FIRE drafts as "a match result: the Results tab posts these".

### 3. Reddit and the VLR forum (`news/discovery.py`, `news/draft.py`, `news/reddit.py`, setting `discoveryDrafts`)

- With `discoveryDrafts` on (the default), a Reddit or forum post that reports something drafts. Before, every one
  was capped as a lead at score 39.
- `discovery.primary_item` drafts from the primary source the post links:
  - an X post: drafted from that post, credited to its author;
  - an article from a news site or Riot: credited to the site;
  - otherwise: drafted as reported, with no credit.

  A forum post whose linked tweet the desk has already read is skipped, as before.
- The copy never names Reddit, a subreddit, the VLR forum or "a forum post". A prompt rule says so, and `draft.py`
  holds any copy that does. No replay card was held for it.
- On the replay, 44 Reddit posts went from 1 card and 18 leads to 16 cards (4 held) and 1 lead. Examples:
  - Fnatic sold [TalkEsport];
  - the Crowdcube and Fnatic story [TalkEsport];
  - aspas's FUT debut;
  - the Kickoff Bo5 change;
  - the Pacific LCQ bracket;
  - YFP's visa trouble.

  14 forum posts went from 1 lead to 2 cards: the V27A1 map pool leak [@valohabercisi], and GAM's leaked roster,
  which holds with "team is not named in the post".
- **Arctic Shift timeouts.**
  - Production logged 25 "HTTP 422: Timeout" errors on 16-18 Dec.
  - A busy answer now retries at limits 25, 10 and 5. A sub stays quiet for 30 minutes only when all three fail.
  - A live run at 18:55 UTC on 18 Dec read both subs with no error.
- **Arctic Shift has stopped taking in posts.** Its newest posts are from 17 Dec 17:52 (r/ValorantCompetitive)
  and 18:04 UTC (r/VALORANT). The desk now writes an hourly error row:
  > Arctic Shift has taken in no Reddit post since 17 Dec 18:04 UTC (24 h, newest r/VALORANT post): Reddit news is
  > not reaching the desk

### 4. Off-season results (`desk/results.py`, `covered()` and its rules only)

- Kickoff 2027 qualifier and LCQ series where either team is in the 55-team field are covered, with labels like
  "VCT Americas Kickoff LCQ". TESFED, Project Blender and other events outside the field stay out.
- vlr.gg's 50 series of 10-18 Dec: 25 covered before, 38 after. The 13 new cards:

| Date | Series | Event |
|---|---|---|
| 11 Dec | QT DIG∞ 2-0 Murash Gaming | Pacific Kickoff Japan Qualifier, upper final |
| 11 Dec | Xipto 2-0 Fancy United | SEA Qualifier, upper final |
| 11 Dec | Sharper 2-1 GODX | SEA Qualifier, lower round 3 |
| 12 Dec | QT DIG∞ 3-0 Murash Gaming | Japan Qualifier grand final |
| 12 Dec | Sharper 3-0 Fancy United | SEA Qualifier, lower final |
| 13 Dec | Xipto 3-0 Sharper | SEA Qualifier grand final |
| 16 Dec | 9z 3-0 LEONES | Americas Kickoff LATAM Final |
| 17 Dec | Sharper 2-0 Revenant XSpark | Pacific Kickoff LCQ, upper semifinal |
| 17 Dec | MeatZn 2-1 Kryon | Pacific Kickoff LCQ, upper semifinal |
| 17 Dec | YFP 2-1 ELEVATE | Americas Kickoff LCQ |
| 17 Dec | YFP 2-1 LEONES | Americas Kickoff LCQ |
| 18 Dec | LEONES 2-0 ELEVATE | Americas Kickoff LCQ |
| 18 Dec | MeatZn 2-0 Sharper | Pacific Kickoff LCQ, upper final |

- LEONES has no roster flag, so its cards hold with "no flag for LEONES".

### 5. Player complaints (`news/prefilter.py`, `news/triage.py`, `news/prompts.py`)

- A player's post now passes the prefilter when it names an event, an organiser or Riot together with something
  wrong.
- Replayed over the 686 "player account, no roster news" skips: one changes. That is @totallynotbalax on Riot
  paying no travel, hotels or bootcamps for Cup teams. I checked by hand the 38 that mention event, Riot or contract
  words: banter, streams and replies, all still skipped.
- Triage called balax's post opinion, so a rejected complaint is now a STATEMENT at score 45.
- The writer then called it an interview without an event, so it got one more prompt line.
- One real draft call with that line gave a REPORT card:
  > balax says the 100k on offer for cup teams is not acceptable, ... reacting to a claim that Riot does not
  > cover bootcamps, travel or hotels.

  It held only because my spend cap blocked its rewrite ("worded as confirmed").

### 6. X search reliability (`news/x.py`)

- A query that fails with a 503, a 5xx or a timeout is tried again later in the same sweep, after 3, 6 and 12
  seconds. Next it is split into halves. Finally its fast-tier handles are read one by one (at most 25).
- The OR groups keep their size until a query fails. Halving every query would add about half the desk's X calls
  ($0.9 to $1.2 a day), while retrying only failed ones costs nothing in an outage: twitterapi.io's 503 says "You
  were not charged".
- A handle whose query still fails keeps its watermark, so the next sweep reads the gap. An empty answer after a
  failure keeps the watermark for 30 minutes (`EMPTY_HOLD_S`).
- Production has been in a twitterapi.io outage since 18 Dec 09:00 UTC, with 12 to 47 of these 503s an hour.

**Proof on real sweeps.**
- Run: 18 Dec 18:55-18:59 UTC, in memory, against the real API. Both versions ran at 1 request a second with
  10-minute watermarks, before and after taking turns.

| Sweep | Requests | Handles read | Seconds | Cost | What happened |
|---|---|---|---|---|---|
| before 1 | 25 | 534 of 534 | 52.0 | $0.0045 | |
| after 1 | 27 | 534 of 534 | 65.2 | $0.0048 | One query timed out. It was tried again later in the sweep and recovered. The old code never retries a timeout, so those handles would have waited for the next sweep. |
| before 2 | 26 | 534 of 534 | 45.1 | $0.0042 | One query got two 503s, retried in place after 5 s and 10 s. The rest of the sweep waited. |
| after 2 | 27 | 534 of 534 | 28.0 | $0.0046 | |

- 105 requests in all. The smallest gap between two was 1.0 s, and no second ever had two.
- The after sweeps add the retweet query.
- The outage had eased by then: 2 of the 105 requests got a 503.
- The old code retried only a 503 (after 5 s, then 10 s, holding up the sweep) and a 429. The new code also
  retries timeouts and the other 5xx answers, and the rest of the sweep keeps going while it waits.

### 7. Off-topic drafts and English titles

- #423 "【JDG LoL Roster Update】" is now skipped as another game. 8 League of Legends posts are skipped across the
  audit: JDGaming 3 and maisesportsbr 5, including #326 and #331.
- When the writer gives no title, a card now takes triage's English headline instead of the post's first line.
  Real triage on the four drafts:
  - #393 (Turkish): "FUT Esports face Eternal Fire in a TESFED playoff match, with KROSTALY facing his former team"
  - #405 (Portuguese): "LOUD's artzin says he feels no pressure replacing erde as IGL"
  - #412 (Portuguese): "artzin asks for trust and says he does not worry about comparisons with erde at LOUD"
  - #415 (Portuguese): "artzin says he feels no pressure replacing erde at LOUD", after dropping the Portuguese
    quote triage put at the end.

### 8. Volume and spend

- **Draft cap.** Production's 1,342 ticks of 16-18 Dec drafted 0 (1,289 ticks), 1 (45), 2 (7) or 3 (1). In the
  audit every drafted post drafted in the tick that read it. Tick time binds first:
  - ticks run median 28 s, p90 95 s, p99 196 s, max 256 s;
  - drafting stops when a tick has under 60 s left (soft deadline 240 s);
  - a draft call takes 10 to 20 s.

  The cap of 5 has never been reached, so raising it would change nothing.
- **New drafts.** About 6 more a day: 30 more cards over the replay's 5 to 6 days.
- **New cost.**
  - Drafts: about $0.35 a day ($0.048 a draft plus rewrites).
  - Triage of retweet originals: $0.04.
  - Quote calls: $0.01.
  - The retweet query: $0.11.
  - Results cards use template copy, with no model call.
- **Upper bound.** The whole replay costs $0.42 a day for these sources.

## Proof runs (scratchpad, not committed)

- Replay: `intake/replay/run_replay.py --live`, 217 posts in memory, ticks at each post's own time with real
  Claude calls. A cache keeps repeat runs free, and a hard cap stops new spend. Results: `after.json`; `compare.py`
  gives the before and after for each post.
- Results: `intake/coverage_check.py` against `vlr/results_1418.json`.
- Prefilter: `intake/prefilter_diff.py`, base 21e21b8 against the lane.
- Titles: `intake/replay/titles_check.py`, one real triage call.
- X sweeps: `intake/sweep/sweep_proof.py 2`, which logs each request's time and status and never the key.
- Spend in this lane: Anthropic $2.96 of $3, twitterapi.io $0.06 of $1.

## Shared files I touched (line numbers on lane/intake)

- `engine/desk/tick.py`:
  - 24 and 44: imports;
  - 642: aggregators passed to intake;
  - 995-997: the quote branch in `_draft_one`;
  - 1028 and 1030: draft from the primary source;
  - 1074-1075: `_store_draft` arguments;
  - 1084-1105: `_primary` and `_with_post`;
  - 1359-1360 and 1362: `viaAccount` and the English fallback title in `_store_draft`;
  - 1535: the `_lean` title;
  - phase 4: 972-977, a Game Changers story in `draft_ready` is rejected, not drafted.
- `engine/desk/results.py`:
  - 18: docstring;
  - 41: import;
  - 120-121: `short_event`;
  - 158-188: `KICKOFF_QUALIFIER`, `NOT_THE_FIELD`, `qualifier_name`, `field_qualifier`;
  - 193-195: `covered()`;
  - phase 4: 43 (import), 96-97 (`team_flag` docstring), 163-176 (`GAME_CHANGERS`, `game_changers`, `is_tier1`),
    219-220 (`covered()`).

  No photo code.
- Phase 4, other shared files:
  - `engine/desk/stats.py` 42-43 (import), 286-289 (`_names`), 296-305 (`_known` skips Game Changers series);
  - `engine/desk/context.py` 93-98: `Desk.teams` applies George's flag calls;
  - `engine/news/roster.py` 38-54 (`TEAM_FLAG_CALLS`, `flag_calls`) and 57 (`build_roster_index`);
  - `engine/news/prompts.py` 486, 496, 513-514 and 604: Game Changers out of the triage and drafting prompts;
  - `engine/data/roster_teams.json`: the ELV row's flag;
  - other lanes' tests: `tests/core/test_roster_kickoff.py` (ELV 🇧🇷), `tests/news/test_news_calibration.py`
    (the prompt needles), `tests/news/test_prefilter.py` (Game Changers is out by default).
- `engine/desk/settings.py`:
  - 85-91 and 94: `trustedAggregators` ["RocketBullets"] and `discoveryDrafts` true in `DESK_DEFAULTS`;
  - 163-164: `clean_value`;
  - 230-233: `desk_config`.
- Other lanes' tests:
  - `tests/core/test_results.py`: "2 finished, card to come";
  - `tests/core/test_roster_kickoff.py`: `when=after`;
  - `tests/core/conftest.py`: FakeNews `collect_x(aggregators=None)` and an offline `read_article`.
- New files:
  - `news/relayquote.py`, `desk/relayquotes.py`, `news/discovery.py`, `news/field.py`,
    `data/kickoff_field_2027.json`;
  - tests: `tests/news/test_intake_round3.py`, `tests/news/test_discovery.py`, `tests/core/test_relayed_quotes.py`.

## For George to decide (answered 18 Dec: see Phase 2 below)

1. **More aggregators.** Add VCTTracker, and perhaps VCTCNPosting, to `trustedAggregators`. Should ariiii move
   from signal to trusted_report, so her moves draft instead of being capped as leads?
2. **Qualifier series in two tabs.** These series now get Results-tab cards. RocketBullets' posts about the same
   series also draft as news cards (YFP DEFEAT ELEVATE). Keep both, or Results only?
3. **TESFED and Project Blender stay out** of results and news. Agreed?
4. **Quote cards wait for roster flags.** trentFPS, iiTzTimmy and Rob Moore have no flag, and LEONES has none for
   its results. Adding them to the roster releases those cards.
5. **Byline casing.** The byline title-cases handles ("Saadhak", "LEV Lukxo"), following his quote rules, where
   contract 6's example writes "saadhak". Which one?
6. **When the in-contention teams stop counting.** The 12 teams in contention stop counting as famous after
   2027-01-11. Is that date right?
7. **Reddit route.** Arctic Shift has been frozen since 17 Dec about 18:00 UTC. The desk now says so every hour,
   but Reddit news isn't arriving. One option is to read Reddit another way, for example through the Cloudflare
   relay.
8. **Stale retweets.** A retweet of a post older than `newsMaxAgeHours` (12 h) is skipped as stale. That covers 8
   of the 59 retweets, among them FNATIC's cyber-attack statement at 26 h. Should a retweet's age count from the
   retweet instead?

## Risks

- Model verdicts vary from run to run. The same S1Mon post scored 50 in one batch and 40 in another, and "the LEAST
  picked agents at Champions 2026" came out as REPORT 45 in one batch and as a question in the other. The replay is
  one pass.
- The writer's complaint line has been tried on one post only, because the spend cap ran out.
- Reddit and forum drafts now fetch the linked article: one more HTTP read per linked post, with a timeout.
- Misses still on the replay:
  - the least-picked-agents stats post (rejected as a question);
  - "Context: T1 could face QT DIG∞ at Pacific Kickoff" (skipped as hype);
  - FNATIC's cyber attack (a stale retweet).

## Phase 2: George's answers (18 Dec evening, "go with your suggestions on all of them")

- **Reddit (question 7): no route works without an account, so nothing was switched.** Real fetches on 18 Dec,
  18:40-19:00 UTC, for r/ValorantCompetitive and r/VALORANT:
  - from Google's servers (Cloud Build 2d8a065b, a curl step): `new.json` 403 (a block page); `new/.rss` 404 (an
    empty "Not Found" feed) or 429; old.reddit's RSS 302 to `old.reddit.com/login/?reason=lor2`;
  - through the relay (Cloudflare): `new.json` 403; both RSS feeds 404 "Not Found";
  - from the Mac the photo helper runs on: the same 403, 404 and login redirect, then 429.
  Reddit now wants a login for every anonymous listing. Arctic Shift froze at the same time (newest posts 17 Dec
  17:52 and 18:04 UTC, still so at 19:46 UTC on 18 Dec) and stays the route: it is read every run, so it comes back
  by itself. (Corrected in phase 4: the `reddit` route reads Reddit's public JSON listings and has no OAuth code
  or secrets yet; a registered app would need a small change. See Phase 4 for why it should not be built.)
- **VCTTracker** is a trusted aggregator by default (`desk/settings.py`). The live query reads both handles in one
  call: `(from:RocketBullets OR from:VCTTracker) filter:nativeretweets`. A 48 h read gave VCTTracker's 8 retweets
  of 17 Dec as the original posts (Heretics' signings, qpert to Weibo, XLG's and Aurora's roster updates, YFP on
  its LCQ team).
- **Qualifier and LCQ series are the Results tab's** (`news/triage.py`). A post that only reports a series while
  the qualifiers run is rejected as "a qualifier series result: the Results tab posts it", whatever the model
  called it. These stay news: qualifying for or going out of a VCT event (`_QUALIFY`), a post that names a person
  or is a roster or drama report, a post with other stories, and a complaint (`grievance`). A trusted aggregator's
  retweet now speaks with its post's own author, so notunked's complaint about the LCQ organisers (retweeted by
  RocketBullets) drafts as a STATEMENT. It had drafted only through the old qualifier rule. The writer's qualifier
  path (`news/draft.py`) and its DRAFT_BRIDGE line are gone. On the replay's cached verdicts the three
  RocketBullets series posts are now covered, notunked's post still drafts, and the other 155 verdicts are as
  before.
- **Retweet freshness** counts `newsMaxAgeHours` from the retweet: `news/prefilter.py`, `newslane.news_time` in the
  tick's two freshness checks, and the old-draft sweep through the card's new `retweetedAt`. Without that last one,
  FNATIC's card would move to skipped in the tick that made it. The post a retweet repeats may be at most 48 h old
  (`RETWEET_ORIGINAL_MAX_HOURS`). That is the same-story check's window (`newslane.RECENT_HOURS`): any card the
  desk made from that post when it was new is still there to stop a repeat, and older throwbacks stay out. On the
  replay set, 6 retweets now reach triage, FNATIC's statement (26 h) among them.
- **Roster flags, from Liquipedia** (public API, 6 calls, no key):
  - Rob Moore 🇺🇸: the Sentinels page lists him as Co-Owner & CEO with `flag=us`.
  - iiTzTimmy 🇺🇸: new streamer row. The VALORANT wiki has no page for him; the Apex Legends wiki's page reads
    Timothy An, United States.
  - trentFPS: already the roster's trent (🇺🇸, verified, twitter trentFPS). The quote byline now also finds a speaker
    by their X account (`relayquote.speaker_row`), so his card reads "G2 Trent 🇺🇸".
  - LEONES: no row. Liquipedia has no LEONES team page (only the team template on the qualifier pages) and so
    no country. vlr.gg lists it as "International".
- **Bylines** stay title-cased ("Saadhak"); contract 6's example now matches (`docs/lanes/ROUND3.md`).

## Phase 3: the 18 Dec board analysis (docs/lanes/analysis-1218.md, "Still wrong, left alone")

- **Lead notes give the real numbers** (`desk/tick.py`, the triage step): "Lead only: scored 35 of 100, under the
  drafting bar of 40." The old note rounded both to the board's /10 ("scored 4/10, under the drafting bar of 4/10").
- **Riot's own figures are news** (`news/triage.py` `official_figures`). A post with an amount on a figure topic
  (peak viewers, prize pool, registrations, revenue, a record) is a REPORT scored at least 50 when a "league"
  account posts or quotes it (Riot, the VCT leagues, Leo Faria, GinTomek), or when it names Riot or VCT staff as
  its source. A signal source then does not cap it as a lead.
- **A pro's or coach's own LFT post is roster news** (`own_lft`): the speaker's own first-person "LFT", "F/A" or
  "free agent" post, scored at least 45. A team's recruiting call, a reporter's "LFT: X" and a question stay as
  the model said.
- On today's 287 cached verdicts, 6 change: #495 and nandoshowww's post on the 10.2M record, notunked's LFT post,
  and VALORANTLeaksEN's $96M post (#493's story) now draft; Leo Faria's own two posts go from 45 to 50. The
  phase-1 replay set is unchanged.
- **The X sweep is bounded** (`news/x.py`, `desk/tick.py` `X_SWEEP_END_S`):
  - All 62 of today's stops at 100 s came from the old in-place 503 waits (5 s, then 10 s), before rev 00021
    went live at 19:05 UTC. After that the retry chain (back of the sweep, halves, then singles) ran on to the
    budget: the 19:14 fast tick took 169 s.
  - The sweep now ends 90 s into the tick, its settle included, with at least 25 s.
  - Retries get 30 s after the first reads, never past the end.
  - A read still paging at the end stops there, and its older posts become a hole.
  - Live stepMs, 20:00-20:34 UTC: a clean full intake is 72-110 s. Most clean evening sweeps still read all 23
    queries inside 90 s; the slowest (20:20, intake 110 s) would leave a few for the next sweep. The 20:30 tick
    (4 X give-ups, intake 114 s, 162 s in all) is the kind the bound shortens.
  - The replay (scratchpad `sim_sweep.py`) puts 503 episodes at about 91-93 s, against up to 114 s before. Fast
    sweeps in a storm come in at about 51 s, against 108 s.
- Not changed: the settle (11 s of every tick), `SINGLES_MAX`, `SWEEP_TRIES`. Clean full ticks are still
  101-139 s in the evening: photofetch (10-28 s) and drafts (up to 33 s) come after the intake.

## Phase 4: George's three board answers (18 Dec, about 20:50 UTC)

- **Game Changers is out again.** George said "we dont need game changers" on 14 Dec and confirmed it on 18 Dec,
  when it was 4 of the 9 held news cards.
  - The match (`news/prefilter.py` `game_changers`) takes only the circuit's own names: "Game Changers" as a name or
    in capitals, "VCT GC", "GC Championship", #VCTGameChangers and #GameChangers, vlr.gg's event names, an org's GC
    side ("MIBR GC") and its "lineup inclusiva" (card 488's posts never say Game Changers). It never takes "a game
    changer", "these buffs are game changers", a bare "gc" or "GCC", all of which the old pattern matched.
  - The name must be in the post's lead: the title and first paragraph, the next line after a short kicker, and the
    quoted post's lead. A tag counts anywhere. So THESPIKE's Verno story ("MIBR GC tem acordo..." under LEIA MAIS) and
    nandoshowww's LEONES post (a Game Changers LCQ comparison in its second paragraph) stay news.
  - Where it applies:
    - the prefilter skips the post ("a Game Changers story: not covered");
    - triage rejects it whatever the model said, and also when the model calls the team a GC side;
    - a GC side's story inside another team's post gets no card;
    - the drafting step rejects a ready item that is one;
    - Results and Stats never cover a GC event or GC side. This check comes before George's tier1Events extras,
      because "Champions" also matched "Game Changers 2026: Championship São Paulo".
    - The prompts no longer call GC roster moves news.
  - **Replay** of the stored 26 h (613 posts, 386 verdicts; scratchpad `p4/replay_gc.py`, no model calls): 11 posts
    change, all Game Changers.
    - Card 483 has no post left, so no card.
    - Card 485 loses both its posts, so no card.
    - Card 488 loses its five conir posts. nandoshowww's Verno post, which had joined it, stays news; Verno is
      card 520.
    - brunopovoleri's bonzitt post, which had joined card 332, is out.
    - The two PCIFIC Cash Cup posts are skipped before triage.
    - Nothing else changes: card 520 (Verno), the LEONES post and card 484 stay as they were.
    - Results and Stats change nothing today: they stored 12 series in 14 days, none of them Game Changers.
  - **Model check** (2 triage calls, $0.065; `p4/model_check.py`): the same 16 posts with the code rule off.
    - With main's prompt, every GC roster post was news (70-72).
    - With the new prompt, 9 of the 11 GC posts are rejected as Game Changers. A tenth (a Cash Cup gameday post) is
      rejected as hype, as before. THESPIKEBR's 483 post is still news (55); the code rule catches it.
    - The Verno, LEONES and Aurora controls are judged as before.
    - Card 484 (G2's thank-you to evanurfps) is not news under either prompt in that batch, so that change is batch
      variance.
  - **Gaps:**
    - A GC side named without GC (G2 Gozen, KRÜ Blaze) in a post that never names the circuit is left to the
      model; the prompt now names G2 Gozen.
    - A main-scene move whose lead names a GC title ("FNATIC sign Game Changers champion X as coach") is also
      dropped.
- **Elevate carries 🇧🇷** (vlr.gg, RocketBullets), not the org's 🇺🇸.
  - `news/roster.py` `TEAM_FLAG_CALLS = {"G2": "🇺🇸", "ELV": "🇧🇷"}` is applied in `build_roster_index` and
    `Desk.teams`. A roster rebuild that writes each org's Liquipedia country back (G2 🇩🇪, Elevate 🇺🇸) can't undo
    either call.
  - Before this, G2's 🇺🇸 was only the data row and a docstring.
  - Card 500 read "LEONES take the series 2-0 against Elevate 🇺🇸"; it now reads 🇧🇷.
- **Reddit: no app to register.** Checked 18 Dec, 23:00 UTC.
  - Reddit's own page (developers.reddit.com/app-registration) is for existing apps only: "Starting January 12, 2027,
    we'll begin removing API access for apps and users that haven't registered ... Remaining public API access will
    end in March 2027."
  - New requests for public API access closed on 31 Oct 2026. Reddit announced this on 30 Sep (Decrypt and PPC Land
    quote its changelog; TechCrunch has the January and March dates). Reddit's own help pages answer 403 to the desk.
  - Arctic Shift's newest posts are still 17 Dec 17:52 and 18:04 UTC, so the desk reads no Reddit at all.
  - The `reddit` route has no OAuth code and reads no secrets. An app George already has could still be registered
    before 12 Jan, but it would stop working in March 2027.

## Phase 5: one card per team per post (19 Dec, George: "look at the duplicates")

- **What happened.** One RocketBullets post (07:11:50 UTC, "ANY QUESTIONS GAMING 🇨🇳 HAVE QUALIFIED FOR VCT CN" and
  its five players) made cards 538-543.
  - Triage listed each player as a story of its own (kind REPORT, team "Gaming").
  - `news/splits.py` `group` folded only roster moves of the post's team into its card, so each REPORT became an
    item `#1`-`#5` with its own focus, and every item was written.
  - The siblings never meet in dedupe, by design: their `src|`/`text|` keys carry the focus, the same-story check
    skips the same post, and their event keys are per person.
  - Card 543 came four minutes later only because `maxDraftsPerTick` is 5: it was the sixth item of the same post.
  - The same thing made 354-357 (Nongshim's Hall of Fame), 417 (flyuh), 462 (marteen) and 531 (Saadhak).
- **The rule now** (`news/splits.py` `group`; George's 14 Dec call "make them into different tweets" stands):
  - Every story about the post's own team, of any kind and whoever it names, is that team's one card, with its
    people named on it (`item.people`).
  - Another team's stories are one card per team, whatever their kinds, and another region's announcement one
    card per region, as in round 2: an item `<key>#<n>` with a focus, which first joins a card that already has
    its story (dedupe), else makes its own. Six cards at most from one post (`MAX_SPLIT`).
  - `desk/tick.py` is as on main apart from two comments.
  - The writer's people note fits the story (`news/draft.py` `people_note`): one team's roster moves keep
    `PEOPLE_NOTE`; any other story with several people gets `STORY_PEOPLE_NOTE` ("the post's one story", never
    "one team's moves").
- **A former team is no story** (`news/splits.py` `former_only`, in `clean_others`). Drafts 389-391 came from
  S1Mon's post (16 Dec): "His 2024 EDG teammates will be there on new teams:" and three lines, "ZmjjKK 🇨🇳 → XLG",
  "nobody 🇨🇳 & CHICHOO 🇨🇳 → Trace", "Smoggy 🇨🇳 → BLG". Triage called the four signings news.
  - Another team's story goes when the post names its person as someone's former teammate (a possessive, then
    "former", "ex", "old" or a year, then "teammates": the sentence, and the list under it when it ends with a
    colon), or names its team only as someone's former team ("ex-Global Esports", "former Sentinels", "formerly
    of", "(from GE)", "Sentinels' former coach").
  - "Former teammates TenZ and Sick reunite at Sentinels" has no possessive and stays a story; so do round-ups.
    The post's own team is never checked.
  - In five days (77 posts with other stories, 184 stories) it drops exactly those four.
- **"Gaming" for Any Questions Gaming.** No code cut the name: the triage model returned team "Gaming" (and the
  headline "Gaming have qualified..."), and nothing put it back.
  - `find_team("Gaming")` fails, "gaming" is a generic team word, and the post writes "GAMING 🇨🇳", so the subject
    stayed "Gaming" with a flag. The writer named the team in full on 538, 539 and 542 (it read the post) and
    followed the focus team "Gaming" on 540, 541 and 543.
  - `news/triage.py` `full_team_name` runs on the model's answer first in `finish_verdict`: a team the roster does
    not know becomes the roster team whose name or alias holds it as a run of words, when exactly one does and the
    post writes that name in full. Any other name stays as it is, so the main story and its team's other stories
    keep one name and stay one card. The headline is fixed the same way, unless it already names the team in full.
  - In five days of verdicts (3,405 items) it changes two names: "Gaming" to "Any Questions Gaming" (this post) and
    "Globant" to "9z Team" (erafps, "9z Globant 🇨🇱 takes map 1"). The other 46 unresolved team names stay.
- **Replay** (scratchpad `p5/replay2.py`, no model calls):
  - The 23 split posts since 14 Dec made 28 cards; now they make 8. What goes: 266-270 (Fire Flux), 258 (Faded,
    RRQ), 355-357 (Nongshim), 389-391 (S1Mon's old teammates), 417 (flyuh), 462 (marteen), 531 (Saadhak) and
    539-543 (AQG). Apart from 389-391, each is a story about its post's own team, which now goes with that post's
    main story (named on its card, or folded with it where that story joined an earlier card: 258 into 191, 531
    into 506).
  - No other-team or region card comes out of them. The other-team and region stories left (Hotspawn's three
    draws, YFP in nandoshowww's list of 12) join the cards they joined on prod (210, 190, 199, 532).
  - MIBR, 2GAME (nandoshowww) and Xipto Esports (Hotspawn) are no story now under the 14 Dec rule that a bracket or
    qualification post is one card, which came after those posts; on prod they joined 199 and 182.
  - The last 48 h: 82 news cards from 76 posts. Only two posts made more than one card, 538-543 and 461-462, both
    one team: one card each.
  - Every person the merged cards name has a verified or written flag, so none of them would hold.
- **Model check** (2 drafting calls, $0.118; `p5/model_check.py`, run before the per-team rule came back; neither
  post has another team's story, so both are the same under it):
  - AQG: one card, "Any Questions Gaming 🇨🇳 have reportedly qualified for VCT CN", with all five players and their
    roles, the head coach and staff, and no hold.
  - Sentinels: one card about marteen and valyn. It is held, as 461 and 462 were, by the existing "team is not
    named in the post" check.
- **Shared files** (line numbers on lane/intake):
  - `engine/desk/tick.py`: comments only, 925-927 (`_split` docstring) and 945.
  - `engine/news/draft.py`: 25 (import), 163-174 (`STORY_PEOPLE_NOTE`, `people_note`), 314 and 372 (use it).
  - Tests: `tests/news/test_splits.py` (one card per other team, whatever its kinds; the post's own team's stories
    are one card); new `tests/core/test_one_card_per_team.py`, `tests/news/test_team_names.py` and
    `tests/news/test_former_team.py`.

## Phase 6: a confirmed transfer moves the roster (19 Dec, the photos lane: Sharks still active on XLG)

- **Why the roster never moved.** `engine/data/roster_people.json` is baked into the image, and `Desk.people` read
  it once per process. Only hand-run roster checks ever changed it (roster2 on 14 Dec, a few small edits since).
  - `news/lptransfers.py` turned each portal row into a news item and nothing else. No code moved a roster row,
    and there was no roster state in Firestore.
  - A move the desk had already read on X was stored as skipped ("already read"), so neither path reached the
    roster. Sharks's exit was drafted as #514 on 18 Dec, and his row still said XLG, active, joined 13 Jul.
- **The fix.** The sweep that reads a confirmed move now moves its person (team, role, squad status, join date)
  before that tick triages. No new Liquipedia call: the moves come from the portal page the lane already reads
  every 30 minutes, through the relay.
  - `news/rostermoves.py` (new), pure functions:
    - `from_page`: every portal row that touches the roster becomes a move, one per player, with the player's
      Liquipedia page (`parse_rows` now reads it).
    - `reconcile`: keeps this page's moves, plus stored ones from before the page's oldest day (they scrolled
      off). A stored move inside the window that the page no longer shows goes, because Liquipedia corrected or
      removed it. At most 400 (`MAX_MOVES`).
    - `apply`: lays the moves over the bundled rows, oldest first. The bundle's rows are never changed in place.
  - `news/lptransfers.py`: the collector returns the page's moves as `result["roster"]`.
  - `desk/context.py`: `Desk.people` is the bundle with the stored moves (Firestore `cursors/roster`,
    `{moves, at}`) laid over it.
    - Other instances (the board) read the doc again every 5 minutes (`ROSTER_TTL_S`).
    - `absorb_moves` stores a sweep, writing only when the moves changed, and returns what changed.
    - A moved player's own X account speaks for their new team (`source_recs` `speaker_team`).
    - Unreadable entries in the doc are skipped (`_readable`).
  - `desk/tick.py` `roster_moves`: stores the sweep and rebuilds the tick's roster index, sources and official
    accounts, so triage and drafting in that same tick already see the moved rows. It writes a "roster" lane note
    ("Liquipedia transfers moved 4 roster rows: Sharks left XLG Esports (2026-12-18); ..."). If storing fails,
    it records a "roster" error, the sweep's items still go on, and the next sweep stores the moves.
- **Row rules** (`apply`):
  - Joining a roster team, or a role or status change on the same team:
    - the team is set, and so is the role (coach or other staff role, sub, stand-in, else player; "Inactive"
      alone keeps the current role);
    - squad status is inactive if the new role says so, else active;
    - joined is the move's date.
  - Leaving for an off-roster team or for none: team and squad status become null and the join date goes, as on
    every teamless row in the bundle.
  - Which rows move:
    - Rows are matched by Liquipedia page first, then by handle among rows on either team, then teamless rows.
    - A namesake only on a third team is held, and the note says so.
    - A newer join date already in the bundle wins.
    - Streamer and creator roles are left alone, and Game Changers and academy teams are not roster teams.
  - A person the roster lacks gets a row only when they join a roster team, with Liquipedia's nationality flag.
- **Wording fix** (`news/lptransfers.py`, its own commit). A portal row "Team Liquid (Inactive) → Team Liquid"
  (nAts, 16 Dec) read "has been moved to Team Liquid's inactive roster". It now reads "is back on Team Liquid's
  active roster". That item went out as already read, so no card carried the wrong text.
- **XLG now** (its own data commit, from Liquipedia's XLG_Esports page and the portal):
  - Active players: happywei (since 14 Mar 2024), WsLeo (since 25 Nov, back from inactive), ZmjjKK and d4v41.
  - Staff: steady is head coach since 17 Dec (was "staff"), and Century (Liu Shiji, 🇨🇳) is assistant coach
    since 17 Dec (new row).
  - Gone: Sharks (18 Dec) and NoMan (16 Dec, inactive since October), now teamless. @noman_val speaks for no
    team.
- **The other stale rows.** The lane's 16 items since 14 Dec, against the bundle on c88c8ee:
  - Leavers still shown active: Sharks, plus 1 other, windett (Galatasaray).
  - Leavers still on their old team as inactive: 3, NoMan (XLG), Spear (Eternal Fire) and Verno (MIBR).
  - Joins and role changes the roster lacked: 9.
    - Kicks (TL), chloric (TH) and hiro (TH) were teamless.
    - Kachoww (TL), Jamelinho213 (TH) and Century (XLG) had no row.
    - steady's role and nAts's return date were missing.
  - That is 13 rows from the portal. With WsLeo and happywei from XLG's own page, the two data commits change 15.
  - The second data commit holds the nine non-XLG rows, so the bundle is right even if the portal scrolls past
    them before a deploy. With both data commits in, the 19 Dec portal changes nothing.
- **Limits.**
  - Only moves on Portal:Transfers are seen. A team page edit with no portal row (WsLeo's 25 Nov return) still
    needs a roster check.
  - New rows have no birthday or X account until a roster check adds them.
  - `team_accounts.json` staff accounts keep their team.
  - A stored move on the page's oldest day that Liquipedia later removes is kept.
  - Moves older than the newest 400 drop out of `cursors/roster`, so a roster check should fold them into the
    bundle, as these two data commits do.
- **Liquipedia calls.** 3, all 200, from the Mac directly, with no key and 35 s or more apart:
  - parse Portal:Transfers;
  - parse XLG_Esports;
  - one revisions query for Century, Kachoww and Jamelinho213's own pages.

  None went through the relay, so the desk's per-IP budget is untouched. The fixture
  `tests/news/fixtures/lp_portal_transfers_1219.json` is 16 rows cut from the first call.
- **Shared files** (line numbers on lane/intake-roster):
  - `engine/desk/tick.py`: 745-748 (`_read_source` hands the sweep to `roster_moves`) and 751-768
    (`roster_moves`). Nothing else.
  - `engine/desk/context.py`: imports, constants and `_readable` (11, 18-19, 31-38); `Desk` fields (53-56); `people`,
    `roster_changes`, `_read_moves`, `_use_moves`, `absorb_moves` (102-167); `roster_index` (194-208);
    `source_recs`, `moved_speakers` (216-254).
  - `engine/desk/store.py`: the collections docstring (17-18).
  - `engine/news/lptransfers.py`: docstring (13-15), import (32), `_PAGE` (59), `parse_rows` (83-100),
    `transfer_kind` (111-114, 121-122), `transfer_action` (146-147), `moves` (201), `collect_lptransfers`
    (280-282).
  - Data: `engine/data/roster_people.json` (15 rows) and `engine/data/sources.json` (six `speaker_team` values).
  - Tests:
    - new `tests/news/test_roster_moves.py` (12) and `tests/core/test_roster_moves_tick.py` (8);
    - `tests/news/test_lptransfers.py` (page, back from inactive);
    - `tests/core/test_photo_identity.py` (Sharks's row);
    - `tests/core/test_photo_standins.py` (NoMan's row, in the merge of main e18176b).

## Phase 7: X through the official X API (19 Dec, George: "we are lacking on the amount of news recieving")

- **Why the news dried up.** twitterapi.io closed its API on 19 Dec 2026. Every call has answered 410
  `service_discontinued` since 07:40 UTC, and the last X item was stored at 08:26. X was about 85% of the desk's
  intake (455, 535 and 548 X items on 16, 17 and 18 Dec).
- **The switch** (setting `xProvider`, default `"auto"`):
  - `"auto"` reads X through the official X API whenever `X_BEARER_TOKEN` is set, and through twitterapi.io only
    without it. `"xapi"` or `"twitterapi"` chooses one.
  - The token: Secret Manager `x-api-bearer-token`, env `X_BEARER_TOKEN`. `scripts/deploy.sh` mounts it once the
    secret exists. The run account needs its own grant, as for every other secret:
    `gcloud secrets add-iam-policy-binding x-api-bearer-token --project valbot-desk
    --member=serviceAccount:val-desk-run@valbot-desk.iam.gserviceaccount.com --role=roles/secretmanager.secretAccessor`.
  - `Desk.x_key(settings)` gives the lanes the key (an `xapi.XApiKey` for the token) and `Desk.x_key_name` names
    the missing one in the lane notes ("Off: X_BEARER_TOKEN is not set.").
- **`news/xapi.py`** (new) answers news/x.py's three reads in twitterapi.io's shape, so normalize_x, the clip lane
  and the day plan are unchanged:
  - search: `GET /2/tweets/search/recent`. The packed `from:` queries, the RocketBullets/VCTTracker retweet query
    (`is:retweet`) and the clip searches (`has:video_link`, `min_likes:`) are translated, `since_time` becomes
    `start_time` (at most 7 days back) and `until_time` becomes `end_time`. Every query fits 512 characters; the
    seed's 264 handles pack into 12 (twitterapi.io: 11).
  - one post or many: `GET /2/tweets?ids=`; the clip views read `public_metrics` only.
  - an account's own posts (the day plan): a search `from:PolymarketVAL -is:reply -is:retweet` in the window.
  - Quoted and retweeted posts come from one lookup per page, with their media (the photos lane gets official
    accounts' media keys, photos and video variants). Usernames come from `GET /2/users` once per author, then
    from the names kept in `cursors/x` (`xapi:users`, up to 4,000).
- **Cost** (X's pay-per-use price, read 19 Dec: $0.005 a post read, $0.010 a user, each billed once per UTC day):
  - The meter (`xapi.Ledger`) counts each post and author once per UTC day and the spend rows carry it
    (purposes `x`, `clips_x`, `clips_views`), so the $20/day cap sees X. The day's ids persist in `cursors/x`
    (`xapi:billed`), so a restart does not count them twice. X's own bill is the authority; two instances can
    each count a post once.
  - Under the X API, queries for non-official handles leave replies out (`-is:reply`, normalize_x drops them
    anyway), every query leaves retweets out except the aggregators' retweet query, and the safety sweep re-reads
    today (UTC) only, plus any gap the watermarks show.
  - Estimate from 16-18 Dec: 700-900 posts read a day, about $3.50-4.50, plus about $1.40 of authors on the first
    day. Clips perhaps $2-4. With Claude at $5-7 that fits the $20 cap, but less than before.
- **Field names, the one thing only a live call settles.** X's guides and data dictionary use `tweet.fields`,
  `author_id`, `referenced_tweets` and `note_tweet`; the API reference (OpenAPI 2.175) and the official XDK name
  `post.fields`, `referenced_posts` and `note_post`, with `author_id` only as an expansion. `xapi.SCHEMES` tries
  the guides' names, then the reference's, then the reference's with authors and references as expansions. It
  moves on after a 400 about those parameters, or a 200 whose posts have no times or authors, and keeps what
  worked in `cursors/x` (`xapi:scheme`). A 400 is not billed.
- **Stops.** 401 (token), 402 (credits or spend cap), 403 (app), 410 and a 429 for the 15-minute window stop the
  sweep at once and keep every watermark; the next sweep reads the gap. A per-second 429 with a Retry-After of
  10 s or less is tried again in place. twitterapi.io's 410 now reads "twitterapi.io has closed its API (19 Dec
  2026) — X lane off until the X API token is set".
- **Tests** (`tests/news/test_xapi.py`, 26): fixtures `xapi_news.json` and `xapi_clips.json` are the desk's real
  posts of 18 Dec (RocketBullets' LYON roster, erafps quoting it, VCTCNPosting quoting ari's qpert report, RRQ,
  Elevate, a vctpacific reply, FUT's ace video and unked's long LFT post through RocketBullets' retweets) in the
  X API's shapes, with made-up user ids, media keys and counts. They are built from the docs: no call to X was
  possible. `scripts/xapi_canary.py` makes one small read once the token exists (about $0.10-0.30), prints which
  field names X took, and saves X's answers to replace these fixtures.
- **Catch-up** (setting `newsCatchupUntil`, a UTC time, `""` off). Until then, news up to 24 h old is drafted
  whatever `newsMaxAgeHours` says (never less than it), then `newsMaxAgeHours` alone again, with no second
  change needed. The first sweep on the X API reads each handle back to its last good read, up to 24 h; with the
  12 h limit, most of the outage's posts would be skipped as stale. Set it to the switch's deploy time plus 24 h:
  `board_post /board/settings {"newsCatchupUntil": "2026-12-20T18:00:00Z"}`; `""` ends it early. A time more than
  7 days ahead is refused. `desk_config` takes the tick's time for it (`desk/tick.py` 166).
- **Google News** (`news/gnews.py`, new; source row `rss:googlenews`, shipped **off**). A Google News search feed
  (`q=VALORANT when:1d`) lists other sites' articles. On 17-19 Dec it carried 62, 11 of them Sheep Esports, which
  Cloudflare keeps from the desk's own reads.
  - Each kept item is the article itself: credited to its own site from the entry's `<source>` ("[Sheep
    Esports]" when reported; confirmed news carries no credit, George's rule), never to Google. The headline
    loses Google's " - Site" tail. The link is unwrapped to the article's own address: an old-style id holds it,
    a current `AU_yqL` id takes Google's article page (signature and time) and one batchexecute call. That is two
    requests, at most 8 a sweep, newest first, each address kept in the rss cursors (`gnews:links`). An item waits
    for its address; after 3 refusals it keeps Google's link. The feed is read every 15 minutes.
  - Only news sites are kept (`gnews.SITES`, or the row's own `sites`): Sheep Esports, Pley.gg, TalkEsport,
    Esports.net, Inven Global, Players, Esports News UK, games.gg, Insider Gaming, Dexerto, Dot Esports, Lion
    Esports, GosuGamers, Esports.gg, Upcomer, EGW.News and GameRiv. Never a site the desk already reads through
    another RSS row (its feed brings the text). Robinhood's prediction markets, Riot's match pages, Weverse,
    YouTube, guides and the rest are left out, and so is anything over 26 h old. The prefilter still drops other
    games (TalkEsport's League of Legends story).
  - **Why it is off.** The feed's own `<copyright>` says it is "made available solely for the purpose of
    rendering Google News results within a personal feed reader for personal, non-commercial use". The desk is
    not that, so turning the row on (`/board/sources`) is George's call. batchexecute is Google's own page
    API, not a documented one, and can change without notice.
  - Tests: `tests/news/test_gnews.py` (9) on the feed recorded 19 Dec 15:23 UTC (12 items), Google's article
    page cut to its signature element, and one recorded batchexecute answer (G2 Gozen and eva, Sheep Esports).
    To record them: one feed read, one page and one batchexecute call from the Mac. A test bug, fixed before
    the commit, also made one real run of the feed, 6 page and 6 batchexecute reads plus the Hotspawn and VLR
    feeds; nothing was written anywhere. The tests now refuse any real request.
- **Prefilter: a news account's statement that ends with a question** (`news/prefilter.py`
  `statement_then_question`). A news account (tier `trusted_report`, or a post an aggregator retweeted) states
  something in a sentence of 6 words or more, then ends by asking its followers. That goes on to triage instead
  of "question without a report". A teaser (`HYPE`) is no statement.
  - Examples: THESPIKEGG's "🚨 Agent buffs are on the horizon for 2027! … Which agent needs a buff the most?"
    (16 Dec), and Smurfistcom's Team Liquid roster and Riot's 2.5 million bans.
  - Of the 80 posts dropped that way on 15-18 Dec, 8 now reach triage: these 6, plus Zikz's Masterclass leak and
    FUT's reverse sweep, which today's code already lets through.
  - Still dropped: questions with nothing stated (RocketBullets' "will we get a Spanish agent?"), signal accounts
    (VCTCNPosting's 11) and polls that end with a statement (kuulvibes).
  - A headline question over a report, like maisesportsbr's "FIM DO PDL EM DOBRO?", is the one shape left.
- **Relayed interview quotes** (`news/triage.py` `quote_relay`, `QUOTE_KINDS`; `news/relayquote.py`
  `source_line`, `speaker_row`).
  - A news account's own X post (tier `trusted_report`, English, a 12+ word quote that triage marks
    `relayed_quote`) is a Quotes-tab card too, not only the trusted aggregators'. Sheep Esports' nyshAA and Team
    Liquid's Berke (16 Dec) were news STATEMENTs, and erafps' lukxo on canezerra (17 Dec) was rejected as
    interview_without_event.
  - Only a post triage calls a STATEMENT or nothing (kind NONE) becomes a quote card, for the aggregators too. A
    roster move, a game update, a report or a result that carries a quote stays a news card. Triage marks
    `relayed_quote` on Riot's own announcements as well: on the 16-18 Dec replay, RocketBullets' "Riot confirms
    Neon nerfs are coming in 2027" (a GAME_UPDATE card on 16 Dec) became a held "🎙️ Riot on upcoming Neon nerfs"
    quote card. It now joins THESPIKEGG's agent-buffs card.
  - Source: when the post names none, the account that published the words. That is the post it quotes, the post
    an aggregator retweeted, or a news account's own post ("[@Sheep_VALORANT, Dec 16]"). An aggregator, or an
    account that only relays (`news._resolve.RELAY_ACCOUNTS`), is never the source.
  - A speaker the post writes as a possessive without its apostrophe ("Lukxos 🇧🇷 opinion on Canezerra") is the
    roster's player.
  - saadhak on LEVIATÁN 2027 and lukxo on canezerra, the misses in this phase's first report, were triaged on 17
    Dec, before round 3 went live (val-desk-00021, 18 Dec 19:05 UTC). The round-3 code already makes both quote
    cards.
  - Known gap: two accounts relaying different excerpts of one clip make two cards. On 17 Dec erafps' 14-word
    lukxo card came 42 minutes before RocketBullets' 43-word one. The quote key is the speaker plus the start of
    the passage.
- **Replay 16-18 Dec** (main 733618c before, this branch after). There is no X to read, so this replays the
  1,630 items the live desk stored.
  - Prefilter, free: 972 of the 1,630 items reach triage before and 976 after (16 Dec 269 → 272, 17 Dec 352 →
    353, 18 Dec 351 → 351).
  - With model calls ($0.55 in all): only the 19 posts the changes can alter, each step 30 minutes.
    - Before: 4 news cards (1 held, 1 skipped by the writer) and 6 quote cards (2 held, one of them "Riot" on Neon).
    - After: 7 news cards (1 skipped by the writer) and 8 quote cards (2 held: Berke for a flag, Rob Moore for a
      source).
    - New: THESPIKEGG's agent buffs (RocketBullets' Neon post joins it), Smurfistcom's Team Liquid roster and
      2.5 million bans cards, and the nyshAA, Berke and erafps lukxo quotes. Gone: the held "Riot" quote card, and
      Berke's news card, now his quote card.
    - The two valohabercisi posts read differently between the runs because they shared a triage call with the
      new agent-buffs post: model variance, not the change.

## Phase 8 (19 Dec): official markers, one card per clip, the X switch

- **Official markers in other languages** (`news/_validate.py` `OFFICIAL_MARKERS`; triage and gate 13 use
  `_OFFICIAL_RELAY`). A line that opens with "[X]" or "X:" for X in OFFICIAL, OFICIAL (Spanish, Portuguese),
  OFFICIEL (French) or RESMİ (Turkish) marks a news account's relay of an official post: confirmed, so no
  "reportedly" and no credit.
  - Examples from 16 Dec: Smurfistcom's "🐴 RESMİ: Team Liquid, VCT 2027 kadrosunu duyurdu." (the phase-7 replay
    wrote "Team Liquid have reportedly unveiled their roster") and nandoshowww's "🚨OFICIAL: AS 12 EQUIPES QUE VÃO
    DISPUTAR O KICKOFF AMERICAS 2027".
  - Turkish writes RESMİ, RESMI, Resmi or resmî. Python's case-insensitive match takes İ, I, i and ı as one letter
    (JavaScript's would not). The circumflex and a decomposed dot (NFD) are spelled out. A word in a sentence
    ("ilk resmi maçında", "C'est officiel", "OFICIALMENTE") is no marker.
  - The 2,525 stored posts of 14-19 Dec held no other label form: news accounts post in English, Portuguese,
    Turkish, Japanese, French and Spanish, and the 51 Japanese ones use no 【公式】 label.
- **One card per clip** (`desk/relayquotes.py`; `news/relayquote.py` `same_clip`, `better`, `may_beat`). On 17 Dec
  erafps relayed lukxo on canezerra at 22:32 UTC (15 words, "original clip from @LevialorantBR"). RocketBullets
  relayed a longer excerpt of the same clip 42 minutes later, and the phase-7 replay made two cards of it.
  - A relay joins the card of its clip: the same speaker (the roster handle) within 24 hours, and the same clip post
    (`x:<id>`, quoted or linked) or video (`v:<media id>`, kept when X reshares it), or 8 words in a row that both
    excerpts have. The two lukxo relays share 12: "I hate this guy. Congrats to the team that put him in".
  - When nothing shows it but the speaker has a card that day, the desk's same-story check (`news/samestory.py`, one
    haiku call over at most 5 of the speaker's cards) decides. Its prompt is not changed.
  - The card keeps the excerpt the quote rules prefer: 35-80 words first, then no [unclear] gap, then the longer quote
    up to 80 words. A tie keeps the card's own words. The text only changes while George has not touched the card,
    and a card that can be posted never turns into a held one. A relay that names no source takes the clip's.
  - Before the writer is asked: a relay whose longest passage cannot beat a card that is complete (35-80 words, no
    gap, a source) joins it with no model call.
  - `cache/quoterecent` lists the relayed-quote cards of the last 48 hours. After a deploy it is built again from the
    drafts.
  - Replay of the 11 quote posts of 16-18 Dec: main 5800f2b made 8 quote cards (2 held), lukxo's clip twice (#6 erafps,
    15 words; #7 RocketBullets, 43 words). This branch makes 7: one lukxo card with RocketBullets' 43 words and
    erafps, LevialorantBR and RocketBullets as sources. The other six are unchanged. Spend: $0.08 new on the before
    run, $0 after (cached), and the join made no model call.
- **The X switch** (George's token, 19 Dec). When the runbook was written it had already run: secret
  `x-api-bearer-token` version 1 (16:05 UTC), the run account's grant on it, `X_BEARER_TOKEN` mounted from revision
  00041-2fj (16:09), `newsCatchupUntil` 2026-12-20T16:10:00Z, and `cursors/x` `xapi:scheme` "tweet".
  - The sequence, for a new token or a rebuild: read the state (`gcloud secrets versions list` and
    `get-iam-policy` on the secret, the service's secret env); grant the run account
    `roles/secretmanager.secretAccessor` on the secret (Phase 7 above); `bash scripts/deploy.sh` from the checkout
    being shipped; the canary with the token on stdin; then the catch-up, its time computed when it is set:
    `UNTIL="$(date -u -v+24H '+%Y-%m-%dT%H:%M:%SZ')"` and `board_post /board/settings {"newsCatchupUntil": "<UNTIL>"}`.
    Check the X lane note on `/board/health`, new lane-x items and `spend/<day>.by.x`.
  - To stop X at once: `{"xProvider": "twitterapi"}` (twitterapi.io answers 410, which nobody bills). `"auto"`
    turns it back on.
  - The first read cost about $4.40, between 16:10 and 16:28 UTC: up to 24 hours back for each handle, 591 posts
    and 143 authors. After that it ran at about $0.15 an hour (16:28-16:42 UTC), all of it new posts in the news
    sweeps; the clip lanes billed nothing new in that time.
- **X's own answers as fixtures** (`tests/news/fixtures/xapi_live.json`): the canary's search page (VCT Pacific's
  birthday photos and Karonvlrt's clip) and its `/2/users` answer, unedited.
  - A test runs them through the fast sweep. The desk asks with the field names X took, and keeps the posts, the
    photos, the video thumbnail, the author (151,723 followers) and the $0.02 bill exactly as the canary counted
    them.
  - The first sweep test takes its field names from that answer. VCT Pacific's user record in `xapi_news.json` is
    now X's own.
  - The rest is still built from the docs (replies, quotes, retweets, long posts, the clip lane, the fallback names,
    errors), because the canary's two posts had none of those.
  - X's own answers also carry `entities.mentions`, a `media_key` on each pic.x.com link and the
    `x-rate-limit-limit`/`-remaining`/`-reset` headers. The desk reads none of them.
  - Open: no real 429 has been seen yet. A 429 is read by its Retry-After header or the body's `retry_after`, which
    come from the docs, not from `x-rate-limit-reset`. Without either it waits 1, 2 and 4 s, then stops the sweep
    and keeps every watermark.

## Phase 9 (19 Dec): links written out, one X bill for every instance, the 429 reset, the X spend guard

- **t.co links written out** (`news/xapi.py` `expand_links`, `_legacy`). The full reads have asked for `entities`
  since phase 7; the account read (the day plan) now does too. A field costs nothing: X bills each post and user an
  answer returns (the canary asked for entities and was billed $0.005 a post and $0.010 a user).
  - Each t.co link in a post's words becomes the address X gives for it, in place. A link X gives no address for
    stays. A long post takes its links from its note.
  - The links X adds for photos and videos are taken out (a `media_key`, pic.x.com, or `.../photo/N` and
    `.../video/N`, another post's video shown again included): the media come with the post. They were in the text
    until now: 319 of the 548 X posts of 18 Dec (twitterapi.io) and 126 of the 185 since the switch carried media
    and a t.co. A post whose only words are its photos' link keeps its text, so its quote still reads as one
    (RaGe1030's quote of VALORANTLeaksEN, 16 Dec).
  - Where the links led, in the 124 stored X posts of 15-19 Dec that reached triage (161 links, resolved one a
    second): 48 photos and videos, thespike.gg 21, YouTube 18, twitch.tv 16, X posts 10, valorant4jp.com 7,
    sheepesports.com 6, valorantesports.com 5, lionesports.com, valorantnews.jp and e-sportsgg.com 4 each, 18 others.
    No reddit.com and no vlr.gg link.
  - Replay of those 124 posts through `relays_report` (triage's cap on signal and discovery accounts, and gate 20):
    28 now relay a report. 27 are trusted reporters, whose tier needs none; the other is VCTCNPosting's joke about
    mevius (rejected, NONE). No verdict changes. ari's two leads (Weibo and BABYBAY; qpert to Weibo as assistant
    coach) link lionesports.com, which `_NEWS_SITE` does not list (discovery's `NEWS_HOSTS` does), so they stay leads.
    Adding it is a gate change in `news/_validate.py`; not made.
  - The clip join (`relayquote.clip_refs`) now sees a linked X post: VCTCNPosting's 18 Dec post adds
    `x:2133650632435462502`. A reshared video was already joined by its media id.
  - A Reddit or forum lead's linked X post (`discovery.primary_item` reads it with `fetch_tweet`) and George's posts
    on the day plan (his polymarket.com links) now carry their real links.
  - Watch: the writer's prompt says no links and copycheck refuses one in the tweet. Source texts now carry readable
    links; no draft test shows one coming through.
- **One X bill for every instance** (the coordinator's clips_views question).
  - (a) The views read is billed through the ledger: `desk/clips.py lookup`, `news.x._get`, `xapi.get`, `_answer`,
    `LEDGER.charge`; the clips_views row carries its figure.
  - (b) Only the x lane's sweep loaded and stored the bill (cursors/x `xapi:billed`). The clip searches and views, a
    pasted link (the queue step, before the sweep's load), a Reddit lead's linked post and the day plan billed in
    memory, kept only when the same instance swept X again. The tick runs intake before clips, so a views read always
    saw the day's bill; what it billed was lost when the next sweep ran on the other instance (max 2) or after a
    restart. One clip post read at 16:50 is missing from the stored bill.
  - (c) Recomputed at 17:24 UTC with per-day dedupe (the stored ids plus the 81 clip posts read since the switch):
    664 posts and 146 users, $4.780. Stored: 663 posts, $4.775. The meter since the switch: $4.771-4.791 (the
    morning's twitterapi.io rows are known to the cent). They agree.
  - clips_views was $0.1296 (n 26) before the switch. The 16:28 read billed $0.175, 35 posts X had not billed that
    day (the morning ran on twitterapi.io); the 16:50 and 17:10 reads billed $0.000 (n 28, 29). The ~$0.09 a call
    was the first read spread over two.
  - Fix: cursors/xbill holds the day's ids for every instance, merged in a transaction (`xapi.merge_bill`,
    `Desk.sync_x_bill`). The tick reads it before its first step and stores what each step billed after it; the day
    plan reads it before its read and stores after. A sync after a step that read nothing does nothing; a failed one
    is tried after the next step. A doc of an earlier day adds nothing, and the ledger's day only moves forward (a
    tick started at 23:59 reads after midnight). cursors/x `xapi:billed` is read once more on the deploy day, then
    dropped.
  - The views lane: the clips lane runs every 10 min and reads views every second run (`REFRESH_EVERY` 20 min less
    2 min slack: 16:28, 16:50, 17:10). Each read takes the drafts under 48 h old (not skipped or duplicate) and the
    waiting posts, every read while under 3 h old and about hourly after. Each post is billed once a UTC day, so the
    first read after 00:00 UTC pays for the set again. Steady cost: the distinct posts read in a UTC day at $0.005,
    19-76 a day on 15-19 Dec: $0.10-0.38 a day, about $0.25.
- **The 429 reset** (`xapi._retry_after`, `_problem`). Retry-After first, then the body's `retry_after`, then X's
  `x-rate-limit-reset` header (unix s, sent on every answer, any case) and 1 s more. A wait up to 10 s is waited for
  (three times at most); a longer one stops the sweep at once with its watermarks kept, and the error names the
  reset time from the header. X's real 429 carries no Retry-After, so before this a used-up window cost three
  retries 1, 2 and 4 s apart.
- **The X spend guard** (Settings `xDailyCapUsd`, default $8, 0-50; 0 stops X reads). `Desk.x_key` puts it on the
  XApiKey. Once the day's bill (UTC, as cursors/xbill and this instance know it) reaches it:
  - `xapi.get` answers 402 "X reads paused: X's bill today (UTC) is $8.02, at the xDailyCapUsd cap of $8.00; X
    reads resume at 00:00 UTC" without asking X.
  - The x lane does not start its sweep: every watermark is kept and the lane note is that sentence. A sweep that
    reaches the cap stops at its next read with the same sentence, not "X lane off".
  - The clips lane and its views note say it, a pasted link fails with it, a Reddit lead drafts as reported (as when
    any X read fails), and the day plan keeps the posts it has.
  - At 00:00 UTC the bill starts at $0 and reads go on. Claude's lanes run on; capUsd stays the desk's whole cap.
  - It counts the desk's reads only (the canary or a script with the same token is not in it), and one answer can
    pass it by a page at most (100 posts with their quotes and authors).
- Tests: `tests/news/test_xapi_links.py` (12), `test_xapi_bill.py` (16), `test_xapi_guard.py` (9); the sweep,
  canary and account tests in `test_xapi.py` read the links written out, and the restart test goes through
  cursors/xbill. ari's quoted post in `xapi_news.json` carries its real lionesports.com link.
- Shared files (line numbers on lane/intake9): `desk/tick.py` 231 (sync before the first step), 256 (after each
  step), 806-807 (a lane's own note); `desk/context.py` 16, 107-133 (`x_key` cap, `sync_x_bill`); `desk/board.py`
  14, 153-154, 158 (the day plan); `desk/clips.py` 1156-1159 (paused); `desk/settings.py` 112-116, 139, 141;
  `news/x.py` 64-66, 471-472, 486, 489, 567-570.

## Phase 10 (19 Dec): why Reddit stopped, and the clips judge's token budget

- **Cause: Arctic Shift stopped taking in posts, for all of Reddit.** Our query is right: it returns every post up
  to the stop.
  - Newest posts at 20:30 UTC on 19 Dec: r/VALORANT 17 Dec 18:04:53, r/ValorantCompetitive 17:52:55, AskReddit
    18:10:06 (taken in at 18:10:12), r/news 18:09:34, r/funny 18:04:48. Comments stop at the same time.
  - Its maintainer on GitHub (ArthurHeitmann/arctic_shift issue 99), 18 Dec 00:18 UTC: Reddit "started blocking
    something". At 12:34 he could not say yet; it "might take a couple of days".
  - The desk had been saying so every hour since 18 Dec.
- **No route without an account answers** (19 Dec, 20:30-20:45 UTC, plain reads with the desk's User-Agent):
  - Arctic Shift's other endpoints read the same archive.
  - PullPush: its newest posts are from 13 Oct 2026; r/ValorantCompetitive timed out.
  - Reddit from the Mac:
    - `new.json` gave a 403 block page and api.reddit.com a 403.
    - `new/.rss` gave an empty 404 feed, then a 429.
    - old.reddit's RSS redirected to login.
  - Reddit through the relay: `new.json` gave a 429, and every RSS shape gave an empty 404 feed (hot, new, `.rss`
    with no slash, search, the front page).
  - From Google's servers: the same, on 18 Dec (phase 2).
  - Left alone by the rules: an account, an OAuth app (new requests closed 31 Oct), a login, payment, and any
    disguise. Paid Reddit data vendors exist (ScrapeCreators and anyapi through Firecrawl, for example).
  - Arctic Shift stays the route. It is read every run, so Reddit comes back with it.
- **What changed** (`news/reddit.py`):
  - The re-read runs from the newest post the archive has given (cursor `reddit:newest:<sub>`). It used to run from
    the last read, and every empty read moved that on: on the archive's return it would have read 6 h back
    (r/ValorantCompetitive) and 15 min (r/VALORANT). Now, while the archive is stopped, the window stays at
    newsMaxAgeHours (12 h).
  - When the archive returns, the first read reaches back 12 h and no further, so posts it takes in late (a backfill
    of 17-19 Dec) stay out. In normal running the window is as before, from the newest post instead of the read
    (a few minutes earlier).
  - The lane note says it on every run instead of "0 items from 2 checks": "No Reddit news: Arctic Shift has taken
    in no Reddit post since 17 Dec 18:04 UTC (50 h, newest r/VALORANT post)." The error row stays hourly.
  - A subreddit whose newest post is not known yet is asked for it once: two requests on the first run after the
    deploy. While the archive is stopped it is asked again once an hour.
- **Reddit on 14-17 Dec** (production items, read-only):
  - 58 items: 24, 9, 16 and 9 a day. 14 Dec holds the route's first read (9 at 03:22); 17 Dec stops at 18:04.
  - Outcomes: 1 card (Bstrdd stays with MIBR GC, Game Changers, which George now leaves out), 2 that joined cards
    already made, 24 leads (Skipped), 16 rejected, 15 skipped.
  - The leads and the card hold 22 stories, leaving out TESFED (out by George's call) and one unclear post.
    - 17 also reached the board from X, the feeds or Liquipedia within a day; those lanes had them first 14 times.
    - 5 came only through Reddit, and all stayed leads: TalkEsport on Fnatic's sale, on its crowd investors and
      on the Pacific qualifier's hardware rule; Fnatic's own ownership post; the Pacific LCQ brackets.
  - Expected now: none a day until the archive takes in posts again. Then about 10-15 a day, as before, plus a
    one-time catch-up of at most 12 h.
- **Clips judge** (`desk/clips.py`):
  - Six answers stopped at max_tokens on 18-19 Dec: one clip at 720 five times (16:40 UTC on 19 Dec among them),
    and two clips at 1040 once. No batch of three or more ever stopped.
  - `JUDGE_TOKENS` (400, 320) is now (1200, 320) through `judge_tokens(n)`: 1520 for one clip, 1840 for two, 5040
    for twelve, at most 8000.
  - A lone clip that still stops is asked once more at twice the room (3040). Both answers are paid for, and the
    first stays an error row; a second stop leaves the clip waiting for the next run.
  - Production keeps only daily totals: $0.007-0.012 a clip judged on 14-19 Dec.
- Tests:
  - `tests/news/test_reddit.py`: the stall and the return (19 Dec's cursors, a backfill from 18 Dec kept out);
    three tests now also hold the newest-post cursor.
  - `tests/core/test_clips.py`: the budget sizes, and a lone clip cut once and twice.
