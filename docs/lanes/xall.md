# X accounts lane (branch lane/xall)

George, 14 Dec: "the news desk is good but doesn't have enough news - we need more - use every single twitter
source", then "we dont need game changers - we need twitter accounts like rocketbullets etc". This lane adds the
X accounts that post like @RocketBullets, and makes the desk turn their kind of post into cards. Copy rules and
the card format are unchanged.

## What changed

**28 X accounts** (sources.json: 532 rows, 519 of them X, 517 on). Every one was checked on 14 Dec: it exists, is
not protected, posted in the last 30 days, posts news itself, and is not a parody. The notes on each row say who
it is, the language and how it was found.

| Kind | Tier | Accounts |
|---|---|---|
| News pages and outlets (14) | trusted_report | hotspawnval (EN, Hotspawn's VALORANT desk), Sheep_Esports (EN, fast), SheepEsportsBR (PT), ParlonsValorant (FR), ValorantNews_jp, Esports_stories, negitaku, fistbump_news (JA), Smurfistcom, esporincom (TR), TalkEsport (EN), E4EQUIP (EN, SEA), TMosuraaa (EN/ID, vlr.gg Pacific coverage), vctapi (EN bot on Riot's VCT API roster changes, fast) |
| Lead pages (7) | signal | TheVCTCentel (EN), Human_VAL (ES), VLRLeaks (EN/ES), AR0Nqc (FR), JustGold3n (ES, VCT LATAM freelancer), VALORANT_Uni (EN, Russian portal), VALORANTLeakTR (TR) |
| Speakers, a team, two leagues (7) | official | TenZOfficial (T1), lukxo019 (LEV), valorantatom (KRÜ sports director), oderuscs (SR coach), XiptoEsports (Pacific Kickoff team, filter valorant), VALEsportsPH, VALesportsINSA (Riot's Philippines and South Asia accounts) |

By language: 12 English, 4 Japanese, 3 Turkish, 3 Spanish, 2 French, 2 Portuguese, 1 English/Spanish,
1 Thai/English. Fast list: 41 (40 before: +Sheep_Esports, +vctapi, -AriVLRNT).

**Turned off (2):** x:AriVLRNT (the account no longer exists) and x:loud_lukxo (private; lukxo now posts as
lukxo019). `/board/sources` shows both as off.

**Not added**, with the reason:
- Game Changers hubs (RemakeVAL), as George asked.
- Clip, meme, guide and prediction accounts: ValorantHQQ, redbullgaming, MindisCharting, strafeapp.
- Small or tier-2 pages: round_vct, GuiKings_vlr. Archive and ad accounts: LEAGUEKOREA, ValorantKorea.
- Idle or gone: effysgo (136 days), Shaolele (956 days), Dr_ALPH4 (776 days), dgkimmm (unavailable), FPX_LEGIJA,
  Secret_Rbtx and darealtomy (do not exist), KBG (no usable account).
- Opinion: anderzztv.
- Never: desatualizadovl (blocked parody), Sleep_Esports (parody of Sheep Esports), PolymarketVAL (our own).

**Outlet filter (`"filter": "valorant_only"`).** The 8 all-games outlets (Sheep_Esports, SheepEsportsBR, negitaku,
fistbump_news, Smurfistcom, esporincom, TalkEsport, E4EQUIP) are read only for posts that name VALORANT: the game,
VCT, a VAL tag or RBHG. The org accounts' rule ("valorant") also lets roster words through, and from these outlets
that let in League of Legends and BGMI moves.
- In 7 days, 21 Sheep Esports and TalkEsport posts got past the roster words. All but one were other games, for
  example "Head Coach GrabbZ parts ways with Fnatic".
- "Game Changers" alone does not count for outlets: League of Legends has a Game Changers scene too (Sheep
  Esports, 10 Dec: Delicate's retirement, Vitality's Rising Bees).

**Prefilter** (`news/prefilter.py`):
- A post that names a prediction market is not hype ("prediction market" was read as "prediction").
- A post with a title, debut, record, streak or seed line is a report even when it ends with a question.
- Other games: CBLOL, LCS, LTA, PMGC, BGMI, Free Fire and Honor of Kings are new. LEVIATÁN leaving the CBLOL
  (@maisesportsbr) had gone to triage as a VALORANT departure, score 80. A post that names VALORANT or VCT is still
  read.

**Triage: news-page rules** (setting `aggregatorNews`, default on; `news/prompts.py` AGGREGATOR_RULES,
`news/triage.py`). Three kinds of post are news on this desk:
- Relayed quotes: a news page quoting a player, coach, owner or Riot esports staff is judged as if that person had
  posted it, and becomes a STATEMENT by the person quoted, scored 50-75. Still not news: an interview link with no
  quote, how a match felt, comms, and fans', casters' or creators' opinions.
- Standings and seeding: topping a group, a seed or a bye, or final standings written out in the post. A REPORT,
  scored 45-65, also when the post ends with a question.
- Firsts and streaks: a debut, a first win together, the end of a long run, a streak, a record. A REPORT, scored
  45-65. A plain win, loss, sweep or stat line is still match_chatter, and the Results tab still posts results.

Fixed rules behind the same setting (`news/triage.py`):
- When the model still calls one of these a RESULT, `_NOTABLE` makes it a REPORT if the text has a seed, a group
  win, a first or a streak in it (English, Portuguese, Spanish).
- **One card per table.** A REPORT or GAME_UPDATE post's other stories about teams join its card: a standings
  table, a bracket, a draw, a list of teams through. On main's code, in the 72 h replay, 4 such posts made 17 cards.
  For example, Sheep_VALORANT's "Six teams make it through the Red Bull Home Ground Group Stage!" made 6, and
  nandoshowww's "LOUD face ENVY in the RBHG playoffs" made 6, five of them for the teams knocked out. A region's
  own announcement and a story about a person still get cards of their own.
- **Table only.** A REPORT about no one whose 15 words or fewer only say a table is out, the table being an image,
  is not news. The drafting replay made "The final group standings for Red Bull Home Ground have reportedly been
  published." from such a post, and Haiku kept calling it news after the prompt said it is not. Places or scores
  in the words ("1st", "2位", "1. SEN", "3-1") keep a post.

The drafting prompt says the same, so drafting does not turn these back into results. With the setting off,
triage uses round 2's prompt and rules unchanged.

| Post | main | this branch |
|---|---|---|
| @RocketBullets "SENTINELS SECURE 1ST SEED AT RED BULL ... They will receive a BYE in Playoffs" | match_chatter, 15 | REPORT, 50-55 |
| @RocketBullets "T1 🇰🇷 AND TENZ 🇨🇦 HAVE WON A GAME" | match_chatter, 8 | REPORT, 45-50 |
| @Sheep_VALORANT "[EXCLUSIVE] starxo explains why he chose to join Mandatory: ..." | interview_without_event, 19 | STATEMENT, 55-62 |
| @nandoshowww "LOUD BATE 100 THIEVES E VENCE A PRIMEIRA PARTIDA COM NOVO ELENCO" | match_chatter | REPORT, 45 in one run of three |
| @Sheep_VALORANT "Six teams make it through the Red Bull Home Ground Group Stage!" | 6 cards, one per team | 1 card |
| @RocketBullets "Final Group Standings of Red Bull Home Ground. Did any team surprise you?" (table in an image) | skipped: question | not news: only says a table is out |
| @RocketBullets "SENTINELS 🇺🇸 DEFEAT LOUD 🇧🇷 ✅13-11 Summit ✅19-17 Corrode" | match_chatter | match_chatter (unchanged) |
| @RocketBullets "T1 🇰🇷 can no longer qualify for Playoffs of Red Bull Home Ground" | match_chatter | match_chatter (unchanged) |

**Same-story fold** (setting `teamDayCheck`, default on; `desk/tick.py`). Before, any two posts about one team on
one London day were one story (the team-day key). So were two REPORTs or two STATEMENTs about one subject that
day. On 14 Dec, @erafps' "FNATIC beats G2 3-0" folded into the Fnatic administration card (#262), and
@kuulvibes' "Fnatic sold" into the RBHG title card (#273).
- A match on those keys alone is now loose. The loose card goes first in the same-story check (Haiku), which
  decides. The check is asked at most once per card per post.
- A topic that names the event still folds on its own: "kind:DEPARTURE|veqaj", roster_in, roster_out.
- Setting off: round 2's fold. Board redraws keep it either way.

## How it was proved

Tests: `cd engine && ~/val-desk/engine/.venv/bin/python -m pytest -q` gives **740 passed, 4 skipped** (main:
713 passed, 3 skipped; the fourth skip is test_tick_e2e's "val-board is not beside val-desk", which only skips in
a worktree). New or changed tests:
- tests/news/test_news_calibration.py: the six real posts George would want (seed, group stage, firsts, in three
  languages), the setting off, both prompts, the knock-outs and plain wins that stay chatter, one card per
  standings or bracket post, and the table-only post.
- tests/news/test_prefilter.py: prediction markets, title/debut/streak lines before a question, the other-game
  leagues.
- tests/news/test_x_filter.py: the outlet rows, valorant_only on real Sheep Esports and TalkEsport posts, Game
  Changers.
- tests/core/test_newslane.py: Fnatic's administration and its title stay two cards; a true repeat still folds
  without a drafting call; teamDayCheck off folds as before; two quotes by one person are asked about. The four
  Xipto tests now have the same-story check answer "same story".
- tests/core/test_board_get.py: the two settings and the two turned-off rows.

**Real run** (`sources_dryrun.py --x new --forum-runs 0`, 14 Dec, last 24 h, in memory): the 28 new accounts in
packed queries, 13 of them with posts. 38 X items: 15 went to triage, 23 were skipped (mostly older than 12 h,
since the run reads 24 h; 3 questions). X spend $0.018. That run showed Sheep Esports' League and BGMI posts
getting past the roster words, hence `valorant_only`.

**72 h replay**, 10 Dec 15:00 to 13 Dec 15:00 UTC. It used the existing accounts' posts plus a 7-day pull of the
28 new accounts, staged as the desk reads them. Real Haiku triage ran through `scripts/replay_news.py`
`replay(live=True)`, in hourly batches, with main's code and this branch's on the same posts. Triage cost $0.61.
The branch column includes the two late fixes (one card per table, table only), applied to the stored verdicts.

| | main | this branch |
|---|---|---|
| Posts read | 566 | 727 (161 from the new accounts) |
| News posts (score 40+) | 79 | 121 (37 from the new accounts) |
| By day (10-11, 11-12, 12-13 Dec) | 33 / 31 / 15 | 54 / 48 / 19 |
| Distinct stories (counted by hand) | about 45 | about 57 |

Where the 740 items die on the branch (main's 584 in brackets): news 130 (97), match_chatter 220 (202), questions
99 (87), vague 59 (53), ads 33 (25), other game 33 (29), hype 27 (19), under the bar 26 (18), other 26 (18),
interview without event 22 (14), the speakers' own chatter 21 (new accounts), outlet filter 18 (new), Haiku gave
no verdict 3 times 9 (0), not VALORANT 8 (14).

Existing accounts' posts that changed:
- 18 became news. 12 come from the rules: Sentinels' seed, LOUD into the playoffs (two pages), LOUD's top 4,
  LOUD's first win with the new roster (two pages), TenZ and T1's first loss and first win, Sacy's first win,
  starxo twice, Shanks on OXY. 6 come from batch variance: VALO2ASIA's own awards (2 posts), Murash "one series
  away", a voice-chat post, the Game Awards post, "imagine showing this to someone in 2021".
- 13 stopped being news. 1 comes from the rules: FlankEsports' PMGC post, another game, rightly dropped. 12 come
  from variance: 3 match-ups or results, 4 award and MVP posts, TenZ's comeback (two posts), LEV's title from one
  page, the ONLY US song, and Riot's rumoured games.

**New stories.** About 11 came only from the new accounts:
- Hotspawn: G2's and SEN's rebuild interviews, and HYUNMIN's.
- Parlons Valorant: VCT EMEA's 2027 format.
- TMosuraaa: the Pacific LCQ field.
- fistbump and Esports_stories: 100 Thieves keeping their roster, ZETA's new lineup's first win, MURASH's Xdll and
  HoneyBunny interview, QTD Misaya and TenTen, and MrTenzouEz.
- negitaku: ZETA's new lineup finishing in the top 6.

About 9 more came from the rules (the gains above), and variance took about 7 the other way: from about 45
stories to about 57 in the 72 h. The rest of the new accounts' 37 news posts were stories the desk had. Those
fold into its cards as extra sources.

**Faster:** Wolves Esports leaving VALORANT came from @ValorantNews_jp at 15:51 and @TalkEsport at 16:57 on 10 Dec.
The desk's first account with it before was @ValorINTEL, at 23:27: 7.5 h later.

**Drafting replay**, real Haiku and Sonnet, 30-minute ticks, $0.83. It used the 32 posts behind the new stories,
the rule gains, and the aggregator copies of Wolves and QT DIG∞. Result: 19 cards, 12 posts or parts of posts
folded into a card, 8 posts turned down by triage (all 8 had passed in the 72 h run: variance).
- **The fold works.** Wolves: 4 posts made 1 card, credited to @ValorantNews_jp (the first). QT DIG∞ qualifying:
  7 posts made 1 card, with all seven pages as its sources. G2's rebuild: 3 made 1. Sentinels' seed: 2 made 1.
  starxo's two interviews stayed two cards, which is right.
- **Credit for QT DIG∞ went to @RocketBullets**, 9 minutes after @VALORANT4JP. The 30-minute tick held all seven
  posts, and the desk drafts the best score first and, at an equal score, the newest. Live, the 5-minute sweep
  meets the first poster first.
- **Found here and fixed:** Hotspawn's group-stage post became 6 cards (one per team through), and the
  standings-in-an-image card. Hence the two rules above. A re-run of those posts ($0.02) gives one card and "not
  news".
- **Not fixed:** T1's first win made two cards: TenZ's side from @RocketBullets, which names no opponent, and
  Sacy's from @nandoshowww. The same-story check could not tell it was one match. Also, a Hotspawn quote about
  G2's rebuild was split into "G2 add kiNgg, Sato and HYUNMIN". The bundled roster still has them at LEV and DRX,
  so the desk could not tell that this is old news (question 2).

**The 10 best new cards** (each link is the source post):
1. Wolves Esports 🇨🇳 are reportedly leaving the VALORANT scene (80, 7.5 h early).
   https://x.com/ValorantNews_jp/status/2131054259177435464
2. trentFPS on G2's 2027 rebuild: roster decisions told at Champions, Sato and kiNgg as a pair, HYUNMIN wanting
   NA (70, held: "team is not named in the post"). https://x.com/hotspawnval/status/2131599928891687302
3. johnqt on SEN's rebuild: eight weeks of interviews and trials (62, held: johnqt is not in the roster).
   https://x.com/hotspawnval/status/2131599935267078185
4. VCT EMEA gets a new format and system for 2027 (65). https://x.com/ParlonsValorant/status/2131102682169450869
5. Sentinels 🇺🇸 take the top seed and a playoff bye at Red Bull Home Ground (50, plus @hotspawnval).
   https://x.com/RocketBullets/status/2131551053267050869
6. TenZ 🇨🇦 and T1 🇰🇷 win together for the first time (50). https://x.com/RocketBullets/status/2131593885021335993
7. starxo 🇵🇱: Mandatory 🇫🇷 was his first choice (55). https://x.com/Sheep_VALORANT/status/2131752754431344703
8. starxo 🇵🇱 on Kicks 🇪🇪 leaving and no replacement yet for Kickoff (55).
   https://x.com/Sheep_VALORANT/status/2131803566759100777
9. The Pacific Kickoff LCQ field: MeatZn, RevenantGGWP, Kryon and Sharper (65).
   https://x.com/TMosuraaa/status/2132058089339990444
10. 100 Thieves keep all five players and their staff (62, held: no named person).
    https://x.com/fistbump_news/status/2131630496878878984

**Cards a day.**
- In the replay, stories that pass triage go from about 15 a day to about 19 (+27%). News posts go from 26 to 40
  a day (+53%). The extra posts are mostly the same stories from more pages, and they fold into existing cards.
- The live desk made 11 news cards from X out of 35 h of posts (a read-only export of the board, 14 Dec): about 8
  a day. At the replay's rate that becomes about 10 a day.
- That is an off-season week. The pages that gain most (seeds, quotes, firsts) post most during Kickoff.

**Spend:** Claude $2.51 across every replay in this lane (limit $3). twitterapi.io: about $2.59 for discovery,
checks and the dry run (limit $4).

## Cadence and cost

**Cadence.** New accounts sit in the full sweep (every `xFullMinutes`, 5 min) except Sheep_Esports and vctapi,
which are fast (every tick). Packed queries: full sweep 21 (19 before), fast sweep 2 (unchanged, 41 accounts).
Every query is under 500 characters (longest 474).

**The live desk today** (read-only `/board/health`, 14 Dec 00:00-13:11 UTC): $5.21 spent, cap $20. That is a
pace of about **$9.50 a day**:

| Purpose | So far today | A day at this pace |
|---|---|---|
| draft (38 calls) | $1.57 | $2.85 |
| clips | $1.34 | $2.44 |
| x (3,396 calls, $0.00029 each with the posts they return) | $0.97 | $1.76 |
| triage (209 calls, $0.0029 each) | $0.61 | $1.11 |
| redraws, clip views, clip search, same-story | $0.72 | $1.31 |

**What this lane adds a day:**

| | Extra | Cost |
|---|---|---|
| X | 2 more queries a full sweep (about 480 calls) and about 95 more posts returned | +$0.09 |
| Triage | about 31 more posts reach triage (218 in the 7-day pull); the prompt is about 650 tokens longer, cached | +$0.11 |
| Drafts | +14 news posts a day, of which about 4 are new stories; 5-7 more drafting calls | +$0.25 |
| Same-story check | about 15 more, including the loose team-day matches | +$0.03 |
| **Total** | | **about +$0.50** |

- Today's pace: **about $10 a day**.
- A day with 1.5 times today's news: about $12.50.
- A day with twice today's news: about $15. The live cap ($20) holds that.
- The story-dependent part of today's spend (drafts, triage, redraws, same-story) is $4.50 a day. That is the
  part that grows with news.

## Deploy notes

- **No new env vars or secrets.**
- **New settings, defaults apply with no migration:** `aggregatorNews` true (the news-page rules, one card per
  table, table only) and `teamDayCheck` true (the loose same-story fold). Turning either off brings back round 2's
  behaviour.
- **sources.json ships in the image:** 532 rows. George's on/off toggles still apply by id. The two turned-off rows
  are off by default (`"enabled": false`).
- **First full sweep after deploy:** the 28 new accounts have no watermark, so they read the last 24 h: about 40
  posts and well under $0.05 of X. Posts older than newsMaxAgeHours (12 h) are skipped before triage.
- **Queries:** full sweep 21 packed queries (19 before), fast sweep 2 (unchanged). The longest is 474 characters.

## Not verified

- Live from Cloud Run: the new rows were read from the Mac only (`sources_dryrun.py`), as were all replays.
- Haiku is not stable on borderline posts (counts under "Existing accounts' posts that changed" above). Across
  three runs on the same posts in different batches:
  - Seeds, standings and relayed quotes passed every time.
  - "T1 AND TENZ HAVE WON A GAME" passed every time.
  - Other firsts passed about half the time: LOUD's first win with the new roster, TenZ and T1's first loss, ZETA's
    first win.
- The replays batch posts every 30 or 60 minutes (up to 15 a call); the live desk sends 1-3 every 2 minutes.

## Questions for George

1. **Kickoff teams the roster lacks.** Mandatory, Aurora, Galatasaray, Mix My Miks, Barça, 2GAME, QT DIG∞, Crazy
   Raccoon, GAM, 9z, LEONES and YFP are in the 2027 Kickoffs but not in the roster. Their cards have no flag, and
   their own accounts are not read. Add them (roster rows and their X accounts)?
2. **Stale roster rows.** HYUNMIN and Sato are now G2 (the roster says DRX and LEV), Paincakes is Envy (EG), lukxo
   is LEV (LOUD), and TenZ is listed as a streamer though he plays for T1. Stale rows also make old moves look new:
   the replay drafted "G2 add kiNgg, Sato and HYUNMIN". Fix them?
3. **Sleep_Esports** copies Sheep Esports' look with made-up scoops. Add it to `blockedAccounts`?
4. **Japanese pages.** fistbump_news, negitaku, ValorantNews_jp and Esports_stories gave 25 of the 37 new-account
   news posts in the 72 h, mostly Japan's own scene (QT DIG∞, MURASH, ZETA). Keep all four?
5. **Firsts.** Should every new roster's first win be a card (Kickoff will bring dozens), or only famous lineups
   like T1 with TenZ? Today Haiku decides, and it passes about half of them.
