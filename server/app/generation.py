"""Moon Builder Cloud — 생성 파이프라인.

프로젝트 생성/수정 요청 → 크레딧 차감 → job(queued) → 백그라운드 실행
→ (mock|gateway) 코드 생성 → 정적 검사 → esbuild 컴파일 → 실패 시 Self-Heal 1회
→ 버전 저장·빌드 산출물 교체. 실패하면 크레딧을 자동 환불한다.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import signal
import shutil
import time
import traceback
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse

from . import billing, db, deps, http, llm_chat, muse_bridge, muse_guard, tools
from .config import CODEX_MODEL, FAST_ROUTE, MUSE_MODEL, MULTI_AGENT, ROOT, credit_base, credit_estimate, settings
from .engines import ENGINE_PUBLIC
from .prompt import SYSTEM, build_prompt
from ..replay import sample_app

VERSION = "1.0.0"
BUILD_SCRIPT = ROOT / "server" / "build.mjs"
DB_CLIENT = Path(__file__).with_name("db-client.ts")
MAX_FILES = 30
MAX_FILE_BYTES = 400_000
MAX_TOTAL_BYTES = 1_200_000
JOB_TTL_MS = 30 * 24 * 3600 * 1000
PROGRESS = {"queued": 2, "thinking": 12, "tools": 32, "parsing": 52, "validating": 62,
            "compiling": 78, "fixing": 88, "done": 100, "error": 100, "canceled": 100}
STAGE_TEXT = {
    "queued": "생성 순서를 기다리는 중", "thinking": "요구를 이해하고 화면 구조를 설계하는 중",
    "tools": "필요한 자료를 확인하는 중", "parsing": "코드를 파일로 정리하는 중",
    "validating": "구조와 저장 방식을 검사하는 중", "compiling": "esbuild로 빌드하는 중",
    "fixing": "빌드 오류를 고치는 중", "done": "완료", "error": "실패", "canceled": "취소됨",
}

ZERO_WIDTH = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")
FILE_BLOCK = re.compile(r'<file\s+path="([^"]+)"\s*>\s*\n?(.*?)\n?\s*</file>', re.S)
DELETE_BLOCK = re.compile(r'<delete\s+path="([^"]+)"\s*/>', re.S)
PATH_RE = re.compile(r"^src/[A-Za-z0-9_./-]+$")

semaphore = asyncio.Semaphore(max(1, settings.max_concurrency))
tasks: dict[str, asyncio.Task] = {}
jobs_router = APIRouter(prefix="/api/jobs", tags=["jobs"])


class GenerationError(Exception):
    def __init__(self, code: str, message: str, status: int = 502):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


# ── 파일 정리 ──────────────────────────────────────────────────────────────

def clean_path(path: str) -> str | None:
    p = (path or "").replace("\\", "/").strip().lstrip("./")
    if not p or p.startswith("/") or ".." in p.split("/") or p.count("/") > 6 or len(p) > 160:
        return None
    return p if PATH_RE.match(p) else None


def clean_files(items: list[Any]) -> tuple[list[dict], int]:
    out: dict[str, dict] = {}
    dropped, total = 0, 0
    for item in items or []:
        if not isinstance(item, dict):
            dropped += 1
            continue
        path, content = clean_path(str(item.get("path") or "")), item.get("content")
        if path is None or not isinstance(content, str) or not content.strip():
            dropped += 1
            continue
        if len(content.encode("utf-8")) > MAX_FILE_BYTES:
            dropped += 1
            continue
        total += len(content.encode("utf-8"))
        if total > MAX_TOTAL_BYTES or len(out) >= MAX_FILES:
            dropped += 1
            continue
        out[path] = {"path": path, "content": content}
    return list(out.values()), dropped


def parse_output(raw: str) -> tuple[list[dict], list[str]]:
    text = ZERO_WIDTH.sub("", raw or "")
    files, seen = [], set()
    for match in FILE_BLOCK.finditer(text):
        path = clean_path(match.group(1))
        body = match.group(2)
        if not path or len(body.strip()) < 20 or path in seen:
            continue
        seen.add(path)
        files.append({"path": path, "content": body.strip("\n")})
    deletes = [p for p in (clean_path(v) for v in DELETE_BLOCK.findall(text)) if p]
    files, _dropped = clean_files(files)
    return files, deletes


def merge_files(base: list[dict], changed: list[dict], deletes: list[str]) -> list[dict]:
    merged = {f["path"]: f for f in base}
    for item in changed:
        merged[item["path"]] = item
    for path in deletes:
        merged.pop(path, None)
    return list(merged.values())


def ensure_required_files(files: list[dict]) -> list[dict]:
    out = [f for f in files if f["path"] != "src/lib/db.ts"]
    out.append({"path": "src/lib/db.ts", "content": DB_CLIENT.read_text(encoding="utf-8")})
    if not any(f["path"].endswith("main.tsx") for f in out):
        out.append({"path": "src/main.tsx", "content":
                    "import { createRoot } from 'react-dom/client';\nimport App from './App';\nimport './index.css';\n\n"
                    "createRoot(document.getElementById('root')!).render(<App />);\n"})
    if not any(f["path"] == "src/index.css" for f in out):
        out.append({"path": "src/index.css", "content":
                    ":root{--paper:#f7f6f2;--ink:#111110;--line:#e4e1d8;--accent:#1f5c48}"
                    "body{margin:0;background:var(--paper);color:var(--ink);font-family:Pretendard,system-ui,sans-serif}\n"})
    return out


def title_from_files(files: list[dict], fallback: str) -> str:
    fallback = re.sub(r"\s+", " ", (fallback or "").strip())
    if fallback and fallback not in ("새 앱", "앱"):
        return re.split(r"[:.\n]", fallback)[0][:32].strip() or fallback[:32]
    for item in files:
        if not item["path"].endswith((".tsx", ".jsx", ".ts")):
            continue
        match = re.search(r"<h1[^>]*>(.*?)</h1>", item["content"], re.S | re.I)
        if match:
            text = re.sub(r"<[^>]+>", "", match.group(1))
            text = re.sub(r"\{[^}]*\}", "", text)
            text = re.sub(r"\s+", " ", text).strip()
            if text and len(text) <= 40 and not text.startswith("{"):
                return text
    clean = re.sub(r"\s+", " ", (fallback or "").strip())
    return (re.split(r"[:.\n]", clean)[0][:32] or "새 앱").strip()


# ── 빌드 ──────────────────────────────────────────────────────────────────

STORAGE_SHIM = r"""
<script data-mb="preview">
(function(){
  function mem(){var m=Object.create(null);var api={
    getItem:function(k){k=String(k);return Object.prototype.hasOwnProperty.call(m,k)?m[k]:null},
    setItem:function(k,v){m[String(k)]=String(v)},removeItem:function(k){delete m[String(k)]},
    clear:function(){m=Object.create(null)},key:function(i){var ks=Object.keys(m);return i>=0&&i<ks.length?ks[i]:null}};
    Object.defineProperty(api,'length',{get:function(){return Object.keys(m).length}});return api}
  ['localStorage','sessionStorage'].forEach(function(name){
    var ok=false;try{window[name].getItem('__probe__');ok=true}catch(e){ok=false}
    if(!ok){try{Object.defineProperty(window,name,{configurable:true,value:mem()})}catch(e2){}}}); 
  function send(msg){try{parent.postMessage({__moonBuilder:true,type:'error',message:String(msg).slice(0,400)},'*')}catch(e){}}
  window.addEventListener('error',function(e){send((e.message||'스크립트 오류')+(e.lineno?' ('+e.lineno+'행)':''))},true);
  window.addEventListener('unhandledrejection',function(e){var r=e&&e.reason;send('처리되지 않은 Promise: '+((r&&(r.message||r))||'오류'))});
})();
</script>
"""


def render_index(title: str, has_css: bool, project_id: str, public_key: str) -> str:
    css = '<link rel="stylesheet" href="./app.css">' if has_css else ""
    safe_title = (title or "앱").replace("<", "").replace(">", "").replace('"', "&quot;")
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{safe_title}</title>
<link rel="icon" href="/assets/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/assets/pretendard/pretendard.css">
{css}
<script data-mb="boot">
window.__MB_APP_ID__ = {json.dumps(public_key)};
window.__MB_DB_BASE__ = "/api/public/apps";
</script>
{STORAGE_SHIM}
<!--MB_HEAD-->
</head>
<body>
<div id="root"></div>
<noscript>JavaScript를 켜야 앱이 표시됩니다.</noscript>
<script src="./app.js" defer></script>
</body>
</html>
"""


