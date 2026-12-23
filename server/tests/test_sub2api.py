"""sub2api-lite 통합 게이트웨이 연동 — 업스트림 순서·폴백·파이프라인 후보·모델 목록."""
from __future__ import annotations

import asyncio

from server.app import agent_edit, engines, generation, muse_bridge, pipeline
from server.app.config import (
    MODEL_BASE_CREDITS,
    MODEL_LABELS,
    MUSE_MODEL,
    Settings,
    Upstream,
    credit_base,
    settings,
)

SUB2API = "https://sub2api-lite.onrender.com/v1/chat/completions"


def test_settings_from_env_registers_sub2api_upstream(monkeypatch):
    monkeypatch.setenv("MB_SUB2API_URL", SUB2API)
    monkeypatch.setenv("MB_SUB2API_KEY", "sk-lite-test")
    monkeypatch.setenv("MB_SUB2API_MODELS", " gemini-helium-auto , muse-spark,gpt-6.2-astra ")
    monkeypatch.delenv("MB_SUB2API_MODE", raising=False)
    monkeypatch.delenv("MB_SUB2API_REASONING", raising=False)
    s = Settings.from_env()
    assert s.sub2api_url == SUB2API and s.sub2api_key == "sk-lite-test"
    assert s.sub2api_models == ("gemini-helium-auto", "muse-spark", "gpt-6.2-astra")
    assert s.sub2api_mode == "chat"
    sub = [u for u in s.upstreams() if u.url == SUB2API]
    assert len(sub) == 1 and sub[0].mode == "chat" and sub[0].models == s.sub2api_models
    # 키가 비면 등록하지 않는다
    monkeypatch.delenv("MB_SUB2API_KEY", raising=False)
    assert not any(u.url == SUB2API for u in Settings.from_env().upstreams())


def test_sub2api_sits_after_public_keys_and_before_muse_bridge():
    kakou = Upstream(url="https://kakouai.top/v1/chat/completions", key="kakou-key", mode="chat",
                     models=("gpt-6.2-astra",))
    s = Settings(provider="gateway", gateway_url="https://new.xinjianya.top/v1/chat/completions", gateway_key="k1",
                 model="gemini-3.1-pro-enhanced", extra_upstreams=(kakou,),
                 sub2api_url=SUB2API, sub2api_key="sk-lite-test", sub2api_mode="chat",
                 sub2api_models=("gemini-helium-auto", "muse-spark", "gpt-6.2-astra"),
                 muse_bridge_token="bridge-token")
    urls = [u.url for u in s.upstreams()]
    assert urls == ["https://new.xinjianya.top/v1/chat/completions", kakou.url, SUB2API,
                    "muse-bridge://muse-spark"]
    # 같은 모델(gpt-6.2-astra)은 기존 공익 키(kakou)가 먼저, sub2api-lite 가 폴백
    assert [u.url for u in s.upstreams() if "gpt-6.2-astra" in u.models] == [kakou.url, SUB2API]
    # sub2api-lite 전용 모델은 이 게이트웨이만 서빙
    assert [u.url for u in s.upstreams() if "gemini-helium-auto" in u.models] == [SUB2API]
    # muse-spark 는 sub2api-lite(chat) 다음에 내장 브리지(muse)가 폴백
    assert [u.mode for u in s.upstreams() if MUSE_MODEL in u.models] == ["chat", "muse"]
    names = [m["id"] for m in s.public()["models"]]
    assert names.count("gemini-helium-auto") == 1 and names.count(MUSE_MODEL) == 1


def test_call_model_uses_sub2api_only_model_and_falls_back_for_shared(monkeypatch):
    kakou = Upstream(url="https://kakouai.top/v1/chat/completions", key="kakou-key", mode="chat",
                     models=("gpt-6.2-astra",))
    sub = Upstream(url=SUB2API, key="sk-lite-test", mode="chat",
                   models=("gemini-helium-auto", "muse-spark", "gpt-6.2-astra"))
    monkeypatch.setattr(settings, "upstreams", lambda: [kakou, sub])
    monkeypatch.setattr(settings, "fallback_order", ())
    seen: list[tuple[str, str]] = []

    async def fake_chat(upstream, model, prompt_text, tool_defs, items, timeout=None, instructions=None):
        seen.append((upstream.url, model))
        if upstream.url == kakou.url:
            raise generation.GenerationError("upstream", "503")
        return {"output_text": f"ok:{model}", "usage": {"total_tokens": 7}, "_model": model}

    monkeypatch.setattr(generation, "_post_chat", fake_chat)
    out = asyncio.run(generation.call_model("프롬프트", models=["gpt-6.2-astra"], timeout=30))
    assert seen == [(kakou.url, "gpt-6.2-astra"), (SUB2API, "gpt-6.2-astra")]
    assert out["output_text"] == "ok:gpt-6.2-astra" and out["_model"] == "gpt-6.2-astra"

    seen.clear()
    out2 = asyncio.run(generation.call_model("프롬프트", model="gemini-helium-auto", timeout=30))
    assert seen == [(SUB2API, "gemini-helium-auto")]
    assert out2["_model"] == "gemini-helium-auto"


