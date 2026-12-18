"""Iconic VALORANT moments for game and event news (valbot-n8n card-design/n8n/game-images.js MOMENTS).

George, 22 Sep 2026, on a replays story that went out with one arena photo: "needs two 5:7 and must be
related to the moment itself, perhaps find iconic images in valorant". Every entry is a trophy lift on
Riot's valorantesports account, verified by Riot's own caption. The first nine are the n8n desk's (also
checked by eye there); the 2025-2026 winners were added on 13 Dec 2026 from their captions ("LOUD lift
the trophy onstage after being crowned champions of the VALORANT Champions Shanghai Grand Finals").

`pick_moments` ranks them by a team the story names (+4), then its event (+2), then its city or year (+1),
the rest in turn so two stories about Champions do not always show the same pair, and always returns two
different trophies. None when the story names no event, no winning team and is not about the game's
history (a year or a city alone is no fit): an arena frame under a bracket announcement is honest; a random
trophy is not.
Only `_k` URLs exist for these (a `_c` built from the `_k` secret answers 410), so thumb = url.
"""
from __future__ import annotations

import re
from typing import Any

from .types import PhotoChoice

OWNER = "192820496@N05"   # valorantesports

# (flickr id, _k url, event, year, place, day taken, teams, caption summary)
_MOMENTS: list[tuple[str, str, str, int, str, str, tuple[str, ...], str]] = [
    ("53143768291", "https://live.staticflickr.com/65535/53143768291_9aef023bc9_k.jpg", "champions", 2023,
     "Los Angeles", "2023-08-26", ("Evil Geniuses", "EG"), "Evil Geniuses lift the Champions trophy"),
    ("53946817988", "https://live.staticflickr.com/65535/53946817988_b004178751_k.jpg", "champions", 2024,
     "Seoul", "2024-08-25", ("EDward Gaming", "EDG"), "EDward Gaming lift the Champions trophy"),
    ("53947015700", "https://live.staticflickr.com/65535/53947015700_57ba42cc71_k.jpg", "champions", 2024,
     "Seoul", "2024-08-25", ("EDward Gaming", "EDG"), "EDward Gaming lift the Champions trophy"),
    ("52367433551", "https://live.staticflickr.com/65535/52367433551_063215a44a_k.jpg", "champions", 2022,
     "Istanbul", "2022-09-18", ("LOUD",), "LOUD lift the Champions trophy"),
    ("54834437999", "https://live.staticflickr.com/65535/54834437999_e7309b779d_k.jpg", "champions", 2025,
     "Paris", "2025-10-05", ("NRG",), "NRG raise the Champions trophy"),
    ("52027332531", "https://live.staticflickr.com/65535/52027332531_af7525e5c2_k.jpg", "masters", 2022,
     "Reykjavik", "2022-04-24", ("OpTic Gaming", "OpTic"), "OpTic Gaming lift the Masters trophy"),
    ("52238924921", "https://live.staticflickr.com/65535/52238924921_9ff72ce564_k.jpg", "masters", 2022,
     "Copenhagen", "2022-07-24", ("FunPlus Phoenix", "FPX"), "FunPlus Phoenix lift the Masters trophy"),
    ("52999744576", "https://live.staticflickr.com/65535/52999744576_c4d7c017b6_k.jpg", "masters", 2023,
     "Tokyo", "2023-06-25", ("FNATIC",), "FNATIC lift the Masters trophy"),
    ("52726542454", "https://live.staticflickr.com/65535/52726542454_450c795e23_k.jpg", "lockin", 2023,
     "Sao Paulo", "2023-03-04", ("FNATIC",), "FNATIC lift the LOCK//IN trophy"),
    # Added 13 Dec 2026, each a whole-team lift in Riot's caption.
    ("54361256130", "https://live.staticflickr.com/65535/54361256130_26fafb9e78_k.jpg", "masters", 2025,
     "Bangkok", "2025-03-02", ("T1",), "T1 lift the trophy onstage after victory at VALORANT Masters Bangkok"),
    ("54607435631", "https://live.staticflickr.com/65535/54607435631_4fef3596da_k.jpg", "masters", 2025,
     "Toronto", "2025-06-22", ("Paper Rex", "PRX"), "Paper Rex lift the trophy at VALORANT Masters Toronto"),
    ("55148776212", "https://live.staticflickr.com/65535/55148776212_d6a7428c6e_k.jpg", "masters", 2026,
     "Santiago", "2026-03-15", ("Nongshim RedForce", "NS"),
     "(L-R) Dambi, Xross, Rb, sungmin and Francis of Nongshim RedForce lift the trophy at VALORANT Masters Santiago"),
    ("55349334819", "https://live.staticflickr.com/65535/55349334819_cc252b68e6_k.jpg", "masters", 2026,
     "London", "2026-06-21", ("LEVIATÁN", "Leviatán", "Leviatan", "LEV"),
     "Leviatán lift the trophy onstage at the VALORANT Masters London"),
    ("55595809232", "https://live.staticflickr.com/65535/55595809232_99b567df09_k.jpg", "champions", 2026,
     "Shanghai", "2026-10-18", ("LOUD",), "LOUD lift the trophy after being crowned champions of VALORANT Champions Shanghai"),
]

