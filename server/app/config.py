"""Moon Builder Cloud — 환경설정과 요금제 상수.

모든 경로·비밀·모델 설정은 환경변수에서 온다. 비밀 값은 이 모듈 밖으로 나가지 않는다.
"""
from __future__ import annotations

import json
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # projects/moon-builder-cloud

from .llm_chat import is_chat_url, mode_for


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _bool(name: str, default: bool) -> bool:
    raw = _env(name, "1" if default else "0").lower()
    return raw not in ("0", "false", "no", "off", "")


def _headers_env(name: str) -> tuple[tuple[str, str], ...]:
    """추가 업스트림 헤더 — JSON 오브젝트("MB_UPSTREAM5_HEADERS")로만 받는다."""
    raw = _env(name)
    if not raw:
        return ()
    try:
        data = json.loads(raw)
    except ValueError:
        return ()
    if not isinstance(data, dict):
        return ()
    return tuple((str(k), str(v)) for k, v in data.items())


def _extra_upstreams() -> tuple["Upstream", ...]:
    """5번 이후 추가 업스트림 — MB_UPSTREAM5..20_* 또는 MB_UPSTREAMS_JSON.

    같은 모델 이름을 여러 제공자가 서빙하면 `Settings.upstreams()` 순서대로 차례차례 시도된다.
    키·URL 은 환경변수로만 들어오고 코드·리포지토리에는 남기지 않는다.
    """
    out: list[Upstream] = []
    for index in range(5, 21):
        url = _env(f"MB_UPSTREAM{index}_URL")
        key = _env(f"MB_UPSTREAM{index}_KEY")
        if not (url and key):
            continue
        models = tuple(x.strip() for x in _env(f"MB_UPSTREAM{index}_MODELS").split(",") if x.strip())
        if not models:
            continue
        mode = _env(f"MB_UPSTREAM{index}_MODE", "").lower()
        if mode not in ("chat", "responses"):
            mode = "chat" if is_chat_url(url) else "responses"
        out.append(Upstream(url=url, key=key, mode=mode, models=models,
                            reasoning=_env(f"MB_UPSTREAM{index}_REASONING", ""),
                            headers=_headers_env(f"MB_UPSTREAM{index}_HEADERS")))
    raw = _env("MB_UPSTREAMS_JSON")
    if raw:
        try:
            items = json.loads(raw)
        except ValueError:
            items = []
        if isinstance(items, dict):
            items = [items]
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            key = str(item.get("key") or "").strip()
            models = tuple(str(x).strip() for x in (item.get("models") or []) if str(x).strip())
            if not (url and key and models):
                continue
            mode = str(item.get("mode") or "").strip().lower()
            if mode not in ("chat", "responses"):
                mode = "chat" if is_chat_url(url) else "responses"
            headers = item.get("headers") or {}
            hdrs = tuple((str(k), str(v)) for k, v in headers.items()) if isinstance(headers, dict) else ()
            out.append(Upstream(url=url, key=key, mode=mode, models=models,
                                reasoning=str(item.get("reasoning") or "").strip(), headers=hdrs))
    return tuple(out)


