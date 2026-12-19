"""Moon Builder Cloud — muse-spark 응답 가드레일(이상한 말 방어).

Muse 샌드박스 워커는 웹 채팅 모델이라 종종
  · 코드 블록 앞뒤에 잡담·설명·거절 문장을 붙이거나
  · `<file path="…">` 대신 마크다운 코드펜스(```tsx … ```)로 코드를 싸거나
  · JSON 설계서를 코드펜스·설명과 함께 내기도 한다.

이 모듈은 그런 응답을 **정규화·추출**하고, 구조가 맞는지 **엄격하게 검증**한다.
검증에 실패한 muse 결과는 호출부(call_model / muse_edit)에서 실패 처리되어
저장되지 않고 다음 업스트림으로 폴백된다.
"""
from __future__ import annotations

import json
import re
from typing import Any

ZERO_WIDTH = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")
FILE_BLOCK = re.compile(r"<file\s+path=\"([^\"]+)\"\s*>\s*\n?(.*?)\n?\s*</file>", re.S)
FILE_BLOCK_LOOSE = re.compile(r"<file\s+path=(['\"]?)([^'\"\s>]+)\1\s*>\s*\n?(.*?)\n?\s*</file>", re.S)
DELETE_BLOCK = re.compile(r"<delete\s+path=(['\"]?)([^'\"\s>]+)\1\s*/?>", re.S)
FENCE = re.compile(r"```[ \t]*([^\n`]*)\n(.*?)```", re.S)
PATH_IN_TEXT = re.compile(r"(?:^|[\s`'\"(*\[\-])((?:\./)?src/[A-Za-z0-9_./-]+\.(?:tsx?|jsx?|css|json))")
PATH_COMMENT = re.compile(
    r"^\s*(?://|/\*|<!--|#)\s*(?:file\s*:?\s*)?((?:\./)?src/[A-Za-z0-9_./-]+\.(?:tsx?|jsx?|css|json))",
    re.I,
)
REFUSAL = re.compile(
    r"(?:I(?:'m| am) sorry|I can(?:no|')t\b|I cannot\b|As an AI|죄송합니다|죄송해요|"
    r"도와드릴 수 없|할 수 없습니다|드릴 수 없어요|거절합니다|요청을 처리할 수 없)",
    re.I,
)
MAX_FILES = 30
MAX_FILE_BYTES = 400_000


def clean_text(raw: Any) -> str:
    """제로폭 문자·BOM 제거, 개행 통일, 앞뒤 공백 정리."""
    text = raw if isinstance(raw, str) else ("" if raw is None else str(raw))
    text = ZERO_WIDTH.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text.strip()


def has_file_blocks(text: str) -> bool:
    return bool(FILE_BLOCK.search(text or "") or FILE_BLOCK_LOOSE.search(text or ""))


def strip_to_blocks(text: str) -> str:
    """`<file>`·`<delete>` 블록만 남기고 앞뒤 잡담을 잘라낸다.

    같은 경로가 여러 번 나오면 **마지막 블록**을 남긴다(모델이 앞에 쓴 걸 뒤에서 고치는 경우).
    """
    entries: list[tuple[int, str]] = []
    last_content: dict[str, str] = {}
    last_pos: dict[str, int] = {}
    for match in FILE_BLOCK_LOOSE.finditer(text or ""):
        path = match.group(2)
        last_content[path] = f'<file path="{path}">\n{match.group(3).strip(chr(10))}\n</file>'
        last_pos[path] = match.start()
    for path, block in last_content.items():
        entries.append((last_pos[path], block))
    for match in DELETE_BLOCK.finditer(text or ""):
        entries.append((match.start(), f'<delete path="{match.group(2)}"/>'))
    if not entries:
        return text
    entries.sort(key=lambda item: item[0])
    return "\n\n".join(block for _pos, block in entries)


def _path_from_context(text: str, fence_start: int, info: str, body: str) -> str | None:
    """코드펜스의 경로를 info 문자열 → 직전 2줄 → 코드 첫 줄 주석 순으로 찾는다."""
    if info:
        match = PATH_IN_TEXT.search(info)
        if match:
            return match.group(1)
        # ```tsx path=src/App.tsx 같은 표기도 info 문자열에 경로가 들어 있다.
        bare = info.strip().split()[0] if info.strip() else ""
        if bare.startswith("src/") or bare.startswith("./src/"):
            return bare
    before = text[:fence_start].splitlines()[-2:]
    for line in reversed(before):
        match = PATH_IN_TEXT.search(line)
        if match:
            return match.group(1)
    for line in body.splitlines()[:2]:
        match = PATH_COMMENT.search(line)
        if match:
            return match.group(1)
    return None


def extract_fenced_files(text: str) -> list[dict]:
    """마크다운 코드펜스에서 파일 경로를 알아낼 수 있는 블록만 {path, content} 로 꺼낸다."""
    out: list[dict] = []
    seen: set[str] = set()
    for match in FENCE.finditer(text or ""):
        info = (match.group(1) or "").strip()
        body = (match.group(2) or "").strip("\n")
        if len(body.strip()) < 20:
            continue
        path = _path_from_context(text, match.start(), info, body)
        if not path:
            continue
        path = path[2:] if path.startswith("./") else path
        if path in seen:
            continue
        seen.add(path)
        out.append({"path": path, "content": body})
    return out


