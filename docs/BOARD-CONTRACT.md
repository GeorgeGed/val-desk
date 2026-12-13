# Board ↔ desk contract

What George's VAL board sends to the desk and reads back. The board is `~/val-board`, Alex's UI, commit `bd69197`. Its `src/` is byte-identical to the one in `~/Downloads/George VAL Board (1).zip` → `val-board.zip`.

This was written on 13 Dec 2026 from the board's source, not from Alex's desk.

- "**Crash**" means a React render throws, and the page shows "This page didn't load".
- Types are quoted from `src/lib/api.ts` unless noted.
- §9 lists where `docs/DESIGN.md` must adjust to this contract.

---

## 0. Transport rules (every endpoint)

> **The build we ship is the Claude Artifact** (`npm run build:artifact`, DESIGN.md). It has no base URL, login, token or CORS: every call goes through the claude.ai connector "VAL Desk" as `board_get` / `board_post` (the same `/board/*` paths and JSON as below) and `board_image` (image paths). The host, login, token and CORS rules in §0 and §8 describe the HTTP client the board had before; `src/lib/api.ts` no longer has one.

1. **Only the browser calls the desk.** The board's own Worker does server-side rendering but never calls the desk: queries are `enabled: !!token`, and the token is read from localStorage after hydration. So the desk must be a public HTTPS origin, and a Worker service binding will not help.
2. **Base URL.** It is `API_BASE_VAL` in `src/lib/api.ts`. That is the build-time `VITE_API_BASE_VAL`, or Alex's `https://pmval-desk.pf-aleksa-aleksic.workers.dev` when unset (§8).
3. **CORS.** The board runs on another origin, and every JSON call sends `Authorization: Bearer …`. POSTs add `content-type: application/json`, and uploads send `image/png` or `image/jpeg`. So **every API call is preflighted**.
   - Answer `OPTIONS /board/*` with 204 and these headers:
     - `Access-Control-Allow-Origin: *`
     - `Access-Control-Allow-Methods: GET, POST, OPTIONS`
     - `Access-Control-Allow-Headers: authorization, content-type`
     - `Access-Control-Max-Age: 86400`

     Without Max-Age the browser preflights again after 5 s, so every 20 s poll costs two requests.
   - Send `Access-Control-Allow-Origin: *` on **every** response: 401/4xx/5xx, 302s, images and video included. A 401 without it reaches the page as a network error. The board then never signs out, and the top bar says "Feed offline" forever.
   - The board sends no cookies (fetch's default credentials), so `*` is right. Never send `Allow-Credentials`.
4. **Auth.**
   - JSON routes: `Authorization: Bearer <token>`. The board sends it only when it holds a token.
   - Media routes take `?t=<token>` in the URL instead, because `<img>` and `<video>` cannot send headers. They are `/board/img`, `/board/video` and the GET `/board/lib/{logo,plate,stock,player}/…` thumbnails. The Save/Download `fetch()` also uses these URLs, with no header.
5. **Responses and errors.** This is `request()` in api.ts:
   ```ts
   try { data = await res.json() } catch { data = null }
   if (res.status === 401) { onUnauthorized(); throw new ApiError(401, "Signed out") } // drop token + cache → Login
   if (!res.ok) throw new ApiError(res.status, data?.error ? String(data.error) : `Request failed (${res.status})`)
   return data                       // a 2xx with an empty or non-JSON body returns null
   ```
   - A 2xx must always carry a JSON object, never 204 or an empty body. Callers read `res.pending`, `r.on`, `r.note` and so on.
   - Errors are `{"error": "<plain sentence>"}`. The board shows the text verbatim in toasts and page placeholders.
   - Send 401 **only** for a missing, expired or wrong token. A 401 signs the user out from any endpoint, polls included. Use 400/403/404/409/429/501 for everything else.
6. **IDs are integers**: draft `id`, `storyId`, tier-2 story `id` and library result `id`. The Telegram deep link `/?draft=<id>&story=<storyId>` goes through `Number()`.
7. **Times** are ISO-8601 strings read with `Date.parse`; send UTC `…Z`. Two exceptions:
   - `health.lastTick.minute` is epoch **minutes**.
   - results `last`/`lastPoll` are `"<ISO…Z> <free text>"`.
8. **Query behaviour** (TanStack Query defaults plus overrides):
   - Every query refetches on window focus, and on mount when stale.
   - Polling pauses in hidden tabs.
   - Most queries retry once. Library, Views perf and player photos keep the default 3 retries with backoff.
   - Mutations never retry.

**Load per open tab:**
- The feed is fetched every 20 s on **every page**, because the sidebar badge and the "Synced Ns ago" status mount it everywhere. It is also fetched on focus and after every action. Keep `/board/feed` cheap.
- The Board page adds `/board/dayplan` every 60 s.
- The Results and Health pages each add their own call every 20 s.
- The Tier 2 page adds one call every 60 s.

---

## 1. Endpoints

### 1a. Reads (GET)

| Endpoint | Called | Response the UI reads | Crash if | Error UI |
|---|---|---|---|---|
| `/board/feed?days=3` | signed in, any page; every 20 s, on focus, after every draft action, upload or pick | `{drafts: Draft[], counts: {unsorted?, scheduled?, posted?, held?, duplicate?, skipped?}, at}`; `at` unused | `drafts` or `counts` missing (`counts: {}` is fine) | Board: "Could not load the feed: <error>" + Retry (only when nothing is cached); top bar red "Feed offline" |
| `/board/dayplan` | Board page, every 60 s | `{posts: [{at, text, extra}]}`: today's posts that went out on X. Each non-`extra` post turns its Belgrade hour green; `extra: true` (clip or breaking) only adds "+ N clips/breaking" to the tooltip. `text` unused | — (missing → `[]`) | none |
| `/board/library` | image picker opens (stale after 10 min) | §1c | `teams` missing (Matchup reads `lib.data?.teams.map`); a team without a `roster` array once a search is typed | none (tabs stay empty) |
| `/board/lib/player?name=<typed>[&find=1]` | Players tab, on every keystroke from 2 characters (no debounce); every 5 s while `looking` | §5 | — | none |
| `/board/results` | Results page, every 20 s | §1c | `queue` missing; `recent` missing also breaks every draft action (onMutate reads `results.recent.find`) | "Could not load results: <error>" |
| `/board/tier2` | Tier 2 page, every 60 s | §1c (every key defaulted) | — | "Could not load tier 2: <error>" |
| `/board/perf?days=7` | Views page (stale after 5 min) and Settings page (separate cache key, so both fetch) | §1c | `summary` present but `top`, `bottom` or one of the six groups missing; `ranking.n` truthy without `medianRatio` | Views: "Could not load views: <error>", also when `summary` is absent; Settings: "Accuracy not loaded." |
| `/board/sources` | Sources page (stale after 60 s) | `{sources: SourceRow[]}` | a row whose `label` ≠ `handle` and whose `handle` is not a string | "Could not load sources: <error>" |
| `/board/health` | Health page, every 20 s | §1c | `lanes`, `spend` or `errors` missing; an `errors[].error` that is not a string | "Could not load health: <error>" |
| `/board/settings` | Settings page | `{settings, defaults, vrsFamous}`; `defaults` unused | `vrsFamous`, or one of the 4 list settings, not an array | "Could not load settings: <error>" |
| `/board/draft/:id` | never (defined in api.ts, unused) | `{draft}` | | |

### 1b. Writes (POST, JSON body unless noted)

| Endpoint | Body | UI reads | What the UI does after a 2xx |
|---|---|---|---|
| `/board/login` | `{email: <trimmed>, password}` | `token`, or `error` | §7 |
| `/board/draft/:id` | a `DraftAction` | `ActionResult` | §3 |
| `/board/draft/:id/photo/:slot` | raw image bytes, `content-type: image/png` for PNG files and `image/jpeg` for **every other** file (WebP, GIF, HEIC too), so sniff the bytes | nothing | toast "Image N sent. The card re-renders in a few minutes."; refetches feed and results |
| `/board/draft/:id/newphoto/:slot` | none | `pending` | toast "Asking VLR for more photos of image N. It swaps in within a minute." if pending, else "Image N swapped."; refetches feed |
| `/board/draft/:id/pick/:slot` | a `Pick` (§5) | nothing | while waiting: "Putting it in image N…" (maps: "up to 20 seconds"); then toast "Image N changed.", closes the picker, refetches feed |
| `/board/compose` | `{text}`: trimmed, 8+ chars; a tweet or article link, plain words, or both | nothing (the typed `{ok, pending, since}` is ignored) | the composer shows "Writing… Ns" and watches the feed (§2.6); on error: "Could not start: <error>" |
| `/board/trimall` | none | `queued` | toast "Trimming N quote posts, about one a minute…" if `queued`, else "Every open quote post is already trimmed or waiting." The button then stays on "Trimming…" until reload, because success never resets it |
| `/board/lib/player/:name/add` | raw JPEG or PNG | nothing | toast "Saved to <name>'s photos."; refetches that name's photos |
| `/board/playbook` | `{notes}` or `{notes, rewrite: true}` | nothing | toast; refetches perf. The notes box is reset to `perf.notes` after every perf refetch, so store `notes` and return it from `/board/perf` |
| `/board/results` | `{url}` or `{url, stinker: <nick>}`; the url passes `/^https?:\/\/(www\.)?vlr\.gg\/\d+\/[\w-]+/i` | nothing: **any 2xx counts as success** | toast "Queued. The result post lands in about 2 minutes." (or the bad-game-card wording); refetches results |
| `/board/sources` | `{key, on}` | `on` is **required**: it is written into the row, and a missing `on` shows the switch off | switch state |
| `/board/settings` | one key per change, e.g. `{"linksOff": true}`; lists arrive as `string[]` | nothing | toast "Saved. The desk uses it from the next minute."; refetches settings |
| `/board/tier2` | `{storyId}` or `{result: <url>}` | `ok` (picks the success or error toast) and `note` (the toast text, so required) | refetches tier2 |

### 1c. Response shapes for the larger reads

```ts
// GET /board/results
{ queue: { url: string; since: string; manual: boolean }[];   // required; "Manual"/"Auto" tag, age
  recent: Draft[];                                             // required; cards + "Bad game card" when a source is a VLR match URL
  last: string | null;      // "2026-10-23T01:47:15.900Z 2399635: draft 327" → "4m ago · 2399635: draft 327"; null → "never"
  lastPoll: string | null } // same format, label "VLR poll"

// GET /board/tier2 (stories/results default to [], flagAt to 8)
{ stories: { id: number /* sent back as storyId */; title: string; category: string /* unused */; score: number /* "x/10" */;
             event: string; first_seen: string; drafted_at: string | null /* non-null → "On board", no button */;
             sources: number /* a count */; url: string | null }[];
  results: { url: string; title: string; event: string; at: string }[];  // under a hard-coded "HLTV results" heading
  flagAt: number }                                                       // score >= flagAt → "⚑ Flagged"

// GET /board/perf?days=7
{ summary: { days: number; posts: number; counted: number; medianViews: number; totalViews: number; fromDesk: number;
    groups: { category: PerfGroup[]; images: PerfGroup[]; speed: PerfGroup[]; hour: PerfGroup[];  // all six used
              source: PerfGroup[]; label: PerfGroup[]; imageKinds: PerfGroup[] /* unused */ };
    top: PerfPost[]; bottom: PerfPost[]; daily: unknown[] /* unused */ };
  playbook: { at: string; text: string /* lines; a leading "- " is stripped */; posts: number } | null;
  notes: string; last: string | null /* unused */;
  ranking?: { posts: number; overall: number /* unused */; n: number; tierHit: number /* % */; medianRatio: number } | null }
PerfGroup = { key: string; n: number; median: number; total: number /* unused */ }
PerfPost  = { id: string /* X status id → x.com/PolymarketVAL/status/<id> */; text: string; views: number;
              category: string | null; media: string; draftId: number | null /* null → "hand" */;
              at: string; likes: number | null; img: string | null /* last three unused */ }

// GET /board/health
{ paused: boolean;                                         // "Desk paused" / "Desk running"
  spentToday: number; cap: number;                         // "$1.20 of $10.00 cap" + bar
  spend: { purpose: string; usd: number; n: number }[];    // required
  pace: { mode: string; lastPostMin?: number } | null;     // "Pace" tile
  xstream: { posts: number; usd: number; capUsd: number } | null;  // null → "Not running"
  lastTick: { minute?: number /* epoch MINUTES */; fetched?: number; fresh?: number } | null; // older than 5 min → orange
  lanes:  { lane: string /* "_" → space */; at: string; note: string }[];   // required; older than 30 min → orange
  errors: { source: string; at: string; error: string }[] }                 // required; error must be a string

// GET /board/sources (paged 100 per page on the client; "silent" = items7d 0 or last older than 7 days)
{ sources: { key: string /* POST id */; kind: string /* lane icon + Kind filter */; handle: string /* must be a string */;
             label: string; lang: string /* printed upper-case; null shows blank */; priority: string; extra: boolean;
             on: boolean; last: string | null; items7d: number; used7d: number; error: string | null }[] }

// GET /board/settings ("defaults" is unused)
{ settings: DeskSettings; defaults: DeskSettings; vrsFamous: string[] /* required; printed as a hint */ }
DeskSettings = {
  linksOff: boolean; tierFilter: boolean; autoClips: boolean; autoResults: boolean; originality: boolean; ranking: boolean;
  t2FlagScore: number /* 1-10 */; famousTopN: number /* 0-50 */; autoMaxPerHour: number /* 0-20 */;
  autoMaxPerDay: number /* 0-100 */; hypeStars: number /* 1-5 */;
  famousTeams: string[]; tier1Events: string[]; clipAccounts: string[]; organizerAccounts: string[]; // required arrays
  mapPicks: "off" | "hype" | "all"; schedule: "off" | "hype" | "all";
  teamClips?: boolean; whales?: boolean; autoWhales?: boolean;     // UI default true
  whaleMin?: number /* default 200000 */; whalePayoutMin?: number /* default 500000 */ }
// Number boxes reject values outside the ranges above and never send them.

// GET /board/library
{ teams: { name: string; rank: number /* tile "#rank name" */; key: string /* unique, React key */; roster: string[] }[];
  events: { name: string; status: string /* unused */; key: string }[];
  results: { id: number /* a RESULT DRAFT id; thumbnail /board/img/<id>/1 */; title: string; at: string /* unused */ }[];
  markets?: { slug: string; title: string; volume: number /* USD → "$123k" */ }[];
  stock?: { key: string; label: string; category: "map" | "logo" | "skins" | "game" | "event" | "misc" | string }[];
  vrs: string /* unused */; at: string | null /* unused */ }
```

### 1d. Media (GET with `?t=<token>`)

| URL | Used by |
|---|---|
| `/board/img/:id/:slot?t=…&v=<rev>[.<imgV>]` | card thumbnails, sheet images, the new-tab link, Save/Download (§4) |
| `/board/img/:resultId/1?t=…` (no `v`) | picker "VLR results" tiles |
| `/board/video/:id?t=…&v=<rev>` | clip drafts only (`hasVideo`) |
| `/board/lib/logo/team/<name>?t=…` | picker team tiles; the name is `library.teams[].name`, URL-encoded |
| `/board/lib/plate/event/<name>?t=…` | picker tournament tiles |
| `/board/lib/stock/<key>?t=…` | picker stock tiles |
| `/board/lib/player/<typed name>/<photo id>?t=…` | picker player tiles. The **photo id is not URL-encoded** |

The board builds these URLs like this:
```ts
const v = rev ? `&v=${rev}${imgV ? `.${imgV}` : ""}` : "";            // rev 0/undefined → no cache-buster at all
return `${base()}/board/img/${id}/${slot}?t=${encodeURIComponent(token)}${v}`;
```

The endpoint list in CLAUDE.md misses six routes:
- `/board/lib/logo/team`
- `/board/lib/plate/event`
- the player photo thumbnail
- the three `/board/draft/:id/{photo,newphoto,pick}/:slot` routes

The full set is 24 JSON routes (23 called) plus 7 media URL forms.

---

## 2. Draft object

`Draft` appears in feed `drafts[]`, results `recent[]` and `ActionResult.draft`. **Req** means the UI throws without it.

| Field | Type | Where the UI uses it | What the UI assumes |
|---|---|---|---|
| `id` | int | **Req.** React keys, action and image URLs, "#id" in the sheet header, download names, `?draft=` | unique and stable |
| `storyId` | int | **Req.** The open sheet follows the highest `rev` with this storyId (§2.7); `?story=` | only revisions of one post share it |
| `rev` | int ≥ 1 | **Req.** "r2" on card and sheet when > 1; the sheet remounts on `${id}-${rev}`, dropping unsaved edits; cache-buster `v=<rev>` | +1 only for a new revision (redraw, rewrite, story update). Never for edits, alts, quote switches or photo swaps |
| `kind` | `"new" \| "update" \| "edit"` | tags "Update" and "Edit"; any value other than `"new"` also renders the card's tag row | not the triage's news kind |
| `status` | string | unused | free for the desk |
| `column` | `"unsorted" \| "scheduled" \| "posted" \| "held" \| "duplicate" \| "skipped"` | **Req.** Which list the card sits in (§2.1) | an unknown value is dropped silently |
| `inWorkSince` | ISO \| null | unused (no button sends `inwork`/`unwork`) | null |
| `category` | string | filter chips, Priority half-life, day plan, Meta "Category" | the board's vocabulary (§2.4) |
| `rumor` | bool | amber RUMOR tag on card and sheet, unless `label === "RUMOR"` | |
| `score` | number | Meta "Score"; Priority boost `1 + max(0, score − 6) × 0.25` | **0–10** (Tier 2 and Settings also say "out of 10") |
| `label` | string | tag on card and sheet: BREAKING red, RUMOR amber, OFFICIAL blue, RESULT green, anything else neutral, `""` hidden | |
| `format` | `"card" \| "two_image" \| "result" \| string` | **Req** (Meta calls `format.replace("_"," ")`). `result`: "VLR result" stands in for the source count when `sources` is empty, and there is no "New photo 1". `card`: picker hint for image 1 ("A player or team photo keeps the card text…") | |
| `title` | string | card heading and sheet heading: `title \|\| headline` | |
| `headline` | string | fallback heading. In the sheet it also shows under the title when it adds words the title lacks (a leading `[TAG] ` is ignored for the comparison). Day-plan rows show `(caption \|\| headline).split("\n")[0]` | must be a string when `caption` is `""`, or the day plan throws |
| `top`, `strip` | string | unused. Alex's desk baked them into the card image | `""` |
| `caption` | string | card preview (newlines collapsed, 2–3 lines); the "Post" field with its X counter; Copy caption; quote detection (§2.5); day-plan rows | stored verbatim (§2.3) |
| `captionAlts` | string[] (0–2) | options 1/2/3 = `[caption, ...captionAlts]`, deduped, blanks dropped, max 3. "Get 3 captions" shows only while it is empty | swap rule (§2.3) |
| `quoteMode` | `"full" \| "trim" \| ""` | quote posts only: `""` shows a "Trim quote" button, otherwise a Trimmed/Full switch | |
| `quoteTrimmable` | bool | a trimmed version exists. `false` counts the post in the board's "Trim quotes (N)" button | |
| `sourceReply` | string | "Source reply" field with an Include box (no counter) | |
| `marketLine` | string | "Market reply" field with counter and Include box | |
| `marketTitle` | string | label of the link under Market reply: the text after the last `": "` | |
| `marketUrl` | string | that link's href; `""` hides the link | full https URL |
| `marketSlug` | string? | picker Market tab: shows the "Odds card for this post's market" button when set | `""` unless odds cards exist |
| `include` | `{source, market}`? | the two Include boxes | missing → defaults (§2.3) |
| `holdReason` | string | sheet "Hold reason" note in **any** column; the card shows it only in `held`. A leading `held: ` is stripped. Non-empty keeps the draft out of day-plan suggestions | `""` unless held |
| `photoSubject`, `secondSubject` | string | Meta "Photo: A + B"; Players tab chips; day-plan "one post per person" keys (lowercased; `""`, cs2, valve, steam and faceit are ignored); day-plan rows show `photoSubject \|\| category` | people or teams, not logos |
| `expiresWith`, `expiresAt` | string?, ISO \| null? | "⏰ BEFORE <expiresAt, or the match name>" tag; ×100 Priority until `expiresAt`; the day plan puts it first, never within 5 min of `expiresAt`. The tooltip promises it is "Pulled automatically at the start" | predictions only; else `""`/null |
| `sources[]` | `{who, lane, url, aggregator}[]` | **Req.** Card: up to 4 lane icons and "N sources". Sheet: "Sources" list (icon, who, Aggregator tag, url). Also drives the composer (§2.6), Listen (§2.5), the Results page "Bad game card" (needs a VLR match url) and the day plan (podcast/twitch `who` = a "show") | lanes with icons: telegram, x, rss, reddit, weibo, twitch, podcast, chat, manual. Anything else gets a globe |
| `createdAt` | ISO | **Req.** card age, newest-first order, Meta "Drafted", age fallback, composer | |
| `sourcePostedAt` | ISO \| null | Meta "Source posted"; age for Priority and the day plan's max age (24 h, or 72 h for stat/stats/meme) | |
| `detectedAt` | ISO \| null | Meta "Detected" | |
| `posting` | `{via, status, at, url} \| null` | §2.2. `via` and `url` are unused | |
| `hasImages` | bool | thumbnails and sheet images. `false` → "No images rendered for this draft", and no Download buttons | true once image 1 exists |
| `hasVideo` | bool? | clip post: the video replaces the images, and image actions are hidden | |
| `imgV` | string? | cache-buster suffix, `v=<rev>.<imgV>` | **change it on every image change** |
| `imgMsg` | string? | red line under the New photo buttons | e.g. "No unused photos of X left" |
| `expected` | `{views, tier: "high" \| "medium" \| "low", why: string[], basis}` \| null? | card tag "~4.6K" (flame when high); tooltip `why.join("; ")`. The "Most views" sort appears only when some draft has it. Priority uses `views` | `why` must be an array. null when ranking is off |
| `typicalViews` | number \| null? | Priority fallback: `expected.views ?? typicalViews ?? 500` | |
| `auto` | `{at, reasons: string[]}` \| null? | blue "AUTO" tag, tooltip = reasons | `reasons` must be an array |
| `tier2` | string \| null? | amber "⚑ TIER 2" tag, tooltip = event name | |

### 2.1 Columns
- `unsorted` is labelled "Board": the desktop main grid and the phone's first tab. The sidebar badge is `counts.unsorted`.
- `scheduled` is the desktop's right-hand column, sorted by `posting.at`, soonest first.
- `posted`, `held`, `duplicate` ("Duplicates"/"Dupes") and `skipped` are tabs.
- Every list runs newest `createdAt` first. "Priority" and "Most views" re-sort only `unsorted` and `held`.
- Tab badges show `counts[col]` while the filter is All, else the visible count. So `counts` must describe the same drafts as `drafts`.
- **Past-due rule:** a scheduled draft whose time passed more than 3 min ago is shown under Posted, whatever the desk says:
  `d.column === "scheduled" && ts(d.posting?.at) > 0 && ts(d.posting?.at) < now - 3 * 60_000`.
- The feed is the only source for all six lists. Return every column for the `days` window, and keep future-scheduled drafts even when they are older than that.

### 2.2 Posting lifecycle
| `posting.status` | What the UI shows |
|---|---|
| `scheduled` | tag "Scheduled 6:00 PM (in 1h 8m)"; an Unschedule button replaces Schedule; counted in that hour of the day strip |
| `publishing` | spinner tag "Publishing" |
| `posted` | "Live on X" |
| `unscheduled` | no tag |

- "Live" means `status === "posted" || column === "posted"`. A live draft has Schedule, Post now, the Include boxes, "Get 3 captions", the quote switch and "Tell the desk what to change" disabled or hidden.
- Any non-null `posting` keeps a draft out of day-plan suggestions. So **unschedule must set `posting: null`**.
- Keep `column` and `posting` consistent: status scheduled ⇔ column `scheduled`.

### 2.3 Captions and replies
- **Save sends only the changed fields.** A field shows "Edited", and the Save button stays, while the typed text ≠ `draft[field]`. So **store exactly what was sent**: no trim, no normalising. Otherwise an edit never looks saved, and a second Save goes out.
- **Swap rule.** `swapCaption` mirrors the server, and the server must do the same. If the saved caption equals one of `captionAlts`, that alternative becomes the caption and the old caption takes its slot (blanks dropped). Otherwise `captionAlts` is unchanged.
- **Include defaults** for drafts without `include`:
  ```ts
  source: d.include?.source ?? !!d.sourceReply?.trim(),
  market: d.include?.market ?? !!d.marketLine?.trim(),
  ```
  - A box is disabled while its field is empty.
  - The Settings switch `linksOff` says "Every post's link box shows unticked". While it is on, the desk sends `include.market: false`.
- **X counter.** `X_LIMIT = 25_000`, which assumes X Premium (Alex's @PolymarketCS2). Links count 23 and emoji/CJK count 2. Bare `polymarket.com/...` without a scheme counts letter by letter.

### 2.4 Category vocabulary
- **Filters:**

  | Filter | Categories |
  |---|---|
  | News | roster, official, drama, update, other, market |
  | Quotes | quote |
  | Results | result, schedule |
  | Stats | stat, stats, meme |
  | Clips | clip |

  Any other value shows only under All.
- **Priority half-life (hours):**

  | Hours | Categories |
  |---|---|
  | 3 | roster, official, drama, update, result, schedule, market |
  | 4 | other, clip |
  | 12 | quote, stat, stats |
  | 24 | meme |
  | 6 | anything else |

- **Day plan** (client-side) proposes only drafts that are `unsorted`, not held, without `posting`, and either keep (quote, stat, stats, meme) or are predictions.

### 2.5 Quote posts
```ts
const hasQuote = /\n\s*\n"[\s\S]{20,}"/.test(draft.caption ?? "");   // blank line, then 20+ chars in STRAIGHT double quotes
```
- Only when this matches does the board show the Listen button and the Trimmed/Full switch.
- Only then does it count the post (`unsorted`/`held` and `!quoteTrimmable`) in the header's "Trim quotes (N)".
- Curly quotes `“ ”` make it an ordinary post.
- **Listen** reads `sources[].url`, not `sourceReply`. It needs one of these:
  - a youtube.com or youtu.be URL carrying `t=<digits>` (`watch?v=ID&t=3048s` works)
  - `twitch.tv/videos/<id>?t=1h2m3s` (`t=123s` works too)

  It plays from 3 s earlier.

### 2.6 Composer
```ts
drafts.filter((d) => Date.parse(d.createdAt) >= composing.since - 5000 && d.sources.some((x) => x.lane === "manual"))
```
- `since` is the browser clock when the POST returned.
- The composed draft can land in any column.
- **It must carry a `sources` entry with `lane: "manual"`**, even when the input was a tweet URL.
- The board gives up after 6 min with "No post after 6 minutes. Check Held, or send it again."

### 2.7 Revisions
```ts
drafts.filter((d) => d.storyId === selected.storyId).sort((a, b) => b.rev - a.rev)[0]   // the board page's open sheet
```
- Either update the row in place (same `id`, rev+1), or insert a new row (same `storyId`, rev+1) and drop the old row from the feed. Without the drop, both cards show.
- In place is simpler: the Results page's sheet follows `id` only.
- **Never let a duplicate or another post share `storyId`.** With equal `rev`, whichever comes first in the feed opens instead of the card that was clicked.
- `ActionResult.draft` is merged into the entry with the **requested** id, so never return another draft there.

---

## 3. Actions: `POST /board/draft/:id`

```ts
const run = (body, done) => act.mutateAsync(body).then((res) => {
  if (res.pending && body.action === "alts") return true;
  if (res.pending) toast.success("Queued. The card updates in a few minutes.");
  else if (done) toast.success(done);
  return true;
}, () => false);   // on error: toast.error(<error>) and the optimistic patch is rolled back
```

Around every action:
- Only `posted`, `skip`, `restore` and `edit` are applied optimistically.
- On a 2xx, `res.draft` (if present) is merged into the feed and results entry with that id.
- Then feed and results are refetched.
- `ok` and `error` in a 2xx body are ignored: the HTTP status decides.

| Button (where) | Body | Optimistic | Desk should return | UI next |
|---|---|---|---|---|
| Save edit(s) (sheet bar) | `{action:"edit", caption?, sourceReply?, marketLine?}`, changed fields only | fields, plus the caption swap | `{ok:true, draft}` | "Saved" |
| Include box | `{action:"edit", include:{source:bool}}` or `{action:"edit", include:{market:bool}}` | `include` merged | `{ok:true, draft}` | "Source reply goes out with the post" / "Market reply left out" etc. |
| Caption 1/2/3 | no request: fills the field, and Save sends `edit` | | | |
| Get 3 captions (no alts yet, not live) | `{action:"alts"}` | — | `{ok:true, pending:true}`; a later feed poll brings 2 `captionAlts` | "Writing 2 more captions. They show up here in about 2 minutes."; button "Captions on the way (about 2 min)" |
| Trim quote (`quoteMode` `""`) | `{action:"quote"}` | — | `{ok:true, pending:true}` | "Trimming the quote. It updates here in about 2 minutes." |
| Trimmed / Full | `{action:"quote", mode:"trim" \| "full"}` (asks first when the caption has an unsaved edit) | — | `{ok:true, draft}` **with the new `caption` and `quoteMode`**: the field is set from `res.draft.caption`, and without it the old text stays as an unsaved edit. No trimmed version yet → `{pending:true}` | the field updates |
| Tell the desk what to change → Send | `{action:"redraw", note}` | — | `{ok:true, pending:true}` | "Queued. The card updates in a few minutes." and `Rewriting: "<note>"`; the sheet jumps to the new rev when it lands |
| Redraw → Queue redraw | `{action:"redraw"}`, or with `note` | — | same | "Redraw queued. New revision in 2 to 4 minutes." (the Queued toast when pending) |
| Mark posted (off in posted) | `{action:"posted"}` | column `posted` | `{ok:true, draft?}` | "Marked as posted" |
| Skip | `{action:"skip"}` | column `skipped` | same | "Skipped" |
| Restore (posted, skipped and duplicate only; held has no Restore) | `{action:"restore"}` | column `unsorted` | same | "Restored to Unsorted" |
| Schedule → time panel | if dirty, `edit` first; then `{action:"schedule", at}`. `at` is at least now + 60 s: +1h, +3h, Tomorrow 9 AM, the next 12/6/9 PM, or a custom 12-hour time, all Belgrade | — | `{ok:true, draft}` with column `scheduled` and `posting {status:"scheduled", at}` | "Scheduled for <time>"; the panel closes |
| Unschedule (when scheduled) | `{action:"unschedule"}` | — | `{ok:true, draft}` with `posting:null` and column `unsorted` | "Unscheduled" |
| Post now → Confirm post | if dirty, `edit` first; then `{action:"post_now"}` | — | `{ok:true, draft}`, scheduled about 1 min out ("X blocks instant API posts with links") | "Going out in about a minute"; a 4xx shows the error and keeps the panel open |
| Day plan "Schedule N" | `{action:"schedule", at}` per draft, one after another, via `api.act` **not** the hook | none, and **no refetch**: the board updates on the next 20 s poll | any 2xx | per failure "#id: <error>"; then "N posts scheduled." |
| — | `inwork`, `unwork` | typed, but no button sends them | | |

What the desk must handle:
- Skip, Mark posted, Post now and Redraw are offered on scheduled drafts, and the UI does **not** unschedule first. The desk cancels or replaces the pending schedule itself.
- Edits to a scheduled draft are allowed. Publish whatever the draft says at publish time.
- The optimistic Restore changes only `column`. If the desk also keeps `posting.status: "posted"`, the draft still counts as live and stays locked. Clear `posting` if Restore should unlock it.

---

## 4. Images and media

**How the URLs are used (§1d):**
1. **`<img src>`.** Card thumbnails are 46–52 px wide; the sheet shows two columns of about 170–290 px; picker tiles too. No element sets `crossOrigin`. `onError` hides a card thumbnail or sheet slot, which is how image 2 can 404 for one-image formats. Picker tiles have no `onError`, so a 404 shows a broken-image icon.
2. **`<a href={imageUrl} target="_blank">`** wraps each sheet image.
3. **`fetch(imageUrl)`** in `mediaFiles()`. It is a plain GET with no headers, so no preflight:
   ```ts
   const r = await fetch(imageUrl(draft.id, slot, draft.rev, draft.imgV));
   if (r.ok && (r.headers.get("content-type") ?? "").startsWith("image/"))
     out.push(new File([await r.blob()], `polycs-${draft.id}-${slot}.png`, { type: "image/png" }));
   ```
   - Both slots are fetched every time a sheet opens. That primes "Save both images": phones get `navigator.share({files})`, desktops two downloads.
   - "Download image N" runs the same fetch.
   - Files are always named `.png` and typed `image/png`, whatever the bytes are.
4. **Video.**
   - `<video src="…#t=0.1" preload="metadata">` is the card poster and the sheet player.
   - `<a href download target=_blank>`: cross-origin, so the browser ignores `download` and opens a tab.
   - `fetch()` of the whole mp4 when a clip sheet opens ("Save video").
   - Safari needs Range/206 support.
5. **No canvas, no image clipboard.** Nothing draws to a canvas, calls `createImageBitmap`, or writes images to the clipboard. The only clipboard use is `navigator.clipboard.writeText` for captions and replies.

**Sizes and aspect:**
- Draft images sit in **5:7 portrait** boxes with `object-cover` (centre crop). The clip thumbnail is 60–68 px. The sheet video is `object-contain`, any aspect.
- One URL serves the thumbnail, the sheet, the new tab and the download. **There is no thumbnail variant.**
- Picker tiles:

  | Tiles | Shape |
  |---|---|
  | team logos | square, `object-contain` with padding (transparent PNGs fine) |
  | stock | square, `object-cover` |
  | events, results, player photos | 5:7, `object-cover` |

**Does a `302` from `/board/img` (or `/board/video`) to a CDN work?**
- **Display** (`<img>`, `<video>`, new-tab links) works. No CORS is involved.
- **Save/Download** (`fetch`) works only if all four of these hold:
  1. The desk's 302 itself carries `Access-Control-Allow-Origin: *`. Browsers CORS-check the redirect response.
  2. The CDN's 200 carries `Access-Control-Allow-Origin: *`. After a cross-origin redirect the browser sends `Origin: null`, so a CDN that only echoes allow-listed origins fails.
  3. The CDN's `Content-Type` starts with `image/`.
  4. The redirect target changes whenever the slot's image changes. Flickr sends `cache-control: public, max-age=31536000`.

  For video, the final host must also serve Range requests.
- **Flickr passes 2–4.** Checked 13 Dec 2026 from George's Mac: `live.staticflickr.com/65535/…_k.jpg` with `Origin: null` → 200, `content-type: image/jpeg`, `access-control-allow-origin: *`. So a Flickr redirect works once the desk adds `Access-Control-Allow-Origin` to its own 302.
- **What breaks if 1 or 2 fails.** Display is fine. "Save image(s)" / "Save video" → toast "Nothing to save yet". "Download image N" → "Download failed". If 3 fails, the image is silently skipped → "Nothing to save yet" / "No image N".
- **Off even when it works:**
  - Flickr bytes are JPEG but get saved as `polycs-<id>-<slot>.png`, typed `image/png`. Board fix: take the type and extension from the response.
  - The 5:7 crop is CSS only. The downloaded file is the raw Flickr photo (3:2 or 2:3), not a 5:7 card, so what George posts is not what the board showed.
- **Flickr sizes.** `_k` and `_h` use their own secret. Swapping the suffix on a `_k` URL (to `_c`, `_b`, `_z`, `_h` or none) returns **410 Gone**; this was checked. Store `url_k` and `url_c` separately from the API extras.
- **Thumbnails.** The board asks `/board/img/:id/:slot` for 46 px card thumbnails too, so the desk cannot send `_c` there. Serve the full image. A smaller thumbnail needs a board change, e.g. `&s=thumb` from `Thumb` in `draft-card.tsx`.
- **When to set `hasImages`.** The sheet remembers a failed slot until it is reopened. Set `hasImages: true` only once image 1 can be served.

---

## 5. Image picker

"Change image 1/2" opens it in the sheet; clip drafts don't have it. It loads `/board/library` (stale after 10 min). Each choice sends `POST /board/draft/:id/pick/:slot` with the Pick JSON, and the UI waits for the answer.

| Tab | Data | Sends |
|---|---|---|
| Team logos | `library.teams`, filtered by name or by an exact roster nick. Tile "#rank name", image `/board/lib/logo/team/<name>` | `{kind:"team", name}`, or `{kind:"team", name, mark:"x"}` with "X over it". With text typed: "Logo of "<q>"" sends the same with the free text, and "Team photo of "<q>"" sends `{kind:"teamphoto", name}` |
| Players | `/board/lib/player?name=` (below) | a tile sends `{kind:"player", name, photo:<id>}`; "Next photo of <name>" sends `{kind:"player", name}` |
| Matchup | name suggestions from `library.teams` | "A vs B logos" sends `{kind:"matchup", name:"A vs B"}`; "Map picks image" sends `{kind:"maps", name:<vlr.gg match URL>}` (the desk reads the veto; the UI expects up to ~20 s) |
| VLR results | `library.results` (empty state: "No VLR results in the last 14 days"), image `/board/img/<id>/1` | `{kind:"result", id}` (reuse that result post's image 1) |
| HLTV stats | **hidden for VALORANT** (shown only when the site is HLTV) | `{kind:"stats", name:"nick\|days\|rank\|lan\|asOf"}` |
| Tournaments | `library.events`, image `/board/lib/plate/event/<name>` | `{kind:"event", name}` |
| Stock | `library.stock`, grouped map → logo → skins ("Agents") → game ("VALORANT") → event → misc → others; image `/board/lib/stock/<key>` | `{kind:"stock", name:<key>}` |
| Market | "Odds card for this post's market" when `draft.marketSlug` is set; then a list of `library.markets` (title, `$Nk`) | `{kind:"market", name:<slug>}` |
| VALORANT | — | `{kind:"game", name:"art"}` or `{kind:"game", name:"shot"}` |

- The Pick type also allows `mark: "eliminated" | "defeated"`, but the UI never sends them.
- For image 1 of a `card`, the hint says a player or team photo keeps the card text, while a logo, result or game image "goes in clean".

**`GET /board/lib/player?name=<name>[&find=1]`**
- **What `name` is.** It is whatever was typed, trimmed but not normalised, or a tapped chip. The chips are `photoSubject` and `secondSubject`, so a chip can be a team.
- **When it is called.** One request per keystroke from 2 characters on. `&find=1` is added after "Find more photos", and stays on every later poll and refetch.
- **Response:** `{name, photos: [{g, id, event, frontal}], looking}`.
  - `id` is used as the React key, as a thumbnail path segment, and as `photo` in the pick. It is not URL-encoded, so keep it to `[A-Za-z0-9_-]`; Flickr ids are fine.
  - `event` is the tile caption and alt text.
  - `name`, `g` and `frontal` are **unused**.
- **`looking: true`** puts a spinner on the button ("Finding photos (about 80s)"), and the board asks again every 5 s. Because `find=1` keeps coming, make the search idempotent: don't start a second search while one runs, or right after one finished.
- **An empty list with `looking: false`** shows "No ready photos of <name> yet. Find more photos fills them in about 80 seconds."
- **"Add my photo to <name>'s set"** sends `POST /board/lib/player/<name>/add` with raw JPEG or PNG, then fetches the list again.

---

## 6. Minimal responses for a beta (no screen breaks)

```jsonc
// GET /board/results
{"queue": [], "recent": [], "last": null, "lastPoll": null}
// POST /board/results → 501
{"error": "Result posts are off in this beta."}

// GET /board/tier2
{"stories": [], "results": [], "flagAt": 8}
// POST /board/tier2 → 200; ok:false turns it into an error toast
{"ok": false, "note": "Tier 2 is off in this beta."}

// GET /board/perf?days=7
// `{}` also renders, as "Could not load views: unknown error"
{"summary": {"days": 7, "posts": 0, "counted": 0, "medianViews": 0, "totalViews": 0, "fromDesk": 0,
  "groups": {"category": [], "images": [], "label": [], "hour": [], "speed": [], "imageKinds": [], "source": []},
  "top": [], "bottom": [], "daily": []},
 "playbook": null, "notes": "<stored notes>", "last": null, "ranking": null}
// POST /board/playbook: store notes, then echo them
{"ok": true, "notes": "<notes>", "playbook": null}

// GET /board/dayplan
// Past hours then show red; scheduled drafts still fill hours
{"posts": []}

// POST /board/trimall
{"ok": true, "queued": 0, "waiting": 0}

// GET /board/video/:id → 404 {"error": "No video"}
// Never requested while every draft has hasVideo false/absent

// GET /board/library
// stock: [] or omitted → "No stock images yet", and no /board/lib/stock/* requests
{"teams": [], "events": [], "results": [], "markets": [], "stock": [], "vrs": "", "at": null}

// GET /board/lib/player
{"name": "aspas", "photos": [], "looking": false}

// GET /board/health
{"paused": false, "spentToday": 0, "cap": 10, "spend": [], "pace": null, "xstream": null,
 "lastTick": null, "lanes": [], "errors": []}

// GET /board/sources
{"sources": []}

// GET /board/settings: every key, and lists must be arrays
{"settings": {"linksOff": false, "tierFilter": true, "t2FlagScore": 8, "famousTopN": 20, "famousTeams": [],
  "tier1Events": [], "autoClips": false, "autoResults": false, "teamClips": false, "whales": false,
  "whaleMin": 200000, "whalePayoutMin": 500000, "autoWhales": false, "clipAccounts": [], "organizerAccounts": [],
  "autoMaxPerHour": 0, "autoMaxPerDay": 0, "originality": true, "mapPicks": "off", "schedule": "off",
  "hypeStars": 3, "ranking": false},
 "defaults": {"...": "same keys"}, "vrsFamous": []}

// POST /board/compose when off → 501 {"error": "…"}
// The board shows "Could not start: …"
```

Smallest safe Draft. Every key is shown; optional ones may be dropped where §2 allows:
```json
{"id": 101, "storyId": 101, "rev": 1, "kind": "new", "status": "", "column": "unsorted", "inWorkSince": null,
 "category": "roster", "rumor": false, "score": 7, "label": "", "format": "two_image",
 "top": "", "strip": "", "headline": "", "title": "Fnatic sign Boaster", "caption": "…", "captionAlts": [],
 "quoteMode": "", "quoteTrimmable": false, "sourceReply": "", "marketLine": "", "marketTitle": "", "marketUrl": "",
 "marketSlug": "", "include": {"source": false, "market": false}, "holdReason": "",
 "photoSubject": "Boaster", "secondSubject": "", "expiresWith": "", "expiresAt": null,
 "sources": [{"who": "FNATIC", "lane": "x", "url": "https://x.com/FNATIC/status/1", "aggregator": false}],
 "createdAt": "2026-12-13T10:00:00.000Z", "sourcePostedAt": null, "detectedAt": null, "posting": null,
 "hasImages": true, "hasVideo": false, "imgV": "1", "imgMsg": "", "expected": null, "typicalViews": null,
 "auto": null, "tier2": null}
```

---

## 7. Login

- **Request.** `POST {API_BASE_VAL}/board/login` with `content-type: application/json` and `{"email": "<trimmed>", "password": "<as typed>"}`. It bypasses `request()`, so it sends no Authorization header, and a 401 here does **not** trigger sign-out.
- **Success.** Any 2xx with `{"token": "<opaque string>"}`; other keys are ignored.
- **Failure.** A non-2xx, or a missing `token`, shows `error` in the form, or "Login failed". For rate limits, send `429 {"error": "Too many tries. Wait 15 minutes."}`.
- **Storage.** The token goes in `localStorage["pmcs2-board-token"]` (`TOKEN_KEY`). `AuthProvider` reads it on load and renders nothing auth-dependent until then. The board's other keys are `pt-theme`, `pmb-sort3`, `pmb-filter`, and the legacy `pmcs2-board-game`, which login clears.
- **Use.** The token travels as `Authorization: Bearer` on JSON calls and as `?t=` on media URLs.
- **Sign-out** has three triggers:
  - any 401 from `request()`, polls included
  - the sidebar's Sign out button (desktop)
  - the Sign out button on the Health page (phone)

  Sign-out removes the token and clears the query cache; the Login screen follows, and unsaved edits are lost.
- **What the board lacks.** There is no logout endpoint and no refresh, so an expired token is found by the next poll. A media URL with an expired token is not a sign-out: the image just hides.
- **Login copy.** The page says "Use your PolyTrack login." and "Desk API · live" (§8).

---

## 8. Game-specific code, and pointing the board at our desk

> The base-URL and token parts are history: see the note under §0. The game-specific leftovers still apply.

**How calls are routed today:**
```ts
// src/lib/api.ts
export const API_BASE = import.meta.env["VITE_API_BASE"] || "https://pmcs2-desk.pf-aleksa-aleksic.workers.dev";      // CS
export const API_BASE_VAL = import.meta.env["VITE_API_BASE_VAL"] || "https://pmval-desk.pf-aleksa-aleksic.workers.dev";
export function apiBase(game) { return game === "valorant" ? API_BASE_VAL : API_BASE; }
const TOKEN_KEY = "pmcs2-board-token";
// src/lib/game.ts
export const BOARD_GAME: LiveGame = "valorant";
```
- `AppShell` calls `setApiGame(token ? BOARD_GAME : null)`, and `activeGame = game ?? BOARD_GAME`. `login()` uses `apiBase(BOARD_GAME)`.
- So **every call, login included, goes to `API_BASE_VAL`**. `API_BASE` and `VITE_API_BASE` (CS) are never used at runtime.
- `gameText("valorant")` supplies:
  - site "VLR" and account "PolymarketVAL"
  - the match regex `vlr.gg/<id>/<slug>`
  - stock labels "Agents" and "VALORANT"
  - the `lockup-val-*` logos
- The image picker hides its "HLTV stats" tab by itself.

**Minimum switch, no code change.** Build with `VITE_API_BASE_VAL=https://val-desk.georgegeddes123.workers.dev`.
- Vite inlines the value at **build time**. Put it in `.env.production` (only `*.local` is gitignored) or in the build environment. A runtime var on the board's Worker does nothing.
- For local dev against `wrangler dev`, put `VITE_API_BASE_VAL=http://localhost:8787` in `.env.development.local`.

**Recommended edits:**
1. **`src/lib/api.ts` base URL.** Default `API_BASE_VAL` to our desk, so a build without the env var can never hit Alex's live desk. Make `apiBase()` return it for every game, and delete the `pmcs2-desk` default.
2. **`src/lib/api.ts` token key.** Rename `TOKEN_KEY` to `"val-desk-board-token"`. The old key holds a token from Alex's desk; a new key forces one clean login and never sends Alex's token to ours.
3. **`src/lib/game.test.ts`.** It asserts both default URLs and `/^https:\/\/pmval-desk\./`. Update it. Vitest also loads `VITE_*` from `.env*` files and the environment, so setting the env var alone fails those 2 tests.
4. **Same-origin option, if ever needed.** Change `||` to `??` so `VITE_API_BASE_VAL=""` gives relative `/board/*` URLs, for when the desk is routed under the board's host. That removes CORS.

**Hard-coded Alex or CS leftovers:**

| File | Leftover | Change |
|---|---|---|
| `src/lib/game.ts` | `LOBBY_URL = "https://socials.polymarketesports.com"`, Alex's lobby, behind the Home button in `app-shell.tsx`; `GameContext` default `"cs"`; the placeholder games; `GAME_KEY` | |
| `src/lib/board.ts` | `TZ = "Europe/Belgrade"` (Alex's zone): scheduling, day strip and every date | George's zone |
| | `X_LIMIT = 25_000` ("@PolymarketCS2 is X Premium") | check @PolymarketVAL; 280 if no Premium |
| | `NOT_PEOPLE` = `cs2/valve/steam/faceit` | VALORANT non-people subjects |
| `src/routes/tier2.tsx` | heading "HLTV results" | `${gameText(game).site} results` |
| `src/routes/settings.tsx` | "Famous = VRS top" + `vrsFamous`; "HLTV stars for hype" ("Spirit vs MOUZ had 4…"); "IEM, BLAST, PGL"; "NAVI, Vitality, FURIA"; "PGL, BLAST, ESL, HLTV"; "Stake Ranked, Tesla Cup"; "CS: goes out on X…"; the "Typefully … Telegram card" note | |
| `src/components/board/login.tsx` | "Use your PolyTrack login.", "Desk API · live" | |
| `src/components/board/post-sheet.tsx` | `polycs-` file names; "Schedule · Belgrade time"; donk/ZywOo placeholder | |
| `src/routes/index.tsx` | composer placeholder "focus on donk" | |
| `src/routes/views.tsx` | "Time (Belgrade)" | |
| `src/components/board/landing.tsx` + `public/landing/*` | dead: never imported; `gameClip`/`gamePoster` in `game.ts` only serve it | delete |
| `README.md`, `CLAUDE.md` | Alex's desk URL; "Ask Alex"; incomplete endpoint list | |

---

## 9. Against `docs/DESIGN.md` (beta): what the desk must get right

1. **`score` is 0–10 on the board.** A 0–100 triage score is shown as "Score 70" and multiplies Priority by ~17. Send `round(score/10)`.
2. **`kind` is `new`, `update` or `edit`.** Do not put the triage's news kind there.
3. **`category` must use §2.4.** Otherwise the filters, Priority and the day plan misfile it.
4. **`label`** colours only BREAKING, RUMOR, OFFICIAL and RESULT. NEW, REPORT, LEAK and QUOTE show grey.
5. **Duplicates need their own `storyId`.** A duplicate that shares the original's story can open in place of the clicked card (§2.7). Link it to the original some other way.
6. **Composer drafts need a `sources` entry with `lane:"manual"`**, even when the input was a tweet URL (§2.6). Otherwise the board never opens the draft, and says "No post after 6 minutes" after 6 minutes.
   - `ctx.waitUntil` is capped at about 30 s after the response. If drafting plus photos can take longer, hand it to the next tick; the board waits up to 6 min.
7. **Quotes lane:**
   - Building `vod + "?t=<at>s"` breaks YouTube `watch?v=` links. Set `t` with `URL.searchParams`.
   - Listen reads `sources[]`, so add the timestamped VOD there too, with lane `podcast` or `twitch`.
   - The quote UI exists only if the card text matches §2.5.
   - With `quoteTrimmable:false`, every such card feeds "Trim quotes (N)" and offers "Trimmed". Either answer `{pending:true}` and trim, or have the board hide both.
8. **Scheduled drafts show as Posted once their time is 3 minutes past** (§2.1), and nothing auto-posts in the beta. George would see unposted drafts under Posted.
   - Fix on the board: drop that rule, or show "due".
   - Or fix on the desk: move them back to `unsorted` when due.
   - `post_now` returning 400 is fine; the error is shown.
9. **The picker requests routes DESIGN doesn't list:**
   - `/board/lib/logo/team/<name>` serves every team tile. Redirect it to `roster_teams.logo_url`, or the tiles show broken images.
   - `/board/lib/plate/event/<name>` is never called while `events` is empty.
   - Team tiles need a numeric `rank` and a unique `key`.
   - Non-beta pick kinds answer 400 with `{error}`, which shows as a toast. Hiding the dead tabs is a board change.
10. **Images (§4):**
    - Add `Access-Control-Allow-Origin` to the 302.
    - Serve the full `_k` for `/board/img`; there is no thumbnail call.
    - Bump `imgV` on `newphoto`, `pick` and uploads.
    - There is no canvas use.
    - Downloads arrive as `.png` names holding JPEG bytes, in the raw Flickr aspect rather than 5:7.
11. **Health.** `lastTick.minute` must be epoch minutes. If it is missing, the tile shows "never". Seconds or milliseconds give a far-future time, so the tile says "just now" and never turns orange.
12. **Sources.** Use the handle as `label`, and put `tier` in `priority`. Send `lang: ""`: null shows blank but makes the row match a search for "null".
13. **Every write response:**
    - `quote {mode}` must return `draft.caption`.
    - `POST /board/sources` must echo `on`.
    - Store `edit` text verbatim.
    - Unschedule sets `posting: null`.
    - Keep drafts' `id` and `storyId` integers.
