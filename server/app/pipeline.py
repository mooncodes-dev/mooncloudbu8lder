"""Moon Builder Cloud — 3단 협업 파이프라인(총괄 · 백엔드 · 프런트).

한 모델이 처음부터 끝까지 쓰던 방식을, 역할을 나눈 3단계로 바꾼다.

  1) 총괄 아키텍트(`ARCHITECT_MODELS`: gpt-6-astra → gpt-6.1-sol → gpt-6.3-astra →
     nemotron-3-ultra → glm-5.4 → deepseek-v4.1-flash → gemini-3.1-pro)
     — 파일 목록·app_db 컬렉션·팔레트·인터페이스 계약을 JSON 으로 설계
  2) 백엔드/데이터(`BACKEND_MODELS`: gpt-6.1-sol → gpt-6.3-astra → gpt-6-astra → minimax-m3.1-flash →
     gemini-3.1-pro → nemotron-3-ultra → glm-5.4 → deepseek-v4.1-flash → qwen4-35b-a3b → …)
     — 타입, useCollection 훅/상태, CRUD·비즈니스 로직 파일
  3) 프런트엔드 UI(`FRONTEND_MODELS`: 같은 계열 체인 + claude-fable-5-2·claude-sonnet-5·agnes-3.0-flash 등)
     — 화면·컴포넌트·스타일 파일

각 단계 모델은 `MIN_AVAILABLE` 목록 중 설정에 실제로 올라온 것만 쓴다(없으면 다음 후보).
같은 모델 이름이 여러 업스트림(jarvisai → openminds → kakou → …)에 있으면 call_model 이
업스트림 순서대로 이어서 시도하므로 한 제공자가 403/429/503/타임아웃으로 죽어도 넘어간다.
백엔드 순서는 `MB_PIPELINE_BACKEND_MODELS`, 프런트 순서는 `MB_PIPELINE_FRONTEND_MODELS`(쉼표 구분)로 덮어쓸 수 있다.
빌드·수리는 기존 self-heal 이 하고, 수리 모델은 총괄 모델을 쓴다.
"""
from __future__ import annotations

import json
import re
from typing import Any

from . import muse_guard, tools
from .config import CODEX_MODEL, MUSE_MODEL, settings
from .generation import (
    GenerationError,
    call_model,
    ensure_required_files,
    merge_files,
    parse_output,
    text_of,
)

MULTI = "multi-agent-team"
# 3단 협업 체인 — 단일 제공자가 403/429/503/타임아웃으로 죽어도 살아 있는 다른 제공자·모델로
# 넘어가도록 후보를 넉넉히 둔다. 같은 모델 이름(gpt-6.1-sol·gpt-6-astra 등)이 여러 업스트림에 있으면
# call_model 이 업스트림 순서(jarvisai → openminds → kakou → …)대로 이어서 시도한다.
ARCHITECT_MODELS = ("gpt-6-astra", "gpt-6.1-sol", "gpt-6.3-astra", "nvidia/nemotron-3-ultra-550b-a55b",
                    "glm-5.4", "deepseek-v4.1-flash", "gemini-3.1-pro", MUSE_MODEL)
BACKEND_MODELS = ("gpt-6.1-sol", "gpt-6.3-astra", "gpt-6-astra",
                  "minimaxai/minimax-m3.1-flash", "gemini-3.1-pro", "nvidia/nemotron-3-ultra-550b-a55b",
                  "glm-5.4", "deepseek-v4.1-flash", "qwen/qwen4-35b-a3b", "z-ai/glm-5.3-flash",
                  "claude-fable-5-2", "claude-sonnet-5", "gpt-6.2-astra", "gpt-6.2-sol", "gpt-6-sol",
                  "agnes-3.0-flash", "thinkingmachines/inkling-2-mini", "stepfun-ai/step-5-preview",
                  "poolside/laguna-xs-2.1", MUSE_MODEL)
FRONTEND_MODELS = ("gpt-6.1-sol", "gpt-6.3-astra", "gpt-6-astra",
                   "minimaxai/minimax-m3.1-flash", "nvidia/nemotron-3-ultra-550b-a55b",
                   "glm-5.4", "gpt-6.2-astra", "gpt-6.2-sol", "gpt-6-sol",
                   "deepseek-v4.1-flash", "claude-fable-5-2", "claude-sonnet-5",
                   "gemini-3.1-pro", "qwen/qwen4-35b-a3b", "z-ai/glm-5.3-flash",
                   "agnes-3.0-flash", "stepfun-ai/step-5-preview",
                   "thinkingmachines/inkling-2-mini", "poolside/laguna-xs-2.1", MUSE_MODEL)
