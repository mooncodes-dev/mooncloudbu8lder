# Moon Builder Cloud — 제품·기술 명세 (구현 계약)

> 이 문서는 `projects/moon-builder-cloud/` 구현의 단일 기준이다. 여기 적힌 경로·API·필드명·문구 톤을
> 그대로 지킨다. 새 파일을 만들 때는 아래 "파일 지도"를 따른다.

## 0. 제품 한 줄

프롬프트 한 줄로 **DB·로그인·호스팅이 붙은 진짜 웹앱**을 만들고 바로 배포하는 상용 SaaS.
한국어 UI. 브랜드: **Moon Builder Cloud**.

- 도메인 예: `https://builder.moonnote.cloud` (환경변수 `MB_BASE_URL`).
- 퍼블리시 앱 주소: `{MB_BASE_URL}/p/{slug}/`.
- 톤: 한국어 반말 아님, 제품 UI는 정중한 `-세요` 체. 과장 없이 구체적으로.
- **디자인 원칙(사용자 확정): GPT향 AI 슬롭 금지.** 보라/인디고 그라데이션, 네온 글로우,
  이모지 아이콘 3열 피처 카드, 알약 배지 도배, "혁신적/올인원/스마트한/Lorem" 추상 카피를 쓰지 않는다.
  Linear·Stripe·Notion·Vercel처럼 **절제된 팔레트 + 1px hairline + 타이포 위계 + 단일 포인트 컬러**.
- 비주얼 시스템(고정): 종이빛 오프화이트 `#F7F6F2`, 표면 `#FFFFFF`, 잉크 `#111110`,
  보조 텍스트 `#6B6A64`, hairline `#E4E1D8`, **단일 포인트 딥 그린 `#1F5C48`**,
  상태색 `#B4762A`(주의)·`#A33A2B`(위험). radius 10px(버튼 8px), 그림자는 거의 쓰지 않고 보더로 구분.
- 타이포: Pretendard → Apple SD Gothic Neo → Malgun Gothic → system-ui. 디스플레이 700,
  letter-spacing -0.02em, 본문 15~16px/1.65. 숫자는 `tabular-nums`. 이모지 대신 1.5px 선 아이콘.
- 레이아웃: 좌측 정렬 에디토리얼. 최대 1200px, 섹션 간 96~128px, 비대칭 히어로(카피 + 실제 제품 목업).
  카드 남발 대신 구분선과 여백으로 구조를 만든다.

## 1. 파일 지도