EVENT_LABEL = {"champions": "VALORANT Champions", "masters": "VALORANT Masters", "lockin": "VCT LOCK//IN"}

# A story about the game's history, whichever event it names. Not "grand final" or "world champions": 18 Dec 2026,
# "MEATZN ARE GOING TO THE PACIFIC LCQ GRAND FINAL!" (draft 478) got LOUD's and EG's Champions lifts.
ICONIC = re.compile(r"\b(iconic|history|historic|legendary|greatest|replays?|replaying|rewind|throwback|anniversary|"
                    r"trophy|trophies)\b", re.I)
# Esports news rather than a game feature.
ESPORTS = re.compile(r"\b(VCT|Champions Tour|Champions|Masters|partner teams?|partnered teams?|partnerships?|esports?|"
                     r"Challengers|Ascension|team skins?|pro teams?|pro players?)\b", re.I)


def moment_photos() -> list[PhotoChoice]:
    out: list[PhotoChoice] = []
    for pid, url, event, year, place, day, teams, summary in _MOMENTS:
        label = f"{EVENT_LABEL[event]} {place} {year}"
        out.append({"src": "flickr", "url": url, "thumb": url, "flickr_id": pid, "owner": OWNER,
                    "shoot": f"valorantesports:{day}", "title": summary, "event": f"{label} · {day}",
                    "taken_at": f"{day}T00:00:00.000Z", "w": 2048, "h": 1366, "portrait": False, "frontal": False,
                    "subject": "moment", "lenient": False, "card_type": "group",
                    "why": f"iconic moment: {teams[0]} win {label}",
                    "moment": {"event": event, "year": year, "place": place, "teams": list(teams)}})
    return out


def _named(text: str, name: str) -> bool:
    if len(name) <= 4:
        return re.search(r"(^|[^A-Za-z0-9])" + re.escape(name) + r"($|[^A-Za-z0-9])", text) is not None
    return re.search(r"\b" + r"\s+".join(re.escape(w) for w in name.split()) + r"\b", text, re.I) is not None


def _event_named(event: str, text: str) -> bool:
    return ((event == "champions" and re.search(r"\bChampions\b", text, re.I) is not None)
            or (event == "masters" and re.search(r"\bMasters\b", text, re.I) is not None)
            or (event == "lockin" and re.search(r"LOCK\s*/{2}\s*IN", text, re.I) is not None))


def score(m: dict[str, Any], text: str) -> int:
    mo = m["moment"]
    return ((4 if any(_named(text, t) for t in mo["teams"]) else 0) + (2 if _event_named(mo["event"], text) else 0)
            + (1 if mo["place"] in text or str(mo["year"]) in text else 0))


def pick_moments(text: str, seed: str = "") -> list[PhotoChoice]:
    """The two moments that fit the story best, two different trophies; [] when none fits."""
    text = str(text or "")
    pool = moment_photos()
    n = len(pool)
    turn0 = sum(ord(c) for c in str(seed or "")) % n if n else 0
    scored = [(score(m, text), (i - turn0) % n, m) for i, m in enumerate(pool)]
    # A fit names a winning team (+4) or the event (+2). A year or a city alone (+1) is not one: on 18 Dec 2026
    # "2026" in a League of Legends post (481), a Game Changers staff move (485) and Riot's revenue letter (493)
    # each got Nongshim RedForce's or LOUD's trophy lift.
    if not any(s >= 2 for s, _, _ in scored) and not ICONIC.search(text):
        return []
    scored.sort(key=lambda t: (-t[0], t[1]))
    first = scored[0][2]
    key = lambda m: (m["moment"]["event"], m["moment"]["year"])  # noqa: E731
    second = next((m for _, _, m in scored if key(m) != key(first)), None)
    return [first, second] if second else []


def team_moments(names: list[str]) -> list[PhotoChoice]:
    """Every trophy lift of one team (any of its names), newest first: a team story's own iconic frames."""
    names = [str(n) for n in names or [] if n and len(str(n)) >= 2]
    out = [m for m in moment_photos() if any(_named(t, n) or _named(n, t) for t in m["moment"]["teams"] for n in names)]
    return sorted(out, key=lambda m: m["taken_at"], reverse=True)
