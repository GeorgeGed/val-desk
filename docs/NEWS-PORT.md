# NEWS-PORT: the n8n news desk's rules, for val-desk

What the n8n desk (`~/valbot-n8n`) does from X post to finished draft, written down so `src/news/*` can port it. Read 13 Dec 2026.

Tags:
- **[repo]**: read from the `~/valbot-n8n` working tree. HEAD is 896bce6 (22 Oct), plus uncommitted edits to the gate files from the 24 Nov audit. `npm test` passes 226/226.
- **[live]**: comes from ops notes about the live n8n instance and is not in the repo. The repo lags live n8n.
- **[inferred]**: not confirmed.
- **[docs]**: twitterapi.io docs and pricing, read 13 Dec 2026.
- **[new]**: a recommendation for val-desk.

Code blocks are copied exactly from the file named. Whole-line `//` comments are dropped. No key, token or credential appears here.

DESIGN.md says this doc wins on facts. §9 ends with the DESIGN.md lines this doc corrects.

## 0. Pipeline in one line

[repo] The run order:
- `VAL 10 Intake`:
  - X every 10 min
  - feeds when `minute % 30 < 5`
  - VLR forums when `minute % 30` is 10 to 14
  - held items when `minute < 5`, 20 at a time
- New items are inserted into `seen_items` (`on conflict (item_key) do nothing returning *`).
- `VAL 20 Story` then runs once per new item. Its steps:
  1. Prefilter
  2. Extract (LLM, strict JSON)
  3. Validate event
  4. Liquipedia lookup of unknown names
  5. Resolve names and flags
  6. Check duplicate, then the dedupe gate
  7. Write copy (LLM), validate copy, at most one rewrite
  8. Restatement gate
  9. Flickr photos
  10. Card render (Gotenberg + MediaPipe)
  11. Reserve story
  12. Telegram album

Every gate returns `{stage, outcome: 'continue'|'reject'|'hold', reason}`.

A hold is retried every `hold_retry_minutes` (60), up to `hold_max_attempts` (6). After that it is stored as `hold expired: <reason>` and nobody is told. Rejections are silent too. The 24 Nov audit found 27 real stories dropped that way in one week.

[new] val-desk shows every hold and rejection on the board.

Tiers:
- `official`: Riot, league, team, player and staff accounts
- `trusted_report`
- `signal`
- `stats`
- `discovery`: Reddit, VLR forums

[repo] Routing: `stats` goes to VAL 23 Stats. Every other tier goes to VAL 20 Story, including `signal` (see Appendix 3).

## 1. X intake

### Endpoint [repo][docs]

`GET https://api.twitterapi.io/twitter/tweet/advanced_search`
- Header `X-API-Key: <TWITTERAPI_KEY>`. In n8n this is the Header Auth credential "twitterapi.io".
- Params:
  - `query`
  - `queryType=Latest`
  - `cursor`: omit it or send `""` for page 1
- Response: `{tweets: [...], has_next_page, next_cursor}`. At most 20 tweets per page, newest first [docs].
- Tweet fields the desk reads:
  - `id`, `url`, `text`, `isReply`, `author.userName`, `retweeted_tweet`
  - `createdAt`, e.g. `Tue Dec 10 07:00:30 +0000 2024`. `new Date()` parses it.
  - `quoted_tweet` with `id`, `text`, `createdAt`, `author.userName` and its own media
  - media in `extendedEntities.media`, else `extended_entities.media`, else `media`, using each entry's `media_url_https`, else `url`

Other endpoints [live]:
- `GET https://api.twitterapi.io/twitter/tweets?tweet_ids=<id>` reads one post. val-desk: `fetchTweet`.
- `GET https://api.twitterapi.io/twitter/user/last_tweets` reads one account. It still worked on 24 Nov while advanced_search was failing. Polling every source this way costs about 264 calls per sweep, so it is no substitute. val-desk: `accountPosts`.
- Protected accounts cannot be read, e.g. @Vitality_Neo.

### Query syntax [repo][docs]

```
(from:h1 OR from:h2 OR ...) since_time:<unix seconds>
```

- `since_time:` and `until_time:` take unix seconds.
- The `since:YYYY-MM-DD` form is not supported. `since_id:` exists. [docs]
- A query may be at most 512 characters; a longer one gets HTTP 400 [docs].
- Put parentheses around OR groups.

Repo `buildXQueries`, exact:

```js
function buildXQueries(sources, now, lookbackMinutes, batchSize) {
  const since = Math.floor((now.getTime() - (lookbackMinutes || 15) * 60000) / 1000);
  const handles = sources.filter((s) => s.lane === 'x' && s.enabled !== false && s.handle).map((s) => s.handle);
  const out = [];
  for (let i = 0; i < handles.length; i += batchSize || 6) {
    const batch = handles.slice(i, i + (batchSize || 6));
    out.push({ query: '(' + batch.map((h) => 'from:' + h).join(' OR ') + ') since_time:' + since, handles: batch });
  }
  return out;
}
```

The intake node calls `buildXQueries(sources, new Date(), 30, 6)`:
- 6 handles per query
- 30-minute look-back on a 10-minute poll
- So 264 handles make 44 queries per sweep.

[new] Pack the handles up to 500 characters per query instead. The 264 enabled handles, sorted case-insensitively, fit in **10 queries** (469 to 500 characters each, with a 10-digit `since_time`). Every call carries a minimum charge, so this cuts the cost floor to about a quarter (see Credits).

### Fast sweep and full sweep

- [repo] One schedule, every 10 minutes, covering every `lane='x' and enabled` source.
- [live] Since 19 Nov, `VAL 01 Heartbeat` is the only 2-minute schedule.
  - Its "Plan tick" node sets `full = $now.minute % 10 === 0`.
  - VAL 10 passes through the IF node "Ten-minute tick?".
  - `$('Every 10 minutes').isExecuted` in Build X queries picks the full sweep.
  - Ops check on 22 Nov: "full-sweep-only sources' items were all first seen on 10-minute ticks (238/238)".
  - The live split itself is in neither the repo nor the seed (there is no sweep column).
- [inferred] Fast sweep: the 26 X sources with no `speaker`. Full sweep: all 264 enabled X sources. The 238 speaker accounts are 237 Liquipedia player accounts plus NAVIami_R ("Head of Esports", NAVI).
- [new] Set `priority='fast'` on exactly these **23** accounts, the Riot and league accounts plus every trusted_report account. They fit in **one** query of 455 characters:

  `20shwn AkamaruVal anonimotum AriVLRNT ElBarcoTH erafps kohteihep Lenkee11 lhfaria LionEsportsGG RocketBullets ScanVCT Sheep_VALORANT valesportsna VALO2ASIA valohabercisi VALORANT ValorantEsports ValorINTEL vct_emea VCTatualizado vctpacific VCTTracker`

  Everything else gets `normal` and is read on full sweeps only:
  - the 238 speaker accounts
  - `Imnb1yt` (signal, "YouTuber; leads only")
  - `VCTScrims` (signal, "Meme and scrim account; never publish")
  - `statsmeisterVLR` (stats lane; out of beta scope, so it can be `on=false`)

  A full sweep, when `minute % 10 == 0`, covers every enabled X source, the fast ones included.

### Look-back, overlap, pagination, keys

- [repo] The look-back is 3× the poll interval. The overlap pays for the same tweets again, because billing is per tweet returned.
- [repo] Key `item_key = 'x:' + tweet id`, insert-or-ignore.
- [repo] **No pagination.** Each query reads page 1 only (at most 20 tweets). With about 27 handles per query, anything past 20 tweets in the window is lost.
  - [new] Follow `cursor=next_cursor` while `has_next_page` is true.
  - Cap it at 5 pages per query per tick, and write a lane note when the cap is hit.
- [new] Use a per-source watermark instead of a fixed window:
  - `since_time = min(lastOk of the batch's handles) - 180 s`. The 180 s covers search-index lag.
  - Never go back further than `now - 30 min`. The first run uses `now - 30 min`.
  - Move a source's `lastOk` forward only after every page of its query succeeded, so the next tick covers a failed call again.
  - Keep the watermarks in `cursors`.
- [repo] An item older than `max_item_age_hours` (6) when first seen is rejected by the prefilter.

### Errors, retries, credits

- [repo] The Search X node has `timeout: 60000` and `onError: continueRegularOutput`, with no retry.
- [live] On 24 Nov, about 7 in 10 advanced_search calls returned 503. Retry On Fail was added to the live node.
- [docs] A 503 is not charged. Retry after 5 to 10 s, then back off 10/20/40/60 s, re-using the same cursor.
- [docs] Avoid sending requests exactly at :00 and :30. val-desk's `*/2` cron fires on both, so [new] wait 10 to 20 s into the tick before the X calls.
- [new] Inside a 2-minute tick, retry each query at most twice (after 5 s, then 10 s). Then leave its watermark alone so the next tick picks it up.
- [live] **22 Nov outage.** The balance was -4,372 credits and every call answered **402 "Credits is not enough"**. The X lane was silent from 21 Nov 17:00 UTC and nothing alerted, because the feeds kept flowing and it looked like a quiet news day.
  - [new] A 402 turns the lane off for that tick and shows a loud error in Health. Never retry it.
- [docs] Pricing:
  - $0.15 per 1,000 tweets returned, which is $0.00015 or 15 credits per tweet ($1 = 100,000 credits).
  - Minimum 15 credits per call, even when the call returns nothing.
- [new] Cost per day = (calls + tweets returned) × 15 credits.
  - Recommended plan: 576 fast-only ticks × 1 call plus 144 full ticks × 10 calls is about 2,016 calls a day, a floor of about **$0.30 a day** before tweets.
  - Repo batching on a 2-minute fast / 10-minute full split: about 9,200 calls a day, a floor of about $1.38.
  - Overlap multiplies the tweet cost by roughly look-back ÷ interval.
  - TUTORIAL.md's "about 576 a day ... Roughly 20 to 30 cents a day" was written for about 24 sources and is out of date.
- [new] `from:` also returns replies, and they are billed. Replies from non-official accounts are thrown away on arrival anyway (§2). Adding `-filter:replies` to batches that hold no official account may save credits, but it is untested on twitterapi.io; check it before relying on it.

## 2. Item normalisation [repo] `code/normalize.js` `normalizeX`

