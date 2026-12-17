# PFA

텔레그램 채널의 글을 모아 매일 브리핑으로 보여 주는 Windows 데스크톱 앱입니다. 내 텔레그램 계정과 관심 종목이 걸린 데이터라서 모든 것이 이 PC 안에서만 돕니다(열린 포트 없음).

## Claude 에게 맡기기

Claude Code 에 이 저장소 주소를 주고 "PFA 설치하고 설정해 줘"라고 하면 아래 순서로 진행합니다. 텔레그램 API 키·로그인처럼 PFA 창에서만 되는 일은 직접 합니다.

PFA 용 빈 폴더를 하나 만들어 그 폴더에서 Claude 를 열고 시작하면, 요약을 Claude 예약 작업에 맡길 때 그 폴더가 그대로 예약 작업 폴더가 됩니다(그 폴더에서 여는 Claude 는 PFA 브리핑 도구 8개만 쓰게 됩니다).

### Claude 가 따를 순서

이 저장소 주소와 함께 PFA 설치를 부탁받은 Claude 는 이 순서를 따른다.

1. Windows 이고 셸 명령을 실행할 수 있는지 확인한다. Windows 가 아니면 PFA 는 Windows 전용이라고 알리고 멈춘다. 셸을 쓸 수 없는 곳(웹·앱 채팅)이면 Claude Code 에서 다시 부탁하라고 안내하고 멈춘다.
2. 무엇을 설치하는지(이 저장소의 Claude Code 플러그인 `pfa`, PFA 앱) 알리고 동의를 받은 뒤 플러그인을 설치한다.
   ```
   claude plugin marketplace add Nagnero/pfa-telegram-briefing
   claude plugin install pfa@pfa
   ```
3. PFA 앱을 설치한다. 플러그인의 [설치 안내](plugin/skills/install/SKILL.md) 2~4번을 그대로 따른다(이 저장소 최신 릴리스의 `PFA-Setup-*.exe` 를 받아 실행).
4. 사용자에게 `/reload-plugins` 를 입력해 달라고 한다(안 되면 Claude Code 를 다시 켠다). 슬래시 명령은 Claude 가 대신 입력할 수 없다. 그러면 플러그인의 설정 안내와 PFA 도구(`pfa`)가 붙는다.
5. [설정 안내](plugin/skills/setup/SKILL.md)(`/pfa:setup`)를 따라 남은 단계를 끝낸다.

하지 않는 것: 텔레그램 API 키·인증 코드·비밀번호를 대화로 받지 않는다(PFA 창에서만 넣는다). 릴리스가 아닌 곳의 실행 파일로 대신하지 않는다. 릴리스나 설치 파일을 찾지 못하면 지어내지 말고 그 사실을 알린다.

## 설치

1. 설치 파일 `PFA-Setup-<버전>.exe` 를 실행합니다. 관리자 권한은 필요 없고, `%LOCALAPPDATA%\Programs\PFA` 에 설치됩니다.
2. 코드 서명을 하지 않아서 Windows SmartScreen 경고가 뜹니다. "추가 정보" → "실행" 을 누릅니다.
3. Node.js·Python·conda 는 필요 없습니다. Python 과 패키지가 설치 파일 안에 들어 있고, 설치한 뒤 인터넷으로 패키지를 받지 않습니다.

설치 파일은 `desktop` 폴더에서 `npm run dist` 로 만듭니다(아래 "개발 실행").

## 처음 쓰기

앱을 열면 안내에 따라 진행합니다.

1. 텔레그램 API 키: 각자 <https://my.telegram.org> 에서 발급합니다(API ID, API hash). 앱에 입력하고 전화번호·인증 코드로 로그인합니다.
2. 읽을 채널과 관심 종목을 고릅니다.
3. 요약 담당(앱 / Claude 예약 작업)을 고릅니다. 앱을 고르면 이 PC 에 로그인된 Claude Code 나 Codex 로 요약합니다.

## 정한 시각의 브리핑

