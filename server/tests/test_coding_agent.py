"""부분수정 코딩 에이전트 — 파일 도구와 멀티턴 도구 호출 루프(네트워크 없음)."""
from __future__ import annotations

import asyncio
import json

from server.app import agent_edit, generation
from server.app.config import Upstream, settings

APP = """import { useCollection } from './lib/db';

export default function App() {
  return (
    <main>
      <h1>오늘의 핫딜</h1>
      <p>전체 0개</p>
    </main>
  );
}
"""
STYLE = "body{margin:0;font-family:Pretendard,sans-serif}\n.h1{font-weight:700}\n.small{font-size:13px}\n"
BASE = [{"path": "src/App.tsx", "content": APP},
        {"path": "src/index.css", "content": STYLE},
        {"path": "src/lib/db.ts", "content": "// server injected\n"}]


def _workspace():
    return agent_edit._Files(BASE, {"id": "prj_t", "name": "오늘의 핫딜"}, "job_t")


def test_read_and_edit_file_exact_match():
    ws = _workspace()
    listed = ws.list_files({})
    assert listed["count"] == 3 and {f["path"] for f in listed["files"]} == {
        "src/App.tsx", "src/index.css", "src/lib/db.ts"}
    read = ws.read_file({"path": "src/App.tsx"})
    assert read["ok"] and "<h1>오늘의 핫딜</h1>" in read["content"]
    out = ws.edit_file({"path": "src/App.tsx", "old_string": "전체 0개",
                        "new_string": "오늘 올라온 특가 12개"})
    assert out["ok"] and out["replaced"] == 1
    assert "오늘 올라온 특가 12개" in ws.files["src/App.tsx"]
    assert ws.changed == {"src/App.tsx"}


def test_edit_file_rejects_missing_and_ambiguous_old_string():
    ws = _workspace()
    missing = ws.edit_file({"path": "src/App.tsx", "old_string": "없는 문자열", "new_string": "x"})
    assert missing["ok"] is False and "찾지 못했습니다" in missing["error"]
    ws.files["src/index.css"] = ".a{}\n.a{}\n"
    ambiguous = ws.edit_file({"path": "src/index.css", "old_string": ".a{}", "new_string": ".b{}"})
    assert ambiguous["ok"] is False and "2곳" in ambiguous["error"]
    all_of = ws.edit_file({"path": "src/index.css", "old_string": ".a{}", "new_string": ".b{}",
                           "replace_all": True})
    assert all_of["ok"] and all_of["replaced"] == 2 and ws.files["src/index.css"] == ".b{}\n.b{}\n"


def test_tools_guard_paths_and_db_client():
    ws = _workspace()
    assert ws.edit_file({"path": "src/lib/db.ts", "old_string": "//", "new_string": ""})["ok"] is False
    assert ws.delete_file({"path": "src/lib/db.ts"})["ok"] is False
    assert ws.write_file({"path": "../etc/passwd", "content": "x" * 40})["ok"] is False
    assert ws.read_file({"path": "src/nope.tsx"})["ok"] is False
    made = ws.write_file({"path": "src/components/DealList.tsx", "content": "export const DealList = () => null;\n"})
    assert made["ok"] and made["created"] is True
    assert ws.delete_file({"path": "src/components/DealList.tsx"})["ok"] is True
    assert "src/components/DealList.tsx" not in ws.files


def test_agent_last_resort_is_opt_in(monkeypatch):
    monkeypatch.setattr(settings, "agent_url", "https://api.xingchiapi.com/v1/responses")
    monkeypatch.setattr(settings, "agent_key", "xc-key")
    monkeypatch.setattr(settings, "agent_models", ("gpt-6.1-sol",))
    monkeypatch.setattr(settings, "agent_fallback_models", ())
    monkeypatch.setattr(settings, "upstream2_url", "https://jarvisai.to/v1")
    monkeypatch.setattr(settings, "upstream2_key", "jarvis-key")
    monkeypatch.setattr(settings, "upstream2_models", ("gpt-6.1-sol",))
    monkeypatch.setattr(settings, "upstream3_url", "https://integrate.api.nvidia.com/v1/chat/completions")
    monkeypatch.setattr(settings, "upstream3_key", "nv-key")
    monkeypatch.setattr(settings, "upstream3_models", ("minimaxai/minimax-m3.1-flash",))
    monkeypatch.setattr(settings, "upstream4_url", "")
    monkeypatch.setattr(settings, "upstream4_key", "")

    monkeypatch.setattr(settings, "agent_last_resort_models", ())
    assert [model for _up, model in agent_edit.agent_attempts()] == ["gpt-6.1-sol", "gpt-6.1-sol"]

    monkeypatch.setattr(settings, "agent_last_resort_models", ("minimaxai/minimax-m3.1-flash",))
    attempts = agent_edit.agent_attempts()
    assert [model for _up, model in attempts][-1] == "minimaxai/minimax-m3.1-flash"
    assert attempts[-1][0].mode == "chat" and attempts[-1][0].url.startswith("https://integrate.api.nvidia")


