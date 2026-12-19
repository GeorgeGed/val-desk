"""Text helpers shared by the ported n8n nodes (each node had its own norm; they differ on purpose)."""
from __future__ import annotations

import re
import unicodedata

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


# A team's X handle names the team when it is the team's name, or the name with these words before or after it
# (George's draft 523, 19 Dec 2026: "Team: @NovaEsportsTeam" is Nova Esports). Only whole words around the whole
# name: a handle that shares a word with the name is someone else (@NovaGG is not Nova Esports).
HANDLE_AFFIXES = ("valorant", "official", "esports", "team", "val", "gg")
_AFFIXES = "(?:" + "|".join(HANDLE_AFFIXES) + ")*"


def fold(s: object) -> str:
    """Lowercase ASCII letters and digits only, accents folded: "KRÜ Esports" -> "kruesports"."""
    t = unicodedata.normalize("NFKD", "" if s is None else str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", t)


def handle_names(handle: object, name: object, *, affixes: bool = True) -> bool:
    """The X handle names this team: the name itself when it has 5+ letters, as before; or, with affixes, the name
    (3+ letters) with HANDLE_AFFIXES before or after it: @NovaEsportsTeam and @TeamNovaEsports for Nova Esports,
    @LOUDgg for LOUD, @KRUesports for KRÜ Esports, @LEVIATANgg for LEVIATÁN. A roster alias is often one word of
    the name ("Nova" for Nova Esports), so callers give aliases affixes=False: @NovaGG only shares that word."""
    h, n = fold(str(handle or "").lstrip("@")), fold(name)
    if not h or not n:
        return False
    if h == n:
        return len(n) >= 5
    return affixes and len(n) >= 3 and re.fullmatch(_AFFIXES + re.escape(n) + _AFFIXES, h) is not None


def post_handles(text: object) -> list[str]:
    """The @handles a post writes, without the @."""
    return re.findall(r"@([A-Za-z0-9_]{2,})", "" if text is None else str(text))


def same_name(a: object, b: object) -> bool:
    kb = squash(b)
    return bool(kb) and len(kb) >= 2 and kb in name_keys(a)


def flags_in(text: str) -> list[str]:
    return ANY_FLAG.findall(text or "")


def strip_flags(text: str) -> str:
    return ANY_FLAG.sub("", text or "")
