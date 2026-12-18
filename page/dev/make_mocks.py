"""Mock drafts for the tabs the live feed had nothing in on 13 Dec 2026 (Results, Stats, Clips),
plus a short test video for the clip cards. Dev harness only: page/dist/dev.html. Every mock card
carries the label MOCK so a screenshot cannot pass for real news.

    python3 page/dev/make_mocks.py          (needs ffmpeg for the test clip)
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIX = HERE.parent / "fixtures"

BASE = {
    "storyId": 0, "rev": 1, "kind": "new", "status": "", "column": "unsorted", "inWorkSince": None,
    "rumor": False, "label": "MOCK", "format": "two_image", "top": "", "strip": "", "headline": "", "title": "",
    "captionAlts": [], "quoteMode": "", "quoteTrimmable": False, "sourceReply": "", "marketLine": "",
    "marketTitle": "", "marketUrl": "", "holdReason": "", "posting": None, "imgV": "1", "score": 6,
    "include": {"source": True, "market": True}, "hasImages": True,
}

MOCKS = [
    {"id": 901, "lane": "results", "category": "result",
     "caption": "NEW 🚨: 100 Thieves 🇺🇸 take Haven 13-10 against LOUD 🇧🇷 at Home Ground\n\n[@vlrdotgg]",
     "photoSubject": "Timotino", "secondSubject": "cortezia",
     "sources": [{"who": "vlrdotgg", "lane": "x", "url": "https://x.com/vlrdotgg", "aggregator": True}],
     "createdAt": "2026-12-13T23:14:00.000Z", "sourcePostedAt": "2026-12-13T23:12:30.000Z"},
    {"id": 902, "lane": "results", "category": "schedule",
     "caption": "NEW 🚨: Sentinels 🇺🇸 are set to take on 100 Thieves 🇺🇸 at Home Ground tomorrow\n\n[@vlrdotgg]",
     "photoSubject": "Sentinels", "secondSubject": "100 Thieves",
     "sources": [{"who": "vlrdotgg", "lane": "x", "url": "https://x.com/vlrdotgg", "aggregator": True}],
     "createdAt": "2026-12-13T21:02:00.000Z", "sourcePostedAt": "2026-12-13T21:00:00.000Z"},
    {"id": 903, "lane": "stats", "category": "stats",
     "caption": ("NEW 🚨: Timotino 🇨🇦 is the highest-rated player of day 1 at Home Ground 🏆\n\n"
                 "cortezia 🇧🇷 is a close second after LOUD 🇧🇷 took down Sentinels 🇺🇸\n\n[@statsmeisterVLR]"),
     "photoSubject": "Timotino", "secondSubject": "cortezia",
     "sources": [{"who": "statsmeisterVLR", "lane": "x", "url": "https://x.com/statsmeisterVLR", "aggregator": True}],
     "createdAt": "2026-12-13T23:09:00.000Z", "sourcePostedAt": "2026-12-13T23:05:00.000Z"},
    {"id": 904, "lane": "clips", "category": "clip", "hasVideo": True, "format": "clip",
     "caption": "🎥 cortezia 🇧🇷 closes out the round with a 1v3 clutch on Bind\n\n[@LOUDgg]",
     "photoSubject": "cortezia", "secondSubject": "",
     "sources": [{"who": "LOUDgg", "lane": "x", "url": "https://x.com/LOUDgg", "aggregator": False}],
     "createdAt": "2026-12-13T23:11:00.000Z", "sourcePostedAt": "2026-12-13T23:10:00.000Z"},
    {"id": 905, "lane": "clips", "category": "clip", "hasVideo": True, "format": "clip", "hasImages": False,
     "imgMsg": "Poster on its way from the clips lane.",
     "caption": "🎥 Nbs 🇱🇹 breaks down 100 Thieves' Ascent retake\n\n[@100Thieves]",
     "photoSubject": "Nbs", "secondSubject": "",
     "sources": [{"who": "100Thieves", "lane": "x", "url": "https://x.com/100Thieves", "aggregator": False}],
     "createdAt": "2026-12-13T20:40:00.000Z", "sourcePostedAt": "2026-12-13T20:35:00.000Z"},
]

# Mock card photo -> a real fixture photo of the same person or team (page/fixtures/img).
IMAGES = {"901-1": "173-1", "901-2": "177-1", "902-1": "175-2", "902-2": "171-2",
          "903-1": "172-1", "903-2": "177-2", "904-1": "177-1"}


def shrink_images(ffmpeg: str) -> None:
    """Smaller copies for page/dist/dev.html: the Browser pane opens a file of at most 2 MB encoded."""
    out = FIX / "img-dev"
    out.mkdir(exist_ok=True)
    for src in sorted((FIX / "img").glob("*.jpg")):
        width = 360 if src.stem.endswith("-full") else 150
        dst = out / src.name
        if dst.exists():
            continue
        subprocess.run([ffmpeg, "-loglevel", "error", "-y", "-i", str(src), "-vf", f"scale={width}:-2",
                        "-q:v", "8", str(dst)], check=True)


def main() -> None:
    drafts = []
    for m in MOCKS:
        d = {**BASE, **m}
        d["storyId"] = d["id"]
        d["detectedAt"] = d["createdAt"]
        d["sourceReply"] = d["caption"].rsplit("\n\n", 1)[-1]
        drafts.append(d)
    out = {"_note": "MOCK drafts for the dev harness only (label MOCK). Photos reuse real fixture photos "
                    "of the same subject.", "drafts": drafts, "images": IMAGES}
    (FIX / "mock_drafts.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("ffmpeg is needed for the test clip and the small dev photos")
    clip = FIX / "clip.mp4"
    if not clip.exists():
        subprocess.run([ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=240x426:rate=24:duration=2",
                        "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        "-profile:v", "baseline", "-b:v", "120k", "-c:a", "aac", "-b:a", "32k", "-shortest",
                        "-movflags", "+faststart", str(clip)], check=True)
    shrink_images(ffmpeg)
    print(f"{len(drafts)} mock drafts; clip {clip.stat().st_size} bytes")


if __name__ == "__main__":
    main()
