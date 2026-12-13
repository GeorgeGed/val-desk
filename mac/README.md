# VAL desk photo helper (George's Mac)

Flickr's image CDN refuses Google Cloud, so the desk engine on Cloud Run only stores Flickr photo URLs. This helper runs on George's Mac every minute through launchd. Each run:

1. asks the engine which photo slots still have no bytes (`GET /photos/jobs`)
2. downloads each photo from Flickr
3. crops it to 5:7 with the Quote Desk's face rails (`~/valorant-quote-bot-n8n/worker/cardcrop.py`)
4. uploads a 1000×1400 JPEG and a 360×504 JPEG to the engine, or tells the engine why it refused the photo

While the Mac is off, drafts still arrive. Their photos fill in a minute or two after it wakes.

## Install and uninstall

The deployer installs it once the engine is live:

    echo '{"engine_url": "https://val-desk-....run.app"}' > ~/val-desk/mac/config.json
    ~/val-desk/mac/install.sh

`install.sh` first runs `photo_helper.py --check`, which tests the face rails, the ingest token and the engine. If any check fails, it stops there. Otherwise it copies the plist to `~/Library/LaunchAgents/` and starts the agent with `launchctl bootstrap gui/$(id -u)`. The first pass runs straight away. To reinstall after editing the plist, run `install.sh` again.

To stop it, run `~/val-desk/mac/uninstall.sh`. The logs and the photo cache stay.

## Logs

- **`logs/helper.log`**: one line per photo (`ok`, `REJECT`, `retry`, `skip` or `stale`), plus a `run` line whenever there was work, plus errors.
  - An error that repeats is logged at most twice an hour.
  - The file rotates at 1 MB and keeps 3 old copies.
  - It never contains a token or a key.
- **`logs/status.json`**: the last run's counts and error, rewritten every run. Its `at` time shows the helper is alive.
- **`logs/launchd.out.log` and `logs/launchd.err.log`**: what launchd catches. They are normally empty; a crash traceback would land here.

## Running it by hand

    PY=~/valorant-quote-bot-n8n/.venv/bin/python
    $PY ~/val-desk/mac/photo_helper.py --check                     # ready? uploads nothing
    $PY ~/val-desk/mac/photo_helper.py                             # one pass now
    $PY ~/val-desk/mac/photo_helper.py --crop photo.jpg out/       # one local photo through the rails
    $PY ~/val-desk/mac/photo_helper.py --crop team.jpg out/ --group
    $PY -m pytest -q -p no:cacheprovider ~/val-desk/mac/test_photo_helper.py

Always use the quote bot's Python, because it has OpenCV and the YuNet face model. Any other Python stops with "refusing to crop blind" and leaves every job queued; nothing is rejected.

## Secrets

- The ingest token comes from `INGEST_TOKEN` if that is set. Otherwise the helper runs `gcloud secrets versions access latest --secret=val-desk-ingest-token --project valbot-desk`.
- The Flickr key works the same way (`FLICKR_KEY`, secret `flickr-api-key`). It is read only when a size walk needs it.
- Neither value is ever printed, logged or written to disk.

## What the engine must send

`GET /photos/jobs`, with `Authorization: Bearer <ingest token>`, answers `{"jobs": [...]}`. A bare list also works. Each job has these fields:

| Field | Needed | Meaning |
|---|---|---|
| `id` | yes | The draft id. `draft` and `draftId` are also accepted. |
| `slot` | yes | `1` or `2`. Slot 1 jobs go first. |
| `url` | yes | The Flickr photo URL: `url_k`, or the largest size there is. |
| `imgV` | yes | Sent back as `v` on every upload and rejection. |
| `subject` | no | Who the photo is for; used only in the log. |
| `group` | no | `true` for a team photo: the one-face rule is skipped. |
| `stage`, or `src: "stock"` | no | A stage photo: plain centre crop, no face rails. |
| `flickr_id` | no | Otherwise it is read from the URL. |

`thumb` is ignored, because the helper makes its own thumb from the crop. A job missing a required field is counted as malformed and skipped, never rejected.

The helper answers each job with one of two calls:

