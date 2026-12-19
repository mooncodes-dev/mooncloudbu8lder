"""muse-spark 가드레일(이상한 말 방어) + 부분수정 경로 단위·왕복 검증.

- 응답 정규화: 잡담 제거·코드펜스 → <file> 블록 추출·JSON 블록 추출
- 구조 검증 실패 → 저장하지 않고 실패(또는 다음 업스트림으로 폴백)
- muse_edit: 정적 검사·esbuild 빌드 검증 통과해야 성공, 실패 시 GenerationError
- produce(): muse-spark 선택 시 muse_edit 우선 → 실패하면 기존 에이전트로 폴백,
  기본 에이전트 실패 시 온라인 워커가 있을 때만 muse-spark로 폴백(0명이면 0초 즉시 실패)
"""
from __future__ import annotations

import asyncio
import time

import pytest

from server.app import generation, muse_bridge, muse_edit, muse_guard, pipeline
from server.app.config import CODEX_MODEL, MUSE_MODEL, Upstream, settings

TOKEN = "unit-guard-token-0123456789"

APP = """import { useState } from 'react';

export default function App() {
  const [count, setCount] = useState(0);
  return (
    <main>
      <h1>오늘의 핫딜</h1>
      <p>전체 0개</p>
      <button onClick={() => setCount(count + 1)}>더보기 {count}</button>
    </main>
  );
}
"""
APP_EDITED = APP.replace("<h1>오늘의 핫딜</h1>", "<h1>오늘의 특가</h1>")
STYLE = "body{margin:0;font-family:Pretendard,sans-serif}\n.h1{font-weight:700}\n.small{font-size:13px}\n"
BASE = [
    {"path": "src/App.tsx", "content": APP},
    {"path": "src/index.css", "content": STYLE},
    {"path": "src/lib/db.ts", "content": "// server injected\n"},
]


@pytest.fixture(autouse=True)
def _clean_bridge(monkeypatch):
    muse_bridge.manager.reset()
    monkeypatch.setattr(settings, "muse_bridge_token", TOKEN)
    yield
    muse_bridge.manager.reset()


def _muse_upstream() -> Upstream:
    return Upstream(url="muse-bridge://muse-spark", key=TOKEN, mode="muse", models=(MUSE_MODEL,))


def _online(name: str = "muse-w1"):
    state = muse_bridge.WorkerState(name=name, connected_at=time.time(), last_poll=time.time())
    muse_bridge.manager.workers[name] = state
    return state


def _fake_muse_reply(monkeypatch, reply: str, usage: dict | None = None, name: str = "muse-w1"):
    _online(name)
    seen: list[dict] = []

    async def fake_chat(prompt, *, instructions="", timeout=None, model=MUSE_MODEL):
        seen.append({"prompt": prompt, "instructions": instructions, "model": model, "timeout": timeout})
        return {"id": "mr_" + str(len(seen)), "text": reply, "worker": name,
                "usage": usage or {"prompt_tokens": 300, "completion_tokens": 120, "total_tokens": 420}}

    monkeypatch.setattr(muse_bridge.manager, "chat", fake_chat)
    return seen


# ── 정규화·추출 ──────────────────────────────────────────────────────────

def test_normalize_drops_chatter_and_keeps_file_blocks():
    raw = "물론이죠! 제가 고쳐 드릴게요 😄\n\n<file path=\"src/App.tsx\">\n" + APP_EDITED + "\n</file>\n\n추가로 필요한 게 있으면 말씀하세요!"
    out = muse_guard.normalize_code_response(raw)
    assert out.startswith('<file path="src/App.tsx">') and out.endswith("</file>")
    assert "물론이죠" not in out and "말씀하세요" not in out
    assert "오늘의 특가" in out
    assert muse_guard.has_chatter(raw, out) is True


def test_normalize_canonicalizes_loose_path_and_keeps_last_duplicate():
    raw = (
        "<file path=src/App.tsx>\n" + APP + "\n</file>\n"
        "<file path=\"src/App.tsx\">\n" + APP_EDITED + "\n</file>"
    )
    out = muse_guard.normalize_code_response(raw)
    assert out.count("<file ") == 1 and 'path="src/App.tsx"' in out
    assert "오늘의 특가" in out and "오늘의 핫딜" not in out


