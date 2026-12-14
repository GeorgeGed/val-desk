# Page lane: the VAL Board desk page

Branch `lane/page` in `~/val-desk-wt/page`, cut from main 5e2c529 (beta 1). Nothing pushed, merged,
deployed or published.

## What changed

**The page** (`page/`): one self-contained HTML file for the Claude Artifact, in the Quote Desk's look
(Anybody + Montserrat, the blue halftone sidebar, the same card buttons), light and dark.

- Tabs News | Results | Stats | Clips | Quotes, each with its to-post count and a green dot when
  something new arrived. On a phone the tabs sit above the page title; on a laptop they are the sidebar.
- One health line on top: `LIVE · TICK 2M AGO · ALL LANES UP`, or what is wrong (`NO TICK FOR 27M ·
  X FULL SWEEP OFF`). Tap it for every lane with its last note and London time, today's spend and the
  recent errors. A tab whose lane is down says so above its cards.
- Every card is what George pastes into X: the caption as written, then two photos (5:7 thumbs), the
  lane, the event time in Europe/London, the source handles (https links only), and a `#id`.
  Buttons, as on the Quote Desk:
  - **Copy + images** copies the text and saves both full-size photos as plain JPGs
    (`<subject>-<id>-photo-1.jpg`, `-photo-2.jpg`), one after another, retrying `rate_limited`.
    A clip card says **Copy + video** and saves `<subject>-<id>-clip.mp4` instead.
  - **Text only** copies just the text. **Edit** changes the text for this browser, with Undo edit.
  - **Add link** asks Quote Desk Links `suggest_market`, shows up to 3 markets with their
    "Ties to" line plus the two fallbacks (`Predict roster moves:`, `Trade on everything VALORANT:`),
    and calls `mint_link` only after **Yes, make link**. The line `<cta> polymarket.com/r/XXXX`
    (no https://) goes above the `[@source]` line. The button then reads **New link**; each click
    mints a new link and replaces the old line, never stacks.
  - **Posted**, **Skip**, and **Back to post** in the Posted and Skipped views.
- A **New** mark on cards that arrived since George last looked (the baseline moves after he has been
  away 2 minutes; a copied card is never new). Newest first, by when it happened or when it arrived.
  Search, To post / Posted / Skipped, four card sizes. Tap a photo for the full size; a clip plays.
- No posting, no scheduling, no key fields. Live: the feed is watched every 45 s, health every 60 s.

**The engine** (commit 158212c, `engine/desk/drafts.py` and `engine/desk/board.py`, my own functions only):

- `lane` on every feed and draft row: `news | results | stats | clips | quotes`. The stored `lane`
  wins when it is one of those; older drafts keep their source lane there (`x`, `rss`, `quote`...), so
  they are read from `hasVideo`, `category` and `format` (`desk_lane`).
- Two marks on `board_post /board/draft/<id>`: `{action: "copied"}` sets `copiedAt` and counts
  `copies` (column and rev untouched); `{action: "link", line, url, destination}` keeps the minted
  line as `linkLine`/`linkAt` (last 10 in `links`; an empty line clears it). So a reload or his phone
  shows the same link instead of minting another.
- Photos as JSON through `board_get`: `/board/img64/<id>/<slot>[?s=thumb][&part=N]` answers
  `{mime, bytes, parts, part, data}` (base64, parts of 300,000 characters counted from 0; a thumb is
  one part) or `{missing, reason}`. Beta 1's images depended on `board_image` image blocks reaching the
  page; this route does not. The page still falls back to `board_image` when the route is unknown.

## Fields the page relies on

| Field | Used for | When it is missing |
|---|---|---|
| `lane` | the tab | read from `hasVideo` / `category` / `format`, same rule as the engine |
| `caption` | the paste text | empty card text |
| `column`, `posting.status`, `posting.at` | To post / Posted / Skipped, held last | To post |
| `holdReason` | the held note | "Held by the desk" |
| `sourcePostedAt`, `detectedAt`, `createdAt` | event time (first one set), arrived time, New mark | |
| `sources[{who, url, lane}]` | the source line and links | no links (non-https URLs are dropped) |
| `hasImages`, `imgMsg`, `rev`, `imgV` | photo slots, the "No photo yet" text, cache key | |
| `photoSubject`, `secondSubject` | saved file names | the lane name (`news-182-photo-1.jpg`) |
| `hasVideo` | clip card | lane `clips` counts as a clip too |
| `copiedAt`, `linkLine`, `linkAt` | Copied pill, the saved link line | this browser's own record |
| `label`, `rumor`, `kind` | pills | |
| feed `drafts`, `counts`, `at`, `trimmed` | cards, counts, the "left out" notice | |
| health `lastTick.minute`, `lanes[{lane, at, note}]`, `errors[]`, `paused`, `spentToday`, `cap` | the health line and box | "Desk health unknown" |

Routes: `board_get /board/feed?days=2` (falls back to `days=1` on `response_too_large`),
`/board/health`, `/board/img64/...` (above), `/board/video/<id>?part=N`;
`board_post /board/draft/<id>` with `posted | skip | restore | copied | link`.

**For the other lanes:**

- **Health rows.** A tab shows its lane as down when a health row named `results`, `stats`, `clips`
  or `quotes` has a note starting with off / down / error / failed / failing / stopped / broken /
  blocked. News watches `x_fast`, `x_full`, `rss`, `triage`, `drafts` and the two key rows.
  The tick counts as stale after 10 min, `mac_helper` after 20.
- **Clips video route.** The page asks `/board/video/<id>?part=0` (then `part=1` if 0 is refused).
  It expects `{mime, parts, part, data}` (base64, ≤512 KB a part) or `{missing, reason}`, joins the
  parts in order and refuses a gap.

## Build and test

```
cd ~/val-desk-wt/page
python3 page/build.py              # page/dist/index.html (92,850 bytes, committed) + page/dist/dev.html (ignored)
python3 page/build.py --check      # fails if the committed index.html is not a fresh build
node --test page/test/             # 18 tests: lane mapping, link-line placement, paste text, sort, health, file names
cd engine && ~/val-desk/engine/.venv/bin/python -m pytest tests -q -p no:cacheprovider
                                   # 255 passed, 2 skipped (36 of them in tests/core/test_page_lane.py)
```

`build.py` also refuses a page without `<!DOCTYPE html>`, without the `claude:search` meta right after
`<title>VAL Board</title>`, with alert/confirm/prompt/window.open/eval/document.write, or loading
anything outside Google Fonts.

**The dev harness.** Open `page/dist/dev.html` from disk. It is the same page on a mock `window.claude`
(VAL Desk, Quote Desk Links, downloads) that answers from `page/fixtures/`. The fixtures are a
read-only capture of the live desk on 13 Dec (185 drafts, health, 27 real photos, 3 real
`suggest_market` answers), plus MOCK drafts 901-905 for Results, Stats and Clips; those lanes had no
drafts yet. Edge cases: `?mock=nomcp,approval,down,noimg64,nolinks,declined,empty,slow`, or in the
console `window.__mockFlags.add("down"); window.__mockRefresh()`.

- Re-capture: `~/val-desk/engine/.venv/bin/python page/dev/capture_fixtures.py --days 2 --photos 14 --full 2`
  (every write path raises).
- `python3 page/dev/make_mocks.py` remakes the mocks, the test clip and the small dev photos (needs ffmpeg).

## Verified in the in-app browser (dev harness)

Screenshots in `docs/lanes/page-shots/`:

| Shot | What it shows |
|---|---|
| 01 | Phone 375, light, News |
| 02 | Add link with the real suggestion for #182 |
| 03 | Clips |
| 04 | A clip playing |
| 05 | Phone, dark, News |
| 06 | Phone, dark, health box |
| 07 | Desktop 1280, light, News |
| 08 | Desktop, light, Quotes |
| 09 | Desktop, dark, Stats |
| 10 | A lane down and the tick stale |
| 11 | Waiting for the VAL Desk OK |
| 12 | No connector |

What was clicked through:

- **Layout.** No horizontal scroll at 375 px or 529 px; the document width equals the viewport.
- **Photos.** Thumbs load through `img64`, and through `board_image` with `noimg64`. Empty slots say
  "No photo yet".
- **Copy + images.** It saved `xipto-esports-181-photo-1.jpg` after one `rate_limited` retry and said
  photo 2 was missing. With `declined`, the toast says the text was copied and 0 photos were saved.
- **Add link on #182.** The market came first with its "Ties to", then both fallbacks. Mint gave
  `polymarket.com/r/MOCKLUDS`; the line landed above `[@VALO2ASIA]` and the button turned into New link.
  Text only copied exactly that text.
- **Add link without Quote Desk Links.** It shows the connector message, keeps both fallbacks, and the
  mint button is off.
- **Clips.** Copy + video joined 3 parts into exactly 37,651 bytes and saved `cortezia-904-clip.mp4`.
  #905 says "No clip yet".
- **Posted.** The card moves to Posted with a time pill; Back to post restores it.
- **Edit.** Edit and Undo edit both work, and Copy uses the edit.
- **Approval.** The Allow VAL Desk button loads the board. While the board waits for the OK it shows
  no numbers or old notes.
- **Console.** Clean apart from Google Fonts, which is blocked with no network in the preview.

**Untested:**

- The real clipboard, the real downloads prompt and the real connectors inside the claude.ai frame.
  The Browser pane opens files as `data:` URLs, where storage and clipboard are refused, so the mock
  stands in for them.
- `mint_link` itself was never called; it makes real links.

## Publish (coordinator)

1. Deploy the engine with commit 158212c first. The page also runs on the beta 1 engine: it reads lanes
   from `category`, falls back to `board_image` for photos, and the marks are ignored. But the
   image fix is the `img64` route.
2. Declare before publishing, on the VAL Board artifact `c9276fd4-671c-4f82-9d65-7eecf90ff098`:
   ```json
   {"capabilities":{"downloads":{},"mcp":{"servers":[
     {"server":"VAL Desk","tools":["board_get","board_post","board_image"]},
     {"server":"Quote Desk Links","tools":["suggest_market","mint_link"]}]}}}
   ```
3. Publish `page/dist/index.html` as `index.html` (run `python3 page/build.py --check` first).
4. On first open:
   - George presses **Allow VAL Desk** once.
   - claude.ai asks once for Quote Desk Links on the first Add link.
   - The first save asks about downloads.

**Links and Dub:** no key goes in the page. Quote Desk Links already mints through George's PolyLinks
(dub-links) account, with the key in Secret Manager. Add link on this page uses the same connector as
the Quote Desk.

## Known gaps and findings

- **News drafting is failing on the live desk.** Every recent Claude draft call answers HTTP 400:
  `tool_choice: type "tool" and "any" are not supported for this model`. This is the likely reason
  News had 2 posts. (news lane / coordinator)
- **News is slow.** Draft #182 was detected 12.5 h after its tweet (source 10:16Z, detected 22:45Z).
  (news lane)
- **News photos.** They are generic arena shots, and #180-#182 have one slot only. (photos lane)
- **`hasVideo` is hard-coded `False`** in `board_draft`. The page treats lane `clips` as video anyway,
  but the clips lane should set it from the stored draft. (clips lane)
- **Feed budget.** The live 2-day feed was 185 drafts at 272 KB, 179 of them quotes, against a 380 KB
  budget. With the new lanes filling in, older quotes will be left out; the page says how many. A
  per-lane feed (`&lane=`) would keep every tab whole if that bites.
- **Copied mark.** The first copy may make claude.ai ask George to allow `board_post`. If he says no,
  copying still works; only the cross-device Copied mark stays off until the next desk action
  succeeds.

## Questions for George

1. **Copy + images** copies the text and saves both photos in one tap, as on the Quote Desk. Keep it
   that way, with **Text only** next to it?
2. Should copying mark the card Copied on the desk, so his phone and laptop agree? It may ask him once
   to allow it.
