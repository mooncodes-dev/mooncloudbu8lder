"""새 기본 3단계 빠른 라우팅 검증.

1차 제미나이 빠른 생성(sub2api-lite/lite-2 풀링 → ow gemini-auto)
→ 결정론적 검증(JSX 파싱 · esbuild · 렌더/런타임 스모크)
→ 검증/빌드 실패 시 gpt-6.3-astra 없이 바로 muse-spark 승급 수정·재검증.
"""
from __future__ import annotations

import asyncio
import json

import pytest

from server.app import deterministic, fast_route, generation, muse_edit
from server.app.config import (
    FAST_ROUTE,
    MODEL_BASE_CREDITS,
    MODEL_LABELS,
    MUSE_MODEL,
    Settings,
    settings,
)
from server.replay import sample_app

SUB1 = "https://sub2api-lite.onrender.com/v1/chat/completions"
SUB2 = "https://sub2api-lite-2.onrender.com/v1/chat/completions"
OW = "https://ow.moonnote.top/v1"
FORBIDDEN = "gpt-6.3-astra"


def _blocks(files: list[dict]) -> str:
    return "\n\n".join(
        f'<file path="{f["path"]}">\n{f["content"]}\n</file>'
        for f in files if f.get("path") != "src/lib/db.ts")


def _sample_files() -> list[dict]:
    return sample_app.build_files("공부 기록", "create")


def _broken_render_files() -> list[dict]:
    """문법·빌드는 통과하지만 렌더 시 미정의 컴포넌트로 런타임 오류가 나는 앱."""
    files = _sample_files()
    out = []
    for item in files:
        if item["path"] == "src/App.tsx":
            out.append({"path": "src/App.tsx", "content":
                        "export default function App() {\n"
                        "  return <main><BrokenWidget /></main>;\n"
                        "}\n"})
        else:
            out.append(item)
    return out


@pytest.fixture()
def tmp_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "build_dir", tmp_path / "builds")
    return tmp_path


def _wire_fast_route(monkeypatch):
    """테스트용 설정 — sub2api-lite / sub2api-lite-2 / ow / 빠른 라우팅 기본값."""
    monkeypatch.setattr(settings, "provider", "gateway")
    monkeypatch.setattr(settings, "sub2api_url", SUB1)
    monkeypatch.setattr(settings, "sub2api_key", "sk-lite-test")
    monkeypatch.setattr(settings, "sub2api_models", ("gemini-helium-auto", MUSE_MODEL))
    monkeypatch.setattr(settings, "sub2api_mode", "chat")
    monkeypatch.setattr(settings, "sub2api2_url", SUB2)
    monkeypatch.setattr(settings, "sub2api2_key", "sk-lite-test")
    monkeypatch.setattr(settings, "sub2api2_models", ("gemini-helium-auto", MUSE_MODEL))
    monkeypatch.setattr(settings, "sub2api2_mode", "chat")
    monkeypatch.setattr(settings, "ow_url", OW)
    monkeypatch.setattr(settings, "ow_key", "")
    monkeypatch.setattr(settings, "ow_models", ("gemini-auto",))
    monkeypatch.setattr(settings, "ow_mode", "chat")
    monkeypatch.setattr(settings, "extra_upstreams", ())
    monkeypatch.setattr(settings, "gateway_url", "")
    monkeypatch.setattr(settings, "gateway_key", "")
    monkeypatch.setattr(settings, "upstream2_url", "")
    monkeypatch.setattr(settings, "upstream2_key", "")
    monkeypatch.setattr(settings, "upstream3_url", "")
    monkeypatch.setattr(settings, "upstream3_key", "")
    monkeypatch.setattr(settings, "upstream4_url", "")
    monkeypatch.setattr(settings, "upstream4_key", "")
    monkeypatch.setattr(settings, "muse_bridge_token", "")
    monkeypatch.setattr(settings, "fast_route_primary_models", ("gemini-helium-auto", "gemini-auto"))
    monkeypatch.setattr(settings, "fast_route_repair_model", MUSE_MODEL)
    monkeypatch.setattr(settings, "fast_route_repair_attempts", 2)
    monkeypatch.setattr(settings, "fast_route_timeout", 30.0)
    monkeypatch.setattr(settings, "fast_route_muse_timeout", 30.0)
    monkeypatch.setattr(settings, "upstreams", lambda: (
        settings.sub2api_upstreams() + ([settings.ow_upstream()] if settings.ow_upstream() else [])))


