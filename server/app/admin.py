"""Moon Builder Cloud — 어드민 콘솔 API. 모든 엔드포인트는 role=admin 만."""
from __future__ import annotations

import json
import time

from fastapi import APIRouter, Request

from . import VERSION as PKG_VERSION
from . import appdb, billing, db, deps, http
from .config import PLAN_ORDER, PLANS, settings
from .generation import build_exists

router = APIRouter(prefix="/api/admin", tags=["admin"])
STARTED = time.time()


def _guard(request: Request) -> tuple[dict | None, object | None]:
    try:
        user = deps.require_admin(request)
    except deps.AuthError as exc:
        return None, exc.response
    if request.method not in deps.SAFE_METHODS:
        if problem := deps.csrf_problem(request):
            return None, problem
    return user, None


def _day(ts: int) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts / 1000))


def overview() -> dict:
    now = db.now_ms()
    users = db.q1("SELECT COUNT(*) AS n FROM users") or {"n": 0}
    new7 = db.q1("SELECT COUNT(*) AS n FROM users WHERE created_at >= ?", (now - 7 * 86_400_000,)) or {"n": 0}
    paying = db.q1("SELECT COUNT(*) AS n FROM users WHERE plan IN ('pro','studio')") or {"n": 0}
    plans = db.q("SELECT plan, COUNT(*) AS n FROM users GROUP BY plan")
    mrr = sum(int(r["n"]) * PLANS[r["plan"]]["priceCents"] for r in plans if r["plan"] in PLANS)
    published = db.q1("SELECT COUNT(*) AS n FROM projects WHERE published_at IS NOT NULL AND deleted_at IS NULL") or {"n": 0}
    projects = db.q1("SELECT COUNT(*) AS n FROM projects WHERE deleted_at IS NULL") or {"n": 0}
    jobs = db.q1("SELECT COUNT(*) AS n, SUM(status = 'done') AS done, SUM(status = 'error') AS failed "
                 "FROM jobs") or {"n": 0}
    finished = int(jobs.get("done") or 0) + int(jobs.get("failed") or 0)
    credits_in = db.q1("SELECT COALESCE(SUM(delta),0) AS n FROM credit_ledger WHERE delta > 0") or {"n": 0}
    credits_out = db.q1("SELECT COALESCE(SUM(-delta),0) AS n FROM credit_ledger WHERE delta < 0") or {"n": 0}
    revenue = db.q1("SELECT COALESCE(SUM(amount_cents),0) AS n FROM invoices WHERE status = 'paid'") or {"n": 0}

    signups = [0] * 14
    for row in db.q("SELECT created_at FROM users WHERE created_at >= ?", (now - 14 * 86_400_000,)):
        index = (now - int(row["created_at"])) // 86_400_000
        if 0 <= index < 14:
            signups[13 - int(index)] += 1
    generations = [0] * 14
    for row in db.q("SELECT created_at FROM jobs WHERE created_at >= ?", (now - 14 * 86_400_000,)):
        index = (now - int(row["created_at"])) // 86_400_000
        if 0 <= index < 14:
            generations[13 - int(index)] += 1
    monthly = []
    for back in range(5, -1, -1):
        stamp = time.localtime(now / 1000)
        year, month = stamp.tm_year, stamp.tm_mon - back
        while month <= 0:
            month += 12
            year -= 1
        label = f"{year}-{month:02d}"
        total = db.q1("SELECT COALESCE(SUM(amount_cents),0) AS n FROM invoices WHERE status='paid' "
                      "AND strftime('%Y-%m', paid_at/1000, 'unixepoch') = ?", (label,)) or {"n": 0}
        monthly.append({"label": label, "cents": int(total["n"])})
    return {
        "kpis": {
            "users": int(users["n"]), "newUsers7d": int(new7["n"]), "payingUsers": int(paying["n"]),
            "mrrCents": int(mrr), "projects": int(projects["n"]), "published": int(published["n"]),
            "generations": int(jobs.get("n") or 0), "successRate": round(int(jobs.get("done") or 0) / finished * 100, 1) if finished else 100.0,
            "creditsIssued": int(credits_in["n"]), "creditsSpent": int(credits_out["n"]),
            "revenueCents": int(revenue["n"]),
        },
        "plans": {r["plan"]: int(r["n"]) for r in plans},
        "series": {"signups": signups, "generations": generations, "revenue": monthly},
        "health": health_payload(),
    }


