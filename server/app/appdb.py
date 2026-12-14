"""Moon Builder Cloud — 생성된 앱의 영구 데이터 저장소.

앱(project) · 컬렉션 · 항목 3단 격리. 같은 코어를 두 입구로 노출한다.

  · 소유자/에디터: `/api/projects/{project_id}/db/...` (로그인 + 소유권 + CSRF)
  · 공개 앱 런타임: `/api/public/apps/{public_key}/...` (퍼블리시된 앱이 직접 호출, CORS 허용)

공개 입구는 키를 아는 앱만 자기 데이터에 닿는다(키는 앱 번들에 포함되는 공개 식별자).
그 대신 키별 레이트리밋·건수/용량 쿼터로 남용 범위를 좁힌다.
"""
from __future__ import annotations

import json
import re
import uuid
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from . import db, deps, http

MAX_ITEM_BYTES = 200_000
MAX_APP_BYTES = 4_000_000
MAX_RECORDS = 4_000
MAX_BULK = 300
MAX_BODY_BYTES = 2_000_000
PUBLIC_WRITE_RATE = 600
PUBLIC_WRITE_WINDOW = 600

COLLECTION_RE = re.compile(r"^[a-z][a-z0-9_-]{0,39}$")
ITEM_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
FIELD_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
PUBLIC_KEY_RE = re.compile(r"^[a-f0-9]{32}$")
RESERVED = ("id", "createdAt", "updatedAt")

CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, PATCH, PUT, DELETE, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Accept",
    "Access-Control-Max-Age": "86400",
}

owner_router = APIRouter(prefix="/api/projects/{project_id}/db", tags=["app-db"])
public_router = APIRouter(prefix="/api/public/apps", tags=["app-db-public"])


# ── 공통 ────────────────────────────────────────────────────────────────────