def work_dir(project_id: str) -> Path:
    return settings.data_dir / "work" / project_id


def build_path(project_id: str) -> Path:
    return settings.build_dir / project_id


async def compile_files(project_id: str, files: list[dict], title: str, public_key: str) -> tuple[bool, dict]:
    work = work_dir(project_id)
    out = work / "dist"
    if (work / "src").exists():
        shutil.rmtree(work / "src", ignore_errors=True)
    (work / "src").mkdir(parents=True, exist_ok=True)
    for item in files:
        target = work / item["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(item["content"], encoding="utf-8")
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*"):
        try:
            old.unlink()
        except OSError:
            pass
    started = time.time()
    env = {**os.environ, "MB_RUNTIME": str(settings.runtime_dir),
           "MOON_RUNTIME": str(settings.runtime_dir)}
    try:
        proc = await asyncio.create_subprocess_exec(
            settings.node_bin, str(BUILD_SCRIPT), str(work), str(out),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env,
            start_new_session=True,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=150)
    except FileNotFoundError:
        return False, {"errors": [{"text": f"빌드 런타임(node)을 찾지 못했습니다: {settings.node_bin}"}],
                       "ms": int((time.time() - started) * 1000)}
    except asyncio.TimeoutError:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            await proc.wait()
        except (ProcessLookupError, PermissionError):
            pass
        return False, {"errors": [{"text": "빌드가 150초를 넘겼습니다."}],
                       "ms": int((time.time() - started) * 1000)}
    ms = int((time.time() - started) * 1000)
    lines = (stdout or b"").decode("utf-8", "replace").strip().splitlines()
    info: dict[str, Any] = {}
    if lines:
        try:
            info = json.loads(lines[-1])
        except json.JSONDecodeError:
            info = {"ok": False, "errors": [{"text": lines[-1][:400]}],
                    "stderr": (stderr or b"").decode("utf-8", "replace")[:800]}
    if proc.returncode != 0 or not info.get("ok"):
        return False, {"errors": info.get("errors") or [{"text": "빌드에 실패했습니다."}], "ms": ms}

    (out / "index.html").write_text(render_index(title, bool(info.get("css")), project_id, public_key),
                                    encoding="utf-8")
    target = build_path(project_id)
    staging = settings.build_dir / f".{project_id}.{int(time.time() * 1000)}.tmp"
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    shutil.copytree(out, staging)
    if target.exists():
        old = settings.build_dir / f".{project_id}.old.{int(time.time() * 1000)}"
        try:
            target.rename(old)
            shutil.rmtree(old, ignore_errors=True)
        except OSError:
            shutil.rmtree(target, ignore_errors=True)
    staging.rename(target)
    return True, {"ok": True, "ms": ms, "css": bool(info.get("css")), "outputs": info.get("outputs", [])}


def build_exists(project_id: str) -> bool:
    return (build_path(project_id) / "index.html").exists()


def build_size(project_id: str) -> int:
    root = build_path(project_id)
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file()) if root.exists() else 0


def remove_build(project_id: str) -> None:
    shutil.rmtree(build_path(project_id), ignore_errors=True)
    shutil.rmtree(work_dir(project_id), ignore_errors=True)


def preview_url(project_id: str, public_key: str) -> str:
    return f"/preview/{project_id}/?k={public_key}"


# ── job ──────────────────────────────────────────────────────────────────

def create_job(project_id: str, user: dict[str, Any], kind: str, prompt: str, request_ip: str = "",
               model: str = "") -> dict:
    running = db.q1("SELECT 1 FROM jobs WHERE project_id = ? AND status IN ('queued','running') LIMIT 1",
                    (project_id,))
    if running:
        return {"ok": False, "status": 409, "code": "job_running", "message": "이미 생성이 진행 중입니다."}
    plan = settings.plan(deps.effective_plan(user))
    active = db.q1("SELECT COUNT(*) AS n FROM jobs WHERE user_id = ? AND status IN ('queued','running')",
                   (user["id"],)) or {"n": 0}
    if int(active["n"]) >= int(plan["concurrency"]):
        return {"ok": False, "status": 429, "code": "busy", "message": "동시에 만들 수 있는 앱 수를 넘었습니다.",
                "hint": "진행 중인 생성이 끝난 뒤 다시 시도해 주세요."}
    used_model = (model or "").strip() or settings.default()
    base_cost = 1 if settings.provider == "mock" else credit_base(used_model)
    charged, balance = billing.charge_credits(user["id"], base_cost, "generation", "project", project_id,
                                              f"{used_model} · 기본 {base_cost}크레딧"
                                              + ("" if kind == "create" else " (수정)"))
    if not charged:
        return {"ok": False, "status": 402, "code": "insufficient_credits",
                "message": f"크레딧이 부족합니다. 이 모델은 기본 {base_cost}크레딧이 필요합니다.",
                "required": base_cost, "balance": balance,
                "hint": "다른 모델을 고르거나 크레딧을 충전해 주세요."}
    job_id = db.new_id("job")
    try:
        with db.tx():
            db.insert("jobs", {
                "id": job_id, "project_id": project_id, "user_id": user["id"], "kind": kind,
                "status": "queued", "stage": "queued", "detail": STAGE_TEXT["queued"],
                "credits_charged": base_cost, "provider": settings.provider,
                "model": used_model, "created_at": db.now_ms(),
            })
            db.insert("job_prompts", {"job_id": job_id, "prompt": (prompt or "")[:12000]})
            db.audit(user["id"], "job.create", "job", job_id, request_ip, {"kind": kind})
    except Exception:
        billing.refund_credits(user["id"], base_cost, "project", project_id, "생성 시작 실패")
        raise
    tasks[job_id] = asyncio.create_task(run_job(job_id))
    return {"ok": True, "jobId": job_id, "credits": balance, "charged": base_cost}


def _slim_usage(usage: dict) -> dict:
    """usage 에서 토큰 수치만 남긴다(업스트림별 부가 정보 제거)."""
    if not isinstance(usage, dict):
        return {}
    keep = ("input_tokens", "output_tokens", "total_tokens", "prompt_tokens", "completion_tokens",
            "cached_tokens", "reasoning_tokens")
    return {k: v for k, v in usage.items() if k in keep and isinstance(v, (int, float))}


