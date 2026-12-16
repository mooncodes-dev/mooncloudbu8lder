"""Chat Completions 어댑터 — 요청/응답 변환과 모드 판별(네트워크 없음)."""
from __future__ import annotations

from server.app import llm_chat
from server.app.config import Settings


def test_is_chat_url():
    assert llm_chat.is_chat_url("https://new.xinjianya.top/v1/chat/completions")
    assert llm_chat.is_chat_url("https://new.xinjianya.top/v1/")
    assert llm_chat.is_chat_url("https://api.example.com/v1?x=1")
    assert not llm_chat.is_chat_url("https://oracle.moonnote.top/xingchi/v1/responses")
    assert not llm_chat.is_chat_url("https://gpt-sol-gateway.onrender.com/v1/responses")


def test_chat_endpoint_keeps_only_chat_path():
    url = "https://new.xinjianya.top/v1"
    assert llm_chat.chat_endpoint(url) == "https://new.xinjianya.top/v1/chat/completions"
    full = "https://new.xinjianya.top/v1/chat/completions"
    assert llm_chat.chat_endpoint(full) == full
    assert llm_chat.chat_endpoint(full + "/") == full


def test_model_chain_order_and_dedup():
    s = Settings(model="gemini-3.1-pro", model_fallbacks=("gemini-3.5-flash", "grok-4.7", "gemini-3.1-pro"))
    assert s.model_chain() == ["gemini-3.1-pro", "gemini-3.5-flash", "grok-4.7"]
    assert Settings(model="m").model_chain() == ["m"]


def test_resolved_mode_follows_url():
    chat = Settings(gateway_url="https://new.xinjianya.top/v1/chat/completions")
    responses = Settings(gateway_url="https://gpt-sol-gateway.onrender.com/v1/responses")
    forced = Settings(gateway_url="https://new.xinjianya.top/v1", gateway_mode="responses")
    assert chat.resolved_gateway_mode() == "chat"
    assert responses.resolved_gateway_mode() == "responses"
    assert forced.resolved_gateway_mode() == "responses"


def test_build_chat_body_first_call():
    body = llm_chat.build_chat_body(model="gemini-3.5-flash", instructions="SYS", input_value="앱 만들어줘",
                                    tool_defs=[{"type": "function", "name": "calc",
                                                "description": "계산", "parameters": {"type": "object"}}],
                                    max_tokens=4096)
    assert body["model"] == "gemini-3.5-flash"
    assert body["messages"][0] == {"role": "system", "content": "SYS"}
    assert body["messages"][1] == {"role": "user", "content": "앱 만들어줘"}
    assert body["tools"] == [{"type": "function", "function": {
        "name": "calc", "description": "계산", "parameters": {"type": "object"}}}]
    assert body["tool_choice"] == "auto"
    assert body["max_tokens"] == 4096
    # reasoning 은 chat 업스트림으로 보내지 않는다
    assert "reasoning" not in body


def test_build_chat_body_no_tools_no_max():
    body = llm_chat.build_chat_body(model="m", instructions="", input_value="hi", tool_defs=None)
    assert body == {"model": "m", "messages": [{"role": "user", "content": "hi"}]}


def test_build_chat_body_tool_items():
    items = [
        {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "프롬프트"}]},
        {"type": "function_call", "call_id": "call_1", "name": "calc", "arguments": "{\"a\":1}"},
        {"type": "function_call_output", "call_id": "call_1", "output": "{\"ok\":true}"},
    ]
    body = llm_chat.build_chat_body(model="m", instructions="SYS", input_value=items)
    roles = [m["role"] for m in body["messages"]]
    assert roles == ["system", "user", "assistant", "tool"]
    assert body["messages"][1]["content"] == "프롬프트"
    call = body["messages"][2]["tool_calls"][0]
    assert call["id"] == "call_1" and call["function"]["name"] == "calc"
    assert body["messages"][3] == {"role": "tool", "tool_call_id": "call_1", "content": "{\"ok\":true}"}


def test_strip_tools():
    body = {"model": "m", "messages": [], "tools": [{"type": "function"}], "tool_choice": "auto"}
    assert llm_chat.strip_tools(body) == {"model": "m", "messages": []}
    assert "tools" in body  # 원본은 그대로


