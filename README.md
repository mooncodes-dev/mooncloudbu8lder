# Moon Builder Cloud

프롬프트 한 줄로 **React 앱 + 데이터베이스 + 로그인 + 배포 주소**를 만드는 상용 SaaS.
FastAPI(단일 프로세스) · SQLite(WAL) · esbuild · 바닐라 JS SPA로 구성된다.

- 데모: `http://127.0.0.1:8090` (`sh scripts/dev.sh`)
- 데모 계정(개발 시드, `MB_SEED_DEMO=1`): `demo@moonbuilder.cloud` / `MoonBuilder!2026` · 관리자 `admin@moonbuilder.cloud` / `MoonAdmin!2026`
- 운영에서 관리자 지정: `python3 -m server.tools.make_admin you@example.com` (가입은 항상 일반 사용자)
- 퍼블리시 앱: `/p/{slug}/` · OG 이미지 `/og/{slug}.svg` · SPA `/explore`

## 무엇이 들어 있나

| 영역 | 내용 |
|---|---|
| 인증 | 이메일+PBKDF2(260k) 가입/로그인, HttpOnly 세션 쿠키 + Bearer, CSRF 이중 제출, 역할(user/admin), 비밀번호 변경·세션 폐기 |
| 멀티테넌시 | 프로젝트·버전·퍼블리시·앱 DB 전부 소유자 격리(IDOR 404), 플랜별 앱 수·동시 생성 제한 |
| 크레딧 | `credit_ledger` 원장, `BEGIN IMMEDIATE` 원자 차감, 실패/취소 자동 환불(멱등), 402 응답 |
| 결제 | Free/Pro($19)/Studio($49), 샌드박스 체크아웃(테스트 카드), Stripe Checkout·웹훅 서명 검증, Toss 결제확인 어댑터, 영수증 |
| 파트너·추천 | 사용자별 추천 코드(`?ref=CODE`), 가입 보너스 크레딧(양쪽 +10, 멱등), 유료 결제 커미션(직접 추천 1단계·기본 25%), 파트너 대시보드(링크 복사·유입/전환·정산 요청), 어드민 요율(20~35%)·정산 승인, 퍼블리시 앱 배지 추천 링크 |
| 생성 | 33(프리미엄 파일 있으면 83) 템플릿, in-process MCP 도구 7종, `<file>` 블록 파서, 정적 검사, esbuild 컴파일, Self-Heal 1회, SSE 진행률 |
| 에디터 | 채팅 수정, 실시간 미리보기(데스크톱/모바일), 코드 트리, 앱 DB 뷰어/초기화, 버전 히스토리·복원, 퍼블리시 |
| 어드민 | 가입·MRR·생성 성공률·크레딧 흐름, 14일/6개월 차트, 사용자 플랜·크레딧·정지 조정, 퍼블리시 관리, 헬스 |
| 보안 | CSP·HSTS·nosniff·frame-ancestors, SSRF 차단 web_fetch, 입력 검증, 레이트리밋, 감사 로그, 시크릿 환경변수 분리 |

## 로컬 실행

```bash
# 1) Python 의존성
pip install -r requirements.txt

# 2) 생성 앱 빌드 런타임 (esbuild + React + 아이콘 shim)
cd runtime
npm install --omit=dev esbuild@0.24.2 react@18.3.1 react-dom@18.3.1
cp -r lucide-shim node_modules/lucide-react
cd ..

# 3) 기동 (mock 생성기 + 데모 시드)
MB_NODE_BIN=$(command -v node) sh scripts/dev.sh
# → http://127.0.0.1:8090
```

실제 모델로 생성하려면:

```bash
export MB_PROVIDER=gateway
export MB_GATEWAY_KEY=moon_sk_...            # 서버에만 보관
export MB_GATEWAY_URL=https://oracle.moonnote.top/xingchi/v1/responses
export MB_MODEL=gpt-6.3-astra
export MB_REASONING_EFFORT=max
```

## 검증

```bash
python3 -m pytest                       # 82 tests: 인증·IDOR·크레딧·결제·퍼블리시·앱DB·어드민·보안·빌드·리퍼럴
python3 server/tools/e2e.py http://127.0.0.1:8090   # 실서버 20단계 E2E
python3 scripts/verify_ui.py http://127.0.0.1:8090 /workspace/tmp/shots  # Playwright 1440/390
python3 scripts/seed_partner_demo.py http://127.0.0.1:8090             # 파트너 화면용 개발 데이터(선택)
python3 scripts/verify_partner_ui.py http://127.0.0.1:8090 /workspace/tmp/partner  # 파트너·어드민·?ref= 가입
```

