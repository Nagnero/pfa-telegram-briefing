# PFA — 화면과 코어 사이 계약 (v1)

로컬 전용 서버 `http://127.0.0.1:8765`. 모든 요청·응답은 JSON(UTF-8). 오류는 HTTP 4xx/5xx + `{"error": "<사용자에게 보여 줄 한국어 문장>"}`.
화면 파일(브라우저 방식에서만): `GET /` → `desktop/renderer/dist/index.html`, `/assets/*`, `/fonts/*`.
데스크톱 앱은 서버 없이 같은 경로와 본문을 파이프(`bridge.py`)로 주고받는다. 화면 쪽 타입은 `desktop/renderer/src/api/types.ts`.
오류 문장은 단계 번호를 말하지 않고, 무슨 일인지 한 구절로 쓴다(예: `인증 코드 불일치`, `AI 로그인 필요`). 해결은 화면의 단추가 한다.
파일 오류는 연결 오류와 따로 말한다: 저장 파일이 잠겨 바꿔 넣지 못하면 423 `파일 잠김 · interests.yaml`, 디스크가 차면 507 `디스크 공간 부족 · <파일>`, 그 밖은 `파일 없음`/`파일 오류 · <파일>`, 저장소(SQLite)가 잠기면 503 `저장소 잠김 · pfa.db`. 소켓·시간 초과·이름 풀기 실패만 503 `텔레그램 연결 실패 · 인터넷 연결 확인`(`server.py` 의 `classify`·`is_net_error`).
같은 데이터 폴더를 쓰는 코어가 이미 켜져 있으면 두 번째 코어는 모든 `/api/*` 에 409 `PFA가 이미 켜져 있음`(데이터 폴더의 `core.lock` 파일 잠금). 잠금을 쥔 것이 창 없는 수집기면(데이터 폴더의 `collector.running`) 앱이 `collector.stop` 을 만들어 비켜 달라고 하고 최대 20초 기다린다: 수집기는 하던 일을 멈추고 잠금을 풀며, 그 시각 칸의 브리핑은 켜진 앱이 만든다.

## 상태
`GET /api/state`
```json
{"has_keys": true, "logged_in": false, "me": null,
 "channels_selected": 0, "interests_saved": false,
 "collect": "idle|running|done|error", "review_pending": false,
 "telegram": "ok|offline|logged_out|none|checking", "onboarded": true}
```
`collect`는 채널 글 수집(저장소 `pfa.db`) 상태, `review_pending`은 첫 수집 뒤 채널 검토를 아직 안 한 상태.
`telegram`: `ok` 연결됨, `offline` 세션은 있는데 연결이 안 됨(인터넷·텔레그램 쪽 문제, 로그인이 풀린 것이 아니다), `logged_out` 세션이 없거나 풀림, `none` 키 없음, `checking` 켜질 때 확인 중.
코어는 켜질 때 텔레그램 연결을 뒤에서 확인한다(오프라인이어도 지난 브리핑·대화는 그대로 열린다).
`onboarded`: 첫 실행을 끝낸 적이 있음. 화면은 이 값(또는 이 PC의 진행 표시)이 있고 채널이 있으면 로그인이 풀려도 앱 틀을 열고, 본문 위 띠에 `QR 로그인`/`다시 연결`을 둔다.

`POST /api/telegram/reconnect` → `{"telegram": "ok|offline|logged_out|none", "me": {...}|null}` — 띠의 `다시 연결`, 그리고 앱 안 QR 로그인이 끝난 뒤. 연결되면 놓친 브리핑을 바로 확인한다.
`me`는 로그인 시 `{"name": "홍길동", "username": "abc"}`.

## 1. 텔레그램 API 키
`POST /api/keys` `{"api_id": "12345678", "api_hash": "32자 16진수"}` → `{"ok": true}`
- 서버 검증: api_id 숫자, api_hash 32자 16진수. 틀리면 400 + 어느 칸이 왜 틀렸는지.
- Windows 자격 증명 저장소(keyring, 서비스명 `PFA`)에 저장. 파일에 평문 저장 금지.
`GET /api/keys` → `{"api_id": "12345678"|null, "has_hash": true}` — 저장된 api_id(비밀이 아니다). 키 화면이 칸에 채운다. api_hash 는 돌려주지 않는다.
`DELETE /api/keys` → 키·세션 삭제. 채널 선택은 남긴다(다른 텔레그램 계정으로 로그인하면 그때 지운다, 계정 id 는 설정 `tg_user_id`).

## 2. 로그인 (QR 기본, 전화번호 대체)
`POST /api/login/qr/start` → `{"qr_png": "data:image/png;base64,...", "expires_in": 30}`
`GET /api/login/qr/status` →
```json
{"status": "waiting|need_password|done|expired", "qr_png": "...(expired 후 자동 재발급 시 새 이미지)", "me": {...}, "hint": "비밀번호 힌트|null"}
```
- 서버는 QR이 만료되면 자동으로 새 QR을 만들어 `status: waiting`과 새 `qr_png`를 돌려준다. 화면은 2초마다 폴링.
`POST /api/login/password` `{"password": "..."}` → `{"ok": true, "me": {...}}` 또는 400(틀림)
`POST /api/login/phone/start` `{"phone": "010-1234-5678"}` → `{"ok": true}` (서버가 +82 형식으로 변환)
`POST /api/login/phone/code` `{"code": "12345"}` → `{"ok": true, "me": {...}}` 또는 `{"need_password": true, "hint": "…"|null}`
- `hint`: 사용자가 텔레그램에 적어 둔 2단계 인증 비밀번호 힌트(`account.GetPassword`). 화면 `힌트 …`.
- 오류 구절: `API 키 불일치`, `번호 형식 오류`, `가입되지 않은 번호`, `사용 제한된 번호`, `인증 요청 제한 · 몇 시간 뒤`, `인증 코드 불일치`, `인증 코드 만료`, `2단계 인증 비밀번호 불일치`.
`POST /api/logout` → 세션 삭제(`telegram: logged_out`).
- 로그인은 첫 실행(QrStep)과 앱 안 대화 상자(띠의 `QR 로그인`, 설정 > 텔레그램의 `로그인`)가 같은 요청을 쓴다.

## 3. 채널
`GET /api/channels` → `[{"id": 123, "title": "...", "username": "abc|null", "selected": false, "participants": 12345|null}]`
- 구독 중인 방송 채널(broadcast)만. 그룹 제외.
`POST /api/channels` `{"ids": [123, 456]}` → `{"ok": true, "count": 2, "added": 1, "reading": true}`
- `added`: 이번에 새로 넣은 채널 수. 첫 수집이 끝난 뒤이고 다른 작업이 없으면 곧바로 **그 채널만** 읽는다(`reading: true`, 작업 `{"kind": "collect", "trigger": "channels"}`; 처음 읽는 채널은 7일치, 예전에 읽던 채널은 마지막 위치부터). 진행은 `GET /api/briefings` 의 `job`.

