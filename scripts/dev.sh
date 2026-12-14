#!/bin/sh
# 로컬 개발 기동 — Moon Builder Cloud
#   sh scripts/dev.sh
# 필요: Python 3.12+, Node 20+(esbuild 런타임), runtime/node_modules
set -e
cd "$(dirname "$0")/.."
export MB_ENV="${MB_ENV:-dev}"
export MB_HOST="${MB_HOST:-127.0.0.1}"
export MB_PORT="${MB_PORT:-8090}"
export MB_BASE_URL="${MB_BASE_URL:-http://127.0.0.1:8090}"
export MB_SECRET_KEY="${MB_SECRET_KEY:-dev-only-secret-key-change-me-0123456789}"
export MB_PROVIDER="${MB_PROVIDER:-mock}"
export MB_SEED_DEMO="${MB_SEED_DEMO:-1}"
export MB_NODE_BIN="${MB_NODE_BIN:-node}"
export MB_RUNTIME_DIR="${MB_RUNTIME_DIR:-$(pwd)/runtime}"
exec python3 -m server.run
