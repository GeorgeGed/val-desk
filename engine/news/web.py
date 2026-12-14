"""GETs for the non-X intake modules (vlrforum, reddit, riotnews, lptransfers). OWNER: sources lane.

A host the relay serves (Reddit, Liquipedia: ROUND2 contract 4) goes through it whenever it is on; every
other host is fetched directly. `relay_only` refuses to go direct (Liquipedia answers Cloud Run with 429s,
so without the relay the desk does not ask at all). The relay sets its own User-Agent per host; direct
requests send the desk's.
"""
from __future__ import annotations

from urllib.parse import urlsplit

import requests

from . import relay
from .rss import USER_AGENT

RELAY_HOSTS = ("www.reddit.com", "old.reddit.com", "liquipedia.net")


class NoRelay(RuntimeError):
    """The host needs the relay and RELAY_URL / RELAY_KEY are not set."""


def host_of(url: str) -> str:
    try:
        return (urlsplit(str(url or "")).hostname or "").lower()
    except ValueError:
        return ""


def via_relay(url: str) -> bool:
    return host_of(url) in RELAY_HOSTS and relay.relay_on()


def get(url: str, *, timeout: float = 20.0, headers: dict | None = None, relay_only: bool = False,
        user_agent: str = USER_AGENT) -> requests.Response:
    if via_relay(url):
        return relay.relay_get(url, timeout=timeout, headers=headers)
    if relay_only:
        raise NoRelay("the relay is off (RELAY_URL and RELAY_KEY are not set)")
    return requests.get(url, headers={"User-Agent": user_agent, **(headers or {})}, timeout=timeout)
