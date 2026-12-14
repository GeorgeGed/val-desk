# Sources lane, round 2 (branch lane/sources)

George, 14 Dec: "Add the Spike. Add VLR. Add the forums. Add Reddit. Add Twitter accounts... as much as you can...
constantly updating 24/7." This lane owns intake breadth, freshness and cadence. Judging, drafting and dedupe stay
with the desk lane.

## What changed

**New sources.** Each has its own module producing RawItems, its own lane (`via`), a sources.json row, a health
note, a settings switch, and tests on pages recorded from the real sites on 13-14 Dec.

| Source | Module | Lane | Every | Switch | What it keeps |
|---|---|---|---|---|---|
| VLR forums | `news/vlrforum.py` | vlrforum | 5 min | vlrForumOn | New threads in the news forums with news-like titles, younger than newsMaxAgeHours. Reads each thread page; an X post the thread cites becomes `echo_of`. |
| Riot's sites | `news/riotnews.py` | riot | 15 min | riotNewsOn | News cards on playvalorant.com and valorantesports.com from the last 36 h. An article on both sites is stored once. |
| Reddit | `news/reddit.py` | reddit | 5 min | redditOn | r/ValorantCompetitive: link posts, News/Esports/roster flairs, own posts with 25+ upvotes. r/VALORANT: Riot's own posts and News/official flairs only. Discovery tier: leads unless they relay a report. |
| Liquipedia transfers | `news/lptransfers.py` | lptransfers | 30 min | lpTransfersOn | Rows of the Transfers portal for roster teams and people, through the relay. Never two parse calls within 30 s; rests 30 min after a 403 or 429. |
| Birthdays | `news/birthdays.py`, `tick.birthdays` | birthday | daily, 09:00 London | birthdaysOn | Port of n8n VAL 31: "🎂 NRG 🇺🇸's mada 🇨🇦 turns 23 today", players only, from the roster's birth dates. The card is a news draft with two photos from the photo lane, made once (item `birthday:<handle>:<year>`). |
| 3 more feeds | `news/rss.py` | rss | 5 min | per row | Esports Insider, Valorant Zone (Portuguese), VALORANT4JP (Japanese). |
| 227 more X accounts | `news/x.py` | x | see below | per row | 491 accounts in all (264 before). Of the new ones, 201 are official: 135 players and staff (speakers), 44 multi-game orgs, 15 team accounts, 6 leagues, 1 Riot staffer. The other 26 are 12 trusted reporters and 14 signal accounts. Fast list: 40 (23 before). |

Shared pieces:
- `news/relay.py` is the relay client (ROUND2 contract 4). It is identical to main's copy.
- `news/web.py` is the page reader: user agent, timeouts, and relay routing for the relay's hosts.

**Echoes.** A forum thread, Reddit post or Liquipedia row that cites an X post the desk already read is skipped as
"already read as x:<id>". This also works within one tick.

**Org-account filter.** The 44 multi-game org accounts (NAVI, FURIA, Vitality, FNATIC...) carry
`"filter": "valorant"`. Their posts are read only when they name VALORANT (the game, VCT, a VAL tag, RBHG, Game
Changers) or read like a roster move. Roster words are recognised in eight languages.
- On the real day: 243 org posts read, 10 kept. The kept ones include RRQ's "WELCOME TO THE KINGDOM, RRQ @phoFPS!",
  LOUD's RBHG exit and KRU's Kickoff bracket post.
- Bare "Kickoff", "roster", "official" and "join us" no longer count. The replay drafted Vitality's Rocket League
  "Kickoff LAN London" as VCT news before this change.

**Cadence.** Every source runs on its own clock inside the 2-minute tick:

| | Before | Now |
|---|---|---|
| X full sweep | every 10 min (10 queries, 264 accounts) | every `xFullMinutes`, default 5 (19 queries, 491 accounts) |
| X fast sweep | other ticks, 1 query (23 accounts) | other ticks, 2 queries (40 accounts) |
| RSS | with the full sweep (10 min) | 5 min |
| VLR forums, Reddit | none | 5 min |
| Riot | none | 15 min |
| Liquipedia transfers | none | 30 min, through the relay |
| Birthdays | none (n8n VAL 31, dead since 11 Dec) | once a day, 09:00 London |

**Age bar.** The forum and Reddit readers follow the desk's `newsMaxAgeHours` (12 h, from main). They no longer
fetch pages the prefilter would only call stale.

**Real-run script.** `scripts/sources_dryrun.py` runs the intake for 24 h in memory against the real sources and
prints counts by source, quiet accounts, skip reasons, lane notes, errors and spend.
- `--x new` reads only the X accounts main does not have.
- `--x none` reads no X at all.
- `--json` writes the items for `replay_news.py`.

