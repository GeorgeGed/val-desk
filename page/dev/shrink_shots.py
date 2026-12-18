#!/usr/bin/env python3
"""Make the audit pictures small: halve the wide ones, keep phones and close-ups at their size, 256 colours.

    engine/.venv/bin/python page/dev/shrink_shots.py <in dir> <out dir> [prefix]

Needs Pillow (the engine venv has it). Writes PNGs of the same names.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image


def shrink(src: Path, dst: Path) -> tuple[int, int]:
    im = Image.open(src).convert("RGB")
    w, h = im.size
    if w >= 1400:                       # desktop viewports: half size still reads
        im = im.resize((w // 2, h // 2), Image.LANCZOS)
    elif w == 780:                      # a 390 px phone at 2x: back to 1x
        im = im.resize((w // 2, h // 2), Image.LANCZOS)
    im = im.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG)
    im.save(dst, optimize=True)
    return im.size


def main() -> None:
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    prefix = sys.argv[3] if len(sys.argv) > 3 else ""
    dst.mkdir(parents=True, exist_ok=True)
    total = 0
    for p in sorted(src.glob(f"{prefix}*.png")):
        out = dst / p.name
        size = shrink(p, out)
        total += out.stat().st_size
        print(f"{p.name}: {size[0]}x{size[1]}, {out.stat().st_size // 1024} KB")
    print(f"total {total // 1024} KB")


if __name__ == "__main__":
    main()