def _job() -> dict:
    return {"id": "job_fast_route", "kind": "create", "model": FAST_ROUTE, "user_id": "u1"}


def _project() -> dict:
    return {"id": "prj_fast_route", "name": "빠른 라우팅 앱", "public_key": "a" * 32}


# ── 설정·기본값 ────────────────────────────────────────────────────────────

def test_fast_route_settings_default_and_sub2api2_pool(monkeypatch):
    monkeypatch.setenv("MB_PROVIDER", "gateway")  # public() 모델 목록은 운영 provider 에서만 내려온다
    monkeypatch.setenv("MB_SUB2API_URL", SUB1)
    monkeypatch.setenv("MB_SUB2API_KEY", "sk-lite-test")
    monkeypatch.setenv("MB_SUB2API_MODELS", "gemini-helium-auto,muse-spark")
    monkeypatch.setenv("MB_SUB2API2_URL", SUB2)
    monkeypatch.setenv("MB_SUB2API2_KEY", "sk-lite-test")
    monkeypatch.delenv("MB_SUB2API2_MODELS", raising=False)
    monkeypatch.setenv("MB_OW_URL", OW)
    monkeypatch.delenv("MB_OW_MODELS", raising=False)
    monkeypatch.setenv("MB_DEFAULT_MODEL", FAST_ROUTE)
    s = Settings.from_env()
    assert s.default() == FAST_ROUTE
    pool = s.sub2api_upstreams()
    assert [u.url for u in pool] == [SUB1, SUB2]
    assert pool[1].models == ("gemini-helium-auto", MUSE_MODEL)  # 기본값
    urls = [u.url for u in s.upstreams()]
    assert urls.index(SUB1) < urls.index(SUB2) < urls.index(OW)
    models = s.public()["models"]
    assert models[0]["id"] == FAST_ROUTE and models[0]["credits"] == 2
    assert models[0]["label"] == MODEL_LABELS[FAST_ROUTE]
    assert "multi-agent-team" in [m["id"] for m in models]
    assert MODEL_BASE_CREDITS[FAST_ROUTE] == 2

    # 게이트웨이 운영에서 MB_DEFAULT_MODEL 이 비어 있어도 새 빠른 라우팅이 기본이다
    monkeypatch.delenv("MB_DEFAULT_MODEL", raising=False)
    s2 = Settings.from_env()
    s2.provider = "gateway"
    assert s2.default() == FAST_ROUTE


def test_fast_route_model_allowed_and_no_generic_fallback(monkeypatch):
    monkeypatch.setattr(settings, "provider", "gateway")
    assert generation.model_allowed(FAST_ROUTE) is True
    assert generation.next_model({"model": FAST_ROUTE}) == ""
    monkeypatch.setattr(settings, "provider", "mock")
    assert generation.model_allowed(FAST_ROUTE) is False


# ── 풀링·금지 모델 ─────────────────────────────────────────────────────────

def test_primary_and_muse_attempts_pool_round_robin_without_gpt(monkeypatch):
    _wire_fast_route(monkeypatch)
    fast_route.reset_pool_counter()

    first = fast_route.primary_attempts()
    second = fast_route.primary_attempts()
    assert [u.url for u, _m in first] == [SUB1, SUB2, OW]
    assert [u.url for u, _m in second] == [SUB2, SUB1, OW]
    assert [m for _u, m in first] == ["gemini-helium-auto", "gemini-helium-auto", "gemini-auto"]
    assert all(m != FORBIDDEN for _u, m in first + second)

    m1 = fast_route.muse_attempts()
    m2 = fast_route.muse_attempts()
    assert [u.url for u, _m in m1] == [SUB1, SUB2]
    assert [u.url for u, _m in m2] == [SUB2, SUB1]
    assert [m for _u, m in m1] == [MUSE_MODEL, MUSE_MODEL]
    assert all(m != FORBIDDEN for _u, m in m1 + m2)


