"""회원 가입, 로그인 세션과 계정 관리."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from . import db, deps, http, security
from .config import clamp_rate, settings

router = APIRouter(prefix="/api/auth")


async def read_fields(request: Request) -> dict:
    """비밀번호나 카드 정보가 검증 오류 응답에 포함되지 않도록 직접 읽는다."""
    try:
        data = await request.json()
        if isinstance(data, dict):
            for value in data.values():
                if isinstance(value, str):
                    value.encode("utf-8")
            return data
    except (ValueError, RecursionError):
        pass
    return {}


def _text(data: dict, key: str) -> str:
    value = data.get(key)
    return value if isinstance(value, str) else ""


def _limited(wait: int):
    response = http.error(429, "rate_limited", f"요청이 너무 많습니다. {wait}초 뒤 다시 시도해 주세요.",
                          retryAfter=wait)
    response.headers["Retry-After"] = str(wait)
    return response


def _cookie(response, name, value):
    response.set_cookie(name, value, max_age=settings.session_days * 86400, path="/",
                        secure=settings.cookie_secure, httponly=name == deps.SESSION_COOKIE, samesite="lax")


def _sign_in(request, user, *, signup=False, extra=None):
    """호출자의 트랜잭션 안에서 세션과 감사 기록을 함께 만든다."""
    now, ip = db.now_ms(), http.client_ip(request)
    token, digest = security.new_token()
    csrf = security.new_csrf()
    db.insert("sessions", {
        "id": db.new_id("ses"), "user_id": user["id"], "token_hash": digest, "created_at": now,
        "expires_at": now + settings.session_days * 86_400_000, "last_seen_at": now,
        "ip": ip, "user_agent": http.user_agent(request),
    })
    db.audit(user["id"], "auth.signup" if signup else "auth.login", "user", user["id"], ip)
    response = JSONResponse({"user": deps.user_public(user), "token": token, "csrf": csrf,
                             **(extra or {})},
                            status_code=201 if signup else 200, headers={"Cache-Control": "no-store"})
    _cookie(response, deps.SESSION_COOKIE, token)
    _cookie(response, deps.CSRF_COOKIE, csrf)
    return response


@router.post("/signup", status_code=201)
async def signup(request: Request):
    if not settings.signup_enabled:
        return http.error(403, "signup_disabled", "현재 회원 가입을 받지 않습니다.")
    if wait := http.retry_after(f"signup:{http.client_ip(request)}", 5, 3600):
        return _limited(wait)
    data = await read_fields(request)
    email = security.normalize_email(_text(data, "email"))
    password = _text(data, "password")
    if problem := security.email_problem(email):
        return http.error(422, "invalid_email", problem)
    if problem := security.password_problem(password):
        return http.error(422, "invalid_password", problem)
    name = _text(data, "name").strip() if "name" in data else email.split("@")[0][:40]
    if not 1 <= len(name) <= 40:
        return http.error(422, "invalid_name", "이름은 1자 이상 40자 이하로 입력해 주세요.")
    digest = await asyncio.to_thread(security.hash_password, password)
    now, uid = db.now_ms(), db.new_id("usr")
    ref_code = _text(data, "ref") or _text(data, "referralCode")
    user = {"id": uid, "email": email, "name": name, "password_hash": digest,
            "role": "user", "status": "active", "referral_code": "", "referred_by": None,
            "partner_rate": clamp_rate(settings.partner_rate),
            "plan": "free", "credits": settings.signup_credits, "created_at": now,
            "updated_at": now, "last_login_at": now}
    applied = None
    with db.tx():
        if db.q1("SELECT 1 FROM users WHERE email = ?", (email,)):
            return http.error(409, "email_taken", "이미 가입한 이메일입니다.")
        # 추천 코드는 가입 시점에 한 번만 확정된다(자기 추천·재사용·중복 적립 차단).
        from . import referrals  # 순환 import 방지

        inviter = referrals.resolve_code(ref_code, exclude_user_id=uid)
        user["referral_code"] = db.new_referral_code()
        if inviter:
            user["referred_by"] = inviter["id"]
        db.insert("users", user)
        db.insert("credit_ledger", {
            "id": db.new_id("led"), "user_id": uid, "kind": "signup", "delta": user["credits"],
            "balance_after": user["credits"], "ref_type": "user", "ref_id": uid,
            "note": "가입 기념 크레딧", "created_at": now,
        })
        if inviter:
            applied = referrals.register_referral(inviter, user, ref_code)
            if applied:
                fresh = db.q1("SELECT credits FROM users WHERE id = ?", (uid,)) or user
                user["credits"] = int(fresh["credits"])
        return _sign_in(request, user, signup=True,
                        extra={"referral": applied} if applied else None)


@router.post("/login")
async def login(request: Request):
    ip = http.client_ip(request)
    if wait := http.retry_after(f"login:ip:{ip}", 40, 3600):
        return _limited(wait)
    data = await read_fields(request)
    email = security.normalize_email(_text(data, "email"))
    if wait := http.retry_after(f"login:pair:{ip}:{security.token_hash(email)}", 10, 900):
        return _limited(wait)
    password = _text(data, "password")[:201]
    user = db.q1("SELECT * FROM users WHERE email = ?", (email,))
    failure = http.error(401, "invalid_credentials", "이메일 또는 비밀번호가 올바르지 않습니다.")
    if not user:
        await asyncio.to_thread(security.hash_password, password)  # 없는 계정에도 같은 해시 비용을 들인다.
        return failure
    if not await asyncio.to_thread(security.verify_password, password, user["password_hash"]):
        return failure
    with db.tx():
        # 검증 중 비밀번호가 바뀌었거나 계정이 정지되면 세션을 발급하지 않는다.
        current = db.q1("SELECT * FROM users WHERE id = ? AND status = 'active'", (user["id"],))
        if not current or current["password_hash"] != user["password_hash"]:
            return failure
        changes = {"last_login_at": db.now_ms()}
        db.update("users", user["id"], changes)
        return _sign_in(request, current | changes)


@router.post("/logout")
def logout(request: Request):
    if problem := deps.csrf_problem(request):
        return problem
    user, session, _ = deps.resolve(request)
    if user:
        with db.tx():
            db.update("sessions", session["id"], {"revoked_at": db.now_ms()})
            db.audit(user["id"], "auth.logout", "session", session["id"], http.client_ip(request))
    response = JSONResponse({"ok": True})
    for name in (deps.SESSION_COOKIE, deps.CSRF_COOKIE):
        response.delete_cookie(name, path="/", secure=settings.cookie_secure, httponly=name == deps.SESSION_COOKIE)
    return response


@router.get("/session")
def session(request: Request):
    """현재 세션 상태 — 비로그인이어도 200 으로 답한다(첫 화면 부트스트랩용)."""
    user = deps.optional_user(request)
    if not user:
        return JSONResponse({"user": None}, headers={"Cache-Control": "no-store"})
    csrf = request.cookies.get(deps.CSRF_COOKIE) or security.new_csrf()
    response = JSONResponse({"user": deps.user_public(user), "limits": deps.limits_for(user),
                             "usage": deps.usage_for(user), "csrf": csrf,
                             "personalModels": settings.personal_models_for(user)},
                            headers={"Cache-Control": "no-store"})
    if not request.cookies.get(deps.CSRF_COOKIE):
        _cookie(response, deps.CSRF_COOKIE, csrf)
    return response


@router.get("/me")
def me(request: Request):
    user = deps.require_user(request)
    csrf = request.cookies.get(deps.CSRF_COOKIE) or security.new_csrf()
    response = JSONResponse({"user": deps.user_public(user), "limits": deps.limits_for(user),
                             "usage": deps.usage_for(user), "csrf": csrf,
                             "personalModels": settings.personal_models_for(user)},
                            headers={"Cache-Control": "no-store"})
    if not request.cookies.get(deps.CSRF_COOKIE):
        _cookie(response, deps.CSRF_COOKIE, csrf)
    return response


@router.post("/password")
async def change_password(request: Request):
    if problem := deps.csrf_problem(request):
        return problem
    data = await read_fields(request)
    user, session, _ = deps.resolve(request)
    if not user:
        return http.error(401, "unauthorized", "로그인이 필요합니다.")
    current, new = _text(data, "currentPassword"), _text(data, "newPassword")
    if not await asyncio.to_thread(security.verify_password, current[:201], user["password_hash"]):
        return http.error(400, "wrong_password", "현재 비밀번호가 올바르지 않습니다.")
    if problem := security.password_problem(new):
        return http.error(422, "invalid_password", problem)
    digest = await asyncio.to_thread(security.hash_password, new)
    with db.tx():
        now, uid = db.now_ms(), user["id"]
        if not db.x("UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ? AND password_hash = ?",
                    (digest, now, uid, user["password_hash"])):
            return http.error(409, "password_changed", "비밀번호가 변경되었습니다. 다시 로그인해 주세요.")
        db.x("UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND id <> ? AND revoked_at IS NULL",
             (now, uid, session["id"]))
        db.audit(uid, "auth.password", "user", uid, http.client_ip(request))
    return {"ok": True}


@router.patch("/profile")
async def profile(request: Request):
    if problem := deps.csrf_problem(request):
        return problem
    name = _text(await read_fields(request), "name").strip()
    user = deps.require_user(request)
    if not 1 <= len(name) <= 40:
        return http.error(422, "invalid_name", "이름은 1자 이상 40자 이하로 입력해 주세요.")
    with db.tx():
        db.update("users", user["id"], {"name": name, "updated_at": db.now_ms()})
        db.audit(user["id"], "auth.profile", "user", user["id"], http.client_ip(request))
    return {"user": deps.user_public(user | {"name": name})}
