"""추천(Referral)·파트너(Affiliate) 프로그램.

합법적인 1단계 구조만 다룬다.
  · 추천 코드로 가입하면 추천인·피추천인에게 보너스 크레딧을 한 번만 준다(멱등).
  · 추천받은 회원이 유료 결제를 하면 **직접 추천인**에게만 결제액의 요율만큼 커미션이 쌓인다.
  · 커미션은 인보이스 1건당 1건(멱등)이고, 정산은 요청 → 관리자 지급/반려로 끝난다.

하위 추천의 추천(2단계 이상)에는 어떤 수당도 지급하지 않는다. 가입비를 받지 않으므로
재화 없는 모집 수당 구조도 아니다.
"""
from __future__ import annotations

import re
import sqlite3

from fastapi import APIRouter, Request

from . import billing, db, deps, http
from .auth import read_fields
from .config import (PARTNER_RATE_MAX, PARTNER_RATE_MIN, PARTNER_RATE_STEPS,
                     clamp_rate, settings)

router = APIRouter(prefix="/api/partner", tags=["partner"])
admin_router = APIRouter(prefix="/api/admin", tags=["admin"])
public_router = APIRouter(prefix="/api/public", tags=["public"])

CODE_RE = re.compile(r"^[A-Z0-9]{4,16}$")
ACCOUNT_RE = re.compile(r"^[0-9][0-9\- ]{5,29}$")
STATUSES = ("pending", "paid", "rejected")


# ── 코드·표시 도우미 ──────────────────────────────────────────────────────

def normalize_code(value: object) -> str:
    return str(value or "").strip().upper()


def resolve_code(code: object, exclude_user_id: str | None = None) -> dict | None:
    """코드가 유효한(활성) 회원의 것이고 자기 자신이 아니면 그 회원을 돌려준다."""
    text = normalize_code(code)
    if not CODE_RE.match(text):
        return None
    row = db.q1("SELECT * FROM users WHERE referral_code = ?", (text,))
    if not row or row.get("status") != "active":
        return None
    if exclude_user_id and row["id"] == exclude_user_id:
        return None
    return row


def referral_link(code: str) -> str:
    return f"{settings.base_url}/?ref={code}" if code else settings.base_url


def mask_email(email: str | None) -> str:
    local, _, domain = (email or "").partition("@")
    if not local:
        return "—"
    shown = local[:2] if len(local) > 2 else local[:1]
    return f"{shown}***@{domain}" if domain else f"{shown}***"


def mask_account(number: str | None) -> str:
    digits = re.sub(r"[^0-9]", "", number or "")
    if len(digits) <= 4:
        return "****"
    return f"{digits[:3]}-****-{digits[-4:]}"


def _int(value: object, default: int = 0) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


# ── 적립·지급 계산 ────────────────────────────────────────────────────────

def totals(user_id: str) -> dict:
    earned = _int((db.q1("SELECT COALESCE(SUM(amount_cents), 0) AS n FROM commissions "
                         "WHERE referrer_id = ?", (user_id,)) or {"n": 0})["n"])
    pending = _int((db.q1("SELECT COALESCE(SUM(amount_cents), 0) AS n FROM payout_requests "
                          "WHERE user_id = ? AND status = 'pending'", (user_id,)) or {"n": 0})["n"])
    paid = _int((db.q1("SELECT COALESCE(SUM(amount_cents), 0) AS n FROM payout_requests "
                       "WHERE user_id = ? AND status = 'paid'", (user_id,)) or {"n": 0})["n"])
    return {"earnedCents": earned, "pendingRequestCents": pending, "paidOutCents": paid,
            "availableCents": max(0, earned - pending - paid)}


def rate_for(user: dict) -> int:
    return clamp_rate(user.get("partner_rate"), clamp_rate(settings.partner_rate))


def _ledger_bonus(user_id: str, referral_id: str, credits: int, note: str) -> int:
    """추천 보너스 크레딧. 같은 추천 건으로는 두 번 지급하지 않는다(멱등).

    호출자의 쓰기 트랜잭션 안에서 실행된다.
    """
    if credits <= 0:
        return 0
    if db.q1("SELECT 1 FROM credit_ledger WHERE user_id = ? AND kind = 'referral_bonus' "
             "AND ref_type = 'referral' AND ref_id = ? LIMIT 1", (user_id, referral_id)):
        return 0
    row = db.q1("SELECT credits FROM users WHERE id = ?", (user_id,))
    if not row:
        return 0
    balance = _int(row["credits"])
    billing._post_credits(user_id, balance, credits, "referral_bonus", "referral", referral_id, note)
    return credits


