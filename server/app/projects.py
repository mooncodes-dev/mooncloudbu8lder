"""Moon Builder Cloud — 프로젝트·버전·퍼블리시 API."""
from __future__ import annotations

import json
import re
import secrets
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Request

from . import db, deps, http
from .config import RESERVED_SLUGS, ROOT, settings
from .engines import ENGINE_PUBLIC

router = APIRouter(prefix="/api/projects")

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,46}[a-z0-9]$")
TEMPLATES_PATH = ROOT / "server" / "templates.json"
PREMIUM_PATHS = (
    ROOT / "src" / "data" / "premium_templates_50.json",
    ROOT / "server" / "premium_templates_50.json",
    ROOT / "data" / "premium_templates_50.json",
)
# 크몽 실수요 조사로 뽑은 풀스택 업무 앱 20종 (2026-12-15).
EXTRA_PATHS = (
    ROOT / "src" / "data" / "kmong_fullstack_templates.json",
    ROOT / "server" / "kmong_fullstack_templates.json",
    ROOT / "data" / "kmong_fullstack_templates.json",
)
TEMPLATE_PATHS = PREMIUM_PATHS + EXTRA_PATHS
_template_cache: dict | None = None
_template_stamp: tuple = ()


def _stamp() -> tuple:
    out = []
    for path in (TEMPLATES_PATH, *TEMPLATE_PATHS):
        try:
            stat = path.stat()
            out.append((str(path), stat.st_mtime_ns, stat.st_size))
        except OSError:
            out.append((str(path), 0, 0))
    return tuple(out)


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _merge(base: dict[str, Any], extra: Any, source: str) -> None:
    """프리미엄 템플릿 파일을 기존 카탈로그에 합친다(형식이 조금 달라도 받아 준다)."""
    if isinstance(extra, dict):
        items = extra.get("templates") or extra.get("items") or []
        categories = extra.get("categories") or []
        kinds = extra.get("kinds") or []
    elif isinstance(extra, list):
        items, categories, kinds = extra, [], []
    else:
        return
    have = {t.get("id") for t in base.get("templates", []) if isinstance(t, dict)}
    for item in items:
        if not isinstance(item, dict) or not item.get("id") or item["id"] in have:
            continue
        item = dict(item)
        item.setdefault("category", "premium")
        item.setdefault("kind", "dashboard")
        item.setdefault("icon", "✦")
        item.setdefault("collections", [])
        item.setdefault("desc", "")
        item.setdefault("prompt", item.get("description") or item.get("desc") or "")
        item["premium"] = True
        item["source"] = source
        base["templates"].append(item)
        have.add(item["id"])
    cats = {c.get("id"): c for c in base.get("categories", []) if isinstance(c, dict)}
    for cat in categories:
        if isinstance(cat, dict) and cat.get("id") and cat["id"] not in cats:
            cats[cat["id"]] = {"id": cat["id"], "label": cat.get("label") or cat["id"]}
    base["categories"] = list(cats.values())
    base_kinds = list(base.get("kinds") or [])
    extra_kinds = [k for k in kinds if isinstance(k, str)]
    base["kinds"] = list(dict.fromkeys(base_kinds + extra_kinds))


def templates() -> dict[str, Any]:
    global _template_cache, _template_stamp
    stamp = _stamp()
    if _template_cache is not None and stamp == _template_stamp:
        return _template_cache
    base = _load_json(TEMPLATES_PATH)
    if not isinstance(base, dict):
        base = {"version": 1, "categories": [], "kinds": [], "templates": []}
    base.setdefault("templates", [])
    for path in TEMPLATE_PATHS:
        if path.is_file():
            _merge(base, _load_json(path), path.name)
    base["count"] = len(base["templates"])
    base["updatedAt"] = max((s[1] for s in stamp), default=0)
    _template_cache, _template_stamp = base, stamp
    return base