```
projects/moon-builder-cloud/
├─ PROJECT_SPEC.md            (이 문서)
├─ README.md                  배포·운영 가이드 (오라클/Render/Docker)
├─ .env.example
├─ Dockerfile
├─ render.yaml
├─ requirements.txt
├─ pytest.ini
├─ server/
│  ├─ run.py                  uvicorn 기동 (python -m server.run)
│  ├─ build.mjs               esbuild 번들러 (React/TSX → app.js/app.css)
│  ├─ requirements.txt
│  ├─ templates.json          43종 템플릿 카탈로그(업종 10 + 기본 33, 프리미엄 50 병합 → 93종)
│  ├─ replay/sample_app.py    Mock/Replay 생성 결과 (실제로 빌드되는 React 앱 파일들)
│  ├─ app/
│  │  ├─ __init__.py
│  │  ├─ config.py            환경설정 + 요금제 상수
│  │  ├─ db.py                SQLite 스키마·연결·트랜잭션 헬퍼
│  │  ├─ security.py          비밀번호 해시·토큰·CSRF·서명
│  │  ├─ deps.py              인증 의존성(get_current_user, require_admin, csrf)
│  │  ├─ auth.py              /api/auth/*
│  │  ├─ billing.py           /api/billing/* + 크레딧 원장 + Stripe/Toss 어댑터
│  │  ├─ referrals.py         /api/partner/* + 추천 보너스·결제 커미션·정산(1단계)
│  │  ├─ projects.py          /api/projects/* + 버전 + 퍼블리시 + DB 뷰어
│  │  ├─ appdb.py             앱 데이터 저장소 (소유자 API + 공개 앱 API)
│  │  ├─ generation.py        생성 job·SSE·provider(mock/gateway)·self-heal
│  │  ├─ prompt.py            생성 시스템 프롬프트 (기존 v0.5.0 계승)
│  │  ├─ tools.py             in-process MCP 도구 7종 (복사됨)
│  │  ├─ mcp.py               /api/mcp JSON-RPC (도구 목록/호출)
│  │  ├─ admin.py             /api/admin/*
│  │  ├─ site.py              SPA 서빙·퍼블리시 페이지·OG 메타·sitemap
│  │  ├─ seed.py              데모 시드 (MB_SEED_DEMO=1)
│  │  └─ main.py              FastAPI 앱 조립·미들웨어·예외 처리
│  ├─ tests/                  pytest (test_auth.py, test_projects.py, test_credits.py,
│  │                          test_billing.py, test_appdb.py, test_admin.py, test_security.py,
│  │                          test_build.py, conftest.py)
│  └─ tools/e2e.py            실서버 E2E 시나리오 (httpx)
├─ web/
│  ├─ index.html              SPA 셸
│  ├─ app.css                 디자인 시스템 + 전체 화면 스타일
│  ├─ app.js                  라우터·API 클라이언트·공용 컴포넌트·부트스트랩
│  ├─ pages/*.js              화면 모듈 (landing, auth, dashboard, templates, template-preview,
│  │                          editor, billing, checkout, admin, legal, explore)
│  └─ assets/*.svg            로고·파비콘·일러스트
└─ runtime/                   로컬 esbuild 런타임 (node_modules 심볼릭 링크, 배포엔 미포함)
```

## 2. 인증·세션·보안

- 비밀번호: PBKDF2-HMAC-SHA256, 260,000회, 16바이트 salt, `pbkdf2_sha256$260000$<salt_b64>$<hash_b64>`.
  비교는 `hmac.compare_digest`. 최소 8자 + 영문·숫자 각 1자 이상.
- 세션 토큰: `secrets.token_urlsafe(32)`. DB에는 `sha256(token)`만 저장(`sessions.token_hash`).
  쿠키 `mb_session`: `HttpOnly; SameSite=Lax; Path=/; Max-Age=2592000` + `Secure`(prod).
  응답 JSON에도 `token`을 주어 API 클라이언트(Bearer)가 쓸 수 있게 한다.
- Bearer: `Authorization: Bearer <token>`.
- CSRF: 쿠키 인증 + 비-GET 요청은 `X-CSRF-Token` 헤더가 쿠키 `mb_csrf` 값과 같아야 한다.
  Bearer 인증이면 CSRF 면제. 로그인/회원가입도 CSRF 면제(토큰 발급 전).
- 로그인 실패 메시지는 이메일 존재 여부를 숨긴다: `이메일 또는 비밀번호가 올바르지 않습니다.`
- 로그인 레이트리밋: IP+이메일 15분 10회, IP 1시간 40회. 회원가입: IP 1시간 5회.
- 로그아웃은 세션 revoke. 비밀번호 변경 시 본인 세션 제외 전부 revoke.
- 역할: `user`, `admin`. 어드민은 `MB_ADMIN_EMAILS`(콤마) 또는 users.role.
- 보안 헤더(모든 응답): `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`(퍼블리시/프리뷰는 SAMEORIGIN),
  `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy: geolocation=(), microphone=(), camera=()`,
  CSP: `default-src 'self'; img-src 'self' data: blob: https:; style-src 'self' 'unsafe-inline';
  script-src 'self'; connect-src 'self'; frame-src 'self'; font-src 'self' data:; object-src 'none';
  base-uri 'none'; form-action 'self'; frame-ancestors 'none'`. 퍼블리시/프리뷰 경로만 `frame-ancestors 'self'`.
- 비밀 값은 절대 로그·응답에 넣지 않는다. 게이트웨이 키는 서버 환경변수에만.

## 3. 요금제·크레딧·결제

`config.PLANS`:

