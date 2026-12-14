FROM node:20-bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-pip ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./requirements.txt
RUN pip3 install --no-cache-dir --break-system-packages -r requirements.txt

# 생성 앱의 번들 런타임(esbuild + React). lock이 없으므로 버전을 고정한다.
COPY runtime/package.json ./runtime/package.json
RUN cd runtime \
    && npm install --omit=dev --no-audit --no-fund \
       esbuild@0.24.2 react@18.3.1 react-dom@18.3.1 \
    && npm cache clean --force

# lucide-react 호환 shim (오프라인 아이콘 세트)
COPY runtime/lucide-shim ./runtime/node_modules/lucide-react

COPY . .

RUN mkdir -p /app/data /app/data/builds \
    && chown -R node:node /app/data /app/runtime /app/data/builds

ENV MB_ENV=prod \
    MB_HOST=0.0.0.0 \
    MB_NODE_BIN=node \
    MB_RUNTIME_DIR=/app/runtime \
    MB_DATA_DIR=/app/data \
    MB_SEED_DEMO=0 \
    MB_ALLOW_SANDBOX_PAYMENTS=0 \
    PYTHONUNBUFFERED=1 \
    HOME=/app

USER node
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8080/healthz || exit 1

CMD ["python3", "-m", "server.run"]
