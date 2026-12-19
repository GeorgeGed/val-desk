# Results and Stats lanes (branch lane/results)

Owner: the results lane. This branch covers the Results and Stats tabs and the 5:7 graphics they ship with.
It was cut from main 5e2c529 (beta 1 as deployed), and main 0a5227d (the page and news lanes) is merged in.
Nothing here has been deployed.

## What it does

**Results** (`engine/desk/results.py`, `engine/desk/vlr.py`):

- Every finished map and series from the events the desk covers gets a draft:
  - tier one: VCT leagues and Kickoffs, Masters, Champions, the Esports World Cup;
  - Red Bull Home Ground;
  - any event named in Settings → `tier1Events`.
- With `tierFilter` off, a match between two roster teams at any other event is covered too, with the TIER 2 tag.
- Game Changers, Challengers, qualifiers, Last Chance, Ascension, Premier, academy and showmatches never count.
- While a series is live there is one card per map. When it ends there is one card for the series.
- vlr.gg is the source. Liquipedia (`engine/desk/liquipedia.py`, through the lp-relay) checks each finished series when it can:
  - a contradiction holds the card with both scores;
  - silence, or no key, ships the card, and the draft's `resultNote` says which it was.
- The copy is VAL 30's, with George's team names (copy3) and his result verbs (copy4, 19 Dec 2026): a map is
  live, so it keeps the present tense of his live map posts; a series is over, so it is past tense, "took down",
  and a loss is "lost 2-0 to", the higher score first:

```
NEW 🚨: Sentinels 🇺🇸 take Bind 13-10 against G2 🇺🇸                           (a map, live)
NEW 🚨: G2 🇺🇸 take Lotus 13-3 against Sentinels 🇺🇸

G2 take the series 2-1                                                         (the deciding map)
NEW 🚨: FNATIC 🇪🇺 took down LOUD 🇧🇷 2-0                                       (first seen already over)
NEW 🚨: G2 🇺🇸 take Haven 13-4 against ZETA DIVISION 🇯🇵                         (best of one: its map)
NEW 🚨: G2 🇺🇸 won Red Bull Home Ground 🏆

G2 took down Sentinels 🇺🇸 2-1 in the grand final                               (a grand final)
NEW 🚨: OXY 🇺🇸 finished on a 0.59 rating as Sentinels 🇺🇸 lost 2-1 to G2 🇺🇸   (a bad game, from the board)
```

- Flags come from the roster first, so G2 is always 🇺🇸. Otherwise they come from the country vlr.gg shows.
- A team with neither flag is held ("no flag for X"). A nationality is never guessed.
- A result card has no "[@source]" line: no account posted it. vlr.gg is in the draft's sources.

**Stats** (`engine/desk/stats.py`):

- When a match day ends, the two best-rated players get one draft and two performer cards.
- A match day is one event's series with less than 8 hours between one start and the next.
- A day is over when:
  - every series in it is final;
  - nothing of that event is live;
  - nothing more of it starts within 8 hours;
  - 30 minutes have passed since the last start.
- The rating is each series' vlr.gg Rating 2.0 ("All Maps") weighted by the rounds played in it. A player who played one series that day shows exactly vlr.gg's number.
- The copy follows write-stats-copy.md (George, 25 Sep): who leads and where, the second name with the match behind it, and the region line only when the top two share a region. There are no numbers in the tweet, a tie has no leader, and there is no attribution line.

```
NEW 🚨: keiko 🇬🇧 is the highest-rated player of day 2 at Red Bull Home Ground

marteen 🇨🇿 is a close second after FNATIC 🇬🇧 took down G2 Esports 🇺🇸

EMEA on top 🇬🇧🇨🇿
```