| id | 이름 | 가격 | 크레딧 | 앱 수 | 커스텀 슬러그 | 배지 | 동시 생성 |
|---|---|---|---|---|---|---|---|
| free | Free | $0 | 가입 시 5 | 2 | ✗ | 표시 | 1 |
| pro | Pro | $19/월 | 100/월 | 20 | ✓ | 제거 | 2 |
| studio | Studio | $49/월 | 400/월 | 무제한(None) | ✓ | 제거 | 4 |

- 크레딧: 생성 1회 = 1크레딧, AI 수정 1회 = 1크레딧, 수동 코드 저장/빌드·퍼블리시·DB는 무료.
- 원장 `credit_ledger`: 모든 증감은 **하나의 트랜잭션**(`BEGIN IMMEDIATE`)에서
  잔액 확인 → 차감 → `balance_after` 기록. 잔액 부족이면 아무것도 쓰지 않고 **402**
  `{"error":{"code":"insufficient_credits","message":"크레딧이 부족합니다.","required":1,"balance":0}}`.
- 생성 실패·취소 시 자동 환불 1건(`kind='refund'`, 멱등: 같은 job에 환불 1회만).
- 가입 시 5크레딧 + `kind='signup'` 원장 1건.
- 체크아웃: `POST /api/billing/checkout {plan, provider}`.
  provider `sandbox`(기본, 데모) / `stripe` / `toss`.
  - sandbox: `checkout_sessions` 행 생성 → `/checkout/{id}` 페이지 → `POST /api/billing/checkout/{id}/pay`
    카드 검증(테스트 카드 `4242 4242 4242 4242` 성공, `4000 0000 0000 0002` 거절) →
    인보이스 `paid` + 플랜 업그레이드 + 크레딧 적립(월 크레딧을 **잔액에 더함**, 최대 2개월분 보관) + 원장.
    같은 세션 재결제는 멱등(이미 paid면 기존 인보이스 반환).
  - stripe: `https://api.stripe.com/v1/checkout/sessions` 생성(가격은 `price_data` 인라인),
    `success_url={base}/app/billing?checkout=success&session_id={CHECKOUT_SESSION_ID}`.
    웹훅 `POST /api/billing/webhook/stripe` — `Stripe-Signature` HMAC-SHA256(t=,v1=) 검증,
    `checkout.session.completed`/`invoice.paid` 처리. 키 없으면 503 `provider_not_configured`.
  - toss: `POST https://api.tosspayments.com/v1/payments/confirm` (Basic base64(secret_key:)),
    `orderId`=checkout id, 금액 KRW 환산(USD×1400, 정수). 웹훅 `POST /api/billing/webhook/toss`.
- MRR: 활성 유료 구독 수 × 월 가격. 어드민 개요에 표시.
- 인보이스: `MB-2026-000123` 형식 번호, `receipt_url`은 `/app/billing/receipts/{id}`(HTML 영수증).

## 4. 데이터베이스 (SQLite, WAL)

`db.init_db()`가 아래를 만든다. 모든 시각은 epoch ms(INTEGER).

