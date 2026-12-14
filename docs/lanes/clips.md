# Clips lane (branch lane/clips)

The Clips tab: VALORANT match clips posted on X in the last 24 hours. Each one becomes a draft George can paste
into X. A draft carries the caption in house style with `[@source]` last, the mp4 itself, the video's poster
frame as image 1 and a Riot Flickr photo as image 2.

Code:

- `engine/desk/clips.py` (new): the lane.
- `engine/desk/videos.py` (new): video storage.
- Hooks:
  - `engine/desk/tick.py`: one step, plus two clip rules in the photos lane's re-pick and New photo:
    image 1 is never picked again, and image 2 asks for the player first.
  - `engine/desk/board.py`: the `video/<id>` route, and redraws refused.
  - `engine/desk/drafts.py`: `board_draft` takes `hasVideo` and `video` from the draft.
  - `engine/desk/settings.py`: two defaults.
  - `engine/app.py`: one line in the MCP instructions.
  - `engine/news/claude.py`: an insist retry when the user message is content blocks.
- Tests:
  - `engine/tests/core/test_clips.py` and `engine/tests/e2e/test_clips_e2e.py`.
  - Small fakes added to `tests/core/conftest.py` and `tests/e2e/test_tick_e2e.py`.
- `scripts/clips_sample.py`: real samples, in memory.

## 1. What it does

It runs inside the tick, every 10 minutes, after `cards` and before `prune`. It starts only with 75 s of the
tick left, and it checks the tick's time and the spend cap between steps.

1. **Read X** with twitterapi.io advanced search, through the news lane's paced client (`news.x._get`). That
   client spaces requests 0.25 s apart and retries a 429 after 1, 2 and 4 s. Every query uses `filter:native_video -filter:replies
   -filter:retweets`. There are four groups:
   - **league**: ValorantEsports, valesportsna, vct_emea, vctpacific, valesports_cn, valesports_jp,
     valesportsbr, valesports_tr and redbullgaming, plus Settings `organizerAccounts`. 1 query.
   - **team**: 33 official team accounts, mapped to roster names in `TEAM_ACCOUNTS`. All were checked on X
     on 13 Dec. Settings `teamClips` turns this group off. 2 queries.
   - **clip**: Settings `clipAccounts`. Empty by default.
   - **discovery**, once an hour: two keyword searches over the last 24 h in Top order. One asks for
     `min_faves:400` and the other for VALORANT play words with `min_faves:100`.

   Account searches pick up where the last run stopped, with 10 min of overlap. The first run reads 24 h
   back, and so does `/tick?backfill_h=`. When a group's search fails, its cursor stays put, so the next run
   reads the same window again.
2. **Candidates.**
   - Kept: mp4s of 3 to 120 s, not from a blocked account.
   - Deduped by post id, by video media id (an X repost of the same video shares it), and by the original post
     a re-upload points at. The original keeps the card and the others are listed as `alsoBy`.
   - A post whose text names another game (CS2, RLCS, LoL, CoD and others; `_OTHER_GAMES`) is rejected
     without a Claude call.
3. **Judge.** Claude (Settings `draftModel`, so Sonnet 5.5 today) gets up to 36 posts a run, in batches of 12.
   - Each post comes with its video's poster frame, at most 1024 px wide.
   - The order gives every account's best post first, then every account's second best, and so on.
   - An account with 3 or more other-game posts and nothing kept in the last 48 h goes to the back of the
     queue. This happens to club accounts on a CS or RLCS final day.
   - Claude answers `game` (VALORANT, other or unclear), `evidence`, `keep`, `score` and a caption with
     names in `{{braces}}`.
   - A clip is kept only with `game` VALORANT and real evidence. A trophy, confetti, stage, crowd or jersey
     is not evidence.
   - Throwbacks are out: Claude is told today's date.
   - Calls go through `news.claude.call_tool`, which falls back to `tool_choice` auto for models that refuse
     a forced tool, as Sonnet 5.5 does.
   - When an answer is cut at max_tokens, it is still billed and each half of the batch is judged on its own.
   - Posts not judged in this run wait for the next one, up to 150 of them.