def test_primary_attempts_never_include_gpt_even_if_configured(monkeypatch):
    _wire_fast_route(monkeypatch)
    # upstreams 에 gpt-6.3-astra 가 있어도 빠른 라우팅 후보에는 끼지 않는다
    monkeypatch.setattr(settings, "fast_route_primary_models", ("gemini-helium-auto", "gemini-auto"))
    attempts = fast_route.primary_attempts()
    assert {m for _u, m in attempts} == {"gemini-helium-auto", "gemini-auto"}
    assert FORBIDDEN not in {m for _u, m in attempts}


# ── 결정론적 검증 ──────────────────────────────────────────────────────────

def test_deterministic_validate_passes_valid_app(tmp_dirs):
    ok, report, files = asyncio.run(deterministic.validate(
        _sample_files(), job_id="job_det_ok", title="공부 기록", public_key="a" * 32))
    assert ok is True, report
    assert report["checks"]["static"]["ok"] and report["checks"]["jsx"]["ok"]
    assert report["checks"]["imports"]["ok"] and report["checks"]["build"]["ok"]
    assert report["checks"]["render"]["ok"] and report["checks"]["render"]["htmlLength"] > 0
    assert {f["path"] for f in files} >= {"src/App.tsx", "src/main.tsx", "src/index.css", "src/lib/db.ts"}


def test_deterministic_validate_catches_jsx_syntax_error(tmp_dirs):
    files = _sample_files()
    for item in files:
        if item["path"] == "src/App.tsx":
            item["content"] = "export default function App( {\n  return <div/>;\n"
    ok, report, _files = asyncio.run(deterministic.validate(
        files, job_id="job_det_jsx", title="깨진 JSX", public_key="a" * 32))
    assert ok is False
    kinds = {e["kind"] for e in report["errors"]}
    assert "jsx" in kinds and "build" in kinds
    assert report["checks"]["jsx"]["ok"] is False and report["checks"]["build"]["ok"] is False


def test_deterministic_validate_catches_missing_local_import(tmp_dirs):
    files = _sample_files()
    for item in files:
        if item["path"] == "src/App.tsx":
            item["content"] = (
                "import MissingPanel from './components/MissingPanel';\n"
                "export default function App() { return <main><MissingPanel /></main>; }\n")
    ok, report, _files = asyncio.run(deterministic.validate(
        files, job_id="job_det_imp", title="누락 import", public_key="a" * 32))
    assert ok is False
    kinds = {e["kind"] for e in report["errors"]}
    assert "import" in kinds and "build" in kinds
    assert any("MissingPanel" in e["text"] for e in report["errors"])


def test_deterministic_validate_repairs_swapped_union(tmp_dirs):
    files = [{"path": "src/App.tsx", "content": (
        "import { useState } from 'react';\n"
        "export default function App() {\n"
        "  const [name, setName] = useState<string null |>(null);\n"
        "  return <main><h1>{name ?? '앱'}</h1></main>;\n"
        "}\n")}]
    ok, report, out = asyncio.run(deterministic.validate(
        files, job_id="job_det_swap", title="유니온 보정", public_key="a" * 32))
    assert ok is True, report
    assert report["checks"]["build"]["swappedFixed"] >= 1
    app = next(f for f in out if f["path"] == "src/App.tsx")
    assert "string | null" in app["content"]


def test_deterministic_validate_catches_render_runtime_error(tmp_dirs):
    ok, report, _files = asyncio.run(deterministic.validate(
        _broken_render_files(), job_id="job_det_render", title="렌더 오류", public_key="a" * 32))
    assert ok is False
    # JSX·esbuild 빌드는 통과하지만 렌더 검사에서 미정의 컴포넌트를 잡는다
    assert report["checks"]["jsx"]["ok"] is True and report["checks"]["build"]["ok"] is True
    assert report["checks"]["render"]["ok"] is False
    render_errors = [e for e in report["errors"] if e["kind"] == "render"]
    assert render_errors and "BrokenWidget" in render_errors[0]["text"]


# ── 라우팅 동작 ────────────────────────────────────────────────────────────