def normalize_code_response(raw: Any) -> str:
    """muse 코드 응답 정규화 — 잡담 제거 + `<file>` 블록 표준화(필요 시 코드펜스 추출).

    · `<file path=…>` 블록이 있으면 블록만 남긴다(앞뒤 설명 제거, 따옴표 없는 경로도 표준화).
    · 없으면 코드펜스에서 경로를 알아낼 수 있는 블록을 `<file path="…">` 로 바꾼다.
    · 둘 다 없으면 정리한 원문을 그대로 돌려준다(구조 검증에서 걸러진다).
    """
    text = clean_text(raw)
    if has_file_blocks(text):
        return strip_to_blocks(text)
    fenced = extract_fenced_files(text)
    if fenced:
        return "\n\n".join(f'<file path="{item["path"]}">\n{item["content"]}\n</file>' for item in fenced)
    return text


def _strip_fences(raw: str) -> str:
    text = clean_text(raw)
    # 응답 전체가 코드펜스 하나로 감싸인 경우 안쪽만 쓴다.
    outer = re.match(r"^```[^\n]*\n(.*?)\n```\s*$", text, re.S)
    if outer:
        text = outer.group(1).strip()
    return text


def _loads_lenient(candidate: str) -> Any:
    try:
        return json.loads(candidate)
    except ValueError:
        pass
    # 흔한 JSON 잡음: 후행 쉼표·스마트 따옴표
    fixed = re.sub(r",\s*([}\]])", r"\1", candidate)
    fixed = fixed.replace("“", '"').replace("”", '"')
    try:
        return json.loads(fixed)
    except ValueError:
        return None


def extract_json(raw: Any) -> dict:
    """muse 응답(잡담·코드펜스 섞임)에서 JSON 오브젝트 하나를 꺼낸다.

    문자열 안의 `{` 나 설명 속 중괄호에 속지 않도록 JSONDecoder.raw_decode 로
    각 `{` 위치에서부터 시도한다. `files` 키가 있는 오브젝트를 우선한다.
    """
    text = _strip_fences(raw if isinstance(raw, str) else "")
    if not text:
        return {}
    # 코드펜스 안의 JSON 을 먼저 시도
    candidates: list[str] = [m.group(2).strip() for m in FENCE.finditer(text)]
    candidates.append(text)
    decoder = json.JSONDecoder()
    fallback: dict = {}
    for candidate in candidates:
        start = 0
        while True:
            index = candidate.find("{", start)
            if index < 0:
                break
            try:
                value, end = decoder.raw_decode(candidate, index)
            except ValueError:
                value, end = _loads_lenient(candidate[index:]), None
                if value is None:
                    start = index + 1
                    continue
            if isinstance(value, dict):
                if isinstance(value.get("files"), list):
                    return value
                if not fallback:
                    fallback = value
            start = index + 1
            if end is None:
                break
    return fallback


def validate_spec(raw: Any) -> tuple[bool, str]:
    """총괄 설계서 JSON 구조 검사 — files 목록(경로 있는 항목 2개 이상)."""
    spec = raw if isinstance(raw, dict) else extract_json(raw)
    files = spec.get("files") if isinstance(spec, dict) else None
    if not isinstance(files, list) or not files:
        return False, "설계서 JSON(files)이 없습니다"
    good = [f for f in files if isinstance(f, dict) and str(f.get("path") or "").strip()]
    if len(good) < 1:
        return False, "설계서 files 항목에 path 가 없습니다"
    return True, ""


def validate_file_list(files: list[dict], *, require_tsx: bool = True) -> tuple[bool, str]:
    """추출된 파일 목록의 엄격한 구조 검증 — 비었거나 코드가 아니면 실패."""
    if not files:
        return False, "파일 블록이 없습니다"
    if len(files) > MAX_FILES:
        return False, f"파일이 너무 많습니다({len(files)}개)"
    has_code = False
    for item in files:
        path = str(item.get("path") or "")
        content = item.get("content")
        if not path.startswith("src/") or ".." in path.split("/"):
            return False, f"허용되지 않는 경로: {path[:60]}"
        if not isinstance(content, str) or len(content.strip()) < 20:
            return False, f"내용이 비었거나 너무 짧습니다: {path}"
        if len(content.encode("utf-8")) > MAX_FILE_BYTES:
            return False, f"파일이 너무 큽니다: {path}"
        if path.endswith((".tsx", ".jsx", ".ts", ".js")):
            has_code = True
    if require_tsx and not has_code:
        return False, "코드 파일(.tsx/.ts)이 없습니다"
    return True, ""


def looks_like_refusal(text: str) -> bool:
    """거절·사과로 시작하는 이상한 응답인지(참고용 — 최종 판단은 구조 검증)."""
    return bool(REFUSAL.search(text or ""))


def has_chatter(raw: Any, normalized: str | None = None) -> bool:
    """정규화 과정에서 원문의 잡담·설명이 잘려나갔는지."""
    text = clean_text(raw)
    if not text:
        return False
    result = normalized if normalized is not None else normalize_code_response(text)
    if result == text:
        return False
    stripped = text.replace(result, "")
    return len(stripped.strip()) > 0
