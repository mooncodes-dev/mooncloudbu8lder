"""어드민 권한·지표·사용자 조정."""
from __future__ import annotations

from conftest import create_project


def test_admin_requires_role(client, new_user, second_client):
    user = new_user()
    for path in ("/api/admin/overview", "/api/admin/users", "/api/admin/projects", "/api/admin/jobs",
                 "/api/admin/ledger", "/api/admin/health"):
        assert user.get(path).status_code == 403
    assert second_client.get("/api/admin/overview").status_code == 401


def test_admin_overview_and_lists(admin_user, new_user):
    user = new_user(plan="pro")
    create_project(user)
    overview = admin_user.get("/api/admin/overview")
    assert overview.status_code == 200
    data = overview.json()
    assert data["kpis"]["users"] >= 2
    assert data["kpis"]["generations"] >= 1
    assert 0 <= data["kpis"]["successRate"] <= 100
    assert len(data["series"]["signups"]) == 14
    assert len(data["series"]["revenue"]) == 6
    assert data["health"]["version"] == "1.0.0"

    users = admin_user.get("/api/admin/users?q=example.com").json()["items"]
    assert users and users[0]["user"]["email"]
    projects = admin_user.get("/api/admin/projects").json()["items"]
    assert any(p["built"] for p in projects)
    jobs = admin_user.get("/api/admin/jobs?status=done").json()["items"]
    assert jobs and jobs[0]["status"] == "done"
    ledger = admin_user.get("/api/admin/ledger").json()["items"]
    assert any(row["kind"] == "generation" for row in ledger)


def test_admin_can_adjust_user_but_not_self_demote(admin_user, new_user):
    target = new_user()
    uid = target.user["id"]
    patched = admin_user.patch(f"/api/admin/users/{uid}", json={"plan": "studio", "creditsDelta": 20})
    assert patched.status_code == 200, patched.text
    assert patched.json()["user"]["plan"] == "studio"
    me = target.get("/api/auth/me").json()["user"]
    assert me["credits"] == 25 and me["plan"] == "studio"

    suspended = admin_user.patch(f"/api/admin/users/{uid}", json={"status": "suspended"})
    assert suspended.status_code == 200
    assert target.get("/api/projects").status_code == 401

    demote = admin_user.patch(f"/api/admin/users/{admin_user.user['id']}", json={"role": "user"})
    assert demote.status_code == 409
    invalid = admin_user.patch(f"/api/admin/users/{uid}", json={"plan": "platinum"})
    assert invalid.status_code == 422
    too_much = admin_user.patch(f"/api/admin/users/{uid}", json={"creditsDelta": 99999})
    assert too_much.status_code == 422


def test_admin_unpublish(admin_user, new_user):
    user = new_user()
    project = create_project(user)
    user.post(f"/api/projects/{project['id']}/publish", json={})
    slug = user.get(f"/api/projects/{project['id']}").json()["project"]["slug"]
    assert user.get(f"/p/{slug}/").status_code == 200
    assert admin_user.post(f"/api/admin/projects/{project['id']}/unpublish").status_code == 200
    assert user.get(f"/p/{slug}/").status_code == 404


def test_bootstrap_admin_emails_promotes_listed_accounts(client, new_user, monkeypatch):
    """MB_ADMIN_EMAILS: 기동 시 지정 계정만 관리자로 승격하고, 가입 자체는 일반 사용자로 둔다."""
    from server.app import admin, db
    from server.app.config import settings

    user_client = new_user()
    email = db.q1("SELECT email FROM users ORDER BY created_at DESC LIMIT 1")["email"]
    monkeypatch.setattr(settings, "admin_emails", (email, "nobody@example.com"))
    promoted = admin.bootstrap_admin_emails()
    assert promoted == [email]
    assert db.q1("SELECT role FROM users WHERE email = ?", (email,))["role"] == "admin"
    assert user_client.get("/api/admin/overview").status_code == 200
    # 같은 목록으로 다시 기동해도 중복 승격/감사 기록이 생기지 않는다.
    assert admin.bootstrap_admin_emails() == []
