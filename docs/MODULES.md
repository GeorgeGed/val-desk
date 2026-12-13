# How the code is split (for the builders working in parallel)

Four builders work at the same time, and each owns its own files. Never edit another builder's files.

| Builder | Owns |
|---|---|
| **Core** | `engine/app.py`, `engine/desk/**`, `engine/data/**` (bundled JSON copied from `seed/`), `engine/tests/core/**`, `engine/Dockerfile`, `engine/README.md` |
| **News** | `engine/news/**` (`engine/news/types.py` is shared: only add optional keys or new types, never rename or remove anything), `engine/tests/news/**` |
| **Board** | `~/val-board/**`, `~/val-desk/artifact/**` |
| **Mac helper** | `~/val-desk/mac/**` |

## Already set up

- `engine/.venv` (Python 3.13) holds mcp 2.3.0, requests, uvicorn, google-cloud-firestore, google-cloud-storage and pytest.
  - Run tests from `engine/` with `.venv/bin/python -m pytest tests/<yours>`.
  - Never pip-install anything else; if you truly need a package, say so in your result.
- `engine/news/*.py` holds every news function with its **exact signature**. The bodies are placeholders that raise `NotImplementedError`.
  - The core codes against these signatures and mocks them in its tests (`monkeypatch`).
  - The news builder fills the bodies. It may add keyword arguments with defaults, new keys, extra functions and private helper modules. It never changes or removes an existing parameter.
- News modules never touch Firestore, GCS or `os.environ`. Keys and data come in as arguments. Results go back as data plus `spend` rows (`SpendRow`) and `errors` rows (`ErrorRow`), which the core persists.

| Module | Functions |
|---|---|
| `x.py` | `collect_x`, `fetch_tweet`, `account_posts` |
| `rss.py` | `collect_rss`, `parse_feed_date` |
| `prefilter.py` | `prefilter` |
| `claude.py` | `call_tool`, `estimate_usd`, `ClaudeError` |
| `roster.py` | `build_roster_index`, `resolve_name`, `resolve_subjects` |
| `eventkey.py` | `event_key`, `dedupe_keys`, `is_follow_up` |
| `copycheck.py` | `check_copy` |
| `market.py` | `market_line` |
| `triage.py` | `triage_items` |
| `draft.py` | `write_draft`, `write_alts` |
| `photos.py` | `STAGE_PHOTOS`, `pick_photos`, `search_player_photos`, `photo_by_id` |

## What the core does with them

The tick (also listed in DESIGN.md):

```
lock → cfg (DeskConfig from settings + today's spend) → idx = build_roster_index(bundled people, teams)
collect_x(TWITTERAPI_KEY, x sources, full=minute%10==0, now, cursors)   [lane off if no key]
collect_rss(rss sources, ...)  on full sweeps
store new items (dedupe on key) → prefilter(item, now, blocked, source) → skipped(reason) | pending
triage_items(ANTHROPIC_API_KEY, ≤45 pending in 15s, idx, cfg, sources)   [stop at cap]
for the top ≤5 verdicts with is_news and score ≥ draft_min_score:
    keys = dedupe_keys(kind, subjects, idx, now)   → existing story? is_follow_up? → duplicate | update | new
    copy = write_draft(key, item, verdict, idx, cfg, source)
    keys = dedupe_keys(copy kind/subjects) again → duplicate check
    pick = pick_photos(FLICKR_KEY, subjects, copy.photo_subject, copy.second_subject, recent photo_uses, now, idx)
    store story + draft (int id, int storyId, column unsorted|held|duplicate), photo_uses rows
queued work: composer items (fetch_tweet or manual text → write_draft, source lane "manual"), redraws (write_draft with note+previous → rev+1), alts (write_alts)
write tick/spend/errors/lanes, release lock
```

Every step is wrapped: one failing lane records an error and the tick goes on. A `NotImplementedError` is recorded like any other lane error.

The board's endpoints reuse the same functions:
- dayplan/perf: `account_posts`
- `/board/lib/player`: `search_player_photos`
- `pick` with a photo id: `photo_by_id`
- "New photo": the next stored candidate, or `pick_photos` again if none are left
- stock: `STAGE_PHOTOS`

## Draft fields the core must translate for the board (BOARD-CONTRACT §2, §9)

- `score`: 0-100 inside the desk, `round(score/10)` on the board.
- `kind` on the board is `new`, `update` or `edit`. The news event kind is stored separately.
- `category` uses the board vocabulary. `label` is as `DraftCopy` gives it (`QUOTE` for quotes).
- Draft ids and storyIds are integers, from a Firestore counter in a transaction.
- `captionAlts` and `sources` are always arrays.
- `imgV` changes on every photo change.
- `hasImages` is true once slot 1 has bytes in GCS.
- `imgMsg` says "Photo on its way from the Mac helper" while a slot has a URL but no bytes.
