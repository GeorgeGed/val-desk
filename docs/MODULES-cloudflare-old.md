# How the code is split (for the two builders)

Two builders write this repo at the same time. Each one owns its own files. Neither edits the other's files.

The project skeleton is already in place and tested; don't reinstall it:
- `package.json`, `tsconfig.json`, `vitest.config.ts`, `wrangler.jsonc`, `node_modules`
- `npx wrangler deploy --dry-run` works
- `node:sqlite` is available in Node 26 for tests

Never run `npm install` again. If you really need a package, say so in your result instead of installing it.

## Ownership

**Core builder** owns:
- `src/index.ts`. It currently holds a placeholder; replace it.
- `src/core/**`
- `src/board/**`
- `migrations/**`
- `scripts/seed.mjs`
- `test/core/**`, `test/board/**`
- `README.md`

It must not edit `src/news/**` or `src/prompts/**`. Types it needs beyond `src/news/types.ts` go in `src/core/types.ts`.

**News builder** owns:
- `src/news/**`, except that `src/news/types.ts` is shared. Only add to it: new optional fields and new types. Never rename or remove anything in it.
- `src/prompts/**`
- `test/news/**`

It must not edit anything else.

## The contract

`src/news/types.ts` holds the data types. `src/news/*.ts` already holds every news module with its **exact exported signatures** and a placeholder body that throws.

- The core builder codes against those signatures. Its tests mock the modules with `vi.mock`.
- The news builder replaces the bodies. It may add optional parameters, optional fields and extra exports. It never changes or removes an existing signature.

News modules never touch D1, KV or `env`. They get keys and data as arguments and return data plus `spend` and `errors` rows. The core persists those rows.

| Module | Exports |
|---|---|
| `x.ts` | `collectX`, `fetchTweet`, `accountPosts` |
| `rss.ts` | `collectRss`, `parseFeedDate` |
| `prefilter.ts` | `prefilter` |
| `claude.ts` | `callTool`, `estimateUsd`, `ToolSpec`, `ClaudeResult` |
| `roster.ts` | `buildRosterIndex`, `resolveName`, `resolveSubjects` |
| `eventkey.ts` | `eventKey` |
| `copycheck.ts` | `checkCopy` |
| `market.ts` | `marketLine` |
| `triage.ts` | `triageItems` |
| `draft.ts` | `writeDraft`, `writeAlts` |
| `photos.ts` | `STAGE_PHOTOS`, `pickPhotos`, `searchPlayerPhotos`, `photoById` |

## The tick, as the core runs it

```
cron every 2 min -> runTick(env, now)
  lock (D1 row with expiry 9 min) -> paused? record + stop
  cfg       = DeskConfig from settings + today's spend
  idx       = buildRosterIndex(roster rows)
  sources   = enabled sources
  x         = env.TWITTERAPI_KEY ? collectX(key, xSources, {full: minute%10==0, now, cursors}) : lane off
  rss       = full ? collectRss(rssSources, {now, cursors}) : skip
  persist: items (INSERT OR IGNORE on key), source stats, spend, errors, cursors
  for each new item: prefilter(item, {now, blocked, source}) -> status skipped(reason) | new
  pending   = items with status new (oldest first, at most 45 per tick)
  verdicts  = triageItems(key, pending, {idx, cfg, sources})  (only if spentToday < capUsd)
  persist verdicts (items.triage, status triaged)
  best      = verdicts with isNews and score >= cfg.draftMinScore, top cfg.maxDraftsPerTick by score
  for each best (stop if spend reaches capUsd):
     key0  = provisional eventKey(verdict.kind, verdict.subjects, idx)
     dup?  = story with the same event_key in the last 72 h -> draft row in column "duplicate" (no model call), link to the story, add the source
     copy  = writeDraft(key, item, {verdict, idx, cfg, source})
     dup?  = check again with copy.eventKey
     photos= pickPhotos(flickrKey, {subjects: copy.subjects, primary: copy.photoSubject, second: copy.secondSubject, uses: recent photo_uses, now, idx})
     insert story + draft (column "unsorted", or "held" when copy.holdReason), photo_uses rows
  write tick row (fetched, fresh, triaged, drafted, ms, errors), lane notes, release the lock
```

- Every step is wrapped. One failing lane records an error and the tick goes on.
- A thrown "news module not built yet" is recorded as a lane error like any other failure.
- Board actions call the same functions:
  - redraw → `writeDraft(..., {note, previous})`
  - alts → `writeAlts`
  - newphoto → the next stored candidate, or `pickPhotos` again when none is left
  - pick player → `photoById` or `searchPlayerPhotos`
  - compose → `fetchTweet`, or a manual RawItem → `writeDraft`
  - dayplan/perf → `accountPosts`
