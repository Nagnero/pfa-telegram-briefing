"""Windows 작업 스케줄러에 수집기(collector.py)를 매일 브리핑 시각에 실행하는 작업을 등록·해제한다.

- 작업은 XML 로 만들어 `schtasks /Create /XML` 로 등록한다(콘솔 창을 띄우지 않으려 pythonw.exe 로 실행, 작업은 Hidden).
- 같은 이름으로 다시 등록하면 덮어쓴다: 브리핑 시각이 바뀌면 register() 를 새 시각으로 다시 부른다.
- 놓친 시각(PC 가 꺼져 있었음)은 켜진 뒤 바로 돈다(StartWhenAvailable). 수집기가 그때 시각 칸을 보고 놓친 브리핑 1회를 만든다.
- 브리핑 시각은 한국 시간(schedule.KST)이라 PC 시간대가 달라도 같은 순간에 돌도록 PC 의 현지 시각으로 바꿔 등록한다.
- 시험은 이름이 TEST_PREFIX 로 시작하는 작업만 쓴다. 실제 사용자의 작업(DEFAULT_NAME)을 시험에서 등록·삭제하지 않게
  `require_test_name` 으로 막을 수 있다.
- 앱 서버·MCP 서버는 `sync_collector_task` 하나로 브리핑 시각에 작업을 맞춘다. 요약 담당이 무엇이든 등록한다
  (app 이면 수집기가 앱의 AI 로 요약까지 하고, mcp 면 요약 없는 브리핑을 저장한다: collector.py). 작업은 PFA 를 제거할 때 지워진다.
  시험(pytest·E2E)은 환경변수 PFA_TASKJOB=fake 로 가짜 등록기(<데이터 폴더>/fake-taskjob.json 에 기록)를 쓴다.
  시험 중(PYTEST_CURRENT_TEST·PFA_TEST_RUN)에 가짜 등록기 없이 TEST_PREFIX 가 아닌 이름으로 진짜 작업을 만지면 TaskError 로 막는다.
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from . import runtime, schedule

log = logging.getLogger("pfa.taskjob")

DEFAULT_NAME = "PFA-collector"
TEST_PREFIX = "PFA-test-"
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
FAKE_ENV = "PFA_TASKJOB"          # "fake" 면 sync_collector_task 가 작업 스케줄러 대신 가짜 등록기를 쓴다
FAKE_FILE = "fake-taskjob.json"
TESTING_ENVS = ("PYTEST_CURRENT_TEST", "PFA_TEST_RUN")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TIME_LIMIT = "PT1H"   # 글 읽기 + AI 요약(호출마다 최대 5분, 여러 번). 넘으면 작업 스케줄러가 끝낸다


class TaskError(RuntimeError):
    pass


def require_test_name(name: str) -> str:
    """시험 도구용 방어: 시험 이름이 아니면 막는다."""
    if not name.startswith(TEST_PREFIX):
        raise TaskError(f"시험용 작업 이름이 아닙니다({TEST_PREFIX} 로 시작해야 함): {name}")
    return name


def check_name(name: str) -> str:
    if not NAME_RE.match(name or ""):
        raise TaskError("작업 이름은 영문·숫자·.-_ 만(64자 이하)")
    if not name.startswith(TEST_PREFIX) and any(os.environ.get(k) for k in TESTING_ENVS):
        raise TaskError(f"시험 중에는 실제 작업({name})을 만지지 않습니다. PFA_TASKJOB=fake 로 가짜 등록기를 쓰세요.")
    return name


def pythonw() -> str:
    """콘솔 창이 없는 파이썬(pfa.runtime 이 정한 것: 설치된 앱이면 묶음 안의 pythonw.exe). 없으면 python.exe."""
    return str(runtime.locate().pythonw)


def local_start(hhmm: str, today: datetime | None = None) -> datetime:
    """한국 시간 hhmm 을 PC 현지 시각의 오늘 날짜 datetime 으로(작업의 첫 시작 기준)."""
    m = schedule.TIME_RE.match(hhmm or "")
    if not m:
        raise TaskError("시각 형식 00:00–23:59")
    now = today or datetime.now(schedule.KST)
    kst = now.astimezone(schedule.KST).replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)
    return kst.astimezone().replace(tzinfo=None)


def command(data_dir: Path | str | None = None, fake_tg: bool = False) -> tuple[str, str, str]:
    """(실행 파일, 인자, 작업 폴더). 인자는 작업 스케줄러가 한 줄로 받는다."""
    args = ["-X", "utf8", "-m", "pfa.collector"]
    if data_dir is not None:
        args += ["--data-dir", f'"{data_dir}"']
    if fake_tg:
        args.append("--fake-tg")
    return pythonw(), " ".join(args), str(runtime.locate().core_dir)


def build_xml(hhmm: str, data_dir: Path | str | None = None, fake_tg: bool = False, today: datetime | None = None) -> str:
    start = local_start(hhmm, today)
    exe, args, cwd = command(data_dir, fake_tg)
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>PFA 수집기: PFA 가 꺼져 있어도 브리핑 시각에 텔레그램 글을 모아 브리핑을 저장합니다.</Description></RegistrationInfo>
  <Triggers>
    <CalendarTrigger>
      <StartBoundary>{start.strftime("%Y-%m-%dT%H:%M:%S")}</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>
    </CalendarTrigger>
  </Triggers>
  <Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <AllowHardTerminate>true</AllowHardTerminate>
    <ExecutionTimeLimit>{TIME_LIMIT}</ExecutionTimeLimit>
    <Hidden>true</Hidden>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(exe)}</Command>
      <Arguments>{escape(args)}</Arguments>
      <WorkingDirectory>{escape(cwd)}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def _run(args: list[str], timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, timeout=timeout, creationflags=NO_WINDOW)


def _text(b: bytes) -> str:
    for enc in ("utf-8", "mbcs"):
        try:
            return b.decode(enc).strip()
        except (UnicodeDecodeError, LookupError):
            continue
    return b.decode("utf-8", "replace").strip()


def _schtasks(*args: str) -> str:
    r = _run(["schtasks", *args])
    if r.returncode != 0:
        raise TaskError(f"schtasks {args[0]} 실패({r.returncode}): {_text(r.stderr) or _text(r.stdout)}")
    return _text(r.stdout)


def register(hhmm: str, *, name: str = DEFAULT_NAME, data_dir: Path | str | None = None, fake_tg: bool = False) -> list[str]:
    """매일 hhmm(한국 시간)에 수집기를 실행하는 작업을 만든다. 같은 이름이 있으면 덮어쓴다(시각이 바뀌었을 때 다시 부른다).
    돌려주는 것: 실제로 부른 schtasks 인자 목록(보고·시험용)."""
    check_name(name)
    xml = build_xml(hhmm, data_dir, fake_tg)
    fd, tmp = tempfile.mkstemp(suffix=".xml", prefix="pfa-task-")
    os.close(fd)
    try:
        Path(tmp).write_text(xml, encoding="utf-16")
        argv = ["/Create", "/TN", name, "/XML", tmp, "/F"]
        _schtasks(*argv)
        return argv
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def unregister(name: str = DEFAULT_NAME) -> bool:
    """작업을 지운다. 없으면 False(오류 아님)."""
    check_name(name)
    if not exists(name):
        return False
    _schtasks("/Delete", "/TN", name, "/F")
    return True


def exists(name: str = DEFAULT_NAME) -> bool:
    check_name(name)
    return _run(["schtasks", "/Query", "/TN", name]).returncode == 0


def run_now(name: str = DEFAULT_NAME) -> None:
    check_name(name)
    _schtasks("/Run", "/TN", name)


def info(name: str = DEFAULT_NAME) -> dict | None:
    """{state, last_result, last_run, next_run, hidden}. 작업이 없으면 None. state: Ready|Running|Disabled…"""
    check_name(name)
    ps = ("$ErrorActionPreference='Stop'; $t = Get-ScheduledTask -TaskName '%s'; $i = $t | Get-ScheduledTaskInfo; "
          "[pscustomobject]@{state=[string]$t.State; last_result=[int64]$i.LastTaskResult; last_run=$i.LastRunTime.ToString('o'); "
          "next_run=$i.NextRunTime.ToString('o'); hidden=[bool]$t.Settings.Hidden} | ConvertTo-Json -Compress" % name)
    r = _run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps])
    if r.returncode != 0:
        return None
    try:
        return json.loads(_text(r.stdout))
    except ValueError:
        return None


# ───────────────────────── 요약 담당·브리핑 시각에 작업 맞추기 ─────────────────────────
class FakeRegistrar:
    """작업 스케줄러 대신 <데이터 폴더>/fake-taskjob.json 에 {이름: {time, data_dir, command}} 를 적는다(시험 전용; command 는 실제 등록기가 작업에 넣었을 [실행 파일, 인자, 작업 폴더])."""

    def __init__(self, data_dir: Path | str):
        self.file = Path(data_dir) / FAKE_FILE

    def _read(self) -> dict:
        try:
            v = json.loads(self.file.read_text(encoding="utf-8"))
            return v if isinstance(v, dict) else {}
        except (OSError, ValueError):
            return {}

    def register(self, hhmm: str, *, name: str = DEFAULT_NAME, data_dir: Path | str | None = None) -> None:
        if not schedule.TIME_RE.match(hhmm or ""):
            raise TaskError("시각 형식 00:00–23:59")
        v = self._read()
        v[name] = {"time": hhmm, "data_dir": str(data_dir) if data_dir is not None else None,
                   "command": list(command(data_dir))}
        self.file.write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")

    def unregister(self, name: str = DEFAULT_NAME) -> bool:
        v = self._read()
        if name not in v:
            return False
        del v[name]
        self.file.write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")
        return True

    def exists(self, name: str = DEFAULT_NAME) -> bool:
        return name in self._read()

    def get(self, name: str = DEFAULT_NAME) -> dict | None:
        return self._read().get(name)


class RealRegistrar:
    @staticmethod
    def register(hhmm: str, *, name: str = DEFAULT_NAME, data_dir: Path | str | None = None) -> None:
        register(hhmm, name=name, data_dir=data_dir)

    @staticmethod
    def unregister(name: str = DEFAULT_NAME) -> bool:
        return unregister(name)

    @staticmethod
    def exists(name: str = DEFAULT_NAME) -> bool:
        return exists(name)


def default_registrar(data_dir: Path | str):
    return FakeRegistrar(data_dir) if os.environ.get(FAKE_ENV) == "fake" else RealRegistrar()


def sync_collector_task(st, data_dir: Path | str, *, restore: dict | None = None, registrar=None) -> str:
    """브리핑 시각(brief_time)에 작업 스케줄러의 수집기 작업을 맞춘다: 요약 담당이 무엇이든 그 시각에 등록한다(이미 있으면 덮어씀).
    돌려주는 것: "registered" | "failed"(요약 담당이 app 인데 등록하지 못함).
    앱 서버(요약 담당·브리핑 시각 저장, 앱을 열 때)와 MCP 서버(update_briefing_settings·set_summarizer·undo_change)가 같은 함수를 부른다.
    요약 담당이 mcp 일 때 실패하면 restore({설정 키: 이전 값, 값이 None 이면 키를 지움})를 저장소에 되돌리고 TaskError 를 던진다
    (수집기가 없으면 Claude 예약 작업이 읽을 브리핑이 생기지 않는다. 호출자가 사용자에게 짧게 알린다).
    app 일 때 실패하면 기록만 남기고 설정은 그대로 둔다: 앱이 켜져 있을 때는 앱이 브리핑을 만들고, 설정의 수집기 줄이 `등록 안 됨`을 보인다."""
    from . import settings
    who = schedule.read_summarizer(st)
    try:
        reg = registrar or default_registrar(data_dir)
        reg.register(settings.read_brief_settings(st)["time"], name=DEFAULT_NAME, data_dir=data_dir)
        return "registered"
    except Exception as e:
        if who != "mcp":
            log.warning("수집기 작업 등록 실패(요약 담당 %s: 설정은 그대로 둔다): %s", who, e)
            return "failed"
        for k, v in (restore or {}).items():
            try:
                if v is None:   # 원래 값이 없었다(설정 키가 없던 상태): 키를 지워 그 상태로 돌린다
                    st.x("DELETE FROM settings WHERE key = ?", (k,))
                else:
                    st.put(k, v)
            except Exception:
                log.exception("설정 되돌리기 실패: %s", k)
        raise (e if isinstance(e, TaskError) else TaskError(f"{type(e).__name__}: {e}")) from e
