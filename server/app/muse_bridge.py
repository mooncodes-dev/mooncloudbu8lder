"""Moon Builder Cloud — 내장 muse-spark 워커 브리지 (GET 롱폴).

오라클 중계서버를 거치지 않고 Render 의 Moon Builder Cloud 서버 자체가
Muse 샌드박스(이그레스가 GET 위주로만 열린 환경)의 워커와 직접 통신한다.

  워커 → 서버 : GET  /api/muse-bridge/poll?token=…&name=…&wait=25
                (대기 중인 LLM 요청을 롱폴로 가져간다. 요청 배열 `requests[]`)
  워커 → 서버 : GET  /api/muse-bridge/result?token=…&name=…&id=…&seq=0&last=1
                      &status=200&ct=application/json&d=<urlsafe-base64 청크>
                (응답 본문(base64)을 3,500자 안팎 청크로 나눠 보낸다)
  상태 조회   : GET  /api/muse-bridge/status?token=…   (워커 목록·온라인 수)

- 워커 인증 토큰은 환경변수 `MB_MUSE_BRIDGE_TOKEN` 으로만 들어온다.
  (public 저장소이므로 코드·커밋에 토큰을 넣지 않는다.)
- 워커가 온라인으로 한 명도 없으면 `manager.chat()` 은 기다리지 않고
  즉시 MuseBridgeError("muse_no_workers") 를 낸다 → 상위 call_model 이
  지체 없이 다음 모델 후보로 넘어간다(일반 파이프라인 속도에 영향 없음).
- 요청은 온라인 워커들에 라운드 로빈으로 배분한다.
"""
from __future__ import annotations

import asyncio
import base64
import hmac
import json
import re
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .config import MUSE_MODEL, settings

DEFAULT_WAIT = 25.0
MAX_WAIT = 50.0
DEFAULT_ONLINE_WINDOW = 75.0
DEFAULT_TIMEOUT = 300.0
MAX_PENDING_PER_WORKER = 32
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")

router = APIRouter(prefix="/api/muse-bridge", tags=["muse-bridge"])


