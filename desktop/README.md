# PFA 데스크톱 앱 (Electron + React)

PFA를 브라우저가 아니라 **앱 창**으로 띄운다. 내 PC에 열린 주소(포트)는 없다.

## 실행
프로젝트 루트의 `PFA.bat`을 더블클릭한다. 처음 한 번은 필요한 부품(npm, 그리고 `requirements.txt` 의 Python 패키지)을 설치하고 화면을 빌드하느라 조금 걸린다.
그 뒤로도 `package-lock.json` 이 바뀌면 npm 을, 화면 소스(`renderer/src`·`public`·설정 파일·`package.json`)가 `dist` 보다 새로우면 빌드를, `requirements.txt` 가 지난번 설치한 것(`%LOCALAPPDATA%\PFA
equirements.installed.txt`)과 다르면 pip 을 다시 돈다(버전은 `==` 로 고정).
PFA 는 하나만 켜진다: 같은 데이터 폴더를 쓰는 코어가 이미 있으면 두 번째 코어는 `PFA가 이미 켜져 있음`.

| 명령 (`cd desktop`) | 하는 일 |
|---|---|
| `npm start` | 화면을 빌드하고 앱을 켠다 |
| `npm run build` | 화면만 빌드한다(`renderer/dist`) |
| `npm run watch` | 화면 소스를 고칠 때마다 다시 빌드한다. `PFA_DEV=1` 로 띄운 앱 창에서 `Ctrl+R` 로 새로 읽는다 |
| `npm test` | 창 없이 도는 시험: 파이프 통신·파일 규칙(node) + 화면 로직·부품(Vitest) |
| `npm run typecheck` | TypeScript 검사 |
| `npm run dist` | 설치 파일을 만든다(`dist-installer/PFA-Setup-<버전>.exe`). 화면 빌드 → Python 묶음(`scripts/prepare-python.js`: python.org embeddable 3.12.10 + `requirements.txt`, `build/python`) → electron-builder(NSIS, 사용자 단위). 빌드하는 PC 에 pip 이 있는 Python 3.12 64비트가 하나 필요하다 |
| `npm run pack` | 설치 파일 없이 풀어 놓은 앱(`dist-installer/win-unpacked`)만 만든다. 이것으로 `PFA_E2E_EXE=<PFA.exe 경로> node test/e2e/flow-fake.e2e.js` 처럼 시험한다(PATH 에서 conda·Node·Python 을 빼고 PFA_PYTHON 없이 띄움) |
| `npm run test:e2e` | 빌드한 뒤 진짜 앱을 격리 데이터로 띄워 클릭한다(`test/e2e/app.e2e.js`). 2부(`core-flow.js`)는 진짜 코어를 가짜 텔레그램·가짜 AI·가짜 디스코드로 띄워 첫 실행 → 수집 → 채널 확인 → 첫 브리핑 → 피드백 → 질문·웹 검색 질문 → 설정 > 알림(다른 주소·없는 웹훅·요청 제한 웹훅·끊기·연결·시험 보내기) → 새 글 읽고 만들기(0건이면 안 만들고 안 보냄, 새 브리핑마다 웹훅으로 한 번 보냄) → 채널 표 숫자·새 채널 읽기 → 다시 켜기(또 보내지 않음)까지 |
| `node test/e2e/sweep.e2e.js --out <폴더>` | 진짜 코어 + 가짜 텔레그램·AI 로 모든 화면을 1280·900·800·640 × 라이트·다크로 찍고 넘침·잘림·겹침을 잰다(`sweep.json`, 화면별 합친 그림) |
| `node test/e2e/flow-fake.e2e.js` | 가짜 응답으로 첫 실행·브리핑(출처·이전 소식)·대화(웹 출처)·사이드바 기록으로 지난 브리핑 이동(좁은 창의 펼친 사이드바 포함)·채널 표·설정(시각·항목 수·휴장일·테마)·로그인 풀림 띠와 창 안 QR 로그인을 지나간다(화면 확인용) |
| `python -m pytest core/tests backend/tests` (루트, `pfa` 환경) | 코어(저장소·수집·검색·브리핑·대화·일정)와 서버 시험 |

Python 위치를 바꾸려면 환경변수 `PFA_PYTHON`에 `python.exe` 경로를 넣는다
(기본값: `%USERPROFILE%\anaconda3\envs\pfa\python.exe`).