def test_chat_to_responses_text():
    payload = {"choices": [{"message": {"role": "assistant", "content": "<file path=\"a\">x</file>"}}],
               "usage": {"prompt_tokens": 3, "completion_tokens": 4}, "model": "gemini-3.5-flash"}
    out = llm_chat.chat_to_responses(payload)
    assert out["output_text"] == "<file path=\"a\">x</file>"
    assert out["usage"]["completion_tokens"] == 4
    assert "output" not in out


def test_chat_to_responses_tool_calls():
    payload = {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
        {"id": "call_9", "type": "function", "function": {"name": "web_fetch", "arguments": "{\"url\":\"u\"}"}}]}}]}
    out = llm_chat.chat_to_responses(payload)
    assert out["output_text"] == ""
    assert out["output"][0] == {"type": "function_call", "call_id": "call_9", "name": "web_fetch",
                                "arguments": "{\"url\":\"u\"}"}


def test_chat_to_responses_empty():
    assert llm_chat.chat_to_responses({}) == {"output_text": ""}
    assert llm_chat.chat_to_responses({"choices": []}) == {"output_text": ""}


def test_responses_endpoint():
    assert llm_chat.responses_endpoint("https://jarvisai.to/v1") == "https://jarvisai.to/v1/responses"
    full = "https://jarvisai.to/v1/responses"
    assert llm_chat.responses_endpoint(full) == full
    assert llm_chat.responses_endpoint(full + "/") == full


def test_upstreams_chain():
    one = Settings(gateway_url="https://new.xinjianya.top/v1/chat/completions", gateway_key="k1",
                   model="gemini-3.1-pro-enhanced", model_fallbacks=("gemini-3.1-pro", "gemini-3.5-flash"))
    ups = one.upstreams()
    assert [u.mode for u in ups] == ["chat"]
    assert ups[0].models == ("gemini-3.1-pro-enhanced", "gemini-3.1-pro", "gemini-3.5-flash")

    two = Settings(gateway_url="https://new.xinjianya.top/v1/chat/completions", gateway_key="k1",
                   model="gemini-3.1-pro-enhanced",
                   upstream2_url="https://jarvisai.to/v1", upstream2_key="k2",
                   upstream2_models=("gpt-6-astra", "gpt-6.1-sol"))
    ups = two.upstreams()
    assert [(u.mode, u.models) for u in ups] == [("chat", ("gemini-3.1-pro-enhanced",)),
                                                 ("responses", ("gpt-6-astra", "gpt-6.1-sol"))]
    # 키가 없으면 그 업스트림은 건너뛴다
    assert len(Settings(gateway_url="https://x/v1/chat/completions", gateway_key="").upstreams()) == 0


def test_upstream4_sits_after_upstream2_and_same_name_keeps_provider_order():
    from server.app.config import Settings

    s = Settings(provider="gateway",
                 gateway_url="https://new.xinjianya.top/v1/chat/completions", gateway_key="k1",
                 model="gemini-3.1-pro-enhanced",
                 upstream3_url="https://integrate.api.nvidia.com/v1/chat/completions", upstream3_key="k3",
                 upstream3_models=("minimaxai/minimax-m3.1-flash",),
                 upstream2_url="https://jarvisai.to/v1", upstream2_key="k2",
                 upstream2_models=("gpt-6-astra", "gpt-6.1-sol"), upstream2_reasoning="low",
                 upstream4_url="https://openminds.one/v1", upstream4_key="k4",
                 upstream4_models=("gpt-6.1-sol",), upstream4_reasoning="low")
    ups = s.upstreams()
    assert [u.url for u in ups] == ["https://new.xinjianya.top/v1/chat/completions",
                                    "https://integrate.api.nvidia.com/v1/chat/completions",
                                    "https://jarvisai.to/v1", "https://openminds.one/v1"]
    # 같은 이름(gpt-6.1-sol)은 jarvisai.to 가 먼저, openminds.one 이 폴백
    assert [u.url for u in ups if "gpt-6.1-sol" in u.models] == ["https://jarvisai.to/v1",
                                                                  "https://openminds.one/v1"]
    # 모델 목록·선택기에는 한 번만 나온다
    names = [m["id"] for m in s.public()["models"]]
    assert names.count("gpt-6.1-sol") == 1


