"""Moon Builder Cloud — 결정론적 검증(JSX 파싱 · import · esbuild · 렌더/런타임).

AI 모델에게 "괜찮은가?"를 묻지 않고, 생성된 React/TSX 파일을 직접 검사한다.

  1. 정적 검사(`tools.validate_files`) — 금지 import·브라우저 저장소·App.tsx 누락 등
  2. JSX/TSX 문법 파싱(`server/jsx_check.mjs`) — 번들에 들어가지 않는 파일까지 전부
  3. 상대 import 해석 — 없는 로컬 파일을 import 하면 오류
  4. esbuild 번들(`generation.compile_files` 임시 스크래치) — 실제 컴파일 오류
     · 무료 중계 모델 특유의 `X | null` → `X null |` 뒤집힘은 한 번 결정론적으로 바로잡아 재시도
  5. 렌더/런타임 스모크(`server/render_check.mjs`) — ReactDOMServer 로 App.tsx 를 한 번 렌더해
     미정의 컴포넌트·잘못된 훅 호출·렌더 중 예외를 잡는다

결과는 `(report, files)` 로 돌려준다. report["ok"] 이 True 일 때만 다음 단계로 넘어간다.
"""
from __future__ import annotations

import asyncio
import json
import os
import posixpath
import re
import shutil
import signal
import time
from typing import Any

from . import tools
from .config import ROOT, settings

JSX_SCRIPT = ROOT / "server" / "jsx_check.mjs"
RENDER_SCRIPT = ROOT / "server" / "render_check.mjs"

_IMPORT_PATTERNS = (
    # 줄 첫머리의 실제 import/export 문만 본다(주석 안의 예시 import 문자열을 오탐하지 않도록).
    re.compile(r"""(?:^|\n)[ \t]*import\s+(?:type\s+)?(?:[^'";]*?\s+from\s+)?['"](?P<spec>\.\.?/[^'"]+)['"]""", re.S),
    re.compile(r"""(?:^|\n)[ \t]*export\s+(?:type\s+)?(?:\*|\{[^}]*\})\s+from\s+['"](?P<spec>\.\.?/[^'"]+)['"]""", re.S),
)
_LOCAL_EXTS = (".ts", ".tsx", ".js", ".jsx", ".css", ".json")


def _runtime_env(*, node_path: bool = False) -> dict[str, str]:
    env = {**os.environ,
           "MB_RUNTIME": str(settings.runtime_dir),
           "MOON_RUNTIME": str(settings.runtime_dir)}
    if node_path:
        mods = str(settings.runtime_dir / "node_modules")
        env["NODE_PATH"] = mods + (os.pathsep + env["NODE_PATH"] if env.get("NODE_PATH") else "")
    return env


async def _run_node(args: list[str], *, stdin: bytes | None = None, timeout: float = 30.0,
                    node_path: bool = False) -> tuple[int, str, str]:
    """Node 보조 스크립트를 실행하고 (exit_code, stdout, stderr) 를 돌려준다."""
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(
            settings.node_bin, *args,
            stdin=asyncio.subprocess.PIPE if stdin is not None else None,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env=_runtime_env(node_path=node_path), start_new_session=True,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(input=stdin), timeout=timeout)
        return (proc.returncode if proc.returncode is not None else -1,
                (stdout or b"").decode("utf-8", "replace"),
                (stderr or b"").decode("utf-8", "replace"))
    except FileNotFoundError:
        return -2, "", f"Node 런타임을 찾지 못했습니다: {settings.node_bin}"
    except asyncio.TimeoutError:
        if proc is not None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                await proc.wait()
            except (ProcessLookupError, PermissionError):
                pass
        return -3, "", f"검사가 {int(timeout)}초를 넘겼습니다."
    except Exception as exc:  # noqa: BLE001
        return -4, "", f"검사 실행 오류: {type(exc).__name__}: {exc}"


