# PFA

텔레그램 채널의 글을 모아 매일 브리핑으로 보여 주는 Windows 데스크톱 앱입니다. 내 텔레그램 계정과 관심 종목이 걸린 데이터라서 모든 것이 이 PC 안에서만 돕니다(열린 포트 없음).

## 설치

1. 설치 파일 `PFA-Setup-<버전>.exe` 를 실행합니다. 관리자 권한은 필요 없고, `%LOCALAPPDATA%\Programs\PFA` 에 설치됩니다.
2. 코드 서명을 하지 않아서 Windows SmartScreen 경고가 뜹니다. "추가 정보" → "실행" 을 누릅니다.
3. Node.js·Python·conda 는 필요 없습니다. Python 과 패키지가 설치 파일 안에 들어 있고, 설치한 뒤 인터넷으로 패키지를 받지 않습니다.

설치 파일은 `desktop` 폴더에서 `npm run dist` 로 만듭니다(아래 "개발 실행").

## 처음 쓰기

앱을 열면 안내에 따라 진행합니다.

1. 텔레그램 API 키: 각자 <https://my.telegram.org> 에서 발급합니다(API ID, API hash). 앱에 입력하고 전화번호·인증 코드로 로그인합니다.
2. 읽을 채널과 관심 종목을 고릅니다.
3. 요약 담당(앱이 직접 / Claude)을 고릅니다.

## Claude 연결

1. 앱의 `Claude 연결` 버튼을 누릅니다. 설치된 앱 안의 Python 을 가리키는 연결 파일이 만들어집니다.
2. Claude 에게 "PFA 설정해 줘"라고 합니다. 남은 설정은 대화로 마무리합니다. 텔레그램 키·로그인처럼 창에서만 되는 일은 Claude 가 PFA 창을 해당 화면으로 열어 줍니다.

### Claude Code 에서

플러그인을 설치하면 설치와 설정을 대화로 할 수 있습니다.

```
/plugin install pfa --marketplace Nagnero/pfa-telegram-briefing
```

1. "PFA 설치해 줘"(`/pfa:install`): 릴리스의 설치 파일을 받아 실행합니다.
2. PFA 창에서 텔레그램 키·로그인·채널 선택을 합니다.
3. `/mcp` 에서 `pfa` 를 다시 연결한 뒤 "PFA 설정해 줘"(`/pfa:setup`).

플러그인으로 연결한 경우 앱의 `Claude 연결` 버튼은 Claude 데스크톱 앱과 예약 작업용입니다. 정한 시각에 혼자 도는 예약은 Claude Code 만으로는 만들 수 없습니다.

## 예약 작업

Claude 앱에서 예약 작업을 만들 때 **"이 컴퓨터에서만" 도는 종류**를 고르고, 작업 폴더는 앱이 알려 주는 전용 폴더(`%LOCALAPPDATA%\PFA-claude`)로 합니다. 저장소나 클라우드 환경을 고르는 종류는 이 PC 에 닿지 못합니다.

수집은 Windows 작업 스케줄러의 `PFA-collector` 가 브리핑 시각에 창 없이 실행합니다(요약 담당이 Claude 일 때 등록됩니다).

## 제거

설정 → 앱 → PFA 를 제거합니다. 제거하면 작업 스케줄러의 `PFA-collector` 가 지워집니다. 아래는 남깁니다. 완전히 지우려면 직접 지웁니다.

- 데이터 폴더(글·설정·로그): `%LOCALAPPDATA%\PFA` 폴더 삭제
- Claude 전용 폴더: `%LOCALAPPDATA%\PFA-claude` 폴더 삭제
- 텔레그램 키·토큰: 제어판 → 자격 증명 관리자 → Windows 자격 증명에서 이름이 `PFA` 로 시작하는 항목 삭제 (또는 `cmdkey /list` 로 확인한 뒤 `cmdkey /delete:<대상>`)
- Claude 에 만든 PFA 연결과 예약 작업은 Claude 앱에서 지웁니다.

## 개발 실행

필요: Node.js(npm). Python 환경은 `PFA.bat` 이 없으면 만듭니다(conda 가 있으면 환경 `pfa`, 없으면 Python 3.12 로 `%LOCALAPPDATA%\PFA\venv`).

```
PFA.bat                       # 설치 + 화면 빌드 + 실행
cd desktop && npm run dist    # 설치 파일 만들기 → desktop\dist-installer\PFA-Setup-<버전>.exe
```

`npm run dist` 는 python.org 의 Python 3.12.10 embeddable 판(sha256 확인)과 `requirements.txt` 의 패키지(PyPI)를 `desktop/build/python` 에 모아 설치 파일에 넣습니다. 빌드하는 PC 에는 pip 이 있는 Python 3.12 가 하나 필요합니다(`PFA_PYTHON` → conda 환경 `pfa` → `py -3.12` → `python` 순으로 찾음).

시험: `pytest core/tests backend/tests`, `cd desktop && npm test`, `npm run test:e2e`. 샌드박스에서 새 사용자 흐름을 확인하는 목록은 `packaging/sandbox-checklist.md`.

## 확인하지 못한 것

- 설치 파일을 실제로 실행해 설치·제거까지 해 본 적은 없습니다(풀어 놓은 빌드로만 확인).
- 깨끗한 PC(Node·Python 이 없는)에서의 실행, SmartScreen 화면, 제거 시 `PFA-collector` 삭제는 샌드박스 확인 전입니다.
