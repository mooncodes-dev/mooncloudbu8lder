"""추천·파트너(1단계) — 보너스 크레딧, 결제 커미션, 정산, 부정 방지."""
from __future__ import annotations

import uuid

from conftest import PASSWORD
from fastapi.testclient import TestClient

from server.app import db, referrals
from server.app.config import settings
from server.app.generation import build_path
from server.app.main import app


def _email(prefix: str = "ref") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"


class Session:
    """가입 응답의 Bearer 토큰으로 요청하는 독립 세션(쿠키 충돌 없음)."""

    def __init__(self, client: TestClient, data: dict):
        self.client = client
        self.token = data["token"]
        self.user = data["user"]
        self.headers = {"Authorization": f"Bearer {self.token}"}

    def get(self, path):
        return self.client.get(path, headers=self.headers)

    def post(self, path, json=None):
        return self.client.post(path, json=json, headers=self.headers)

    def patch(self, path, json=None):
        return self.client.patch(path, json=json, headers=self.headers)

    def close(self):
        self.client.close()


def signup(ref: str | None = None, email: str | None = None, name: str = "초대받은사람") -> Session:
    client = TestClient(app)
    body = {"email": email or _email(), "name": name, "password": PASSWORD}
    if ref:
        body["ref"] = ref
    res = client.post("/api/auth/signup", json=body)
    assert res.status_code == 201, res.text
    return Session(client, res.json())


def code_of(session: Session) -> str:
    res = session.get("/api/partner/summary")
    assert res.status_code == 200, res.text
    return res.json()["partner"]["code"]


def pay(session: Session, plan: str = "pro") -> dict:
    checkout = session.post("/api/billing/checkout", json={"plan": plan, "provider": "sandbox"})
    assert checkout.status_code == 200, checkout.text
    cid = checkout.json()["id"]
    res = session.post(f"/api/billing/checkout/{cid}/pay", json={
        "cardNumber": "4242 4242 4242 4242", "expMonth": "12", "expYear": "2032", "cvc": "123",
    })
    assert res.status_code == 200, res.text
    return res.json()


# ── 코드·가입 보너스 ──────────────────────────────────────────────────────

def test_signup_issues_unique_referral_code(new_user):
    first = new_user()
    code = code_of(first)
    summary = first.get("/api/partner/summary").json()
    second = new_user()
    other = code_of(second)
    assert len(code) == 8 and code.isalnum() and code == code.upper()
    assert code != other
    assert summary["partner"]["link"].endswith(f"/?ref={code}")
    assert summary["partner"]["rate"] == 25
    assert summary["partner"]["joined"] == 0
    assert summary["partner"]["availableCents"] == 0


def test_referral_signup_grants_both_bonuses(new_user):
    inviter = new_user()
    code = code_of(inviter)
    invitee = signup(code)
    try:
        assert invitee.user["credits"] == 15  # 가입 5 + 추천 10
        assert invitee.user["referralCode"] and invitee.user["referralCode"] != code
        me = invitee.get("/api/billing/me").json()
        assert me["credits"] == 15
        assert "referral_bonus" in [row["kind"] for row in me["ledger"]]

        inviter_me = inviter.get("/api/billing/me").json()
        assert inviter_me["credits"] == 15
        bonus = [row for row in inviter_me["ledger"] if row["kind"] == "referral_bonus"]
        assert len(bonus) == 1 and bonus[0]["delta"] == 10

        summary = inviter.get("/api/partner/summary").json()
        assert summary["partner"]["joined"] == 1 and summary["partner"]["converted"] == 0
        assert summary["referrals"][0]["email"].endswith("@example.com")
        assert "***" in summary["referrals"][0]["email"]  # 피추천인 이메일은 마스킹
        assert summary["referrals"][0]["convertedAt"] is None
    finally:
        invitee.close()


