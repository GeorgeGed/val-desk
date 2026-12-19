# VAL Desk engine

George's VALORANT news desk, running 24/7 on Cloud Run (`val-desk`, project `valbot-desk`, `europe-west2`).
Every 2 minutes it reads X and the news sites, has Claude judge and write the news, picks Flickr photos and
puts drafts on the board. The board is a private Claude Artifact. It reaches the engine only through the
claude.ai connector **VAL Desk**, an MCP server inside this service. Nothing here posts anywhere.

```
app.py        MCP server + HTTP routes (Starlette, mcp 2.3.0)
desk/         the core: store, images, settings, board API, feed, tick, quote ingest, photo jobs
news/         the n8n desk's rules, ported (collect, prefilter, triage, write, dedupe keys, photos)
data/         bundled roster, sources (23 "fast" accounts), seed photo uses, public settings
tests/core/   pytest for the core (memory store, fake news functions)
```

## MCP tools (connector "VAL Desk", at `/mcp/<PATH_TOKEN>`)

The board's HTTP API (docs/BOARD-CONTRACT.md) carried over three tools. Answers are compact JSON text.
An error is `{"error": "sentence"}` in a normal result, never an MCP tool error.

| Tool | Hint | Example |
|---|---|---|
| `board_get {path, query}` | read-only | `{path: "/board/feed", query: {days: "3"}}` |
| `board_post {path, body}` | write | `{path: "/board/draft/12", body: {action: "skip"}}` |
| `board_image {path, query}` | read-only | `{path: "/board/img/12/1", query: {s: "thumb"}}` → image content, or `{missing: true, reason}` |

Paths: `feed`, `dayplan`, `library`, `lib/player`, `results`, `tier2`, `perf`, `sources`, `health`, `settings`,
`draft/<id>` (GET); `draft/<id>` actions, `draft/<id>/photo|newphoto|pick/<slot>`, `compose`, `trimall`,
`lib/player/<name>/add`, `playbook`, `sources`, `settings`, `login` (POST). Beta: posting, results, tier 2,
trimmed quotes, team logos and event plates are off and say so.

## HTTP routes

