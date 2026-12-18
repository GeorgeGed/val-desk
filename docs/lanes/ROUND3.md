# Round 3: George's audit request (18 Dec 2026, ~11:30 UTC)

Read this first. Every round-3 lane works from it. Your own task is in your brief; this file holds what all lanes share.

## What George said (paraphrased, quotes are his)

- Some images are wrong, "when we're talking about players, some of the images are wrong". He wants "100% accurate" images.
- Not enough news. "We need to be utilizing rocket bullets a lot more. A lot of what he posts is useful, so I don't want that to get filtered down." RocketBullets "posts like good quotes from other people as well, that we need to be incorporating."
- "VLR or Reddit has some good stories and they're not being incorporated." "We are just missing out on a lot of news, or a lot of it is just being skipped."
- "Photo on its way seems to be like a continuous issue. That needs to be fixed. I can't not have photos immediately."
- He wants to "double check the photos or have some alternative options. So when I click on the cards, maybe like perhaps a logo or something else." He sent the logos: 55 team logo cards, 1500x2100 (5:7) PNG, each a logo centred on the team's colours. "If we don't have a second photo for one of the players, then yeah, we would need to kind of utilize those logos."
- The logos are in `seed/logos-kickoff-2027/` (untracked): `01-Partners/<region>/`, `02-Qualified/<region>/`, `03-Still-in-Contention/<region>/`, file name = team name (`KRÜ-Visa.png`, `QT-DIG∞.png`, `Barça-Esports.png`, `Gen.G.png`).

## The audit (14-18 Dec 2026, 1,957 items, 198 drafts). Read-only dumps

`/private/tmp/claude-501/-Users-georgegeddes/b5c35249-eb18-4865-ac1d-80b1171b1756/scratchpad/audit/`:
- `items.json`: every item since 14 Dec 11:36 UTC.
- `drafts.json`: every draft since then.
- `errors.json`: the last 48 h of errors.
- `state.json`: lanes/all, cache/photofetch, settings/desk.
- `rb_tl.json`: RocketBullets' real timeline from twitterapi.io (140 posts back to 12 Dec, retweets included).
- `fs.py`: the read-only Firestore dump helper. It needs `GTOKEN="$(gcloud auth print-access-token)"`.

### A. News the desk misses
1. **RocketBullets' retweets are never read.** In the window he posted 92 times. 41 were retweets, and none was stored, because the X search excludes retweets. They include:
   - @YFP_gg on Flyuh's visa;
   - @ScanVCT on Neon's contract (2028);
   - @nandoshowww's cortezia quote on Sentinels releasing him;
   - @valohabercisi's Pearl-for-Sunset leak;
   - @ariiii on qpert to Weibo;
   - @vcttryouts denying the Aurora report;
   - @1flyuh, @noman_val, @XLG_Valorant, @Sentinels (SEN City Classic schedule) and @LiquidValorant.
2. **Half of his own posts are thrown away.** Of 60 items: 15 drafted, 14 folded into an existing card, 25 rejected and 6 skipped at the door. Rejected or skipped:
   - his quote posts: saadhak on LEVIATÁN 2027, and lukxo on SEN canezerra (three times), both rejected as `interview_without_event`; "aspas claims LOUD 2022 would 3-0 LEVIATÁN 2027", skipped as "hype or promo";
   - LCQ results: "YFP DEFEAT LEONES … THEY ARE IN GRAND FINALS", "LEONES DEFEAT ELEVATE", and "9Z GLOBANT TAKE MAP 1/2 OF LATAM FINALS", all `match_chatter`;
   - "FUT have won their debut match with aspas" (`match_chatter`);
   - "All Tickets for VCT Americas Kickoff sold out in just SEVEN minutes" (other);
   - "valyn reveals the full LYON roster" (`question_or_speculation`);
   - "The LEAST picked agents at Champions 2026", skipped as "other game".
