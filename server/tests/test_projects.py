"""프로젝트 생성·버전·빌드·퍼블리시와 소유권 격리(IDOR)."""
from __future__ import annotations

import json

from conftest import Api, PASSWORD, clear_limits, create_project, wait_job


def test_create_project_generates_build_and_version(new_user):
    user = new_user()
    project = create_project(user)
    assert project["status"] == "ready"
    assert project["currentVersion"] == 1

    detail = user.get(f"/api/projects/{project['id']}").json()
    paths = {f["path"] for f in detail["files"]}
    assert {"src/App.tsx", "src/main.tsx", "src/index.css", "src/lib/db.ts"} <= paths
    assert len(detail["versions"]) == 1 and detail["versions"][0]["buildOk"] is True

    preview = user.get(project["previewUrl"])
    assert preview.status_code == 200 and "app.js" in preview.text
    asset = user.get(f"/preview/{project['id']}/app.js?k={project['publicKey']}")
    assert asset.status_code == 200 and len(asset.content) > 1000
    assert user.get(f"/preview/{project['id']}/app.js").status_code == 404
    wrong = user.get(f"/preview/{project['id']}/?k=nope")
    assert wrong.status_code == 404


def test_publish_page_og_badge_and_unpublish(new_user):
    user = new_user()
    project = create_project(user)
    res = user.post(f"/api/projects/{project['id']}/publish", json={})
    assert res.status_code == 200, res.text
    slug = res.json()["slug"]
    assert example_url(res.json()["url"])

    page = user.get(f"/p/{slug}/")
    assert page.status_code == 200
    assert 'property="og:title"' in page.text
    assert "Moon Builder Cloud로 만듦" in page.text  # Free 배지
    assert user.get(f"/p/{slug}/app.js").status_code == 200
    assert user.get(f"/p/{slug}/../secret").status_code in (404, 400)
    assert user.get(f"/og/{slug}.svg").headers["content-type"].startswith("image/svg+xml")

    unpublish = user.delete(f"/api/projects/{project['id']}/publish")
    assert unpublish.status_code == 200
    assert user.get(f"/p/{slug}/").status_code == 404


def example_url(path: str) -> bool:
    return path.startswith("/p/") and path.endswith("/")


def test_custom_slug_requires_plan_and_is_unique(new_user):
    free = new_user()
    project = create_project(free)
    denied = free.post(f"/api/projects/{project['id']}/publish", json={"slug": "my-app"})
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "plan_limit"

    pro = new_user(plan="pro")
    first = create_project(pro)
    second = create_project(pro)
    ok = pro.post(f"/api/projects/{first['id']}/publish", json={"slug": "my-app"})
    assert ok.status_code == 200 and ok.json()["slug"] == "my-app"
    assert "Moon Builder Cloud로 만듦" not in pro.get("/p/my-app/").text  # Pro는 배지 제거
    taken = pro.post(f"/api/projects/{second['id']}/publish", json={"slug": "my-app"})
    assert taken.status_code == 409 and taken.json()["error"]["code"] == "slug_taken"
    reserved = pro.post(f"/api/projects/{second['id']}/publish", json={"slug": "admin"})
    assert reserved.status_code == 409
    invalid = pro.post(f"/api/projects/{second['id']}/publish", json={"slug": "A B"})
    assert invalid.status_code == 422


def test_versions_restore_and_manual_build(new_user):
    user = new_user(plan="pro")
    project = create_project(user)
    detail = user.get(f"/api/projects/{project['id']}").json()
    files = detail["files"]

    edited = [dict(f) for f in files]
    for item in edited:
        if item["path"] == "src/App.tsx":
            item["content"] = item["content"].replace("집중 기록", "수정된 기록")
    build = user.post(f"/api/projects/{project['id']}/build", json={"files": edited})
    assert build.status_code == 200, build.text
    assert build.json()["versionNo"] == 2

    listed = user.get(f"/api/projects/{project['id']}/versions").json()["items"]
    assert [v["versionNo"] for v in listed] == [2, 1]
    restored = user.post(f"/api/projects/{project['id']}/versions/1/restore")
    assert restored.status_code == 200 and restored.json()["versionNo"] == 3

    bad = user.post(f"/api/projects/{project['id']}/build", json={"files": [{"path": "src/App.tsx", "content": "export default function App( {"}]})
    assert bad.status_code == 422


