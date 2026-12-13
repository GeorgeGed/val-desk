"""VAL Desk engine: George's VALORANT news desk on Cloud Run.

An MCP server (the claude.ai connector "VAL Desk") carrying the board's HTTP API in three tools,
plus plain HTTP routes for Cloud Scheduler, the Quote Desk and the Mac photo helper.

    /mcp/<PATH_TOKEN>                       board_get, board_post, board_image
    GET  /healthz
    POST /tick[?backfill_h=N]               header X-Desk-Key: <INGEST_TOKEN>; backfill reads X back N h (max 24)
    POST /ingest/quotes                     Authorization: Bearer <INGEST_TOKEN>
    GET  /photos/jobs                       Bearer
    POST /photos/upload/<id>/<slot>?kind=full|thumb&v=<v>   Bearer, raw JPEG body
    POST /photos/reject/<id>/<slot>?v=<v>   Bearer, {reason}
"""
from __future__ import annotations

import base64
import json
import os
import threading
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, ImageContent, TextContent, ToolAnnotations
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse

from desk import board, ingest, photojobs, tick
from desk.context import Desk
from desk.ops import record_error
from desk.util import compact_json, same_secret

_desk: Desk | None = None
_desk_lock = threading.Lock()


def desk() -> Desk:
    global _desk
    if _desk is None:
        with _desk_lock:
            if _desk is None:
                _desk = Desk.from_env()
    return _desk


def set_desk(new: Desk | None) -> None:
    """Tests (and local runs) swap in a Desk over memory storage."""
    global _desk
    with _desk_lock:
        _desk = new


server = MCPServer(
    name="VAL Desk",
    instructions=(
        "George's VALORANT news desk board. board_get reads a /board/* path (feed, dayplan, library, "
        "lib/player, results, tier2, perf, sources, health, settings, draft/<id>, video/<id>?part=N). board_post writes one "
        "(draft/<id> actions, photo/newphoto/pick, compose, settings, sources, playbook). board_image returns "
        "one image (/board/img/<id>/<slot>, /board/lib/player/<name>/<id>, /board/lib/stock/<key>). Answers are "
        "the board API's JSON; an error is {\"error\": sentence}."
    ),
)


def _text(payload: Any) -> CallToolResult:
    """Compact JSON in one text block (no structured copy, so big feeds stay half the size)."""
    return CallToolResult(content=[TextContent(type="text", text=compact_json(payload))])


def _guard(kind: str, fn, *args) -> Any:
    try:
        return fn(*args)
    except Exception as exc:  # noqa: BLE001 - tools never raise: the board shows {error}
        d = desk()
        text = record_error(d, f"board {kind}", exc)
        return {"error": f"The desk hit an error: {text}"}


@server.tool(
    name="board_get",
    title="Read the VAL board",
    description="GET a board API path, e.g. {path: \"/board/feed\", query: {days: \"3\"}}. Returns that JSON.",
    annotations=ToolAnnotations(title="Read the VAL board", read_only_hint=True, open_world_hint=False),
)
def board_get(path: str, query: dict = {}) -> CallToolResult:  # noqa: B006 - never mutated
    return _text(_guard("get", board.get, desk(), path, query or {}))


@server.tool(
    name="board_post",
    title="Change the VAL board",
    description=("POST a board API path, e.g. {path: \"/board/draft/12\", body: {action: \"skip\"}}. "
                 "Photo uploads send body {base64, mime}. Returns that JSON; errors come back as {error}."),
    annotations=ToolAnnotations(title="Change the VAL board", read_only_hint=False, destructive_hint=False,
                                idempotent_hint=False, open_world_hint=False),
)
def board_post(path: str, body: dict = {}) -> CallToolResult:  # noqa: B006 - never mutated
    return _text(_guard("post", board.post, desk(), path, body if body is not None else {}))


@server.tool(
    name="board_image",
    title="Get a VAL board image",
    description=("One image as MCP image content, e.g. {path: \"/board/img/12/1\", query: {s: \"thumb\"}}. "
                 "With no bytes yet it returns {missing: true, reason}."),
    annotations=ToolAnnotations(title="Get a VAL board image", read_only_hint=True, open_world_hint=False),
)
def board_image(path: str, query: dict = {}) -> CallToolResult:  # noqa: B006 - never mutated
    try:
        got, reason = board.image(desk(), path, query or {})
    except Exception as exc:  # noqa: BLE001
        got, reason = None, f"The desk hit an error: {record_error(desk(), 'board image', exc)}"
    if not got:
        return _text({"missing": True, "reason": reason or "No image."})
    data, mime = got
    return CallToolResult(content=[ImageContent(type="image", data=base64.b64encode(data).decode("ascii"),
                                                mime_type=mime)])