`GET /api/channels/stats` → `{"rows": [{"id": 123, "total": 86, "per_day": 12.3, "last24h": 10, "source": "store|estimate", "usable": 70}], "counting": false, "done": 0, "total": 0, "stopped": null}`
- `usable`(저장된 값 `store` 만): 최근 7일 글 가운데 잡글이 아닌 글 수(브리핑에 쓸 수 있는 글).
- 고르기 화면의 숫자(7일 합계·하루 평균·최근 24시간). 읽고 있는(또는 하루 안에 읽은) 채널은 저장된 글로 센 값(`store`).
- 아직 읽지 않은 채널은 글 번호 차이로 어림한 값(`estimate`, 화면은 `≈`): 최신 글 번호 − 7일 전(·24시간 전) 직전 글 번호. 채널당 `GetHistory(limit=1)` 1~3번, 채널 사이 0.5초, 한 번에 200곳까지, 하루 동안 다시 세지 않음(`channel_estimates`). 지운 글·서비스 메시지도 번호를 쓰므로 실제보다 조금 클 수 있다.
- 숫자 없는 채널이 있고 다른 작업이 없으면 이 요청이 뒤에서 세기를 시작한다(`counting`, `done / total`). FloodWait 가 오면 멈추고 남은 채널은 숫자 없이 둔다(`stopped` 에 사유 한 줄).

## 4. 관심 지도
`GET /api/interests` → `{"macro": [], "sectors": [], "stocks": [], "briefing_items": 10}`(예전 파일의 `holdings`(보유 종목)는 읽을 때 `stocks` 앞에 합친다. 옛 화면이 `POST` 로 `holdings` 를 보내도 같다. 다음 저장부터 파일에 `holdings` 가 남지 않는다)
`POST /api/interests` 같은 모양 → `{"ok": true, "interests": {저장된 값}}` (`PFA_DATA_DIR/interests.yaml`에 저장, `PFA_INTERESTS_PATH`로 바꿀 수 있음)
- 저장할 때 이름을 맞춘다: 섹터·매크로는 선택지 이름으로(예: `미국 금리` → `미국 기준금리` + `미 국채 10년`, `이차전지` → `2차전지`), 종목은 줄임말을 정식 이름으로(`삼전` → `삼성전자`). 목록 밖의 이름은 그대로 둔다(직접 추가). 화면은 돌려받은 `interests` 로 다시 그린다.
- 앱이 켜질 때 한 번, 예전 자유 입력 값을 같은 규칙으로 옮긴다(바뀌는 게 있으면 먼저 `interests.yaml.bak` 백업, 한 번만).

- `briefing_items` 는 3–30(밖이면 400 `항목 수는 3–30`). 화면에서는 설정 > 브리핑의 `항목 수`.

`GET /api/interests/options` → `{"sectors": [{"group": "정보기술", "options": ["반도체", ...]}, ...], "macro": [{"group": "금리", "options": [...]}, ...]}`
- 섹터 30개(묶음은 KRX 산업분류 KRICS 9개 섹터 이름), 매크로 20개. 목록·동의어·제외 낱말은 `core/pfa/catalog.py`. 태깅(`tagging.py`)은 이 동의어로 글에 이름표를 붙인다(예: 2차전지 ← 배터리·양극재…, 은행 ← '한국은행'은 빼고).
- 저장하면 저장소의 이름표(entities: 이름·동의어·제외 낱말)를 맞추고, 바뀌었으면 저장된 글 전체에 다시 붙인다.

## 5. AI 구독 연결 (v4, 이 PC 의 로그인)

