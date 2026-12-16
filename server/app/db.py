"""Moon Builder Cloud — SQLite 접근 계층.

단일 파일 DB(SQLite, WAL)를 프로세스 잠금으로 직렬화한다. 쓰기 트랜잭션은 `tx()`를 쓰고,
`tx()`는 `BEGIN IMMEDIATE`로 시작해 잔액 확인과 차감이 원자적으로 끝나게 한다.
"""
from __future__ import annotations

import json
import secrets
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from typing import Any, Iterator

from .config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id            TEXT PRIMARY KEY,
  email         TEXT NOT NULL UNIQUE,
  name          TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  role          TEXT NOT NULL DEFAULT 'user',
  plan          TEXT NOT NULL DEFAULT 'free',
  credits       INTEGER NOT NULL DEFAULT 0,
  status        TEXT NOT NULL DEFAULT 'active',
  referral_code TEXT,
  referred_by   TEXT,
  partner_rate  INTEGER NOT NULL DEFAULT 25,
  created_at    INTEGER NOT NULL,
  updated_at    INTEGER NOT NULL,
  last_login_at INTEGER
);

CREATE TABLE IF NOT EXISTS sessions (
  id           TEXT PRIMARY KEY,
  user_id      TEXT NOT NULL,
  token_hash   TEXT NOT NULL UNIQUE,
  created_at   INTEGER NOT NULL,
  expires_at   INTEGER NOT NULL,
  last_seen_at INTEGER,
  ip           TEXT,
  user_agent   TEXT,
  revoked_at   INTEGER
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS projects (
  id              TEXT PRIMARY KEY,
  user_id         TEXT NOT NULL,
  name            TEXT NOT NULL,
  title           TEXT,
  description     TEXT,
  template_id     TEXT,
  files_json      TEXT NOT NULL DEFAULT '[]',
  status          TEXT NOT NULL DEFAULT 'draft',
  current_version INTEGER NOT NULL DEFAULT 0,
  slug            TEXT UNIQUE,
  public_key      TEXT NOT NULL UNIQUE,
  published_at    INTEGER,
  published_bytes INTEGER NOT NULL DEFAULT 0,
  views           INTEGER NOT NULL DEFAULT 0,
  og_image        TEXT,
  created_at      INTEGER NOT NULL,
  updated_at      INTEGER NOT NULL,
  deleted_at      INTEGER
);
CREATE INDEX IF NOT EXISTS idx_projects_user ON projects (user_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_projects_slug ON projects (slug);

CREATE TABLE IF NOT EXISTS project_versions (
  id         TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  version_no INTEGER NOT NULL,
  files_json TEXT NOT NULL,
  title      TEXT,
  prompt     TEXT,
  note       TEXT,
  build_ok   INTEGER NOT NULL DEFAULT 0,
  size_bytes INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL,
  UNIQUE (project_id, version_no)
);
CREATE INDEX IF NOT EXISTS idx_versions_project ON project_versions (project_id, version_no DESC);

CREATE TABLE IF NOT EXISTS jobs (
  id              TEXT PRIMARY KEY,
  project_id      TEXT,
  user_id         TEXT NOT NULL,
  kind            TEXT NOT NULL,
  status          TEXT NOT NULL,
  stage           TEXT NOT NULL,
  detail          TEXT,
  error_json      TEXT,
  result_json     TEXT,
  credits_charged INTEGER NOT NULL DEFAULT 0,
  provider        TEXT,
  model           TEXT,
  usage_json      TEXT,
  created_at      INTEGER NOT NULL,
  started_at      INTEGER,
  finished_at     INTEGER
);
CREATE INDEX IF NOT EXISTS idx_jobs_user ON jobs (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_project ON jobs (project_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs (status, created_at DESC);

CREATE TABLE IF NOT EXISTS job_prompts (
  job_id TEXT PRIMARY KEY,
  prompt TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS credit_ledger (
  id            TEXT PRIMARY KEY,
  user_id       TEXT NOT NULL,
  delta         INTEGER NOT NULL,
  kind          TEXT NOT NULL,
  balance_after INTEGER NOT NULL,
  ref_type      TEXT,
  ref_id        TEXT,
  note          TEXT,
  created_at    INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ledger_user ON credit_ledger (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS invoices (
  id            TEXT PRIMARY KEY,
  number        TEXT NOT NULL UNIQUE,
  user_id       TEXT NOT NULL,
  provider      TEXT NOT NULL,
  provider_ref  TEXT,
  plan          TEXT NOT NULL,
  amount_cents  INTEGER NOT NULL,
  currency      TEXT NOT NULL DEFAULT 'USD',
  status        TEXT NOT NULL,
  period_start  INTEGER,
  period_end    INTEGER,
  receipt_url   TEXT,
  created_at    INTEGER NOT NULL,
  paid_at       INTEGER
);
CREATE INDEX IF NOT EXISTS idx_invoices_user ON invoices (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_invoices_status ON invoices (status, created_at DESC);

CREATE TABLE IF NOT EXISTS checkout_sessions (
  id           TEXT PRIMARY KEY,
  user_id      TEXT NOT NULL,
  plan         TEXT NOT NULL,
  provider     TEXT NOT NULL,
  amount_cents INTEGER NOT NULL,
  currency     TEXT NOT NULL DEFAULT 'USD',
  status       TEXT NOT NULL,
  created_at   INTEGER NOT NULL,
  expires_at   INTEGER,
  completed_at INTEGER,
  invoice_id   TEXT,
  meta_json    TEXT
);
CREATE INDEX IF NOT EXISTS idx_checkout_user ON checkout_sessions (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS app_records (
  seq        INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id TEXT NOT NULL,
  collection TEXT NOT NULL,
  item_id    TEXT NOT NULL,
  data       TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  UNIQUE (project_id, collection, item_id)
);
CREATE INDEX IF NOT EXISTS idx_records_app ON app_records (project_id, collection, updated_at DESC);

CREATE TABLE IF NOT EXISTS app_meta (
  project_id TEXT NOT NULL,
  key        TEXT NOT NULL,
  value      TEXT,
  PRIMARY KEY (project_id, key)
);

CREATE TABLE IF NOT EXISTS referrals (
  id            TEXT PRIMARY KEY,
  referrer_id   TEXT NOT NULL,
  referee_id    TEXT NOT NULL UNIQUE,
  code          TEXT NOT NULL,
  bonus_credits INTEGER NOT NULL DEFAULT 0,
  created_at    INTEGER NOT NULL,
  converted_at  INTEGER,
  first_invoice TEXT
);
CREATE INDEX IF NOT EXISTS idx_referrals_referrer ON referrals (referrer_id, created_at DESC);

-- 어필리에이트 커미션 원장. 인보이스 하나당 1건(멱등), 1단계 직접 추천에만 생성된다.
CREATE TABLE IF NOT EXISTS commissions (
  id           TEXT PRIMARY KEY,
  referrer_id  TEXT NOT NULL,
  referee_id   TEXT NOT NULL,
  invoice_id   TEXT NOT NULL UNIQUE,
  base_cents   INTEGER NOT NULL,
  rate         INTEGER NOT NULL,
  amount_cents INTEGER NOT NULL,
  created_at   INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_commissions_referrer ON commissions (referrer_id, created_at DESC);

-- 정산 요청. 사용자당 대기(pending) 1건까지만 허용한다(부분 유니크 인덱스는 init_db에서 만든다).
CREATE TABLE IF NOT EXISTS payout_requests (
  id             TEXT PRIMARY KEY,
  user_id        TEXT NOT NULL,
  amount_cents   INTEGER NOT NULL,
  bank           TEXT NOT NULL,
  account_number TEXT NOT NULL,
  holder         TEXT NOT NULL,
  status         TEXT NOT NULL DEFAULT 'pending',
  reason         TEXT,
  created_at     INTEGER NOT NULL,
  reviewed_at    INTEGER,
  reviewed_by    TEXT
);
CREATE INDEX IF NOT EXISTS idx_payouts_user ON payout_requests (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_payouts_status ON payout_requests (status, created_at DESC);

CREATE TABLE IF NOT EXISTS audit_log (
  id          TEXT PRIMARY KEY,
  actor_id    TEXT,
  action      TEXT NOT NULL,
  target_type TEXT,
  target_id   TEXT,
  ip          TEXT,
  meta_json   TEXT,
  created_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log (created_at DESC);

CREATE TABLE IF NOT EXISTS rate_events (
  key      TEXT NOT NULL,
  at       INTEGER NOT NULL,
  amount   INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_rate_key ON rate_events (key, at);
"""

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None


def now_ms() -> int:
    return int(time.time() * 1000)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def connect() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        settings.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(settings.db_path), timeout=20, check_same_thread=False, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=20000")
        conn.execute("PRAGMA foreign_keys=ON")
        _conn = conn
    return _conn


def init_db() -> None:
    with _lock:
        conn = connect()
        conn.executescript(SCHEMA)
        # 구버전 호환용 마이그레이션(멱등).
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(projects)").fetchall()}
        for name, ddl in (("og_image", "TEXT"), ("description", "TEXT")):
            if name not in cols:
                conn.execute(f"ALTER TABLE projects ADD COLUMN {name} {ddl}")
        jcols = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)").fetchall()}
        if "model" not in jcols:
            conn.execute("ALTER TABLE jobs ADD COLUMN model TEXT")
        ucols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
        if "plan_renews_at" not in ucols:
            conn.execute("ALTER TABLE users ADD COLUMN plan_renews_at INTEGER")
        for name, ddl in (("referral_code", "TEXT"), ("referred_by", "TEXT"),
                          ("partner_rate", "INTEGER NOT NULL DEFAULT 25")):
            if name not in ucols:
                conn.execute(f"ALTER TABLE users ADD COLUMN {name} {ddl}")
        # 참조 무결성·중복 방지 인덱스는 컬럼 추가 뒤에 만든다(구버전 DB 대응).
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_referral_code "
                     "ON users (referral_code) WHERE referral_code IS NOT NULL")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_payouts_one_pending "
                     "ON payout_requests (user_id) WHERE status = 'pending'")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ledger_ref ON credit_ledger (user_id, kind, ref_type, ref_id)")
        backfill_referral_codes(conn)


REFERRAL_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 0/O/1/I 제외


def new_referral_code(conn: sqlite3.Connection | None = None) -> str:
    """겹치지 않는 8자 추천 코드. 호출자의 쓰기 트랜잭션 안에서 쓴다."""
    conn = conn or connect()
    for _ in range(40):
        code = "".join(secrets.choice(REFERRAL_ALPHABET) for _ in range(8))
        if not conn.execute("SELECT 1 FROM users WHERE referral_code = ?", (code,)).fetchone():
            return code
    raise RuntimeError("추천 코드를 발급할 수 없습니다.")


def backfill_referral_codes(conn: sqlite3.Connection) -> None:
    """기존 회원에게도 추추천 코드를 발급한다(기동 시 1회, 멱등)."""
    rows = conn.execute("SELECT id FROM users WHERE referral_code IS NULL OR referral_code = ''").fetchall()
    for row in rows:
        try:
            conn.execute("UPDATE users SET referral_code = ? WHERE id = ? AND referral_code IS NULL",
                         (new_referral_code(conn), row["id"]))
        except sqlite3.IntegrityError:
            continue


def close_db() -> None:
    global _conn
    with _lock:
        if _conn is not None:
            _conn.close()
            _conn = None


def reset_for_tests(path: str | None = None) -> None:
    """테스트에서 DB 파일을 갈아끼울 때 사용한다."""
    global _conn
    close_db()
    if path:
        from pathlib import Path

        settings.db_path = Path(path)
        settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    init_db()


def q(sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
    with _lock:
        rows = connect().execute(sql, tuple(params)).fetchall()
    return [dict(r) for r in rows]


def q1(sql: str, params: tuple | list = ()) -> dict[str, Any] | None:
    rows = q(sql, params)
    return rows[0] if rows else None


def x(sql: str, params: tuple | list = ()) -> int:
    """단일 쓰기. rowcount 반환."""
    with _lock:
        conn = connect()
        cur = conn.execute(sql, tuple(params))
        return cur.rowcount if cur.rowcount is not None else 0


def insert(table: str, data: dict[str, Any]) -> None:
    keys = list(data)
    sql = f"INSERT INTO {table} ({', '.join(keys)}) VALUES ({', '.join(['?'] * len(keys))})"
    x(sql, [data[k] for k in keys])


def update(table: str, row_id: str, data: dict[str, Any], id_col: str = "id") -> int:
    if not data:
        return 0
    keys = list(data)
    sql = f"UPDATE {table} SET {', '.join(f'{k} = ?' for k in keys)} WHERE {id_col} = ?"
    return x(sql, [data[k] for k in keys] + [row_id])


@contextmanager
def tx() -> Iterator[sqlite3.Connection]:
    """쓰기 트랜잭션. 중첩 호출은 같은 트랜잭션에 합류한다."""
    with _lock:
        conn = connect()
        if conn.in_transaction:
            yield conn
            return
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except Exception:
            conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")


def audit(actor_id: str | None, action: str, target_type: str | None = None,
          target_id: str | None = None, ip: str | None = None, meta: dict | None = None) -> None:
    insert("audit_log", {
        "id": new_id("aud"),
        "actor_id": actor_id,
        "action": action,
        "target_type": target_type,
        "target_id": target_id,
        "ip": ip,
        "meta_json": json.dumps(meta or {}, ensure_ascii=False)[:4000],
        "created_at": now_ms(),
    })


def db_size() -> int:
    try:
        return settings.db_path.stat().st_size
    except OSError:
        return 0
