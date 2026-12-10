"""지금 도는 PFA 가 어디에 있나: Python 실행 파일, core 폴더, 앱(desktop) 폴더를 코드로 알아낸다.

손으로 쓴 경로나 'anaconda3' 같은 고정 문자열을 쓰지 않는다. 작업 스케줄러(taskjob), MCP 서버의 PFA 창 띄우기(open_settings),
Claude 연결 파일(mcpserver/connect)이 같은 값을 쓰도록 한 곳에서 정한다.

실행 위치는 두 가지다. 같은 모양의 값(Runtime)을 돌려주고, 어느 쪽인지는 `kind` 로 구분한다.
- "source": 저장소를 내려받아 쓰는 경우. 이 파일(core/pfa/runtime.py)의 위치에서 core·desktop 을 찾고, Python 은 지금 도는 것.
- "installed": 설치 파일로 깐 앱 안의 Python. 배치(electron-builder 의 resources 폴더): `python/`(묶음 Python), `pfa/core`, `pfa/backend`,
  그 위(설치 폴더)에 `PFA.exe`. 이 파일이 `resources/pfa/core/pfa/runtime.py` 에 있고 `resources/python/python.exe` 가 있으면 설치된 앱이다.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Runtime:
    kind: str                 # "source" | "installed"
    python: Path              # python.exe (콘솔이 있는 것: stdio 서버처럼 입출력을 쓰는 프로그램용)
    pythonw: Path             # 창 없는 pythonw.exe. 없으면 python 과 같다(작업 스케줄러용)
    core_dir: Path            # `pfa` 패키지가 든 폴더(PYTHONPATH 에 넣는 곳, `python -m pfa.…` 의 작업 폴더)
    app_dir: Path | None      # Electron 앱(desktop) 폴더(source 일 때). 없으면 None
    app_exe: Path | None = None   # 설치된 앱의 실행 파일(PFA.exe, installed 일 때)


def _sibling_pythonw(python: Path) -> Path:
    w = python.with_name("pythonw.exe")
    return w if w.is_file() else python


INSTALLED_EXE_NAME = "PFA.exe"


def _from_installed_app(core: Path | None = None) -> Runtime | None:
    """설치 파일로 깐 앱 안이면 그 값, 아니면 None. `core` 는 시험용(기본: 이 파일 기준)."""
    core = (core or Path(__file__).resolve().parent.parent)
    pfa_root = core.parent
    resources = pfa_root.parent
    if core.name != "core" or pfa_root.name != "pfa" or resources.name != "resources":
        return None
    python = resources / "python" / "python.exe"
    exe = resources.parent / INSTALLED_EXE_NAME
    if not python.is_file():
        return None
    return Runtime(kind="installed", python=python, pythonw=_sibling_pythonw(python), core_dir=core, app_dir=None,
                   app_exe=exe if exe.is_file() else None)


def _from_source_tree() -> Runtime:
    core = Path(__file__).resolve().parent.parent          # …/core
    python = Path(sys.executable)
    desktop = core.parent / "desktop"
    return Runtime(kind="source", python=python, pythonw=_sibling_pythonw(python), core_dir=core,
                   app_dir=desktop if desktop.is_dir() else None)


def locate() -> Runtime:
    """설치된 앱 안이면 그 값, 아니면 저장소 내려받기 기준의 값."""
    return _from_installed_app() or _from_source_tree()
