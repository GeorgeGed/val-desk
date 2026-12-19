# val-desk: George's own VALORANT desk (beta), artifact edition

George, 13 Dec 2026: "why are we using cloudflare? use it as a claude artifact". The design is therefore:

- **The board is a Claude Artifact.** It is private to George, like his Quote Desk. It is built from his copy of Alex's board (`~/val-board`, React), so it looks and works like Alex's board.
- **The 24/7 engine runs on Google Cloud.** It lives in project `valbot-desk`, where the quote bot already runs:
  - Cloud Run service `val-desk` in `europe-west2`.
  - Cloud Scheduler calls it every 2 minutes.
  - Data lives in Firestore: the `(default)` database, Native mode, europe-west2, created 13 Dec.
  - Images live in the GCS bucket `gs://valbot-desk-board`.

  An artifact cannot run when nobody has it open, cannot reach other sites and cannot hold keys. So the engine makes every outside call.
- **The board talks to the engine only through a claude.ai connector.** This is the same pattern as "Quote Desk Links" (`~/valorant-quote-bot-n8n/desklinks/app.py`); reuse its setup.
  - The engine is also an MCP server at `/mcp/<PATH_TOKEN>`, with three tools.
  - George adds it in claude.ai as a custom connector named exactly **`VAL Desk`**.
  - The page declares `mcp: {servers: [{server: "VAL Desk", tools: ["board_get", "board_post", "board_image"]}]}` plus `downloads: true`.
- **Photos.** Flickr's image CDN answers 403 to Google Cloud and to Cloudflare; this was re-tested on 13 Dec from Cloud Build. The Flickr API itself works from GCP. So the work is split:
  - The engine **searches** Flickr and stores photo URLs.
  - A small job on **George's Mac** (launchd) downloads the chosen photos and crops them to 5:7. It uses the Quote Desk's face rails: `~/valorant-quote-bot-n8n/worker/cardcrop.py` → `hermes_images.faces` + `crop_to_card`. It uploads the JPEGs back to the engine, which stores them in GCS.
  - When the Mac is off, drafts still arrive, and their photos fill in when it is back.
- **Quotes lane.** `~/valorant-quote-bot-n8n/board/push_board.py` (already written) sends the day's Quote Desk cards, with their 5:7 photos, to `POST /ingest/quotes`. It reads `VAL_DESK_URL`; when that is unset, it asks gcloud for the `val-desk` service URL. The token comes from `VAL_DESK_INGEST_TOKEN`, else the `val-desk-ingest-token` secret.

Read `docs/BOARD-CONTRACT.md` for what the board needs, field by field. Read `docs/NEWS-PORT.md` for the n8n desk's rules; §9 gives the port order and the corrections to the old design. Where either doc contradicts this file on a fact about the board or the old desk, the doc wins.

## Connector tools: the board's HTTP API, carried over MCP

The board already has one data layer, `src/lib/api.ts`, which calls `/board/*` over HTTP. BOARD-CONTRACT.md specifies every path, body and response. We keep that contract and move its transport onto three tools:

- **`board_get {path, query}`**: read-only (annotate `read_only_hint=True`).
  - Example: `{path: "/board/feed", query: {days: "3"}}`.
  - Returns the JSON object the HTTP GET would return.
- **`board_post {path, body}`**: a write.
  - Example: `{path: "/board/draft/12", body: {action: "skip"}}`.
  - Returns what the HTTP POST would return.
  - An error comes back as `{error: "sentence"}` in a normal payload, never as an MCP tool error. That way the board's existing `{error}` handling shows it as a toast.
  - Photo uploads arrive as `{path: "/board/draft/12/photo/1", body: {base64, mime}}`.
- **`board_image {path, query?}`**: read-only.
  - Examples: `{path: "/board/img/12/1", query: {s: "thumb"}}`, `/board/lib/player/<name>/<id>`, `/board/lib/logo/team/<name>`.
  - Returns MCP **image content** (`{type: "image", data: <base64>, mimeType: "image/jpeg"}`). With no bytes yet, it returns a text payload `{missing: true, reason}` instead.
  - Sizes: `s=thumb` is about 360×504, full is about 1000×1400 (5:7). Quote photos pass through as stored.