```sql
users(id TEXT PK, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL, password_hash TEXT NOT NULL,
      role TEXT NOT NULL DEFAULT 'user', plan TEXT NOT NULL DEFAULT 'free', credits INTEGER NOT NULL DEFAULT 0,
      status TEXT NOT NULL DEFAULT 'active', referral_code TEXT, referred_by TEXT,
      partner_rate INTEGER NOT NULL DEFAULT 25,
      created_at INTEGER, updated_at INTEGER, last_login_at INTEGER)
sessions(id TEXT PK, user_id TEXT NOT NULL, token_hash TEXT UNIQUE NOT NULL, created_at INTEGER,
         expires_at INTEGER, last_seen_at INTEGER, ip TEXT, user_agent TEXT, revoked_at INTEGER)
projects(id TEXT PK, user_id TEXT NOT NULL, name TEXT NOT NULL, title TEXT, description TEXT, template_id TEXT,
         files_json TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL DEFAULT 'draft',
         current_version INTEGER NOT NULL DEFAULT 0, slug TEXT UNIQUE, public_key TEXT UNIQUE NOT NULL,
         published_at INTEGER, published_bytes INTEGER NOT NULL DEFAULT 0, views INTEGER NOT NULL DEFAULT 0,
         og_image TEXT, created_at INTEGER, updated_at INTEGER, deleted_at INTEGER)
project_versions(id TEXT PK, project_id TEXT NOT NULL, version_no INTEGER NOT NULL, files_json TEXT NOT NULL,
                 title TEXT, prompt TEXT, note TEXT, build_ok INTEGER NOT NULL DEFAULT 0, size_bytes INTEGER,
                 created_at INTEGER, UNIQUE(project_id, version_no))
jobs(id TEXT PK, project_id TEXT, user_id TEXT NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL,
     stage TEXT NOT NULL, detail TEXT, error_json TEXT, result_json TEXT, credits_charged INTEGER DEFAULT 0,
     provider TEXT, usage_json TEXT, created_at INTEGER, started_at INTEGER, finished_at INTEGER)
credit_ledger(id TEXT PK, user_id TEXT NOT NULL, delta INTEGER NOT NULL, kind TEXT NOT NULL,
              balance_after INTEGER NOT NULL, ref_type TEXT, ref_id TEXT, note TEXT, created_at INTEGER)
invoices(id TEXT PK, number TEXT UNIQUE, user_id TEXT NOT NULL, provider TEXT NOT NULL, provider_ref TEXT,
         plan TEXT NOT NULL, amount_cents INTEGER NOT NULL, currency TEXT NOT NULL DEFAULT 'USD',
         status TEXT NOT NULL, period_start INTEGER, period_end INTEGER, receipt_url TEXT,
         created_at INTEGER, paid_at INTEGER)
checkout_sessions(id TEXT PK, user_id TEXT NOT NULL, plan TEXT NOT NULL, provider TEXT NOT NULL,
                  amount_cents INTEGER NOT NULL, currency TEXT NOT NULL DEFAULT 'USD', status TEXT NOT NULL,
                  created_at INTEGER, expires_at INTEGER, completed_at INTEGER, invoice_id TEXT, meta_json TEXT)
app_records(seq INTEGER PK AUTOINCREMENT, project_id TEXT NOT NULL, collection TEXT NOT NULL,
            item_id TEXT NOT NULL, data TEXT NOT NULL, created_at INTEGER, updated_at INTEGER,
            UNIQUE(project_id, collection, item_id))
app_meta(project_id TEXT, key TEXT, value TEXT, PRIMARY KEY(project_id, key))
audit_log(id TEXT PK, actor_id TEXT, action TEXT NOT NULL, target_type TEXT, target_id TEXT,
          ip TEXT, meta_json TEXT, created_at INTEGER)
referrals(id TEXT PK, referrer_id TEXT NOT NULL, referee_id TEXT NOT NULL UNIQUE, code TEXT NOT NULL,
          bonus_credits INTEGER NOT NULL DEFAULT 0, created_at INTEGER, converted_at INTEGER, first_invoice TEXT)
commissions(id TEXT PK, referrer_id TEXT NOT NULL, referee_id TEXT NOT NULL, invoice_id TEXT NOT NULL UNIQUE,
            base_cents INTEGER NOT NULL, rate INTEGER NOT NULL, amount_cents INTEGER NOT NULL, created_at INTEGER)
payout_requests(id TEXT PK, user_id TEXT NOT NULL, amount_cents INTEGER NOT NULL, bank TEXT NOT NULL,
                account_number TEXT NOT NULL, holder TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
                reason TEXT, created_at INTEGER, reviewed_at INTEGER, reviewed_by TEXT)
```

인덱스: `projects(user_id, updated_at DESC)`, `projects(slug)`, `jobs(user_id, created_at DESC)`,
`jobs(project_id, created_at DESC)`, `credit_ledger(user_id, created_at DESC)`,
`app_records(project_id, collection, updated_at DESC)`, `invoices(user_id, created_at DESC)`,
`users(referral_code) UNIQUE WHERE NOT NULL`, `referrals(referrer_id, created_at DESC)`,
`commissions(referrer_id, created_at DESC)`, `payout_requests(user_id) UNIQUE WHERE status='pending'`.

