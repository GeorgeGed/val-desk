"""The HTTP routes and the MCP endpoint, through Starlette's TestClient."""
from __future__ import annotations

import base64
import json

import pytest

import app as engine_app
from desk import board

from .conftest import ENV, JPEG

MCP_HEADERS = {"accept": "application/json, text/event-stream", "content-type": "application/json"}
AUTH = {"authorization": f"Bearer {ENV['INGEST_TOKEN']}"}


@pytest.fixture(scope="module")
def http(engine_http):
    """The session's one app lifespan (tests/conftest.py): the MCP session manager runs once per app,
    and tests/e2e needs the same endpoint."""
    return engine_http


@pytest.fixture
def client(http, desk):
    engine_app.set_desk(desk)
    yield http
    engine_app.set_desk(None)


def rpc(client, method, params=None):
    r = client.post(f"/mcp/{engine_app.TOKEN}", headers=MCP_HEADERS,
                    json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})
    assert r.status_code == 200, r.text
    return r.json()["result"]


def call(client, name, args):
    return rpc(client, "tools/call", {"name": name, "arguments": args})


def payload(result):
    assert result["isError"] is False and "structuredContent" not in result
    [block] = result["content"]
    assert block["type"] == "text"
    return json.loads(block["text"])


def test_healthz(client):
    r = client.get("/healthz")
    assert r.status_code == 200 and r.text == "ok"


def test_tick_needs_the_desk_key(client, desk, fake):
    assert client.post("/tick").status_code == 401
    assert client.post("/tick", headers={"x-desk-key": "wrong"}).status_code == 401
    assert client.post("/tick", headers=AUTH).status_code == 401           # the tick uses X-Desk-Key, not Bearer
    fake.x_items = [fake.item(1, "Fnatic sign Boaster")]
    r = client.post("/tick", headers={"x-desk-key": ENV["INGEST_TOKEN"]})
    assert r.status_code == 200 and r.json()["ok"] is True and r.json()["drafted"] == 1
    desk.env["INGEST_TOKEN"] = ""
    assert client.post("/tick", headers={"x-desk-key": ""}).status_code == 503


def test_ingest_route(client):
    card = {"id": "abcdefabcdef", "speaker": "zikzlol", "text": '🎙️ zikz:\n\n"This roster is really going to win it all"',
            "vod": "https://www.twitch.tv/videos/1", "at": 10, "date": "2026-12-12", "subjects": ["zikz"],
            "about": "", "notes": [], "photos": [base64.b64encode(JPEG).decode()]}
    assert client.post("/ingest/quotes", json={"day": "d", "cards": [card]}).status_code == 401
    r = client.post("/ingest/quotes", headers={"authorization": f"bearer {ENV['INGEST_TOKEN']}"},
                    json={"day": "d", "cards": [card]})
    assert r.status_code == 200 and r.json()["created"] == 1
    again = client.post("/ingest/quotes", headers=AUTH, json={"day": "d", "cards": [card]}).json()
    assert (again["created"], again["updated"], again["unchanged"]) == (0, 0, 1)
    bad = client.post("/ingest/quotes", headers={**AUTH, "content-type": "application/json"}, content=b"{nope")
    assert bad.status_code == 400 and "error" in bad.json()


def test_photo_routes(client, fake):
    fake.x_items = [fake.item(1, "Fnatic sign Boaster")]
    client.post("/tick", headers={"x-desk-key": ENV["INGEST_TOKEN"]})
    assert client.get("/photos/jobs").status_code == 401
    jobs = client.get("/photos/jobs", headers=AUTH).json()["jobs"]
    job = [j for j in jobs if j["kind"] == "draft"][0]
    r = client.post(job["upload"]["full"], headers={**AUTH, "content-type": "image/jpeg"}, content=JPEG)
    assert r.status_code == 200 and r.json()["ok"] is True
    stale = client.post(job["upload"]["full"].replace("v=1", "v=9"), headers=AUTH, content=JPEG)
    assert stale.status_code == 409
    assert client.post(job["upload"]["full"], content=JPEG).status_code == 401
    two = [j for j in jobs if j["kind"] == "draft" and j["slot"] == "2"][0]
    r = client.post(two["reject"], headers=AUTH, json={"reason": "no face found"})
    assert r.status_code == 200 and r.json()["next"]["url"].endswith("_k.jpg")
    assert client.post("/photos/reject/abc/1", headers=AUTH, json={}).status_code == 404


def test_mcp_tools_list(client):
    tools = {t["name"]: t for t in rpc(client, "tools/list")["tools"]}
    assert set(tools) == {"board_get", "board_post", "board_image"}
    assert tools["board_get"]["annotations"]["readOnlyHint"] is True
    assert tools["board_image"]["annotations"]["readOnlyHint"] is True
    assert tools["board_post"]["annotations"]["readOnlyHint"] is False
    assert tools["board_get"]["inputSchema"]["required"] == ["path"]


def test_mcp_board_round_trip(client, fake):
    fake.x_items = [fake.item(1, "Fnatic sign Boaster")]
    client.post("/tick", headers={"x-desk-key": ENV["INGEST_TOKEN"]})
    feed = payload(call(client, "board_get", {"path": "/board/feed", "query": {"days": "3"}}))
    [d] = feed["drafts"]
    out = payload(call(client, "board_post", {"path": f"/board/draft/{d['id']}", "body": {"action": "skip"}}))
    assert out["ok"] is True and out["draft"]["column"] == "skipped"
    err = payload(call(client, "board_post", {"path": f"/board/draft/{d['id']}", "body": {"action": "post_now"}}))
    assert err == {"error": board.POST_OFF}
    missing = payload(call(client, "board_image", {"path": f"/board/img/{d['id']}/1"}))
    assert missing == {"missing": True, "reason": "Photo on its way from the Mac helper."}
    jobs = client.get("/photos/jobs", headers=AUTH).json()["jobs"]
    client.post([j for j in jobs if j["kind"] == "draft"][0]["upload"]["full"], headers=AUTH, content=JPEG)
    img = call(client, "board_image", {"path": f"/board/img/{d['id']}/1", "query": {"s": "thumb"}})
    [block] = img["content"]
    assert block["type"] == "image" and block["mimeType"] == "image/jpeg"
    assert base64.b64decode(block["data"]) == JPEG
    login = payload(call(client, "board_post", {"path": "/board/login", "body": {"email": "a", "password": "b"}}))
    assert login == {"token": "val-desk"}


def test_mcp_errors_are_payloads_not_tool_errors(client, monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("store down, key sk-ant-test-key-123456")

    monkeypatch.setattr(board, "get", boom)
    out = payload(call(client, "board_get", {"path": "/board/feed"}))
    assert out["error"].startswith("The desk hit an error: RuntimeError: store down")
    assert "sk-ant-test-key-123456" not in out["error"]
    monkeypatch.setattr(board, "image", boom)
    out = payload(call(client, "board_image", {"path": "/board/img/1/1"}))
    assert out["missing"] is True and "sk-ant" not in out["reason"]


def test_wrong_mcp_path_is_not_found(client):
    r = client.post("/mcp/not-the-token", headers=MCP_HEADERS,
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    assert r.status_code == 404
