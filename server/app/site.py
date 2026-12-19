"""Moon Builder Cloud — 정적 SPA·퍼블리시 앱·OG·공개 API 서빙."""
from __future__ import annotations

import json
import mimetypes
import re
from html import escape
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response

from . import VERSION as PKG_VERSION
from . import db, http
from .config import CODEX_MODEL, MUSE_MODEL, ROOT, settings
from .generation import build_path
from .projects import project_view, templates

WEB = ROOT / "web"
VERSION = "1.0.0"
STARTED = db.now_ms()
router = APIRouter(tags=["site"])

MIME = {
    ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp",
    ".html": "text/html; charset=utf-8", ".json": "application/json; charset=utf-8",
    ".woff2": "font/woff2", ".ico": "image/x-icon", ".txt": "text/plain; charset=utf-8",
    ".map": "application/json",
}


def _safe_file(base: Path, rel: str) -> Path | None:
    rel = (rel or "").replace("\\", "/").lstrip("/")
    if not rel or ".." in rel.split("/") or rel.startswith("."):
        return None
    target = (base / rel).resolve()
    try:
        target.relative_to(base.resolve())
    except ValueError:
        return None
    return target if target.is_file() else None


def _file(path: Path, cache: str = "public, max-age=300", cors: bool = False) -> FileResponse:
    headers = {"Cache-Control": cache}
    if cors:
        headers["Access-Control-Allow-Origin"] = "*"
    return FileResponse(path, media_type=MIME.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0],
                        headers=headers)


# ── 공개 API ──────────────────────────────────────────────────────────────

@router.get("/api/templates")
def api_templates():
    body = JSONResponse(templates(), headers={"Cache-Control": "public, max-age=3600"})
    return body


@router.get("/api/public/config")
def api_config():
    return {**settings.public(), "plans": templates().get("version", 1)}


@router.get("/api/engines")
def api_engines(request: Request):
    """생성·코드수정 엔진 선택기 목록 — 로그인한 사용자 기준(개인 전용 codex 는 소유자에게만)."""
    from . import deps, engines, muse_bridge

    user = deps.optional_user(request)
    items = engines.list_engines(user)
    return JSONResponse({
        "engines": items,
        "workers": {"museOnline": muse_bridge.online_count(MUSE_MODEL),
                    "codexOnline": muse_bridge.online_count(CODEX_MODEL)},
    }, headers={"Cache-Control": "no-store"})


@router.get("/api/public/stats")
def api_stats():
    users = db.q1("SELECT COUNT(*) AS n FROM users") or {"n": 0}
    projects = db.q1("SELECT COUNT(*) AS n FROM projects WHERE deleted_at IS NULL") or {"n": 0}
    published = db.q1("SELECT COUNT(*) AS n FROM projects WHERE published_at IS NOT NULL AND deleted_at IS NULL") or {"n": 0}
    jobs = db.q1("SELECT COUNT(*) AS n FROM jobs WHERE status = 'done'") or {"n": 0}
    return {
        "users": int(users["n"]), "projects": int(projects["n"]), "published": int(published["n"]),
        "generations": int(jobs["n"]),
        "uptimeDays": max(1, int((db.now_ms() - STARTED) / 86_400_000) or 1),
        "provider": "gateway" if settings.provider == "gateway" else "replay",
    }


@router.get("/api/public/gallery")
def api_gallery(limit: int = 12):
    limit = max(1, min(limit, 48))
    rows = db.q(
        "SELECT p.id, p.slug, p.title, p.description, p.template_id, p.views, p.updated_at "
        "FROM projects p WHERE p.published_at IS NOT NULL AND p.deleted_at IS NULL AND p.slug IS NOT NULL "
        "ORDER BY p.published_at DESC LIMIT ?", (limit,))
    by_template = {t["id"]: t for t in templates().get("templates", [])}
    items = []
    for row in rows:
        tpl = by_template.get(row.get("template_id") or "", {})
        items.append({"slug": row["slug"], "title": row["title"] or row["slug"],
                      "description": row["description"] or tpl.get("desc") or "",
                      "kind": tpl.get("kind") or "dashboard", "icon": tpl.get("icon") or "▦",
                      "views": int(row["views"] or 0), "updatedAt": int(row["updated_at"] or 0),
                      "url": f"/p/{row['slug']}/"})
    return {"items": items}


