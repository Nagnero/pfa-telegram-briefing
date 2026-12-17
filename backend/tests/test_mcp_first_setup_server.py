"""S1-앱: AI 로그인 없이 요약 담당 'Claude 예약 작업'으로 첫 설정 끝내기, 수집기 상태 읽기 API, 요약 대기 표시값, mcp 일 때 디스코드 알림 없음.
가짜 텔레그램·가짜 AI·가짜 작업 등록기만 쓴다(PFA_TASKJOB=fake, PFA_TEST_RUN=1)."""
import importlib
import sys
import time
import uuid
from pathlib import Path

import keyring
import pytest

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture()
def fake(tmp_path, monkeypatch):
    service = f"PFA-test-{uuid.uuid4().hex[:8]}"
    for k, v in {"PFA_KEYRING_SERVICE": service, "PFA_DATA_DIR": str(tmp_path / "data"),
                 "PFA_INTERESTS_PATH": str(tmp_path / "interests.yaml"), "PFA_NO_BROWSER": "1",
                 "PFA_FAKE_TG": "1", "PFA_FAKE_LLM": "1", "PFA_TICK_SECONDS": "3600", "PFA_COLLECT_GAP": "0.05"}.items():
        monkeypatch.setenv(k, v)
    sys.path.insert(0, str(BACKEND))
    import server
    server = importlib.reload(server)
    yield server
    for name in ("tg_api_id", "tg_api_hash"):
        try:
            keyring.delete_password(service, name)
        except keyring.errors.PasswordDeleteError:
            pass


def wait(c, path, cond, timeout=30):
    end = time.monotonic() + timeout
    d = None
    while time.monotonic() < end:
        d = c.get(path).json()
        if cond(d):
            return d
        time.sleep(0.1)
    raise AssertionError(f"시간 초과: {path} {d}")


def first_setup(server, c, who: str):
    """키 → 채널 → 관심 → (요약 담당) → 앱 열기 → 첫 수집 → 검토 확정 → 첫 브리핑. AI 로그인은 하지 않는다."""
    from pfa import corpus
    c.post("/api/keys", json={"api_id": "12345678", "api_hash": "0123456789abcdef0123456789abcdef"})
    chans = c.get("/api/channels").json()
    c.post("/api/channels", json={"ids": [ch["id"] for ch in chans]})
    c.post("/api/interests", json=corpus.INTERESTS)
    if who != "app":
        assert c.post("/api/settings/summarizer", json={"value": who}).json() == {"ok": True}
    c.post("/api/app/open")
    wait(c, "/api/collect/status", lambda d: d["state"] == "done")
    assert c.post("/api/review/done").json() == {"ok": True, "started": True}
    b = wait(c, "/api/briefings", lambda d: d["runs"] and d["job"] is None)
    return b["runs"][-1]


def test_mcp_first_setup_makes_awaiting_first_brief_without_ai(fake, monkeypatch):
    server = fake
    from fastapi.testclient import TestClient
    from pfa import collector, taskjob
    sent = []
    monkeypatch.setattr(server, "notify_hook", lambda st: "hook")
    monkeypatch.setattr(server, "hook_send", lambda *a, **k: sent.append((a, k)))
    with TestClient(server.app) as c:
        server.store().put("notify_enabled", True)
        run = first_setup(server, c, "mcp")
        assert run["status"] == "ready_degraded"
        assert taskjob.FakeRegistrar(server.DATA_DIR).get() is not None        # 작업 스케줄러(가짜) 등록까지 같은 길
        v = c.get(f"/api/briefings/{run['id']}").json()
        assert v["status"] == "ready_degraded" and v["stats"]["awaiting_summary"] is True
        assert v["stats"]["items"] >= 1 and v["backend"] is None
        assert c.get("/api/diagnostics").json()["llm_24h"]["calls"] == 0        # AI 를 부르지 않았다
        assert collector._first_setup_done(server.pipeline()) is True            # 수집기가 '첫 설정 끝'으로 본다
        time.sleep(0.3)
        assert sent == []                                                        # 요약 담당이 mcp 면 디스코드로 보내지 않는다


def test_app_first_setup_still_summarizes_and_notifies(fake, monkeypatch):
    server = fake
    from fastapi.testclient import TestClient
    sent = []
    monkeypatch.setattr(server, "notify_hook", lambda st: "hook")
    monkeypatch.setattr(server, "hook_send", lambda *a, **k: sent.append((a, k)))
    with TestClient(server.app) as c:
        server.store().put("notify_enabled", True)
        run = first_setup(server, c, "app")
        assert run["status"] == "ready"
        v = c.get(f"/api/briefings/{run['id']}").json()
        assert "awaiting_summary" not in v["stats"]
        assert c.get("/api/diagnostics").json()["llm_24h"]["calls"] >= 1
        end = time.monotonic() + 5
        while not sent and time.monotonic() < end:
            time.sleep(0.1)
        assert len(sent) == 1


def test_scheduled_mcp_brief_in_running_app_is_not_notified(fake, monkeypatch):
    """앱이 켜진 채 정한 시각 브리핑이 mcp 로 만들어져도(요약 대기) 보내지 않고, 앱으로 바꾸면 다시 보낸다."""
    server = fake
    from fastapi.testclient import TestClient
    sent = []
    monkeypatch.setattr(server, "notify_hook", lambda st: "hook")
    monkeypatch.setattr(server, "hook_send", lambda *a, **k: sent.append((a, k)))
    with TestClient(server.app) as c:
        run = first_setup(server, c, "app")
        st = server.store()
        st.put("notify_enabled", True)
        st.put("summarizer", "mcp")
        server.notify_run(run["id"])
        assert sent == []
        st.put("summarizer", "app")
        server.notify_run(run["id"])
        assert len(sent) == 1


def test_collector_state_api_three_values(fake):
    from fastapi.testclient import TestClient
    from pfa import collector
    with TestClient(fake.app) as c:
        st = fake.store()
        assert c.get("/api/settings/collector").json() == {"registered": False, "last": None}
        assert c.post("/api/settings/summarizer", json={"value": "mcp"}).json() == {"ok": True}
        assert c.get("/api/settings/collector").json() == {"registered": True, "last": None}
        st.put(collector.LAST_KEY, {"at": "2026-12-10T22:00:05+00:00", "result": "made", "code": 0, "run_id": 3})
        assert c.get("/api/settings/collector").json() == {"registered": True, "last": {"at": "2026-12-10T22:00:05+00:00", "result": "made", "run_id": 3}}
        st.put(collector.LAST_KEY, {"at": "2026-12-10T22:00:05+00:00", "result": "failed", "code": 1, "run_id": None})
        assert c.get("/api/settings/collector").json()["last"]["result"] == "failed"
        assert c.post("/api/settings/summarizer", json={"value": "app"}).json() == {"ok": True}
        assert c.get("/api/settings/collector").json()["registered"] is True       # app 이어도 수집기는 남는다(요약까지 한다)


def test_collector_state_api_unknown_when_check_fails(fake, monkeypatch):
    from fastapi.testclient import TestClient
    from pfa import taskjob

    def boom(self, *a, **k):
        raise taskjob.TaskError("schtasks 실패")
    monkeypatch.setattr(taskjob.FakeRegistrar, "exists", boom)
    with TestClient(fake.app) as c:
        assert c.get("/api/settings/collector").json()["registered"] is None