The platform refuses an over-large connector answer (`response_too_large`). So keep the feed under about 400 KB, with lean drafts and no candidate lists, and send one image per call. A tool call's input is at most 1 MiB.

**There is no login.** The connector URL holds the secret path, and the artifact is private to George. `/board/login` returns a dummy token, and the board's login screen goes away.

## Engine (Python 3.13, Cloud Run)

The venv is ready at `engine/.venv`, from `engine/requirements*.txt`. Don't install anything else; if a package is truly needed, say so.

- **`engine/app.py`** is an `MCPServer` exactly like desk-links: mcp 2.3.0, `stateless_http=True`, `json_response=True`, DNS-rebinding protection off. Custom routes:
  - `GET /health` (Cloud Run answers `/healthz` itself with a 404 on *.run.app)
  - `POST /tick`
    - Cloud Scheduler sends the header `X-Desk-Key: <INGEST_TOKEN>`.
    - The route runs one tick and returns a summary.
    - Ticks never overlap: a Firestore lock document expires after 9 minutes.
  - `POST /ingest/quotes`, with `Authorization: Bearer <INGEST_TOKEN>`.
  - `GET /photos/jobs` and `POST /photos/upload/<draft id>/<slot>?kind=full|thumb&v=<imgV>` (body: JPEG bytes), both with `Authorization: Bearer <INGEST_TOKEN>`. The Mac helper uses these.
  - `POST /photos/reject/<draft id>/<slot>` with `{reason}`. The engine then moves that slot to the next candidate and bumps `imgV`.
- **`engine/desk/` (the core)**:
  - the store: Firestore behind a small interface, with an in-memory version for tests
  - the tick
  - the `/board/*` handlers behind the three tools
  - quote ingest, photo jobs, settings, sources and health

  Roster and sources are **bundled JSON**, copied from `seed/` into `engine/data/`. Firestore holds only each source's on/off and stats. `photo_uses` starts from `seed/photo_uses.json`, merged with new uses stored in Firestore.
- **`engine/news/` (the news port)**: the n8n rules, ported in NEWS-PORT §9 order. The exact function contract is in `docs/MODULES.md`, with stubs already in `engine/news/`.
- **Env.**
  - From Secret Manager:

    | Variable | Secret |
    |---|---|
    | `PATH_TOKEN` | `val-desk-mcp-path` |
    | `INGEST_TOKEN` | `val-desk-ingest-token` |
    | `ANTHROPIC_API_KEY` | `anthropic-api-key` |
    | `X_BEARER_TOKEN` | `x-api-bearer-token` (the X API, since 19 Dec 2026) |
    | `TWITTERAPI_KEY` | `twitterapi-io-key` (closed 19 Dec 2026) |
    | `FLICKR_KEY` | `flickr-api-key` |

  - Plain env: `BUCKET=valbot-desk-board`, `GOOGLE_CLOUD_PROJECT=valbot-desk`.
  - A missing key turns that lane off and shows in health. Never log a key.
- **Deploy** like desk-links, from the Dockerfile in `engine/`, with `scripts/deploy.sh`:
  `gcloud run deploy val-desk --source engine --region europe-west2 --project valbot-desk --allow-unauthenticated --set-secrets=... --timeout=900 --max-instances=2`
  - The tick stops starting new work at 240 seconds, but a model call that is already running can take it past 300. So the request timeout and the scheduler's attempt deadline are both 900 seconds.
- **Models.** Triage uses `claude-haiku-5-5` and drafting `claude-sonnet-5-5`; both can be changed in settings.
  - The Claude API is called with plain HTTPS: a forced tool call, with `cache_control` on the system prompt.
  - Spend is estimated from `usage` and capped per London day (`capUsd`, default 10).

### The tick (every 2 minutes)

1. Take the lock. If the desk is paused, record the tick and stop.
2. Run `collect_x`: the fast sweep every tick, the full sweep when the minute is divisible by 10. On full sweeps, also run `collect_rss`.
3. Store new items, keyed `x:<id>`, `rss:<sha1>` or `manual:<n>`.
4. Prefilter. Every skip keeps its reason.
5. Triage at most 45 pending items per tick, in batches of 15, while spend is under the cap.
6. Take up to `maxDraftsPerTick` (5) items scoring at least `draftMinScore`. For each:
   1. Dedupe with `dedupe_keys`, per NEWS-PORT §7: the key is topic|subject|bucket, and both the current and the previous bucket are checked. A confirmation at least 6 h after a report is a follow-up, with `kind: "update"`.
   2. Write the post with `write_draft`.
   3. Pick photos with `pick_photos` (URLs only).
   4. Store the story and the draft. The draft gets a new integer `id` and a new integer `storyId`. It goes to column `unsorted`, or to `held` when it has a holdReason. A duplicate also gets its own `storyId` and goes to `duplicate`.
