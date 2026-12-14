"""앱 데이터 저장소 — 소유자/공개 API, 격리·쿼터·시드."""
from __future__ import annotations

import json

from conftest import create_project


def public_base(user, project) -> str:
    return f"/api/public/apps/{project['publicKey']}"


def test_public_crud_and_cors(new_user):
    user = new_user()
    project = create_project(user)
    base = public_base(user, project)

    summary = user.get(base)
    assert summary.status_code == 200
    assert summary.headers["access-control-allow-origin"] == "*"
    assert summary.json()["total"] == 0

    created = user.post(f"{base}/todos", json={"title": "세법 기출", "done": False})
    assert created.status_code == 200, created.text
    item = created.json()["item"]
    assert item["id"].startswith("itm_") and item["title"] == "세법 기출"

    listed = user.get(f"{base}/todos?sort=createdAt&order=asc&limit=10").json()
    assert listed["total"] == 1 and listed["items"][0]["id"] == item["id"]

    patched = user.patch(f"{base}/todos/{item['id']}", json={"done": True}).json()["item"]
    assert patched["done"] is True and patched["title"] == "세법 기출"

    assert user.get(f"{base}/todos/{item['id']}").json()["item"]["done"] is True
    assert user.delete(f"{base}/todos/{item['id']}").status_code == 200
    assert user.get(f"{base}/todos").json()["total"] == 0


def test_seed_if_empty_and_reset(new_user):
    user = new_user()
    project = create_project(user)
    base = public_base(user, project)
    seed = [{"title": f"항목 {i}", "done": i % 2 == 0} for i in range(8)]

    first = user.post(f"{base}/todos/_seed", json={"items": seed}).json()
    assert first["seeded"] is True and first["total"] == 8
    second = user.post(f"{base}/todos/_seed", json={"items": seed}).json()
    assert second["seeded"] is False and len(second["items"]) == 8

    reset = user.post(f"/api/projects/{project['id']}/db/_reset", json={"collection": "todos"}).json()
    assert reset["removed"] == 8
    assert user.post(f"{base}/_reset", json={}).status_code == 403
    third = user.post(f"{base}/todos/_seed", json={"items": seed}).json()
    assert third["seeded"] is True


def test_public_validation_and_quota(new_user):
    user = new_user()
    project = create_project(user)
    base = public_base(user, project)

    assert user.get("/api/public/apps/" + "0" * 32).status_code == 404
    assert user.get(f"{base}/BadName").status_code == 400
    assert user.post(f"{base}/todos", json={"title": "x", "_bad": 1, "id": "hack"}).json()["item"]["id"] != "hack"
    assert user.post(f"{base}/todos", json={}).status_code == 400
    big = {"title": "x" * 210_000}
    assert user.post(f"{base}/todos", json=big).status_code == 413
    raw = '{"title": NaN}'
    assert user.post(f"{base}/todos", content=raw, headers={"Content-Type": "application/json"}).status_code == 400


def test_apps_are_isolated(new_user, second_client):
    from conftest import Api
    owner = new_user(plan="pro")
    first = create_project(owner)
    second = create_project(owner)
    owner.post(f"{public_base(owner, first)}/notes", json={"body": "첫 앱"})
    assert owner.get(f"{public_base(owner, first)}/notes").json()["total"] == 1
    assert owner.get(f"{public_base(owner, second)}/notes").json()["total"] == 0

    intruder = Api(second_client).sign("db-intruder@example.com")
    assert intruder.get(f"/api/projects/{first['id']}/db").status_code == 404
    assert intruder.get(f"/api/projects/{first['id']}/db/notes").status_code == 404


def test_owner_db_filters_and_reset(new_user):
    user = new_user()
    project = create_project(user)
    base = f"/api/projects/{project['id']}/db"
    items = [
        {"title": "세법", "amount": 12000, "done": False},
        {"title": "회계", "amount": 8000, "done": True},
        {"title": "세법 모의고사", "amount": 30000, "done": True},
    ]
    assert user.post(f"{base}/transactions", json=items).status_code == 200
    only_done = user.get(f"{base}/transactions?filter={json.dumps({'done': True})}").json()
    assert only_done["total"] == 2
    search = user.get(f"{base}/transactions?q=세법").json()
    assert search["total"] == 2
    sorted_by_amount = user.get(f"{base}/transactions?sort=amount&order=desc").json()["items"]
    assert [i["amount"] for i in sorted_by_amount] == [30000, 12000, 8000]

    summary = user.get(base).json()
    assert summary["ok"] is True and summary["collections"][0]["name"] == "transactions"
    reset = user.post(f"{base}/_reset", json={}).json()
    assert reset["removed"] == 3
    assert user.get(base).json()["total"] == 0
