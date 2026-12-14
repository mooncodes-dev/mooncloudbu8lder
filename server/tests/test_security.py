"""보안 헤더·CSRF·IDOR·SSRF·XSS·SQL 주입·경로 탈출."""
from __future__ import annotations

import json

from conftest import create_project


def test_security_headers(client):
    page = client.get("/")
    assert page.status_code == 200
    assert page.headers["x-content-type-options"] == "nosniff"
    assert page.headers["x-frame-options"] == "DENY"
    csp = page.headers["content-security-policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert "object-src 'none'" in csp and "base-uri 'none'" in csp
    assert page.headers["referrer-policy"] == "strict-origin-when-cross-origin"

    api = client.get("/api/templates")
    assert api.headers["cache-control"] == "no-store" or "max-age" in api.headers.get("cache-control", "")
    # 일반 API에는 CORS를 열지 않는다.
    assert "access-control-allow-origin" not in api.headers


def test_no_secret_leak_in_public_endpoints(client):
    res = client.get("/api/health")
    body = res.text.lower()
    for secret in ("gateway_key", "stripe", "secret_key", "password_hash", "pbkdf2"):
        assert secret not in body
    config = client.get("/api/public/config").json()
    assert "gatewayKey" not in config and "secretKey" not in config


def test_published_page_escapes_metadata(new_user):
    user = new_user()
    project = create_project(user)
    user.patch(f"/api/projects/{project['id']}", json={"name": "<script>alert(1)</script>"})
    user.post(f"/api/projects/{project['id']}/publish", json={})
    slug = user.get(f"/api/projects/{project['id']}").json()["project"]["slug"]
    page = user.get(f"/p/{slug}/").text
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page


def test_asset_path_traversal_is_blocked(new_user):
    user = new_user()
    project = create_project(user)
    user.post(f"/api/projects/{project['id']}/publish", json={})
    slug = user.get(f"/api/projects/{project['id']}").json()["project"]["slug"]
    for path in (f"/p/{slug}/%2e%2e%2f%2e%2e%2fapp.js", f"/p/{slug}/%2e%2e/%2e%2e/web/app.js",
                 f"/preview/{project['id']}/%2e%2e/test.sqlite"):
        res = user.get(path)
        assert res.status_code in (400, 404), (path, res.status_code)


def test_web_fetch_ssrf_guard():
    import asyncio
    from server.app import tools
    for target in ("http://127.0.0.1:8090/", "http://localhost:22", "http://169.254.169.254/latest/meta-data",
                   "file:///etc/passwd", "http://10.0.0.1/"):
        result = asyncio.run(tools.call("web_fetch", {"url": target}))
        assert result["ok"] is False, target


def test_sql_injection_attempts_are_parameterized(new_user):
    user = new_user()
    project = create_project(user)
    base = f"/api/projects/{project['id']}/db"
    user.post(f"{base}/notes", json={"title": "safe"})
    for sort in ("createdAt; DROP TABLE users;--", "1=1", "title' OR 1=1--"):
        res = user.get(f"{base}/notes?sort={sort}")
        assert res.status_code == 200
    assert user.get("/api/auth/me").status_code == 200  # 테이블이 살아 있다
    payload = json.dumps({"title": "' OR 1=1 --"})
    user.post(f"{base}/notes", content=payload, headers={"Content-Type": "application/json"})
    assert user.get(f"{base}/notes").json()["total"] == 2


def test_gateway_key_not_exposed_to_client(new_user):
    user = new_user()
    project = create_project(user)
    detail = user.get(f"/api/projects/{project['id']}").text
    assert "moon_sk" not in detail and "Bearer" not in detail
    preview = user.get(project["previewUrl"]).text
    assert "moon_sk" not in preview and "__MB_APP_ID__" in preview


def test_logout_clears_cookies(client):
    from conftest import Api
    api = Api(client).sign("cookie@example.com")
    res = client.post("/api/auth/logout", headers={"X-CSRF-Token": api.csrf})
    assert res.status_code == 200
    cookies = " ".join(res.headers.get_list("set-cookie"))
    assert "mb_session=" in cookies and ("Max-Age=0" in cookies or "expires=" in cookies.lower())


def test_published_and_preview_are_sandboxed(client, new_user):
    user = new_user()
    project = create_project(user)
    user.post(f"/api/projects/{project['id']}/publish", json={})
    slug = user.get(f"/api/projects/{project['id']}").json()["project"]["slug"]
    page = user.get(f"/p/{slug}/")
    csp = page.headers["content-security-policy"]
    assert "sandbox allow-scripts" in csp
    assert "allow-same-origin" not in csp
    preview = user.get(project["previewUrl"])
    assert "sandbox allow-scripts" in preview.headers["content-security-policy"]


def test_public_app_cannot_destroy_data(client, new_user):
    user = new_user()
    project = create_project(user)
    base = f"/api/public/apps/{project['publicKey']}"
    user.post(f"{base}/notes", json={"body": "중요한 기록"})
    assert user.post(f"{base}/_reset", json={}).status_code == 403
    assert user.delete(f"{base}/notes").status_code == 403
    assert user.get(f"{base}/notes").json()["total"] == 1


def test_unpublish_rotates_public_key(client, new_user):
    user = new_user()
    project = create_project(user)
    base = f"/api/public/apps/{project['publicKey']}"
    assert user.get(base).status_code == 200
    user.post(f"/api/projects/{project['id']}/publish", json={})
    user.delete(f"/api/projects/{project['id']}/publish")
    assert user.get(base).status_code == 404
    fresh = user.get(f"/api/projects/{project['id']}").json()["project"]["publicKey"]
    assert fresh != project["publicKey"]
    assert user.get(f"/api/public/apps/{fresh}").status_code == 200


def test_signup_never_auto_promotes_admin(client, monkeypatch):
    from server.app.config import settings
    monkeypatch.setattr(settings, "admin_emails", ("boss@example.com",))
    res = client.post("/api/auth/signup", json={"email": "boss@example.com", "name": "보스", "password": "Passw0rd!2026"})
    assert res.status_code == 201 and res.json()["user"]["role"] == "user"


def test_production_blocks_sandbox_payments(client, new_user, monkeypatch):
    from server.app.config import settings
    user = new_user()
    monkeypatch.setattr(settings, "allow_sandbox_payments", False)
    res = user.post("/api/billing/checkout", json={"plan": "pro", "provider": "sandbox"})
    assert res.status_code == 503 and res.json()["error"]["code"] == "sandbox_disabled"


def test_cross_origin_login_is_rejected(client):
    res = client.post("/api/auth/login", json={"email": "a@b.com", "password": "x"},
                      headers={"Origin": "https://evil.example"})
    assert res.status_code == 403 and res.json()["error"]["code"] == "origin"


def test_mcp_data_tool_requires_owner(client, new_user, second_client):
    user = new_user()
    project = create_project(user)
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": "app_db_schema", "arguments": {"app_id": project["id"]}}}
    outsider = second_client.post("/api/mcp", json=payload)
    assert outsider.status_code == 200
    assert "error" in outsider.json()
    owner = user.post("/api/mcp", json=payload)
    assert "result" in owner.json()


def test_client_ip_wildcard_trust_uses_nearest_hop(monkeypatch):
    """MB_TRUSTED_PROXIES=* (Render 등 프록시 뒤 배포): 마지막 홉을 실제 클라이언트로 본다.

    클라이언트가 앞에 붙인 X-Forwarded-For 값은 무시해야 레이트리밋을 우회할 수 없다.
    """
    from starlette.requests import Request

    from server.app import http as http_mod
    from server.app.config import settings

    monkeypatch.setattr(settings, "trusted_proxies", ("*",))
    scope = {"type": "http", "method": "GET", "path": "/",
             "client": ("10.0.0.7", 41234),
             "headers": [(b"x-forwarded-for", b"1.2.3.4, 5.6.7.8")]}
    assert http_mod.client_ip(Request(scope)) == "5.6.7.8"

    scope_real = {"type": "http", "method": "GET", "path": "/",
                  "client": ("10.0.0.7", 41234),
                  "headers": [(b"x-real-ip", b"9.9.9.9")]}
    assert http_mod.client_ip(Request(scope_real)) == "9.9.9.9"


def test_client_ip_ignores_headers_from_untrusted_peer(monkeypatch):
    from starlette.requests import Request

    from server.app import http as http_mod
    from server.app.config import settings

    monkeypatch.setattr(settings, "trusted_proxies", ("127.0.0.1", "::1"))
    scope = {"type": "http", "method": "GET", "path": "/",
             "client": ("203.0.113.5", 5000),
             "headers": [(b"x-forwarded-for", b"1.2.3.4")]}
    assert http_mod.client_ip(Request(scope)) == "203.0.113.5"


def test_public_config_demo_flag_follows_seed_setting(client, monkeypatch):
    """데모 계정 안내는 시드가 켜진 서버에서만 노출된다(운영에서 자격증명 힌트 금지)."""
    from server.app.config import settings

    monkeypatch.setattr(settings, "seed_demo", False)
    assert client.get("/api/public/config").json()["demo"] is False
    monkeypatch.setattr(settings, "seed_demo", True)
    assert client.get("/api/public/config").json()["demo"] is True