브리핑 시각이 되면 Windows 작업 스케줄러의 `PFA-collector` 가 창 없이 돌아 브리핑을 만듭니다. PFA 를 켜 두지 않아도 됩니다(PC 가 꺼져 있었으면 켠 뒤에 한 번 돕니다). PFA 가 켜져 있으면 PFA 가 직접 만듭니다.

- 요약 담당이 앱: 글을 모으고 이 PC 의 AI 로 요약까지 합니다. Claude 데스크톱 앱은 필요 없습니다.
- 요약 담당이 Claude 예약 작업: 글만 모아 두고, 요약은 아래 예약 작업이 씁니다.

`PFA-collector` 는 첫 설정을 끝낸 PFA 를 열 때 등록되고, 등록 여부와 마지막 결과는 설정 > 브리핑의 `수집기` 줄에 보입니다.

- 브리핑 시각을 바꾸면 다음 번부터 적용됩니다. 바꾼 순간 이미 지난 시각으로는 브리핑을 만들지 않습니다(아직 오지 않은 시각이면 오늘 그 시각에 만듭니다).
- 관심사에 맞는 글이 없으면 빈 브리핑으로 저장됩니다. 요약 담당이 Claude 예약 작업이어도 요약 대기로 남지 않습니다.

## Claude 연결

앱의 설정 > 브리핑에 두 줄이 있습니다.

- `예약 작업 폴더`: 요약 담당을 Claude 예약 작업으로 둘 때의 작업 폴더입니다. Claude 가 설정을 돕는 대화의 작업 폴더를 기본으로 정하고, 작업 폴더가 없는 대화면 `선택`으로 직접 고릅니다. PFA 는 그 폴더에 PFA 설정 파일 두 개(`.mcp.json`, `.claude\settings.json`)를 씁니다. 그 폴더에서 여는 Claude 가 PFA 브리핑 도구 8개만 쓰게 하는 파일입니다. 상태값은 `PFA 설정 파일 없음`, `폴더 없음`, `다른 Claude 설정 있음`.
- `Claude 데스크톱 채팅 연결`: `설치 창 열기` 를 누르면 Claude 데스크톱 설치 파일(`.mcpb`)을 만들어 엽니다. Claude 데스크톱이 설치 창을 띄우고, 그 창에서 설치를 눌러야 Claude 데스크톱의 일반 채팅에서도 PFA 를 쓸 수 있습니다. 설정을 끝내는 데는 필요 없습니다. 상태값은 `안 함`, `설치 창 띄움 · <시각>`, `열지 못함`.

Claude 에게 "PFA 설정해 줘"라고 하면 남은 설정을 대화로 마무리합니다. 텔레그램 키·로그인처럼 창에서만 되는 일은 Claude 가 PFA 창을 해당 화면으로 열어 줍니다.

### Claude Code 에서

플러그인을 설치하면 설치와 설정을 대화로 할 수 있습니다.

```
/plugin marketplace add Nagnero/pfa-telegram-briefing
/plugin install pfa@pfa
```

1. "PFA 설치해 줘"(`/pfa:install`): 릴리스의 설치 파일을 받아 실행합니다.
2. PFA 창에서 텔레그램 키·로그인·채널 선택을 합니다.
3. `/mcp` 에서 `pfa` 를 다시 연결한 뒤 "PFA 설정해 줘"(`/pfa:setup`).

플러그인으로 쓰는 경우 `Claude 데스크톱 채팅 연결` 줄의 `설치 창 열기` 는 Claude 데스크톱의 일반 채팅에서도 PFA 를 쓰고 싶을 때만 누릅니다. Claude 가 정한 시각에 혼자 요약하게 하는 예약은 Claude Code 만으로는 만들 수 없습니다(요약 담당을 앱으로 두면 예약 작업 없이 PFA 가 그 시각에 만듭니다).

## 예약 작업

