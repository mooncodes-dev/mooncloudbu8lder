"""요금제, 크레딧 원장, 결제 세션과 결제사 웹훅."""
from __future__ import annotations

import base64
import calendar
import hmac
import json
import logging
import re
import secrets
from datetime import datetime, timezone
from html import escape

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from . import db, deps, http
from .auth import read_fields
from .config import PAID_PLANS, PLAN_ORDER, PLANS, settings

router = APIRouter(prefix="/api/billing")
TOSS_API = "https://api.tosspayments.com/v1/payments"
log = logging.getLogger("moon-builder-cloud.billing")


def _post_credits(user_id, balance, delta, kind, ref_type, ref_id, note) -> int:
    """호출자의 쓰기 트랜잭션에서 잔액과 원장에 같은 증감분을 반영한다."""
    now, after = db.now_ms(), balance + delta
    db.update("users", user_id, {"credits": after, "updated_at": now})
    db.insert("credit_ledger", {
        "id": db.new_id("led"), "user_id": user_id, "kind": kind, "delta": delta,
        "balance_after": after, "ref_type": ref_type, "ref_id": ref_id, "note": note, "created_at": now,
    })
    return after


def charge_credits(user_id, amount, kind, ref_type=None, ref_id=None, note=None) -> tuple[bool, int]:
    balance = 0
    try:
        with db.tx() as conn:
            row = db.q1("SELECT credits FROM users WHERE id = ?", (user_id,))
            balance = row["credits"] if row else 0
            if type(amount) is not int or amount <= 0 or balance < amount:
                return False, balance
            # 외부 트랜잭션에 합류해도 원장 기록 실패 시 차감까지 되돌린다.
            conn.execute("SAVEPOINT charge")
            try:
                after = _post_credits(user_id, balance, -amount, kind, ref_type, ref_id, note)
            except Exception:
                conn.execute("ROLLBACK TO charge")
                raise
            finally:
                conn.execute("RELEASE charge")
            return True, after
    except Exception:
        return False, balance


def refund_credits(user_id, amount, ref_type, ref_id, note=None) -> bool:
    with db.tx():
        if type(amount) is not int or amount <= 0 or db.q1(
            "SELECT 1 FROM credit_ledger WHERE user_id = ? AND kind = 'refund' "
            "AND ref_type IS ? AND ref_id IS ? LIMIT 1", (user_id, ref_type, ref_id)
        ):
            return False
        row = db.q1("SELECT credits FROM users WHERE id = ?", (user_id,))
        if not row:
            return False
        _post_credits(user_id, row["credits"], amount, "refund", ref_type, ref_id, note)
        return True


def grant_credits(user_id, amount, kind, ref_type=None, ref_id=None, note=None) -> int:
    with db.tx():
        row = db.q1("SELECT credits FROM users WHERE id = ?", (user_id,))
        if not row:
            return 0
        if type(amount) is not int or amount <= 0:
            return row["credits"]
        return _post_credits(user_id, row["credits"], amount, kind, ref_type, ref_id, note)


def _ledger(uid, limit):
    return db.q(
        "SELECT id, kind, delta, balance_after AS balanceAfter, ref_type AS refType, ref_id AS refId, "
        "note, created_at AS createdAt FROM credit_ledger WHERE user_id = ? "
        "ORDER BY created_at DESC, rowid DESC LIMIT ?", (uid, limit))


def _invoice(row):
    return {
        "id": row["id"], "number": row["number"], "provider": row["provider"], "plan": row["plan"],
        "status": row["status"], "amountCents": row["amount_cents"], "currency": row["currency"],
        "periodStart": row["period_start"], "periodEnd": row["period_end"], "receiptUrl": row["receipt_url"],
        "createdAt": row["created_at"], "paidAt": row["paid_at"],
    }


