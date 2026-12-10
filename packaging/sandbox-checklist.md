# 샌드박스 확인 목록

준비: `desktop` 에서 `npm run dist` → `desktop\dist-installer\PFA-Setup-<버전>.exe`. `pfa-sandbox.example.wsb` 를 `pfa-sandbox.wsb` 로 복사해 `HostFolder` 를 그 폴더로 맞추고 더블클릭. 샌드박스 바탕화면의 `PFA-installer` 폴더에서 시작한다. 샌드박스 안에는 Node·Python·conda 가 없다.
각 단계마다 이상이 있으면 화면 그대로(스크린샷)와 `%LOCALAPPDATA%\PFA\logs\bridge.log` 를 남긴다.

1. 설치
   - [ ] 설치 파일 실행: SmartScreen 경고(서명 없음) → "추가 정보" → "실행". 관리자 권한 요청이 없다
   - [ ] 설치가 끝나면 PFA 가 저절로 뜬다. 설치 위치 `%LOCALAPPDATA%\Programs\PFA`, 바탕화면·시작 메뉴 바로가기
   - [ ] `%LOCALAPPDATA%\Programs\PFA\resources\python` 에 `python.exe`, `pythonw.exe`
2. 첫 실행
   - [ ] 오류 창 없이 첫 화면(텔레그램 연결)이 뜬다. 닫고 바로가기로 다시 열어도 뜬다
   - [ ] 두 번 실행해도 창이 하나만 뜬다
3. 텔레그램
   - [ ] my.telegram.org 에서 받은 API ID·해시 입력 → 전화번호 → 인증 코드 → 로그인
4. 채널·관심
   - [ ] 채널 목록이 뜨고 읽을 채널 선택 → 저장
   - [ ] 관심 종목 추가
5. 요약 담당
   - [ ] 요약 담당(앱 / Claude) 고르기. 첫 수집·검토가 끝난다
6. Claude 연결
   - [ ] (샌드박스에 Claude 앱 설치·로그인 필요) 앱의 `Claude 연결` 버튼
   - [ ] 만들어진 연결 파일의 command 가 `…\Programs\PFA\resources\python\python.exe` 를 가리킨다
7. 대화로 설정 마무리
   - [ ] Claude 에 "PFA 설정해 줘" → 남은 단계(채널·시각·요약 담당) 진행
   - [ ] `open_settings` 가 PFA 창을 해당 화면으로 연다
8. 예약 작업
   - [ ] Claude 앱에서 "이 컴퓨터에서만" 도는 종류로 만들고, 작업 폴더는 앱이 알려 준 전용 폴더
   - [ ] 작업 스케줄러에 `PFA-collector` 가 생기고, 실행 파일이 `…\resources\python\pythonw.exe`
   - [ ] 작업을 "실행"해 본다: 창이 뜨지 않고 `%LOCALAPPDATA%\PFA\logs` 에 기록이 남는다
9. 다음 날 확인
   - [ ] PC 를 켜 둔 채(또는 껐다 켠 뒤) 브리핑 시각이 지나면 수집기가 돌고 브리핑이 생긴다
   - [ ] Claude 예약 작업이 요약을 저장하고 PFA 앱에서도 같은 브리핑이 보인다
10. 제거
   - [ ] 설정 → 앱 → PFA 제거. 제거 뒤 `PFA-collector` 가 작업 스케줄러에서 사라진다
   - [ ] `%LOCALAPPDATA%\Programs\PFA` 가 없어진다
   - [ ] `%LOCALAPPDATA%\PFA`, `%LOCALAPPDATA%\PFA-claude`, 자격 증명 관리자의 `PFA` 항목은 남아 있다(손으로 지우는 방법은 루트 README)
   - [ ] 같은 설치 파일로 다시 설치하면 이전 데이터로 이어진다

적어 둘 것: 각 항목의 통과·실패, 걸린 시간(설치·첫 화면), 설치된 크기.