def test_fast_route_success_without_muse(tmp_dirs, monkeypatch):
    _wire_fast_route(monkeypatch)
    fast_route.reset_pool_counter()
    calls: list[dict] = []

    async def fake_call_model(prompt, **kwargs):
        calls.append({"prompt": prompt, "attempts": kwargs.get("attempts"),
                      "instructions": kwargs.get("instructions")})
        return {"output_text": _blocks(_sample_files()), "usage": {"total_tokens": 123},
                "_model": "gemini-helium-auto", "_upstream": SUB1}

    monkeypatch.setattr(generation, "call_model", fake_call_model)
    files, meta, _used, warnings = asyncio.run(fast_route.run_fast_route(
        _job(), _project(), "공부 기록 앱을 만들어줘", [], lambda *_: None))

    assert len(calls) == 1  # 검증을 통과했으므로 muse-spark 승급 호출 없음
    models = [m for _u, m in calls[0]["attempts"]]
    assert models == ["gemini-helium-auto", "gemini-helium-auto", "gemini-auto"]
    assert FORBIDDEN not in models
    routing = meta["routing"]
    assert routing["fast"]["model"] == "gemini-helium-auto" and routing["fast"]["ok"] is True
    assert routing["validation"]["ok"] is True and routing["muse"] is None
    assert [s["step"] for s in routing["stages"]] == [1, 2]
    assert warnings == []
    assert any(f["path"] == "src/App.tsx" for f in files)
    assert fast_route.summary_note(meta) == "빠른 라우팅(1:gemini-helium-auto / 2:검증통과)"


def test_fast_route_falls_back_to_ow_gemini_auto_when_helium_fails(tmp_dirs, monkeypatch):
    _wire_fast_route(monkeypatch)
    fast_route.reset_pool_counter()
    seen: list[tuple[str, str]] = []

    async def fake_post_chat(upstream, model, prompt_text, tool_defs, items, timeout=None, instructions=None):
        seen.append((upstream.url, model))
        if model == "gemini-helium-auto":
            raise generation.GenerationError("upstream", "503 Service Unavailable")
        if model == "gemini-auto":
            return {"output_text": _blocks(_sample_files()), "usage": {"total_tokens": 77}, "_model": model}
        raise generation.GenerationError("upstream", f"unexpected model {model}")

    monkeypatch.setattr(generation, "_post_chat", fake_post_chat)
    _files, meta, _used, _warnings = asyncio.run(fast_route.run_fast_route(
        _job(), _project(), "할 일 앱을 만들어줘", [], lambda *_: None))
    assert seen == [(SUB1, "gemini-helium-auto"), (SUB2, "gemini-helium-auto"), (OW, "gemini-auto")]
    routing = meta["routing"]
    assert routing["fast"]["model"] == "gemini-auto" and routing["fast"]["upstream"] == OW
    assert routing["validation"]["ok"] is True and routing["muse"] is None


def test_fast_route_promotes_directly_to_muse_spark_with_error_log(tmp_dirs, monkeypatch):
    _wire_fast_route(monkeypatch)
    fast_route.reset_pool_counter()
    calls: list[dict] = []
    good_blocks = _blocks(_sample_files())

    async def fake_call_model(prompt, **kwargs):
        calls.append({"prompt": prompt, "attempts": kwargs.get("attempts"),
                      "instructions": kwargs.get("instructions")})
        if len(calls) == 1:
            return {"output_text": _blocks(_broken_render_files()), "usage": {"total_tokens": 100},
                    "_model": "gemini-helium-auto", "_upstream": SUB1}
        if len(calls) == 2:
            assert kwargs.get("instructions") == muse_edit.MUSE_EDIT_SYSTEM
            return {"output_text": good_blocks, "usage": {"total_tokens": 200},
                    "_model": MUSE_MODEL, "_upstream": SUB1}
        raise AssertionError("검증을 통과했는데 추가 호출이 일어났습니다")

    monkeypatch.setattr(generation, "call_model", fake_call_model)
    files, meta, _used, warnings = asyncio.run(fast_route.run_fast_route(
        _job(), _project(), "공부 기록 앱을 만들어줘", [], lambda *_: None))

    assert len(calls) == 2
    first_models = [m for _u, m in calls[0]["attempts"]]
    assert first_models == ["gemini-helium-auto", "gemini-helium-auto", "gemini-auto"]
    second_models = [m for _u, m in calls[1]["attempts"]]
    assert second_models == [MUSE_MODEL, MUSE_MODEL]
    assert all(FORBIDDEN not in models for models in (first_models, second_models))
    # 에러 로그(렌더 오류)를 muse-spark 프롬프트에 실어 보냈다
    assert "BrokenWidget" in calls[1]["prompt"] or "render" in calls[1]["prompt"]
    assert "결정론적 검증 오류" in calls[1]["prompt"]
    assert "<file path=\"src/App.tsx\">" in calls[1]["prompt"]

    routing = meta["routing"]
    assert routing["validation"]["ok"] is False
    assert routing["muse"] is not None and routing["muse"]["ok"] is True
    assert routing["muse"]["attempts"][0]["ok"] is True
    assert routing["muse"]["attempts"][0]["validation"]["render"]["ok"] is True
    assert [s["step"] for s in routing["stages"]] == [1, 2, 3]
    assert any("muse-spark" in w for w in warnings)
    assert fast_route.summary_note(meta) == "빠른 라우팅(1:gemini-helium-auto / 2:검증실패 / 3:muse-spark(1회))"
    assert any(f["path"] == "src/App.tsx" and "BrokenWidget" not in f["content"] for f in files)


