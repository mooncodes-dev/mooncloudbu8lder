"""ow.moonnote.top 키리스 Gemini 게이트웨이 연동 — 업스트림 순서·무키 헤더·파이프라인 후보·모델 목록."""
from __future__ import annotations

import asyncio

from server.app import agent_edit, generation, llm_chat, pipeline
from server.app.config import (
    MODEL_BASE_CREDITS,
    MODEL_LABELS,
    MUSE_MODEL,
    Settings,
    Upstream,
    credit_base,
    settings,
)

OW_BASE = "https://ow.moonnote.top/v1"
OW_CHAT = "https://ow.moonnote.top/v1/chat/completions"
SUB2API = "https://sub2api-lite.onrender.com/v1/chat/completions"


def test_settings_from_env_registers_keyless_ow_upstream(monkeypatch):
    monkeypatch.setenv("MB_OW_URL", OW_BASE)
    monkeypatch.delenv("MB_OW_KEY", raising=False)
    monkeypatch.delenv("MB_OW_MODELS", raising=False)
    monkeypatch.delenv("MB_OW_MODE", raising=False)
    s = Settings.from_env()
    assert s.ow_url == OW_BASE and s.ow_key == ""
    # 모델 목록을 비우면 gemini-auto 하나로 본다
    ow = [u for u in s.upstreams() if u.url == OW_BASE]
    assert len(ow) == 1 and ow[0].key == "" and ow[0].mode == "chat" and ow[0].models == ("gemini-auto",)
    # /v1 베이스 URL 이면 chat 엔드포인트로 펼친다
    assert llm_chat.chat_endpoint(OW_BASE) == OW_CHAT

    monkeypatch.setenv("MB_OW_MODELS", " gemini-auto ")
    monkeypatch.setenv("MB_OW_KEY", "optional-key")
    s2 = Settings.from_env()
    ow2 = [u for u in s2.upstreams() if u.url == OW_BASE]
    assert ow2[0].key == "optional-key" and ow2[0].models == ("gemini-auto",)

    monkeypatch.delenv("MB_OW_URL", raising=False)
    assert not any(u.url == OW_BASE for u in Settings.from_env().upstreams())


def test_ow_sits_after_sub2api_and_before_muse_bridge():
    sub = Upstream(url=SUB2API, key="sk-lite-test", mode="chat", models=("gemini-helium-auto",))
    s = Settings(provider="gateway", gateway_url="https://new.xinjianya.top/v1/chat/completions",
                 gateway_key="k1", model="gemini-3.1-pro-enhanced",
                 sub2api_url=SUB2API, sub2api_key="sk-lite-test", sub2api_mode="chat",
                 sub2api_models=("gemini-helium-auto",),
                 ow_url=OW_BASE, ow_key="", ow_mode="chat", ow_models=(),
                 muse_bridge_token="bridge-token")
    urls = [u.url for u in s.upstreams()]
    assert urls == ["https://new.xinjianya.top/v1/chat/completions", SUB2API, OW_BASE,
                    "muse-bridge://muse-spark"]
    ow = [u for u in s.upstreams() if u.url == OW_BASE][0]
    assert ow.mode == "chat" and ow.key == "" and ow.models == ("gemini-auto",)
    # 모델 선택기 목록에 gemini-auto 가 한 번, 라벨·크레딧과 함께 나온다
    models = s.public()["models"]
    hits = [m for m in models if m["id"] == "gemini-auto"]
    assert len(hits) == 1 and hits[0]["api"] == "chat" and hits[0]["label"] == MODEL_LABELS["gemini-auto"]
    assert [m["id"] for m in models].count("gemini-helium-auto") == 1
    assert any(m["id"] == MUSE_MODEL for m in models)
    assert sub.url in urls


def test_ow_model_credits_and_labels():
    assert MODEL_BASE_CREDITS["gemini-auto"] == 2
    assert credit_base("gemini-auto") == 2
    assert "gemini-auto" in MODEL_LABELS


def test_post_chat_omits_authorization_header_when_keyless(monkeypatch):
    seen: list[dict] = []

    class FakeResponse:
        status_code = 200
        text = '{"choices":[{"message":{"role":"assistant","content":"ok"}}]}'

    class FakeSession:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def post(self, url, json, headers):
            seen.append({"url": url, "headers": dict(headers), "json": json})
            return FakeResponse()

        async def close(self):
            return None

    monkeypatch.setattr(llm_chat, "CurlAsyncSession", FakeSession)
    status, _text = asyncio.run(llm_chat.post_chat(OW_CHAT, {"model": "gemini-auto", "messages": []},
                                                   api_key="", timeout=30))
    assert status == 200
    assert seen[0]["url"] == OW_CHAT
    assert "Authorization" not in seen[0]["headers"]
    assert seen[0]["headers"]["Content-Type"] == "application/json"

    asyncio.run(llm_chat.post_chat(OW_CHAT, {"model": "m", "messages": []}, api_key="sk-test", timeout=30))
    assert seen[1]["headers"]["Authorization"] == "Bearer sk-test"