요약 담당을 Claude 예약 작업으로 골랐을 때만 필요합니다. Claude 앱에서 예약 작업을 만들 때 **"이 컴퓨터에서만" 도는 종류**를 고르고, 작업 폴더는 PFA 설정 > 브리핑의 `예약 작업 폴더`와 같은 폴더로 합니다. 기본은 Claude 와 설정하는 대화의 작업 폴더이고, Claude 가 그 폴더를 정한 뒤 곧바로 예약 작업을 만듭니다(PFA 는 그 폴더에 PFA 설정 파일 두 개만 씁니다. 다른 Claude 설정이 있는 폴더, 홈 폴더, `~/.claude` 안은 받지 않고, 다른 파일이 든 폴더는 Claude 가 먼저 사용자에게 묻습니다). 저장소나 클라우드 환경을 고르는 종류는 이 PC 에 닿지 못합니다.

예약 작업의 시각은 브리핑 시각보다 15분쯤 뒤로 잡습니다(`PFA-collector` 가 글을 모을 시간).

## 제거

설정 → 앱 → PFA 를 제거합니다. 제거하면 작업 스케줄러의 `PFA-collector` 가 지워집니다. 아래는 남깁니다. 완전히 지우려면 직접 지웁니다.

- 데이터 폴더(글·설정·로그): `%LOCALAPPDATA%\PFA` 폴더 삭제
- 예약 작업 폴더: 정한 폴더의 PFA 설정 파일 두 개(`.mcp.json` 과 `.claude\settings.json`) 삭제(PFA 가 쓴 것은 이 둘뿐입니다. 경로는 제거 전에 PFA 설정 > 브리핑에서 확인)
- 텔레그램 키·토큰: 제어판 → 자격 증명 관리자 → Windows 자격 증명에서 이름이 `PFA` 로 시작하는 항목 삭제 (또는 `cmdkey /list` 로 확인한 뒤 `cmdkey /delete:<대상>`)
- Claude 데스크톱에 설치한 PFA(설치 창에서 설치한 것)와 예약 작업은 Claude 앱에서 지웁니다.

## 개발 실행

필요: Node.js(npm). Python 환경은 `PFA.bat` 이 없으면 만듭니다(conda 가 있으면 환경 `pfa`, 없으면 Python 3.12 로 `%LOCALAPPDATA%\PFA\venv`).

```
PFA.bat                       # 설치 + 화면 빌드 + 실행
cd desktop && npm run dist    # 설치 파일 만들기 → desktop\dist-installer\PFA-Setup-<버전>.exe
```

`npm run dist` 는 python.org 의 Python 3.12.10 embeddable 판(sha256 확인)과 `requirements.txt` 의 패키지(PyPI)를 `desktop/build/python` 에 모아 설치 파일에 넣습니다. 빌드하는 PC 에는 pip 이 있는 Python 3.12 가 하나 필요합니다(`PFA_PYTHON` → conda 환경 `pfa` → `py -3.12` → `python` 순으로 찾음).

시험: `pytest core/tests backend/tests`, `cd desktop && npm test`, `npm run test:e2e`. 샌드박스에서 새 사용자 흐름을 확인하는 목록은 `packaging/sandbox-checklist.md`.

## 확인한 것과 못 한 것

- Windows 샌드박스(Node·Python 없음)에서 확인: 설치, 0.2.0 에서 올리기, 같은 판 다시 실행(예/아니요), 제거(`PFA-collector` 삭제, 데이터 폴더 유지), 다시 설치, 예약 작업 폴더 고르기·바꾸기와 요약 담당 전환 시 `PFA-collector` 등록·해제.
- 확인 전: 인터넷에서 받은 설치 파일에 뜨는 SmartScreen 화면, 앱이 등록한 실제 `PFA-collector` 의 실행(제거 시험은 같은 이름의 대역 작업으로 했습니다), 작업 스케줄러가 띄운 `PFA-collector` 가 이 PC 의 Claude Code·Codex 로그인으로 요약하는 것(가짜 AI 로만 확인했습니다).
