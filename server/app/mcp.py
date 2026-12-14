"""Moon Builder Cloud — in-process MCP 서버 (JSON-RPC 2.0 over HTTP).

오라클 1GB 노드에서 상주 자식 프로세스를 늘리지 않으려고, MCP 규격의 서버 쪽
메서드(`initialize`, `tools/list`, `tools/call`, `ping`)를 FastAPI 라우터 하나에
그대로 구현했다. 전송은 Streamable HTTP 의 단순형(요청 1건 = 응답 1건 JSON)이다.

    POST /builder/api/mcp           ← JSON-RPC (x-moon-access 필요)
    GET  /builder/api/mcp/tools     ← 빌더 UI 패널용 목록(읽기 전용 메타데이터)

클라이언트가 보내는 예:

    {"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}
    {"jsonrpc":"2.0","id":2,"method":"tools/list"}
    {"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"calc","arguments":{"expression":"320000*0.033"}}}

생성 파이프라인은 이 라우터를 거치지 않고 같은 레지스트리(`app/tools.py`)를 직접 부른다
(HTTP 왕복·직렬화 비용을 아끼기 위해). 두 경로가 같은 도구 정의를 쓴다.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from . import db, deps, tools

PROTOCOL_VERSION = "2025-06-18"
SERVER_NAME = "moon-builder-cloud-mcp"

router = APIRouter(prefix="/api/mcp", tags=["mcp"])


def _rpc_result(msg_id: Any, result: dict[str, Any]) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": msg_id, "result": result})


def _rpc_error(msg_id: Any, code: int, message: str, data: Any = None) -> JSONResponse:
    body: dict[str, Any] = {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}
    if data is not None:
        body["error"]["data"] = data
    return JSONResponse(body, status_code=200)


def server_info() -> dict[str, Any]:
    try:
        from .main import VERSION  # 런타임 지연 import (순환 없음)
    except Exception:  # noqa: BLE001
        VERSION = "0"
    return {"name": SERVER_NAME, "version": VERSION, "title": "Moon Builder MCP"}


def tools_list() -> list[dict[str, Any]]:
    out = []
    for item in tools.catalog():
        out.append(
            {
                "name": item["name"],
                "title": item["title"],
                "description": item["description"],
                "inputSchema": item["inputSchema"],
                "annotations": {"readOnlyHint": bool(item["readonly"]), "openWorldHint": item["name"] == "web_fetch"},
            }
        )
    return out


@router.post("")
async def rpc(request: Request):
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return _rpc_error(None, -32700, "JSON 을 해석하지 못했습니다.")

    if isinstance(body, list):  # 배치는 첫 항목만 처리
        body = body[0] if body else {}
    if not isinstance(body, dict):
        return _rpc_error(None, -32600, "잘못된 요청입니다.")

    msg_id = body.get("id")
    method = body.get("method")
    params = body.get("params") if isinstance(body.get("params"), dict) else {}

    if method == "initialize":
        return _rpc_result(
            msg_id,
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}, "logging": {}},
                "serverInfo": server_info(),
                "instructions": "Moon Builder Cloud의 생성 보조 도구. 모두 읽기 전용입니다.",
            },
        )
    if method in ("notifications/initialized", "notifications/cancelled"):
        return Response(status_code=202)
    if method == "ping":
        return _rpc_result(msg_id, {})
    if method == "tools/list":
        return _rpc_result(msg_id, {"tools": tools_list()})
    if method == "tools/call":
        name = str(params.get("name") or "")
        arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        if name == "app_db_schema":
            # 다른 프로젝트의 데이터 예시를 읽지 못하게 소유권을 확인한다.
            user = deps.optional_user(request)
            project_id = str(arguments.get("app_id") or "")
            owned = bool(user and db.q1(
                "SELECT 1 FROM projects WHERE id = ? AND user_id = ? AND deleted_at IS NULL",
                (project_id, user["id"])))
            if not owned:
                return _rpc_error(msg_id, -32001, "해당 앱 데이터에 접근할 수 없습니다.")
        payload = await tools.call(name, arguments)
        return _rpc_result(
            msg_id,
            {
                "content": [{"type": "text", "text": _to_text(payload)}],
                "isError": not bool(payload.get("ok")),
                "structuredContent": payload,
            },
        )
    return _rpc_error(msg_id, -32601, f"지원하지 않는 메서드: {method}")


def _to_text(payload: dict[str, Any]) -> str:
    import json

    try:
        return json.dumps(payload, ensure_ascii=False)[:20000]
    except Exception:  # noqa: BLE001
        return str(payload)[:20000]


@router.get("/tools")
async def list_tools():
    """빌더 UI 패널용 — 읽기 전용 메타데이터만."""
    return {
        "server": server_info(),
        "protocol": PROTOCOL_VERSION,
        "transport": "http-jsonrpc",
        "endpoint": "/api/mcp",
        "tools": tools.catalog(),
        "presets": {"create": list(tools.CREATE_TOOLS), "edit": list(tools.EDIT_TOOLS)},
    }


@router.get("/health")
async def mcp_health():
    return {"ok": True, "tools": len(tools.catalog())}
