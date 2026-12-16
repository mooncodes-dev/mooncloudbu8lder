"""프로젝트 ZIP 내보내기 / 가져오기."""
from __future__ import annotations

import io
import zipfile

from conftest import Api, create_project

ZIP_TYPE = "application/zip"


def _sample_zip(extra: dict | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("src/App.tsx",
                    "import { useState } from 'react';\n"
                    "export default function App() {\n"
                    "  const [n, setN] = useState(0);\n"
                    "  return <button onClick={() => setN(n + 1)}>클릭 {n}</button>;\n"
                    "}\n")
        zf.writestr("src/main.tsx",
                    "import React from 'react';\nimport { createRoot } from 'react-dom/client';\n"
                    "import App from './App';\nimport './index.css';\n"
                    "createRoot(document.getElementById('root')!).render(<React.StrictMode><App /></React.StrictMode>);\n")
        zf.writestr("src/index.css", "body { margin: 0; font-family: system-ui; }\n")
        for name, content in (extra or {}).items():
            zf.writestr(name, content)
    return buf.getvalue()


def test_export_project_zip(new_user):
    user = new_user()
    project = create_project(user)
    res = user.get(f"/api/projects/{project['id']}/export")
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith(ZIP_TYPE)
    assert "attachment" in res.headers["content-disposition"].lower()
    names = set(zipfile.ZipFile(io.BytesIO(res.content)).namelist())
    assert {"src/App.tsx", "src/main.tsx", "src/index.css", "src/lib/db.ts"} <= names
    assert "README.txt" in names


def test_export_requires_owner(new_user, second_client):
    owner = new_user()
    project = create_project(owner)
    intruder = Api(second_client).sign("export-intruder@example.com")
    assert intruder.get(f"/api/projects/{project['id']}/export").status_code == 404


def test_import_zip_creates_ready_project(new_user):
    user = new_user()
    res = user.post("/api/projects/import",
                    files={"file": ("counter.zip", _sample_zip(), ZIP_TYPE)})
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["files"] >= 3
    pid = body["project"]["id"]
    detail = user.get(f"/api/projects/{pid}").json()
    paths = {f["path"] for f in detail["files"]}
    assert {"src/App.tsx", "src/lib/db.ts"} <= paths
    assert detail["project"]["status"] == "ready"
    assert detail["versions"] and detail["versions"][0]["buildOk"] is True
    preview = user.get(f"/preview/{pid}/?k={body['project']['publicKey']}")
    assert preview.status_code == 200 and "app.js" in preview.text


def test_import_rejects_bad_paths_and_binary(new_user):
    user = new_user()
    evil = _sample_zip({"../../etc/passwd": "root:x:0:0", "bin/evil.exe": "MZ", "ok/note.txt": "hi"})
    res = user.post("/api/projects/import", files={"file": ("evil.zip", evil, ZIP_TYPE)})
    assert res.status_code == 201, res.text
    detail = user.get(f"/api/projects/{res.json()['project']['id']}").json()
    paths = {f["path"] for f in detail["files"]}
    assert not any(".." in p or p.startswith("/") or p.endswith(".exe") for p in paths)


def test_import_rejects_non_zip(new_user):
    user = new_user()
    res = user.post("/api/projects/import", files={"file": ("a.zip", b"not a zip", ZIP_TYPE)})
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "bad_zip"


def test_import_requires_csrf(new_user):
    user = new_user()
    res = user.post("/api/projects/import", files={"file": ("a.zip", _sample_zip(), ZIP_TYPE)},
                    headers={"X-CSRF-Token": "wrong-token"})
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "csrf"


def test_import_requires_login(client):
    from fastapi.testclient import TestClient

    from server.app.main import app

    anon = TestClient(app)
    res = anon.post("/api/projects/import", files={"file": ("a.zip", _sample_zip(), ZIP_TYPE)})
    assert res.status_code == 401