- Cards: STATS / KEIKO / TOP RATING 1.51 and STATS / MARTEEN / SECOND BEST RATING 1.42.
- Each card is on that player's own Riot photo. It is never drawn on the arena, a team shot or the other player. If no photo of a player passes the identity rules, that slot stays empty and the draft is held: "no Riot photo of keiko passed the identity rules (New photo or upload one)". New photo on a performer slot also takes only that player's own photos. This follows George's rule of 30 Sep: a stats post is a photo card with the player's name and number on it, or it is held until it can be.
- A tie at the top has no leader ("X and Y share the top rating of …", JOINT TOP RATING on both cards). If a player is level with the last name the copy has room for, the draft is held ("marteen tied with keiko on 1.39 but the copy names only keiko"), so nobody is dropped the way Derke was.
- The optional top-5 chart card (`statsCharts`, off) is a separate draft held for George. It never replaces the performer cards (see the questions below).

**Images** (`engine/desk/graphics.py`):

- Every result and stats draft has two different 5:7 images in the existing slots `/board/img/<id>/1` and `/2`.
- Results:
  - slot 1 is the winning side with the result card drawn on it (RED BULL HOME GROUND / G2 ESPORTS / TAKE THE SERIES 2-1);
  - slot 2 is the losing side, clean.
- Each side is fronted by its best-rated player whom the roster already lists at that team. That way the shirt matches the team on the card even in the off-season. For example, FNATIC's best player in the semifinal was marteen, a Gentle Mates player all 2026, so FNATIC is fronted by Cloud. With nobody like that, the side is fronted by its best-rated player.
- Stats: both slots are performer cards.
- Photos are picked by the news desk's own picker, which applies its identity rules, the Game Changers exclusion and photo rotation. They are recorded in `photo_uses`, so the same photo is not reused.
- The Mac helper crops the photos exactly as it does today. Nothing changed on the Mac.
- When the helper uploads the full image, the engine draws the card from it:
  - the card goes to `card-full` / `card-thumb` keys;
  - the clean crop stays in the bucket;
  - the slot serves the card.
- A new photo, a new version or new words redraw the card. A tick step (`cards`) catches images that arrived without an upload (a stage photo already cached, an image George uploads), and words edited later.
- The design ports compact-card.js (Tungsten Black headline, Proxima kicker tag, type on the blue slab, scrim, cool grade, grain, corner marks, white logo) at 1000x1400. A stage photo sets its type at 60%, as buildStageHtml does.

## Fields added

Draft documents (`drafts`) gain these fields:

| field | meaning |
|---|---|
| `lane` | `"results"` or `"stats"`: the desk tab. Main's `board_draft` shows it, so `/board/feed?lane=results` and `?lane=stats` carry these drafts (tested). |
| `category`, `label`, `format` | `result` / `stats` / `stat`, then `RESULT` / `STATS`, then `"card"` |
| `cards` | `{"1": spec or null, "2": spec or null}`. A spec is `{kicker, subject, verdict}` or a chart: `{kind:"chart", kicker, title, rows:[{name,value,note}]}`. |
| `slotSubjects` | `{"1": handle, "2": handle}`: who each slot shows. "New photo" and the picker search for that slot's own person. |
| `result` | `{vlrId, url, event, stage, kind: map or series, map, mapName, scores, series, winner, loser, bo}` |
| `resultNote` | what Liquipedia said: agrees, has no row, no relay key, … |
| `stats` | `{event, label, matches, top:[{name, team, rating, rounds, maps}]}` |
| `manual` | true for a card the board asked for |
| `photos[s].card` | `{v, hash, full, thumb}`: the card drawn for this slot version |
| `photos[s].keys.photoFull` / `photoThumb` | the clean crop. `keys.full` / `keys.thumb` serve the card. |

`draftx` (extras) gains `slotCandidates: {"1": [...], "2": [...]}`, so slot 2's next photo is never slot 1's person.

New collections:

- `results`: one document per vlr.gg match, holding maps, players, what was announced, and its status when first seen.
- `resultclaims`: one document per announced card key (`map:<id>:<n>`, `series:<id>`, `stinker:<id>:<nick>`, `stats:<event>:<first id>`). The lane creates these atomically, so no card is ever announced twice.

