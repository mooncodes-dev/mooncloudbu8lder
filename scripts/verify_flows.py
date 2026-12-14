"""Moon Builder Cloud — 실제 사용자 흐름 검증 (가입→생성→퍼블리시→결제→어드민→모바일)."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8090").rstrip("/")
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "/workspace/tmp/mbc-shots")
OUT.mkdir(parents=True, exist_ok=True)
EMAIL = f"flow-{int(time.time())}@example.com"
PASSWORD = "FlowPassw0rd!2026"


def main() -> None:
    report = {"email": EMAIL, "steps": [], "errors": [], "console": []}

    def ok(name, detail=""):
        report["steps"].append({"step": name, "ok": True, "detail": detail})
        print(f"[PASS] {name} {detail}", flush=True)

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="ko-KR",
                                  timezone_id="Asia/Seoul")
        page = ctx.new_page()
        page.on("console", lambda m: report["console"].append(m.text[:200]) if m.type == "error" else None)
        page.on("pageerror", lambda e: report["errors"].append(str(e)[:300]))
        page.on("response", lambda r: report["errors"].append(f"HTTP {r.status} {r.url}") if r.status >= 400 else None)

        page.goto(f"{BASE}/signup", wait_until="networkidle")
        page.fill('input[name="name"]', "플로우 테스터")
        page.fill('input[name="email"]', EMAIL)
        page.fill('input[name="password"]', PASSWORD)
        page.fill('input[name="confirm"], input[name="passwordConfirm"]', PASSWORD)
        page.check('input[type="checkbox"]')
        page.click('form button[type="submit"]')
        page.wait_for_url("**/app", timeout=20000)
        ok("signup → dashboard")

        page.click('button[data-action="new"]')
        page.fill('form.prompt-modal textarea[name="prompt"]',
                  "과목별 공부 시간을 기록하고 주간 목표 달성률을 보여 주는 학습 기록 앱")
        page.fill('form.prompt-modal input[name="name"]', "플로우 학습 기록")
        picks = page.locator('form.prompt-modal .tpl-pick')
        if picks.count():
            picks.first.click()
        page.click('form.prompt-modal button[type="submit"]')
        page.wait_for_url("**/app/projects/**", timeout=30000)
        page.wait_for_selector(".preview-frame", timeout=30000)
        page.wait_for_timeout(7000)
        ok("create app → editor", page.url)

        page.click('button[data-act="publish"]')
        page.wait_for_selector('dialog input[readonly], .modal-back input[readonly]', timeout=20000)
        link = page.input_value('dialog input[readonly], .modal-back input[readonly]')
        ok("publish", link)
        page.screenshot(path=str(OUT / "flow-editor-published.png"))
        page.goto(link if link.startswith("http") else BASE + link, wait_until="networkidle")
        page.wait_for_function("() => document.body.innerText.includes('공부했습니다')", timeout=20000)
        body = page.locator("body").inner_text()
        ok("published app renders with DB", f"{len(body)} chars / 대시보드 렌더")
        page.screenshot(path=str(OUT / "flow-published.png"))

        page.goto(f"{BASE}/app/billing", wait_until="networkidle")
        page.click('button[data-plan="pro"]')
        page.wait_for_url("**/checkout/**", timeout=20000)
        page.wait_for_selector('input[name="cardNumber"]', timeout=20000)
        page.fill('input[name="cardNumber"]', "4242 4242 4242 4242")
        page.fill('input[name="expiry"]', "12 / 32")
        page.fill('input[name="cvc"]', "123")
        page.fill('input[name="holder"]', "FLOW TESTER")
        page.screenshot(path=str(OUT / "flow-checkout.png"))
        page.click('form button[type="submit"]')
        page.wait_for_selector("text=결제가 완료되었습니다", timeout=25000)
        ok("sandbox checkout")
        page.screenshot(path=str(OUT / "flow-checkout-done.png"))

        me = page.evaluate("() => fetch('/api/auth/me').then(r => r.json())")
        ok("plan upgraded", f"plan={me['user']['plan']} credits={me['user']['credits']}")

        # 어드민
        page.evaluate("() => fetch('/api/auth/logout',{method:'POST',headers:{'X-CSRF-Token':document.cookie.split('mb_csrf=')[1]?.split(';')[0]||''}})")
        page.goto(f"{BASE}/login", wait_until="networkidle")
        page.fill('input[name="email"]', "admin@moonbuilder.cloud")
        page.fill('input[name="password"]', "MoonAdmin!2026")
        page.click('form button[type="submit"]')
        page.wait_for_url("**/app", timeout=20000)
        page.goto(f"{BASE}/admin", wait_until="networkidle")
        page.wait_for_selector(".kpis", timeout=20000)
        page.screenshot(path=str(OUT / "flow-admin.png"), full_page=True)
        page.click('button[data-tab="users"]')
        page.wait_for_selector("table.table", timeout=15000)
        page.fill('input[type="search"]', EMAIL)
        page.wait_for_timeout(800)
        rows = page.locator("table.table tbody tr").count()
        ok("admin users tab", f"{rows} rows")
        page.screenshot(path=str(OUT / "flow-admin-users.png"))
        ctx.close()

        # 모바일
        mctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True,
                                   locale="ko-KR",
                                   user_agent="Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
                                              "(KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36")
        mp = mctx.new_page()
        mp.on("pageerror", lambda e: report["errors"].append(str(e)[:300]))
        mp.goto(f"{BASE}/login", wait_until="networkidle")
        mp.fill('input[name="email"]', EMAIL)
        mp.fill('input[name="password"]', PASSWORD)
        mp.click('form button[type="submit"]')
        mp.wait_for_url("**/app", timeout=20000)
        mp.goto(f"{BASE}/app", wait_until="networkidle")
        mp.locator('.app-card [data-action="open"]').first.click()
        mp.wait_for_selector(".preview-frame", timeout=25000)
        mp.wait_for_timeout(1200)
        overflow = mp.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        mp.screenshot(path=str(OUT / "flow-editor-390.png"))
        ok("mobile editor", f"overflow={overflow}")
        mctx.close()
        browser.close()

    report["ok"] = not report["errors"] and not report["console"]
    print(json.dumps(report, ensure_ascii=False, indent=2)[:4000])


if __name__ == "__main__":
    main()
