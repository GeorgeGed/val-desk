# Desk lane, round 2 (branch lane/desk)

The desk lane owns how news cards are judged, written, deduplicated and kept fresh. George's round-2 notes:
not enough news ("only got like 8 posts"), stale cards ("some of these are yesterday"), "Remove sources from your
vocabulary", one card per move ("make them into different tweets"), and the same story twice (drafts 181 and 182).

Code: `engine/news/_resolve.py`, `prompts.py`, `copycheck.py`, `draft.py`, `_validate.py`, `triage.py`,
`prefilter.py`, new `splits.py` and `samestory.py`; `engine/desk/newslane.py`, `tick.py`, `board.py`,
`settings.py`, `drafts.py`; `scripts/replay_news.py`.

## 1. What changed

**Opener (contract 1).** Every news card opens "NEW 🚨:"; a datamined game leak opens "LEAK 🚨:". No other opener
exists (`_resolve.OPENERS`, `opener_for`). George's n8n prompts stay verbatim (`N8N_EXTRACT_EVENT_MD`,
`N8N_WRITE_COPY_MD`); the desk's changes to them are one listed set (`prompts.DESK_EDITS`) that tests pin.
A claim that is not confirmed still says "reportedly" in the body and keeps its [@source] credit. The copy check
fixes a retired opener ("SOURCES 🚨:", "REPORT", "BREAKING", "OFFICIAL", "RUMOUR", "UPDATE") to "NEW 🚨:" without a
rewrite, and a confirmed story worded as "reportedly" is now a copy problem that gets rewritten.
`POST /board/admin/openers` rewrites the stored news drafts that still open with a retired opener (caption, alts,
stored copy, rev + 1; `{"dryRun": true}` lists them first; `days` 1-60, default 30).

**A team's own announcement is confirmed** (draft 180). A post that quotes the account the story is about is
confirmed news: the team's account for a team's move, the player's or staff member's own account for their own
move, a league account for its league. The accounts come from sources.json (official X accounts),
team_accounts.json (47 teams, 136 staff) and the roster's people (`newslane.official_accounts`). The exact draft
180 item (RocketBullets quoting @teamrrqofficial) now writes "NEW 🚨: Rex Regum Qeon 🇮🇩 have appointed pho 🇺🇸
as their new assistant coach for 2027." with no "reportedly" (tests in `tests/news/test_own_announcement.py`).
It stays "reported" when the claim is only in the reporter's own words, is a rumour, or comes from another
team's, a fan's or Riot's account about someone else.

**More cards.** The drafting bar drops from 55 to 40 (`draftMinScore`; production has no saved value, so the
default governs). Triage scores any real news 40 or more and lists what counts: roster moves of VCT,
Challengers, Ascension and Game Changers players, coaches and staff (signings, departures, benchings, trials,
free agency, rumours by known reporters), team, league and event announcements (brackets, draws, schedules,
venues, formats, partnerships, qualifiers), game news (patches, agents, maps, notable bundles), player drama,
records, milestones and awards, and org business. Never news: questions, polls, memes, ads, giveaways, fan
edits, match-day hype with no news, match results. The prefilter no longer drops Game Changers.

**Freshness (contract 2).** New setting `newsMaxAgeHours` (default 12, 1-48). The desk never judges or writes a
post older than that: intake skips it, triage marks a waiting one "stale", and a post judged in time but not
written in time becomes a lead: "Older than 12 h: the post is from 13 Dec 11:00 UTC. Restore it and ask for a
redraw to write it." Every 30 minutes an unsorted news draft whose original post (else the draft) is more than
24 h old moves to skipped with `skipReason` "Older than 24 h: the post is from ..." (in the feed). Drafts George
touched (edited, moved, in work, restored) stay.
No exception for a story the desk never covered: draft 191 (xavi8k to RRQ, post 13 Dec 00:42, card 14 Dec 00:40)
was exactly that, and it is the card George called stale. A missed story still shows as a lead he can restore,
and `newsMaxAgeHours` is the switch if he wants older news.