# ── HTTP routes ───────────────────────────────────────────────────────────────
def _bearer(request: Request) -> str:
    auth = request.headers.get("authorization") or ""
    return auth[7:].strip() if auth[:7].lower() == "bearer " else ""


def _denied(request: Request, given: str) -> JSONResponse | None:
    expected = desk().key("INGEST_TOKEN")
    if not expected:
        return JSONResponse({"error": "INGEST_TOKEN is not set on the desk."}, status_code=503)
    if not same_secret(given, expected):
        return JSONResponse({"error": "Wrong or missing key."}, status_code=401)
    return None


async def _json_body(request: Request, limit: int) -> tuple[Any, JSONResponse | None]:
    size = request.headers.get("content-length")
    if size and size.isdigit() and int(size) > limit:
        return None, JSONResponse({"error": "Body too large."}, status_code=413)
    raw = await request.body()
    if len(raw) > limit:
        return None, JSONResponse({"error": "Body too large."}, status_code=413)
    if not raw:
        return {}, None
    try:
        return json.loads(raw), None
    except (ValueError, UnicodeDecodeError):
        return None, JSONResponse({"error": "Body is not JSON."}, status_code=400)


@server.custom_route("/healthz", methods=["GET"])
async def healthz(request: Request) -> PlainTextResponse:
    return PlainTextResponse("ok")


@server.custom_route("/health", methods=["GET"])
async def health(request: Request) -> PlainTextResponse:
    """Cloud Run's front end keeps /healthz for itself on *.run.app, so outside checks use /health."""
    return PlainTextResponse("ok")


@server.custom_route("/tick", methods=["POST"])
async def tick_route(request: Request) -> JSONResponse:
    denied = _denied(request, request.headers.get("x-desk-key") or "")
    if denied:
        return denied
    raw = request.query_params.get("backfill_h") or ""
    hours = float(raw) if raw.replace(".", "", 1).isdigit() else 0.0
    summary = await run_in_threadpool(tick.run_tick, desk(), None, int(min(hours, 24.0) * 3600))
    return JSONResponse(summary)


@server.custom_route("/ingest/quotes", methods=["POST"])
async def ingest_route(request: Request) -> JSONResponse:
    denied = _denied(request, _bearer(request))
    if denied:
        return denied
    body, bad = await _json_body(request, 48 * 1024 * 1024)
    if bad:
        return bad
    status, payload = await run_in_threadpool(ingest.ingest_quotes, desk(), body)
    return JSONResponse(payload, status_code=status)


@server.custom_route("/photos/jobs", methods=["GET"])
async def jobs_route(request: Request) -> JSONResponse:
    denied = _denied(request, _bearer(request))
    if denied:
        return denied
    return JSONResponse(await run_in_threadpool(photojobs.jobs, desk()))


@server.custom_route("/photos/upload/{job}/{slot}", methods=["POST"])
async def upload_route(request: Request) -> JSONResponse:
    denied = _denied(request, _bearer(request))
    if denied:
        return denied
    size = request.headers.get("content-length")
    if size and size.isdigit() and int(size) > photojobs.MAX_BYTES:
        return JSONResponse({"error": "Image is over 12 MB."}, status_code=413)
    data = await request.body()
    status, payload = await run_in_threadpool(
        photojobs.upload, desk(), request.path_params["job"], request.path_params["slot"],
        request.query_params.get("kind") or "full", request.query_params.get("v"), data)
    return JSONResponse(payload, status_code=status)


@server.custom_route("/photos/reject/{job}/{slot}", methods=["POST"])
async def reject_route(request: Request) -> JSONResponse:
    denied = _denied(request, _bearer(request))
    if denied:
        return denied
    body, bad = await _json_body(request, 64 * 1024)
    if bad:
        return bad
    body = body if isinstance(body, dict) else {}
    reason = str(body.get("reason") or "")
    v = request.query_params.get("v")
    if v in (None, "") and body.get("v") not in (None, ""):
        v = str(body["v"])          # the Mac helper sends v in both places
    status, payload = await run_in_threadpool(
        photojobs.reject, desk(), request.path_params["job"], request.path_params["slot"], v, reason)
    return JSONResponse(payload, status_code=status)


TOKEN = os.environ.get("PATH_TOKEN", "")
if len(TOKEN) < 24:
    raise SystemExit("PATH_TOKEN missing or too short")

app = server.streamable_http_app(
    streamable_http_path=f"/mcp/{TOKEN}",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    host="0.0.0.0",
)