class MuseBridgeError(Exception):
    """브리지 호출 실패 — code: muse_no_workers | muse_timeout | muse_disabled."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _b64decode_any(value: str | bytes) -> bytes:
    """결과 본문 base64 디코드 — urlsafe(- _)·표준(+ /) 둘 다 받는다."""
    raw = value or ""
    if isinstance(raw, bytes):
        raw = raw.decode("ascii", "ignore")
    padded = raw + "=" * (-len(raw) % 4)
    try:
        return base64.urlsafe_b64decode(padded)
    except Exception:  # noqa: BLE001
        try:
            return base64.b64decode(padded)
        except Exception:  # noqa: BLE001
            return raw.encode("utf-8", "replace")


def _normalize_completion(data: dict, request_id: str, worker: str) -> dict:
    """워커 응답(JSON)을 공통 모양 {text, usage, worker} 으로 바꾼다.

    지원 모양: {"text": "…"} · {"output_text": "…"} · OpenAI Chat Completions
    (`choices[0].message.content`) · Responses(`output[].content[].text`).
    """
    text = ""
    for key in ("text", "content", "output_text"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            text = value
            break
    if not text and isinstance(data.get("choices"), list) and data["choices"]:
        first = data["choices"][0] if isinstance(data["choices"][0], dict) else {}
        message = first.get("message") if isinstance(first.get("message"), dict) else {}
        if isinstance(message.get("content"), str):
            text = message["content"]
        elif isinstance(first.get("text"), str):
            text = first["text"]
    if not text and isinstance(data.get("output"), list):
        chunks: list[str] = []
        for item in data["output"]:
            if not isinstance(item, dict):
                continue
            if isinstance(item.get("content"), str):
                chunks.append(item["content"])
            for part in item.get("content") or []:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    chunks.append(part["text"])
        text = "\n".join(chunks).strip()
    usage_in = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    usage: dict[str, int] = {}
    for key in ("input_tokens", "output_tokens", "total_tokens", "prompt_tokens", "completion_tokens"):
        value = usage_in.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            usage[key] = int(value)
    if "total_tokens" not in usage:
        total = (usage.get("input_tokens", 0) + usage.get("output_tokens", 0)
                 or usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0))
        if total:
            usage["total_tokens"] = total
    return {"id": request_id, "text": text, "usage": usage, "worker": worker or ""}


@dataclass
class WorkerState:
    name: str
    connected_at: float | None = None
    last_poll: float | None = None
    calls: int = 0
    errors: int = 0
    info: dict[str, Any] = field(default_factory=dict)
    pending: deque = field(default_factory=deque)
    event: asyncio.Event | None = None

    def online(self, window: float) -> bool:
        return bool(self.last_poll and (time.time() - self.last_poll) < window)

    def models(self) -> tuple[str, ...]:
        """이 워커가 서빙하는 모델 목록 — info['models'] 가 없으면 기존처럼 muse-spark 만."""
        raw = self.info.get("models") if isinstance(self.info, dict) else None
        if isinstance(raw, str):
            names = tuple(item.strip() for item in raw.split(",") if item.strip())
        elif isinstance(raw, (list, tuple)):
            names = tuple(str(item).strip() for item in raw if str(item).strip())
        else:
            names = ()
        return names or (MUSE_MODEL,)

    def serves(self, model: str) -> bool:
        return (model or MUSE_MODEL) in self.models()


class MuseBridge:
    """워커 목록·라운드 로빈 큐·롱폴·결과 청크 조립을 담당하는 인메모리 브리지."""

    def __init__(self) -> None:
        self.workers: dict[str, WorkerState] = {}
        self.waiters: dict[str, asyncio.Future] = {}
        self.chunks: dict[str, dict[str, Any]] = {}
        self.rr_index = 0
        self.calls = 0
        self.completed = 0
        self.failed = 0

    # ── 상태 ─────────────────────────────────────────────────────────────
    def reset(self) -> None:
        """서버 기동·테스트 초기화 — 남아 있던 워커·대기열을 비운다."""
        for worker in self.workers.values():
            worker.pending.clear()
            worker.event = None
        self.workers.clear()
        for future in list(self.waiters.values()):
            if not future.done():
                future.cancel()
        self.waiters.clear()
        self.chunks.clear()
        self.rr_index = 0
        self.calls = 0
        self.completed = 0
        self.failed = 0

    def online_window(self) -> float:
        value = getattr(settings, "muse_bridge_online_window", 0) or DEFAULT_ONLINE_WINDOW
        try:
            return max(1.0, float(value))
        except (TypeError, ValueError):
            return DEFAULT_ONLINE_WINDOW

    def online_workers(self, model: str | None = None) -> list[WorkerState]:
        window = self.online_window()
        out = [w for w in self.workers.values() if w.online(window)]
        if model:
            out = [w for w in out if w.serves(model)]
        return out

    def online_count(self, model: str | None = None) -> int:
        return len(self.online_workers(model))

    def worker(self, name: str) -> WorkerState:
        if not NAME_RE.match(name or ""):
            raise ValueError("invalid worker name")
        state = self.workers.get(name)
        if state is None:
            state = WorkerState(name=name)
            self.workers[name] = state
        return state

    def note(self, name: str, info: dict[str, Any]) -> None:
        state = self.worker(name)
        merged = dict(state.info)
        merged.update({str(k): v for k, v in (info or {}).items() if v not in (None, "")})
        state.info = merged

    def _next_worker(self, model: str = MUSE_MODEL) -> WorkerState | None:
        """요청한 모델을 서빙하는 온라인 워커들 사이에서 라운드 로빈으로 하나 고른다. 없으면 None(즉시)."""
        online = self.online_workers(model)
        if not online:
            return None
        index = self.rr_index % len(online)
        self.rr_index = (index + 1) % len(online)
        return online[index]

    def status(self) -> dict[str, Any]:
        window = self.online_window()
        now = time.time()
        workers = []
        for worker in self.workers.values():
            workers.append({
                "name": worker.name,
                "online": worker.online(window),
                "connected_at": worker.connected_at,
                "last_poll_ago": round(now - worker.last_poll, 1) if worker.last_poll else None,
                "pending": len(worker.pending),
                "calls": worker.calls,
                "errors": worker.errors,
                "models": list(worker.models()),
                "info": worker.info,
            })
        by_model: dict[str, int] = {}
        for worker in self.workers.values():
            if not worker.online(window):
                continue
            for name in worker.models():
                by_model[name] = by_model.get(name, 0) + 1
        return {
            "ok": True,
            "model": MUSE_MODEL,
            "enabled": bool((getattr(settings, "muse_bridge_token", "") or "").strip()),
            "online": sum(1 for w in workers if w["online"]),
            "online_by_model": by_model,
            "total": len(workers),
            "waiters": len(self.waiters),
            "calls": self.calls,
            "completed": self.completed,
            "failed": self.failed,
            "round_robin": self.rr_index,
            "online_window_sec": window,
            "workers": workers,
        }

    # ── 호출 (Moon Builder → 워커) ────────────────────────────────────────
    async def chat(self, prompt: str, *, instructions: str = "", timeout: float | None = None,
                   model: str = MUSE_MODEL) -> dict[str, Any]:
        """온라인 워커 하나에 LLM 요청을 넣고 결과를 기다린다.

        - 워커가 없으면 await 없이 즉시 MuseBridgeError("muse_no_workers").
        - 결과는 {"text", "usage", "worker"} 모양. `model` 을 서빙한다고 등록한 워커에만 보낸다.
        """
        worker = self._next_worker(model)
        if worker is None:
            raise MuseBridgeError("muse_no_workers", "연결된 muse-spark 워커가 없습니다.")
        if worker.event is None:
            worker.event = asyncio.Event()
        if len(worker.pending) >= MAX_PENDING_PER_WORKER:
            raise MuseBridgeError("muse_busy", "muse-spark 워커 대기열이 가득 찼습니다.")
        request_id = "mr_" + uuid.uuid4().hex
        request = {"id": request_id, "type": "chat", "model": model,
                   "prompt": prompt or "", "instructions": instructions or "",
                   "created_at": int(time.time() * 1000)}
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self.waiters[request_id] = future
        worker.pending.append(request)
        worker.event.set()
        self.calls += 1
        limit = timeout or getattr(settings, "muse_bridge_timeout", 0) or DEFAULT_TIMEOUT
        try:
            result = await asyncio.wait_for(future, max(0.05, float(limit)))
        except asyncio.TimeoutError:
            self.failed += 1
            worker.errors += 1
            raise MuseBridgeError("muse_timeout", "muse-spark 워커 응답이 제한 시간을 넘겼습니다.") from None
        finally:
            self.waiters.pop(request_id, None)
            self.chunks.pop(request_id, None)
            try:
                worker.pending.remove(request)
            except ValueError:
                pass
            if not worker.pending and worker.event is not None:
                worker.event.clear()
        self.completed += 1
        return result

    # ── 워커 쪽 (롱폴·결과) ────────────────────────────────────────────────
    async def poll(self, name: str, wait: float = DEFAULT_WAIT) -> list[dict[str, Any]]:
        """워커 롱폴 — 대기 중인 요청을 돌려준다(없으면 wait 초까지 기다린다)."""
        worker = self.worker(name)
        now = time.time()
        if worker.connected_at is None:
            worker.connected_at = now
        worker.last_poll = now
        if worker.event is None:
            worker.event = asyncio.Event()
        if not worker.pending:
            worker.event.clear()
            seconds = max(0.05, min(float(wait or DEFAULT_WAIT), MAX_WAIT))
            try:
                await asyncio.wait_for(worker.event.wait(), seconds)
            except asyncio.TimeoutError:
                pass
        worker.last_poll = time.time()
        items = list(worker.pending)
        worker.pending.clear()
        if worker.event is not None:
            worker.event.clear()
        worker.calls += len(items)
        return items

    def submit_result(self, request_id: str, payload: dict[str, Any]) -> bool:
        """결과 도착 — 기다리던 호출이 있으면 깨운다."""
        future = self.waiters.get(request_id)
        if future is None or future.done():
            self.chunks.pop(request_id, None)
            return False
        future.set_result(payload)
        self.chunks.pop(request_id, None)
        return True

    def append_result_chunk(self, name: str, request_id: str, seq: int, chunk: str, last: bool,
                            status: int | None = None, content_type: str = "") -> None:
        """결과 본문을 base64 청크(GET `d=`)로 받아 마지막 청크에서 조립한다."""
        if name:
            try:
                state = self.worker(name)
                state.last_poll = time.time()
            except ValueError:
                pass
        entry = self.chunks.setdefault(request_id, {"parts": {}, "status": status, "ct": content_type})
        entry["parts"][int(seq)] = chunk or ""
        if status:
            entry["status"] = status
        if content_type:
            entry["ct"] = content_type
        if not last:
            return
        ordered = "".join(entry["parts"][key] for key in sorted(entry["parts"]))
        raw = _b64decode_any(ordered) if ordered else b"{}"
        try:
            data = json.loads(raw.decode("utf-8", "replace"))
        except (ValueError, UnicodeDecodeError):
            data = {"text": raw.decode("utf-8", "replace")}
        if not isinstance(data, dict):
            data = {"text": str(data)}
        self.submit_result(request_id, _normalize_completion(data, request_id, name))

    def submit_body(self, name: str, request_id: str, data: dict[str, Any]) -> bool:
        """한 번에 보내는 JSON 결과(POST)."""
        if name:
            try:
                self.worker(name).last_poll = time.time()
            except ValueError:
                pass
        if isinstance(data.get("body_b64"), str) and data["body_b64"]:
            raw = _b64decode_any(data["body_b64"])
            try:
                data = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                data = {"text": raw.decode("utf-8", "replace")}
            if not isinstance(data, dict):
                data = {"text": str(data)}
        return self.submit_result(request_id, _normalize_completion(data, request_id, name))


manager = MuseBridge()


def online_count(model: str | None = None) -> int:
    """온라인 워커 수 — model 을 주면 그 모델을 서빙하는 워커만 센다."""
    return manager.online_count(model)


# ── HTTP ─────────────────────────────────────────────────────────────────

def _authorized(token: str) -> bool:
    expected = (getattr(settings, "muse_bridge_token", "") or "").strip()
    if not expected or not token:
        return False
    return hmac.compare_digest(expected, token)


def _token_from(request: Request, body: dict | None = None) -> str:
    token = request.headers.get("x-muse-bridge-token") or request.query_params.get("token") or ""
    if not token and isinstance(body, dict):
        token = str(body.get("token") or "")
    return token.strip()


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"ok": False, "error": {"code": code, "message": message}})


async def _json_body(request: Request) -> dict:
    if request.method != "POST":
        return {}
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return {}
    return body if isinstance(body, dict) else {}


@router.api_route("/poll", methods=["GET", "POST"])
async def bridge_poll(request: Request):
    """워커 롱폴 — GET(쿼리) 우선, POST(JSON)도 받는다."""
    body = await _json_body(request)
    if not _authorized(_token_from(request, body)):
        return _error(401, "unauthorized", "muse 브리지 토큰이 올바르지 않습니다.")
    name = str(request.query_params.get("name") or body.get("name") or "").strip()
    if not NAME_RE.match(name):
        return _error(400, "invalid_worker", "워커 이름이 필요합니다(영문·숫자·._- 1~64자).")
    try:
        wait = float(request.query_params.get("wait") or body.get("wait") or DEFAULT_WAIT)
    except (TypeError, ValueError):
        wait = DEFAULT_WAIT
    info = {k: request.query_params.get(k) for k in ("host", "target", "version", "backend", "models", "calls", "errors")
            if request.query_params.get(k)}
    if not info and isinstance(body.get("info"), dict):
        info = body["info"]
    if info:
        manager.note(name, info)
    batch = await manager.poll(name, wait)
    return {"ok": True, "worker": name, "count": len(batch), "requests": batch}


@router.api_route("/result", methods=["GET", "POST"])
async def bridge_result(request: Request):
    """워커 결과 — GET `d=` base64 청크(seq/last) 또는 POST JSON 한 방."""
    body = await _json_body(request)
    if not _authorized(_token_from(request, body)):
        return _error(401, "unauthorized", "muse 브리지 토큰이 올바르지 않습니다.")
    query = request.query_params
    request_id = str(query.get("id") or body.get("id") or "").strip()
    if not request_id:
        return _error(400, "missing_id", "요청 id가 필요합니다.")
    name = str(query.get("name") or body.get("name") or "").strip()
    if name and not NAME_RE.match(name):
        return _error(400, "invalid_worker", "워커 이름이 올바르지 않습니다.")
    chunk = query.get("d")
    if chunk is None and isinstance(body.get("d"), str):
        chunk = body["d"]
    if chunk is not None:
        try:
            seq = int(query.get("seq") or body.get("seq") or 0)
        except (TypeError, ValueError):
            seq = 0
        last_raw = query.get("last") if query.get("last") is not None else body.get("last")
        last = str(last_raw or "0").lower() in ("1", "true", "yes")
        try:
            status = int(query.get("status") or body.get("status") or 0) or None
        except (TypeError, ValueError):
            status = None
        content_type = str(query.get("ct") or body.get("ct") or "")
        manager.append_result_chunk(name, request_id, seq, str(chunk), last, status, content_type)
        return {"ok": True, "stored": len(str(chunk))}
    payload = body.get("body") if isinstance(body.get("body"), dict) else body
    ok = manager.submit_body(name, request_id, payload if isinstance(payload, dict) else {"text": str(payload)})
    return {"ok": bool(ok), **({"reason": "unknown_or_expired_request"} if not ok else {})}


@router.get("/status")
def bridge_status(request: Request):
    """워커 목록·온라인 수·대기열 상태(토큰 필요)."""
    if not _authorized(_token_from(request)):
        return _error(401, "unauthorized", "muse 브리지 토큰이 올바르지 않습니다.")
    return manager.status()