def register_referral(referrer: dict, referee: dict, code: str) -> dict | None:
    """가입 트랜잭션 안에서 추천 관계를 만들고 양쪽에 보너스를 지급한다."""
    if not settings.referral_enabled or referrer["id"] == referee["id"]:
        return None
    if db.q1("SELECT 1 FROM referrals WHERE referee_id = ?", (referee["id"],)):
        return None
    bonus = max(0, settings.referral_bonus_credits)
    rid = db.new_id("ref")
    db.insert("referrals", {
        "id": rid, "referrer_id": referrer["id"], "referee_id": referee["id"],
        "code": normalize_code(code), "bonus_credits": bonus, "created_at": db.now_ms(),
    })
    _ledger_bonus(referrer["id"], rid, bonus, f"초대 보너스 · {mask_email(referee.get('email'))} 가입")
    _ledger_bonus(referee["id"], rid, bonus, "초대 코드 보너스")
    return {"id": rid, "bonusCredits": bonus, "referrer": mask_email(referrer.get("email"))}


def award_commission(referee_id: str, invoice_id: str, base_cents: int) -> dict | None:
    """유료 결제가 확정된 뒤 호출한다. 직접 추천인에게만, 인보이스당 한 번 적립한다."""
    if not settings.referral_enabled or base_cents <= 0:
        return None
    referral = db.q1("SELECT * FROM referrals WHERE referee_id = ?", (referee_id,))
    if not referral:
        return None
    with db.tx():
        if db.q1("SELECT 1 FROM commissions WHERE invoice_id = ?", (invoice_id,)):
            return None
        referrer = db.q1("SELECT * FROM users WHERE id = ?", (referral["referrer_id"],))
        if not referrer or referrer.get("status") != "active":
            return None
        rate = rate_for(referrer)
        amount = base_cents * rate // 100
        if amount <= 0:
            return None
        cid, now = db.new_id("com"), db.now_ms()
        try:
            db.insert("commissions", {
                "id": cid, "referrer_id": referrer["id"], "referee_id": referee_id,
                "invoice_id": invoice_id, "base_cents": base_cents, "rate": rate,
                "amount_cents": amount, "created_at": now,
            })
        except sqlite3.IntegrityError:  # 동시 웹훅 재전송
            return None
        if not referral.get("converted_at"):
            db.update("referrals", referral["id"], {"converted_at": now, "first_invoice": invoice_id})
        db.audit(referrer["id"], "partner.commission", "invoice", invoice_id,
                 meta={"referee": referee_id, "baseCents": base_cents, "rate": rate, "amountCents": amount})
    return {"id": cid, "amountCents": amount, "rate": rate}


# ── 파트너 화면 API ───────────────────────────────────────────────────────

def ensure_code(user: dict) -> str:
    """추천 코드가 없는 계정(초기 데이터·시드)에 한 번 발급한다."""
    code = user.get("referral_code") or ""
    if code:
        return code
    with db.tx():
        row = db.q1("SELECT referral_code FROM users WHERE id = ?", (user["id"],))
        code = (row or {}).get("referral_code") or ""
        if not code:
            code = db.new_referral_code()
            db.update("users", user["id"], {"referral_code": code})
    user["referral_code"] = code
    return code


