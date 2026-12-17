"""시험이 실제 작업 스케줄러 작업(PFA-collector)을 만들거나 지우지 못하게 하는 장치를 확인한다. 작업 스케줄러는 부르지 않는다."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pfa import taskjob  # noqa: E402
from pfa.store import Store  # noqa: E402


def _store(tmp_path):
    return Store(tmp_path / "pfa.db")


def test_conftest_switches_to_fake_registrar(tmp_path):
    assert os.environ.get(taskjob.FAKE_ENV) == "fake" and os.environ.get("PFA_TEST_RUN") == "1"
    assert isinstance(taskjob.default_registrar(tmp_path), taskjob.FakeRegistrar)


def test_real_default_name_refused_during_tests(tmp_path, monkeypatch):
    """가짜 등록기 장치가 빠져도(환경변수 없음) 실제 이름의 작업은 만지지 못한다."""
    monkeypatch.delenv(taskjob.FAKE_ENV, raising=False)
    monkeypatch.delenv("PFA_TEST_RUN", raising=False)       # pytest 가 PYTEST_CURRENT_TEST 를 직접 넣어 준다
    assert os.environ.get("PYTEST_CURRENT_TEST")
    assert isinstance(taskjob.default_registrar(tmp_path), taskjob.RealRegistrar)
    for call in (lambda: taskjob.register("07:00"), lambda: taskjob.unregister(), lambda: taskjob.exists(),
                 lambda: taskjob.run_now(), lambda: taskjob.info()):
        with pytest.raises(taskjob.TaskError):
            call()
    st = _store(tmp_path)
    st.put("summarizer", "mcp")
    with pytest.raises(taskjob.TaskError):
        taskjob.sync_collector_task(st, tmp_path)
    assert st.get("summarizer") == "mcp"                      # restore 를 주지 않았으므로 그대로


def test_sync_registers_for_both_summarizers_and_reregisters_with_fake(tmp_path):
    """요약 담당이 무엇이든 수집기를 브리핑 시각에 등록한다(app 이면 수집기가 요약까지 한다). 지우는 것은 PFA 제거뿐이다."""
    st = _store(tmp_path)
    reg = taskjob.FakeRegistrar(tmp_path)
    assert not reg.exists()
    assert taskjob.sync_collector_task(st, tmp_path) == "registered"                          # 기본 app
    got = reg.get()
    assert {k: got[k] for k in ("time", "data_dir")} == {"time": "07:00", "data_dir": str(tmp_path)} and got["command"][0].endswith("pythonw.exe")
    st.put("summarizer", "mcp")
    assert taskjob.sync_collector_task(st, tmp_path) == "registered" and reg.get() == got     # 담당이 바뀌어도 같은 작업
    st.put("brief_time", "08:30")
    assert taskjob.sync_collector_task(st, tmp_path) == "registered" and reg.get()["time"] == "08:30"
    st.put("summarizer", "app")
    assert taskjob.sync_collector_task(st, tmp_path) == "registered" and reg.get()["time"] == "08:30"


def test_sync_failure_restores_settings(tmp_path):
    st = _store(tmp_path)
    st.put("summarizer", "mcp")
    st.put("brief_time", "09:00")

    class Boom:
        def register(self, *a, **k):
            raise taskjob.TaskError("schtasks 실패")

        def unregister(self, *a, **k):
            raise OSError("access denied")

    with pytest.raises(taskjob.TaskError):
        taskjob.sync_collector_task(st, tmp_path, restore={"brief_time": "07:00"}, registrar=Boom())
    assert st.get("brief_time") == "07:00" and st.get("summarizer") == "mcp"

    class Odd(Boom):
        def register(self, *a, **k):
            raise OSError("access denied")
    with pytest.raises(taskjob.TaskError):                     # 일반 예외도 TaskError 로
        taskjob.sync_collector_task(st, tmp_path, restore={"brief_time": "06:00"}, registrar=Odd())
    assert st.get("brief_time") == "06:00"


def test_sync_failure_in_app_mode_keeps_settings(tmp_path):
    """요약 담당이 app 이면 수집기는 앱이 꺼져 있을 때를 위한 것이다: 등록하지 못해도 설정을 되돌리지 않고 "failed" 만 알린다."""
    st = _store(tmp_path)
    st.put("brief_time", "09:00")

    class Boom:
        def register(self, *a, **k):
            raise taskjob.TaskError("schtasks 실패")
    assert taskjob.sync_collector_task(st, tmp_path, restore={"brief_time": "07:00"}, registrar=Boom()) == "failed"
    assert st.get("brief_time") == "09:00"
    st.put("summarizer", "app")                                # mcp → app 으로 바꾼 직후도 같다
    assert taskjob.sync_collector_task(st, tmp_path, restore={"summarizer": "mcp"}, registrar=Boom()) == "failed"
    assert st.get("summarizer") == "app"