def test_referral_bonus_is_idempotent(new_user):
    inviter = new_user()
    invitee = signup(code_of(inviter))
    try:
        inviter_row = db.q1("SELECT * FROM users WHERE id = ?", (inviter.user["id"],))
        referee_row = db.q1("SELECT * FROM users WHERE id = ?", (invitee.user["id"],))
        assert referrals.register_referral(inviter_row, referee_row, "AGAIN123") is None
        assert db.q1("SELECT credits FROM users WHERE id = ?", (inviter.user["id"],))["credits"] == 15
        assert db.q1("SELECT credits FROM users WHERE id = ?", (invitee.user["id"],))["credits"] == 15
        assert db.q1("SELECT COUNT(*) AS n FROM referrals")["n"] == 1
    finally:
        invitee.close()


def test_invalid_code_is_ignored(new_user):
    before = new_user()
    invitee = signup("ZZZZ9999")
    try:
        assert invitee.user["credits"] == 5
        assert invitee.get("/api/partner/summary").json()["partner"]["joined"] == 0
        assert before.get("/api/partner/summary").json()["partner"]["joined"] == 0
        assert db.q1("SELECT COUNT(*) AS n FROM referrals")["n"] == 0
        assert db.q1("SELECT referred_by FROM users WHERE id = ?", (invitee.user["id"],))["referred_by"] is None
    finally:
        invitee.close()


def test_self_referral_and_suspended_referrer_are_blocked(new_user):
    user = new_user()
    code = code_of(user)
    row = db.q1("SELECT * FROM users WHERE id = ?", (user.user["id"],))
    assert referrals.resolve_code(code, exclude_user_id=user.user["id"]) is None
    assert referrals.register_referral(row, row, code) is None

    db.update("users", user.user["id"], {"status": "suspended"})
    assert referrals.resolve_code(code) is None
    assert db.q1("SELECT COUNT(*) AS n FROM referrals")["n"] == 0


def test_referral_code_check_endpoint_is_public(new_user, client):
    user = new_user()
    code = code_of(user)
    ok = client.get(f"/api/public/referral?code={code.lower()}").json()
    assert ok["valid"] is True and ok["bonusCredits"] == 10 and ok["name"].endswith("○○")
    bad = client.get("/api/public/referral?code=NOPE1234").json()
    assert bad["valid"] is False and bad["bonusCredits"] == 0


# ── 결제 커미션 ───────────────────────────────────────────────────────────

def test_paid_checkout_creates_commission_for_referrer(new_user):
    inviter = new_user()
    invitee = signup(code_of(inviter))
    try:
        pay(invitee, "pro")
        summary = inviter.get("/api/partner/summary").json()
        assert summary["partner"]["converted"] == 1
        assert summary["partner"]["earnedCents"] == 475  # $19 × 25%
        assert summary["partner"]["availableCents"] == 475
        assert summary["commissions"][0]["rate"] == 25 and summary["commissions"][0]["baseCents"] == 1900
        assert summary["referrals"][0]["convertedAt"] and summary["referrals"][0]["paidCents"] == 475

        # 같은 인보이스로 다시 적립되지 않는다.
        invoice_id = db.q1("SELECT id FROM invoices ORDER BY created_at DESC LIMIT 1")["id"]
        assert referrals.award_commission(invitee.user["id"], invoice_id, 1900) is None
        assert db.q1("SELECT COUNT(*) AS n FROM commissions")["n"] == 1

        # 상위 요금제로 또 결제하면 그 결제액에도 요율이 적용된다.
        pay(invitee, "studio")
        summary = inviter.get("/api/partner/summary").json()
        assert summary["partner"]["earnedCents"] == 475 + 1225  # $49 × 25%
        assert len(summary["commissions"]) == 2
    finally:
        invitee.close()


def test_no_referral_means_no_commission(new_user):
    user = new_user()
    pay(user, "pro")
    assert db.q1("SELECT COUNT(*) AS n FROM commissions")["n"] == 0


def test_only_direct_referrer_is_paid(new_user):
    top = new_user()
    middle = signup(code_of(top))  # top → middle
    leaf = signup(code_of(middle))  # middle → leaf (2단계)
    try:
        pay(leaf, "pro")
        middle_summary = middle.get("/api/partner/summary").json()
        top_summary = top.get("/api/partner/summary").json()
        assert middle_summary["partner"]["earnedCents"] == 475
        assert top_summary["partner"]["earnedCents"] == 0
        assert top_summary["partner"]["joined"] == 1  # 초대 가입은 잡히지만 커미션은 없다
    finally:
        middle.close()
        leaf.close()


