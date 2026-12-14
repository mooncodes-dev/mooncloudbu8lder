"""Moon Builder — 생성 파이프라인 도구 레지스트리 (MCP 호환).

2026-12-12: 오라클 1GB(여유 ~390MB) 제약 때문에 별도 MCP 프로세스(stdio/node)를
상주시키지 않는다. 대신 **MCP 규격 그대로**(`initialize`·`tools/list`·`tools/call`,
JSON-RPC 2.0)를 FastAPI 안에서 구현하고(`app/mcp.py`), 같은 레지스트리를

  · 생성 파이프라인의 **모델 툴 루프**(`main.py`, 최대 1라운드)
  · 빌더 UI 의 **MCP 도구 패널**(`/builder/api/mcp/tools`)

가 함께 쓴다. 도구 7종:

| 이름 | 원래 MCP 서버 | 하는 일 |
|---|---|---|
| `lookup_docs` | Context7(오프라인 축약) | 설치된 스택(React18·db.ts·CSS·lucide) 사용법 발췌 |
| `web_fetch`   | Fetch MCP            | 공개 URL 본문 텍스트(SSRF 차단·20KB·5초) |
| `calc`        | Calculator           | 사칙·괄호·% 안전 계산(ast 화이트리스트) |
| `kst_now`     | Time MCP             | 한국 기준 오늘·이번 달·요일·마감일 계산 |
| `design_tokens` | 디자인 시스템 MCP   | accent 1개 → CSS 변수·대비 경고·아이콘 추천 |
| `app_db_schema` | SQLite MCP         | 이 앱의 실제 컬렉션·필드·건수(수정 시 계약 유지) |
| `validate_files` | 정적 분석 MCP      | localStorage·금지 import·누락 파일 진단 |

무거워서 **넣지 않은** 것(Chromium·node 상주 프로세스)은 `docs/mcp.md` 에 이유와 함께 적었다.
"""

from __future__ import annotations

import ast
import ipaddress
import json
import math
import re
import socket
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from urllib.parse import urlparse

KST = timezone(timedelta(hours=9))
MAX_TOOL_RESULT_CHARS = 6000

# ── 도구 정의 ────────────────────────────────────────────────────────────


def _schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


TOOL_META: dict[str, dict[str, Any]] = {
    "lookup_docs": {
        "title": "문서 조회",
        "mcp_source": "Context7 (오프라인 축약판)",
        "description": "이 빌더에 설치된 스택(React 18 훅, 서버 DB 클라이언트 db.ts, CSS·반응형 규칙, lucide 아이콘)의 사용법 발췌를 돌려준다.",
        "inputSchema": _schema(
            {
                "topic": {
                    "type": "string",
                    "enum": ["react_hooks", "server_db", "styling", "icons", "charts", "forms", "responsive"],
                    "description": "알고 싶은 주제",
                }
            },
            ["topic"],
        ),
        "timeout_ms": 250,
        "readonly": True,
    },
    "web_fetch": {
        "title": "웹 문서 가져오기",
        "mcp_source": "Fetch MCP",
        "description": "공개 http/https URL 하나의 본문 텍스트를 최대 20,000자까지 가져온다. 사설망·로컬 주소는 거부한다.",
        "inputSchema": _schema(
            {"url": {"type": "string", "description": "http 또는 https URL"}}, ["url"]
        ),
        "timeout_ms": 5000,
        "readonly": True,
    },
    "calc": {
        "title": "계산기",
        "mcp_source": "Calculator",
        "description": "사칙연산·괄호·나머지·퍼센트 식을 계산한다. 예: `(320000*0.033)`",
        "inputSchema": _schema(
            {"expression": {"type": "string", "description": "계산식 (숫자와 + - * / // % ** 괄호, % 접미사 허용)"}},
            ["expression"],
        ),
        "timeout_ms": 200,
        "readonly": True,
    },
    "kst_now": {
        "title": "한국 시간",
        "mcp_source": "Time MCP",
        "description": "한국 기준 오늘 날짜·요일·이번 달 첫날/마지막 날, offsetDays 로 계산한 날짜를 돌려준다.",
        "inputSchema": _schema(
            {"offset_days": {"type": "integer", "description": "오늘로부터 더할 일수(음수 가능)", "minimum": -366, "maximum": 366}}
        ),
        "timeout_ms": 200,
        "readonly": True,
    },
    "design_tokens": {
        "title": "디자인 토큰",
        "mcp_source": "디자인 시스템 MCP",
        "description": "accent 색 하나로 CSS 변수 세트(surface/border/text/muted/brand-soft)와 WCAG 대비 경고, 어울리는 lucide 아이콘 3개를 만든다.",
        "inputSchema": _schema(
            {
                "accent": {"type": "string", "description": "#RRGGBB 형식의 브랜드 색"},
                "mood": {"type": "string", "enum": ["calm", "warm", "bold"], "description": "분위기(선택)"},
            },
            ["accent"],
        ),
        "timeout_ms": 200,
        "readonly": True,
    },
    "app_db_schema": {
        "title": "앱 DB 스키마",
        "mcp_source": "SQLite MCP",
        "description": "이 앱이 실제로 쓰는 컬렉션별 건수·필드 이름·최근 값 예시를 돌려준다. 수정 요청 때 기존 데이터 계약을 유지하는 데 쓴다.",
        "inputSchema": _schema(
            {"app_id": {"type": "string", "description": "프로젝트 키(예: p_ab12cd34ef56)"}},
            ["app_id"],
        ),
        "timeout_ms": 1500,
        "readonly": True,
    },
    "validate_files": {
        "title": "생성 코드 진단",
        "mcp_source": "정적 분석 MCP",
        "description": "생성된 파일 배열에서 localStorage 사용, 금지 import, src/App.tsx 누락, db.ts 수정 같은 문제를 파일·줄과 함께 찾는다.",
        "inputSchema": _schema(
            {"files": {"type": "array", "items": {"type": "object"}, "description": "[{path, content}] 배열"}},
            ["files"],
        ),
        "timeout_ms": 2000,
        "readonly": True,
    },
}

