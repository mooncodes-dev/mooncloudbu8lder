"""실제 성치 게이트웨이로 한 번 생성해 파이프라인을 확인한다(수동 도구).

    MB_GATEWAY_KEY=... python3 scripts/gateway_probe.py "할 일 목록 앱을 만들어 줘"
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server.app import generation
from server.app.prompt import build_prompt


async def main() -> None:
    prompt = sys.argv[1] if len(sys.argv) > 1 else "할 일 목록 앱을 만들어 줘"
    started = time.time()
    text = build_prompt(user_prompt=prompt, files=[], history=None, language="ko", mode="create",
                        project_name="할 일")
    payload = await generation.call_model(text)
    raw = generation.text_of(payload)
    files, deletes = generation.parse_output(raw)
    files = generation.ensure_required_files(files)
    usage = payload.get("usage") or {}
    print(json.dumps({"seconds": round(time.time() - started, 1), "files": [f["path"] for f in files],
                      "chars": len(raw), "usage": usage}, ensure_ascii=False))
    out = Path("/workspace/projects/moon-builder-cloud/data/gateway_probe")
    ok, info = await generation.compile_files("probe", files, "게이트웨이 확인", "c" * 32)
    print(json.dumps({"compile": ok, "info": info}, ensure_ascii=False)[:800])
    if ok:
        Path("/workspace/projects/moon-builder-cloud/server/replay/gateway_sample.json").write_text(
            json.dumps(files, ensure_ascii=False), encoding="utf-8")
        print("saved server/replay/gateway_sample.json")


if __name__ == "__main__":
    asyncio.run(main())
