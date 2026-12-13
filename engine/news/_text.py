"""Text helpers shared by the ported n8n nodes (each node had its own norm; they differ on purpose)."""
from __future__ import annotations

import re

from ._jsre import js, js_escape

# Emoji flags: a regional-indicator pair, or a tag sequence such as Wales (black flag + tag letters + cancel tag).
FLAG_PAIR = "[\U0001F1E6-\U0001F1FF]{2}"
FLAG_TAG = "\U0001F3F4[\U000E0020-\U000E007E]+\U000E007F"
ANY_FLAG = re.compile(f"(?:{FLAG_TAG}|{FLAG_PAIR})")


def norm_event(s: object) -> str:
    """validate-event / dedupe keyNorm: lowercase, curly quotes straightened, spaces collapsed."""
    t = "" if s is None else str(s)
    t = t.lower()
    t = re.sub("[‘’‚′]", "'", t)
    t = re.sub("[“”„″]", '"', t)
    return re.sub(r"\s+", " ", t).strip()


def norm_flags(s: object) -> str:
    """resolve-flags norm: lowercase, spaces collapsed."""
    return re.sub(r"\s+", " ", ("" if s is None else str(s)).lower()).strip()


_NOT_LNS = js("[^\\p{L}\\p{N}\\s]", "gu")


def norm_copy(s: object) -> str:
    """validate-copy norm: lowercase, anything but letters, digits and spaces becomes a space."""
    t = _NOT_LNS.sub(" ", ("" if s is None else str(s)).lower())
    return re.sub(r"\s+", " ", t).strip()


def has_word(text: object, word: object, norm=norm_event) -> bool:
    """The desk's hasWord: the normalised word with no letter, digit or _ on either side."""
    w = norm(word)
    if not w:
        return False
    rx = js("(^|[^\\p{L}\\p{N}_])" + js_escape(w) + "($|[^\\p{L}\\p{N}_])", "u")
    return bool(rx.search(norm(text)))


_SQUASH_DROP = js("[^\\p{L}\\p{N}]", "gu")
_HANDLE_SUFFIX = re.compile(r"(gg|val|valorant|official)\Z")


def squash(s: object) -> str:
    """resolve-flags squash: lowercase, no leading @, letters and digits only."""
    t = norm_flags(s)
    if t.startswith("@"):
        t = t[1:]
    return _SQUASH_DROP.sub("", t)


def name_keys(s: object) -> set[str]:
    k = squash(s)
    keys = {k} if k else set()
    cut = _HANDLE_SUFFIX.sub("", k, count=1)
    if cut != k and len(cut) >= 3:
        keys.add(cut)
    return keys


def same_name(a: object, b: object) -> bool:
    kb = squash(b)
    return bool(kb) and len(kb) >= 2 and kb in name_keys(a)


def flags_in(text: str) -> list[str]:
    return ANY_FLAG.findall(text or "")


def strip_flags(text: str) -> str:
    return ANY_FLAG.sub("", text or "")
