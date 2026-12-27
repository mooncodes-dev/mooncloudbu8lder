"""Moon Builder Cloud — 새 기본 3단계 빠른 라우팅.

확정 규칙(2026-12-28):
  1) 1차 빠른 생성 (기본): `gemini-helium-auto` (sub2api-lite / sub2api-lite-2 라운드로빈 풀링)
     → 실패 시 `gemini-auto` (ow.moonnote.top 키리스)
  2) 결정론적 검증: AI 판정 없이 `deterministic.validate`
     (정적 검사 · JSX/TSX 파싱 · 상대 import · esbuild 빌드 · 렌더/런타임 스모크)
  3) 2차 승급 및 폴백: 검증/빌드 실패 시 **gpt-6.3-astra 를 거치지 않고**
     바로 `muse-spark` (sub2api-lite / sub2api-lite-2 풀링)로 넘겨 에러 로그를 주고
     최소 수정 → 결정론적 재검증. 통과할 때까지 최대 N회(기본 3).

이 모듈은 `generation.produce()` 가 model == FAST_ROUTE 일 때 호출한다.
키는 환경변수(Render)에만 있다 — 코드에 하드코딩하지 않는다.
"""
from __future__ import annotations

import re
import time
from typing import Any

from . import deterministic, generation, muse_guard, tools
from .config import FAST_ROUTE, MUSE_MODEL, Upstream, settings
from .generation import GenerationError, ensure_required_files, merge_files, parse_output, text_of
from .muse_edit import MUSE_EDIT_SYSTEM

MAX_PROMPT_FILE_CHARS = 32_000
_FILE_IN_ERROR = re.compile(r"src/[A-Za-z0-9_./-]+\.(?:tsx?|jsx?|css|json)")

_pool_counters: dict[str, int] = {}


def reset_pool_counter() -> None:
    """테스트용 — 풀 라운드로빈 카운터를 초기화한다."""
    _pool_counters.clear()


def _rotate(items: list[Any], key: str) -> list[Any]:
    """같은 모델을 서빙하는 게이트웨이들을 호출마다 한 칸씩 돌려 부하를 분산한다."""
    items = list(items)
    if len(items) <= 1:
        return items
    index = _pool_counters.get(key, 0)
    _pool_counters[key] = (index + 1) % 1_000_000
    start = index % len(items)
    return items[start:] + items[:start]


