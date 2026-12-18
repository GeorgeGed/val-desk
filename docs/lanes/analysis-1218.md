# The board on 18 Dec 2026: what works, what doesn't (branch lane/analysis)

George, 18 Dec about 19:20 UTC: "conduct a full analysis of today's news board, see what is working, what isn't,
then implement fixes". Everything below was measured on production data from 18 Dec (read-only Firestore dump at
19:20 UTC, Cloud Run logs, two twitterapi.io timelines, @PolymarketVAL's own posts), and each fix was replayed in
memory on those rows. Nothing was written to production.

## The day in numbers

- 374 items came in by 19:20 UTC (365 from X, 7 RSS, 2 Riot). X: 174 rejected, 138 skipped by the prefilter, 25
  joined an existing card, 23 drafted, 4 leads, 1 pending. Top reasons: "player account, no roster news" 111,
  match chatter 77, vague 38, hype or promo 29.
- 40 drafts: 28 news (6 unsorted, 9 held, 7 skipped, 4 leads, 1 duplicate, 1 RSS), 7 clips (5 unsorted, 2 held),
  4 results (2 unsorted, 2 held), 1 stats (held). Four more by 19:49 (503 to 506).
- Spend $5.51 by 19:20 UTC (drafting $2.00, X $1.24, triage $1.00, clips $1.19 with views and X) and $5.95 by
  19:49, well under the $20 cap.
- 492 ticks. 83 ran past 2 minutes, so the next tick found the lock and was skipped (85 skipped slots).

## George's own posts against the desk

@PolymarketVAL posted seven non-quote posts on 18 Dec. The desk had a ready card for one of them.

- 18:14 "Another record year for the VCT": card 493 was ready at 17:36, five seconds after Riot's post.
- 18:19 Rob Moore on Sentinels and marteen: card 462 had been held since 17 Dec 23:54 as "team is not named in
  the post". RocketBullets wrote "SEN marteen". Fixed (commit 5 below).
- 18:19 the kozzy play: the desk drafted it at 18:44 (497) and held it as "Check it is VALORANT", then again at
  19:30 (505). Hold fixed (commit 3); the 27 minutes are the clips views bar, by design.
- 18:25 Leo Faria's figures (10.2M peak viewers, 2,500+ teams, $390M): 495 stayed a lead at score 35, under the
  bar of 40. Not fixed here (triage scoring belongs to the intake lane).
- 12:03 "Aspas has BEATEN Derke" and 19:14 "Boaster has WON his first game with Gentle Mates": Project Blender
  results. The news lane skipped every one of them (503 and 504 as "the Results tab posts these"), and the Results
  tab did not cover Project Blender. Fixed (commit 6).
- 12:23 the Sen City Classic reminder is George's own.

## What works

- Speed. A news post becomes a draft in a median 2.3 minutes. X detection is 2.8 minutes at the median.
- Copy. Every unsorted or held news caption today opens NEW 🚨 or LEAK 🚨, is third-person news, and has no
  bullets.
- Same story. 466 folded into 467. Sheep's posts joined 475 and 416. 25 X posts joined a card instead of
  making a second one.
- The 24 h safety sweep. At 19:40 it found 12 posts the regular sweeps had missed in the afternoon outage. One was
  news: Sheep's "YFP vs LEO: Battle for the last #VCTAmericas spot" (17:52), drafted as 506, 1 h 47 min late.
- Birthdays are right: nobody on the roster was born on 18 Dec. Meteor (QTD) is due on 19 Dec.
- The LCQ results flow since 19:10 (498 to 502).
- Stand-ins fill empty image slots. The only empty slot today is slot 1 of stats card 501, which is held for
  a missing Riot photo of r1seN.

## What didn't work, and what changed

Six fixes on lane/analysis, one commit each. Each has a test, and each was replayed on the 18 Dec rows.

1. **Two players called Laz** (ead099f). Sharper's Thai Laz aced and clutched in the Pacific LCQ. Clips 476 and
   477 and stats card 501 named him "Laz 🇯🇵". Slot 2 showed Koji "Laz" Ushida of ZETA DIVISION in 2023 frames.
   The clip, results and stats lanes look a name up with no post to read, so the roster's first Laz (ZETA) won.
   vlr.gg lists Sharper's Laz as Thai. Now the team the lane already knows picks between namesakes: the clip
   judge's team, the vlr.gg series side, or the subject's own team. The photo picker passes it too. A results
   row at another team whose flag is not vlr.gg's counts as someone else.
   Replay: exactly three subjects change (476, 477, 501: ZETA 🇯🇵 to SHP 🇹🇭). All three Koji Ushida frames are
   now refused.
