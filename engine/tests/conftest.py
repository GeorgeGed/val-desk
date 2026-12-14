"""Shared by every test package: the env app.py needs at import, and one app lifespan per session.

app.app's MCP session manager may run only once per process (StreamableHTTPSessionManager.run), so
every TestClient that needs the MCP endpoint shares this one: tests/core/test_http.py and tests/e2e.
"""
from __future__ import annotations

import os

os.environ.setdefault("PATH_TOKEN", "test-path-token-0123456789abcdef")
os.environ.setdefault("INGEST_TOKEN", "test-ingest-token")

import pytest  # noqa: E402


@pytest.fixture(scope="session")
def engine_http():
    from starlette.testclient import TestClient

    import app as engine_app

    with TestClient(engine_app.app) as client:
        yield client


@pytest.fixture(autouse=True)
def _no_x_pacing(monkeypatch):
    """news.x spaces twitterapi.io requests 0.25 s apart; fake answers come at once, so tests skip the spacing
    (tests/news/test_x.py checks it on its own)."""
    from news import x

    monkeypatch.setattr(x, "MIN_GAP_S", 0.0)