PLANS: dict[str, dict] = {
    "free": {
        "id": "free",
        "name": "Free",
        "priceCents": 0,
        "credits": 5,
        "apps": 2,
        "customSlug": False,
        "badge": True,
        "concurrency": 1,
        "priority": 0,
        "tagline": "처음 만들어 보는 분",
    },
    "pro": {
        "id": "pro",
        "name": "Pro",
        "priceCents": 1900,
        "credits": 100,
        "apps": 20,
        "customSlug": True,
        "badge": False,
        "concurrency": 2,
        "priority": 1,
        "tagline": "실제로 운영하는 1인 제작자",
    },
    "studio": {
        "id": "studio",
        "name": "Studio",
        "priceCents": 4900,
        "credits": 400,
        "apps": None,
        "customSlug": True,
        "badge": False,
        "concurrency": 4,
        "priority": 2,
        "tagline": "여러 앱을 동시에 만드는 팀",
    },
}
# ── 크레딧 차감 ────────────────────────────────────────────────────────────
# 기본 요금은 모델 등급별, 초과분은 실제 토큰량으로 정산한다.
MULTI_AGENT = "multi-agent-team"
# 2026-12-28 새 기본 3단계 라우팅:
#   1) 제미나이 빠른 생성(gemini-helium-auto via sub2api-lite/sub2api-lite-2 → gemini-auto via ow)
#   2) 결정론적 검증(JSX 파싱 · esbuild · 렌더/런타임 스모크)
#   3) 검증/빌드 실패 시 gpt-6.3-astra 를 거치지 않고 바로 muse-spark 승급 수정·재검증
FAST_ROUTE = "fast-route"
FAST_ROUTE_PRIMARY_MODELS = ("gemini-helium-auto", "gemini-auto")
FAST_ROUTE_REPAIR_MODEL = "muse-spark"
# 내장 muse-spark 워커 브리지(Muse 샌드박스 GET 롱폴 워커)로 서빙하는 모델.
MUSE_MODEL = "muse-spark"
# 개인 전용 codex CLI(K12 ChatGPT 구독) → 로컬 래퍼/워커 → 브리지로 서빙하는 모델.
# `MB_CODEX_OWNER_EMAILS` 에 적힌 계정만 쓰거나 볼 수 있다(외부 공개·재판매 금지).
CODEX_MODEL = "codex-k12"
PERSONAL_MODELS = (CODEX_MODEL,)
MODEL_BASE_CREDITS = {
    MULTI_AGENT: 3,                            # 3단 협업(총괄·백엔드·프런트) 기본 3크레딧
    FAST_ROUTE: 2,                             # 빠른 라우팅(제미나이 1차 생성 + 검증 + muse-spark 승급)
    MUSE_MODEL: 1,                             # Muse 워커 브리지(웹 모델) — Flash 등급
    CODEX_MODEL: 1,                            # 개인 전용 codex CLI 워커
    "nvidia/nemotron-3-ultra-550b-a55b": 3,   # 550B ultra — 대형 모델 등급
    "moonshotai/kimi-k3.1-pro": 2,
    "minimaxai/minimax-m3.1-flash": 1,
    "qwen/qwen4-35b-a3b": 1,
    "gemini-3.5-flash": 1,
    "gemini-3.1-pro": 2,
    "gemini-3.1-pro-enhanced": 3,
    "gpt-6-astra": 3,
    "gpt-6.1-sol": 3,
    "gpt-6.2-astra": 3,
    "gpt-6.2-sol": 3,
    "gpt-6.3-astra": 3,
    "gpt-6-sol": 3,
    "deepseek-v4.1-flash": 1,
    "glm-5.3-flash": 1,
    "glm-5.4": 2,
    "claude-fable-5-2": 3,
    "claude-sonnet-5": 3,
    "agnes-3.0-flash": 1,
    "z-ai/glm-5.3-flash": 1,
    "thinkingmachines/inkling-2-mini": 1,
    "stepfun-ai/step-5-preview": 2,
    "poolside/laguna-xs-2.1": 1,
    # sub2api-lite 통합 게이트웨이 경유 모델(12-23) — Gemini 워커·BlockRun 무료 풀·MiniMax 등.
    "gemini-helium-auto": 2,
    "nvidia/nemotron-3-ultra-550b": 3,
    "nvidia/nemotron-3-super-120b": 2,
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning": 1,
    "nvidia/nemotron-3.5-lightning": 1,
    "nvidia/nemotron-3.5-bolt": 1,
    "nvidia/minimax-m3.1-flash": 1,
    "stepfun/step-5-preview": 2,
    # ow.moonnote.top 키리스 Gemini 워커(12-25) — 모델 자동 선택.
    "gemini-auto": 2,
}
CREDIT_DEFAULT_BASE = 2          # 목록에 없는 모델
CREDIT_TOKEN_FREE = 4_000        # 이 토큰까지는 기본 요금에 포함
CREDIT_TOKEN_STEP = 40_000       # 초과 토큰 40,000마다 +1 크레딧(기존 요율의 0.1배, 정수 원장 유지)


def credit_base(model: str) -> int:
    """모델 등급별 기본 크레딧(flash 1 / pro 2 / enhanced·astra 3)."""
    name = (model or "").strip().lower()
    if name in MODEL_BASE_CREDITS:
        return MODEL_BASE_CREDITS[name]
    if any(word in name for word in ("flash", "fast", "mini", "lite")):
        return 1
    if "-pro" in name or "pro-" in name:
        return 3 if "enhanced" in name or "ultra" in name else 2
    if "astra" in name or "sol" in name:
        return 3
    return CREDIT_DEFAULT_BASE