def settle_tokens(job: dict, meta: dict, files: list[dict], prompt_text: str) -> dict:
    """완료 시 실제 토큰량으로 초과 크레딧을 정산한다(기본 요금은 시작할 때 이미 차감)."""
    usage = meta.get("usage") or {}
    def _tokens(key: str) -> int:
        try:
            return int(usage.get(key) or 0)
        except (TypeError, ValueError):
            return 0
    total = _tokens("total_tokens") or (_tokens("input_tokens") + _tokens("output_tokens")) \
        or (_tokens("prompt_tokens") + _tokens("completion_tokens"))
    output_chars = sum(len(f.get("content") or "") for f in files)
    model = (job.get("model") or "").strip() or settings.default()
    plan_credits = {"model": model, "base": 1, "tokens": total, "estimated": False, "extra": 0, "total": 1}
    if settings.provider != "mock":
        plan_credits = credit_estimate(
            model, prompt_chars=len(prompt_text or ""), output_chars=output_chars, total_tokens=total)
    base_charged = int(job.get("credits_charged") or 0)
    extra = 0 if settings.provider == "mock" else max(0, int(plan_credits["extra"]))
    charged_extra = 0
    note_extra = ""
    pipe_note = ""
    if (job.get("model") or "").strip() == MULTI_AGENT and (meta.get("pipeline") or {}).get("steps"):
        from . import pipeline

        pipe_note = pipeline.summary_note(meta)
    if (job.get("model") or "").strip() == FAST_ROUTE and meta.get("routing"):
        from . import fast_route

        pipe_note = fast_route.summary_note(meta)
    agent = meta.get("agent") or {}
    if agent:
        tools = [t for t in (agent.get("tools") or []) if isinstance(t, dict)]
        names = sorted({str(t.get("name")) for t in tools if t.get("name")})
        pipe_note = (f"부분수정 에이전트({agent.get('upstream') or '-'} · {agent.get('model') or '-'} · "
                     f"턴 {agent.get('turns')} · 도구 {', '.join(names) or '없음'})")
    if extra:
        ok, _balance = billing.charge_credits(
            job["user_id"], extra, "generation_tokens", "job", job["id"],
            f"{model} · 토큰 {plan_credits['tokens']:,}{' 추정' if plan_credits['estimated'] else ''} "
            f"· 기본 {plan_credits['base']} + 토큰 {extra} "
            f"(4,000토큰 초과 40,000토큰마다 +1)" + (f" · {pipe_note}" if pipe_note else ""))
        charged_extra = extra if ok else 0
        if not ok:
            note_extra = f"잔액 부족으로 {extra}크레딧 미정산"
            print(f"[generate] 토큰 정산 실패(잔액 부족): job={job['id']} extra={extra}", flush=True)
    total_charged = base_charged + charged_extra
    db.update("jobs", job["id"], {"credits_charged": total_charged})
    job["credits_charged"] = total_charged
    return {**plan_credits, "baseCharged": base_charged, "extraCharged": charged_extra,
            "totalCharged": total_charged, "note": note_extra,
            **({"pipeline": meta.get("pipeline", {}).get("steps")} if pipe_note else {})}