def test_normalize_extracts_fenced_code_with_path_context_and_first_line_comment():
    raw = (
        "좋아요, 아래처럼 고치면 됩니다.\n\nsrc/App.tsx\n```tsx\n" + APP_EDITED + "\n```\n\n"
        "스타일도 조금 다듬었어요.\n```css\n/* src/index.css */\n" + STYLE + "/* end */\n```\n\n끝!"
    )
    out = muse_guard.normalize_code_response(raw)
    files, _deletes = generation.parse_output(out)
    assert [f["path"] for f in files] == ["src/App.tsx", "src/index.css"]
    assert "오늘의 특가" in files[0]["content"] and "/* end */" in files[1]["content"]
    assert "좋아요" not in out and "끝!" not in out


def test_normalize_leaves_plain_chatter_alone():
    raw = "죄송합니다. 그 요청은 도와드릴 수 없습니다 ㅠㅠ"
    assert muse_guard.normalize_code_response(raw) == raw
    files, _ = generation.parse_output(muse_guard.normalize_code_response(raw))
    ok, reason = muse_guard.validate_file_list(files)
    assert ok is False and "파일 블록이 없습니다" in reason
    assert muse_guard.looks_like_refusal(raw) is True


def test_extract_json_handles_chatter_fences_and_trailing_commas():
    raw = (
        "설계서입니다! {설명 속 중괄호} 는 무시하세요.\n```json\n"
        '{"appTitle": "가계부", "files": [{"path": "src/App.tsx", "role": "frontend", "desc": "화면",},], }\n```\n'
        "이상입니다."
    )
    spec = muse_guard.extract_json(raw)
    assert spec["appTitle"] == "가계부" and spec["files"][0]["path"] == "src/App.tsx"
    assert muse_guard.validate_spec(spec) == (True, "")
    assert muse_guard.validate_spec("그냥 잡담")[0] is False


def test_validate_file_list_rejects_empty_bad_path_short_and_non_code():
    assert muse_guard.validate_file_list([])[0] is False
    assert muse_guard.validate_file_list([{"path": "../etc/passwd", "content": "x" * 50}])[0] is False
    assert muse_guard.validate_file_list([{"path": "src/App.tsx", "content": "짧음"}])[0] is False
    ok, reason = muse_guard.validate_file_list([{"path": "src/index.css", "content": ".a{color:red}" * 5}])
    assert ok is False and "코드 파일" in reason
    assert muse_guard.validate_file_list(
        [{"path": "src/index.css", "content": ".a{color:red}" * 5}], require_tsx=False)[0] is True
    assert muse_guard.validate_file_list([{"path": "src/App.tsx", "content": APP}])[0] is True


# ── call_model 가드레일·폴백 ────────────────────────────────────────────

def test_call_model_muse_weird_output_falls_back_to_next_upstream(monkeypatch):
    fake_chat = Upstream(url="http://fake.local/v1/chat/completions", key="k", mode="chat",
                         models=("fake-chat-model",))
    monkeypatch.setattr(settings, "upstreams", lambda: [_muse_upstream(), fake_chat])
    _fake_muse_reply(monkeypatch, "죄송합니다! 혼자 이상한 말을 했네요 ㅎㅎ {json 아님}")

    async def fake_post_chat(upstream, model, prompt_text, tool_defs, items, timeout=None, instructions=None):
        return {"output_text": '<file path="src/App.tsx">\n' + APP_EDITED + "\n</file>",
                "usage": {"total_tokens": 15}}

    monkeypatch.setattr(generation, "_post_chat", fake_post_chat)
    validate = lambda out: muse_guard.validate_file_list(generation.parse_output(generation.text_of(out))[0])
    out = asyncio.run(generation.call_model("앱", models=[MUSE_MODEL, "fake-chat-model"], validate=validate))
    assert out["_model"] == "fake-chat-model"                       # 이상한 muse 응답을 버리고 폴백
    files, _ = generation.parse_output(generation.text_of(out))
    assert "오늘의 특가" in files[0]["content"]