| Route | Auth | What |
|---|---|---|
| `GET /health` | none | `ok` (`/healthz` is kept by Cloud Run's front end on *.run.app) |
| `POST /tick` | header `X-Desk-Key: <INGEST_TOKEN>` | one tick, synchronous; answers the summary (`{busy: true}` if another tick holds the lock) |
| `POST /ingest/quotes` | `Authorization: Bearer <INGEST_TOKEN>` | `{day, cards: [...]}`, at most 25 cards → `{created, updated, unchanged, kept, failed, drafts, problems}` |
| `GET /photos/jobs` | Bearer | slots with a photo URL and no bytes → `{jobs: [...]}` |
| `POST /photos/upload/<id>/<slot>?kind=full\|thumb&v=<v>` | Bearer | raw JPEG/PNG body, at most 12 MB |
| `POST /photos/reject/<id>/<slot>?v=<v>` | Bearer | `{reason}`; the slot moves to its next candidate |

A wrong key is 401; an unset `INGEST_TOKEN` is 503. Keys are compared in constant time and never logged.

**Photo jobs** (read by `~/val-desk/mac/photo_helper.py`). Each job has `id`, `slot`, `v`, `url` (Flickr
`url_k`), `thumb`, `flickrId`, `subject`, `src`, `card_type` (`""`, `group` or `stage`), `group`, `stage`,
`want`, and the exact `upload` and `reject` paths. Kinds:
- `draft`: `id` is the draft id, `slot` is 1 or 2. An upload or reject whose `v` is not the slot's current
  version answers 409, so the helper drops it.
- `lib`: `id` is `lib-<player slug>`, `slot` is the Flickr id, a player-tile thumbnail for the photo picker.
- `stock`: `id` is `stock`, `slot` is the stage photo key; cached once, then reused by every draft.

**Quotes lane.** `~/valorant-quote-bot-n8n/board/push_board.py` sends the Quote Desk's cards in batches of 20.
It finds this service itself through gcloud, or set `VAL_DESK_URL`. Cards are idempotent by id. A changed
card updates its draft in place (`rev+1`), unless George edited, moved or scheduled it.

## Env and secrets

| Variable | Secret Manager | Without it |
|---|---|---|
| `PATH_TOKEN` | `val-desk-mcp-path` | the service refuses to start (needs 24+ characters) |
| `INGEST_TOKEN` | `val-desk-ingest-token` | tick, ingest and photo routes answer 503 |
| `ANTHROPIC_API_KEY` | `anthropic-api-key` | triage, drafting, compose, redraw and alts are off |
| `X_BEARER_TOKEN` | `x-api-bearer-token` | X through the official X API is off (intake, clips, day plan; Settings `xProvider`) |
| `TWITTERAPI_KEY` | `twitterapi-io-key` | X through twitterapi.io is off (closed for good on 19 Dec 2026) |
| `FLICKR_KEY` | `flickr-api-key` | photo picking and player search are off |

Plain env: `BUCKET=valbot-desk-board` (images; empty means memory, for local runs only) and
`GOOGLE_CLOUD_PROJECT=valbot-desk` (Firestore `(default)`). The runtime service account needs Firestore
read/write and object read/write on the bucket. A missing key shows as an "Off: ..." lane on the health page.

## Deploy

`scripts/deploy.sh` (add `--with-scheduler` the first time). It runs, from `engine/`:

```
gcloud run deploy val-desk --source . --region europe-west2 --project valbot-desk \
  --service-account val-desk-run@valbot-desk.iam.gserviceaccount.com --allow-unauthenticated \
  --set-secrets=PATH_TOKEN=val-desk-mcp-path:latest,INGEST_TOKEN=val-desk-ingest-token:latest,ANTHROPIC_API_KEY=anthropic-api-key:latest,TWITTERAPI_KEY=twitterapi-io-key:latest,FLICKR_KEY=flickr-api-key:latest \
  --set-env-vars=BUCKET=valbot-desk-board,GOOGLE_CLOUD_PROJECT=valbot-desk \
  --memory=1Gi --cpu=1 --timeout=900 --concurrency=20 --max-instances=2
```

The Dockerfile copies only `app.py`, `desk/`, `news/` and `data/`. `.gcloudignore` keeps `.venv` and the
tests out of the upload.

**Tick schedule** (Cloud Scheduler, every 2 minutes; the 9-minute Firestore lock stops overlaps):

```
gcloud scheduler jobs create http val-desk-tick --location europe-west2 --project valbot-desk \
  --schedule="*/2 * * * *" --time-zone="Etc/UTC" --uri="<SERVICE_URL>/tick" --http-method=POST \
  --headers="X-Desk-Key=<INGEST_TOKEN>" --attempt-deadline=900s --max-retry-attempts=0
```

**Connector URL** for claude.ai → Settings → Connectors → add custom connector, named exactly `VAL Desk`:
`<SERVICE_URL>/mcp/<PATH_TOKEN>`. `scripts/connector-url-to-clipboard.sh` copies it without printing it.

## Data

Firestore collections: `drafts` (board fields, integer ids), `draftx` (copy, item, verdict, photo candidates),
`stories` (event keys for dedupe), `items` (every post read, with its skip reason or verdict), `queue`
(compose, redraw, alts, new photo), `settings`, `sources` (on/off and stats), `photo_uses`, `spend` (per London
day), `ticks`, `errors`, `lanes`, `cursors`, `counters`, `locks`, `lib` (player photo searches), `cache`.
Every query uses Firestore's automatic single-field indexes; no composite index is needed. Old ticks (2 days),
errors (7 days), items (14 days) and finished queue rows (2 days) are pruned hourly.

GCS keys: `img/<draft>/<slot>-<v>-{full,thumb}.jpg`, `q/<card>/<n>.jpg` (quote photos; `q/<card>-<hash>/<n>.jpg`
after a card changes), `lib/<flickr id>-thumb.jpg`,
`lib/user/<player>/<n>.jpg`, `stock/<key>-{full,thumb}.jpg`.

## Costs

- **Claude** is capped per London day by the `capUsd` setting (default $10). The cap counts every estimated
  spend row, X included. Rates in `news/claude.py`: Haiku $1/$5 and Sonnet $3/$15 per million tokens
  in/out. Triage runs on Haiku in batches of 15; drafting runs on Sonnet, at most 5 drafts a tick.
- **twitterapi.io**: 15 credits ($0.00015) per call and per post returned. A fast sweep (23 accounts) runs
  every tick, a full sweep every 10 minutes. The health page shows the day's spend by purpose. If X alone
  pushes the day near the cap, drafting stops early; raise `capUsd` in settings.
- **Flickr**: free (3,600 API calls an hour per key).
- **Google Cloud**: Cloud Run bills only while a request runs (min instances 0); a tick takes seconds unless
  there is news to write. Firestore and GCS use is small: tens of reads and writes a tick, two JPEGs a photo slot.

## Local

```
cd ~/val-desk/engine
.venv/bin/python -m pytest tests/core -q
PATH_TOKEN=$(python3 -c 'print("x"*32)') INGEST_TOKEN=dev .venv/bin/python -c "import app"
```

Tests use a memory store, memory images and fake news functions; they make no network calls.