async def run_job(job_id: str) -> None:
    job = db.q1("SELECT * FROM jobs WHERE id = ?", (job_id,))
    if not job:
        return
    project = db.q1("SELECT * FROM projects WHERE id = ?", (job["project_id"],))
    started = time.time()
    acquired = False

    def set_stage(stage: str, detail: str | None = None) -> None:
        db.update("jobs", job_id, {"status": "running" if stage not in ("done", "error", "canceled") else stage,
                                   "stage": stage, "detail": detail or STAGE_TEXT.get(stage, "")})

    def finish_error(code: str, message: str, hint: str = "", errors: list | None = None,
                     partial: list[dict] | None = None) -> None:
        db.update("jobs", job_id, {
            "status": "error", "stage": "error", "detail": message,
            "error_json": json.dumps({"code": code, "message": message, "hint": hint,
                                      "errors": errors or []}, ensure_ascii=False)[:8000],
            "finished_at": db.now_ms(),
        })
        if int(job.get("credits_charged") or 0) > 0:
            billing.refund_credits(job["user_id"], int(job["credits_charged"]), "job", job_id,
                                   "생성 실패 자동 환불")
        if project:
            db.update("projects", job["project_id"], {"status": "error", "updated_at": db.now_ms()})

    try:
        if not project:
            finish_error("not_found", "프로젝트를 찾을 수 없습니다.")
            return
        try:
            await asyncio.wait_for(semaphore.acquire(), timeout=settings.queue_wait)
            acquired = True
        except asyncio.TimeoutError:
            finish_error("busy", "앞선 생성이 끝나기를 기다리다 시간이 초과됐습니다.",
                         "1~2분 뒤 다시 시도해 주세요.")
            return
        db.update("jobs", job_id, {"started_at": db.now_ms()})
        base_files = [] if job["kind"] == "create" else [
            f for f in json.loads(project.get("files_json") or "[]") if isinstance(f, dict)]
        set_stage("thinking", "요구를 이해하고 화면 구조를 설계하는 중")
        prompt_text = build_prompt(user_prompt=job_prompt(job_id), files=base_files, history=None, language="ko",
                                   mode="create" if job["kind"] == "create" else "edit",
                                   project_name=project["name"])
        files, meta, used_tools, warnings = await produce(job, project, prompt_text, base_files, set_stage)
        fast_route_job = (job.get("model") or "").strip() == FAST_ROUTE
        if not files:
            finish_error("invalid_output", "모델이 완성된 코드를 내지 못했습니다.",
                         "다시 시도해 주세요. 계속되면 요청을 조금 줄여 보세요.")
            return
        set_stage("validating", "구조와 저장 방식을 검사하는 중")
        check = tools.validate_files([f for f in files if f["path"] != "src/lib/db.ts"])
        static_errors = [f"- {d.get('file') or '(공통)'}:{d.get('line') or 0} {d.get('code')} — {d.get('message')}"
                         for d in (check.get("diagnostics") or []) if d.get("severity") == "error"]
        warnings = list(dict.fromkeys(warnings + [
            f"{d.get('file') or ''}: {d.get('message')}" for d in (check.get("diagnostics") or [])
            if d.get("severity") == "warning"]))[:12]
        if static_errors:
            set_stage("fixing", "생성 코드의 문제를 고치는 중")
        title = title_from_files(files, project["name"])
        files = ensure_required_files(files)
        set_stage("compiling", "빌드 검수 중" if (job.get("model") or "") == MULTI_AGENT else "esbuild로 빌드하는 중")
        ok, info = await compile_files(project["id"], files, title, project["public_key"])
        if not ok:
            patched, changed = fix_swapped_unions(files)
            if changed:
                set_stage("fixing", "모델 응답의 유니온 표기를 바로잡는 중")
                ok2, info2 = await compile_files(project["id"], patched, title, project["public_key"])
                if ok2:
                    files, ok, info = patched, True, info2
                    print(f"[generate] swapped-union 자동 수정 {changed}개 파일로 빌드 성공", flush=True)
        repairs = 0
        if fast_route_job and not ok:
            # 빠른 라우팅은 일반 수리 모델(gpt-6.3-astra 등)을 거치지 않고 바로 muse-spark 로 승급한다.
            from . import fast_route

            error_lines = [_error_line(e) for e in (info.get("errors") or [])[:8]]
            set_stage("fixing", "muse-spark로 빌드 오류를 수정·재검증하는 중")
            promoted = await fast_route.promote_with_muse_spark(
                job, project, files, error_lines, set_stage, user_prompt=job_prompt(job_id))
            files, ok, info = promoted["files"], promoted["ok"], promoted["info"]
            route_meta = promoted.get("routing")
            if route_meta:
                meta = {**(meta or {}), "routing": route_meta}
                repairs = int((route_meta.get("muse") or {}).get("attempts") or 0)
            if ok:
                title = title_from_files(files, title)
                set_stage("compiling", "muse-spark 수정 결과를 다시 빌드하는 중")
                ok, info = await compile_files(project["id"], files, title, project["public_key"])
        while not ok and repairs < 2 and not fast_route_job:
            repairs += 1
            set_stage("fixing", "빌드 오류를 고치는 중")
            error_lines = [_error_line(e) for e in (info.get("errors") or [])[:8]]
            fixed = await repair(job, project, files, error_lines, static_errors)
            if not fixed:
                break
            files = ensure_required_files(merge_files(files, fixed, []))
            set_stage("compiling", "다시 빌드하는 중")
            ok, info = await compile_files(project["id"], files, title, project["public_key"])

        fallback_note = ""
        if not ok and not fast_route_job:
            # 생성 모델이 코드를 자꾸 깨뜨리면 다른 모델로 한 번 더 만든다(무료 중계 모델 대비).
            alt = next_model(job)
            if alt and settings.provider != "mock":
                fallback_note = f"{job.get('model') or settings.default()} → {alt}"
                job["model"] = alt
                db.update("jobs", job_id, {"model": alt})
                set_stage("thinking", f"{alt} 모델로 다시 만드는 중")
                try:
                    files, meta, used_tools, warnings = await produce(job, project, prompt_text, base_files, set_stage)
                except GenerationError as exc:
                    finish_error(exc.code, exc.message, "다른 모델로도 생성하지 못했습니다.", info.get("errors"))
                    return
                if not files:
                    finish_error("invalid_output", "모델이 완성된 코드를 내지 못했습니다.",
                                 "다시 시도해 주세요. 계속되면 요청을 조금 줄여 보세요.")
                    return
                files = ensure_required_files(files)
                title = title_from_files(files, project["name"])
                set_stage("compiling", "빌드 검수 중" if (job.get("model") or "") == MULTI_AGENT else "esbuild로 빌드하는 중")
                ok, info = await compile_files(project["id"], files, title, project["public_key"])
                repairs = 0
                while not ok and repairs < 2:
                    repairs += 1
                    set_stage("fixing", "빌드 오류를 고치는 중")
                    error_lines = [_error_line(e) for e in (info.get("errors") or [])[:8]]
                    fixed = await repair(job, project, files, error_lines, static_errors)
                    if not fixed:
                        break
                    files = ensure_required_files(merge_files(files, fixed, []))
                    set_stage("compiling", "다시 빌드하는 중")
                    ok, info = await compile_files(project["id"], files, title, project["public_key"])
        if not ok:
            finish_error("compile", "코드는 생성됐지만 빌드에 실패했습니다.",
                         "요청을 조금 바꿔 다시 시도해 주세요.", info.get("errors"), files)
            return
        title = title_from_files(files, title)
        settlement = settle_tokens(job, meta, files, prompt_text)
        with db.tx() as conn:
            db.update("projects", project["id"], {
                "files_json": json.dumps(files, ensure_ascii=False), "title": title, "status": "ready",
                "updated_at": db.now_ms()})
            number = _save_version(conn, project["id"], files, title, job_prompt(job_id),
                                   "AI 생성" if job["kind"] == "create" else "AI 수정", True)
        db.update("jobs", job_id, {
            "status": "done", "stage": "done", "detail": "완료", "finished_at": db.now_ms(),
            "result_json": json.dumps({
                "title": title, "files": len(files), "buildUrl": preview_url(project["id"], project["public_key"]),
                "versionNo": number, "ms": int((time.time() - started) * 1000), "repairs": repairs,
                "warnings": warnings, "tools": used_tools, "provider": settings.provider,
                **({"agent": meta.get("agent")} if meta.get("agent") else {}),
                **({"routing": meta.get("routing")} if meta.get("routing") else {}),
                "usage": _slim_usage(meta.get("usage") or {}), "credits": settlement,
                **({"fallback": fallback_note} if fallback_note else {}),
            }, ensure_ascii=False)[:12000],
        })
    except asyncio.CancelledError:
        db.update("jobs", job_id, {"status": "canceled", "stage": "canceled", "detail": "사용자가 취소했습니다.",
                                   "finished_at": db.now_ms()})
        if int(job.get("credits_charged") or 0) > 0:
            billing.refund_credits(job["user_id"], int(job["credits_charged"]), "job", job_id, "취소 자동 환불")
        raise
    except GenerationError as exc:
        finish_error(exc.code, exc.message)
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        finish_error("server", f"생성 중 오류가 났습니다: {exc}"[:300])
    finally:
        if acquired:
            semaphore.release()
        tasks.pop(job_id, None)


def _save_version(conn, project_id: str, files: list[dict], title: str, prompt: str, note: str,
                  build_ok: bool) -> int:
    row = conn.execute("SELECT COALESCE(MAX(version_no),0) AS n FROM project_versions WHERE project_id = ?",
                       (project_id,)).fetchone()
    number = int(row["n"] if row else 0) + 1
    payload = json.dumps(files, ensure_ascii=False)
    conn.execute(
        "INSERT INTO project_versions (id, project_id, version_no, files_json, title, prompt, note, build_ok, "
        "size_bytes, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (db.new_id("ver"), project_id, number, payload, title, (prompt or "")[:4000], note[:200],
         1 if build_ok else 0, len(payload.encode("utf-8")), db.now_ms()),
    )
    conn.execute("UPDATE projects SET current_version = ? WHERE id = ?", (number, project_id))
    return number


def job_prompt(job_id: str) -> str:
    row = db.q1("SELECT prompt FROM job_prompts WHERE job_id = ?", (job_id,))
    return (row or {}).get("prompt") or ""


def _store_prompt(job_id: str, prompt: str) -> None:
    with db.tx():
        db.insert("job_prompts", {"job_id": job_id, "prompt": prompt[:12000]})


# ── 생성기 ────────────────────────────────────────────────────────────────