# 생성 시 모델에 노출하는 기본 세트 (토큰·시간 상한)
CREATE_TOOLS = ("lookup_docs", "web_fetch", "calc")
EDIT_TOOLS = ("lookup_docs", "web_fetch", "calc", "app_db_schema")


def tool_defs(names: tuple[str, ...] | list[str]) -> list[dict[str, Any]]:
    """Responses API `tools` 배열(평면 function 형식)."""
    out = []
    for name in names:
        meta = TOOL_META.get(name)
        if not meta:
            continue
        out.append(
            {
                "type": "function",
                "name": name,
                "description": meta["description"],
                "parameters": meta["inputSchema"],
            }
        )
    return out


def catalog() -> list[dict[str, Any]]:
    """UI·MCP `tools/list` 용 목록."""
    items = []
    for name, meta in TOOL_META.items():
        items.append(
            {
                "name": name,
                "title": meta["title"],
                "description": meta["description"],
                "inputSchema": meta["inputSchema"],
                "mcp_source": meta["mcp_source"],
                "timeout_ms": meta["timeout_ms"],
                "readonly": meta["readonly"],
            }
        )
    return items


# ── 문서 색인 ────────────────────────────────────────────────────────────

DOCS: dict[str, str] = {
    "react_hooks": (
        "[React 18 · 이 빌더에서 되는 것]\n"
        "· import { useState, useEffect, useMemo, useRef, useCallback } from 'react' — 전부 된다.\n"
        "· useEffect 의존성 배열을 빠뜨리면 매 렌더마다 실행된다. DB 로딩은 useCollection 훅이 이미 처리한다.\n"
        "· useState 초기값에 함수를 넣으면 지연 초기화(lazy init)가 된다: useState(() => compute())\n"
        "· 리스트 key 는 row.id (서버가 준 문자열) 를 쓴다. index 는 쓰지 않는다.\n"
        "· 폼은 controlled input 하나로 상태 객체를 두고 setForm(f => ({...f, [k]: v})).\n"
        "· 금지: useEffect 안에서 무한 setState, 렌더 중 setState, 조건부 훅 호출."
    ),
    "server_db": (
        "[서버 DB 클라이언트 src/lib/db.ts — 서버가 자동 주입, 직접 만들지 말 것]\n"
        "import { db, useCollection, errorText, type Row } from './lib/db';\n"
        "const { rows, loading, saving, error, refresh, create, update, remove } = useCollection<T>('todos', { sort: 'createdAt', order: 'desc', limit: 300, seed: SEED });\n"
        "await create({...}); await update(row.id, {done:true}); await remove(row.id); await refresh();\n"
        "직접: db.list('c',{sort,order,filter,q}), db.page('c',{limit}), db.create('c',obj), db.update('c',id,patch), db.remove('c',id), db.reset('c'), db.resetAll()\n"
        "· 컬렉션 이름: 영문 소문자 복수형 1~3개. 필드: camelCase. id/createdAt/updatedAt 은 서버가 정한다.\n"
        "· seed 는 '컬렉션이 비었을 때 한 번만' 들어간다(사용자가 지우면 다시 안 들어감).\n"
        "· 실패는 error/토스트로 안내하고 화면 데이터를 되돌린다. 금지: localStorage·sessionStorage·IndexedDB."
    ),
    "styling": (
        "[CSS 규칙]\n"
        "· 스타일은 src/index.css 한 파일. 맨 위 :root { --bg, --surface, --border, --fg, --muted, --brand, --brand-soft, --ok, --warn, --danger, --radius, --shadow }.\n"
        "· 금지: tailwind, styled-components, CSS Modules(*.module.css), 외부 폰트 CDN, 외부 이미지 URL.\n"
        "· 폰트 패밀리: Pretendard, -apple-system, BlinkMacSystemFont, 'Apple SD Gothic Neo', 'Malgun Gothic', system-ui, sans-serif\n"
        "· 카드 radius 14~18px, 섹션 여백 24~32px, 은은한 1px 테두리 + 작은 그림자.\n"
        "· 숫자는 font-variant-numeric: tabular-nums, 금액은 1,234,000원 형식.\n"
        "· :focus-visible 표시 필수, 전환 150~200ms."
    ),
    "icons": (
        "[lucide-react 아이콘 — 자주 쓰는 것만]\n"
        "· import { Plus, Search, Trash2, Pencil, Check, X, ChevronDown, ChevronRight, Calendar, Clock, Wallet, TrendingUp, TrendingDown, Users, User, Settings, Bell, Star, Heart, Bookmark, Filter, Download, Upload, MoreHorizontal, LayoutDashboard, List, BarChart3, PieChart, Circle, AlertCircle, CheckCircle2, Info, Loader2, Sun, Moon, Coffee, Flame, Target, FileText, Mail, Phone, MapPin, Link as LinkIcon, ExternalLink, Copy, ArrowLeft, ArrowRight, ArrowUpRight } from 'lucide-react';\n"
        "· 이름은 파스칼케이스 그대로. 없는 이름을 쓰면 빌드가 깨진다 — 목록 밖 아이콘은 쓰지 말고 SVG 를 직접 그린다.\n"
        "· 크기는 size={16} / 18 / 20, 색은 currentColor 를 따른다."
    ),
    "charts": (
        "[차트 — 라이브러리 없이 인라인 SVG]\n"
        "· 막대: <svg viewBox=\"0 0 320 120\"><rect .../></svg> 로 값 비율만큼 height 계산.\n"
        "· 도넛: circle r=42 stroke-dasharray={c} stroke-dashoffset 로 조각내고 stroke-linecap=\"round\".\n"
        "· 선: <polyline points={...} fill=\"none\" stroke=\"var(--brand)\" />\n"
        "· 값이 0 이면 0 나눗셈 방지(max(1, total)). 축 눈금과 <title> 툴팁을 넣는다.\n"
        "· 금지: recharts, chart.js, d3 등 외부 차트 라이브러리."
    ),
    "forms": (
        "[폼·모달]\n"
        "· 추가·수정은 모달: 라벨+input, 필수값 검증 후 저장, 오류는 필드 아래 문구.\n"
        "· 숫자 입력은 type=\"number\" + Number() 변환, 빈 값은 null 로 저장.\n"
        "· 저장 중에는 버튼 disabled + '저장 중…' 표기.\n"
        "· 삭제는 확인 모달(제목 + 되돌릴 수 없다는 문구).\n"
        "· 성공·실패는 화면 하단 토스트 2.5초, aria-live=\"polite\"."
    ),
    "responsive": (
        "[반응형]\n"
        "· 960px 이하: 사이드바 → 상단 탭 또는 하단 탭바, 카드 2열.\n"
        "· 720px 이하: 카드 1열, 표 → 카드 리스트로 바꾼다(가로 스크롤 금지), 터치 영역 40px 이상.\n"
        "· 480px 이하: 제목 18~20px, 요약 카드는 2열 그리드.\n"
        "· 고정 바는 padding-bottom: env(safe-area-inset-bottom) 를 더한다."
    ),
}