## 5. API 계약 (모두 `/api`)

공통 오류: `{"error":{"code":"...","message":"한국어","hint":"선택"}}`. 401/403/404/402/409/422/429/500.
성공 목록은 `{"items":[...]}`. 사용자 객체는 `id,email,name,role,plan,credits,createdAt` (password_hash 금지).

### auth
- `POST /api/auth/signup {email,name,password}` → 201 `{user, token, csrf}` (+쿠키)
- `POST /api/auth/login {email,password}` → `{user, token, csrf}`
- `POST /api/auth/logout` → `{ok:true}`
- `GET /api/auth/me` → `{user, plan, limits, usage:{projects, creditsSpent, generations}}`
- `POST /api/auth/password {currentPassword,newPassword}` → `{ok:true}`
- `PATCH /api/auth/profile {name}` → `{user}`

### projects
- `GET /api/projects` → `{items:[{id,name,title,status,slug,url,templateId,updatedAt,views,publishedAt}]}`
- `POST /api/projects {name?, prompt, templateId?}` → 201 `{project, jobId}` (1크레딧, 앱 수 제한 검사)
- `GET /api/projects/{id}` → `{project, files, versions, activeJob}`
- `PATCH /api/projects/{id} {name?,description?}`
- `DELETE /api/projects/{id}` → 소프트 삭제 + 퍼블리시 해제
- `POST /api/projects/{id}/generate {prompt}` → `{jobId}` (1크레딧)
- `POST /api/projects/{id}/build {files}` → 컴파일 결과 (무료, 버전 생성)
- `GET /api/projects/{id}/versions` / `POST /api/projects/{id}/versions/{no}/restore`
- `POST /api/projects/{id}/publish {slug?}` → `{slug,url}` (플랜 검사: 커스텀 슬러그)
- `DELETE /api/projects/{id}/publish`
- `GET /api/projects/{id}/db` → `{collections:[{name,count,bytes}],total,bytes}`
- `GET /api/projects/{id}/db/{collection}?limit&offset&sort&order&q&filter` → `{items,count,total}`
- `POST /api/projects/{id}/db/{collection}` / `PATCH|PUT|DELETE .../{itemId}` / `DELETE .../{collection}`
- `POST /api/projects/{id}/db/_reset {collection?}` / `POST .../{collection}/_seed {items}`
- `GET /api/jobs/{jobId}` → `{status,stage,detail,elapsed,result?,error?}`
- `GET /api/jobs/{jobId}/events` → `text/event-stream` (`event: progress` data JSON, 15초마다 ping)

### templates / public
- `GET /api/templates` → `{categories, kinds, items}` (정적 JSON, 캐시 1h)
- `GET /api/public/stats` → `{users, projects, published, generations, uptimeDays}`
- `GET /api/public/gallery?limit=12` → 최근 퍼블리시 앱 `{slug,title,description,views,updatedAt,thumbnail}`
- `GET /api/public/apps/{publicKey}` 및 `/{publicKey}/{collection}[/{itemId}]`, `_seed`, `_reset`
  — 퍼블리시/프리뷰 앱 전용. CORS `*`, 쿠키 무시, 레이트리밋 IP 10분 600회, 앱당 4MB/4000건.

### billing / admin
- `GET /api/billing/plans` / `GET /api/billing/me` / `GET /api/billing/ledger?limit=50`
- `GET /api/billing/invoices` / `GET /api/billing/receipts/{id}` (HTML)
- `POST /api/billing/checkout {plan,provider}` → `{id,url,provider,amountCents,currency}`
- `GET /api/billing/checkout/{id}` (세션 조회) / `POST /api/billing/checkout/{id}/pay {cardNumber,expMonth,expYear,cvc,holder?}`
- `POST /api/billing/webhook/stripe` / `POST /api/billing/webhook/toss` (raw body)
- `GET /api/admin/overview` → `{kpis:{users,payingUsers,mrrCents,published,generations,successRate,creditsIssued,creditsSpent}, series:{signups:[...14일], generations:[...14일], revenue:[...6개월]}, health:{...}}`
- `GET /api/admin/users?q&plan&limit` → `{items:[{user, projects, spent, lastLoginAt}]}`
- `PATCH /api/admin/users/{id} {plan?,creditsDelta?,status?,role?}` (원장 기록 + 감사 로그)
- `GET /api/admin/projects?q` / `POST /api/admin/projects/{id}/unpublish`
- `GET /api/admin/jobs?status` / `GET /api/admin/ledger?limit`
- `GET /api/admin/health` → `{db:{path,sizeBytes}, jobs:{queued,running}, build:{node,runtimeOk}, provider:{name,configured}, version, uptimeSec}`