def template_by_id(template_id: str) -> dict[str, Any] | None:
    return next((t for t in templates().get("templates", []) if t.get("id") == template_id), None)


def slugify(name: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    text = re.sub(r"-{2,}", "-", text)[:40].strip("-")
    if len(text) < 3:
        text = "app-" + secrets.token_hex(3)
    return text


def unique_slug(base: str) -> str:
    candidate = base
    for _ in range(20):
        if candidate not in RESERVED_SLUGS and not db.q1("SELECT 1 FROM projects WHERE slug = ?", (candidate,)):
            return candidate
        candidate = f"{base[:38]}-{secrets.token_hex(2)}"
    return f"app-{secrets.token_hex(5)}"


def project_view(row: dict[str, Any], public_key: str = "") -> dict[str, Any]:
    pub = row.get("public_key") or public_key
    slug = row.get("slug")
    return {
        "id": row["id"],
        "name": row["name"],
        "title": row.get("title") or row["name"],
        "description": row.get("description") or "",
        "status": row["status"],
        "templateId": row.get("template_id"),
        "slug": slug,
        "url": f"/p/{slug}/" if slug else None,
        "previewUrl": f"/preview/{row['id']}/?k={pub}",
        "publicKey": pub,
        "views": int(row.get("views") or 0),
        "publishedAt": row.get("published_at"),
        "publishedBytes": int(row.get("published_bytes") or 0),
        "currentVersion": int(row.get("current_version") or 0),
        "createdAt": int(row.get("created_at") or 0),
        "updatedAt": int(row.get("updated_at") or 0),
    }


def version_view(row: dict[str, Any], with_files: bool = False) -> dict[str, Any]:
    out = {
        "id": row["id"],
        "versionNo": int(row["version_no"]),
        "title": row.get("title"),
        "prompt": (row.get("prompt") or "")[:400],
        "note": row.get("note"),
        "buildOk": bool(row.get("build_ok")),
        "sizeBytes": int(row.get("size_bytes") or 0),
        "createdAt": int(row.get("created_at") or 0),
    }
    if with_files:
        try:
            out["files"] = json.loads(row["files_json"])
        except (TypeError, json.JSONDecodeError):
            out["files"] = []
    return out


def owned_project(project_id: str, user: dict[str, Any]) -> dict[str, Any] | None:
    row = db.q1("SELECT * FROM projects WHERE id = ? AND deleted_at IS NULL", (project_id,))
    if not row or row["user_id"] != user["id"]:
        return None
    return row


def _csrf(request: Request, user: dict[str, Any]):
    return deps.csrf_problem(request)


def _read_files(row: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        files = json.loads(row.get("files_json") or "[]")
        return [f for f in files if isinstance(f, dict) and isinstance(f.get("path"), str)]
    except (TypeError, json.JSONDecodeError):
        return []


def _app_limit_problem(user: dict[str, Any]) -> str | None:
    plan = settings.plan(deps.effective_plan(user))
    if plan["apps"] is None:
        return None
    count = db.q1("SELECT COUNT(*) AS n FROM projects WHERE user_id = ? AND deleted_at IS NULL",
                  (user["id"],)) or {"n": 0}
    if int(count["n"]) >= int(plan["apps"]):
        return f"{plan['name']} 요금제에서는 앱을 {plan['apps']}개까지 만들 수 있습니다."
    return None


def _next_version(conn, project_id: str, files: list[dict], title: str, prompt: str, note: str,
                  build_ok: bool) -> int:
    row = conn.execute("SELECT COALESCE(MAX(version_no),0) AS n FROM project_versions WHERE project_id = ?",
                       (project_id,)).fetchone()
    number = int(row["n"] if row else 0) + 1
    payload = json.dumps(files, ensure_ascii=False)
    conn.execute(
        "INSERT INTO project_versions (id, project_id, version_no, files_json, title, prompt, note, build_ok, "
        "size_bytes, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (db.new_id("ver"), project_id, number, payload, title, (prompt or "")[:4000], note[:200],
         1 if build_ok else 0, len(payload.encode("utf-8")), db.now_ms()),
    )
    conn.execute("UPDATE projects SET current_version = ? WHERE id = ?", (number, project_id))
    return number


def save_version(project_id: str, files: list[dict], title: str, prompt: str, note: str, build_ok: bool) -> int:
    with db.tx() as conn:
        return _next_version(conn, project_id, files, title, prompt, note, build_ok)


# ── 목록·생성 ──────────────────────────────────────────────────────────────

@router.get("")
def list_projects(request: Request):
    user = deps.require_user(request)
    rows = db.q("SELECT * FROM projects WHERE user_id = ? AND deleted_at IS NULL ORDER BY updated_at DESC",
                (user["id"],))
    return {"items": [project_view(r) for r in rows]}


@router.post("", status_code=201)
async def create_project(request: Request):
    user = deps.require_user(request)
    if problem := _csrf(request, user):
        return problem
    try:
        body = await request.json()
    except (ValueError, RecursionError):
        body = {}
    if not isinstance(body, dict):
        body = {}
    prompt = str(body.get("prompt") or "").strip()
    if not prompt:
        return http.error(422, "invalid_prompt", "만들고 싶은 앱을 한 줄로 적어 주세요.")
    if len(prompt) > 12000:
        return http.error(422, "invalid_prompt", "요청이 너무 깁니다(최대 12,000자).")
    template_id = str(body.get("templateId") or "").strip() or None
    template = template_by_id(template_id) if template_id else None
    if template_id and not template:
        return http.error(422, "invalid_template", "템플릿을 찾을 수 없습니다.")
    if limit := _app_limit_problem(user):
        return http.error(403, "plan_limit", limit, hint="요금제를 올리면 더 만들 수 있습니다.")
    from . import generation as _generation

    model = str(body.get("model") or "").strip()
    engine = str(body.get("engine") or "").strip()
    if engine:
        from . import engines as _engines

        resolved, engine_error = _engines.resolve_create_model(engine, user)
        if engine_error:
            return http.error(422, "invalid_engine", engine_error)
        model = resolved
    if model and not _generation.model_allowed(model, user):
        return http.error(422, "invalid_model", "지원하지 않는 모델입니다.")
    if model == ENGINE_PUBLIC:
        return http.error(422, "invalid_model", "지원하지 않는 모델입니다.")
    name = str(body.get("name") or "").strip()[:60] or (template or {}).get("title") or prompt[:24]
    now, pid = db.now_ms(), db.new_id("prj")
    with db.tx():
        db.insert("projects", {
            "id": pid, "user_id": user["id"], "name": name, "title": name,
            "description": (template or {}).get("desc") or "",
            "template_id": template_id, "files_json": "[]", "status": "building",
            "current_version": 0, "slug": None, "public_key": secrets.token_hex(16),
            "created_at": now, "updated_at": now,
        })
        db.audit(user["id"], "project.create", "project", pid, http.client_ip(request),
                 {"templateId": template_id})
    from . import generation

    result = generation.create_job(project_id=pid, user=user, kind="create", prompt=prompt,
                                   request_ip=http.client_ip(request), model=model)
    if not result.get("ok"):
        db.update("projects", pid, {"status": "error", "deleted_at": db.now_ms()})
        return http.error(result.get("status", 402), result.get("code", "insufficient_credits"),
                          result.get("message", "생성을 시작할 수 없습니다."), hint=result.get("hint"),
                          required=result.get("required"), balance=result.get("balance"))
    row = db.q1("SELECT * FROM projects WHERE id = ?", (pid,))
    return {"project": project_view(row), "jobId": result["jobId"], "credits": result.get("credits")}


@router.get("/{project_id}")
def get_project(project_id: str, request: Request):
    user = deps.require_user(request)
    row = owned_project(project_id, user)
    if not row:
        return http.error(404, "not_found", "프로젝트를 찾을 수 없습니다.")
    versions = db.q("SELECT * FROM project_versions WHERE project_id = ? ORDER BY version_no DESC LIMIT 30",
                    (project_id,))
    from . import generation

    return {
        "project": project_view(row),
        "files": _read_files(row),
        "versions": [version_view(v) for v in versions],
        "activeJob": generation.active_job(project_id),
        "limits": deps.limits_for(user),
    }


@router.patch("/{project_id}")
async def update_project(project_id: str, request: Request):
    user = deps.require_user(request)
    if problem := _csrf(request, user):
        return problem
    row = owned_project(project_id, user)
    if not row:
        return http.error(404, "not_found", "프로젝트를 찾을 수 없습니다.")
    try:
        body = await request.json()
    except (ValueError, RecursionError):
        body = {}
    changes: dict[str, Any] = {}
    if isinstance(body, dict):
        if "name" in body:
            name = str(body.get("name") or "").strip()
            if not 1 <= len(name) <= 60:
                return http.error(422, "invalid_name", "이름은 1~60자로 입력해 주세요.")
            changes["name"] = name
            if row.get("title") == row.get("name"):
                changes["title"] = name
        if "description" in body:
            changes["description"] = str(body.get("description") or "").strip()[:300]
    if changes:
        changes["updated_at"] = db.now_ms()
        db.update("projects", project_id, changes)
    return {"project": project_view(db.q1("SELECT * FROM projects WHERE id = ?", (project_id,)))}


@router.delete("/{project_id}")
def delete_project(project_id: str, request: Request):
    user = deps.require_user(request)
    if problem := _csrf(request, user):
        return problem
    row = owned_project(project_id, user)
    if not row:
        return http.error(404, "not_found", "프로젝트를 찾을 수 없습니다.")
    with db.tx():
        db.update("projects", project_id, {"deleted_at": db.now_ms(), "slug": None, "published_at": None,
                                           "status": "deleted"})
        db.audit(user["id"], "project.delete", "project", project_id, http.client_ip(request))
    from . import generation

    generation.remove_build(project_id)
    return {"ok": True, "id": project_id}


# ── 생성·빌드·버전 ────────────────────────────────────────────────────────

@router.post("/{project_id}/generate")
async def generate(project_id: str, request: Request):
    user = deps.require_user(request)
    if problem := _csrf(request, user):
        return problem
    row = owned_project(project_id, user)
    if not row:
        return http.error(404, "not_found", "프로젝트를 찾을 수 없습니다.")
    try:
        body = await request.json()
    except (ValueError, RecursionError):
        body = {}
    prompt = str((body or {}).get("prompt") or "").strip()
    if not prompt:
        return http.error(422, "invalid_prompt", "수정할 내용을 적어 주세요.")
    if len(prompt) > 12000:
        return http.error(422, "invalid_prompt", "요청이 너무 깁니다(최대 12,000자).")
    from . import generation

    model = str((body or {}).get("model") or "").strip() if isinstance(body, dict) else ""
    engine = str((body or {}).get("engine") or "").strip() if isinstance(body, dict) else ""
    if engine:
        from . import engines as _engines

        resolved, engine_error = _engines.resolve_edit_model(engine, user)
        if engine_error:
            return http.error(422, "invalid_engine", engine_error)
        model = resolved
    if model and not generation.model_allowed(model, user):
        return http.error(422, "invalid_model", "지원하지 않는 모델입니다.")
    result = generation.create_job(project_id=project_id, user=user, kind="edit", prompt=prompt,
                                   request_ip=http.client_ip(request), model=model)
    if not result.get("ok"):
        return http.error(result.get("status", 402), result.get("code", "insufficient_credits"),
                          result.get("message", "생성을 시작할 수 없습니다."), hint=result.get("hint"),
                          required=result.get("required"), balance=result.get("balance"))
    return {"jobId": result["jobId"], "credits": result.get("credits")}


@router.get("/{project_id}/jobs")
def project_jobs(project_id: str, request: Request):
    user = deps.require_user(request)
    if not owned_project(project_id, user):
        return http.error(404, "not_found", "프로젝트를 찾을 수 없습니다.")
    rows = db.q("SELECT * FROM jobs WHERE project_id = ? ORDER BY created_at DESC LIMIT 20", (project_id,))
    return {"items": [job_view(r) for r in rows]}


def job_view(row: dict[str, Any]) -> dict[str, Any]:
    out = {
        "id": row["id"], "projectId": row.get("project_id"), "kind": row["kind"], "status": row["status"],
        "stage": row["stage"], "detail": row.get("detail"), "createdAt": int(row["created_at"]),
        "startedAt": row.get("started_at"), "finishedAt": row.get("finished_at"),
        "credits": int(row.get("credits_charged") or 0),
    }
    for key in ("error_json", "result_json", "usage_json"):
        if row.get(key):
            try:
                out[key.replace("_json", "")] = json.loads(row[key])
            except (TypeError, json.JSONDecodeError):
                pass
    return out


@router.post("/{project_id}/build")
async def build(project_id: str, request: Request):
    user = deps.require_user(request)
    if problem := _csrf(request, user):
        return problem
    row = owned_project(project_id, user)
    if not row:
        return http.error(404, "not_found", "프로젝트를 찾을 수 없습니다.")
    try:
        body = await request.json()
    except (ValueError, RecursionError):
        body = {}
    raw_files = (body or {}).get("files")
    if not isinstance(raw_files, list) or not raw_files:
        return http.error(422, "no_files", "저장할 파일이 없습니다.")
    from . import generation

    files, dropped = generation.clean_files(raw_files)
    if not files:
        return http.error(422, "no_files", "저장할 수 있는 파일이 없습니다.")
    files = generation.ensure_required_files(files)
    title = generation.title_from_files(files, row.get("name") or "앱")
    ok, info = await generation.compile_files(project_id, files, title, row.get("public_key") or "")
    if not ok:
        return http.error(422, "compile", "빌드에 실패했습니다.", errors=info.get("errors") or [])
    with db.tx():
        db.update("projects", project_id, {"files_json": json.dumps(files, ensure_ascii=False), "title": title,
                                           "status": "ready", "updated_at": db.now_ms()})
        number = _next_version(db.connect(), project_id, files, title, "", "코드 저장·빌드", True)
        db.audit(user["id"], "project.build", "project", project_id, http.client_ip(request))
    return {"ok": True, "versionNo": number, "buildUrl": generation.preview_url(project_id, row["public_key"]),
            "ms": info.get("ms"), "title": title, "dropped": dropped}


@router.get("/{project_id}/versions")
def list_versions(project_id: str, request: Request):
    user = deps.require_user(request)
    if not owned_project(project_id, user):
        return http.error(404, "not_found", "프로젝트를 찾을 수 없습니다.")
    rows = db.q("SELECT * FROM project_versions WHERE project_id = ? ORDER BY version_no DESC", (project_id,))
    return {"items": [version_view(r) for r in rows]}


@router.get("/{project_id}/versions/{number}")
def get_version(project_id: str, number: int, request: Request):
    user = deps.require_user(request)
    if not owned_project(project_id, user):
        return http.error(404, "not_found", "프로젝트를 찾을 수 없습니다.")
    row = db.q1("SELECT * FROM project_versions WHERE project_id = ? AND version_no = ?", (project_id, number))
    if not row:
        return http.error(404, "not_found", "버전을 찾을 수 없습니다.")
    return {"version": version_view(row, with_files=True)}


@router.post("/{project_id}/versions/{number}/restore")
async def restore_version(project_id: str, number: int, request: Request):
    user = deps.require_user(request)
    if problem := _csrf(request, user):
        return problem
    row = owned_project(project_id, user)
    if not row:
        return http.error(404, "not_found", "프로젝트를 찾을 수 없습니다.")
    version = db.q1("SELECT * FROM project_versions WHERE project_id = ? AND version_no = ?", (project_id, number))
    if not version:
        return http.error(404, "not_found", "버전을 찾을 수 없습니다.")
    try:
        files = json.loads(version["files_json"])
    except (TypeError, json.JSONDecodeError):
        files = []
    if not isinstance(files, list) or not files:
        return http.error(422, "empty_version", "이 버전에는 파일이 없습니다.")
    from . import generation

    files, _dropped = generation.clean_files(files)
    files = generation.ensure_required_files(files)
    title = version.get("title") or row.get("title") or row["name"]
    ok, info = await generation.compile_files(project_id, files, title, row.get("public_key") or "")
    if not ok:
        return http.error(422, "compile", "이 버전은 지금 빌드되지 않습니다.", errors=info.get("errors") or [])
    with db.tx() as conn:
        db.update("projects", project_id, {"files_json": json.dumps(files, ensure_ascii=False), "title": title,
                                           "status": "ready", "updated_at": db.now_ms()})
        new_no = _next_version(conn, project_id, files, title, "", f"v{number} 복원", True)
        db.audit(user["id"], "project.restore", "project", project_id, http.client_ip(request),
                 {"from": number, "to": new_no})
    return {"ok": True, "versionNo": new_no, "files": files,
            "buildUrl": generation.preview_url(project_id, row["public_key"])}


# ── 퍼블리시 ───────────────────────────────────────────────────────────────

@router.post("/{project_id}/publish")
async def publish(project_id: str, request: Request):
    user = deps.require_user(request)
    if problem := _csrf(request, user):
        return problem
    row = owned_project(project_id, user)
    if not row:
        return http.error(404, "not_found", "프로젝트를 찾을 수 없습니다.")
    try:
        body = await request.json()
    except (ValueError, RecursionError):
        body = {}
    requested = str((body or {}).get("slug") or "").strip().lower()
    plan = settings.plan(deps.effective_plan(user))
    from . import generation

    if requested:
        if not SLUG_RE.match(requested):
            return http.error(422, "invalid_slug", "주소는 영문 소문자·숫자·하이픈 3~48자로 입력해 주세요.")
        if requested in RESERVED_SLUGS:
            return http.error(409, "reserved_slug", "사용할 수 없는 주소입니다.")
        if not plan["customSlug"]:
            return http.error(403, "plan_limit", "커스텀 주소는 Pro 이상에서 쓸 수 있습니다.",
                              hint="요금제를 올리면 원하는 주소를 쓸 수 있습니다.")
        others = db.q1("SELECT id FROM projects WHERE slug = ? AND id <> ?", (requested, project_id))
        if others:
            return http.error(409, "slug_taken", "이미 사용 중인 주소입니다. 다른 주소를 입력해 주세요.")
        slug = requested
    else:
        slug = row.get("slug") or unique_slug(slugify(row["name"]))

    if not generation.build_exists(project_id):
        files = _read_files(row)
        if not files:
            return http.error(400, "not_built", "아직 앱이 만들어지지 않았습니다.")
        files = generation.ensure_required_files(files)
        ok, info = await generation.compile_files(project_id, files, row.get("title") or row["name"],
                                                  row.get("public_key") or "")
        if not ok:
            return http.error(422, "compile", "빌드에 실패해 퍼블리시할 수 없습니다.", errors=info.get("errors") or [])
    size = generation.build_size(project_id)
    now = db.now_ms()
    with db.tx():
        db.update("projects", project_id, {"slug": slug, "published_at": now, "published_bytes": size,
                                           "status": "ready", "updated_at": now})
        db.audit(user["id"], "project.publish", "project", project_id, http.client_ip(request), {"slug": slug})
    return {"slug": slug, "url": f"/p/{slug}/", "absoluteUrl": f"{settings.base_url}/p/{slug}/",
            "bytes": size, "publishedAt": now, "badge": plan["badge"]}


@router.delete("/{project_id}/publish")
def unpublish(project_id: str, request: Request):
    user = deps.require_user(request)
    if problem := _csrf(request, user):
        return problem
    row = owned_project(project_id, user)
    if not row:
        return http.error(404, "not_found", "프로젝트를 찾을 수 없습니다.")
    with db.tx():
        # 게시를 중단하면 기존 공개 데이터 키도 폐기한다(캐시된 HTML로의 접근 차단).
        db.update("projects", project_id, {"slug": None, "published_at": None, "published_bytes": 0,
                                           "public_key": secrets.token_hex(16), "updated_at": db.now_ms()})
        db.audit(user["id"], "project.unpublish", "project", project_id, http.client_ip(request))
    return {"ok": True, "id": project_id}


# ── 내보내기 / 가져오기(ZIP) ─────────────────────────────────────────────

EXPORT_MAX_BYTES = 8 * 1024 * 1024        # 압축 해제 총량 상한
IMPORT_MAX_UPLOAD = 6 * 1024 * 1024       # 업로드 zip 크기 상한
IMPORT_MAX_FILES = 80
ALLOWED_EXT = {
    ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".css", ".scss", ".json", ".html", ".htm",
    ".txt", ".md", ".svg", ".sql", ".yml", ".yaml", ".env.example",
}


def _safe_rel_path(name: str) -> str | None:
    """zip 안의 경로를 안전한 상대경로로 정규화한다. 위험하면 None."""
    raw = (name or "").replace("\\", "/").strip()
    if not raw or raw.startswith("/") or ":" in raw.split("/")[0]:
        return None
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    joined = "/".join(parts)
    if any(ord(ch) < 32 for ch in joined) or len(joined) > 200:
        return None
    return joined


def _zip_name(row: dict[str, Any]) -> str:
    base = re.sub(r"[^\w가-힣._-]+", "-", (row.get("name") or "app")).strip("-") or "app"
    return f"{base[:40]}.zip"


def _zip_headers(row: dict[str, Any]) -> dict[str, str]:
    """한글 파일명은 latin-1 헤더에 못 들어가므로 RFC 5987(filename*)로 보낸다."""
    name = _zip_name(row)
    ascii_name = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-") or "app.zip"
    return {"Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"}


@router.get("/{project_id}/export")
def export_project(project_id: str, request: Request):
    """프로젝트의 소스 파일 전체를 ZIP 으로 내려준다."""
    import io
    import zipfile

    user = deps.require_user(request)
    row = owned_project(project_id, user)
    if not row:
        return http.error(404, "not_found", "프로젝트를 찾을 수 없습니다.")
    files = _read_files(row)
    if not files:
        return http.error(422, "no_files", "내보낼 소스 파일이 없습니다.")
    buffer = io.BytesIO()
    total = 0
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in files:
            path = _safe_rel_path(item.get("path") or "")
            content = item.get("content")
            if not path or not isinstance(content, str):
                continue
            data = content.encode("utf-8")
            total += len(data)
            if total > EXPORT_MAX_BYTES:
                return http.error(422, "too_large", "내보낼 파일이 너무 큽니다.")
            zf.writestr(path, data)
        zf.writestr("README.txt",
                    f"{row.get('title') or row['name']}\nMoon Builder Cloud 내보내기\n"
                    f"파일 {len(files)}개\n\n다시 올리려면 이 ZIP 파일을 그대로 가져오기 하세요.\n")
    body = buffer.getvalue()
    db.audit(user["id"], "project.export", "project", project_id, http.client_ip(request),
             {"files": len(files), "bytes": len(body)})
    from fastapi.responses import Response

    headers = {"Content-Length": str(len(body)), "Cache-Control": "no-store", **_zip_headers(row)}
    return Response(content=body, media_type="application/zip", headers=headers)


@router.post("/import", status_code=201)
async def import_project(request: Request):
    """ZIP 을 올려 새 프로젝트로 만든다 — 바로 미리보기·AI 수정으로 이어서 쓴다."""
    import io
    import zipfile

    user = deps.require_user(request)
    if problem := _csrf(request, user):
        return problem
    if limit := _app_limit_problem(user):
        return http.error(403, "plan_limit", limit, hint="요금제를 올리면 더 만들 수 있습니다.")
    form = await request.form()
    upload = form.get("file")
    if upload is None or not hasattr(upload, "read"):
        return http.error(422, "no_file", "ZIP 파일을 올려 주세요.")
    data = await upload.read()
    if not data:
        return http.error(422, "empty_file", "빈 파일입니다.")
    if len(data) > IMPORT_MAX_UPLOAD:
        return http.error(413, "too_large", "ZIP 파일은 6MB 까지 올릴 수 있습니다.")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return http.error(422, "bad_zip", "ZIP 파일을 읽지 못했습니다.")
    files: list[dict[str, Any]] = []
    total = 0
    for info in archive.infolist():
        if info.is_dir():
            continue
        path = _safe_rel_path(info.filename)
        if not path:
            continue
        ext = "." + path.rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""
        if ext not in ALLOWED_EXT and not path.lower().endswith(".env.example"):
            continue
        if info.file_size > 400_000:
            continue
        total += info.file_size
        if total > EXPORT_MAX_BYTES or len(files) >= IMPORT_MAX_FILES:
            return http.error(413, "too_large", "가져올 파일이 너무 많거나 큽니다.")
        try:
            text = archive.read(info).decode("utf-8")
        except (UnicodeDecodeError, RuntimeError):
            continue
        files.append({"path": path, "content": text})
    if not files:
        return http.error(422, "no_sources", "압축 파일에서 React/TSX/JS/CSS 같은 소스 파일을 찾지 못했습니다.")
    from . import generation

    files, _dropped = generation.clean_files(files)
    if not files:
        return http.error(422, "no_sources", "쓸 수 있는 소스 파일이 없습니다.")
    files = generation.ensure_required_files(files)
    name = str(form.get("name") or "").strip()[:60] or (upload.filename or "가져온 앱").rsplit("/", 1)[-1]
    if name.lower().endswith(".zip"):
        name = name[:-4]
    name = name[:60] or "가져온 앱"
    now, pid = db.now_ms(), db.new_id("prj")
    with db.tx():
        db.insert("projects", {
            "id": pid, "user_id": user["id"], "name": name, "title": name, "description": "",
            "template_id": None, "files_json": json.dumps(files, ensure_ascii=False), "status": "building",
            "current_version": 0, "slug": None, "public_key": secrets.token_hex(16),
            "created_at": now, "updated_at": now,
        })
        db.audit(user["id"], "project.import", "project", pid, http.client_ip(request), {"files": len(files)})
    row = db.q1("SELECT * FROM projects WHERE id = ?", (pid,))
    title = generation.title_from_files(files, name)
    ok, info = await generation.compile_files(pid, files, title, row["public_key"])
    with db.tx() as conn:
        db.update("projects", pid, {"title": title, "status": "ready", "updated_at": db.now_ms()})
        _next_version(conn, pid, files, title, "", "가져오기", ok)
    row = db.q1("SELECT * FROM projects WHERE id = ?", (pid,))
    return {"project": project_view(row), "files": len(files), "buildOk": ok,
            "errors": [] if ok else (info.get("errors") or [])[:3],
            "previewUrl": generation.preview_url(pid, row["public_key"])}
