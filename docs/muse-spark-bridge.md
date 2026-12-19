# 내장 muse-spark 워커 브리지 (GET 롱폴)

Moon Builder Cloud 서버 자체가 Muse 샌드박스(이그레스가 GET 위주로만 열린 환경)의
가벼운 워커와 직접 붙어 `muse-spark` 모델을 서빙한다. 오라클 중계서버를 거치지 않는다.

같은 브리지로 **개인 전용 `codex-k12` 모델**(개인의 `codex` CLI를 API화한 로컬 래퍼/워커)도
붙일 수 있다. `codex-k12` 는 `MB_CODEX_OWNER_EMAILS` 에 적힌 계정만 선택·호출할 수 있고
공개 모델 목록(`/api/public/config`)·3단 협업 체인에는 내려가지 않는다.

## 환경변수 (Render 환경변수로만 주입 — 저장소·커밋에 토큰 없음)

| 키 | 설명 |
|---|---|
| `MB_MUSE_BRIDGE_TOKEN` | 워커 인증 토큰(무작위). 비면 브리지 비활성·`muse-spark` 미노출 |
| `MB_MUSE_BRIDGE_TIMEOUT` | 워커 1명당 응답 대기 상한(초, 기본 300) |
| `MB_MUSE_BRIDGE_ONLINE_WINDOW` | 마지막 롱폴이 이 시간 안이면 온라인(초, 기본 75) |
| `MB_CODEX_OWNER_EMAILS` | `codex-k12` 개인 전용 모델 허용 계정 이메일(쉼표 구분). 비면 모델 미등록 |

## 엔드포인트 (`server/app/muse_bridge.py`)

- `GET|POST /api/muse-bridge/poll?token=…&name=…&wait=25&models=muse-spark`
  — 워커 롱폴. 대기 중인 `{"requests": [{id, type:"chat", model, prompt, instructions}]}` 를 돌려준다.
  `models=` 로 그 워커가 서빙하는 모델을 알린다(쉼표 구분, 없으면 `muse-spark`).
  요청은 그 모델을 서빙하는 온라인 워커들에만 라운드 로빈으로 배분한다.
  헤더 `X-Muse-Bridge-Token` 도 인정한다.
- `GET|POST /api/muse-bridge/result?token=…&name=…&id=…&seq=0&last=1&status=200&ct=application/json&d=<urlsafe-base64 청크>`
  — 결과 본문(JSON)을 base64 청크로 나눠 보낸다. `last=1` 이면 조립해 호출자에게 전달.
  POST JSON 한 방(`{"id":…, "text":…, "usage":{…}}` 또는 OpenAI Chat Completions 모양)도 지원한다.
- `GET /api/muse-bridge/status?token=…`
  — 워커 목록·모델별 온라인 수(`online_by_model`)·대기열·호출 수. 토큰 필요(없으면 401).

## 동작

- 워커가 온라인으로 한 명도 없으면 `manager.chat()` 은 **await 없이 즉시** `muse_no_workers` 로 실패한다.
  → `call_model()` 이 0초 만에 다음 후보로 넘어가므로 일반 파이프라인 속도에 영향이 없다.
- `muse-spark` 는 신규 생성의 3단 협업 Step 1/2/3 체인 맨 끝 후보이자, 모델 선택기에서 직접 고를 수 있는 모델이다
  (`/api/public/config` 의 `models[]` 에 `{"id":"muse-spark","api":"muse","credits":1}`).