def test_call_model_uses_ow_gateway_for_gemini_auto(monkeypatch):
    ow = Upstream(url=OW_BASE, key="", mode="chat", models=("gemini-auto",))
    other = Upstream(url="https://kakouai.top/v1/chat/completions", key="kakou", mode="chat",
                     models=("gpt-6.2-astra",))
    monkeypatch.setattr(settings, "upstreams", lambda: [other, ow])
    monkeypatch.setattr(settings, "fallback_order", ())
    seen: list[tuple[str, str, str]] = []

    async def fake_chat(upstream, model, prompt_text, tool_defs, items, timeout=None, instructions=None):
        seen.append((upstream.url, model, upstream.key))
        if model != "gemini-auto":
            raise generation.GenerationError("upstream", "503")
        return {"output_text": f"ok:{model}", "usage": {"total_tokens": 7}, "_model": model}

    monkeypatch.setattr(generation, "_post_chat", fake_chat)
    out = asyncio.run(generation.call_model("프롬프트", model="gemini-auto", timeout=30))
    assert seen == [(OW_BASE, "gemini-auto", "")]
    assert out["output_text"] == "ok:gemini-auto" and out["_model"] == "gemini-auto"
    assert generation.model_allowed("gemini-auto") is True


def test_pipeline_chains_add_ow_models_before_muse(monkeypatch):
    monkeypatch.setattr(settings, "pipeline_architect_models", ())
    monkeypatch.setattr(settings, "pipeline_backend_models", ())
    monkeypatch.setattr(settings, "pipeline_frontend_models", ())
    monkeypatch.setattr(settings, "sub2api_models", ("gemini-helium-auto",))
    monkeypatch.setattr(settings, "ow_url", OW_BASE)
    monkeypatch.setattr(settings, "ow_models", ())
    for chain in (pipeline.architect_models(), pipeline.backend_models(), pipeline.frontend_models()):
        assert chain[-1] == MUSE_MODEL
        assert chain[-2] == "gemini-auto"
        assert chain.count("gemini-auto") == 1
        assert chain.index("gemini-helium-auto") < chain.index("gemini-auto") < chain.index(MUSE_MODEL)

    monkeypatch.setattr(settings, "ow_url", "")
    monkeypatch.setattr(settings, "sub2api_models", ())
    monkeypatch.setattr(settings, "ow_models", ())
    assert pipeline.backend_models() == pipeline.BACKEND_MODELS

    monkeypatch.setattr(settings, "ow_url", OW_BASE)
    monkeypatch.setattr(settings, "ow_models", ("gemini-auto",))
    assert pipeline.frontend_models()[-2:] == ("gemini-auto", MUSE_MODEL)


def test_public_edit_agent_attempts_include_ow_gemini_auto(monkeypatch):
    monkeypatch.setattr(settings, "agent_url", "")
    monkeypatch.setattr(settings, "agent_key", "")
    monkeypatch.setattr(settings, "agent_models", ())
    monkeypatch.setattr(settings, "upstream2_url", "")
    monkeypatch.setattr(settings, "upstream2_key", "")
    monkeypatch.setattr(settings, "upstream3_url", "")
    monkeypatch.setattr(settings, "upstream3_key", "")
    monkeypatch.setattr(settings, "upstream4_url", "")
    monkeypatch.setattr(settings, "upstream4_key", "")
    monkeypatch.setattr(settings, "gateway_url", "")
    monkeypatch.setattr(settings, "gateway_key", "")
    monkeypatch.setattr(settings, "extra_upstreams", ())
    monkeypatch.setattr(settings, "sub2api_url", "")
    monkeypatch.setattr(settings, "sub2api_key", "")
    monkeypatch.setattr(settings, "sub2api_models", ())
    monkeypatch.setattr(settings, "muse_bridge_token", "")
    monkeypatch.setattr(settings, "ow_url", OW_BASE)
    monkeypatch.setattr(settings, "ow_key", "")
    monkeypatch.setattr(settings, "ow_models", ())
    monkeypatch.setattr(settings, "agent_last_resort_models", ())
    attempts = [(up.url, model) for up, model in agent_edit.agent_attempts(public_only=True)]
    assert (OW_BASE, "gemini-auto") in attempts