def test_agent_attempts_put_xingchi_first_then_jarvis(monkeypatch):
    monkeypatch.setattr(settings, "agent_url", "https://api.xingchiapi.com/v1/responses")
    monkeypatch.setattr(settings, "agent_key", "xc-key")
    monkeypatch.setattr(settings, "agent_models", ("gpt-6.1-sol", "gpt-6.3-astra"))
    monkeypatch.setattr(settings, "agent_reasoning", "low")
    monkeypatch.setattr(settings, "upstream2_url", "https://jarvisai.to/v1")
    monkeypatch.setattr(settings, "upstream2_key", "jarvis-key")
    monkeypatch.setattr(settings, "upstream2_models", ("gpt-6-astra", "gpt-6.1-sol"))
    monkeypatch.setattr(settings, "upstream2_mode", "responses")
    monkeypatch.setattr(settings, "upstream2_reasoning", "low")
    monkeypatch.setattr(settings, "agent_fallback_models", ())

    attempts = agent_edit.agent_attempts()
    assert [(up.url, model) for up, model in attempts] == [
        ("https://api.xingchiapi.com/v1/responses", "gpt-6.1-sol"),
        ("https://api.xingchiapi.com/v1/responses", "gpt-6.3-astra"),
        ("https://jarvisai.to/v1", "gpt-6.1-sol"),
    ]
    codex = dict(attempts[0][0].headers)
    assert codex["originator"] == "codex_cli_rs" and codex["User-Agent"].startswith("codex_cli_rs/")
    assert attempts[0][0].reasoning == "low"


def _calls(*names_and_args):
    return [{"type": "function_call", "call_id": f"call_{i}", "name": name,
             "arguments": json.dumps(args, ensure_ascii=False)}
            for i, (name, args) in enumerate(names_and_args)]


def test_edit_agent_loop_runs_real_tool_calls(monkeypatch):
    monkeypatch.setattr(settings, "agent_url", "https://api.xingchiapi.com/v1/responses")
    monkeypatch.setattr(settings, "agent_key", "xc-key")
    monkeypatch.setattr(settings, "agent_models", ("gpt-6.1-sol",))
    monkeypatch.setattr(settings, "agent_reasoning", "low")
    monkeypatch.setattr(settings, "agent_timeout", 30)
    monkeypatch.setattr(settings, "agent_max_turns", 5)
    monkeypatch.setattr(settings, "agent_fallback_models", ())
    monkeypatch.setattr(settings, "upstream2_url", "https://jarvisai.to/v1")
    monkeypatch.setattr(settings, "upstream2_key", "jarvis-key")
    monkeypatch.setattr(settings, "upstream2_models", ("gpt-6.1-sol",))
    monkeypatch.setattr(settings, "upstream2_mode", "responses")

    turns = []

    async def fake_post(upstream, model, prompt_text, tool_defs, items, timeout=None, instructions=None):
        turns.append({"url": upstream.url, "model": model, "items": list(items or []),
                      "tools": [t["name"] for t in (tool_defs or [])], "instructions": instructions})
        assert "[도구" not in (instructions or "") and "부분수정" in (instructions or "")
        if len(turns) == 1:
            return {"output": _calls(("list_files", {}),
                                     ("read_file", {"path": "src/App.tsx"}),
                                     ("edit_file", {"path": "src/App.tsx", "old_string": "<p>전체 0개</p>",
                                                    "new_string": "<p>오늘 올라온 특가 12개</p>"})),
                    "usage": {"total_tokens": 1200}}
        assert any(item.get("type") == "function_call_output" for item in items)
        return {"output_text": "핫딜 개수 문구를 실제 목록 개수로 바꿨습니다.", "usage": {"total_tokens": 800}}

    monkeypatch.setattr(generation, "_post_responses", fake_post)
    monkeypatch.setattr(generation, "job_prompt", lambda job_id: "상단 문구를 '오늘 올라온 특가 12개'로 바꿔줘")

    files, meta, used, warnings = asyncio.run(agent_edit.run_edit_agent(
        {"id": "job_t", "kind": "edit"}, {"id": "prj_t", "name": "오늘의 핫딜"},
        "prompt", BASE, lambda *_: None))

    assert len(turns) == 2
    assert turns[0]["tools"] == list(agent_edit.TOOL_NAMES)
    assert turns[0]["url"] == "https://api.xingchiapi.com/v1/responses"
    changed = next(f for f in files if f["path"] == "src/App.tsx")
    assert "오늘 올라온 특가 12개" in changed["content"]
    assert meta["agent"]["turns"] == 2 and meta["agent"]["model"] == "gpt-6.1-sol"
    assert meta["agent"]["upstream"] == "https://api.xingchiapi.com/v1/responses"
    assert meta["agent"]["changed"] == ["src/App.tsx"]
    assert [t["name"] for t in used] == ["list_files", "read_file", "edit_file"]
    assert all(t["ok"] for t in used)
    assert meta["usage"]["total_tokens"] == 2000
    assert warnings and "check_build" in warnings[0]


