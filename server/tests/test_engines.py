"""생성·코드수정 엔진 선택기 — /api/engines, 엔진 해석, 공익 API 엔진(public_only) 검증."""
from __future__ import annotations

import asyncio
import time

import pytest

from server.app import agent_edit, engines, generation, muse_bridge
from server.app.config import CODEX_MODEL, MUSE_MODEL, Upstream, settings

TOKEN = "unit-engine-token-0123456789"
OWNER = {"email": "moon@moonbuilder.cloud", "id": "usr_owner"}
STRANGER = {"email": "someone@example.com", "id": "usr_other"}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    muse_bridge.manager.reset()
    monkeypatch.setattr(settings, "muse_bridge_token", TOKEN)
    monkeypatch.setattr(settings, "codex_owner_emails", ("moon@moonbuilder.cloud",))
    yield
    muse_bridge.manager.reset()


def _online(name: str, model: str):
    muse_bridge.manager.workers[name] = muse_bridge.WorkerState(
        name=name, connected_at=time.time(), last_poll=time.time(), info={"models": model})


def test_list_engines_owner_and_stranger():
    _online("muse1", MUSE_MODEL)
    _online("codex-1", CODEX_MODEL)
    owner_ids = [e["id"] for e in engines.list_engines(OWNER)]
    assert owner_ids == ["auto", "codex-astra", "muse-spark", "public-api"]
    stranger_ids = [e["id"] for e in engines.list_engines(STRANGER)]
    assert "codex-astra" not in stranger_ids and "muse-spark" in stranger_ids
    by_id = {e["id"]: e for e in engines.list_engines(OWNER)}
    assert by_id["muse-spark"]["online"] == 1 and "온라인 1" in by_id["muse-spark"]["status"]
    assert by_id["codex-astra"]["online"] == 1 and "온라인 1" in by_id["codex-astra"]["status"]
    # 오프라인이면 상태에 오프라인·자동 폴백이 표시된다
    muse_bridge.manager.reset()
    off = {e["id"]: e for e in engines.list_engines(OWNER)}
    assert off["muse-spark"]["online"] == 0 and "오프라인" in off["muse-spark"]["status"]


def test_resolve_engines_and_ownership(monkeypatch):
    monkeypatch.setattr(settings, "upstreams", lambda: [
        Upstream(url="https://jarvisai.to/v1", key="k", mode="responses",
                 models=("gpt-6.1-sol", "gpt-6-astra")),
        Upstream(url="muse-bridge://muse-spark", key=TOKEN, mode="muse", models=(MUSE_MODEL,)),
        Upstream(url="muse-bridge://codex-k12", key=TOKEN, mode="muse", models=(CODEX_MODEL,)),
    ])
    assert engines.resolve_create_model("auto", OWNER) == ("", None)
    assert engines.resolve_create_model("muse-spark", STRANGER) == (MUSE_MODEL, None)
    assert engines.resolve_create_model("codex-astra", OWNER) == (CODEX_MODEL, None)
    err_owner = engines.resolve_create_model("codex-astra", STRANGER)
    assert err_owner[0] == "" and "본인 전용" in err_owner[1]
    assert engines.resolve_create_model("public-api", STRANGER) == ("gpt-6.1-sol", None)
    assert engines.resolve_create_model("nope", OWNER)[1] == "알 수 없는 엔진입니다."

    assert engines.resolve_edit_model("auto", OWNER) == ("", None)
    assert engines.resolve_edit_model("muse-spark", STRANGER) == (MUSE_MODEL, None)
    assert engines.resolve_edit_model("codex-astra", OWNER) == (CODEX_MODEL, None)
    assert "본인 전용" in engines.resolve_edit_model("codex-astra", STRANGER)[1]
    assert engines.resolve_edit_model("public-api", STRANGER) == ("public-api", None)


def test_api_engines_endpoint_reflects_owner_and_workers(client, new_user):
    api = new_user(plan="studio")
    res = api.get("/api/engines")
    assert res.status_code == 200
    ids = [e["id"] for e in res.json()["engines"]]
    assert "muse-spark" in ids and "public-api" in ids and "codex-astra" not in ids
    assert res.json()["workers"] == {"museOnline": 0, "codexOnline": 0}
    # 소유자 계정은 codex-astra 도 보고, 워커 수가 반영된다
    _online("codex-1", CODEX_MODEL)
    api.client.headers.pop("X-CSRF-Token", None)
    api.user["email"] = "moon@moonbuilder.cloud"
    from server.app import db

    db.update("users", api.user["id"], {"email": "moon@moonbuilder.cloud"})
    res2 = api.get("/api/engines")
    ids2 = [e["id"] for e in res2.json()["engines"]]
    assert "codex-astra" in ids2 and res2.json()["workers"]["codexOnline"] == 1


