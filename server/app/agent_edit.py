"""Moon Builder Cloud — 부분수정 코딩 에이전트(성치 → jarvisai).

기존 파일이 있는 프로젝트의 **후속 수정(부분수정)** 은 3단 협업 대신, 모델이 실제 도구로
프로젝트 파일을 읽고 고치고 검증하는 멀티턴 Responses 루프로 처리한다.

    list_files · read_file · write_file · edit_file · delete_file · check_files · check_build

- 업스트림은 성치(`https://api.xingchiapi.com/v1/responses`, Codex 클라이언트 헤더) 우선,
  성치가 503·타임아웃 등으로 실패할 때만 jarvisai(`gpt-6.1-sol`)로 넘어간다.
- 키는 환경변수(XINGCHI_API_KEY / JARVIS_API_KEY)로만 들어온다. 코드에 하드코딩하지 않는다.
- 도구 결과를 items 에 function_call/function_call_output 으로 쌓아 다음 턴에 되돌려 준다.
  (도구를 흉내 내는 우회가 아니라, 실제 파일을 읽고 고치는 호출이다.)
- muse-spark(웹 채팅 워커)는 도구 호출이 안 되므로 이 루프에 넣지 않고, 가드레일을 거치는
  별도 `muse_edit` 경로로 처리한다(produce() 가 연결: muse-spark 선택 시 muse_edit 우선→
  실패하면 이 에이전트로 폴백, 기본 에이전트 실패 시엔 온라인 muse 워커가 있을 때만 폴백).
"""
from __future__ import annotations

import inspect
import json
import shutil
import time
from typing import Any

from . import generation
from .config import CODEX_MODEL, Upstream, settings
from .generation import GenerationError, function_calls, text_of
from .prompt import REASONING_OVERRIDE

AGENT_INSTRUCTIONS = REASONING_OVERRIDE + """당신은 Moon Builder Cloud의 '부분수정 코딩 에이전트'입니다.
이미 동작 중인 React 프로젝트를 사용자의 요청대로 **정확히 그 부분만** 고칩니다.

## 방식
- 파일은 반드시 도구로 다룹니다: list_files, read_file, write_file, edit_file, delete_file, check_files, check_build.
- 파일 블록(`<file path=…>`)을 출력하지 마세요. 고친 내용은 도구 호출로만 반영됩니다.
- 순서: list_files → 고칠 파일만 read_file → edit_file(또는 새 파일은 write_file) → check_files → 필요하면 check_build.
- edit_file 의 old_string 은 read_file 로 확인한 **실제 문자열과 정확히** 같아야 합니다(공백·줄바꿈 포함).
  실패하면 그 파일을 다시 읽고 더 짧고 확실한 구간으로 다시 시도하세요.
- 마지막 답변은 무엇을 바꿨는지 3줄 이내의 한국어 요약입니다.

## 지켜야 하는 것
- React 18 + TypeScript(.tsx) + 일반 CSS(esbuild). 허용 import: react, react-dom/client, lucide-react, 같은 프로젝트 상대 경로.
- 금지: Next.js, react-router, axios, firebase, supabase, tailwind, styled-components, CSS 모듈, 외부 이미지·폰트 CDN,
  process.env / import.meta.env, 동적 import, enum·데코레이터.
- 데이터는 `src/lib/db.ts` 의 서버 DB(useCollection/db)를 그대로 씁니다. `src/lib/db.ts` 는 서버가 넣는 파일이므로
  **고치거나 새로 만들지 말고 읽기만** 하세요. localStorage·sessionStorage 로 되돌리지 마세요.
- 디자인: 오프화이트(#F7F6F2) 배경 + 흰 표면 + 잉크 텍스트 + 단일 포인트 컬러, 1px 보더·radius 10~12px,
  보라/인디고 그라데이션·네온·이모지 3열 피처카드 금지. 스타일은 `src/index.css` 의 변수·클래스를 씁니다.
- 요청에 없는 기능을 지우거나 화면을 통째로 갈아엎지 않습니다. 기존 구조·한국어 톤·collection/필드 이름을 유지합니다.
- 화면에 보이는 문구는 자연스러운 한국어, 자리표시(TODO, "여기에 내용") 금지.
"""