def test_admin_rate_change_applies_to_later_commissions(new_user, admin_user):
    inviter = new_user()
    invited = signup(code_of(inviter))
    try:
        res = admin_user.patch(f"/api/admin/partners/{inviter.user['id']}", json={"rate": 30})
        assert res.status_code == 200, res.text
        assert res.json()["rate"] == 30
        pay(invited, "pro")
        summary = inviter.get("/api/partner/summary").json()
        assert summary["partner"]["rate"] == 30
        assert summary["commissions"][0]["rate"] == 30 and summary["commissions"][0]["amountCents"] == 570
    finally:
        invited.close()


def test_admin_rate_bounds_and_permissions(new_user, admin_user):
    user = new_user()
    for rate in (19, 40, "high", True):
        res = admin_user.patch(f"/api/admin/partners/{user.user['id']}", json={"rate": rate})
        assert res.status_code == 422, (rate, res.text)
    assert admin_user.patch(f"/api/admin/partners/{user.user['id']}", json={"rate": 35}).status_code == 200
    assert user.patch(f"/api/admin/partners/{user.user['id']}", json={"rate": 25}).status_code == 403
    assert user.get("/api/admin/partners").status_code == 403
    assert user.get("/api/admin/payouts").status_code == 403


# ── 정산 ─────────────────────────────────────────────────────────────────

def _earn(inviter, amount_plan: str = "pro") -> dict:
    invitee = signup(code_of(inviter))
    pay(invitee, amount_plan)
    return invitee


PAYOUT = {"bank": "국민은행", "accountNumber": "123-456-789012", "holder": "회문"}


def test_payout_request_validates_amount_and_details(new_user, monkeypatch):
    monkeypatch.setattr(settings, "payout_min_cents", 100)
    inviter = new_user()
    invitee = _earn(inviter)  # $4.75
    try:
        too_big = inviter.post("/api/partner/payout", json={**PAYOUT, "amountCents": 10_000})
        assert too_big.status_code == 422 and too_big.json()["error"]["code"] == "amount_too_large"
        assert inviter.post("/api/partner/payout", json={**PAYOUT, "amountCents": "400"}).status_code == 422
        assert inviter.post("/api/partner/payout",
                            json={**PAYOUT, "amountCents": 400, "bank": ""}).status_code == 422
        assert inviter.post("/api/partner/payout",
                            json={**PAYOUT, "amountCents": 400, "accountNumber": "12"}).status_code == 422
        assert inviter.post("/api/partner/payout",
                            json={**PAYOUT, "amountCents": 400, "holder": ""}).status_code == 422
        assert db.q1("SELECT COUNT(*) AS n FROM payout_requests")["n"] == 0
        db.x("DELETE FROM rate_events")
        too_small = inviter.post("/api/partner/payout", json={**PAYOUT, "amountCents": 50})
        assert too_small.status_code == 422 and too_small.json()["error"]["code"] == "amount_too_small"
    finally:
        invitee.close()


def test_payout_flow_request_pay_and_locks(new_user, admin_user, monkeypatch):
    monkeypatch.setattr(settings, "payout_min_cents", 100)
    inviter = new_user()
    invitee = _earn(inviter)
    try:
        res = inviter.post("/api/partner/payout", json={**PAYOUT, "amountCents": 400})
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["payout"]["status"] == "pending" and body["payout"]["accountMasked"].endswith("9012")
        assert body["partner"]["availableCents"] == 75 and body["partner"]["pendingRequestCents"] == 400

        again = inviter.post("/api/partner/payout", json={**PAYOUT, "amountCents": 75})
        assert again.status_code == 409 and again.json()["error"]["code"] == "payout_pending"

        listing = admin_user.get("/api/admin/payouts?status=pending").json()["items"]
        assert len(listing) == 1 and listing[0]["accountNumber"] == "123-456-789012"
        payout_id = listing[0]["id"]

        paid = admin_user.patch(f"/api/admin/payouts/{payout_id}", json={"status": "paid"})
        assert paid.status_code == 200 and paid.json()["payout"]["status"] == "paid"
        summary = inviter.get("/api/partner/summary").json()
        assert summary["partner"]["availableCents"] == 75
        assert summary["partner"]["paidOutCents"] == 400
        assert summary["payouts"][0]["status"] == "paid"

        assert admin_user.patch(f"/api/admin/payouts/{payout_id}",
                                json={"status": "rejected"}).status_code == 409
        assert admin_user.patch(f"/api/admin/payouts/{payout_id}", json={"status": "later"}).status_code == 422
    finally:
        invitee.close()