def _last_json(stdout: str) -> dict:
    for line in reversed((stdout or "").strip().splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            data = json.loads(line)
            if isinstance(data, dict):
                return data
        except ValueError:
            continue
    return {}


async def jsx_parse_check(files: list[dict]) -> dict[str, Any]:
    """모든 .tsx/.ts/.jsx/.js 파일을 esbuild transform 으로 파싱해 문법 오류를 찾는다."""
    payload = [{"path": f["path"], "content": f["content"]} for f in files
               if isinstance(f, dict) and isinstance(f.get("content"), str)
               and str(f.get("path") or "").endswith((".tsx", ".ts", ".jsx", ".js"))]
    if not payload:
        return {"ok": True, "errors": []}
    started = time.time()
    code, stdout, stderr = await _run_node([str(JSX_SCRIPT)], stdin=json.dumps(payload).encode("utf-8"),
                                           timeout=30.0)
    data = _last_json(stdout)
    if not data:
        text = (stderr or stdout or "JSX 검사 결과를 해석하지 못했습니다.").strip()[:300]
        return {"ok": False, "ms": int((time.time() - started) * 1000),
                "errors": [{"file": "", "line": None, "text": text}]}
    errors = []
    for item in data.get("errors") or []:
        if not isinstance(item, dict):
            continue
        errors.append({"file": str(item.get("file") or ""), "line": item.get("line"),
                       "column": item.get("column"), "text": str(item.get("text") or "JSX 문법 오류")})
    ok = bool(data.get("ok")) and code == 0 and not errors
    return {"ok": ok, "ms": int((time.time() - started) * 1000), "errors": errors[:20]}


def _resolve_local(paths: set[str], source_path: str, spec: str) -> str | None:
    base = posixpath.dirname(source_path)
    target = posixpath.normpath(posixpath.join(base, spec))
    if target.startswith("../") or target == ".." or target.startswith("/"):
        return None
    candidates = [target]
    if not any(target.endswith(ext) for ext in _LOCAL_EXTS):
        candidates += [target + ext for ext in _LOCAL_EXTS]
        candidates += [posixpath.join(target, "index" + ext) for ext in _LOCAL_EXTS]
    for candidate in candidates:
        if candidate in paths:
            return candidate
    return None


def check_local_imports(files: list[dict]) -> dict[str, Any]:
    """상대 경로 import/export 가 실제 파일을 가리키는지 결정론적으로 확인한다."""
    paths = {str(f.get("path") or "") for f in files if isinstance(f, dict)}
    errors: list[dict[str, Any]] = []
    for item in files:
        if not isinstance(item, dict):
            continue
        path = str(item.get("path") or "")
        content = item.get("content")
        if path == "src/lib/db.ts":  # 서버가 넣는 정본 클라이언트 — 안에 예시 import 주석이 있다
            continue
        if not content or not path.endswith((".tsx", ".ts", ".jsx", ".js")):
            continue
        text = str(content)
        seen: set[tuple[str, int]] = set()
        for pattern in _IMPORT_PATTERNS:
            for match in pattern.finditer(text):
                spec = match.group('spec')
                resolved = _resolve_local(paths, path, spec)
                if resolved is not None:
                    continue
                line = text[: match.start()].count("\n") + 1
                if (spec, line) in seen:
                    continue
                seen.add((spec, line))
                errors.append({"file": path, "line": line,
                               "text": f"상대 import '{spec}' 대상 파일이 없습니다."})
    return {"ok": not errors, "errors": errors[:20]}


async def render_check(work_dir: str, timeout: float = 25.0) -> dict[str, Any]:
    """임시 빌드 work 디렉터리의 src/App.tsx 를 Node 에서 한 번 렌더해 본다."""
    started = time.time()
    code, stdout, stderr = await _run_node([str(RENDER_SCRIPT), str(work_dir)], timeout=timeout,
                                           node_path=True)
    data = _last_json(stdout)
    ms = int((time.time() - started) * 1000)
    if not data:
        text = (stderr or stdout or "렌더 검사 결과를 해석하지 못했습니다.").strip()[:400]
        return {"ok": False, "ms": ms, "error": text}
    if data.get("ok") and code == 0:
        return {"ok": True, "ms": int(data.get("ms") or ms), "htmlLength": data.get("htmlLength")}
    error = str(data.get("error") or stderr or "렌더 중 오류가 났습니다.")[:500]
    stack = str(data.get("stack") or "").strip()[:700]
    return {"ok": False, "ms": int(data.get("ms") or ms), "error": error, "stack": stack}


def _error_line(entry: dict) -> str:
    kind = entry.get("kind") or "error"
    where = ""
    if entry.get("file"):
        where = str(entry["file"])
        if entry.get("line"):
            where += f":{entry['line']}"
        where += " "
    return f"[{kind}] {where}{entry.get('text') or ''}".strip()


def error_lines(report: dict | None, limit: int = 12) -> list[str]:
    """검증 리포트의 오류를 프롬프트에 넣을 한 줄 목록으로 바꾼다."""
    out: list[str] = []
    for item in (report or {}).get("errors") or []:
        if isinstance(item, dict):
            out.append(("- " + _error_line(item))[:260])
        elif item:
            out.append(("- " + str(item))[:260])
        if len(out) >= limit:
            break
    return out


async def validate(files: list[dict], *, job_id: str = "job", title: str = "앱",
                   public_key: str = "0" * 32) -> tuple[bool, dict[str, Any], list[dict]]:
    """결정론적 2차 검증 — (ok, report, 정규화된 files)."""
    from . import generation  # 순환 import 방지

    started = time.time()
    raw = [f for f in (files or [])
           if isinstance(f, dict) and isinstance(f.get("path"), str) and isinstance(f.get("content"), str)
           and f.get("content", "").strip()]

    # 1) 정적 검사(모델이 db.ts 를 보냈어도 서버 정본으로 덮어쓰므로 제외하고 본다)
    static_source = [f for f in raw if f["path"] != "src/lib/db.ts"]
    static_report = tools.validate_files(static_source)
    static_errors = []
    for diag in static_report.get("diagnostics") or []:
        if diag.get("severity") != "error":
            continue
        static_errors.append({"kind": "static", "file": diag.get("file") or "",
                              "line": diag.get("line") or 0,
                              "text": f"{diag.get('code') or 'static'}: {diag.get('message') or ''}"})
    static_result = {"ok": not static_errors, "errors": static_errors[:12],
                     "warnings": int(static_report.get("warnings") or 0)}

    # 필수 파일(main.tsx·index.css·db.ts) 주입 — 모델이 db.ts 를 건드렸으면 정본으로 되돌린다.
    final_files = generation.ensure_required_files(raw)
    swapped_files, swapped = generation.fix_swapped_unions(final_files)
    swapped_used = 0

    # 2) JSX/TSX 문법 파싱 — 무료 중계 모델 특유의 `X null |` 뒤집힘은 한 번 결정론적으로 바로잡는다.
    jsx = await jsx_parse_check(final_files)
    if not jsx.get("ok") and swapped:
        jsx_fixed = await jsx_parse_check(swapped_files)
        # 뒤집힘 보정으로 오류가 줄거나 사라지면 보정본을 기준으로 이어 간다.
        if jsx_fixed.get("ok") or len(jsx_fixed.get("errors") or []) < len(jsx.get("errors") or []):
            final_files, jsx, swapped_used = swapped_files, jsx_fixed, swapped

    # 3) 상대 import 해석
    imports = check_local_imports(final_files)

    # 4) esbuild 번들 (임시 스크래치 — 실제 프로젝트/build 는 건드리지 않는다)
    build: dict[str, Any] = {"ok": False, "errors": [], "ms": 0}
    render: dict[str, Any] = {"ok": False, "skipped": True}
    scratch = f"det-{re.sub(r'[^A-Za-z0-9_-]', '', str(job_id))[:40]}-{int(time.time() * 1000) % 100000}"
    try:
        ok_build, info = await generation.compile_files(scratch, final_files, title or "검증", public_key)
        if not ok_build and swapped and not swapped_used:
            ok2, info2 = await generation.compile_files(scratch, swapped_files, title or "검증", public_key)
            if ok2:
                final_files, ok_build, info, swapped_used = swapped_files, True, info2, swapped
                # 뒤집힘 보정으로 통과했으면 JSX·import 검사도 보정본 기준으로 다시 계산
                jsx = await jsx_parse_check(final_files)
                imports = check_local_imports(final_files)
        if ok_build:
            build = {"ok": True, "ms": int(info.get("ms") or 0), "errors": []}
        else:
            build_errors = []
            for err in (info.get("errors") or [])[:12]:
                if isinstance(err, dict):
                    build_errors.append({"kind": "build", "file": err.get("file") or "",
                                         "line": err.get("line") or 0,
                                         "text": err.get("text") or err.get("message") or "esbuild 빌드 오류"})
                else:
                    build_errors.append({"kind": "build", "file": "", "line": 0, "text": str(err)})
            if not build_errors:
                build_errors.append({"kind": "build", "file": "", "line": 0,
                                     "text": "esbuild 빌드에 실패했습니다."})
            build = {"ok": False, "ms": int(info.get("ms") or 0), "errors": build_errors[:12]}

        # 5) 렌더/런타임 스모크 — 빌드가 통과한 경우에만
        if ok_build:
            render = await render_check(str(generation.work_dir(scratch)))
    finally:
        shutil.rmtree(generation.work_dir(scratch), ignore_errors=True)
        shutil.rmtree(generation.build_path(scratch), ignore_errors=True)

    # 오류 목록은 최종 채택된 파일 기준으로 모은다.
    errors: list[dict[str, Any]] = []
    errors.extend(static_errors)
    for item in jsx.get("errors") or []:
        errors.append({"kind": "jsx", "file": item.get("file") or "", "line": item.get("line") or 0,
                       "text": item.get("text") or "JSX 문법 오류"})
    for item in imports.get("errors") or []:
        errors.append({"kind": "import", "file": item.get("file") or "", "line": item.get("line") or 0,
                       "text": item.get("text") or "로컬 import 오류"})
    for item in build.get("errors") or []:
        errors.append(dict(item))
    if ok_build and not render.get("ok"):
        text = str(render.get("error") or "렌더 중 오류가 났습니다.")
        if render.get("stack"):
            first = str(render["stack"]).splitlines()[0][:240]
            if first and first not in text:
                text = f"{text} ({first})"
        errors.append({"kind": "render", "file": "src/App.tsx", "line": 0, "text": text[:400]})

    report = {
        "ok": not errors and bool(build.get("ok")) and bool(render.get("ok")),
        "ms": int((time.time() - started) * 1000),
        "checks": {
            "static": static_result,
            "jsx": {k: v for k, v in jsx.items() if k != "errors"} | {"errors": len(jsx.get("errors") or [])},
            "imports": {"ok": bool(imports.get("ok")), "errors": len(imports.get("errors") or [])},
            "build": {"ok": bool(build.get("ok")), "ms": build.get("ms"),
                      "swappedFixed": swapped_used,
                      "errors": len(build.get("errors") or [])},
            "render": {"ok": bool(render.get("ok")), "ms": render.get("ms"),
                       **({"htmlLength": render.get("htmlLength")} if render.get("ok") else {})},
        },
        "errors": errors[:30],
    }
    return report["ok"], report, final_files
