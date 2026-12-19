"""내장 muse-spark GET 롱폴 워커 브리지 단위·왕복 검증.

- 워커 0명이면 await 없이 즉시 스킵(0초)
- 라운드 로빈 큐 배분
- 타임아웃
- GET 폴링 + 결과 청크 왕복(모의 워커) → call_model('muse-spark') 200
- 토큰 인증·/api/public/config 노출·3단 협업 체인 포함·부분수정 에이전트 제외
"""
from __future__ import annotations

import asyncio
import base64
import json
import time

import httpx
import pytest

from server.app import generation, muse_bridge, pipeline
from server.app.config import MUSE_MODEL, Upstream, settings
from server.app.main import app

TOKEN = "unit-bridge-token-0123456789"


@pytest.fixture(autouse=True)
def _clean_bridge(monkeypatch):
    muse_bridge.manager.reset()
    yield
    muse_bridge.manager.reset()


def _muse_upstream() -> Upstream:
    return Upstream(url="muse-bridge://muse-spark", key=TOKEN, mode="muse", models=(MUSE_MODEL,))


# ── 매니저 단위 ──────────────────────────────────────────────────────────

def test_zero_online_workers_skip_immediately():
    async def scenario():
        started = time.perf_counter()
        with pytest.raises(muse_bridge.MuseBridgeError) as exc:
            await muse_bridge.manager.chat("프롬프트", timeout=30)
        elapsed = time.perf_counter() - started
        assert exc.value.code == "muse_no_workers"
        assert elapsed < 0.1          # 30초 타임아웃을 기다리지 않는다
        assert muse_bridge.manager.online_count() == 0
    asyncio.run(scenario())


def test_round_robin_queue_and_results():
    async def scenario():
        mgr = muse_bridge.MuseBridge()
        # 워커 두 명이 각각 롱폴로 등록한다.
        polls = [asyncio.create_task(mgr.poll(name, wait=5)) for name in ("w-a", "w-b")]
        await asyncio.sleep(0.02)
        assert mgr.online_count() == 2

        first = asyncio.create_task(mgr.chat("요청1", timeout=2))
        second = asyncio.create_task(mgr.chat("요청2", timeout=2))
        await asyncio.sleep(0.02)
        batches = await asyncio.gather(*polls)
        by_worker = {}
        for name, batch in zip(("w-a", "w-b"), batches):
            assert len(batch) == 1
            by_worker[name] = batch[0]
        # 라운드 로빈: 요청1 → w-a, 요청2 → w-b
        assert by_worker["w-a"]["prompt"] == "요청1"
        assert by_worker["w-b"]["prompt"] == "요청2"
        assert by_worker["w-a"]["model"] == "muse-spark"
        assert by_worker["w-a"]["type"] == "chat"

        for name, item in by_worker.items():
            mgr.submit_result(item["id"], {"id": item["id"], "text": f"{name} 응답",
                                           "usage": {"total_tokens": 10}, "worker": name})
        r1, r2 = await asyncio.gather(first, second)
        assert r1["text"] == "w-a 응답" and r2["text"] == "w-b 응답"
        assert mgr.completed == 2 and mgr.failed == 0
    asyncio.run(scenario())


def test_timeout_marks_failed():
    async def scenario():
        mgr = muse_bridge.MuseBridge()
        poll = asyncio.create_task(mgr.poll("slow-w", wait=5))
        await asyncio.sleep(0.02)
        started = time.perf_counter()
        with pytest.raises(muse_bridge.MuseBridgeError) as exc:
            await mgr.chat("느린 요청", timeout=0.15)
        assert exc.value.code == "muse_timeout"
        assert 0.1 <= time.perf_counter() - started < 1.0
        assert mgr.failed == 1
        poll.cancel()
        try:
            await poll
        except asyncio.CancelledError:
            pass
    asyncio.run(scenario())


