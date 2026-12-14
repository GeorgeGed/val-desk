# News lane (branch lane/news)

The News tab: real VALORANT news from X and RSS, drafted as paste-ready X posts, 24/7, nothing from the last
24 hours missed. Code: `engine/desk/newslane.py` (new), hooks in `engine/desk/tick.py`, `engine/news/x.py`
(intake), `engine/news/prefilter.py`, `engine/news/prompts.py`, `engine/news/triage.py` (judgement),
`scripts/replay_news.py` (offline replay).

## 1. Why there was no news (12-14 Dec 2026)

**The n8n desk is broken, silently.** Since 11 Dec about 17:10 UTC every candidate is held with "OpenAI
request failed: The resource you are requesting could not be found" (setting `openai_model` = gpt-5-mini).
Its last story is #1844, 11 Dec 15:02 UTC; it has sent nothing since. In the last 24 h it saw 613 items and
held 514. A normal day was 10 to 33 stories.

**The engine (beta 1)** went live 13 Dec 22:38 UTC. It read X back only to 13 Dec 04:46 and RSS once, and
judged what it read too harshly:

- X: 126 items. 63 skipped by the prefilter (56 of them "player account, no roster news"), 57 rejected in
  triage, 3 drafted (180-182), 1 duplicate (183), 2 leads under the bar (184, 185).
- RSS: 48 items, 45 skipped as stale (32 to 203 h old at the first read; the cutoff was 6 h), 3 match
  results.
- It stored 123 of the 128 X posts n8n read in 04:46-23:25 (the other 5 were older than its first read).

**The real news of 12-13 Dec and why the engine missed it**

| Story | What happened | Cause |
|---|---|---|
| RRQ sign xavi8k (RRQ and VCT Pacific ~13:45 12 Dec; xavi8k "Excited to play for the Kingdom") | never read | lookback gap; the player's own post would also hit the "player account" prefilter |
| c0m "LFT c0m" (12 Dec 15:08) | never read | lookback gap |
| LEVIATÁN win the Radiant Invitational (12 Dec ~14:00) | RSS stale, X never read | stale cutoff, lookback gap; triage calls a title RESULT, so match chatter |
| QT DIG∞ qualify for VCT Pacific Kickoff (12 Dec) | never read | lookback gap; triage calls it RESULT |
| Babybay to Weibo (RocketBullets relaying @PolymarketVAL, 13 Dec 00:45) | never read | lookback gap |
| Rob Moore on Sentinels' roster costs (12 Dec 17:21, 13 Dec 21:09) | skipped | prefilter "question without a report" (the question was in the quoted post) |
| Xipto Esports qualify for VCT Pacific Kickoff (13 Dec ~10:15) | drafted twice (181, 182) | the redraw path skipped the dedupe and the story rows kept their first keys; the league's own posts were rejected in triage (vague, hype) |
| RRQ add pho as assistant coach (all four RRQ changes) | held (180) | the claim came only from @teamrrqofficial: "not a source the desk knows" (gate 18) |
| Pacific LCQ teams and dates (11:07, 18:03) | rejected, skipped | triage "hype or promo"; prefilter "question without a report" |
| VCT 2027 Kickoff brackets (22:58-23:24, five accounts) | 2 leads under the bar, the rest rejected or skipped | triage scores; prefilter "hype or promo" on "Predictions?" |
| Sen City Classic teams (21:41) | rejected | triage "vague" |
| Saadhak "not retiring", aspas "debut tomorrow" | skipped | prefilter "player account, no roster news" |

Causes over these 12 stories (some had two): lookback/watermark gap 5, triage verdict 6, prefilter 4,
stale cutoff 1, dedupe 1, source not known to the draft gate 1. The copy validator dropped none of them
silently: its hold on 180 was visible.

Outside sources: VLR.gg's news page for 12-13 Dec has two articles, both Red Bull Home Ground results
(results lane). THESPIKE and Hotspawn were checked through their RSS items only.

