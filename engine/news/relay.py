"""The val-desk-relay client (ROUND2 contract 4). OWNER: photos lane.

Flickr's image CDN (live.staticflickr.com) answers 403 to every Google Cloud address and Liquipedia answers
429, so the engine on Cloud Run asks a Cloudflare Worker to fetch for it:

    GET <RELAY_URL>/fetch?url=<urlencoded>      header x-relay-key: <RELAY_KEY>

The Worker (relay/ in the repo) is GET only, takes https URLs on *.staticflickr.com, www.reddit.com,
old.reddit.com and liquipedia.net, sets the User-Agent per host, follows redirects only to those hosts, and
refuses bodies over 15 MB. It answers with the upstream status, body and content type; its own refusals
carry an `x-relay-error` header, a proxied answer `x-relay-upstream`.

    relay_on() -> bool                     RELAY_URL and RELAY_KEY are both set
    relay_get(url, *, timeout=20, headers=None) -> requests.Response

RELAY_URL is plain (https://val-desk-relay.georgegeddes123.workers.dev); RELAY_KEY comes from Secret Manager
(`relay-key`, project valbot-desk). The key only ever travels in the header: never in a URL, a log line or
an error message.
"""
from __future__ import annotations

import os
import re
from urllib.parse import quote, urlsplit

import requests

MAX_BYTES = 15 * 1024 * 1024
HOSTS = ("www.reddit.com", "old.reddit.com", "liquipedia.net")
FLICKR_SUFFIX = ".staticflickr.com"
_FORWARD = ("accept",)              # the only caller header the Worker passes on (it sets the User-Agent)


class RelayOff(RuntimeError):
    """RELAY_URL or RELAY_KEY is not set."""


def _url() -> str:
    return (os.environ.get("RELAY_URL") or "").strip().rstrip("/")


def _key() -> str:
    return (os.environ.get("RELAY_KEY") or "").strip()


def relay_on() -> bool:
    """True when RELAY_URL and RELAY_KEY are both set."""
    return bool(_url()) and bool(_key())


def allowed(url: str) -> bool:
    """Whether the Worker would fetch this URL (https, no port or user, one of its hosts)."""
    try:
        parts = urlsplit(str(url or ""))
        port = parts.port
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or port is not None or parts.username or parts.password or not host:
        return False
    if host.endswith(FLICKR_SUFFIX) and len(host) > len(FLICKR_SUFFIX):
        return bool(re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*", host[:-len(FLICKR_SUFFIX)]))
    return host in HOSTS


def relay_error(response: requests.Response | None) -> str:
    """The relay's own refusal ("" when the answer is the upstream's)."""
    if response is None:
        return ""
    return str(response.headers.get("x-relay-error") or "")


def relay_get(url: str, *, timeout: float = 20, headers: dict | None = None) -> requests.Response:
    """GET `url` through the relay. The answer is the upstream's status, body and content type (the relay's
    own refusals carry x-relay-error). Raises RelayOff when the relay is not configured, and requests'
    exceptions when the relay cannot be reached (their text names the relay and the target, never the key)."""
    base, key = _url(), _key()
    if not base or not key:
        raise RelayOff("the relay is off: RELAY_URL and RELAY_KEY must both be set")
    sent = {"x-relay-key": key}
    for name, value in (headers or {}).items():
        if str(name).lower() in _FORWARD and value:
            sent[str(name)] = str(value)
    return requests.get(f"{base}/fetch?url={quote(str(url), safe='')}", headers=sent, timeout=timeout,
                        allow_redirects=False)
