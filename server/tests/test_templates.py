"""템플릿 카탈로그 로더 — 기본 카탈로그 + 프리미엄 50 + 크몽 실수요 20."""
from __future__ import annotations

import json
import re
from pathlib import Path

from server.app.projects import PREMIUM_PATHS, TEMPLATE_PATHS, template_by_id, templates

ROOT = Path(__file__).resolve().parents[2]
BASE_PATH = ROOT / "server" / "templates.json"
PREMIUM_PATH = ROOT / "src" / "data" / "premium_templates_50.json"
KMONG_PATH = ROOT / "src" / "data" / "kmong_fullstack_templates.json"
COLLECTION_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


def _count(path: Path) -> int:
    return len(json.loads(path.read_text(encoding="utf-8"))["templates"])


def test_catalog_counts(client):
    body = client.get("/api/templates").json()
    expected = _count(BASE_PATH) + _count(PREMIUM_PATH) + _count(KMONG_PATH)
    assert body["count"] == expected
    assert body["count"] == len(body["templates"])
    assert body["count"] >= 103  # 최소 33 + 50 + 20 이상
    ids = [t["id"] for t in body["templates"]]
    assert len(ids) == len(set(ids)), "템플릿 id 중복"


def test_kmong_file_is_valid():
    doc = json.loads(KMONG_PATH.read_text(encoding="utf-8"))
    items = doc["templates"]
    assert len(items) == 20
    assert doc["verification"]["count"] == 20
    for item in items:
        assert item["id"] and re.fullmatch(r"[a-z0-9-]{3,48}", item["id"]), item["id"]
        assert item["title"] and item["desc"]
        assert item["kind"] in doc["kinds"], item["kind"]
        assert 3 <= len(item["collections"]) <= 5, item["collections"]
        for name in item["collections"]:
            assert COLLECTION_RE.match(name), (item["id"], name)
        # 실제 외주 납품 수준 명세인지 — 길이와 필수 요소
        prompt = item["prompt"]
        assert len(prompt) >= 900, (item["id"], len(prompt))
        for marker in ("useCollection", "seed", "CSV", "화면 잠금", "#F7F6F2", "그라데이션", "모바일"):
            assert marker in prompt, (item["id"], marker)
        assert "혁신적" in prompt  # 금지 문구로 명시되어 있어야 한다
        hangul = sum(1 for ch in prompt if "가" <= ch <= "힣")
        assert hangul >= 900, (item["id"], hangul)
        assert item["kmong"]["category"] and item["kmong"]["why"]


def test_kmong_templates_are_loaded(client):
    body = client.get("/api/templates").json()
    by_id = {t["id"]: t for t in body["templates"]}
    doc = json.loads(KMONG_PATH.read_text(encoding="utf-8"))
    for item in doc["templates"]:
        loaded = by_id.get(item["id"])
        assert loaded is not None, item["id"]
        assert loaded["source"] == KMONG_PATH.name
        assert loaded["premium"] is True
        assert loaded["title"] == item["title"]
        assert loaded["prompt"] == item["prompt"]
        assert loaded["collections"] == item["collections"]
    assert template_by_id("salon-booking-desk")["title"] == "미용실 예약·노쇼 관리"


def test_existing_premium_still_loaded(client):
    body = client.get("/api/templates").json()
    by_id = {t["id"]: t for t in body["templates"]}
    assert by_id["income-tax-estimator"]["source"] == "premium_templates_50.json"
    assert by_id["budget-tracker"].get("source") is None  # 기본 카탈로그 항목에는 source가 없다
    names = {p.name for p in TEMPLATE_PATHS}
    assert KMONG_PATH.name in names
    assert "premium_templates_50.json" in {p.name for p in PREMIUM_PATHS}


def test_categories_cover_new_templates(client):
    body = client.get("/api/templates").json()
    cats = {c["id"] for c in body["categories"]}
    used = {t["category"] for t in body["templates"] if t.get("source") == KMONG_PATH.name}
    assert used <= cats, used - cats