# 도구 이름 → 설명·스키마 (Responses API function 도구 형식)
TOOL_DEFS: list[dict] = [
    {"type": "function", "name": "list_files", "description": "프로젝트의 파일 경로와 크기 목록을 돌려준다.",
     "parameters": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"type": "function", "name": "read_file", "description": "파일 하나의 전체 내용을 줄 번호 없이 돌려준다.",
     "parameters": {"type": "object", "properties": {"path": {"type": "string", "description": "예: src/App.tsx"}},
                    "required": ["path"], "additionalProperties": False}},
    {"type": "function", "name": "write_file", "description": "파일을 새로 만들거나 전체 내용을 덮어쓴다(새 파일·전면 교체용).",
     "parameters": {"type": "object",
                    "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                    "required": ["path", "content"], "additionalProperties": False}},
    {"type": "function", "name": "edit_file",
     "description": "한 파일 안에서 old_string 과 정확히 같은 부분을 new_string 으로 바꾼다(부분 수정).",
     "parameters": {"type": "object",
                    "properties": {"path": {"type": "string"}, "old_string": {"type": "string"},
                                   "new_string": {"type": "string"},
                                   "replace_all": {"type": "boolean", "description": "모든 일치를 바꿀지(기본 false)"}},
                    "required": ["path", "old_string", "new_string"], "additionalProperties": False}},
    {"type": "function", "name": "delete_file", "description": "파일을 목록에서 지운다.",
     "parameters": {"type": "object", "properties": {"path": {"type": "string"}},
                    "required": ["path"], "additionalProperties": False}},
    {"type": "function", "name": "check_files", "description": "지금까지 고친 파일들로 정적 검사(구조·금지 패턴)를 돌린다.",
     "parameters": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"type": "function", "name": "check_build", "description": "지금까지 고친 파일들로 esbuild 빌드를 실제로 돌려 본다(수정 뒤 1회 권장).",
     "parameters": {"type": "object", "properties": {}, "additionalProperties": False}},
]

TOOL_NAMES = tuple(tool["name"] for tool in TOOL_DEFS)
PROTECTED = "src/lib/db.ts"
MAX_READ_CHARS = 30_000
MAX_CALLS_PER_TURN = 4
MAX_CHECK_BUILDS = 2


def agent_upstreams() -> list[Upstream]:
    """부분수정 에이전트가 쓸 업스트림 — 성치(Codex 헤더) 먼저, jarvisai 폴백."""
    out: list[Upstream] = []
    if settings.agent_url and settings.agent_key:
        out.append(Upstream(url=settings.agent_url, key=settings.agent_key, mode="responses",
                            models=tuple(settings.agent_models or ("gpt-6.1-sol",)),
                            reasoning=settings.agent_reasoning or "low",
                            headers=(("User-Agent", settings.agent_user_agent),
                                     ("originator", "codex_cli_rs"))))
    if settings.upstream2_url and settings.upstream2_key:
        models = tuple(settings.agent_fallback_models or ()) or tuple(
            name for name in settings.upstream2_models if "sol" in name) or settings.upstream2_models[:1]
        if models:
            out.append(Upstream(url=settings.upstream2_url, key=settings.upstream2_key,
                                mode=settings.upstream2_mode or "responses", models=models,
                                reasoning=settings.upstream2_reasoning or "low"))
    return out


def agent_attempts(public_only: bool = False) -> list[tuple[Upstream, str]]:
    """(업스트림, 모델) 시도 순서 — 성치의 모델들을 먼저, 그다음 jarvisai.

    `MB_AGENT_LAST_RESORT_MODELS` 를 지정하면 그 모델들을 맨 뒤에 붙인다(기본은 비어 있음 =
    명세대로 성치→jarvisai 만). 같은 모델 이름을 여러 업스트림이 서빙하면(예: gpt-6.1-sol →
    jarvisai·openminds·kakou) 업스트림 순서대로 모두 이어서 시도한다 — 한 곳이 403/429/503/
    타임아웃으로 죽어도 살아 있는 다른 제공자로 자동 폴백된다.

    `public_only=True` 면 공익 API 엔진: 성치(agent_url)를 건너뛰고 `MB_AGENT_LAST_RESORT_MODELS`
    순서대로 공익 업스트림(jarvis·openminds·kakou·NVIDIA 등)만 쓰고, 남은 공익 모델을 뒤에 붙인다.
    """
    attempts: list[tuple[Upstream, str]] = []
    if not public_only:
        for upstream in agent_upstreams():
            for model in upstream.models:
                attempts.append((upstream, model))
    seen = {(up.url, model) for up, model in attempts}
    for name in tuple(settings.agent_last_resort_models or ()):
        for upstream in settings.upstreams():
            if getattr(upstream, "mode", "") == "muse":
                continue  # 부분수정 도구 루프에는 muse-spark 워커 브리지를 쓰지 않는다
            if name in upstream.models and (upstream.url, name) not in seen:
                attempts.append((upstream, name))
                seen.add((upstream.url, name))
    if public_only:
        # 마지막 폴백 목록에 없는 공익 모델도 뒤에 이어서 시도한다(개인 전용 모델은 제외).
        for upstream in settings.upstreams():
            if getattr(upstream, "mode", "") == "muse":
                continue
            for name in upstream.models:
                if name == CODEX_MODEL or (upstream.url, name) in seen:
                    continue
                attempts.append((upstream, name))
                seen.add((upstream.url, name))
    return attempts


def _sum_usage(total: dict, usage: Any) -> dict:
    if not isinstance(usage, dict):
        return total
    for key in ("input_tokens", "output_tokens", "total_tokens", "prompt_tokens", "completion_tokens"):
        value = usage.get(key)
        if isinstance(value, (int, float)):
            total[key] = int(total.get(key, 0)) + int(value)
    if "total_tokens" not in total:
        total["total_tokens"] = int(total.get("input_tokens", 0)) + int(total.get("output_tokens", 0))
    return total


def _agent_prompt(user_prompt: str, paths: list[str], project_name: str) -> str:
    listing = "\n".join(f"- {path}" for path in paths[:80]) or "- (없음)"
    return (
        "[이번 요청]\n" + (user_prompt or "").strip() +
        f"\n\n[앱 이름] {project_name}\n"
        "[현재 파일 목록]\n" + listing +
        "\n\n위 프로젝트를 부분수정하세요. 고칠 파일만 read_file 로 읽고, edit_file(정확한 old_string → new_string)로 "
        "필요한 부분만 바꾸세요. 새 파일은 write_file 로 만듭니다. 마친 뒤 check_files 로 확인하고, "
        "고칠 파일이 여러 개면 check_build 까지 한 번 돌려 빌드가 되는지 보세요. 설명은 3줄 이내."
    )


class _Files:
    """도구가 실제로 읽고 고치는 작업 공간 — 프로젝트 파일 dict 위에서 동작한다."""

    def __init__(self, base: list[dict], project: dict, job_id: str):
        self.files: dict[str, str] = {}
        for item in base or []:
            path = generation.clean_path(str(item.get("path") or ""))
            content = item.get("content")
            if path and isinstance(content, str):
                self.files[path] = content
        self.original = dict(self.files)
        self.project = project
        self.job_id = job_id
        self.builds = 0
        self.used: list[dict] = []
        self.changed: set[str] = set()

    # ── 도구 구현 ─────────────────────────────────────────────────────────
    def list_files(self, _args: dict) -> dict:
        return {"ok": True,
                "files": [{"path": path, "chars": len(text)} for path, text in sorted(self.files.items())],
                "count": len(self.files)}

    def read_file(self, args: dict) -> dict:
        path = generation.clean_path(str(args.get("path") or ""))
        if not path or path not in self.files:
            return {"ok": False, "error": f"파일이 없습니다: {args.get('path')}. list_files 로 확인하세요."}
        text = self.files[path]
        if len(text) > MAX_READ_CHARS:
            return {"ok": True, "path": path, "content": text[:MAX_READ_CHARS],
                    "truncated": True, "chars": len(text)}
        return {"ok": True, "path": path, "content": text, "chars": len(text)}

    def write_file(self, args: dict) -> dict:
        path = generation.clean_path(str(args.get("path") or ""))
        content = args.get("content")
        if not path:
            return {"ok": False, "error": "경로는 src/ 아래 상대 경로만 됩니다."}
        if path == PROTECTED:
            return {"ok": False, "error": "src/lib/db.ts 는 서버가 관리합니다. 고치지 마세요."}
        if not isinstance(content, str) or len(content.strip()) < 20:
            return {"ok": False, "error": "content 가 비었거나 너무 짧습니다."}
        if len(content.encode("utf-8")) > 400_000:
            return {"ok": False, "error": "파일이 400KB를 넘습니다."}
        self.files[path] = content
        self.changed.add(path)
        return {"ok": True, "path": path, "chars": len(content), "created": path not in self.original}

    def edit_file(self, args: dict) -> dict:
        path = generation.clean_path(str(args.get("path") or ""))
        old = args.get("old_string")
        new = args.get("new_string")
        if not path or path not in self.files:
            return {"ok": False, "error": f"파일이 없습니다: {args.get('path')}"}
        if path == PROTECTED:
            return {"ok": False, "error": "src/lib/db.ts 는 서버가 관리합니다. 고치지 마세요."}
        if not isinstance(old, str) or not old:
            return {"ok": False, "error": "old_string 이 비었습니다."}
        if not isinstance(new, str):
            return {"ok": False, "error": "new_string 은 문자열이어야 합니다."}
        text = self.files[path]
        count = text.count(old)
        if count == 0:
            return {"ok": False,
                    "error": "old_string 을 찾지 못했습니다. read_file 로 실제 내용(공백·줄바꿈)을 확인하고 "
                             "더 짧고 확실한 구간으로 다시 시도하세요."}
        if count > 1 and not args.get("replace_all"):
            return {"ok": False, "error": f"old_string 이 {count}곳에서 일치합니다. 더 넓은 구간으로 지정하거나 "
                                          "replace_all: true 를 쓰세요."}
        updated = text.replace(old, new, -1 if args.get("replace_all") else 1)
        self.files[path] = updated
        self.changed.add(path)
        return {"ok": True, "path": path, "replaced": count if args.get("replace_all") else 1,
                "chars": len(updated)}

    def delete_file(self, args: dict) -> dict:
        path = generation.clean_path(str(args.get("path") or ""))
        if not path or path not in self.files:
            return {"ok": False, "error": f"파일이 없습니다: {args.get('path')}"}
        if path == PROTECTED:
            return {"ok": False, "error": "src/lib/db.ts 는 지울 수 없습니다."}
        self.files.pop(path, None)
        self.changed.add(path)
        return {"ok": True, "path": path, "deleted": True}

    def check_files(self, _args: dict) -> dict:
        from . import tools

        report = tools.validate_files(self.pairs())
        errors = [d for d in (report.get("diagnostics") or []) if d.get("severity") == "error"]
        return {"ok": not errors, "errors": errors[:8], "count": len(errors)}

    async def check_build(self, _args: dict) -> dict:
        if self.builds >= MAX_CHECK_BUILDS:
            return {"ok": False, "error": "check_build 는 한 세션에서 2번까지만 됩니다. 이제 마무리하세요."}
        self.builds += 1
        scratch = f"agent-{self.job_id}"
        try:
            ok, info = await generation.compile_files(scratch, self.pairs(with_db=True), "부분수정 검사", "0" * 32)
        finally:
            shutil.rmtree(generation.work_dir(scratch), ignore_errors=True)
            shutil.rmtree(generation.build_path(scratch), ignore_errors=True)
        return {"ok": bool(ok), "errors": [generation._error_line(e) for e in (info.get("errors") or [])[:8]],
                "ms": info.get("ms")}

    def pairs(self, with_db: bool = False) -> list[dict]:
        files = [{"path": path, "content": text} for path, text in self.files.items()]
        if with_db:
            files = generation.ensure_required_files(files)
        return files

    async def call(self, name: str, args: dict) -> dict:
        started = time.time()
        handler = getattr(self, name, None)
        if handler is None:
            result = {"ok": False, "error": f"알 수 없는 도구: {name}"}
        else:
            try:
                value = handler(args)
                result = await value if inspect.isawaitable(value) else value
            except Exception as exc:  # noqa: BLE001 - 도구 하나가 실패해도 루프는 계속된다
                result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}
        self.used.append({"name": name, "ok": bool(result.get("ok")), "ms": int((time.time() - started) * 1000)})
        return result


def _strike_key(upstream: Upstream) -> str:
    """연속 실패 집계 키 — 같은 호스트라도 키가 다르면 다른 제공자로 본다(kakou 키 3개 등)."""
    return f"{upstream.url}#{(upstream.key or '')[-8:]}"


def _alive(attempts: list[tuple[Upstream, str]], strikes: dict[str, int]) -> list[tuple[Upstream, str]]:
    """연속 2회 실패한 업스트림은 이번 작업에서 건넌다(장애 중 턴마다 재시도하지 않게)."""
    live = [(up, model) for up, model in attempts if strikes.get(_strike_key(up), 0) < 2]
    return live or attempts


async def _call_once(attempts: list[tuple[Upstream, str]], prompt_text: str, items: list[dict],
                     timeout: float, strikes: dict[str, int] | None = None) -> dict:
    """성치 → jarvisai → 마지막 폴백(설정된 모든 제공자·모델) 순서로 한 턴을 호출한다."""
    strikes = strikes if strikes is not None else {}
    last: GenerationError | None = None
    for upstream, model in _alive(attempts, strikes):
        key = _strike_key(upstream)
        try:
            if upstream.mode == "chat":
                out = await generation._post_chat(upstream, model, prompt_text, TOOL_DEFS, items, timeout,
                                                  instructions=AGENT_INSTRUCTIONS)
            else:
                out = await generation._post_responses(upstream, model, prompt_text, TOOL_DEFS, items, timeout,
                                                       instructions=AGENT_INSTRUCTIONS)
        except GenerationError as exc:
            last = exc
            strikes[key] = strikes.get(key, 0) + 1
            print(f"[agent] {upstream.url} {model} 실패({exc.code}): {exc.message[:140]}", flush=True)
            continue
        if text_of(out).strip() or function_calls(out):
            strikes[key] = 0
            out["_model"], out["_upstream"] = model, upstream.url
            return out
        strikes[key] = strikes.get(key, 0) + 1
        last = GenerationError("upstream", "모델이 빈 응답을 보냈습니다.")
    raise last or GenerationError("upstream", "부분수정 에이전트가 응답하지 않았습니다.")


async def run_edit_agent(job: dict, project: dict, prompt_text: str, base_files: list[dict],
                         set_stage, public_only: bool = False) -> tuple[list[dict], dict, list[dict], list[str]]:
    """부분수정 실행 — (files, meta, used_tools, warnings)."""
    attempts = agent_attempts(public_only=public_only)
    if not attempts:
        raise GenerationError("config", "부분수정 에이전트 업스트림 키가 서버에 설정되지 않았습니다.", 500)
    workspace = _Files(base_files, project, str(job.get("id") or "job"))
    if not workspace.files:
        raise GenerationError("invalid_output", "수정할 기존 파일이 없습니다.")
    user_prompt = generation.job_prompt(job.get("id") or "")
    prompt = _agent_prompt(user_prompt, sorted(workspace.files), str(project.get("name") or ""))
    items: list[dict] = [{"type": "message", "role": "user",
                          "content": [{"type": "input_text", "text": prompt}]}]
    usage: dict[str, int] = {}
    turns = 0
    model_used, upstream_used = "", ""
    summary = ""
    deadline = time.time() + float(settings.agent_budget or 900)
    timed_out = False
    strikes: dict[str, int] = {}
    max_turns = max(1, int(settings.agent_max_turns or 10))
    set_stage("tools", "파일을 읽고 고치는 중")
    for turn in range(1, max_turns + 1):
        remaining = deadline - time.time()
        if remaining <= 5:
            timed_out = True
            break
        payload = await _call_once(attempts, prompt, items,
                                   min(float(settings.agent_timeout or 240), remaining), strikes)
        turns = turn
        _sum_usage(usage, payload.get("usage"))
        model_used = str(payload.get("_model") or model_used)
        upstream_used = str(payload.get("_upstream") or upstream_used)
        calls = function_calls(payload)
        summary = text_of(payload).strip() or summary
        if not calls:
            break
        for call in calls[:MAX_CALLS_PER_TURN]:
            name = str(call.get("name") or "")
            try:
                args = json.loads(call.get("arguments") or "{}")
            except (ValueError, TypeError):
                args = {}
            if not isinstance(args, dict):
                args = {}
            result = await workspace.call(name, args)
            print(f"[agent] turn={turn} {name} ok={result.get('ok')}", flush=True)
            items.append({"type": "function_call", "call_id": str(call.get("call_id") or ""),
                          "name": name, "arguments": str(call.get("arguments") or "{}")})
            items.append({"type": "function_call_output", "call_id": str(call.get("call_id") or ""),
                          "output": json.dumps(result, ensure_ascii=False)[:8000]})
        set_stage("tools", f"파일을 고치는 중 (턴 {turn} · 변경 {len(workspace.changed)}개)")

    if not workspace.changed:
        raise GenerationError("invalid_output",
                              "부분수정 결과로 바뀐 파일이 없습니다. 요청을 조금 더 구체적으로 적어 다시 시도해 주세요.")
    files = workspace.pairs()
    warnings: list[str] = []
    if timed_out:
        warnings.append("시간 예산을 넘겨 도구 루프를 마감했습니다(그때까지 고친 파일로 빌드).")
    elif turns >= max_turns and turns:
        warnings.append(f"도구 루프가 턴 상한({max_turns})에 닿았습니다 — 마지막 확인이 끝나지 않았을 수 있습니다.")
    skipped = sorted({up.url for up, _model in attempts if strikes.get(_strike_key(up), 0) >= 2})
    if skipped:
        warnings.append("일부 업스트림이 연속 실패해 폴백으로만 진행했습니다.")
    if workspace.builds == 0:
        warnings.append("에이전트가 check_build 를 돌리지 않아 서버 빌드 검수만 수행했습니다.")
    meta = {"title": "", "usage": usage,
            "agent": {"model": model_used, "upstream": upstream_used, "turns": turns,
                      "changed": sorted(workspace.changed), "tools": workspace.used[-40:],
                      "summary": summary[:400]}}
    return files, meta, workspace.used, warnings
