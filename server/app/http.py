"""HTTP 공통 — 오류 응답, 클라이언트 IP, 레이트리밋."""
from __future__ import annotations

import time
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

from . import db
from .config import settings


def error(status: int, code: str, message: str, hint: str | None = None, **extra: Any) -> JSONResponse:
    body: dict[str, Any] = {"code": code, "message": message}
    if hint:
        body["hint"] = hint
    body.update(extra)
    return JSONResponse(status_code=status, content={"error": body})


def client_ip(request: Request) -> str:
    peer = request.client.host if request.client else "unknown"
    # 프록시가 붙인 헤더는 신뢰한 피어에서 온 경우에만 사용한다(임의 우회 방지).
    # "*" 는 "앱 앞의 모든 피어를 신뢰"라는 뜻이다(Render처럼 리버스 프록시 뒤에서만 뜨는 배포용).
    if "*" in settings.trusted_proxies or peer in settings.trusted_proxies:
        fwd = request.headers.get("x-forwarded-for") or ""
        if fwd:
            # 클라이언트가 직접 보낸 값은 앞쪽에 붙는다. 가장 가까운 프록시가 마지막에 붙인
            # 홉을 실제 클라이언트로 본다(위조 헤더로 레이트리밋을 우회하지 못하게).
            hops = [hop.strip() for hop in fwd.split(",") if hop.strip()]
            if hops:
                return hops[-1][:64]
        real = request.headers.get("x-real-ip")
        if real:
            return real.strip()[:64]
    return peer


def user_agent(request: Request) -> str:
    return (request.headers.get("user-agent") or "")[:300]


def retry_after(key: str, limit: int, window_seconds: int, amount: int = 1) -> int:
    """허용되면 0, 초과면 남은 초를 돌려준다. DB 기반이라 워커가 여러 개여도 동작한다."""
    now = int(time.time() * 1000)
    cutoff = now - window_seconds * 1000
    with db.tx() as conn:
        conn.execute("DELETE FROM rate_events WHERE key = ? AND at < ?", (key, cutoff))
        row = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) AS n FROM rate_events WHERE key = ? AND at >= ?", (key, cutoff)
        ).fetchone()
        used = int(row["n"] if row else 0)
        if used + amount > limit:
            oldest = conn.execute(
                "SELECT MIN(at) AS at FROM rate_events WHERE key = ? AND at >= ?", (key, cutoff)
            ).fetchone()
            start = int(oldest["at"] or now)
            return max(1, int((start + window_seconds * 1000 - now) / 1000))
        conn.execute("INSERT INTO rate_events (key, at, amount) VALUES (?, ?, ?)", (key, now, amount))
    return 0


def rate_limited_by_request(request: Request, scope: str, limit: int, window_seconds: int,
                            identity: str | None = None) -> JSONResponse | None:
    key = f"{scope}:{identity or client_ip(request)}"
    wait = retry_after(key, limit, window_seconds)
    if wait:
        return error(429, "rate_limited", f"요청이 너무 많습니다. {wait}초 뒤 다시 시도해 주세요.",
                     retryAfter=wait)
    return None


def cleanup_rate_events(max_age_seconds: int = 86400) -> None:
    cutoff = int(time.time() * 1000) - max_age_seconds * 1000
    db.x("DELETE FROM rate_events WHERE at < ?", (cutoff,))