def health_payload() -> dict:
    active = db.q1("SELECT COUNT(*) AS n FROM jobs WHERE status IN ('queued','running')") or {"n": 0}
    runtime = settings.runtime_dir / "node_modules" / "esbuild"
    return {
        "version": PKG_VERSION, "env": settings.env, "provider": settings.provider,
        "providerConfigured": bool(settings.gateway_key) if settings.provider == "gateway" else True,
        "model": settings.model, "db": {"path": str(settings.db_path), "sizeBytes": db.db_size()},
        "jobs": {"active": int(active["n"])},
        "build": {"node": settings.node_bin, "runtime": str(settings.runtime_dir), "runtimeReady": runtime.exists()},
        "appDb": appdb.stats(), "uptimeSec": int(time.time() - STARTED),
        "secretKeyEphemeral": settings.secret_key_ephemeral,
    }


@router.get("/overview")
def get_overview(request: Request):
    _user, problem = _guard(request)
    return problem or overview()


@router.get("/users")
def list_users(request: Request, q: str = "", plan: str = "", limit: int = 50):
    _user, problem = _guard(request)
    if problem:
        return problem
    limit = max(1, min(limit, 200))
    where, params = ["1 = 1"], []
    if q.strip():
        where.append("(u.email LIKE ? OR u.name LIKE ?)")
        like = f"%{q.strip()[:60]}%"
        params += [like, like]
    if plan in PLANS:
        where.append("u.plan = ?")
        params.append(plan)
    rows = db.q(
        f"SELECT u.*, (SELECT COUNT(*) FROM projects p WHERE p.user_id = u.id AND p.deleted_at IS NULL) AS projects, "
        f"(SELECT COALESCE(SUM(-l.delta),0) FROM credit_ledger l WHERE l.user_id = u.id AND l.delta < 0) AS spent, "
        f"(SELECT COUNT(*) FROM jobs j WHERE j.user_id = u.id) AS generations "
        f"FROM users u WHERE {' AND '.join(where)} ORDER BY u.created_at DESC LIMIT ?", (*params, limit))
    return {"items": [{"user": deps.user_public(r), "projects": int(r["projects"]), "spent": int(r["spent"]),
                       "generations": int(r["generations"])} for r in rows]}


@router.patch("/users/{user_id}")
async def patch_user(user_id: str, request: Request):
    admin, problem = _guard(request)
    if problem:
        return problem
    target = db.q1("SELECT * FROM users WHERE id = ?", (user_id,))
    if not target:
        return http.error(404, "not_found", "사용자를 찾을 수 없습니다.")
    try:
        body = await request.json()
    except (ValueError, RecursionError):
        body = {}
    if not isinstance(body, dict):
        body = {}
    changes: dict = {}
    if "plan" in body:
        if body["plan"] not in PLANS:
            return http.error(422, "invalid_plan", "요금제를 확인해 주세요.")
        changes["plan"] = body["plan"]
        changes["plan_renews_at"] = (db.now_ms() + 30 * 86_400_000) if body["plan"] in ("pro", "studio") else None
    if "status" in body:
        if body["status"] not in ("active", "suspended"):
            return http.error(422, "invalid_status", "상태를 확인해 주세요.")
        changes["status"] = body["status"]
    if "role" in body:
        if body["role"] not in ("user", "admin"):
            return http.error(422, "invalid_role", "권한을 확인해 주세요.")
        if user_id == admin["id"] and body["role"] != "admin":
            return http.error(409, "self_demote", "자기 관리자 권한은 내릴 수 없습니다.")
        changes["role"] = body["role"]
    delta = body.get("creditsDelta", 0)
    if not isinstance(delta, int) or abs(delta) > 10_000:
        return http.error(422, "invalid_credits", "크레딧 증감은 -10,000 ~ 10,000 사이 정수여야 합니다.")
    with db.tx():
        if changes:
            changes["updated_at"] = db.now_ms()
            db.update("users", user_id, changes)
        if delta > 0:
            billing.grant_credits(user_id, delta, "admin_adjust", "admin", admin["id"], "관리자 지급")
        elif delta < 0:
            billing.charge_credits(user_id, -delta, "admin_adjust", "admin", admin["id"], "관리자 차감")
        db.audit(admin["id"], "admin.user.update", "user", user_id, http.client_ip(request),
                 {"changes": changes, "creditsDelta": delta})
    fresh = db.q1("SELECT * FROM users WHERE id = ?", (user_id,))
    return {"user": deps.user_public(fresh)}


