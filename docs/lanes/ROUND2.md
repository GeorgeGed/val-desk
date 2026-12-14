# Round 2: George's feedback on beta 2 (14 Dec 2026, ~01:20 UTC)

Read this first. Every round-2 lane works from it. Your own task is in your brief; this file holds what all lanes share.

## What George said (paraphrased, quotes are his)

- The news desk is "a lot better now". The format (Copy + images, Edit, Text only, Add link) is right. Quotes stay exactly as they are.
- Not enough news: "you've only got like 8 posts". He wants "as much news as possible", "24/7", "constantly updating", news that "keeps on piling in on top of each other".
- Some skipped or held stories should be cards. His example is "RRQ signing pho" (draft 180). It was held as "not a source the desk knows" although @teamrrqofficial is RRQ's own account, and its duplicate 183 pointed at the held card.
- Stale posts: "some of these are yesterday", and tweets "have to be relevant".
- "Remove sources from your vocabulary." Open with "NEW 🚨:" on about 90% of posts. "SOURCES 🚨:" is gone.
- More sources: "Add the Spike. Add VLR. Add the forums. Add Reddit. Add Twitter accounts… as much as you can." Use the Claude API and the Twitter API (twitterapi.io). "We can use Cloudflare if we need. I've just upgraded to the plan."
- "make them into different tweets": a post that lists several moves becomes one card per move.
- "sometimes you're posting the same tweet twice": drafts 181 and 182 are both Xipto Esports qualifying for VCT Pacific.
- "always posting with 2 images". Drafts 181 and 182 had no image 2.
- Clips: "posting the clips that have got the most amount of views… show me which clips have the highest number of views."
- Page: "add another column", "this looks weirdly spaced". His 2000 px screen shows 4 columns with empty space on the right.

He switched off the n8n news desk on 14 Dec 2026 at 01:30 UTC. The VAL Board is now the only news desk. n8n's daily birthday cards (VAL 31) stopped with it.

## State at the start of round 2

- Repo `~/val-desk` (git, no remote). Main is at 9f25474, with all five round-1 lanes merged. Round-1 handoffs are in `docs/lanes/{page,news,results,clips,photos}.md`. Read the one next to your lane: they show how real runs were done in memory against real APIs.
- Engine: Cloud Run `val-desk` in project `valbot-desk`, region europe-west2, live revision `val-desk-00007-vmp`, built from main. Cloud Scheduler `val-desk-tick` fires every 2 minutes: a fast sweep every tick and a full sweep every 10 minutes. `scripts/deploy.sh` builds the env and secrets.
- Page: `page/` (`build.py` builds `src/` into `dist/index.html`). It is published as the "VAL Board" artifact.
- The live board can be read through VAL Desk MCP. From a shell: `/private/tmp/claude-501/-Users-georgegeddes/b5c35249-eb18-4865-ac1d-80b1171b1756/scratchpad/mcpcall.sh board_get '{"path":"/board/feed","query":{"days":"2","lane":"news"}}'`. The paths are `/board/health`, `/board/feed`, `/board/draft/<id>` and `/board/img64/<id>/<slot>?s=thumb`. **Read only: never call board_post.**
- Hand-made changes on 14 Dec at 01:35 UTC: the opener on drafts 210, 199, 190, 182 and 181 was changed from SOURCES to NEW, and draft 180 was restored and queued for a redraw.

## Contracts between lanes

1. **Opener** (owned by the desk lane): "NEW 🚨:" for every news card, except datamined game leaks, which open "LEAK 🚨:". No other opener exists.
2. **Freshness** (desk lane and page lane):
   - An unsorted news draft whose original post is more than 24 h old moves to `column: "skipped"` with `skipReason` starting `Older than 24 h`.
   - The page's To post shows the last 24 h. Anything older sits behind an "Older" filter.
   - Both use the original post's time when the draft has one, otherwise the draft's creation time.