def test_call_model_muse_only_garbage_raises_invalid_output(monkeypatch):
    monkeypatch.setattr(settings, "upstreams", lambda: [_muse_upstream()])
    _fake_muse_reply(monkeypatch, "음… 코드는 여기 없어요. ㅋㅋㅋ")
    validate = lambda out: muse_guard.validate_file_list(generation.parse_output(generation.text_of(out))[0])

    async def scenario():
        with pytest.raises(generation.GenerationError) as exc:
            await generation.call_model("앱", models=[MUSE_MODEL], validate=validate)
        assert exc.value.code == "invalid_output"
    asyncio.run(scenario())


def test_call_model_muse_fenced_chatter_passes_strict_validation(monkeypatch):
    monkeypatch.setattr(settings, "upstreams", lambda: [_muse_upstream()])
    reply = "네! 아래 파일만 바꾸면 돼요.\n\nsrc/App.tsx\n```tsx\n" + APP_EDITED + "\n```\n\n도움이 됐길!"
    _fake_muse_reply(monkeypatch, reply)
    validate = lambda out: muse_guard.validate_file_list(generation.parse_output(generation.text_of(out))[0])
    out = asyncio.run(generation.call_model("앱", models=[MUSE_MODEL], validate=validate))
    assert out["_model"] == MUSE_MODEL
    assert out["_muse"]["chatter_removed"] is True
    files, _ = generation.parse_output(generation.text_of(out))
    assert files[0]["path"] == "src/App.tsx" and "오늘의 특가" in files[0]["content"]


def test_call_model_skips_muse_zero_seconds_when_offline(monkeypatch):
    fake_chat = Upstream(url="http://fake.local/v1/chat/completions", key="k", mode="chat",
                         models=("fake-chat-model",))
    monkeypatch.setattr(settings, "upstreams", lambda: [_muse_upstream(), fake_chat])

    async def fake_post_chat(upstream, model, prompt_text, tool_defs, items, timeout=None, instructions=None):
        return {"output_text": "ok", "usage": {"total_tokens": 1}}

    monkeypatch.setattr(generation, "_post_chat", fake_post_chat)

    async def scenario():
        started = time.perf_counter()
        out = await generation.call_model("앱", models=[MUSE_MODEL, "fake-chat-model"], timeout=30)
        assert out["_model"] == "fake-chat-model"
        assert time.perf_counter() - started < 0.2
    asyncio.run(scenario())


def test_next_model_from_muse_falls_back_to_first_non_muse(monkeypatch):
    monkeypatch.setattr(settings, "muse_bridge_token", TOKEN)
    monkeypatch.setattr(settings, "gateway_url", "https://new.xinjianya.top/v1/chat/completions")
    monkeypatch.setattr(settings, "gateway_key", "k1")
    monkeypatch.setattr(settings, "model", "gemini-3.1-pro-enhanced")
    monkeypatch.setattr(settings, "model_fallbacks", ("gemini-3.1-pro",))
    monkeypatch.setattr(settings, "upstream2_url", "")
    monkeypatch.setattr(settings, "upstream2_key", "")
    monkeypatch.setattr(settings, "upstream3_key", "")
    monkeypatch.setattr(settings, "upstream4_key", "")
    monkeypatch.setattr(settings, "extra_upstreams", ())
    assert generation.next_model({"model": MUSE_MODEL}) == "gemini-3.1-pro-enhanced"


# ── 3단 협업(신규 생성) muse 경로 ───────────────────────────────────────