FAST_ARCHITECT_TIMEOUT = 180.0   # 총괄 1순위(jarvis)는 빨리 포기하고 nemotron 으로
# gpt-6.1-sol(추론 low)이 설계서·백엔드 인터페이스를 읽고 7~11개 UI 파일을 쓰는 데
# 실측 100~250초가 걸린다 — 200초에서 끊으면 좋은 결과를 버리므로 후보별 상한을 넉넉히 둔다.
FRONTEND_TIMEOUT = 300.0
# 백엔드 1순위도 같은 gpt-6.1-sol 이라 타입·훅 파일을 쓰는 데 같은 여유가 필요하다.
BACKEND_TIMEOUT = 300.0


def step_timeout() -> float:
    return float(getattr(settings, "pipeline_step_timeout", 240) or 240)


def frontend_timeout() -> float:
    """프런트 후보 한 곳당 상한 — 환경변수(MB_PIPELINE_FRONTEND_TIMEOUT)가 있으면 그 값을 쓴다."""
    return float(getattr(settings, "pipeline_frontend_timeout", 0) or FRONTEND_TIMEOUT)


def backend_timeout() -> float:
    """백엔드 후보 한 곳당 상한 — 환경변수(MB_PIPELINE_BACKEND_TIMEOUT)가 있으면 그 값을 쓴다."""
    return float(getattr(settings, "pipeline_backend_timeout", 0) or BACKEND_TIMEOUT)


def backend_models() -> tuple[str, ...]:
    """백엔드 모델 체인 — 환경변수 설정이 있으면 그 순서를 우선한다."""
    configured = tuple(getattr(settings, "pipeline_backend_models", ()) or ())
    return _with_gateway_extras(configured or BACKEND_MODELS)


def frontend_models() -> tuple[str, ...]:
    """프런트엔드 모델 체인 — 환경변수 설정이 있으면 그 순서를 우선한다."""
    configured = tuple(getattr(settings, "pipeline_frontend_models", ()) or ())
    return _with_gateway_extras(configured or FRONTEND_MODELS)


def architect_models() -> tuple[str, ...]:
    """총괄 모델 체인 — MB_PIPELINE_ARCHITECT_MODELS 로 덮어쓸 수 있다."""
    configured = tuple(getattr(settings, "pipeline_architect_models", ()) or ())
    return _with_gateway_extras(configured or ARCHITECT_MODELS)


def _gateway_extra_models() -> tuple[str, ...]:
    """게이트웨이 전용 모델(sub2api-lite → ow.moonnote.top) — 순서 유지·중복 제거."""
    out: list[str] = []
    ow_models = tuple(getattr(settings, "ow_models", ()) or ())
    if getattr(settings, "ow_url", "") and not ow_models:
        ow_models = ("gemini-auto",)
    for name in (*(getattr(settings, "sub2api_models", ()) or ()), *ow_models):
        if name and name not in out:
            out.append(name)
    return tuple(out)


def _with_gateway_extras(chain: tuple[str, ...]) -> tuple[str, ...]:
    """게이트웨이 전용 모델을 체인의 끝(MUSE_MODEL 바로 앞)에 후보로 덧붙인다.

    기존 공익 업스트림 키가 살아 있으면 체인 앞쪽 모델이 먼저 처리하고, sub2api-lite 의
    gemini-helium-auto·BlockRun 모델과 ow.moonnote.top 의 gemini-auto 는 앞 후보가 모두
    실패했을 때만 쓰인다(기존 순서 유지).
    """
    base = tuple(chain)
    extras = tuple(
        name for name in _gateway_extra_models()
        if name not in base and name not in (MUSE_MODEL, CODEX_MODEL)
    )
    if not extras:
        return base
    if base and base[-1] == MUSE_MODEL:
        return base[:-1] + extras + (MUSE_MODEL,)
    return base + extras


def _available() -> set[str]:
    return {name for upstream in settings.upstreams() for name in upstream.models}


