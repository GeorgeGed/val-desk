"""The scenarios in test_tick_e2e.py and test_clips_e2e.py were written before the round 2 sources: they read
X and the RSS feeds only. Their clock (10 Sep 2026, 14:31 UTC) is deLb's birthday, the VLR forum and Riot's
sites would add pages they never answer, and a RELAY_URL in the shell would send Liquipedia through it. So
those sources start switched off here; tests/e2e/test_sources_e2e.py switches them on and answers them."""
from __future__ import annotations

import pytest

from desk import settings


@pytest.fixture(autouse=True)
def _round2_sources_off(monkeypatch):
    monkeypatch.delenv("RELAY_URL", raising=False)
    monkeypatch.delenv("RELAY_KEY", raising=False)
    for key in ("vlrForumOn", "riotNewsOn", "birthdaysOn", "redditOn", "lpTransfersOn"):
        monkeypatch.setitem(settings.DESK_DEFAULTS, key, False)