7. Do the queued work:
   - composer items, which always carry a `sources` entry with `lane: "manual"`
   - redraw requests, which update the draft in place with `rev+1`
   - alts
8. Write the tick, spend, errors and lanes rows, then release the lock.

Board actions that need Claude (compose, redraw, alts) queue their work and answer `pending`; the current or next tick does it. The board waits up to 6 minutes.

### Photos

- The engine's `pick_photos` returns ranked Flickr candidates. Each carries `url` (`url_k`, or the largest size given) and `thumb` (`url_c`), both taken from the API extras; never build one from the other.
- The draft stores slot 1 and slot 2 plus the remaining candidates.
- `GET /photos/jobs` lists the slots that have a URL but no bytes in GCS.
- The Mac helper then:
  1. downloads each photo
  2. crops it through the face rails; a rejected photo is reported, and the slot moves on to the next candidate
  3. uploads `full` and `thumb` JPEGs to `gs://valbot-desk-board/img/<draft>/<slot>-<imgV>-{full,thumb}.jpg`
- `board_image` serves from GCS.
- The stage fallback photos are cached once by the helper.
- Quote cards' photos arrive already cropped, through ingest.

### Quote ingest

`POST /ingest/quotes` takes:

```
{day, cards: [{id, speaker, text, vod, at, date, subjects, about, notes, photos: [b64 jpeg, b64 jpeg]}]}
```

- At most 25 cards per call. It answers `{created, updated, unchanged}`.
- It is idempotent per card id, and never overwrites a draft George edited, moved or posted.
- It creates a draft with these fields:
  - `category` `quote`, `label` `QUOTE`, `format` `two_image`
  - `caption` = the card text, verbatim
  - `quoteMode` `full`, `quoteTrimmable` true
  - `sources` = `[{who: speaker, lane: "twitch" | "podcast", url: VOD with t set through URL params, aggregator: false}]`, per BOARD-CONTRACT §2.5 and §9.7
  - its photos in GCS

## Board artifact (React, one HTML file)

- Built from `~/val-board` with a separate Vite SPA config. The output is `~/val-desk/artifact/index.html`: one self-contained file with the JS and CSS inlined. Nothing loads from outside except Google Fonts.
- `api.ts` keeps its function signatures, but the transport becomes `claude.use("mcp")` → `callTool("VAL Desk", "board_get" | "board_post", {path, query|body})`, reading `result.payload`.
- Images:
  - They go through `board_image` and become blob URLs, cached per path and version.
  - They load lazily for cards.
- Downloads use the `downloads` capability.
- Copy uses `navigator.clipboard.writeText` inside the click handler. If that fails, it falls back to selecting the text.
- Routing uses hash or memory history. There is no SSR and no login.
- When `use("mcp")` is null or the connector is missing, show one clear screen: add the "VAL Desk" connector in claude.ai Settings → Connectors. Otherwise branch on the `McpError` code, as the capability docs describe.
- Feed polling stays, at no faster than every 30 s.
- Apply the frontend changes listed in BOARD-CONTRACT.md:
  - past-due scheduled drafts show "due" instead of moving to Posted
  - London time zone
  - hide the pick kinds the beta rejects, and the Trim UI
  - VALORANT words instead of CS ones
  - downloads saved as .jpg with a 5:7 crop

## Beta scope

- Posting stays manual: George copies the text and saves the photos.
- `post_now` answers `{error: "Posting from the board is off in this beta. Copy the text and save the photos."}`.
- Out of scope:
  - results, tier2, clips/video, whales and stats cards
  - performance ranking (perf returns the zero shape)
  - Liquipedia lanes
  - tracked link minting (the market line is the generic one, per NEWS-PORT)
- Every board screen must still render, using BOARD-CONTRACT §6's minimal shapes.
