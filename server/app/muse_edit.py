"""Moon Builder Cloud — muse-spark 부분수정(코드수정) 가드레일 경로.

기존 프로젝트의 **후속 수정(부분수정)** 을 Muse 샌드박스 워커(`muse-spark`)로 처리한다.
Muse 워커는 도구 호출(tool-calling)이 불가능한 웹 채팅 모델이라, 기존의 멀티턴 도구 루프
대신 **파일 블록 프로토콜** 한 번으로 주고받는다.

  1) 프로젝트 파일(요청과 관련된 것 우선)을 prompt 에 넣고, 고친 파일만
     `<file path="src/...">전체 내용</file>` 블록으로 내놓으라고 요구한다.
  2) 응답은 muse_guard 로 정규화(잡담 제거·코드펜스→<file> 블록 추출)한 뒤 **엄격 검증**한다.
       - 파일 블록이 없거나, 경로·내용이 이상하거나, 거절/잡담뿐이면 → 실패(저장 안 함)
       - 요청에 없는 삭제(`<delete>`)·`src/lib/db.ts` 수정·새 파일 남발 → 걸러낸다
       - 정적 검사(tools.validate_files)에서 **새 오류**가 생기면 실패
       - esbuild 빌드 검사(임시 스크래치, 실제 프로젝트/build 는 건드리지 않음)를 통과해야 성공
  3) 검증을 통과하지 못한 결과는 **저장하지 않고** GenerationError 로 실패시킨다 →
     produce() 가 기존 부분수정 에이전트(성치 → jarvisai)로 폴백한다.

온라인 워커가 0명이면 `current workers <= 0` 로 **await 없이 즉시** muse_offline 을 낸다.
"""
from __future__ import annotations

import shutil
import time

from . import generation, muse_bridge, muse_guard, tools
from .config import CODEX_MODEL, MUSE_MODEL, settings
from .generation import GenerationError, parse_output
from .prompt import REASONING_OVERRIDE

# muse 워커에 넣는 프로젝트 파일 내용 상한(문자). 초과하면 요청 관련 파일 우선으로 자른다.
MAX_PROMPT_FILE_CHARS = 24_000
MAX_NEW_FILES = 6
DELETE_WORDS = ("삭제", "지워", "지우", "없애", "빼줘", "빼 줘", "제거", "delete", "remove")

MUSE_EDIT_SYSTEM = REASONING_OVERRIDE + """당신은 Moon Builder Cloud의 부분수정 코딩 엔지니어입니다.
이미 동작하는 React 18 + TypeScript(.tsx) + 일반 CSS(esbuild) 프로젝트를 사용자의 요청대로 '정확히 그 부분만' 고칩니다.

## 출력 형식 (매우 엄격)
- 바꾼 **파일만** 아래 형식으로 출력합니다. 다른 설명·인사·요약·코드펜스는 쓰지 마세요.
<file path="src/App.tsx">
...고친 파일의 전체 내용(일부가 아니라 파일 전체)...
</file>
- 경로는 반드시 src/ 아래 상대 경로입니다. 파일을 지울 때만 <delete path="src/..."/> 를 씁니다.
- 고치지 않은 파일은 출력하지 마세요. src/lib/db.ts 는 서버가 관리하므로 절대 고치지 마세요.

## 지켜야 할 규칙
- 허용 import: react, react-dom/client, lucide-react, 같은 프로젝트의 상대 경로 파일만.
- 금지: Next.js, react-router, axios, firebase, supabase, tailwind, styled-components, CSS 모듈,
  외부 이미지·폰트 CDN, process.env, import.meta.env, 동적 import, enum, decorator.
- 데이터는 기존 그대로 src/lib/db.ts 의 useCollection/db 를 씁니다. localStorage/sessionStorage 로 바꾸지 마세요.
- 요청과 무관한 기능을 지우거나 화면을 통째로 갈아엎지 마세요. 기존 구조·한국어 톤·collection/필드 이름을 유지하세요.
- 화면 문구는 자연스러운 한국어로. 자리표시(TODO, "여기에 내용") 금지.
- 문법 오류·잘린 코드를 내면 결과가 폐기됩니다. 반드시 빌드되는 완전한 파일을 내세요."""