def test_rename_and_delete(new_user):
    user = new_user()
    project = create_project(user)
    renamed = user.patch(f"/api/projects/{project['id']}", json={"name": "새 이름"})
    assert renamed.status_code == 200 and renamed.json()["project"]["name"] == "새 이름"
    user.post(f"/api/projects/{project['id']}/publish", json={})
    deleted = user.delete(f"/api/projects/{project['id']}")
    assert deleted.status_code == 200
    assert user.get(f"/api/projects/{project['id']}").status_code == 404
    assert user.get("/api/projects").json()["items"] == []


def test_plan_app_limit(new_user):
    free = new_user()
    create_project(free)
    create_project(free)
    third = free.post("/api/projects", json={"prompt": "세 번째 앱을 만들어 줘"})
    assert third.status_code == 403 and third.json()["error"]["code"] == "plan_limit"


def test_insufficient_credits_returns_402(new_user):
    from server.app import db
    user = new_user()
    db.update("users", user.user["id"], {"credits": 0})
    res = user.post("/api/projects", json={"prompt": "앱을 만들어 줘"})
    assert res.status_code == 402
    err = res.json()["error"]
    assert err["code"] == "insufficient_credits" and err["required"] == 1 and err["balance"] == 0
    assert user.get("/api/projects").json()["items"] == []


def test_idor_projects_jobs_versions_db(new_user, second_client):
    owner = new_user()
    project = create_project(owner)
    owner.post(f"/api/projects/{project['id']}/publish", json={})
    intruder = Api(second_client).sign("intruder@example.com")
    pid = project["id"]

    assert intruder.get(f"/api/projects/{pid}").status_code == 404
    assert intruder.patch(f"/api/projects/{pid}", json={"name": "해킹"}).status_code == 404
    assert intruder.delete(f"/api/projects/{pid}").status_code == 404
    assert intruder.post(f"/api/projects/{pid}/generate", json={"prompt": "수정"}).status_code == 404
    assert intruder.post(f"/api/projects/{pid}/publish", json={}).status_code == 404
    assert intruder.delete(f"/api/projects/{pid}/publish").status_code == 404
    assert intruder.get(f"/api/projects/{pid}/versions").status_code == 404
    assert intruder.post(f"/api/projects/{pid}/versions/1/restore").status_code == 404
    assert intruder.get(f"/api/projects/{pid}/db").status_code == 404
    assert intruder.post(f"/api/projects/{pid}/db/todos", json={"title": "x"}).status_code == 404
    job = owner.get(f"/api/projects/{pid}/jobs").json()["items"][0]
    assert intruder.get(f"/api/jobs/{job['id']}").status_code == 404
    assert intruder.get(f"/api/jobs/{job['id']}/events").status_code == 404
    # 퍼블리시된 앱 자체는 공개다(의도된 동작).
    assert intruder.get(f"/p/{project['slug'] or 'focus-log'}/").status_code in (200, 404)


def test_generation_failure_refunds_credit(new_user, monkeypatch):
    from server.app import db, generation
    user = new_user()
    before = user.get("/api/auth/me").json()["user"]["credits"]
    monkeypatch.setattr(generation.sample_app, "build_files", lambda *a, **k: [])
    res = user.post("/api/projects", json={"prompt": "빈 결과를 내는 앱"})
    assert res.status_code == 201
    job = wait_job(user.client, res.json()["jobId"])
    assert job["status"] == "error"
    after = user.get("/api/auth/me").json()["user"]["credits"]
    assert after == before, (before, after)
    refunds = db.q("SELECT * FROM credit_ledger WHERE kind = 'refund'")
    assert len(refunds) == 1 and refunds[0]["delta"] == 1


def test_cancel_refunds(new_user, monkeypatch):
    from server.app import generation

    async def slow(*_args, **_kwargs):
        import asyncio
        await asyncio.sleep(30)
        return [], {}, [], []

    monkeypatch.setattr(generation, "produce", slow)
    user = new_user()
    before = user.get("/api/auth/me").json()["user"]["credits"]
    res = user.post("/api/projects", json={"prompt": "느린 앱"})
    assert res.status_code == 201
    job_id = res.json()["jobId"]
    import time
    time.sleep(0.3)
    cancel = user.post(f"/api/jobs/{job_id}/cancel")
    assert cancel.status_code == 200 and cancel.json()["status"] == "canceled"
    time.sleep(0.3)
    assert user.get("/api/auth/me").json()["user"]["credits"] == before
