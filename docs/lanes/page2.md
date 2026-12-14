# Page lane, round 2: full width, fresh first, clips by views

Branch `lane/page2`. Only `page/` and this doc changed. No engine change, no new host, no new connector call.

## What changed

**Full width and a masonry (George: "this looks weirdly spaced")**
- The 1600 px cap on `.pt-app-content` is gone. The deck uses the whole width.
- Cards are packed by a JS masonry (`VD.masonry`): each card goes into the shortest column, newest first, a
  tie goes left. No holes under short cards.
- Card width presets set the narrowest a card may be, and the columns stretch to fill the row:
  Narrow 220 px, Medium 300 px, Wide 380 px, One = a single centred column of at most 720 px. A phone
  (640 px or less) always gets one column.

  | screen | Narrow | Medium | Wide | One |
  |---|---|---|---|---|
  | 2000 px | 7 | **5** (was 4 plus an empty strip) | 4 | 1 x 720 |
  | 1440 px | 4 | 3 | 2 | 1 x 720 |
  | 390 px | 1 | 1 | 1 | 1 |

- Narrow cards put the two photos side by side on top. Wide cards (464 px and up) get bigger photos.
- The deck lays out again on a resize, a photo load, and a tab, filter, sort, search or width change.

**Nothing moves under George's hand.** What a poll changes (a card in, out, reordered or rewritten) waits:
- while he works: the pointer moving, the pointer resting on a card (up to 1 min) or a button (10 s), the
  page scrolling, text selected, an edit, a link box, a save running, and the 2 minutes after a copy
  (until he presses Posted or Skip on that card);
- while he is scrolled into the deck.

Meanwhile:
- A **"1 new post"** button floats at the top ("↑ 1 new post" when he is scrolled down). Pressing it
  brings the cards in at once.
- A card that left (posted, skipped, set aside for age, moved tab) stays in place, faded, under a label
  such as "MOVED TO POSTED", until the deck settles.
- The card he points at still updates in place. When it grows, only the cards below it in its own column
  make room.
- Anything left open holds the deck for a minute at most. Switching to another tab (X) releases it,
  except after a copy.
- When it settles, new cards slide in at the top and the others glide to their places (no motion with
  reduced motion on).

