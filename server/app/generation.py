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

from . import billing, db, deps, http, llm_chat, tools
from .config import ROOT, settings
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

def create_job(project_id: str, user: dict[str, Any], kind: str, prompt: str, request_ip: str = "") -> dict:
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
    charged, balance = billing.charge_credits(user["id"], 1, "generation", "project", project_id,
                                              "앱 생성" if kind == "create" else "AI 수정")
    if not charged:
        return {"ok": False, "status": 402, "code": "insufficient_credits",
                "message": "크레딧이 부족합니다.", "required": 1, "balance": balance,
                "hint": "요금제를 올리거나 크레딧을 충전해 주세요."}
    job_id = db.new_id("job")
    try:
        with db.tx():
            db.insert("jobs", {
                "id": job_id, "project_id": project_id, "user_id": user["id"], "kind": kind,
                "status": "queued", "stage": "queued", "detail": STAGE_TEXT["queued"],
                "credits_charged": 1, "provider": settings.provider, "created_at": db.now_ms(),
            })
            db.insert("job_prompts", {"job_id": job_id, "prompt": (prompt or "")[:12000]})
            db.audit(user["id"], "job.create", "job", job_id, request_ip, {"kind": kind})
    except Exception:
        billing.refund_credits(user["id"], 1, "project", project_id, "생성 시작 실패")
        raise
    tasks[job_id] = asyncio.create_task(run_job(job_id))
    return {"ok": True, "jobId": job_id, "credits": balance}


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
        set_stage("compiling", "esbuild로 빌드하는 중")
        ok, info = await compile_files(project["id"], files, title, project["public_key"])
        repairs = 0
        while not ok and repairs < 1:
            repairs += 1
            set_stage("fixing", "빌드 오류를 고치는 중")
            error_lines = [f"- {e.get('file') or ''}:{e.get('line') or ''} {e.get('text')}" for e in
                           (info.get("errors") or [])[:8]]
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
                "usage": meta.get("usage") or {},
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
    if settings.provider == "mock":
        for stage, seconds in (("thinking", settings.mock_delay), ("tools", settings.mock_delay),
                               ("parsing", settings.mock_delay), ("validating", settings.mock_delay)):
            set_stage(stage)
            if seconds:
                await asyncio.sleep(seconds)
        files = sample_app.build_files(prompt, mode, base_files)
        return files, {"title": sample_app.preview_meta(prompt)["title"]}, [], []
    return await produce_gateway(job, project, prompt_text, base_files, set_stage)