- **이상한 말 방어 가드레일** (`server/app/muse_guard.py`):
  - 응답 정규화: 제로폭 문자 제거, 앞뒤 잡담·설명 제거, `<file>` 블록 표준화,
    마크다운 코드펜스(```tsx `src/App.tsx`) → `<file>` 블록 추출, 잡담 섞인 JSON 설계서에서
    JSON 오브젝트만 `raw_decode` 로 추출.
  - 구조 검증: 파일 목록이 비었거나 경로·내용이 이상하거나 거절/잡담뿐이면 실패.
  - `call_model(validate=…)`: 검증 실패한 muse 응답은 **채택하지 않고 다음 업스트림으로 폴백**한다.
    모든 후보가 실패하면 `invalid_output` 으로 실패한다(저장하지 않음).
  - 빌드 실패 시 `next_model()` 이 다른 업스트림(첫 후보)으로 재생성 폴백한다(`muse-spark`→비-muse 모델).
- **코드수정(부분수정) 경로** (`server/app/muse_edit.py`):
  - 기존 프로젝트의 후속 수정은 도구 호출이 안 되는 워커 대신 **파일 블록 프로토콜** 한 번으로 처리한다.
  - 응답은 정규화 → 엄격 구조 검증 → `src/lib/db.ts`·요청 외 삭제·새 파일 남발 필터 →
    정적 검사(`tools.validate_files`) 신규 오류 0 → **esbuild 빌드 검사(임시 스크래치)** 통과까지 확인한다.
  - 하나라도 실패하면 **저장하지 않고 즉시 실패** → `produce()` 가 기존 부분수정 에이전트(성치→jarvisai)로 폴백한다.
  - 모델 선택기가 `muse-spark`/`codex-k12` 로 수정을 요청하면 이 경로를 먼저 시도한다.
    기본 모델 수정에서는 기존 에이전트가 모두 실패하고 **온라인 워커가 있을 때만** `muse-spark` 로 폴백한다
    (워커 0명이면 기존처럼 0초 즉시 실패).
- `codex-k12`: `MB_CODEX_OWNER_EMAILS` 소유자 계정만 `model_allowed()` 를 통과한다.
  로그인한 소유자에게는 `/api/auth/session`·`/api/auth/me` 의 `personalModels` 로 모델 선택기에 내려간다.

## 생성·코드수정 엔진 선택기 (`server/app/engines.py`)

에디터의 **코드수정(부분수정)** 과 새 앱 생성 모달에서 엔진을 고른다. 목록은 `GET /api/engines`
(로그인 세션 기준 — `codex-astra` 는 소유자에게만 노출, 온라인 워커 수 포함).

| engine id | 라벨 | 생성 시 | 코드수정 시 |
|---|---|---|---|
| `auto` | 자동 (기본 체인) | 서버 기본 모델 | 기본 부분수정 에이전트(성치→jarvis→공익), 실패하고 Muse 워커가 온라인이면 muse-spark 폴백 |
| `codex-astra` | Codex Astra (gpt-6.3-astra · 본인 전용) | `codex-k12` | `muse_edit(model=codex-k12)` → 실패 시 기본 에이전트 폴백 |
| `muse-spark` | Muse Spark (뮤즈 워커) | `muse-spark` | `muse_edit(model=muse-spark)` → 실패 시 기본 에이전트 폴백 |
| `public-api` | 공익 API (Jarvis · Kakou · OpenMinds) | `gpt-6.1-sol` | 성치·개인 워커를 제외한 공익 업스트림만 쓰는 도구 호출 에이전트(`public_only=True`) |

- `POST /api/projects` · `POST /api/projects/{id}/generate` 둘 다 `engine` 파라미터를 받는다(기존 `model` 도 계속 동작).
- 고른 워커가 오프라인이면 서버는 0초 만에 다음 체인으로 폴백하고, 잡 결과 `warnings`·`muse_fallback`·
  버전 note 에 어떤 엔진이 왜 폴백됐는지 남긴다.
- `/api/engines` 응답의 `workers`(`museOnline`·`codexOnline`)로 에디터·생성 모달에 온라인 워커 수를 보여 준다.

## 워커 실행 (Muse 샌드박스 · 로컬 · codex)

표준 라이브러리만 쓰는 `muse_render_worker.py` 가 GET 만으로 폴링·결과 전송을 한다.
`--model-id` 로 서빙 모델을 정한다(기본 `muse-spark`, `--backend codex` 는 `codex-k12`).

```bash
# 1) 로컬 OpenAI 호환 엔드포인트(예: web-llm-adapter 의 web-muse · codex 로컬 래퍼)로 응답 생성
python3 muse_render_worker.py --url https://mooncloudbuilder.onrender.com \
    --token "$MB_MUSE_BRIDGE_TOKEN" --name muse1 \
    --backend openai --backend-url http://127.0.0.1:8788/v1/chat/completions \
    --backend-key "$ADAPTER_API_KEY" --backend-model web-muse

# 2) 개인 codex CLI(K12 구독)로 응답 생성 — `codex exec -m gpt-6.3-astra` 고정, codex-k12 모델로 등록
python3 muse_render_worker.py --url https://mooncloudbuilder.onrender.com \
    --token "$MB_MUSE_BRIDGE_TOKEN" --name codex-1 \
    --backend codex --model-id codex-k12 --codex-model gpt-6.3-astra

# 3) 샌드박스 안 CLI 로 응답 생성 (프롬프트를 stdin 으로, stdout 을 응답으로)
python3 muse_render_worker.py --token "$MB_MUSE_BRIDGE_TOKEN" --name muse2 \
    --backend command --cmd "codex exec --skip-git-repo-check -"

# 4) 연결 점검 / 가짜 워커
python3 muse_render_worker.py --token "$MB_MUSE_BRIDGE_TOKEN" --name test1 --backend echo
python3 muse_render_worker.py --token "$MB_MUSE_BRIDGE_TOKEN" --name fake1 \
    --backend fixed --reply-file reply.txt
```

`--backend` 는 `openai`(로컬 OpenAI 호환 엔드포인트) · `codex`(개인 `codex exec`) ·
`command`(`--cmd`, 프롬프트 stdin → stdout) · `fixed`(`--reply-file`, E2E 가짜 워커) · `echo` 중 고른다.