def test_upstream4_env_aliases(monkeypatch):
    from server.app.config import Settings

    monkeypatch.setenv("OPENMINDS_BASE_URL", "https://openminds.one/v1")
    monkeypatch.setenv("OPENMINDS_API_KEY", "sk-openminds-test")
    monkeypatch.delenv("MB_UPSTREAM4_URL", raising=False)
    monkeypatch.delenv("MB_UPSTREAM4_KEY", raising=False)
    monkeypatch.delenv("MB_UPSTREAM4_MODELS", raising=False)
    s = Settings.from_env()
    assert s.upstream4_url == "https://openminds.one/v1"
    assert s.upstream4_key == "sk-openminds-test"
    assert s.upstream4_models == ("gpt-6.1-sol",)


def test_call_model_same_name_tries_jarvis_then_openminds(monkeypatch):
    import asyncio

    from server.app import generation
    from server.app.config import Upstream, settings

    monkeypatch.setattr(settings, "gateway_key", "")
    monkeypatch.setattr(settings, "gateway_url", "")
    monkeypatch.setattr(settings, "upstream3_key", "")
    monkeypatch.setattr(settings, "upstream3_url", "")
    monkeypatch.setattr(settings, "upstream2_url", "https://jarvisai.to/v1")
    monkeypatch.setattr(settings, "upstream2_key", "k2")
    monkeypatch.setattr(settings, "upstream2_models", ("gpt-6-astra", "gpt-6.1-sol"))
    monkeypatch.setattr(settings, "upstream2_reasoning", "low")
    monkeypatch.setattr(settings, "upstream4_url", "https://openminds.one/v1")
    monkeypatch.setattr(settings, "upstream4_key", "k4")
    monkeypatch.setattr(settings, "upstream4_models", ("gpt-6.1-sol",))
    monkeypatch.setattr(settings, "upstream4_reasoning", "low")

    seen = []

    async def fake_responses(upstream, model, prompt_text, tool_defs, items, timeout=None):
        seen.append({"url": upstream.url, "model": model, "effort": generation.response_effort(upstream),
                     "timeout": timeout})
        if upstream.url.startswith("https://jarvisai"):
            raise generation.GenerationError("upstream", "Upstream HTTP/2 stream failed")
        return {"output_text": "ok", "usage": {"total_tokens": 5}, "_model": model}

    monkeypatch.setattr(generation, "_post_responses", fake_responses)
    out = asyncio.run(generation.call_model("앱 만들어 줘", models=["gpt-6.1-sol"], timeout=42))
    assert [s["url"] for s in seen] == ["https://jarvisai.to/v1", "https://openminds.one/v1"]
    assert out["_model"] == "gpt-6.1-sol"
    assert seen[-1]["effort"] == "low" and seen[-1]["timeout"] == 42
    # 업스트림 자체 설정이 비면 전역 추론 강도로 돌아간다
    monkeypatch.setattr(settings, "reasoning_effort", "high")
    assert generation.response_effort(Upstream(url="u", key="k", mode="responses", models=())) == "high"
    assert generation.response_effort(Upstream(url="u", key="k", mode="responses", models=(),
                                              reasoning="low")) == "low"


def test_error_line_normalizes():
    from server.app.generation import _error_line
    assert _error_line({"file": "src/App.tsx", "line": 68, "text": "Expected ';'"}) == "- src/App.tsx:68 Expected ';'"
    assert _error_line("그냥 문자열") == "그냥 문자열"


def test_fix_swapped_unions_only_touches_swapped_unions():
    from server.app.generation import fix_swapped_unions

    files = [
        {"path": "src/App.tsx", "content": "const [e, setE] = useState<WaterEntry null |>(null);"},
        {"path": "src/types.ts", "content": "type Maybe = string null |;\nconst ok = null | undefined;"},
        {"path": "src/ok.ts", "content": "type Good = string | null;"},
    ]
    fixed, changed = fix_swapped_unions(files)
    assert changed == 2
    assert fixed[0]["content"] == "const [e, setE] = useState<WaterEntry | null>(null);"
    assert fixed[1]["content"] == "type Maybe = string | null;\nconst ok = null | undefined;"
    assert fixed[2]["content"] == "type Good = string | null;"


