"""pytest 공통 — 임시 SQLite, Mock 생성기, 빠른 해시."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLAYWRIGHT_NODE = Path("/workspace/.local/lib/python3.12/site-packages/playwright/driver/node")
NODE = str(PLAYWRIGHT_NODE) if PLAYWRIGHT_NODE.exists() else "node"

os.environ.update({
    "MB_ENV": "test",
    "MB_SECRET_KEY": "test-secret-key-0123456789-abcdefghijklmnop",
    "MB_PROVIDER": "mock",
    "MB_SEED_DEMO": "0",
    "MB_PBKDF2_ITERATIONS": "1200",
    "MB_MOCK_DELAY": "0",
    "MB_NODE_BIN": NODE,
    "MB_RUNTIME_DIR": str(ROOT / "runtime"),
    "MB_BASE_URL": "http://testserver",
    "MB_LOG_LEVEL": "error",
    "MB_GENERATION_TIMEOUT": "60",
})
# 개발 셸·배포 환경변수가 테스트로 새어 들어오지 않게 한다(브리지 토큰·게이트웨이 설정이 있으면 업스트림 목록이 달라짐).
for _leaked in ("MB_MUSE_BRIDGE_TOKEN", "MB_MUSE_BRIDGE_TIMEOUT", "MB_MUSE_BRIDGE_ONLINE_WINDOW",
                "MB_SUB2API_URL", "MB_SUB2API_KEY", "MB_SUB2API_MODELS", "MB_SUB2API_MODE",
                "MB_SUB2API_REASONING", "MB_SUB2API2_URL", "MB_SUB2API2_KEY", "MB_SUB2API2_MODELS",
                "MB_SUB2API2_MODE", "MB_SUB2API2_REASONING", "MB_FAST_ROUTE_PRIMARY_MODELS",
                "MB_FAST_ROUTE_REPAIR_MODEL", "MB_FAST_ROUTE_REPAIR_ATTEMPTS", "MB_FAST_ROUTE_TIMEOUT",
                "MB_FAST_ROUTE_MUSE_TIMEOUT", "MB_OW_URL", "MB_OW_KEY", "MB_OW_MODELS", "MB_OW_MODE",
                "MB_OW_REASONING", "MB_PIPELINE_ARCHITECT_MODELS"):
    os.environ.pop(_leaked, None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from server.app import db  # noqa: E402
from server.app.main import app  # noqa: E402

PASSWORD = "Passw0rd!2026"


@pytest.fixture()
def client(tmp_path):
    db.reset_for_tests(str(tmp_path / "test.sqlite"))
    with TestClient(app) as c:
        yield c
    db.close_db()


class Api:
    """테스트용 사용자 세션 — CSRF 헤더를 자동으로 붙인다."""

    def __init__(self, client: TestClient):
        self.client = client
        self.csrf = ""
        self.user: dict = {}

    def sign(self, email: str, name: str = "테스터", password: str = PASSWORD) -> "Api":
        res = self.client.post("/api/auth/signup", json={"email": email, "name": name, "password": password})
        assert res.status_code == 201, res.text
        data = res.json()
        self.csrf = data["csrf"]
        self.token = data.get("token", "")
        self.user = data["user"]
        self.client.headers.update({"X-CSRF-Token": self.csrf})
        return self

    def login(self, email: str, password: str = PASSWORD) -> "Api":
        res = self.client.post("/api/auth/login", json={"email": email, "password": password})
        assert res.status_code == 200, res.text
        self.csrf = res.json()["csrf"]
        self.token = res.json().get("token", "")
        self.user = res.json()["user"]
        self.client.headers.update({"X-CSRF-Token": self.csrf})
        return self

    def get(self, path, **kw):
        return self.client.get(path, **kw)

    def post(self, path, json=None, **kw):
        return self.client.post(path, json=json, **kw)

    def patch(self, path, json=None, **kw):
        return self.client.patch(path, json=json, **kw)

    def delete(self, path, **kw):
        return self.client.delete(path, **kw)


@pytest.fixture()
def new_user(client):
    counter = {"n": 0}

    def make(plan: str = "free", role: str = "user", credits: int | None = None) -> Api:
        counter["n"] += 1
        api = Api(client).sign(f"user{counter['n']}-{int(time.time() * 1000) % 100000}@example.com")
        if plan != "free" or role != "user" or credits is not None:
            changes = {"plan": plan, "role": role}
            if credits is not None:
                changes["credits"] = credits
            db.update("users", api.user["id"], changes)
            api.user.update(changes)
        return api

    return make


@pytest.fixture()
def admin_user(client):
    """관리자는 별도 쿠키 세션을 쓴다(다른 사용자 세션과 섞이지 않게)."""
    c = TestClient(app)
    api = Api(c).sign("admin@example.com", "관리자")
    db.update("users", api.user["id"], {"role": "admin", "plan": "studio", "credits": 400})
    api.user.update({"role": "admin", "plan": "studio", "credits": 400})
    yield api
    c.close()


def wait_job(client: TestClient, job_id: str, timeout: float = 60.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        res = client.get(f"/api/jobs/{job_id}")
        assert res.status_code == 200, res.text
        data = res.json()
        if data["status"] in ("done", "error", "canceled"):
            return data
        time.sleep(0.15)
    raise AssertionError(f"job timeout: {job_id}")


def create_project(api: Api, prompt: str = "공부 기록을 남기는 앱을 만들어 줘", template_id: str | None = "study-planner") -> dict:
    body = {"prompt": prompt, "name": "테스트 앱"}
    if template_id:
        body["templateId"] = template_id
    res = api.post("/api/projects", json=body)
    assert res.status_code == 201, res.text
    data = res.json()
    job = wait_job(api.client, data["jobId"])
    assert job["status"] == "done", job
    project = api.get(f"/api/projects/{data['project']['id']}").json()["project"]
    return project


def clear_limits() -> None:
    db.x("DELETE FROM rate_events")


@pytest.fixture()
def second_client():
    """같은 앱에 붙는 별도 쿠키 세션(권한 격리 테스트용)."""
    c = TestClient(app)
    yield c
    c.close()
