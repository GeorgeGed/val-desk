# Photos lane (branch lane/photos)

Every card gets two different, relevant 5:7 photos: Riot's Flickr first (valorantesports, vctamericas,
vctemea, vctpacific), the person's own VALORANT Liquipedia photo when Riot has none, the arena last. Code:
`engine/news/photos.py` (the picker), `engine/news/lpphotos.py`, `engine/news/moments.py`,
`engine/news/eventteams.py` (new), `engine/desk/photopick.py` (new: the lane's hooks), small hooks in
`engine/desk/tick.py`, `photojobs.py`, `board.py`, `library.py`; Mac helper `mac/photo_helper.py`;
read-only dry run `scripts/photo_dryrun.py`.

## 1. Audit: beta 1 against the n8n desk and the Quote Desk rails

Beta 1 ported n8n's search but not its rules. What was missing or wrong:

1. **Short handles never found.** A text search for "pho" matches every "Photo by" (79,837 hits on
   valorantesports), so draft 180 (RRQ sign pho) got the London arena although Riot has six photos of him.
2. **Background people never searched.** Draft 182 listed Xipto's five players and still got two arena
   shots; team stories had no team-shot rules (players walking off, backs to camera, were fine).
3. **No Liquipedia fallback, no iconic moments.** vctpacific's 2026 uploads have no captions or tags, so
   Pacific identities can't be verified on Flickr at all.
4. **Solo rule too loose.** "left to right", position markers and two quoted nicknames passed as solo.
   No role check (a coach's handle on a player's caption) and no homonym check (EDG's coach Autumn
   vs GE's player autumn).
5. **Ranking.** Portrait beat season, so old portraits led; the shoot came from Flickr's date taken, not
   the caption's date, so "another day" was often the same day.
6. **Rotation.** No 12-hour cooldown, no modern-first, no filter for photos already on the visible desk.
   The tick never added its own picks to the history; a photo the Mac helper refused never gave its
   reservation back and the replacement was never recorded; library and arena picks were never recorded.
   Production photo_uses had 0 rows.
7. **Game Changers.** "X GC" team names slipped through; a Game Changers story had no override.
8. **Slot 2** was often empty: no chain to a second subject, another shoot, the team or the background.
9. **Mac helper** shared one refusal streak for every host and did not accept liquipedia.net.

Found by the dry run and fixed: an unrostered handle matched anyone's caption (Riot's 2022 "Surf of
XERXIA" for the Xipto story); with all four arena frames on the desk the leads got one arena photo and an
empty slot 2; a Flickr 429 in a burst left every later draft on the arena.

## 2. Rules now enforced

- **Person photo**: that person alone in Riot's caption (Quote Desk rails: position markers, two quoted
  names, role and homonym checks), or Riot's own player tag with the team's fixture; leet handles folded.
  An unrostered handle needs a frame that names the story's team.
- **Current team and this season first**, then posed, portrait, newest. Shoot = caption's day.
- **Game Changers** frames never on VCT stories; a GC story keeps GC frames.
- **Short handles**: a search drowned in thousands of answers is asked again by Riot's exact tag.
- **Background people** (news lane photoPeople, the copy's names, names a post lists one per line) are
  searched; for a story with no person of its own, by their team's region account.
- **Team stories** get team group and celebration shots: faces (react, celebrate, lift, bow) before
  arrivals; walk-ons, walk-offs and huddles (backs) never; a team's own trophy lifts after its group shots.
- **Second photo**: a different person or another day's shoot: the second subject, the team, the
  background people, Liquipedia, moments, then a second arena frame. Never the same frame, never the
  same subject from the same shoot.
- **Liquipedia** (VALORANT wiki, allowed per George): the person's infobox photo, checked against the
  roster (ids, flag, real name, team), VALORANT era only (no other-game events, no year before 2020),
  at least 480 px wide; used when Riot has no unused solo photo; cached 14 days.
- **Game news** (agent, patch): iconic moments (14 trophy lifts) when the text names an event, team or
  history; otherwise the arena.
- **Cards that name no one** (Riot's Kickoff brackets and schedules, drafts 184-185): the teams the card
  names in order (a written matchup is its first two); else the region's best-known teams this season:
  a trophy this season, then last season (Champions counts twice Masters), then the desk's photo history
  of the last year. Several regions: the top team of the first two. Today: Americas LOUD + LEVIATÁN,
  EMEA Gentle Mates + FNATIC, Pacific Nongshim RedForce + Paper Rex, China EDG + Xi Lai Gaming.
- **Arena** only when nothing else passed; never for a named person who has any photo.
- **Rotation across the whole desk**: photo_uses per shoot, fresh first, then cooled (>12 h) newest-taken
  first, then the one shown longest ago; never a frame already on the visible desk (the board's 3 days).
  Every pick is recorded with its draft: story, story second, New photo, library ("manual"), arena,
  Liquipedia. A refused photo gives its reservation back; the replacement is recorded.
- **Flickr politeness**: 0.4 s between searches, one retry of a refused set, and after a 429 nothing is
  asked for five minutes; drafts picked during the pause are picked again 6 minutes later (three tries),
  replacing only stand-ins (empty, arena, trophy lift, Liquipedia).
- **Mac helper**: face rails (YuNet via the Quote Desk's cardcrop), requests downloads, CDN cooldown,
  JPEGs at most 280 KB; Liquipedia downloads paced 2.1 s with their own cooldown, never walking getSizes.

## 3. What changed

| File | Change |
|---|---|
| `engine/news/photos.py` | rails, tag search, season-first ranking, team verbs, rotation, avoid set, second-photo chain, Liquipedia and moments, 429 pause, `pick["why"]`, `pick["paused"]` |
| `engine/news/lpphotos.py` (new) | Liquipedia infobox photos: paced, gzip, vetted, era rule |
| `engine/news/moments.py` (new) | n8n's MOMENTS plus 2025-2026 winners; `pick_moments`, `team_moments` |
| `engine/news/eventteams.py` (new) | teams for cards that name no one |
| `engine/desk/photopick.py` (new) | PhotoLane: story names, text, visible desk, Liquipedia cache, `pick()`, retry fields, `upgrades()` |
| `engine/desk/tick.py` | every pick through `PhotoLane.pick`; uses recorded per draft; step "photos" (retries); queue kind "repick" |
| `engine/desk/photojobs.py` | `same_shoot`, `next_candidate` per slot, uses with draft, `release_uses` on reject |
| `engine/desk/board.py` | New photo records its use; POST `/board/repick` |
| `engine/desk/library.py` | manual picks recorded |
| `mac/photo_helper.py` | liquipedia.net allowed, per-host pacing and cooldown |
| `scripts/photo_dryrun.py` (new) | read-only dry run (writes refused), proof in `proof/` (gitignored) |

The photo-job API is unchanged. Drafts may carry `photoRetryAt`, `photoRetries`; draftx carries
`photoWhy`; photo_uses rows carry `draft`; Liquipedia answers live in `cache/lp-<key>`. A test's
`pick_photos` stand-in with the old signature still works (keyword arguments are filtered).

## 4. Re-pick existing drafts (admin)

After deploy, through the VAL Desk connector:

    board_post {path: "/board/repick", body: {"drafts": [180, 181, 182, 183, 184, 185]}}

or `{"days": 3}` for every draft of the board's window except posted, duplicate and quote drafts. The
next tick does it (queue kind "repick"). It replaces stand-ins only (empty, arena, trophy lift,
Liquipedia); `"force": true` also replaces a Riot photo an older picker chose, never George's upload or a
quote card, and never while Flickr refuses. Drafts 180-185 hold arena photos or none, so no force needed.

## 5. How to test

    cd ~/val-desk-wt/photos/engine && ~/val-desk/engine/.venv/bin/python -m pytest -q
    361 passed, 2 skipped (e2e needs val-board beside val-desk; live smoke needs LIVE=1)

    cd ~/val-desk-wt/photos/mac && ~/valorant-quote-bot-n8n/.venv/bin/python -m pytest -q test_photo_helper.py
    30 passed

Dry run (reads Firestore, Flickr and Liquipedia; writes nothing; refuses any store write):

    cd ~/val-desk-wt/photos && GTOKEN="$(gcloud auth print-access-token)" \
      FLICKR_KEY="$(gcloud secrets versions access latest --secret=flickr-api-key --project=valbot-desk)" \
      ~/val-desk/engine/.venv/bin/python scripts/photo_dryrun.py 180 181 182 183 184 185

Crops: `~/valorant-quote-bot-n8n/.venv/bin/python mac/photo_helper.py --crop PHOTO proof [--group|--stage]`.

## 6. Proof: dry run 14 Dec 2026 00:12 UTC (13 drafts, 2,355 photo uses, 63 photos on the desk)

| Draft | Beta 1 | Image 1 | Image 2 |
|---|---|---|---|
| 180 RRQ appoint pho | arena | Riot 55243413711, pho alone, VCT Americas Stage 1 Day 10, 1 May 2026 | Riot 54418435994, pho alone, 29 Mar 2025 |
| 181 Xipto back in VCT Pacific | arena | Liquipedia "Xipto doffy at VCT Pacific Stage 2 2026" | Liquipedia "Xipto Canady at VCT Pacific Stage 2 2026" |
| 182 Xipto qualify | arena | Liquipedia "Xipto Surf at VCT Pacific Stage 2 2026" | arena (doffy and Canady are on 181) |
| 183 (duplicate of 180) | none | Riot 54301122103, pho, 1 Feb 2025 | Riot 54799114667, RRQ celebrate, Champions Paris 2025 |
| 184 Americas Kickoff bracket | none | planned LOUD: Riot 55597249894, LOUD, Champions Shanghai Grand Finals (00:33 run) | planned LEVIATÁN; Flickr paused after one search, so LOUD's 2022 trophy lift stood in (the retry replaces it; unit-tested, not seen live) |
| 185 three-region brackets | none | planned LOUD | planned Gentle Mates (not run: Flickr was pausing) |
| 179 Nbs quote | quote | Riot 55582365623, Champions Shanghai 2026 | Riot 55494993400, Americas Stage 2 2026 |
| 24 Subroza quote | quote | Liquipedia TSM_Subroza.jpg (Flickr refused) | arena (Flickr refused; would be retried) |

Also 177 cortezia, 176 zikz, 173 Timotino, 162 Sideshow and 76 Demon1 each got two solo Riot photos from
two different shoots. Full output: `proof/dryrun.txt`, `proof/dryrun.json`, `proof/dryrun-184.txt`.

Crops through the helper's face rails, in `~/val-desk-wt/photos/proof/` (1000x1400 full and 360x504 thumb,
all under 280 KB): `180-1-pho-2026`, `180-2-pho-2025-backstage`, `181-1-doffy-liquipedia`,
`181-2-canady-liquipedia`, `182-1-surf-liquipedia`, `183-1-pho-2025-arrives`, `183-2-rrq-group`,
`179-1-nbs-2026`, `24-1-subroza-liquipedia`, `moment-loud-champions-2026`. Checked by eye: the three pho
frames show the same man in EG kit; the Xipto files show Xipto jerseys; 183-2 is an RRQ player
celebrating. Identity comes from Riot's captions, tags and Liquipedia's file names, not face matching.

## 7. Deploy notes

- Engine: redeploy val-desk from the merged main. No new packages. New tick step "photos", queue kind
  "repick", route POST `/board/repick`. The retry query (`photoRetryAt <= now`) uses Firestore's
  automatic single-field index.
- Liquipedia is called from Cloud Run (liquipedia.net/valorant/api.php, MediaWiki API, not LPDB): at most
  two calls a pick, 2.1 s apart, cached 14 days. Optional env `LIQUIPEDIA_UA`.
- Mac helper: launchd runs `~/val-desk/mac/photo_helper.py` from the main checkout, so the merge is live
  on the next minute; nothing to reinstall. `~/val-desk/mac/config.json` has no `allowed_hosts`, so
  liquipedia.net is allowed by default. An engine deployed before the helper is merged gets its Liquipedia
  jobs refused, and those slots fall to the next candidate.
- Flickr's API answered 429 to this lane's dry runs from 00:12 to at least 00:33 UTC on 14 Dec while
  production drafted nothing (the key is shared with the Quote Desk). If it still pauses at deploy, the
  re-pick keeps stand-ins and retries on its own.

## 8. Known gaps

- vctpacific's 2026 uploads have no captions or tags; Pacific players without a Liquipedia photo fall to
  the team or the arena.
- No face recognition: YuNet finds faces, it does not say whose.
- Bracket images are not read; matchups count only when written. The results lane's schedule could
  supply first matchups later.
- "Best-known" leans on 14 trophy lifts (no 2024 Masters Madrid or Shanghai lifts) and the desk's last
  year, so off-season roster news counts (Gentle Mates lead EMEA).
- Four arena frames, all Masters London 2026.
- A player who just moved has old-team photos (pho in EG kit on the RRQ story) until Riot shoots him.
- Quote drafts keep the Quote Desk's photos; duplicates get no pick from the tick (re-pick by id works).
- The Liquipedia User-Agent has no contact address.

## 9. Questions for George

1. When every photo of a subject is already on the desk: repeat the one shown longest ago (now), or the
   arena?
2. A player who just changed team: his old-team photo first (now), or the new team's group shot?
3. Bracket cards with no team: LOUD + LEVIATÁN for Americas, Gentle Mates + FNATIC for EMEA. Right, or
   a fixed list per region?
4. Which contact may go in Liquipedia's User-Agent?
5. More arena frames (each league's own venue) for event cards?
