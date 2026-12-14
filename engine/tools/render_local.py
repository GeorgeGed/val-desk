"""Run the Results and Stats lanes on this Mac and render their 5:7 cards from real Riot Flickr photos.

A memory desk: nothing is written to Firestore, the bucket or Neon, and nothing is sent. What it reads:

  vlr.gg        the two match lists and one page per covered series, through desk/vlr.py's Fetcher
                (2 s apart). --pages DIR keeps every page it reads; without --live it reads DIR only.
  Flickr        the news desk's photo search (news/photos.py), then one download per photo, cached in
                OUT/photos. The key comes from stdin, never the command line:

      gcloud secrets versions access latest --secret=flickr-api-key --project valbot-desk \\
        | .venv/bin/python tools/render_local.py --key-stdin --pages DIR --out OUT [--live] [--at ISO]

  the face rails  mac/photo_helper.py --crop, run with the quote bot's Python (OpenCV + YuNet), exactly as
                the Mac helper crops a job; the crops go through photojobs.upload, which draws the card.

Out: OUT/<lane>-<draft>-<slot>.jpg (what the board serves: the card), OUT/<lane>-<draft>-<slot>-photo.jpg
(the clean crop), OUT/sheet-<draft>.jpg (both side by side), and OUT/drafts.md with every caption.

--watch MINUTES keeps ticking every --every seconds against live vlr.gg (lists every tick while a covered
series is live, as the engine does), so a map card can be seen landing while the series is played.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent
sys.path.insert(0, str(ENGINE))

import requests  # noqa: E402
from PIL import Image  # noqa: E402

from desk import photojobs  # noqa: E402
from desk import results as results_lane  # noqa: E402
from desk import stats as stats_lane  # noqa: E402
from desk import vlr  # noqa: E402
from desk.context import Desk  # noqa: E402
from desk.drafts import served_key  # noqa: E402
from desk.images import MemoryImages  # noqa: E402
from desk.store import DRAFTS, MemoryStore  # noqa: E402
from desk.tick import Tick  # noqa: E402
from desk.util import iso, parse_iso  # noqa: E402

QB_PY = Path.home() / "valorant-quote-bot-n8n" / ".venv" / "bin" / "python"
HELPER = ENGINE.parent / "mac" / "photo_helper.py"
UA = "PolymarketVAL-desk/1.0 (local card render; contact via x.com/PolymarketVAL)"
FLICKR_HOSTS = ("live.staticflickr.com", "farm66.staticflickr.com", "staticflickr.com")


def log(*a: object) -> None:
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class Pages:
    """vlr.gg for the Fetcher: saved pages first; live ones are saved as they are read."""

    def __init__(self, root: Path, live: bool, max_live: int, always: bool = False) -> None:
        self.root = root
        self.live = live
        self.always = always              # --watch: every read is live; else a saved page wins
        self.left = max_live
        self.live_calls = 0
        root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def name(url: str) -> str:
        path = urlsplit(url).path.rstrip("/")
        if path == "/matches/results":
            return "results.html"
        if path == "/matches":
            return "matches.html"
        m = re.match(r"^/(\d+)(?:/|$)", path)
        return f"m{m.group(1)}.html" if m else re.sub(r"\W+", "_", path) + ".html"

    def get(self, url: str, headers: dict | None = None, timeout: float = 20.0):  # noqa: ANN201
        f = self.root / self.name(url)
        if self.live and self.left > 0 and (self.always or not f.exists()):
            self.left -= 1
            self.live_calls += 1
            r = requests.get(url, headers=headers or {"User-Agent": UA}, timeout=timeout)
            if r.status_code == 200:
                f.write_text(r.text)
                if self.always:                   # --watch keeps every read, for fixtures of a live series
                    f.with_name(f"{f.stem}-{time.strftime('%H%M%S')}.html").write_text(r.text)
            return r
        if f.exists():
            return SimpleNamespace(status_code=200, text=f.read_text())
        return SimpleNamespace(status_code=599, text="")


def download(url: str, cache: Path) -> Path | None:
    host = urlsplit(url).hostname or ""
    if not any(host == h or host.endswith("." + h) for h in FLICKR_HOSTS):
        log("  skip download, not Flickr:", host)
        return None
    cache.mkdir(parents=True, exist_ok=True)
    f = cache / (re.sub(r"[^\w.-]+", "_", urlsplit(url).path.strip("/")) or "photo.jpg")
    if f.exists() and f.stat().st_size > 1000:
        return f
    for wait in (2.0, 10.0, 30.0):                    # polite to the CDN; it answers 429 to bursts
        time.sleep(wait)
        r = requests.get(url, headers={"User-Agent": UA}, timeout=30)
        if r.status_code != 429:
            break
    if r.status_code != 200 or not r.content[:3] == b"\xff\xd8\xff":
        log(f"  download failed: HTTP {r.status_code}")
        return None
    f.write_bytes(r.content)
    return f


def crop(src: Path, mode: str) -> tuple[bytes | None, bytes | None, str]:
    """The Mac helper's own crop: (full, thumb, note-or-reason)."""
    with tempfile.TemporaryDirectory(prefix="render-crop-") as tmp:
        args = [str(QB_PY), str(HELPER), "--crop", str(src), tmp]
        if mode in ("group", "stage"):
            args.append(f"--{mode}")
        p = subprocess.run(args, capture_output=True, text=True, timeout=120)
        out = (p.stdout + p.stderr).strip()
        if p.returncode != 0:
            return None, None, out.splitlines()[-1] if out else f"exit {p.returncode}"
        full = Path(tmp) / f"{src.stem}-full.jpg"
        thumb = Path(tmp) / f"{src.stem}-thumb.jpg"
        return full.read_bytes(), thumb.read_bytes(), out.splitlines()[-1] if out else ""