def pick(candidates: tuple[str, ...]) -> str:
    """후보 중 실제 설정에 있는 첫 모델. 하나도 없으면 기본 모델."""
    have = _available()
    for name in candidates:
        if name in have:
            return name
    return settings.default()


def _sum_usage(total: dict, usage: dict) -> dict:
    for key in ("input_tokens", "output_tokens", "total_tokens", "prompt_tokens", "completion_tokens"):
        value = usage.get(key) if isinstance(usage, dict) else None
        if isinstance(value, (int, float)):
            total[key] = int(total.get(key, 0)) + int(value)
    if "total_tokens" not in total:
        total["total_tokens"] = int(total.get("prompt_tokens", 0)) + int(total.get("completion_tokens", 0))
    return total


def _json_block(text: str) -> dict:
    """모델 응답에서 첫 JSON 오브젝트를 꺼낸다(코드펜스·설명·잡담 섞여도).

    muse_guard.extract_json 이 문자열 안의 중괄호에 속지 않고 raw_decode 로 찾는다.
    """
    data = muse_guard.extract_json(text)
    if isinstance(data, dict):
        return data
    raw = (text or "").strip()
    raw = re.sub(r"^```[a-zA-Z]*\n?|```$", "", raw, flags=re.MULTILINE)
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        data = json.loads(raw[start:end + 1])
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def _spec_text(spec: dict) -> str:
    return json.dumps(spec, ensure_ascii=False)[:6000]


async def _architect(prompt_text: str, model: str, timeout: float | None = None) -> tuple[dict, str, dict]:
    ask = (
        prompt_text +
        "\n\n[총괄 아키텍트 역할]\n"
        "위 요청으로 만들 React 앱의 설계서를 **JSON 하나**로만 출력하세요. 파일 블록은 아직 쓰지 마세요.\n"
        "{\n"
        '  "appTitle": "앱 이름",\n'
        '  "oneLiner": "한 줄 소개",\n'
        '  "palette": {"bg": "#f7f6f2", "surface": "#ffffff", "ink": "#111110", "muted": "#6b6a64", "accent": "#1f5c48"},\n'
        '  "layout": "헤더+본문 구조 설명(2문장 이내)",\n'
        '  "collections": [{"name": "todos", "fields": ["title:string", "done:boolean"], "seed": 8}],\n'
        '  "files": [{"path": "src/types.ts", "role": "backend", "desc": "타입 정의", '
        '"exports": ["Todo"]}, {"path": "src/components/TodoList.tsx", "role": "frontend", '
        '"desc": "목록 UI", "imports": ["src/types.ts"]}],\n'
        '  "contracts": ["useTodos() 는 { rows, create, update, remove, loading } 를 돌려준다"]\n'
        "}\n"
        "backend 역할 파일은 타입·상태·데이터 로직, frontend 역할 파일은 화면·컴포넌트·스타일입니다. "
        "파일은 6~12개, 항상 src/App.tsx 와 src/main.tsx 를 포함하고, src/lib/db.ts 는 만들지 마세요(서버가 넣습니다)."
    )
    payload = await call_model(ask, models=[model], timeout=timeout or step_timeout(),
                               validate=lambda out: muse_guard.validate_spec(text_of(out)))
    text = text_of(payload)
    spec = _json_block(text)
    if not spec.get("files"):
        spec = {"appTitle": "", "layout": "", "files": [], "collections": [], "contracts": [],
                "raw": text[:4000]}
    return spec, text, payload.get("usage") or {}


def _model_used(payload: dict, default: str) -> str:
    name = payload.get("_model") if isinstance(payload, dict) else ""
    return str(name or default)


def _files_validator(out: dict) -> tuple[bool, str]:
    """단계 응답에서 파일 블록을 꺼낼 수 있는지 — 이상한 말·깨진 응답은 실패로 본다."""
    files, _deletes = parse_output(text_of(out))
    return muse_guard.validate_file_list(files)