ICON_POOL = [
    ("Wallet", "지출"),
    ("TrendingUp", "성장"),
    ("Target", "목표"),
    ("Calendar", "일정"),
    ("Flame", "연속 달성"),
    ("Users", "사람"),
    ("List", "목록"),
    ("BarChart3", "통계"),
    ("Bookmark", "저장"),
    ("Coffee", "여유"),
    ("FileText", "문서"),
    ("Mail", "연락"),
]


# ── 계산기 ────────────────────────────────────────────────────────────────

_ALLOWED_BINOPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)
_ALLOWED_UNARY = (ast.UAdd, ast.USub)


def safe_calc(expression: str) -> float:
    expr = (expression or "").strip().replace(",", "").replace("×", "*").replace("÷", "/")
    if not expr or len(expr) > 200:
        raise ValueError("계산식이 비었거나 너무 깁니다.")
    expr = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", expr)

    def walk(node: ast.AST, depth: int = 0) -> float:
        if depth > 20:
            raise ValueError("식이 너무 깊습니다.")
        if isinstance(node, ast.Expression):
            return walk(node.body, depth + 1)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.BinOp) and isinstance(node.op, _ALLOWED_BINOPS):
            left, right = walk(node.left, depth + 1), walk(node.right, depth + 1)
            if isinstance(node.op, ast.Pow) and abs(right) > 12:
                raise ValueError("거듭제곱 지수가 너무 큽니다.")
            if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
                raise ValueError("0으로 나눌 수 없습니다.")
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                return left / right
            if isinstance(node.op, ast.FloorDiv):
                return left // right
            if isinstance(node.op, ast.Pow):
                return left**right
            return left % right
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, _ALLOWED_UNARY):
            value = walk(node.operand, depth + 1)
            return value if isinstance(node.op, ast.UAdd) else -value
        raise ValueError("허용되지 않은 식입니다. 숫자와 + - * / // % ** 괄호만 쓸 수 있습니다.")

    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:  # noqa: F841
        raise ValueError("계산식을 해석하지 못했습니다.") from None
    value = walk(tree)
    if not math.isfinite(value) or abs(value) > 1e15:
        raise ValueError("결과가 너무 큽니다.")
    return value


