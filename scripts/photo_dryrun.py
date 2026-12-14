"""READ-ONLY dry run of the photos lane over live drafts: the two photos each draft would get now.

    GTOKEN="$(gcloud auth print-access-token)" \
    FLICKR_KEY="$(gcloud secrets versions access latest --secret=flickr-api-key --project=valbot-desk)" \
    ~/val-desk/engine/.venv/bin/python scripts/photo_dryrun.py 180 181 182 183 184 185 > proof/dryrun.txt

Reads production Firestore (drafts, draftx, photo_uses, cache) and nothing else of the desk's; every write
the desk would make (photo_uses, the Liquipedia cache, the drafts) is refused by ReadOnlyStore. Flickr and
Liquipedia are asked live, at the engine's own pace. Drafts are taken in the order given and each pick joins
the visible desk, as in one tick: two drafts of the same story show two different pairs. A draft's own
current photos are not held against it (it is re-picked from scratch). Writes proof/dryrun.json.
Keys come from the environment and are never printed.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))

from desk.context import Desk  # noqa: E402
from desk.images import MemoryImages  # noqa: E402
from desk.photojobs import recent_uses  # noqa: E402
from desk.photopick import PhotoLane  # noqa: E402
from desk.store import DRAFTS, FirestoreStore  # noqa: E402
from desk.util import iso  # noqa: E402
from news import photos as news_photos  # noqa: E402

DRAFTX = "draftx"


class ReadOnlyStore:
    """get, get_many and query pass through; anything that writes raises."""

    def __init__(self, inner) -> None:
        self.inner = inner

    def get(self, coll, doc_id):
        return self.inner.get(coll, doc_id)

    def get_many(self, coll, ids):
        return self.inner.get_many(coll, ids)

    def query(self, *args, **kwargs):
        return self.inner.query(*args, **kwargs)

    def __getattr__(self, name):
        raise PermissionError(f"dry run: {name} would write to production")


def firestore_store(project: str) -> FirestoreStore:
    store = FirestoreStore(project=project)
    token = os.environ.pop("GTOKEN", "")
    if token:
        from google.cloud import firestore
        from google.oauth2.credentials import Credentials
        store._client = firestore.Client(project=project, credentials=Credentials(token=token))
    return store


def line(c: dict | None) -> str:
    if not c:
        return "(none)"
    ident = c.get("flickr_id") or c.get("key") or ""
    return (f"{c.get('src') or 'flickr'} {ident} {c.get('card_type') or 'solo'} [{c.get('shoot') or ''}]\n"
            f"       {c.get('url')}\n       {c.get('title') or ''} | {c.get('event') or ''}")


def main(argv: list[str]) -> int:
    ids = [int(a) for a in argv if a.isdigit()] or [180, 181, 182, 183, 184, 185]
    api_key = os.environ.get("FLICKR_KEY", "").strip()
    if not api_key:
        print("FLICKR_KEY is not set", file=sys.stderr)
        return 2
    now = datetime.now(timezone.utc)
    desk = Desk(ReadOnlyStore(firestore_store("valbot-desk")), MemoryImages(), {"FLICKR_KEY": api_key},
                clock=lambda: now)
    idx, err = desk.roster_index()
    if err:
        print(f"roster: {err}", file=sys.stderr)
    uses = recent_uses(desk, now)
    lane = PhotoLane(desk, now, uses)
    docs = desk.store.get_many(DRAFTS, [str(i) for i in ids])
    extras = desk.store.get_many(DRAFTX, [str(i) for i in ids])
    out = []
    print(f"dry run {now:%Y-%m-%d %H:%M} UTC: {len(docs)} drafts, {len(uses)} photo uses, "
          f"{len(lane.visible())} photos on the visible desk")
    for i in ids:
        doc = docs.get(str(i))
        if not doc:
            print(f"\n#{i}: no such draft")
            continue
        ext = extras.get(str(i)) or {}
        # The tick's own call (PhotoLane.pick, as the admin re-pick makes it): the draft's own photos are not
        # avoided, and a card with no subject of its own gets two teams (news/eventteams.py).
        kwargs = lane.kwargs(news_photos.pick_photos, doc, ext.get("copy"), ext.get("item"), own=True)
        args = lane.story_args(doc, ext.get("copy"), ext.get("item"), idx)
        pick, spend, errors = lane.pick(api_key, doc, ext.get("copy"), ext.get("item"), uses=uses, idx=idx, own=True)
        s1, s2 = pick.get("slot1"), pick.get("slot2")
        lane.shown(s1, s2)
        for c in (s1, s2):      # what record_use would write, in memory only: rotation sees this run's picks
            if c:
                lane.note_use({"subject": str(c.get("subject") or "").lower(), "used_at": iso(now),
                               "photo_key": str(c.get("flickr_id") or c.get("url") or c.get("key") or ""),
                               "shoot": c.get("shoot") or "", "lane": "story"})
        subjects = ", ".join(f"{s.get('name')} ({s.get('kind')})" for s in doc.get("subjects") or [])
        if args.get("note"):
            subjects = (subjects + " | " if subjects else "") + "planned: " + ", ".join(
                f"{s.get('name')} ({s.get('kind')})" for s in args["subjects"])
        print(f"\n#{i} {doc.get('lane')}/{doc.get('column')}  {(doc.get('title') or doc.get('headline') or '')[:90]}")
        print(f"   subjects: {subjects or '-'} | photoSubject: {doc.get('photoSubject') or '-'} | "
              f"second: {doc.get('secondSubject') or '-'} | background: {', '.join(kwargs.get('background') or []) or '-'}")
        was = [((doc.get("photos") or {}).get(s) or {}) for s in ("1", "2")]
        print("   was: " + " | ".join(f"{w.get('src') or '-'} {w.get('flickrId') or w.get('key') or ''}".strip() for w in was))
        for n, c in (("1", s1), ("2", s2)):
            print(f"   {n}: {line(c)}")
            print(f"       why: {(pick.get('why') or {}).get(n, '')}")
        for note in pick.get("notes") or []:
            print(f"   note: {note}")
        for e in errors + lane.errors():
            print(f"   error: {e.get('error')}")
        calls = sum(int(r.get("n") or 0) for r in spend)
        print(f"   flickr searches: {calls}")
        out.append({"id": i, "title": doc.get("title") or doc.get("headline") or "", "slot1": s1, "slot2": s2,
                    "why": pick.get("why"), "notes": pick.get("notes"), "searches": calls,
                    "was": [{k: w.get(k) for k in ("src", "flickrId", "key", "url")} for w in was]})
    proof = ROOT / "proof"
    proof.mkdir(exist_ok=True)
    (proof / "dryrun.json").write_text(json.dumps(out, indent=1, default=str, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