async def produce(job: dict, project: dict, prompt_text: str, base_files: list[dict], set_stage):
    """provider 별로 파일과 메타를 만든다."""
    mode = "create" if job["kind"] == "create" else "edit"
    prompt = job_prompt(job["id"])
    chosen = (job.get("model") or "").strip() or settings.default()
    if settings.provider != "mock" and mode == "edit" and base_files:
        # 부분수정(기존 파일이 있는 프로젝트) — 3단 협업 대신 실제 도구를 쓰는 코딩 에이전트 루프
        # (성치 xingchiapi → jarvisai 폴백). muse-spark를 고른 수정은 가드레일을 거치는
        # muse_edit 경로를 먼저 시도하고, 실패하면 같은 에이전트로 폴백한다.
        from . import agent_edit, muse_edit  # 순환 import 방지

        if chosen == ENGINE_PUBLIC:
            # 공익 API 엔진 — 성치·개인 워커를 제외한 공익 업스트림만 쓰는 도구 호출 에이전트
            return await agent_edit.run_edit_agent(job, project, prompt_text, base_files, set_stage,
                                                   public_only=True)

        if chosen in (MUSE_MODEL, CODEX_MODEL):
            try:
                return await muse_edit.run_muse_edit(job, project, prompt_text, base_files, set_stage,
                                                     model=chosen)
            except GenerationError as muse_exc:
                print(f"[generate] {chosen} 부분수정 실패({muse_exc.code}): {muse_exc.message[:160]} "
                      "→ 부분수정 에이전트로 폴백", flush=True)
                try:
                    files, meta, used, warnings = await agent_edit.run_edit_agent(
                        job, project, prompt_text, base_files, set_stage)
                except GenerationError as agent_exc:
                    raise GenerationError(
                        agent_exc.code if agent_exc.code != "config" else muse_exc.code,
                        f"{chosen} 응답이 검증에 실패해 폴백했지만 대체 경로도 실패했습니다: "
                        f"{muse_exc.message[:160]} / {agent_exc.message[:160]}") from agent_exc
                warnings = [f"{chosen} 실패({muse_exc.code}: {muse_exc.message[:100]}) → 부분수정 에이전트로 폴백"] + list(warnings)
                if isinstance(meta, dict):
                    meta = {**meta, "muse_fallback": {"from": chosen, "code": muse_exc.code,
                                                       "reason": muse_exc.message[:200]}}
                return files, meta, used, warnings
        try:
            return await agent_edit.run_edit_agent(job, project, prompt_text, base_files, set_stage)
        except GenerationError as agent_exc:
            # 기본 에이전트가 죽었을 때만 muse-spark로 폴백 — 온라인 워커가 없으면 0초 즉시 그대로 실패.
            if muse_bridge.online_count() <= 0:
                raise
            print(f"[generate] 부분수정 에이전트 실패({agent_exc.code}): {agent_exc.message[:160]} "
                  "→ muse-spark로 폴백 시도", flush=True)
            try:
                files, meta, used, warnings = await muse_edit.run_muse_edit(
                    job, project, prompt_text, base_files, set_stage)
            except GenerationError as muse_exc:
                raise GenerationError(
                    agent_exc.code,
                    f"{agent_exc.message[:160]} / muse-spark 폴백도 실패: {muse_exc.message[:160]}") from muse_exc
            warnings = [f"부분수정 에이전트 실패({agent_exc.code}) → muse-spark로 폴백"] + list(warnings)
            if isinstance(meta, dict):
                meta = {**meta, "muse_fallback": {"to": MUSE_MODEL, "from_code": agent_exc.code}}
            return files, meta, used, warnings
    if settings.provider != "mock" and chosen == FAST_ROUTE:
        from . import fast_route  # 순환 import 방지

        return await fast_route.run_fast_route(job, project, prompt_text, base_files, set_stage)
    if settings.provider != "mock" and chosen == MULTI_AGENT:
        from . import pipeline  # 순환 import 방지

        return await pipeline.run_pipeline(job, project, prompt_text, base_files, set_stage)
    if settings.provider == "mock":
        for stage, seconds in (("thinking", settings.mock_delay), ("tools", settings.mock_delay),
                               ("parsing", settings.mock_delay), ("validating", settings.mock_delay)):
            set_stage(stage)
            if seconds:
                await asyncio.sleep(seconds)
        files = sample_app.build_files(prompt, mode, base_files)
        return files, {"title": sample_app.preview_meta(prompt)["title"]}, [], []
    return await produce_gateway(job, project, prompt_text, base_files, set_stage)


def next_model(job: dict) -> str:
    """지금 모델 다음 순서의 모델(업스트림 체인 기준). 없으면 빈 문자열."""
    chain: list[str] = []
    for upstream in settings.upstreams():
        for name in upstream.models:
            if name not in chain:
                chain.append(name)
    current = (job.get("model") or "").strip() or settings.default()
    if current == FAST_ROUTE:
        # 빠른 라우팅은 자체 체인(제미나이 1차 → 결정론적 검증 → muse-spark 직행)만 쓴다.
        # 일반 모델 체인(gpt-6.3-astra 등)으로 절대 넘어가지 않는다.
        return ""
    if current in chain:
        index = chain.index(current)
        if index + 1 < len(chain):
            return chain[index + 1]
        if current in (MUSE_MODEL, CODEX_MODEL):
            # muse-spark·codex-k12는 체인 맨 끝 — 실패하면 다른 업스트림(첫 후보)으로 폴백한다.
            return next((name for name in chain if name not in (MUSE_MODEL, CODEX_MODEL)), "")
        return ""
    return chain[0] if chain else ""


def model_allowed(name: str, user: dict | None = None) -> bool:
    """UI에서 고를 수 있는 모델인지(3단 협업 + 설정된 업스트림의 모델 목록).

    개인 전용 모델(codex-k12)은 `MB_CODEX_OWNER_EMAILS` 에 있는 계정만 고를 수 있다.
    """
    name = (name or "").strip()
    if name in (MULTI_AGENT, FAST_ROUTE):
        return settings.provider != "mock"
    if name == CODEX_MODEL and not settings.is_codex_owner((user or {}).get("email")):
        return False
    if name == ENGINE_PUBLIC:
        return True  # 공익 API 엔진(코드수정 전용 의사 모델)
    return bool(name) and any(name in up.models for up in settings.upstreams())


def _run_validator(validate, out: dict) -> tuple[bool, str]:
    """호출부 구조 검증기 실행 — bool 또는 (bool, 이유) 를 돌려준다."""
    if validate is None:
        return True, ""
    try:
        verdict = validate(out)
    except Exception as exc:  # noqa: BLE001 - 검증기 자체 예외는 실패로 본다
        return False, f"검증기 오류: {type(exc).__name__}"
    if isinstance(verdict, tuple):
        return bool(verdict[0]), str(verdict[1] if len(verdict) > 1 else "")
    return bool(verdict), ""