2. **Random trophy lifts** (2df1607). A story that matched only a year or a city, or said "grand final", got two
   trophy lifts:
   - 478 MeatZn LCQ grand final, and 469: LOUD and EG Champions lifts;
   - 481 (a League of Legends post), 485 (Game Changers staff) and 493 (Riot's revenue letter): Nongshim
     RedForce's or LOUD's lift, all for the word "2026".

   A fit now needs the team or the event named, or a history word. Replay: those five get none. 480, 486, 494 and
   495 keep theirs.
3. **Club clips held as "Check it is VALORANT"** (3ea89e9). @gentlemates' "KOZZY LE PRODIGE #M8WIN" (497) and
   @FUTesportsgg's "Wo0t 🤝aspas again..." (487) each name the club's own rostered player. That now proves
   VALORANT. Replay: both holds clear. The 14 Dec Rocket League celebration still holds.
4. **No step timing** (97dafd5). Of the 83 slow ticks, 70 were full sweeps with twitterapi.io errors.
   Full ticks with X errors took a median 137 s; full ticks without them took 56 s before 18:30 and about 150 s
   after. The ticks doc had only the total, so I could not see which step the time went to. It now records
   stepMs. I did not tune any budget blind.
5. **"Team is not named in the post"** (0079709). The check needed the writer's exact team name. "SEN marteen"
   (462), "TL snatch victory" (490) and "Team: @EDG_Edward (now @TraceEsports_)" (480) all failed it. The team's
   code, aliases and own X account now count, from the official accounts table that drafting already passes.
   Replay with the tick's own table: all three pass.
6. **Project Blender results went nowhere** (b690a91). The default tier1Events is now ["Project Blender"]. It is
   VCT EMEA's own off-season event, like Red Bull Home Ground. Replay on vlr.gg's results page at 19:50: the four
   quarter-finals of the day are now covered, and nothing else changes. George can remove it in Settings.

The branch also has main merged in up to 314a3ab (intake phase 2), and every replay above still holds on it.
Tests: 916 passed, 4 skipped (engine).

## Still wrong, left alone (owner in brackets)

- **The X outage** (intake, news/x.py). 216 query 503s and 62 sweeps stopped at 100 s. The regular sweeps
  missed 12 posts, and the 19:40 safety sweep caught them. stepMs will show whether the retry chain, which runs
  inside the tick's 2-minute slot, is what skips the next tick.
- **The lead message** (intake, desk/tick.py triage). It reads "scored 4/10, under the drafting bar of 4/10" for
  495 (35 against 40). board_score rounds both to 4. It should print the real score, 3.5.
- **Leads George wanted** (intake, triage prompt). 495, Riot's Masters London viewership record, scored 35.
  notunked's LFT post (an Elevate coach) was rejected as an advertisement.
- **Game Changers** (decision below). 4 of the 9 news holds were Game Changers stories: 483 and 485 (MIBR GC
  staff), 484 (evanurfps of G2 Gozen) and 488 (MIBR's "lineup inclusiva").
- **League of Legends.** 481 is Dplus KIA's LoL roster (maisesportsbr). It came in before intake's LoL skip went
  live.
- **Missing roster rows.** The holds for LYON (463), MeatZn (478), Dplus (481) and LEONES (500, 502) are
  intake's flag work. 463's "da 🇲🇽 LYON" is a flag after a Portuguese preposition, which written_flag does not
  read.
- **Photos** (main session / photos lane):
  - the stock event frames have no Americas arena (China 5, Pacific 4, EMEA 3, global 6), so 467, an Americas
    LCQ story, got "VCT Pacific arena";
  - 475 (troizyyy for Mandatory) shows two photos of Kicks, the player he replaces;
  - 470 (Japan qualifier entries) shows Nongshim RedForce;
  - 502 shows Jerrwin in a Sentinels shirt on a YFP card;
  - the photo bank, the player library and the photo options key people by handle, so two players with one name
    share one list. After commit 1, the picker refuses the other Laz, but the options panel can still offer him.
- **Sources** (intake): Arctic Shift has been frozen since 17 Dec 18:04 (the Reddit route is in progress), and
  lptransfers had 8 Liquipedia 429 or rest errors. The quotes ingest last ran on 13 Dec: push_board.py is not
  wired and needs George's OK.

## Deploy notes

- No setting needs a value saved. The new tier1Events default governs because production has none saved.
- The first ticks after the deploy will draft any Project Blender series of the previous 24 h (the results
  lookback). Up to four of today's quarter-finals may arrive late; skip the ones already posted.
- stepMs appears on ticks docs from the first tick. Read a day of it before changing the X budget or the clips and
  photo bank minimums.

## Decisions for George

- **Game Changers.** On 14 Dec you said "we dont need game changers". Round 2 had put Game Changers news back in,
  and today 4 of the 9 news holds were Game Changers stories. Should they go?
- **Elevate's flag.** The roster says 🇺🇸 (Liquipedia lists the org as American). vlr.gg lists the team as Brazil,
  and RocketBullets and erafps write "ELEVATE 🇧🇷". Cards 466, 467 and 500 carry 🇺🇸. Switch it to 🇧🇷? This is
  roster2's open question 1.
- **Project Blender** is now on the Results tab by default (commit 6). Remove it in Settings if you would rather
  write those results yourself.