4. **Draft.** Best score first, at most 5 drafts a run and 2 per account.
   - **Caption.** House style, third person. Flags come only from the roster and are never guessed. Dashes,
     links, hashtags and @s are removed. `[@source]` goes last after a blank line. A caption the copy rules
     hold goes to the `held` column; every other draft goes to `unsorted`.
   - **Same play.** A clip of a play already drafted in the last 48 h is not drafted again. It counts as the
     same play when the player, the play and the opponent match, or when the same player appears in a video
     of the same length within 0.5 s. The new poster is added to the first draft's `alsoBy`.
   - **Video.** The best mp4 variant at 2.5 Mbps or less (720p) and at most 24 MiB is downloaded from
     `video.twimg.com`. It is stored at `clips/<draft id>/<media id>.mp4`.
   - **Image 1** is the poster frame: the thumbnail X made for the video, at `pbs.twimg.com`.
   - **Image 2** is a Riot Flickr photo of the player, or of the team. It is picked through the photos lane's
     `PhotoLane` (`desk/photopick.py`), so it follows the same rules as a news card: rotation, never a frame
     already on the desk, and Liquipedia stand-ins.
     - It is picked in the run itself while the tick has 30 s or more to spare. Otherwise it is the usual
       `newphoto-<id>-2` job, which the Mac helper fills.
     - A photo of the team is preferred over the arena fallback.
     - A pick that Flickr paused (HTTP 429) is made again by `retry_photos` once the pause is over, at most 3
       times, and only for image 2.
     - Neither that retry nor the admin re-pick (`/board/repick`, even with `force`) ever touches image 1.
5. **Prune**, hourly.
   - A video older than 3 days is deleted from storage. Its draft keeps the text, gets `hasVideo: false`, and
     its image message says the video was cleared.
   - `clipseen` rows older than 7 days are removed.

## 2. Fields added

The contract is that drafts store `lane: "clips"` and `hasVideo: true`, and that `board_draft` takes `hasVideo`
from the draft. `board_draft` used to hard-code `False`; that line is now
`d["hasVideo"] = bool(doc.get("hasVideo"))`.

**Stored draft** (`drafts`) fields:

| Field | Value |
|---|---|
| `lane` | `"clips"` |
| `via` | `"x"` (main's convention for the source) |
| `category` | `"clip"` |
| `format` | `"clip"` |
| `hasVideo` | `true` |
| `caption` | the text to paste |
| `video` | `{key, bytes, mime, durationMs, w, h, bitrate, mediaId, tweetId, storedAt}`, plus `deletedAt` once pruned |
| `clip` | `{tweetId, mediaId, author, group, likes, reposts, views, followers, sourceStatusId, originalAuthor, alsoBy, event, player, team, opponent, play, why}` |

The extras doc keeps the candidate, the verdict, and Claude's raw caption.

**Board view** (`board_draft`):

- `hasVideo` comes from the draft.
- When `hasVideo` is true, `video` is `{bytes, parts, partBytes, durationMs, w, h}`.
- `lane` is `clips`, set by main's `page_fields`.
- `/board/feed?lane=clips` serves the tab, and only clip drafts.

**Firestore:**

- `clipseen` (new). One row per post, `t<tweet id>`, with:
  - `status`: drafted, same, rejected, waiting, failed or expired
  - `why`, `score`, `game`, `attempts`, `draftId`, `player`, `playKey`, `sameAs`
  - `verdict` and `cand` while the row is waiting

  Also one row per video, `m<media id>`, with `state` (not `status`, so the status queries skip it), and one
  row per re-upload (`kind: "repost"`).
- `cursors/clips` (its own doc, so the news intake never races it). Fields: `since{league, team, clip}`,
  `lastRun`, `lastDiscover`, `lastPrune`, and `tally` (per account over 48 h: other-game posts and clips kept).

**Other names:**

- Spend purposes: `clips` (Claude) and `clips_x` (twitterapi.io; failed searches are not counted).
- Health rows: `clips` and `clips_prune`. The `clips` note starts with `Off:` or `Failed:` when the lane is
  off, when every X search failed, or when Claude judged nothing. The page then shows the tab as down.
- Error sources: `clips_x`, `clips_claude`, `clips` (a draft that failed), `photos`.

## 3. The video route

`board_get /board/video/<id>?part=N` returns
`{mime: "video/mp4", parts, part, bytes, partBytes, name: "val-clip-<id>.mp4", data}`.

- `data` is the base64 of one part.
- Parts count from 0.
- A part is 255 KiB of mp4, so an answer is about 348 KB. That is under the page's 380 KB feed budget and
  under docs/DESIGN.md's "about 400 KB".
- 255 KiB is a multiple of 3, so no part except the last ends in base64 padding. The page joins the parts'
  base64 text and decodes it once (`page/src/core.js joinParts`). Parts of 256 KiB broke that: `atob`
  answered InvalidCharacterError. The e2e test now decodes the joined text strictly.
- `&kb=48..384` asks for other part sizes, rounded down to a multiple of 3 KiB. At 384 the answer is about
  525 KB, which has not been tried against the live connector.
- A draft with no video, a cleared video, and a file missing from storage all answer `{missing: true, reason}`,
  as `/board/img64` does.
- An unknown draft or a part out of range answers `{error}`.
- `board_post` `redraw` and `alts` are refused for clip drafts: "Clip posts are written once from the clip's
  post. Edit the text instead."

## 4. How to test

```
cd ~/val-desk-wt/clips/engine
~/val-desk/engine/.venv/bin/python -m pytest -q                      # everything: 455 passed, 2 skipped
~/val-desk/engine/.venv/bin/python -m pytest -q tests/core/test_clips.py tests/e2e/test_clips_e2e.py   # the lane: 41
```

About the 2 skips:

- The val-board `api.ts` check is skipped only because val-board is not beside the worktree. I ran it by hand
  against `~/val-board` and it passes.
- The live smoke test needs `LIVE=1`.

Main 1a254fb on its own gives 414 passed and 2 skipped. This branch adds 41 tests.

The e2e test runs a whole tick over MCP HTTP with fakes for X, the CDN and Claude. The checks:

- **The card:** it reads the card from the feed and checks its shape against the board's Draft type.
- **The video:** it saves the video part by part through `board_get` and checks it byte for byte, both joined
  as bytes and joined as text the way the page does it.
- **The images:** image 1 is the poster. The Mac helper's job for image 2 is the next unused Veqaj photo,
  because the Veqaj news card drafted in the same tick holds the first two.
- **Storage:** every Firestore write is checked as Firestore-safe.

GCS code (`GcsVideos`) is tested against a fake bucket. Nothing touched the real bucket.

Real samples, in memory and never in production storage: `scripts/clips_sample.py`. Its docstring has the
command; keys are piped from Secret Manager and never printed. One call costs about $0.45.

## 5. Real runs, 13 and 14 Dec

There were six runs, each fixing what the previous one showed:

| Run | Problem it showed | Fix |
|---|---|---|
| 1, text-only judge | 5 Gentle Mates drafts whose posters showed RLCS | the judge sees each video's frame; game plus evidence is required; 2 drafts per account |
| 2 | 0 kept of 48. The judge was right (FURIA CS Major, Gentle Mates RL and CoD), but the club posts used up the judging budget | accounts interleave, a text pre-filter, other-game accounts go last |
| 3 | a FURIA CS trophy clip was kept | evidence rules |
| 3 | the same marteen ace appeared 4 times | the same-play check |
| 3 | an erde throwback was kept | today's date and the throwback rule |
| 3 | image 2 was the arena | the team photo is preferred |
| 4 | the shared Flickr key answered 429 every time, so image 2 was the arena on all 8 drafts | none; no more Flickr calls in local runs |
| 5 | one batch was cut at max_tokens | the budget is 400 + 320 per clip, and a cut-off batch is split |

The final run (14 Dec 00:30 UTC) used no Flickr key. It ran on the branch after the first merge with main
(the page and news lanes). The results and photos merges came later, so only the suite covers them. The 24 h
backfill read 143 video posts: 131 new,
8 kept, 33 rejected, 5 drafted, 3 the same play as a draft, and 90 not judged yet. The next run made 5 more
drafts, with no errors.

- **Video check.** All 10 videos were rebuilt from `/board/video` parts the way the page joins them, and all
  10 were identical in size. The largest answer was 348,284 characters.
- **Decode check.** ffmpeg decoded 9 cleanly. Sample 7 gives a dts warning. Its rebuilt file is byte-identical
  to X's own file (same sha256), and X's own file gives the same warning.

| # | Source | Caption | Video |
|---|---|---|---|
| 1 | @FNATIC (alsoBy: Esports_stories, FNATIC_JP, ValorantHQQ) | marteen 🇨🇿 hits an ace in overtime at 12-12 for FNATIC 🇬🇧 against LOUD 🇧🇷 at Red Bull Home Ground 🔥 [@FNATIC] | 30.6 s, 8.0 MB, 31 parts |
| 2 | @HYUNMIN_yt | HYUNMIN 🇰🇷 drops a 4K for G2 🇺🇸 against SEN 🇺🇸 on Lotus at Red Bull Home Ground. [@HYUNMIN_yt] | 12.4 s |
| 3 | @G2VALORANT | G2 🇺🇸 trade ace steals against SEN 🇺🇸 at Red Bull Home Ground on Lotus. [@G2VALORANT] | 33.5 s |
| 4 | @redbullgaming | Mary knifes an opponent for Team Emiru in the match against Team Ludwig at Red Bull Home Ground [@redbullgaming] | 23.8 s |
| 5 | @vctpacific | Xipto Esports sweep SP 3-0 in the SEA Playoffs and qualify for VCT Pacific Kickoff. [@vctpacific] | 51.9 s, vertical |
| 6 | @Sentinels | canezerra wins his first clutch on the big stage for Sentinels 🇺🇸 against G2 🇺🇸 at Red Bull Home Ground [@Sentinels] | 15.6 s |
| 7 | @redbullgaming | FNC 🇬🇧 and LOUD 🇧🇷 play out a wild round 23 at 11-11 on Abyss at Red Bull Home Ground. [@redbullgaming] | 60.0 s, 15.1 MB, 58 parts |
| 8 | @FNATIC | marteen 🇨🇿 lands a huge shot for FNATIC 🇬🇧 against LOUD 🇧🇷 at Red Bull Home Ground [@FNATIC] | 5.4 s |
| 9 | @FNATIC | marteen 🇨🇿 makes a heroic play to equalise for FNATIC 🇬🇧 against LOUD 🇧🇷 at Red Bull Home Ground. [@FNATIC] | 17.3 s |
| 10 | @vctpacific | surf shuts them down on Sunset with a 4K for XIP against SP in the Kickoff SEA playoffs grand final [@vctpacific] | 10.5 s |

On the card, `[@source]` sits on its own line after a blank line. Names that are not on the roster (Mary,
canezerra, surf, the SEA teams) carry no flag, by design.

**Verified:**

- From GCP: Cloud Build 6b11023b fetched `video.twimg.com` and `pbs.twimg.com`, with 200 answers and a 206
  for a Range request.
- Real X, Claude and CDN runs, all in memory.
- The ffmpeg decodes above.
- The suite.

**Not verified:**

- The connector carrying a ~348 KB video answer in claude.ai.
- Real Firestore and GCS writes.
- Timing on Cloud Run next to the news lane's 24 h catch-up.

## 6. Cost per day

| Item | Cost |
|---|---|
| Claude | about $0.006 per judged post (measured: $0.43 for 72). A match day like 13 Dec has about 120 to 130 posts to judge, so about $0.75/day; quiet days less |
| twitterapi.io | 3 searches every 10 min (432 a day, about $0.07), about 150 posts read (about $0.02), and hourly discovery (2 searches of up to 20 posts, about $0.15). About $0.25/day |
| GCS | about 10 to 15 clips a day at about 6 MB each, kept 3 days, plus the bucket's 7-day soft delete. Under 1 GB, so cents a month |
| Total | about $1 on a match day, about $30 a month at most |

The desk's daily cap (`capUsd`) and the tick meter stop the lane like every other lane.

Spent while building, 13-14 Dec:

| Service | Spent | Limit |
|---|---|---|
| Anthropic | about $1.41 | $2 |
| twitterapi.io | about $0.20 | $1 |
| Firecrawl | 1 credit (the twitterapi.io rate-limit page) | |

## 7. Deploy notes

- **No new env or secrets.** The lane uses the same four variables as the news intake and photos:
  `TWITTERAPI_KEY`, `ANTHROPIC_API_KEY`, `FLICKR_KEY` and `BUCKET`.
- **It starts on the first tick after deploy.** `autoClips` and `teamClips` default to true, and the first run
  reads 24 h back by itself. To keep it dark, set `autoClips` to false in Settings before deploying.
- **GCS lifecycle backstop.** The bucket has no lifecycle rules today; I read this, I did not change it. Add
  one: delete objects with the prefix `clips/` older than 4 days. The lane deletes at 3 days itself, and it
  copes with a file the rule removed first (it answers `{missing}`). Note that
  `gcloud storage buckets update --lifecycle-file` replaces all of a bucket's rules. The bucket also keeps
  deleted objects for 7 days (soft delete), at a small cost.
- **No Firestore indexes.** There are only single-field queries on `clipseen`: `status ==`, `at <` and
  `storedAt <`.
- **Cloud Run** is at 1 vCPU, 1 GiB, 900 s, max 2 instances. One video is at most 24 MiB in memory, which is
  enough.
- **Timing.** The lane took 42 s and 73 s in the real runs, measured locally.
- **Shared files touched:**
  - `news/claude.py`: `user` may be a list of content blocks; the insist retry adds a block.
  - `drafts.py`, `board.py`, `tick.py`, `settings.py` and `app.py`: the hooks above.
  - The two test fakes.
- **Merges with main.** Main was merged three times.
  - **0a5227d**, the page and news lanes, had four conflicts, all resolved:
    - `board.py`: both routes kept.
    - `drafts.py`: `hasVideo` and `video` from the draft; `lane` from `page_fields`.
    - `tick.py`: both imports.
    - `test_tick_e2e.py`: `video` moved into `PAGE_TYPE`.

    After it, clip drafts store `via: "x"`, and the lane relies on news.x's 429 retries instead of its own.
  - **927cd55**, the results and stats lanes, had one conflict, in `tick.py`. Both imports are kept, and the
    order is `cards` then `clips`.
  - **1a254fb**, the photos lane, had no textual conflicts. Two things were fixed after it:
    - Image 2 now goes through `PhotoLane` instead of calling `pick_photos` directly.
    - In `tick.py`, `_pick_again` and `do_newphoto` now leave a clip's image 1 alone and ask for the player
      first for image 2.

## 8. Known gaps

- **X only.** Twitch clips are not read.
- **Image 2 without Flickr.** The Flickr key is shared with the live desk and answered 429 in testing. Until
  the pause is over, image 2 is the arena or the team; the retry then replaces it.
- **Rosters out of date.** In the off-season the roster can be stale. For example, marteen's photo from 2026
  shows his M8 team.
- **One match, several cards.** The end of FNATIC against LOUD gave 4 cards (1, 7, 8, 9). They are different
  rounds, but that is a lot for one match.
- **Weak captions.** Some read awkwardly ("G2 trade ace steals against SEN") or are vague ("lands a huge shot").
- **Reaction clips.** A streamer reacting to a play is matched to the play only when the judge names the
  same player and play. Run 4 gave Sliggy's reaction to the marteen ace a card of its own; the final run folded
  the same post into card 1.
- **The poster is X's thumbnail.** There is no ffmpeg in the image, so the frame sometimes comes from before
  the play.
- **Slow backfill.** A 24 h backfill of about 130 posts needs about 4 runs (40 min) to judge them all, at 36
  a run.

## 9. Questions for George

1. **Community clip accounts.** Should any go in `clipAccounts`? Seen in these runs: VCTScrims, round_vct,
   Esports_stories, lukxo019, FNATIC_JP, ValorantHQQ.
2. **Club accounts that post other games** (FURIA, Gentle Mates and others). Keep them, judged last on their
   other-game days, or drop them?
3. **Creator showmatches** (Team Emiru against Team Ludwig at Red Bull Home Ground). In or out?
4. **Reaction clips.** A card of their own, or skipped?
5. **Cards per match.** Should there be a cap per match, as well as the cap of 2 per account a run?
6. **Video quality.** 720p now. 1080p roughly doubles the file and the number of parts.
7. **Throwbacks** are out. Is that right?