def test_pipeline_accepts_muse_architect_and_step_output_with_chatter(monkeypatch):
    monkeypatch.setattr(settings, "upstreams", lambda: [_muse_upstream()])
    monkeypatch.setattr(pipeline, "_available", lambda: {MUSE_MODEL})
    spec = {"appTitle": "할 일", "palette": {}, "collections": [], "files": [
        {"path": "src/types.ts", "role": "backend", "desc": "타입"},
        {"path": "src/App.tsx", "role": "frontend", "desc": "화면"},
    ]}
    import json

    replies = []

    async def fake_chat(prompt, *, instructions="", timeout=None, model=MUSE_MODEL):
        if "[총괄 아키텍트 역할]" in prompt:
            replies.append("architect")
            return {"id": "1", "text": "설계 시작합니다! {잡담}\n```json\n" + json.dumps(spec, ensure_ascii=False) + "\n```\n좋은 하루!",
                    "usage": {"total_tokens": 100}, "worker": "muse-w1"}
        if "[백엔드 엔지니어 역할]" in prompt:
            replies.append("backend")
            return {"id": "2", "text": "네, 백엔드 파일이에요.\n\nsrc/types.ts\n```ts\n"
                                        "export interface Todo { id: string; title: string; }\n```",
                    "usage": {"total_tokens": 200}, "worker": "muse-w1"}
        replies.append("frontend")
        return {"id": "3", "text": "완성했습니다!\n<file path=\"src/App.tsx\">\n"
                                    "export default function App() { return <main>할 일</main>; }\n</file>\n화이팅!",
                "usage": {"total_tokens": 300}, "worker": "muse-w1"}

    _online("muse-w1")
    monkeypatch.setattr(muse_bridge.manager, "chat", fake_chat)
    files, meta, _used, _warnings = asyncio.run(pipeline.run_pipeline(
        {"id": "job_p", "kind": "create"}, {"id": "prj_p", "name": "할 일"},
        "할 일 앱", [], lambda *_: None))
    assert replies == ["architect", "backend", "frontend"]
    paths = {f["path"] for f in files}
    assert {"src/App.tsx", "src/types.ts", "src/lib/db.ts", "src/main.tsx", "src/index.css"} <= paths
    assert all(step["model"] == MUSE_MODEL for step in meta["pipeline"]["steps"])


def test_produce_gateway_falls_back_when_muse_returns_garbage(monkeypatch):
    monkeypatch.setattr(settings, "provider", "gateway")
    fake_chat = Upstream(url="http://fake.local/v1/chat/completions", key="k", mode="chat",
                         models=("fake-chat-model",))
    monkeypatch.setattr(settings, "upstreams", lambda: [_muse_upstream(), fake_chat])
    _fake_muse_reply(monkeypatch, "아아아 이상한 말이에요 코드가 없어요")

    async def fake_post_chat(upstream, model, prompt_text, tool_defs, items, timeout=None, instructions=None):
        return {"output_text": '<file path="src/App.tsx">\n' + APP + "\n</file>",
                "usage": {"total_tokens": 15}, "_model": model}

    monkeypatch.setattr(generation, "_post_chat", fake_post_chat)
    files, meta, _used, _warnings = asyncio.run(generation.produce_gateway(
        {"id": "job_g", "kind": "create", "model": MUSE_MODEL},
        {"id": "prj_g", "name": "앱"}, "앱 만들어 줘", [], lambda *_: None))
    assert any(f["path"] == "src/App.tsx" for f in files)


# ── 부분수정(코드수정) muse_edit 경로 ───────────────────────────────────

def _edit_job(prompt: str = "제목을 '오늘의 특가'로 바꿔줘") -> dict:
    return {"id": "job_m", "kind": "edit", "model": MUSE_MODEL, "user_id": "u1"}