def test_next_model_walks_chain(monkeypatch):
    from server.app import generation
    from server.app.config import settings

    monkeypatch.setattr(settings, "gateway_url", "https://new.xinjianya.top/v1/chat/completions")
    monkeypatch.setattr(settings, "gateway_key", "k1")
    monkeypatch.setattr(settings, "model", "gemini-3.1-pro-enhanced")
    monkeypatch.setattr(settings, "model_fallbacks", ("gemini-3.1-pro",))
    monkeypatch.setattr(settings, "upstream2_url", "https://jarvisai.to/v1")
    monkeypatch.setattr(settings, "upstream2_key", "k2")
    monkeypatch.setattr(settings, "upstream2_models", ("gpt-6-astra",))
    assert generation.next_model({"model": "gemini-3.1-pro-enhanced"}) == "gemini-3.1-pro"
    assert generation.next_model({"model": "gemini-3.1-pro"}) == "gpt-6-astra"
    assert generation.next_model({"model": "gpt-6-astra"}) == ""


def test_default_model_separate_from_primary_chain():
    s = Settings(gateway_url="https://new.xinjianya.top/v1/chat/completions", gateway_key="k1",
                 model="gemini-3.1-pro-enhanced", model_fallbacks=("gemini-3.1-pro", "gemini-3.5-flash"),
                 upstream2_url="https://jarvisai.to/v1", upstream2_key="k2",
                 upstream2_models=("gpt-6-astra", "gpt-6.1-sol"), default_model="gpt-6-astra")
    assert s.model_chain() == ["gemini-3.1-pro-enhanced", "gemini-3.1-pro", "gemini-3.5-flash"]
    assert s.default() == "gpt-6-astra"
    # 기본 모델은 두 번째 업스트림에 있으므로 chat 업스트림에는 붙지 않는다
    assert [u.models for u in s.upstreams()] == [("gemini-3.1-pro-enhanced", "gemini-3.1-pro", "gemini-3.5-flash"),
                                                 ("gpt-6-astra", "gpt-6.1-sol")]
    # 목록에 없는 기본값은 무시하고 첫 모델로 돌아간다
    assert Settings(model="gemini-3.5-flash", gateway_key="k1",
                    gateway_url="https://x/v1/chat/completions", default_model="없는모델").default() == "gemini-3.5-flash"


def test_nvidia_upstream_and_fallback_order():
    s = Settings(gateway_url="https://new.xinjianya.top/v1/chat/completions", gateway_key="k1",
                 model="gemini-3.1-pro-enhanced", model_fallbacks=("gemini-3.1-pro", "gemini-3.5-flash"),
                 upstream2_url="https://jarvisai.to/v1", upstream2_key="k2",
                 upstream2_models=("gpt-6-astra", "gpt-6.1-sol"),
                 upstream3_url="https://integrate.api.nvidia.com/v1/chat/completions", upstream3_key="k3",
                 upstream3_models=("nvidia/nemotron-3-ultra-550b-a55b", "moonshotai/kimi-k3.1-pro"),
                 default_model="nvidia/nemotron-3-ultra-550b-a55b",
                 fallback_order=("gpt-6-astra", "nvidia/nemotron-3-ultra-550b-a55b", "gemini-3.5-flash"))
    modes = {name: up.mode for up, name in s.ordered_models()}
    assert modes["nvidia/nemotron-3-ultra-550b-a55b"] == "chat"
    assert modes["gpt-6-astra"] == "responses"
    order = [name for _up, name in s.ordered_models(s.default())]
    assert order[0] == "nvidia/nemotron-3-ultra-550b-a55b"
    assert order[1] == "gpt-6-astra"


def test_chat_body_reasoning_effort():
    body = llm_chat.build_chat_body(model="moonshotai/kimi-k3.1-pro", instructions="s", input_value="hi",
                                    reasoning_effort="low")
    assert body["reasoning_effort"] == "low"
    assert "reasoning_effort" not in llm_chat.build_chat_body(model="m", instructions="s", input_value="hi")


def test_pipeline_helpers():
    from server.app import pipeline

    spec = pipeline._json_block('```json\n{"appTitle":"물 기록","files":[{"path":"src/App.tsx","role":"frontend"}]}\n```')
    assert spec["appTitle"] == "물 기록" and spec["files"][0]["path"] == "src/App.tsx"
    assert pipeline._json_block("설명만 있고 JSON 없음") == {}
    assert pipeline._json_block("앞부분 {bad json} 뒷부분") == {}
    assert pipeline.MULTI == "multi-agent-team"


