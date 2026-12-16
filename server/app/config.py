"""Moon Builder Cloud — 환경설정과 요금제 상수.

모든 경로·비밀·모델 설정은 환경변수에서 온다. 비밀 값은 이 모듈 밖으로 나가지 않는다.
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # projects/moon-builder-cloud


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
PLAN_ORDER = ("free", "pro", "studio")
PAID_PLANS = ("pro", "studio")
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
    model: str = "gpt-6.3-astra"
    model_fallbacks: tuple[str, ...] = ()
    reasoning_effort: str = "max"
    generation_timeout: float = 600.0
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
            model=_env("MB_MODEL", "gpt-6.3-astra"),
            reasoning_effort=_env("MB_REASONING_EFFORT", "max"),
            generation_timeout=float(_env("MB_GENERATION_TIMEOUT", "600") or 600),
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

    def model_chain(self) -> list[str]:
        """기본 모델 → 대체 모델 순서(중복 제거)."""
        out: list[str] = []
        for name in (self.model, *self.model_fallbacks):
            name = (name or "").strip()
            if name and name not in out:
                out.append(name)
        return out

    def resolved_gateway_mode(self) -> str:
        """업스트림 API 모양 — MB_GATEWAY_MODE 가 없으면 URL 로 판별한다."""
        mode = (self.gateway_mode or "").strip().lower()
        if mode in ("chat", "responses"):
            return mode
        from .llm_chat import is_chat_url

        return "chat" if is_chat_url(self.gateway_url) else "responses"

    def public(self) -> dict:
        """클라이언트에 내려도 되는 설정만."""
        return {
            "env": self.env,
            "baseUrl": self.base_url,
            "provider": self.provider,
            "signupEnabled": self.signup_enabled,
            "demo": self.seed_demo,
            "model": self.model,
            "referral": {
                "enabled": self.referral_enabled,
                "bonusCredits": self.referral_bonus_credits,
                "rate": clamp_rate(self.partner_rate),
            },
        }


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
