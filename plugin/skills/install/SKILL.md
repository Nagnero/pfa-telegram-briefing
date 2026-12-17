---
name: install
description: PFA 앱을 이 PC 에 설치한다. 사용자가 "PFA 설치해 줘", "PFA 깔아 줘"라고 하거나, PFA 도구(mcp 서버 pfa)가 연결되지 않아 쓸 수 없을 때 쓴다. Windows 전용.
---

# PFA 설치

PFA 는 사용자가 구독한 텔레그램 채널의 글을 이 PC 에 모아 아침 브리핑을 만드는 앱이다. 이 플러그인의 PFA 도구는 설치된 앱 안의 프로그램을 실행하므로, 앱이 없으면 도구도 없다. 이 스킬은 앱을 설치하는 데까지만 한다. 텔레그램 로그인과 채널 선택은 사용자가 PFA 창에서 직접 한다.

## 순서

1. **Windows 인지 확인한다.** 아니면 PFA 는 Windows 전용이라고 알리고 멈춘다.

2. **이미 설치됐는지 본다.** 아래 파일이 있으면 설치된 것이다. 있으면 4번으로 간다. 사용자가 새 판으로 올려 달라고 했으면 있어도 3번을 한다(다른 판의 설치 파일은 켜져 있는 PFA 를 닫고 묻지 않고 올린다. 같은 판이면 설치 파일이 "다시 설치할까요?"를 묻는다).

   ```powershell
   Test-Path "$env:LOCALAPPDATA\Programs\PFA\PFA.exe"
   ```

3. **설치 파일을 받아 실행한다.** 받기 전에 사용자에게 알린다: 약 220MB 이고, 서명이 없는 설치 파일이라 Windows 가 경고를 띄울 수 있으며, 관리자 권한 없이 `%LOCALAPPDATA%\Programs\PFA` 에 깔린다. 사용자가 동의하면 진행한다.

   ```powershell
   $rel = Invoke-RestMethod "https://api.github.com/repos/Nagnero/pfa-telegram-briefing/releases/latest"
   $asset = $rel.assets | Where-Object { $_.name -like "PFA-Setup-*.exe" } | Select-Object -First 1
   $out = Join-Path $env:TEMP $asset.name
   Invoke-WebRequest $asset.browser_download_url -OutFile $out
   Start-Process -FilePath $out -Wait
   ```

   - 릴리스나 설치 파일을 찾지 못하면 지어내지 말고 그 사실을 알린 뒤 멈춘다.
   - 다른 곳에서 받은 실행 파일로 대신하지 않는다.
   - 설치가 끝나면 2번의 확인을 다시 한다. 없으면 설치가 끝나지 않은 것이다.

4. **PFA 창을 띄운다.** 설치 파일이 끝나면서 앱을 띄웠으면 다시 띄우지 않는다.

   ```powershell
   Start-Process "$env:LOCALAPPDATA\Programs\PFA\PFA.exe"
   ```

5. **사용자에게 다음을 알린다.**
   - PFA 창에서 텔레그램 API 키를 넣고 로그인한 뒤 채널을 고른다. API 키는 사용자가 my.telegram.org 에서 직접 발급한다. 키·인증 코드·비밀번호를 대화에 적어 달라고 하지 않는다.
   - Claude 로 요약을 받으려면 AI 연결 단계에서 요약 담당을 "Claude 예약 작업"으로 고른다.
   - 요약 담당을 "Claude 예약 작업"으로 고르면 예약 작업 폴더는 설정을 돕는 대화의 작업 폴더가 기본이다(PFA 용 빈 폴더에서 Claude 를 열어 두었으면 좋다). 사용자가 PFA 창에서 폴더를 고를 필요는 없다.
   - PFA 도구를 쓰려면 `/mcp` 에서 `pfa` 를 다시 연결하거나 `/reload-plugins` 를 실행한다(설치 전에 시작된 연결은 실패한 채로 남아 있다).
   - 그다음 `/pfa:setup` 또는 "PFA 설정해 줘"로 남은 설정을 이어 간다.

## 하지 않는 것

- 사용자의 텔레그램 키·세션·데이터 폴더(`%LOCALAPPDATA%\PFA`)를 읽거나 옮기지 않는다.
- 설치 위치를 바꾸지 않는다. 수집기 예약과 PFA 설정 파일이 그 경로를 가리킨다.