def test_rejected_payout_returns_to_available_balance(new_user, admin_user, monkeypatch):
    monkeypatch.setattr(settings, "payout_min_cents", 100)
    inviter = new_user()
    invitee = _earn(inviter)
    try:
        payout_id = inviter.post("/api/partner/payout",
                                 json={**PAYOUT, "amountCents": 400}).json()["payout"]["id"]
        assert inviter.get("/api/partner/summary").json()["partner"]["availableCents"] == 75
        res = admin_user.patch(f"/api/admin/payouts/{payout_id}",
                               json={"status": "rejected", "reason": "계좌 정보 확인 필요"})
        assert res.status_code == 200
        summary = inviter.get("/api/partner/summary").json()
        assert summary["partner"]["availableCents"] == 475
        assert summary["partner"]["pendingRequestCents"] == 0
        assert summary["payouts"][0]["status"] == "rejected" and summary["payouts"][0]["reason"]

        # 반려 뒤에는 다시 요청할 수 있다.
        assert inviter.post("/api/partner/payout",
                            json={**PAYOUT, "amountCents": 400}).status_code == 200
    finally:
        invitee.close()


def test_payout_without_earnings_is_rejected(new_user, monkeypatch):
    monkeypatch.setattr(settings, "payout_min_cents", 100)
    user = new_user()
    res = user.post("/api/partner/payout", json={**PAYOUT, "amountCents": 400})
    assert res.status_code == 422


def test_admin_partners_listing_shows_funnel(new_user, admin_user):
    inviter = new_user()
    invitee = _earn(inviter)
    try:
        items = admin_user.get("/api/admin/partners").json()["items"]
        row = next(item for item in items if item["user"]["id"] == inviter.user["id"])
        assert row["joined"] == 1 and row["converted"] == 1
        assert row["earnedCents"] == 475 and row["code"] == code_of(inviter)
        found = admin_user.get(f"/api/admin/partners?q={inviter.user['email']}").json()["items"]
        assert any(item["user"]["id"] == inviter.user["id"] for item in found)
    finally:
        invitee.close()


# ── 퍼블리시 배지 ─────────────────────────────────────────────────────────

def test_published_app_badge_carries_creator_code(new_user, client):
    owner = new_user()
    code = code_of(owner)
    pid, now = db.new_id("prj"), db.now_ms()
    db.insert("projects", {
        "id": pid, "user_id": owner.user["id"], "name": "배지앱", "title": "배지앱",
        "files_json": "[]", "status": "ready", "current_version": 1, "slug": "badge-check",
        "public_key": f"pub_{pid[-10:]}", "published_at": now, "published_bytes": 64, "views": 0,
        "created_at": now, "updated_at": now,
    })
    target = build_path(pid)
    target.mkdir(parents=True, exist_ok=True)
    (target / "index.html").write_text(
        "<!doctype html><html lang=ko><meta charset=utf-8><body><h1>앱</h1></body></html>", encoding="utf-8")

    html = client.get("/p/badge-check/").text
    assert "Moon Builder Cloud로 만듦" in html
    assert f"ref={code}" in html and "utm_source=badge" in html

    db.update("users", owner.user["id"], {"plan": "pro"})
    assert "Moon Builder Cloud로 만듦" not in client.get("/p/badge-check/").text  # Pro는 배지 제거
