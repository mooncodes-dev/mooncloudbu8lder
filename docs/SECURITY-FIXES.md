# 보안 검토 결과와 조치

`docs/review-security.md`의 최종 검토(max 추론)에서 나온 치명·높음 항목을 아래와 같이 조치했다.
남은 위험은 "운영 전 확인"에 적었다.

## 치명 5건 — 조치 완료

| 검토 지적 | 조치 | 확인 |
|---|---|---|
| 생성 앱이 빌더와 같은 출처에서 실행돼 방문자 세션으로 빌더 API를 호출할 수 있음 | `/p/*`, `/preview/*` 응답에 CSP `sandbox allow-scripts allow-forms allow-popups allow-modals`를 추가해 **불투명 출처**에서 실행. 빌더 쿠키·`/api/auth`·`/api/projects` 접근 불가. 앱 데이터는 CORS가 열린 `/api/public/apps`만 사용 | `test_published_and_preview_are_sandboxed`, 브라우저 흐름(퍼블리시 앱 렌더 + DB 시드) |
| 공개 가입 이메일이 관리자 목록에 있으면 즉시 admin, 로그인 때 재승격 | 가입·로그인에서 자동 승격 제거. 관리자는 서버 운영자가 `python3 -m server.tools.make_admin <email>`로만 지정 | `test_signup_never_auto_promotes_admin` |
| 단독 Docker 기본값이 고정 비밀번호 데모 admin을 생성 | `MB_ENV=prod`에서 `MB_SEED_DEMO`는 기본 0이고, 1이어도 `MB_ALLOW_DEMO_SEED=1` 없이는 실행 안 함. Docker/ Render 기본값 0 | `seed.seed_demo` 가드 |
| 공개 앱 키만으로 전체 컬렉션 삭제·초기화 가능, 게시 해제 후에도 키 유효 | 공개 API의 `_reset`·컬렉션 전체 삭제를 403으로 차단(항목 단위 삭제만 허용). 게시 해제 시 `public_key` 회전 | `test_public_app_cannot_destroy_data`, `test_unpublish_rotates_public_key` |
| 운영에서도 sandbox 결제로 유료 플랜·크레딧 지급 | `MB_ALLOW_SANDBOX_PAYMENTS`(prod 기본 0). 운영에서 sandbox 체크아웃/승인은 503, Stripe/Toss 키 필요 | `test_production_blocks_sandbox_payments` |

## 높음 — 조치 완료

- **프리뷰 번들 보호**: 프리뷰 HTML의 자산 URL에 `?k=<public_key>`를 붙이고, 자산 요청도 키를 검사한다. 게시 해제 시 키가 회전되어 기존 HTML로의 접근이 끊긴다.
- **MCP 데이터 도구**: `app_db_schema`는 로그인 사용자가 해당 프로젝트 소유자일 때만 응답한다.
- **SSRF**: `web_fetch`는 리다이렉트를 자동 추적하지 않고 홉마다 `_url_guard`로 재검사하며, 응답은 600KB에서 스트리밍 중단한다.
- **프록시 신뢰**: `X-Forwarded-For`는 `MB_TRUSTED_PROXIES`(기본 127.0.0.1,::1)에서 온 요청에만 사용한다.
- **로그인 CSRF**: `/api/auth/login`·`/signup`의 Origin이 Host와 다르면 403.
- **Stripe 금액 검증**: 웹훅에서 `amount_total`/`amount_paid`·`currency`·`payment_status`가 모두 일치할 때만 정산한다(누락 시 기본값 대체 없음).
- **플랜 만료**: `plan_renews_at`을 추가해 기간이 지나면 Free 한도로 돌아간다(앱 수·동시성·커스텀 주소).
- **빌드 프로세스**: 빌드를 새 세션에서 실행하고 타임아웃 시 프로세스 그룹을 종료한다.
- **컨테이너**: `.dockerignore`로 데이터·비밀·node_modules 제외, `USER node`로 실행, 데이터 디렉터리만 쓰기 권한.

## 운영 전 확인(남은 위험)

- **단일 프로세스 전제**: 생성 job 큐가 프로세스 메모리에 있다. uvicorn worker 1개, Render 인스턴스 1개로 운영한다. 수평 확장 시 Redis 큐 필요.
- **실결제 미검증**: Stripe/Toss 어댑터는 코드·서명 검증·금액 대조까지 구현했지만 실제 키로 라이브 결제를 시험하지 않았다. 첫 결제는 테스트 모드로 확인할 것.
- **이메일 소유권 미검증**: 가입 이메일 인증(발송) 기능이 없다. 관리자 지정은 CLI로만 가능하므로 즉시 악용 경로는 없지만, 비밀번호 재설정도 없다.
- **앱 출처 분리**: 별도 도메인(`*.apps.example.com`) 대신 CSP sandbox로 격리했다. 브라우저 호환성은 Chromium·Safari·Firefox 최신 기준이며, 아주 오래된 브라우저는 `sandbox` CSP를 무시할 수 있다.
- **저장량**: 버전·빌드 산출물의 계정별 총량 제한은 아직 없다. 장기 운영 시 보존 기간·쿼터를 추가할 것.
