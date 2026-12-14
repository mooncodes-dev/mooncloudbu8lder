"""Moon Builder Cloud — 인증 의존성.

세션은 두 방식으로 받는다.
  · 쿠키 `mb_session` (브라우저 SPA) — 이 경우 비-GET 요청에 CSRF 헤더가 필요하다.
  · `Authorization: Bearer <token>` (API·테스트) — CSRF 면제.
"""
from __future__ import annotations

from typing import Any

from fastapi import Request

from . import db, security
from .config import settings
from .http import error

SESSION_COOKIE = "mb_session"
CSRF_COOKIE = "mb_csrf"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _session_row(token: str) -> dict[str, Any] | None:
    if not token or len(token) > 200:
        return None
    row = db.q1("SELECT * FROM sessions WHERE token_hash = ?", (security.token_hash(token),))
    if not row or row.get("revoked_at"):
        return None
    if int(row.get("expires_at") or 0) < db.now_ms():
        return None
    return row


def user_public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "email": row["email"],
        "name": row["name"],
        "role": row["role"],
        "plan": row["plan"],
        "credits": int(row.get("credits") or 0),
        "status": row["status"],
        "referralCode": row.get("referral_code") or "",
        "createdAt": int(row.get("created_at") or 0),
        "lastLoginAt": row.get("last_login_at"),
    }


def bearer_token(request: Request) -> str:
    raw = request.headers.get("authorization") or ""
    if raw.lower().startswith("bearer "):
        return raw[7:].strip()
    return ""


def resolve(request: Request) -> tuple[dict[str, Any] | None, dict[str, Any] | None, bool]:
    """(user, session, via_bearer)"""
    token = bearer_token(request)
    via_bearer = bool(token)
    if not token:
        token = request.cookies.get(SESSION_COOKIE) or ""
    sess = _session_row(token)
    if not sess:
        return None, None, via_bearer
    user = db.q1("SELECT * FROM users WHERE id = ?", (sess["user_id"],))
    if not user or user.get("status") != "active":
        return None, sess, via_bearer
    # 마지막 사용 시각은 1시간에 한 번만 갱신한다(쓰기 최소화).
    if int(sess.get("last_seen_at") or 0) < db.now_ms() - 3_600_000:
        db.update("sessions", sess["id"], {"last_seen_at": db.now_ms()})
    return user, sess, via_bearer


def optional_user(request: Request) -> dict[str, Any] | None:
    user, _sess, _bearer = resolve(request)
    return user


def csrf_problem(request: Request) -> Any:
    """쿠키 세션의 상태 변경 요청에 CSRF 이중 제출 검증. 문제 없으면 None."""
    if request.method in SAFE_METHODS:
        return None
    if bearer_token(request):
        return None
    cookie = request.cookies.get(CSRF_COOKIE) or ""
    header = request.headers.get("x-csrf-token") or ""
    if not cookie or not header or not security.same(cookie, header):
        return error(403, "csrf", "보안 토큰이 올바르지 않습니다. 페이지를 새로고침한 뒤 다시 시도해 주세요.")
    return None


class AuthError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.response = error(status, code, message)


def require_user(request: Request) -> dict[str, Any]:
    user, _sess, _bearer = resolve(request)
    if not user:
        raise AuthError(401, "unauthorized", "로그인이 필요합니다.")
    return user


def require_admin(request: Request) -> dict[str, Any]:
    user = require_user(request)
    if user.get("role") != "admin":
        raise AuthError(403, "forbidden", "관리자만 사용할 수 있습니다.")
    return user


def effective_plan(user: dict[str, Any]) -> str:
    """유료 요금제는 갱신일이 지나면 Free 한도로 돌아간다."""
    plan = user.get("plan") or "free"
    if plan in ("pro", "studio"):
        renews = int(user.get("plan_renews_at") or 0)
        if renews and renews < db.now_ms():
            return "free"
    return plan if plan in ("free", "pro", "studio") else "free"


def limits_for(user: dict[str, Any]) -> dict[str, Any]:
    plan = settings.plan(effective_plan(user))
    return {
        "plan": plan["id"],
        "apps": plan["apps"],
        "customSlug": plan["customSlug"],
        "badge": plan["badge"],
        "concurrency": plan["concurrency"],
        "monthlyCredits": plan["credits"],
    }


def usage_for(user: dict[str, Any]) -> dict[str, Any]:
    projects = db.q1(
        "SELECT COUNT(*) AS n FROM projects WHERE user_id = ? AND deleted_at IS NULL", (user["id"],)
    ) or {"n": 0}
    spent = db.q1(
        "SELECT COALESCE(SUM(CASE WHEN delta < 0 THEN -delta ELSE 0 END), 0) AS n FROM credit_ledger WHERE user_id = ?",
        (user["id"],),
    ) or {"n": 0}
    jobs = db.q1("SELECT COUNT(*) AS n FROM jobs WHERE user_id = ?", (user["id"],)) or {"n": 0}
    published = db.q1(
        "SELECT COUNT(*) AS n FROM projects WHERE user_id = ? AND deleted_at IS NULL AND published_at IS NOT NULL",
        (user["id"],),
    ) or {"n": 0}
    return {
        "projects": int(projects["n"]),
        "creditsSpent": int(spent["n"]),
        "generations": int(jobs["n"]),
        "published": int(published["n"]),
    }
