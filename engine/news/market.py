"""The market line under a draft (no tracked links in the beta). OWNER: news builder."""
from __future__ import annotations

ROSTER_KINDS = {"SIGNING", "DEPARTURE", "BENCH", "INACTIVE", "LFT", "NEGOTIATION", "COACH_CHANGE", "TRYOUT",
                "STANDIN", "EXTENSION", "CONTRACT"}
ROSTER_LINE = ("Predict roster moves: polymarket.com/esports/valorant/props",
               "https://polymarket.com/esports/valorant/props")
DEFAULT_LINE = ("Trade on everything VALORANT: polymarket.com/esports/valorant",
                "https://polymarket.com/esports/valorant")


def market_line(category: str, kind: str) -> tuple[str, str]:
    """(line, url). Roster stories: "Predict roster moves: polymarket.com/esports/valorant/props";
    otherwise "Trade on everything VALORANT: polymarket.com/esports/valorant". No scheme in the line."""
    if str(category or "").lower() == "roster" or str(kind or "").upper() in ROSTER_KINDS:
        return ROSTER_LINE
    return DEFAULT_LINE
