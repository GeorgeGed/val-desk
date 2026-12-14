"""Liquipedia refused us: the desk leaves it alone for a while instead of asking on every pick."""
import pytest

from news import lpphotos


@pytest.fixture(autouse=True)
def _clear():
    lpphotos.clear_refused_pause()
    yield
    lpphotos.clear_refused_pause()


def test_a_429_pauses_every_later_lookup():
    calls = []

    def fetch(url):
        calls.append(url)
        raise RuntimeError("HTTP 429")

    lp = lpphotos.Liquipedia(fetch=fetch, sleep=lambda s: None)
    assert lp._api(action="query", titles="Doffy") == {}
    assert lpphotos.refused_pause_left() > 1700
    again = lpphotos.Liquipedia(fetch=fetch, sleep=lambda s: None)
    assert again._api(action="query", titles="Canady") == {}
    assert len(calls) == 1                     # the second client never asked
    assert "paused" in again.errors[-1]


def test_other_failures_do_not_pause():
    def fetch(url):
        raise RuntimeError("HTTP 500")

    lp = lpphotos.Liquipedia(fetch=fetch, sleep=lambda s: None)
    assert lp._api(action="query", titles="Doffy") == {}
    assert lpphotos.refused_pause_left() == 0
