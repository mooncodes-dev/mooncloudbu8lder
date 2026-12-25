"""OpenAI Chat Completions 어댑터 — Responses API 모양의 요청/응답을 chat/completions로 옮긴다.

`new.xinjianya.top` 처럼 Cloudflare 뒤에 있는 업스트림은 일반 `httpx`/`requests` 로
호출하면 403(`Just a moment...`)이 난다. 이 모듈은

1. 생성 파이프라인이 만드는 Responses API 모양(`instructions`, `input`, `tools`,
   `function_call`/`function_call_output` 아이템)을 `messages`/`tools` 로 변환하고,
2. `curl_cffi` 의 Chrome impersonation(`chrome131`)으로 `/v1/chat/completions` 를 호출한 뒤,
3. 응답(`choices[0].message`)을 다시 Responses API 모양(`output_text`, `output[]`,
   `usage`)으로 되돌린다.

이렇게 하면 `generation.text_of()` / `generation.function_calls()` 같은 기존 코드는
업스트림이 Responses API든 Chat Completions든 그대로 동작한다.

업스트림 규칙: 경로는 **항상 `/v1/chat/completions` 하나만** 쓴다(운영자 공지 — 잘못된
경로 호출은 IP 차단으로 이어진다). 그래서 이 모듈은 경로를 새로 만들지 않고
`settings.gateway_url` 을 그대로 쓴다.
"""
from __future__ import annotations

import json
from typing import Any

# curl_cffi 는 선택 의존성처럼 다룬다(없으면 httpx 로 시도하고, 403 이면 원인이 로그에 남는다).
try:  # pragma: no cover - 설치 여부에 따라 갈린다
    from curl_cffi.requests import AsyncSession as CurlAsyncSession
except Exception:  # noqa: BLE001
    CurlAsyncSession = None  # type: ignore[assignment]

IMPERSONATE = "chrome131"
CHAT_PATH_HINT = "/chat/completions"


def is_chat_url(url: str) -> bool:
    """URL 이 Chat Completions 모양인지 판별한다(부분 문자열이 아니라 경로로 본다)."""
    path = (url or "").split("?", 1)[0].split("#", 1)[0].rstrip("/").lower()
    if path.endswith(CHAT_PATH_HINT):
        return True
    # `https://host/v1` 처럼 베이스만 준 경우 — chat 모드로 보고 경로를 덧붙인다.
    return path.endswith("/v1") or path.endswith("/v1/chat")


def chat_endpoint(url: str) -> str:
    """베이스 URL 이면 `/chat/completions` 를 붙여 정확한 엔드포인트로 만든다."""
    base = (url or "").strip().rstrip("/")
    if not base:
        return base
    low = base.split("?", 1)[0].lower()
    if low.endswith(CHAT_PATH_HINT):
        return base
    if low.endswith("/v1"):
        return base + "/chat/completions"
    return base


def mode_for(url: str, default: str = "responses") -> str:
    """/chat/completions 로 끝나면 chat, 그 밖(베이스 URL 포함)은 default 를 따른다."""
    path = (url or "").split("?", 1)[0].rstrip("/").lower()
    if path.endswith(CHAT_PATH_HINT):
        return "chat"
    if path.endswith("/responses"):
        return "responses"
    return default if default in ("chat", "responses") else "responses"


def responses_endpoint(url: str) -> str:
    """Responses API 주소로 맞춘다 — `.../v1` 이면 `/responses` 를 붙인다."""
    base = (url or "").strip().rstrip("/")
    if not base:
        return base
    low = base.split("?", 1)[0].lower()
    if low.endswith("/responses"):
        return base
    if low.endswith("/v1"):
        return base + "/responses"
    return base


# ── 요청 변환 ────────────────────────────────────────────────────────────