def test_muse_edit_success_normalizes_chatter_and_verifies_esbuild(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "build_dir", tmp_path / "builds")
    monkeypatch.setattr(generation, "job_prompt", lambda job_id: "제목을 '오늘의 특가'로 바꿔줘")
    reply = ("좋아요! 제목만 바꿀게요 😊\n\nsrc/App.tsx\n```tsx\n" + APP_EDITED + "\n```\n\n필요한 게 또 있으면 말씀해 주세요!")
    seen = _fake_muse_reply(monkeypatch, reply)

    files, meta, used, warnings = asyncio.run(muse_edit.run_muse_edit(
        _edit_job(), {"id": "prj_t", "name": "오늘의 핫딜"}, "prompt", BASE, lambda *_: None))
    app = next(f for f in files if f["path"] == "src/App.tsx")
    assert "오늘의 특가" in app["content"]
    assert meta["agent"]["model"] == MUSE_MODEL and meta["agent"]["changed"] == ["src/App.tsx"]
    assert meta["muse_guard"]["chatter_removed"] is True
    assert meta["muse_guard"]["worker"] == "muse-w1"
    assert warnings and "잡담" in warnings[0]
    assert used == []
    # 프롬프트에는 기존 파일 내용과 요청이 들어갔다
    assert "<file path=\"src/App.tsx\">" in seen[0]["prompt"] and "오늘의 특가" in seen[0]["prompt"]
    assert "src/lib/db.ts" not in seen[0]["prompt"]
    # 스크래치 빌드 산출물은 정리돼 실제 프로젝트/build 를 건드리지 않는다
    assert not generation.build_path("muse-edit-job_m").exists()
    assert not generation.work_dir("muse-edit-job_m").exists()


def test_muse_edit_rejects_broken_tsx_without_saving(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "build_dir", tmp_path / "builds")
    monkeypatch.setattr(generation, "job_prompt", lambda job_id: "제목 바꿔줘")
    broken = "<file path=\"src/App.tsx\">\nexport default function App( {\n  return <main>깨진 코드</main>;\n</file>"
    _fake_muse_reply(monkeypatch, "고쳤습니다!\n" + broken)

    async def scenario():
        with pytest.raises(generation.GenerationError) as exc:
            await muse_edit.run_muse_edit(_edit_job(), {"id": "prj_t", "name": "앱"}, "p", BASE, lambda *_: None)
        assert exc.value.code in ("compile", "invalid_output")
    asyncio.run(scenario())
    assert not (tmp_path / "builds" / "muse-edit-job_m").exists()


def test_muse_edit_rejects_refusal_and_dbst_protection(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "build_dir", tmp_path / "builds")
    monkeypatch.setattr(generation, "job_prompt", lambda job_id: "제목 바꿔줘")
    _fake_muse_reply(monkeypatch, "죄송합니다. 그 요청은 처리할 수 없습니다.")

    async def scenario():
        with pytest.raises(generation.GenerationError) as exc:
            await muse_edit.run_muse_edit(_edit_job(), {"id": "prj_t", "name": "앱"}, "p", BASE, lambda *_: None)
        assert exc.value.code == "invalid_output"
    asyncio.run(scenario())

    # db.ts 만 고치겠다는 응답은 무시 → 실제 변경 없음 → 실패
    db_only = '<file path="src/lib/db.ts">\n// hacked by muse ' + ("x" * 40) + "\n</file>"
    _fake_muse_reply(monkeypatch, db_only)

    async def scenario2():
        with pytest.raises(generation.GenerationError) as exc:
            await muse_edit.run_muse_edit(_edit_job(), {"id": "prj_t", "name": "앱"}, "p", BASE, lambda *_: None)
        assert exc.value.code == "invalid_output"
    asyncio.run(scenario2())


def test_muse_edit_rejects_new_static_error(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "build_dir", tmp_path / "builds")
    monkeypatch.setattr(generation, "job_prompt", lambda job_id: "제목 바꿔줘")
    bad_app = APP_EDITED.replace("const [count, setCount] = useState(0);",
                                 "localStorage.setItem('k', 'v');\n  const [count, setCount] = useState(0);")
    _fake_muse_reply(monkeypatch, f'<file path="src/App.tsx">\n{bad_app}\n</file>')

    async def scenario():
        with pytest.raises(generation.GenerationError) as exc:
            await muse_edit.run_muse_edit(_edit_job(), {"id": "prj_t", "name": "앱"}, "p", BASE, lambda *_: None)
        assert exc.value.code == "invalid_output" and "정적 검사" in exc.value.message
    asyncio.run(scenario())