The cursor `cursors/results` holds:

- `open`: series being followed;
- `listed`: every covered row seen in the last 4 days;
- `queue`: board requests;
- `schedAt`, `resAt`, `last` and `lastPoll`.

Counters `counters/lp-YYYYMMDDHH` hold the hourly Liquipedia budget.

Board routes:

- `GET /board/results` returns `{queue:[{url, since, manual}], recent:[Draft], last, lastPoll}`. `recent` is the lane's drafts from the last 48 h. This shape was already in beta 1, returning empty lists.
- `GET /board/stats` returns the same shape for the Stats lane. It is new.
- `POST /board/results {url}` queues a vlr.gg match link for a result card. In beta 1 this answered "off in this beta".
- `POST /board/results {url, stinker: "<player>"}` makes a bad-game card: "NEW 🚨: OXY 🇺🇸 finished on a 0.59 rating as Sentinels 🇺🇸 fell 1-2 to G2 Esports 🇺🇸".
- Library: `results` now lists the last 7 days of result drafts that have a photo.

**For the page lane:**

- The Results and Stats tabs read `/board/feed?lane=results` and `?lane=stats`, as the page already does. The test `test_each_tab_gets_its_own_drafts` covers this.
- Copy and Add link work as on any draft: the text is in `caption`.
- Health:
  - the `results` row starts with `Failing: vlr.gg …` when a list read fails or reads as empty, which is the page's down state;
  - it says `Off in settings (resultsOn).` when the lane is switched off;
  - otherwise it reads like "2 new cards. 1 live. vlr.gg 4 calls. …".

Settings (desk keys, booleans):

- `resultsOn` (true): the Results lane.
- `statsOn` (true): the Stats lane.
- `statsCharts` (false): the chart trial.

## Cadence and budgets

Each two-minute tick runs `queue → results → stats → intake → triage → drafts → cards → prune`.

vlr.gg:

- `/matches` is read every tick while a covered series is live, starts within 30 minutes or has just finished. Otherwise it is read every 10 minutes.
- `/matches/results` is read every 10 minutes.
- A live series' own page is read:
  - when the list's map count moves (a map just ended);
  - every 10 minutes otherwise;
  - once more when the series leaves `/matches`.
- Each tick reads at most 4 match pages and makes at most 3 drafts, and stops with 45 s of the tick left. That respects `time_left()`.
- A series whose page fails (HTTP error, odd markup, a failed write) is reported and skipped: the others go on. Its page then waits 2, 4, 8 … up to 60 minutes between tries.
- Requests are 2 s apart, with the desk's User-Agent. A quiet hour is about 12 requests, and a live series about 40 an hour.
- When catching up, the newest result goes first. The first tick after a deploy posts series cards for the last 24 h of covered results, never stale map cards.

Liquipedia:

- At most one call per tick, and only when a series has newly finished.
- At most 12 an hour, counted in Firestore so every instance shares the budget.
- Always through the relay, never from the Mac.

Flickr:

- Each draft makes two photo picks of up to 12 searches each, 0.4 s apart. This is the news picker with its own limits.
- Stats days are rare.
- On a busy league day, results add roughly 400 searches a day to the shared key.

## How to test

```
cd ~/val-desk-wt/results/engine && ~/val-desk/engine/.venv/bin/python -m pytest -q
```

On the merged tree this gives **367 passed, 2 skipped**. Main 0a5227d gives 315 passed, 1 skipped in ~/val-desk. The second skip here is main's val-board e2e test, which skips when ~/val-board is not beside the checkout, as in a worktree. The lane adds 53 tests.

