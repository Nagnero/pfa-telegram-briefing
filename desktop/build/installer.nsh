; 제거할 때만 작업 스케줄러의 PFA-collector 를 지운다(업데이트 중 옛 판 제거에서는 지우지 않는다).
; 데이터 폴더(%LOCALAPPDATA%\PFA)·전용 폴더(%LOCALAPPDATA%\PFA-claude)·Windows 자격 증명은 남긴다.
!macro customUnInstall
  ${ifNot} ${isUpdated}
    nsExec::Exec 'schtasks.exe /Delete /TN "PFA-collector" /F'
    Pop $0
  ${endIf}
!macroend