3. **Clip views** (clips lane and page lane):
   - Clip drafts carry `views` (int), `likes` (int), `reposts` (int), `viewsAt` (ISO time of the last refresh) and `viewsPerHour` (float, optional) at top level in `board_draft` and in `/board/feed` rows.
   - The page sorts Clips by `views`, highest first, by default.
   - If the fields are missing, the page hides the count.
4. **Relay** (built by the photos lane; the sources lane calls it):
   - A Cloudflare Worker `val-desk-relay` on George's Cloudflare account. wrangler on this Mac is logged in to it.
   - Request: `GET <RELAY_URL>/fetch?url=<urlencoded>` with header `x-relay-key: <secret>`. GET only.
   - Host allowlist: `*.staticflickr.com`, `www.reddit.com`, `old.reddit.com`, `liquipedia.net`. Liquipedia gets the User-Agent `val-desk/1.0 (VALORANT news desk photo lookup)`; Reddit gets a descriptive User-Agent.
   - It returns the upstream status, body and content type, with a 15 MB cap.
   - Engine client `engine/news/relay.py`: `relay_on() -> bool` (true when env `RELAY_URL` and `RELAY_KEY` are set) and `relay_get(url, *, timeout=20, headers=None) -> requests.Response`.
   - The secret lives in Secret Manager as `relay-key` in `valbot-desk`. The coordinator adds `RELAY_URL` and `RELAY_KEY` to deploy.sh.
   - If your worktree has no `relay.py`, write one with exactly this interface. The photos lane's version wins at merge.
5. **Drafts**: a stored draft's `lane` is the desk tab (news | results | stats | clips | quotes), and `via` is where it came from (x | rss | lead | quote | …). New intake kinds add their own `via` values (reddit, vlrforum, riot, lptransfers, birthday).

## Rules for every lane

- Work only in your own worktree, on your own branch, and commit there. Never push, never merge into main, and never deploy Cloud Run. The coordinator merges, deploys and publishes the page. Never `git stash`.
- Never write to production Firestore or GCS, and never call board_post on the live desk. Real runs go in memory (MemoryStore) against real APIs, as round 1 did.
  - Exception: the photos lane deploys the relay Worker and creates the `relay-key` secret.
- Secrets: never print one. Pipe from `gcloud secrets versions access latest --secret=<name> --project=valbot-desk` straight into an env var, and mask secrets in logs. Never read `~/.claude/settings.local.json`, `.dev.vars` or wrangler config files.
- Spend caps per lane:
  - Anthropic: $2.
  - twitterapi.io: $1. Pace requests to 1 per second or slower: the live desk uses the same key and was refused with a 429 at 00:00 UTC.
  - Flickr API: 100 calls in all, and stop at the first 429. The key is shared with the live desk.
  - Liquipedia: 30 calls, at least 2.1 s apart.
  - Firecrawl: 5 credits.
  - No Apify.
- Installs: npm with `--before=2026-11-29`; pip/uv with exclude-newer 2026-11-29; run tools with `npx --no-install`.
- Never touch `~/cs-desk-n8n` or Alex's desks (pmval-desk, pmcs2-desk). Never call `mint_link`. @PolymarketVAL is VALORANT only, never CS2.
- Liquipedia's API key never goes into GCP or the repo. The MediaWiki api.php needs no key.
- Tests: `cd engine && .venv/bin/python -m pytest -q` passes, with new tests for what you change. Page lane: `python page/build.py --check`, plus its own tests.
- If the coordinator tells you main moved, merge main into your branch and report any conflicts.
- Hand-off: write `docs/lanes/<your-lane>.md` with:
  - what changed;
  - how you proved it, with real-run numbers and examples;
  - deploy notes (env vars, secrets, settings, one-off migrations to run);
  - at most 3 short questions for George.
- Your final message: a short summary, `git log --oneline main..HEAD`, the test count, the deploy notes, and anything you could not verify.
