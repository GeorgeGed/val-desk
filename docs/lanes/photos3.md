# Photos lane, round 3 (branch lane/photos3)

George, 18 Dec 2026: "some of the images are wrong... we need to make sure that we are 100% accurate for the
images", "I can't not have photos immediately", "double check the photos or have some alternative options...
perhaps a logo", and "if we don't have a second photo for one of the players... we would need to kind of
utilize those logos". He sent 55 logo cards for the 2027 Kickoff field.

Commits on `lane/photos3` (cut from main `21e21b8`): `f002548`, `561406b`, `09490c8`, `bd230de`, `77e1716`,
then this handoff. Suite: 826 passed, 4 skipped (the extra skip is the api.ts parity test, which looks for
`val-board` beside the worktree; run against `~/val-board` it passes). Mac helper: 31 passed.

## What changed

### 1. Right person, right team (wrong photos)

- `news/photos.py`: a person photo now needs Riot's caption to name that person: a quoted handle,
  "<handle> of <team>", or a league's team-first style ("Furia artzin"). The team has to be right for the day
  of the shoot, using the roster's joined date. A tag, or the handle appearing somewhere else in the caption,
  no longer counts. That rules out draft 473's YNG Sharks frames and the common-word handles (nobody, Life).
- Subjects that are not on the roster (Corp GC, @KryonEsportsGG, geng_gold, event names) now resolve to nothing.
  Before, they fell through to a text search.
- Caption parse fixes found while re-checking the audit:
  - "NS RedForce" is one team.
  - "is interviewed" is a verb, not a name.
  - "Neon at LEVIATÁN" means Neon of LEVIATÁN ("at" counts only for a known roster team).
  - An old team in the league of the player's current team fits (S1Mon at EDG).
- `caption_text()`: the caption as a reader sees it, without markup, the photographer or HTML entities. Capped
  at 300 characters.

### 2. Never "Photo on its way" (contract 2)

- **Stand-ins when the card is stored.** If a slot's Riot photo is still downloading, the slot shows a
  stand-in at once. The order is: the subject's team logo card, then another team's logo on the card, then an
  event frame already in the bucket. It never repeats what the other image shows. The photo replaces the
  stand-in when it lands, unless George set the slot (`photoSetBy: "george"`).
  - Stand-ins are planned outside the draft transaction (`photojobs.stand_ins` / `put_stand_ins`), in tick
    `_photos_for`, `photojobs.assign` and results `attach_photos`.
  - `sweep_stand_ins` runs each tick and covers every other lane, plus drafts from before round 3.
- **The photo bank** (`desk/bank.py`) holds ready 5:7 crops of the people and teams the desk writes about.
  - Order: subjects drafted in the last 14 days first, then the 2027 Kickoff field (active players, then teams).
  - It uses the picker's own search and identity rules, keeps 4 photos per subject (one per shoot, none the
    desk already used), and re-plans each subject after 7 days.
  - Planning runs only on full-sweep ticks: 3 subjects, at most 25 s each, up to 8 Flickr searches per subject.
  - The Mac downloads bank photos at most 3 per listing, after every card's jobs.
  - A card's pick prefers a banked photo of the same subject, crop and tier. `ready_slot` takes its bytes
    straight from the bank, so the card is complete when it is stored.
- **The Mac gets every job at once.** The 6-minute `MAC_GRACE` and the 2-failure wait are gone.
- **Mac helper (`mac/photo_helper.py`): a Flickr refusal cools one photo, not the whole Mac.**
  - A photo's getSizes walk stops after 3 refused sizes. That photo then waits 10 minutes (`state.json`
    "cool", kept across runs) and the run moves on to the next photo.
  - The CDN-wide 5-minute cooldown now needs 6 different photos refused in a row (it was 5 refusals of any kind).
  - Liquipedia keeps its own streak of 5.
  - Job and upload shapes are unchanged.
- The board's missing-image reason now reads "No photo in this slot yet." `imgMsg` never says "on its way".

### 3. Logos (contract 4)