Playwright는 시스템 라이브러리가 필요하다. 이 환경에서는:

```bash
export LD_LIBRARY_PATH=/workspace/.local/chromedeps/root/usr/lib/x86_64-linux-gnu:/workspace/.libs/lib
```

## 배포

### Render (권장 · 2026-12-14 라이브)

라이브: **https://mooncloudbuilder.onrender.com** — Render 3번 계정 Docker 서비스
(`srv-dcfjqka9lscs7395ml5g`, starter $7/월 + 5GB 디스크 $1.25/월, singapore).
저장소 `https://github.com/mooncodes-dev/mooncloudbu8lder` main 를 그대로 빌드한다.
운영 세부(환경변수·관리자·검증 기록)는 `config/moon_builder_cloud_render.json`.

- 관리자 부여: `MB_ADMIN_EMAILS` 에 적은 **이미 가입한** 이메일을 기동 시 관리자로 승격한다
  (`server/app/admin.py:bootstrap_admin_emails`). 서버 셸이 없는 Render 에서도 운영 가능하며,
  셸·SSH 가 있으면 `python3 -m server.tools.make_admin <email>` 도 그대로 쓸 수 있다.
- 배포: 공개 Git 저장소라 push 만으로는 자동 배포가 걸리지 않는다(GitHub App 미연결).
  `POST https://api.render.com/v1/services/<id>/deploys` 또는 대시보드 Manual Deploy 사용.
- 데모 계정 안내(`/login`)는 `MB_SEED_DEMO=1` 인 서버에서만 보인다(운영 자격증명 힌트 노출 방지).

### Render (Blueprint)

1. `render.yaml`을 Blueprint로 연결한다. Docker 이미지가 Node+Python을 함께 설치한다.
2. `MB_SECRET_KEY`는 자동 생성되고, `MB_BASE_URL`·`MB_GATEWAY_KEY`·`MB_ADMIN_EMAILS`를 채운다.
3. 디스크 `/app/data`(5GB)에 SQLite·빌드 산출물이 남는다. **uvicorn worker는 1개**여야 한다(인메모리 job 큐).
4. 헬스체크 `/healthz`, 첫 배포 후 `MB_SEED_DEMO=0` 유지.

### 오라클 VM (nginx 리버스 프록시)

```bash
git clone <repo> /opt/moon-builder-cloud && cd /opt/moon-builder-cloud
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
(cd runtime && npm install --omit=dev esbuild@0.24.2 react@18.3.1 react-dom@18.3.1 && cp -r lucide-shim node_modules/lucide-react)
cp .env.example .env   # 값 채우기 (MB_ENV=prod, MB_COOKIE_SECURE=1)
.venv/bin/python -m server.run    # systemd 권장 (Restart=always, EnvironmentFile=/opt/.../.env)
```

nginx:

```nginx
location / {
  proxy_pass http://127.0.0.1:8090;
  proxy_http_version 1.1;
  proxy_set_header Host $host;
  proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
  proxy_set_header X-Forwarded-Proto $scheme;
  proxy_buffering off;          # SSE 진행률
  proxy_read_timeout 900s;
  client_max_body_size 3m;
}
```

### Docker

```bash
docker build -t moon-builder-cloud .
docker run -p 8080:8080 -v mbc-data:/app/data \
  -e MB_ENV=prod -e MB_SECRET_KEY=... -e MB_BASE_URL=https://... \
  -e MB_PROVIDER=gateway -e MB_GATEWAY_KEY=... moon-builder-cloud
```

## 보안 검토

`docs/review-security.md`(max 추론 최종 검토)와 `docs/SECURITY-FIXES.md`(조치 내역)를 함께 본다.
치명 5건(생성 앱 동일 출처, 관리자 자동 승격, 운영 데모 시드, 공개 앱 데이터 파괴, 운영 sandbox 결제)은 모두 차단했다.

## 파트너·추천 프로그램 (1단계)

합법적인 **1단계 직접 추천** 구조만 쓴다. 가입비를 받지 않고, 하위 추천의 추천(2단계 이상)에는
어떤 수당도 지급하지 않는다.