def test_muse_edit_ignores_undocted_delete_unless_requested(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "build_dir", tmp_path / "builds")
    monkeypatch.setattr(generation, "job_prompt", lambda job_id: "제목을 '오늘의 특가'로 바꿔줘")
    reply = (f'<file path="src/App.tsx">\n{APP_EDITED}\n</file>\n'
             f'<file path="src/index.css">\n{STYLE}\n</file>\n<delete path="src/index.css"/>')
    _fake_muse_reply(monkeypatch, reply)
    files, _meta, _used, warnings = asyncio.run(muse_edit.run_muse_edit(
        _edit_job(), {"id": "prj_t", "name": "앱"}, "p", BASE, lambda *_: None))
    paths = {f["path"] for f in files}
    assert "src/index.css" in paths               # 요청에 없는 삭제는 무시
    assert any("삭제" in w for w in warnings)


def test_muse_edit_offline_fails_in_zero_seconds():
    async def scenario():
        started = time.perf_counter()
        with pytest.raises(generation.GenerationError) as exc:
            await muse_edit.run_muse_edit(_edit_job(), {"id": "prj_t", "name": "앱"}, "p", BASE, lambda *_: None)
        assert exc.value.code == "muse_offline"
        assert time.perf_counter() - started < 0.2
    asyncio.run(scenario())


# ── produce() 라우팅·폴백 ────────────────────────────────────────────────

def test_produce_edit_with_muse_model_uses_muse_edit(monkeypatch):
    from server.app import agent_edit

    async def fake_muse(job, project, prompt_text, base_files, set_stage, model=MUSE_MODEL):
        return [{"path": "src/App.tsx", "content": APP_EDITED}], {"agent": {"model": model}}, [], []

    called = {"agent": False}

    async def fake_agent(*a, **k):
        called["agent"] = True
        return [], {"agent": {"model": "x"}}, [], []

    monkeypatch.setattr(settings, "provider", "gateway")
    monkeypatch.setattr(generation, "job_prompt", lambda job_id: "요청")
    monkeypatch.setattr(muse_edit, "run_muse_edit", fake_muse)
    monkeypatch.setattr(agent_edit, "run_edit_agent", fake_agent)
    files, meta, _used, _warnings = asyncio.run(generation.produce(
        {"id": "job_t", "kind": "edit", "model": MUSE_MODEL},
        {"id": "prj_t", "name": "앱"}, "prompt", BASE, lambda *_: None))
    assert meta["agent"]["model"] == MUSE_MODEL and "오늘의 특가" in files[0]["content"]
    assert called["agent"] is False


def test_produce_edit_muse_failure_falls_back_to_coding_agent(monkeypatch):
    from server.app import agent_edit

    async def fake_muse(*a, **k):
        raise generation.GenerationError("invalid_output", "muse-spark 응답이 검증을 통과하지 못했습니다(파일 블록이 없습니다).")

    async def fake_agent(job, project, prompt_text, base_files, set_stage):
        return [{"path": "src/App.tsx", "content": APP_EDITED}], {"agent": {"model": "gpt-6.1-sol"}}, [], []

    monkeypatch.setattr(settings, "provider", "gateway")
    monkeypatch.setattr(generation, "job_prompt", lambda job_id: "요청")
    monkeypatch.setattr(muse_edit, "run_muse_edit", fake_muse)
    monkeypatch.setattr(agent_edit, "run_edit_agent", fake_agent)
    files, meta, _used, warnings = asyncio.run(generation.produce(
        {"id": "job_t", "kind": "edit", "model": MUSE_MODEL},
        {"id": "prj_t", "name": "앱"}, "prompt", BASE, lambda *_: None))
    assert meta["agent"]["model"] == "gpt-6.1-sol"
    assert meta["muse_fallback"]["from"] == MUSE_MODEL
    assert warnings and "muse-spark 실패" in warnings[0]