def summary_for(user: dict) -> dict:
    totals_ = totals(user["id"])
    joined = _int((db.q1("SELECT COUNT(*) AS n FROM referrals WHERE referrer_id = ?",
                         (user["id"],)) or {"n": 0})["n"])
    converted = _int((db.q1("SELECT COUNT(*) AS n FROM referrals WHERE referrer_id = ? "
                            "AND converted_at IS NOT NULL", (user["id"],)) or {"n": 0})["n"])
    referrals = db.q(
        "SELECT r.id, r.created_at, r.converted_at, u.email, u.name, "
        "  (SELECT COALESCE(SUM(c.amount_cents), 0) FROM commissions c "
        "   WHERE c.referrer_id = r.referrer_id AND c.referee_id = r.referee_id) AS paid_cents "
        "FROM referrals r JOIN users u ON u.id = r.referee_id "
        "WHERE r.referrer_id = ? ORDER BY r.created_at DESC LIMIT 50", (user["id"],))
    commissions = db.q(
        "SELECT c.id, c.base_cents, c.rate, c.amount_cents, c.created_at, c.referee_id, "
        "       u.email AS referee_email, i.number AS invoice_number "
        "FROM commissions c LEFT JOIN users u ON u.id = c.referee_id "
        "LEFT JOIN invoices i ON i.id = c.invoice_id "
        "WHERE c.referrer_id = ? ORDER BY c.created_at DESC, c.rowid DESC LIMIT 50", (user["id"],))
    payouts = db.q(
        "SELECT id, amount_cents, bank, account_number, holder, status, reason, created_at, reviewed_at "
        "FROM payout_requests WHERE user_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 30", (user["id"],))
    code = ensure_code(user)
    return {
        "partner": {
            "code": code,
            "link": referral_link(code),
            "rate": rate_for(user),
            "rateSteps": list(PARTNER_RATE_STEPS),
            "joined": joined,
            "converted": converted,
            "currency": "USD",
            "minPayoutCents": settings.payout_min_cents,
            "enabled": settings.referral_enabled,
            "bonusCredits": settings.referral_bonus_credits,
            **totals_,
        },
        "referrals": [{
            "id": r["id"], "name": r["name"] or "", "email": mask_email(r["email"]),
            "joinedAt": r["created_at"], "convertedAt": r["converted_at"],
            "paidCents": _int(r["paid_cents"]),
        } for r in referrals],
        "commissions": [{
            "id": c["id"], "referee": mask_email(c["referee_email"]),
            "invoice": c["invoice_number"], "baseCents": _int(c["base_cents"]),
            "rate": _int(c["rate"]), "amountCents": _int(c["amount_cents"]),
            "createdAt": c["created_at"],
        } for c in commissions],
        "payouts": [{
            "id": p["id"], "amountCents": _int(p["amount_cents"]), "bank": p["bank"],
            "accountMasked": mask_account(p["account_number"]), "holder": p["holder"],
            "status": p["status"], "reason": p["reason"], "createdAt": p["created_at"],
            "reviewedAt": p["reviewed_at"],
        } for p in payouts],
    }


@router.get("/summary")
def summary(request: Request):
    return summary_for(deps.require_user(request))


@router.post("/payout")
async def request_payout(request: Request):
    user = deps.require_user(request)
    if problem := deps.csrf_problem(request):
        return problem
    if not settings.referral_enabled:
        return http.error(403, "partner_disabled", "파트너 프로그램을 운영하지 않습니다.")
    if http.retry_after(f"payout:{user['id']}", 10, 3600):
        return http.error(429, "rate_limited", "정산 요청이 너무 잦습니다. 잠시 뒤 다시 시도해 주세요.")
    data = await read_fields(request)
    if db.q1("SELECT 1 FROM payout_requests WHERE user_id = ? AND status = 'pending'", (user["id"],)):
        return http.error(409, "payout_pending", "이미 처리 중인 정산 요청이 있습니다.")
    amount = data.get("amountCents")
    if isinstance(amount, bool) or not isinstance(amount, int):
        return http.error(422, "invalid_amount", "요청 금액을 숫자로 입력해 주세요.")
    available = totals(user["id"])["availableCents"]
    if amount < settings.payout_min_cents:
        return http.error(422, "amount_too_small",
                          f"최소 {settings.payout_min_cents // 100}달러부터 정산을 요청할 수 있습니다.")
    if amount > available:
        return http.error(422, "amount_too_large",
                          "정산 가능 금액보다 큰 금액입니다.", availableCents=available)
    bank = str(data.get("bank") or "").strip()
    holder = str(data.get("holder") or "").strip()
    account = str(data.get("accountNumber") or "").strip()
    if not 2 <= len(bank) <= 40:
        return http.error(422, "invalid_bank", "은행 이름을 2~40자로 입력해 주세요.")
    if not 1 <= len(holder) <= 40:
        return http.error(422, "invalid_holder", "예금주를 1~40자로 입력해 주세요.")
    if not ACCOUNT_RE.match(account):
        return http.error(422, "invalid_account", "계좌번호를 숫자와 - 로 입력해 주세요.")
    row = {"id": db.new_id("pay"), "user_id": user["id"], "amount_cents": amount,
           "bank": bank[:40], "account_number": account[:40], "holder": holder[:40],
           "status": "pending", "created_at": db.now_ms()}
    try:
        with db.tx():
            db.insert("payout_requests", row)
            db.audit(user["id"], "partner.payout.request", "payout", row["id"],
                     http.client_ip(request), {"amountCents": amount})
    except sqlite3.IntegrityError:
        return http.error(409, "payout_pending", "이미 처리 중인 정산 요청이 있습니다.")
    return {"payout": {"id": row["id"], "amountCents": amount, "bank": bank,
                       "accountMasked": mask_account(account), "holder": holder,
                       "status": "pending", "createdAt": row["created_at"]},
            "partner": totals(user["id"])}