**One card per story in a post.** Triage lists a post's other stories, each with `new` (news now, or an earlier
change listed as context). `news/splits.py` keeps the new ones that have a news kind and name a person, team or
VCT region the post itself names (up to 9). `splits.group` then decides the cards: one team's roster moves are
one story however many people they name (see the next paragraph), so a post splits only into other teams' moves
and other regions' announcements, at most 6 cards per post. Each extra card becomes its own item `<key>#<n>`
with a `focus`; the copy prompt writes only the focus story and never mentions the post's others. Photos follow
each card's own subject. Each card is deduplicated on its own: a story the board already has joins that card. A
list of earlier changes around one new announcement ("All 4 RRQ changes: autumn, xavi8k, Faded, pho" quoting
RRQ's pho post) stays one card, the pho card.

**One team's moves are one card (live bug, 14 Dec 03:26 UTC).** @2COX1NUT's post about Fire Flux signing the
REIGNITED roster (five players and Gen1us as head coach) made drafts 264-270 on prod, one near-identical card per
person, because the triage prompt said each person in a list is a story of its own.
- In one post: one team's signings, departures, a roster pickup, players plus a coach, or a coaching staff are
  one card, written from the whole post. The item gets `people` (not a focus, so the post keeps the keys of one
  story). The writer is told to name every one of them, each with the roster's verified flag, else the flag the
  post writes beside the name. A name with neither holds the card instead of getting a guessed flag, and anyone
  left out shows in the draft's checks. Moves by another team, or another region's announcement, still get a
  card each, and several moves by that other team are one card. The exact post now makes one card (real call):
  "NEW 🚨: Fire Flux 🇹🇷 have reportedly agreed a deal with the REIGNITED lineup, which will play the TESFED
  VALORANT tournament. The squad is baha 🇹🇷, deminatiX 🇹🇷, dRKY 🇹🇷, Nyanist 🇹🇷 and b0nasera 🇹🇷, with
  Gen1us 🇹🇷 as head coach. [@2COX1NUT]"
- Across posts (one tweet per player): a roster post joins the open card of the same team's moves the same way
  (in: signing, coach, stand-in, trial; stay: extension, contract; out: departure, bench, inactive, free agent)
  whose post is within 6 h of it. This happens before any key or model call (`tick._join_roster`); talks
  (NEGOTIATION) never join.
  - A post that names nobody new just joins the card's sources ("Joined #N, the card for Fire Flux's moves").
  - A post that names someone new is written into the card when three things hold: George has not touched the
    card (copied, edited, moved, in work, redraw pending, scheduled or posted), the post is as sure as the card
    (a report never goes into a confirmed card), and the new copy would not hold a postable card. The card is
    rewritten from all its posts so the caption lists everyone (rev + 1, at most 6 rewrites a card), and the
    reason says "(added dRKY)".
  - Otherwise the post makes its own card, so a new name is never hidden.
  - A confirmed post still replaces a "reportedly" card the usual way.
  - The merged post becomes the card's item, so a later redraw keeps everyone. A name a post only mentions,
    which the writer already saw and left out, does not cause another rewrite.
  - Real calls, with RRQ's three welcome posts an hour apart (really 10, 12 and 13 Dec): one card, "NEW 🚨: Rex
    Regum Qeon 🇮🇩 have signed autumn 🇦🇺, pending Riot approval. The Pacific side also bring in xavi8k 🇵🇭, the
    2026 VCT Pacific IGL of the Year, and pho 🇺🇸 as assistant coach for 2027."
- Two flag fixes came out of these runs:
  - A flag the post writes counts only on the name's own line. In a flag-first list ("🇹🇷 baha\n🇧🇷 dRKY"),
    baha used to get dRKY's flag.
  - Two people with one name are also told apart by the person's own X account or full name. RRQ's welcome post
    ('Kale "Autumn" Dunne ... @autumnfps') gave GE's autumn EDG's Korean coach's 🇰🇷.

**The same story once.** A story the board already has no longer makes a second card in the duplicate column:
its post joins the existing card's sources (up to 8) and the item records the card (`status: duplicate`,
`draftId`, `reason: "Same story as #N: ..."`). It is found by the keys (event keys, team-day, region-day, the
post's own words), by `src|<status id>` (a post, a quote that only reacts to it, two accounts quoting one post,
or a copy whose claim is the quoted post's are one story), and by `news/samestory.py`: before writing, one haiku
call compares the post with the cards of the last 48 h that share a person, team or region with it (the
`cache/newsrecent` list; a split post's own cards are never compared). The prompt says a draw, bracket or
seeding of one event in one region is one story, a multi-region round-up repeats the region cards, and an
event's draw and its dates are two stories. Three cases still make a card: a held card George has not touched
gives way to a postable version (as before); an unsorted card he has not touched that words the news as a report
("reportedly", "according to") gives way to the confirmed news ("Same story as #N, now confirmed", its sources
move to the new card), but only when the confirmed copy can be posted; a confirmation 6 h after a report he
already posted is a follow-up card. A detailed card from a news site is never replaced by a thinner league post
just because the league post is "confirmed": the site's card does not hedge, so it stays and the league post
joins it. When a post is written and then joins a card anyway, the item keeps `foldedCaption` and `foldedHold`.

**Not news goes to skipped.** When the writer finds no news in a post triage passed ("not news: ..."), the
empty draft now goes to skipped, like a match result, instead of sitting in held.

**Two people with one name.** The roster has two "autumn"s (EDG's Korean coach, GE's Australian player), and
the first row always won, so the pho card said "Autumn 🇰🇷 ... arrived from GE". `roster.find_person` now lets
the post decide: the flag it writes beside the name, else the team it names. Without a post, or with one person
by that name, nothing changes.

## 2. Proof

**Tests.** `cd engine && .venv/bin/python -m pytest -q`: 709 passed, 4 skipped on main 6653b9d plus the
roster fix (696 before it). Earlier: 562 passed with main 655c71b merged in (494 on the lane alone; 457 before
the lane).
Roster fix (14 Dec): in `tests/core/test_desk_lane.py`:
- the Fire Flux post, one card listing all six;
- a three-team round-up still split, one card per team;
- the one-by-one reveal, with a rewrite, then a join without one;
- a copied card, a departure and a post 7 h later staying apart;
- a redraw keeping everyone, and a mention alone causing one rewrite only;
- a report never written into a confirmed card;
- a round-up's part joining a team's card;
- a rewrite that would hold a postable card.
Also: `tests/news/test_splits.py` (the exact post through finish_verdict and `group`), `tests/news/test_draft.py`
(everyone named, flags checked, no flag holds), `tests/news/test_roster.py` and `test_own_announcement.py` (flags
on their own line, namesakes by account or name), and the e2e same-story test (a quick join, no model call).
New: `tests/news/test_splits.py`, `tests/news/test_own_announcement.py` (draft 180 exactly, plus the two
autumns), and many in `tests/core/test_desk_lane.py` (opener route, freshness and the 24 h sweep, splits, cap of
6, same story joins its card, no candidate means no haiku call, held and reported cards giving way, a detailed
card that does not hedge keeping its story, not news to skipped, the same tweet never twice, two accounts
quoting one post, the recent list after a deploy, a region card from a round-up article keyed like the league's
post), with fakes for the same-story call in `tests/core/conftest.py` and `tests/e2e/test_tick_e2e.py`.

**Real run.** `scripts/replay_news.py` replayed the live desk's last 24 h (190 x and rss items, 13 Dec 02:50
to 14 Dec 02:10 UTC, read with board_get only) through the branch in memory, with real haiku and Sonnet calls.
Nothing was written to Firestore or GCS and nothing was posted. The same items on the live desk made 7 postable
cards: 180 (pho, "reportedly"), 181 and 182 (Xipto twice), 186 (THESPIKE, all three regions) and 190, 199 and
210 (the EMEA, Americas and Pacific draws), so 5 stories (186 repeats the three draws).

The branch makes 13 postable cards from the same items, plus 1 held. 23 more posts joined a
card instead of making one, 2 cards gave way, and 3 drafts went to skipped (a match result, two with no news).
Of 190 items, 83 stop at the prefilter (77 are players' own posts about their matches; I read all 77 and none
is news) and 65 at triage (41 match chatter, the rest hype, memes, questions and ads).

Kept from the live board, now once each and better:
- #11 "NEW 🚨: Rex Regum Qeon 🇮🇩 have appointed pho 🇺🇸 as their new assistant coach for 2027. He is the
  fourth addition to the RRQ rebuild, after autumn 🇦🇺 and xavi8k 🇵🇭 arrived from GE and Faded 🇺🇸 came over
  from EG. [@teamrrqofficial]" Confirmed (draft 180 said "reportedly"). VALO2ASIA's earlier "reportedly" card
  gave way to it ("Same story as #11, now confirmed").
- #3 Xipto: "NEW 🚨: XIPTO ESPORTS 🇹🇭 have reportedly qualified for VCT Pacific Kickoff 2027 after winning the
  SEA Qualifier. The runners-up still have another chance to qualify through the LCQ. [@VALO2ASIA]" One card
  (drafts 181 and 182 were two); vctpacific, Sheep_VALORANT and RocketBullets joined it.
- #14, #15, #16: the Americas, EMEA and Pacific Kickoff draws, each with its matchups. THESPIKE's one article
  became three cards, one per region, and each region's league posts, VLR.gg and Sheep_VALORANT joined its card.
  There is no fourth THESPIKE card for all regions (draft 186).

New, not on the live board:
- #8 "NEW 🚨: The VCT Pacific Kickoff LCQ will run from December 17 to 20. It is the final chance for teams to
  qualify for Kickoff in Bangkok." (vctpacific)
- #10 "NEW 🚨: Saadhak 🇦🇷 of KRÜ Esports 🇦🇷 says he has no plans to retire yet. He pointed to a veteran who
  took a third major title at 35 as his inspiration to keep competing." (his own post)
- #13 "NEW 🚨: The Sen City Classic lineup reportedly includes FNATIC 🇬🇧, 100 Thieves 🇺🇸 and LOUD 🇧🇷 so far,
  alongside hosts Sentinels 🇺🇸. The off-season event is said to take place next week. [@rickezn]"
- #4 "NEW 🚨: WsLeo 🇹🇼 has reportedly been named the number one CN Rookie of the Year at the VALO2ASIA Awards
  2026. The 25-year-old plays for Xi Lai Gaming 🇨🇳. [@VALO2ASIA]"
- #5 "NEW 🚨: Splash 🇮🇩 has reportedly been named the #2 CN Rookie of the Year at the VALO2ASIA Awards 2026.
  The 19-year-old plays for TYLOO 🇨🇳. [@VALO2ASIA]"
- #6 "NEW 🚨: f4ngeer 🇷🇺 has reportedly been ranked third in the CN Rookie of the Year list at the VALO2ASIA
  Awards 2026. The 19-year-old plays for All Gamers 🇨🇳. [@VALO2ASIA]"
- #18 "NEW 🚨: The VCT EMEA Berlin Kickoff will get underway with its first matches on January 14th. The full
  detailed schedule will be announced soon." (vct_emea)
- #17 "NEW 🚨: The brackets for the 2027 VCT Kickoff are now set for the Americas, EMEA and Pacific regions."
  (ValorantEsports). It overlaps #14 to #16: haiku would not match a three-region post to one region's card.
- Held: #12 "NEW 🚨: Sentinels 🇺🇸 say 2023 was their priciest roster year, since buyouts had to be paid for
  Sacy 🇧🇷 and pANcada 🇧🇷. No buyouts were needed this year for brawk 🇺🇸 and Keiko 🇬🇧, as both arrived as free
  agents." Held because Rob Moore has no verified flag.

So 13 postable cards against 7 (about 1.9 times), and 12 different stories against 5 (2.4 times). The aim was
about 3 times. The window was an off-season Sunday of Red Bull Home Ground matches; what is left is match
chatter and results, which stay out.

Known gaps from the run: vctpacific's official Xipto post joined the "reportedly" card instead of replacing it,
because its own copy was held (Xipto Esports is not in roster_teams and the post writes no flag). The card keeps
"reportedly" with vctpacific among its sources. Adding Xipto Esports to roster_teams fixes it, and the all-caps
name too. The round-up #17 is the other.

**Spend.** Anthropic, 4 runs with cached answers reused: $0.869, $0.096, $0.004 and $0.057, so $1.03 of the $2
cap. The last run costs $0.91 from scratch: triage $0.135 (104 calls), writing $0.761 (29), same-story $0.017
(11). No twitterapi.io, Flickr, Liquipedia, Firecrawl or Apify calls. Logs, if wanted:
`/private/tmp/claude-501/-Users-georgegeddes/b5c35249-eb18-4865-ac1d-80b1171b1756/scratchpad/desk2/r2/after.log`.

**Roster fix spend.** Anthropic $0.40 of the $1 cap: the Fire Flux post three times and the RRQ reveal three
times, with real triage and drafting calls. twitterapi.io $0.0035 (the Fire Flux post, and RRQ's last 20 posts
once, to find a real one-by-one reveal). Live board read with board_get only.

## 3. Deploy notes

- No new env vars or secrets.
- Settings (code defaults; production has no saved settings doc): `draftMinScore` 55 to 40; new
  `newsMaxAgeHours` 12 (1-48). Both show in /board/settings.
- After the deploy, once: `POST /board/admin/openers` with `{"dryRun": true}`, check `changed`, then `{}`.
- Firestore: a new `cache/newsrecent` doc (the first tick builds it from the last 48 h of drafts); split items
  have keys `x:<id>#<n>` and fields `parent` and `focus`; folded items keep `foldedCaption` and `foldedHold`;
  drafts get `skipReason`. Spend has a new purpose, `same`. No index changes.
- Cost: about 3 times the drafting calls (one Sonnet call, about $0.03, and a rewrite in about half) plus one
  haiku same-story call (about $0.0015) for each post with a candidate card.
- Data: add Xipto Esports (qualified for VCT Pacific Kickoff) to roster_teams with its flag, and a verified flag
  for Rob Moore (Sentinels) if the buyout card should post.
- Roster fix:
  - Fields: newsrecent entries gain `kind` and `org`. Entries written before the deploy have neither, and the
    desk reads those cards' extras instead. Items may carry `people`. Draft extras may gain `rosterBase`,
    `rosterPosts`, `rosterNames` and `rosterRefreshes`.
  - Tick summary counters: `joined`, `rosterJoins` and `rosterRefreshes`.
  - The triage prompt and schema change (other_stories up to 9).
  - No new settings, env vars or indexes.
  - Cost: one Sonnet call (about $0.04 to $0.07) for each later post that adds a name to an untouched card. A
    post that adds no name costs nothing, and it no longer asks the haiku same-story check either.
- Data: roster_people still has autumn (Kale Dunne) at GE. Moving him to RRQ lets posts that name RRQ pick him
  without his account or full name.
- `skipReason` was already in `BOARD_KEYS` (since fd4f226), so the page's Older filter gets it. Main merged
  into the lane cleanly twice: f6be0b0 (page round 2) as 63344b9, and 655c71b (photos round 2) as 4bfeb62.

## 4. Questions for George

1. A league post covering all three regions ("Kickoff brackets for Americas, EMEA and Pacific are set") still
   makes its own short card next to the three region cards. Keep it, or fold it into the region cards?
2. VALO2ASIA's CN Rookie of the Year list made three cards, one per player. Do you want media awards like this,
   and one card per player, or none?
3. Is 12 h the right cut-off for writing news (`newsMaxAgeHours`), or should a story nobody has covered still
   be written up to 24 h old?