@router.get("/projects")
def list_projects(request: Request, q: str = "", limit: int = 50):
    _user, problem = _guard(request)
    if problem:
        return problem
    limit = max(1, min(limit, 200))
    like = f"%{q.strip()[:60]}%"
    rows = db.q(
        "SELECT p.*, u.email AS owner_email FROM projects p JOIN users u ON u.id = p.user_id "
        "WHERE p.deleted_at IS NULL AND (? = '' OR p.name LIKE ? OR u.email LIKE ?) "
        "ORDER BY p.updated_at DESC LIMIT ?", (q.strip(), like, like, limit))
    return {"items": [{
        "id": r["id"], "name": r["name"], "title": r["title"], "slug": r["slug"], "status": r["status"],
        "owner": r["owner_email"], "views": int(r["views"] or 0), "published": bool(r["published_at"]),
        "built": build_exists(r["id"]), "updatedAt": int(r["updated_at"] or 0),
    } for r in rows]}


@router.post("/projects/{project_id}/unpublish")
def admin_unpublish(project_id: str, request: Request):
    admin, problem = _guard(request)
    if problem:
        return problem
    row = db.q1("SELECT * FROM projects WHERE id = ?", (project_id,))
    if not row:
        return http.error(404, "not_found", "프로젝트를 찾을 수 없습니다.")
    with db.tx():
        db.update("projects", project_id, {"slug": None, "published_at": None, "updated_at": db.now_ms()})
        db.audit(admin["id"], "admin.unpublish", "project", project_id, http.client_ip(request))
    return {"ok": True}


@router.get("/jobs")
def list_jobs(request: Request, status: str = "", limit: int = 40):
    _user, problem = _guard(request)
    if problem:
        return problem
    limit = max(1, min(limit, 200))
    rows = db.q(
        "SELECT j.*, u.email AS owner_email FROM jobs j JOIN users u ON u.id = j.user_id "
        "WHERE (? = '' OR j.status = ?) ORDER BY j.created_at DESC LIMIT ?",
        (status, status, limit))
    out = []
    for r in rows:
        item = {"id": r["id"], "status": r["status"], "stage": r["stage"], "kind": r["kind"],
                "owner": r["owner_email"], "projectId": r["project_id"], "provider": r["provider"],
                "createdAt": int(r["created_at"]), "finishedAt": r["finished_at"],
                "ms": (int(r["finished_at"]) - int(r["started_at"])) if r.get("started_at") and r.get("finished_at") else None}
        if r.get("error_json"):
            try:
                item["error"] = json.loads(r["error_json"]).get("message")
            except (TypeError, json.JSONDecodeError):
                pass
        out.append(item)
    return {"items": out}


@router.get("/ledger")
def list_ledger(request: Request, limit: int = 60):
    _user, problem = _guard(request)
    if problem:
        return problem
    limit = max(1, min(limit, 300))
    rows = db.q(
        "SELECT l.*, u.email FROM credit_ledger l JOIN users u ON u.id = l.user_id "
        "ORDER BY l.created_at DESC, l.rowid DESC LIMIT ?", (limit,))
    return {"items": [{"id": r["id"], "email": r["email"], "kind": r["kind"], "delta": r["delta"],
                       "balanceAfter": r["balance_after"], "note": r["note"], "createdAt": r["created_at"]}
                      for r in rows]}


@router.get("/health")
def health(request: Request):
    _user, problem = _guard(request)
    return problem or health_payload()


def bootstrap_admin_emails() -> list[str]:
    """MB_ADMIN_EMAILS 에 적힌 '이미 가입한' 계정을 관리자로 승격한다(기동 시 1회).

    가입은 여전히 항상 일반 사용자로 만들어진다. 이 함수는 운영자가 서버 환경변수로
    지정한 계정만 대상으로 하므로, 이메일 소유권만으로 자동 승격되지 않는다.
    """
    promoted: list[str] = []
    for email in settings.admin_emails:
        user = db.q1("SELECT id, role FROM users WHERE email = ?", (email,))
        if not user or user.get("role") == "admin":
            continue
        db.update("users", user["id"], {"role": "admin", "updated_at": db.now_ms()})
        db.audit(None, "admin.bootstrap", "user", user["id"], None,
                 {"email": email, "source": "MB_ADMIN_EMAILS"})
        promoted.append(email)
    return promoted