async def call_model(prompt_text: str, tool_defs: list[dict] | None = None,
                     items: list[dict] | None = None, model: str | None = None,
                     models: list[str] | None = None, timeout: float | None = None,
                     validate=None, instructions: str | None = None,
                     attempts: list[tuple] | None = None) -> dict:
    """설정된 업스트림을 차례로 시도한다 — 1번(xinjianya chat) → 2번(jarvis responses).

    `model` 을 지정하면 그 모델을 먼저 시도하고, 실패하면 기본 체인으로 넘어간다.
    성공한 응답은 언제나 Responses API 모양(output_text/output[])으로 돌려준다.
    `validate` 를 주면 응답이 구조 검증을 통과할 때만 채택한다 — muse-spark 같은 웹 모델이
    잡담·깨진 코드 같은 "이상한 말"을 내면 실패 처리하고 다음 후보 업스트림으로 넘어간다.
    `attempts` 를 직접 주면((Upstream, 모델) 목록) 그 순서만 시도한다 — 빠른 라우팅의
    sub2api-lite/lite-2 라운드로빈 풀링에 쓴다.
    """
    if attempts is None:
        if models:
            # 단계별 모델 목록이 주어지면 그 순서만 쓴다(3단 협업의 역할별 폴백).
            pairs = [(up, name) for up in settings.upstreams() for name in up.models]
            attempts = [(up, name) for name in models for up, known in pairs if known == name]
        else:
            attempts = settings.ordered_models((model or "").strip() or settings.default())
    attempts = list(attempts or [])
    if not attempts:
        raise GenerationError("config", "생성 모델 키가 서버에 설정되지 않았습니다.", 500)
    last_error: GenerationError | None = None
    for index, (upstream, model) in enumerate(attempts):
        final = index == len(attempts) - 1
        if upstream.mode == "muse" and muse_bridge.online_count(model) <= 0:
            # 내장 워커 브리지: 이 모델을 서빙하는 온라인 워커가 0명이면 기다리지 않고 0초 만에 건너뛴다.
            print(f"[generate] {model} 워커 0명 → 즉시 건너뜀", flush=True)
            last_error = GenerationError("muse_offline", f"{model} 워커가 연결되어 있지 않습니다.")
            if final:
                raise last_error
            continue
        try:
            extra = {"instructions": instructions} if instructions is not None else {}
            if upstream.mode == "muse":
                out = await _post_muse(upstream, model, prompt_text, items, timeout, **extra)
            elif upstream.mode == "chat":
                out = await _post_chat(upstream, model, prompt_text, tool_defs, items, timeout, **extra)
            else:
                out = await _post_responses(upstream, model, prompt_text, tool_defs, items, timeout, **extra)
        except GenerationError as exc:
            last_error = exc
            print(f"[generate] {upstream.mode} {model} 실패({exc.code}): {exc.message[:160]}", flush=True)
            if final:
                raise
            continue
        text_out = text_of(out).strip()
        calls = function_calls(out)
        if text_out or calls:
            ok, reason = _run_validator(validate, out)
            if ok:
                if isinstance(out, dict):
                    out["_model"] = model
                    out["_upstream"] = getattr(upstream, "url", "")
                return out
            # 구조 검증 실패 — 이상한 응답은 채택하지 않고 다음 업스트림으로 폴백한다.
            print(f"[generate] {upstream.mode} {model} 응답 검증 실패({reason or '구조 오류'}) → 다음 후보", flush=True)
            last_error = GenerationError("invalid_output", f"모델 응답이 형식에 맞지 않습니다({reason or '구조 오류'}).")
            if final:
                raise last_error
            continue
        print(f"[generate] {upstream.mode} {model} 빈 응답", flush=True)
        last_error = GenerationError("upstream", "모델이 빈 응답을 보냈습니다.")
        if final:
            if validate is not None:
                raise GenerationError("invalid_output", "모델 응답이 비어 있어 형식 검증을 통과하지 못했습니다.")
            if isinstance(out, dict):
                out["_model"] = model
            return out
    raise last_error or GenerationError("upstream", "모델이 응답하지 않았습니다.")


def _responses_body(model: str, prompt_text: str, tool_defs: list[dict] | None,
                    items: list[dict] | None, reasoning: str | None = None,
                    instructions: str | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": model,
        "instructions": instructions or SYSTEM,
        "input": items if items is not None else prompt_text,
        "timeout": max(60, int(settings.generation_timeout - 20)),
    }
    if tool_defs:
        body.update({"tools": tool_defs, "tool_choice": "auto", "parallel_tool_calls": False})
    effort = settings.reasoning_effort if reasoning is None else reasoning
    if effort:
        body["reasoning"] = {"effort": effort}
    return body


def response_effort(upstream) -> str:
    """Responses 업스트림에 실어 보낼 추론 강도 — 업스트림별 설정이 우선, 없으면 전역 값."""
    return (getattr(upstream, "reasoning", "") or settings.reasoning_effort or "").strip()


async def _post_responses(upstream, model: str, prompt_text: str, tool_defs: list[dict] | None,
                          items: list[dict] | None, timeout: float | None = None,
                          instructions: str | None = None) -> dict:
    """Responses API 업스트림(`jarvisai.to`·`openminds.one`·성치 등) — httpx 로 SSE 스트리밍 호출.

    jarvisai.to 는 stream=true 만 받으므로 조각을 합친 뒤 Responses API 모양으로 돌려준다.
    추론 강도는 업스트림별 설정(Upstream.reasoning)을 쓴다 — 무료 중계는 max 면 10분 넘게 걸린다.
    성치처럼 클라이언트를 구분하는 곳은 Upstream.headers(Codex UA·originator)를 함께 보낸다.
    """
    effort = response_effort(upstream)
    body = _responses_body(model, prompt_text, tool_defs, items, reasoning=effort, instructions=instructions)
    body["stream"] = True
    url = llm_chat.responses_endpoint(upstream.url)
    headers = {"Content-Type": "application/json",
               "Accept": "text/event-stream", **{k: v for k, v in (upstream.headers or ())}}
    if upstream.key:
        # 키리스 업스트림(ow.moonnote.top 등)은 Authorization 헤더를 보내지 않는다.
        headers["Authorization"] = f"Bearer {upstream.key}"
    parts: list[str] = []
    calls: dict[str, dict] = {}
    final: dict = {}
    try:
        limit = float(timeout or settings.generation_timeout)
        async with httpx.AsyncClient(timeout=httpx.Timeout(limit, connect=15)) as client:
            async with client.stream("POST", url, json=body, headers=headers) as response:
                if response.status_code == 429:
                    raise GenerationError("busy", "지금 생성 요청이 몰려 있습니다. 잠시 뒤 다시 시도해 주세요.", 429)
                if response.status_code >= 400:
                    raw = (await response.aread()).decode("utf-8", "replace")
                    print(f"[generate] responses upstream {response.status_code} ({model}): {raw[:300]}", flush=True)
                    raise GenerationError("upstream", f"모델이 응답하지 않았습니다({response.status_code}).")
                event_name = ""
                async for line in response.aiter_lines():
                    line = (line or "").strip()
                    if line.startswith("event:"):
                        event_name = line[6:].strip()
                        continue
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if not payload or payload == "[DONE]":
                        continue
                    try:
                        event = json.loads(payload)
                    except ValueError:
                        continue
                    if not isinstance(event, dict):
                        continue
                    # jarvisai.to 는 event: 줄로 종류를 알려 준다(데이터에 type 이 없는 이벤트도 있다).
                    kind = event_name or str(event.get("type") or "")
                    if kind.endswith("output_text.delta") or kind == "text_delta":
                        delta = event.get("delta")
                        if isinstance(delta, str):
                            parts.append(delta)
                    elif kind.endswith("function_call_arguments.delta"):
                        item_id = str(event.get("item_id") or event.get("call_id") or "")
                        if item_id:
                            calls.setdefault(item_id, {"arguments": ""})["arguments"] += str(event.get("delta") or "")
                    elif kind.endswith("output_item.added") or kind.endswith("output_item.done"):
                        item = event.get("item") or {}
                        if isinstance(item, dict) and item.get("type") == "function_call":
                            key = str(item.get("call_id") or item.get("id") or "")
                            slot = calls.setdefault(key, {"arguments": ""})
                            slot.update({"type": "function_call", "call_id": item.get("call_id") or item.get("id"),
                                         "name": item.get("name") or slot.get("name") or ""})
                            if isinstance(item.get("arguments"), str) and item["arguments"]:
                                slot["arguments"] = item["arguments"]
                    elif kind == "response.completed":
                        final = event.get("response") or {}
                        break
                    elif kind in ("response.failed", "response.error", "error"):
                        detail = event.get("response") or event.get("error") or {}
                        message = ""
                        if isinstance(detail, dict):
                            message = str((detail.get("error") or {}).get("message") or detail.get("message") or "")
                        raise GenerationError("upstream", f"모델이 응답을 끝내지 못했습니다. {message}"[:200])
    except GenerationError:
        raise
    except httpx.TimeoutException as exc:
        raise GenerationError("upstream_timeout", "모델 응답이 제한 시간을 넘겼습니다.") from exc
    except httpx.RequestError as exc:
        raise GenerationError("upstream", f"모델 서버에 연결하지 못했습니다: {exc}") from exc

    if isinstance(final, dict) and (final.get("output") or final.get("output_text")):
        return final
    out: dict = {"output_text": "".join(parts)}
    if calls:
        out["output"] = [{"type": "function_call", "call_id": call.get("call_id") or key,
                          "name": call.get("name") or "", "arguments": call.get("arguments") or "{}"}
                         for key, call in calls.items()]
    return out


