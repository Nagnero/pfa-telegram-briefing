"""서버 한 개의 설정: 어느 데이터 폴더를 쓰나, 제한 모드인가, 시계, PFA 창을 띄우는 실행기(시험에서 바꿔 끼운다)."""
from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import time

from .. import paths as pfa_paths
from .. import runtime
from .logs import CallLog, ChangeLog
from .scrub import Scrubber

OPEN_TARGETS = ("telegram", "channels", "briefing", "interests", "brief", "notify", "ai")   # desktop/open-arg.js 의 허용 목록과 같다
STALE_AFTER_HOURS = 26     # 마지막 수집이 이보다 오래됐으면 stale. 하루 한 번 수집이어도 정상 범위 안이다(수집 10분 전 + 하루 + 여유)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def launch_pfa_window(screen: str, data_dir: Path) -> None:
    """PFA 창을 그 화면으로 띄운다: 설치된 앱이면 PFA.exe, 개발 실행이면 desktop 폴더의 electron 을 `--open=<화면>` 으로 실행한다. 이미 떠 있으면 Electron 의 단일 실행
    잠금이 인자를 기존 창에 넘긴다(desktop/main.js second-instance). 셸을 거치지 않고, 허용 목록 밖의 값은 받지 않는다.
    시험은 이 함수를 바꿔 끼운다(실제로 창을 띄우지 않는다)."""
    if screen not in OPEN_TARGETS:
        raise ValueError(screen)
    rt = runtime.locate()                     # 설치 위치는 pfa.runtime 이 정한다(손으로 쓴 경로 없음)
    env = dict(os.environ)
    env["PFA_DATA_DIR"] = str(data_dir)
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    if rt.kind == "installed":
        exe = rt.app_exe
        if exe is None or not exe.is_file():
            raise FileNotFoundError("PFA 앱을 찾지 못했습니다. PFA 를 다시 설치해 주세요.")
        argv, cwd = [str(exe), f"--open={screen}"], str(exe.parent)
    else:
        desktop = rt.app_dir
        exe = desktop / "node_modules" / "electron" / "dist" / "electron.exe" if desktop is not None else None
        if exe is None or not exe.is_file():
            raise FileNotFoundError("PFA 앱이 설치되어 있지 않습니다(desktop/node_modules). PFA.bat 을 한 번 실행해 주세요.")
        argv, cwd = [str(exe), ".", f"--open={screen}"], str(desktop)
    subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags, close_fds=True)


@dataclass
class Config:
    paths: pfa_paths.Paths
    restricted: bool = False
    now: Callable[[], datetime] = utcnow
    opener: Callable[[str], None] | None = None          # None 이면 launch_pfa_window
    sleep: Callable[[float], None] = time.sleep           # get_briefing 이 만드는 중인 브리핑을 기다릴 때(시험이 바꿔 끼운다)
    rate_calls: int = 0                                   # 평가 호출 수(제한 모드 상한 확인용, 서버 프로세스 하나당)
    delivered: set[int] = field(default_factory=set)      # 이 서버가 이 실행 동안 내보낸 글 번호(check_answer 의 '받은 적 없는 번호')

    def __post_init__(self) -> None:
        self.calls = CallLog(self.paths.data_dir)
        self.changes = ChangeLog(self.paths.data_dir)
        self.scrub = Scrubber(self.paths.data_dir)

    def open_window(self, screen: str) -> None:
        if self.opener is not None:
            self.opener(screen)
        else:
            launch_pfa_window(screen, self.paths.data_dir)
