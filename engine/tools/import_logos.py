"""Turn George's logo pack into the desk's logo cards (photos lane, round 3).

    python -I engine/tools/import_logos.py <pack folder> <engine/assets/logos>

The pack (seed/logos-kickoff-2027/, from George on 18 Dec 2026): 1500x2100 PNG cards, a logo on the team's colours,
laid out as 01-Partners/<region>/, 02-Qualified/<region>/, 03-Still-in-Contention/<region>/, file name = team name
("KRÜ-Visa.png", "QT-DIG∞.png"). Each card is matched to its row in engine/data/roster_teams.json by name or alias
(the folder's region must agree) and written as <CODE>.jpg, 1000x1400. A card with no roster row is listed under
"unmapped" in manifest.json and not written: a team code is never invented.

Run it with -I: the PNGs came from outside, so nothing next to them may be imported.
"""
from __future__ import annotations

import json
import re
import sys
import unicodedata
from pathlib import Path

from PIL import Image

SIZE = (1000, 1400)          # 5:7, the card size (desk/facecrop.py FULL)
QUALITY = 88
GROUPS = {"01-Partners": "partner", "02-Qualified": "qualified", "03-Still-in-Contention": "contention"}
REGIONS = {"americas": "americas", "china": "china", "emea": "emea", "pacific": "pacific"}
GENERIC = {"esports", "esport", "gaming", "team", "gg", "club"}


def fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def forms(name: str) -> set[str]:
    """A name's folded forms: whole, squashed, without generic words, and its first word when that is a code."""
    f = fold(name)
    words = f.split()
    out = {f, f.replace(" ", "")}
    core = [w for w in words if w not in GENERIC]
    if core:
        out |= {" ".join(core), "".join(core)}
    return {x for x in out if x}


def match(card: str, region: str, teams: list[dict]) -> dict | None:
    """The roster row this card is for: a name or alias form in common, in the folder's region; else the card's
    first word as a team code (KRÜ Visa -> KRU). None when nothing, or more than one row, fits."""
    want = forms(card)
    rows = [t for t in teams if str(t.get("region") or "") == region]
    hits = [t for t in rows if want & set().union(*(forms(n) for n in [t.get("name"), t.get("code"), *(t.get("aliases") or [])] if n))]
    if len(hits) == 1:
        return hits[0]
    first = fold(card).split()[0] if fold(card) else ""
    hits = [t for t in rows if fold(str(t.get("code") or "")) == first]
    return hits[0] if len(hits) == 1 else None


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    pack, out = Path(argv[1]), Path(argv[2])
    teams = json.loads((Path(__file__).resolve().parent.parent / "data" / "roster_teams.json").read_text("utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    mapped, unmapped = [], []
    for png in sorted(pack.glob("*/*/*.png")):
        group = GROUPS.get(png.parent.parent.name)
        region = REGIONS.get(png.parent.name.lower())
        card = png.stem.replace("-", " ")
        if not group or not region:
            print(f"skip {png}: not in a group/region folder")
            continue
        row = match(card, region, teams)
        entry = {"card": card, "group": group, "region": region}
        if not row:
            unmapped.append(entry)
            continue
        with Image.open(png) as im:
            if abs(im.width * 7 - im.height * 5) > 7:
                print(f"skip {png}: {im.width}x{im.height} is not 5:7")
                unmapped.append({**entry, "why": f"{im.width}x{im.height} is not 5:7"})
                continue
            rgb = im.convert("RGB").resize(SIZE, Image.LANCZOS)
        code = str(row["code"])
        rgb.save(out / f"{code}.jpg", "JPEG", quality=QUALITY, optimize=True)
        mapped.append({**entry, "code": code, "name": row.get("name"), "file": f"{code}.jpg"})
    manifest = {"source": "George's 2027 Kickoff logo pack, 18 Dec 2026 (seed/logos-kickoff-2027)",
                "size": list(SIZE), "teams": mapped, "unmapped": unmapped}
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(f"{len(mapped)} mapped, {len(unmapped)} without a roster row: "
          + ", ".join(u["card"] for u in unmapped))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