def _text_of_parts(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        chunks: list[str] = []
        for part in content:
            if isinstance(part, str):
                chunks.append(part)
            elif isinstance(part, dict):
                for key in ("text", "input_text", "output_text", "content"):
                    value = part.get(key)
                    if isinstance(value, str):
                        chunks.append(value)
                        break
        return "\n".join(chunks)
    return ""


def _chat_tools(tool_defs: list[dict] | None) -> list[dict]:
    out: list[dict] = []
    for tool in tool_defs or []:
        if not isinstance(tool, dict):
            continue
        if tool.get("type") == "function" and isinstance(tool.get("function"), dict):
            out.append(tool)  # 이미 chat 모양
            continue
        name = tool.get("name")
        if not name:
            continue
        function: dict[str, Any] = {"name": name}
        if tool.get("description"):
            function["description"] = tool["description"]
        params = tool.get("parameters")
        if isinstance(params, dict) and params:
            function["parameters"] = params
        out.append({"type": "function", "function": function})
    return out


def build_chat_body(*, model: str, instructions: str, input_value: Any,
                    tool_defs: list[dict] | None = None,
                    max_tokens: int = 0, reasoning_effort: str = "") -> dict:
    """Responses 모양 입력을 chat/completions 요청 본문으로 바꾼다.

    `input_value` 는 문자열(첫 호출) 또는 Responses 아이템 목록(도구 결과 반영 재호출)이다.
    """
    messages: list[dict] = []
    if instructions:
        messages.append({"role": "system", "content": instructions})

    if isinstance(input_value, str):
        messages.append({"role": "user", "content": input_value})
    elif isinstance(input_value, list):
        # 연속 function_call 은 하나의 assistant 메시지 tool_calls 로 묶는다.
        pending_calls: list[dict] = []

        def flush_calls() -> None:
            if pending_calls:
                messages.append({"role": "assistant", "content": None,
                                 "tool_calls": list(pending_calls)})
                pending_calls.clear()

        for item in input_value:
            if not isinstance(item, dict):
                continue
            kind = item.get("type")
            if kind == "function_call":
                call_id = str(item.get("call_id") or item.get("id") or "")
                args = item.get("arguments")
                if not isinstance(args, str):
                    args = json.dumps(args or {}, ensure_ascii=False)
                pending_calls.append({"id": call_id, "type": "function",
                                      "function": {"name": str(item.get("name") or ""),
                                                   "arguments": args}})
                continue
            if kind == "function_call_output":
                flush_calls()
                output = item.get("output")
                if not isinstance(output, str):
                    output = json.dumps(output if output is not None else {}, ensure_ascii=False)
                messages.append({"role": "tool", "tool_call_id": str(item.get("call_id") or ""),
                                 "content": output})
                continue
            flush_calls()
            role = str(item.get("role") or "user")
            if role not in ("user", "assistant", "system"):
                role = "user"
            messages.append({"role": role, "content": _text_of_parts(item.get("content"))})
        flush_calls()

    body: dict[str, Any] = {"model": model, "messages": messages}
    tools = _chat_tools(tool_defs)
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    if max_tokens and max_tokens > 0:
        body["max_tokens"] = int(max_tokens)
    if reasoning_effort:
        body["reasoning_effort"] = reasoning_effort
    return body


def strip_tools(body: dict) -> dict:
    """도구를 지원하지 않는 모델에게 400 이 났을 때 한 번만 재시도할 본문."""
    slim = dict(body)
    slim.pop("tools", None)
    slim.pop("tool_choice", None)
    return slim


# ── 응답 변환 ────────────────────────────────────────────────────────────

def chat_to_responses(payload: dict) -> dict:
    """chat.completion 응답을 Responses API 모양으로 되돌린다."""
    if not isinstance(payload, dict):
        return {}
    choices = payload.get("choices")
    message: dict = {}
    if isinstance(choices, list) and choices:
        first = choices[0] if isinstance(choices[0], dict) else {}
        if isinstance(first.get("message"), dict):
            message = first["message"]

    text = message.get("content")
    if isinstance(text, list):
        text = _text_of_parts(text)
    text = text if isinstance(text, str) else ""

    output: list[dict] = []
    for call in message.get("tool_calls") or []:
        if not isinstance(call, dict):
            continue
        function = call.get("function") if isinstance(call.get("function"), dict) else {}
        name = function.get("name") or call.get("name")
        if not name:
            continue
        args = function.get("arguments", call.get("arguments", "{}"))
        output.append({"type": "function_call", "call_id": str(call.get("id") or ""),
                       "name": str(name),
                       "arguments": args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)})

    result: dict[str, Any] = {"output_text": text}
    if output:
        result["output"] = output
        if not text.strip():
            result["output"].append({"type": "message", "role": "assistant",
                                     "content": [{"type": "output_text", "text": ""}]})
    if payload.get("usage"):
        result["usage"] = payload["usage"]
    if payload.get("model"):
        result["model"] = payload["model"]
    return result


# ── 호출 ────────────────────────────────────────────────────────────────

async def post_chat(url: str, body: dict, *, api_key: str, timeout: float) -> tuple[int, str]:
    """`curl_cffi`(Chrome impersonation)로 POST 한다. 실패하면 예외를 그대로 올린다.

    api_key 가 비면 Authorization 헤더를 아예 보내지 않는다(ow.moonnote.top 같은 키리스 게이트웨이).
    """
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if CurlAsyncSession is None:
        import httpx

        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=15)) as client:
            response = await client.post(url, json=body, headers=headers)
            return response.status_code, response.text
    session = CurlAsyncSession(impersonate=IMPERSONATE, timeout=timeout)
    try:
        response = await session.post(url, json=body, headers=headers)
        return int(response.status_code), response.text
    finally:
        try:
            await session.close()
        except Exception:  # noqa: BLE001
            pass