@router.get("/api/health")
def api_health():
    from . import appdb

    job = db.q1("SELECT COUNT(*) AS n FROM jobs WHERE status IN ('queued','running')") or {"n": 0}
    return {"ok": True, "version": VERSION, "provider": settings.provider,
            "db": {"sizeBytes": db.db_size()}, "jobs": {"active": int(job["n"])},
            "apps": appdb.stats(), "uptimeSec": int((db.now_ms() - STARTED) / 1000)}


@router.get("/healthz")
def healthz():
    return {"ok": True, "version": VERSION}


# ── 퍼블리시 앱 ───────────────────────────────────────────────────────────

def _published(slug: str) -> dict | None:
    return db.q1(
        "SELECT p.*, u.plan AS owner_plan, u.referral_code AS owner_code FROM projects p "
        "JOIN users u ON u.id = p.user_id "
        "WHERE p.slug = ? AND p.published_at IS NOT NULL AND p.deleted_at IS NULL", (slug,))


def _og(slug: str, title: str, description: str) -> str:
    url = f"{settings.base_url}/p/{slug}/"
    image = f"{settings.base_url}/og/{slug}.svg"
    return (
        f'<meta name="description" content="{escape(description[:200])}">\n'
        f'<link rel="canonical" href="{escape(url)}">\n'
        f'<meta property="og:type" content="website">\n'
        f'<meta property="og:site_name" content="Moon Builder Cloud">\n'
        f'<meta property="og:title" content="{escape(title[:90])}">\n'
        f'<meta property="og:description" content="{escape(description[:200])}">\n'
        f'<meta property="og:url" content="{escape(url)}">\n'
        f'<meta property="og:image" content="{escape(image)}">\n'
        f'<meta name="twitter:card" content="summary_large_image">\n'
    )


BADGE = """
<a href="{href}" target="_blank" rel="noopener"
   style="position:fixed;right:14px;bottom:14px;z-index:9999;display:inline-flex;align-items:center;gap:7px;
   padding:7px 11px;border:1px solid #E4E1D8;border-radius:8px;background:#FFFDF9;color:#3B3A35;
   font:12.5px/1.2 Pretendard,-apple-system,system-ui,sans-serif;text-decoration:none;box-shadow:0 2px 10px rgb(17 17 16 / 6%)">
   <span style="width:7px;height:7px;border-radius:2px;background:#1F5C48"></span>Moon Builder Cloud로 만듦</a>
"""


def _badge_href(slug: str, code: str | None) -> str:
    """배지 링크 — 제작자의 추천 코드를 붙여 추천 유입이 이어지게 한다."""
    base = f"{settings.base_url}/?utm_source=badge&utm_medium=app&utm_campaign={slug}"
    code = (code or "").strip().upper()
    return f"{base}&ref={code}" if code.isalnum() and 4 <= len(code) <= 16 else base


@router.get("/p/{slug}/")
def published(slug: str, request: Request):
    row = _published(slug)
    if not row:
        return HTMLResponse(_not_found_page("앱을 찾을 수 없습니다", "주소가 바뀌었거나 퍼블리시가 해제되었습니다."),
                            status_code=404)
    index = build_path(row["id"]) / "index.html"
    if not index.is_file():
        return HTMLResponse(_not_found_page("앱을 준비하고 있습니다", "잠시 뒤 다시 열어 주세요."), status_code=503)
    html = index.read_text(encoding="utf-8")
    title = row.get("title") or row.get("name") or slug
    description = row.get("description") or f"{title} — Moon Builder Cloud로 만든 앱"
    html = html.replace("<!--MB_HEAD-->", _og(slug, title, description))
    if settings.plan(row.get("owner_plan") or "free")["badge"]:
        html = html.replace("</body>", BADGE.format(href=escape(_badge_href(slug, row.get("owner_code")))) + "</body>")
    # 조회수: IP당 1시간 1회
    if not http.retry_after(f"view:{slug}:{http.client_ip(request)}", 1, 3600):
        db.x("UPDATE projects SET views = views + 1 WHERE id = ?", (row["id"],))
    return HTMLResponse(html, headers={"Cache-Control": "no-cache", "X-Frame-Options": "SAMEORIGIN"})


