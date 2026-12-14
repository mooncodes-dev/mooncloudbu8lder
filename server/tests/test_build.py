"""빌드 파이프라인 단위 검증 — 파일 정리·필수 파일·파서·esbuild."""
from __future__ import annotations

import asyncio
import json

from server.app import generation


def test_clean_files_rejects_traversal_and_limits():
    files, dropped = generation.clean_files([
        {"path": "src/App.tsx", "content": "export default function App(){return <div/>}"},
        {"path": "../etc/passwd", "content": "root"},
        {"path": "/etc/passwd", "content": "root"},
        {"path": "public/index.html", "content": "<html></html>"},
        {"path": "src/main.tsx", "content": ""},
        {"path": "src/x.ts", "content": "x" * (generation.MAX_FILE_BYTES + 10)},
        "not-a-dict",
    ])
    assert [f["path"] for f in files] == ["src/App.tsx"]
    assert dropped == 6


def test_parse_output_and_merge():
    raw = """
설명은 무시합니다.
<file path="src/App.tsx">
export default function App() { return <main>안녕</main>; }
</file>
<file path="../evil.ts">bad</file>
<delete path="src/old.ts" />
"""
    files, deletes = generation.parse_output(raw)
    assert files[0]["path"] == "src/App.tsx" and "안녕" in files[0]["content"]
    assert deletes == ["src/old.ts"]
    merged = generation.merge_files([{"path": "src/a.ts", "content": "a"}, {"path": "src/old.ts", "content": "x"}],
                                    files, deletes)
    assert {f["path"] for f in merged} == {"src/a.ts", "src/App.tsx"}


def test_ensure_required_files_injects_db_client():
    files = generation.ensure_required_files([{"path": "src/App.tsx", "content": "export default ()=>null"}])
    paths = {f["path"] for f in files}
    assert {"src/lib/db.ts", "src/main.tsx", "src/index.css", "src/App.tsx"} <= paths
    db = next(f for f in files if f["path"] == "src/lib/db.ts")["content"]
    assert "__MB_DB_BASE__" in db and "/api/public/apps" in db


def test_title_prefers_project_name():
    files = [{"path": "src/App.tsx", "content": "<h1>오늘 공부했습니다</h1>"}]
    assert generation.title_from_files(files, "집중 기록") == "집중 기록"
    assert generation.title_from_files(files, "새 앱") == "오늘 공부했습니다"


def test_compile_replay_app(tmp_path, monkeypatch):
    from server.app.config import settings

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "build_dir", tmp_path / "builds")
    files = generation.ensure_required_files(generation.__dict__["sample_app"].build_files("테스트", "create"))
    public_key = "a" * 32
    ok, info = asyncio.run(generation.compile_files("prj_test", files, "집중 기록", public_key))
    assert ok, info
    index = (tmp_path / "builds" / "prj_test" / "index.html").read_text(encoding="utf-8")
    assert public_key in index and "__MB_DB_BASE__" in index
    assert (tmp_path / "builds" / "prj_test" / "app.js").exists()
    assert generation.build_size("prj_test") > 10_000


def test_compile_error_reports_location(tmp_path, monkeypatch):
    from server.app.config import settings

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "build_dir", tmp_path / "builds")
    bad = generation.ensure_required_files([{"path": "src/App.tsx", "content": "export default function App( {"}])
    ok, info = asyncio.run(generation.compile_files("prj_bad", bad, "깨진 앱", "b" * 32))
    assert not ok
    assert info["errors"] and info["errors"][0].get("text")


def test_replay_files_are_valid_json_metadata():
    files = generation.sample_app.build_files("가계부 앱", "create")
    assert any(f["path"] == "src/App.tsx" for f in files)
    meta = generation.sample_app.preview_meta("가계부 앱")
    json.dumps(meta)
    assert meta["collection"] == "sessions"
