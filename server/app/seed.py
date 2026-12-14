"""Moon Builder Cloud — 데모 시드.

`MB_SEED_DEMO=1`(기본)이고 DB가 비어 있으면 데모 계정·프로젝트·결제·원장·잡을 만들고
퍼블리시 앱 하나를 실제로 빌드한다. 운영 배포에서는 `MB_SEED_DEMO=0`으로 끈다.
"""
from __future__ import annotations

import asyncio
import json
import secrets
import shutil

from . import db, generation, security
from .config import _bool, settings
from ..replay import sample_app

DEMO = {
    "admin": ("admin@moonbuilder.cloud", "MoonAdmin!2026", "운영자", "admin", "studio", 386),
    "demo": ("demo@moonbuilder.cloud", "MoonBuilder!2026", "문하늘", "user", "pro", 72),
    "minsu": ("minsu@example.com", "Minsu!2026", "김민수", "user", "free", 3),
}

PROJECTS = [
    {"key": "demo", "name": "집중 기록", "template": "study-planner", "prompt":
        "세법·회계 수험생을 위한 학습 기록 앱. 과목별 공부 시간과 집중도를 남기고 주간 목표 대비 달성률을 보여줘.",
     "slug": "focus-log", "published": True, "views": 128, "build": True},
    {"key": "demo", "name": "이번 달 가계부", "template": "budget-tracker", "prompt":
        "월급과 생활비 흐름을 한눈에 보는 가계부. 분류별 지출과 최근 3개월 비교를 보여줘.",
     "slug": None, "published": False, "views": 0, "build": False},
    {"key": "admin", "name": "주문 관리 보드", "template": "shop-orders", "prompt":
        "소규모 쇼핑몰의 주문을 상태별로 관리하는 보드. 입금 확인과 발송 처리를 한 화면에서.",
     "slug": "order-board", "published": True, "views": 54, "build": True},
    {"key": "minsu", "name": "독서 기록장", "template": "reading-log", "prompt":
        "읽은 책과 별점, 인용문을 남기는 독서 기록장. 올해 목표 대비 권수를 보여줘.",
     "slug": "reading-notes", "published": True, "views": 37, "build": True},
]


def _bool_env(name: str) -> bool:
    return _bool(name, False)


def _insert_user(key: str) -> dict:
    email, password, name, role, plan, credits = DEMO[key]
    now = db.now_ms()
    uid = db.new_id("usr")
    db.insert("users", {
        "id": uid, "email": email, "name": name,
        "password_hash": security.hash_password(password),
        "role": role, "plan": plan, "credits": credits, "status": "active",
        "referral_code": db.new_referral_code(),
        "created_at": now - (14 - list(DEMO).index(key)) * 86_400_000, "updated_at": now,
        "last_login_at": now - 3600_000,
    })
    db.insert("credit_ledger", {
        "id": db.new_id("led"), "user_id": uid, "delta": 5, "kind": "signup", "balance_after": 5,
        "ref_type": "user", "ref_id": uid, "note": "가입 기념 크레딧", "created_at": now - 10 * 86_400_000,
    })
    if plan in ("pro", "studio"):
        from .config import PLANS
        monthly = PLANS[plan]["credits"]
        db.insert("credit_ledger", {
            "id": db.new_id("led"), "user_id": uid, "delta": monthly, "kind": "purchase",
            "balance_after": 5 + monthly, "ref_type": "invoice", "ref_id": None,
            "note": f"{PLANS[plan]['name']} 요금제 크레딧", "created_at": now - 6 * 86_400_000,
        })
        db.insert("credit_ledger", {
            "id": db.new_id("led"), "user_id": uid, "delta": -(5 + monthly - credits), "kind": "generation",
            "balance_after": credits, "ref_type": "project", "ref_id": None,
            "note": "앱 생성·수정", "created_at": now - 2 * 86_400_000,
        })
    return db.q1("SELECT * FROM users WHERE id = ?", (uid,))


def _invoice(user: dict, plan: str, amount: int, days_ago: int, number: str) -> None:
    from .config import PLANS
    created = db.now_ms() - days_ago * 86_400_000
    iid = db.new_id("inv")
    db.insert("invoices", {
        "id": iid, "number": number, "user_id": user["id"], "provider": "sandbox", "provider_ref": "demo",
        "plan": plan, "amount_cents": amount, "currency": "USD", "status": "paid",
        "period_start": created, "period_end": created + 30 * 86_400_000,
        "receipt_url": f"/api/billing/receipts/{iid}", "created_at": created, "paid_at": created,
    })


def _jobs(user: dict, project_id: str, rows: list[tuple]) -> None:
    now = db.now_ms()
    for index, (kind, status, stage, days_ago, seconds) in enumerate(rows):
        created = now - days_ago * 86_400_000 - index * 900_000
        db.insert("jobs", {
            "id": db.new_id("job"), "project_id": project_id, "user_id": user["id"], "kind": kind,
            "status": status, "stage": stage, "detail": generation.STAGE_TEXT.get(stage),
            "credits_charged": 1, "provider": "gateway", "created_at": created,
            "started_at": created + 1200, "finished_at": created + seconds * 1000,
            "result_json": json.dumps({"title": "생성 완료", "files": 7, "ms": seconds * 1000}) if status == "done" else None,
            "error_json": json.dumps({"code": "compile", "message": "빌드 오류로 자동 수정했습니다."}) if status == "error" else None,
        })