def helper_round(desk: Desk, out: Path, rounds: int = 6) -> int:
    """Do the Mac helper's work for every waiting draft or stock job; return how many slots landed."""
    landed = 0
    for _ in range(rounds):
        wanted = {str(((d.get("photos") or {}).get(s) or {}).get("key") or "") for d in desk.store.query(DRAFTS, [])
                  for s in ("1", "2")} - {""}
        jobs = [j for j in photojobs.jobs(desk)["jobs"]
                if j["kind"] == "draft" or (j["kind"] == "stock" and j["slot"] in wanted)]
        if not jobs:
            break
        for j in jobs:
            mode = "stage" if j.get("stage") else "group" if j.get("group") else "solo"
            src = download(j["url"], out / "photos")
            if src is None:
                photojobs.reject(desk, j["id"], j["slot"], str(j["v"]), "the download failed")
                continue
            full, thumb, note = crop(src, mode)
            if full is None:
                log(f"  draft {j['id']} slot {j['slot']} ({j.get('subject')}): REJECT {note}")
                photojobs.reject(desk, j["id"], j["slot"], str(j["v"]), note[:180])
                continue
            for kind, data in (("thumb", thumb), ("full", full)):
                code, body = photojobs.upload(desk, j["id"], j["slot"], kind, str(j["v"]), data)
                if code != 200:
                    log(f"  upload {kind} for {j['id']}/{j['slot']}: {code} {body}")
            landed += 1
            log(f"  draft {j['id']} slot {j['slot']}: {j.get('subject')} {mode} crop landed")
    return landed


def export(desk: Desk, out: Path, seen: set[str]) -> list[dict]:
    rows = []
    for d in desk.store.query(DRAFTS, []):
        if d.get("lane") not in ("results", "stats"):
            continue
        rows.append(d)
        cards = []
        for s in ("1", "2"):
            slot = (d.get("photos") or {}).get(s) or {}
            key = served_key(slot, "full")
            if not key:
                continue
            got = desk.images.get(key)
            if not got:
                continue
            name = out / f"{d['lane']}-{d['id']}-{s}.jpg"
            name.write_bytes(got[0])
            cards.append(name)
            clean = (slot.get("keys") or {}).get("photoFull")
            if clean and desk.images.get(clean):
                (out / f"{d['lane']}-{d['id']}-{s}-photo.jpg").write_bytes(desk.images.get(clean)[0])
        if len(cards) == 2:
            a, b = Image.open(cards[0]), Image.open(cards[1])
            sheet = Image.new("RGB", (a.width + b.width + 20, max(a.height, b.height)), (24, 24, 24))
            sheet.paste(a, (0, 0))
            sheet.paste(b, (a.width + 20, 0))
            sheet.save(out / f"sheet-{d['id']}.jpg", quality=86)
    rows.sort(key=lambda d: int(d["id"]))
    lines = []
    for d in rows:
        lines += [f"## draft {d['id']} · {d['lane']} · {d.get('column')}" + (f" · TIER 2 ({d['tier2']})" if d.get("tier2") else ""),
                  "", "```", d.get("caption") or "", "```", ""]
        if d.get("holdReason"):
            lines += [f"held: {d['holdReason']}", ""]
        for s in ("1", "2"):
            slot = (d.get("photos") or {}).get(s) or {}
            spec = (d.get("cards") or {}).get(s)
            lines.append(f"- slot {s}: {slot.get('subject') or '-'} · {slot.get('title') or slot.get('key') or '-'}"
                         f" · {'card ' + json.dumps(spec, ensure_ascii=False) if spec else 'clean photo'}"
                         f" · {'drawn' if slot.get('card') and slot['card'].get('v') == slot.get('v') and spec else ''}")
        lines.append(f"- sources: {', '.join(s.get('url') or s.get('who') for s in d.get('sources') or [])}")
        if d.get("resultNote"):
            lines.append(f"- check: {d['resultNote']}")
        lines.append("")
        if str(d["id"]) not in seen:
            seen.add(str(d["id"]))
            log(f"NEW draft {d['id']} [{d['lane']}] " + (d.get("caption") or "").replace("\n", " / "))
    (out / "drafts.md").write_text("\n".join(lines))
    return rows