@router.get("/p/{slug}/{asset:path}")
def published_asset(slug: str, asset: str):
    row = _published(slug)
    if not row:
        return Response(status_code=404)
    target = _safe_file(build_path(row["id"]), asset)
    if not target:
        return Response(status_code=404)
    return _file(target, cache="public, max-age=600")


@router.get("/og/{slug}.svg")
def og_image(slug: str):
    row = db.q1("SELECT title, name, description FROM projects WHERE slug = ? AND published_at IS NOT NULL",
                (slug,))
    title = escape(((row or {}).get("title") or (row or {}).get("name") or "Moon Builder Cloud")[:46])
    desc = escape(((row or {}).get("description") or "프롬프트로 만들고 바로 배포한 앱")[:70])
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630">
<rect width="1200" height="630" fill="#F7F6F2"/>
<rect x="56" y="56" width="1088" height="518" rx="10" fill="none" stroke="#E4E1D8"/>
<rect x="88" y="96" width="22" height="22" rx="5" fill="none" stroke="#1F5C48" stroke-width="2"/>
<text x="124" y="114" font-family="Pretendard,system-ui,sans-serif" font-size="19" fill="#6B6A64">Moon Builder Cloud</text>
<text x="88" y="300" font-family="Pretendard,system-ui,sans-serif" font-size="64" font-weight="700" fill="#111110">{title}</text>
<text x="88" y="360" font-family="Pretendard,system-ui,sans-serif" font-size="26" fill="#6B6A64">{desc}</text>
<line x1="88" y1="470" x2="1112" y2="470" stroke="#E4E1D8"/>
<text x="88" y="510" font-family="Pretendard,system-ui,sans-serif" font-size="20" fill="#1F5C48">말로 쓰면, 앱이 됩니다.</text>
</svg>"""
    return Response(svg, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=3600"})


@router.get("/preview/{project_id}/")
def preview(project_id: str, request: Request, k: str = ""):
    row = db.q1("SELECT * FROM projects WHERE id = ? AND deleted_at IS NULL", (project_id,))
    if not row or not k or k != row["public_key"]:
        return HTMLResponse(_not_found_page("미리보기를 열 수 없습니다", "편집 화면에서 다시 열어 주세요."), status_code=404)
    index = build_path(project_id) / "index.html"
    if not index.is_file():
        # 생성 중에는 iframe이 404를 콘솔에 남기지 않도록 200 + 자동 새로고침 안내를 준다.
        return HTMLResponse(
            "<!doctype html><html lang=ko><meta charset=utf-8>"
            "<meta name=viewport content='width=device-width,initial-scale=1'>"
            "<meta http-equiv=refresh content='2'>"
            "<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#F7F6F2;"
            "color:#6B6A64;font:14px/1.6 Pretendard,system-ui,sans-serif;text-align:center}"
            ".d{width:18px;height:18px;border:2px solid #E4E1D8;border-top-color:#1F5C48;border-radius:50%;"
            "animation:s .8s linear infinite;margin:0 auto 10px}@keyframes s{to{transform:rotate(360deg)}}</style>"
            "<div><div class=d></div>앱을 준비하고 있습니다</div></html>",
            headers={"Cache-Control": "no-store", "X-Frame-Options": "SAMEORIGIN"})
    html = index.read_text(encoding="utf-8").replace("<!--MB_HEAD-->", "")
    # 상대 자산 요청에도 키를 붙여, 프로젝트 ID만 아는 제3자가 번들을 가져가지 못하게 한다.
    html = html.replace("./app.js", f"./app.js?k={k}").replace("./app.css", f"./app.css?k={k}")
    return HTMLResponse(html, headers={"Cache-Control": "no-store", "X-Frame-Options": "SAMEORIGIN"})


@router.get("/preview/{project_id}/{asset:path}")
def preview_asset(project_id: str, asset: str, k: str = ""):
    row = db.q1("SELECT public_key FROM projects WHERE id = ? AND deleted_at IS NULL", (project_id,))
    if not row or not k or k != row["public_key"]:
        return Response(status_code=404)
    target = _safe_file(build_path(project_id), asset)
    return _file(target, cache="no-cache") if target else Response(status_code=404)


def _not_found_page(title: str, message: str) -> str:
    return f"""<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{escape(title)}</title>