async def call_model(prompt_text: str, tool_defs: list[dict] | None = None,
                     items: list[dict] | None = None) -> dict:
    if not settings.gateway_key:
        raise GenerationError("config", "생성 모델 키가 서버에 설정되지 않았습니다.", 500)
    if settings.resolved_gateway_mode() == "chat":
        return await _call_chat_model(prompt_text, tool_defs, items)
    body: dict[str, Any] = {
        "model": settings.model,
        "instructions": SYSTEM,
        "input": items if items is not None else prompt_text,
        "timeout": max(60, int(settings.generation_timeout - 20)),
    }
    if tool_defs:
        body.update({"tools": tool_defs, "tool_choice": "auto", "parallel_tool_calls": False})
    if settings.reasoning_effort:
        body["reasoning"] = {"effort": settings.reasoning_effort}
    headers = {"Authorization": f"Bearer {settings.gateway_key}", "Content-Type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(settings.generation_timeout, connect=15)) as client:
            response = await client.post(settings.gateway_url, json=body, headers=headers)
    except httpx.TimeoutException as exc:
        raise GenerationError("upstream_timeout", "모델 응답이 제한 시간을 넘겼습니다.") from exc
    except httpx.RequestError as exc:
        raise GenerationError("upstream", f"모델 서버에 연결하지 못했습니다: {exc}") from exc
    if response.status_code == 429:
        raise GenerationError("busy", "지금 생성 요청이 몰려 있습니다. 잠시 뒤 다시 시도해 주세요.", 429)
    if response.status_code >= 400:
        print(f"[generate] upstream {response.status_code}: {response.text[:300]}", flush=True)
        raise GenerationError("upstream", f"모델이 응답하지 않았습니다({response.status_code}).")
    try:
        data = response.json()
    except ValueError as exc:
        raise GenerationError("upstream", "모델 응답을 해석하지 못했습니다.") from exc
    return data if isinstance(data, dict) else {}


async def _call_chat_model(prompt_text: str, tool_defs: list[dict] | None,
                           items: list[dict] | None) -> dict:
    """Chat Completions 업스트림(`new.xinjianya.top` 등) 호출 — curl_cffi 로 Cloudflare 통과.

    경로는 항상 `/v1/chat/completions` 하나만 쓴다(업스트림 운영자 공지: 다른 경로 호출은 IP 차단).
    """
    url = llm_chat.chat_endpoint(settings.gateway_url)

    async def _post(payload: dict) -> tuple[int, str]:
        try:
            return await llm_chat.post_chat(url, payload, api_key=settings.gateway_key,
                                            timeout=settings.generation_timeout)
        except Exception as exc:  # noqa: BLE001 - curl_cffi·httpx 예외를 한 곳에서 매핑
            name = type(exc).__name__.lower()
            if "timeout" in name or "timeout" in str(exc).lower():
                raise GenerationError("upstream_timeout", "모델 응답이 제한 시간을 넘겼습니다.") from exc
            raise GenerationError("upstream", f"모델 서버에 연결하지 못했습니다: {exc}") from exc

    last_status, last_text = 0, ""
    chain = settings.model_chain() or [settings.model]
    for index, model in enumerate(chain):
        body = llm_chat.build_chat_body(
            model=model, instructions=SYSTEM,
            input_value=items if items is not None else prompt_text,
            tool_defs=tool_defs, max_tokens=settings.gateway_max_tokens)
        status, text = await _post(body)
        if status == 400 and body.get("tools"):
            # 도구(tools)를 모르는 모델·게이트웨이 — 도구 없이 한 번만 다시 시도한다.
            print(f"[generate] chat 400 with tools ({model}), retrying without: {text[:200]}", flush=True)
            status, text = await _post(llm_chat.strip_tools(body))
        if status < 400:
            try:
                data = json.loads(text)
            except ValueError as exc:
                raise GenerationError("upstream", "모델 응답을 해석하지 못했습니다.") from exc
            out = llm_chat.chat_to_responses(data if isinstance(data, dict) else {})
            if text_of(out).strip() or function_calls(out) or index == len(chain) - 1:
                return out
            last_status, last_text = status, "empty response"
        else:
            last_status, last_text = status, text
        print(f"[generate] chat upstream {status} ({model}): {text[:300]}", flush=True)
    if last_status == 429:
        raise GenerationError("busy", "지금 생성 요청이 몰려 있습니다. 잠시 뒤 다시 시도해 주세요.", 429)
    raise GenerationError("upstream", f"모델이 응답하지 않았습니다({last_status}). {last_text[:120]}")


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
    payload = await call_model(prompt_text, tool_defs=defs)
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
        payload = await call_model(prompt_text, tool_defs=defs, items=items)
        if not text_of(payload).strip() and function_calls(payload):
            payload = await call_model(prompt_text)

    set_stage("parsing", "코드를 파일로 정리하는 중")
    raw = text_of(payload)
    files, deletes = parse_output(raw)
    if job["kind"] == "edit" and files:
        files = merge_files(base_files, files, deletes)
    title = title_from_files(files, project["name"])
    return files, {"title": title, "usage": payload.get("usage") or {}}, used, []


async def repair(job: dict, project: dict, files: list[dict], errors: list[str],
                 static_errors: list[str]) -> list[dict]:
    if settings.provider == "mock":
        return []
    try:
        body = ("[컴파일 오류]\n" + "\n".join(errors) +
                ("\n\n[정적 검사 문제]\n" + "\n".join(static_errors) if static_errors else "") +
                "\n\n아래 프로젝트가 esbuild에서 위 오류로 빌드되지 않습니다. 오류를 고친 파일만 전체 내용으로 출력하세요. "
                "`src/lib/db.ts`는 서버가 관리하므로 고치지 마세요.\n\n" +
                "\n\n".join(f'<file path="{f["path"]}">\n{f["content"][:24000]}\n</file>'
                           for f in files if f["path"] != "src/lib/db.ts") +
                "\n\n수정한 파일만 <file> 블록으로 출력하고 설명은 쓰지 마세요.")
        payload = await call_model(body)
        changed, deletes = parse_output(text_of(payload))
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