# ── 가입 화면용 코드 확인(공개) ───────────────────────────────────────────

@public_router.get("/referral")
def check_referral(request: Request, code: str = ""):
    if http.retry_after(f"refcheck:{http.client_ip(request)}", 60, 600):
        return http.error(429, "rate_limited", "요청이 너무 많습니다. 잠시 뒤 다시 시도해 주세요.")
    if not settings.referral_enabled:
        return {"valid": False, "bonusCredits": 0, "rate": 0}
    referrer = resolve_code(code)
    name = (referrer or {}).get("name") or ""
    return {"valid": bool(referrer),
            "name": (name[:1] + "○○") if name else "",
            "bonusCredits": settings.referral_bonus_credits if referrer else 0,
            "rate": clamp_rate((referrer or {}).get("partner_rate")) if referrer else 0}


# ── 어드민: 파트너·정산 관리 ──────────────────────────────────────────────

def _guard(request: Request) -> tuple[dict | None, object | None]:
    try:
        user = deps.require_admin(request)
    except deps.AuthError as exc:
        return None, exc.response
    if request.method not in deps.SAFE_METHODS:
        if problem := deps.csrf_problem(request):
            return None, problem
    return user, None


@admin_router.get("/partners")
def list_partners(request: Request, q: str = "", limit: int = 50):
    _admin, problem = _guard(request)
    if problem:
        return problem
    limit = max(1, min(limit, 200))
    term = q.strip()[:60]
    where, params = "", []
    if term:
        where = "WHERE (u.email LIKE ? OR u.name LIKE ? OR u.referral_code LIKE ?)"
        like = f"%{term}%"
        params = [like, like, like]
    else:
        where = ("WHERE EXISTS (SELECT 1 FROM referrals r WHERE r.referrer_id = u.id) "
                 "OR EXISTS (SELECT 1 FROM commissions c WHERE c.referrer_id = u.id)")
    rows = db.q(
        "SELECT u.id, u.email, u.name, u.plan, u.status, u.referral_code, u.partner_rate, u.created_at, "
        "  (SELECT COUNT(*) FROM referrals r WHERE r.referrer_id = u.id) AS joined, "
        "  (SELECT COUNT(*) FROM referrals r WHERE r.referrer_id = u.id AND r.converted_at IS NOT NULL) AS converted, "
        "  (SELECT COALESCE(SUM(c.amount_cents), 0) FROM commissions c WHERE c.referrer_id = u.id) AS earned, "
        "  (SELECT COALESCE(SUM(p.amount_cents), 0) FROM payout_requests p "
        "   WHERE p.user_id = u.id AND p.status = 'pending') AS pending_request, "
        "  (SELECT COALESCE(SUM(p.amount_cents), 0) FROM payout_requests p "
        "   WHERE p.user_id = u.id AND p.status = 'paid') AS paid_out "
        "FROM users u " + where + " ORDER BY earned DESC, joined DESC, u.created_at DESC LIMIT ?",
        (*params, limit))
    items = []
    for r in rows:
        earned, pending_request, paid_out = _int(r["earned"]), _int(r["pending_request"]), _int(r["paid_out"])
        items.append({
            "user": {"id": r["id"], "email": r["email"], "name": r["name"], "plan": r["plan"],
                     "status": r["status"], "createdAt": r["created_at"]},
            "code": r["referral_code"], "rate": clamp_rate(r["partner_rate"]),
            "joined": _int(r["joined"]), "converted": _int(r["converted"]),
            "earnedCents": earned, "paidOutCents": paid_out,
            "availableCents": max(0, earned - pending_request - paid_out),
        })
    return {"items": items, "rateRange": [PARTNER_RATE_MIN, PARTNER_RATE_MAX],
            "rateSteps": list(PARTNER_RATE_STEPS)}


