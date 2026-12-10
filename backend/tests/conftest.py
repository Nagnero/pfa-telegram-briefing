"""시험은 실제 작업 스케줄러에 `PFA-collector` 를 만들거나 지우지 않는다: 가짜 등록기(PFA_TASKJOB=fake)로 바꾼다.
이 장치가 빠져도 taskjob.check_name 이 시험 중(PYTEST_CURRENT_TEST)의 실제 이름 사용을 TaskError 로 막고, test_no_real_task.py 가 장치를 확인한다."""
import pytest


@pytest.fixture(autouse=True)
def _fake_taskjob(monkeypatch):
    monkeypatch.setenv("PFA_TASKJOB", "fake")
    monkeypatch.setenv("PFA_TEST_RUN", "1")