원칙: 앱은 토큰·비밀번호를 절대 다루지 않는다. 공식 **원본 CLI**(claude, codex)를 수정 없이 하위 프로세스로 부르고, 로그인도 그 CLI가 한다(CLI가 브라우저를 열어 OAuth).
로그인은 **이 PC 의 것을 그대로** 쓴다(12-11, Orca 와 같은 방식). 코어가 띄우는 claude·codex 는 사용자의 터미널과 같은 계정 폴더(`~/.claude`, `~/.codex`, 또는 사용자가 정해 둔 `CLAUDE_CONFIG_DIR`·`CODEX_HOME`)로 돈다.
- PC 에 이미 로그인돼 있으면 PFA 에서 다시 로그인하지 않는다. `providers[].pc_login` 이 true 다. PFA 의 `로그인`은 사용자가 터미널에서 `claude auth login`·`codex login` 을 한 것과 같다.
- PC 의 로그인을 푸는 로그아웃은 PFA 에 없다(`POST …/logout` 은 400 `PC 로그인은 PFA 에서 풀지 않음`, 화면에도 단추가 없다). 쓰지 않으려면 `브리핑에 사용`을 끈다.
- 요약·대화 호출은 로그인만 빌린다: Claude 는 `--safe-mode`(CLAUDE.md·스킬·플러그인·훅·MCP 를 읽지 않음)·`--strict-mcp-config`·`--no-session-persistence`, Codex 는 `--ignore-user-config`·`--ignore-rules`·`--ephemeral`. PFA 는 `~/.claude`·`~/.codex` 에 파일을 만들지 않는다.
- 전용 계정 폴더(따로 로그인): 환경 변수 `PFA_AI_HOME=<폴더>` 를 주거나 시험(`PFA_TEST_RUN=1`, 이때는 `<데이터 폴더>\ai`)일 때만 `CLAUDE_CONFIG_DIR=…\claude`, `CODEX_HOME=…\codex` 로 돈다. 시험은 PC 의 실제 로그인을 읽지도 바꾸지도 않는다. 아래 두 항목은 이 경우의 이야기다.
- Windows 에서 Claude Code 는 로그인을 설정 폴더의 `.credentials.json` 에, Codex 는 `CODEX_HOME\auth.json` 에 둔다(파일). PFA 의 codex 폴더에는 `cli_auth_credentials_store = "file"` 한 줄짜리 `config.toml` 을 만들어 둔다.
- 전용 계정 폴더를 쓸 때는 PC에 로그인된 claude·codex 와 상관없이 그 폴더에 따로 로그인하고 로그아웃도 된다.
- 하위 CLI에는 에이전트 터미널 변수(`CLAUDECODE`, `CLAUDE_CODE_*`, `ORCA_*`, `CODEX_SANDBOX*` …)와 키 변수(`ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `OPENAI_API_KEY`, `CODEX_API_KEY`, `CODEX_ACCESS_TOKEN`)를 넘기지 않는다.
- 모델은 호출 때마다 명시한다.

`GET /api/llm/providers` (`?refresh=1`로 재검사, 기본은 캐시. 로그인·설치·로그아웃이 끝난 AI는 다음 조회 때 다시 검사) →
```json
[{"id": "claude", "name": "Claude", "subscription": "Claude Pro / Max",
  "installed": true, "version": "2.x", "logged_in": true,
  "account": {"email": "a***@naver.com", "method": "claude.ai 구독"}, "login_expires_at": "2026-12-31T01:38:16Z",
  "models": [{"id": "sonnet", "label": "Sonnet"}, {"id": "opus", "label": "Opus"}, {"id": "haiku", "label": "Haiku"}],
  "model": "sonnet", "custom_model_allowed": true,
  "test": {"ok": true, "seconds": 2.5, "error": null, "at": "..."} ,
  "install": {"command": "...", "url": "https://...", "note": "..."}},
 {"id": "codex", "name": "ChatGPT (Codex)", "subscription": "ChatGPT Plus / Pro", ...},
 {"id": "ollama", "name": "로컬 모델 (Ollama)", ...}]
```
- 상태 판정: claude → `claude auth status --json`. codex → `codex login status`. ollama → 실행 파일 + `ollama list`.
- 화면은 로그인 작업이 `done` 이 되면 곧바로 연결 시험(`POST /api/llm/{id}/test`)을 돈다. 창에 초점이 돌아오면 `?refresh=1`(10초에 한 번까지).

로그인·설치는 **작업(job)** 이다. `{"kind": "login|install", "state": "running|done|failed|timeout|cancelled", "url": "https://…|null", "error": "문장|null", "hint": "문장|null", "code_input": true|false, "seconds": 12}`
- 10분(`JOB_LIMIT`) 안에 끝나지 않으면 코어가 프로세스를 멈추고 `timeout` + `error`. 앱을 닫으면 도는 작업도 끝낸다.

`POST /api/llm/{id}/login` → `{"ok": true, "job": {...}}`: `claude auth login` / `codex login` 을 **창 없이**(CREATE_NO_WINDOW, 표준입출력 파이프) 띄운다. CLI가 기본 브라우저로 인증 주소를 열고, 출력한 주소는 `job.url` 로 돌려준다(화면의 `브라우저 열기`). 이미 돌고 있으면 그 작업을 돌려준다.
- CLI가 0으로 끝나면 `done`, 아니면 `failed` + 출력 마지막 줄로 만든 `error`.
- 로그인 CLI 는 자기 작업 개체(job object)에서 돈다(PFA 의 작업 개체에서 빠져나와, 닫힐 때 자식까지 끝나는 새 개체로). 그래서 CLI 가 연 브라우저는 PFA 를 닫아도 살아 있고, CLI 자신은 PFA 를 닫으면 끝난다.
`POST /api/llm/{id}/login/code` `{"code": "..."}` → `{"ok": true}`: claude 만(`code_input: true`). 브라우저가 코드를 보여 주는 경우 그 코드를 CLI 표준입력에 한 줄로 넘긴다. CLI가 코드를 거절하면 `job.hint` 에 문장.
`DELETE /api/llm/{id}/login` → `{"ok": true}`: 도는 로그인을 멈춘다(`cancelled`, 프로세스 트리 종료).
`POST /api/llm/{id}/install` → `{"ok": true, "job": {...}}`: 공식 설치 명령을 **창 없이**(CREATE_NO_WINDOW, 입력을 기다리지 않는 PowerShell) 돌리고 출력을 받아 둔다. 도는 동안 `job.line` 이 설치 출력의 마지막 줄이다(화면은 그 줄에 진행 막대·마지막 줄·걸린 시간을 보인다). 끝났을 때 설치 스크립트가 성공으로 끝났고(종료 코드 0) 실행 파일이 보이면 `done`, 아니면 `failed` + `설치 실패 (마지막 줄)`(스크립트가 실패로 끝났으면 실행 파일이 보여도 `failed`. 화면은 실패한 설치 뒤에도 설치 여부를 다시 확인한다). PFA 를 닫으면 설치 PowerShell 도 끝난다. 이미 설치돼 있으면 409.
`DELETE /api/llm/{id}/install` → `{"ok": true}`: 도는 설치를 멈춘다(`cancelled`, 프로세스 트리 종료).
`GET /api/llm/jobs` → `{"claude": {"login": job|null, "install": job|null}, "codex": {...}, "ollama": {...}}`: 화면은 도는 작업이 있는 동안 1.5초마다 묻고, `done` 이 되면 `providers?refresh=1`.
`POST /api/llm/{id}/logout` → `{"ok": true}`: 전용 계정 폴더를 쓸 때만. 그 폴더에서 `claude auth logout` / `codex logout`. PC 의 로그인을 쓰는 보통의 경우는 400 `PC 로그인은 PFA 에서 풀지 않음`.
`POST /api/llm/{id}/test` `{"model": "sonnet"}` → `{"ok": true, "seconds": 2.5}` 또는 400 + 원인 구절(`AI 로그인 필요`, `구독 사용 한도 도달`, `AI 서버 연결 실패 · 인터넷 연결 확인`, `AI 오류 (…)`).
- 시험 결과(`providers[].test`)는 데이터 폴더 `llm_tests.json` 에 남아 앱을 다시 켜도 그대로이고, 브리핑·대화의 실제 호출 결과로도 바뀐다(성공 = 연결됨, 실패 = 그 구절). 로그아웃하면 지운다.
- 로그인·설치 작업 오류 구절: `10분 초과로 멈춤`, `설치 실패 (…)`. 모델 오류 `모델 이름 오류`.
- AI 하나는 한 번에 호출 하나(AI별 차례). 다른 작업이 그 AI 를 쓰는 동안 대화 답은 `queued`(화면 `대기 중`), 차례가 오면 `pending`. 걸린 시간에는 기다린 시간을 넣지 않는다.
`GET /api/llm/settings` / `POST /api/llm/settings`
```json
{"order": ["claude", "codex"], "models": {"claude": "sonnet", "codex": "gpt-5.1-codex"}, "enabled": {"claude": true, "codex": true, "ollama": false}}
```
- `%LOCALAPPDATA%\PFA\llm.json`에 저장. 브리핑 초안은 이 설정의 백엔드와 모델을 쓴다.
- 화면은 최소 1개 provider가 켜져 있고 `logged_in && test.ok`면 AI 연결을 끝낸 것으로 본다. `ollama` 는 화면에 보이지 않는다(계약에는 그대로 있다).

`GET /api/llm/check`는 하위 호환용으로 유지(providers를 요약).

## 6. 수집과 채널 검토
코어 모듈은 `core/pfa/`(store·collect·text·tagging·search·llm·briefing·chat·schedule). 작업은 한 번에 하나(수집 또는 브리핑).

`POST /api/app/open` → `{"ok": true}` — 앱 틀이 열릴 때마다. 아직 수집한 적이 없으면 첫 수집을 시작하고, 놓친 브리핑이 있으면 가장 최근 것 하나만 만든다. 작업 스케줄러에 수집기 작업이 없으면 등록한다(앱을 켤 때마다 한 번 확인, 응답은 기다리지 않는다).
`POST /api/collect/start` → `{"ok": true}` (채널 화면 '새 글 읽기'. 작업 중이면 409 `다른 작업 중`, 채널이 없으면 400 `고른 채널 없음`)
`GET /api/collect/status` →
```json
{"state": "idle|running|done|error", "done": 3, "total": 20, "current": "채널명",
 "rows": [{"id": 123, "username": "abc|null", "title": "...", "per_day": 12.3, "total": 86, "last24h": 10, "text": 80, "usable": 70, "media_only": 6, "forwarded": 20, "chars": 51234}],
 "summary": {"per_day_total": 250, "chars_per_day": 120000}, "error": null, "warnings": [], "finished_at": "...", "review_pending": true}
```
- 채널마다 처음엔 최근 7일(최대 3,000건), 그 뒤로는 채널별 커서(마지막 글 번호) 다음부터 읽는다. 채널 사이 1초, FloodWait는 기다렸다가 그 채널만 경고로 건너뜀(`cursors.last_error`).
- `rows`는 저장소에서 센 최근 7일 수치. 제외한 채널은 더 읽지 않고, 이미 저장된 글은 남겨 두지만 검색·새 브리핑에서 뺀다(`channels.selected = 0`).
- `rows[].usable`: 최근 7일 글 가운데 잡글이 아닌 글(브리핑에 쓸 수 있는 글). 7일 합계가 5건 이상인데 2할 밑이면 채널 표 이름 아래 `쓸 글 N`. 링크만 올리는 채널은 텔레그램 링크 미리보기(제목·설명·사이트 이름)와 첨부 문서 이름을 본문에 붙여 저장하므로 새 글부터 쓸 글이 된다(이미 저장된 링크만 있는 글은 다시 읽지 않는다).
- `rows[].last_ok_at`(마지막으로 읽은 시각), `rows[].last_error`(마지막 읽기 실패 사유, 성공하면 지워짐): 채널 화면의 `마지막 읽기` 칸(`읽지 못함`).
- 채널 커서는 글을 저장한 같은 트랜잭션에서만 옮긴다(중간에 꺼져도 글을 건너뛰지 않는다). 채널 하나가 실패해도 나머지는 읽고, 실패한 채널 수는 그다음 브리핑의 `stats.collect_failed` 에 남는다.
- 전달·복사 글은 한 묶음(cluster)으로, 가장 먼저 올린 채널이 원본.
`POST /api/review/done` → `{"ok": true, "started": true}` — 검토 확정(채널 저장은 먼저 `POST /api/channels`). 곧바로 첫 브리핑을 만든다.

## 7. 브리핑
`GET /api/briefings` →
```json
{"runs": [{"id": 7, "status": "ready|ready_degraded", "trigger": "first|manual|schedule|catchup", "created_at": "...", "window_start": "...", "window_end": "...", "items": 7, "questions": 3, "names": ["한빛전자", "세종바이오", "반도체"]}],
 "job": {"kind": "collect|brief", "trigger": "first|manual|schedule|catchup|channels", "phase": "collect|summarize", "done": 3, "total": 20, "current": "채널명", "run_id": 7, "started_at": "...", "new_messages": 12} | null,
 "last": {"kind": "collect|brief", "trigger": "manual", "ok": true, "error": null, "warnings": [], "finished_at": "...", "run_id": 7,
          "new_messages": 0, "skipped": "no_new|null", "channels": 11} | null,
 "pending": {"messages": 23, "since": "지난 브리핑 끝"} | null,
 "review_pending": false, "brief_time": "07:00", "next_at": "...", "last_collect_at": "..."}
```
- `runs[].questions`: 그 브리핑의 대화에서 사용자가 물은 수(사이드바 기록의 `질문 N`, 0이면 안 보임). `runs[].items` 는 기록의 `항목 N`.
- `runs[].names`: 그 브리핑의 대표 이름(사이드바 기록 줄의 윗줄). 항목의 초점 이름을 관심 종목 → 섹터 → 매크로 순(구역 안은 항목 순위순)으로, 같은 이름은 한 번. 그런 항목이 없으면(관심 밖뿐) 항목 순서대로 초점 이름, 초점이 없으면 짧은 제목(16자 안, 낱말 경계에서 `…`). 항목이 없으면 `[]`. 화면은 앞의 둘이 칸에 들면 `한빛전자·세종바이오`, 아니면 하나, 나머지는 `외 N`(전체는 마우스를 올리면). 필드가 없는 옛 코어면 이름 줄 없이 시각 줄만.
- `pending`: 지난 브리핑 뒤로 저장된 글 수(다음 브리핑에 들어갈 글). 작업 중이거나 브리핑이 없으면 `null`.
- `last.error`: 고른 채널을 모두 못 읽으면 `채널 N곳 모두 못 읽음 · <가장 흔한 사유>`(사유가 여럿이면 `… 외 N가지`), 연결 자체가 실패하면 그 사유 한 구절. 화면은 앞에 문장을 붙이지 않는다.
- 일정 브리핑: 휴장일 건너뛰기를 켠 채 주말·휴장일에 켜면, 놓친 직전 영업일 칸(14일 안)이 마지막 브리핑 칸보다 뒤일 때 `catchup` 하나를 만든다. 화면은 항목도 질문도 없는 `schedule|catchup` 브리핑을 기록·`[` `]`·'최신'에서 뺀다(생겨도 보던 브리핑이 그대로 최신. 이 응답의 `runs` 에는 그대로 있다).
- `last.new_messages`: 그 작업이 새로 저장한 글 수. `last.channels`: 읽은 채널 수. `last.failed`: 읽지 못한 채널 이름들, `last.ok_channels`: 읽은 채널 수.
- `telegram`: `/api/state` 와 같은 값(사이드바 상태·띠가 이 값을 1.5초 간격 조회로 따라간다).
- `job.trigger` 에 `resummarize`(요약 없이 만든 브리핑을 다시 요약)가 있을 수 있다. `job.step_done / step_total`: 요약 단계의 AI 호출 진행(화면 `요약 n / m`).
- 수집이 실패하면 빈 브리핑을 만들지 않는다(`last.ok = false`, `last.error`). 다음 브리핑은 실패 전 지난 브리핑 끝부터의 글을 그대로 담는다.

`POST /api/briefings/run` → `{"ok": true}` (화면 '새 글 읽고 만들기'. 작업 중이면 409)
- 먼저 새 글을 읽고(진행 `phase: "collect"`) 만든다. 지난 브리핑 뒤로 글이 0건이면 브리핑을 만들지 않는다: `runs` 에 `status: "skipped"` 로 남고 목록(`runs`)에는 안 보이며, `last.skipped = "no_new"`(화면 '새 글 없음 · 14:02'). 지난 브리핑 직후에 다시 눌러도 같다.
- 일정·놓친 브리핑(`schedule|catchup`)과 첫 브리핑은 0건이어도 만든다(그날 기록).
- 휴장일 건너뛰기(`skip_closed`, 기본 켬): 주말과 한국 증시 휴장일에는 정한 시각 브리핑을 만들지 않는다. 그동안 쌓인 글은 다음 영업일 브리핑에 들어간다. `next_at` 도 다음 영업일로.
`GET /api/briefings/{id}` → 섹션(`watch` 관심 종목 → `sector` 섹터별 → `macro` 매크로별(맨 앞에 시장 전체 급변 `sub: "시장"`, 관심 매크로와 상관없이 최대 3묶음, 항목 `focus: "시장"`·`entity_id` 없음) → `topic` 관심 밖 0~2개), 항목마다
`title, summary, relevance, past, past_refs[{kind: message|item, id, run_id, channel, date, excerpt, link}], sources[{id, channel, date, excerpt, link, also[{channel, link, date}]}], confidence: disclosure|multi|single, origins, nature: disclosure|inquiry|announcement|press|research|unverified|null, source_name, kind: llm|fallback, mismatch[{value, source}], feedback{value: useful|irrelevant, reason}|null, more`,
그리고 `quiet`(새 소식 없는 관심 종목, 관심 종목 전체 기준), `stats`(`messages, items, clusters, collect_failed, failed_channels[]`), `backend`, `model`, `error`, `phase`(다시 요약 중이면 `summarize`), `muted[{id, name, until}]`(최신 브리핑은 지금 숨긴 종목, 지난 브리핑은 그 브리핑을 만들 때 숨겼고 지금도 숨긴 종목만).
- `mismatch` 는 읽을 때마다 지금 규칙(`text.check_numbers`)으로 근거 원문과 다시 잰다(저장 당시 규칙의 거짓 경고를 보이지 않는다).
- `confidence`: `disclosure` 근거에 공시 원문 형식의 글(`core/pfa/disclosure.py` 가 판정)이 있음, `multi`/`single` 은 서로 다른 원출처 수(`origins`, 전달·복사는 같은 원출처로 센다). 화면 `공시` / `원출처 N곳`.
- `nature`/`source_name`: 소식의 성격과 주체(매체·증권사·발표 기관). 읽을 때마다 `core/pfa/nature.py` 의 `decide` 가 근거 원문에서 규칙으로 먼저 정하고, 규칙이 못 정할 때만 AI 값을 쓴다(AI 의 `unverified` 는 규칙이 말없을 때만, AI 가 준 주체 이름은 원문에 있을 때만). 근거가 여럿이면 가장 확인된 쪽(공시 > 조회공시 > 발표 > 보도 > 리서치 > 미확인). 화면 근거 줄 맨 앞 `공시` / `조회공시` / `발표 · 주체` / `보도 · 매체` / `리서치 · 증권사` / `미확인`(이것만 눈에 띄게), 원출처가 2곳 이상이면 `· 원출처 N곳`. `null` 이면 성격 표시 없음.
- 제목·요약·과거에 `(풍문)`·`(미확인)` 같은 꼬리표를 붙이지 않는다(프롬프트 규칙, 저장 전에 코드가 한 번 더 지운다). 과거 관련(`past`)은 `MM/DD` 날짜로 시작한다.
- `sources` 는 이 소식의 출처(화면 요약 바로 아래 `출처` 줄: 성격 + 채널 칩, 대화 답의 칩과 같은 모양), `past_refs` 는 예전 맥락(화면 따로 떨어진 `이전 소식` 묶음: `날짜 · 한 줄 · 채널` 시간순). 둘은 섞어 그리지 않는다. `past_refs[].run_id` 는 지난 브리핑 항목(`kind: "item"`)의 브리핑 번호로 서버가 채운다(화면 `브리핑 열기` → `#/briefing/<run_id>/<id>`, 그 항목으로 내려간다). 글(`message`)에는 없다.
- 창: 지난 브리핑 끝부터 지금까지(처음은 24시간). 규칙으로 줄인 뒤 AI 호출은 최대 3번, 입력 24,000자 이내. 근거 id가 없는 항목은 버린다.
- AI가 실패하면 다른 AI로 한 번, 그래도 안 되면 요약 없이 묶음 첫 줄로 만든다(`ready_degraded`). 호출은 `llm_calls`에 남는다.
- 요약 속 숫자는 코드가 근거 원문과 대조해 `mismatch`로 표시한다(숫자 앞 낱말까지 맞춰 본다: 원문에서 다른 항목의 숫자면 불일치). 화면 `요약 X · 원문 Y` / `요약 X · 원문에 없음`.

`POST /api/briefings/{id}/resummarize` → `{"ok": true}` — 요약 없이 만든 브리핑(`ready_degraded`)을 같은 범위로 다시 요약한다(브리핑 머리의 `다시 요약`). 이미 요약됐으면 409 `이미 요약됨`, 다른 작업 중이면 409 `다른 작업 중`, 연결된 AI 가 없으면 400 `연결된 AI 없음`. 진행은 `job`(`trigger: resummarize`).
- 일정: 매일 `brief_time`(KST), 앱이 켜져 있을 때. 꺼져 있던 동안 놓친 것은 가장 최근 하나만.

`POST /api/feedback` `{"item_id": 1, "value": "useful|irrelevant|more|none", "reason": "entity|type|channel|null"}` → `{"ok": true}`
- 평가와 더 알려줘는 따로 남는다(5판부터). 본문은 예전 그대로: `useful`·`irrelevant` 는 평가(둘 중 하나, 마지막 값), `none` 은 평가 풀기(더 알려줘는 그대로), `more` 는 더 알려줘(물었음, 다시 보내도 그대로, 평가는 그대로). 그래서 유용 뒤에 더 알려줘를 눌러도 유용이 남는다(예전에는 항목당 마지막 값 하나라 사라졌다).
- 읽기: 항목의 `feedback` 은 평가만(`{value: useful|irrelevant, reason}` 또는 `null`), `more: true` 는 더 알려줘를 물었음. 화면은 옛 코어가 준 `feedback.value: "more"` 를 물었음으로 읽는다.
- 30일 안에 같은 관심 종목의 서로 다른 항목 2개에 '무관'이면 다음 브리핑부터 그 종목의 일반 글을 고르지 않는다(숨김, 공시·조회공시·회사 부인 묶음은 그대로 들어간다). 항목마다 평가의 마지막 값만 센다(무관 → 취소 `none` 은 0번). 섹터·매크로는 빼지 않는다. 뒤에 온 유용·더 알려줘는 그때까지의 셈을 되돌린다(무관을 누른 항목에 더 알려줘를 눌러도 무관 표시는 남지만 셈은 되돌아간다). 화면은 이유를 묻지 않는다(`reason: null`).

`GET /api/muted` → `{"items": [{"id": 9, "name": "가람조선", "until": "..."}]}` — 숨긴 종목(브리핑 머리 `숨김 N`, 설정 > 관심 `숨김`).
`DELETE /api/muted` → `{"ok": true}` — 모두 다시 보기(지금까지의 '무관' 기록을 숨김 계산에서 뺀다).
`DELETE /api/muted/{entity_id}` → `{"ok": true}` — 그 종목만 다시 보기. 그 종목 항목들의 마지막 평가 '무관'을 취소(`none`)로 덮는다(그 항목의 무관 표시도 함께 사라진다. 더 알려줘는 그대로).

## 8. 브리핑에서 이어지는 대화
`GET /api/briefings/{id}/chat` → `{"messages": [{"id", "role": "user|assistant", "text", "web": false, "parts": [{"head", "text", "cites": [글 id], "web": [{"url", "title", "site"}], "checked": true, "unverified": false}], "sources": [...], "status": "done|queued|pending|error", "error", "item_id", "created_at", "mismatch": []}], "pending": false, "web_available": true}`
- 답 자리는 저장소에서 `reply_to` 로 자기 질문을 가리킨다(질문과 답은 한 트랜잭션에서 같이 쓴다, 화면에는 보내지 않음). `queued` 는 다른 작업이 그 AI 를 쓰는 동안. `pending` 은 `queued` 도 포함해 답을 기다리는 동안 true. 화면은 그동안 보내지 않는다.
- `web_available`: 웹 검색이 되는 AI(Claude, ChatGPT)가 켜져 있음. 아니면 화면의 웹 검색 스위치는 꺼진 채 비활성.
- `parts[].unverified = true`: 그 줄이 인용한 글이 모두 미확인 소식(`nature.decide` 가 `unverified`)이다. 화면은 줄 끝에 `미확인`. 답 글에서도 `(풍문)` 꼬리표는 지운다.
- `parts[].checked = false`: 웹에서만 온 줄이라 숫자를 저장된 원문과 대조하지 않았다(화면 `숫자 미대조`). 근거 칩은 `채널 MM/DD`.
`POST /api/briefings/{id}/chat` `{"text": "...", "item_id": 1|null, "web": true}` → `{"ok": true, "message_id": 12}` — 답은 뒤에서 만들고 화면은 `pending` 동안 1.5초마다 다시 읽는다(스트리밍 없음).
- 근거는 그날 브리핑 항목의 근거·과거 글 + 저장소 검색. 근거가 없으면 "저장된 자료에 없습니다."(화면은 그 아래 `웹 검색으로 다시`), 시세·매매 질문(지금 얼마·시초가·목표가 얼마, 사도 돼?·손절가 어디·비중 늘릴까 등)은 AI를 부르지 않고 `시세·매매 판단 없음`. 리포트가 제시한 목표가·어제 종가, 외국인·기관·회사의 매수·매도 시점처럼 사실을 묻는 질문은 답한다.
- 근거 검색: 질문에 `오늘`·`어제`·`간밤`·`이번 주`·`그제` 가 있으면 그때(KST)부터의 글을 먼저 찾고 모자라면 기간 없이 채운다(`어제` 는 어제 0시부터 지금까지 — 미국 장 마감 기사가 오늘 아침에 오므로). 검색 결과의 한 줄 감상(80자 미만·주소·숫자 없음)은 뒤로, 제목이 같은 글은 한 칸만.
- 프롬프트 첫 줄에 지금 시각(KST)을 넣고, 숫자 끝에 `(MM/DD)` 를 붙이게 한다. `더 알려줘` 답은 `확인`·`세부`·`과거` 머리로.
- `web: true`(직접 쓴 질문만, `item_id` 가 있으면 무시): 그 질문 한 번만 AI CLI 의 웹 검색을 허용한다. 저장된 글이 먼저, 웹은 보탬. 저장된 글이 없어도 AI를 부른다.
  - 웹 질문의 프롬프트에는 브리핑 본문·대화 기록을 넣지 않고(검색어로 새지 않게) 검색만 시킨다. 검색어에 다른 종목 이름을 넣지 말 것, 지금 시세·목표가·전망은 찾지 말 것(`found=false`), 7일보다 오래된 기사는 `지난 기사:` 로 시작.
  - Claude: `--safe-mode`(CLAUDE.md·스킬·플러그인·훅·MCP 끔, 로그인·모델은 그대로) `--tools "WebSearch" --allowedTools "WebSearch"`(그 밖의 도구 없음), `--strict-mcp-config --disallowedTools "mcp__*" --permission-mode dontAsk`. 웹이 아닌 호출은 `--tools ""`.
  - Codex: `-c web_search="live"`(아니면 `"disabled"`), `--sandbox read-only --ignore-user-config --ignore-rules -c mcp_servers={} --ephemeral`, 그리고 `codex features list` 로 읽은 기능 가운데 꼭 필요한 것(`auth_elicitation`, `secret_auth_storage`, `enable_request_compression`, `remote_compaction_v2`) 밖은 모두 `--disable <이름>`(실행 파일·수정 시각별로 한 번 읽어 둔다).
  - Ollama 는 웹 검색이 없다: 켜진 AI 가 Ollama 뿐이면 `웹 검색 가능한 AI 없음(Claude, ChatGPT)`. 시간 한도 420초(웹이 아니면 그대로).
  - 웹 출처는 코드가 거른다: `https` 만, 500자 이하, 사용자 정보·제어 문자·`localhost`·IP 주소·443 밖 포트 제외, 주소의 질의·조각이 120자를 넘거나 관심 종목 이름이 들어 있으면 제외, 줄마다 3개까지, 제목 120자. 출처가 하나도 남지 않은 웹 줄은 버린다. `chat_web_sources` 에 저장, 화면은 글자로만 그린다(사이트 이름 → 바깥 브라우저).
  - 호출은 `llm_calls.web = 1` 로 남는다. 근거·웹 모두 없으면 "저장된 자료와 웹 검색에서 찾지 못했습니다.".
- 질문 주제는 `chat_topics`에 남는다(다음 단계: 브리핑 고르기에 반영).

## 9. 브리핑 시각
`GET /api/settings/briefing` → `{"time": "07:00", "skip_closed": true}` · `POST /api/settings/briefing` `{"time": "06:30"}` 또는 `{"skip_closed": false}`(보낸 것만 바꾼다) → `{"ok": true}`

### 9-1. 요약 담당과 수집기
`GET /api/settings/summarizer` → `{"value": "app|mcp", "options": ["app", "mcp"]}` · `POST /api/settings/summarizer` `{"value": "mcp"}` → `{"ok": true}`
`GET /api/settings/collector` → `{"registered": true|false|null, "last": {"at", "result": "made|failed|nothing|app_running", "run_id"}|null}` (화면의 `수집기` 줄. 요약 담당과 관계없이 보인다)

- 수집기(`python -m pfa.collector`, 작업 스케줄러 작업 `PFA-collector`)는 요약 담당이 무엇이든 브리핑 시각에 등록된다. 앱이 꺼져 있을 때 그 시각의 브리핑을 만든다: `app` 이면 앱과 같은 AI 호출(이 PC 에 로그인된 claude·codex, `backend/collector_ai.py`)로 요약하고 웹훅 알림까지, `mcp` 면 요약 없는 브리핑(요약은 Claude 예약 작업).
- 등록 시점: 요약 담당을 저장할 때, 브리핑 시각을 바꿀 때, 첫 설정을 끝낸 앱 틀이 열릴 때(없을 때만). 지우는 것은 PFA 제거뿐이다.
- 브리핑 시각을 바꾸면(화면·MCP `update_briefing_settings`·`undo_change`) 바꾼 순간 이미 지난 새 시각의 칸은 만들지 않고 다음 번부터 적용된다(저장소 설정 `brief_time_changed_at`, `schedule.due_slot`).
- 요약할 재료(관심사에 맞는 묶음)가 없는 브리핑은 요약 담당이 `mcp` 여도 요약 대기가 아니며 빈 브리핑으로 저장된다(`stats.awaiting_summary` 가 false). MCP `get_briefing` 은 `mode: "empty"` 와 `message` 로 알린다.
- 등록 실패: 요약 담당이 `mcp` 이거나 `mcp` 로 바꾸는 중이면 설정을 되돌리고 500 `작업 등록 실패`. `app` 이면 설정은 저장하고 `registered: false` 로만 보인다(앱이 켜져 있을 때는 앱이 만든다).

## 10. 진단
`GET /api/diagnostics` → `{"messages": 2140, "clusters": 980, "db_bytes": 4300000, "llm_24h": {"calls": 3, "failed": 0, "web": 1}, "runs": [최근 5개]}` (`runs[].status` 에 `skipped` 가 있을 수 있다)

## 11. 알림(디스코드 웹훅)
브리핑이 만들어지면 사용자가 디스코드 채널에 만든 웹훅으로 짧은 글을 보낸다(폰 푸시 알림). 코어가 표준 라이브러리(urllib)로 웹훅 주소에 직접 요청한다.
- 보내기만 한다(웹훅 정보 `GET` 한 번 + 글 `POST`). 받는 길 없음. 앱이 여는 포트는 그대로 0개.
- 받아들이는 주소는 `https://discord.com/api/webhooks/<숫자 id>/<토큰>` 과 `discordapp.com`, `ptb.`·`canary.` 하위 도메인 꼴뿐이다. 다른 호스트·`http`·다른 경로·쿼리·끝 슬래시는 400 `웹훅 주소 형식 오류`. 보내는 쪽(`http_transport`)도 같은 검사를 다시 하고, 리다이렉트는 따라가지 않는다(3xx 는 `웹훅 응답 거절`). 그래서 앱이 임의 주소로 요청을 보내는 길이 없다.
- 웹훅 주소는 그 자체가 비밀이다. keyring(서비스 `PFA`, 항목 `discord_webhook_url`)에만 둔다. 파일·로그·API 응답·오류 문장에 나오지 않는다(응답은 웹훅 이름과 연결 여부만. 디스코드가 정보 응답에 돌려주는 `token` 도 버린다).
- 옛 텔레그램 봇 알림이던 때의 keyring 항목 `tg_bot_token`·저장소 `notify_bot` 은 앱을 켤 때, 연결할 때, 끊을 때 지운다.

`GET /api/notify` → `{"hook": "내 웹훅"|null, "enabled": true, "last": {"ok": true, "at": "...", "error": null, "test": false, "run_id": 7}|null}`
- `hook`: 연결된 웹훅의 이름. 저장소에 이름이 있고 keyring 에 주소가 있을 때만(없으면 `null` = 연결 안 됨). 채널 이름은 웹훅 주소로는 받을 수 없어(`channel_id` 숫자뿐) 화면에 쓰지 않는다.
- `last`: 마지막으로 보낸 결과(시험 보내기 포함, `test`). 화면 `보냄 07:01` / `시험 보냄 14:02` / `실패 · <사유>`.

`POST /api/notify/connect` `{"url": "https://discord.com/api/webhooks/…"}` → `{"ok": true, "hook": "...", "enabled": true, "last": null}`
- 앞뒤 공백은 걷는다. 꼴이 틀리면 400 `웹훅 주소 형식 오류`. 주소로 `GET`(글을 보내지 않는다)해 웹훅 정보(`name`, `channel_id`, `guild_id`)를 받고, 되면 keyring 에 둔다. 연결하면 알림을 켠다.
- 오류: 400 `웹훅 없음`(401·404), 503 `연결 실패 · 인터넷 연결 확인`, 429 `요청 제한 · N초 뒤`, 502 `디스코드 서버 오류`·`웹훅 응답 거절`, 400 `요청 거절 · <상태>`.
`POST /api/notify/test` → `{"ok": true|false, "hook", "enabled", "last"}` — `PFA 알림 시험` 한 줄을 보낸다. 결과는 실패해도 200 이고 `last` 에 남는다(연결 전이면 400 `웹훅 연결 안 됨`).
`POST /api/notify/settings` `{"enabled": false}` → `{"ok": true}` — 켜기/끄기(연결 전이면 400 `웹훅 연결 안 됨`).
`DELETE /api/notify` → `{"ok": true}` — 끊기: keyring 의 주소(와 옛 봇 토큰), 웹훅 이름, 마지막 결과를 지우고 끈다(묻지 않는다).

보내기
- 브리핑을 새로 만들 때 한 번: 첫·정한 시각(`schedule`)·놓친 것(`catchup`)·손으로(`manual`). `다시 요약`과 새 글 없음으로 건너뛴 것(`skipped`)은 보내지 않는다. 항목이 0개면 보내지 않는다. 요약 없는 브리핑(`ready_degraded`)도 제목으로 보낸다.
- 같은 브리핑은 두 번 보내지 않는다: 보내기 전에 브리핑 번호를 설정 `notify_sent`(최근 200개)에 적는다. 앱을 다시 켜도 옛 브리핑을 보내지 않는다.
- 브리핑 작업은 보내기를 기다리지 않는다(뒤 스레드). 보내기가 실패해도 브리핑은 그대로이고 사유는 `last` 에만 남는다.
- 호출: `POST <웹훅>?wait=true`, 본문 `{"content", "allowed_mentions": {"parse": []}, "flags": 4}`(멘션이 알림을 울리지 않게, 링크 미리보기 끔). 시간 제한 10초, 연결 실패·5xx 는 1초 뒤 한 번 더, 429 는 응답의 `retry_after`(초, 소수) 만큼 기다린 뒤 한 번 더(뒤에서 보낼 때 60초, 화면의 연결·시험은 10초까지만 기다린다).
- 글(일반 글, 임베드 없음): 첫 줄 `PFA 브리핑 12/08 화 07:01`(요약 없으면 ` · 요약 없음`), 그 아래 구역 순서(관심 종목 → 섹터 → 매크로 → 관심 밖)로 `· 제목`(40자 넘으면 `…`), 성격이 공시면 `[공시] `, 미확인이면 `[미확인] `(제목이 이미 `공시`·`미확인` 낱말로 시작하면 붙이지 않는다). 관심 종목 줄 바로 아래 `새 소식 없음 · 이름, 이름`(5개 넘으면 `외 N`). 15줄을 넘으면 뒤 항목을 줄이고 `외 N건`. `content` 는 2000자 안(넘으면 뒤 줄부터 덜어낸다). 제목의 `* _ ~ ` | > # < [ ] \` 는 앞에 `\` 를 붙여 마크다운으로 읽히지 않게 한다. 요약 본문·링크·원문은 넣지 않는다. 조립은 `core/pfa/notify.py` 의 `compose`.

## 12. Claude 연결과 예약 작업 폴더
요약 담당이 Claude 예약 작업(`mcp`)일 때 화면에 두 줄(위 `예약 작업 폴더`, 아래 `Claude 데스크톱 채팅 연결`)로 보인다. 줄의 단추는 `선택`/`변경`(폴더)과 `설치 창 열기`(설치 파일).
`GET /api/connect` → `{"mcpb": {"made_at": "...|null", "opened": true|false|null}, "folder": {"path": "...|null", "made_at": "...|null", "state": "ok|missing_folder|missing_files|foreign|null"}}`
- `folder.state`: 고른 폴더가 지금 어떤가(고르지 않았으면 null). `missing_folder` 폴더가 없어짐 / `missing_files` PFA 설정 파일이 빠짐 / `foreign` PFA 가 만들지 않은 Claude 설정이 들어 있음. `ok` 가 아니면 화면이 그 줄에 상태값(`폴더 없음`·`PFA 설정 파일 없음`·`다른 Claude 설정 있음`)을 보인다. `Claude 데스크톱 채팅 연결` 줄의 상태값은 `mcpb` 에서 나온다: `opened` null → `안 함` / true → `설치 창 띄움 · <made_at 시각>` / false → `열지 못함`.
`POST /api/connect` → 같은 모양: Claude 데스크톱 설치 파일(`<데이터 폴더>\connect\pfa.mcpb`)을 만들어 Windows 연결 프로그램으로 연다(Claude 데스크톱이 설치 창을 띄운다). 열지 못하면 오류가 아니라 `opened: false`. 폴더는 만들지 않는다. 이미 고른 폴더가 있으면 그 폴더의 PFA 설정 파일만 지금 설치 위치에 맞춰 다시 쓴다(`ok`·`missing_files` 일 때만. 사용자가 그 폴더에 넣은 다른 Claude 설정은 덮어쓰지 않고, 없어진 폴더는 만들지 않는다).
`POST /api/connect/folder` `{"path": "<사용자가 고른 폴더>"}` → 같은 모양: 그 폴더에 `.mcp.json`(제한 모드 서버 하나)과 `.claude\settings.json`(허용 8개·거부 규칙)만 쓰고 경로를 저장한다(저장소 `task_folder`). 폴더 자리는 PFA 가 정하지 않는다: 화면의 `선택`이 폴더 고르기 창(Electron, `window.pfa.pickFolder`)을 띄워 받은 경로를 보낸다. 이미 고른 폴더를 다시 골라도 같은 규칙이다(PFA 가 만든 파일만 다시 쓴다). 사용자가 직접 고른 것이므로 다른 파일이 든 폴더도 받는다. MCP 도구 `set_task_folder` 와 같은 함수(`connect.choose_task_folder`)를 쓴다. 다른 폴더로 바꾸면 앞 폴더에서 PFA 가 만든 두 파일만 지운다(다른 파일은 그대로, `.claude` 는 비었을 때만 지운다).
- 400 구절: `폴더 경로 없음`, `폴더 경로 오류`(상대 경로), `없는 폴더`, `PFA 데이터 폴더와 겹치는 폴더`, `홈 폴더나 그 위 폴더`(사용자 홈 폴더 자체·그 위 폴더·드라이브 루트), `Claude 설정 폴더 안`(`~/.claude` 안), `다른 Claude 설정이 있는 폴더`(두 파일 가운데 PFA 가 만들지 않은 것이 이미 있음. 덮어쓰지 않는다), `폴더에 쓰지 못함`.
`POST /api/connect/folder/open` → `{"ok": true}`: 고른 폴더를 탐색기로 연다. 고른 폴더가 없으면 409 `폴더 없음`.

## 데이터 위치
- 데이터 폴더 `PFA_DATA_DIR`(앱 기본 `%LOCALAPPDATA%\PFA\`): 세션 `telegram.session`, 저장소 `pfa.db`(SQLite, `PRAGMA user_version` 으로 판 관리, 지금 5판(4판: `briefing_items.nature`·`source_name` 열을 더하고, 이미 저장된 제목·요약·과거와 AI 답에서 `(풍문)` 꼬리표를 지운다. 사용자 질문은 그대로. 5판: 피드백 줄마다 갈래 `feedback.kind`(`rate` 평가 / `more` 더 알려줘)를 붙여 갈래마다 마지막 줄을 읽는다. 옛 줄은 지우거나 고치지 않고 갈래만 붙인다: `more` 는 `more`, 바로 앞 줄이 `more` 인 `none` 은 `more`(그 더 알려줘를 지운 것), 나머지 `useful`·`irrelevant`·`none` 은 `rate`. 그래서 예전에 유용 → 더 알려줘로 눌러 화면에서 사라졌던 유용이 다시 보인다). 올릴 때 `pfa.v{n}.bak` 백업(SQLite backup, WAL 까지 포함), 마이그레이션은 판마다 한 트랜잭션이라 실패하면 그 판 그대로. 켜질 때 저장 규칙(쓰레기 글·이름표 규칙) 판이 바뀌었으면 저장된 글에 다시 적용), 잠금 `core.lock`, 관심 지도 `interests.yaml`(옮길 때 `interests.yaml.bak`), AI 연결 시험 결과 `llm_tests.json`. AI 계정 폴더 `ai\claude\`, `ai\codex\` 는 시험과 `PFA_AI_HOME` 을 준 실행에서만 쓴다(보통은 PC 의 로그인을 그대로 쓴다. 예전 판이 만든 `ai\` 폴더가 남아 있으면 더 쓰지 않는 로그인 파일이니 지워도 된다)
- 예전 `channels.json`(데이터 폴더)과 `measure.json`(데이터 폴더의 `out` 폴더)은 처음 한 번 저장소로 옮긴다(읽기만, 파일은 남김).
- 비밀: keyring 서비스 `PFA`, 항목 `tg_api_id`, `tg_api_hash`, `discord_webhook_url`(알림 웹훅 주소)
- 알림 설정(저장소 `settings`): `notify_hook`(웹훅 이름), `notify_enabled`, `notify_last`(마지막 결과), `notify_sent`(보낸 브리핑 번호). 주소는 없다
- 시험용 환경 변수: `PFA_FAKE_TG=1`(가상 채널 12곳·글 200여 건, `core/pfa/corpus.py`), `PFA_FAKE_LLM=1`(가짜 AI, `fail:claude`면 Claude만 실패), `PFA_FAKE_DISCORD=1`(가짜 디스코드 `core/pfa/testing.FakeDiscord`: discord.com 을 부르지 않고 보낸 글(`content`·`allowed_mentions`·`flags`, 주소 없음)을 `<데이터 폴더>/fake-discord.jsonl` 에 한 줄씩 남긴다. 주소의 웹훅 id 끝 세 자리가 `404` 없는 웹훅, `429` 보낼 때마다 한 번 요청 제한(retry_after 0.5초), 그 밖은 정상 `PFA 시험 웹훅`), `PFA_COLLECT_GAP`(채널 사이 초), `PFA_FAKE_TG_DELAY`(가짜 텔레그램이 채널 하나 읽는 데 걸리는 초), `PFA_TICK_SECONDS`(일정 확인 간격), `PFA_FAKE_TG_FEED`(가짜 텔레그램에 새 글을 넣는 파일. 한 줄에 `{"channel": 사용자명|제목, "text": ...}`, 채널을 읽을 때마다 새로 적힌 줄을 지금 시각의 글로 올린다. E2E 전용)