- 50 of the 55 cards map to `roster_teams.json` rows. They ship as 1000x1400 JPEGs (360x504 thumbs) in
  `engine/assets/logos/`, built by `tools/import_logos.py` from George's PNGs (the PNGs are not committed).
- 5 cards have no roster row and get no logo: LEONES, A Team, Victory No Limits Gaming, Kryon Esports and
  MeatZn. No codes were invented.
- Where logos are used:
  - Team stories show the logo instead of an arena frame.
  - A logo fills image 2 when a player has only one photo.
  - `event_fallback` tries a logo first.
  - Results and stats cards: a side with no Riot photo of its player shows its team's logo before any arena.
  - A clip's image 2: a real photo first, then a logo, then the arena.
  - On a logo slot the card's text sits at 68% height, below the logo (checked by eye on composed cards).
- On a re-pick, a Riot photo of the subject still beats a logo, and a logo only fills an empty slot.
- Serving: `/board/lib/logo/<CODE>` or `/board/lib/logo/team/<name>` returns the thumb by default and the full
  1000x1400 card with `?s=full`. Unknown teams get "No logo card for that team."

### 4. Photo options (contract 3), built on the library picker

- `GET /board/photos/<id>` returns `{id, slots: {"1","2": {kind, caption, credit, check, subject, key}},
  options, subjects}`.
  - Options are grouped by subject: each person on the card, then each team, then event frames.
  - Person options come from the bank, the card's candidates and the player library.
  - Each team group starts with its logo card.
  - Each group holds at most 8, never-used first, then newest shoot.
  - A person's roster team is added as a team group.
  - A person with no rows gets at most one library search per request.
  - Flickr options with no thumbnail yet join that person's library list, so the helper's "lib" jobs fetch them.
    Since 18 Dec 2026 `/board/opt64` makes the thumb itself on the first ask, and the tick's lib jobs fetch the
    `_b` (never the `_k`) through the relay (`desk/previews.py`); the Mac gets lib jobs only while the engine is
    not fetching.
- `GET /board/opt64/<key>[?s=thumb]` returns exactly the `/board/img64` shape. Keys are `logo:`, `event:` and
  `flickr:` (from the bank or the library).
- `POST /board/draft/<id>` `{action: "setphoto", slot, key}`:
  - Takes a `logo:`, `event:`, `flickr:` or `lp:` key.
  - The bytes are ready at once for a banked photo or a logo. Otherwise the slot shows a stand-in until the
    download lands.
  - It records the use in the rotation, bumps `imgV`, recomposes the card and sets `photoSetBy: "george"`.
- `{action: "swapphotos"}` swaps the two slots.
  - Cards, slot subjects and the candidate lists move with their photo.
  - Both slots take new versions, so a download already under way for the old slot is refused (409).
- Uploads and library picks are marked `photoSetBy: "george"` too. Nothing automatic replaces them
  (`photopick.upgrades`, `tick._pick_again`).

### 5. Face match behind `faceMatch` (contract 5 setting)

- `desk/facematch.py` uses OpenCV SFace with the cosine threshold 0.363, OpenCV's published value.
  - A person's reference face is the agreeing group of at least 2 banked solo portraits.
  - A banked portrait that disagrees with the reference is marked rejected.
  - A card photo of that person that does not match is turned down like a helper rejection. The slot moves to
    the next candidate, and the upload gets 409 "the face does not match".
  - A match sets `check: "face"`.
- It is off by default (`faceMatch: False`). It stays inert until
  `engine/assets/models/face_recognition_sface_2021dec.onnx` exists. The model was **not** downloaded.
- Tested with a stand-in embedder (`facematch.use_embedder`).

### Contract 1

Every slot carries `kind, caption, credit, check, subject` (`desk/photoinfo.py`). `board_draft` and the feed rows
carry `photoInfo`.

## Proof from real runs

