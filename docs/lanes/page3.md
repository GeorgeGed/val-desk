# Page lane, round 3: photo options, no "on its way", check badges, relayed quotes, audit

Branch `lane/page3`, cut from main `21e21b8`. Only `page/` and this doc (with `page3-shots/`) changed. No engine
change, no new host, no new package. The page still calls only `board_get` and `board_post` on the VAL Desk
connector, now also on the round 3 paths (ROUND3 contracts 1, 2, 3 and 6).

## What changed

**Photo options (George: "have some alternative options ... perhaps a logo or something else")**
- Clicking a card's photo opens its Photos panel: a sheet on the right, full screen on a phone. A clip's
  poster still opens the video.
- The top of the panel shows the card's two photos with caption, credit and check written out. The one he
  clicked is outlined. "Swap photos" swaps them (Photo 1 is the one X shows first). Clicking a photo in the
  panel opens it full size, with "Photo 1 · Face checked", the caption and the credit.
- Below come the options from `/board/photos/<id>`, grouped as contract 3 says: each person on the card,
  then each team with its logo card first, then event frames, at most 8 a group, names spelled as on the
  card. Each tile has the 5:7 thumb with its check badge, the caption, the credit and two buttons, Photo 1
  and Photo 2. The slot he clicked is the blue button. A photo already on the card is outlined and says
  "In photo 1", and its button reads "In 1".
- One click sets the slot: `board_post /board/draft/<id> {action: "setphoto", slot, key}`. The card takes the
  returned `{draft}` at once (imgV bumped, so the new photo loads), the panel keeps its scroll position and a
  toast says "Photo 1 set". Swap is `{action: "swapphotos"}`. A failed call says what went wrong and the
  panel stays usable.
- Thumbs come from `/board/opt64/<key>?s=thumb`, at most 3 at a time, the card's own two first. The key is
  URL-encoded in the path. The engine's `split_path` splits on `/` before it unquotes, so a key holding `/`
  or `?` arrives whole.
- States: loading ("Finding other photos of BABYBAY..."), a subject with nothing ("No other photos of X
  yet."), an error with Try again, and a desk without these paths yet ("Other photos and logos are not on the
  desk yet. They come with the desk's photos update."). In that last state Swap is hidden and the two
  photos still show.
- Keyboard and phone: focus goes into the panel and stays there (Tab cycles). Escape closes the full-size
  view first, then the panel, and focus goes back to the photo he clicked. At 390 px the panel is full
  width, options in two columns, buttons at least 42 px tall, nothing wider than the screen.
- Page2's rule holds: while the panel is open the deck does not move. A poll's changes wait until he
  closes it.
- A slot George set by hand (`photoSetBy: "george"` on the slot, or `{"1": "george"}` on the row) says
  "You picked this one." in the panel.

**Never "Photo on its way"** (contract 2)
- No card prints it, on any tab, whatever `imgMsg` says. A slot without bytes is a quiet "Choose a photo"
  box that opens the options. The engine's waiting notes are dropped. Only real faults show ("Photo file
  missing", "Draft gone"), and only on clips, where there is no panel.

**Check badges** (contract 1)
- A small dark chip at the foot of each photo: green dot "Face checked", amber "Caption only", plain "Logo",
  plain "Event". It comes from `photoInfo` (a logo or event frame without a check still says Logo or Event)
  and shows only once the image has loaded.
- Copy + images copies the image bytes and the copy, never the card's HTML, so the badge is never in what
  he pastes.

**Relayed quotes** (contract 6)
- They sit in the Quotes tab with the daily deck, newest first.
- A small "via RocketBullets" chip sits in the card's top line, outside the copy. It links to the
  aggregator's post when that post is one of the card's sources (that source is then not listed twice).
  Copy + images and Text only copy exactly the copy.
- The chip shows for any `viaAccount`, or as "via X" for `via: "xquote"` without an account. The engine
  already writes `via` on news drafts ("lead", "x" in `desk/tick.py`). Those never show a chip.

## Audit (18 Dec feed at 11:57 UTC, 2000 / 1440 / 390 px, light and dark)

| # | What was wrong | Now |
|---|---|---|
| A1 | The header took 290 px on a desktop and about 500 px on a phone before the first card | Title smaller with the tally beside it. On a phone the title is hidden (the tab bar names the tab), "posted / copied today" too, and the deck has no inset. The first phone card starts at 392 px, was 515 |
| A2 | "16 cards" beside the sort buttons repeated the tally | Shows only when it says something: a search's matches, or "40 of 42" when the tab is trimmed |
| A3 | Search placeholder cut off | Flexible width, "Find a name or a word" |
| A4 | Card top line: lane name repeated, dots, `#id` and time wrapping onto a second line | Sources left, `#id`, then age and London time on the right. Lane label dropped (the tab says it). Clock short: "06:51", "Thu 19:44", "3 Dec" |
| A5 | Action buttons wrapped into two or three rows, differently on each card | Two fixed rows on Medium and Wide (Copy + images, Edit, Text only / Add link ... Posted, Skip), one row on One |
| A6 | Narrow text column beside the photos on Medium | Left: it is the Quote Desk format (photos left of the copy). Wide and One give the copy more room |
| A7 | Clip posters cropped from 16:9 to 5:7 | The poster runs the card's width at the video's own shape, with its length ("Clip · 0:40") |
| A8 | "Photo on its way" under clip #479 | Gone |
| A9 | Held reasons in engine words (`team "MEATZN" is not in roster_teams and the post gives no flag`) | Plain: "No flag for MEATZN: the team is not in the desk's roster yet." The engine's words are in the tooltip |
| A10 | Phone: the Show bar wrapped to two rows | One row |
| A11 | Wrong or weak photos: #473 (Sharks leaving XLG) shows two YNG Sharks 2021 shots of other players, fra and prozin, so "Sharks" matched the old team name. #467, #478 and #442 show arenas | Not a page fix: photos3's face check and options. The badges now say "Caption only" or "Event", and the panel offers the XLG logo and other shots in one click |
| A12 | Dev mark said "fixtures of 13-14 Dec" | "desk of 18 Dec" |

Smaller: busy labels read "Loading" (was "Getting photos") and "Clip 1 of 3" (was "Clip part").

## What the page needs from intake and photos3

- `photoInfo`, `photoSetBy`, `via` and `viaAccount` are not in `BOARD_KEYS` (`engine/desk/drafts.py`) on main
  `21e21b8`, so `/board/feed` drops them. Whoever adds the fields must add them there too, or the page shows
  no badges and no via chip. Adding `via` is safe for the page (see above).
- `/board/photos/<id>`, `/board/opt64/<key>?s=thumb[&part=N]`, and `setphoto` / `swapphotos` answering
  `{draft}` with imgV bumped, exactly as contract 3 says.
- Until photos3 merges, the live page works as today, plus: no badges (no `photoInfo`), and clicking a photo
  opens the panel with the "not on the desk yet" note, so full size is one click further away.

## The stand-in, and dropping it once photos3 and intake merge

`page/fixtures/photos3/` copies the contract shapes for the dev page: `photoInfo` for 36 cards (the capture's
and the two relayed quotes), options for #451, #473, #467, #450, #911 and #912, and two relayed quotes (#911
saadhak on LEVIATÁN, #912 lukxo on SEN canezerra, whose photo 1 has no bytes). Slots, captions, credits and
keys are the desk's own from 18 Dec. The extra thumbs are 10 real Riot Flickr photos already on the desk (read
with `board_get /board/img64`) and 6 logos from `seed/logos-kickoff-2027`. **The checks are made up to show
each badge**: five card photos and five options say "Face checked". The real checks come from photos3.