def test_edit_agent_falls_back_to_jarvis_when_xingchi_fails(monkeypatch):
    monkeypatch.setattr(settings, "agent_url", "https://api.xingchiapi.com/v1/responses")
    monkeypatch.setattr(settings, "agent_key", "xc-key")
    monkeypatch.setattr(settings, "agent_models", ("gpt-6.1-sol", "gpt-6.3-astra"))
    monkeypatch.setattr(settings, "agent_timeout", 30)
    monkeypatch.setattr(settings, "agent_max_turns", 3)
    monkeypatch.setattr(settings, "agent_fallback_models", ())
    monkeypatch.setattr(settings, "upstream2_url", "https://jarvisai.to/v1")
    monkeypatch.setattr(settings, "upstream2_key", "jarvis-key")
    monkeypatch.setattr(settings, "upstream2_models", ("gpt-6.1-sol",))
    monkeypatch.setattr(settings, "upstream2_mode", "responses")

    tried = []

    async def fake_post(upstream, model, prompt_text, tool_defs, items, timeout=None, instructions=None):
        tried.append((upstream.url, model))
        if upstream.url.startswith("https://api.xingchiapi"):
            raise generation.GenerationError("upstream", "모델이 응답하지 않았습니다(503).")
        return {"output": _calls(("edit_file", {"path": "src/index.css", "old_string": ".h1{",
                                                "new_string": ".h1{letter-spacing:-0.02em;"})),
                "usage": {"total_tokens": 500}}

    monkeypatch.setattr(generation, "_post_responses", fake_post)
    monkeypatch.setattr(generation, "job_prompt", lambda job_id: "제목 자간을 좁혀줘")

    files, meta, _used, _warnings = asyncio.run(agent_edit.run_edit_agent(
        {"id": "job_t", "kind": "edit"}, {"id": "prj_t", "name": "오늘의 핫딜"},
        "prompt", BASE, lambda *_: None))
    assert tried[:3] == [("https://api.xingchiapi.com/v1/responses", "gpt-6.1-sol"),
                         ("https://api.xingchiapi.com/v1/responses", "gpt-6.3-astra"),
                         ("https://jarvisai.to/v1", "gpt-6.1-sol")]
    assert meta["agent"]["model"] == "gpt-6.1-sol"
    assert meta["agent"]["upstream"] == "https://jarvisai.to/v1"
    css = next(f for f in files if f["path"] == "src/index.css")
    assert "letter-spacing:-0.02em;" in css["content"]