def test_call_model_skips_muse_without_workers_in_zero_seconds(monkeypatch):
    """muse-spark 가 체인 중간에 있어도 워커가 0명이면 대기 없이 다음 후보로 넘어간다."""
    monkeypatch.setattr(settings, "muse_bridge_token", TOKEN)
    fake_chat = Upstream(url="http://fake.local/v1/chat/completions", key="k", mode="chat",
                         models=("fake-chat-model",))
    monkeypatch.setattr(settings, "upstreams", lambda: [fake_chat, _muse_upstream()])

    async def fake_post_chat(upstream, model, prompt_text, tool_defs, items, timeout=None, instructions=None):
        return {"output_text": "다음 모델 응답", "usage": {"total_tokens": 12}}

    monkeypatch.setattr(generation, "_post_chat", fake_post_chat)

    async def scenario():
        started = time.perf_counter()
        payload = await generation.call_model("안녕", models=["muse-spark", "fake-chat-model"], timeout=30)
        elapsed = time.perf_counter() - started
        assert generation.text_of(payload) == "다음 모델 응답"
        assert payload["_model"] == "fake-chat-model"
        assert elapsed < 0.2
    asyncio.run(scenario())


def test_call_model_raises_fast_when_only_muse_and_no_workers(monkeypatch):
    monkeypatch.setattr(settings, "muse_bridge_token", TOKEN)
    monkeypatch.setattr(settings, "upstreams", lambda: [_muse_upstream()])

    async def scenario():
        started = time.perf_counter()
        with pytest.raises(generation.GenerationError) as exc:
            await generation.call_model("안녕", models=["muse-spark"], timeout=30)
        assert exc.value.code == "muse_offline"
        assert time.perf_counter() - started < 0.2
    asyncio.run(scenario())


# ── HTTP·모의 워커 왕복 ──────────────────────────────────────────────────

def test_http_auth_and_status(monkeypatch):
    monkeypatch.setattr(settings, "muse_bridge_token", TOKEN)

    async def scenario():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            assert (await c.get("/api/muse-bridge/status")).status_code == 401
            assert (await c.get("/api/muse-bridge/status", params={"token": "wrong"})).status_code == 401
            assert (await c.get("/api/muse-bridge/poll",
                                params={"token": "wrong", "name": "w"})).status_code == 401
            # 토큰이 없으면 POST 도 401
            assert (await c.post("/api/muse-bridge/result",
                                 json={"id": "x", "text": "y"})).status_code == 401
            ok = await c.get("/api/muse-bridge/status", params={"token": TOKEN})
            assert ok.status_code == 200
            body = ok.json()
            assert body["ok"] is True and body["online"] == 0 and body["model"] == "muse-spark"
            # 헤더 인증도 받는다
            assert (await c.get("/api/muse-bridge/status",
                                headers={"X-Muse-Bridge-Token": TOKEN})).status_code == 200
            # 이름이 없으면 400
            assert (await c.get("/api/muse-bridge/poll", params={"token": TOKEN})).status_code == 400
    asyncio.run(scenario())