def _dedupe(attempts: list[tuple[Upstream, str]]) -> list[tuple[Upstream, str]]:
    out: list[tuple[Upstream, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for upstream, model in attempts:
        ident = (getattr(upstream, "url", ""), str(getattr(upstream, "key", "")), model)
        if ident in seen:
            continue
        seen.add(ident)
        out.append((upstream, model))
    return out


def primary_attempts() -> list[tuple[Upstream, str]]:
    """1차 빠른 생성 시도 순서 — sub2api 풀의 gemini-helium-auto → ow gemini-auto.

    각 모델에서 sub2api-lite / sub2api-lite-2 는 호출마다 시작점을 바꿔 풀링한다.
    gpt-6.3-astra 등 무거운 모델은 절대 넣지 않는다.
    """
    pool = settings.sub2api_upstreams()
    rotated = _rotate(pool, "primary-pool")
    out: list[tuple[Upstream, str]] = []
    for model in settings.fast_route_primary_models:
        if model == "gemini-auto":
            ow = settings.ow_upstream()
            if ow is not None and model in ow.models:
                out.append((ow, model))
        matched = [(up, model) for up in rotated if model in up.models]
        others = [(up, model) for up in settings.upstreams()
                  if model in up.models and up not in pool]
        out.extend(matched)
        out.extend(others)
    return _dedupe(out)


def muse_attempts(repair_model: str | None = None) -> list[tuple[Upstream, str]]:
    """muse-spark 수정 시도 순서 — sub2api-lite / sub2api-lite-2 풀링(+ 온라인 내장 브리지 폴백)."""
    model = repair_model or settings.fast_route_repair_model or MUSE_MODEL
    pool = [up for up in settings.sub2api_upstreams() if model in up.models]
    rotated = _rotate(pool, f"muse-pool:{model}")
    out = [(up, model) for up in rotated]
    out += [(up, model) for up in settings.upstreams()
            if model in up.models and up not in pool]
    return _dedupe(out)


def _sum_usage(total: dict, usage: Any) -> dict:
    if not isinstance(usage, dict):
        return total
    for key in ("input_tokens", "output_tokens", "total_tokens", "prompt_tokens", "completion_tokens"):
        value = usage.get(key)
        if isinstance(value, (int, float)):
            total[key] = int(total.get(key, 0)) + int(value)
    if not total.get("total_tokens"):
        total["total_tokens"] = (int(total.get("input_tokens", 0)) + int(total.get("output_tokens", 0))
                                 or int(total.get("prompt_tokens", 0)) + int(total.get("completion_tokens", 0)))
    return total


def _normalized_parts(out: dict) -> tuple[list[dict], list[str], str]:
    raw = muse_guard.normalize_code_response(text_of(out))
    files, deletes = parse_output(raw)
    return files, deletes, raw


def _create_validator(out: dict) -> tuple[bool, str]:
    files, _deletes, _raw = _normalized_parts(out)
    return muse_guard.validate_file_list(files)


def _repair_validator(out: dict) -> tuple[bool, str]:
    files, deletes, _raw = _normalized_parts(out)
    kept = [f for f in files if f.get("path") != "src/lib/db.ts"]
    if not kept and not deletes:
        return False, "muse-spark 응답에 변경된 파일 블록이 없습니다"
    if kept:
        ok, reason = muse_guard.validate_file_list(kept, require_tsx=False)
        if not ok:
            return False, reason
    return True, ""


def _compact_checks(report: dict | None) -> dict:
    """결과 JSON 에 저장할 검증 요약 — 단계별 ok 와 렌더 길이 정도만 남긴다."""
    checks = (report or {}).get("checks") or {}
    out: dict[str, Any] = {}
    for name in ("static", "jsx", "imports", "build", "render"):
        item = checks.get(name)
        if not isinstance(item, dict):
            continue
        summary: dict[str, Any] = {"ok": bool(item.get("ok"))}
        if name == "build" and item.get("swappedFixed"):
            summary["swappedFixed"] = int(item.get("swappedFixed") or 0)
        if name == "render" and item.get("htmlLength"):
            summary["htmlLength"] = int(item.get("htmlLength") or 0)
        out[name] = summary
    return out


def _same_files(a: list[dict], b: list[dict]) -> bool:
    def as_map(items: list[dict]) -> dict[str, str]:
        return {str(f.get("path")): str(f.get("content") or "") for f in items if isinstance(f, dict)}
    return as_map(a) == as_map(b)


def _file_listing(files: list[dict]) -> str:
    return "\n".join(f"- {f['path']} ({len(f.get('content') or '')}자)" for f in files if isinstance(f, dict))


def _select_repair_files(files: list[dict], errors: list[str]) -> tuple[list[dict], list[str]]:
    """수정 프롬프트에 넣을 파일 — 오류에 언급된 파일 → App.tsx → index.css → 나머지 순.

    파일은 전체 내용이 들어가는 것만 포함한다(잘린 파일을 주면 모델이 잘린 내용을 그대로 돌려보내
    빌드가 깨진다). 예산을 넘긴 파일은 목록에만 남긴다.
    """
    items = [f for f in files if isinstance(f, dict) and f.get("path") and f.get("path") != "src/lib/db.ts"
             and isinstance(f.get("content"), str)]
    mentioned = set(_FILE_IN_ERROR.findall("\n".join(errors or [])))

    def rank(item: dict) -> tuple[int, str]:
        path = str(item["path"])
        if path in mentioned:
            return 0, path
        if path == "src/App.tsx":
            return 1, path
        if path.endswith("index.css"):
            return 2, path
        return 3, path

    chosen: list[dict] = []
    skipped: list[str] = []
    used = 0
    for item in sorted(items, key=rank):
        content = item["content"]
        if used + len(content) > MAX_PROMPT_FILE_CHARS:
            skipped.append(item["path"])
            continue
        chosen.append(item)
        used += len(content)
    return chosen, skipped


def _repair_prompt(base_prompt: str, files: list[dict], errors: list[str], project_name: str) -> str:
    chosen, skipped = _select_repair_files(files, errors)
    listing = _file_listing(chosen) or "- (없음)"
    if skipped:
        listing += "\n(분량 때문에 내용을 빼놓은 파일: " + ", ".join(skipped) + " — 고칠 필요가 있으면 새 내용 전체를 쓰세요)"
    body = "\n\n".join(f'<file path="{f["path"]}">\n{f["content"]}\n</file>' for f in chosen)
    return (
        "[이전 생성 결과 — 결정론적 검증 오류]\n" + "\n".join(errors or ["- 검증 실패"]) + "\n\n"
        "[원래 요청]\n" + (base_prompt or "").strip() + "\n\n"
        f"[앱 이름] {project_name or ''}\n"
        "[현재 파일 목록]\n" + listing + "\n\n"
        "[현재 파일 내용]\n" + body + "\n\n"
        "위 오류를 최소한으로 고쳐 esbuild 빌드와 렌더 검사를 통과시키세요. "
        "바꾼 파일만 <file path=\"src/...\"> 전체 내용 </file> 블록으로 출력하고 설명은 쓰지 마세요. "
        "src/lib/db.ts 는 서버가 관리하므로 고치지 마세요."
    )


def _creation_fallback_prompt(base_prompt: str, errors: list[str]) -> str:
    return (
        (base_prompt or "").strip() +
        "\n\n[1차 빠른 생성 실패 기록]\n" + "\n".join(errors or ["- 1차 생성 결과가 없습니다."]) +
        "\n\n위 실패를 피해 요청한 React 앱을 완성해서 <file path=\"src/...\"> 파일 블록으로만 출력하세요."
    )


async def _muse_loop(job: dict, project: dict, current_files: list[dict], errors: list[str],
                     set_stage, base_prompt: str, *, usage_total: dict):
    """muse-spark(sub2api-lite/lite-2 풀링)로 수정·생성 → 결정론적 재검증을 반복한다."""
    repair_model = (settings.fast_route_repair_model or MUSE_MODEL).strip() or MUSE_MODEL
    max_attempts = max(1, int(settings.fast_route_repair_attempts or 3))
    stage: dict[str, Any] = {"step": 3, "role": "muse-promote", "model": repair_model,
                             "ok": False, "attempts": []}
    files = list(current_files or [])
    last_report: dict | None = None
    current_errors = list(errors or [])
    for attempt_no in range(1, max_attempts + 1):
        set_stage("fixing", f"muse-spark로 수정·재검증하는 중 ({attempt_no}/{max_attempts})")
        is_creation = not files
        if is_creation:
            prompt = _creation_fallback_prompt(base_prompt, current_errors)
            instructions = None
            validator = _create_validator
        else:
            prompt = _repair_prompt(base_prompt, files, current_errors, str(project.get("name") or ""))
            instructions = MUSE_EDIT_SYSTEM
            validator = _repair_validator
        candidates = muse_attempts(repair_model)
        started = time.time()
        try:
            if not candidates:
                raise GenerationError("config", "muse-spark 업스트림이 설정되지 않았습니다.", 500)
            payload = await generation.call_model(
                prompt, attempts=candidates, timeout=settings.fast_route_muse_timeout,
                validate=validator, instructions=instructions)
        except GenerationError as exc:
            stage["attempts"].append({"n": attempt_no, "ok": False,
                                      "ms": int((time.time() - started) * 1000),
                                      "error": f"{exc.code}: {exc.message}"[:300]})
            current_errors = [f"- [muse-spark] 호출 실패: {exc.code}: {exc.message}"[:300]] + current_errors[-8:]
            continue
        _sum_usage(usage_total, payload.get("usage") or {})
        changed, deletes, _raw = _normalized_parts(payload)
        changed = [f for f in changed if f.get("path") != "src/lib/db.ts"]
        if is_creation:
            merged = ensure_required_files(changed)
        else:
            merged = ensure_required_files(merge_files(files, changed, deletes))
        record: dict[str, Any] = {
            "n": attempt_no, "ok": False,
            "model": payload.get("_model") or repair_model,
            "upstream": payload.get("_upstream") or "",
            "files": sorted({str(f["path"]) for f in changed} | set(deletes)),
            "ms": int((time.time() - started) * 1000),
        }
        if not changed and not deletes:
            record["error"] = "변경된 파일이 없는 응답"
            stage["attempts"].append(record)
            current_errors = ["- [muse-spark] 응답에 변경된 파일 블록이 없습니다."] + current_errors[-8:]
            continue
        if not is_creation and _same_files(merged, files):
            record["error"] = "내용이 바뀌지 않음"
            stage["attempts"].append(record)
            current_errors = ["- [muse-spark] 파일 내용이 달라지지 않았습니다."] + current_errors[-8:]
            continue
        set_stage("validating", f"muse-spark 수정 결과를 결정론적으로 재검증 중 ({attempt_no}/{max_attempts})")
        ok, report, normalized = await deterministic.validate(
            merged, job_id=str(job.get("id") or "job"),
            title=str(project.get("name") or "앱"),
            public_key=str(project.get("public_key") or "0" * 32))
        record["ok"] = ok
        record["validation"] = {"ok": ok, **_compact_checks(report),
                                "errorCount": len(report.get("errors") or [])}
        stage["attempts"].append(record)
        last_report = report
        files = normalized
        if ok:
            stage["ok"] = True
            stage["errors"] = []
            break
        current_errors = deterministic.error_lines(report, 12)
    stage["ms"] = sum(int(a.get("ms") or 0) for a in stage["attempts"])
    if not stage["ok"]:
        stage["errors"] = current_errors[:8]
    return stage["ok"], files, stage, last_report, usage_total


async def run_fast_route(job: dict, project: dict, prompt_text: str, base_files: list[dict],
                         set_stage) -> tuple[list[dict], dict, list[dict], list[str]]:
    """새 기본 3단계 라우팅 — (files, meta, used_tools, warnings)."""
    started = time.time()
    usage: dict[str, int] = {}
    stages: list[dict] = []
    warnings: list[str] = []
    used: list[dict] = []
    title_hint = str(project.get("name") or "앱")
    base_prompt = prompt_text or ""

    # produce_gateway 와 동일하게 오늘 날짜를 컨텍스트로 준다.
    try:
        today = await tools.call("kst_now", {})
        if today.get("ok"):
            base_prompt += (f"\n\n[오늘] {today['iso']} ({today.get('weekdayKr', '')}). "
                            "시드 데이터 날짜는 이 값을 기준으로 만드세요.")
    except Exception:  # noqa: BLE001 - 날짜 보강 실패는 치명적이지 않다
        pass

    # ── 1) 1차 빠른 생성: gemini-helium-auto(sub2api 풀) → gemini-auto(ow) ──────────
    set_stage("thinking", "제미나이로 빠르게 1차 생성 중")
    t1 = time.time()
    stage1: dict[str, Any] = {"step": 1, "role": "fast-generate", "ok": False,
                              "candidates": [], "ms": 0}
    primary = primary_attempts()
    stage1["candidates"] = [{"model": m, "upstream": getattr(u, "url", "")} for u, m in primary]
    files: list[dict] = []
    gen_errors: list[str] = []
    if primary:
        try:
            payload = await generation.call_model(
                base_prompt, attempts=primary, timeout=settings.fast_route_timeout,
                validate=_create_validator)
            _sum_usage(usage, payload.get("usage") or {})
            raw = muse_guard.normalize_code_response(text_of(payload))
            files, deletes = parse_output(raw)
            if job.get("kind") == "edit" and base_files and (files or deletes):
                files = merge_files(base_files, files, deletes)
            stage1.update({"ok": bool(files), "model": payload.get("_model") or "",
                           "upstream": payload.get("_upstream") or "", "files": len(files),
                           "ms": int((time.time() - t1) * 1000)})
            if not files:
                gen_errors.append("- [1차 생성] 모델 응답에서 파일 블록을 찾지 못했습니다.")
                stage1["ok"] = False
        except GenerationError as exc:
            stage1.update({"ok": False, "ms": int((time.time() - t1) * 1000),
                           "error": f"{exc.code}: {exc.message}"[:300]})
            gen_errors.append(f"- [1차 생성] {exc.code}: {exc.message}"[:300])
    else:
        stage1.update({"ok": False, "error": "빠른 생성 업스트림이 설정되지 않았습니다.", "ms": 0})
        gen_errors.append("- [1차 생성] 빠른 생성 업스트림(sub2api-lite / sub2api-lite-2 / ow)이 설정되지 않았습니다.")
    stages.append(stage1)

    # ── 2) 결정론적 검증 (JSX 파싱 + esbuild + 렌더/런타임 스모크) ──────────────────
    ok = False
    report: dict | None = None
    stage2: dict[str, Any] = {"step": 2, "role": "deterministic-validate", "ok": False, "ms": 0}
    if files:
        set_stage("validating", "결정론적 검증(JSX·esbuild·렌더) 중")
        ok, report, files = await deterministic.validate(
            files, job_id=str(job.get("id") or "job"), title=title_hint,
            public_key=str(project.get("public_key") or "0" * 32))
        stage2.update({"ok": ok, "checks": _compact_checks(report),
                       "errors": deterministic.error_lines(report, 8), "ms": report.get("ms")})
    else:
        stage2.update({"ok": False, "skipped": True, "errors": gen_errors[:8]})
    stages.append(stage2)

    # ── 3) 검증/빌드 실패 → gpt-6.3-astra 건너뛰고 바로 muse-spark 승급 수정 ──────────
    if not ok:
        errors = deterministic.error_lines(report, 12) if report else list(gen_errors)
        if not errors:
            errors = ["- [결정론적 검증] 생성 결과가 검증을 통과하지 못했습니다."]
        set_stage("fixing", "muse-spark로 오류를 수정·재검증하는 중")
        ok, files, stage3, _report3, usage = await _muse_loop(
            job, project, files, errors, set_stage, base_prompt, usage_total=usage)
        stages.append(stage3)
        if not ok:
            detail = "; ".join(str(x).lstrip("- ") for x in (stage3.get("errors") or errors)[:4])[:400]
            raise GenerationError(
                "compile",
                f"1차 빠른 생성이 결정론적 검증을 통과하지 못했고 muse-spark 승급 수정도 실패했습니다: {detail}")
        warnings.append("제미나이 1차 생성 결과가 결정론적 검증을 통과하지 못해 muse-spark로 수정했습니다.")

    muse_stage = next((s for s in stages if s.get("step") == 3), None)
    routing = {
        "mode": FAST_ROUTE,
        "ok": True,
        "stages": stages,
        "fast": stage1,
        "validation": stage2,
        "muse": muse_stage,
        "ms": int((time.time() - started) * 1000),
    }
    meta = {"title": title_hint, "usage": usage, "routing": routing}
    return files, meta, used, warnings


async def promote_with_muse_spark(job: dict, project: dict, files: list[dict], error_lines: list[str],
                                  set_stage, *, user_prompt: str = "") -> dict[str, Any]:
    """run_job 의 최종 빌드가 실패했을 때(gpt-6.3-astra 금지) muse-spark 로 직행 수정·재검증한다."""
    usage: dict[str, int] = {}
    base_prompt = user_prompt or generation.job_prompt(str(job.get("id") or "")) or "React 앱 수정"
    ok, out_files, stage3, report3, usage = await _muse_loop(
        job, project, files, list(error_lines or []), set_stage, base_prompt, usage_total=usage)
    info = {"ok": ok, "ms": stage3.get("ms"),
            "errors": [] if ok else [{"text": e} for e in (stage3.get("errors") or [])[:8]]}
    routing = {"mode": FAST_ROUTE, "ok": ok, "stages": [stage3], "muse": stage3,
               "validation": {"ok": ok, "checks": _compact_checks(report3)},
               "ms": stage3.get("ms")}
    return {"files": out_files, "ok": ok, "info": info, "routing": routing}


def summary_note(meta: dict) -> str:
    """원장 note 용 — 빠른 라우팅 단계 요약."""
    routing = (meta or {}).get("routing") or {}
    stages = routing.get("stages") or []
    fast = routing.get("fast") or (stages[0] if stages else {})
    validation = routing.get("validation") or (stages[1] if len(stages) > 1 else {})
    muse = routing.get("muse")
    parts = [f"1:{fast.get('model') or '실패'}",
             f"2:{'검증통과' if validation.get('ok') else '검증실패'}"]
    if muse:
        parts.append(f"3:{muse.get('model') or MUSE_MODEL}({len(muse.get('attempts') or [])}회)")
    return "빠른 라우팅(" + " / ".join(parts) + ")"