def test_produce_edit_default_agent_failure_falls_back_to_muse_only_when_online(monkeypatch):
    from server.app import agent_edit

    called = {"muse": 0}

    async def fake_agent(*a, **k):
        raise generation.GenerationError("upstream", "모델이 응답하지 않았습니다(503).")

    async def fake_muse(job, project, prompt_text, base_files, set_stage):
        called["muse"] += 1
        return [{"path": "src/App.tsx", "content": APP_EDITED}], {"agent": {"model": MUSE_MODEL}}, [], []

    monkeypatch.setattr(settings, "provider", "gateway")
    monkeypatch.setattr(generation, "job_prompt", lambda job_id: "요청")
    monkeypatch.setattr(agent_edit, "run_edit_agent", fake_agent)
    monkeypatch.setattr(muse_edit, "run_muse_edit", fake_muse)

    # 오프라인 — 기존처럼 즉시 실패(폴백 시도 없음)
    async def offline():
        with pytest.raises(generation.GenerationError) as exc:
            await generation.produce({"id": "job_t", "kind": "edit", "model": "gpt-6.3-astra"},
                                     {"id": "prj_t", "name": "앱"}, "prompt", BASE, lambda *_: None)
        assert exc.value.code == "upstream"
    asyncio.run(offline())
    assert called["muse"] == 0

    _online()
    files, meta, _used, warnings = asyncio.run(generation.produce(
        {"id": "job_t", "kind": "edit", "model": "gpt-6.3-astra"},
        {"id": "prj_t", "name": "앱"}, "prompt", BASE, lambda *_: None))
    assert called["muse"] == 1
    assert meta["agent"]["model"] == MUSE_MODEL
    assert warnings and "muse-spark로 폴백" in warnings[0]


# ── 개인 전용 codex-k12 모델·브리지 모델 라우팅 ─────────────────────────

def test_codex_model_is_personal_only(monkeypatch):
    monkeypatch.setattr(settings, "provider", "gateway")
    monkeypatch.setattr(settings, "muse_bridge_token", TOKEN)
    monkeypatch.setattr(settings, "codex_owner_emails", ("moon@moonbuilder.cloud",))
    owner = {"email": "Moon@MoonBuilder.cloud"}
    stranger = {"email": "someone@example.com"}
    # 업스트림·허용 목록에 등록되지만 소유자 계정만 허용
    assert generation.model_allowed(CODEX_MODEL, owner) is True
    assert generation.model_allowed(CODEX_MODEL, stranger) is False
    assert generation.model_allowed(CODEX_MODEL, None) is False
    # 공개 목록(/api/public/config)에는 내려가지 않는다
    public_ids = {m["id"] for m in settings.public()["models"]}
    assert CODEX_MODEL not in public_ids and MUSE_MODEL in public_ids
    # 소유자 세션에만 personalModels 로 내려간다
    assert [m["id"] for m in settings.personal_models_for(owner)] == [CODEX_MODEL]
    assert settings.personal_models_for(stranger) == []
    # 3단 협업 체인에는 자동으로 끼지 않는다
    assert CODEX_MODEL not in pipeline.ARCHITECT_MODELS
    assert CODEX_MODEL not in pipeline.BACKEND_MODELS
    assert CODEX_MODEL not in pipeline.FRONTEND_MODELS
    # 소유자 이메일이 비면 모델 자체가 등록되지 않는다
    monkeypatch.setattr(settings, "codex_owner_emails", ())
    assert all(CODEX_MODEL not in up.models for up in settings.upstreams())
    assert generation.model_allowed(CODEX_MODEL, owner) is False


