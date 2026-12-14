"""인증·세션·CSRF·비밀번호 변경."""
from __future__ import annotations

from conftest import Api, PASSWORD, clear_limits


def test_signup_login_me_and_secure_cookie(client):
    res = client.post("/api/auth/signup", json={"email": "A@B.com", "name": "문하늘", "password": PASSWORD})
    assert res.status_code == 201
    data = res.json()
    assert data["user"]["email"] == "a@b.com"
    assert data["user"]["credits"] == 5
    assert data["token"] and data["csrf"]
    assert "password_hash" not in res.text and PASSWORD not in res.text
    cookies = res.headers.get_list("set-cookie")
    session = next(c for c in cookies if c.startswith("mb_session="))
    assert "HttpOnly" in session and "SameSite=lax" in session
    csrf_cookie = next(c for c in cookies if c.startswith("mb_csrf="))
    assert "HttpOnly" not in csrf_cookie

    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["limits"]["apps"] == 2
    assert me.json()["usage"]["projects"] == 0

    out = client.post("/api/auth/logout", headers={"X-CSRF-Token": data["csrf"]})
    assert out.status_code == 200
    assert client.get("/api/auth/me").status_code == 401


def test_duplicate_email_and_validation(client):
    clear_limits()
    Api(client).sign("dup@example.com")
    clear_limits()
    dup = client.post("/api/auth/signup", json={"email": "dup@example.com", "name": "x", "password": PASSWORD})
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "email_taken"
    weak = client.post("/api/auth/signup", json={"email": "weak@example.com", "name": "x", "password": "short"})
    assert weak.status_code == 422 and weak.json()["error"]["code"] == "invalid_password"
    bad = client.post("/api/auth/signup", json={"email": "not-an-email", "name": "x", "password": PASSWORD})
    assert bad.status_code == 422


def test_login_generic_error_and_rate_limit(client):
    clear_limits()
    Api(client).sign("login@example.com")
    wrong = client.post("/api/auth/login", json={"email": "login@example.com", "password": "WrongPass1"})
    assert wrong.status_code == 401
    assert wrong.json()["error"]["message"] == "이메일 또는 비밀번호가 올바르지 않습니다."
    unknown = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": PASSWORD})
    assert unknown.status_code == 401 and unknown.json()["error"]["message"] == wrong.json()["error"]["message"]

    clear_limits()
    for _ in range(10):
        assert client.post("/api/auth/login", json={"email": "login@example.com", "password": "WrongPass1"}).status_code == 401
    blocked = client.post("/api/auth/login", json={"email": "login@example.com", "password": "WrongPass1"})
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) > 0


def test_csrf_required_for_cookie_mutations(client):
    api = Api(client).sign("csrf@example.com")
    client.headers.pop("X-CSRF-Token")
    denied = client.post("/api/projects", json={"prompt": "테스트 앱을 만들어 줘"})
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "csrf"
    allowed = client.post("/api/projects", json={"prompt": "테스트 앱을 만들어 줘"},
                          headers={"X-CSRF-Token": api.csrf})
    assert allowed.status_code == 201

    # Bearer 인증은 CSRF 면제
    token = api.client.post("/api/auth/login", json={"email": "csrf@example.com", "password": PASSWORD}).json()["token"]
    client.cookies.clear()
    res = client.get("/api/projects", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200


def test_password_change_revokes_other_sessions(client):
    api = Api(client).sign("pw@example.com")
    other_token = api.token  # 가입 때 만든 첫 세션
    second = client.post("/api/auth/login", json={"email": "pw@example.com", "password": PASSWORD})
    assert second.status_code == 200
    api.csrf = second.json()["csrf"]
    client.headers.update({"X-CSRF-Token": api.csrf})

    changed = client.post("/api/auth/password", headers={"X-CSRF-Token": api.csrf},
                          json={"currentPassword": PASSWORD, "newPassword": "NewPassw0rd!"})
    assert changed.status_code == 200
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {other_token}"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "pw@example.com", "password": PASSWORD}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "pw@example.com", "password": "NewPassw0rd!"}).status_code == 200


def test_profile_update_and_validation(client):
    api = Api(client).sign("profile@example.com")
    ok = api.patch("/api/auth/profile", json={"name": "새 이름"})
    assert ok.status_code == 200 and ok.json()["user"]["name"] == "새 이름"
    bad = api.patch("/api/auth/profile", json={"name": ""})
    assert bad.status_code == 422
    assert api.get("/api/auth/me").json()["user"]["name"] == "새 이름"


def test_suspended_user_cannot_use_session(client):
    from server.app import db
    api = Api(client).sign("susp@example.com")
    db.update("users", api.user["id"], {"status": "suspended"})
    assert api.get("/api/projects").status_code == 401