def tick(desk: Desk, pages: Pages, *, live_sleep: bool) -> str:
    t = Tick(desk, desk.now())
    t.idx, problem = desk.roster_index()
    f = vlr.Fetcher(budget=results_lane.PAGES_PER_TICK + 2, get=pages.get,
                    sleep=time.sleep if live_sleep else (lambda s: None))
    note_r = results_lane.run(t, fetcher=f)
    note_s = stats_lane.run(t)
    t.cards()
    errs = "; ".join(e["error"] for e in t.errors)[:400]
    return f"results: {note_r} | stats: {note_s}" + (f" | errors: {errs}" if errs else "")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--pages", type=Path, required=True, help="saved vlr.gg pages (read, and written with --live)")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--live", action="store_true", help="read vlr.gg itself (at most --max-vlr pages)")
    ap.add_argument("--max-vlr", type=int, default=12)
    ap.add_argument("--at", help="the desk's clock, ISO UTC (default: now)")
    ap.add_argument("--lookback-hours", type=float, default=24.0)
    ap.add_argument("--ticks", type=int, default=6, help="ticks to run (each reads at most 4 match pages)")
    ap.add_argument("--watch", type=float, default=0.0, help="minutes to keep ticking against live vlr.gg")
    ap.add_argument("--every", type=float, default=180.0, help="seconds between --watch ticks")
    ap.add_argument("--key-stdin", action="store_true", help="read the Flickr API key from stdin")
    ap.add_argument("--no-photos", action="store_true")
    ap.add_argument("--settings", default="{}", help="JSON of desk settings to apply first")
    args = ap.parse_args()

    key = sys.stdin.readline().strip() if args.key_stdin else ""
    args.out.mkdir(parents=True, exist_ok=True)
    fixed = parse_iso(args.at) if args.at else None
    clock = (lambda: fixed) if fixed else (lambda: datetime.now(timezone.utc))
    env = {"FLICKR_KEY": "" if args.no_photos else key, "PATH_TOKEN": "local-render", "INGEST_TOKEN": "local-render"}
    desk = Desk(MemoryStore(), MemoryImages(), env, clock=clock)
    extra = json.loads(args.settings or "{}")
    if extra:
        from desk import settings as desk_settings
        _, err = desk_settings.save(desk.store, extra, desk.public_settings)
        if err:
            log("settings:", err)
            return 2
    results_lane.LOOKBACK = timedelta(hours=args.lookback_hours)
    stats_lane.LOOKBACK = timedelta(hours=args.lookback_hours)
    pages = Pages(args.pages, args.live or args.watch > 0, args.max_vlr, always=args.watch > 0)
    seen: set[str] = set()
    if args.watch <= 0:
        for i in range(args.ticks):
            log(f"tick {i + 1}: " + tick(desk, pages, live_sleep=args.live))
            if not args.no_photos:
                helper_round(desk, args.out)
            export(desk, args.out, seen)
        log(f"vlr.gg live calls: {pages.live_calls}")
        return 0
    stop = time.monotonic() + args.watch * 60
    while time.monotonic() < stop:
        pages.left = max(pages.left, 6)
        log(tick(desk, pages, live_sleep=True))
        if not args.no_photos:
            helper_round(desk, args.out)
        export(desk, args.out, seen)
        st = desk.store.get("cursors", "results") or {}
        live = [m for m in (st.get("open") or {}).values() if m.get("status") == "live"]
        log(f"  live: {[' v '.join(m.get('teams') or []) for m in live]} · vlr.gg calls so far {pages.live_calls}")
        time.sleep(args.every)
    return 0


if __name__ == "__main__":
    sys.exit(main())