def _pick_files(base_files: list[dict], user_prompt: str) -> tuple[list[dict], list[str]]:
    """프롬프트에 넣을 파일 — 요청에 언급된 파일·App.tsx·index.css 우선, 예산 내로 자른다.

    파일은 **전체 내용이 들어가는 것만** 포함한다(잘린 파일을 주면 모델이 잘린 내용을 그대로 되돌려 빌드가 깨진다).
    (선택된 파일 목록, 예산 때문에 내용을 못 넣고 목록에만 남긴 파일 경로 목록)을 돌려준다.
    """
    files = [f for f in base_files
             if isinstance(f, dict) and f.get("path") and f.get("path") != "src/lib/db.ts"
             and isinstance(f.get("content"), str)]
    prompt_lower = (user_prompt or "").lower()

    def rank(item: dict) -> tuple[int, str]:
        path = str(item["path"])
        mentioned = path.lower() in prompt_lower or path.split("/")[-1].lower() in prompt_lower
        if mentioned:
            return 0, path
        if path == "src/App.tsx":
            return 1, path
        if path.endswith("index.css"):
            return 2, path
        return 3, path

    ordered = sorted(files, key=rank)
    chosen: list[dict] = []
    skipped: list[str] = []
    used = 0
    for item in ordered:
        content = item["content"]
        if used + len(content) > MAX_PROMPT_FILE_CHARS:
            skipped.append(item["path"])
            continue
        chosen.append({"path": item["path"], "content": content})
        used += len(content)
    return chosen, skipped


def edit_prompt(user_prompt: str, base_files: list[dict], project_name: str) -> str:
    chosen, skipped = _pick_files(base_files, user_prompt)
    listing = "\n".join(f"- {f['path']} ({len(f.get('content') or '')}자)" for f in chosen) or "- (없음)"
    if skipped:
        listing += "\n(분량 때문에 내용을 빼놓은 파일: " + ", ".join(skipped) + " — 고칠 필요가 있으면 새 내용 전체를 쓰세요)"
    body = "\n\n".join(
        f'<file path="{f["path"]}">\n{f["content"]}\n</file>' for f in chosen)
    return (
        "[수정 요청]\n" + (user_prompt or "").strip() + "\n\n"
        f"[앱 이름] {project_name or ''}\n"
        "[현재 파일 목록]\n" + listing + "\n\n"
        "[현재 파일 내용]\n" + body + "\n\n"
        "위 프로젝트에서 [수정 요청]에 해당하는 부분만 고치세요. 바꾼 파일만 파일 블록으로 출력하고 설명은 쓰지 마세요."
    )


def _sanitize(changed: list[dict], deletes: list[str], base_map: dict[str, str],
              prompt_text: str) -> tuple[list[dict], list[str], list[str]]:
    """이상한 말 방어 — 요청하지 않은 파일·보호 파일·변화 없는 파일을 걸러낸다."""
    notes: list[str] = []
    kept: list[dict] = []
    new_files = 0
    for item in changed:
        path, content = item["path"], item["content"]
        if path == "src/lib/db.ts":
            notes.append("src/lib/db.ts 수정은 무시")
            continue
        if path not in base_map:
            new_files += 1
            if new_files > MAX_NEW_FILES:
                notes.append(f"새 파일이 너무 많아 무시({path})")
                continue
        elif base_map[path] == content:
            notes.append(f"변화 없는 파일 제외({path})")
            continue
        kept.append({"path": path, "content": content})
    allow_delete = any(word in (prompt_text or "").lower() for word in DELETE_WORDS)
    kept_deletes: list[str] = []
    for path in deletes:
        if path == "src/lib/db.ts" or path not in base_map:
            continue
        if not allow_delete:
            notes.append(f"요청에 없는 삭제 무시({path})")
            continue
        kept_deletes.append(path)
    return kept, kept_deletes, notes


def _new_static_errors(before: dict, after: dict) -> list[dict]:
    def keyset(report: dict) -> set[tuple]:
        return {(d.get("code"), d.get("file"), d.get("message")) for d in (report.get("diagnostics") or [])
                if d.get("severity") == "error"}
    old = keyset(before)
    return [d for d in (after.get("diagnostics") or [])
            if d.get("severity") == "error" and (d.get("code"), d.get("file"), d.get("message")) not in old]


async def build_check(job_id: str, files: list[dict]) -> tuple[bool, dict]:
    """muse 수정 결과를 임시 스크래치에서 esbuild 로 빌드해 본다(실제 프로젝트/build 무손상)."""
    scratch = f"muse-edit-{job_id}"
    try:
        ok, info = await generation.compile_files(scratch, files, "muse 수정 검증", "0" * 32)
    finally:
        shutil.rmtree(generation.work_dir(scratch), ignore_errors=True)
        shutil.rmtree(generation.build_path(scratch), ignore_errors=True)
    return bool(ok), info or {}


