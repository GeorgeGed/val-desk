"""Build the VAL Board page.

    python3 page/build.py            # writes both pages
    python3 page/build.py --check    # fails when the committed dist/index.html is not a fresh build

page/dist/index.html  the artifact page the coordinator publishes (one file, no fixtures; committed)
page/dist/dev.html    the same page on mock connectors and the fixtures in page/fixtures (not committed).
                      Open it from disk. Edge cases: ?mock=nomcp,approval,down,noimg64,nolinks,declined,empty,slow,nolanefilter,toolarge,
                      or, where the query is dropped (the Browser pane opens files as data: URLs), in the console:
                      window.__mockFlags.add("down"); window.__mockRefresh()
                      A new post arriving: window.__mockArrive() (window.__mockWaiting names the draft that waits).

Fixtures: News and Clips come from the live desk on 18 Dec (page/fixtures/live, page/dev/capture_board.py), Quotes
from the 13 Dec capture (feed.json, which the tests also read), Results, Stats and two edge-case clips from mocks,
and the photos3/intake stand-in (photo info, photo options, two relayed quotes) from page/fixtures/photos3.
"""
from __future__ import annotations

import base64
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC, DEV, FIX, DIST = HERE / "src", HERE / "dev", HERE / "fixtures", HERE / "dist"


def script(code: str) -> str:
    if re.search(r"</script", code, re.I):
        raise SystemExit("a script contains </script")
    return f"<script>\n{code.rstrip()}\n</script>"


def for_script(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


DEV_QUOTES = 40     # the Browser pane opens a file of at most 2 MB encoded: the dev page keeps the newest quotes


def fixtures() -> dict:
    img = {p.stem: base64.b64encode(p.read_bytes()).decode("ascii") for p in sorted((FIX / "img-dev").glob("*.jpg"))}
    feed = json.loads((FIX / "feed.json").read_text(encoding="utf-8"))
    quotes = [d for d in feed["drafts"] if d.get("category") == "quote"]
    keep = {d["id"] for d in sorted(quotes, key=lambda d: d["createdAt"], reverse=True)[:DEV_QUOTES]}
    feed["drafts"] = [d for d in feed["drafts"] if d.get("category") != "quote" or d["id"] in keep]
    feed["trimmed"] = len(quotes) - len(keep)
    live = FIX / "live"
    return {
        "feed": feed,
        "live": json.loads((live / "feed.json").read_text(encoding="utf-8")) if (live / "feed.json").exists() else None,
        "liveHealth": json.loads((live / "health.json").read_text(encoding="utf-8")) if (live / "health.json").exists() else None,
        "health": json.loads((FIX / "health.json").read_text(encoding="utf-8")),
        "suggest": json.loads((FIX / "suggest.json").read_text(encoding="utf-8")),
        "mocks": json.loads((FIX / "mock_drafts.json").read_text(encoding="utf-8")),
        "img": img,
        "clip": base64.b64encode((FIX / "clip.mp4").read_bytes()).decode("ascii"),
        "photos3": photos3(),       # the photos3/intake stand-in: delete with page/fixtures/photos3
    }


def photos3() -> dict | None:
    """ROUND3 stand-in (contracts 1, 3, 6) until photos3 and intake merge: page/fixtures/photos3."""
    p3 = FIX / "photos3"
    if not (p3 / "photos.json").exists():
        return None
    out = json.loads((p3 / "photos.json").read_text(encoding="utf-8"))
    out["img"] = {p.stem: base64.b64encode(p.read_bytes()).decode("ascii") for p in sorted(p3.glob("*.jpg"))}
    return out


DEV_MARK = ('<div style="position:fixed;left:8px;bottom:8px;z-index:80;pointer-events:none;font:600 10px/1.2 '
            'system-ui,sans-serif;letter-spacing:.08em;text-transform:uppercase;padding:5px 8px;border-radius:4px;'
            'background:#0e1422;color:#fff;opacity:.72">Dev harness · mock connectors · desk of 18 Dec</div>')


def page(dev: bool = False) -> str:
    head = (SRC / "head.html").read_text(encoding="utf-8")
    body = (SRC / "body.html").read_text(encoding="utf-8")
    parts = []
    if dev:
        parts.append(script("window.__VD_DEBUG = true;\nwindow.__FIX = " + for_script(fixtures()) + ";"))
        parts.append(script((DEV / "mock.js").read_text(encoding="utf-8")))
    parts.append(script((SRC / "core.js").read_text(encoding="utf-8")))
    parts.append(script((SRC / "app.js").read_text(encoding="utf-8")))
    return ("<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n" + head.rstrip() + "\n</head>\n<body>\n" + body.rstrip()
            + ("\n" + DEV_MARK if dev else "") + "\n" + "\n".join(parts) + "\n</body>\n</html>\n")


def check(html: str) -> None:
    assert html.startswith("<!DOCTYPE html>"), "the page must begin with <!DOCTYPE html>"
    assert "<title>VAL Board</title>\n<meta name=\"claude:search\"" in html, "claude:search must follow the title"
    code = "\n".join(re.findall(r"<script>(.*?)</script>", html, re.S))
    for banned in ("alert(", "confirm(", "prompt(", "window.open(", "eval(", "document.write("):
        assert banned not in code, f"{banned} is refused in the artifact frame"
    for url in re.findall(r"""(?:src|href)=["'](https?://[^"']+)""", html):
        assert re.match(r"https://fonts\.(googleapis|gstatic)\.com(/|$)", url), f"outside host: {url}"


def main() -> None:
    if "--check" in sys.argv[1:]:
        html = page(False)
        check(html)
        built = DIST / "index.html"
        if not built.exists() or built.read_text(encoding="utf-8") != html:
            raise SystemExit("page/dist/index.html is stale: run python3 page/build.py and commit it")
        print(f"index.html is a fresh build ({len(html.encode('utf-8')):,} bytes)")
        return
    DIST.mkdir(exist_ok=True)
    for name, dev in (("index.html", False), ("dev.html", True)):
        html = page(dev)
        check(html)
        (DIST / name).write_text(html, encoding="utf-8")
        print(f"{name}: {len(html.encode('utf-8')):,} bytes")


if __name__ == "__main__":
    main()