3. **Reddit and the VLR forum can never make a card.** Their tier is "discovery", so `news/triage.py` caps every story at 39, one under the drafting bar of 40. Every Reddit lead scored exactly 39, including:
   - Fnatic sold, Anna Baumann named CEO;
   - Team Liquid 2027 roster reveal;
   - Saadhak to fill in for Flyuh on YFP;
   - Riot banned 2.5M accounts and Neon nerfs are coming;
   - Kickoff Masters-qualification matches are no longer Bo5;
   - Sen City Classic announced;
   - Aurora's new roster;
   - qpert to Weibo as assistant coach;
   - XLG's verbal agreements with TheDoctorr and Century.

   VLR forum: "EMEA officially lost Seoul" and "riot is dropping major patch jan 6" were rejected as speculation, and "GAM roster leaked" was skipped as promo.
4. **Off-season results fall between two lanes.** `desk/results.py` never covers a qualifier, an LCQ or an off-season event (the `NEVER` regex), and triage rejects a RESULT as "the results lane's". So the Kickoff LCQs, TESFED, Project Blender, SEN City Classic and GES Asia produced almost nothing. The one exception was the 9z qualification, which `_QUALIFY` catches.
5. **Player posts are skipped at the door.** 686 were dropped as "player account, no roster news". Most are banter. Complaints about an event or about Riot also go, for example @totallynotbalax on what LCQ prize money leaves players after costs. On 1 Oct George asked that player drama always be caught (Brain note news-player-drama: the n8n prefilter let a player's post through when it named the competition or its organiser and something wrong with it).
6. **X search is flaky.** 59 "search couldn't be completed" answers from twitterapi.io in 48 h, 16 "sweep stopped after N s", and 27 of 534 checks failing on the latest full sweep.

### B. Wrong photos
- **Name collisions.**
  - #473 "Sharks reportedly leaves Xi Lai Gaming": both photos are YNG Sharks frames ("YNG Sharks, Matheus "fra" Fragozo" and "… Wallacy "prozin" Sales"). The team name matched the player's handle.
  - #390 subject "nobody" (Trace) and #428 "Life" are common words, so the frames are whoever the search returned.
- **Unresolved subjects reach the photo picker:**
  - "Corp GC" (Karmine Corp GC) and "@KryonEsportsGG" (a handle);
  - "geng_gold", "MIBR GC" and "Team Solid";
  - "Kickoff Americas 2027" and "TESFED Türkiye Kupası 2026" (events).
- **Riot captions can be wrong** (Brain notes player-identity-ground-truth and quote-deck-face-check: Asuna's caption on a Jamppi frame, bang and Asuna mixed up). Nothing checks the face against the person.
- **The arena fallback is everywhere.** Slot 1 was a stock arena or crowd frame on 55 of 148 cards, and slot 2 on 55. Every tier-2 team gets the same five arenas: YFP, LEONES, ELEVATE, MEATZN, Sharper, PCIFIC, Galatasaray, Mandatory, Kryon, KEYD and Elevate. George's logos cover most of these teams.
- **Off-topic drafts reach the board.** #423 "【JDG LoL Roster Update】" is League of Legends, not VALORANT. Some headlines are not in English (#393 Turkish; #405, #412 and #415 Portuguese).

### C. "Photo on its way"
- Card photos are downloaded after the card exists, through the relay, by `desk/photofetch.py` each tick.
- Flickr's CDN answers the relay with HTTP 429 on every size of the photo. `cache/photofetch.fails` holds 140 such refusals for 14-18 Dec. The backoff is 2, 6, 20 and 60 minutes, and some slots took 6 to 14 tries.
- The Mac helper only takes a job after 6 minutes (`MAC_GRACE`) or 2 engine failures. Until a retry lands, the card shows "Photo on its way".

### D. No way to change a photo
The page cannot show a photo's caption, offer other photos or offer a logo. The engine answers `/board/lib/logo` with "Team logos are off in this beta."

## Lanes

| Lane | Worktree / branch | Owns |
|---|---|---|
| **intake** | `~/val-desk-wt/intake`, `lane/intake` | `engine/news/{x,triage,prefilter,reddit,vlrforum,prompts,draft,splits,_validate}.py`, the intake and triage parts of `engine/desk/tick.py`, the coverage rules in `engine/desk/results.py`, `engine/data/sources.json`, new settings for intake, `engine/tests/news/**` |
| **photos3** | `~/val-desk-wt/photos3`, `lane/photos3` | `engine/news/{photos,lpphotos,roster}.py`, `engine/desk/{photojobs,photofetch,photopick,facecrop,images,library,shrink}.py`, the photo endpoints in `engine/desk/board.py`, the photo-pick calls in `engine/desk/tick.py`, `engine/assets/**` (logos, models), `mac/**`, `engine/tests/core/test_photo*` and new photo tests |
| **page3** | `~/val-desk-wt/page3`, `lane/page3` | `page/**` |

`engine/desk/tick.py` is shared. Keep your edits in it small, in functions of your own where you can, and say in your handoff which lines you changed.

## Contracts between lanes

1. **Photo slots** (photos3 writes them, page3 shows them). A stored slot keeps its present fields and gains:
   - `kind`: "photo" | "logo" | "event".
   - `caption`: Riot's caption, or the Liquipedia file title; empty for a logo.
   - `credit`: a short source line, e.g. "Riot Flickr · VCT Americas 2026 Kickoff Media Day · 15 Jan 2026" or "Logo · Sentinels".
   - `check`: "face" (matched to the person's reference face) | "caption" (caption and rules only) | "logo" | "event".
   - `subject`: the person handle or team name shown, e.g. "BABYBAY" or "team:Weibo Gaming".

   `board_draft` and `/board/feed` rows carry `photoInfo: {"1": {kind, caption, credit, check, subject}, "2": {...}}`.
2. **Never "on its way"** (photos3, page3).
   - A news, results, stats or clip card is stored with bytes in both slots, or with a logo or event frame (instant, local bytes) in any slot whose photo is not ready.
   - A slot holding a stand-in may upgrade itself to the real photo when the photo lands, unless George set that slot by hand (`photoSetBy: "george"` on the slot).
   - The page never prints "Photo on its way". If a slot has no bytes, it shows a quiet placeholder and the card's photo options.
3. **Photo options** (photos3 serves them, page3 shows them):
   - `board_get /board/photos/<draftId>` returns `{id, slots: {"1": <slot info>, "2": <slot info>}, options: [<option>], subjects: [..]}`.
     - `<slot info>` = `{kind, caption, credit, check, subject, key}`, plus `photoSetBy: "george"` on a slot George set himself.
     - `<option>` = `{key, kind, subject, label, caption, credit, check}`, with `key` such as "flickr:<id>", "lp:<file>", "logo:<TEAMCODE>" or "event:<key>".
     - Options are grouped by subject: each person on the card, then each team, then event frames. Each group holds at most 8 photos, newest shoot first and never-used first. Each team gets its logo card.
   - `board_get /board/opt64/<key>?s=thumb[&part=N]` returns one option image in exactly the `/board/img64` JSON shape (`{mime, bytes, parts, part, data}` or `{missing, reason}`). A photo that a card already shows comes from that card's slot once the card's options have been read.
     - Since 18 Dec 2026 (#520, every alternative read "NO PREVIEW"): the desk makes an option's thumb the first time it is asked (Flickr's 1024 px `_b`, else the 800 px `_c`, through the relay and the face rails; `engine/desk/previews.py`). A miss carries `retry: true` (ask again soon) or `gone: true` (it can never show). The page asks again while the panel is open, never trusts a cached "missing", and leaves out tiles that are gone. The options answer never lists a photo the rails or Flickr refused.
   - `board_post /board/draft/<id>` `{action: "setphoto", slot: "1"|"2", key}` returns `{draft}`, with the slot's bytes ready at once when the option is banked or a logo, and `imgV` bumped. `{action: "swapphotos"}` swaps slots 1 and 2.
   - Until photos3 merges, page3 builds against a fixture with exactly this shape.
   - photos3 builds these on the picker that already exists in `engine/desk/library.py` (BOARD-CONTRACT §5: `/board/library`, `/board/lib/player`, `POST /board/draft/:id/pick/:slot`, the Mac helper's "lib" jobs), not beside it. The page reaches the engine only through the VAL Desk connector (`board_get` / `board_post`) and reads images as JSON (base64), which is why `/board/opt64` mirrors `/board/img64`.
4. **Logos** (photos3):
   - Every team in `seed/logos-kickoff-2027/` is mapped to its `roster_teams.json` row. List the teams that have no row; do not invent codes.
   - The logo cards are served as 5:7 JPEG, no smaller than 1000x1400.
   - A team without a logo card has no logo option. Do not draw one.
5. **Settings** go through `desk/settings.py` defaults with board-visible names. intake adds `trustedAggregators` and `discoveryDrafts`; photos3 adds `faceMatch`. Each lane documents its own.
6. **Relayed quotes** (intake writes them, page3 shows them).
   - A quote that an aggregator relays (for example RocketBullets: "saadhak on LEVIATÁN 2027: …") becomes a draft with `lane: "quotes"`, `category: "quote"`, `via: "xquote"` and `viaAccount: "RocketBullets"`.
   - Its copy uses the Quote Desk card format: `🎙️ Saadhak 🇦🇷 on LEVIATÁN's 2027 roster:` (a lower-case handle is title-cased, as on the Quote Desk's cards; George, 18 Dec), a blank line, then the quote in one pair of quote marks with each sentence its own paragraph, a blank line, then `[Source, Dec 17]` naming the original interview or stream, never the aggregator.
   - Flags come only from the roster and are never guessed. It needs two photos of the speaker (contract 2).
   - The page shows these in the Quotes tab next to the daily deck, newest first, with a small "via RocketBullets" label outside the copy.
7. **The off-season field.** George's logo pack is the 2027 Kickoff field: 32 partner teams, 11 qualified teams and 12 still in contention. A match, roster move or story about any of the 55 counts as a famous lineup for the desk's purposes this off-season (intake for coverage, photos3 for logos).

## Rules for every lane

- Work only in your own worktree, on your own branch, and commit there. Never push, never merge into main and never deploy. The coordinator merges, deploys and publishes the page. Never `git stash`.
- Never write to production Firestore or GCS, and never call board_post on the live desk. Real runs go in memory (MemoryStore) against real APIs, as rounds 1 and 2 did. Reading production is fine (the dumps above, or `fs.py`).
- Secrets: never print one. Pipe it with `gcloud secrets versions access latest --secret=<name> --project=valbot-desk` straight into an env var, and mask secrets in logs. Never read `~/.claude/settings.local.json`, `.dev.vars` or wrangler config.
- Spend caps per lane:
  - Anthropic: $3.
  - twitterapi.io: $1, at 1 request per second or slower (the live desk shares the key).
  - Flickr API: 150 calls, and stop at the first 429.
  - Flickr CDN through the relay: 60 downloads, and stop at the first 429.
  - Liquipedia: 30 calls, at least 2.1 s apart.
- Downloads: no new packages, models or files from the internet without the coordinator's OK. The engine venv has what earlier lanes used. The OpenCV SFace face-recognition model is **not** approved yet: build its hook behind `faceMatch` so it switches on when `engine/assets/models/face_recognition_sface_2021dec.onnx` exists.
- Tests: `cd engine && .venv/bin/python -m pytest -q` must pass in your worktree before you hand off (784 passed, 3 skipped at the start).
- George's copy rules stand: third-person news even for a player's own post, no bullet lists, English only, NEW 🚨 / LEAK 🚨 openers. @PolymarketVAL is VALORANT only.
- Hand off in `docs/lanes/<lane>.md`: what changed, proof from real runs, numbers before and after, which lines of shared files you touched, and anything George must decide.
