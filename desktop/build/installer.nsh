; 설치 파일을 실행했는데 PFA 가 이미 깔려 있을 때(조용한 실행·자동 업데이트는 그대로 둔다):
;  - 같은 판이면 먼저 묻는다(묻는 창은 늘 맨 앞에 뜬다: 이 시점에는 설치 창이 없어서 그냥 두면 다른 창 뒤에 숨을 수 있다). 기본값(아니요)이면 깔려 있는 PFA 를 앞으로 띄우고 설치 파일이 물러난다(켜져 있던 PFA 는 꺼지지 않는다).
;  - "예"를 골랐거나 다른 판(올리기)이면 켜져 있는 PFA 를 여기서 닫고 설치로 넘어간다. 여기서 닫아 두므로
;    뒤따르는 기본 점검(실행 중이면 "확인=닫기 / 취소=설치 중단"을 묻는 창)은 띄울 것이 없다.
;    닫지 못했으면(PowerShell 을 못 쓰는 PC 등) 그 기본 점검이 그대로 묻는다.
; 닫는 순서: 먼저 PFA 창을 닫아(창 닫기와 같다) PFA 가 Python 과 하위 프로그램을 스스로 정리하고 끝나게 하고, 10초 안에 끝나지 않은 것만 강제로 끝낸다.
; 닫는 대상은 설치 폴더에서 실행 중인 프로그램(PFA.exe 와 그 안의 Python)뿐이다. 경로는 환경 변수로 넘긴다(작은따옴표가 든 사용자 이름에도 깨지지 않게).
!macro customInit
  ${ifNot} ${Silent}
  ${andIfNot} ${isUpdated}
    ReadRegStr $R8 SHELL_CONTEXT "${UNINSTALL_REGISTRY_KEY}" "DisplayVersion"
    ReadRegStr $R9 SHELL_CONTEXT "${INSTALL_REGISTRY_KEY}" "InstallLocation"
    ${if} $R9 != ""
    ${andIf} ${FileExists} "$R9\${APP_EXECUTABLE_FILENAME}"
      ${if} $R8 == "${VERSION}"
        ; 0x11124 = 예/아니요(0x4) + 물음표(0x20) + 기본 단추 아니요(0x100) + 맨 앞(MB_SYSTEMMODAL 0x1000) + 앞으로(MB_SETFOREGROUND 0x10000). 6 = 예.
        ; NSIS 의 MessageBox 로는 맨 앞에 두지 못한다(MB_TOPMOST 는 Windows 11 에서 듣지 않았다: 샌드박스에서 확인).
        System::Call 'user32::MessageBoxW(p 0, w "${PRODUCT_NAME} ${VERSION} 설치됨$\r$\n다시 설치할까요?", w "$(^SetupCaption)", i 0x11124) i .R8'
        ${if} $R8 != 6
          Exec '"$R9\${APP_EXECUTABLE_FILENAME}"'
          Quit
        ${endIf}
      ${endIf}
      System::Call 'kernel32::SetEnvironmentVariable(t "PFA_SETUP_DIR", t "$R9")'
      nsExec::Exec `"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -C "$$d = $$env:PFA_SETUP_DIR.TrimEnd('\') + '\'; $$p = @(Get-CimInstance -ClassName Win32_Process | ? { $$_.Path -and $$_.Path.StartsWith($$d, 'CurrentCultureIgnoreCase') }); if ($$p.Count) { $$ids = @($$p | % { $$_.ProcessId }); $$w = 0; Get-Process -Id $$ids -ErrorAction SilentlyContinue | ? { $$_.MainWindowHandle -ne 0 } | % { if ($$_.CloseMainWindow()) { $$w++ } }; if ($$w) { for ($$i = 0; $$i -lt 20 -and @(Get-Process -Id $$ids -ErrorAction SilentlyContinue).Count; $$i++) { Start-Sleep -Milliseconds 500 } }; Get-Process -Id $$ids -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue; Start-Sleep -Milliseconds 1000 }"`
      Pop $R8
    ${endIf}
  ${endIf}
!macroend

; 제거할 때만 작업 스케줄러의 PFA-collector 를 지운다(업데이트 중 옛 판 제거에서는 지우지 않는다).
; 데이터 폴더(%LOCALAPPDATA%\PFA)·사용자가 고른 예약 작업 폴더·Windows 자격 증명은 남긴다.
!macro customUnInstall
  ${ifNot} ${isUpdated}
    nsExec::Exec 'schtasks.exe /Delete /TN "PFA-collector" /F'
    Pop $0
  ${endIf}
!macroend