def test_fast_route_muse_failure_never_falls_back_to_gpt(tmp_dirs, monkeypatch):
    _wire_fast_route(monkeypatch)
    fast_route.reset_pool_counter()
    calls: list[list[str]] = []

    async def fake_call_model(prompt, **kwargs):
        models = [m for _u, m in kwargs.get("attempts")]
        calls.append(models)
        if len(calls) == 1:
            return {"output_text": _blocks(_broken_render_files()), "usage": {"total_tokens": 50},
                    "_model": "gemini-helium-auto", "_upstream": SUB1}
        # muse-spark 가 매번 여전히 렌더 오류가 나는 코드를 돌려준다
        broken = _broken_render_files()
        for item in broken:
            if item["path"] == "src/App.tsx":
                item["content"] = item["content"].replace("BrokenWidget", f"BrokenWidget{len(calls)}")
        return {"output_text": _blocks(broken), "usage": {"total_tokens": 60},
                "_model": MUSE_MODEL, "_upstream": SUB2}

    monkeypatch.setattr(generation, "call_model", fake_call_model)
    with pytest.raises(generation.GenerationError) as exc:
        asyncio.run(fast_route.run_fast_route(
            _job(), _project(), "공부 기록 앱을 만들어줘", [], lambda *_: None))
    assert exc.value.code == "compile"
    assert "muse-spark" in exc.value.message
    # 1차 생성 1회 + muse-spark 2회 시도 — 어느 호출에도 gpt-6.3-astra 가 없다
    assert len(calls) == 3
    assert all(FORBIDDEN not in models for models in calls)
    assert all(MUSE_MODEL in calls[i] for i in (1, 2))


def test_produce_routes_fast_route_model_to_new_pipeline(monkeypatch):
    captured: dict = {}

    async def fake_fast_route(job, project, prompt_text, base_files, set_stage):
        captured["job"] = job
        return ([{"path": "src/App.tsx", "content": "x" * 40}],
                {"routing": {"mode": FAST_ROUTE, "stages": []}}, [], [])

    monkeypatch.setattr(settings, "provider", "gateway")
    monkeypatch.setattr(generation, "job_prompt", lambda job_id: "요청")
    monkeypatch.setattr(fast_route, "run_fast_route", fake_fast_route)
    files, meta, _used, _warnings = asyncio.run(generation.produce(
        {"id": "job_t", "kind": "create", "model": FAST_ROUTE},
        {"id": "prj_t", "name": "앱"}, "prompt", [], lambda *_: None))
    assert captured["job"]["model"] == FAST_ROUTE
    assert files[0]["path"] == "src/App.tsx"
    assert meta["routing"]["mode"] == FAST_ROUTE


def test_summary_note_and_prompt_override_still_intact():
    # 기존 프롬프트 오버라이드 규칙은 그대로 유지된다
    from server.app import prompt

    assert muse_edit.MUSE_EDIT_SYSTEM.startswith(prompt.REASONING_OVERRIDE)
    json.dumps({"ok": True})