### partner / referral (1단계 직접 추천)
- `GET /api/partner/summary` → `{partner:{code,link,rate,joined,converted,currency,minPayoutCents,
  earnedCents,pendingRequestCents,paidOutCents,availableCents,bonusCredits}, referrals:[{id,name,email(mask),
  joinedAt,convertedAt,paidCents}], commissions:[{id,referee(mask),invoice,baseCents,rate,amountCents,createdAt}],
  payouts:[{id,amountCents,bank,accountMasked,holder,status,reason,createdAt,reviewedAt}]}`
- `POST /api/partner/payout {amountCents,bank,holder,accountNumber}` — 최소 `MB_PAYOUT_MIN_CENTS`, 대기 1건까지
- `GET /api/public/referral?code=` → `{valid,name(마스킹),bonusCredits,rate}` (IP 10분 60회)
- `GET /api/admin/partners?q` → 파트너별 유입·전환·커미션·정산 가능 / `PATCH /api/admin/partners/{id} {rate}` (20~35)
- `GET /api/admin/payouts?status` / `PATCH /api/admin/payouts/{id} {status:'paid'|'rejected',reason?}`
- 가입 시 `ref`(또는 `referralCode`)를 받으면 추천 관계를 만들고 양쪽에 보너스 크레딧을 멱등 지급한다.
  결제 확정(`apply_paid_checkout`) 뒤 직접 추천인에게 인보이스당 1건 커미션을 적립한다.

## 6. 생성 파이프라인

- `POST /api/projects` 또는 `/generate` → 크레딧 차감 → `jobs` 행(queued) → asyncio 백그라운드 task.
- 단계(stage): `queued → thinking → tools → parsing → validating → compiling → fixing → done|error`.
  진행률 %: queued 2, thinking 12, tools 32, parsing 52, validating 60, compiling 78, fixing 88, done 100.
- `provider=mock`: `server/replay/sample_app.py`의 완성 앱 파일을 반환(단계별 짧은 지연, 테스트는 0).
  프롬프트의 앱 이름/컬렉션을 반영해 제목·시드만 치환. **반드시 esbuild로 실제 컴파일**된다.
- `provider=gateway`: OpenAI Responses API(`MB_GATEWAY_URL` 기본 `https://oracle.moonnote.top/xingchi/v1/responses`)
  `model=gpt-6.3-astra`, `reasoning.effort=max`, `instructions=prompt.SYSTEM`.
  `tools`(in-process MCP 3~4종) 1라운드 허용, `call_model` 재시도 1회.
- 파일 파싱: `<file path="src/...">` 블록, `<delete path="..."/>`. 경로·크기 검증(파일 400KB, 합 1.2MB, src/만).
- 필수 보정: `src/main.tsx`, `src/index.css`, `src/lib/db.ts`(서버가 주입) 없으면 추가.
- 정적 검사(`tools.validate_files`) → esbuild 컴파일 → 실패 시 **Self-Heal 1회**(모델에게 오류+파일 주고 수정 요청)
  → 재컴파일. 그래도 실패하면 job error + 부분 파일 보존 + 크레딧 환불.
- 성공 시: `project_versions` 증가, `projects.files_json`/`title`/`status='ready'` 갱신,
  빌드 산출물 `data/builds/{project_id}/`에 원자적 교체.
