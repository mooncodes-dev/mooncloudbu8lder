"""Moon Builder Cloud — 실서버 E2E 시나리오.

    python3 server/tools/e2e.py http://127.0.0.1:8090

가입 → 로그인 세션 → 템플릿 → 앱 생성 → 미리보기/에디터 데이터 → 퍼블리시 → 공개 페이지 → 앱 DB CRUD
→ 크레딧 소진 402 → 샌드박스 결제 → 재생성까지 실제 HTTP로 확인한다.
"""
from __future__ import annotations

import json
import sys
import time
import uuid

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8090").rstrip("/")
PASSWORD = "E2ePassw0rd!"
STEPS: list[dict] = []


def step(name: str, ok: bool, detail: str = "") -> None:
    STEPS.append({"step": name, "ok": bool(ok), "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}", flush=True)
    if not ok:
        raise SystemExit(1)


def wait_job(client: httpx.Client, job_id: str, timeout: float = 300) -> dict:
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        data = client.get(f"/api/jobs/{job_id}").json()
        if data.get("stage") != last:
            last = data.get("stage")
            print(f"    … {last} {data.get('progress')}% ({data.get('elapsed')}s)", flush=True)
        if data.get("status") in ("done", "error", "canceled"):
            return data
        time.sleep(1)
    raise SystemExit(f"job timeout: {job_id}")


def main() -> None:
    email = f"e2e-{uuid.uuid4().hex[:8]}@example.com"
    with httpx.Client(base_url=BASE, timeout=120, follow_redirects=True) as client:
        health = client.get("/api/health").json()
        step("health", health.get("ok"), f"v{health.get('version')} provider={health.get('provider')}")

        res = client.post("/api/auth/signup", json={"email": email, "name": "E2E 사용자", "password": PASSWORD})
        step("signup", res.status_code == 201 and res.json()["user"]["credits"] == 5, email)
        client.headers["X-CSRF-Token"] = res.json()["csrf"]

        login = httpx.post(f"{BASE}/api/auth/login", json={"email": email, "password": PASSWORD}, timeout=30)
        step("login", login.status_code == 200, "새 세션 발급")

        templates = client.get("/api/templates").json()
        step("templates", len(templates["templates"]) >= 33, f"{len(templates['templates'])}종")

        res = client.post("/api/projects", json={
            "name": "E2E 집중 기록", "templateId": "study-planner",
            "prompt": "과목별 공부 시간과 집중도를 기록하는 학습 앱. 주간 목표 달성률을 보여줘.",
        })
        step("create project", res.status_code == 201, res.text[:120])
        project_id, job_id = res.json()["project"]["id"], res.json()["jobId"]
        job = wait_job(client, job_id)
        step("generate", job["status"] == "done" and job.get("result", {}).get("files", 0) >= 5,
             f"{job.get('elapsed')}s / {job.get('result', {}).get('files')} files")

        detail = client.get(f"/api/projects/{project_id}").json()
        paths = {f["path"] for f in detail["files"]}
        step("editor files", {"src/App.tsx", "src/lib/db.ts"} <= paths, f"{len(paths)} files")
        preview = client.get(detail["project"]["previewUrl"])
        step("preview iframe", preview.status_code == 200 and "app.js" in preview.text, "HTML 200")

        published = client.post(f"/api/projects/{project_id}/publish", json={})
        step("publish", published.status_code == 200, published.json().get("url", ""))
        slug = published.json()["slug"]
        page = client.get(f"/p/{slug}/")
        step("published page", page.status_code == 200 and 'property="og:title"' in page.text, f"/p/{slug}/")
        asset = client.get(f"/p/{slug}/app.js")
        step("published asset", asset.status_code == 200 and len(asset.content) > 1000, f"{len(asset.content)}B")

        public_key = detail["project"]["publicKey"]
        created = client.post(f"/api/public/apps/{public_key}/sessions",
                              json={"subject": "세법", "minutes": 90, "date": "2026-12-14", "note": "E2E"})
        step("app db create", created.status_code == 200, created.json().get("item", {}).get("id", ""))
        listed = client.get(f"/api/public/apps/{public_key}/sessions").json()
        step("app db list", listed.get("total") == 1, f"total={listed.get('total')}")
        item_id = created.json()["item"]["id"]
        patched = client.patch(f"/api/public/apps/{public_key}/sessions/{item_id}", json={"minutes": 120})
        step("app db update", patched.status_code == 200 and patched.json()["item"]["minutes"] == 120, "")

        # 크레딧 소진 (생성 1 + 수정 4 = 5)
        codes = []
        for i in range(4):
            edit = client.post(f"/api/projects/{project_id}/generate", json={"prompt": f"{i + 1}번째 수정: 제목 색상 변경"})
            codes.append(edit.status_code)
            if edit.status_code == 200:
                wait_job(client, edit.json()["jobId"])
            else:
                break
        denied = client.post(f"/api/projects/{project_id}/generate", json={"prompt": "크레딧 없이 수정"})
        step("insufficient credits 402", denied.status_code == 402 and denied.json()["error"]["code"] == "insufficient_credits",
             f"balance={denied.json()['error'].get('balance')} flows={codes}")

        checkout = client.post("/api/billing/checkout", json={"plan": "pro", "provider": "sandbox"})
        step("checkout", checkout.status_code == 200, checkout.json().get("url", ""))
        paid = client.post(f"/api/billing/checkout/{checkout.json()['id']}/pay", json={
            "cardNumber": "4242 4242 4242 4242", "expMonth": "12", "expYear": "2032", "cvc": "123", "holder": "E2E",
        })
        step("sandbox pay", paid.status_code == 200 and paid.json()["user"]["plan"] == "pro",
             f"credits={paid.json().get('credits')} invoice={paid.json().get('invoice', {}).get('number')}")

        again = client.post(f"/api/projects/{project_id}/generate", json={"prompt": "결제 후 다시 수정: 요약 카드 추가"})
        rebuild = wait_job(client, again.json()["jobId"]) if again.status_code == 200 else {}
        step("regenerate after payment", again.status_code == 200 and rebuild.get("status") == "done",
             f"v{rebuild.get('result', {}).get('versionNo')}")

        versions = client.get(f"/api/projects/{project_id}/versions").json()["items"]
        step("versions", len(versions) >= 3, f"{len(versions)}개")
        me = client.get("/api/billing/me").json()
        step("credit ledger", me["credits"] > 0 and len(me["ledger"]) >= 4, f"잔액 {me['credits']}")

    passed = sum(1 for s in STEPS if s["ok"])
    print(json.dumps({"ok": True, "passed": passed, "total": len(STEPS)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
