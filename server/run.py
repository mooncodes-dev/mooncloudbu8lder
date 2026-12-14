"""로컬/운영 기동: python -m server.run"""
from __future__ import annotations

import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "server.app.main:app",
        host=os.environ.get("MB_HOST", "127.0.0.1"),
        port=int(os.environ.get("MB_PORT") or os.environ.get("PORT") or "8080"),
        workers=1,
        log_level=os.environ.get("MB_LOG_LEVEL", "info"),
        proxy_headers=True,
        forwarded_allow_ips=os.environ.get("MB_FORWARDED_ALLOW_IPS", "127.0.0.1"),
    )