def _muse_prompt(prompt_text: str, items: list[dict] | None) -> str:
    """muse 워커에는 도구를 넘기지 않는다 — 도구 재시도(items)가 있으면 한 텍스트로 이어 붙인다."""
    if not items:
        return prompt_text
    parts = [prompt_text]
    for item in items:
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if kind == "function_call":
            parts.append(f"\n[도구 호출] {item.get('name')} {item.get('arguments')}")
        elif kind == "function_call_output":
            parts.append(f"\n[도구 결과] {str(item.get('output') or '')[:6000]}")
        elif kind == "message":
            for part in item.get("content") or []:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    parts.append(part["text"])
    return "\n".join(parts)


async def _post_muse(upstream, model: str, prompt_text: str, items: list[dict] | None,
                     timeout: float | None = None, instructions: str | None = None) -> dict:
    """내장 muse-spark 워커 브리지 호출 — Muse 샌드박스 워커가 GET 롱폴로 받아 응답한다.

    온라인 워커가 없으면 await 없이 즉시 실패한다(일반 파이프라인 지연 0).
    """
    if upstream.mode == "muse" and muse_bridge.online_count(model) <= 0:
        raise GenerationError("muse_offline", f"{model} 워커가 연결되어 있지 않습니다.")
    limit = float(timeout or getattr(settings, "muse_bridge_timeout", 0) or 300)
    try:
        result = await muse_bridge.manager.chat(
            _muse_prompt(prompt_text, items), instructions=instructions or SYSTEM,
            timeout=limit, model=model)
    except muse_bridge.MuseBridgeError as exc:
        code = "upstream_timeout" if exc.code == "muse_timeout" else "upstream"
        raise GenerationError(code, exc.message) from exc
    raw_text = str(result.get("text") or "")
    # 이상한 말 방어: 제로폭 제거·잡담 잘라내기·코드펜스→<file> 블록 표준화를 여기서 한 번 거친다.
    text = muse_guard.normalize_code_response(raw_text)
    guard = {"worker": result.get("worker"), "chars_raw": len(raw_text), "chars_clean": len(text),
             "chatter_removed": bool(raw_text) and text != muse_guard.clean_text(raw_text)}
    return {"output_text": text, "usage": result.get("usage") or {},
            "output": [{"type": "message", "role": "assistant",
                        "content": [{"type": "output_text", "text": text}]}],
            "_model": model, "_muse": guard}


async def _post_chat(upstream, model: str, prompt_text: str, tool_defs: list[dict] | None,
                     items: list[dict] | None, timeout: float | None = None,
                     instructions: str | None = None) -> dict:
    """Chat Completions 업스트림(`new.xinjianya.top` 등) — curl_cffi 로 Cloudflare 통과.

    경로는 항상 `/v1/chat/completions` 하나만 쓴다(업스트림 운영자 공지: 다른 경로 호출은 IP 차단).
    """
    url = llm_chat.chat_endpoint(upstream.url)
    effort = upstream.reasoning or ("low" if "moonshotai/" in model else "")
    body = llm_chat.build_chat_body(
        model=model, instructions=instructions or SYSTEM,
        input_value=items if items is not None else prompt_text,
        tool_defs=tool_defs, max_tokens=settings.gateway_max_tokens, reasoning_effort=effort)

    async def _send(payload: dict) -> tuple[int, str]:
        try:
            return await llm_chat.post_chat(url, payload, api_key=upstream.key,
                                            timeout=float(timeout or settings.generation_timeout))
        except Exception as exc:  # noqa: BLE001 - curl_cffi·httpx 예외를 한 곳에서 매핑
            name = type(exc).__name__.lower()
            if "timeout" in name or "timeout" in str(exc).lower():
                raise GenerationError("upstream_timeout", "모델 응답이 제한 시간을 넘겼습니다.") from exc
            raise GenerationError("upstream", f"모델 서버에 연결하지 못했습니다: {exc}") from exc

    status, text = await _send(body)
    if status == 400 and body.get("tools"):
        # 도구(tools)를 모르는 모델·게이트웨이 — 도구 없이 한 번만 다시 시도한다.
        print(f"[generate] chat 400 with tools ({model}), retrying without: {text[:200]}", flush=True)
        status, text = await _send(llm_chat.strip_tools(body))
    if status == 429:
        raise GenerationError("busy", "지금 생성 요청이 몰려 있습니다. 잠시 뒤 다시 시도해 주세요.", 429)
    if status >= 400:
        print(f"[generate] chat upstream {status} ({model}): {text[:300]}", flush=True)
        raise GenerationError("upstream", f"모델이 응답하지 않았습니다({status}).")
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise GenerationError("upstream", "모델 응답을 해석하지 못했습니다.") from exc
    return llm_chat.chat_to_responses(data if isinstance(data, dict) else {})


def text_of(payload: dict) -> str:
    if isinstance(payload.get("output_text"), str) and payload["output_text"].strip():
        return payload["output_text"]
    chunks = []
    for item in payload.get("output") or []:
        if isinstance(item, dict):
            for part in item.get("content") or []:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    chunks.append(part["text"])
    return "\n".join(chunks).strip()


def function_calls(payload: dict) -> list[dict]:
    return [it for it in (payload.get("output") or [])
            if isinstance(it, dict) and it.get("type") == "function_call" and it.get("name")]


def _gateway_validator(out: dict) -> tuple[bool, str]:
    """직접 생성 경로 응답 검증 — 파일 블록이 하나도 없으면 이상한 응답으로 본다."""
    files, _deletes = parse_output(text_of(out))
    return muse_guard.validate_file_list(files)


def _repair_validator(out: dict) -> tuple[bool, str]:
    """빌드 오류 수리 응답 검증 — CSS 등 비코드 파일만 고친 경우도 허용한다."""
    files, _deletes = parse_output(text_of(out))
    return muse_guard.validate_file_list(files, require_tsx=False)


async def produce_gateway(job: dict, project: dict, prompt_text: str, base_files: list[dict], set_stage):
    used: list[dict] = []
    today = await tools.call("kst_now", {})
    if today.get("ok"):
        prompt_text += (f"\n\n[오늘] {today['iso']} ({today.get('weekdayKr', '')}). "
                        "시드 데이터 날짜는 이 값을 기준으로 만드세요.")
    set_stage("thinking")
    names = ("lookup_docs", "web_fetch", "calc") if job["kind"] == "create" else (
        "lookup_docs", "web_fetch", "calc", "app_db_schema")
    defs = tools.tool_defs(list(names))
    model = (job.get("model") or "").strip() or settings.default()
    payload = await call_model(prompt_text, tool_defs=defs, model=model, validate=_gateway_validator)
    calls = function_calls(payload)
    if calls and "<file path=" not in text_of(payload):
        set_stage("tools", "도구로 자료를 확인하는 중")
        items: list[dict] = [{"type": "message", "role": "user",
                              "content": [{"type": "input_text", "text": prompt_text}]}]
        for call in calls[:2]:
            name = str(call.get("name") or "")
            raw_args = call.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except (ValueError, TypeError):
                args = {}
            if name == "app_db_schema" and not args.get("app_id"):
                args["app_id"] = project["id"]
            result = await tools.call(name, args)
            used.append({"name": name, "ok": bool(result.get("ok")), "ms": result.get("ms")})
            call_id = str(call.get("call_id") or db.new_id("call"))
            items += [{"type": "function_call", "call_id": call_id, "name": name,
                       "arguments": raw_args if isinstance(raw_args, str) else json.dumps(raw_args)},
                      {"type": "function_call_output", "call_id": call_id,
                       "output": json.dumps(result, ensure_ascii=False)[:6000]}]
        set_stage("thinking", "도구 결과를 반영해 코드를 작성하는 중")
        payload = await call_model(prompt_text, tool_defs=defs, items=items, model=model,
                                   validate=_gateway_validator)
        if not text_of(payload).strip() and function_calls(payload):
            payload = await call_model(prompt_text, model=model, validate=_gateway_validator)

    set_stage("parsing", "코드를 파일로 정리하는 중")
    raw = muse_guard.normalize_code_response(text_of(payload))
    files, deletes = parse_output(raw)
    if job["kind"] == "edit" and files:
        files = merge_files(base_files, files, deletes)
    title = title_from_files(files, project["name"])
    return files, {"title": title, "usage": payload.get("usage") or {}}, used, []