def test_pipeline_chains_add_sub2api_models_before_muse(monkeypatch):
    monkeypatch.setattr(settings, "pipeline_architect_models", ())
    monkeypatch.setattr(settings, "pipeline_backend_models", ())
    monkeypatch.setattr(settings, "pipeline_frontend_models", ())
    monkeypatch.setattr(settings, "sub2api_models", ())
    assert pipeline.architect_models() == pipeline.ARCHITECT_MODELS
    assert pipeline.backend_models() == pipeline.BACKEND_MODELS
    assert pipeline.frontend_models() == pipeline.FRONTEND_MODELS

    monkeypatch.setattr(settings, "sub2api_models",
                        ("gemini-helium-auto", "muse-spark", "gpt-6.2-astra",
                         "nvidia/nemotron-3-ultra-550b"))
    for chain in (pipeline.architect_models(), pipeline.backend_models(), pipeline.frontend_models()):
        assert chain[-1] == MUSE_MODEL
        assert "gemini-helium-auto" in chain and "nvidia/nemotron-3-ultra-550b" in chain
        assert chain.index("gemini-helium-auto") < chain.index(MUSE_MODEL)
        assert chain.count("gpt-6.2-astra") == 1
        assert chain[:-1].count(MUSE_MODEL) == 0
    # 총괄 체인은 MB_PIPELINE_ARCHITECT_MODELS 로 덮어쓸 수 있다
    monkeypatch.setenv("MB_PIPELINE_ARCHITECT_MODELS", " custom/arch , custom/backup ")
    assert Settings.from_env().pipeline_architect_models == ("custom/arch", "custom/backup")


def test_sub2api_model_credits_and_labels():
    assert MODEL_BASE_CREDITS["gemini-helium-auto"] == 2
    assert credit_base("gemini-helium-auto") == 2
    assert credit_base("nvidia/nemotron-3-ultra-550b") == 3
    assert credit_base("nvidia/nemotron-3-super-120b") == 2
    assert credit_base("nvidia/minimax-m3.1-flash") == 1
    for name in ("gemini-helium-auto", "nvidia/nemotron-3-ultra-550b",
                 "nvidia/nemotron-3-super-120b", "nvidia/nemotron-3.5-lightning",
                 "nvidia/minimax-m3.1-flash", "stepfun/step-5-preview"):
        assert name in MODEL_LABELS


def test_muse_engine_status_reports_gateway_when_only_sub2api_serves(monkeypatch):
    monkeypatch.setattr(settings, "sub2api_url", SUB2API)
    monkeypatch.setattr(settings, "sub2api_key", "sk-lite-test")
    monkeypatch.setattr(settings, "sub2api_models", (MUSE_MODEL,))
    monkeypatch.setattr(settings, "muse_bridge_token", "")
    muse_bridge.manager.reset()
    by_id = {e["id"]: e for e in engines.list_engines({"email": "someone@example.com"})}
    assert by_id["muse-spark"]["online"] == 0
    assert "게이트웨이 경유" in by_id["muse-spark"]["status"]


def test_public_edit_agent_attempts_include_sub2api_models(monkeypatch):
    monkeypatch.setattr(settings, "agent_url", "")
    monkeypatch.setattr(settings, "agent_key", "")
    monkeypatch.setattr(settings, "agent_models", ())
    monkeypatch.setattr(settings, "upstream2_url", "")
    monkeypatch.setattr(settings, "upstream2_key", "")
    monkeypatch.setattr(settings, "upstream3_url", "")
    monkeypatch.setattr(settings, "upstream3_key", "")
    monkeypatch.setattr(settings, "upstream4_url", "")
    monkeypatch.setattr(settings, "upstream4_key", "")
    monkeypatch.setattr(settings, "extra_upstreams", ())
    monkeypatch.setattr(settings, "muse_bridge_token", "")
    monkeypatch.setattr(settings, "sub2api_url", SUB2API)
    monkeypatch.setattr(settings, "sub2api_key", "sk-lite-test")
    monkeypatch.setattr(settings, "sub2api_models",
                        ("gpt-6.2-astra", "agnes-3.0-flash", "nvidia/nemotron-3-super-120b"))
    monkeypatch.setattr(settings, "agent_last_resort_models", ())
    attempts = [(up.url, model) for up, model in agent_edit.agent_attempts(public_only=True)]
    assert (SUB2API, "gpt-6.2-astra") in attempts
    assert (SUB2API, "agnes-3.0-flash") in attempts
    assert (SUB2API, "nvidia/nemotron-3-super-120b") in attempts