## 2. What changed

Intake (`news/x.py`, `desk/newslane.py`)
- Each X handle keeps its own watermark. A handle with none, or behind after a gap, is read back to it (at
  most 24 h, up to 20 pages instead of 5). A read cut short by the page cap leaves a "hole" that the next
  full sweeps finish, oldest first, 4 at a time; a hole is given up loudly after 3 tries or at 24 h old.
- A 24 h safety sweep replaces one full sweep every `xSafetyHours` (default 6, 0 = off). The first full
  sweep after a deploy runs one, so no manual backfill is needed.
- twitterapi.io allows 20 requests a second per account (all clients of the key together). The desk spaces
  its requests 0.25 s apart and retries a 429 after 1, 2 and 4 s (or its Retry-After, up to 10 s). A query
  that still fails keeps its handles' watermarks, so the next sweep reads the gap (14 Dec 00:00 UTC: one
  429 on 1 of 10 queries, 27 handles).
- Stale cutoff 24 h for X and RSS (n8n used 6 h).
- Sources: X 264/264 and RSS 3/3 enabled rows of the n8n `sources` table. Gate 18 ("not a source the desk
  knows") also accepts the 183 team and staff accounts from n8n's disabled rows (`data/team_accounts.json`)
  and every roster person's own X handle.

Judgement (`news/prefilter.py`, `news/prompts.py`, `news/triage.py`)
- Prefilter: a tournament announcement (bracket, draw, seeding, schedule, format, LCQ, line-ups) is not
  hype; the question rule reads only the poster's own words (not the quoted post) and accepts a quoted
  statement or a list-shaped report ending in a question; more ways a player states a move or their future
  ("excited to play for", "nova jornada", "aposentar", "agente livre").
- Triage and draft prompts: VCT qualification and elimination, titles, tournament announcements,
  concrete statements on money, contracts, rosters or retirement (in any language: Saadhak's "eu não vou
  aposentar agora" is the example), and two-word LFT posts are news. Scores,
  sweeps, semifinals and finals inside any event, clutches, MVPs and stat graphics are match chatter for
  the results, clips and stats lanes.
- A RESULT verdict that sends a team to (or out of) a VCT event, or wins a title, becomes a REPORT.

Drafts (`desk/tick.py`, `desk/newslane.py`)
- Every news draft has `lane: "news"` and `via` = x, rss, manual or lead.
- Photos: `photoSubject`, `secondSubject` from the other side of the story (the team for a player story, a
  player for a team story) and up to 6 background people in `photoPeople`.
- Dedupe, besides the n8n event keys:
  - one story per team per UTC day when no person is in it, whatever kind each post got (drafts 181/182).
    The copy's own team decides ("Xipto qualify after beating Sharper" is Xipto's); without one, a story
    naming two or more clubs gets no such key. Spellings are squashed ("XiptoEsports" = "Xipto Esports").
  - one card per VCT region announcement per day: region, LCQ or main event, and bracket, field, schedule
    or venue. A round-up naming several regions stands alone.
  - the same post text twice is one story (RocketBullets reposted its Rob Moore post 51 s later).
  - keys without a subject are dropped: "kind:REPORT||<day>" joined every subject-less story of the day.
- At the same score a confirmed post is drafted before a report of it.
- Redraws are deduped and re-keyed: a redraw that turns into a story already on the board moves to the
  duplicate column, unless George scheduled, posted or moved it.
- A held card George has not touched gives way to a later version of the same story that can be posted;
  later copies point at the new card.
- A draft that comes back as a match result goes to the side (skipped, "the Results tab posts these")
  instead of Held.

## 3. How to test

```
cd ~/val-desk-wt/news/engine && ~/val-desk/engine/.venv/bin/python -m pytest -q
```

270 passed, 2 skipped (main 5e2c529: 219 passed, 2 skipped). A trial merge with main 5a62a46 (lane/page
merged) has no conflicts and passes: 314 passed, 2 skipped. New: `tests/core/test_newslane.py`,
`tests/news/test_news_calibration.py` (15 real posts as fixtures), more cases in `tests/news/test_x.py`.

Offline replay (never writes anywhere; reads production only with `--export`):

```
python scripts/replay_news.py --export items.json --hours 24        # the live desk's items, read-only
python scripts/replay_news.py items.json                            # prefilter only, free
ANTHROPIC_API_KEY="$(gcloud secrets versions access latest --secret=anthropic-api-key --project valbot-desk)" \
  python scripts/replay_news.py items.json --live --cap-usd 2 --cache cache.json
```

## 4. Replay: the last 24 hours, next to n8n

Input: 188 real posts from 12 Dec 23:52 to 13 Dec 23:42 UTC: the 132 X and RSS items the live desk stored
(its X read only reached back to 04:46) plus 56 X posts only the n8n desk read. Real Claude calls (Haiku
triage, Sonnet drafts), all in memory, in 30-minute steps; no photo search.

The new pipeline: 86 skipped by the prefilter, 74 rejected in triage (46 of them match chatter), 14 drafted,
11 duplicates, 3 leads. On the board:

| Ready to post (10) | From | Copies in Duplicates |
|---|---|---|
| xavi8k joins RRQ as their shotcaller | @RocketBullets 00:42 | |
| RRQ add pho as assistant coach | @VALO2ASIA 07:12 | 1 (RocketBullets relaying RRQ) |
| Xipto Esports book their place at VCT Pacific Kickoff | @VALO2ASIA 10:16 | 4 (the league twice, Sheep, RocketBullets) |
| Pacific Kickoff LCQ field set, 17-20 Dec | @vctpacific 11:07 | 1 (RocketBullets' four teams) |
| Sentinels: 2023 was the costliest roster year (Rob Moore) | @RocketBullets 21:10 | 1 (its repost) |
| VCT Pacific Kickoff bracket and first matches | @RocketBullets 22:58 | 1 (VALO2ASIA) |
| VCT EMEA Berlin Kickoff upper bracket | @vct_emea 23:04 | 2 (RocketBullets, the full draw) |
| VCT Kickoff brackets set in all three regions | @ValorantEsports 23:14 | |
| VCT Americas São Paulo Kickoff bracket | @valesportsna 23:18 | 2 (the league, RocketBullets) |
| VCT EMEA Kickoff starts 14 Jan | @vct_emea 23:24 | |

- Held (1): Babybay to Weibo Gaming. The claim comes only from @PolymarketVAL: "not a source the desk knows".
- On the side (5): two Red Bull Home Ground semifinal results ("the Results tab posts these"); leads under
  the bar: RBHG semifinals set (45), Xipto's "road to Kickoff" (30), Sen City Classic teams (45).
- The league's own Xipto post was drafted first but held (its team, "XiptoEsports", is not in
  roster_teams); VALO2ASIA's version could be posted, so it took over.
- Still rejected in this run: Saadhak "eu não vou aposentar agora" (triage misread it). Fixed after the
  run with an example in the statements rule (commit 275e0f2). Checked live: a triage-only rerun of the
  window in the same batches drafts Saadhak (statement, 55); 6 of 101 verdicts changed (the two RBHG
  semifinal results became match chatter, small leads either way) and the news count stayed at 28.
- aspas "Amanhã é dia de estreia" (debut tomorrow) stays out: triage calls it hype, as there is no new
  event in it.

**n8n, same window: nothing sent.** Its last story is #1844 (11 Dec 15:02 UTC); every candidate since is held
on the OpenAI error. Its last full day for scale (11 Dec, 13 stories, #1832-#1844): Operation Nightfall;
the VALORANT Arcane trailer; young Fade; Vitality's award at The Game Awards; TenZ competing again; QT DIG∞
one series from Kickoff; Global Esports' CEO on leaving VCT; All Gamers vs Vitality (Radiant Invitational);
Murash Gaming one series from Kickoff; G2 2-0 on RBHG day 1; QT DIG∞ vs Murash in the final; marteen the
highest-rated player in VCT EMEA (stats); lovers rock in talks with NOVA.

**Beta 1, same window:** 3 drafts (pho held; Xipto twice), 1 duplicate and 2 leads.

Known gaps:
- The first version of a story makes the card. On bracket night that is often Riot's own post, whose text
  names no team (the bracket is in its image), so the card has no photo subject. The photo job then gives
  it the arena photo and no second photo. The reporters' versions that list the first matches sit in
  Duplicates, where George can restore one.
- The replay ran in 30-minute steps; live ticks run every 2 minutes, so there the earliest post wins more
  often than the best-scored one.

## 5. Cost per day (cap $10)

| | Per day | Basis |
|---|---|---|
| X, regular sweeps | ~$0.40 | 2,016 calls (10 queries every 10 min, 1 every 2 min between) and ~550 posts returned, $0.00015 each |
| X, safety sweeps | ~$0.18 | 4 a day, ~20 calls and ~270 posts each |
| Triage (Haiku) | ~$0.11 | replay: 102 items past the prefilter |
| Drafts (Sonnet) | ~$0.55 | replay: 14 drafts plus the copies found after drafting |
| George's redraws and alt captions | ~$0.05 each | 13 Dec: 3 redraws cost $0.14 |
| **Total** | **~$1.3-2** | cap $10 |

Live check: on 13 Dec 22:38-23:54 the engine spent $0.062 on X (175 calls, its first 24 h read included)
and $0.094 on triage (69 items). Testing this lane spent $1.95 on Anthropic (two full replays, two reruns
from the answer cache, the statement checks) and nothing on twitterapi.io.

## 6. Deploy notes

- No new env vars or secrets. New data file `engine/data/team_accounts.json` (the Dockerfile copies
  `data/`).
- New setting `xSafetyHours` (default 6, range 0-24, 0 = off).
- Firestore: no new index. Alias story rows (`<storyId>~<hash>`, `alias: true`) sit in `stories` and are
  read by the existing `eventKey in` query.
- After the deploy nothing is manual: the first full sweep (minute divisible by 10) reads the last 24 h of
  every handle, about 25 calls ($0.05). `POST /tick?backfill_h=24` does the same at once if wanted.
- Board health: a failed X query now reads "HTTP 429 ... (27 handles keep their watermarks; the next sweep
  reads the gap)". A 429 that clears within the retries leaves no error.
- Drafts that come back as a match result now sit in skipped, not held.
- Drafts 180-185 keep `lane` x or lead. No data fix needed: the page lane's `desk_lane()` (main 5a62a46)
  already files them under News.
- The page should show `photoPeople` (background people) if it lists photo subjects.

## 7. Open questions

1. The n8n desk: retire it, or fix its OpenAI model (gpt-5-mini 404s since 11 Dec)?
2. Results boundary: VCT qualification and titles stay in News; results inside an event go to Results.
   Right split?
3. Bracket days: one card per region (plus a round-up), or one card for all regions?
4. Not ported: YouTube, VLR forum and Reddit sources (18 of n8n's 435 sent stories in the last month, 4%).
5. A non-player in a story (Sentinels CEO Rob Moore) holds the card: "no verified flag in roster_people".
   Add staff to the roster with flags, or let staff go without a flag?
6. @PolymarketVAL as a source: RocketBullets relayed the Babybay to Weibo report from it, and gate 18 holds
   the card ("not a source the desk knows"). Trust it, or keep holding?
7. Confirmed posts from official accounts, and players' own posts, carry no "[@source]" tag (n8n's rule:
   #1832 Operation Nightfall had none). Tag every card?
8. Bracket cards with no photo subject (see Known gaps): photos lane to give them a second arena photo,
   or the teams of the first matchup?
