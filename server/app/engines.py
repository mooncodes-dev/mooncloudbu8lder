"""Moon Builder Cloud — 생성·코드수정 엔진(워커/모델) 선택기.

에디터의 코드수정(부분수정)과 새 앱 생성 화면에서 고르는 엔진 목록과 해석 규칙이다.

| engine id | 라벨 | 생성(CREATE) 시 model | 수정(EDIT) 시 동작 |
|---|---|---|---|
| `auto` | 자동 (기본 체인) | 서버 기본 모델(`settings.default()`) | 기본 부분수정 에이전트(성치→jarvis→공익 폴백), 실패하고 Muse 워커가 온라인이면 muse-spark 로 폴백 |
| `codex-astra` | Codex Astra (gpt-6.3-astra · 본인 전용) | `codex-k12` (소유자 계정만) | `muse_edit(model=codex-k12)`: 코드수정 후 esbuild 검증, 실패하면 기본 에이전트로 폴백 |
| `muse-spark` | Muse Spark (뮤즈 워커) | `muse-spark` | `muse_edit(model=muse-spark)`: 가드레일·esbuild 검증, 실패하면 기본 에이전트로 폴백 |
| `public-api` | 공익 API (Jarvis · Kakou · OpenMinds) | `gpt-6.1-sol` | 공익 업스트림만 쓰는 부분수정 에이전트(성치·개인 워커 제외) |

`codex-astra` 는 `MB_CODEX_OWNER_EMAILS` 에 있는 계정에만 목록·사용이 노출된다.
온라인 워커 수는 `muse_bridge.online_count(model)` 로 센다(0명이면 서버는 0초 만에 폴백).
"""
from __future__ import annotations

from . import muse_bridge
from .config import CODEX_MODEL, MUSE_MODEL, credit_base, settings

ENGINE_AUTO = "auto"
ENGINE_CODEX = "codex-astra"
ENGINE_MUSE = "muse-spark"
ENGINE_PUBLIC = "public-api"
PUBLIC_CREATE_MODEL = "gpt-6.1-sol"


def _registered(model: str) -> bool:
    return any(model in up.models for up in settings.upstreams())


def _gateway_serves(model: str) -> bool:
    """내장 Muse 브리지가 아닌 업스트림(예: sub2api-lite)도 이 모델을 서빙하는지."""
    return any(model in up.models and getattr(up, "mode", "") != "muse" for up in settings.upstreams())


def _model_for_create(model: str) -> str:
    if model == PUBLIC_CREATE_MODEL and _registered(PUBLIC_CREATE_MODEL):
        return PUBLIC_CREATE_MODEL
    return model


def list_engines(user: dict | None = None) -> list[dict]:
    """현재 사용자가 고를 수 있는 엔진 목록(온라인 워커 수·사용 가능 여부 포함)."""
    owner = settings.is_codex_owner((user or {}).get("email"))
    default_model = settings.default()
    engines: list[dict] = [{
        "id": ENGINE_AUTO, "label": "자동 (기본 체인)",
        "description": "기본 3단계 라우팅(제미나이 빠른 생성 → 결정론적 검증 → 실패 시 muse-spark 수정)으로 처리합니다.", 
        "model": default_model, "credits": credit_base(default_model),
        "available": True, "online": None, "status": "기본",
    }]
    if owner and _registered(CODEX_MODEL):
        online = muse_bridge.online_count(CODEX_MODEL)
        engines.append({
            "id": ENGINE_CODEX, "label": "Codex Astra (gpt-6.3-astra · 본인 전용)",
            "description": "본인 codex CLI(gpt-6.3-astra) 워커로 생성·코드수정. 오프라인이면 자동 폴백합니다.",
            "model": CODEX_MODEL, "credits": credit_base(CODEX_MODEL),
            "available": True, "online": online,
            "status": (f"온라인 {online}명" if online else "오프라인 · 자동 폴백"),
        })
    if _registered(MUSE_MODEL):
        online = muse_bridge.online_count(MUSE_MODEL)
        if online:
            status = f"온라인 {online}명"
        elif _gateway_serves(MUSE_MODEL):
            status = "게이트웨이 경유 · 수정은 자동 폴백"
        else:
            status = "오프라인 · 자동 폴백"
        engines.append({
            "id": ENGINE_MUSE, "label": "Muse Spark (뮤즈 워커)",
            "description": "Muse 계정 워커로 생성·코드수정. 이상한 응답은 검증에서 걸러 자동 폴백합니다.",
            "model": MUSE_MODEL, "credits": credit_base(MUSE_MODEL),
            "available": True, "online": online,
            "status": status,
        })
    public_model = _model_for_create(PUBLIC_CREATE_MODEL) if _registered(PUBLIC_CREATE_MODEL) else default_model
    engines.append({
        "id": ENGINE_PUBLIC, "label": "공익 API (Jarvis · Kakou · OpenMinds)",
        "description": "무료 공익 업스트림만 사용합니다. 코드수정은 도구 호출 에이전트로 처리합니다.",
        "model": public_model, "credits": credit_base(public_model),
        "available": settings.provider != "mock" or True, "online": None, "status": "공익 체인",
    })
    return engines


def resolve_create_model(engine: str, user: dict | None = None) -> tuple[str, str | None]:
    """생성 엔진 → model. (model, 오류메시지) — auto 는 빈 문자열(서버 기본값)."""
    engine = (engine or "").strip()
    if engine in ("", ENGINE_AUTO):
        return "", None
    if engine == ENGINE_MUSE:
        if not _registered(MUSE_MODEL):
            return "", "Muse Spark 워커가 이 서버에 설정되어 있지 않습니다."
        return MUSE_MODEL, None
    if engine == ENGINE_CODEX:
        if not settings.is_codex_owner((user or {}).get("email")):
            return "", "Codex Astra 는 본인 전용 엔진입니다(이 계정에서는 쓸 수 없습니다)."
        if not _registered(CODEX_MODEL):
            return "", "Codex Astra 워커가 이 서버에 설정되어 있지 않습니다."
        return CODEX_MODEL, None
    if engine == ENGINE_PUBLIC:
        if _registered(PUBLIC_CREATE_MODEL):
            return PUBLIC_CREATE_MODEL, None
        return "", None
    return "", "알 수 없는 엔진입니다."


def resolve_edit_model(engine: str, user: dict | None = None) -> tuple[str, str | None]:
    """코드수정 엔진 → model(또는 public-api 의사 모델)."""
    engine = (engine or "").strip()
    if engine in ("", ENGINE_AUTO):
        return "", None
    if engine == ENGINE_MUSE:
        if not _registered(MUSE_MODEL):
            return "", "Muse Spark 워커가 이 서버에 설정되어 있지 않습니다."
        return MUSE_MODEL, None
    if engine == ENGINE_CODEX:
        if not settings.is_codex_owner((user or {}).get("email")):
            return "", "Codex Astra 는 본인 전용 엔진입니다(이 계정에서는 쓸 수 없습니다)."
        if not _registered(CODEX_MODEL):
            return "", "Codex Astra 워커가 이 서버에 설정되어 있지 않습니다."
        return CODEX_MODEL, None
    if engine == ENGINE_PUBLIC:
        return ENGINE_PUBLIC, None
    return "", "알 수 없는 엔진입니다."