def test_edit_agent_stops_retrying_a_down_upstream(monkeypatch):
    monkeypatch.setattr(settings, "agent_url", "https://api.xingchiapi.com/v1/responses")
    monkeypatch.setattr(settings, "agent_key", "xc-key")
    monkeypatch.setattr(settings, "agent_models", ("gpt-6.1-sol", "gpt-6.3-astra"))
    monkeypatch.setattr(settings, "agent_timeout", 30)
    monkeypatch.setattr(settings, "agent_max_turns", 6)
    monkeypatch.setattr(settings, "agent_budget", 120)
    monkeypatch.setattr(settings, "agent_fallback_models", ())
    monkeypatch.setattr(settings, "upstream2_url", "https://jarvisai.to/v1")
    monkeypatch.setattr(settings, "upstream2_key", "jarvis-key")
    monkeypatch.setattr(settings, "upstream2_models", ("gpt-6.1-sol",))
    monkeypatch.setattr(settings, "upstream2_mode", "responses")

    tried: list[str] = []

    async def fake_post(upstream, model, prompt_text, tool_defs, items, timeout=None, instructions=None):
        tried.append(upstream.url)
        if upstream.url.startswith("https://api.xingchiapi"):
            raise generation.GenerationError("upstream", "503")
        if len(tried) <= 2:
            return {"output": _calls(("read_file", {"path": "src/App.tsx"})), "usage": {"total_tokens": 10}}
        return {"output": _calls(("edit_file", {"path": "src/index.css", "old_string": ".small{font-size:13px}",
                                                "new_string": ".small{font-size:13px;color:#6B6A64}"})),
                "usage": {"total_tokens": 10}}

    monkeypatch.setattr(generation, "_post_responses", fake_post)
    monkeypatch.setattr(generation, "job_prompt", lambda job_id: "보조 문구 색을 바꿔줘")
    _files, meta, _used, warnings = asyncio.run(agent_edit.run_edit_agent(
        {"id": "job_t", "kind": "edit"}, {"id": "prj_t", "name": "앱"}, "p", BASE, lambda *_: None))

    xc_calls = [u for u in tried if u.startswith("https://api.xingchiapi")]
    jars = [u for u in tried if u.startswith("https://jarvisai")]
    assert len(xc_calls) == 2          # 같은 호스트에서 2회 실패하면 그 뒤엔 건넌다(모델 2종 = 2회)
    assert len(jars) >= 3
    assert meta["agent"]["upstream"] == "https://jarvisai.to/v1"
    assert any("연속 실패" in w for w in warnings)


def test_edit_agent_without_changes_is_an_error(monkeypatch):
    monkeypatch.setattr(settings, "agent_url", "https://api.xingchiapi.com/v1/responses")
    monkeypatch.setattr(settings, "agent_key", "xc-key")
    monkeypatch.setattr(settings, "agent_models", ("gpt-6.1-sol",))
    monkeypatch.setattr(settings, "agent_max_turns", 2)
    monkeypatch.setattr(settings, "upstream2_key", "")
    monkeypatch.setattr(settings, "upstream2_url", "")

    async def fake_post(*a, **k):
        return {"output_text": "이미 잘 되어 있어서 바꾸지 않았습니다.", "usage": {"total_tokens": 10}}

    monkeypatch.setattr(generation, "_post_responses", fake_post)
    monkeypatch.setattr(generation, "job_prompt", lambda job_id: "그대로 둬")
    try:
        asyncio.run(agent_edit.run_edit_agent(
            {"id": "job_t", "kind": "edit"}, {"id": "prj_t", "name": "앱"}, "p", BASE, lambda *_: None))
    except generation.GenerationError as exc:
        assert exc.code == "invalid_output" and "바뀐 파일이 없습니다" in exc.message
    else:  # pragma: no cover
        raise AssertionError("변경 없는 결과는 실패로 처리해야 한다")


def test_produce_routes_edits_to_the_coding_agent(monkeypatch):
    async def fake_agent(job, project, prompt_text, base_files, set_stage):
        return [{"path": "src/App.tsx", "content": "x" * 40}], {"agent": {"model": "m"}}, [], []

    from server.app import agent_edit as module

    monkeypatch.setattr(settings, "provider", "gateway")
    monkeypatch.setattr(generation, "job_prompt", lambda job_id: "요청")
    monkeypatch.setattr(module, "run_edit_agent", fake_agent)
    files, meta, _used, _warnings = asyncio.run(generation.produce(
        {"id": "job_t", "kind": "edit", "model": "multi-agent-team"},
        {"id": "prj_t", "name": "앱"}, "prompt", BASE, lambda *_: None))
    assert meta["agent"]["model"] == "m" and files[0]["path"] == "src/App.tsx"

    async def fake_pipeline(job, project, prompt_text, base_files, set_stage):
        return [], {"pipeline": {"steps": []}}, [], []

    from server.app import pipeline as pipeline_module

    monkeypatch.setattr(pipeline_module, "run_pipeline", fake_pipeline)
    _files, meta2, _used, _warnings = asyncio.run(generation.produce(
        {"id": "job_t", "kind": "create", "model": "multi-agent-team"},
        {"id": "prj_t", "name": "앱"}, "prompt", [], lambda *_: None))
    assert "pipeline" in meta2
