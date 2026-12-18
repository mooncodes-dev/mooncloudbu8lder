# 내장 muse-spark 워커 브리지 (GET 롱폴)

Moon Builder Cloud 서버 자체가 Muse 샌드박스(이그레스가 GET 위주로만 열린 환경)의
가벼운 워커와 직접 붙어 `muse-spark` 모델을 서빙한다. 오라클 중계서버를 거치지 않는다.

## 환경변수 (Render 환경변수로만 주입 — 저장소·커밋에 토큰 없음)

| 키 | 설명 |
|---|---|
| `MB_MUSE_BRIDGE_TOKEN` | 워커 인증 토큰(무작위). 비면 브리지 비활성·`muse-spark` 미노출 |
| `MB_MUSE_BRIDGE_TIMEOUT` | 워커 1명당 응답 대기 상한(초, 기본 300) |
| `MB_MUSE_BRIDGE_ONLINE_WINDOW` | 마지막 롱폴이 이 시간 안이면 온라인(초, 기본 75) |

## 엔드포인트 (`server/app/muse_bridge.py`)

- `GET|POST /api/muse-bridge/poll?token=…&name=…&wait=25`
  — 워커 롱폴. 대기 중인 `{"requests": [{id, type:"chat", model:"muse-spark", prompt, instructions}] }` 를 돌려준다.
  헤더 `X-Muse-Bridge-Token` 도 인정한다.
- `GET|POST /api/muse-bridge/result?token=…&name=…&id=…&seq=0&last=1&status=200&ct=application/json&d=<urlsafe-base64 청크>`
  — 결과 본문(JSON)을 base64 청크로 나눠 보낸다. `last=1` 이면 조립해 호출자에게 전달.
  POST JSON 한 방(`{"id":…, "text":…, "usage":{…}}` 또는 OpenAI Chat Completions 모양)도 지원한다.
- `GET /api/muse-bridge/status?token=…`
  — 워커 목록·온라인 수·대기열·호출 수. 토큰 필요(없으면 401).

## 동작

- 워커가 온라인으로 한 명도 없으면 `manager.chat()` 은 **await 없이 즉시** `muse_no_workers` 로 실패한다.
  → `call_model()` 이 0초 만에 다음 후보로 넘어가므로 일반 파이프라인 속도에 영향이 없다.
- 요청은 온라인 워커들에 라운드 로빈으로 배분한다.
- `muse-spark` 는 신규 생성의 3단 협업 Step 1/2/3 체인 맨 끝 후보이자, 모델 선택기에서 직접 고를 수 있는 모델이다
  (`/api/public/config` 의 `models[]` 에 `{"id":"muse-spark","api":"muse","credits":1}`).
  부분수정 도구 호출 코딩 에이전트 루프에는 넣지 않는다.

## 워커 실행 (Muse 샌드박스)

표준 라이브러리만 쓰는 `muse_render_worker.py` 가 GET 만으로 폴링·결과 전송을 한다.

```bash
python3 muse_render_worker.py --url https://mooncloudbuilder.onrender.com \
    --token "$MB_MUSE_BRIDGE_TOKEN" --name muse1 \
    --backend openai --backend-url http://127.0.0.1:8788/v1/chat/completions \
    --backend-key "$ADAPTER_API_KEY" --backend-model web-muse
```

`--backend` 는 `openai`(로컬 OpenAI 호환 엔드포인트) · `command`(`--cmd`, 프롬프트 stdin → stdout) ·
`fixed`(`--reply-file`, E2E 가짜 워커) · `echo`(연결 점검) 중 고른다.
