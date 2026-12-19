#!/usr/bin/env python3
"""One small read of the official X API (news/xapi.py), to settle what the tests could only take from X's docs.

Run it once George's bearer token is in Secret Manager (x-api-bearer-token), before the first deploy that reads X
through it. It reads the last HOURS (default 2) of two fast accounts' posts, one official, the way the fast sweep
does, and prints which field names X accepted (news/xapi.py SCHEMES: the guides' tweet.fields, the API reference's
post.fields, or post.fields with authors as expansions), how many posts and authors came back, what it billed, and
any error. Every answer X sent, the token scrubbed out, goes to OUT_DIR/answers.json: real answers to replace the
spec-built test fixtures (engine/tests/news/fixtures/xapi_*.json). Nothing is written anywhere else.

The token comes on stdin and is never printed:

    cd ~/val-desk-wt/intake
    gcloud secrets versions access latest --secret=x-api-bearer-token --project=valbot-desk \\
      | engine/.venv/bin/python -I scripts/xapi_canary.py /path/to/empty-dir [HOURS]

Cost: X bills $0.005 a post and $0.010 an author, once each a UTC day; two hours of these two accounts is about
10-30 posts, so $0.10-0.30. A 400 about field names is not billed.
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))

import requests  # noqa: E402

from news import xapi  # noqa: E402

HANDLES = ("RocketBullets", "vctpacific")


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    hours = float(sys.argv[2]) if len(sys.argv) > 2 else 2.0
    token = sys.stdin.read().strip()
    if not token:
        print("No token on stdin.")
        return 2
    answers: list[dict] = []
    real_get = requests.get

    def recording_get(url, params=None, headers=None, timeout=None, **kw):
        r = real_get(url, params=params, headers=headers, timeout=timeout, **kw)
        try:
            body = r.json()
        except ValueError:
            body = None
        text = "" if body is not None else str(r.text or "").replace(token, "***")[:2000]
        answers.append({"url": url, "params": dict(params or {}), "status": r.status_code,
                        "headers": {k: v for k, v in r.headers.items() if k.lower().startswith("x-rate-limit")},
                        "body": body, "text": text})
        return r

    requests.get = recording_get
    since = int(time.time() - hours * 3600)
    query = "(" + " OR ".join("from:" + h for h in HANDLES) + f") since_time:{since}"
    started = time.time()
    status, data, err = xapi.get("search", xapi.XApiKey(token), {"query": query, "queryType": "Latest"}, 30.0)
    requests.get = real_get
    tweets = (data or {}).get("tweets") or [] if isinstance(data, dict) else []
    report = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "query": query, "status": status,
        "error": err, "scheme": xapi.SCHEMES[xapi._scheme["i"]]["name"],  # noqa: SLF001
        "posts": len(tweets), "billed": xapi.LEDGER.today(), "seconds": round(time.time() - started, 1),
        "calls": [(a["url"].rsplit("/", 1)[-1], a["status"]) for a in answers],
        "authors": sorted({str((t.get("author") or {}).get("userName") or "") for t in tweets}),
        "sample": [{"id": t.get("id"), "author": (t.get("author") or {}).get("userName"), "at": t.get("createdAt"),
                    "text": str(t.get("text") or "")[:120], "media": len((t.get("extendedEntities") or {})
                                                                         .get("media") or [])} for t in tweets[:5]],
    }
    text = json.dumps(answers, ensure_ascii=False, indent=1)
    assert token not in text
    (out / "answers.json").write_text(text)
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0 if status == 200 else 1


if __name__ == "__main__":
    sys.exit(main())