async def _files_of_step(step_prompt: str, models: list[str], tool_defs: list[dict] | None,
                         project: dict, usage_total: dict, used: list[dict],
                         timeout: float | None = None) -> tuple[list[dict], str]:
    payload = await call_model(step_prompt, tool_defs=tool_defs, models=models,
                               timeout=timeout or step_timeout(), validate=_files_validator)
    _sum_usage(usage_total, payload.get("usage") or {})
    from .generation import function_calls

    calls = function_calls(payload)
    if calls and not text_of(payload).strip():
        items: list[dict] = [{"type": "message", "role": "user",
                             "content": [{"type": "input_text", "text": step_prompt}]}]
        for call in calls[:2]:
            name = str(call.get("name") or "")
            try:
                args = json.loads(call.get("arguments") or "{}")
            except (ValueError, TypeError):
                args = {}
            if name == "app_db_schema" and not args.get("app_id"):
                args["app_id"] = project["id"]
            result = await tools.call(name, args)
            used.append({"name": name, "ok": bool(result.get("ok")), "ms": result.get("ms"), "step": "pipeline"})
            call_id = str(call.get("call_id") or "")
            items += [{"type": "function_call", "call_id": call_id, "name": name,
                       "arguments": str(call.get("arguments") or "{}")},
                      {"type": "function_call_output", "call_id": call_id,
                       "output": json.dumps(result, ensure_ascii=False)[:6000]}]
        payload = await call_model(step_prompt, tool_defs=tool_defs, items=items, models=models,
                                   timeout=timeout or step_timeout(), validate=_files_validator)
        _sum_usage(usage_total, payload.get("usage") or {})
    files, _deletes = parse_output(text_of(payload))
    return files, _model_used(payload, models[0] if models else "")