| file | tests | what they cover |
|---|---|---|
| `tests/core/test_results.py` | 31 | parsers, coverage, copy, live → map cards → deciding map, the Liquipedia hold, the board queue and stinker, slot candidates, a failed write retried, one odd page isolated and backed off, vlr.gg down |
| `tests/core/test_stats.py` | 16 | days, labels, ratings, copy (close second, exact gap, tie, tie for second, region, no flag), waiting while live, performer photos and New photo, the per-lane feeds, the list's edge |
| `tests/core/test_graphics.py` | 6 | card size and weight, compose on upload, the clean photo kept, thumb re-upload, redraw on new words |

Notes on the tests:

- They run on real Red Bull Home Ground pages saved on 13 Dec, in `tests/core/fixtures/vlr`. The pages are trimmed and gzipped, and the trimmed pages parse identically to the originals.
- No test can reach vlr.gg or Liquipedia: `vlr.offline()` is true under pytest unless `DESK_LIVE_HTTP=1`.
- Graphics tests draw with Pillow's own font, because the licensed fonts are not in git.

To render real cards locally, use `engine/tools/render_local.py`. It runs on a memory desk and writes nothing to production:

```
gcloud secrets versions access latest --secret=flickr-api-key --project valbot-desk \
  | ~/val-desk/engine/.venv/bin/python tools/render_local.py --key-stdin \
      --pages /tmp/vlr --out /tmp/cards --at 2026-12-13T05:30:00Z --live --max-vlr 4
```

- It reads saved vlr.gg pages first, and fetches missing ones with `--live`.
- It picks photos with the news picker, downloads them from Flickr, and crops them with the Mac helper's own `--crop` (the quote bot's Python, OpenCV + YuNet).
- It uploads through `photojobs.upload`, so the cards are drawn by the same code as in production.
- It writes:
  - `OUT/<lane>-<id>-<slot>.jpg` (the card);
  - `-photo.jpg` (the clean crop);
  - `sheet-<id>.jpg`;
  - `drafts.md`.
- `--watch MINUTES` follows live vlr.gg every `--every` seconds, and `--no-photos` skips Flickr.

## Deploy notes

1. **Fonts.**
   - `engine/assets/fonts/Tungsten-Black.otf` and `Proxima Nova Extrabold.ttf` are licensed and gitignored.
   - `scripts/deploy.sh` copies them in from `~/valbot-n8n/card-design/assets/fonts` (override with `CARD_FONTS`).
   - `.gcloudignore` does not exclude them, so they reach the build, and the Dockerfile now has `COPY assets/ assets/`.
   - `engine/assets/logo-white.png` is committed.
   - Without the fonts, nothing breaks: the draft keeps its clean photo and `imgMsg` says "card fonts or logo missing".
2. **Liquipedia relay.**
   - The engine reads `LP_RELAY_KEY` (secret) and `LP_RELAY_URL` (plain, optional; the default is `https://lp-relay-1073325624151.europe-west1.run.app`).
   - The key exists only in n8n's "Liquipedia" credential.
   - To turn the check on:
     1. Create the secret `lp-relay-key` in valbot-desk.
     2. Grant `val-desk-run@` `roles/secretmanager.secretAccessor` on it.
     3. Redeploy. `deploy.sh` adds it only when the secret exists.
   - Until then every result runs on vlr.gg alone and says so.
   - I only called `/health` on the relay (`{"ok": true}`). I never called LPDB.
3. **Firestore.** No composite index is needed. Every new query is a single equality or a single range: `results.start >`, `drafts.createdAt >=`, `drafts.updatedAt >`. The new collections are created on first write.
4. **Settings.** These keys need nothing stored; their defaults apply:
   - `resultsOn` and `statsOn` (on);
   - `statsCharts` (off).
5. **The first tick after deploy** catches up the last 24 h of covered results, newest first, three a tick. Expect up to about 10 series cards over the first few ticks after a busy day, all for things that really happened in those 24 h.
6. **Mac helper.** No change. It sees the slots as jobs as before, and the card is drawn in the engine on upload.

## Verified, and how