def test_create_with_engine_param(client, new_user):
    api = new_user(plan="studio")
    # 알 수 없는 엔진 → 422
    bad = api.post("/api/projects", json={"prompt": "할 일 앱을 만들어 줘", "engine": "nope"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_engine"
    # 비소유자의 codex-astra → 422
    denied = api.post("/api/projects", json={"prompt": "할 일 앱을 만들어 줘", "engine": "codex-astra"})
    assert denied.status_code == 422 and "본인 전용" in denied.json()["error"]["message"]
    # muse-spark 엔진 → 프로젝트 생성 + job (mock provider)
    ok = api.post("/api/projects", json={"prompt": "할 일 앱을 만들어 줘", "name": "엔진앱", "engine": "muse-spark"})
    assert ok.status_code == 201, ok.text
    data = ok.json()
    assert data["jobId"].startswith("job_")
    row = api.get(f"/api/jobs/{data['jobId']}").json()
    assert row["status"] in ("queued", "running", "done", "error")
    # public-api 엔진 → gpt-6.1-sol 로 해석돼 생성
    ok2 = api.post("/api/projects", json={"prompt": "메모 앱을 만들어 줘", "name": "공익앱", "engine": "public-api"})
    assert ok2.status_code == 201, ok2.text


def test_generate_with_engine_param(client, new_user, monkeypatch):
    api = new_user(plan="studio")
    ok = api.post("/api/projects", json={"prompt": "할 일 앱을 만들어 줘", "name": "수정엔진", "engine": "muse-spark"})
    pid = ok.json()["project"]["id"]
    # 잡이 끝나길 기다린다(mock provider)
    job_id = ok.json()["jobId"]
    for _ in range(200):
        job = api.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("done", "error", "canceled"):
            break
        time.sleep(0.05)
    assert job["status"] == "done", job
    bad = api.post(f"/api/projects/{pid}/generate", json={"prompt": "제목 바꿔줘", "engine": "nope"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_engine"
    denied = api.post(f"/api/projects/{pid}/generate", json={"prompt": "제목 바꿔줘", "engine": "codex-astra"})
    assert denied.status_code == 422
    for engine in ("auto", "muse-spark", "public-api"):
        res = api.post(f"/api/projects/{pid}/generate", json={"prompt": "제목 바꿔줘", "engine": engine})
        assert res.status_code == 200, (engine, res.text)
        assert res.json()["jobId"].startswith("job_")
        # 다음 요청 전에 이 잡이 끝날 때까지 기다린다(동시 1잡 제한)
        for _ in range(240):
            j = api.get(f"/api/jobs/{res.json()['jobId']}").json()
            if j["status"] in ("done", "error", "canceled"):
                break
            time.sleep(0.05)


def test_produce_edit_public_engine_runs_public_only_agent(monkeypatch):
    from server.app import agent_edit

    seen = {}

    async def fake_agent(job, project, prompt_text, base_files, set_stage, public_only=False):
        seen["public_only"] = public_only
        return [{"path": "src/App.tsx", "content": "x" * 40}], {"agent": {"model": "gpt-6.1-sol"}}, [], []

    monkeypatch.setattr(settings, "provider", "gateway")
    monkeypatch.setattr(generation, "job_prompt", lambda job_id: "요청")
    monkeypatch.setattr(agent_edit, "run_edit_agent", fake_agent)
    files, meta, _used, _warnings = asyncio.run(generation.produce(
        {"id": "job_t", "kind": "edit", "model": engines.ENGINE_PUBLIC},
        {"id": "prj_t", "name": "앱"}, "prompt", [{"path": "src/App.tsx", "content": "x" * 40}], lambda *_: None))
    assert seen["public_only"] is True and files[0]["path"] == "src/App.tsx"


def test_agent_attempts_public_only_excludes_xingchi_and_muse(monkeypatch):
    monkeypatch.setattr(settings, "agent_url", "https://api.xingchiapi.com/v1/responses")
    monkeypatch.setattr(settings, "agent_key", "xc-key")
    monkeypatch.setattr(settings, "agent_models", ("gpt-6.1-sol", "gpt-6.3-astra"))
    monkeypatch.setattr(settings, "agent_fallback_models", ())
    monkeypatch.setattr(settings, "upstream2_url", "https://jarvisai.to/v1")
    monkeypatch.setattr(settings, "upstream2_key", "jarvis-key")
    monkeypatch.setattr(settings, "upstream2_models", ("gpt-6.1-sol",))
    monkeypatch.setattr(settings, "upstream3_url", "")
    monkeypatch.setattr(settings, "upstream3_key", "")
    monkeypatch.setattr(settings, "upstream4_url", "https://openminds.one/v1")
    monkeypatch.setattr(settings, "upstream4_key", "om-key")
    monkeypatch.setattr(settings, "upstream4_models", ("gpt-6.1-sol",))
    monkeypatch.setattr(settings, "extra_upstreams", (
        Upstream(url="https://kakouai.top/v1/chat/completions", key="kakou-key", mode="chat",
                 models=("gpt-6.3-astra", "gpt-6.1-sol")),
    ))
    monkeypatch.setattr(settings, "agent_last_resort_models", ("gpt-6.3-astra", "gpt-6.1-sol"))

    default_attempts = agent_edit.agent_attempts()
    assert any(up.url.startswith("https://api.xingchiapi") for up, _m in default_attempts)

    public = agent_edit.agent_attempts(public_only=True)
    urls = [up.url for up, _m in public]
    assert not any("xingchiapi" in u for u in urls)
    assert not any(getattr(up, "mode", "") == "muse" for up, _m in public)
    assert urls[0] == "https://kakouai.top/v1/chat/completions" and public[0][1] == "gpt-6.3-astra"
    assert {"https://jarvisai.to/v1", "https://openminds.one/v1"} <= set(urls)
    assert ("https://kakouai.top/v1/chat/completions", "gpt-6.1-sol") in [(u.url, m) for u, m in public]
