"""Windows 작업 개체(job object): PFA 가 띄운 하위 프로그램을 PFA 와 함께 끝내되, 사용자 것이 될 프로그램은 살린다.

- bind_self(): 이 프로그램(연결부)을 '주 작업'에 넣는다. KILL_ON_JOB_CLOSE 라 연결부가 어떻게 끝나든(정상·강제·충돌)
  안의 하위 프로그램(claude -p, codex exec …)을 운영체제가 끝낸다. BREAKAWAY_OK 를 켜 두어 아래 두 경우만 빠져나갈 수 있다.
- popen_own_job(): AI 로그인 CLI 를 주 작업 밖, 자기만의 작업에 넣어 띄운다. 그 작업은 KILL_ON_JOB_CLOSE(PFA 가 끝나면 CLI 도
  끝남) + SILENT_BREAKAWAY_OK(CLI 가 띄우는 프로그램은 작업에 들지 않음)다. 그래서 CLI 가 연 브라우저는 PFA 를 닫아도 남는다.
  예전에는 CLI 가 주 작업 안에서 브라우저를 열어, 브라우저가 처음 켜지는 경우 PFA 를 닫으면 브라우저 전체가 같이 꺼졌다.
- popen_detached(): 설치 PowerShell 창처럼 사용자가 보고 끝내는 창은 어느 작업에도 넣지 않는다(PFA 를 닫아도 설치는 끝까지).

빠져나가기가 막힌 환경(PFA 를 띄운 프로그램의 작업이 빠져나가기를 허락하지 않음)에서는 예전처럼 주 작업 안에서 띄우고
기록에 남긴다. Windows 가 아니면 보통의 Popen 이다.
"""
from __future__ import annotations

import logging
import subprocess
import sys
from typing import Any

log = logging.getLogger("pfa.winjob")

KILL_ON_JOB_CLOSE = 0x2000
BREAKAWAY_OK = 0x800
SILENT_BREAKAWAY_OK = 0x1000
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
IS_WINDOWS = sys.platform == "win32"

_k32 = None
_jobs: list[Any] = []  # 만든 작업 핸들(닫지 않는다: 프로세스가 끝날 때 운영체제가 닫으며 KILL_ON_JOB_CLOSE 가 돈다)


def _kernel32():
    global _k32
    if _k32 is None:
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        _k32 = k
    return _k32


def _structs():
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", ctypes.c_uint64 * 6),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]
    return Extended


def create_job(flags: int):
    """제한 플래그를 단 새 작업. 실패하면 None."""
    import ctypes
    k = _kernel32()
    job = k.CreateJobObjectW(None, None)
    if not job:
        return None
    info = _structs()()
    info.BasicLimitInformation.LimitFlags = flags
    if not k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):  # 9: ExtendedLimitInformation
        k.CloseHandle(job)
        return None
    _jobs.append(job)
    return job


def assign(job, process_handle) -> bool:
    return bool(job and _kernel32().AssignProcessToJobObject(job, process_handle))


def bind_self() -> bool:
    """이 프로그램을 주 작업(KILL_ON_JOB_CLOSE | BREAKAWAY_OK)에 넣는다."""
    if not IS_WINDOWS:
        return False
    import ctypes
    job = create_job(KILL_ON_JOB_CLOSE | BREAKAWAY_OK)
    ok = assign(job, _kernel32().GetCurrentProcess())
    if not ok:  # 그래도 앱의 정상 종료는 bridge-client 의 taskkill /T 가 정리한다
        log.warning("작업 개체 설정 실패 (오류 %s)", ctypes.get_last_error())
    return ok


def _popen_breakaway(args: list[str], **kw: Any) -> tuple[subprocess.Popen, bool]:
    """주 작업 밖에서 띄운다. 빠져나가기가 막혀 있으면 주 작업 안에서(False)."""
    flags = kw.pop("creationflags", 0)
    try:
        return subprocess.Popen(args, creationflags=flags | CREATE_BREAKAWAY_FROM_JOB, **kw), True
    except OSError as e:
        log.warning("작업 밖에서 띄우지 못해 작업 안에서 띄웁니다: %s", e)
        return subprocess.Popen(args, creationflags=flags, **kw), False


def popen_own_job(args: list[str], **kw: Any) -> subprocess.Popen:
    """자기만의 작업(KILL_ON_JOB_CLOSE | SILENT_BREAKAWAY_OK)에서 띄운다: 이 프로그램과 함께 끝나고, 그것이 띄운 프로그램은 남는다."""
    if not IS_WINDOWS:
        return subprocess.Popen(args, **kw)
    proc, out = _popen_breakaway(args, **kw)
    if out:
        job = create_job(KILL_ON_JOB_CLOSE | SILENT_BREAKAWAY_OK)
        if not assign(job, int(proc._handle)):  # type: ignore[attr-defined]
            log.warning("로그인 프로그램을 작업에 넣지 못했습니다(PFA 를 닫아도 남을 수 있음)")
    return proc


def popen_detached(args: list[str], **kw: Any) -> subprocess.Popen:
    """어느 작업에도 넣지 않고 띄운다(설치 창)."""
    if not IS_WINDOWS:
        return subprocess.Popen(args, **kw)
    return _popen_breakaway(args, **kw)[0]