async def run_pipeline(job: dict, project: dict, prompt_text: str, base_files: list[dict],
                       set_stage) -> tuple[list[dict], dict, list[dict], list[str]]:
    """3단 협업 실행 — (files, meta, used_tools, warnings)."""
    usage: dict[str, int] = {}
    used: list[dict] = []
    steps: list[dict] = []

    set_stage("thinking", "총괄 설계 중")
    arch_candidates = architect_models()
    arch_chain = [m for m in arch_candidates if m in _available()] or [pick(arch_candidates)]
    architect = arch_chain[0]
    spec: dict = {}
    arch_usage: dict = {}
    last_exc: GenerationError | None = None
    for index, candidate in enumerate(arch_chain):
        try:
            spec, _raw, arch_usage = await _architect(
                prompt_text, candidate, timeout=FAST_ARCHITECT_TIMEOUT if index == 0 else step_timeout())
            architect = candidate
            last_exc = None
            break
        except GenerationError as exc:
            last_exc = exc
            print(f"[pipeline] 총괄 {candidate} 실패({exc.code}) → 다음 후보", flush=True)
    if last_exc is not None:
        raise last_exc
    _sum_usage(usage, arch_usage)
    steps.append({"step": 1, "role": "architect", "model": architect,
                  "files": len(spec.get("files") or []), "tokens": int(arch_usage.get("total_tokens") or 0)})

    planned: list[dict] = [f for f in (spec.get("files") or []) if isinstance(f, dict)]
    backend_plan = [f for f in planned if str(f.get("role") or "").lower().startswith("back")]
    frontend_plan = [f for f in planned if str(f.get("role") or "").lower().startswith("front")]
    backend_paths = [str(f.get("path")) for f in backend_plan if f.get("path")]
    frontend_paths = [str(f.get("path")) for f in frontend_plan if f.get("path")]

    def plan_lines(items: list[dict]) -> str:
        return "\n".join(
            f"- {f.get('path')} — {f.get('desc') or ''}"
            + (f" (내보내기: {', '.join(map(str, f.get('exports') or []))})" if f.get("exports") else "")
            for f in items) or "- (설계서에 지정된 파일이 없으면 필요한 파일을 직접 정하세요)"

    set_stage("tools", "백엔드 로직 구현 중")
    backend_chain = backend_models()
    backend_model = pick(backend_chain)
    backend_prompt = (
        prompt_text +
        "\n\n[총괄 설계서]\n" + _spec_text(spec) +
        "\n\n[백엔드 엔지니어 역할]\n"
        "위 설계서대로 **타입·상태·데이터/비즈니스 로직 파일만** 만드세요. UI 화면은 다른 팀이 만듭니다.\n"
        "담당 파일:\n" + plan_lines(backend_plan) + "\n"
        "규칙: `src/lib/db.ts` 는 서버가 넣으므로 만들지 마세요. 데이터는 `import { useCollection, type Row } from './lib/db'` "
        "패턴으로 저장하고 localStorage 는 쓰지 마세요. 화면 컴포넌트는 만들지 말고, 훅·타입·유틸만 export 하세요. "
        "파일 블록만 출력합니다."
    )
    available_backend_chain = [m for m in backend_chain if m in _available()] or [backend_model]
    backend_files, backend_used = await _files_of_step(
        backend_prompt, available_backend_chain,
        tools.tool_defs(["lookup_docs", "app_db_schema"]) if job["kind"] != "create" else tools.tool_defs(["lookup_docs"]),
        project, usage, used, timeout=backend_timeout())
    backend_model = backend_used or backend_model
    steps.append({"step": 2, "role": "backend", "model": backend_model, "files": len(backend_files),
                  "tokens": usage.get("total_tokens", 0)})

    set_stage("parsing", "프런트엔드 UI 구현 중")
    frontend_chain = frontend_models()
    frontend_model = pick(frontend_chain)
    # 실제로 설정에 올라온 후보만 — 같은 이름(gpt-6.1-sol)은 jarvisai.to → openminds.one 순서로
    # call_model 이 알아서 이어서 시도한다.
    available_chain = [m for m in frontend_chain if m in _available()] or [frontend_model]
    interface_hint = "\n".join(
        f"- {f['path']}: " + ", ".join(sorted(set(re.findall(r"export\s+(?:default\s+)?(?:function|const|type|interface)\s+(\w+)",
                                                     f.get("content") or ""))))[:200]
        for f in backend_files if f.get("path") != "src/lib/db.ts") or "- (백엔드 파일이 없으면 타입을 직접 정의하세요)"
    frontend_prompt = (
        prompt_text +
        "\n\n[총괄 설계서]\n" + _spec_text(spec) +
        "\n\n[백엔드가 만든 파일]\n" + "\n".join(f"- {f['path']}" for f in backend_files) +
        "\n[백엔드 export]\n" + interface_hint +
        "\n\n[프런트엔드 엔지니어 역할]\n"
        "위 설계서와 백엔드 인터페이스에 맞춰 **화면·컴포넌트·스타일 파일만** 만드세요.\n"
        "담당 파일:\n" + plan_lines(frontend_plan) + "\n"
        "규칙: `src/App.tsx`(라우팅 없이 화면 전환)와 `src/main.tsx` 는 반드시 포함합니다. 백엔드 파일은 고치지 말고 import 해서 씁니다. "
        "`src/lib/db.ts` 도 만들지 마세요. 스타일은 `src/index.css` 의 CSS 변수·클래스를 쓰고 라이브러리 없이 인라인 SVG 로 그립니다. "
        "파일 블록만 출력합니다."
    )
    frontend_files, frontend_used = await _files_of_step(frontend_prompt, available_chain, None,
                                                         project, usage, used, timeout=frontend_timeout())
    frontend_model = frontend_used or frontend_model
    steps.append({"step": 3, "role": "frontend", "model": frontend_model, "files": len(frontend_files),
                  "tokens": usage.get("total_tokens", 0)})

    files = merge_files(base_files or [], backend_files + frontend_files, []) \
        if base_files else list(backend_files) + list(frontend_files)
    files = ensure_required_files(files)
    if not files:
        raise GenerationError("invalid_output", "3단 협업 결과로 파일을 만들지 못했습니다.")
    title = (spec.get("appTitle") or project.get("name") or "")[:60]
    warnings = []
    if backend_paths and not any(f["path"] in backend_paths for f in files):
        warnings.append("설계서의 백엔드 파일 일부가 만들어지지 않았습니다.")
    meta = {"title": title, "usage": usage, "pipeline": {"steps": steps, "spec": {
        "appTitle": spec.get("appTitle"), "collections": spec.get("collections"),
        "files": planned[:16]}}}
    return files, meta, used, warnings


def summary_note(meta: dict) -> str:
    """원장 note 용 — 단계별 모델과 토큰."""
    steps = ((meta or {}).get("pipeline") or {}).get("steps") or []
    if not steps:
        return ""
    parts = [f"1:{s['model']}" for s in steps if s.get("step") == 1] + \
            [f"2:{s['model']}" for s in steps if s.get("step") == 2] + \
            [f"3:{s['model']}" for s in steps if s.get("step") == 3]
    return "3단 협업(" + " / ".join(parts) + ")"