| 구분 | 동작 |
|---|---|
| 추천 코드 | 가입 시 사용자마다 8자 코드 자동 발급(`users.referral_code`). 기존 회원은 기동 시 백필 |
| 추천 유입 | `/?ref=CODE`(배지·파트너 링크) → SPA가 코드 저장 → 가입 화면 자동 채움. `/signup?ref=CODE` 도 동일 |
| 가입 보너스 | 추천인·피추천인 각 +10크레딧(`credit_ledger.kind='referral_bonus'`, 추천 건당 1회) |
| 커미션 | 피추천인이 유료 결제하면 **직접 추천인**에게 결제액 × 요율(기본 25%, 20~35% 조정). 인보이스당 1건 |
| 정산 | 파트너가 은행·계좌·예금주·금액 요청(최소 $10, 대기 1건) → 어드민 `지급 완료`/`반려` |
| 배지 | 퍼블리시 앱 하단 'Moon Builder Cloud로 만듦' 링크에 제작자 `?ref=코드` (Free 플랜. Pro·Studio는 배지 제거) |

부정 방지: 자기 추천 차단, 정지 계정 코드 무효, 추천 건당 1회 지급(원장 중복 확인),
인보이스당 커미션 1건(UNIQUE), 사용자당 대기 정산 1건(부분 유니크 인덱스), 커미션 요율 범위 제한.

API: `GET /api/partner/summary` · `POST /api/partner/payout` · `GET /api/public/referral?code=` ·
어드민 `GET/PATCH /api/admin/partners[/{id}]` · `GET/PATCH /api/admin/payouts[/{id}]`.
설정: `MB_REFERRAL_ENABLED` · `MB_REFERRAL_BONUS_CREDITS` · `MB_PARTNER_RATE` · `MB_PAYOUT_MIN_CENTS`.

## 구조

```
server/app/        config·db·security·auth·billing·projects·appdb·generation·admin·site·seed
                   pipeline.py(3단 협업) · agent_edit.py(부분수정 코딩 에이전트) · engines.py(엔진 선택기) · muse_bridge.py(Muse 워커)
server/build.mjs   esbuild 번들러 (React/TSX → app.js/app.css)
server/replay/     Mock 생성 결과(실제 빌드되는 학습 기록 앱)
web/               SPA (index.html, app.css, app.js, pages/*.js)
runtime/           esbuild·react·react-dom·lucide shim
data/              SQLite, builds/, work/  (배포 시 볼륨)
```

## 생성 흐름

- **새 앱**: `multi-agent-team`(기본) = 3단 협업 — 1) 총괄 `gpt-6-astra` → `gpt-6.1-sol` → `gpt-6.3-astra` → `nemotron-3-ultra` → `glm-5.4` → `deepseek-v4.1-flash` → `gemini-3.1-pro`
  → 2) 백엔드 `gpt-6.1-sol` → `gpt-6.3-astra` → `gpt-6-astra` → `minimax-m3.1-flash` → `gemini-3.1-pro` → `nemotron-3-ultra` → `glm-5.4` → `deepseek-v4.1-flash` → `qwen4-35b-a3b` → `z-ai/glm-5.3-flash` → `claude-fable-5-2` → `claude-sonnet-5` → `gpt-6.2-astra` → `gpt-6.2-sol` → `gpt-6-sol` → `agnes-3.0-flash` → `inkling-2-mini` → `step-5-preview` → `laguna-xs-2.1`
  → 3) 프런트 같은 계열 체인 → 4) esbuild + self-heal. 단일 제공자가 403/429/503/타임아웃으로 죽어도 다음 제공자·모델로 자동 폴백한다
  (같은 모델 이름이 여러 업스트림에 있으면 jarvisai → openminds → kakou → … 업스트림 순서대로 시도).
  백엔드·프런트 후보 순서는 `MB_PIPELINE_BACKEND_MODELS`·`MB_PIPELINE_FRONTEND_MODELS`, 총괄 후보 순서는 `MB_PIPELINE_ARCHITECT_MODELS`,
  후보당 상한은 `MB_PIPELINE_BACKEND_TIMEOUT`·`MB_PIPELINE_FRONTEND_TIMEOUT`(각 기본 300초)로 바꾼다.
  sub2api-lite(`MB_SUB2API_MODELS`) 모델과 ow.moonnote.top(`MB_OW_MODELS`, 기본 `gemini-auto`) 모델은 체인 맨 끝 `muse-spark` 바로 앞에 폴백 후보로 붙는다.