# ── 웹 문서 ───────────────────────────────────────────────────────────────

TAG_RE = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>", re.S | re.I)
ANY_TAG = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"[ \t\r\f\v]+")


def _url_guard(url: str) -> str:
    parsed = urlparse(url or "")
    if parsed.scheme not in ("http", "https"):
        raise ValueError("http 또는 https 주소만 가져올 수 있습니다.")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("주소에 호스트가 없습니다.")
    if host in ("localhost", "localhost.localdomain", "metadata.google.internal"):
        raise ValueError("내부 주소는 가져올 수 없습니다.")
    candidates: list[str] = []
    try:
        candidates.append(str(ipaddress.ip_address(host)))
    except ValueError:
        try:
            for info in socket.getaddrinfo(host, None):
                candidates.append(str(info[4][0]))
        except OSError:
            raise ValueError("호스트를 찾지 못했습니다.") from None
    for raw in candidates:
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError:
            continue
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise ValueError("내부·사설 주소는 가져올 수 없습니다.")
    return url


def html_to_text(html: str, limit: int = 20000) -> str:
    text = TAG_RE.sub(" ", html or "")
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"</(p|div|li|h[1-6]|tr)>", "\n", text, flags=re.I)
    text = ANY_TAG.sub(" ", text)
    text = (
        text.replace("&nbsp;", " ")
        .replace("&amp;", "&")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", '"')
        .replace("&#39;", "'")
    )
    lines = [WS_RE.sub(" ", ln).strip() for ln in text.splitlines()]
    out: list[str] = []
    for ln in lines:
        if not ln:
            continue
        if out and out[-1] == ln:
            continue
        out.append(ln)
        if sum(len(x) + 1 for x in out) > limit:
            break
    return "\n".join(out)[:limit]