- 생성 실패 시: 크레딧 환불, 프로젝트는 이전 파일 유지.
- 동시성: 전역 세마포어(`MB_MAX_CONCURRENCY=2`) + 사용자별 플랜 동시 생성 제한.
- 취소: `POST /api/jobs/{jobId}/cancel` → task cancel + 환불.

## 7. 빌드·퍼블리시

- esbuild: `node build.mjs <projectDir> <outDir>`, 런타임 모듈은 `MB_RUNTIME_DIR`(기본 `./runtime`).
  entry `src/main.tsx` → `app.js`(+`app.css`). node 바이너리는 `MB_NODE_BIN`(기본 `node`,
  로컬은 playwright driver node 경로 사용).
- 빌드 결과 `data/builds/{project_id}/index.html|app.js|app.css`. index.html에는
  `window.__MB_APP_ID__`, `window.__MB_DB_BASE__='/api/public/apps/{publicKey}'`,
  localStorage 메모리 shim, 오류 postMessage 리스너를 넣는다.
- 퍼블리시: `slug` 검증 `^[a-z0-9][a-z0-9-]{2,46}[a-z0-9]$`, 중복 409, 예약어
  (`app,admin,api,assets,login,signup,pricing,terms,privacy,checkout,p,preview,explore,health,static`) 금지.
  빌드 산출물을 `/p/{slug}/`로 서빙(파일 복사 대신 DB/디스크 맵 + `published` 상태).
  HTML에 OG/Twitter 메타(제목·설명·이미지 `/og/{slug}.svg`), 배지(Free 플랜만), 조회수 카운터(1시간 IP 중복 제거).
- 프리뷰: `/preview/{project_id}/?k={public_key}` — public_key가 맞을 때만 서빙(CSP frame-ancestors self).

## 8. 프론트엔드 (바닐라 JS SPA, 빌드 없음)

> UI 작업 시 `/workspace/.codex/skills/frontend-design`, `web-design-guidelines`, `ui-ux-pro-max`를
> 참고한다. 단, 결과물은 위 비주얼 시스템을 따른다. 히어로 카피는 행동·숫자 중심으로 쓴다
> (예: "말로 쓰면, 앱이 됩니다." / "프롬프트 한 줄로 React 앱과 DB, 로그인, 배포까지. 3분이면 링크가 생깁니다.").
> 금지어: 혁신적, 올인원, 스마트한, 최고의, 무한한 가능성, Lorem ipsum.

- `web/index.html`이 `app.css`+`app.js`(type=module) 로드. `app.js`가 history 라우터로 `pages/*.js` 렌더.
- 라우트: `/`, `/login`, `/signup`, `/pricing`, `/terms`, `/privacy`, `/explore`,
  `/app`(대시보드), `/app/templates`, `/app/partner`, `/app/billing`, `/app/projects/{id}`(에디터), `/admin`, `/checkout/{id}`.
- API 클라이언트: `api(path, {method, body})` — CSRF 쿠키 헤더 자동, 401이면 `/login?next=...`,
  402면 크레딧 모달, 429면 토스트.
- 공용: 토스트, 모달, 스켈레톤, 확인 다이얼로그, 아이콘(SVG sprite), 포맷터(₩/$, 날짜, 상대시간).
- 랜딩: 히어로(카피+프롬프트 데모 애니메이션), 지표 3~4개, 3단계, 기능 6개, 템플릿 6개 미리보기,
  퍼블리시 갤러리, 요금제 비교(월간, Free/Pro/Studio), FAQ 6개, 최종 CTA, 푸터(약관·개인정보).
- 대시보드: 사이드바(내 앱·템플릿·요금/크레딧·관리자(role=admin)), 크레딧 카드, 앱 카드 그리드,
  새 앱 만들기 모달(프롬프트+템플릿), 빈 상태.
- 템플릿: 카테고리 칩, 검색, 33카드(썸네일은 CSS/SVG 목업), "이 템플릿으로 시작".
- 에디터: 좌측 채팅(히스토리, 입력, 예시 프롬프트), 우측 탭(미리보기/코드/DB/버전/설정),
  생성 진행 오버레이(단계·%·경과), 퍼블리시 모달, 코드 트리+뷰어, DB 테이블 뷰어+초기화,
  버전 타임라인+복원, 모바일 1열 전환.