- **Upload**: `POST /photos/upload/<id>/<slot>?kind=thumb&v=<imgV>`, then the same with `kind=full`. The body is the JPEG bytes, with `Content-Type: image/jpeg`. The thumb goes first, so the slot is complete when the full arrives.
- **Reject**: `POST /photos/reject/<id>/<slot>?v=<imgV>`, with the JSON body `{"reason", "v", "url"}`. The engine should then move the slot to its next candidate and bump `imgV`. It should ignore a rejection whose `v` is no longer the slot's `imgV`.

How the helper reads the engine's answers:

| Answer | Meaning |
|---|---|
| 2xx | Done. |
| 404, 409 or 410 | The slot has moved on; the job is dropped quietly. |
| 401 or 403 | Wrong token; the run stops. |
| Anything else | Tried again next minute. |

After a rejection, the helper asks for jobs again in the same run (up to 3 rounds), so the slot's next candidate lands without waiting a minute.

## How it crops

It follows `card()` from cardcrop.py, the same rails the Quote Desk uses for hand-made cards.

- **A player photo** must have one face in focus.
  - A second face in focus is rejected: "more than one face in focus, cannot tell which is the subject".
  - So is a frame where the only sharp "face" is hardware: "no face in focus, the crop would land on hardware".
  - The crop sits on the face, with the eyes 36% of the way down.
  - A frame where no face is detected at all keeps cardcrop's edge-energy crop. The rails do that on purpose; George judges it on the board.
- **A team photo** (`group`) skips the one-face rule and centres on the biggest face nearest the middle.
- **A stage photo** (`stage`) is the plain middle of the frame.
- **A photo too small for a card** is rejected when it would need more than 2.5× enlargement to fill 1000×1400. Flickr's 800 px size or its "photo unavailable" placeholder fails this test.

The full image is 1000×1400 and the thumb 360×504, both JPEG at quality 90, with the source's colour profile kept.

## How it treats Flickr

- **Pacing.** It waits 1 second between any two Flickr requests.
- **Throttled URLs.** The CDN throttles per URL. So when a photo URL answers 429 (or 403, 404 or 410), the helper calls `flickr.photos.getSizes` and takes the first size that loads, in this order: 3K, 4K, 1600, 2048, 5K, Original. It never retries one URL in a loop.
- **No key.** Without a Flickr key the job waits for the next run. The exception is a 404 or 410, which is rejected.
- **Gone photos.** If getSizes says the photo no longer exists, it is rejected.
- **Cool-down.** After 5 refusals in a row, the helper stops downloading for 5 minutes. The cool-down is kept in `state.json`.
- **Cache.** Downloads are cached in `cache/src` (up to 600 MB, oldest deleted first). A stage photo, a photo reused by another draft, or a photo whose upload failed costs Flickr nothing the second time.
- **Hosts.** It only downloads over https from `*.staticflickr.com` and `*.flickr.com`. Other hosts are skipped and logged.

## Limits

- At most 20 jobs per run.
- No new job starts after 4 minutes.
- A lock directory (`run.lock`, made with mkdir) keeps two runs from overlapping. A lock left by a dead run, or one older than 30 minutes, is cleared.

## config.json

The deployer writes `config.json`; it is git-ignored. Only `engine_url` is needed. `ENGINE_URL` in the environment overrides it for one run.

Optional keys:

| Key | Default |
|---|---|
| `max_jobs` | 20 |
| `allowed_hosts` | `["staticflickr.com", "flickr.com"]` |
| `quote_bot_worker` | `~/valorant-quote-bot-n8n/worker` |
| `project` | `valbot-desk` |

## Files

| File | What it is |
|---|---|
| `photo_helper.py` | The helper. |
| `com.georgegeddes.valdesk.photos.plist` | The launchd agent: every 60 s, at load too. It uses the quote bot's Python, puts `/opt/homebrew/bin` and `~/.local/bin` on PATH for gcloud, and writes its output to `logs/`. |
| `install.sh`, `uninstall.sh` | Start and stop the agent. |
| `test_photo_helper.py`, `test_fixtures/` | The tests. They use a fake engine and a fake Flickr, with the real face rails. The two fixtures are Riot frames from the quote bot's Flickr cache, shrunk to 1600 px. |
| `config.example.json` | The shape of `config.json`. |
