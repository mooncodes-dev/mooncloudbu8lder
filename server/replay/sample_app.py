"""Mock/Replay 생성 결과 — 실제로 esbuild에서 빌드되는 완성 React 앱.

게이트웨이 없이도 전체 E2E(생성 → 빌드 → 퍼블리시 → DB CRUD)를 검증하기 위한 고정 앱이다.
`MB_PROVIDER=mock` 일 때 이 파일들이 생성 결과로 반환된다.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

APP_DIR = Path(__file__).with_name("study-planner")


def _read_tree() -> list[dict]:
    files: list[dict] = []
    src = APP_DIR / "src"
    for path in sorted(src.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(APP_DIR).as_posix()
        files.append({"path": rel, "content": path.read_text(encoding="utf-8")})
    return files


def _snippet(text: str, limit: int = 28) -> str:
    clean = re.sub(r"\s+", " ", (text or "")).strip()
    clean = re.sub(r"[^\w가-힣 .,·%+-]", "", clean)
    return clean[:limit] or "새 앱"


def build_files(prompt: str = "", mode: str = "create", base_files: list[dict] | None = None) -> list[dict]:
    files = _read_tree()
    label = _snippet(prompt)
    if mode == "edit" and base_files:
        files = [dict(f) for f in base_files if isinstance(f, dict) and f.get("path")]
    out: list[dict] = []
    for item in files:
        content = item["content"]
        if item["path"] == "src/App.tsx":
            content = content.replace("2026 세법·회계 수험", label)
            content = content.replace(
                "<p className=\"rail-foot\">서버에 자동 저장됩니다</p>",
                "<p className=\"rail-foot\">서버에 자동 저장됩니다 · " + label.replace("\"", "") + "</p>",
            )
            if mode == "edit":
                content = "/* 요청 반영: " + label + " */\n" + content
        out.append({"path": item["path"], "content": content})
    return out


def preview_meta(prompt: str) -> dict:
    return {"title": _snippet(prompt), "collection": "sessions", "mode": "mock"}