## How it was proved

Tests: `cd engine && .venv/bin/python -m pytest -q` gives **696 passed, 4 skipped** (main merged in).

New test files:
- `tests/news/`: test_vlrforum, test_riotnews, test_reddit, test_lptransfers, test_birthdays, test_rss_sources,
  test_x_filter.
- `tests/core/test_sources_tick.py`: the clocks, switches, echoes and birthdays.
- `tests/e2e/test_sources_e2e.py`: one real-shaped tick through every new source.

**Real run**, in memory against the real sites: 14 Dec, 02:50 UTC, the last 24 h, `--x new`.

| Source | Read | Notes |
|---|---|---|
| X, 227 new accounts | 436 posts from 82 accounts | 145 accounts were quiet. 243 posts came from the org accounts and the filter keeps 10. |
| Esports Insider / Valorant Zone / VALORANT4JP | 6 / 4 / 25 | 1 / 3 / 1 of them from the last 24 h. The rest is each feed's backlog. |
| r/ValorantCompetitive | 13 kept of 31 posts | 2 skipped as questions. |
| r/VALORANT | 0 of about 100 posts | No Riot or News-flair post that day. |
| VLR forums | 0 | The list page shows the newest 30 threads: about an hour of grand-final chatter. |
| Riot sites | 0 | The newest card on both sites was the 11 Dec Game Changers news, older than 36 h. |
| Liquipedia transfers | 2 | First try: 429 through the relay. Second: pho to RRQ (an echo of RRQ's own post), and xavi8k to RRQ (older than a day). |

X spend for the run: $0.078. One packed X query got a 503, which is not charged; its 25 accounts kept their
watermarks for the next sweep.

**Judged.** I took the 228 items from the last 24 h that the live desk had not read. That was checked against a
read-only 26 h export of its items and `/board/feed`. I replayed them with real Haiku triage and Sonnet drafts
(`replay_news.py --live`, $0.76):
- 106 skipped by the prefilter (91 player chatter).
- 93 rejected by triage (20 "other game": FURIA's CS2 Major win filled the Brazilian and Turkish reporters' feeds).
- 12 leads, 16 drafts, 1 duplicate.

**Five stories were new to the desk, not the fifteen asked for.** The rest of the day was the Kickoff draws, RBHG
and RRQ's moves, which the desk's own 264 accounts already had. The new sources were not faster on those: 4 min
earlier on the EMEA draw, later on the others.
1. FNATIC may go into court-appointed administration (@kuulvibes, Turkish, 13 Dec 21:31 UTC). Drafted:
   "SOURCES 🚨: FNATIC 🇬🇧 could reportedly be placed under court-appointed administration, after a lender asked a
   court on December 9 to hand control of the company to officials."
2. aspas plays for FUT Esports at the TESFED Turkish Cup (@nandoshowww, Portuguese, 19:18). Drafted:
   "SOURCES 🚨: aspas 🇧🇷 will reportedly line up for FUT Esports 🇹🇷 at the TESFED Turkish Cup 2026..."
3. Saadhak rules out retiring (Valorant Zone article, 21:55). Drafted.
4. Fire Flux sign the REIGNITED roster for TESFED (@kuulvibes 21:14, @2COX1NUT 21:59). Drafted, then held by the
   desk lane's rule "no named person for a person event".
5. "Riot not to continue with Ender" (r/ValorantCompetitive, News flair, 14 Dec 02:04). A lead.

Also new, but turned down by triage:
- Riot's three rumoured games, one an extraction shooter set in VALORANT's world (@kuulvibes).
- A "Tung Tung Sahur Vandal" skin claim (@ValorantUpdated), left as a lead.

New details on stories the desk had:
- Esports Insider: RRQ reunite autumn and xavi8k under head coach Faded. The desk drafted xavi8k only.
- VALORANT4JP: the Pacific Kickoff is at centralwOrld LIVE, Bangkok, 11-31 Jan.
- @nandoshowww: LOUD's bye in the Americas Kickoff.

**Found by the real runs and fixed.**
- Arctic Shift answers "Timeout. Maybe slow down a bit" (HTTP 422) to 100-post pages, so the reader asks for 25 a
  page.
  - The busy answer comes and goes within seconds: a probe got 422, 422, then 200 five seconds on.
  - It now gets two more tries, 5 s and 10 s apart. A subreddit still refused leaves the other for the next run,
    with both windows kept.
- The forum's age bar applied only on the first run. It now applies on every run.
- The org accounts flooded intake (NAVI 42 posts, FURIA 38: CS2, PUBG, Halo, replies), hence the filter. The
  Rocket League false positive is covered above.
- A Liquipedia 429 now says who refused: "HTTP 429 from Liquipedia" or "from the relay (<reason>)".

**After merging main.**
- No-X real run of the merged code (03:20 UTC):
  - 6 feeds: 81 items, 10 to triage.
  - Forum list and Riot's two pages read.
  - Arctic Shift busy. That led to the retry fix; a direct run then read 9 posts in 10 s.
  - Liquipedia: 429 through the relay.
- Birthday cards, in memory with live Flickr. thyy (15 Dec), cortezia and mada (16 Dec) each got two photos, using
  16 Flickr calls. thyy's second photo is the photo lane's Pacific-arena event frame.

## Cost

- **X, before:** the live desk's health shows $0.0955 for 350 calls between 00:00 and 03:16 UTC today. That is
  about $0.70 a day.
- **X, after:**
  - Calls: 19 queries every 5 min (288 sweeps) plus 2 fast queries on the other 432 ticks. That is about 6,300
    calls a day, about 2.5 times today's.
  - Posts: about twice as many.
  - Total: **about $2 a day**, under the $5 cap. This is an estimate, not a measured day.
  - The org filter runs after fetching, so it does not lower X cost. It keeps about 230 posts a day out of the
    desk.
- **Claude:** judging and drafting a day of the new items cost $0.76 in the replay. With main's lower draft bar
  (40), plan on about $1 a day more.
- **Free:** Arctic Shift, VLR, Riot's sites and the feeds. Liquipedia gets at most 48 calls a day (one per 30 min).

## Deploy notes

- **No new env vars or secrets.** Main's deploy.sh already sets `RELAY_URL` and the `RELAY_KEY` secret
  (`relay-key:latest`). Without them the Liquipedia lane says "Waiting for the relay" and everything else runs.
- **New settings, defaults apply with no migration:**
  - `xFullMinutes` 5 (allowed 2-30). Set it to 10 for round 1's X pace.
  - `vlrForumOn`, `redditOn`, `riotNewsOn`, `lpTransfersOn`, `birthdaysOn`, all true.
- **sources.json ships in the image:** 504 rows (267 before). George's on/off toggles still apply by id.
- **First full sweep after deploy:** the 227 new accounts have no watermark, so their queries read the last 24 h.
  - Expect about 450 posts and about $0.10 of X calls, possibly over two ticks.
  - Posts older than newsMaxAgeHours are skipped before triage.
  - The first birthday card is due 15 Dec, 09:00 London (thyy).
- **Health:** new lane notes for rss, vlrforum, reddit, riot, lptransfers and birthdays. A switched-off source
  shows "Off in settings.".
- **Merge:** main (a2a913b) is merged into lane/sources. The conflicts in settings.py and tick.py were additions on
  both sides; both were kept.

## Not verified

- **From Cloud Run:** Arctic Shift, the forum pages, Riot's two pages and the three new feeds were only read from
  the Mac. VLR already answers Cloud Run for results.
- **Liquipedia through the relay is intermittent:** 2 of 4 reads today got 429. The live desk's own Liquipedia
  calls got 429s between 00:42 and 02:28 UTC too. At one read per 30 min, the lane needs one success every few
  hours.
- **Birthday photos from Cloud Run:** proved from the Mac only.
- **Arctic Shift has no uptime promise:** it is run by volunteers. When it is down or busy, Reddit waits and its
  health note says why.

## Questions for George

1. **Reddit.** The desk reads r/ValorantCompetitive and r/VALORANT through Arctic Shift, a free public copy of
   Reddit, because Reddit blocks the desk (Google's servers, Cloudflare and the Mac all get 403). It needs no
   account. Would you rather the desk read Reddit itself? Then:
   - Signed in, open reddit.com/prefs/apps and click "create another app".
   - Choose "script", name it val-desk, and set the redirect URI to http://localhost:8080.
   - Send the client ID (the line under the app's name) and the secret.

   The desk would need a small change to use them. Whether Reddit lets a registered app in from Google's servers
   is untested.
2. **Birthday cards.** They come at 09:00 London for every player on the roster's 50 teams, in VAL 31's words
   ("🎂 NRG 🇺🇸's mada 🇨🇦 turns 23 today") rather than "NEW 🚨:". Keep that?
3. **Regional reporters.** Most of what the desk lacked came from Turkish and Brazilian reporters. Want more of
   them for Korea, Japan, China and SEA?