def test_pipeline_frontend_chain_default_and_env_override(monkeypatch):
    from server.app import pipeline
    from server.app.config import settings

    monkeypatch.setattr(settings, "pipeline_frontend_models", ())
    monkeypatch.setattr(settings, "pipeline_frontend_timeout", 0)
    assert pipeline.frontend_models() == ("gpt-6.1-sol", "minimaxai/minimax-m3.1-flash",
                                         "nvidia/nemotron-3-ultra-550b-a55b")
    assert "gemini-3.5-flash" not in pipeline.FRONTEND_MODELS
    assert "moonshotai/kimi-k3.1-pro" not in pipeline.FRONTEND_MODELS
    assert pipeline.frontend_timeout() == pipeline.FRONTEND_TIMEOUT == 300.0
    monkeypatch.setattr(settings, "pipeline_frontend_timeout", 240)
    assert pipeline.frontend_timeout() == 240.0
    monkeypatch.setattr(settings, "pipeline_frontend_models", ("custom/front", "custom/backup"))
    assert pipeline.frontend_models() == ("custom/front", "custom/backup")
    monkeypatch.setenv("MB_PIPELINE_FRONTEND_MODELS", " custom/front, custom/backup , ")
    assert Settings.from_env().pipeline_frontend_models == ("custom/front", "custom/backup")
    monkeypatch.setenv("MB_PIPELINE_FRONTEND_TIMEOUT", "260")
    assert Settings.from_env().pipeline_frontend_timeout == 260.0


def test_pipeline_backend_chain_default_and_env_override(monkeypatch):
    from server.app import pipeline
    from server.app.config import settings

    monkeypatch.setattr(settings, "pipeline_backend_models", ())
    monkeypatch.setattr(settings, "pipeline_backend_timeout", 0)
    assert pipeline.BACKEND_MODELS == ("gpt-6.1-sol", "minimaxai/minimax-m3.1-flash",
                                       "gemini-3.1-pro", "nvidia/nemotron-3-ultra-550b-a55b")
    assert pipeline.backend_models() == pipeline.BACKEND_MODELS
    # 맨 뒤 폴백은 nemotron, 기존 1순위였던 nemotron·gpt-6-astra·gemini-3.5-flash 는 빠진다
    assert pipeline.BACKEND_MODELS[-1] == "nvidia/nemotron-3-ultra-550b-a55b"
    assert "gpt-6-astra" not in pipeline.BACKEND_MODELS
    assert "gemini-3.5-flash" not in pipeline.BACKEND_MODELS
    assert pipeline.backend_timeout() == pipeline.BACKEND_TIMEOUT == 300.0
    monkeypatch.setattr(settings, "pipeline_backend_timeout", 240)
    assert pipeline.backend_timeout() == 240.0
    monkeypatch.setattr(settings, "pipeline_backend_models", ("custom/back", "custom/backup"))
    assert pipeline.backend_models() == ("custom/back", "custom/backup")
    monkeypatch.setenv("MB_PIPELINE_BACKEND_MODELS", " custom/back, custom/backup , ")
    assert Settings.from_env().pipeline_backend_models == ("custom/back", "custom/backup")
    monkeypatch.setenv("MB_PIPELINE_BACKEND_TIMEOUT", "280")
    assert Settings.from_env().pipeline_backend_timeout == 280.0


