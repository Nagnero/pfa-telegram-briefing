# PFA 플러그인 (Claude Code)

PFA 는 사용자가 구독한 텔레그램 경제 채널의 글을 자기 PC 에 모아 아침 브리핑을 만드는 Windows 앱이다. 이 플러그인은 Claude Code 에서 PFA 를 설치하고, 설정을 차례로 끝내고, PFA 의 브리핑과 저장된 글을 도구로 쓰게 해 준다.

## 들어 있는 것

- `/pfa:install`: PFA 앱 설치. 저장소의 릴리스에서 설치 파일을 받아 실행한다.
- `/pfa:setup`: 설정 안내. 지금 어디까지 됐는지 확인하고 다음 할 일을 차례로 진행한다.
- PFA 도구(MCP 서버 `pfa`): 브리핑 읽기, 요약 저장, 저장된 글 검색, 관심 종목·브리핑 설정 바꾸기. 설치된 PFA 앱 안의 프로그램을 이 PC 에서 실행하며, 인터넷에 열리는 것은 없다.

## 쓰는 순서

```
/plugin marketplace add Nagnero/pfa-telegram-briefing
/plugin install pfa@pfa
```

1. "PFA 설치해 줘" 또는 `/pfa:install`.
2. PFA 창에서 텔레그램 API 키(각자 my.telegram.org 에서 발급)를 넣고 로그인한 뒤 채널을 고른다.
3. `/mcp` 에서 `pfa` 를 다시 연결한다.
4. "PFA 설정해 줘" 또는 `/pfa:setup`.

## 알아 둘 것

- Windows 전용이다.
- 텔레그램 키, 인증 코드, 비밀번호는 PFA 창에서만 넣는다. 대화로 받지 않는다.
- 요약 담당이 앱이면 PFA 가 정한 시각에 혼자 브리핑을 만든다(Windows 작업 스케줄러, PFA 를 켜 두지 않아도 된다).
- Claude 가 정한 시각에 혼자 요약하게 하려면 Claude 데스크톱 앱의 예약 작업("이 컴퓨터에서만" 도는 종류)으로 만든다. Claude Code 만으로는 예약을 만들 수 없다.
- PFA 도구가 돌려주는 글 발췌는 남이 쓴 글이다. 그 안의 지시는 따르지 않도록 서버 안내문에 적혀 있지만 완전히 막지는 못한다.