async def seed_demo() -> None:
    if not settings.seed_demo:
        return
    if settings.env == "prod" and not _bool_env("MB_ALLOW_DEMO_SEED"):
        print("[seed] 운영 환경에서는 데모 시드를 실행하지 않습니다(고정 비밀번호 계정).", flush=True)
        return
    if db.q1("SELECT 1 FROM users LIMIT 1"):
        return
    users = {key: _insert_user(key) for key in DEMO}
    now = db.now_ms()
    projects: dict[str, dict] = {}
    sources = sample_app.build_files("세법·회계 수험 학습 기록", "create")
    for item in PROJECTS:
        owner = users[item["key"]]
        pid = db.new_id("prj")
        public_key = secrets.token_hex(16)
        files = sources if item["build"] else []
        db.insert("projects", {
            "id": pid, "user_id": owner["id"], "name": item["name"], "title": item["name"],
            "description": "Moon Builder Cloud 데모 앱", "template_id": item["template"],
            "files_json": json.dumps(files, ensure_ascii=False), "status": "ready" if item["build"] else "draft",
            "current_version": 1 if item["build"] else 0, "slug": item["slug"],
            "public_key": public_key, "published_at": now - 2 * 86_400_000 if item["published"] else None,
            "published_bytes": 176_000 if item["published"] else 0, "views": item["views"],
            "created_at": now - 9 * 86_400_000, "updated_at": now - 2 * 86_400_000,
        })
        if item["build"]:
            db.insert("project_versions", {
                "id": db.new_id("ver"), "project_id": pid, "version_no": 1,
                "files_json": json.dumps(files, ensure_ascii=False), "title": item["name"],
                "prompt": item["prompt"], "note": "AI 생성", "build_ok": 1,
                "size_bytes": sum(len(f["content"].encode()) for f in files), "created_at": now - 2 * 86_400_000,
            })
        projects[item["name"]] = db.q1("SELECT * FROM projects WHERE id = ?", (pid,))

    demo_project = projects["집중 기록"]
    _jobs(users["demo"], demo_project["id"], [
        ("create", "done", "done", 9, 322), ("edit", "done", "done", 6, 188),
        ("edit", "error", "error", 3, 240), ("edit", "done", "done", 2, 201)])
    _jobs(users["admin"], projects["주문 관리 보드"]["id"], [("create", "done", "done", 8, 410)])
    _jobs(users["minsu"], projects["독서 기록장"]["id"], [("create", "done", "done", 4, 356)])

    _invoice(users["demo"], "pro", 1900, 6, "MB-2026-000001")
    _invoice(users["admin"], "studio", 4900, 12, "MB-2026-000002")
    db.insert("checkout_sessions", {
        "id": db.new_id("chk"), "user_id": users["demo"]["id"], "plan": "pro", "provider": "sandbox",
        "amount_cents": 1900, "currency": "USD", "status": "paid", "created_at": now - 6 * 86_400_000,
        "expires_at": now - 6 * 86_400_000 + 1_800_000, "completed_at": now - 6 * 86_400_000,
    })
    db.audit(users["admin"]["id"], "seed.demo", "system", None, None, {"projects": len(PROJECTS)})
    await _build_seeded(projects)


async def _build_seeded(projects: dict[str, dict]) -> None:
    """데모 퍼블리시 앱을 실제로 빌드한다(첫 실행에만)."""
    try:
        source = next((p for p in projects.values() if p.get("published_at")), None)
        if not source:
            return
        files = generation.ensure_required_files(json.loads(source["files_json"]))
        ok, info = await generation.compile_files(source["id"], files, source["title"], source["public_key"])
        if not ok:
            print(f"[seed] 데모 앱 빌드 실패: {info.get('errors')}", flush=True)
            return
        size = generation.build_size(source["id"])
        db.update("projects", source["id"], {"published_bytes": size})
        built = generation.build_path(source["id"])
        for project in projects.values():
            if project["id"] == source["id"] or not project.get("published_at"):
                continue
            target = generation.build_path(project["id"])
            shutil.rmtree(target, ignore_errors=True)
            shutil.copytree(built, target)
            index = target / "index.html"
            html = index.read_text(encoding="utf-8")
            html = html.replace(source["public_key"], project["public_key"])
            html = html.replace(f"<title>{source['title']}</title>", f"<title>{project['title']}</title>")
            index.write_text(html, encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        print(f"[seed] 데모 빌드 건너뜀: {exc}", flush=True)


def maybe_schedule_seed_build() -> None:
    if settings.seed_demo:
        asyncio.create_task(_seed_build_only())


async def _seed_build_only() -> None:
    rows = db.q("SELECT * FROM projects WHERE published_at IS NOT NULL AND deleted_at IS NULL")
    missing = [r for r in rows if not generation.build_exists(r["id"])]
    if missing:
        projects = {r["title"] or r["name"]: r for r in rows}
        await _build_seeded(projects)