def test_http_longpoll_chunked_roundtrip_through_call_model(monkeypatch):
    monkeypatch.setattr(settings, "muse_bridge_token", TOKEN)
    monkeypatch.setattr(settings, "muse_bridge_online_window", 10.0)
    monkeypatch.setattr(settings, "upstreams", lambda: [_muse_upstream()])
    long_text = "완료된 코드입니다.\n" + ("<file path=\"src/App.tsx\">\nexport default function App(){return <main>안녕</main>}\n</file>\n" * 6)

    async def scenario():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test",
                                     timeout=httpx.Timeout(15)) as c:
            async def worker():
                poll = await c.get("/api/muse-bridge/poll",
                                   params={"token": TOKEN, "name": "mock-w1", "wait": 5, "host": "sandbox-1"})
                assert poll.status_code == 200, poll.text
                batch = poll.json()["requests"]
                assert len(batch) == 1
                req = batch[0]
                assert req["prompt"] == "안녕 muse"
                assert req["instructions"]            # SYSTEM 지침이 함께 간다
                assert req["model"] == "muse-spark"
                body = json.dumps({"text": long_text,
                                   "usage": {"prompt_tokens": 30, "completion_tokens": 20, "total_tokens": 50}},
                                  ensure_ascii=False).encode("utf-8")
                blob = base64.urlsafe_b64encode(body).decode("ascii")
                chunks = [blob[i:i + 64] for i in range(0, len(blob), 64)]
                assert len(chunks) > 3                # 실제로 여러 청크로 나뉜다
                for seq, chunk in enumerate(chunks):
                    res = await c.get("/api/muse-bridge/result", params={
                        "token": TOKEN, "name": "mock-w1", "id": req["id"], "seq": seq,
                        "last": 1 if seq == len(chunks) - 1 else 0,
                        "status": 200, "ct": "application/json", "d": chunk})
                    assert res.status_code == 200 and res.json()["ok"] is True
                    assert res.json()["stored"] == len(chunk)

            worker_task = asyncio.create_task(worker())
            await asyncio.sleep(0.05)                 # 워커가 롱폴로 온라인 등록할 시간
            payload = await generation.call_model("안녕 muse", models=["muse-spark"], timeout=5)
            await worker_task
            assert payload["_model"] == "muse-spark"
            cleaned = generation.text_of(payload)
            # 가드레일: 앞의 잡담("완료된 코드입니다.")을 잘라내고 중복 파일 블록은 마지막 것만 남긴다
            assert "완료된 코드입니다" not in cleaned
            assert cleaned.startswith('<file path="src/App.tsx">') and cleaned.count("<file ") == 1
            assert "export default function App" in cleaned
            assert payload["_muse"]["chatter_removed"] is True
            assert payload["usage"]["total_tokens"] == 50
            assert payload["_muse"]["worker"] == "mock-w1"

            status = (await c.get("/api/muse-bridge/status", params={"token": TOKEN})).json()
            assert status["online"] == 1 and status["completed"] == 1 and status["failed"] == 0
            w = status["workers"][0]
            assert w["name"] == "mock-w1" and w["online"] is True and w["calls"] == 1
            assert w["info"]["host"] == "sandbox-1"
    asyncio.run(scenario())


def test_http_post_json_result_and_openai_shape(monkeypatch):
    monkeypatch.setattr(settings, "muse_bridge_token", TOKEN)
    monkeypatch.setattr(settings, "upstreams", lambda: [_muse_upstream()])

    async def scenario():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=10) as c:
            async def worker():
                poll = await c.get("/api/muse-bridge/poll",
                                   params={"token": TOKEN, "name": "post-w", "wait": 5})
                req = poll.json()["requests"][0]
                # OpenAI chat.completions 모양 그대로 돌려준다
                res = await c.post("/api/muse-bridge/result", params={"token": TOKEN}, json={
                    "name": "post-w", "id": req["id"],
                    "choices": [{"message": {"role": "assistant", "content": "포스트 응답"}}],
                    "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}})
                assert res.status_code == 200 and res.json()["ok"] is True

            worker_task = asyncio.create_task(worker())
            await asyncio.sleep(0.05)
            payload = await generation.call_model("질문", models=["muse-spark"], timeout=5)
            await worker_task
            assert generation.text_of(payload) == "포스트 응답"
            assert payload["usage"]["total_tokens"] == 10
    asyncio.run(scenario())


def test_public_config_and_pipeline_expose_muse_spark(monkeypatch):
    monkeypatch.setattr(settings, "provider", "gateway")
    monkeypatch.setattr(settings, "muse_bridge_token", TOKEN)

    async def scenario():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            res = await c.get("/api/public/config")
            assert res.status_code == 200
            models = {m["id"]: m for m in res.json()["models"]}
            assert "muse-spark" in models
            assert models["muse-spark"]["api"] == "muse"
            assert models["muse-spark"]["credits"] == 1
    asyncio.run(scenario())
    assert pipeline.ARCHITECT_MODELS[-1] == "muse-spark"
    assert pipeline.BACKEND_MODELS[-1] == "muse-spark"
    assert pipeline.FRONTEND_MODELS[-1] == "muse-spark"
    assert generation.model_allowed("muse-spark") is True


def test_muse_spark_not_in_partial_edit_agent(monkeypatch):
    from server.app import agent_edit

    monkeypatch.setattr(settings, "muse_bridge_token", TOKEN)
    monkeypatch.setattr(settings, "agent_last_resort_models", ("muse-spark",))
    monkeypatch.setattr(settings, "upstreams", lambda: [_muse_upstream()])
    modes = {id(up) for up, _m in agent_edit.agent_attempts()}
    assert all(up.mode != "muse" for up, _m in agent_edit.agent_attempts())
    assert all(m != "muse-spark" for _up, m in agent_edit.agent_attempts())