def test_pipeline_backend_chain_attempt_order_through_upstreams(monkeypatch):
    import asyncio

    from server.app import generation, pipeline
    from server.app.config import settings

    monkeypatch.setattr(settings, "gateway_url", "https://new.xinjianya.top/v1/chat/completions")
    monkeypatch.setattr(settings, "gateway_key", "k1")
    monkeypatch.setattr(settings, "gateway_mode", "chat")
    monkeypatch.setattr(settings, "model", "gemini-3.1-pro-enhanced")
    monkeypatch.setattr(settings, "model_fallbacks", ("gemini-3.1-pro", "gemini-3.5-flash"))
    monkeypatch.setattr(settings, "primary_models", ())
    monkeypatch.setattr(settings, "upstream3_url", "https://integrate.api.nvidia.com/v1/chat/completions")
    monkeypatch.setattr(settings, "upstream3_key", "k3")
    monkeypatch.setattr(settings, "upstream3_models", ("nvidia/nemotron-3-ultra-550b-a55b",
                                                       "minimaxai/minimax-m3.1-flash"))
    monkeypatch.setattr(settings, "upstream2_url", "https://jarvisai.to/v1")
    monkeypatch.setattr(settings, "upstream2_key", "k2")
    monkeypatch.setattr(settings, "upstream2_models", ("gpt-6-astra", "gpt-6.1-sol"))
    monkeypatch.setattr(settings, "upstream2_reasoning", "low")
    monkeypatch.setattr(settings, "upstream4_url", "https://openminds.one/v1")
    monkeypatch.setattr(settings, "upstream4_key", "k4")
    monkeypatch.setattr(settings, "upstream4_models", ("gpt-6.1-sol",))
    monkeypatch.setattr(settings, "upstream4_reasoning", "low")
    monkeypatch.setattr(pipeline, "_available", lambda: {
        "gemini-3.1-pro-enhanced", "gemini-3.1-pro", "gemini-3.5-flash",
        "nvidia/nemotron-3-ultra-550b-a55b", "minimaxai/minimax-m3.1-flash",
        "gpt-6-astra", "gpt-6.1-sol",
    })

    seen = []

    async def fake_responses(upstream, model, prompt_text, tool_defs, items, timeout=None):
        seen.append((upstream.url, model))
        raise generation.GenerationError("upstream", "503")

    async def fake_chat(upstream, model, prompt_text, tool_defs, items, timeout=None):
        seen.append((upstream.url, model))
        raise generation.GenerationError("upstream", "503")

    monkeypatch.setattr(generation, "_post_responses", fake_responses)
    monkeypatch.setattr(generation, "_post_chat", fake_chat)
    try:
        asyncio.run(generation.call_model("백엔드", models=list(pipeline.backend_models()), timeout=300))
        raise AssertionError("모든 후보가 실패하면 GenerationError 여야 한다")
    except generation.GenerationError:
        pass
    # gpt-6.1-sol 은 jarvisai.to → openminds.one, 그다음 NVIDIA minimax, gateway gemini-3.1-pro, 맨 뒤 nemotron
    assert seen == [
        ("https://jarvisai.to/v1", "gpt-6.1-sol"),
        ("https://openminds.one/v1", "gpt-6.1-sol"),
        ("https://integrate.api.nvidia.com/v1/chat/completions", "minimaxai/minimax-m3.1-flash"),
        ("https://new.xinjianya.top/v1/chat/completions", "gemini-3.1-pro"),
        ("https://integrate.api.nvidia.com/v1/chat/completions", "nvidia/nemotron-3-ultra-550b-a55b"),
    ]


def test_pipeline_backend_chain_filters_unavailable_and_uses_backend_timeout(monkeypatch):
    import asyncio
    import json

    from server.app import pipeline
    from server.app.config import settings

    monkeypatch.setattr(settings, "pipeline_backend_models", ())
    monkeypatch.setattr(settings, "pipeline_backend_timeout", 0)
    monkeypatch.setattr(pipeline, "_available", lambda: {
        "gpt-6-astra", "minimaxai/minimax-m3.1-flash", "nvidia/nemotron-3-ultra-550b-a55b",
        "gpt-6.1-sol",
    })
    spec = {"appTitle": "할 일", "palette": {}, "collections": [], "files": [
        {"path": "src/types.ts", "role": "backend", "desc": "타입"},
        {"path": "src/App.tsx", "role": "frontend", "desc": "화면"},
    ]}
    backend_call = {}

    async def fake_call_model(step_prompt, **kwargs):
        models = list(kwargs.get("models") or [])
        if "[총괄 아키텍트 역할]" in step_prompt:
            return {"output_text": json.dumps(spec, ensure_ascii=False),
                    "usage": {"total_tokens": 100}, "_model": models[0]}
        if "[백엔드 엔지니어 역할]" in step_prompt:
            backend_call["models"] = models
            backend_call["timeout"] = kwargs.get("timeout")
            # 1순위 gpt-6.1-sol 이 실패해 call_model 이 2순위로 넘어간 결과
            return {"output_text": '<file path="src/types.ts">\nexport interface Todo { id: string; title: string; }\n</file>',
                    "usage": {"total_tokens": 200}, "_model": "minimaxai/minimax-m3.1-flash"}
        return {"output_text": '<file path="src/App.tsx">\nexport default function App() { return <div>할 일</div>; }\n</file>',
                "usage": {"total_tokens": 300}, "_model": models[0]}

    monkeypatch.setattr(pipeline, "call_model", fake_call_model)
    _files, meta, _used, _warnings = asyncio.run(pipeline.run_pipeline(
        {"id": "job_b", "kind": "create"}, {"id": "prj_b", "name": "할 일"},
        "할 일 앱", [], lambda *_: None))
    # 설정에 없는 gemini-3.1-pro 는 빠지고, 남은 후보가 체인 순서 그대로 전달된다
    assert backend_call == {
        "models": ["gpt-6.1-sol", "minimaxai/minimax-m3.1-flash", "nvidia/nemotron-3-ultra-550b-a55b"],
        "timeout": 300.0,
    }
    steps = meta["pipeline"]["steps"]
    assert steps[1]["role"] == "backend" and steps[1]["model"] == "minimaxai/minimax-m3.1-flash"
    assert "2:minimaxai/minimax-m3.1-flash" in pipeline.summary_note(meta)