All checks were local, on a memory desk. Nothing was written to Firestore, the bucket or Neon, and nothing was sent.

- **Red Bull Home Ground quarterfinals and semifinals** (live vlr.gg pages):
  - four result cards and the stats card, rendered with real Riot Flickr photos cropped by the helper's rails;
  - the copy above;
  - leaf 1.57 / keiko 1.39 for the quarterfinal and semifinal day.
- **Day 2 (11-12 Dec) replay at 02:30 GMT on the 12th:**
  - 10 series cards for day 2, plus the two late day-1 series inside 24 h;
  - day 1's stats were rightly skipped, because only part of that day was inside the window;
  - the day 2 stats card: keiko 1.51, marteen 1.42 ("a close second", EMEA on top);
  - 12 vlr.gg requests.
- **The live map-card path** is proven with a live-shaped page in the tests, and by following the Grand Final (FNATIC v G2, 14 Dec 01:00 GMT) live with `--watch`. The final report says what that caught.

## Known gaps

- **Off-season photos.** Riot has no photos of new signings in their new shirts (keiko at Sentinels, marteen at FNATIC). Results avoid this by choosing a player the roster already has at the team. Stats cards must show the named player, so keiko's card shows him in his 2026 shirt.
- **The bundled roster is stale for off-season moves.** `canezerra`, `Xeppaa` and `KEN` are not in it. Their flags come from vlr.gg's own country, and when vlr.gg has none the draft is held.
- **Liquipedia is off** until the relay key is in Secret Manager.
- **A series shown live on vlr.gg with no map scores yet** gets no map card until a map is over (13 with a lead of 2). Remaking a map after a technical pause is not special-cased.
- **Stats need every series of the day read.** A day gets no stats card when:
  - any of its listed series is unread; or
  - it began within 8 h of the oldest result the vlr.gg list has ever shown (`listFloor`), since a series before that edge could exist unseen.

  So a day that started more than 24 h before the desk first ran gets no card. That only happens after a long outage or on the first deploy.
- **Rating aggregation.** Ratings across several series are round-weighted series ratings, which is close to but not exactly vlr.gg's event-page number.
- **The chart card** (`statsCharts`) is drawn but was not shown to George.
- **Time.** The Flickr picks can take 20-30 s a tick on a busy results day.
- **Flickr rate limit.** My local renders hit Flickr's search limit (HTTP 429) at 00:14 GMT on 14 Dec. The key is shared with production, so I made no Flickr calls after 00:15. The val-desk Cloud Run logs for the two hours to 00:30 show no 429, but I did not read the desk's own error records. On a busy day, results and stats add Flickr searches to the same key (see Cadence).

## Questions for George

1. **Font licence.** Do the Tungsten and Proxima Nova licences cover drawing on a server (Cloud Run)? Until we know, the fonts are only copied in at deploy and never committed.
2. **Liquipedia key.** Should the relay key move from n8n into Secret Manager (`lp-relay-key`), or should we get a new key?
3. **Slot 2 on a result.** Is the losing side's player the right second image, or should it be a second photo of the winners, or the arena?
4. **The face on a result card.** It is a current-squad player of the winning team, not always the MVP (see the photos gap above). Is that right, or should it always be the MVP?
5. **The chart card.** On 30 Sep you said the leaderboard is not acceptable output. The top-5 chart card is off by default and only ever a held draft. Should it be deleted, or kept as a trial?
6. **Coverage.** Red Bull Home Ground is tier one here. Which other off-season events should count, such as Gwangju or Project Blender? `tier1Events` takes any of them.
7. **Stats with no source.** These numbers are the desk's own, from vlr.gg, so there is no "[@source]". Should the tweet credit vlr.gg in some form, or say nothing as now?
8. **A loss in the second line.** "keiko 🇬🇧 is second even as Sentinels 🇺🇸 fell to G2 Esports 🇺🇸": is that phrasing all right for a player whose team lost?