def _fail(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def _ok(payload: dict[str, Any]) -> JSONResponse:
    return JSONResponse(content={"ok": True, **payload})


def _body_json(raw: bytes) -> tuple[Any, JSONResponse | None]:
    if len(raw) > MAX_BODY_BYTES:
        return None, _fail(413, "too_large", f"요청이 너무 큽니다(최대 {MAX_BODY_BYTES // 1000}KB).")
    if not raw:
        return {}, None
    try:
        data = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        return None, _fail(400, "invalid_json", "JSON 본문을 읽을 수 없습니다.")
    return data, None


def _clean_doc(body: Any) -> tuple[dict[str, Any] | None, JSONResponse | None]:
    if not isinstance(body, dict):
        return None, _fail(400, "invalid_body", "항목은 JSON 객체여야 합니다.")
    out: dict[str, Any] = {}
    for key, value in body.items():
        if not isinstance(key, str) or not FIELD_RE.match(key) or key in RESERVED:
            continue
        out[key] = value
    if not out:
        return None, _fail(400, "empty_item", "저장할 값이 없습니다.")
    if len(out) > 80:
        return None, _fail(400, "too_many_fields", "항목 필드는 80개까지 저장할 수 있습니다.")
    try:
        size = len(json.dumps(out, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    except (TypeError, ValueError):
        return None, _fail(400, "invalid_body", "저장할 수 없는 값이 들어 있습니다.")
    if size > MAX_ITEM_BYTES:
        return None, _fail(413, "too_large", f"항목 하나가 너무 큽니다(최대 {MAX_ITEM_BYTES // 1000}KB).")
    return out, None


def _check_collection(name: str) -> str | None:
    raw = name or ""
    if raw != raw.lower():
        return None
    return raw if COLLECTION_RE.match(raw) and not raw.startswith("_") else None


def _project_row(project_id: str) -> dict[str, Any] | None:
    return db.q1("SELECT * FROM projects WHERE id = ? AND deleted_at IS NULL", (project_id,))


def _project_by_key(key: str) -> dict[str, Any] | None:
    if not PUBLIC_KEY_RE.match(key or ""):
        return None
    return db.q1("SELECT * FROM projects WHERE public_key = ? AND deleted_at IS NULL", (key,))


def _app_bytes(conn, project_id: str) -> int:
    row = conn.execute("SELECT COALESCE(SUM(LENGTH(data)),0) AS n FROM app_records WHERE project_id = ?",
                       (project_id,)).fetchone()
    return int(row["n"] if row else 0)


def _count(conn, project_id: str, collection: str) -> int:
    row = conn.execute("SELECT COUNT(*) AS n FROM app_records WHERE project_id = ? AND collection = ?",
                       (project_id, collection)).fetchone()
    return int(row["n"] if row else 0)


def _item(row) -> dict[str, Any]:
    try:
        value = json.loads(row["data"])
    except (TypeError, json.JSONDecodeError):
        value = {}
    if not isinstance(value, dict):
        value = {"value": value}
    value.setdefault("id", row["item_id"])
    value.setdefault("createdAt", row["created_at"])
    value.setdefault("updatedAt", row["updated_at"])
    return value


def _summary(project_id: str) -> dict[str, Any]:
    rows = db.q(
        "SELECT collection, COUNT(*) AS count, SUM(LENGTH(data)) AS bytes, MAX(updated_at) AS updated "
        "FROM app_records WHERE project_id = ? GROUP BY collection ORDER BY collection", (project_id,)
    )
    collections = [{"name": r["collection"], "count": int(r["count"]), "bytes": int(r["bytes"] or 0),
                    "updatedAt": int(r["updated"] or 0)} for r in rows]
    return {"collections": collections, "total": sum(c["count"] for c in collections),
            "bytes": sum(c["bytes"] for c in collections), "limits": {"records": MAX_RECORDS, "bytes": MAX_APP_BYTES}}


def _list(project_id: str, collection: str, params: Any) -> JSONResponse:
    def as_int(name: str, default: int, low: int, high: int) -> int:
        try:
            return max(low, min(high, int(params.get(name, default))))
        except (TypeError, ValueError):
            return default

    limit, offset = as_int("limit", 200, 1, 2000), as_int("offset", 0, 0, 1_000_000)
    order = "ASC" if str(params.get("order") or "").lower() == "asc" else "DESC"
    sort = str(params.get("sort") or "createdAt")
    where, values = ["project_id = ?", "collection = ?"], [project_id, collection]

    raw_filter = params.get("filter")
    if raw_filter:
        try:
            filters = json.loads(raw_filter)
        except (json.JSONDecodeError, RecursionError):
            return _fail(400, "invalid_filter", "filter는 JSON 객체여야 합니다.")
        if not isinstance(filters, dict):
            return _fail(400, "invalid_filter", "filter는 JSON 객체여야 합니다.")
        for key, value in list(filters.items())[:12]:
            if isinstance(key, str) and FIELD_RE.match(key):
                if isinstance(value, bool):
                    value = 1 if value else 0
                where.append("json_extract(data, ?) = ?")
                values += [f'$."{key}"', value]

    search = str(params.get("q") or "").strip()
    if search:
        escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append("data LIKE ? ESCAPE '\\'")
        values.append(f"%{escaped}%")

    total_values = list(values)
    if sort in ("createdAt", "created_at"):
        order_by = "created_at"
    elif sort in ("updatedAt", "updated_at"):
        order_by = "updated_at"
    elif sort == "id":
        order_by = "item_id"
    elif FIELD_RE.match(sort):
        order_by = "json_extract(data, ?)"
        values.append(f'$."{sort}"')
    else:
        order_by = "created_at"

    conn = db.connect()
    with db._lock:  # noqa: SLF001 — 짧은 읽기 구간 직렬화
        total = int(conn.execute(
            f"SELECT COUNT(*) AS n FROM app_records WHERE {' AND '.join(where)}", tuple(total_values)
        ).fetchone()["n"])
        rows = conn.execute(
            f"SELECT * FROM app_records WHERE {' AND '.join(where)} "
            f"ORDER BY {order_by} {order}, seq ASC LIMIT ? OFFSET ?",
            (*values, limit, offset),
        ).fetchall()
    items = [_item(r) for r in rows]
    return _ok({"collection": collection, "items": items, "count": len(items), "total": total,
                "limit": limit, "offset": offset})


def _create(project_id: str, collection: str, body: Any) -> JSONResponse:
    single = not isinstance(body, list)
    bodies = [body] if single else body
    if not bodies:
        return _fail(400, "empty_item", "저장할 값이 없습니다.")
    if len(bodies) > MAX_BULK:
        return _fail(413, "too_large", f"한 번에 {MAX_BULK}건까지 저장할 수 있습니다.")
    docs: list[dict[str, Any]] = []
    for entry in bodies:
        doc, problem = _clean_doc(entry)
        if problem:
            return problem
        docs.append(doc)

    now = db.now_ms()
    with db.tx() as conn:
        if _count(conn, project_id, collection) + len(docs) > MAX_RECORDS:
            return _fail(409, "quota", f"레코드는 앱당 {MAX_RECORDS}건까지 저장할 수 있습니다.")
        added = sum(len(json.dumps(d, ensure_ascii=False).encode("utf-8")) for d in docs)
        if _app_bytes(conn, project_id) + added > MAX_APP_BYTES:
            return _fail(413, "quota", f"앱 데이터는 {MAX_APP_BYTES // 1_000_000}MB까지 저장할 수 있습니다.")
        saved = []
        for index, doc in enumerate(docs):
            item_id, created = "itm_" + uuid.uuid4().hex[:14], now + index
            full = {"id": item_id, "createdAt": created, "updatedAt": created, **doc}
            conn.execute(
                "INSERT INTO app_records (project_id, collection, item_id, data, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (project_id, collection, item_id, json.dumps(full, ensure_ascii=False), created, created),
            )
            saved.append(full)
    return _ok({"item": saved[0], "collection": collection} if single else
               {"items": saved, "count": len(saved), "collection": collection})


def _get(project_id: str, collection: str, item_id: str) -> JSONResponse:
    row = db.q1("SELECT * FROM app_records WHERE project_id = ? AND collection = ? AND item_id = ?",
                (project_id, collection, item_id))
    return _ok({"item": _item(row)}) if row else _fail(404, "not_found", "항목을 찾을 수 없습니다.")


def _update(project_id: str, collection: str, item_id: str, body: Any, replace: bool) -> JSONResponse:
    doc, problem = _clean_doc(body)
    if problem:
        return problem
    with db.tx() as conn:
        row = conn.execute(
            "SELECT * FROM app_records WHERE project_id = ? AND collection = ? AND item_id = ?",
            (project_id, collection, item_id),
        ).fetchone()
        if not row:
            return _fail(404, "not_found", "항목을 찾을 수 없습니다.")
        current = _item(row)
        merged = doc if replace else {**{k: v for k, v in current.items() if k not in RESERVED}, **doc}
        full = {"id": item_id, "createdAt": row["created_at"], "updatedAt": db.now_ms(), **merged}
        size = len(json.dumps(full, ensure_ascii=False).encode("utf-8"))
        if size > MAX_ITEM_BYTES:
            return _fail(413, "too_large", f"항목 하나가 너무 큽니다(최대 {MAX_ITEM_BYTES // 1000}KB).")
        conn.execute(
            "UPDATE app_records SET data = ?, updated_at = ? WHERE project_id = ? AND collection = ? AND item_id = ?",
            (json.dumps(full, ensure_ascii=False), full["updatedAt"], project_id, collection, item_id),
        )
    return _ok({"item": full})


def _delete(project_id: str, collection: str, item_id: str | None) -> JSONResponse:
    with db.tx() as conn:
        if item_id:
            cur = conn.execute(
                "DELETE FROM app_records WHERE project_id = ? AND collection = ? AND item_id = ?",
                (project_id, collection, item_id))
            if not cur.rowcount:
                return _fail(404, "not_found", "항목을 찾을 수 없습니다.")
        else:
            cur = conn.execute("DELETE FROM app_records WHERE project_id = ? AND collection = ?",
                               (project_id, collection))
    return _ok({"removed": max(0, int(cur.rowcount or 0))})


def _reset(project_id: str, body: Any) -> JSONResponse:
    collection = ""
    if isinstance(body, dict) and body.get("collection"):
        collection = _check_collection(str(body["collection"])) or ""
        if not collection:
            return _fail(400, "invalid_collection", "컬렉션 이름을 확인해 주세요.")
    with db.tx() as conn:
        if collection:
            cur = conn.execute("DELETE FROM app_records WHERE project_id = ? AND collection = ?",
                               (project_id, collection))
            conn.execute("DELETE FROM app_meta WHERE project_id = ? AND key = ?", (project_id, f"seeded:{collection}"))
        else:
            cur = conn.execute("DELETE FROM app_records WHERE project_id = ?", (project_id,))
            conn.execute("DELETE FROM app_meta WHERE project_id = ?", (project_id,))
    return _ok({"collection": collection or None, "removed": max(0, int(cur.rowcount or 0))})


def _seed(project_id: str, collection: str, body: Any) -> JSONResponse:
    if not isinstance(body, dict) or not isinstance(body.get("items"), list) or not body["items"]:
        return _fail(400, "invalid_seed", "시드 데이터(items 배열)가 필요합니다.")
    if len(body["items"]) > MAX_BULK:
        return _fail(413, "too_large", f"시드는 한 번에 {MAX_BULK}건까지 넣을 수 있습니다.")
    if_empty = body.get("ifEmpty", True) is not False
    docs: list[dict[str, Any]] = []
    for entry in body["items"]:
        doc, problem = _clean_doc(entry)
        if problem:
            return problem
        docs.append(doc)

    now, key = db.now_ms(), f"seeded:{collection}"
    with db.tx() as conn:
        marker = conn.execute("SELECT value FROM app_meta WHERE project_id = ? AND key = ?",
                              (project_id, key)).fetchone()
        existing = _count(conn, project_id, collection)
        if marker or (if_empty and existing):
            if not marker:
                conn.execute("INSERT OR REPLACE INTO app_meta (project_id, key, value) VALUES (?, ?, '1')",
                             (project_id, key))
            rows = conn.execute(
                "SELECT * FROM app_records WHERE project_id = ? AND collection = ? ORDER BY seq ASC LIMIT 2000",
                (project_id, collection)).fetchall()
            return _ok({"seeded": False, "items": [_item(r) for r in rows], "total": existing})
        if existing + len(docs) > MAX_RECORDS:
            return _fail(409, "quota", f"레코드는 앱당 {MAX_RECORDS}건까지 저장할 수 있습니다.")
        added = sum(len(json.dumps(d, ensure_ascii=False).encode("utf-8")) for d in docs)
        if _app_bytes(conn, project_id) + added > MAX_APP_BYTES:
            return _fail(413, "quota", "앱 데이터 용량을 넘습니다.")
        saved = []
        for index, doc in enumerate(docs):
            item_id, created = "itm_" + uuid.uuid4().hex[:14], now + index
            full = {"id": item_id, "createdAt": created, "updatedAt": created, **doc}
            conn.execute(
                "INSERT INTO app_records (project_id, collection, item_id, data, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (project_id, collection, item_id, json.dumps(full, ensure_ascii=False), created, created))
            saved.append(full)
        conn.execute("INSERT OR REPLACE INTO app_meta (project_id, key, value) VALUES (?, ?, '1')", (project_id, key))
    return _ok({"seeded": True, "items": saved, "total": len(saved)})


# ── 소유자 API ─────────────────────────────────────────────────────────────

def _owner(request: Request, project_id: str) -> tuple[dict[str, Any] | None, JSONResponse | None]:
    user, _session, _bearer = deps.resolve(request)
    if not user:
        return None, http.error(401, "unauthorized", "로그인이 필요합니다.")
    row = _project_row(project_id)
    if not row or row["user_id"] != user["id"]:
        return None, http.error(404, "not_found", "프로젝트를 찾을 수 없습니다.")
    if request.method not in deps.SAFE_METHODS:
        if problem := deps.csrf_problem(request):
            return None, problem
    return row, None


def _owner_project(project_id: str) -> JSONResponse | None:
    if not _project_row(project_id):
        return http.error(404, "not_found", "프로젝트를 찾을 수 없습니다.")
    return None


@owner_router.get("")
def owner_summary(project_id: str, request: Request):
    _row, problem = _owner(request, project_id)
    return problem or _ok(_summary(project_id))


@owner_router.post("/_reset")
async def owner_reset(project_id: str, request: Request):
    _row, problem = _owner(request, project_id)
    if problem:
        return problem
    body, error = _body_json(await request.body())
    return error or _reset(project_id, body)


@owner_router.get("/{collection}")
def owner_list(project_id: str, collection: str, request: Request):
    _row, problem = _owner(request, project_id)
    if problem:
        return problem
    name = _check_collection(collection)
    if not name:
        return http.error(400, "invalid_collection", "컬렉션 이름을 확인해 주세요.")
    return _list(project_id, name, request.query_params)


@owner_router.post("/{collection}/_seed")
async def owner_seed(project_id: str, collection: str, request: Request):
    _row, problem = _owner(request, project_id)
    if problem:
        return problem
    name = _check_collection(collection)
    if not name:
        return http.error(400, "invalid_collection", "컬렉션 이름을 확인해 주세요.")
    body, error = _body_json(await request.body())
    return error or _seed(project_id, name, body)


@owner_router.post("/{collection}")
async def owner_create(project_id: str, collection: str, request: Request):
    _row, problem = _owner(request, project_id)
    if problem:
        return problem
    name = _check_collection(collection)
    if not name:
        return http.error(400, "invalid_collection", "컬렉션 이름을 확인해 주세요.")
    body, error = _body_json(await request.body())
    return error or _create(project_id, name, body)


@owner_router.delete("/{collection}")
def owner_clear(project_id: str, collection: str, request: Request):
    _row, problem = _owner(request, project_id)
    if problem:
        return problem
    name = _check_collection(collection)
    if not name:
        return http.error(400, "invalid_collection", "컬렉션 이름을 확인해 주세요.")
    return _delete(project_id, name, None)


@owner_router.get("/{collection}/{item_id}")
def owner_get(project_id: str, collection: str, item_id: str, request: Request):
    _row, problem = _owner(request, project_id)
    if problem:
        return problem
    name = _check_collection(collection)
    if not name or not ITEM_ID_RE.match(item_id) or item_id.startswith("_"):
        return http.error(400, "invalid_item", "항목 키를 확인해 주세요.")
    return _get(project_id, name, item_id)


@owner_router.patch("/{collection}/{item_id}")
async def owner_patch(project_id: str, collection: str, item_id: str, request: Request):
    _row, problem = _owner(request, project_id)
    if problem:
        return problem
    name = _check_collection(collection)
    if not name or not ITEM_ID_RE.match(item_id) or item_id.startswith("_"):
        return http.error(400, "invalid_item", "항목 키를 확인해 주세요.")
    body, error = _body_json(await request.body())
    return error or _update(project_id, name, item_id, body, replace=False)


@owner_router.put("/{collection}/{item_id}")
async def owner_put(project_id: str, collection: str, item_id: str, request: Request):
    _row, problem = _owner(request, project_id)
    if problem:
        return problem
    name = _check_collection(collection)
    if not name or not ITEM_ID_RE.match(item_id) or item_id.startswith("_"):
        return http.error(400, "invalid_item", "항목 키를 확인해 주세요.")
    body, error = _body_json(await request.body())
    return error or _update(project_id, name, item_id, body, replace=True)


@owner_router.delete("/{collection}/{item_id}")
def owner_delete(project_id: str, collection: str, item_id: str, request: Request):
    _row, problem = _owner(request, project_id)
    if problem:
        return problem
    name = _check_collection(collection)
    if not name or not ITEM_ID_RE.match(item_id) or item_id.startswith("_"):
        return http.error(400, "invalid_item", "항목 키를 확인해 주세요.")
    return _delete(project_id, name, item_id)


# ── 공개 앱 API ───────────────────────────────────────────────────────────

def _cors(response: Response) -> Response:
    for key, value in CORS_HEADERS.items():
        response.headers[key] = value
    response.headers["Cache-Control"] = "no-store"
    return response


@public_router.options("/{key}/{rest:path}")
def public_options(key: str, rest: str):
    return Response(status_code=204, headers=CORS_HEADERS)


def _public(request: Request, key: str) -> tuple[dict[str, Any] | None, JSONResponse | None]:
    project = _project_by_key(key)
    if not project:
        return None, _cors(_fail(404, "not_found", "앱을 찾을 수 없습니다."))
    if request.method not in deps.SAFE_METHODS:
        wait = http.retry_after(f"appdb:{(project['id'])}:{http.client_ip(request)}",
                                PUBLIC_WRITE_RATE, PUBLIC_WRITE_WINDOW)
        if wait:
            return None, _cors(_fail(429, "rate_limited", "저장 요청이 너무 많습니다. 잠시 뒤 다시 시도해 주세요."))
    return project, None


@public_router.get("/{key}")
def public_summary(key: str, request: Request):
    project, problem = _public(request, key)
    if problem:
        return problem
    return _cors(_ok({"appId": project["id"], **_summary(project["id"])}))


@public_router.post("/{key}/_reset")
async def public_reset(key: str, request: Request):
    # 공개 앱이 데이터를 통째로 지울 수 있으면 키를 아는 누구나 앱을 파괴할 수 있다.
    return _cors(_fail(403, "forbidden", "초기화는 앱 소유자만 할 수 있습니다."))


@public_router.get("/{key}/{collection}")
def public_list(key: str, collection: str, request: Request):
    project, problem = _public(request, key)
    if problem:
        return problem
    name = _check_collection(collection)
    if not name:
        return _cors(_fail(400, "invalid_collection", "컬렉션 이름을 확인해 주세요."))
    return _cors(_list(project["id"], name, request.query_params))


@public_router.post("/{key}/{collection}/_seed")
async def public_seed(key: str, collection: str, request: Request):
    project, problem = _public(request, key)
    if problem:
        return problem
    name = _check_collection(collection)
    if not name:
        return _cors(_fail(400, "invalid_collection", "컬렉션 이름을 확인해 주세요."))
    body, error = _body_json(await request.body())
    return _cors(error or _seed(project["id"], name, body))


@public_router.post("/{key}/{collection}")
async def public_create(key: str, collection: str, request: Request):
    project, problem = _public(request, key)
    if problem:
        return problem
    name = _check_collection(collection)
    if not name:
        return _cors(_fail(400, "invalid_collection", "컬렉션 이름을 확인해 주세요."))
    body, error = _body_json(await request.body())
    return _cors(error or _create(project["id"], name, body))


@public_router.delete("/{key}/{collection}")
def public_clear(key: str, collection: str, request: Request):
    return _cors(_fail(403, "forbidden", "컬렉션 전체 삭제는 앱 소유자만 할 수 있습니다."))


@public_router.get("/{key}/{collection}/{item_id}")
def public_get(key: str, collection: str, item_id: str, request: Request):
    project, problem = _public(request, key)
    if problem:
        return problem
    name = _check_collection(collection)
    if not name or not ITEM_ID_RE.match(item_id) or item_id.startswith("_"):
        return _cors(_fail(400, "invalid_item", "항목 키를 확인해 주세요."))
    return _cors(_get(project["id"], name, item_id))


@public_router.patch("/{key}/{collection}/{item_id}")
async def public_patch(key: str, collection: str, item_id: str, request: Request):
    project, problem = _public(request, key)
    if problem:
        return problem
    name = _check_collection(collection)
    if not name or not ITEM_ID_RE.match(item_id) or item_id.startswith("_"):
        return _cors(_fail(400, "invalid_item", "항목 키를 확인해 주세요."))
    body, error = _body_json(await request.body())
    return _cors(error or _update(project["id"], name, item_id, body, replace=False))


@public_router.put("/{key}/{collection}/{item_id}")
async def public_put(key: str, collection: str, item_id: str, request: Request):
    project, problem = _public(request, key)
    if problem:
        return problem
    name = _check_collection(collection)
    if not name or not ITEM_ID_RE.match(item_id) or item_id.startswith("_"):
        return _cors(_fail(400, "invalid_item", "항목 키를 확인해 주세요."))
    body, error = _body_json(await request.body())
    return _cors(error or _update(project["id"], name, item_id, body, replace=True))


@public_router.delete("/{key}/{collection}/{item_id}")
def public_delete(key: str, collection: str, item_id: str, request: Request):
    project, problem = _public(request, key)
    if problem:
        return problem
    name = _check_collection(collection)
    if not name or not ITEM_ID_RE.match(item_id) or item_id.startswith("_"):
        return _cors(_fail(400, "invalid_item", "항목 키를 확인해 주세요."))
    return _cors(_delete(project["id"], name, item_id))


# ── 도구·통계 ─────────────────────────────────────────────────────────────

def describe(project_id: str) -> dict[str, Any]:
    """생성 도구(app_db_schema)용 — 컬렉션·필드·건수·예시."""
    rows = db.q("SELECT collection, data FROM app_records WHERE project_id = ? ORDER BY updated_at DESC LIMIT 4000",
                (project_id,))
    collections: dict[str, dict[str, Any]] = {}
    for row in rows:
        bucket = collections.setdefault(row["collection"], {"name": row["collection"], "count": 0, "fields": [],
                                                            "sample": None})
        bucket["count"] += 1
        try:
            item = json.loads(row["data"])
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(item, dict):
            continue
        bucket["fields"] = list(dict.fromkeys(bucket["fields"] + [k for k in item if k not in RESERVED]))[:40]
        if bucket["sample"] is None:
            bucket["sample"] = {k: v for k, v in item.items() if k not in ("createdAt", "updatedAt")}
    items = sorted(collections.values(), key=lambda c: (-c["count"], c["name"]))
    return {"projectId": project_id, "collections": items, "total": sum(c["count"] for c in items)}


def stats() -> dict[str, Any]:
    row = db.q1("SELECT COUNT(*) AS records, COUNT(DISTINCT project_id) AS apps FROM app_records") or {}
    return {"records": int(row.get("records") or 0), "apps": int(row.get("apps") or 0),
            "limits": {"itemBytes": MAX_ITEM_BYTES, "appBytes": MAX_APP_BYTES, "records": MAX_RECORDS}}