def test_pipeline_frontend_sol_first_fallback_reports_actual_model_and_union_repair(monkeypatch):
    import asyncio
    import json

    from server.app import generation, pipeline
    from server.app.config import settings

    monkeypatch.setattr(settings, "pipeline_frontend_models", ())
    monkeypatch.setattr(pipeline, "_available", lambda: {
        "gpt-6-astra", "gpt-6.1-sol", "nvidia/nemotron-3-ultra-550b-a55b",
        "minimaxai/minimax-m3.1-flash",
    })
    spec = {"appTitle": "물 기록", "palette": {}, "collections": [], "files": [
        {"path": "src/types.ts", "role": "backend", "desc": "타입"},
        {"path": "src/App.tsx", "role": "frontend", "desc": "화면"},
    ]}
    seen_models = []
    backend_seen = []

    async def fake_call_model(step_prompt, **kwargs):
        models = list(kwargs.get("models") or [])
        if "[총괄 아키텍트 역할]" in step_prompt:
            return {"output_text": json.dumps(spec, ensure_ascii=False),
                    "usage": {"total_tokens": 100}, "_model": models[0]}
        if "[백엔드 엔지니어 역할]" in step_prompt:
            backend_seen.append(models)
            return {"output_text": '<file path="src/types.ts">\nexport interface WaterEntry { id: string; amount: number; }\n</file>',
                    "usage": {"total_tokens": 200}, "_model": models[0]}
        seen_models.append(models)
        # 프런트 체인은 한 번에 넘어온다 — 1순위 gpt-6.1-sol(jarvisai→openminds)이 실패하면
        # call_model 이 다음 후보로 넘어간 것과 같은 결과를 내도록 minimax 를 쓴 것으로 돌려준다.
        return {"output_text": '<file path="src/App.tsx">\nconst [e, setE] = useState<WaterEntry null |>(null);\nexport default function App() { return <div>{e?.amount}</div>; }\n</file>',
                "usage": {"total_tokens": 300}, "_model": "minimaxai/minimax-m3.1-flash"}

    monkeypatch.setattr(pipeline, "call_model", fake_call_model)
    files, meta, _used, _warnings = asyncio.run(pipeline.run_pipeline(
        {"id": "job_t", "kind": "create"}, {"id": "prj_t", "name": "물 기록"},
        "물 마시기 기록 앱", [], lambda *_: None))
    assert backend_seen == [["gpt-6.1-sol", "minimaxai/minimax-m3.1-flash",
                             "nvidia/nemotron-3-ultra-550b-a55b"]]
    assert seen_models == [["gpt-6.1-sol", "minimaxai/minimax-m3.1-flash",
                            "nvidia/nemotron-3-ultra-550b-a55b"]]
    steps = meta["pipeline"]["steps"]
    assert [s["model"] for s in steps] == [
        "gpt-6-astra", "gpt-6.1-sol", "minimaxai/minimax-m3.1-flash"]
    assert "3:minimaxai/minimax-m3.1-flash" in pipeline.summary_note(meta)
    fixed, changed = generation.fix_swapped_unions(files)
    app = next(f for f in fixed if f["path"] == "src/App.tsx")
    assert changed == 1 and "WaterEntry | null" in app["content"]


def test_multi_agent_is_selectable_and_default(monkeypatch):
    from server.app import generation
    from server.app.config import settings

    monkeypatch.setattr(settings, "provider", "gateway")
    monkeypatch.setattr(settings, "default_model", "multi-agent-team")
    monkeypatch.setattr(settings, "gateway_key", "k1")
    monkeypatch.setattr(settings, "gateway_url", "https://new.xinjianya.top/v1/chat/completions")
    assert generation.model_allowed("multi-agent-team") is True
    assert settings.default() == "multi-agent-team"
    assert settings.public()["models"][0]["id"] == "multi-agent-team"
    assert settings.public()["models"][0]["credits"] == 3