- 파트너: 추천 링크·코드 복사, 초대/전환/정산 가능/누적 커미션 KPI, 초대 목록, 커미션 내역,
  정산 요청 폼(은행·계좌·예금주·금액)과 정산 내역(대기/지급/반려).
- 요금/결제: 현재 플랜·크레딧·원장·인보이스, 플랜 변경 → 체크아웃.
- 체크아웃: 주문 요약 + 카드 폼(테스트 카드 안내), 성공/실패 상태.
- 어드민: KPI 6개, 14일 추이 SVG 차트, 유저 테이블(플랜/크레딧/상태 변경), 잡·퍼블리시 목록,
  파트너 테이블(요율 20~35% 선택), 정산 테이블(지급 완료/반려), 헬스.
- 반응형: 1440 데스크톱, 390 모바일. 가로 오버플로 0, 터치 44px, 키보드 포커스 링.
- 접근성: `aria-label`, 모달 포커스 트랩, `role=dialog`, 색 대비 4.5:1.
- AI 슬롭 자동 검사: `tools.validate_files`가 금지 패턴(`bg-gradient-to-`, `from-purple-`, `from-indigo-`,
  `linear-gradient(135deg` + 보라 hex, `Lorem ipsum`, 금지어, 과도한 `rounded-full` 배지)을 경고/오류로 잡고,
  `prompt.SYSTEM`에도 같은 금지 규칙을 명시한다.

## 9. 테스트·검증 (필수)

- `pytest` 전체 통과: 인증(가입/로그인/로그아웃/비번변경/세션 revoke), IDOR(타인 프로젝트·버전·DB·인보이스),
  크레딧 원자 차감·환불·402, 플랜 앱 수 제한, 커스텀 슬러그 권한, 결제 샌드박스 성공/실패/멱등,
  빌드·퍼블리시·OG, 공개 app-db 격리·쿼터, 어드민 권한, SSRF 차단, 보안 헤더, CSRF, 레이트리밋.
- `server/tools/e2e.py`: 실서버(uvicorn) 대상 가입→생성→빌드→퍼블리시→DB CRUD→402→결제→재생성.
- 리퍼럴: 코드 발급·`?ref=` 가입 보너스 멱등·자기/정지 추천 차단·결제 커미션(1단계·인보이스당 1건)·
  요율 조정 경계·정산 요청/지급/반려·권한·배지 `?ref=` 링크.
- Playwright: 데스크톱 1440×900 + 모바일 390×844, 콘솔 에러 0, 5xx 0, `scrollWidth<=innerWidth+1`.
  파트너 탭·어드민 파트너/정산 탭·`?ref=` 가입 흐름은 `scripts/verify_partner_ui.py`.
- 스크린샷 4장: `downloads/moon_builder_cloud_landing.png`, `_dashboard.png`, `_editor.png`, `_admin.png`.
- zip: `downloads/moon-builder-cloud-v1.0.zip` (node_modules·data·.venv 제외).

## 10. 환경변수

`.env.example` 참고. 핵심: `MB_SECRET_KEY`(필수, 32자+), `MB_BASE_URL`, `MB_DATA_DIR`,
`MB_PROVIDER=mock|gateway`, `MB_GATEWAY_URL`, `MB_GATEWAY_KEY`, `MB_MODEL=gpt-6.3-astra`,
`MB_REASONING_EFFORT=max`, `MB_NODE_BIN`, `MB_RUNTIME_DIR`, `MB_SEED_DEMO=1`,
`MB_ADMIN_EMAILS`, `MB_STRIPE_SECRET_KEY`, `MB_STRIPE_WEBHOOK_SECRET`, `MB_TOSS_SECRET_KEY`,
`MB_REFERRAL_ENABLED`, `MB_REFERRAL_BONUS_CREDITS=10`, `MB_PARTNER_RATE=25`, `MB_PAYOUT_MIN_CENTS=1000`.