To drop it:
1. `git rm -r page/fixtures/photos3`.
2. `page/dev/mock.js`: delete the two blocks marked "photos3 stand-in, part 1 of 2" and "part 2 of 2", the
   `/board/photos` and `/board/opt64` branches in `boardGet`, the `setphoto` / `swapphotos` branch in
   `boardPost`, the `p3rows(...)` wrapper where `drafts` is built, and the `nophotos` / `optfail` flag lines.
3. `page/build.py`: the `"photos3": photos3()` line and the `photos3()` function.
4. `page/dev/deck_check.mjs` section I: keep "no card says a photo is on its way" and the no-paths check.
   The rest uses the stand-in's ids (473, 451, 911, 912). `page/dev/audit_shots.mjs`: the panel, badges,
   relayed and placeholder scenes use the same ids.
5. `page/dev/capture_board.py`: the three lines that keep the stand-in's thumbs.
6. Rebuild and run the checks below.

## Checks

- `python3 page/build.py --check`: passes. `index.html` 162,196 bytes (main: 125,496). `dev.html`
  1,489,854 bytes (main: 1,216,529), under the Browser pane's 2 MB. The 13 Dec thumbs and the new capture's
  are 150 px wide now to make room.
- `node --test page/test/`: 42 pass (33 on main).
- `node page/dev/deck_check.mjs page/dist/dev.html`: page2's sections A to H plus a new section I (14 checks:
  never "on its way", panel focus and order, groups, at most 3 thumbs in flight, set photo 1 to the XLG logo,
  swap, Tab and Escape, the deck holding while the panel is open, relayed quotes and their copy, the
  placeholder, the no-paths, error and phone states). Page2's check D now sends the scroll event itself and
  waits up to 8 s: with the Mac's display asleep Chrome delays scroll events by seconds (up to 32 s seen),
  which failed D twice on unchanged code.
- Engine: 783 passed, 4 skipped (no engine file touched).
- `page/dev/audit_shots.mjs` at 2000 / 1440 / 390 px, light and dark: no page errors.

## Tools added

- `page/dev/capture_board.py --call <board-call script>`: records the live tab feeds and thumbs, `board_get`
  only.
- `page/dev/audit_shots.mjs <dev.html> <out dir> <prefix>`: the audit screens.
- `page/dev/shrink_shots.py <in> <out> [prefix]` (engine venv, Pillow): small PNGs for docs.

## Screenshots (`docs/lanes/page3-shots/`)

Before and after: `*-1440-light-news`, `*-390-light-news`, `*-390-dark-clips`, `*-1440-light-quotes`,
`*-1440-light-card-held`, `*-1440-light-card-badges`, `*-1440-dark-card-clip`. New: `after-1440-light-panel`
(#473), `after-1440-dark-panel` and `after-390-light-panel` (#451), `after-390-dark-panel-options`,
`after-1440-dark-card-relayed` (#911), `after-1440-light-card-placeholder` (#912).
