# Clips lane, round 2: post the most-viewed clips (lane/clips2)

George, 14 Dec 2026: "ideally we want to be posting the clips that have got the most amount of views".
The Clips lane now keeps each young clip's views up to date, drafts clips by views, and searches wider for
high-view clips. Code: `engine/desk/clips.py` (the lane), `drafts.py` (serving the counts), `settings.py`
(two new settings). I did not touch the page: the page2 lane shows the counts.

## What changed

**Views on every clip draft (ROUND2 contract 3).** Clip drafts carry `views`, `likes`, `reposts`,
`viewsAt` and `viewsPerHour` at top level, in `board_draft` (`/board/draft/<id>`) and in `/board/feed` rows.
- About every 20 minutes (the lane runs every 10 and refreshes views on every second run), a batched lookup
  (`/twitter/tweets`, 50 ids a call, calls 1 s apart, through news.x's paced GET with 429 retries) reads
  the current views, likes and reposts of the posts behind the clip drafts under 48 h old (all but skipped
  and duplicate ones) and of the posts that are still waiting.
- Each draft keeps `viewsHistory` (the last 12 readings, not served) and `viewsPerHour`: the climb over
  the last hour, or the average since the post went up when there is only one reading.
- Views never go down: a lower reading keeps the last one. When a post is gone or the lookup fails,
  the card keeps its last views.
- Clip drafts made before this change show the views their post had when it was found (`clip.views`,
  with `viewsAt` = when it was found). The first refresh after deploy replaces those with current views.

**Drafting by views.**
- Each clip is ranked on `rankViews`: its views, plus one hour of its current climb while the post is
  under 6 h old, so a clip that is still climbing fast can be drafted early. One hour is measured: 37
  posts under 6 h old, read twice 66 minutes apart, lost half their view rate in about 55 minutes.
- A kept clip is drafted once its rankViews reach `clipMinViews` (30,000 by default), or once it is among
  the `clipTopN` (5) most-viewed kept plays of the last 24 h. With those defaults, a busy match day
  drafts everything over 30k, and a quiet day still drafts its best five.
- A clip under the bar waits. Its views are read on every refresh (hourly once the post is 3 h old), and
  a later run drafts it if it climbs past the bar. After 24 h it expires, as before.
- A post under a fifth of the bar (6,000 by default) is not sent to Claude. It waits for its views to
  climb, and is dropped if it is still under 6,000 after 12 h. In the real run 31 of 167 posts never
  went to Claude this way.
- Claude judges the most-viewed posts first (still every account's best before anyone's second).
- One card per play. Kept posts of the same play (same player, play and opponent, or the same player in a
  video of the same length posted by two accounts) and reposts of the same video make a single card.
  The source is the most-viewed post. The others are listed on the draft in `clip.others` (author, post
  id, link, views) and `clip.alsoBy`, and as extra source links (one per account, 4 links at most; the
  page shows the first 3). A post that shows up later for a play that already has a card is added to
  that card's list. The card keeps its source: its video, caption and credit are not swapped.
- One account's own clips of a player are different plays unless the judge names the same ace, clutch,
  multi-kill or shot. Round 1 grouped them by length alone: in the run, three new FNATIC clips of Minny
  were held back as a day-old Minny round.
- A kept clip that shows no play (a walkout, a celebration, a reaction) goes to Held with "Check it is
  VALORANT" when it comes from a team or fan account and the post never says VALORANT: no VALORANT, VCT,
  event or distinctive agent name, and no VALORANT player from the roster. League accounts and accounts
  with VALORANT in the handle are trusted. This is for multi-game clubs: views-first judging put two
  Gentle Mates Rocket League posts in the run's top 10 as "Red Bull Home Ground" moments.

**Searching wider.**
- New `community` group: the fan clip accounts @VCTScrims, @round_vct, @Esports_stories and
  @ValorantHQQ, read every 10 minutes like the team accounts. The judge is told that these accounts
  re-post other accounts' clips, so it judges the clip itself.
- Discovery (hourly, Top order, last 24 h) keeps "viral" and replaces "scene" with two searches:
  "events" (VCT, Kickoff, Champions, Masters, Home Ground, Challengers, Game Changers; 50+ likes) and
  "plays" (ace, clutch, 4k, 5k, 1v2 to 1v5, collat, "what a"; 100+ likes).
- A 24 h read of an account group now goes up to 8 pages (it was 3 pages; the team accounts posted 69
  videos on 13 Dec).
- The judge rules are the same, with one line made explicit: ranked, deathmatch, scrim and stream clips
  are out even when the player is a pro, because only official events count.

**Health and spend.**
- New health row `clips_views`, for example "Views read for 5 clip drafts and 61 waiting clips." It
  starts with "Failed:" when the lookup does not answer.
- The `clips` note adds "N under the views bar", "N too few views" and "N dropped".
- New spend purpose `clips_views` (twitterapi.io bills 15 credits for each post returned, and at least 15 a
  call).

## How I proved it

**Tests.** `cd engine && .venv/bin/python -m pytest -q`: 476 passed, 2 skipped (main: 457 passed). 19 new
tests in `tests/core/test_clips.py` (views on drafts and their refresh, waiting under the bar then
drafted on the climb, the day's top plays, the unjudged floor and the 12 h drop, the most-viewed post as
the source, later posts listed on the card, a post gone from X, a failed lookup, 50 ids a call paced 1 s
and billed per post returned, viewsPerHour and rankViews, views only on clip drafts, the two settings'
ranges, 8 pages for a 24 h read, the held-moment check, one link per account, one account's clips of a
player). `tests/e2e/test_clips_e2e.py` now checks that no lookup runs before 20 minutes, then one lookup
and the new views on the card; `test_tick_e2e.py` checks the contract 3 fields on the page rows.

**Real run, in memory.** `scripts/clips_views_sample.py` (keys on stdin, MemoryStore, real twitterapi.io
and Claude, Sonnet 5.5) ran the lane on 14 Dec 2026 from 02:02 to 02:45 UTC: one run reading 24 h back,
then four runs 10 minutes apart. Nothing touched production; board_post was never called.
- Run 1 (70 s) read 180 video posts, 156 new. Over the five runs: 167 posts, 14 drafted, 7 the same play
  as a draft (listed on its card), 76 rejected (26 FURIA Counter-Strike Major clips, 26 Gentle Mates and
  Vitality clips, mostly Rocket League and Call of Duty, and 24 others such as skins, memes, ranked clips
  and behind-the-scenes videos), 53 waiting (36 kept under the bar, 17 under 6,000 views), 14 dropped
  under 6,000 after 12 h and 3 expired.
- The new sources counted: 20 posts from the fan clip accounts and 18 from discovery. The day's sixth
  biggest clip, HYUNMIN's 4K (79k views), came from the new discovery searches. Its frame shows
  "G2 Hyunmin" on the player cam, so the credit is right.
- Two views refreshes (02:24 and 02:45) read 41 and 39 posts for $0.012 together. Examples: marteen's ace
  went 244,876, 245,337, 245,754; TcK's showmatch clutch (@round_vct) went 2,223, 5,327, 10,122 in 43
  minutes (11,012 an hour). Health rows read like "Views read for 14 clip drafts and 25 waiting clips."
- One card per play, most-viewed source: marteen's overtime ace is FNATIC's own post (245k), with
  FNATIC_JP (151k), Esports_stories (68k) and redbullgaming (12k) listed. The live desk's round 1 card for
  the same ace (#193) credits @Esports_stories.
- Spend in the run: twitterapi.io $0.036 for searches (42 calls) and $0.012 for views (2 calls); Claude
  $0.72 for 131 posts. Claude did not see the 31 posts under 6,000 views.
- Where the bar sits: of the 48 kept VALORANT plays of those 24 h, 28 had 10k views or more, 12 had 20k,
  11 had 30k, 8 had 50k and 4 had 100k. 30k sits at a break: above it are the day's big team clips,
  below it the long tail of league clips at 10k to 20k. A quiet day still gets its best 5 (clipTopN).

**Top 10 clips by views** (views and likes at 02:45 UTC on 14 Dec; all from Red Bull Home Ground):

| # | Views | Likes | Account | What happens | Link |
|---|---:|---:|---|---|---|
| 1 | 245,754 | 4,268 | @FNATIC | marteen's ace in overtime at 12-12 against LOUD on Abyss | https://x.com/FNATIC/status/2131945097671696844 |
| 2 | 209,799 | 908 | @redbullgaming | FNATIC and LOUD's chaotic round 23 at 11-11 on Sunset | https://x.com/redbullgaming/status/2131944036823117974 |
| 3 | 169,618 | 3,874 | @Sentinels | canezerra's first clutch on the big stage, against G2 on Bind | https://x.com/Sentinels/status/2131959024598020401 |
| 4 | 109,023 | 1,661 | @Sentinels | OXY's "slowest Neon peek of all time" against G2 on Lotus | https://x.com/Sentinels/status/2131977943899582525 |
| 5 | 86,873 | 578 | @G2VALORANT | G2 and Sentinels steal aces from each other on Lotus | https://x.com/G2VALORANT/status/2131988912528867619 |
| 6 | 79,413 | 303 | @HYUNMIN_yt | HYUNMIN's 4K for G2 against Sentinels on Lotus | https://x.com/HYUNMIN_yt/status/2131992991481073844 |
| 7 | 54,701 | 2,739 | @Sentinels | Sentinels walk out for their first event of the season (no play: now goes to Held) | https://x.com/Sentinels/status/2131995899106865309 |
| 8 | 52,326 | 526 | @FNATIC | marteen's heroics to equalise against LOUD | https://x.com/FNATIC/status/2131943397565096226 |
| 9 | 49,900 | 243 | @FNATIC | Minny and kaajak sweep a round against LOUD on Sunset | https://x.com/FNATIC/status/2131941723081408733 |
| 10 | 49,619 | 340 | @FNATIC | a wild FNATIC round against LOUD on Sunset, marteen in the thick of it | https://x.com/FNATIC/status/2131940247533711547 |

The run also drafted two Gentle Mates Rocket League posts as Home Ground moments (58,775 views: a title
celebration "with this trio"; 53,919: a walkout). I left them out of the table. That is why the
held-moment check exists: judged again with the final code, the celebration was kept as VALORANT again
and went to Held; the walkout was rejected this time.

**After the run** I measured the look-ahead (the 37 fresh posts above) and cut it from three hours to one.
With one hour, the run's last draft (TcK, 10,122 views and 21,133 with the hour) would still be waiting.

## Deploy notes

- Nothing new to set up: no env vars, secrets, indexes or migrations. The lane uses the twitterapi.io and
  Anthropic keys it already has, and the same clipseen queries as round 1.
- Two new settings with defaults in code: `clipMinViews` 30000 (0 to 900,000) and `clipTopN` 5 (0 to
  50), changed through `/board/settings`. `clipTopN` 0 turns the top-plays rule off; `clipMinViews` 0
  drafts every kept clip, as round 1 did.
- The first tick after deploy reads the new community group 24 h back (up to 8 pages) and refreshes
  views at once, so round 1 clip drafts under 48 h old get current counts. Until then they show the
  views they had when found.
- New health row `clips_views` and spend purpose `clips_views`.
- Cost: a refresh reads about 40 posts for about $0.006 and runs 72 times a day, so about $0.45 a day on
  twitterapi.io on a busy weekend. Calls are 1 s apart through news.x's paced GET, which retries 429s;
  the live news desk shares the key. Claude: the new accounts and searches add posts and the 6,000 floor
  holds back the low ones; this run's 24 h read cost $0.72.
- The page (page2 lane, now on main) reads `views`, `likes`, `viewsAt` and `viewsPerHour` at top level,
  as served here. `clip.others` (author, tweetId, url, views) is there if the page wants "also posted by".
- The branch merges cleanly with main at e18ec45 (page2, photos2 and desk lanes in). In a throwaway
  worktree the merged tree passes 581 tests, 4 skipped (the 2 extra skips need numpy and OpenCV, which my
  venv lacks).

## Questions for George

1. Is 30,000 views the right bar? On Home Ground day it drafts 11 plays; quiet days get their best 5.
2. Moments (walkouts, celebrations, reactions): keep them, with the ones that never say VALORANT held
   for you to check, or post plays only?

## George's answers (14 Dec 2026)

1. "30k is fine": `clipMinViews` stays 30,000 and `clipTopN` 5.
2. "keep it to plays": no walkouts, celebrations or reactions. The judge gets a plays-only prompt
   (`JUDGE_SYSTEM_PLAYS`) and a kept clip whose play is "moment" is rejected with "a moment, not a play
   (plays only)", including clips judged earlier and still waiting under the bar. The new setting
   `clipMoments` (default false, through `/board/settings`) brings moments back, with the held check above.