- **ow.moonnote.top 키리스 Gemini 게이트웨이**: `MB_OW_URL`(예: `https://ow.moonnote.top/v1`)·`MB_OW_MODELS`(기본 `gemini-auto`)·`MB_OW_MODE`(chat)·`MB_OW_REASONING`·`MB_OW_KEY`(선택, 비우면 키리스 — Authorization 헤더 생략) 을 넣으면 sub2api-lite 뒤·내장 Muse 브리지 앞에 붙는다.
- **sub2api-lite 통합 게이트웨이**: `MB_SUB2API_URL`(예: `https://sub2api-lite.onrender.com/v1/chat/completions`)·`MB_SUB2API_KEY`·`MB_SUB2API_MODELS`·`MB_SUB2API_MODE`(chat)·`MB_SUB2API_REASONING` 을 넣으면 추가 업스트림(5~20) 뒤·내장 Muse 브리지 앞에 붙는다.
  같은 모델 이름(`gpt-6.2-astra`·`agnes-3.0-flash`·`poolside/laguna-xs-2.1`)은 기존 공익 키를 먼저 쓰고 sub2api-lite 가 폴백이며, `gemini-helium-auto`·`nvidia/nemotron-3-*`(BlockRun) 같은 전용 모델과 `muse-spark` 는 이 게이트웨이가 먼저 서빙한다.
  `MB_SUB2API_MODELS` 에 올린 모델은 모델 선택기·3단 협업 체인 끝(MUSE_MODEL 앞) 후보·공익 부분수정 에이전트 폴백에 자동으로 들어간다.
- **추가 업스트림**: 5번 이후는 `MB_UPSTREAM5_URL`·`_KEY`·`_MODELS`(`_MODE`=chat|responses, `_REASONING`, `_HEADERS` JSON) 또는
  `MB_UPSTREAMS_JSON`(JSON 배열)으로 임의 개수를 붙인다. 키는 환경변수로만 넣는다(코드·리포지토리 금지).
- **부분수정(기존 프로젝트 후속 수정)**: `agent_edit.py` 의 도구 호출 코딩 에이전트가 맡는다.
  모델이 `list_files`·`read_file`·`write_file`·`edit_file`·`delete_file`·`check_files`·`check_build` 를 실제로 호출하며
  파일을 읽고 고치고 검증하는 멀티턴 도구 호출 루프다(파일 블록 출력 방식이 아니다).
  업스트림은 성치(`XINGCHI_BASE_URL=https://api.xingchiapi.com/v1/responses`, Codex 클라이언트 헤더) 우선,
  실패하면 jarvisai(`gpt-6.1-sol`), 그다음 `MB_AGENT_LAST_RESORT_MODELS` 에 적은 tool-calling 가능 모델들을
  업스트림 순서대로 시도한다(같은 모델 이름의 모든 업스트림 포함, chat/completions 모드도 도구 호출로 변환해 쓴다).
  모델·강도·턴 수는 `MB_AGENT_MODELS`·`MB_AGENT_REASONING`·`MB_AGENT_MAX_TURNS`.

## 운영 메모

- **시크릿**: `MB_GATEWAY_KEY`, Stripe/Toss 키는 서버 환경변수에만 두고 클라이언트로 보내지 않는다.
- **부분수정 에이전트 키**: `XINGCHI_API_KEY`(성치)·`JARVIS_API_KEY`(폴백)·`MB_UPSTREAM5..8_KEY`(kakou·jmjmc 등)·`MB_SUB2API_KEY`(sub2api-lite)도 같은 원칙이다 — 리포지토리·이미지에 넣지 않는다.
- **프록시 신뢰**: `MB_FORWARDED_ALLOW_IPS`(기본 127.0.0.1). 레이트리밋은 `X-Forwarded-For` 첫 IP를 쓴다.
- **백업**: `data/moon-builder-cloud.sqlite`(WAL)와 `data/builds/`를 함께 백업한다.
- **확장**: 생성 job 큐가 프로세스 메모리에 있으므로 수평 확장 시 Redis 큐로 바꿔야 한다. 현재는 단일 워커 전제.
- **퍼블리시 앱 DB**: 공개 앱이 직접 쓰는 API는 앱별 공개 키로 격리하고, IP 레이트리밋·앱당 4MB/4,000건 쿼터를 건다.
- **데모 시드**: 운영(`MB_ENV=prod`)에서는 `MB_SEED_DEMO=1`이어도 기본적으로 실행하지 않는다(고정 비밀번호 계정). `MB_ALLOW_DEMO_SEED=1`을 명시해야 한다.
- **생성 앱 격리**: 퍼블리시/미리보기 문서는 CSP `sandbox allow-scripts`로 불투명 출처에서 실행된다. 생성 앱은 빌더 쿠키·API에 접근할 수 없고, 앱 데이터는 공개 키 기반 `/api/public/apps`로만 읽고 쓴다. 공개 API는 전체 삭제·초기화를 허용하지 않는다.
- **결제**: 운영에서는 `MB_ALLOW_SANDBOX_PAYMENTS=0`으로 테스트 카드 결제를 막는다. Stripe/Toss 키가 없으면 유료 전환이 503으로 실패한다.
