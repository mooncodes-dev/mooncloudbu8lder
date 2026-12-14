"""Moon Builder Cloud — 파트너(리퍼럴)·어드민 탭 실브라우저 검증.

    python3 scripts/verify_partner_ui.py http://127.0.0.1:8090 /workspace/tmp/mbc-partner

데스크톱 1440×900 · 모바일 390×844 에서
  · /app/partner 파트너 탭 (링크 복사·정산 폼·내역)
  · /admin 파트너 탭 / 정산 탭
을 열어 콘솔 에러 0, 가로 오버플로 0 을 확인한다.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8090").rstrip("/")
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "/workspace/tmp/mbc-partner")
OUT.mkdir(parents=True, exist_ok=True)

DEMO = ("demo@moonbuilder.cloud", "MoonBuilder!2026")
ADMIN = ("admin@moonbuilder.cloud", "MoonAdmin!2026")


def attach(page, bucket):
    page.on("console", lambda msg: bucket["console"].append({"type": msg.type, "text": msg.text[:300]})
            if msg.type in ("error", "warning") else None)
    page.on("pageerror", lambda err: bucket["pageerrors"].append(str(err)[:400]))


def overflow(page):
    return page.evaluate("() => Math.max(0, document.documentElement.scrollWidth - window.innerWidth)")


def login(page, who):
    page.goto(BASE + "/login", wait_until="networkidle", timeout=45000)
    page.fill('input[type="email"]', who[0])
    page.fill('input[type="password"]', who[1])
    page.click('form button[type="submit"]')
    page.wait_for_url("**/app", timeout=25000)
    page.wait_for_timeout(800)


def settle(page, selector="[data-partner]"):
    page.wait_for_selector(selector, timeout=25000)
    page.wait_for_function(
        "sel => { const el = document.querySelector(sel); return el && el.getAttribute('aria-busy') !== 'true' }",
        arg=selector, timeout=25000)
    page.wait_for_timeout(500)


def run():
    report = {"base": BASE, "desktop": {}, "mobile": {}, "ok": True, "flow": {}}
    with sync_playwright() as pw:
        browser = pw.chromium.launch()

        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="ko-KR",
                                  timezone_id="Asia/Seoul")
        page = ctx.new_page()
        bucket = {"console": [], "pageerrors": []}
        attach(page, bucket)

        login(page, DEMO)
        page.goto(BASE + "/app/partner", wait_until="networkidle", timeout=45000)
        settle(page)
        page.screenshot(path=str(OUT / "partner-1440.png"))
        summary = page.evaluate("""() => {
          const el = document.querySelector('[data-partner]')
          return { kpis: el.querySelectorAll('.kpi').length,
                   code: el.querySelector('.code-pill')?.textContent.trim() || '',
                   link: el.querySelector('[data-link-input]')?.value || '',
                   referralRows: el.querySelectorAll('.split-2 table tbody tr').length,
                   payouts: el.querySelectorAll('.list li').length,
                   submit: !!el.querySelector('[data-payout] button[type=submit]'),
                   disabled: el.querySelector('[data-payout] button[type=submit]')?.disabled ?? null }
        }""")
        report["desktop"]["partner"] = {"overflow": overflow(page), **summary}
        report["flow"]["partner_code"] = summary["code"]
        report["flow"]["partner_link_has_ref"] = summary["code"] in summary["link"]

        # 링크 복사 버튼 클릭 → 토스트
        page.click('[data-copy="link"]')
        page.wait_for_timeout(400)
        report["flow"]["copy_toast"] = page.locator(".toast").count() > 0
        report["flow"]["clipboard"] = page.evaluate("async () => { try { return await navigator.clipboard.readText() } catch { return '' } }")

        # 정산 요청까지 실제로 눌러 본다(개발 서버 데이터).
        if summary["submit"] and not summary["disabled"]:
            page.fill('[data-payout] input[name="bank"]', "국민은행")
            page.fill('[data-payout] input[name="holder"]', "회문")
            page.fill('[data-payout] input[name="accountNumber"]', "123-456-789012")
            page.fill('[data-payout] input[name="amount"]', "10.00")
            page.click('[data-payout] button[type="submit"]')
            page.wait_for_timeout(1500)
            settle(page)
            report["flow"]["payout_pending"] = page.locator(".callout", has_text="처리 중").count() > 0
            report["flow"]["payout_history"] = page.locator(".list li").count()
            page.screenshot(path=str(OUT / "partner-payout-1440.png"))

        report["desktop"]["partner_after"] = {"overflow": overflow(page)}

        # 어드민 파트너·정산 탭
        page.evaluate("() => fetch('/api/auth/logout',{method:'POST',headers:"
                      "{'X-CSRF-Token':document.cookie.split('mb_csrf=')[1]?.split(';')[0]||''}})")
        login(page, ADMIN)
        page.goto(BASE + "/admin", wait_until="networkidle", timeout=45000)
        page.wait_for_selector("[data-admin] .tab", timeout=25000)
        page.wait_for_timeout(1200)
        page.click('.tab[data-tab="partners"]')
        page.wait_for_timeout(1200)
        page.screenshot(path=str(OUT / "admin-partners-1440.png"))
        report["desktop"]["admin_partners"] = {
            "overflow": overflow(page),
            "rows": page.locator("[data-results] table tbody tr").count(),
            "rateSelects": page.locator('[data-results] select[data-action="rate"]').count(),
        }
        page.click('.tab[data-tab="payouts"]')
        page.wait_for_timeout(1200)
        page.screenshot(path=str(OUT / "admin-payouts-1440.png"))
        report["desktop"]["admin_payouts"] = {
            "overflow": overflow(page),
            "rows": page.locator("[data-results] table tbody tr").count(),
            "pendingButtons": page.locator('[data-action="payout-paid"]').count(),
        }
        # 반려 흐름(확인 모달)까지 열어 본다.
        if page.locator('[data-action="payout-reject"]').count():
            page.locator('[data-action="payout-reject"]').first.click()
            page.wait_for_timeout(500)
            report["flow"]["reject_modal"] = page.locator(".modal").count() > 0
            page.click('.modal [data-action="0"]')  # 취소
            page.wait_for_timeout(300)

        report["desktop"]["console"] = bucket["console"]
        report["desktop"]["pageerrors"] = bucket["pageerrors"]
        ctx.close()

        # ── ?ref= 유입 → 가입 화면 자동 채움 ───────────────────────
        ref_code = report["flow"].get("partner_code") or ""
        sctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="ko-KR",
                                   timezone_id="Asia/Seoul")
        spage = sctx.new_page()
        sbucket = {"console": [], "pageerrors": []}
        attach(spage, sbucket)
        spage.goto(f"{BASE}/?ref={ref_code}", wait_until="networkidle", timeout=45000)
        spage.wait_for_timeout(600)
        spage.click('a[href="/signup"]')
        spage.wait_for_url("**/signup**", timeout=20000)
        spage.wait_for_timeout(800)
        report["flow"]["ref_prefilled"] = spage.input_value("#auth-ref")
        report["flow"]["ref_hint"] = spage.text_content("[data-ref-hint]").strip()
        email = f"ui-ref-{int(__import__('time').time())}@example.com"
        spage.fill("#auth-name", "초대손님")
        spage.fill("#auth-email", email)
        spage.fill("#auth-password", "Passw0rd!2026")
        spage.fill("#auth-confirm", "Passw0rd!2026")
        spage.check('input[name="terms"]')
        spage.screenshot(path=str(OUT / "signup-ref-1440.png"))
        spage.click('form button[type="submit"]')
        spage.wait_for_url("**/app", timeout=25000)
        spage.wait_for_timeout(1200)
        report["flow"]["signup_toast"] = (spage.locator(".toast").first.text_content()
                                          if spage.locator(".toast").count() else "")
        spage.screenshot(path=str(OUT / "signup-ref-done-1440.png"))
        report["signup_console"] = sbucket["console"]
        report["signup_pageerrors"] = sbucket["pageerrors"]
        sctx.close()

        # ── 모바일 ────────────────────────────────────────────────
        mctx = browser.new_context(viewport={"width": 390, "height": 844}, locale="ko-KR",
                                   timezone_id="Asia/Seoul", is_mobile=True, has_touch=True,
                                   user_agent="Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
                                              "(KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36")
        mpage = mctx.new_page()
        mbucket = {"console": [], "pageerrors": []}
        attach(mpage, mbucket)

        login(mpage, DEMO)
        mpage.goto(BASE + "/app/partner", wait_until="networkidle", timeout=45000)
        settle(mpage)
        mpage.screenshot(path=str(OUT / "partner-390.png"))
        report["mobile"]["partner"] = {"overflow": overflow(mpage),
                                       "kpis": mpage.locator("[data-partner] .kpi").count()}

        # 모바일 메뉴에서 파트너로 이동할 수 있는지
        mpage.click("[data-drawer]")
        mpage.wait_for_timeout(400)
        report["mobile"]["drawer_partner_link"] = mpage.locator('.sidebar a[href="/app/partner"]').count()
        mpage.click('.sidebar a[href="/app/partner"]')
        mpage.wait_for_timeout(600)

        mpage.evaluate("() => fetch('/api/auth/logout',{method:'POST',headers:"
                       "{'X-CSRF-Token':document.cookie.split('mb_csrf=')[1]?.split(';')[0]||''}})")
        login(mpage, ADMIN)
        mpage.goto(BASE + "/admin", wait_until="networkidle", timeout=45000)
        mpage.wait_for_selector("[data-admin] .tab", timeout=25000)
        mpage.wait_for_timeout(1200)
        mpage.click('.tab[data-tab="partners"]')
        mpage.wait_for_timeout(1200)
        mpage.screenshot(path=str(OUT / "admin-partners-390.png"))
        report["mobile"]["admin_partners"] = {"overflow": overflow(mpage),
                                              "rows": mpage.locator("[data-results] table tbody tr").count()}
        mpage.click('.tab[data-tab="payouts"]')
        mpage.wait_for_timeout(1200)
        mpage.screenshot(path=str(OUT / "admin-payouts-390.png"))
        report["mobile"]["admin_payouts"] = {"overflow": overflow(mpage)}

        report["mobile"]["console"] = mbucket["console"]
        report["mobile"]["pageerrors"] = mbucket["pageerrors"]
        mctx.close()
        browser.close()

    problems = []
    for key in ("desktop", "mobile"):
        data = report[key]
        if data.get("console"):
            problems.append(f"{key}: console {data['console'][:3]}")
        if data.get("pageerrors"):
            problems.append(f"{key}: pageerror {data['pageerrors'][:3]}")
        for name, info in data.items():
            if isinstance(info, dict) and info.get("overflow", 0) > 1:
                problems.append(f"{key}/{name}: overflow {info['overflow']}px")
    if report.get("signup_console"):
        problems.append(f"signup: console {report['signup_console'][:3]}")
    if report.get("signup_pageerrors"):
        problems.append(f"signup: pageerror {report['signup_pageerrors'][:3]}")
    if report["flow"].get("ref_prefilled") != report["flow"].get("partner_code"):
        problems.append("signup: ?ref 코드가 가입 화면에 채워지지 않음")
    if "초대 보너스" not in (report["flow"].get("signup_toast") or ""):
        problems.append(f"signup: 보너스 토스트 없음 ({report['flow'].get('signup_toast')!r})")
    report["ok"] = not problems
    report["problems"] = problems
    print(json.dumps(report, ensure_ascii=False, indent=2)[:9000])
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(run())