- **Re-pick of the audit's Riot photos.** I replayed 160 Riot photo slots on 94 production drafts through the
  new rules. Each draft used its own `createdAt` as "now", from a cassette of 74 real Flickr API answers. Main's
  rules were run on the same cassette as the baseline.
  - Result: 123 keep and 37 change.
  - 15 of the 37 were already refused by main's rules: team or group photos, unrostered names, KROSTALY.
  - The other 22 slots, on 15 drafts, change because of round 3:

  | Drafts | Subject | Why it changes |
  |---|---|---|
  | 304 (both), 319/2, 364/2, 365/2, 373/2, 378/2, 407 (both), 444 (both), 462 (both) | sh1n, Cloud, kamo, Favian, Spear and echo, Derke, marteen | The subject is only tagged in a fixture frame (13 slots). By eye: 444 is a Vitality group celebration, 462 is an unnamed M8 player, 364 is an unnamed TL player. |
  | 473 (both) | Sharks | YNG Sharks frames show fra and prozin; one is fra in a mask (wrong person). |
  | 372 (both) | Sacy | "costreamer Sacy" names no team. The new picks are "Sacy of MIBR" and '"Sacy" of Sentinels'. |
  | 476/2 | Laz | "costreamer Laz" names no team, and two Laz are on the roster. The new pick is "Koji 'Laz' Ushida of ZETA" (by eye, likely the same man). |
  | 324 (both) | Tacolilla | His team, Bestia, is not on the roster. The new pick is a 2023 Leviatán photo with his full name. |
  | 295/2, 358/2 | Zellsis | Shot before his roster join date (7 Nov 2026). Known false refusal: the roster has no stints, so a rejoin loses his older photos. |

- **Flickr's CDN 429 is per photo.** The large renditions of one photo answer 429 for 5 minutes to 4.6 hours
  (origin on a CloudFront miss), while other photos, and that photo's `_b`/`_c` sizes, still download. This is
  why the helper now cools one photo, not the Mac.
- Eye checks: `/private/tmp/claude-501/-Users-georgegeddes/b5c35249-eb18-4865-ac1d-80b1171b1756/scratchpad/p3/view2/spot3.jpg` (re-picks) and `/private/tmp/claude-501/-Users-georgegeddes/b5c35249-eb18-4865-ac1d-80b1171b1756/scratchpad/p3/view2/cards_on_logo.jpg` (text on logo cards).
  Draft 428's Life photos look right. Draft 390's "nobody" is inconclusive.
- The replay, its cassette and the metric script are in the session scratchpad `/private/tmp/claude-501/-Users-georgegeddes/b5c35249-eb18-4865-ac1d-80b1171b1756/scratchpad/p3/`
  (`repick.py`, `cassette.json`, `repick_out.json`, `repick_main.json`, `round3_changes.json`,
  `after/after_metric.py`). It may be cleared; nothing in the repo depends on it.

## Numbers before and after

| | Before (production drafts, audit) | After (round 3 rules on the same drafts) |
|---|---|---|
| Slots with something to show when the card is stored | 131 of 296 (44%) | 296 of 296: 131 own bytes, 165 stand-ins (86 logo cards, 79 event frames) |
| Cards showing two images when stored | 50 of 148 | 148 of 148 |
| Wait for the Mac to deliver a Riot photo | median 6.3 min, p75 56, p90 206, max 699.6 | not measured live (needs the deploy) |

- The after figure runs the lane's own `stand_ins` over the audit drafts. It uses the 22 event frames in
  production `cache/stock` (read only) and starts with an empty bank, so it is the floor.
  Script: `after/after_metric.py` in the scratchpad folder above.
- Delivery: since 13 Dec the CDN-wide cooldown fired 66 times. That stopped all downloads for about 330 minutes
  and held 684 job-runs. Yet 210 of the 239 photos delivered never failed a download themselves, so any time
  they spent held came from other photos' refusals. Per-photo cooling removes that wait. Sleep and wake on the
  Mac, the other cause of the long tail, is unchanged; the stand-ins cover it.
- Spend: Flickr API 81 of 150 calls, Flickr CDN about 9 of 60 downloads, Liquipedia 0 of 30, Anthropic $0 of
  $3, twitterapi.io $0 of $1. No 429 from the relay.