async def run_muse_edit(job: dict, project: dict, prompt_text: str, base_files: list[dict],
                        set_stage, model: str = MUSE_MODEL) -> tuple[list[dict], dict, list[dict], list[str]]:
    """muse-spark(또는 codex-k12) 부분수정 — (files, meta, used_tools, warnings). 검증 실패는 GenerationError."""
    if muse_bridge.online_count(model) <= 0:
        # 이 모델을 서빙하는 온라인 워커 0명 — 기다리지 않고 즉시 실패(호출부가 다른 경로로 폴백)
        raise GenerationError("muse_offline", f"{model} 워커가 연결되어 있지 않습니다.")
    base_map = {str(f.get("path")): str(f.get("content") or "") for f in base_files if isinstance(f, dict)}
    user_prompt = generation.job_prompt(job.get("id") or "")
    ask = edit_prompt(user_prompt, base_files, str(project.get("name") or ""))
    label = "codex-k12" if model == CODEX_MODEL else "muse-spark"
    set_stage("thinking", f"{label}로 코드를 수정하는 중")
    started = time.time()
    payload = await generation.call_model(
        ask, models=[model], instructions=MUSE_EDIT_SYSTEM,
        timeout=float(getattr(settings, "muse_bridge_timeout", 0) or 300))
    raw = generation.text_of(payload)
    usage = payload.get("usage") or {}
    muse_meta = payload.get("_muse") if isinstance(payload.get("_muse"), dict) else {}
    chatter_removed = bool(muse_meta.get("chatter_removed"))
    cleaned = muse_guard.normalize_code_response(raw)
    changed, deletes = parse_output(cleaned)
    ok, reason = muse_guard.validate_file_list(changed, require_tsx=False)
    if not ok:
        if muse_guard.looks_like_refusal(raw):
            reason = "거절·사과 문구만 있는 응답"
        raise GenerationError("invalid_output", f"{label} 응답이 검증을 통과하지 못했습니다({reason}).")
    changed, deletes, notes = _sanitize(changed, deletes, base_map, user_prompt)
    if not changed and not deletes:
        raise GenerationError("invalid_output", f"{label} 응답에서 실제로 바뀐 파일이 없습니다(이상한 응답).")

    set_stage("validating", "muse-spark 수정 결과를 검사하는 중")
    merged = generation.ensure_required_files(generation.merge_files(base_files, changed, deletes))
    before = tools.validate_files([f for f in base_files if f.get("path") != "src/lib/db.ts"])
    after = tools.validate_files([f for f in merged if f.get("path") != "src/lib/db.ts"])
    fresh = _new_static_errors(before, after)
    if fresh:
        detail = "; ".join(f"{d.get('file')}:{d.get('line')} {d.get('message')}" for d in fresh[:4])
        raise GenerationError("invalid_output", f"{label} 수정 결과가 정적 검사에서 걸렸습니다: {detail[:300]}")

    # 유니온 표기 뒤집힘(무료 중계 모델 특유)은 한 번 바로잡아 본다.
    merged, swapped = generation.fix_swapped_unions(merged)
    set_stage("compiling", f"{label} 수정 결과 빌드 검증 중")
    ok_build, info = await build_check(str(job.get("id") or "job"), merged)
    if not ok_build:
        errs = [generation._error_line(e) for e in (info.get("errors") or [])[:4]]
        raise GenerationError("compile", f"{label} 수정 결과가 esbuild 빌드에 실패했습니다: {'; '.join(errs)[:300]}")

    warnings: list[str] = []
    if chatter_removed:
        warnings.append(f"{label} 응답의 잡담을 제거하고 파일 블록만 반영했습니다.")
    if swapped:
        warnings.append(f"{label} 응답의 유니온 표기 뒤집힘 {swapped}개 파일을 자동 보정했습니다.")
    if notes:
        warnings.append("muse 가드레일: " + "; ".join(notes[:4]))
    meta = {
        "title": "",
        "usage": usage,
        "agent": {
            "model": model,
            "upstream": "muse-bridge://" + model,
            "turns": 1,
            "changed": sorted({f["path"] for f in changed} | set(deletes)),
            "tools": [{"name": "esbuild_check", "ok": True, "ms": None}],
            "summary": f"{label} 부분수정 (esbuild 검증 통과)",
        },
        "muse_guard": {
            "worker": muse_meta.get("worker"),
            "chatter_removed": chatter_removed,
            "notes": notes[:8],
            "build_ms": info.get("ms"),
            "secs": round(time.time() - started, 1),
        },
    }
    return merged, meta, [], warnings