<style>body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#F7F6F2;color:#111110;
font:16px/1.65 Pretendard,-apple-system,system-ui,sans-serif}}main{{max-width:32rem;padding:2rem}}
h1{{font-size:1.6rem;letter-spacing:-.02em}}p{{color:#6B6A64}}a{{color:#1F5C48}}</style>
<main><h1>{escape(title)}</h1><p>{escape(message)}</p><a href="/">Moon Builder Cloud로 이동</a></main></html>"""


# ── SPA ───────────────────────────────────────────────────────────────────

@router.get("/assets/{asset:path}")
def web_assets(asset: str):
    target = _safe_file(WEB / "assets", asset)
    if not target:
        return Response(status_code=404)
    # 샌드박스(opaque origin) 안의 퍼블리시 앱도 폰트를 불러갈 수 있게 한다.
    return _file(target, cache="public, max-age=86400", cors=True)


@router.get("/app.css")
def app_css():
    return _file(WEB / "app.css", cache="public, max-age=300")


@router.get("/app.js")
def app_js():
    return _file(WEB / "app.js", cache="public, max-age=300")


@router.get("/pages/{asset:path}")
def page_js(asset: str):
    target = _safe_file(WEB / "pages", asset)
    return _file(target, cache="public, max-age=300") if target else Response(status_code=404)


@router.get("/favicon.ico")
def favicon_ico():
    target = WEB / "assets" / "favicon.svg"
    if not target.is_file():
        return Response(status_code=404)
    return Response(target.read_bytes(), media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})


@router.get("/favicon.svg")
def favicon():
    target = WEB / "assets" / "favicon.svg"
    return _file(target, cache="public, max-age=86400") if target.is_file() else Response(status_code=404)


@router.get("/robots.txt", response_class=PlainTextResponse)
def robots():
    return f"User-agent: *\nAllow: /\nDisallow: /app\nDisallow: /admin\nDisallow: /api\nSitemap: {settings.base_url}/sitemap.xml\n"


@router.get("/sitemap.xml")
def sitemap():
    rows = db.q("SELECT slug, updated_at FROM projects WHERE published_at IS NOT NULL AND deleted_at IS NULL "
                "ORDER BY published_at DESC LIMIT 500")
    urls = [f"{settings.base_url}/", f"{settings.base_url}/pricing", f"{settings.base_url}/explore"]
    urls += [f"{settings.base_url}/p/{r['slug']}/" for r in rows if r["slug"]]
    body = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<urlset xmlns=\"http://www.sitemaps.org/schemas/sitemap/0.9\">\n"
    body += "".join(f"<url><loc>{escape(u)}</loc></url>\n" for u in urls) + "</urlset>"
    return Response(body, media_type="application/xml", headers={"Cache-Control": "public, max-age=3600"})


SPA_PREFIXES = ("/", "/login", "/signup", "/pricing", "/terms", "/privacy", "/explore", "/app", "/admin",
                "/checkout", "/forgot-password")


@router.get("/{page:path}")
def spa(page: str):
    path = "/" + (page or "").strip("/")
    if path != "/" and not any(path == p or path.startswith(p + "/") for p in SPA_PREFIXES[1:]):
        return HTMLResponse(_not_found_page("페이지를 찾을 수 없습니다", "주소를 확인해 주세요."), status_code=404)
    index = WEB / "index.html"
    if not index.is_file():
        return HTMLResponse(_not_found_page("준비 중입니다", "잠시 뒤 다시 시도해 주세요."), status_code=503)
    return FileResponse(index, media_type="text/html; charset=utf-8",
                        headers={"Cache-Control": "no-cache", "X-Frame-Options": "DENY"})
