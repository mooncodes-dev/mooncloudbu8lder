"""Moon Builder Cloud — Playwright 실브라우저 검증 (데스크톱 1440×900 + 모바일 390×844).

실행 전 서버가 떠 있어야 한다.
    python3 scripts/verify_ui.py http://127.0.0.1:8090 /tmp/shots
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8090").rstrip("/")
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "/workspace/tmp/mbc-shots")
OUT.mkdir(parents=True, exist_ok=True)

DEMO = ("demo@moonbuilder.cloud", "MoonBuilder!2026")
ADMIN = ("admin@moonbuilder.cloud", "MoonAdmin!2026")


def attach(page, bucket):
    page.on("console", lambda msg: bucket["console"].append({"type": msg.type, "text": msg.text[:300]})
            if msg.type in ("error", "warning") else None)
    page.on("pageerror", lambda err: bucket["pageerrors"].append(str(err)[:400]))
    page.on("response", lambda res: bucket["http"].append({"url": res.url, "status": res.status})
            if res.status >= 400 else None)


def overflow(page):
    return page.evaluate("() => Math.max(0, document.documentElement.scrollWidth - window.innerWidth)")


def widest(page):
    return page.evaluate("""() => {
      const limit = window.innerWidth + 1;
      const out = [];
      document.querySelectorAll('*').forEach((el) => {
        const r = el.getBoundingClientRect();
        if (r.right > limit && r.width > 40) {
          out.push({tag: el.tagName, cls: (el.className || '').toString().slice(0, 60),
                    right: Math.round(r.right), width: Math.round(r.width)});
        }
      });
      return out.slice(0, 6);
    }""")


def run():
    report = {"base": BASE, "desktop": {}, "mobile": {}, "ok": True}
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        # ── 데스크톱 ──────────────────────────────────────────────
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="ko-KR", timezone_id="Asia/Seoul")
        page = ctx.new_page()
        b = {"console": [], "pageerrors": [], "http": []}
        attach(page, b)

        def go(path, wait="networkidle"):
            page.goto(BASE + path, wait_until=wait, timeout=45000)
            page.wait_for_timeout(700)

        go("/")
        page.screenshot(path=str(OUT / "landing-1440.png"), full_page=False)
        report["desktop"]["landing"] = {"overflow": overflow(page), "title": page.title(),
                                        "h1": page.locator("h1").first.inner_text()[:80]}

        # 로그인
        go("/login")
        page.fill('input[type="email"]', DEMO[0])
        page.fill('input[type="password"]', DEMO[1])
        page.click('form button[type="submit"]')
        page.wait_for_url("**/app", timeout=20000)
        page.wait_for_timeout(4200)
        page.screenshot(path=str(OUT / "dashboard-1440.png"))
        report["desktop"]["dashboard"] = {"overflow": overflow(page),
                                          "cards": page.locator(".app-card").count()}

        go("/app/templates")
        page.screenshot(path=str(OUT / "templates-1440.png"))
        report["desktop"]["templates"] = {"overflow": overflow(page), "cards": page.locator(".tpl-card").count()}

        # 첫 앱 편집기
        go("/app")
        page.locator(".app-card").first.locator("a,button").first.click()
        page.wait_for_url("**/app/projects/**", timeout=15000)
        page.wait_for_timeout(1500)
        page.screenshot(path=str(OUT / "editor-1440.png"))
        report["desktop"]["editor"] = {"overflow": overflow(page), "iframe": page.locator("iframe").count(),
                                       "chat": page.locator(".chat-log").count(), "wide": widest(page)}

        go("/app/billing")
        page.screenshot(path=str(OUT / "billing-1440.png"))
        report["desktop"]["billing"] = {"overflow": overflow(page)}

        go("/explore")
        page.screenshot(path=str(OUT / "explore-1440.png"))
        report["desktop"]["explore"] = {"overflow": overflow(page), "cards": page.locator(".tpl-card").count()}

        # 관리자
        go("/login")
        page.evaluate("() => fetch('/api/auth/logout',{method:'POST',headers:{'X-CSRF-Token':document.cookie.split('mb_csrf=')[1]?.split(';')[0]||''}})")
        go("/login")
        page.fill('input[type="email"]', ADMIN[0])
        page.fill('input[type="password"]', ADMIN[1])
        page.click('form button[type="submit"]')
        page.wait_for_url("**/app", timeout=20000)
        go("/admin")
        page.screenshot(path=str(OUT / "admin-1440.png"))
        report["desktop"]["admin"] = {"overflow": overflow(page)}

        report["desktop"]["console"] = b["console"]
        report["desktop"]["pageerrors"] = b["pageerrors"]
        report["desktop"]["http"] = [r for r in b["http"] if not r["url"].endswith("favicon.ico")][:20]
        ctx.close()

        # ── 모바일 ──────────────────────────────────────────────
        mctx = browser.new_context(viewport={"width": 390, "height": 844}, locale="ko-KR",
                                   timezone_id="Asia/Seoul", is_mobile=True, has_touch=True,
                                   user_agent="Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
                                              "(KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36")
        mpage = mctx.new_page()
        mb = {"console": [], "pageerrors": [], "http": []}
        attach(mpage, mb)

        def mgo(path):
            mpage.goto(BASE + path, wait_until="networkidle", timeout=45000)
            mpage.wait_for_timeout(600)

        mgo("/")
        mpage.screenshot(path=str(OUT / "landing-390.png"), full_page=False)
        report["mobile"]["landing"] = {"overflow": overflow(mpage)}

        mgo("/login")
        mpage.fill('input[type="email"]', DEMO[0])
        mpage.fill('input[type="password"]', DEMO[1])
        mpage.click('form button[type="submit"]')
        mpage.wait_for_url("**/app", timeout=20000)
        mpage.wait_for_timeout(4200)
        mpage.screenshot(path=str(OUT / "dashboard-390.png"))
        report["mobile"]["dashboard"] = {"overflow": overflow(mpage)}

        link = mpage.locator(".app-card a, .app-card button").first
        link.click()
        mpage.wait_for_url("**/app/projects/**", timeout=15000)
        mpage.wait_for_timeout(1200)
        mpage.screenshot(path=str(OUT / "editor-390.png"))
        report["mobile"]["editor"] = {"overflow": overflow(mpage)}

        report["mobile"]["console"] = mb["console"]
        report["mobile"]["pageerrors"] = mb["pageerrors"]
        report["mobile"]["http"] = [r for r in mb["http"] if not r["url"].endswith("favicon.ico")][:20]
        mctx.close()
        browser.close()

    problems = []
    for key in ("desktop", "mobile"):
        data = report[key]
        if data.get("console"):
            problems.append(f"{key}: console {len(data['console'])}")
        if data.get("pageerrors"):
            problems.append(f"{key}: pageerror {len(data['pageerrors'])}")
        if [h for h in data.get("http", []) if h["status"] >= 500]:
            problems.append(f"{key}: 5xx {[h['url'] for h in data['http'] if h['status'] >= 500]}")
        for page_name, info in data.items():
            if isinstance(info, dict) and info.get("overflow", 0) > 1:
                problems.append(f"{key}/{page_name}: overflow {info['overflow']}px")
    report["ok"] = not problems
    report["problems"] = problems
    print(json.dumps(report, ensure_ascii=False, indent=2)[:8000])
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(run())