## Shared files touched (line numbers on `lane/photos3`)

- `desk/tick.py`:
  - imports (line 50: `put_stand_ins`, `stand_ins`);
  - `_photos_for` around lines 1376 and 1388 (plan and apply stand-ins);
  - `_pick_again` around line 1477 (skip `photoSetBy == "george"`).
- `desk/results.py`:
  - import (49);
  - new `team_logo` (320-331);
  - `two_photos` (334-343: logo before the arena);
  - `attach_photos` (355, 367: stand-ins).
- `desk/board.py`:
  - import (19);
  - `_get` routes `photos` / `opt64` (131-140);
  - `act` setphoto / swapphotos (356-364);
  - `upload_photo` photoSetBy (462-463);
  - `image` reason (622) and the logo route (640-650).
- `desk/drafts.py`: imports (30, 38), `img_msg` (157-159), `replace_slot` (169-170), `board_draft` photoInfo (236).
- `desk/clips.py`: `_second_photo` (1556-1558).
- `desk/graphics.py`: `compose_slot` logo text height (511-512).
- `desk/settings.py`: `faceMatch` (85-89).
- `desk/library.py`: `set_by="george"` on its picks (202-258).
- `news/types.py`: one `PhotoChoice` field (124).
- Tests outside the lane's own:
  - `tests/news/test_photos.py` and `tests/news/test_photo_rules.py` (intake owns `tests/news`; identity-rule
    expectations only);
  - `tests/e2e/test_tick_e2e.py` (stand-ins, photoInfo);
  - `tests/core/test_clips.py`, `test_two_photos.py`, `test_http.py`, `test_photofetch.py`, `test_photos.py`.

## Merge and deploy notes (for the coordinator)

1. Merge the engine first. The Mac helper change is backward compatible both ways, so it can go after.
2. Then restart the helper on George's Mac from the merged `mac/`.
3. After the deploy:
   - The first full tick builds `cache/bankqueue` (recent subjects plus the Kickoff field, about 400-600
     subjects). It plans 3 subjects every 10 minutes, so the whole queue takes a day to a day and a half.
   - Flickr API load: up to 24 calls every 10 minutes while the queue fills, then at most about 30 an hour.
   - The first fill is up to about 2,400 Mac downloads, at no more than 180 an hour, so about 13 hours. To go
     gentler, lower `bank.JOBS_PER_LIST` (downloads per listing) or `QUEUE_MAX`.
4. Logo cards are written to the bucket the first time each one is used (`cache/logos`). No setup is needed.
5. New Firestore collections `bank` (one doc per subject) and `faces` (reference embeddings, only when face match
   is on), and new docs `cache/bankqueue` and `cache/logos`.

## Notes for page3 (contract gaps)

- Uploads carry `check: "caption"` and video frames carry `check: "event"`. Contract 1 has no value of its own
  for either.
- `setphoto` / `swapphotos` return `{ok, draft}`, a superset of `{draft}`.
- `lp:` options have no thumbnail until the photo is in a slot. `/board/opt64/lp:...` answers `{missing}`
  saying so.

## For George to decide

1. **The SFace face-recognition model** (`face_recognition_sface_2021dec.onnx`, from OpenCV's model zoo). With
   it, and `faceMatch` switched on, every person photo is checked against that person's own banked portraits.
   It was not downloaded.
2. **The 5 teams without a roster row** (LEONES, A Team, Victory No Limits Gaming, Kryon Esports, MeatZn).
   They get no logo until someone adds a roster row with its code.
3. **Roster stints.** The roster keeps only the current join date. So Zellsis's photos from his earlier spell
   are refused for now. Adding past stints to the roster would bring them back.
4. **The `_b` fallback (not built).** When a photo's large sizes are throttled, its 1024px `_b` size still
   downloads. A 1000x1400 crop from it is upscaled about 2x for a landscape shot, so it looks soft. The choice is
   whether a soft photo beats a logo or event stand-in for a few hours.
