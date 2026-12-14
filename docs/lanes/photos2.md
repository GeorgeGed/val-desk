RELAY_URL: https://val-desk-relay.georgegeddes123.workers.dev

    GET https://val-desk-relay.georgegeddes123.workers.dev/fetch?url=<urlencoded https URL>
    header x-relay-key: <secret relay-key in Secret Manager, project valbot-desk>

Live since 14 Dec 2026 01:44 UTC (Worker `val-desk-relay`, George's Cloudflare account). Hosts: `*.staticflickr.com`,
`www.reddit.com`, `old.reddit.com`, `liquipedia.net`. Engine client: `engine/news/relay.py` (`relay_on()`, `relay_get()`).
First probes through it (14 Dec, 01:45 UTC): live.staticflickr.com 200 (1.2 MB photo, 4.3 s cold, 0.24-0.28 s
cached); liquipedia.net/valorant/api.php 200; www.reddit.com/r/<sub>/new.json 403 (Reddit's "blocked by network
security" page, so Reddit refuses Cloudflare's addresses too); old.reddit.com/r/<sub>/new/.rss 200 but text/html.

# Photos lane, round 2 (branch lane/photos2)

George, 14 Dec: "make sure we're always posting with 2 images." Drafts 181 and 182 (Xipto Esports) shipped
"No image 2 for this draft", and every card photo still waited for the Mac helper.

## What changed

**Two images on every card.**
- `news/photos.py`: 18 event frames (`EVENT_PHOTOS`, key `event-<flickr id>`), each checked as a 5:7 centre
  crop: Champions Shanghai (playoffs and groups), the VCT Pacific arena (Stage 2 Finals), the VCT EMEA arena
  in Berlin, Masters London and Masters Santiago. Wide arena and crowd shots, nobody identifiable. Americas has
  no usable recent frames on Riot's accounts (Game Changers, props, or 2023), so Americas cards use the global
  events. `event_rows(region, item_key)` lists them with the subject's league first, then recent VCT events
  newest first, then the other leagues. Each story starts on its own frame, so two Xipto cards differ.
  `fallback_region()` takes the league from the team (roster region, else the team's flag), never from a
  player's nationality. `region_in_text()` takes it from the story's words when exactly one league is named
  ("Xipto Esports back in VCT Pacific").
- The fallback chain per slot, as briefed: the subject's own photos, then teammates and the team, then coach and
  org staff (new `roster_people()` step in `pick_photos`), then the event or league, from a different shoot
  than the other image, then recent VCT events.
- `desk/photojobs.py`: `event_fallback(desk, doc, slot)` picks an event frame for a slot nothing else fills.
  It never picks a frame the card already shows, has shown or had refused, and prefers another shoot than the
  other image. It is used when every candidate is refused (`reject`), when New photo finds nothing
  (`tick.do_newphoto`), when a pick leaves a slot empty (`tick._photos_for`), for a clip's image 2 with no one to
  look for (`clips._second_photo`), and for results image 2 (`results.other_stage`, now the teams' league).
- `fill_gaps()` sweeps the board on every full-sweep tick (every 10 minutes): any news, results, stats-chart or
  clip draft from the last 3 days with an empty slot gets an event frame. It leaves alone posted, duplicate and
  skipped drafts, slots waiting on a queued New photo, a clip's image 1 (the video frame), stats performer
  cards (the player's own photo or the draft stays held, George 30 Sep) and quote cards. A card that still
  has one image gets one row in health (source `photos`, "Draft N has no image 2: why").
- `photopick.upgrades()`: an arena or event frame now fills an empty slot. This is why 181/182 kept an empty
  image 2 through the re-pick. A Riot photo of the subject still replaces an arena or event frame on a
  re-pick, and an event frame never replaces a Riot photo.

**Photos 24/7 without the Mac.**
- Relay Worker `relay/` (top of this file), deployed on George's Cloudflare account. It needs the secret
  header (compared by SHA-256 digest), takes GET only, serves only the ROUND2 host allowlist (https, no port,
  no userinfo; redirects followed only to allowlisted hosts, at most 3), caps bodies at 15 MB by header and by
  stream, sets the User-Agent per host, never forwards the key or cookies, and logs nothing (observability
  and logpush off). The secret is in Secret Manager as `relay-key` (valbot-desk). The runtime service
  account has secretAccessor on it.
- `engine/news/relay.py`: the contract-4 client (`relay_on()`, `relay_get()`, plus `allowed()` and
  `relay_error()`).
- `engine/desk/photofetch.py`: a new tick step after clips. It runs the photo jobs the Mac used to do (draft
  slots newest first and slot 1 first, then picker tiles, then stock frames) and downloads them through the
  relay. A refused size (403/429/404/410) walks `flickr.photos.getSizes` (3K, 4K, 1600, 2048, 5K, Original).
  Flickr requests are 1 s apart. The step crops with `desk/facecrop.py`, the Quote Desk's YuNet face rails
  ported 1:1 (model in `engine/assets/models`), and uploads in-process. A two-shot, a frame with no face in
  focus or a photo too small is refused, and the slot moves to its next candidate in the same tick. A passing
  failure backs off 2, 6, 20, then 60 minutes. The step spends at most 60 s per tick and starts no job with
  less than 37 s of the tick left. If the relay refuses the key, the step stops, logs one health row and hands everything to
  the Mac.
- The Mac helper is now the fallback only. `GET /photos/jobs` gives it a job only when the engine failed that
  job twice or the slot has waited 6 minutes (`at` is stamped on every waiting slot). It gets everything again
  when the engine has not fetched for 10 minutes or the relay is off.
- Liquipedia lookups (`news/lpphotos.py`) go through the relay when it is on. The 2.1 s pacing now holds for
  every Liquipedia request in the process (`pace_shared`), and photo downloads share it. A 429/403 from
  Liquipedia, via the relay or not, starts the 30-minute pause. The relay's own refusals never do.

## How it was proved

- **Contact sheet** of every current news, results and clip card (55 cards, To post and Held), both images,
  read from the live board through board_get (`/board/img64`, read only): `docs/lanes/photos2-contact.jpg`. 53 cards already had two images, and no card shows the same photo twice
  (average-hash check). Only 181 and 182 lacked image 2. In memory (MemoryStore, the real relay and the real
  face rails), the new code gives them the VCT Pacific arena as image 2, another shoot than their Masters
  London image 1 (matched to `stage-55347806792`, hash distance 2/256). The two drafts get different frames
  (`event-55527493221`, `event-55527493211`). The team went in without a flag, the worst case, and the
  league came from the title. No /board/repick was called on the live desk.
- **Relay downloads:** all 22 stock frames (London arena plus the 18 event frames) came from
  live.staticflickr.com through the relay. Cold: 0.3 to 6.7 s each, median 3.3 s, including the 1 s spacing.
  One `_k` was refused and the getSizes walk served the 1600 size (1 Flickr API call). Cached at Cloudflare:
  0.24 to 0.35 s. Bytes are identical to a direct download. The engine's own tick step on the in-memory desk
  ran 26 jobs (181/182 both slots plus every stock frame): 26 ok, 0 refused, in 26.4 s.
- **Live refusals** (14 Dec): no key 401, wrong key 401, POST 405, example.com 403, http:// 403, other paths
  404. A Flickr URL with a wrong secret passes Flickr's own 410 through. Liquipedia api.php through the relay:
  200.
- **Face rails parity:** solo, duo and stage fixtures match the Mac helper's crops within 0.6 to 2.0/255 mean
  difference. The duo is refused as a two-shot in solo mode, as on the Mac.
- **Tests:** engine 527 passed, 2 skipped (was 457/2). New: `tests/core/test_photofetch.py` (40),
  `tests/core/test_two_photos.py` (24), `tests/news/test_lp_relay.py` (6). Relay Worker: 13/13 (`cd relay &&
  npm test`).
- **Spend:** Flickr API 21 of 100 calls, no 429. Liquipedia 1 of 30. Anthropic, twitterapi.io, Firecrawl,
  Apify: none.

## Deploy notes (for the coordinator)

- scripts/deploy.sh: add the plain env var `RELAY_URL=https://val-desk-relay.georgegeddes123.workers.dev`
  to `--set-env-vars`, and the secret `RELAY_KEY=relay-key:latest` to `SECRETS`. Without both, the engine
  behaves as before (the Mac downloads everything) and the gap sweep still fills empty slots.
- New pip deps in `engine/requirements.txt`: `numpy==2.5.5` and `opencv-python-headless==4.14.0.94`. Both
  have manylinux x86_64 wheels from before 2026-11-29. The image grows by about 200 MB. Memory stays at
  1Gi: a 2048 px photo and YuNet at 960 px need well under 100 MB.
- The model `engine/assets/models/face_detection_yunet_2023mar.onnx` (227 KB) is committed. The Dockerfile's
  `COPY assets/ assets/` takes it.
- First full tick after deploy: the sweep fills 181 and 182 (and any other gap), then the step caches the 22
  stock frames over one or two ticks (about 30 to 60 s of downloads). No re-pick is needed for the photos.
- Health shows a `photofetch` lane note every tick ("Engine photos through the relay: N ok ..."). The
  `mac_helper` note now says how many jobs went to the Mac and how many were left to the engine.
- Not changed, to avoid conflicts with the page lane: the board still says "Photo on its way from the Mac
  helper" while a photo downloads. Worth renaming to "Photo on its way." (drafts.PHOTO_WAIT, board.py,
  library.py).
- Reddit refuses Cloudflare's addresses too (www.reddit.com JSON answers 403 through the relay). The relay
  itself works, but the sources lane needs another route for Reddit.

## Not verified

- The Linux image: Docker was not running here, so `import cv2` inside the Cloud Run image is untested (the
  wheels exist for it). If cv2 fails to import, the step says "Face rails unavailable" and the Mac crops as
  before. Nothing breaks.
- Cloud Run calling the relay: only proved from this Mac. The Worker does not check the caller's address.
- How the Mac helper behaves with the new filtered queue on George's Mac (tested only through
  `photojobs.jobs()` in memory).

## Questions for George

1. When nothing of a story's own subject exists (Xipto), the card now uses arena and crowd frames from the
   team's league (contact sheet, cards 181 and 182). OK, or would you rather hold those cards?
2. Once the engine has fetched every photo for a day, should the Mac helper be uninstalled, or kept as the
   backup it is now?

