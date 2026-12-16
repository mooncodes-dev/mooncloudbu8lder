"""크레딧 원자성·환불 멱등·SSE·Stripe 웹훅."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from concurrent.futures import ThreadPoolExecutor

from conftest import Api, create_project


def test_atomic_charge_under_concurrency(new_user):
    from server.app import billing, db
    user = new_user(credits=5)
    uid = user.user["id"]

    def spend(_):
        ok, balance = billing.charge_credits(uid, 1, "generation", "test", f"ref-{_}", "동시 차감")
        return ok, balance

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(spend, range(10)))
    assert sum(1 for ok, _ in results if ok) == 5
    assert db.q1("SELECT credits FROM users WHERE id = ?", (uid,))["credits"] == 0
    rows = db.q("SELECT * FROM credit_ledger WHERE user_id = ? AND kind = 'generation'", (uid,))
    assert len(rows) == 5
    assert all(row["balance_after"] >= 0 for row in rows)
    assert sorted(row["balance_after"] for row in rows) == [0, 1, 2, 3, 4]


def test_refund_is_idempotent(new_user):
    from server.app import billing, db
    user = new_user(credits=1)
    uid = user.user["id"]
    ok, _ = billing.charge_credits(uid, 1, "generation", "job", "job_x", "생성")
    assert ok
    assert billing.refund_credits(uid, 1, "job", "job_x", "실패 환불") is True
    assert billing.refund_credits(uid, 1, "job", "job_x", "중복 환불") is False
    assert db.q1("SELECT credits FROM users WHERE id = ?", (uid,))["credits"] == 1


def test_charge_never_goes_negative(new_user):
    from server.app import billing, db
    user = new_user(credits=1)
    uid = user.user["id"]
    assert billing.charge_credits(uid, 2, "generation", "x", "y", "")[0] is False
    assert db.q1("SELECT credits FROM users WHERE id = ?", (uid,))["credits"] == 1
    assert db.q("SELECT * FROM credit_ledger WHERE user_id = ? AND delta < 0", (uid,)) == []


def test_sse_reports_progress_and_completion(new_user):
    user = new_user()
    res = user.post("/api/projects", json={"prompt": "SSE 진행률 앱", "name": "진행률"})
    assert res.status_code == 201
    job_id = res.json()["jobId"]
    events = []
    with user.client.stream("GET", f"/api/jobs/{job_id}/events") as response:
        assert response.status_code == 200
        for line in response.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
            if events and events[-1]["status"] in ("done", "error", "canceled"):
                break
    assert events
    assert events[-1]["status"] == "done"
    assert any(event["stage"] in ("compiling", "validating", "parsing") for event in events)
    assert events[-1]["progress"] == 100


def test_stripe_webhook_signature_and_settlement(new_user, monkeypatch):
    from server.app import db
    from server.app.config import settings

    user = new_user()
    cid = user.post("/api/billing/checkout", json={"plan": "pro"}).json()["id"]
    db.update("checkout_sessions", cid, {"provider": "stripe", "meta_json": json.dumps({"provider_ref": "cs_test_1"})})

    secret = "whsec_test_secret"
    monkeypatch.setattr(settings, "stripe_webhook_secret", secret)
    event = {
        "type": "checkout.session.completed",
        "data": {"object": {"id": "cs_test_1", "metadata": {"checkoutId": cid}, "amount_total": 1900,
                            "currency": "usd", "payment_status": "paid", "paid": True}},
    }
    body = json.dumps(event).encode()
    stamp = int(time.time())
    signature = hmac.new(secret.encode(), f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()

    bad = user.client.post("/api/billing/webhook/stripe", content=body,
                           headers={"Stripe-Signature": f"t={stamp},v1=deadbeef"})
    assert bad.status_code == 400
    good = user.client.post("/api/billing/webhook/stripe", content=body,
                            headers={"Stripe-Signature": f"t={stamp},v1={signature}"})
    assert good.status_code == 200 and good.json()["received"] is True
    me = user.get("/api/billing/me").json()
    assert me["user"]["plan"] == "pro" and me["credits"] == 105
    assert me["invoices"][0]["provider"] == "stripe"
    # 재전송해도 인보이스는 하나
    again = user.client.post("/api/billing/webhook/stripe", content=body,
                             headers={"Stripe-Signature": f"t={stamp},v1={signature}"})
    assert again.status_code == 200
    assert len(user.get("/api/billing/invoices").json()["items"]) == 1


def test_expired_stripe_signature_rejected(new_user, monkeypatch):
    from server.app.config import settings
    user = new_user()
    monkeypatch.setattr(settings, "stripe_webhook_secret", "whsec_test_secret")
    body = b'{"type":"checkout.session.completed","data":{"object":{}}}'
    stamp = int(time.time()) - 4000
    signature = hmac.new(b"whsec_test_secret", f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()
    res = user.client.post("/api/billing/webhook/stripe", content=body,
                           headers={"Stripe-Signature": f"t={stamp},v1={signature}"})
    assert res.status_code == 400


def test_plan_expiry_returns_to_free_limits(new_user):
    from server.app import db, deps
    user = new_user(plan="pro")
    db.update("users", user.user["id"], {"plan_renews_at": db.now_ms() - 1000})
    fresh = db.q1("SELECT * FROM users WHERE id = ?", (user.user["id"],))
    assert deps.effective_plan(fresh) == "free"
    assert deps.limits_for(fresh)["apps"] == 2


def test_model_credit_tiers():
    from server.app.config import credit_base, credit_estimate, credit_token_extra

    assert credit_base("gemini-3.5-flash") == 1
    assert credit_base("gemini-3.1-pro") == 2
    assert credit_base("gemini-3.1-pro-enhanced") == 3
    assert credit_base("gpt-6-astra") == 3
    # 4,000토큰까지 포함, 초과 40,000토큰마다 +1(기존 요율의 0.1배)
    assert [credit_token_extra(n) for n in (0, 3_999, 4_000, 4_001, 43_000, 44_000, 44_001, 84_001)] == [0, 0, 0, 1, 1, 1, 2, 3]
    plan = credit_estimate("gpt-6-astra", total_tokens=36_074)
    assert (plan["base"], plan["extra"], plan["total"]) == (3, 1, 4)
    plan = credit_estimate("gemini-3.1-pro", total_tokens=9_000)
    assert (plan["base"], plan["extra"], plan["total"]) == (2, 1, 3)
    guessed = credit_estimate("gemini-3.5-flash", prompt_chars=0, output_chars=0)
    assert guessed["estimated"] is True and guessed["total"] == 1


def test_settle_tokens_charges_overage(new_user, monkeypatch):
    from server.app import billing, db, generation
    from server.app.config import settings

    monkeypatch.setattr(settings, "provider", "gateway")
    user = new_user(credits=8)
    uid = user.user["id"]
    billing.charge_credits(uid, 3, "generation", "project", "prj_x", "gpt-6-astra · 기본 3크레딧")
    db.insert("jobs", {"id": "job_settle", "project_id": "prj_x", "user_id": uid, "kind": "create",
                       "status": "running", "stage": "compiling", "credits_charged": 3,
                       "provider": "gateway", "model": "gpt-6-astra", "created_at": db.now_ms()})
    job = db.q1("SELECT * FROM jobs WHERE id = ?", ("job_settle",))
    result = generation.settle_tokens(job, {"usage": {"total_tokens": 45_000}},
                                      [{"path": "src/App.tsx", "content": "x" * 500}], "프롬프트")
    assert result["base"] == 3 and result["extra"] == 2 and result["total"] == 5
    assert result["totalCharged"] == 5
    assert db.q1("SELECT credits FROM users WHERE id = ?", (uid,))["credits"] == 3
    rows = db.q("SELECT * FROM credit_ledger WHERE user_id = ? AND kind = 'generation_tokens'", (uid,))
    assert len(rows) == 1 and "gpt-6-astra" in rows[0]["note"] and "토큰" in rows[0]["note"]
    assert "40,000토큰마다 +1" in rows[0]["note"]
    assert db.q1("SELECT credits_charged FROM jobs WHERE id = ?", ("job_settle",))["credits_charged"] == 5


def test_settle_tokens_no_extra_for_small_usage(new_user, monkeypatch):
    from server.app import db, generation
    from server.app.config import settings

    monkeypatch.setattr(settings, "provider", "gateway")
    user = new_user(credits=5)
    uid = user.user["id"]
    db.insert("jobs", {"id": "job_small", "project_id": "prj_x", "user_id": uid, "kind": "create",
                       "status": "running", "stage": "compiling", "credits_charged": 1,
                       "provider": "gateway", "model": "gemini-3.5-flash", "created_at": db.now_ms()})
    job = db.q1("SELECT * FROM jobs WHERE id = ?", ("job_small",))
    result = generation.settle_tokens(job, {"usage": {"total_tokens": 1_200}}, [], "p")
    assert result["extra"] == 0 and result["totalCharged"] == 1
    assert db.q("SELECT * FROM credit_ledger WHERE user_id = ? AND kind = 'generation_tokens'", (uid,)) == []