def test_bridge_routes_requests_by_worker_model(monkeypatch):
    async def scenario():
        mgr = muse_bridge.MuseBridge()
        mgr.workers["muse-w"] = muse_bridge.WorkerState(
            name="muse-w", connected_at=time.time(), last_poll=time.time(), info={"models": "muse-spark"})
        mgr.workers["codex-w"] = muse_bridge.WorkerState(
            name="codex-w", connected_at=time.time(), last_poll=time.time(), info={"models": CODEX_MODEL})
        assert mgr.online_count() == 2
        assert mgr.online_count(MUSE_MODEL) == 1 and mgr.online_count(CODEX_MODEL) == 1
        # info 에 models 가 없는 기존 워커는 muse-spark 로 본다
        mgr.workers["legacy"] = muse_bridge.WorkerState(
            name="legacy", connected_at=time.time(), last_poll=time.time())
        assert mgr.online_count(MUSE_MODEL) == 2 and mgr.online_count(CODEX_MODEL) == 1
        assert mgr._next_worker(CODEX_MODEL).name == "codex-w"
        assert mgr._next_worker(MUSE_MODEL).name in ("muse-w", "legacy")
        st = mgr.status()
        assert st["online_by_model"][CODEX_MODEL] == 1 and st["online_by_model"][MUSE_MODEL] == 2
        assert mgr.online_count("unknown-model") == 0
        mgr.workers.clear()
    asyncio.run(scenario())


def test_codex_model_without_codex_worker_skips_in_zero_seconds(monkeypatch):
    monkeypatch.setattr(settings, "muse_bridge_token", TOKEN)
    monkeypatch.setattr(settings, "codex_owner_emails", ("moon@moonbuilder.cloud",))
    fake_chat = Upstream(url="http://fake.local/v1/chat/completions", key="k", mode="chat",
                         models=("fake-chat-model",))
    monkeypatch.setattr(settings, "upstreams", lambda: [
        Upstream(url="muse-bridge://" + CODEX_MODEL, key=TOKEN, mode="muse", models=(CODEX_MODEL,)),
        fake_chat])
    _online("muse-only")            # muse-spark 워커만 온라인 — codex-k12 워커는 없음

    async def fake_post_chat(upstream, model, prompt_text, tool_defs, items, timeout=None, instructions=None):
        return {"output_text": "다른 업스트림 응답", "usage": {"total_tokens": 1}}

    monkeypatch.setattr(generation, "_post_chat", fake_post_chat)

    async def scenario():
        started = time.perf_counter()
        out = await generation.call_model("앱", models=[CODEX_MODEL, "fake-chat-model"], timeout=30)
        assert out["_model"] == "fake-chat-model" and "다른 업스트림" in generation.text_of(out)
        assert time.perf_counter() - started < 0.2
    asyncio.run(scenario())


def test_muse_edit_codex_model_requires_codex_worker(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "build_dir", tmp_path / "builds")
    monkeypatch.setattr(generation, "job_prompt", lambda job_id: "제목 바꿔줘")
    _online("muse-only")            # muse-spark 워커만 있음

    async def scenario():
        with pytest.raises(generation.GenerationError) as exc:
            await muse_edit.run_muse_edit(_edit_job(), {"id": "prj_t", "name": "앱"}, "p", BASE,
                                          lambda *_: None, model=CODEX_MODEL)
        assert exc.value.code == "muse_offline"
    asyncio.run(scenario())

    # codex-k12 워커를 붙이면 그 워커가 응답하고 변경이 저장된다
    _online("codex-w").info["models"] = CODEX_MODEL

    async def fake_chat(prompt, *, instructions="", timeout=None, model=MUSE_MODEL):
        assert model == CODEX_MODEL
        return {"id": "mr_c", "text": f'<file path="src/App.tsx">\n{APP_EDITED}\n</file>',
                "usage": {"total_tokens": 321}, "worker": "codex-w"}

    monkeypatch.setattr(settings, "upstreams", lambda: [
        Upstream(url="muse-bridge://" + CODEX_MODEL, key=TOKEN, mode="muse", models=(CODEX_MODEL,))])
    monkeypatch.setattr(muse_bridge.manager, "chat", fake_chat)
    files, meta, _used, _warnings = asyncio.run(muse_edit.run_muse_edit(
        _edit_job(), {"id": "prj_t", "name": "앱"}, "p", BASE, lambda *_: None, model=CODEX_MODEL))
    assert meta["agent"]["model"] == CODEX_MODEL and meta["agent"]["upstream"] == "muse-bridge://codex-k12"
    assert "오늘의 특가" in next(f for f in files if f["path"] == "src/App.tsx")["content"]