## 구조
```
[화면: renderer/ (React + TypeScript, Vite 로 빌드 → renderer/dist)]
   │  api.state()  →  window.pfa.api("GET", "/api/state")
   ▼
[preload.js]  화면에 통로 하나(window.pfa.api)만 열어 줌
   ▼  ipc
[main.js]     창, 전용 주소 pfa://app/ (renderer/dist 만 내보냄, CSP), 단일 실행, 종료 정리
   ▼
[bridge-client.js]  Python을 자식 프로그램으로 켜고 한 줄 JSON으로 요청·응답 짝짓기
   ▼  stdin / stdout 파이프
[backend/bridge.py]  받은 요청을 코어 로직(server.py)에 메모리 안에서 전달
   ▼
[core/pfa/]  저장소(pfa.db)·수집·검색·브리핑·대화·일정. server.py 는 HTTP 모양만 맡는다
```

| 파일 | 하는 일 |
|---|---|
| `main.js` | 창 띄우기(최소 640×560), `pfa://app/`로 화면 빌드 결과만 보여 주기, 바깥 링크는 평소 브라우저로, 닫을 때 Python까지 정리. Electron 기본 메뉴는 없앤다(`Menu.setApplicationMenu(null)`) |
| `shortcuts.js` | 메뉴 없이 남기는 창 단축키: 확대 `Ctrl+=`·축소 `Ctrl+-`·원래 크기 `Ctrl+0`. 복사·붙여넣기·전체 선택·실행 취소는 입력칸이 처리한다. `Ctrl+W`(확인 없이 종료)·`Ctrl+R`(쓰던 질문 지움)·`Alt`(영어 메뉴)는 없다. 개발용 다시 읽기(`Ctrl+R`·`F5`)·개발자 도구(`Ctrl+Shift+I`·`F12`)는 `PFA_DEV=1` 일 때만 |
| `static-files.js` | `pfa://app/…` 주소를 `renderer/dist` 의 파일로 바꾸는 규칙(폴더 밖 차단, 파일 종류, CSP) |
| `open-arg.js` | 실행 인자 `--open=telegram|channels|briefing|interests|brief|notify|ai` 를 화면 주소의 # 로 바꾸는 허용 목록(그 밖의 값은 무시). 켜져 있으면 두 번째 실행이 기존 창을 그 화면으로 보낸다 |
| `preload.js` | 화면이 쓸 수 있는 기능을 `window.pfa.api` 하나로 제한 |
| `bridge-client.js` | Python 실행·요청 번호 붙이기·응답 짝짓기·시간 초과·프로세스 트리 종료 |
| `renderer/` | 화면 소스. 아래 참고 |
| `test/` | `bridge-client.test.js`, `static-files.test.js`, `shortcuts.test.js`(node), `e2e/`(Playwright) |

