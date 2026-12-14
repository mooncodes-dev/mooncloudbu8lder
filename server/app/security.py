"""Moon Builder Cloud — 비밀번호·세션 토큰·CSRF.

비밀 값은 여기서만 다룬다. 비밀번호 원문과 세션 토큰 원문은 DB에 저장하지 않는다.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets

from .config import settings

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
PASSWORD_ALPHABET = re.compile(r"[A-Za-z]")
PASSWORD_DIGIT = re.compile(r"[0-9]")


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def email_problem(email: str) -> str | None:
    e = normalize_email(email)
    if not e or len(e) > 254 or not EMAIL_RE.match(e):
        return "올바른 이메일 주소를 입력해 주세요."
    return None


def password_problem(password: str) -> str | None:
    pw = password or ""
    if len(pw) < 8:
        return "비밀번호는 8자 이상이어야 합니다."
    if len(pw) > 200:
        return "비밀번호가 너무 깁니다."
    if not PASSWORD_ALPHABET.search(pw) or not PASSWORD_DIGIT.search(pw):
        return "비밀번호에는 영문과 숫자가 각각 하나 이상 필요합니다."
    if pw.lower() in {"password1", "qwerty123", "12345678a", "moonbuilder1"}:
        return "너무 흔한 비밀번호입니다. 다른 값을 사용해 주세요."
    return None


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def hash_password(password: str, iterations: int | None = None) -> str:
    rounds = iterations or settings.pbkdf2_iterations
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
    return f"pbkdf2_sha256${rounds}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algo, rounds_text, salt_text, hash_text = (encoded or "").split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        rounds = int(rounds_text)
        if rounds < 1_000 or rounds > 2_000_000:
            return False
        digest = hashlib.pbkdf2_hmac("sha256", (password or "").encode("utf-8"), _unb64(salt_text), rounds)
        return hmac.compare_digest(digest, _unb64(hash_text))
    except (ValueError, TypeError):
        return False


def new_token() -> tuple[str, str]:
    """(원문 토큰, DB 저장용 sha256 hex)."""
    raw = secrets.token_urlsafe(32)
    return raw, token_hash(raw)


def token_hash(token: str) -> str:
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


def new_csrf() -> str:
    return secrets.token_urlsafe(24)


def same(a: str, b: str) -> bool:
    return hmac.compare_digest((a or "").encode("utf-8"), (b or "").encode("utf-8"))


def signed(value: str) -> str:
    return hmac.new(settings.secret_key.encode("utf-8"), value.encode("utf-8"), hashlib.sha256).hexdigest()


def verify_signed(value: str, signature: str) -> bool:
    return same(signed(value), signature or "")