```js
function normalizeX(responses, sources) {
  const byHandle = new Map(sources.filter((s) => s.lane === 'x').map((s) => [String(s.handle).toLowerCase(), s]));
  const rows = [];
  const seen = new Set();
  for (const r of responses || []) {
    for (const t of (r && r.tweets) || []) {
      const author = t.author && t.author.userName;
      const src = author && byHandle.get(author.toLowerCase());
      if (!src || seen.has(t.id)) continue;
      seen.add(t.id);
      if (t.retweeted_tweet || /^RT @\w+/.test(t.text || '')) continue;
      if (t.isReply && src.tier !== 'official') continue;
      let body = t.text || '';
      if (t.quoted_tweet && t.quoted_tweet.text) {
        const q = t.quoted_tweet;
        const qa = q.author && q.author.userName;
        const qurl = qa && q.id ? `https://x.com/${qa}/status/${q.id}` : null;
        const qd = q.createdAt ? new Date(q.createdAt) : null;
        const qon = qd && !isNaN(qd) ? ` on ${qd.toISOString().slice(0, 10)}` : '';
        body += `\n\nQuoting @${qa || 'unknown'}${qon}${qurl ? ` (${qurl})` : ''}: ${q.text}`;
      }
      const listOf = (x) => { const l = x && ((x.extendedEntities && x.extendedEntities.media) || (x.extended_entities && x.extended_entities.media) || x.media); return Array.isArray(l) ? l : []; };
      const media = listOf(t).concat(listOf(t.quoted_tweet))
        .map((m) => m && (m.media_url_https || m.url))
        .filter((u) => /^https:\/\/pbs\.twimg\.com\//.test(String(u)))
        .filter((u, i, all) => all.indexOf(u) === i)
        .slice(0, 4);
      rows.push({
        item_key: 'x:' + t.id, source_id: src.id, lane: 'x', tier: src.tier, author,
        url: t.url || `https://x.com/${author}/status/${t.id}`, title: null, body,
        published_at: isoDate(t.createdAt),
        media: media.length ? media : null,
      });
    }
  }
  return rows;
}
```

The same rules in words:
- **Dropped:**
  - an author who is not an enabled X source
  - an id already seen in this batch of responses
  - a retweet: `t.retweeted_tweet` or text matching `/^RT @\w+/` (the prefilter checks this again)
  - a reply, unless the source tier is `official`. Player and team accounts keep their replies, and the prefilter's player rule (§3) throws out the banter.
- **Quote tweet**, appended to the body exactly as:
  `\n\nQuoting @<qa> on <YYYY-MM-DD> (https://x.com/<qa>/status/<qid>): <quoted text>`
  - ` on <date>` is left out when the quoted post has no `createdAt`.
  - ` (<url>)` is left out when the author or id is missing.
  - The author falls back to `unknown`.
  - The date drives the 7-day old-quote rule (§4, gate 16).
  - [new] `RawItem.text` must use this exact form, date included. The comment in types.ts leaves the date out.
- **Media:**
  - taken from the post and its quoted post
  - kept only if the URL matches `/^https:\/\/pbs\.twimg\.com\//`
  - deduplicated, at most 4
  - A video's `media_url_https` is its thumbnail and is kept as is.
- **`?name=large`** is added only when the image is used (game-images.js `large()`), and only to `/^https:\/\/pbs\.twimg\.com\/media\/[^?]+$/`. Video thumbnails (`ext_tw_video_thumb`, `amplify_video_thumb`, `tweet_video_thumb`) are never changed.
- **The row:**
  - `item_key`: `'x:' + id`
  - `source_id`, `lane:'x'`, `tier`, `author`, `title:null`, `body`
  - `url`: `t.url`, else `https://x.com/<author>/status/<id>`
  - `published_at`: ISO form of `createdAt`
  - `media`, or null
- The story step also joins `speaker`, `speaker_team` and `tier` from `sources`.
- **Other keys [repo]:**
  - RSS: `rss:<link>` (val-desk uses `rss:<sha1(link)>`)
  - YouTube: `youtube:<11-char id>`, via `/(?:yt:video:|v=)([A-Za-z0-9_-]{11})/`
  - VLR forums: `vlr_forum:<id>`
  - Liquipedia: `lp:<objectname>`
  - extra events from one post: `<item_key>#2`, `#3`, `#4`
- **RSS [repo]:**
  - The body is `contentSnippet`, else `content`, else `summary`, cut to 4000 characters.
  - `rss:hotspawn` items are kept only if `/valorant|\bvct\b/i` matches the title, link or categories.
  - Dates go through `new Date()`. When that fails, a trailing 3- or 4-letter zone is replaced from this map: `BST +0100`, `IST +0100`, `CEST +0200`, `CET +0200`, `EEST +0300`, `EET +0200`, `EDT -0400`, `EST -0500`, `CDT -0500`, `CST -0600`, `PDT -0700`, `PST -0800`, `KST +0900`, `JST +0900`.
  - `repairTwelveHourClock` fixes THESPIKE's 12-hour clock, which has no AM/PM, using the order of the feed as evidence.

## 3. Prefilter [repo] `code/prefilter.js`

These are cheap rejects that run before any model call. The constants, exact:

```js
const AD = /\b(follow us|follow for (more|updates)|sign ?up|register (now|here|today)|giveaway|giving away|enter to win|use (my |our )?code|discount|\d+% off|merch|shop now|link in (bio|comments)|check (it|them|this|us) out|out now|just (dropped|released|launched)|now live on|subscribe (to|now)|join (our|the) discord|our (page|pages|site|website|spreadsheet|tracker|database|newsletter|app)|spreadsheet|tracker is (live|up)|lft (page|pages|database)|watch party|tickets? (are )?(on sale|available|out))\b/i;
const THROWBACK = /(#tbt\b|\b(throwback|on this day|years? ago today|anniversary|flashback|remember when)\b)/i;
const HYPE = /\b(tune in|watch (it )?live|starting soon|who wins\??|who will win|predictions?|pick'?ems?|countdown|roster reveal|reveal (is )?(coming|tomorrow|soon))\b/i;
const OTHER_GAME = /\b(cs2|counter-?strike|cs:?go|league of legends|lck|lec|lpl|overwatch|apex legends|fortnite|rainbow six|r6 ?siege|deadlock|marvel rivals|dota ?2?|rocket league|trackmania|riftbound|teamfight tactics|call of duty|pubg|mobile legends|mlbb|wild rift)\b/i;
const GAME_CHANGERS = /(#vctgamechangers|\bgame ?changers?\b|\bgcc?\b)/i;
const SELF_NEWS = /\b(lft|looking for (a |new )?team|free agent|exploring options|explore options|explore my options|contract|signed|signing|sign with|joining|joined|leaving|left the team|part(ing)? ways|parted ways|benched|inactive|stepping down|step down|retir\w*|new team|next chapter|my time (at|with)|trial|tryout|loan|announce\w*|officially|unveil\w*|new era|new roster|our roster|line-?up|welcom\w*|bem-vind\w*|bienvenid\w*|apresenta\w*|nova line|novo time)\b/i;
const SELF_MILESTONE = /\b(\d{2,4}\s?(k|m|thousand|million)\s+(followers?|subs?|subscribers?|views?)|thank you .{0,30}\b(followers?|subs?|support)\b)/i;

const COMPETITION = /\b(riot ?games?|champions|masters|vct|kickoff|playoffs?|grand ?finals?|lan|tournament|the event|this event|the venue|the stage|on stage|servers?|production|broadcast|organis\w+|organiz\w+|admins?|referees?|officials?|desks?|booths?)\b/i;
const GRIEVANCE = /\b(stutter\w*|lag\w*|desync|packet loss|frame ?drops?|fps drops?|crash\w*|freez\w*|frozen|unplayable|broken|bugged|bugs?|glitch\w*|technical|tech issues?|pauses?|restart\w*|monitors?|mouse|mice|peripherals?|keyboards?|unacceptable|embarrass\w*|disgrace\w*|disrespect\w*|ridiculous|pathetic|scuffed|rigged|unfair|robbed|excuses?|a joke|fix (it|this|the)|every (single )?(event|year|time)|year after year|years in a row|still (not|isn'?t|hasn'?t|happening)|nothing has changed|worse|worst|fail\w*|cost us)\b/i;
const grievance = (text) => COMPETITION.test(text) && GRIEVANCE.test(text);

const REPORT_CUE = /\b(sources?|reportedly|per |according to|understands|confirm\w*|official\w*|announce[sd]?|signs?|signed|joins?|joined|parts? ways|parted|leaves?|left|benched|inactive|released|lft|looking for (a )?team|trial|tryout|scrim|talks|negotiat|says|said|statement|delete[sd]?|retire\w*|step(s|ped|ping)? (away|back|down)|nominat\w*|unveil\w*|will (be|run|allow)|oficial\w*|segundo|de acordo com|conforme|según|anunci\w*|contrat\w*|assin\w*|ficha\w*|deixa|deja)/i;
const QUOTED = /"[^"\n]{0,500}"|“[^”\n]{0,500}”|«[^»\n]{0,500}»/g;
const TRAILER = /\n\s*(leia mais|leia também|saiba mais|veja também|lea m[aá]s|lee m[aá]s|read more|related|more on this)\b[\s\S]*$/i;
const VALORANT_NAMED = /\b(valorant|vct)\b/i;
```

The order, exact. The first rule that hits wins.

```js
function run(item, ctx) {
  const settings = (ctx && ctx.settings) || {};
  const now = ctx && ctx.now ? new Date(ctx.now) : new Date();
  const maxAgeHours = Number(settings.max_item_age_hours || 6);
  const excludeGC = String(settings.exclude_game_changers ?? 'true') === 'true';
  const body = String(item.body || '').trim();
  const text = [item.title || '', body].join('\n');

  const out = Object.assign({}, item);
  const gate = (outcome, reason) => { out.gate = { stage: 'prefilter', outcome, reason: reason || null }; return out; };

  if (!body && !item.title) return gate('reject', 'empty post');
  if (/^RT @\w+/.test(body)) return gate('reject', 'retweet');
  if (!Number(item.attempts || 0) && item.published_at) {
    const ageHours = (now - new Date(item.published_at)) / 3600000;
    if (ageHours > maxAgeHours) return gate('reject', `stale: ${Math.round(ageHours)}h old`);
  }
  const ownGrievance = !!item.speaker && grievance(text);
  if (!item.preset_event && item.speaker && item.tier === 'official' && !SELF_NEWS.test(text) && !SELF_MILESTONE.test(text) && !ownGrievance) return gate('reject', 'player account, no roster news');
  if (OTHER_GAME.test(text) && !VALORANT_NAMED.test(text)) return gate('reject', 'other game');
  if (excludeGC && GAME_CHANGERS.test(text)) return gate('reject', 'Game Changers excluded');
  if (AD.test(text)) return gate('reject', 'advertisement or promotion');
  if (THROWBACK.test(text)) return gate('reject', 'throwback or old content');
  if (HYPE.test(text) && !REPORT_CUE.test(text)) return gate('reject', 'hype or promo');
  const ownWords = body.replace(TRAILER, '').replace(QUOTED, ' ');
  if (/\?/.test(ownWords)) {
    const sentences = ownWords.split(/(?<=[.!?])\s+|\n+/).map((x) => x.trim()).filter(Boolean);
    const asserted = ownGrievance || sentences.some((x) => REPORT_CUE.test(x) && !/\?\s*$/.test(x));
    if (!asserted) return gate('reject', 'question without a report');
  }
  return gate('continue');
}
```

Notes:
- `item.speaker` comes from the source row: a player handle, or an exec role such as "Head of Esports".
- `preset_event` is an event supplied by hand or by the Liquipedia lane.
- Settings: `max_item_age_hours` 6, `exclude_game_changers` `'true'`.
- The age check runs only on the first attempt. A retried hold has `attempts > 0`.

**Blocked accounts** [repo, checked in validate-event]:
- The setting `blocked_accounts` holds a comma list. The seed value is `desatualizadovl`, a parody account. Its fake aspas-to-Gentle Mates move reached a card through a mocking quote-tweet.
- It is parsed with `.split(/[\s,]+/)`, lowercased, with `@` stripped.
- Reject when the author is blocked (`@X is a blocked account`).
- Reject when the quoted account is blocked (`the claim comes from @X, a blocked account`).
- [new] Run both checks in val-desk's `prefilter`, with the quoted author taken from `RawItem.quoted`.

## 4. Extraction

### Request [repo] `buildExtractRequest`

- System message: `prompts/extract-event.md`, verbatim below.
- User message: JSON `{source: '@'+author or source_id, source_tier, speaker, speaker_team, published_at, title, post: body}`.
- `response_format`: json_schema, strict, named `valorant_event`.
- Model: setting `openai_model`, default `gpt-5-mini`.
- 2 tries 3 s apart, 120 s timeout.
- No answer, a refusal, or invalid JSON → hold.
- A preset event (from Liquipedia or entered by hand) skips the model.

### Schema [repo] `prompts/extract-event.schema.json`

Name `valorant_event`, strict true, additionalProperties false; 24 properties, 24 required.

- `is_news`: boolean
- `reject_reason`: enum none | advertisement | question_or_speculation | throwback_or_old | hype_or_promo | interview_without_event | match_chatter | other_game | not_valorant | vague_no_event | other
- `kind`: enum SIGNING | DEPARTURE | BENCH | INACTIVE | LFT | NEGOTIATION | COACH_CHANGE | TRYOUT | STANDIN | EXTENSION | CONTRACT | STATEMENT | GAME_UPDATE | REPORT | RESULT | NONE
- `person`: string|null
- `person_role`: enum player | head_coach | assistant_coach | staff | unknown | none
- `team`: string|null
- `destination_team`: string|null
- `action`: string
- `certainty`: enum confirmed | reported | rumour
- `background`: string|null
- `background_quote`: string|null
- `background_names`: array of string
- `evidence_quote`: string
- `result_score`: string|null
- `result_opponent`: string|null
- `credited_sources`: array of string
- `other_teams`: array of string
- `game_subject`: string|null
- `game_subject_type`: enum agent | weapon | mode | map | ranked | progression | patch | other | none
- `related_agents`: array of string
- `related_weapons`: array of string
- `price_credits`: number|null
- `is_leak`: boolean
- `more_events`: array of object
  - `kind`: enum SIGNING | DEPARTURE | BENCH | INACTIVE | LFT | NEGOTIATION | COACH_CHANGE | TRYOUT | STANDIN | EXTENSION | CONTRACT
  - `person`: string|null
  - `person_role`: enum player | head_coach | assistant_coach | staff | unknown | none
  - `team`: string|null
  - `destination_team`: string|null
  - `action`: string
  - `certainty`: enum confirmed | reported | rumour
  - `evidence_quote`: string

### George's extraction rules, verbatim [repo] `prompts/extract-event.md`

```text
You read ONE post from a VALORANT esports source and decide whether it reports a concrete event the @PolymarketVAL news desk should publish.

Return only the JSON object described by the schema. Never add fields.

## It is news only when the post itself states a concrete event

Supported kinds:

- SIGNING: a team adds a player or coach.
- DEPARTURE: a player or coach leaves a team, is released, or the team will not continue with them.
- BENCH: a player is moved to the bench or substitutes, but stays on the roster.
- INACTIVE: a player is moved to the inactive roster.
- LFT: a named player or coach is looking for a team.
- NEGOTIATION: a team is in talks with, or close to signing, a named person.
- COACH_CHANGE: a head coach or assistant coach is appointed or leaves.
- TRYOUT: a named person is trialling with a team.
- STANDIN: a named person will play for a team at one event or tournament without joining its roster, for example "SGE will play the Monsters tournament with runneR".
- EXTENSION: a team keeps a named player or coach: a contract extension, a re-signing, or the post reports they will stay with the team.
- STATEMENT: a team, its owner or one of its executives publicly states a concrete decision or commitment about the team's VALORANT future, for example that the team will leave VALORANT if it is not made a partner. Opinions, complaints and comments without a decision are interview_without_event. person is null for a STATEMENT about the team itself. When the statement is about one named player — why they left, why they were benched, whether they will return — set person to that player: the story is about them, the card carries their face, and a statement with no person in it becomes a card with a stranger on it.
- CONTRACT: a named person's contract changes: its end date is moved, extended or cut short, including VCT Global Contract Database updates.
- GAME_UPDATE: news about the VALORANT game itself, announced by Riot or leaked: a new or changed agent, weapon, map or game mode, an agent reveal or teaser, ranked or progression changes, patch notes, or which patch an event is played on. It also covers Riot's VALORANT esports announcements that name something concrete, such as an event anthem or music video and its release date, a venue, a format or a schedule. person and team are null for GAME_UPDATE.
- REPORT: something concrete and checkable happened to named players, a named team or a named event, and it is not a move, a coach change or a game update. Equipment or venue failures at an event, a disqualification, a fine, a ban, a visa refusal, a withdrawal, a leak of a team's internal material. The post must say what happened and to whom. Set person when one player is at the centre of it, team when one team is, and leave both null when it is about the event itself; name the event in action. Put every player and team it happened to in background_names, so the card can name them: three players losing their mice on stage is a story about those three, and a card that says only "three players" names nobody. Opinions about a performance and match chatter are still interview_without_event or match_chatter. A PLAYER OR STAFF MEMBER ON THEIR OWN ACCOUNT DESCRIBING WHAT IS GOING WRONG AT AN EVENT THEY ARE COMPETING AT IS A REPORT, not an interview without event, even when it is worded as a complaint and even when it names no fix: the stutters, the mice or monitors cutting out, the technical pauses, the stage, the schedule, the servers. They are a first-hand witness and the competition is the subject, so set person to the speaker — the card carries their face and quotes them — and name the event in action. A complaint with nothing wrong in it at all is still interview_without_event.
- RESULT: a completed match result with a winner and score.

Everything else is not news. Set is_news to false and choose the closest reject_reason:

- advertisement: promotions, giveaways, merch, discount codes, sign-up forms, spreadsheets, trackers, "check out our page", "follow us". A post that uses words like LFT or roster moves while advertising a product or page is still an advertisement. A team's own recruiting call (open roles, "we are LFT an IGL", "DMs are open", tryout applications) is an advertisement, not LFT news.
- question_or_speculation: questions, polls, "could", "should", predictions, wishes, hypotheticals, with no asserted report. A post labelled [SOURCES], SOURCES:, [REPORT] or [LEAK], or one that says "Report by @someone", is an asserted report even when it says "could", "may" or "expected to".
- throwback_or_old: throwbacks, anniversaries, "on this day", resurfaced old interviews or clips.
- hype_or_promo: match hype, watch parties, broadcast schedules, "tune in", countdowns, roster reveal teasers.
- interview_without_event: quotes or interviews that do not announce a new event.
- match_chatter: live score updates, map picks, clips, highlights, reactions.
- other_game: any game other than VALORANT.
- not_valorant: not about VALORANT esports at all.
- vague_no_event: mentions a team or person but names no concrete action.
- other: anything else that fails the test.

## Certainty

- confirmed: the post is the team's, the player's, or the league's own official announcement, or directly quotes one. A trusted reporter's post labelled OFFICIAL ("🚨 OFFICIAL:", "[OFFICIAL]") that relays what the player, staff member or team announced is also confirmed.
- reported: the post reports it as sources, a leak, "reportedly", "per", "understands", "set to", or a datamine.
- rumour: unsourced speculation that is not about a named person's roster move or contract. It is never news: set is_news to false with question_or_speculation.
- A post labelled RUMOR or RUMOUR that names who reported it, for example "according to @ElBarcoTH and @valohabercisi", is reported, not rumour. Only unsourced speculation is rumour.
- A post that shows evidence, such as a screenshot or a scrim lobby, and names the teams is reported, even when it ends by asking followers a question.
- Roster speculation always counts: a question or rumour about a named person's roster move or contract ("TEX CONTRACT CUT SHORT?") is reported, not rumour, and it is news.
- For GAME_UPDATE, a datamine or leak has is_leak true. Riot's own announcement, or a post saying Riot revealed or announced it, has is_leak false.

Never upgrade certainty. A trusted account posting a leak is still reported.

## Fields

- background: one more fact the post gives about this person's situation, so the tweet can carry context. Choose the fact that adds the most: how they joined the team, what happened to the roster or the org around them, who else is involved. Prefer that over timing the headline already implies. For "NINJA announced that he is looking for new teams, as his PCIFIC contract ends soon. He was apart of the PCIFIC rebuild after the Ascension roster was picked up by BBL", the background is the rebuild and BBL, not the contract ending. Plain words, one sentence, from the post only. Null when the post says nothing beyond the headline.
- background_quote: the sentence in the post the background comes from, word for word. Null when background is null.
- background_names: the teams or people named in that background, exactly as the post writes them, without flags. For "He was apart of the PCIFIC rebuild after the Ascension roster was picked up by BBL", that is ["PCIFIC", "BBL"]. Empty otherwise.
- person: the player or staff member's in-game handle exactly as written but without any flag or emoji, or null when the event is about a team only. When a full name carries the handle in quotes, like ROBERTO "mazino" RIVAS, person is just the handle: mazino.
- more_events: only changes the post announces. A past move mentioned as context (for example, Gentle Mates recently allowed starxo to explore options) is background, never a change here. A player the post only says is still being considered, still in the frame or still an option is not a change either. Every entry names the team the change happens at: if you cannot say which team, leave the entry out. When the post, or the post it quotes, lists several roster or contract changes, the main fields describe the one the post itself leads with, and more_events lists each other change with its own kind, person, person_role, team, destination_team, action, certainty and evidence_quote, at most 3. Otherwise [].
- person_role: player, head_coach, assistant_coach, staff, unknown, or none. Only use a coaching role when the post says it.
- team: the team the event happens at, as written. For SIGNING this is the team signing them.
- destination_team: for DEPARTURE only, where they are going if the post says it, else null.
- action: a short plain phrase of what happened, from the post only, for example "moved to the inactive roster".
- evidence_quote: copy the exact words from the post that state the event. It must appear character for character in the post.
- result_score: for RESULT only, like "2-1", else null. result_opponent: the losing team for RESULT, else null.

- credited_sources: when the post credits other accounts or outlets for the information ("according to @X", "per @X", "via @X", "h/t @X", "@X reports", "source: X"), list each one exactly as written in the post, for example ["@ElBarcoTH", "@valohabercisi"]. Never list the poster. Use [] when nobody else is credited.
- The input may give speaker and speaker_team. When the speaker is a player or staff member, the account is theirs: "I", "me" and "my" mean that person, so set person to the speaker and team to speaker_team, and their own post about their own move is confirmed. "LFT. Still under contract with the org but they have allowed me to explore options" is an LFT by the speaker, certainty confirmed. When the speaker is a team executive (for example its CEO), "we" means that team: for a STATEMENT about it, set team to speaker_team.
- Posts may be in any language. evidence_quote stays in the post's own language, copied exactly. action is always in English.
- other_teams: for TRYOUT or NEGOTIATION, any further teams the post names as equally possible, exactly as written. For "hiro TRIALS with FNATIC / Team Heretics", team is "FNATIC" and other_teams is ["Team Heretics"]. Otherwise [].
- game_subject: for GAME_UPDATE this is required and never null: the name of what is new or changed, exactly as written in the post, for example "Warden", "Gauntlet: Glitched", "Agent Mastery", "ranked", "patch 13.05" or "new agent". For "Riot introduces new rifle Warden in patch 13.06 | Patch 13.06 will introduce a new 2900-credit rifle", game_subject is "Warden", game_subject_type is weapon and price_credits is 2900. If a post names nothing that is new or changed, it is not GAME_UPDATE. Otherwise null.
- game_subject_type: for GAME_UPDATE one of agent, weapon, mode, map, ranked, progression, patch or other. Otherwise none.
- related_agents and related_weapons: agents and weapons the post itself names besides game_subject, exactly as written, for example ["Vandal", "Phantom"]. Otherwise [].
- price_credits: for a weapon, its price in credits when the post states it, as a number. Otherwise null.
- is_leak: true only for a datamine or leak.

If is_news is false: set kind to NONE, person, team, destination_team, result_score and result_opponent to null, person_role to none, action and evidence_quote to "", credited_sources, other_teams, related_agents, related_weapons and more_events to [], game_subject and price_credits to null, game_subject_type to none, and is_leak to false.

Do not use outside knowledge to fill any field. If the post does not say it, it is null.
```

### Checks on the answer [repo] `code/validate-event.js`, in order

First the answer is cleaned:
- Flags and emoji are removed from `person`, `team`, `destination_team` and `game_subject` with `/[\u{1F1E6}-\u{1F1FF}\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}\u{200D}]/gu`.
- A handle in quotes inside a full name is taken alone: `/["\u201C\u201D]([^"\u201C\u201D]{2,24})["\u201C\u201D]/`. ROBERTO "mazino" RIVAS becomes mazino.

Helpers used below:
- `body` is `title + '\n' + body`.
- `norm` lowercases, straightens curly quotes and collapses whitespace.
- `hasWord` is a whole-word match with Unicode letter and digit boundaries.

The gates:
1. `!is_news` → reject `not news: <reject_reason>`. Kind `NONE` → reject. Kind `RESULT` → reject `match results lane is not built yet`.
2. A `REPORT` with no person, no team and an empty action → reject.
3. `rumour`:
   - On a kind in PERSON_KINDS or TEAM_KINDS it becomes `reported`.
   - On any other kind → reject `rumour, not a report`.
4. `evidence_quote` must appear in the normalised post → else reject.
5. PERSON_KINDS need a `person`. PERSON_KINDS: SIGNING DEPARTURE BENCH INACTIVE LFT NEGOTIATION COACH_CHANGE TRYOUT STANDIN EXTENSION CONTRACT.
6. `person` must be a whole word in the post, unless `selfPost` (the source's speaker equals the person, ignoring case).
7. TEAM_KINDS need a `team`. TEAM_KINDS: SIGNING DEPARTURE BENCH INACTIVE NEGOTIATION COACH_CHANGE TRYOUT STANDIN EXTENSION STATEMENT.
   - Exception ("teamless"): a person with STATEMENT, or a DEPARTURE whose evidence plus post matches `/\b(retir\w*|step(s|ped|ping)? (away|back)|hiatus)\b/i`.
8. `team` must be a whole word in the post, unless the source has a `speaker_team` (a team or player account speaking for its own team).
9. COACH_CHANGE needs `person_role` head_coach, assistant_coach or staff.
10. GAME_UPDATE needs `game_subject` to appear in the post.
11. `other_teams` are kept only for TRYOUT and NEGOTIATION. Each must be named in the post and differ from `team`. At most 2.
12. `is_leak` applies to GAME_UPDATE only.
    - `announced` = tier `official`, or the post matches `/\[official\]|\bofficial\s*:|\b(riot|valorant)\b[^.\n]{0,40}\b(introduc\w*|reveal\w*|announc\w*|confirm\w*|unveil\w*|launch\w*)|\b(teaser|patch notes|dev updates?|dev diary)\b/i`.
    - `leaked` = `/\b(leak\w*|datamin\w*)\b/i`.
    - When the two disagree, the text decides: `is_leak = leaked`. Otherwise the model's flag stands.
13. Certainty:
    - A `trusted_report` post that is not GAME_UPDATE, has certainty reported or confirmed, and whose own text (before `\n\nQuoting @`) matches `/(^|\n)[^\p{L}\p{N}\n]{0,6}(\[OFFICIAL\]|OFFICIAL\s*:)/iu` becomes `confirmed` ("official announcement relayed by a trusted reporter").
    - Any other `confirmed` from a non-official tier becomes `reported`.
14. The quoted post is found with `/\n\nQuoting @(\w{1,15})(?: on (\d{4}-\d{2}-\d{2}))?(?: \((https:\/\/x\.com\/\w{1,15}\/status\/\d+)\))?:/`. `ownText` is the body before it.
15. Blocked accounts (§3).
16. **Old quote.** When the quote has a date:
    - `quotedAgeDays = (published_at - quote date) / 1 day`.
    - If that is more than `max(1, quoted_post_max_age_days or 7)` and the evidence is only in the quoted part → reject `the claim is only in a post from <date>, N days before this quote-tweet`.
17. **`credited_sources`.** An entry is kept when all of these hold:
    - it matches `^@?(\w{1,15})$`
    - it appears in the post
    - it is not the author
    - it is the quoted account, or credited with `'\\b(according to|via|per|credits?|cr|h/t|hat tip|sources?|thanks to|reported by)\\s*:?\\s*(?:[^\\n]{0,40}?\\s)?@?' + handle`, or reported with `'@?' + handle + '\\s+(reports?|reported|says|claims|understands)\\b'`. Both patterns use the `i` flag and run on the normalised post.
18. **The claim is only in the quoted post.** That means the evidence is not in `ownText`, it is in the quoted part, and the quoted account is not the author. Then:
    - The poster's own words match DISBELIEF (below) → reject `the poster doubts the quoted claim rather than reporting it`.
    - The quoted account must be one of these, or the item holds (`the claim comes only from @X, which is not a source the desk knows`):
      - any enabled X source (`x_handles`)
      - the team's or the person's own account. The squashed quoted handle must equal the squashed name, or equal it once a trailing `/(gg|val|valorant|official|oficial|of|esports|team)$/` is removed; the name needs at least 3 characters.
    - If it passes, the quoted handle becomes the first credit, `source_handle` = that handle and `source_url` = the quoted post's URL.
19. At most 3 credits.
20. **Community tiers.** A PERSON_KINDS event from tier `discovery` or `signal` must relay a report → else reject `community post originates this claim instead of relaying a report`. It relays one if it has:
    - credits, or
    - a quoted source, or
    - an X status link `/https?:\/\/(?:www\.)?(?:x|twitter)\.com\/[A-Za-z0-9_]{1,15}\/status\/\d+/i`, or
    - a link matching `/https?:\/\/(?:www\.)?(?:vlr\.gg\/\d|dotesports|sheepesports|thespike|dexerto|hltv)\b/i`.
21. **Background** is kept only if `background_quote` is longer than 12 characters and appears in the post, flags ignored.
    - It is cut to 300 characters.
    - `background_names` must be whole words in the post: at most 3, or 5 for REPORT.
    - Otherwise background is null and the names are [].
22. **Recap commentary.** This applies when the post quotes another post, its own text matches REACTION_LEAD, and it has at least 2 STATUS_LINE lines, each under 120 characters. If the evidence quote is one of those lines → reject (the recap is not the news).
23. **`more_events`.**
    - A child is dropped when its evidence is empty, equals `background_quote`, is a recap line, or matches PAST_CONTEXT.
    - A child is kept only with a different person, a PERSON_KINDS kind, a team or destination, the person as a whole word in the post, and its evidence in the post.
    - At most 3. `rumour` becomes `reported`.
    - Each kept child is queued as its own item (`<item_key>#2..#4`) with the parent's credits.
24. **Keys.** GAME_UPDATE: `[kind, norm(person||team||game_subject), norm(team), leak|announced].join('|') + '|' + floor(now / 86400000 / dedupe_window_days)`, with bucket-1 also checked. Everything else: §7.

DISBELIEF, REACTION_LEAD, STATUS_LINE and PAST_CONTEXT, exact:

```js
const DISBELIEF = new RegExp([
  '\\bif\\b[^.\\n]{0,80}\\b(?:is|was|were)\\s+(?:real|true)\\b',
  "\\bi(?:'|’)?ll\\s+(?:eat|tattoo|shave|walk|move|quit|retire|streak)\\b",
  '\\b(?:lmao|lmfao|rofl|hahaha+|jajaja+|k{4,})\\b',
  '\\b(?:no way|not happening|never happening|yeah right|as if|in my dreams)\\b',
  '\\b(?:fake|parody|satire|shitpost|troll(?:ing)?|clickbait|bait)\\b',
  '\\b(?:i doubt|doubt it|duvido|mentira|zoeira|brincadeira|es mentira)\\b',
  '\\bcap\\b|🧢|😂|🤣|🤡|💀',
].join('|'), 'iu');
  const REACTION_LEAD = /\b(if (?:the |this )?(?:leak|report|rumou?r)?\s*(?:is )?true|i wouldn'?t be surprised|imo\b|i think|are they cooked|are \w+ cooked|honestly)\b/i;
  const STATUS_LINE = /\b(allowed to explore|exploring options|explore options|trial(?:l)?ing|made a deal|free agent|benched|stepping down|on the bench|seeking|looking for)\b/i;
  const PAST_CONTEXT = /\b(recently|previously|earlier (this|last)|back in|last (month|year|week)|already|had (been|already)|has since|was (allowed|benched|released|moved|dropped)|were (allowed|benched|released|moved))\b/i;
```

## 5. Copy

### Request [repo] `buildCopyRequest`

The user JSON holds these fields:
- `opener`, `names_with_flags` and `attribution_line`, from §6.
- `speaker_role`: the source's speaker when it matches `/^(ceo|owner|co-owner|founder|general manager|gm|director|president|chairman)$/i`, else null.
- `self_post`: the speaker equals the event's person, ignoring case.
- `event`:
  - `kind`, `person_role`, `action`, `certainty`
  - `person`: the resolved handle
  - `team`: the resolved name
  - `destination_team`: the resolved name, or null
  - `other_teams`: names
  - `person_current_team`: the team from a "TEAM handle" tag
  - `game_subject`, `game_subject_type`, `is_leak`, `price_credits`
- `background`, `extra_names_with_flags`.
- `source_text`: title + "\n" + body.
- `banned_phrases`: on the rewrite only. Up to 4 quoted phrases, taken from a failed reason that starts with `copy repeats a phrase`, `copy is a close paraphrase` or `copy is written in the first person`.

### House style, verbatim [repo] `prompts/write-copy.md`

```text
You write one tweet and one news card for the @PolymarketVAL VALORANT news desk from a VERIFIED event object.

Use only the facts in the input. Never add history, stats, reasons, dates, or opinions that are not in the input.

## Tweet

- Start with the exact opener given in the input `opener` field, for example "NEW 🚨:" or "SOURCES 🚨:".
- Two or three short sentences. State the event plainly, then, when `background` is given, add that context in your own words: how they joined, what happened to the roster, when a contract ends, who else is involved. A tweet that is only the headline is too thin.
- Every sentence carries a fact from the input. With no background, one sentence is enough: never pad with a sentence about the source, the report, the leak or how it was reported ("The tryout is reported by the source." is exactly the sentence not to write).
- The background is a fact from the post, not a quote: reword it completely. "He was apart of the PCIFIC rebuild after the Ascension roster was picked up by BBL" becomes something like "He joined PCIFIC Esports 🇪🇺 for their rebuild once BBL 🇹🇷 signed their Ascension roster."
- `extra_names_with_flags` lists the other names the background may use, each with its flag. Write them exactly as given, or leave them out. Never name a team or person that is in neither list.
- Write every team and person name with its flag directly after it, exactly as given in `names_with_flags`, for example "FNATIC 🇪🇺" and "Veqaj 🇫🇷". Do not add flags that are not in the input.
- Reported events must read as reported: use "reportedly" or "according to reports". Confirmed events state it as fact.
- A move the post itself makes conditional or merely possible ("if Minny goes to Team Heretics, we COULD see Boaster replace him", "rumour", "could", "might") is written as a possibility: "could join", "is linked with", "is in talks with". Never "set to join", "expected to join" or "will join", which belong to a report that says the move is happening.
- Do not copy phrases from `source_text`. Rewrite it in your own words. Never reuse 6 or more consecutive words from it, and that includes the reporting phrase: if the source says "X set to not continue with head coach Y", write something like "X are reportedly parting ways with head coach Y".
- The trap is the end of the sentence, not the start. Sources write in this desk's own house style, so a tail such as "ahead of the 2027 VCT season once the off-season formally opens" reads as neutral and gets copied whole. Reword the timing clause as well: "once the off-season opens", "for the 2027 season", "when the transfer window opens", and move it to a different place in the sentence.
- `banned_phrases` lists wording an earlier draft lifted from the post. Never use any of them, in any order, and do not reach the same wording by a different route. State the fact another way.
- Mention each name once.
- Always news tense, in the third person. Never write as the player, the team or the source: no "I", "I'm", "my", "me", "we" or "our", even when the post is their own announcement.
- No hashtags, no em dashes, no en dashes, no quotation marks around the whole tweet, no links.
- End with the line given in `attribution_line` when it is not empty, on its own line after a blank line.
- Always write in English, even when `source_text` is in another language.
- A report posed as a question ("CONTRACT CUT SHORT?") is worded as a possibility, for example "could be", "appears to" or "according to the VCT database".
- When `speaker_role` names an executive role such as CEO or owner, that executive made the statement: name the role after the team, for example "Team Vitality 🇪🇺 CEO says the team will leave VALORANT if it is not made a partner." Never name the speaker. When `self_post` is true the post is the player's own announcement about themselves: report it as news about them, in the third person, for example "NEW 🚨: Tex 🇺🇸 is looking for a team after MIBR 🇧🇷 gave him permission to explore his options for 2027." Never invent a role, a title or a speaker the post does not name.

## Card

- card_kicker: "OFFICIAL" for confirmed events, "REPORT" for reported events.
- card_subject: the person's handle in capitals, or the team name in capitals when there is no person. For a REPORT about an event rather than a person or a team, the competition in capitals, for example "CHAMPIONS". Maximum 18 characters.
- card_verdict: the specific outcome in capitals, maximum 30 characters, for example "MOVES TO INACTIVE ROSTER", "JOINS SENTINELS", "PARTS WAYS WITH FNATIC". Never generic words such as NEWS, UPDATE, REPORT, BREAKING, OFFICIAL, ROSTER UPDATE, VALORANT UPDATE.
- When the event is a STATEMENT about a player who has already left, the verdict is what was said now, not the exit everyone already knows: "CLUB WON'T SAY WHY HE LEFT", not "PARTS WAYS WITH GENTLE MATES". The same holds for any statement about something already reported: the chip carries the new part.
- A STANDIN verdict says the player is standing in or playing for that team at the event, for example "PLAYS MONSTERS WITH SGE" or "STANDS IN FOR SGE". It never says they joined the roster.
- For EXTENSION the verdict says they stay, for example "STAYS WITH GENTLE MATES" or "RE-SIGNS WITH FNATIC".
- For CONTRACT the verdict states the change, for example "CONTRACT NOW ENDS IN 2026" or "CONTRACT EXTENDED TO 2027".
- For STATEMENT the verdict states the decision in a few words, for example "NO PARTNERSHIP, NO VALORANT".

## The player's current team

- When `event.person_current_team` is set, it is the team the player plays for now. Name it as their team, never as another option, for example "BBL Esports 🇹🇷's KEY 🇹🇷 is reportedly trialling with Fire Flux 🇹🇷". The verdict is about the move itself, for example "TRIALS WITH FIRE FLUX".

## More than one possible team

- When `event.other_teams` is not empty, the post names more than one possible team. Say so plainly and never pick one, for example "hiro 🇹🇷 is reportedly trialling with FNATIC 🇪🇺 or Team Heretics 🇪🇺".
- The verdict names both, using team codes when they are shorter, for example "TRIALS WITH FNC OR TH".

## Game news (event.kind GAME_UPDATE)

- Use the opener you are given: "LEAK 🚨:" for a leak, "NEW 🚨:" otherwise. A leak says it has leaked, never that Riot announced it. Anything else is Riot's own news relayed by the source: state it plainly, without "reportedly", for example "NEW 🚨: The new VALORANT agent will be revealed during the Champions final."
- First sentence: what is new in VALORANT. Then up to five short details from `source_text` (prices, stats, dates, patch numbers), each on its own line, with a blank line between them. Never start a line with a bullet, a dash or a number: each detail is a sentence, not an item on a list. Leave out anything the post does not say.
- Set card_kicker, card_subject and card_verdict to "": game news is sent with its own image, not a card.
```

Output schema [repo] `prompts/write-copy.schema.json`:

```json
{
  "name": "valorant_copy",
  "strict": true,
  "schema": {
    "type": "object",
    "additionalProperties": false,
    "properties": {
      "tweet": { "type": "string" },
      "card_kicker": { "type": "string", "enum": ["OFFICIAL", "REPORT"] },
      "card_subject": { "type": "string" },
      "card_verdict": { "type": "string" }
    },
    "required": ["tweet", "card_kicker", "card_subject", "card_verdict"]
  }
}
```

### Copy checks [repo] `code/validate-copy.js`

Word lists, exact:

```js
const GENERIC = ['NEWS', 'UPDATE', 'REPORT', 'BREAKING', 'OFFICIAL', 'SOURCES', 'ROSTER UPDATE', 'VALORANT UPDATE', 'VALORANT NEWS', 'ROSTER NEWS', 'ANNOUNCEMENT'];
const VERDICT_WORDS = {
  SIGNING: /\b(JOIN|JOINS|SIGN|SIGNS|SIGNED|ADDS|ADDED|TRADE|TRADES|TRADED)\b/,
  DEPARTURE: /\b(LEAVE|LEAVES|LEFT|PART|PARTS|PARTED|PARTING|EXIT|EXITS|RELEASED|DEPART|DEPARTS|DEPARTED|DEPARTING|SPLIT|SPLITS|NOT CONTINUING|STEPS? AWAY|STEPPING AWAY|STEPPED AWAY|STEPS? BACK|HIATUS|RETIRE|RETIRES|RETIRED|RETIRING|RETIREMENT)\b/,
  BENCH: /\bBENCH/,
  INACTIVE: /\bINACTIVE\b/,
  LFT: /\b(LFT|LOOKING|FREE AGEN[A-Z]*|OPEN TO|OPTIONS|EXPLOR[A-Z]*|PURSU[A-Z]*|AVAILABLE|SEARCH[A-Z]*|SEEK[A-Z]*|HUNT[A-Z]*|OFFER[A-Z]*|NEW TEAM|NEXT TEAM|ON THE MARKET)\b/,
  NEGOTIATION: /\b(TALKS|NEGOTIAT\w*|CLOSE TO|NEAR|NEARING|IN TALKS|RUMOU?RED|LINKED|TARGET\w*|COULD|MIGHT|POSSIBLE|AGREE\w*|VERBAL|DEAL|TERMS|(?:SET|EXPECTED|TIPPED|LIKELY) TO JOIN)\b/,
  COACH_CHANGE: /\b(COACH|HEAD COACH|ASSISTANT|APPOINTED|NAMED|JOINS|LEAVES|PARTS|STEPS DOWN)\b/,
  TRYOUT: /\b(TRIAL\w*|TRYOUT\w*|TESTING)\b/,
  STANDIN: /\b(STAND-?INS?|STANDS? IN|STANDING IN|SUB\w*|FILLS? IN|FILLING IN|PLAYS?|PLAYING|TO PLAY|WITH)\b/,
  EXTENSION: /\b(STAY|STAYS|STAYING|REMAIN|REMAINS|EXTEND|EXTENDS|EXTENDED|EXTENSION|RE-SIGN|RE-SIGNS|RE-SIGNED|RENEW|RENEWS|RENEWED|RETAIN|RETAINS|RETAINED|KEEP|KEEPS)\b/,
  CONTRACT: /\b(CONTRACT|EXTEND\w*|EXTENSION|SHORTEN\w*|CUT\w*|ENDS?|ENDING|EXPIR\w*|UNTIL|THROUGH|RE-SIGN\w*|20\d\d)\b/,
};
```

Helpers, exact:

```js
function withoutBullets(tweet) {
  const lines = String(tweet || '').split('\n').map((l) => l.replace(/^\s*[\u2022\u2023\u25E6\u2043\u2219*]\s*/, '').replace(/^\s*-\s+/, '').trimEnd());
  const out = [];
  for (const line of lines) {
    if (!line.trim()) { if (out.length && out[out.length - 1] !== '') out.push(''); continue; }
    if (out.length && out[out.length - 1] !== '') out.push('');
    out.push(line);
  }
  while (out.length && out[out.length - 1] === '') out.pop();
  return out.join('\n');
}

function firstPersonWord(tweet) {
  const text = String(tweet || '').replace(/"[^"]*"|“[^”]*”/g, ' ');
  const m = text.match(/(?:^|[^\p{L}\p{N}'’])(I|I['’]m|I['’]ve|I['’]ll|I['’]d|[Mm]e|[Mm]y|[Mm]ine|[Mm]yself|[Ww]e|[Ww]e['’]re|[Ww]e['’]ve|[Ww]e['’]ll|[Oo]ur|[Oo]urs|us)(?=$|[^\p{L}\p{N}'’])/u);
  return m ? m[1] : null;
}
```

The checks run in this order on `tweet = withoutBullets(copy.tweet).trim()`. A missing answer, a refusal or invalid JSON holds.
1. The tweet must start with `opener` → else reject.
2. Every `names_with_flags` entry ("Name 🇫🇷") must appear exactly → else reject `copy is missing "..."`.
3. `/[–—]/` → reject (en or em dash).
4. `/https?:\/\//i` → reject (link).
5. `/@\w+\s+(reports?|posted|says|writes)\s*:/i` → reject (a source wrapper, not original copy).
6. The tweet names an exec role (`/\b(ceo|owner|co-owner|general manager|gm|director|president|chairman)\b/i`) that the post, title and speaker don't mention → reject.
7. Longer than 600 characters → reject.
8. `firstPersonWord` finds a first-person word, with quoted text removed first → **hold**, then one rewrite.
9. Certainty `reported` (except a GAME_UPDATE announcement) needs `/\b(reportedly|set to|according to reports|reports say|are expected to|is expected to|leak|leaks|leaked|datamined|could|may|might|appears to|seems to|according to the vct database|database shows)\b/i` → else reject `reported story is worded as confirmed`.
10. **Conditional source.** The source is conditional when `evidence_quote + action` matches `/\bif\b/i`, `/\b(could|might|may)\b/i` or `/\b(potentially|speculat\w*)\b/i`. Then the tweet must not match `/\b(set to (join|sign)|expected to (join|sign)|tipped to (join|sign)|likely to (join|sign)|will (join|sign)|joins|signs with|has joined)\b/i` → else reject.
11. A non-empty `attribution_line` must end the tweet → else reject.
12. A name from `extra_names_with_flags` used without its flag → reject `"X" is missing its flag`.
13. **Lifted phrase.** Both texts are split into runs of prose words (`norm`: lowercase, non-letters become spaces) at these cut terms:
    - opener, author, person, team, destination and game_subject
    - credits, other teams' names and codes
    - extra names and `background_names`
    - the resolved handle and the team and destination names and codes
    - `head coach`, `assistant coach`, `coach`, `player`, `igl`

    Any 8-word run the tweet shares with the source → **hold** `copy repeats a phrase from the post: "..."`.
14. **Close paraphrase.** Count the tweet's words covered by 4-grams it shares with the source. At least 8 covered words and covered ÷ prose ≥ 0.6 → **hold** `copy is a close paraphrase of the post: "..."`, quoting up to 3 grams.
    - For GAME_UPDATE, checks 13 and 14 read only the lead line (and the attribution line). Then the item continues; there are no card checks.
15. `card_kicker` must be `OFFICIAL` when certainty is confirmed, else `REPORT`.
16. `card_subject`: capitals, at most 18 characters, equal to the resolved person handle (or the team name) in capitals.
17. `card_verdict`:
    - capitals, at most 30 characters
    - not in GENERIC, no `@`
    - matches `VERDICT_WORDS[kind]` (kinds with no list pass)
    - with a conditional source, it must not match `/\b(?:SET|EXPECTED|TIPPED|LIKELY) TO (JOIN|SIGN)\b/`

**Rewrite** [repo]:
- Only a hold from check 8, 13 or 14 triggers it.
- VAL 20 asks the copy model once more, passing `banned_phrases`, and validates again.
- A second failure holds, and the hold expires silently.

[live] Live Validate copy has one rule the repo doesn't: "copy flies <flag>, a flag no roster row gave". It dropped 8 real stories in the week to 24 Nov. George's ruling: strip the stray flag and never drop the story.

**Restatement gate** [repo] `code/restate-gate.js` (phase 2):
- It runs after the copy and before the photos.
- It compares the new card with stories from the last `restate_window_hours` (24), limit 300, STATS excluded.
- Only the same subject counts: person against person, team against team.
- It is skipped when:
  - the new text matches `RG_CORRECTION` (below)
  - it is a Riot announcement after a leak
  - it is a certainty upgrade older than `restate_confirmation_hours` (6)
- It suppresses a card when either:
  - the wording matches: bigram Dice ≥ 0.34, or word containment ≥ 0.6
  - the topic or season matches: word overlap ≥ 0.2, or ≥ 0.4 for game news
- Suppression is silent; it is only written to `item_events`.

```js
const RG_CORRECTION = /\b(correct\w*|clarif\w*|reschedul\w*|postpon\w*|delay\w*|brought forward|revis\w*|instead of|rather than|no longer (?:on|set for))\b/;
```

## 6. Flags and names [repo] `code/resolve-flags.js`

The roster:
- `roster_people`, 539 rows: handle, team_code, role, flag, flag_verified, aliases, real_name, twitter, liquipedia_page, squad_status, birthdate. 537 are verified and 535 have a flag.
- `roster_teams`, 49 rows: code, name, flag, region, aliases, logo_url.
- The roster is the only source of flags. Never guess one.
- G2 carries 🇺🇸, not the org's 🇩🇪. The seed already has it.

Matching names:
- First an exact match after `norm` (lowercase, spaces collapsed):
  - a team on name, code or alias
  - a person on handle or alias
- Then `sameName`, on equality only:
  - `squash` = lowercase, strip `@`, keep only letters and digits.
  - The squashed form is also tried with a trailing `/(gg|val|valorant|official)$/` removed, when at least 3 characters are left. That is how @NRGgg resolves to NRG.

Team tag on a person:
- "BBL KEY" means team BBL (the first word is a rostered team) and handle KEY.
- The tagged team goes into `names_with_flags` and, as `person_current_team`, into the copy request, unless it is the event's own team.

Slot swap:
- When the person slot holds a team (and is not a person), or the team slot holds "TEAM handle" whose handle is not a second-side word, the slots are swapped if the team slot really holds a player.
- A team in the person slot with nothing to swap → hold.

Second-side words:

```js
  const SECOND_SIDE = /^(academy|rising|gc|gozen|blaze|gold|ascend|blue|red|black|white|junior|juniors|next|female|women|youth|b|2|ii)$/i;
```

The event team:
- **Rostered.**
  - It needs a flag → else hold `team X has no flag in roster_teams`.
  - It must be named in the post, in one of these ways → else reject `team X is not named in the post`:
    - its name, code or an alias as a whole word
    - an @handle whose squashed form equals a spelled-out name or alias of at least 5 letters
    - the source's `speaker_team` is this team
- **Not rostered.**
  - It counts as a rostered team when exactly one rostered team:
    - shares a non-generic word with it (generic: team, esports, esport, gaming, club, the, gg, academy)
    - is named in the post
    - and the post writes no flag beside the name, and the name is not that team's second side.
  - Otherwise it needs a written flag → else hold `team "X" is not in roster_teams and the post gives no flag`.
  - Its name must also be in the post → else reject.
  - Result: `{code:null, name, flag, unrostered:true}`.

Other names:
- `other_teams`: a rostered team with a flag, or a written flag → else hold.
- **Person:**
  - Rostered: needs both `flag` and `flag_verified` → else hold `X has no verified flag in roster_people`.
  - Off-roster: needs a written flag → else hold `person "X" is not in roster_people and the post gives no flag`. Result: `{handle, flag, unrostered:true}`.
- **Destination:** a rostered team with a flag, or a written flag. Otherwise it is silently left out of the names.

Written flag, exact:

```js
  const FLAGS = '((?:[\\u{1F1E6}-\\u{1F1FF}]{2})+)';
  const writtenFlag = (name) => {
    if (!name) return null;
    const n = escRe(String(name));
    const m = body.match(new RegExp('(?:^|[^\\p{L}\\p{N}_])' + n + '\\s*' + FLAGS, 'iu'))
      || body.match(new RegExp(FLAGS + n + '(?![\\p{L}\\p{N}_])', 'iu'))
      || body.match(new RegExp('(?:^|\\n|[(/:,&]\\s*)' + FLAGS + '\\s+' + n + '(?![\\p{L}\\p{N}_])', 'iu'));
    return m ? [...m[1]].slice(0, 2).join('') : null;
  };
```

How it reads a written flag:
- The three patterns are tried in order:
  1. the name, then the flag(s)
  2. flag(s) glued in front of the name
  3. flag(s) at a line start or after `( / : , &`, then a space, then the name
- Only the first flag is taken (2 regional-indicator code points).
- A flag between two names belongs to the name before it, because pattern 1 is tried first.

Unknown names [repo/live, out of beta]:
- VAL 20 asks Liquipedia, and caches answers in `learned_names`: a hit for 30 days, a miss for 3.
- A player is settled by one LPDB call, which carries `nationality`.
- A team needs its wiki page's `|location=`. LPDB only gives a region, and a region is not a flag.
- [new] The beta skips the lookup. It shows the hold reason on the board so George can add the flag.

Outputs:
- `names_with_flags`: `"<name> <flag>"` strings, in this order: team, other teams, the person's tag team, person, destination.
- `extra_names_with_flags`: from `background_names`, using a rostered team's flag, a verified person's flag, or a written flag.
  - Names already listed are skipped.
  - At most 3, or 5 for REPORT.
- `background_people`: the verified rostered people among `background_names`, at most 3. Photos use them when the story has no person.

Opener and attribution, exact:

```js
  out.opener = ev.kind === 'GAME_UPDATE' ? (ev.is_leak ? 'LEAK 🚨:' : 'NEW 🚨:') : (item.certainty === 'confirmed' ? 'NEW 🚨:' : 'SOURCES 🚨:');
  const style = settings.attribution_style || '[@{handle}]';
  const credited = (item.credited_sources || []).filter(Boolean);
  if (item.certainty !== 'reported' && (item.tier === 'official' || !item.tier)) out.attribution_line = '';
  else if (credited.length) out.attribution_line = '[' + credited.join(credited.length === 2 ? ' & ' : ', ') + ']';
  else if (item.lane && item.lane !== 'x') out.attribution_line = SITE_HANDLES[item.source_id] ? style.replace('{handle}', SITE_HANDLES[item.source_id]) : (item.author ? '[' + item.author + ']' : '');
  else out.attribution_line = item.author ? style.replace('{handle}', item.author) : '';
```

- `SITE_HANDLES = { 'rss:vlr': 'VLRdotgg', 'rss:thespike': 'THESPIKEGG' }`, and `attribution_style` defaults to `[@{handle}]`.
- Two credits are joined with `' & '`, e.g. `[@ElBarcoTH & @valohabercisi]`. Any other count uses `', '`: `[@A, @B, @C]`.
- A confirmed post from an official account carries no attribution.
- The whole opener set is: `NEW 🚨:`, `SOURCES 🚨:`, `LEAK 🚨:`. VAL 23 stats also use `NEW 🚨:`.

## 7. Dedupe [repo] `code/dedupe.js`

Topics, exact. The first match on `keyNorm(action || evidence_quote)` wins.

```js
const TOPICS = [
  ['comment', (t) => /\b(says?|said|speaks?|spoke|responds?|responded|repl(?:y|ies|ied)|accus\w*|den(?:y|ies|ied)|slam\w*|claim\w*|criticis\w*|address(?:es|ed)|apolog\w*|hits? back|calls? out)\b/.test(t)],
  ['partner_out', (t) => /\bpartner\w*|\bfranchis\w*/.test(t) && /\breject\w*|\bnot (?:selected|partnered|be part|been selected|be selected|part of)\b|\bwill not\b|\bwon'?t\b|\bleft (?:off|out)\b|\bdenied\b|\bno longer\b|\bshut(?:ting)? down\b|\bdropped from\b|\bunsuccessful\b/.test(t)],
  ['partner_in', (t) => /\bpartner\w*|\bfranchis\w*/.test(t)],
  ['roster_out', (t) => /\breleas\w*|\bdepart\w*|\bleav\w*|\bleft\b|\bpart(?:ed)? ways\b|\bbench\w*|\binactive\b|\bstep(?:s|ped|ping)? down\b|\bexit\w*|\bdrop(?:s|ped)?\b|\bcut from\b/.test(t)],
  ['lft', (t) => /\blft\b|\bfree agent\b|\blooking for (?:a )?teams?\b|\bexplor\w*|\bseek\w* (?:a )?(?:new )?(?:team|project)/.test(t)],
  ['tryout', (t) => /\btrial\w*|\btry(?:ing)?[ -]?out\w*|\bscrim\w*|\bon test\b/.test(t)],
  ['contract_expiry', (t) => /\bexpir\w*/.test(t)],
  ['roster_in', (t) => /\bjoin\w*|\bsign\w*|\badded to\b|\bnamed to\b|\bstay\w*|\bremain\w*|\bextend\w*|\bextension\b|\bverbal agreement\b|\bcoach\w*|\bcoaching staff\b|\btake(?:s|n)? the spot\b|\breplac\w*|\bfeature\b|\bpromot\w*/.test(t)],
  ['achievement', (t) => /\brecord\b|\bmost \w+|\bfirst (?:\w+ )?(?:ever )?to\b|\brunners?[ -]?up\b|\ball[ -]?time\b|\bin (?:vct|valorant) history\b|\bbecame the\b|\bmilestone\b|\b\d+(?:st|nd|rd|th)\b/.test(t)],
  ['result', (t) => /\beliminat\w*|\badvanc\w*|\bqualif(?:y|ies|ied|ying)\b|\bwon\b|\bbeat\b|\bdefeat\w*|\bknocked out\b|\bfinals?\b|\bplayoffs?\b|\bgroup stage\b|\breach\w*|\breturn\w*/.test(t)],
];
```

- GAME_UPDATE, STATS and RESULT have no topic; they use their own keys. Text with no matching topic gets `kind:<KIND>`.
- **Window:**
  - `result`, `achievement`, `comment` and `kind:*`: `dedupe_recent_window_hours` (24).
  - Everything else: `dedupe_window_days` (14) × 24 h.
  - `bucket = floor(now_ms / 3600000 / window_hours)`.
- **Subject:** the resolved person's handle, else the rostered team code, else `bareClub(team || game_subject)`.
  - All are lowercased (`keyNorm`).
  - `bareClub` removes `/\s+(?:e-?sports?|gaming|club|org(?:anisation|anization)?)$/` when at least 3 characters are left.
- **`team_names`:** the team code, the resolved name, the event team, the destination and the aliases, each also in its bareClub form. When there is no person, the subject itself is left out.
- `event_key = topic|subject|bucket`.

Keys checked, exact:

```js
function dedupeKeys(parts) {
  const base = [parts.topic, parts.subject, parts.bucket].join('|');
  const prev = [parts.topic, parts.subject, parts.bucket - 1].join('|');
  const keys = [];
  for (const b of [base, prev]) {
    keys.push(b);
    for (const t of parts.team_names) keys.push(b + '|t:' + t);
    keys.push(b + '|c');
    for (const t of parts.team_names) keys.push(b + '|t:' + t + '|c');
  }
  return { event_key: base, event_keys_to_check: [...new Set(keys)] };
}
```

The duplicate check [repo]:

```sql
select s.id, s.event_key, s.kind, s.certainty, s.created_at,
       coalesce(s.event->>'team', '') as team,
       left(coalesce(s.tweet, ''), 160) as first_line
from stories s
where (s.event_key in (select jsonb_array_elements_text($1::jsonb)) or ($2::text <> '' and s.item_key = $2::text))
  and s.status in ('sending', 'sent', 'uncertain')
order by s.created_at asc, s.id asc;
```

`$1` is the list of check keys and `$2` is `quoted_item_key`.

The decision (`dedupeDecision`):
1. No live match → continue with `event_key`.
2. Every match is provably a different club (`sameClub` is false between each of our team names and the story's `event.team`) → continue, keyed `base|t:<code or first name>`. Only `base` and `prev` with that suffix are checked.
3. Continue as a follow-up keyed `base|c` (`followup_of` = the report's id) when all of these hold:
   - the new item is confirmed
   - an overlapping match is not confirmed
   - no match already has a `|c` key
   - that report is at least `dedupe_confirm_after_hours` (6) old
4. Otherwise reject `duplicate event: story <id> "<first line>" already covers <topic>|<subject>`, plus `, reported Nh ago` on a confirmation. The item's status becomes `duplicate`.

```js
const SECOND_SIDE_WORD = /^(academy|rising|gc|gozen|blaze|gold|ascend|blue|red|black|white|junior|juniors|next|female|women|youth|b|2|ii)$/;
function sameClub(a, b) {
  const x = bareClub(a), y = bareClub(b);
  if (!x || !y) return true;
  if (x === y) return true;
  const xs = x.split(' '), ys = y.split(' ');
  const [small, big] = xs.length <= ys.length ? [xs, ys] : [ys, xs];
  if (!small.every((w) => big.includes(w))) return false;
  return !big.filter((w) => !small.includes(w)).some((w) => SECOND_SIDE_WORD.test(w));
}
```

More dedupe facts:
- `legacyKeys` (the old `kind|subject|team|certainty|day-bucket` form) are also checked, so stories keyed before 19 Oct still collide. val-desk doesn't need them.
- **Reservation:**
  - `insert ... where not exists (a live story with any check key)`
  - plus the unique partial index `stories_live_event_idx on stories (event_key) where status in ('sending', 'sent', 'uncertain')`
  - It is checked again at send time, because a render takes minutes.
- **GAME_UPDATE keys:**
  - validate-event writes `GAME_UPDATE|subject|team|leak|announced|bucket`.
  - resolve-flags rebuilds the subject from resolved names.
  - A leak checks the certainties `leak, announced, reported, confirmed`; an announcement checks `announced, reported, confirmed`. Both check buckets b and b-1.
  - So an earlier announcement blocks a leak, and Riot's announcement after a leak always posts.
  - `quoted_item_key = 'x:<id>'` of a quoted post the desk already sent. It is broken (Appendix 1).
- The restatement gate (§5) has the last word on duplicates.

[new] val-desk `eventKey(kind, subjects, idx)`. The signature takes no action text. Two options:
- Port TOPICS and `eventTopic` as they are, and add an optional `action` parameter (optional parameters are allowed).
- When no action is given, map kind to topic:
  - SIGNING, EXTENSION, COACH_CHANGE, STANDIN, NEGOTIATION → `roster_in`
  - DEPARTURE, BENCH, INACTIVE → `roster_out`
  - LFT → `lft`
  - TRYOUT → `tryout`
  - CONTRACT, STATEMENT, REPORT → `kind:<KIND>`
  - GAME_UPDATE → `GAME_UPDATE|<game_subject>|<leak or announced>`

Either way:
- The subject is the roster handle, else the team code, else bareClub.
- Keep the confirmation follow-up rule: a confirmed story at least 6 h after a report is a new draft, not a duplicate.
- The core's lookup window must cover two buckets: 28 days for roster topics and 48 h for short topics. Or match on key equality with no time limit, since the key already carries its bucket.

## 8. Photos

### Flickr search [repo]

`GET https://api.flickr.com/services/rest/`, with `api_key=<FLICKR_KEY>` as a query parameter (the n8n Query Auth credential). The Riot accounts, exact:

```js
const OWNERS = {
  '192820496@N05': 'valorantesports',
  '197181792@N06': 'vctamericas',
  '191223371@N05': 'vctemea',
  '197987658@N08': 'vctpacific',
};
```

The searches for one story, exact:

```js
function buildFlickrSearches(item, settings) {
  const person = item.resolved && item.resolved.person;
  const team = item.resolved && item.resolved.team;
  const spoken = (h) => (h && /\d/.test(h) && !/^\d/.test(h) && !/\d\d/.test(h)
    ? String(h).replace(/[013457$]/g, (ch) => ({ 0: 'o', 1: 'i', 3: 'e', 4: 'a', 5: 's', 7: 't', $: 's' }[ch] || ch)) : null);
  const named = !person ? ((item.resolved && item.resolved.background_people) || []).slice(0, 3) : [];
  const texts = [person && person.handle, spoken(person && person.handle), team && team.name]
    .concat(named.flatMap((p) => [p.handle, spoken(p.handle)]))
    .filter(Boolean);
  const owners = ['192820496@N05', '197181792@N06', '191223371@N05', '197987658@N08'];
  return (texts.length ? texts : ['']).flatMap((text) => owners.map((user_id) => ({
    method: 'flickr.photos.search', user_id, text,
    extras: 'description,tags,date_taken,url_k,url_l,owner_name', per_page: '100', sort: 'date-taken-desc',
    content_type: '1', media: 'photos', format: 'json', nojsoncallback: '1',
  })));
}
```

- Each search text runs once per account. A story with a person makes 4 to 12 calls. A story with no person but up to 3 background people makes up to 28 (team name, plus handle and spoken form for each person).
- Calls run one at a time, 400 ms apart.
- If Flickr refuses, the whole set is retried once with 1200 ms gaps. Refusal (`flickrRefused`) means any `stat != 'ok'`, or every response ok with total 0.
- The spoken form applies only when the handle has a digit, doesn't start with one, and has no two digits in a row. `s0m` becomes `som`; `d4v41` gets no spoken form.
- The response holds `photos.photo[]`. Each photo has:
  - `id`, `owner`, `title`, `description._content`, `ownername`
  - `tags`: space-separated, lowercase, no spaces inside a tag
  - `datetaken`: `YYYY-MM-DD HH:MM:SS`, read as UTC
  - `url_k`, `width_k`, `height_k`, `url_l`, `width_l`, `height_l`
- [new] Request `url_c` too, for thumbnails (DESIGN's extras already list it).

### Building the candidate list [repo] `code/flickr-candidates.js`

Filters:
- Only the 4 accounts.
- `url = url_k || url_l`, with that size's width and height. A photo with neither is skipped.
- Game Changers photos are dropped (unless `exclude_game_changers` is 'false'): a tag matching `/gamechangers|vctgc\b|gozen/`, or a caption matching `/\bgame ?changers\b/`.
- `recent` = taken within `photo_max_age_months` (18) × 30.44 days. A photo with no date counts as recent.
- With a person, any `stat != 'ok'` → hold `Flickr refused N of M lookups, so a photo of X cannot be ruled out`. [new] val-desk never waits: note it and use the fallbacks.

**Person match.** A photo is a candidate when any of these holds:
- An exact tag. `tagForm` keeps lowercase letters and digits only. The de-leeted form also counts, unless another roster handle already has it.
- `"handle"` in quotes in the raw caption.
- The handle as a whole word in the caption (description + title).

**Identity rule (`isSolo`).**
- **Caption with a cast.** `captionPeople(description)` returns names → solo only if there is exactly one name and it names the person (handle or alias; digit handles are compared de-leeted).
- **No cast (null): tag-only rule.**
  - Look at the tags that are a form of the person's handle, or are not spelled in the caption. Among them, the only roster person tagged must be this person.
  - Every other tag must be explained by one of:
    - EVENT_TAG or COLOUR_TAG
    - a rostered team's name, code or alias in tag form
    - a photographer's name, found with `/Photo by ([^/()\n]{3,40}?)\s*(?:\/|\)|$)/gi` across the whole batch
    - a word spelled in the caption (folded)
    - an `<a>vs<b>` tag whose both sides are in the caption
  - Such photos are marked `tagOnly`.

**Batch-tag distrust.**
- Home codes are the person's roster `team_code` (when rostered) plus the most frequent code among the tag-only photos' matchups (`matchupOf`).
- If any tag-only fixture photo's matchup has none of the home codes, Riot's tag for this person was applied to a whole batch. Then every tag-only photo is dropped, with the note "Riot's X tag is also on fixtures without their team ...".

**Ranking.**
- Tier 1: the photo is recent, and either its matchup has a home code, or the person is rostered and the photo names the event team or the person's home team (by tag or caption). A story with no event team counts as naming it, so every recent photo of a rostered person is tier 1.
- Tier 2: everything else.
- Sort by tier, then portrait first, then newest. Keep up to `photo_max_attempts` (24).

**Order of candidates.**
1. The person's photos.
2. Up to 6 team photos that also name the person (by tag, unless batch-tagged, or by handle in the caption).
3. One stage photo.

**No person.**
- Use team photos:
  - recent
  - the team named by tag or caption
  - caption not CROWD
  - not another side's photo, unless our side leads the caption
- Rank them by caption opening with the team name, then landscape, then newest. Mark them `card_type: 'group'`. Then one stage photo.
- `runNamed`: when that gives only the stage photo, try each of `background_people` in turn. The card then shows that person ("no subject of its own, so the card shows X, who the story names").

**Sides.**
- The other side: every other team's name and aliases of at least 3 characters, plus every rostered player of another team (handle of at least 3).
- "Our side leads": our first mention comes before theirs. That mention is the team name, code or an alias of at least 2 characters, or one of our players. If they are also named, one of our squad's handles must be named too.

**Fallbacks.**
- Liquipedia photo [out of beta]: cached 14 days, and inserted right after the person's own photos (`insertLiquipedia`).
- `withLenientFallback`: copies of the best 3 own photos (plus the Liquipedia one), marked `lenient`, are inserted before the first team or stage photo. They are tried again under looser face rules.
- Stage photo pick: `n` = sum of the char codes of `item_key` (or url), mod 9973. Take `STAGE_PHOTOS[n % 4]`, with `card_type: 'stage'`, caption "VALORANT Masters London arena", 2048×1152, taken 2026-06-21.

Constants, exact:

```js
const STAGE_PHOTOS = [
  { id: '55347806562', url: 'https://live.staticflickr.com/65535/55347806562_fdb61229e4_k.jpg' },
  { id: '55347806792', url: 'https://live.staticflickr.com/65535/55347806792_b02c30eefc_k.jpg' },
  { id: '55347806472', url: 'https://live.staticflickr.com/65535/55347806472_40d868ccbd_k.jpg' },
  { id: '55348491838', url: 'https://live.staticflickr.com/65535/55348491838_1dfd42b78d_k.jpg' },
];
const CROWD = /\b(fans?|booths?|crowds?|audience|cosplay\w*|merch\w*|attendees?|fan ?fest|viewing party|watch party)\b/i;
const EVENT_TAG = /^(vct|valorant|riotgames|masters|champions|gamechangers|esports?|lockin|kickoff|americas|emea|pacific|china|week\d|day\d|stage\d|group|play|regular|knockout|final|semi|upper|lower|grand|opening|show|\d+$|(january|february|march|april|may|june|july|august|september|october|november|december)\d)/;
const COLOUR_TAG = /^(czerwony|niebieski|zielony|żółty|pomarańczowy|fioletowy|różowy|biały|czarny|szary|red|blue|green|yellow|orange|purple|pink)$/;
function matchupOf(rawDescription) {
  const m = String(rawDescription || '').match(/\(([A-Za-z0-9]{1,6})\)\s+(?:faces|vs\.?|versus|takes on|plays)\s+[^()]{1,80}?\(([A-Za-z0-9]{1,6})\)/i);
  return m ? [m[1].toUpperCase(), m[2].toUpperCase()] : null;
}
```

### Caption parsing [repo] `code/photo-identity.js`

```js
const AT_EVENT = /\s+at\s+(?:VCT|VALORANT|Riot|the\s|\d{4}\s|Week\s|Day\s|Masters\s|Champions\s|Stage\s|Game\s+Changers)/i;

function peopleInCaption(text) {
  const subject = String(text || '').split(/\(Photo by/)[0].split(AT_EVENT)[0];
  return subject.split(/,\s*|\s+(?:gets\s+)?interviewed\s+by\s+|\s+interviews\s+|\s+reacts\s+with\s+|\s+(?:and|with|&)\s+/).map((p) => p.trim()).filter(Boolean);
}

const FIXTURE_DATELINE = /^[^:]{0,80}?\s[–—-]\s[A-Z][A-Za-z]+\s\d{1,2}[^:]{0,25}:\s*/;
const GETTY_DATELINE = /^\p{Lu}[\p{Lu}\p{M}.'’ -]{1,28},\s*\p{Lu}[\p{Lu}\p{M}.'’ -]{1,28}\s+[-–—]\s+/u;
const DOING = new RegExp('\\s+(?:' + [
  '(?:is|are|was|were)\\s+(?:seen|being)',
  '(?:react|celebrat|pose|compet|play|speak|walk|meet|greet|wave|talk|hug|embrac|shak|smil|lift|hold|arriv|enter|prepar|look|stretch|cheer|clap|interview|bump|point|rais|sit|stand|kiss|win|watch|wait|engag|tak|sign|chat|laugh|applaud|attend|interact|mingl|leav|film|practic|train|receiv|hoist|present)(?:e|es|s|ed|ing)?',
  'fist ?bump\\w*',
  'high[ -]?five\\w*',
  'warm\\w* up',
  'during',
  'on ?stage',
].join('|') + ')\\b', 'i');

const NOT_A_PERSON = /^(?:the\s+|a\s+|an\s+)?(?:fans?|crowd|audience|staff|media|press|fan ?fest|supporters?|spectators?|teams?)$/i;
```

`captionPeople(description)`:
1. Strip HTML, unescape entities, and cut at `(Photo by`.
2. With no FIXTURE_DATELINE, try `gettyCast` first. Otherwise strip the fixture dateline.
3. If the subject (the text before AT_EVENT) has `(L-R)`, `(L)` or `(R)`, split it into people. A single name gets an `(unnamed)` companion.
4. Null when the subject is longer than 100 characters, has a 4-digit year, a dash followed by a space, or ` during `.
5. Otherwise split it into people.

`gettyCast`:
1. Remove GETTY_DATELINE, take the text before AT_EVENT, and cut at the first DOING verb.
2. Null when:
   - nothing was cut
   - the cast ends with and, with, & or a comma. "Boaster and Shake of Fnatic ..." gives null because "Shake" reads as a verb.
   - it is longer than 100 characters
   - it has a 4-digit year or a spaced dash
3. Drop NOT_A_PERSON names.

Pinned by tests:
- "Veqaj of Fnatic is seen on stage during ..." → `['Veqaj of Fnatic']`, so solo.
- "(L-R) kaajak, Veqaj, and Boaster of Fnatic ..." → 3 names, so not solo.
- "Fnatic react onstage at ..." → `['Fnatic']`, which names no player.
- "Berlin, Germany – April 30, 2026: BBL Esports (BBL) faces Fnatic (FNC) during ..." → null, so the tag rule applies.

Two more rules:
- `photoIsValorantEra(fileName)`, for Liquipedia files: rejects other games' events and any year before 2020.
- `bestSize`: uses `_k` when `width_k >= width_l`.

### Rotation [repo] `rotatePhotos(candidates, history, subjectOf)`

History query, exact:

```sql
select subject, photo_key, shoot, to_char(max(used_at) at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS') as used_at
from photo_uses
where used_at > now() - interval '365 days'
  and (lane is distinct from 'story claim' or used_at > now() - interval '10 minutes')
  and (subject in (select jsonb_array_elements_text($1::jsonb)) or photo_key in (select jsonb_array_elements_text($2::jsonb)))
group by subject, photo_key, shoot;
```

Keys:
- `photoKey` = flickr id, else url.
- `shootKey` = `<owner>:<YYYY-MM-DD taken>`, else `photo:<key>`.
- Subject = the lowercase handle, or `team:<lowercase team name>`.

Ordering:
- Quality bands stay in place. A band is a run of consecutive candidates with the same `card_type|lenient|source|tier`.
- Inside a band, photos are grouped by subject + shoot:
  - shoots never shown come first, in their incoming order
  - then shown shoots, least recently shown first
- Inside a shoot, unused photos come first, then the least recently used.
- The output goes round-robin across shoots, one frame per shoot per round.
- **Nothing is ever skipped. Rotation orders the candidates; it never filters them.**

Recording uses:
- A `story claim` row is written before rendering. It blocks parallel runs for 10 min.
- After sending, a `story` row is written for the card photo and a `story second` row for the second image.
- Stage, logo and game images are not recorded.
- Seed: `seed/photo_uses.json` holds 2,355 rows from the last 45 days.

George's rules, per the memory notes:
- Never repeat a photo, or a shoot from the same day, for one subject while a fresh one exists.
- Prefer this season's frames.
- Two images means two different pictures, delivered together.

### Second image [repo] `lineUpSecondPhotos(candidates, used, max = 4, history, subject)`

Candidates:
- They come from the same list.
- Never the card's own frame (same url or Flickr id).
- Same type: group with group, solo with solo.
- Never a stage, logo or game image.
- The `lenient` and `rules` fields are stripped.

Ranking, by penalty, lowest first:
- +4 if that shoot was already shown for the subject
- +2 if it shows the same person as the card (`who`)
- +1 if it was taken the same day as the card
- Ties go to the least recently shown, then the list order.

At most 4 are tried. If none works, the card goes out alone. A story never waits for a second picture.

Sizes:
- The card is 1200×1500.
- The second image is 1000×1400 (5:7), with the eyes at 36% of the height.
- [live] Both go out as one Telegram album, with the copy as its own message.

### Face rules (VAL 21, MediaPipe; no Worker equivalent) [repo] `card-design/n8n/compact-card.js`

- `RULES`: MAX_UPSCALE 1.5, MAX_YAW 0.45, FACE_MAX 0.32, TARGET_FACE_PX 290, MIN_CARD_FACE_PX 230, PLAIN_EDGE_SPREAD 12, MIN_TEXT_BAND 0.26, EDGE_MARGIN 0.01, SECOND_FACE_RATIO 0.25, MIN_FACE_SHARPNESS 0, CARD_CHIN_GAP_PX 8, MAX_TEXT_TOP_FRAC 0.62.
- Group shots: GROUP_MIN_FACES 3, GROUP_FACE_RATIO 0.55, GROUP_EDGE_PAD 0.15, GROUP_MIN_FACE_PX 90, GROUP_EYE_SPREAD 2.5.
- `LENIENT_RULES = { MAX_YAW: 1.35, FACE_MAX: 0.6, MIN_CARD_FACE_PX: 140, MAX_UPSCALE: 2.5, SECOND_FACE_RATIO: 0.6 }`.
- Second image `PHOTO_RULES = { MIN_TEXT_BAND: 0, FACE_MAX: 0.45, MAX_YAW: 0.8, TARGET_FACE_PX: 240, MIN_CARD_FACE_PX: 150, PLAIN_EDGE_SPREAD: 0 }`.
- Stage and logo cards skip the face checks.

[new] val-desk has no face model, so these become ranking hints only: portrait first, a solo caption, long side at least 1200 px. George judges the face on the board.

### Sizes and CDN

- The extras give `url_k` (2048 px long side) and `url_l` (1024).
- Flickr sizes `h` (1600), `k` (2048), `3k`, `4k` and up each carry their **own secret**. A `_c` or `_b` URL built from a `_k` URL's secret answers **410**. Checked 13 Dec 2026 on STAGE photo 55347806562: `_k` 200, `_c` 410, `_b` 410.
  - So take thumbnails from `url_c` in the extras.
  - STAGE_PHOTOS and MOMENTS only carry `_k` URLs. Use the `_k` URL as the thumbnail, or look up `flickr.photos.getSizes` once and hard-code the result.
- `live.staticflickr.com` answers 403 to Google datacentre addresses (since 29 Sep), and to Cloudflare per DESIGN.md. The API still works.
- It also throttles per URL with 429. When one size is throttled, another size label from `getSizes` (3K, 4K, 1600, 2048, 5K, Original) usually loads.

### Game news images [repo, out of beta] `card-design/n8n/game-images.js`

```js
const MOMENTS = [
  { id: '53143768291', url: 'https://live.staticflickr.com/65535/53143768291_9aef023bc9_k.jpg', pos: '50% 35%', event: 'champions', year: 2023, place: 'Los Angeles', teams: ['Evil Geniuses', 'EG'] },
  { id: '53946817988', url: 'https://live.staticflickr.com/65535/53946817988_b004178751_k.jpg', pos: '50% 40%', event: 'champions', year: 2024, place: 'Seoul', teams: ['EDward Gaming', 'EDG'] },
  { id: '53947015700', url: 'https://live.staticflickr.com/65535/53947015700_57ba42cc71_k.jpg', pos: '50% 40%', event: 'champions', year: 2024, place: 'Seoul', teams: ['EDward Gaming', 'EDG'] },
  { id: '52367433551', url: 'https://live.staticflickr.com/65535/52367433551_063215a44a_k.jpg', pos: '50% 45%', event: 'champions', year: 2022, place: 'Istanbul', teams: ['LOUD'] },
  { id: '54834437999', url: 'https://live.staticflickr.com/65535/54834437999_e7309b779d_k.jpg', pos: '35% 40%', event: 'champions', year: 2025, place: 'Paris', teams: ['NRG'] },
  { id: '52027332531', url: 'https://live.staticflickr.com/65535/52027332531_af7525e5c2_k.jpg', pos: '50% 40%', event: 'masters', year: 2022, place: 'Reykjavik', teams: ['OpTic Gaming', 'OpTic'] },
  { id: '52238924921', url: 'https://live.staticflickr.com/65535/52238924921_9ff72ce564_k.jpg', pos: '50% 40%', event: 'masters', year: 2022, place: 'Copenhagen', teams: ['FunPlus Phoenix', 'FPX'] },
  { id: '52999744576', url: 'https://live.staticflickr.com/65535/52999744576_c4d7c017b6_k.jpg', pos: '50% 40%', event: 'masters', year: 2023, place: 'Tokyo', teams: ['FNATIC'] },
  { id: '52726542454', url: 'https://live.staticflickr.com/65535/52726542454_450c795e23_k.jpg', pos: '50% 40%', event: 'lockin', year: 2023, place: 'Sao Paulo', teams: ['FNATIC'] },
];
const ICONIC = /\b(iconic|history|historic|legendary|greatest|replays?|replaying|rewind|throwback|anniversary|trophy|trophies|grand finals?|world champions?)\b/i;
const ESPORTS = /\b(VCT|Champions Tour|Champions|Masters|partner teams?|partnered teams?|partnerships?|esports?|Challengers|Ascension|team skins?|pro teams?|pro players?)\b/i;
```

The plan, in order:
1. The post's own image (with `?name=large`). Its second image is the post's 2nd image, else agent art, else weapon art.
2. An esports story (ESPORTS matches) gets two 5:7 MOMENTS.
   - `pickMoments` scores each: team named +4, event named +2, place or year +1.
   - It returns two different trophies, and only when something scores or ICONIC matches.
   - Otherwise it gets two different STAGE_PHOTOS.
3. Agent art from `https://valorant-api.com/v1/agents?isPlayableCharacter=true`.
4. Weapon art from `https://valorant-api.com/v1/weapons`.
5. Otherwise hold.

Page: 1000×1400. A fitted image keeps a long side between 1200 and 2048 px.

## 9. Minimal beta port, in priority order

Mapped onto the val-desk modules in MODULES.md:

1. **`x.ts collectX`** (§1)
   - Fast: the 23 `priority='fast'` accounts, one query, every tick.
   - Full: when `minute % 10 == 0`, every enabled X source, packed into queries of at most 500 characters (10 queries).
   - `since_time` = the source watermark minus 180 s, never earlier than `now - 30 min`.
   - Paginate up to 5 pages per query.
   - On a 503, retry twice (after 5 s, then 10 s).
   - A 402 turns the lane off and records an error.
   - Spend `x`: count calls plus returned tweets, 15 credits each ($0.00015).
   - Keys are `x:<id>`.
2. **Normalisation**, inside `collectX` and `fetchTweet` (§2), exactly:
   - the quote line, with its date
   - only `pbs.twimg.com` media, at most 4; `?name=large` only on `/media/` URLs
   - retweets dropped
   - replies kept only for `official` sources
3. **`prefilter.ts`** (§3)
   - The regexes and their order, verbatim.
   - Blocked accounts: the author, and the quoted author.
   - Every skip keeps its reason for the board.
4. **`triage.ts`** [new]
   - System prompt: the "is it news" half of `extract-event.md`, verbatim, cached. That is the kinds, the reject reasons and the Certainty section.
   - Per item, it returns: is_news, reject_reason, kind, certainty, person, team, plus score.
   - Deterministic rules on top:
     - RESULT is not news in the beta.
     - A rumour on a kind outside PERSON_KINDS and TEAM_KINDS is not news.
     - A roster rumour becomes `reported`.
     - A `signal` source stays a lead: its score is capped below `draftMinScore` unless the item relays a report (§4, gate 20).
5. **`draft.ts`**
   - One call. System prompt: the Fields section of `extract-event.md` plus `write-copy.md`, both verbatim, cached.
   - Tool schema: the `valorant_event` fields plus `tweet`, `card_kicker`, `card_subject` and `card_verdict`.
   - Then run §4 gates 4 to 23 on the extracted event. A failure becomes `holdReason`, never a drop.
6. **`roster.ts`** (§6)
   - Match exactly first, then by squashed name.
   - Split team tags and swap slots.
   - Read written flags with the exact regex.
   - Use verified flags only; an off-roster name needs a written flag.
   - Produce the opener and the attribution line.
7. **`copycheck.ts`** (§5)
   - validate-copy's checks, in order.
   - Automatic fixes: `withoutBullets`, and stripping a flag no roster row or post gave [live rule].
   - Everything else is `hard`.
   - One rewrite with `banned_phrases`. If it still fails, the draft goes to the held column.
8. **`eventkey.ts`** (§7)
   - topic|subject|bucket, checking b and b-1, plus the `|t:` and `|c` variants.
   - The confirmation follow-up rule.
   - A lookup window that covers 28 days for roster topics.
9. **`photos.ts`** (§8)
   - The 4 accounts.
   - Search texts: handle, spoken form, team.
   - The identity rule: a caption cast of exactly one name, or tag-only with batch-tag distrust.
   - Tiers, then the team-shot fallback, then the stage fallback.
   - Rotation by shoot against `photo_uses`. It orders and never filters.
   - Second-image rules.
   - Store URLs only: `url_k` plus `url_c`.

**Phase 2:**
- the restatement gate
- Liquipedia lookups (unknown names, transfers)
- RSS, including THESPIKE's 12-hour clock
- the game-news image plan
- splitting `more_events` into separate items
- stats

**Not ported:**
- the Telegram album
- Gotenberg and MediaPipe
- legacy keys
- card kicker, subject and verdict checks, unless the board renders cards

**Per-tick budget** [new]:
- A full tick makes about 10 X calls, plus extra pages and retries, and 3 RSS fetches.
- Triage makes up to 3 Claude calls (15 items each).
- Each of up to 5 drafts makes 1 to 2 Claude calls and 4 to 28 Flickr searches.
- That is roughly 30 to 170 subrequests per tick.
  - Workers Free caps a request at 50 subrequests, which would cut a busy tick short, so check the account's plan.
  - Flickr's published limit is 3,600 API calls an hour per key. Five no-person drafts every tick would pass it, so cap the Flickr searches per tick.

### Corrections to DESIGN.md (this doc wins)

- **Openers.** The whole set is three:
  - `NEW 🚨:`: confirmed news, Riot game announcements and stats.
  - `SOURCES 🚨:`: reported news. Roster rumours are upgraded to reported.
  - `LEAK 🚨:`: game leaks.
  - The n8n desk has no `RUMOR:`, `REPORT:` or bare `SOURCES:` opener. A rumour that is not about a roster move is not news. OFFICIAL and REPORT are card kickers, not openers.
- **Dedupe window.** 14-day buckets for roster topics and 24-hour buckets for result, achievement, comment and kind:*, each checking the previous bucket too. A 72-hour lookup lets a re-report of a transfer through on day 4.
- **Rotation.** "Skip shoots used in the last 30 days" can leave no photo at all. n8n orders the candidates (unshown first, then least recently shown) over 365 days and never skips.
- **Fast sweep.** This doc names the fast set: the 23 accounts in §1. DESIGN's fallback, "the trusted_report tier", would miss VALORANT, ValorantEsports, the three regional league accounts and lhfaria.
- **Quote text.** `RawItem.text` writes the quote as `Quoting @X on YYYY-MM-DD (url): ...`.
- **Flickr.**
  - n8n used `per_page` 100, `sort=date-taken-desc`, `content_type=1`, `media=photos`.
  - Thumbnails need `url_c` from the extras, because `_c` cannot be built from `_k`.
- **X spend.** Every call costs at least 15 credits, even when it returns nothing.

## Appendix: defects to leave behind

1. **The resolve-flags `quotedPost` regex has no ` on YYYY-MM-DD`.** So `quoted_item_key` is always `''` for dated quotes, which is every quote with a known date, and the game-news "same quoted post" dedupe never fires. Checked with node on a dated body.
   - Fix: `/\n\nQuoting @\w{1,15}(?: on \d{4}-\d{2}-\d{2})? \(https:\/\/x\.com\/\w{1,15}\/status\/(\d+)\):/`.
2. **`write-copy.schema.json` `card_kicker` is an enum of `OFFICIAL` and `REPORT`**, but the prompt asks for `""` on GAME_UPDATE. Strict mode forces a value anyway. validate-copy never reads it for GAME_UPDATE, so it is harmless there.
3. **The signal tier reaches the Story lane.** `Imnb1yt` ("leads only") and `VCTScrims` ("never publish") are routed to Story. The community gate covers PERSON_KINDS only, so a signal account's REPORT, STATEMENT or GAME_UPDATE can publish.
4. **Repo intake** has no pagination and no retry, and packs 6 handles per query: 44 calls per sweep.
5. **Nothing alerts on a 402.** The X outage looked like a quiet news day.
6. **Holds, hold expiries and rejections are all silent.**
7. **TUTORIAL.md's cost notes are out of date.** twitterapi.io was costed for about 24 sources. The "four searches per story" for Flickr is now 4 to 28.
8. **The repo lags live n8n.** At least two things exist only live: the "copy flies <flag>" rule and the heartbeat's fast/full split.
9. **`buildFlickrSearches` with no person, team or background people** searches with `text: ''`. That returns each account's newest 100 photos, only for the story to fall back to the stage photo: 4 wasted calls.