### 화면 (`renderer/`)
```
index.html            CSP meta, 진입점
vite.config.mts       빌드·Vitest 설정 (base './', 개발 서버 없음)
public/fonts/         Pretendard Variable woff2 + LICENSE.txt (SIL OFL 1.1)
src/
  main.tsx, App.tsx   시작: /api/state 로 첫 실행 흐름과 앱 틀 중 하나를 고름
  styles.css          디자인 토큰(CSS 변수) + 부품 클래스. Tailwind 가 토큰을 참조
  api/                types.ts(응답 모양), client.ts(코어를 부르는 단 하나의 통로)
  lib/                화면과 무관한 로직: 키 검사·붙여넣기 추출, 단계 복원, 채널 미리 고르기·채널 표(체크 = 읽기), AI 상태, 시각(날짜 칸 '오늘'·'어제'·'12/03 수'), 브리핑 기록 묶기·이동·빈 브리핑 빼기(runs.ts), 작업 진행 글자(jobs.ts: 사이드바·브리핑·채널이 같은 글자), 자동 저장 줄 세우기(serialSave.ts: 요청 하나씩, 마지막 값이 이긴다)
  components/         여러 화면이 쓰는 부품: 입력·오류·확인 창, 채널 표(ChannelReview.tsx 의 ChannelTable: 채널 확인과 채널 화면이 같이 씀), 첫 실행 채널 고르기(ChannelPicker), AI 줄, 관심 칸(종목 입력, 섹터·매크로 선택지 OptionPicker), 시각 고르기(TimePicker), 창 안 QR 로그인(QrDialog)
  onboarding/         첫 실행 4단계: 키 → QR → 채널 → AI → 관심
  shell/              앱 틀: 사이드바(브리핑·채널·설정, 그 아래 브리핑 기록(RunList), 맨 아래 상태), 텔레그램 끊김 띠(다시 연결·QR 로그인), 첫 수집 진행·채널 확인, 채널, 설정(브리핑 시각·항목 수·휴장일, 관심·숨김, 테마, 진단. 바꾸면 조용히 저장하고 실패했을 때만 그 줄에 오류)
                      브리핑 기록: 하루 한 묶음, 왼쪽 칸에 날짜('오늘'·'어제'·'12/03 수', 다른 해는 해가 바뀌는 자리에 `2025년` 한 줄), 오른쪽에 최신 시각부터 줄마다 두 줄: 윗줄 대표 이름(코어 `runs[].names` 의 앞 둘이 칸에 들면 `한빛전자·세종바이오`, 아니면 하나 + `외 N`, 긴 이름은 말줄임, 전체는 마우스를 올리면), 아랫줄 `시각 · 항목 N · 질문 N`(+ `요약 없음`). 항목이 없으면 아랫줄만. 줄 36px, 석 달치(65줄)가 2,641px(이름 없을 때 2,237px). 지금 보는 줄은 강조선. 한 번 누르면 그 브리핑과 그 대화. Tab 한 번 + ↑↓ PageUp PageDown Home End Enter.
                      항목도 질문도 없는 정한 시각·놓친 브리핑(글 0건)은 기록·`[` `]`·'최신'에서 뺀다(직접 연 것만 보인다). 그래서 그런 브리핑이 생겨도 보던 브리핑이 그대로 최신이다.
                      1000px 이하: 사이드바가 아이콘 줄(52px)로 접히고, 기록 단추·상태 점을 누르면 사이드바 전체(기록·상태 글)가 본문 위로 펼쳐진다(Esc·바깥 클릭·고르면 닫힘)
  briefing/           브리핑 문서(한 열: 섹션·항목·피드백, 머리에 요약 없음+다시 요약·못 읽은 채널·숨김(종목마다 다시 보기))와 그 아래 대화(웹 검색 스위치, 웹 출처는 사이트 이름 → 바깥 브라우저).
                      항목 평가: `유용`·`무관`(둘 중 하나, 다시 누르면 풀림) | `더 알려줘`(물었음, 따로 남는다. 유용을 누른 뒤 더 알려줘를 눌러도 유용은 그대로). 단축키 U·X·M.
                      항목: 요약 바로 아래 `출처`(소식 성격(공시/조회공시/발표·보도·리서치 + 주체/미확인) + 채널 칩, 누르면 그 줄 아래 원문 팝업 `출처 · 채널 · 시각`), 그다음 `관련`, 따로 떨어진 `이전 소식` 묶음(왼쪽 선, `날짜 · 한 줄 · 채널` 시간순, 누르면 그 줄 아래에서 펼쳐 원문 열기·지난 브리핑이면 브리핑 열기(`#/briefing/<번호>/<항목>`: 그 브리핑의 그 항목으로 내려가 왼쪽 강조선으로 짚는다), 없으면 그리지 않음).
                      대화 답의 출처 칩·팝업은 항목의 출처와 같은 부품(SourcePop.CiteChip), 답 머리 `과거`는 `이전 소식`으로. 마지막 답이 실패하면(`구독 사용 한도 도달` 등) 그 아래 `다시 시도`가 같은 질문을 다시 보낸다.
                      설정 > 알림: `디스코드 웹훅` 줄(연결 전: 주소 칸(가림) + `연결`, 연결 뒤: 웹훅 이름 + `시험 보내기` · `끊기`(묻지 않음))과 `브리핑 알림` 스위치(그 아래 마지막 결과 `보냄 07:01` / `시험 보냄 14:02` / `실패 · 웹훅 없음`). 좁은 창(760px 이하)에서는 주소 칸이 이름 아래로 내려간다(`NotifySection.tsx`)
                      관심이 비었으면 문서 위에 `관심 없음` + `관심 넣기`(설정 > 관심). 텔레그램 띠의 `다시 연결`이 또 실패하면 `다시 연결 실패 · HH:MM`. `새 글 읽고 만들기`는 도는 동안 `aria-disabled`(키보드로 누른 단추에 초점이 남는다).
                      지난 브리핑을 보는 동안 위 막대에 `지난 브리핑` + `최신으로`. 단축키 J/K 항목 이동, [ ] 이전·다음 브리핑, / 질문 칸(웹 검색 스위치에서 Enter 도 보내기)
  **/*.test.ts(x)     Vitest
```

- 서버 상태는 TanStack Query 가 맡는다(상태·채널·관심 종목·AI·수집·브리핑 진행과 답 기다리기의 폴링). 대화는 스트리밍하지 않는다: 파이프가 요청·응답 한 번씩이고 CLI 도 JSON 을 끝에 한 번에 내므로 '답 쓰는 중'을 보이며 1.5초마다 다시 읽는다.
- 화면 전환은 주소의 `#` 뒤(`#/settings/ai`)다. 새로고침해도 남는다. `#/briefing` 은 늘 최신 브리핑, `#/briefing/<번호>` 는 지난 브리핑에 머무는 주소다(사이드바 기록의 줄이 이 주소로 가는 링크). 새 브리핑이 생기면(수동·정해진 시각 모두) 지난 브리핑을 보던 중이어도 최신으로 옮기고 맨 위로 올린다. 쓰던 질문은 브리핑마다 따로 남는다.
- AI·텔레그램에서 온 문자열은 React 요소로만 그린다(`dangerouslySetInnerHTML` 없음).
- 스타일은 인라인 `style` 속성을 쓰지 않는다(CSP `style-src 'self'`).

## AI 연결
PFA 가 부르는 claude·codex 는 이 PC 의 로그인을 그대로 쓴다(이미 로그인돼 있으면 PFA 에서 다시 로그인하지 않는다). PC 의 로그인을 푸는 로그아웃은 PFA 에 없다.
요약·대화 호출은 로그인만 빌리고 사용자 맞춤(CLAUDE.md·플러그인·훅·MCP)은 읽지 않는다. 시험에서는 `PFA_DATA_DIR\ai\…` 의 전용 계정 폴더로 돌아 PC 의 실제 로그인을 건드리지 않는다(`PFA_AI_HOME` 으로 폴더를 주면 실제 실행에서도 따로 로그인한다).
로그인은 터미널 창 없이 공식 CLI가 기본 브라우저를 연다(claude 는 브라우저가 보여 준 코드를 화면의 `코드` 칸에 넣을 수도 있다). 로그인이 끝나면 연결 시험이 저절로 돈다. 설치는 창을 띄우지 않고 그 AI 줄에서 돈다(진행 막대·설치 출력의 마지막 줄·걸린 시간·`취소`). 끝나면 설치 여부를 다시 확인한다. 로그아웃 단추는 전용 계정 폴더로 돌 때만 보인다. 자세한 계약은 `backend/API.md` 5절.
대화의 `웹 검색` 스위치를 켠 질문 한 번만 CLI 의 웹 검색을 허용한다(Claude 는 `--safe-mode` + WebSearch 만, Codex 는 `web_search="live"` + 규칙·MCP·필요 없는 기능 끔, 그 밖의 도구·셸은 막음). 기본은 꺼짐이고 보낸 뒤 다시 꺼진다. 웹 질문에는 브리핑 본문·대화 기록을 넣지 않는다. 계약은 API.md 8절.

## 브리핑 알림(디스코드 웹훅)
폰에 푸시 알림이 오도록 브리핑이 만들어지면 사용자의 디스코드 채널 웹훅으로 제목만 담은 짧은 글을 보낸다(계약은 API.md 11절).
켜는 순서: 디스코드 서버 설정 > 연동 > 웹후크 > 새 웹후크 > `웹후크 URL 복사` → 설정 > 알림의 주소 칸에 붙여 `연결`(글은 보내지 않고 웹훅 이름만 받는다) → `시험 보내기` 로 `PFA 알림 시험` 이 오는지 확인. 폰에 디스코드 앱이 있어야 푸시가 온다.
웹훅 주소는 그 자체가 비밀이라 Windows 자격 증명 저장소(keyring `PFA` / `discord_webhook_url`)에만 있다. 받아들이는 주소는 `https://discord.com/api/webhooks/<id>/<토큰>`(`discordapp.com`·`ptb.`·`canary.` 포함) 꼴뿐이고 리다이렉트는 따라가지 않는다. 코어는 보내기만 하고(받지 않음, 포트 없음) 멘션은 울리지 않게 보낸다. 시험은 모두 가짜 디스코드(`PFA_FAKE_DISCORD=1`)로 돈다.

## 왜 서버가 없나
화면은 Python을 직접 부를 수 없어서 예전에는 Python이 `127.0.0.1:8765`를 열고 기다렸다.
지금은 Electron이 Python을 자식 프로그램으로 켜고 둘이 파이프로만 대화한다. 다른 프로그램은 끼어들 수 없다.
개발 중에도 Vite 개발 서버를 쓰지 않는다(`npm run watch` + `PFA_DEV=1` 로 띄운 창에서 `Ctrl+R`). 실행 경로가 하나라 포트 0개가 늘 지켜지고, 시험한 것과 쓰는 것이 같다.

브라우저 방식(`python backend\server.py`)은 비교·개발용으로 남아 있다. `server.py` 가 같은 `renderer/dist` 를 내보내고, 화면은 `window.pfa` 가 없으면 같은 경로로 `fetch` 한다. 이 방식은 포트를 연다.