def _invoices(uid, limit=-1):
    rows = db.q("SELECT * FROM invoices WHERE user_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (uid, limit))
    return [_invoice(row) for row in rows]


@router.get("/plans")
def plans():
    return {"items": [PLANS[key] for key in PLAN_ORDER]}


@router.get("/me")
def me(request: Request):
    user = deps.require_user(request)
    uid, plan = user["id"], user["plan"]
    invoices = _invoices(uid, 20)
    end = next((i["periodEnd"] for i in invoices if i["plan"] == plan and i["status"] == "paid"), None)
    effective = deps.effective_plan(user)
    return {
        "user": deps.user_public(user), "plan": settings.plan(effective), "credits": user["credits"],
        "limits": deps.limits_for(user), "ledger": _ledger(uid, 30), "invoices": invoices,
        "subscription": {"plan": effective, "renewsAt": user.get("plan_renews_at") or end,
                         "active": effective in PAID_PLANS},
    }


@router.get("/ledger")
def ledger(request: Request, limit: int = 50):
    return {"items": _ledger(deps.require_user(request)["id"], max(1, min(limit, 200)))}


@router.get("/invoices")
def invoices(request: Request):
    return {"items": _invoices(deps.require_user(request)["id"])}


@router.get("/receipts/{id}", response_class=HTMLResponse)
def receipt(id: str, request: Request):
    user = deps.require_user(request)
    row = db.q1("SELECT i.*, u.email FROM invoices i JOIN users u ON u.id = i.user_id "
                "WHERE i.id = ? AND (i.user_id = ? OR ? = 'admin')", (id, user["id"], user["role"]))
    if not row:
        return http.error(404, "not_found", "영수증을 찾을 수 없습니다.")
    number, cents = escape(row["number"]), row["amount_cents"]
    date = datetime.fromtimestamp((row["paid_at"] or row["created_at"]) / 1000, timezone.utc)
    return HTMLResponse(f"""<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>영수증 {number}</title>
<style>body{{max-width:34rem;margin:8vh auto;padding:1.5rem;color:#111110;font:16px/1.65 system-ui;
overflow-wrap:anywhere;font-variant-numeric:tabular-nums}}b{{color:#1f5c48}}
hr{{border:0;border-top:1px solid #e4e1d8}}</style>
<main><b>Moon Builder Cloud</b><h1>결제 영수증</h1><p>{number} · {date:%Y-%m-%d %H:%M} UTC</p>
<p>{escape(row["email"])}</p><hr><p>{escape(settings.plan(row["plan"])["name"])} 요금제
· {escape(row["provider"])} · {escape(row["status"])}</p>
<h2>{escape(row["currency"])} {cents // 100:,}.{cents % 100:02d}</h2></main></html>""",
                        headers={"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"})


def _invoice_number(year):
    prefix = f"MB-{year}-"
    seq = db.q1("SELECT COUNT(*) AS n FROM invoices WHERE number LIKE ?", (prefix + "%",))["n"] + 1
    for _ in range(32):
        number = f"{prefix}{seq:06d}"
        if seq <= 999999 and not db.q1("SELECT 1 FROM invoices WHERE number = ?", (number,)):
            return number
        seq = 1 + secrets.randbelow(999999)
    raise RuntimeError("인보이스 번호를 발급할 수 없습니다.")


def _not_found():
    return http.error(404, "not_found", "결제 세션을 찾을 수 없습니다.")


def _expired():
    return http.error(410, "checkout_expired", "결제 시간이 만료되었습니다. 다시 시작해 주세요.")


def apply_paid_checkout(checkout_id, provider_ref=None):
    """결제사 확인 또는 샌드박스 검증 후 호출한다. 재전송은 기존 인보이스를 반환한다."""
    newly_paid = None
    with db.tx():
        row = db.q1("SELECT * FROM checkout_sessions WHERE id = ?", (checkout_id,))
        if not row:
            return _not_found()
        uid, plan, now = row["user_id"], PLANS[row["plan"]], db.now_ms()
        user = db.q1("SELECT * FROM users WHERE id = ?", (uid,))
        if not user:
            return _not_found()
        if row["status"] == "paid":
            invoice = db.q1("SELECT * FROM invoices WHERE id = ? AND user_id = ?", (row["invoice_id"], uid))
            if not invoice:
                return _not_found()
        else:
            # 결제사에서 이미 승인한 거래는 웹훅이 늦게 도착해도 반영한다.
            if row["status"] != "open" or (row["provider"] == "sandbox" and now >= row["expires_at"]):
                return _expired()
            start = datetime.fromtimestamp(now / 1000, timezone.utc)
            year, month = start.year + start.month // 12, start.month % 12 + 1
            end = start.replace(year=year, month=month, day=min(start.day, calendar.monthrange(year, month)[1]))
            iid = db.new_id("inv")
            invoice = {
                "id": iid, "number": _invoice_number(start.year), "user_id": uid, "provider": row["provider"],
                "provider_ref": provider_ref or checkout_id, "plan": plan["id"], "status": "paid",
                "amount_cents": row["amount_cents"], "currency": row["currency"], "period_start": now,
                "period_end": int(end.timestamp() * 1000), "receipt_url": f"/api/billing/receipts/{iid}",
                "created_at": now, "paid_at": now,
            }
            db.insert("invoices", invoice)
            db.update("checkout_sessions", checkout_id, {"status": "paid", "completed_at": now, "invoice_id": iid})
            db.update("users", uid, {"plan": plan["id"], "plan_renews_at": int(end.timestamp() * 1000)})
            old, monthly = user["credits"], plan["credits"]
            delta = min(old + monthly, 2 * monthly) - old
            user["credits"] = _post_credits(uid, old, delta, "purchase", "invoice", iid, f'{plan["name"]} 요금제 결제')
            user["plan"] = plan["id"]
            user["plan_renews_at"] = int(end.timestamp() * 1000)
            db.audit(uid, "billing.paid", "invoice", iid,
                     meta={"checkoutId": checkout_id, "plan": plan["id"], "provider": row["provider"]})
            newly_paid = (uid, iid, int(row["amount_cents"]))
        result = {"invoice": _invoice(invoice), "plan": plan, "credits": user["credits"],
                  "user": deps.user_public(user)}
    if newly_paid:
        # 파트너 커미션은 결제 트랜잭션이 확정된 뒤에 적립한다(실패해도 결제는 유지).
        from . import referrals  # 순환 import 방지

        try:
            referrals.award_commission(*newly_paid)
        except Exception:  # noqa: BLE001 - 커미션 적립 실패로 결제를 되돌리지 않는다.
            log.exception("partner commission failed for invoice %s", newly_paid[1])
    return result


def _unconfigured():
    return http.error(503, "provider_not_configured", "결제 서비스가 설정되지 않았습니다.")


def _provider_error():
    return http.error(502, "provider_error", "결제사에서 결제를 확인할 수 없습니다. 잠시 후 다시 시도해 주세요.")


async def _provider_request(url, *, lookup=False, **kwargs):
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await (client.get(url, **kwargs) if lookup else client.post(url, **kwargs))
            if response.is_success:
                data = response.json()
                if isinstance(data, dict):
                    return data
    except (ValueError, httpx.HTTPError, RecursionError):
        pass
    return {}


async def create_stripe_session(session_row, plan):
    cid, base = session_row["id"], settings.base_url
    result = await _provider_request("https://api.stripe.com/v1/checkout/sessions", headers={
        "Authorization": f"Bearer {settings.stripe_secret_key}", "Idempotency-Key": cid,
    }, data={
        "mode": "payment", "metadata[checkoutId]": cid, "line_items[0][quantity]": "1",
        "line_items[0][price_data][currency]": "usd",
        "line_items[0][price_data][unit_amount]": str(session_row["amount_cents"]),
        "line_items[0][price_data][product_data][name]": f'Moon Builder Cloud {plan["name"]}',
        "invoice_creation[enabled]": "true", "invoice_creation[invoice_data][metadata][checkoutId]": cid,
        "success_url": f"{base}/app/billing?checkout=success&session_id={{CHECKOUT_SESSION_ID}}",
        "cancel_url": f"{base}/app/billing?checkout=cancel",
        "expires_at": str(session_row["expires_at"] // 1000 + 5),  # Stripe의 최소 30분과 전송 지연
    })
    return {"provider_ref": result.get("id"), "url": result.get("url")}


async def create_toss_payment(session_row, plan):
    cid, base = session_row["id"], settings.base_url
    result = await _provider_request(TOSS_API, auth=(settings.toss_secret_key, ""),
                                     headers={"Idempotency-Key": cid}, json={
        "method": "CARD", "amount": session_row["amount_cents"] * 14, "currency": "KRW",
        "orderId": cid, "orderName": f'Moon Builder Cloud {plan["name"]}',
        "successUrl": f"{base}/api/billing/toss/confirm", "failUrl": f"{base}/app/billing?checkout=cancel",
    })
    checkout = result.get("checkout")
    return {"provider_ref": result.get("paymentKey"), "url": checkout.get("url") if isinstance(checkout, dict) else None}


@router.post("/checkout")
async def checkout(request: Request):
    user = deps.require_user(request)
    if problem := deps.csrf_problem(request):
        return problem
    data = await read_fields(request)
    key, provider = data.get("plan"), data.get("provider", "sandbox")
    if key not in PAID_PLANS:
        return http.error(422, "invalid_plan", "유료 요금제를 선택해 주세요.")
    if provider not in ("sandbox", "stripe", "toss"):
        return http.error(422, "invalid_provider", "지원하지 않는 결제 수단입니다.")
    if provider == "sandbox" and not settings.allow_sandbox_payments:
        return http.error(503, "sandbox_disabled", "운영 환경에서는 테스트 결제를 사용할 수 없습니다.",
                          hint="Stripe 또는 Toss 결제 키를 설정해 주세요.")
    if key == user["plan"]:
        return http.error(409, "already_on_plan", "이미 사용 중인 요금제입니다.")
    if (provider == "stripe" and not settings.stripe_secret_key) or (provider == "toss" and not settings.toss_secret_key):
        return _unconfigured()
    cid, now, plan = db.new_id("chk"), db.now_ms(), PLANS[key]
    row = {"id": cid, "user_id": user["id"], "plan": key, "provider": provider,
           "amount_cents": plan["priceCents"], "currency": "USD", "status": "open",
           "created_at": now, "expires_at": now + 1_800_000, "meta_json": "{}"}
    db.insert("checkout_sessions", row)
    url = f"/checkout/{cid}"
    if provider != "sandbox":
        create = create_stripe_session if provider == "stripe" else create_toss_payment
        meta = await create(row, plan)
        url = meta.get("url")
        if not isinstance(url, str) or not url.startswith("https://") or not _reference(meta.get("provider_ref")):
            db.update("checkout_sessions", cid, {"status": "failed"})
            return _provider_error()
        db.update("checkout_sessions", cid, {"meta_json": json.dumps(meta)})
    return {"id": cid, "url": url, "provider": provider, "amountCents": row["amount_cents"], "currency": "USD"}


def _owned(cid, user):
    return db.q1("SELECT * FROM checkout_sessions WHERE id = ? AND user_id = ?", (cid, user["id"]))


@router.get("/checkout/{id}")
def get_checkout(id: str, request: Request):
    user = deps.require_user(request)
    row = _owned(id, user)
    if not row:
        return _not_found()
    status = "expired" if row["status"] == "open" and db.now_ms() >= row["expires_at"] else row["status"]
    session = {"id": id, "plan": row["plan"], "provider": row["provider"], "status": status,
               "amountCents": row["amount_cents"], "currency": row["currency"], "createdAt": row["created_at"],
               "expiresAt": row["expires_at"], "completedAt": row["completed_at"], "invoiceId": row["invoice_id"]}
    return {"session": session, "plan": PLANS[row["plan"]], "email": user["email"], "status": status}


def _card_problem(data):
    number = re.sub(r"[ -]", "", str(data.get("cardNumber", "")))
    if not re.fullmatch(r"[0-9]{13,19}", number) or len(set(number)) == 1:
        return http.error(422, "invalid_card", "카드 번호를 확인해 주세요.")
    digits = [int(d) for d in reversed(number)]
    checksum = sum(digits[::2]) + sum(2 * d - (9 if d >= 5 else 0) for d in digits[1::2])
    if checksum % 10:
        return http.error(422, "invalid_card", "카드 번호를 확인해 주세요.")
    month, year = str(data.get("expMonth")), str(data.get("expYear"))
    now = datetime.now(timezone.utc)
    if (not re.fullmatch(r"0?[1-9]|1[0-2]", month) or not re.fullmatch(r"[0-9]{2}(?:[0-9]{2})?", year)
            or (int(year) + (2000 if len(year) == 2 else 0), int(month)) < (now.year, now.month)):
        return http.error(422, "invalid_expiry", "카드 유효 기간을 확인해 주세요.")
    if not re.fullmatch(r"[0-9]{3,4}", str(data.get("cvc"))):
        return http.error(422, "invalid_cvc", "카드 보안 코드를 확인해 주세요.")
    if number == "4000000000000002":
        return http.error(402, "card_declined", "카드 승인이 거절되었습니다.")


@router.post("/checkout/{id}/pay")
async def pay(id: str, request: Request):
    user = deps.require_user(request)
    if problem := deps.csrf_problem(request):
        return problem
    row = _owned(id, user)
    if not row:
        return _not_found()
    if row["provider"] != "sandbox":
        return http.error(409, "invalid_provider", "결제사 페이지에서 결제해 주세요.")
    if not settings.allow_sandbox_payments:
        return http.error(503, "sandbox_disabled", "운영 환경에서는 테스트 결제를 사용할 수 없습니다.")
    if row["status"] != "paid":
        if db.now_ms() >= row["expires_at"]:
            return _expired()
        if problem := _card_problem(await read_fields(request)):
            return problem
    return apply_paid_checkout(id)


def _reference(value):
    return value if isinstance(value, str) and value.isascii() and 0 < len(value) <= 255 else None


def _bad_signature():
    return http.error(400, "invalid_signature", "웹훅 서명이 올바르지 않습니다.")


def _stripe_valid(raw, header, secret):
    fields = [part.strip().partition("=") for part in header.split(",")]
    t = next((v for k, _, v in fields if k == "t"), "")
    if not re.fullmatch(r"[0-9]{1,12}", t) or abs(db.now_ms() // 1000 - int(t)) > 300:
        return False
    digest = hmac.digest(secret.encode(), t.encode() + b"." + raw, "sha256").hex().encode()
    return any(hmac.compare_digest(digest, v.encode()) for k, _, v in fields if k == "v1")


@router.post("/webhook/stripe")
async def stripe_webhook(request: Request):
    secret = settings.stripe_webhook_secret
    if not secret:
        return _unconfigured()
    if not _stripe_valid(await request.body(), request.headers.get("stripe-signature", ""), secret):
        return _bad_signature()
    event = await read_fields(request)
    kind, data = event.get("type"), event.get("data")
    obj = data.get("object") if isinstance(data, dict) else None
    if not kind or not isinstance(obj, dict):
        return http.error(400, "invalid_event", "웹훅 형식을 확인해 주세요.")
    if kind in ("checkout.session.completed", "checkout.session.async_payment_succeeded", "invoice.paid"):
        meta, ref = obj.get("metadata"), _reference(obj.get("id"))
        cid = _reference(meta.get("checkoutId")) if isinstance(meta, dict) else None
        row = db.q1("SELECT * FROM checkout_sessions WHERE provider = 'stripe' AND "
                    "(id = ? OR (? IS NULL AND json_extract(meta_json, '$.provider_ref') = ?)) LIMIT 1",
                    (cid, cid, ref))
        if row:
            expected = json.loads(row["meta_json"] or "{}").get("provider_ref")
            invoice = kind == "invoice.paid"
            amount = obj.get("amount_paid" if invoice else "amount_total")
            if (amount == row["amount_cents"] and obj.get("currency") == "usd"
                    and obj.get("payment_status") == "paid" and obj.get("paid", True) is True
                    and (invoice or not expected or expected == ref)):
                apply_paid_checkout(row["id"], expected or ref)
    return {"received": True}


def _toss_valid(raw, headers, secret):
    signature = headers.get("tosspayments-webhook-signature", "")
    if signature:
        stamp = headers.get("tosspayments-webhook-transmission-time", "")
        try:
            ts = datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
        except (ValueError, OverflowError, OSError):
            return False
        if abs(db.now_ms() / 1000 - ts) > 300:
            return False
        mac = hmac.digest(secret.encode(), raw + b":" + stamp.encode(), "sha256")
        expected = b"v1:" + base64.b64encode(mac)
        return any(hmac.compare_digest(expected, s.strip().encode()) for s in signature.split(","))
    signature = headers.get("toss-signature") or headers.get("x-toss-signature", "")
    digest = hmac.digest(secret.encode(), raw, "sha256").hex().encode()
    return hmac.compare_digest(digest, signature.removeprefix("sha256=").encode())


async def _settle_toss(row, data, *, signed=False):
    cid, amount = row["id"], row["amount_cents"] * 14
    key = _reference(data.get("paymentKey"))
    if not key or key != json.loads(row["meta_json"] or "{}").get("provider_ref"):
        return _not_found()
    if row["status"] == "paid":
        return None
    if str(data.get("totalAmount", data.get("amount", amount))) != str(amount):
        return http.error(400, "invalid_amount", "결제 금액이 일치하지 않습니다.")
    auth = (settings.toss_secret_key, "")
    if data.get("status") != "DONE":
        if db.now_ms() >= row["expires_at"]:
            return _expired()
        data = await _provider_request(TOSS_API + "/confirm", auth=auth, headers={"Idempotency-Key": "confirm-" + cid},
                                       json={"paymentKey": key, "orderId": cid, "amount": amount})
    elif not signed:
        # 서명 없는 알림은 결제사가 직접 반환한 주문 내역으로 검증한다.
        data = await _provider_request(f"{TOSS_API}/orders/{cid}", auth=auth, lookup=True)
    if (data.get("status") != "DONE" or data.get("orderId") != cid or data.get("paymentKey") != key
            or data.get("totalAmount") != amount or data.get("currency", "KRW") != "KRW"):
        return _provider_error()
    result = apply_paid_checkout(cid, key)
    return None if isinstance(result, dict) else result


@router.get("/toss/confirm")
async def toss_confirm(request: Request):
    user = deps.require_user(request)
    data = request.query_params
    row = _owned(data.get("orderId"), user)
    if not row or row["provider"] != "toss":
        return _not_found()
    if not settings.toss_secret_key:
        return _unconfigured()
    if problem := await _settle_toss(row, {"paymentKey": data.get("paymentKey"), "amount": data.get("amount")}):
        return problem
    return RedirectResponse("/app/billing?checkout=success", status_code=303, headers={"Referrer-Policy": "no-referrer"})


@router.post("/webhook/toss")
async def toss_webhook(request: Request):
    secret = settings.toss_webhook_secret
    if not settings.toss_secret_key and not secret:
        return _unconfigured()
    if secret and not _toss_valid(await request.body(), request.headers, secret):
        return _bad_signature()
    event = await read_fields(request)
    data = event.get("data", event)
    if not event or not isinstance(data, dict):
        return http.error(400, "invalid_event", "웹훅 형식을 확인해 주세요.")
    if (event.get("eventType") in (None, "PAYMENT_STATUS_CHANGED", "PAYMENT_CONFIRMED", "PAYMENT_CONFIRM")
            and data.get("status") in (None, "DONE", "IN_PROGRESS")):
        row = db.q1("SELECT * FROM checkout_sessions WHERE id = ? AND provider = 'toss'",
                    (_reference(data.get("orderId")),))
        if row:
            if data.get("status") != "DONE" and not settings.toss_secret_key:
                return _unconfigured()
            if problem := await _settle_toss(row, data, signed=bool(secret)):
                return problem
    return {"received": True}
