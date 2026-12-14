"""개발용 리퍼럴 데이터 시드 — 데모 계정의 파트너 화면에 보여 줄 유입/전환/정산 데이터를 만든다.

    python3 scripts/seed_partner_demo.py http://127.0.0.1:8090

데모 계정(demo@moonbuilder.cloud)이 추천인이 되고, 초대받은 계정 3개 중 2개가 유료 결제한다.
"""
from __future__ import annotations

import sys

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8090").rstrip("/")
PASSWORD = "Passw0rd!2026"
CARD = {"cardNumber": "4242424242424242", "expMonth": "12", "expYear": "2032", "cvc": "123"}


def client() -> httpx.Client:
    return httpx.Client(base_url=BASE, timeout=30)


def signup(email: str, name: str, ref: str = "") -> dict:
    with client() as c:
        body = {"email": email, "name": name, "password": PASSWORD}
        if ref:
            body["ref"] = ref
        res = c.post("/api/auth/signup", json=body)
        if res.status_code == 409:
            res = c.post("/api/auth/login", json={"email": email, "password": PASSWORD})
        res.raise_for_status()
        return res.json()


def pay(token: str, plan: str) -> dict:
    headers = {"Authorization": f"Bearer {token}"}
    with client() as c:
        checkout = c.post("/api/billing/checkout", json={"plan": plan, "provider": "sandbox"}, headers=headers)
        checkout.raise_for_status()
        cid = checkout.json()["id"]
        paid = c.post(f"/api/billing/checkout/{cid}/pay", json=CARD, headers=headers)
        paid.raise_for_status()
        return paid.json()


def main() -> int:
    with client() as c:
        login = c.post("/api/auth/login", json={"email": "demo@moonbuilder.cloud", "password": "MoonBuilder!2026"})
        login.raise_for_status()
        token = login.json()["token"]
        code = c.get("/api/partner/summary", headers={"Authorization": f"Bearer {token}"}).json()["partner"]["code"]
    print(f"demo 추천 코드: {code}")

    paid_a = signup("partner-friend1@example.com", "김친구", code)
    result = pay(paid_a["token"], "pro")
    print(f"friend1: {result['invoice']['number']} {result['plan']['id']}")

    paid_b = signup("partner-friend2@example.com", "박친구", code)
    result = pay(paid_b["token"], "studio")
    print(f"friend2: {result['invoice']['number']} {result['plan']['id']}")

    joined = signup("partner-friend3@example.com", "이친구", code)
    print(f"friend3: 가입만 (보너스 {joined['user']['credits']}크레딧)")

    with client() as c:
        summary = c.get("/api/partner/summary", headers={"Authorization": f"Bearer {token}"}).json()
    print("파트너 요약:", {k: summary["partner"][k] for k in
                          ("code", "rate", "joined", "converted", "earnedCents", "availableCents")})
    return 0


if __name__ == "__main__":
    sys.exit(main())