# ── 디자인 토큰 ───────────────────────────────────────────────────────────

def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    v = (value or "").strip().lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", v or ""):
        raise ValueError("accent 는 #RRGGBB 형식이어야 합니다.")
    return int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)


def _lum(rgb: tuple[int, int, int]) -> float:
    def ch(c: int) -> float:
        s = c / 255
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = (ch(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    la, lb = _lum(a), _lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def design_tokens(accent: str, mood: str = "calm") -> dict[str, Any]:
    r, g, b = _hex_to_rgb(accent)
    hue = math.degrees(math.atan2(math.sqrt(3) * (g - b), 2 * r - g - b)) % 360
    on_accent = "#ffffff" if contrast_ratio((r, g, b), (255, 255, 255)) >= 4.5 else "#1c1917"
    tint = lambda f: "#%02x%02x%02x" % (  # noqa: E731
        int(r + (255 - r) * f),
        int(g + (255 - g) * f),
        int(b + (255 - b) * f),
    )
    mood_bg = {"calm": "#faf9f7", "warm": "#fdf8f3", "bold": "#f7f7f9"}.get(mood, "#faf9f7")
    picked = [name for name, tag in ICON_POOL][int(hue // 30) % 4 :][:3] or [n for n, _ in ICON_POOL[:3]]
    warnings = []
    ratio_on_white = round(contrast_ratio((r, g, b), (255, 255, 255)), 2)
    if ratio_on_white < 3:
        warnings.append(
            f"흰 배경에서 브랜드 색 대비가 {ratio_on_white}:1 로 낮습니다. 버튼 배경으로만 쓰고 글자색으로는 쓰지 마세요."
        )
    return {
        "variables": {
            "--bg": mood_bg,
            "--surface": "#ffffff",
            "--border": "#e7e5e4",
            "--fg": "#1c1917",
            "--muted": "#78716c",
            "--brand": accent if accent.startswith("#") else f"#{accent}",
            "--brand-soft": tint(0.86),
            "--brand-ink": on_accent,
            "--ok": "#15803d",
            "--warn": "#b45309",
            "--danger": "#b91c1c",
            "--radius": "16px",
            "--shadow": "0 1px 2px rgba(28,25,23,.06), 0 8px 24px rgba(28,25,23,.06)",
        },
        "contrast": {"onWhite": ratio_on_white, "onBrand": round(contrast_ratio((r, g, b), (255, 255, 255)), 2), "textOnBrand": on_accent},
        "icons": picked,
        "warnings": warnings,
        "cssSnippet": ":root{" + ";".join(f"{k}:{v}" for k, v in {"--brand": accent}.items()) + "}",
    }


# ── 파일 진단 ─────────────────────────────────────────────────────────────

ALLOWED_IMPORTS = {"react", "react-dom", "react-dom/client", "lucide-react"}
IMPORT_RE = re.compile(r"""^\s*import\s+(?:[^'"]*from\s*)?['"]([^'"]+)['"]""", re.M)
STORE_RE = re.compile(r"\b(localStorage|sessionStorage|indexedDB)\b")


def validate_files(files: list[dict[str, Any]]) -> dict[str, Any]:
    diagnostics: list[dict[str, Any]] = []
    paths = {str(f.get("path") or "") for f in files if isinstance(f, dict)}
    total_lines = 0

    for f in files:
        if not isinstance(f, dict):
            continue
        path = str(f.get("path") or "?")
        glow = str(f.get("content") or "")
        lines = glow.splitlines()
        total_lines += len(lines)
        if path == "src/lib/db.ts":
            diagnostics.append(
                {"code": "db_client_touched", "severity": "error", "file": path, "line": 1,
                 "message": "src/lib/db.ts 는 서버가 관리한다. 생성 결과에서 빼야 한다."}
            )
            continue
        for i, line in enumerate(lines, 1):
            code = line.split("//")[0]
            if STORE_RE.search(code):
                diagnostics.append(
                    {"code": "browser_storage", "severity": "error", "file": path, "line": i,
                     "message": f"브라우저 저장소({STORE_RE.search(code).group(1)}) 사용 — 서버 DB(src/lib/db.ts)를 써야 한다."}
                )
        for m in IMPORT_RE.finditer(glow):
            spec = m.group(1)
            if spec.startswith(".") or spec.startswith("/"):
                continue
            root = spec.split("/")[0] if not spec.startswith("@") else "/".join(spec.split("/")[:2])
            if root not in ALLOWED_IMPORTS:
                line = glow[: m.start()].count("\n") + 1
                diagnostics.append(
                    {"code": "forbidden_import", "severity": "error", "file": path, "line": line,
                     "message": f"허용되지 않은 import '{spec}' — react, react-dom, lucide-react, 상대경로만 된다."}
                )
    if "src/App.tsx" not in paths:
        diagnostics.append(
            {"code": "missing_app", "severity": "error", "file": "src/App.tsx", "line": 0,
             "message": "src/App.tsx 가 없다. 메인 컴포넌트는 반드시 src/App.tsx 여야 한다."}
        )
    has_db_use = any("useCollection" in str(f.get("content") or "") or "from './lib/db'" in str(f.get("content") or "") or 'from "../lib/db"' in str(f.get("content") or "") for f in files if isinstance(f, dict))
    if files and not has_db_use:
        diagnostics.append(
            {"code": "no_server_db", "severity": "warn", "file": "", "line": 0,
             "message": "src/lib/db.ts 를 쓰는 곳이 없다. 데이터가 새로고침 후 사라진다."}
        )
    if files and total_lines < 500:
        diagnostics.append(
            {"code": "too_small", "severity": "warn", "file": "", "line": 0,
             "message": f"전체 {total_lines}줄 — 목표는 700~1100줄이다. 화면·상태가 부족할 수 있다."}
        )
    errors = sum(1 for d in diagnostics if d["severity"] == "error")
    return {"ok": errors == 0, "errors": errors, "warnings": len(diagnostics) - errors,
            "lines": total_lines, "diagnostics": diagnostics[:40]}


# ── 실행기 ────────────────────────────────────────────────────────────────


def _run_lookup_docs(args: dict[str, Any]) -> dict[str, Any]:
    topic = str(args.get("topic") or "").strip()
    if topic not in DOCS:
        return {"ok": False, "error": f"topic 은 {', '.join(DOCS)} 중 하나여야 합니다."}
    return {"ok": True, "topic": topic, "text": DOCS[topic]}


async def _run_web_fetch(args: dict[str, Any]) -> dict[str, Any]:
    import httpx

    url = _url_guard(str(args.get("url") or ""))
    headers = {"User-Agent": "MoonBuilderDocs/1.0 (+https://oracle.moonnote.top/builder/)"}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(5.0, connect=2.5), follow_redirects=False,
                                     trust_env=False) as client:
            for _hop in range(3):
                async with client.stream("GET", url, headers=headers) as res:
                    if res.status_code in (301, 302, 303, 307, 308):
                        location = res.headers.get("location")
                        if not location:
                            return {"ok": False, "error": "리다이렉트 주소가 없습니다."}
                        url = _url_guard(str(httpx.URL(url).join(location)))  # 다음 홉도 SSRF 검사
                        continue
                    if res.status_code >= 400:
                        return {"ok": False, "error": f"HTTP {res.status_code}", "url": url}
                    chunks: list[bytes] = []
                    total = 0
                    async for chunk in res.aiter_bytes(65536):
                        total += len(chunk)
                        if total > 600_000:
                            break
                        chunks.append(chunk)
                    body = b"".join(chunks).decode(res.encoding or "utf-8", "replace")
                    ctype = res.headers.get("content-type", "")
                    text = html_to_text(body) if "html" in ctype or body.lstrip().startswith("<") else body[:20000]
                    return {"ok": True, "url": str(res.url), "status": res.status_code,
                            "chars": len(text), "text": text[:20000]}
            return {"ok": False, "error": "리다이렉트가 너무 많습니다."}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"가져오지 못했습니다: {type(exc).__name__}"}


def _run_calc(args: dict[str, Any]) -> dict[str, Any]:
    value = safe_calc(str(args.get("expression") or ""))
    return {"ok": True, "expression": args.get("expression"), "value": round(value, 6), "formatted": f"{value:,.0f}" if abs(value - round(value)) < 1e-9 else f"{value:,.2f}"}


def _run_kst_now(args: dict[str, Any]) -> dict[str, Any]:
    offset = int(args.get("offset_days") or 0)
    now = datetime.now(KST)
    target = now + timedelta(days=offset)
    weekdays = ["월", "화", "수", "목", "금", "토", "일"]
    first = target.replace(day=1)
    nxt = (first + timedelta(days=32)).replace(day=1)
    return {
        "ok": True,
        "iso": target.strftime("%Y-%m-%d"),
        "weekday": weekdays[target.weekday()],
        "weekdayKr": f"{weekdays[target.weekday()]}요일",
        "time": target.strftime("%H:%M"),
        "month": target.strftime("%Y-%m"),
        "monthFirst": first.strftime("%Y-%m-%d"),
        "monthLast": (nxt - timedelta(days=1)).strftime("%Y-%m-%d"),
        "daysInMonth": (nxt - first).days,
        "timezone": "Asia/Seoul",
    }


def _run_design_tokens(args: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, **design_tokens(str(args.get("accent") or "#4f46e5"), str(args.get("mood") or "calm"))}


def _run_app_db_schema(args: dict[str, Any]) -> dict[str, Any]:
    from . import appdb

    app_id = str(args.get("app_id") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{4,80}", app_id or ""):
        return {"ok": False, "error": "app_id 가 올바르지 않습니다."}
    info = appdb.describe(app_id)
    return {"ok": True, **info}


def _run_validate_files(args: dict[str, Any]) -> dict[str, Any]:
    files = args.get("files")
    if not isinstance(files, list):
        return {"ok": False, "error": "files 는 [{path, content}] 배열이어야 합니다."}
    return {"ok": True, **validate_files(files)}


HANDLERS: dict[str, Callable[[dict[str, Any]], Any]] = {
    "lookup_docs": _run_lookup_docs,
    "web_fetch": _run_web_fetch,
    "calc": _run_calc,
    "kst_now": _run_kst_now,
    "design_tokens": _run_design_tokens,
    "app_db_schema": _run_app_db_schema,
    "validate_files": _run_validate_files,
}


def _shrink(payload: Any) -> Any:
    try:
        text = json.dumps(payload, ensure_ascii=False)
    except Exception:  # noqa: BLE001
        return payload
    if len(text) <= MAX_TOOL_RESULT_CHARS:
        return payload
    if isinstance(payload, dict) and isinstance(payload.get("text"), str):
        payload = {**payload, "text": payload["text"][: MAX_TOOL_RESULT_CHARS // 2] + "…(생략)"}
        return payload
    return {"ok": True, "truncated": True, "text": text[:MAX_TOOL_RESULT_CHARS]}


async def call(name: str, args: dict[str, Any] | None = None, timeout_ms: int | None = None) -> dict[str, Any]:
    """도구 하나를 실행한다. 실패해도 예외를 밖으로 던지지 않는다(생성은 계속)."""
    started = time.time()
    meta = TOOL_META.get(name)
    if not meta or name not in HANDLERS:
        return {"ok": False, "error": f"알 수 없는 도구: {name}", "ms": 0}
    handler = HANDLERS[name]
    limit = (timeout_ms or meta.get("timeout_ms") or 3000) / 1000
    try:
        import asyncio

        result = handler(args if isinstance(args, dict) else {})
        if hasattr(result, "__await__"):
            result = await asyncio.wait_for(result, timeout=limit)
        payload = _shrink(result)
    except Exception as exc:  # noqa: BLE001
        payload = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    payload = dict(payload) if isinstance(payload, dict) else {"ok": True, "value": payload}
    payload.setdefault("tool", name)
    payload["ms"] = int((time.time() - started) * 1000)
    return payload
