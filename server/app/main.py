"""Moon Builder Cloud — FastAPI 앱 조립.

단일 프로세스(uvicorn 1 worker) + SQLite(WAL) 구성. 생성 job은 asyncio 백그라운드 task로 돌고,
SSE로 진행률을 흘려보낸다. 정적 SPA는 `web/`, 퍼블리시 앱은 `data/builds/`에서 서빙한다.
"""
from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import VERSION as PKG_VERSION
from . import admin, appdb, auth, billing, db, deps, generation, http, mcp, muse_bridge, projects, referrals, seed, site
from .config import settings

logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO),
                    format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("moon-builder-cloud")
MAX_BODY = 2_500_000


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    muse_bridge.manager.reset()
    for email in admin.bootstrap_admin_emails():
        log.info("MB_ADMIN_EMAILS: %s 계정을 관리자로 승격했습니다.", email)
    if settings.secret_key_ephemeral:
        log.warning("MB_SECRET_KEY가 없어 임시 키를 사용합니다. 운영 배포에서는 반드시 설정하세요.")
    if settings.provider == "gateway" and not settings.gateway_key:
        log.warning("MB_PROVIDER=gateway 이지만 MB_GATEWAY_KEY가 없습니다. 생성이 500으로 실패합니다.")
    await seed.seed_demo()
    generation.cleanup_jobs()
    http.cleanup_rate_events()
    if settings.seed_demo:
        seed.maybe_schedule_seed_build()
    log.info("Moon Builder Cloud v%s ready (env=%s, provider=%s)", PKG_VERSION, settings.env, settings.provider)
    yield
    db.close_db()


def create_app() -> FastAPI:
    app = FastAPI(title="Moon Builder Cloud", version=PKG_VERSION, docs_url=None, redoc_url=None,
                  openapi_url=None, lifespan=lifespan)

    @app.middleware("http")
    async def security_and_limits(request: Request, call_next):
        started = time.time()
        # 로그인 CSRF(교차 사이트 로그인 주입) 차단: 브라우저 Origin이 우리 호스트와 다르면 거부.
        if request.method == "POST" and request.url.path in ("/api/auth/login", "/api/auth/signup"):
            origin = request.headers.get("origin")
            if origin:
                host = request.headers.get("host", "")
                origin_host = origin.split("://", 1)[-1].split("/", 1)[0]
                if origin_host and origin_host != host:
                    return JSONResponse(status_code=403, content={"error": {
                        "code": "origin", "message": "허용되지 않은 출처의 요청입니다."}})
        if request.method in ("POST", "PUT", "PATCH") and request.url.path.startswith("/api/"):
            try:
                length = int(request.headers.get("content-length") or 0)
            except ValueError:
                length = 0
            if length > MAX_BODY:
                return JSONResponse(status_code=413, content={"error": {
                    "code": "too_large", "message": "요청 본문이 너무 큽니다."}})
        try:
            response = await call_next(request)
        except Exception:  # noqa: BLE001
            log.exception("unhandled error on %s %s", request.method, request.url.path)
            return JSONResponse(status_code=500, content={"error": {
                "code": "server", "message": "서버에서 문제가 발생했습니다. 잠시 뒤 다시 시도해 주세요."}})
        path = request.url.path
        headers = {
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "strict-origin-when-cross-origin",
            "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
            "X-Request-Id": f"req_{int(started * 1000):x}",
        }
        embed = path.startswith(("/p/", "/preview/", "/og/"))
        app_doc = path.startswith(("/p/", "/preview/"))
        frame = "SAMEORIGIN" if embed else "DENY"
        if app_doc:
            # 불투명 출처에서 실행되는 생성 앱: 빌더 API·쿠키 접근은 막고,
            # 자기 번들·폰트·공개 앱 데이터 API만 http(s)로 허용한다.
            csp = (
                "default-src 'none'; "
                "script-src 'unsafe-inline' 'unsafe-eval' http: https:; "
                "style-src 'unsafe-inline' http: https:; "
                "img-src data: blob: http: https:; font-src data: http: https:; "
                "connect-src http: https:; media-src http: https:; "
                "frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; "
                "frame-ancestors 'self'; sandbox allow-scripts allow-forms allow-popups allow-modals"
            )
        elif embed:
            csp = (
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data: blob: https:; font-src 'self' data:; connect-src 'self'; "
                "frame-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
                "frame-ancestors 'self'"
            )
        else:
            csp = (
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data: blob: https:; font-src 'self' data:; connect-src 'self'; "
                "frame-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
                "frame-ancestors 'none'"
            )
        headers["Content-Security-Policy"] = csp
        headers["X-Frame-Options"] = frame
        if settings.env == "prod":
            headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        for key, value in headers.items():
            response.headers.setdefault(key, value)
        if path.startswith("/api/public/apps"):
            response.headers.setdefault("Access-Control-Allow-Origin", "*")
            response.headers.setdefault("Access-Control-Allow-Methods", "GET, POST, PATCH, PUT, DELETE, OPTIONS")
            response.headers.setdefault("Access-Control-Allow-Headers", "Content-Type, Accept")
        if path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(deps.AuthError)
    async def auth_error(_request: Request, exc: deps.AuthError):
        return exc.response

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, exc: RequestValidationError):
        first = exc.errors()[0] if exc.errors() else {}
        field = ".".join(str(p) for p in first.get("loc", [])[1:]) or "요청"
        return http.error(422, "invalid_request", f"{field} 값을 확인해 주세요.")

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_request: Request, exc: StarletteHTTPException):
        detail = exc.detail
        if isinstance(detail, dict) and "error" in detail:
            return JSONResponse(status_code=exc.status_code, content=detail)
        message = detail if isinstance(detail, str) else "요청을 처리하지 못했습니다."
        return http.error(exc.status_code, "http_error", message)

    app.include_router(auth.router)
    app.include_router(billing.router)
    app.include_router(projects.router)
    app.include_router(appdb.owner_router)
    app.include_router(appdb.public_router)
    app.include_router(generation.jobs_router)
    app.include_router(admin.router)
    app.include_router(referrals.router)
    app.include_router(referrals.admin_router)
    app.include_router(referrals.public_router)
    app.include_router(mcp.router)
    app.include_router(muse_bridge.router)
    app.include_router(site.router)
    return app


app = create_app()
