"""JavaScript regular expressions from the n8n desk, translated for Python's `re`.

The port keeps the n8n sources verbatim so each rule stays diffable against valbot-n8n.
JS and Python disagree on a few things this module fixes:
  - \\b \\B \\w \\W \\d \\D are ASCII in JS and Unicode in Python
  - `.` in JS also stops at \\r, U+2028 and U+2029
  - `$` in JS (without the m flag) is end of input only; Python's also matches before a final \\n
  - \\u{1F1E6} and \\p{L} / \\p{Lu} / \\p{N} / \\p{M} do not exist in Python
  - Python warns on `[` and doubled `&&`, `~~`, `||` inside a class
Only the flags i, m, s, u and g are understood; g is the caller's business (sub/findall).
"""
from __future__ import annotations

import functools
import re
import sys
import unicodedata

_WORD = "A-Za-z0-9_"
_NOT_WORD = "\\x00-\\x2f\\x3a-\\x40\\x5b-\\x5e\\x60\\x7b-\\U0010ffff"
_NOT_DIGIT = "\\x00-\\x2f\\x3a-\\U0010ffff"
_B = "(?:(?<=[A-Za-z0-9_])(?![A-Za-z0-9_])|(?<![A-Za-z0-9_])(?=[A-Za-z0-9_]))"
_NB = "(?:(?<=[A-Za-z0-9_])(?=[A-Za-z0-9_])|(?<![A-Za-z0-9_])(?![A-Za-z0-9_]))"
_DOT = "[^\\n\\r\\u2028\\u2029]"


@functools.lru_cache(maxsize=1)
def _runs() -> tuple[tuple[int, int, str], ...]:
    cat = unicodedata.category
    out: list[tuple[int, int, str]] = []
    start, prev = 0, cat(chr(0))
    for cp in range(1, sys.maxunicode + 1):
        c = cat(chr(cp))
        if c != prev:
            out.append((start, cp - 1, prev))
            start, prev = cp, c
    out.append((start, sys.maxunicode, prev))
    return tuple(out)


@functools.lru_cache(maxsize=None)
def category_class(name: str) -> str:
    """Body of a character class for a Unicode general category or its major class (L, Lu, N, M)."""
    if not re.fullmatch(r"[A-Z][a-z]?", name):
        raise ValueError(f"unsupported \\p{{{name}}}")
    merged: list[list[int]] = []
    for a, b, c in _runs():
        if (len(name) == 1 and c[0] == name) or c == name:
            if merged and merged[-1][1] + 1 == a:
                merged[-1][1] = b
            else:
                merged.append([a, b])
    if not merged:
        raise ValueError(f"empty \\p{{{name}}}")
    return "".join("\\U%08x" % a if a == b else "\\U%08x-\\U%08x" % (a, b) for a, b in merged)


def translate(src: str, flags: str = "") -> tuple[str, int]:
    """(python pattern, re flags) for a JS regex source and its flag letters."""
    out: list[str] = []
    i, n = 0, len(src)
    in_class = False
    multiline, dotall = "m" in flags, "s" in flags
    while i < n:
        c = src[i]
        if c == "\\":
            nxt = src[i + 1] if i + 1 < n else ""
            if nxt == "b" and not in_class:
                out.append(_B)
            elif nxt == "B" and not in_class:
                out.append(_NB)
            elif nxt == "w":
                out.append(_WORD if in_class else f"[{_WORD}]")
            elif nxt == "W":
                out.append(_NOT_WORD if in_class else f"[^{_WORD}]")
            elif nxt == "d":
                out.append("0-9" if in_class else "[0-9]")
            elif nxt == "D":
                out.append(_NOT_DIGIT if in_class else "[^0-9]")
            elif nxt == "u" and src.startswith("{", i + 2):
                j = src.index("}", i)
                out.append("\\U%08x" % int(src[i + 3:j], 16))
                i = j + 1
                continue
            elif nxt in ("p", "P") and src.startswith("{", i + 2):
                j = src.index("}", i)
                body = category_class(src[i + 3:j])
                if nxt == "P":
                    if in_class:
                        raise ValueError("\\P{} inside a class is not supported")
                    out.append(f"[^{body}]")
                else:
                    out.append(body if in_class else f"[{body}]")
                i = j + 1
                continue
            elif nxt == "/":
                out.append("/")
            else:
                out.append(c + nxt)
            i += 2
            continue
        if in_class:
            if c == "]":
                in_class = False
                out.append(c)
            elif c == "[":
                out.append("\\[")
            elif c in "&~|" and i + 1 < n and src[i + 1] == c:
                out.append("\\" + c)
            elif c == "-" and i + 1 < n and src[i + 1] == "-":
                out.append("\\-")
            else:
                out.append(c)
            i += 1
            continue
        if c == "[":
            if src.startswith("[^]", i):
                out.append("[\\s\\S]")
                i += 3
                continue
            if src.startswith("[]", i):
                out.append("(?!)")
                i += 2
                continue
            in_class = True
            out.append(c)
            i += 1
            if src.startswith("^", i):
                out.append("^")
                i += 1
            continue
        if c == ".":
            out.append("." if dotall else _DOT)
        elif c == "$":
            out.append("$" if multiline else "\\Z")
        elif c == "(" and src.startswith("(?<", i) and not src.startswith(("(?<=", "(?<!"), i):
            out.append("(?P<")
            i += 3
            continue
        else:
            out.append(c)
        i += 1
    rflags = 0
    if "i" in flags:
        rflags |= re.IGNORECASE
    if multiline:
        rflags |= re.MULTILINE
    if dotall:
        rflags |= re.DOTALL
    return "".join(out), rflags


@functools.lru_cache(maxsize=4096)
def js(src: str, flags: str = "") -> re.Pattern[str]:
    """Compile a JS regex source with JS semantics (as far as the desk's patterns need)."""
    pattern, rflags = translate(src, flags)
    return re.compile(pattern, rflags)


def js_escape(s: str) -> str:
    """The desk's escRe: s.replace(/[.*+?^${}()|[\\]\\\\]/g, '\\\\$&')."""
    return re.sub(r"[.*+?^${}()|\[\]\\]", lambda m: "\\" + m.group(0), s)


def js_len(s: str) -> int:
    """String length as JS counts it (UTF-16 code units)."""
    return len(s.encode("utf-16-le")) // 2