# 일부 무료 중계 모델은 "X | null" 을 "X null |" 로 뒤집어 보낸다(실측 40/40).
# 빌드가 깨졌을 때만 이 뒤집힘을 되돌려 한 번 더 컴파일해 본다.
_SWAPPED_UNION = re.compile(r"([A-Za-z_$][\w$.\[\]]*)\s+null\s*\|")


def fix_swapped_unions(files: list[dict]) -> tuple[list[dict], int]:
    fixed = 0
    out: list[dict] = []
    for item in files:
        content = item.get("content") or ""
        if not isinstance(content, str) or "null" not in content:
            out.append(item)
            continue
        new = _SWAPPED_UNION.sub(r"\1 | null", content)
        if new != content:
            fixed += 1
        out.append({**item, "content": new})
    return out, fixed


def _error_line(item: Any) -> str:
    """컴파일 오류 항목(dict 또는 str)을 프롬프트용 한 줄로 만든다."""
    if isinstance(item, dict):
        where = f"{item.get('file') or ''}:{item.get('line') or ''}".strip(":")
        text = item.get("text") or item.get("message") or ""
        return f"- {where} {text}".strip()
    return str(item)


async def repair(job: dict, project: dict, files: list[dict], errors: list, static_errors: list) -> list[dict]:
    if settings.provider == "mock":
        return []
    errors = [_error_line(e) for e in (errors or [])]
    static_errors = [_error_line(e) for e in (static_errors or [])]
    try:
        body = ("[컴파일 오류]\n" + "\n".join(errors) +
                ("\n\n[정적 검사 문제]\n" + "\n".join(static_errors) if static_errors else "") +
                "\n\n아래 프로젝트가 esbuild에서 위 오류로 빌드되지 않습니다. 오류를 고친 파일만 전체 내용으로 출력하세요. "
                "`src/lib/db.ts`는 서버가 관리하므로 고치지 마세요.\n\n" +
                "\n\n".join(f'<file path="{f["path"]}">\n{f["content"][:24000]}\n</file>'
                           for f in files if f["path"] != "src/lib/db.ts") +
                "\n\n수정한 파일만 <file> 블록으로 출력하고 설명은 쓰지 마세요.")
        repair_model = (job.get("model") or "").strip()
        if repair_model == MULTI_AGENT:
            from . import pipeline

            repair_model = pipeline.pick(pipeline.ARCHITECT_MODELS)
        payload = await call_model(body, model=repair_model or None, validate=_repair_validator)
        changed, deletes = parse_output(muse_guard.normalize_code_response(text_of(payload)))
        return merge_files(files, changed, deletes) if changed else []
    except GenerationError:
        return []


def active_job(project_id: str) -> dict | None:
    row = db.q1("SELECT * FROM jobs WHERE project_id = ? AND status IN ('queued','running') "
                "ORDER BY created_at DESC LIMIT 1", (project_id,))
    return job_out(row) if row else None


def job_out(row: dict) -> dict:
    now = db.now_ms()
    out = {"id": row["id"], "projectId": row.get("project_id"), "kind": row["kind"], "status": row["status"],
           "stage": row["stage"], "detail": row.get("detail"), "progress": PROGRESS.get(row["stage"], 0),
           "elapsed": max(0, int((now - int(row["created_at"])) / 1000)),
           "createdAt": int(row["created_at"]), "credits": int(row.get("credits_charged") or 0)}
    for key in ("result_json", "error_json", "usage_json"):
        if row.get(key):
            try:
                out[key.replace("_json", "")] = json.loads(row[key])
            except (TypeError, json.JSONDecodeError):
                pass
    return out


# ── HTTP ─────────────────────────────────────────────────────────────────

@jobs_router.get("/{job_id}")
def get_job(job_id: str, request: Request):
    user = deps.require_user(request)
    row = db.q1("SELECT * FROM jobs WHERE id = ?", (job_id,))
    if not row or (row["user_id"] != user["id"] and user.get("role") != "admin"):
        return http.error(404, "not_found", "작업을 찾을 수 없습니다.")
    return job_out(row)


@jobs_router.get("/{job_id}/events")
async def job_events(job_id: str, request: Request):
    user = deps.require_user(request)
    row = db.q1("SELECT * FROM jobs WHERE id = ?", (job_id,))
    if not row or (row["user_id"] != user["id"] and user.get("role") != "admin"):
        return http.error(404, "not_found", "작업을 찾을 수 없습니다.")

    async def stream():
        deadline, last = time.time() + 900, None
        while time.time() < deadline:
            current = db.q1("SELECT * FROM jobs WHERE id = ?", (job_id,))
            if not current:
                yield "event: error\ndata: {\"error\":\"not_found\"}\n\n"
                return
            payload = job_out(current)
            if payload != last:
                yield f"event: progress\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
                last = payload
            if current["status"] in ("done", "error", "canceled"):
                return
            await asyncio.sleep(0.6)
            if int(time.time()) % 15 == 0:
                yield ": ping\n\n"
        yield "event: error\ndata: {\"error\":\"timeout\"}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no",
                                      "Connection": "keep-alive"})


@jobs_router.post("/{job_id}/cancel")
def cancel_job(job_id: str, request: Request):
    user = deps.require_user(request)
    if problem := deps.csrf_problem(request):
        return problem
    row = db.q1("SELECT * FROM jobs WHERE id = ?", (job_id,))
    if not row or row["user_id"] != user["id"]:
        return http.error(404, "not_found", "작업을 찾을 수 없습니다.")
    if row["status"] not in ("queued", "running"):
        return http.error(409, "not_running", "이미 끝난 작업입니다.")
    task = tasks.get(job_id)
    db.update("jobs", job_id, {"status": "canceled", "stage": "canceled", "detail": "사용자가 취소했습니다.",
                               "finished_at": db.now_ms()})
    if int(row.get("credits_charged") or 0) > 0:
        billing.refund_credits(row["user_id"], int(row["credits_charged"]), "job", job_id, "취소 자동 환불")
    if task:
        task.cancel()
    return {"ok": True, "jobId": job_id, "status": "canceled"}


def cleanup_jobs() -> None:
    cutoff = db.now_ms() - JOB_TTL_MS
    db.x("DELETE FROM job_prompts WHERE job_id IN (SELECT id FROM jobs WHERE created_at < ?)", (cutoff,))
    db.x("DELETE FROM jobs WHERE created_at < ? AND status IN ('done','error','canceled')", (cutoff,))