def credit_token_extra(total_tokens: int) -> int:
    """4,000토큰까지 포함, 초과 40,000토큰마다 1크레딧(정수 원장). 최대 12크레딧."""
    try:
        total = int(total_tokens or 0)
    except (TypeError, ValueError):
        total = 0
    if total <= CREDIT_TOKEN_FREE:
        return 0
    extra = -(-(total - CREDIT_TOKEN_FREE) // CREDIT_TOKEN_STEP)  # ceil
    return max(0, min(12, extra))


def credit_estimate(model: str, *, prompt_chars: int = 0, output_chars: int = 0,
                    total_tokens: int = 0, multiplier: int = 1) -> dict:
    """토큰 사용량을 크레딧으로 환산한다(usage 없으면 글자수로 추정)."""
    tokens = int(total_tokens or 0)
    estimated = False
    if tokens <= 0:
        # 한글 위주 텍스트는 대략 2.5자/토큰. 프롬프트·출력 양쪽을 합산한다.
        tokens = int(max(0, prompt_chars) / 2.5 + max(0, output_chars) / 2.5)
        estimated = True
    base = credit_base(model) * max(1, int(multiplier))
    extra = credit_token_extra(tokens)
    return {"model": model, "base": base, "tokens": tokens, "estimated": estimated,
            "extra": extra, "total": base + extra}


PLAN_ORDER = ("free", "pro", "studio")
PAID_PLANS = ("pro", "studio")
# UI 모델 선택기에 보여 줄 이름 — 없는 모델은 id 그대로 노출한다.
MODEL_LABELS = {
    MULTI_AGENT: "🤝 3단 협업 · 프런트 GPT-6.1 Sol",
    FAST_ROUTE: "⚡ 빠른 라우팅 · Gemini 생성 → 검증 → Muse 수정",
    MUSE_MODEL: "Muse Spark (뮤즈 워커)",
    CODEX_MODEL: "Codex · GPT-6.3 Astra (개인 전용)",
    "nvidia/nemotron-3-ultra-550b-a55b": "Nemotron 3 Ultra 550B",
    "moonshotai/kimi-k3.1-pro": "Kimi K3.1 Pro",
    "minimaxai/minimax-m3.1-flash": "MiniMax M3.1 Flash",
    "qwen/qwen4-35b-a3b": "Qwen4 35B A3B",
    "gemini-3.1-pro-enhanced": "Gemini 3.1 Pro Enhanced",
    "gemini-3.1-pro": "Gemini 3.1 Pro",
    "gemini-3.5-flash": "Gemini 3.5 Flash",
    "gpt-6-astra": "GPT-6 Astra",
    "gpt-6.1-sol": "GPT-6.1 Sol",
    "gpt-6.2-astra": "GPT-6.2 Astra",
    "gpt-6.2-sol": "GPT-6.2 Sol",
    "gpt-6.3-astra": "GPT-6.3 Astra",
    "gpt-6-sol": "GPT-6 Sol",
    "deepseek-v4.1-flash": "DeepSeek V4.1 Flash",
    "glm-5.3-flash": "GLM 5.3 Flash",
    "glm-5.4": "GLM 5.4",
    "claude-fable-5-2": "Claude Fable 5.2",
    "claude-sonnet-5": "Claude Sonnet 5",
    "agnes-3.0-flash": "Agnes 3.0 Flash",
    "z-ai/glm-5.3-flash": "GLM 5.3 Flash (NIM)",
    "thinkingmachines/inkling-2-mini": "Inkling 2 Mini",
    "stepfun-ai/step-5-preview": "Step 5 Preview",
    "poolside/laguna-xs-2.1": "Laguna XS 2.1",
    "gemini-helium-auto": "Gemini Helium Auto",
    "nvidia/nemotron-3-ultra-550b": "Nemotron 3 Ultra 550B",
    "nvidia/nemotron-3-super-120b": "Nemotron 3 Super 120B",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning": "Nemotron 3 Nano Omni",
    "nvidia/nemotron-3.5-lightning": "Nemotron 3.5 Lightning",
    "nvidia/nemotron-3.5-bolt": "Nemotron 3.5 Bolt",
    "nvidia/minimax-m3.1-flash": "MiniMax M3.1 Flash (NIM)",
    "stepfun/step-5-preview": "Step 5 Preview (sub2api)",
    "gemini-auto": "Gemini Auto",
}
# 파트너(추천) 프로그램 — 1단계 직접 추천만 인정한다.
PARTNER_RATE_DEFAULT = 25
PARTNER_RATE_MIN = 20
PARTNER_RATE_MAX = 35
PARTNER_RATE_STEPS = (20, 25, 30, 35)
PAYOUT_MIN_CENTS = 1000  # $10 이상부터 정산 요청 가능
RESERVED_SLUGS = {
    "app", "admin", "api", "assets", "login", "signup", "pricing", "terms", "privacy",
    "checkout", "p", "preview", "explore", "health", "static", "receipts", "og", "about",
    "blog", "docs", "help", "support", "status", "www", "mail", "cdn", "builder",
    "partner", "referral", "ref",
}


@dataclass(frozen=True)
class Upstream:
    """LLM 업스트림 하나 — URL·키·모양(responses|chat)·시도할 모델 순서·추론 강도·추가 헤더."""
    url: str
    key: str
    mode: str
    models: tuple[str, ...]
    reasoning: str = ""
    headers: tuple[tuple[str, str], ...] = ()   # 성치처럼 Codex 클라이언트 헤더를 요구하는 곳용


@dataclass
class Settings:
    env: str = "dev"
    base_url: str = "http://127.0.0.1:8080"
    data_dir: Path = ROOT / "data"
    db_path: Path = ROOT / "data" / "moon-builder-cloud.sqlite"
    build_dir: Path = ROOT / "data" / "builds"
    secret_key: str = ""
    secret_key_ephemeral: bool = False
    cookie_secure: bool = False
    session_days: int = 30
    pbkdf2_iterations: int = 260_000
    signup_credits: int = 5
    signup_enabled: bool = True
    provider: str = "mock"
    gateway_url: str = "https://oracle.moonnote.top/xingchi/v1/responses"
    gateway_key: str = ""
    # ""(자동) | "responses" | "chat" — URL 모양으로 자동 판별한다.
    # chat 이면 /v1/chat/completions 를 curl_cffi(Chrome impersonation)로 호출한다.
    gateway_mode: str = ""
    gateway_max_tokens: int = 0
    model: str = "gpt-6.3-astra"          # 1번 업스트림의 첫 모델
    model_fallbacks: tuple[str, ...] = ()
    primary_models: tuple[str, ...] = ()   # 1번 업스트림 모델 목록(비우면 model + fallbacks)
    default_model: str = ""                # UI 기본 선택(비우면 model)
    fallback_order: tuple[str, ...] = ()   # 실패 시 시도할 모델 순서(업스트림 순서보다 우선)
    # 두 번째 업스트림(jarvisai.to 등, Responses API) — 비워 두면 쓰지 않는다.
    upstream2_url: str = ""
    upstream2_key: str = ""
    upstream2_models: tuple[str, ...] = ()
    upstream2_mode: str = ""
    upstream2_reasoning: str = "low"
    # 세 번째 업스트림(NVIDIA NIM 등, Chat Completions)
    upstream3_url: str = ""
    upstream3_key: str = ""
    upstream3_models: tuple[str, ...] = ()
    upstream3_mode: str = ""
    upstream3_reasoning: str = ""
    # 네 번째 업스트림(openminds.one 등, Responses API) — 같은 모델 이름을 쓰는 폴백 업스트림.
    upstream4_url: str = ""
    upstream4_key: str = ""
    upstream4_models: tuple[str, ...] = ()
    upstream4_mode: str = ""
    upstream4_reasoning: str = "low"
    # 다섯 번째 이후 업스트림 — MB_UPSTREAM5_URL/KEY/MODELS(/MODE/REASONING/HEADERS) 또는
    # MB_UPSTREAMS_JSON(JSON 배열)로 임의 개수를 붙인다. 비밀값은 환경변수로만 들어온다.
    extra_upstreams: tuple[Upstream, ...] = ()
    # sub2api-lite 통합 게이트웨이(선택) — MB_SUB2API_URL/KEY/MODELS(/MODE/REASONING).
    # 추가 업스트림(5~20) 뒤, 내장 Muse 브리지 앞에 붙는다. 같은 모델 이름은 기존 공익 키를
    # 먼저 쓰고 sub2api-lite 가 폴백이 되며, gemini-helium-auto 같은 전용 모델과 muse-spark 는
    # 이 게이트웨이가 먼저 서빙한다. 비밀값은 환경변수로만 들어온다.
    sub2api_url: str = ""
    sub2api_key: str = ""
    sub2api_models: tuple[str, ...] = ()
    sub2api_mode: str = "chat"
    sub2api_reasoning: str = ""
    # 두 번째 sub2api-lite 게이트웨이(sub2api-lite-2) — MB_SUB2API2_*.
    # 새 빠른 라우팅에서 gemini-helium-auto·muse-spark 를 두 게이트웨이에 라운드로빈 풀링한다.
    sub2api2_url: str = ""
    sub2api2_key: str = ""
    sub2api2_models: tuple[str, ...] = ()
    sub2api2_mode: str = "chat"
    sub2api2_reasoning: str = ""
    # 새 3단계 빠른 라우팅 설정 — MB_FAST_ROUTE_* 로 덮어쓰기 가능.
    fast_route_primary_models: tuple[str, ...] = FAST_ROUTE_PRIMARY_MODELS
    fast_route_repair_model: str = FAST_ROUTE_REPAIR_MODEL
    fast_route_repair_attempts: int = 3
    fast_route_timeout: float = 240.0
    fast_route_muse_timeout: float = 300.0
    # ow.moonnote.top 키리스 Gemini 게이트웨이(선택) — MB_OW_URL/MODELS(/KEY/MODE/REASONING).
    # 키가 없어도 등록된다(Authorization 헤더를 보내지 않는다). sub2api-lite 뒤, 내장 Muse
    # 브리지 앞에 붙는다. MB_OW_MODELS 가 비면 gemini-auto 하나로 본다.
    ow_url: str = ""
    ow_key: str = ""
    ow_models: tuple[str, ...] = ()
    ow_mode: str = "chat"
    ow_reasoning: str = ""
    reasoning_effort: str = "max"
    generation_timeout: float = 600.0
    pipeline_step_timeout: float = 240.0   # 3단 협업 단계별 상한(느린 모델은 빨리 폴백)
    pipeline_architect_models: tuple[str, ...] = () # 3단 협업 총괄 모델 순서(비우면 코드 기본값)
    pipeline_backend_models: tuple[str, ...] = ()   # 3단 협업 백엔드 모델 순서(비우면 코드 기본값)
    pipeline_backend_timeout: float = 0.0           # 백엔드 후보 1개당 상한(0이면 코드 기본값)
    pipeline_frontend_models: tuple[str, ...] = ()  # 3단 협업 프런트 모델 순서(비우면 코드 기본값)
    pipeline_frontend_timeout: float = 0.0          # 프런트 후보 1개당 상한(0이면 코드 기본값)
    # 부분수정(기존 프로젝트 후속 수정) 전용 코딩 에이전트 — 성치(xingchiapi) 우선, jarvisai 폴백
    agent_url: str = ""
    agent_key: str = ""
    agent_models: tuple[str, ...] = ()
    agent_reasoning: str = "low"
    agent_user_agent: str = "codex_cli_rs/0.178.0-alpha.3 (Ubuntu 24.04; x86_64)"
    agent_timeout: float = 240.0
    agent_budget: float = 900.0         # 부분수정 한 건의 도구 루프 전체 시간 예산(초)
    agent_max_turns: int = 10
    agent_fallback_models: tuple[str, ...] = ()
    agent_last_resort_models: tuple[str, ...] = ()   # 성치·jarvisai가 모두 죽었을 때만 추가로 쓸 모델(기본 없음)
    # 내장 muse-spark 워커 브리지 — 토큰은 Render 환경변수로만 주입(비면 브리지 비활성).
    muse_bridge_token: str = ""
    muse_bridge_timeout: float = 300.0        # 워커 1명당 응답 대기 상한(초)
    muse_bridge_online_window: float = 75.0   # 마지막 롱폴이 이 시간 안이면 온라인
    # 개인 전용 codex-k12 모델을 쓸 수 있는 계정 이메일(쉼표 구분) — 비면 모델 등록 안 함.
    codex_owner_emails: tuple[str, ...] = ()
    max_concurrency: int = 2
    queue_wait: float = 180.0
    node_bin: str = "node"
    runtime_dir: Path = ROOT / "runtime"
    seed_demo: bool = False
    allow_sandbox_payments: bool = True
    trusted_proxies: tuple[str, ...] = ("127.0.0.1", "::1")
    admin_emails: tuple[str, ...] = field(default_factory=tuple)
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    toss_secret_key: str = ""
    toss_webhook_secret: str = ""
    mock_delay: float = 0.35
    log_level: str = "info"
    referral_enabled: bool = True
    referral_bonus_credits: int = 10
    partner_rate: int = PARTNER_RATE_DEFAULT
    payout_min_cents: int = PAYOUT_MIN_CENTS

    @classmethod
    def from_env(cls) -> "Settings":
        data_dir = Path(_env("MB_DATA_DIR", str(ROOT / "data"))).resolve()
        secret = _env("MB_SECRET_KEY")
        ephemeral = False
        if not secret:
            secret = secrets.token_urlsafe(48)
            ephemeral = True
        env = _env("MB_ENV", "dev").lower()
        return cls(
            env=env,
            base_url=_env("MB_BASE_URL", "http://127.0.0.1:8080").rstrip("/"),
            data_dir=data_dir,
            db_path=Path(_env("MB_DB_PATH", str(data_dir / "moon-builder-cloud.sqlite"))),
            build_dir=Path(_env("MB_BUILD_DIR", str(data_dir / "builds"))),
            secret_key=secret,
            secret_key_ephemeral=ephemeral,
            cookie_secure=_bool("MB_COOKIE_SECURE", env == "prod"),
            session_days=_int("MB_SESSION_DAYS", 30),
            pbkdf2_iterations=_int("MB_PBKDF2_ITERATIONS", 260_000),
            signup_credits=_int("MB_SIGNUP_CREDITS", 5),
            signup_enabled=_bool("MB_SIGNUP_ENABLED", True),
            provider=_env("MB_PROVIDER", "mock").lower(),
            gateway_url=_env("MB_GATEWAY_URL", "https://oracle.moonnote.top/xingchi/v1/responses"),
            gateway_key=_env("MB_GATEWAY_KEY"),
            gateway_mode=_env("MB_GATEWAY_MODE", "").lower(),
            gateway_max_tokens=_int("MB_GATEWAY_MAX_TOKENS", 0),
            model_fallbacks=tuple(x.strip() for x in _env("MB_MODEL_FALLBACKS").split(",") if x.strip()),
            primary_models=tuple(x.strip() for x in _env("MB_PRIMARY_MODELS").split(",") if x.strip()),
            default_model=_env("MB_DEFAULT_MODEL"),
            fallback_order=tuple(x.strip() for x in _env("MB_FALLBACK_ORDER").split(",") if x.strip()),
            upstream2_url=_env("MB_UPSTREAM2_URL") or _env("JARVIS_BASE_URL"),
            upstream2_key=_env("MB_UPSTREAM2_KEY") or _env("JARVIS_API_KEY"),
            upstream2_models=tuple(x.strip() for x in _env("MB_UPSTREAM2_MODELS").split(",") if x.strip())
            or (("gpt-6-astra", "gpt-6.1-sol") if (_env("MB_UPSTREAM2_URL") or _env("JARVIS_BASE_URL")) else ()),
            upstream2_mode=_env("MB_UPSTREAM2_MODE", "").lower(),
            upstream2_reasoning=_env("MB_UPSTREAM2_REASONING", "low"),
            upstream3_url=_env("MB_UPSTREAM3_URL") or _env("NVIDIA_BASE_URL"),
            upstream3_key=_env("MB_UPSTREAM3_KEY") or _env("NVIDIA_API_KEY"),
            upstream3_models=tuple(x.strip() for x in _env("MB_UPSTREAM3_MODELS").split(",") if x.strip()),
            upstream3_mode=_env("MB_UPSTREAM3_MODE", "chat").lower(),
            upstream3_reasoning=_env("MB_UPSTREAM3_REASONING", ""),
            upstream4_url=_env("MB_UPSTREAM4_URL") or _env("OPENMINDS_BASE_URL"),
            upstream4_key=_env("MB_UPSTREAM4_KEY") or _env("OPENMINDS_API_KEY"),
            upstream4_models=tuple(x.strip() for x in _env("MB_UPSTREAM4_MODELS").split(",") if x.strip())
            or (("gpt-6.1-sol",) if (_env("MB_UPSTREAM4_URL") or _env("OPENMINDS_BASE_URL")) else ()),
            upstream4_mode=_env("MB_UPSTREAM4_MODE", "").lower(),
            upstream4_reasoning=_env("MB_UPSTREAM4_REASONING", "low"),
            extra_upstreams=_extra_upstreams(),
            sub2api_url=_env("MB_SUB2API_URL"),
            sub2api_key=_env("MB_SUB2API_KEY"),
            sub2api_models=tuple(x.strip() for x in _env("MB_SUB2API_MODELS").split(",") if x.strip()),
            sub2api_mode=_env("MB_SUB2API_MODE", "chat").lower(),
            sub2api_reasoning=_env("MB_SUB2API_REASONING", ""),
            sub2api2_url=_env("MB_SUB2API2_URL"),
            sub2api2_key=_env("MB_SUB2API2_KEY"),
            sub2api2_models=tuple(x.strip() for x in _env("MB_SUB2API2_MODELS").split(",") if x.strip())
            or (("gemini-helium-auto", MUSE_MODEL) if _env("MB_SUB2API2_URL") else ()),
            sub2api2_mode=_env("MB_SUB2API2_MODE", "chat").lower(),
            sub2api2_reasoning=_env("MB_SUB2API2_REASONING", ""),
            fast_route_primary_models=tuple(
                x.strip() for x in _env("MB_FAST_ROUTE_PRIMARY_MODELS").split(",") if x.strip()
            ) or FAST_ROUTE_PRIMARY_MODELS,
            fast_route_repair_model=_env("MB_FAST_ROUTE_REPAIR_MODEL", FAST_ROUTE_REPAIR_MODEL)
            or FAST_ROUTE_REPAIR_MODEL,
            fast_route_repair_attempts=_int("MB_FAST_ROUTE_REPAIR_ATTEMPTS", 3),
            fast_route_timeout=float(_env("MB_FAST_ROUTE_TIMEOUT", "240") or 240),
            fast_route_muse_timeout=float(_env("MB_FAST_ROUTE_MUSE_TIMEOUT", "300") or 300),
            ow_url=_env("MB_OW_URL"),
            ow_key=_env("MB_OW_KEY"),
            ow_models=tuple(x.strip() for x in _env("MB_OW_MODELS").split(",") if x.strip()),
            ow_mode=_env("MB_OW_MODE", "chat").lower(),
            ow_reasoning=_env("MB_OW_REASONING", ""),
            model=_env("MB_MODEL", "gpt-6.3-astra"),
            reasoning_effort=_env("MB_REASONING_EFFORT", "max"),
            generation_timeout=float(_env("MB_GENERATION_TIMEOUT", "600") or 600),
            pipeline_step_timeout=float(_env("MB_PIPELINE_STEP_TIMEOUT", "240") or 240),
            pipeline_architect_models=tuple(x.strip() for x in _env("MB_PIPELINE_ARCHITECT_MODELS").split(",")
                                            if x.strip()),
            pipeline_backend_models=tuple(x.strip() for x in _env("MB_PIPELINE_BACKEND_MODELS").split(",")
                                          if x.strip()),
            pipeline_backend_timeout=float(_env("MB_PIPELINE_BACKEND_TIMEOUT", "0") or 0),
            pipeline_frontend_models=tuple(x.strip() for x in _env("MB_PIPELINE_FRONTEND_MODELS").split(",")
                                          if x.strip()),
            pipeline_frontend_timeout=float(_env("MB_PIPELINE_FRONTEND_TIMEOUT", "0") or 0),
            agent_url=_env("MB_AGENT_URL") or _env("XINGCHI_BASE_URL"),
            agent_key=_env("MB_AGENT_KEY") or _env("XINGCHI_API_KEY"),
            agent_models=tuple(x.strip() for x in _env("MB_AGENT_MODELS").split(",") if x.strip())
            or (("gpt-6.1-sol", "gpt-6.3-astra") if (_env("MB_AGENT_URL") or _env("XINGCHI_BASE_URL")) else ()),
            agent_reasoning=_env("MB_AGENT_REASONING", "low"),
            agent_user_agent=_env("MB_AGENT_USER_AGENT", "codex_cli_rs/0.178.0-alpha.3 (Ubuntu 24.04; x86_64)"),
            agent_timeout=float(_env("MB_AGENT_TIMEOUT", "240") or 240),
            agent_budget=float(_env("MB_AGENT_BUDGET", "900") or 900),
            agent_max_turns=_int("MB_AGENT_MAX_TURNS", 10),
            agent_fallback_models=tuple(x.strip() for x in _env("MB_AGENT_FALLBACK_MODELS").split(",") if x.strip()),
            agent_last_resort_models=tuple(x.strip() for x in _env("MB_AGENT_LAST_RESORT_MODELS").split(",")
                                          if x.strip()),
            muse_bridge_token=_env("MB_MUSE_BRIDGE_TOKEN"),
            muse_bridge_timeout=float(_env("MB_MUSE_BRIDGE_TIMEOUT", "300") or 300),
            muse_bridge_online_window=float(_env("MB_MUSE_BRIDGE_ONLINE_WINDOW", "75") or 75),
            codex_owner_emails=tuple(x.strip().lower() for x in _env("MB_CODEX_OWNER_EMAILS").split(",") if x.strip()),
            max_concurrency=_int("MB_MAX_CONCURRENCY", 2),
            queue_wait=float(_env("MB_QUEUE_WAIT", "180") or 180),
            node_bin=_env("MB_NODE_BIN", "node"),
            runtime_dir=Path(_env("MB_RUNTIME_DIR", str(ROOT / "runtime"))),
            seed_demo=_bool("MB_SEED_DEMO", env != "prod"),
            allow_sandbox_payments=_bool("MB_ALLOW_SANDBOX_PAYMENTS", env != "prod"),
            trusted_proxies=tuple(x.strip() for x in _env("MB_TRUSTED_PROXIES", "127.0.0.1,::1").split(",") if x.strip()),
            admin_emails=tuple(x.strip().lower() for x in _env("MB_ADMIN_EMAILS").split(",") if x.strip()),
            stripe_secret_key=_env("MB_STRIPE_SECRET_KEY"),
            stripe_webhook_secret=_env("MB_STRIPE_WEBHOOK_SECRET"),
            toss_secret_key=_env("MB_TOSS_SECRET_KEY"),
            toss_webhook_secret=_env("MB_TOSS_WEBHOOK_SECRET"),
            mock_delay=float(_env("MB_MOCK_DELAY", "0.35") or 0),
            log_level=_env("MB_LOG_LEVEL", "info"),
            referral_enabled=_bool("MB_REFERRAL_ENABLED", True),
            referral_bonus_credits=_int("MB_REFERRAL_BONUS_CREDITS", 10),
            partner_rate=_int("MB_PARTNER_RATE", PARTNER_RATE_DEFAULT),
            payout_min_cents=_int("MB_PAYOUT_MIN_CENTS", PAYOUT_MIN_CENTS),
        )

    def plan(self, plan_id: str) -> dict:
        return PLANS.get(plan_id or "free", PLANS["free"])

    def default(self) -> str:
        """UI 기본 선택 모델 — 없으면 1번 업스트림의 첫 모델.

        2026-12-28 부터 게이트웨이 운영의 기본은 새 빠른 라우팅(FAST_ROUTE)이다.
        MB_DEFAULT_MODEL 로 multi-agent-team 같은 다른 모드를 명시하면 그대로 따른다.
        """
        name = (self.default_model or "").strip()
        if name in (MULTI_AGENT, FAST_ROUTE):
            return name
        if name and any(name in up.models for up in self.upstreams()):
            return name
        if not name and self.provider != "mock":
            return FAST_ROUTE
        return self.model

    def model_chain(self) -> list[str]:
        """1번 업스트림에서 시도할 모델 순서(중복 제거)."""
        names = list(self.primary_models) if self.primary_models else [self.model, *self.model_fallbacks]
        out: list[str] = []
        for name in names:
            name = (name or "").strip()
            if name and name not in out:
                out.append(name)
        return out

    def ordered_models(self, preferred: str = "") -> list[tuple["Upstream", str]]:
        """(업스트림, 모델) 시도 순서 — 고른 모델 → MB_FALLBACK_ORDER → 나머지."""
        pairs = [(up, name) for up in self.upstreams() for name in up.models]
        known = {name for _up, name in pairs}
        out: list[tuple[Upstream, str]] = []
        seen: set[str] = set()
        for name in ((preferred or "").strip(), *self.fallback_order):
            if not name or name in seen or name not in known:
                continue
            seen.add(name)
            out.extend(pair for pair in pairs if pair[1] == name)
        out.extend(pair for pair in pairs if pair[1] not in seen)
        return out

    def sub2api_upstreams(self) -> list["Upstream"]:
        """sub2api-lite 게이트웨이들(lite-1 → lite-2). 빠른 라우팅 풀링·일반 폴백이 함께 쓴다."""
        out: list["Upstream"] = []
        if self.sub2api_url and self.sub2api_key and self.sub2api_models:
            mode = self.sub2api_mode if self.sub2api_mode in ("chat", "responses") else (
                "chat" if is_chat_url(self.sub2api_url) else "responses")
            out.append(Upstream(url=self.sub2api_url, key=self.sub2api_key, mode=mode,
                                models=tuple(self.sub2api_models), reasoning=self.sub2api_reasoning))
        if self.sub2api2_url and self.sub2api2_key and self.sub2api2_models:
            mode2 = self.sub2api2_mode if self.sub2api2_mode in ("chat", "responses") else (
                "chat" if is_chat_url(self.sub2api2_url) else "responses")
            out.append(Upstream(url=self.sub2api2_url, key=self.sub2api2_key, mode=mode2,
                                models=tuple(self.sub2api2_models), reasoning=self.sub2api2_reasoning))
        return out

    def ow_upstream(self) -> "Upstream | None":
        """ow.moonnote.top 키리스 Gemini 게이트웨이 업스트림(설정 없으면 None)."""
        if not self.ow_url:
            return None
        ow_models = tuple(self.ow_models) or ("gemini-auto",)
        mode = self.ow_mode if self.ow_mode in ("chat", "responses") else (
            "chat" if is_chat_url(self.ow_url) else "responses")
        return Upstream(url=self.ow_url, key=self.ow_key, mode=mode,
                        models=ow_models, reasoning=self.ow_reasoning)

    def upstreams(self) -> list["Upstream"]:
        """호출 순서대로 업스트림 목록 — 1번(xinjianya chat) → 3번(NVIDIA) → 2번(jarvis)
        → 4번(openminds) → 5번 이후 추가 업스트림(extra_upstreams) → sub2api-lite 게이트웨이
        → sub2api-lite-2 → ow.moonnote.top 키리스 게이트웨이.

        비밀값은 환경변수(Render)에서만 읽는다. 코드에 하드코딩하지 않는다.
        """
        out: list[Upstream] = []
        if self.gateway_key and self.gateway_url:
            out.append(Upstream(url=self.gateway_url, key=self.gateway_key,
                                mode=self.resolved_gateway_mode(),
                                models=tuple(self.model_chain() or [self.model]),
                                reasoning=""))
        if self.upstream3_key and self.upstream3_url:
            mode3 = self.upstream3_mode if self.upstream3_mode in ("chat", "responses") else "chat"
            models3 = self.upstream3_models or ("nvidia/nemotron-3-ultra-550b-a55b",)
            out.append(Upstream(url=self.upstream3_url, key=self.upstream3_key, mode=mode3,
                                models=tuple(models3), reasoning=self.upstream3_reasoning))
        if self.upstream2_key and self.upstream2_url:
            # 두 번째 업스트림은 대개 /v1/responses 전용(jarvisai.to) — 베이스 URL이면 responses 로 본다.
            mode = self.upstream2_mode if self.upstream2_mode in ("chat", "responses") else (
                mode_for(self.upstream2_url, "responses"))
            models = self.upstream2_models or (self.model,)
            out.append(Upstream(url=self.upstream2_url, key=self.upstream2_key, mode=mode,
                                models=tuple(models), reasoning=self.upstream2_reasoning))
        if self.upstream4_key and self.upstream4_url:
            # 네 번째 업스트림(openminds.one) — 2번과 같은 모델 이름(gpt-6.1-sol)을 쓰는 폴백이라
            # 반드시 2번 뒤에 둔다. call_model 은 같은 이름이면 이 순서대로 이어서 시도한다.
            mode4 = self.upstream4_mode if self.upstream4_mode in ("chat", "responses") else (
                mode_for(self.upstream4_url, "responses"))
            models4 = self.upstream4_models or ("gpt-6.1-sol",)
            out.append(Upstream(url=self.upstream4_url, key=self.upstream4_key, mode=mode4,
                                models=tuple(models4), reasoning=self.upstream4_reasoning))
        seen = {(u.url, u.key, u.models) for u in out}
        for extra in self.extra_upstreams:
            if not (extra.url and extra.key and extra.models):
                continue
            ident = (extra.url, extra.key, extra.models)
            if ident in seen:
                continue
            seen.add(ident)
            out.append(extra)
        # sub2api-lite 게이트웨이들 — 기존 공익 업스트림이 모두 실패했을 때의 폴백이자,
        # 이 게이트웨이에만 있는 모델(gemini-helium-auto·BlockRun 등)과 muse-spark 의 첫 후보.
        for sub in self.sub2api_upstreams():
            ident = (sub.url, sub.key, sub.models)
            if ident in seen:
                continue
            seen.add(ident)
            out.append(sub)
        if self.ow_url:
            # ow.moonnote.top 키리스 Gemini 게이트웨이 — 키 없이도 등록한다(Authorization 헤더 생략).
            ow = self.ow_upstream()
            if ow is not None:
                out.append(ow)
        if self.muse_bridge_token:
            # 내장 muse-spark 워커 브리지 — 다른 업스트림이 모두 실패했을 때의 마지막 후보.
            # (온라인 워커가 0명이면 call_model 이 0초 만에 건너뛴다.)
            out.append(Upstream(url="muse-bridge://" + MUSE_MODEL, key=self.muse_bridge_token,
                                mode="muse", models=(MUSE_MODEL,), reasoning=""))
        if self.muse_bridge_token and self.codex_owner_emails:
            # 개인 전용 codex CLI 워커(codex-k12) — 소유자 이메일이 설정된 경우에만 모델을 등록한다.
            out.append(Upstream(url="muse-bridge://" + CODEX_MODEL, key=self.muse_bridge_token,
                                mode="muse", models=(CODEX_MODEL,), reasoning=""))
        return out

    def is_codex_owner(self, email: str | None) -> bool:
        """개인 전용 codex-k12 모델을 쓸 수 있는 계정인지."""
        address = (email or "").strip().lower()
        return bool(address) and address in self.codex_owner_emails

    def resolved_gateway_mode(self) -> str:
        """업스트림 API 모양 — MB_GATEWAY_MODE 가 없으면 URL 로 판별한다."""
        mode = (self.gateway_mode or "").strip().lower()
        if mode in ("chat", "responses"):
            return mode
        from .llm_chat import is_chat_url, mode_for

        return "chat" if is_chat_url(self.gateway_url) else "responses"

    def public(self) -> dict:
        """클라이언트에 내려도 되는 설정만."""
        models: list[dict] = []
        if self.provider != "mock":
            default_id = self.default()
            route_ids = ([FAST_ROUTE, MULTI_AGENT] if default_id == FAST_ROUTE
                         else [MULTI_AGENT, FAST_ROUTE])
            route_api = {FAST_ROUTE: "routing", MULTI_AGENT: "pipeline"}
            for route_id in route_ids:
                models.append({"id": route_id, "label": MODEL_LABELS.get(route_id, route_id),
                               "api": route_api[route_id], "credits": credit_base(route_id)})
            for upstream in self.upstreams():
                for name in upstream.models:
                    if name in PERSONAL_MODELS:
                        continue  # 개인 전용 모델은 공개 목록에 내리지 않는다
                    if any(m["id"] == name for m in models):
                        continue
                    models.append({"id": name, "label": MODEL_LABELS.get(name, name),
                                   "api": upstream.mode,
                                   "credits": 1 if self.provider == "mock" else credit_base(name)})
        return {
            "env": self.env,
            "baseUrl": self.base_url,
            "provider": self.provider,
            "signupEnabled": self.signup_enabled,
            "demo": self.seed_demo,
            "model": self.default(),
            "models": models,
            "creditRule": {"base": credit_base(self.default()), "tokenFree": CREDIT_TOKEN_FREE,
                           "tokenStep": CREDIT_TOKEN_STEP},
            "referral": {
                "enabled": self.referral_enabled,
                "bonusCredits": self.referral_bonus_credits,
                "rate": clamp_rate(self.partner_rate),
            },
        }

    def personal_models_for(self, user: dict | None) -> list[dict]:
        """로그인한 개인 소유자 계정에만 내려주는 모델 목록(codex-k12 등)."""
        if self.provider == "mock" or not user:
            return []
        if not self.is_codex_owner(user.get("email")):
            return []
        names = {name for upstream in self.upstreams() for name in upstream.models}
        out: list[dict] = []
        for name in PERSONAL_MODELS:
            if name in names:
                out.append({"id": name, "label": MODEL_LABELS.get(name, name), "api": "muse",
                            "credits": credit_base(name), "personal": True})
        return out


settings = Settings.from_env()


def clamp_rate(value: object, default: int = PARTNER_RATE_DEFAULT) -> int:
    """파트너 요율은 20~35% 사이 정수만 허용한다(설정·DB 값이 범위를 벗어나도 안전하게)."""
    try:
        rate = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return max(PARTNER_RATE_MIN, min(PARTNER_RATE_MAX, rate))

# 파생 값 — import 시점에 한 번 계산한다.
for _d in (settings.data_dir, settings.build_dir, settings.runtime_dir):
    _d.mkdir(parents=True, exist_ok=True)
