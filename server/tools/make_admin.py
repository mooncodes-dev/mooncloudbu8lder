"""관리자 지정 CLI.

    MB_DB_PATH=./data/moon-builder-cloud.sqlite python3 -m server.tools.make_admin someone@example.com

가입은 항상 일반 사용자로 만들어진다. 관리자 권한은 서버에 접근할 수 있는 운영자만
이 명령으로 부여한다(이메일 소유권과 무관한 자동 승격을 막기 위함).
"""
from __future__ import annotations

import sys

from server.app import db, security


def main() -> int:
    if len(sys.argv) != 2 or "@" not in sys.argv[1]:
        print("사용법: python3 -m server.tools.make_admin <email>")
        return 2
    email = security.normalize_email(sys.argv[1])
    db.init_db()
    user = db.q1("SELECT * FROM users WHERE email = ?", (email,))
    if not user:
        print(f"가입된 계정이 없습니다: {email}")
        return 1
    if user.get("role") == "admin":
        print(f"이미 관리자입니다: {email}")
        return 0
    db.update("users", user["id"], {"role": "admin", "updated_at": db.now_ms()})
    db.audit(None, "admin.bootstrap", "user", user["id"], None, {"email": email})
    print(f"관리자로 지정했습니다: {email}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