@admin_router.patch("/partners/{user_id}")
async def patch_partner(user_id: str, request: Request):
    admin, problem = _guard(request)
    if problem:
        return problem
    target = db.q1("SELECT * FROM users WHERE id = ?", (user_id,))
    if not target:
        return http.error(404, "not_found", "사용자를 찾을 수 없습니다.")
    try:
        body = await request.json()
    except (ValueError, RecursionError):
        body = {}
    rate = (body or {}).get("rate")
    if isinstance(rate, bool) or not isinstance(rate, int) or not PARTNER_RATE_MIN <= rate <= PARTNER_RATE_MAX:
        return http.error(422, "invalid_rate",
                          f"파트너 요율은 {PARTNER_RATE_MIN}~{PARTNER_RATE_MAX}% 사이 정수여야 합니다.")
    with db.tx():
        db.update("users", user_id, {"partner_rate": rate, "updated_at": db.now_ms()})
        db.audit(admin["id"], "admin.partner.rate", "user", user_id, http.client_ip(request),
                 {"from": target.get("partner_rate"), "to": rate})
    return {"user": {"id": user_id}, "rate": rate}


@admin_router.get("/payouts")
def list_payouts(request: Request, status: str = "", limit: int = 60):
    _admin, problem = _guard(request)
    if problem:
        return problem
    limit = max(1, min(limit, 200))
    status = status if status in STATUSES else ""
    rows = db.q(
        "SELECT p.*, u.email, u.name FROM payout_requests p JOIN users u ON u.id = p.user_id "
        "WHERE (? = '' OR p.status = ?) ORDER BY p.created_at DESC, p.rowid DESC LIMIT ?",
        (status, status, limit))
    return {"items": [{
        "id": r["id"], "amountCents": _int(r["amount_cents"]), "bank": r["bank"],
        "accountNumber": r["account_number"], "accountMasked": mask_account(r["account_number"]),
        "holder": r["holder"], "status": r["status"], "reason": r["reason"],
        "createdAt": r["created_at"], "reviewedAt": r["reviewed_at"],
        "user": {"id": r["user_id"], "email": r["email"], "name": r["name"]},
    } for r in rows]}


@admin_router.patch("/payouts/{payout_id}")
async def patch_payout(payout_id: str, request: Request):
    admin, problem = _guard(request)
    if problem:
        return problem
    row = db.q1("SELECT * FROM payout_requests WHERE id = ?", (payout_id,))
    if not row:
        return http.error(404, "not_found", "정산 요청을 찾을 수 없습니다.")
    try:
        body = await request.json()
    except (ValueError, RecursionError):
        body = {}
    status = (body or {}).get("status")
    if status not in ("paid", "rejected"):
        return http.error(422, "invalid_status", "정산 상태는 paid 또는 rejected 로만 바꿀 수 있습니다.")
    if row["status"] != "pending":
        return http.error(409, "already_reviewed", "이미 처리한 정산 요청입니다.")
    reason = str((body or {}).get("reason") or "").strip()[:200] or None
    with db.tx():
        if not db.x("UPDATE payout_requests SET status = ?, reason = ?, reviewed_at = ?, reviewed_by = ? "
                    "WHERE id = ? AND status = 'pending'",
                    (status, reason, db.now_ms(), admin["id"], payout_id)):
            return http.error(409, "already_reviewed", "이미 처리한 정산 요청입니다.")
        db.audit(admin["id"], f"admin.payout.{status}", "payout", payout_id, http.client_ip(request),
                 {"userId": row["user_id"], "amountCents": row["amount_cents"], "reason": reason})
    return {"payout": {"id": payout_id, "status": status, "reason": reason}}
