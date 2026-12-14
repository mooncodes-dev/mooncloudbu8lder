"""크레딧 원장과 샌드박스 결제."""
from __future__ import annotations

from conftest import Api


def test_credit_ledger_on_signup_and_generation(new_user):
    user = new_user()
    me = user.get("/api/billing/me").json()
    assert me["credits"] == 5
    assert me["ledger"][0]["kind"] == "signup" and me["ledger"][0]["delta"] == 5
    from conftest import create_project
    create_project(user)
    me = user.get("/api/billing/me").json()
    assert me["credits"] == 4
    kinds = [row["kind"] for row in me["ledger"]]
    assert "generation" in kinds
    assert me["ledger"][0]["balanceAfter"] == 4


def test_sandbox_checkout_upgrades_plan_and_grants_credits(new_user):
    user = new_user()
    res = user.post("/api/billing/checkout", json={"plan": "pro", "provider": "sandbox"})
    assert res.status_code == 200, res.text
    checkout = res.json()
    assert checkout["url"].startswith("/checkout/") and checkout["amountCents"] == 1900

    session = user.get(f"/api/billing/checkout/{checkout['id']}")
    assert session.status_code == 200
    assert session.json()["status"] == "open" and session.json()["plan"]["id"] == "pro"

    pay = user.post(f"/api/billing/checkout/{checkout['id']}/pay",
                    json={"cardNumber": "4242 4242 4242 4242", "expMonth": "12", "expYear": "2032",
                          "cvc": "123", "holder": "MOON"})
    assert pay.status_code == 200, pay.text
    data = pay.json()
    assert data["plan"]["id"] == "pro"
    assert data["invoice"]["status"] == "paid" and data["invoice"]["number"].startswith("MB-")
    assert data["credits"] == 105  # 5 + 100, 2개월 상한(200) 이하
    me = user.get("/api/billing/me").json()
    assert me["user"]["plan"] == "pro" and me["credits"] == 105
    assert me["subscription"]["active"] is True
    assert me["invoices"][0]["amountCents"] == 1900

    receipt = user.get(data["invoice"]["receiptUrl"])
    assert receipt.status_code == 200 and "결제 영수증" in receipt.text

    again = user.post(f"/api/billing/checkout/{checkout['id']}/pay",
                      json={"cardNumber": "4242424242424242", "expMonth": "12", "expYear": "2032", "cvc": "123"})
    assert again.status_code == 200
    assert again.json()["invoice"]["id"] == data["invoice"]["id"]
    assert user.get("/api/billing/me").json()["credits"] == 105
    assert len(user.get("/api/billing/invoices").json()["items"]) == 1


def test_checkout_decline_invalid_card_and_expiry(new_user):
    user = new_user()
    cid = user.post("/api/billing/checkout", json={"plan": "studio"}).json()["id"]
    declined = user.post(f"/api/billing/checkout/{cid}/pay",
                         json={"cardNumber": "4000000000000002", "expMonth": "12", "expYear": "2032", "cvc": "123"})
    assert declined.status_code == 402 and declined.json()["error"]["code"] == "card_declined"
    bad = user.post(f"/api/billing/checkout/{cid}/pay",
                    json={"cardNumber": "1234", "expMonth": "01", "expYear": "2020", "cvc": "1"})
    assert bad.status_code == 422

    from server.app import db
    db.update("checkout_sessions", cid, {"expires_at": db.now_ms() - 1000})
    expired = user.post(f"/api/billing/checkout/{cid}/pay",
                        json={"cardNumber": "4242424242424242", "expMonth": "12", "expYear": "2032", "cvc": "123"})
    assert expired.status_code == 410


def test_checkout_same_plan_and_provider_guard(new_user):
    user = new_user(plan="pro")
    assert user.post("/api/billing/checkout", json={"plan": "pro"}).status_code == 409
    stripe = user.post("/api/billing/checkout", json={"plan": "studio", "provider": "stripe"})
    assert stripe.status_code == 503 and stripe.json()["error"]["code"] == "provider_not_configured"
    assert user.post("/api/billing/checkout", json={"plan": "gold"}).status_code == 422


def test_checkout_and_receipt_are_owner_only(new_user, second_client):
    owner = new_user()
    cid = owner.post("/api/billing/checkout", json={"plan": "pro"}).json()["id"]
    intruder = Api(second_client).sign("bill-intruder@example.com")
    assert intruder.get(f"/api/billing/checkout/{cid}").status_code == 404
    payment = owner.post(f"/api/billing/checkout/{cid}/pay",
                         json={"cardNumber": "4242424242424242", "expMonth": "12", "expYear": "2032", "cvc": "123"})
    receipt = payment.json()["invoice"]["receiptUrl"]
    assert intruder.get(receipt).status_code == 404
    # 남의 인보이스는 목록에도 나오지 않는다.
    assert intruder.get("/api/billing/invoices").json()["items"] == []


def test_plans_and_webhooks_unconfigured(client):
    plans = client.get("/api/billing/plans").json()["items"]
    assert [p["id"] for p in plans] == ["free", "pro", "studio"]
    assert plans[1]["priceCents"] == 1900 and plans[2]["priceCents"] == 4900
    assert client.post("/api/billing/webhook/stripe", content=b"{}").status_code == 503
    assert client.post("/api/billing/webhook/toss", content=b"{}").status_code == 503
