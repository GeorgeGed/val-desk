# val-desk: George's own VALORANT desk (beta)

## Goal

A 24/7 desk for @PolymarketVAL that George owns end to end. Nothing in it depends on n8n or on Alex.

- It finds VALORANT news from X (through twitterapi.io) and from RSS.
- It drafts tweets with the Claude API in George's house style.
- It picks two Riot Flickr photos for each draft.
- It serves everything to **George's copy of the VAL board** (`~/val-board`, Alex's board UI) through the same `/board/*` HTTP API that Alex's `pmval-desk` offers. The board should work with at most small edits.
- It also takes the Quote Desk's daily cards as a **Quotes lane**, so the board is the one place to post from.

Beta scope:
- Posting stays manual. George copies the text and downloads the photos. The desk never posts to X.
- Out of scope for now:
  - match results
  - tier 2
  - clips/video
  - whales
  - stats cards
  - performance ranking
  - Liquipedia lanes
  - tracked link minting

Every endpoint the board calls still returns a valid, empty-but-correct response, so no screen breaks.

Read `docs/BOARD-CONTRACT.md` (what the board needs, field by field) and `docs/NEWS-PORT.md` (the n8n desk's rules to port) before writing code. If either of them contradicts this file on a fact, the doc wins. Note the change at the top of `README.md`.

## Stack

- **Cloudflare Worker**, TypeScript, ES modules.
  - Keep dependencies at zero, or close to it. No framework is needed; a small router is fine.
  - The `wrangler` and `vitest` dev dependencies are allowed.
  - Install with `npm install --before=2026-11-29`. Only versions at least two weeks old.
- **D1** database `val-desk`, binding `DB`. Migrations live in `migrations/`.
- **KV** namespace, binding `IMG`. It holds image bytes the desk owns:
  - photo uploads from the board
  - the Quote Desk's cropped photos
- **Cron**: `*/2 * * * *`, one tick every 2 minutes. George's rule is that latency is the product, so don't slow it down.
- **Account**: George's Cloudflare account. `wrangler` is already logged in on this Mac.
  - The workers.dev subdomain is `georgegeddes123`.
  - The desk will live at `https://val-desk.georgegeddes123.workers.dev`.
  - The board will live at `https://val-board.georgegeddes123.workers.dev`.
- **Secrets** (`wrangler secret put`; never commit them, never print them):
  - `ANTHROPIC_API_KEY`
  - `TWITTERAPI_KEY`
  - `FLICKR_KEY`
  - `BOARD_PASSWORD_HASH`
  - `INGEST_TOKEN`
- **Vars** in `wrangler.jsonc`:
  - `ALLOWED_EMAILS`, comma list, may be empty. Empty means any email works and only the password is checked.
  - `ACCOUNT_HANDLE = "PolymarketVAL"`.
- Treat a missing secret as "lane off" and show it in Health. Never crash on one.

## Images: the browser loads Flickr, the Worker never does

Flickr's CDN (`live.staticflickr.com`) answers **403 to Cloudflare's and Google's servers**. This was tested from a Worker on 13 Dec 2026. `api.flickr.com` works from the Worker.

The CDN does answer 200 to George's browser, with `access-control-allow-origin: *`. So:

- The desk searches Flickr through the API and stores each chosen photo as a URL plus metadata.
- The desk never downloads Flickr bytes.
- `GET /board/img/:id/:slot`:
  - If the slot holds KV bytes (an upload or a Quote Desk photo), serve them.
  - Otherwise, `302` to the stored Flickr URL. Use size `_k` (2048 px) for full images and `_c` (800 px) for thumbnails.
  - Every response carries `Access-Control-Allow-Origin: *`, so canvas use in the browser keeps working.
- If BOARD-CONTRACT.md says a redirect breaks something (copy-to-clipboard, a canvas without crossOrigin, a download), say so in the README. Keep the redirect; the board side will be fixed.
- Prefer **portrait** Riot photos. They crop to 5:7 with faces intact.

## Data model (D1)

The tables below are a guide; adjust where the contract needs it.

- `settings(key PK, value JSON)` holds:
  - the board's `DeskSettings` keys with defaults
  - desk keys: `paused`, `capUsd` (default 10), `draftMinScore` (default 55), `maxDraftsPerTick` (default 5), `triageModel` (`claude-haiku-5-5`), `draftModel` (`claude-sonnet-5-5`)
  - cached blobs such as the last dayplan or perf
- `sources(key PK, kind 'x'|'rss', handle, url, label, tier, lang, priority, on, speaker, speaker_team, last_at, last_error, error_at)`.
  - Seed it from `seed/sources.json`: 267 enabled rows exported read-only from the n8n desk's Neon DB.
  - `tier` is official / trusted_report / signal / stats.
  - Keys: `x:<handle>` and `rss:<handle>`.
- `items(id PK, key UNIQUE, source_key, lane, author, url, text, quoted, media JSON, posted_at, seen_at, status, triage JSON, reason)`.
  - `key` is `x:<tweet id>`, `rss:<sha1 of link>` or `manual:<n>`.
  - `status` is new / skipped / triaged / drafted / duplicate / error.
- `stories(id PK, event_key, created_at, ...)`. One row per real-world event.
- `drafts(id PK, story_id, rev, ...)`. Every Draft field the board reads, plus:
  - `photos` JSON: slot 1 and 2 as `{src:'flickr'|'kv'|'stock', url, thumb, flickrId, owner, shoot, title, w, h}`
  - `candidates` JSON: unused photo candidates for "New photo"
  - `item_id`, `event_key`, `notes`, `updated_at`
- `roster_people`, `roster_teams`. Seed them from `seed/*.json`: 539 people and 49 teams with verified flags and aliases.
- `photo_uses(subject, photo_key, shoot, lane, used_at)`. Seed from `seed/photo_uses.json` (2,355 rows, last 45 days) so rotation continues where n8n left off.
- `spend(day, purpose, usd, n)`. Day is the London date. Purposes: triage, draft, redraw, alts, x, flickr.
- `ticks(...)`, the last 200. `errors(at, source, error)`, the last 200. `lanes(lane PK, at, note)`.
- `sessions(token_sha256 PK, email, created_at, expires_at)`. `login_attempts(ip, at)`.

The seed loader is `scripts/seed.mjs`. It writes `seed.sql`, which runs with `wrangler d1 execute val-desk --remote --file seed.sql`. Make it idempotent with `INSERT OR REPLACE`.

## The tick (every 2 minutes)

1. Take a D1 lock that expires after 9 minutes, so two ticks can never overlap. If `paused` is set, record the tick and stop.
2. **X intake.** Copy NEWS-PORT.md: query syntax, batching, look-back and overlap. The fast sweep runs every tick and covers the sources NEWS-PORT marks as fast, or the trusted_report tier if it names none. The full sweep runs when `minute % 10 == 0`. Count calls and returned tweets into `spend` as `x`. Record each source's last success and errors.
3. **RSS intake**, on full sweeps only: VLR.gg, THESPIKE.GG and Hotspawn from the seed. VLR dates use "BST", which JS `Date` cannot parse; handle it.
4. Insert new items by unique key, then run the **prefilter** from NEWS-PORT: blocked accounts, retweets, replies (except official accounts), old posts, and so on.
5. **Triage** with the triage model. Batch up to 15 items per call, using a forced tool call that returns one verdict per item:
   - `is_news`, `category`, `rumor`, `score` 0-100 (how strongly @PolymarketVAL should post it)
   - `kind`, `subjects` (people and teams), `event_key` parts, `reason`
6. For the best items that clear `draftMinScore` (at most `maxDraftsPerTick` per tick), stop at once if today's spend has reached `capUsd`. Otherwise:
   - **Dedupe** on event_key within 72 h, built from roster names, not the model's spelling (see NEWS-PORT). A duplicate goes in the `duplicate` column, linked to the original story.
   - **Draft** with the draft model: one forced tool call that returns the extracted event plus the copy. The copy is a caption and two alternatives, plus the headline, title, label, photo subjects and credited sources.
   - Run the **copy checks** ported from validate-copy.js: no first person outside quotes, bullets stripped, flags beside every rostered person and team, credit format, conditional-rumour wording, opener rules. One rewrite with the failure reasons is allowed. If it still fails, the draft goes to the `held` column with `holdReason`. It is still shown, never dropped silently.
   - **Photos** (see below), then insert the story and draft into the `unsorted` column. The board polls the feed, so a new draft appears within one poll.
7. Write the tick row (fetched, fresh, triaged, drafted, ms, errors) and the lane notes.

Spend is computed from the `usage` field Claude returns. The prices are estimates; label them "est." in code: Haiku $1/$5 and Sonnet $3/$15 per million tokens, in/out. Use prompt caching (`cache_control`) on the long system prompt holding the house rules.

## Copy: George's rules (also see NEWS-PORT.md, which quotes write-copy.md)

- News tense, third person, always, even for a player's own post. "NEW 🚨: Tex has been allowed to explore his options by MIBR". Never "I'm LFT".
- Openers by certainty:
  - `NEW 🚨:` for confirmed news
  - `SOURCES:` / `REPORT:` for reported news
  - `RUMOR:` for rumours
  - `LEAK 🚨:` for leaks
  - follow NEWS-PORT for the exact set
- A flag goes beside every person and team named, taken from the roster. Never guess a flag. G2 is 🇺🇸.
- No bullet points. Each detail goes on its own line, with a blank line between details.
- Give credit to the original reporter (`[@ElBarcoTH & @valohabercisi]`), not the account that relayed the post.
- The account is VALORANT only. Never mention CS2.
- Conditional moves say "could join" or "is linked with", never "set to join".
- Two or three sentences. The second sentence gives background when the post has it.

## Photos (port the n8n rules from NEWS-PORT.md, simplified)

1. Search Flickr with `flickr.photos.search` over the Riot accounts NEWS-PORT lists. Use the subject's handle, and team name when that helps, with `extras=date_taken,owner_name,o_dims,url_k,url_c,url_l,tags,description` and `per_page` 50.
2. Apply the identity rule. A person photo counts only if the caption (title/description) names this person alone. The fixture-caption tag rule from NEWS-PORT may apply instead. Never guess a face.
3. Rank the photos:
   - first, current team and the last 18 months
   - then portrait before landscape
   - then newest
4. Apply rotation:
   - A shoot is one account on one day.
   - Skip shoots used for this subject in the last 30 days (`photo_uses`).
   - Two photos in one draft must be different shoots, and different people when the story names two.
   - Record uses when the draft is created (lane `board`).
5. Fallbacks, in order:
   1. lenient own photos
   2. a team shot naming only that team
   3. the arena/stage photos (STAGE_PHOTOS from NEWS-PORT)

   A draft never waits for a photo.
6. Store the remaining candidates so `newphoto/:slot` can step through them.

## The Quotes lane (the add-on to the Quote Desk)

`POST /ingest/quotes` takes `Authorization: Bearer <INGEST_TOKEN>` and a body of:

```
{day, cards: [{id, speaker, text, vod, at, date, subjects, about, notes, photos: [base64 jpeg, base64 jpeg]}]}
```

Send at most 25 cards per call.

- Upsert a story with `event_key = quote:<id>` and a draft with:
  - `category` `quote`, `label` `QUOTE`, `format` `two_image`
  - `caption` = the card text exactly
  - `quoteMode` `full`, `quoteTrimmable` false
  - `sourceReply` = the VOD link at the moment, built from `vod` + `?t=<at>s`, or `vod` alone if there is no `at`
  - `photoSubject` = speaker
  - the photos stored in KV at `q/<id>/<slot>`
- Re-sending a card must not create a second draft. Don't overwrite a draft George has already edited, moved or posted.
- The pusher is `~/valorant-quote-bot-n8n/board/push_board.py`. It is not part of this repo; the integrator writes it.

## Board API

Implement what BOARD-CONTRACT.md lists, with these beta rules:

- `POST /board/login {email, password}` checks the password against `BOARD_PASSWORD_HASH`.
  - Hash format: `pbkdf2$sha256$<iterations ≤ 100000>$<salt b64>$<hash b64>`. Use WebCrypto and a constant-time compare.
  - Allow 5 failed tries per IP per 15 minutes.
  - A success issues a random 32-byte token, stored only as its SHA-256 hash, valid for 30 days.
- Every other `/board/*` route needs `Authorization: Bearer <token>`. Image, lib and video routes take `?t=<token>` instead. Send 401 JSON `{error}` when the token is missing or wrong.
- CORS is `Access-Control-Allow-Origin: *`. Bearer tokens and no cookies mean there is no CSRF risk. Answer OPTIONS preflights too.
- Actions on `POST /board/draft/:id`:
  - `inwork`/`unwork`
  - `posted`: moves to the `posted` column, posting `{via:'manual', status:'posted', at}`
  - `skip`/`restore`
  - `schedule {at}`: moves to the `scheduled` column. The board is the planner; nothing auto-posts.
  - `unschedule`
  - `redraw {note}`: re-runs the copy with the note, `rev+1`, pending
  - `alts`: fills `captionAlts`
  - `edit {...}`
  - `quote {mode}`
  - `post_now`: returns `{error:"Posting from the board is off in this beta. Copy the text and download the photos."}` with status 400
- `newphoto/:slot` takes the next unused candidate. `pick/:slot` supports `player` (Flickr search for that name, or a given photo id) and `stock`. Other pick kinds return a clear 400 error. `photo/:slot` stores the upload in KV.
- `/board/library`:
  - teams come from `roster_teams`, with the roster handles
  - stock = STAGE_PHOTOS
  - events and results are empty arrays
- `/board/lib/player?name=` returns Flickr photos for that player that pass the identity rule. `/board/lib/stock/:key` redirects to the stock thumbnail.
- `/board/compose {text}`:
  - A tweet URL is fetched through twitterapi.io (`/twitter/tweets?tweet_ids=`).
  - Plain text becomes a manual item.
  - Either way it is drafted at once in `ctx.waitUntil`, skipping the score threshold. Return `{ok:true, pending:true, since}`.
- `/board/dayplan`: @PolymarketVAL's own posts from the last 36 h, from twitterapi.io `user/last_tweets`, cached for 5 minutes.
- `/board/perf`: the minimal valid shape from the contract. When cheap, also median views and top/bottom posts from `last_tweets`, cached for 1 hour.
- `/board/results`, `/board/tier2`, `/board/trimall`, `/board/playbook` and `/board/video/:id` return minimal valid responses (empty lists, `ok:true`, 404 for video).
- `/board/health`:
  - `paused`, `spentToday`, `cap`, and `spend` by purpose
  - `lastTick`, `lanes`, `errors`
  - plus `pace:null` and `xstream:null`
- `/board/settings`: GET returns `{settings, defaults, vrsFamous: []}`. POST merges a patch. Unknown keys are kept.
- `/board/sources`: GET lists sources with `last`, `items7d`, `used7d` and `error`. POST `{key, on}` toggles one.

The market line:
- No tracked links in the beta. A roster story gets `Predict roster moves: polymarket.com/esports/valorant/props`.
- Everything else gets `Trade on everything VALORANT: polymarket.com/esports/valorant`.
- Link lines drop the scheme.

## Quality bar

- Unit tests (vitest, Node) cover every pure module:
  - normalisation and prefilter
  - triage/draft parsing
  - the copy checks (port the n8n tests' cases where they exist)
  - the flag resolver, the identity rule and rotation
  - password hashing and verification
  - the feed/draft shaping against the contract types
  - the RSS date parsing
- `npm test` passes and `npx wrangler deploy --dry-run` builds.
- Every external call has a timeout, and an error is recorded rather than thrown out of the tick. One bad source never stops the tick.
- Never log secrets, keys or tokens. Never put them in URLs, except the board's own `?t=` token, which the contract requires.
- `README.md` covers how to run it, deploy it, seed it, set the secrets, the endpoints, and what is stubbed.

## Resources already created (13 Dec 2026)

- D1 `val-desk`, database_id `954246d5-2d7e-46a8-8a34-386cd0a83897`. Bind it as `DB`.
- KV `val-desk-img`, id `63e6e8644e634cdd9ddf010a778174af`. Bind it as `IMG`.
- GCP Secret Manager (project `valbot-desk`) holds the values the deploy pipes in. Never print them:
  - `twitterapi-io-key` → `TWITTERAPI_KEY`
  - `flickr-api-key` → `FLICKR_KEY`
  - `anthropic-api-key` → `ANTHROPIC_API_KEY`
  - `val-board-password-hash` → `BOARD_PASSWORD_HASH`
  - `val-desk-ingest-token` → `INGEST_TOKEN`
- Use wrangler from `/Users/georgegeddes/clip-engine/webapp/node_modules/.bin/wrangler` (4.164, logged in) until the repo has its own copy.