**Fresh first (contract 2)**
- News To post shows posts whose original post (else the draft's creation time) is under 24 h old.
- A new **Older** filter, News only, shows the rest with its count. "2 older" is also in the tally.
- News the desk sets aside for age (`column: "skipped"`, `skipReason` starting `Older than 24 h`) goes
  under Older, not Skipped. Its card offers **Posted** and no "Back to post", because the desk would set it
  aside again.
- Each card's meta line shows the original post's age, e.g. "51 MIN AGO". Hovering it shows the exact time.
- **NEW**: a draft that a tab's poll shows for the first time gets the NEW chip for 10 minutes. It sits on
  top of the Latest and Arrived sorts meanwhile, and slides in at the top. The ids each tab has seen are
  kept per browser (`vd-seenids-v1`, `vd-new-v1`), so what came in overnight is NEW on the next visit. This
  replaces round 1's "since George last looked" mark.

**Clips by views (contract 3)**
- The Clips sort is **Most viewed | Latest**, with Most viewed as the default. Clips without a count come
  after the counted ones, newest first. Held clips go last.
- Each clip card shows "205K views · 889 likes" and, on the next line, "updated 37 min ago" (`viewsAt`).
  Hovering shows exact counts, reposts and views an hour.
- With no `views`, both lines are hidden. With no `viewsAt`, only the "updated" line is hidden.
- Each tab keeps its own sort. Settings move from `vd-ui-v1` to `vd-ui-v2`, and the old Arrived and width
  choices carry over.

**Unchanged:** Copy + images, Text only, Edit, Add link, Posted, Skip, Copy + video, the Quotes tab, the
health line, the lightbox, the downloads. The connector calls are the same: VAL Desk `board_get`,
`board_post`, `board_image`; Quote Desk Links `suggest_market`, `mint_link`.

## Proof

**Tests**
- `node --test page/test/`: **33 pass** (round 1 had 23). The 10 new tests cover freshness by the original
  post's time, News only; age-skipped under Older; NEW for 10 minutes and its place in each sort; the views
  sort; the view line and its hiding; compact numbers and ages; the column counts above at every width; the
  masonry (shortest column, tie left, no holes in 50 random decks); and restack.
- `python3 page/build.py --check`: passes. `index.html` is 125,496 bytes.
- `cd engine && .venv/bin/python -m pytest -q`: **457 passed, 2 skipped**, unchanged.
- `node page/dev/deck_check.mjs page/dist/dev.html`: **22/22 pass**, no page errors. It drives headless
  Chrome (its own temp profile, muted) through:
  - an arrival while the pointer moves: nothing moves, the button says "1 new post", the card slides in
    after rest;
  - the pointer resting on a card: holds, then releases after 1 min;
  - pressing the button: the card comes in at once;
  - scrolled down: holds with "↑ 1 new post", then comes in at the top;
  - a copy holds even with the pointer away; Posted leaves a faded "Moved to Posted" card; then it settles;
  - every bound on the holds, and the tab switch;
  - 2000 to 1440 to 390 px mid-work;
  - the four presets; Clips sorted by views.

**Real data (read only).**
- `page/dev/capture_live.py` read the live desk on 14 Dec at 01:47 UTC through round 1's read-only store.
  Every write raised; `board_post` was never called.
  - News: 17 drafts (8 unsorted, 1 held, 6 duplicates, 2 skipped). 7 are fresh, from 210 (0.5 h) to 182
    (15.5 h). 191 (25.1 h) and 192 (held, 25.0 h) land under Older.
  - Results: 2 (FNATIC 2-0 LOUD, G2 2-1 Sentinels). Stats: 0.
  - Clips: 30, all with intake counts, from #206 (205,235 views, 889 likes, 10 reposts) and #200
    (166,138 views, 3,821 likes) down to #219 (657 views).
- The dev harness now runs on that capture: News, Results and Clips from 14 Dec, Quotes from 13 Dec, Stats
  and two edge-case clips from mocks.
- `window.__mockArrive()` brings draft 210 in on the next poll, to show the slide-in.

**Screenshots** in `docs/lanes/page2-shots/`, taken by `node page/dev/shots.mjs` (dark unless noted):
- 2000 px:
  - `01` News at Medium: 5 columns, no right strip.
  - `02` 210 arriving.
  - `03` Clips, Most viewed.
  - `04` Narrow (7 columns).
  - `05` One.
  - `06` light mode.
- 1440 px:
  - `07` News.
  - `08` Older.
  - `09` Clips, Latest.
  - `10` held while working: faded "Moved to Posted" card and the "1 new post" button.
  - `11` scrolled down: "↑ 1 new post".
- 390 px:
  - `12` News.
  - `13` Clips.
  - `14` Older.

## Deploy notes

- No env vars, secrets, settings or migrations.
- Publish as in round 1 (`docs/lanes/page.md`, "Publish"): `python3 page/build.py --check`, then
  `page/dist/index.html` as `index.html` on artifact `c9276fd4-671c-4f82-9d65-7eecf90ff098`. The declared
  capabilities are unchanged: downloads; VAL Desk `board_get`, `board_post`, `board_image`; Quote Desk Links
  `suggest_market`, `mint_link`.
- **Needs the desk lane:** feed rows must carry `skipReason`, which is not in `BOARD_KEYS`
  (`engine/desk/drafts.py`) today. Without it, news set aside for age shows under Skipped instead of Older.
- **Needs the clips2 lane** for live counts: `views`, `likes`, `reposts`, `viewsAt`, `viewsPerHour` at the
  top level of feed rows. Until it lands the live page shows no counts and sorts clips newest first. The
  harness counts are the intake numbers, with `viewsAt` set to the detection time.
- On first open after publishing, every tab's first poll marks nothing NEW, because there is no remembered
  id list yet. From the next poll on, arrivals get the chip.

## Not verified

- The real claude.ai frame: clipboard, downloads, connector prompts and George's own 2000 px screen. Proof
  is from the dev harness in headless Chrome.
- Live clip counts from the clips2 lane, and `skipReason` from the desk lane (both built to the contract,
  simulated here).

## Questions for George

1. A poll's changes wait up to 1 minute while the pointer rests on a card. Is that right, or should new
   posts come in sooner?
2. One is a single 720 px column in the middle. Do you want it full width instead?
