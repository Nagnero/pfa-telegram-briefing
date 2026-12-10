"""M2 서버 시험: 요약 담당 설정 API, 텔레그램 로그인 상태 기록(저장소 settings.tg_login), 클라이언트 만들기가 core/pfa/tgclient 를 거치는지.
키링은 쓰지 않는다(load_keys 를 바꿔 끼움)."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]


def _server(tmp_path, monkeypatch, fake_tg: bool):
    for k, v in {"PFA_KEYRING_SERVICE": "PFA-verify-pfa-app-test", "PFA_DATA_DIR": str(tmp_path / "data"),
                 "PFA_INTERESTS_PATH": str(tmp_path / "interests.yaml"), "PFA_NO_BROWSER": "1", "PFA_TICK_SECONDS": "3600"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("PFA_FAKE_LLM", raising=False)
    if fake_tg:
        monkeypatch.setenv("PFA_FAKE_TG", "1")
    else:
        monkeypatch.delenv("PFA_FAKE_TG", raising=False)
    sys.path.insert(0, str(BACKEND))
    import server as srv
    srv = importlib.reload(srv)
    monkeypatch.setattr(srv, "load_keys", lambda: (12345678, "0" * 32))
    return srv


@pytest.fixture()
def server(tmp_path, monkeypatch):
    return _server(tmp_path, monkeypatch, False)


@pytest.fixture()
def fake_server(tmp_path, monkeypatch):
    return _server(tmp_path, monkeypatch, True)


def test_summarizer_api_default_set_and_reject(server):
    from fastapi.testclient import TestClient
    with TestClient(server.app) as c:
        assert c.get("/api/settings/summarizer").json() == {"value": "app", "options": ["app", "mcp"]}
        assert c.post("/api/settings/summarizer", json={"value": "mcp"}).json() == {"ok": True}
        assert c.get("/api/settings/summarizer").json()["value"] == "mcp"
        assert server.store().get("summarizer") == "mcp"
        for bad in ({"value": "codex"}, {}, {"value": 1}):
            r = c.post("/api/settings/summarizer", json=bad)
            assert r.status_code == 400 and r.json()["error"] == "요약 담당은 app 또는 mcp 입니다."
        assert c.get("/api/settings/summarizer").json()["value"] == "mcp"
        assert c.post("/api/settings/summarizer", json={"value": "app"}).json() == {"ok": True}
        assert c.get("/api/settings/briefing").json() == {"time": "07:00", "skip_closed": True}   # 기존 설정 응답은 그대로


def test_login_state_is_recorded_for_other_processes(server):
    from fastapi.testclient import TestClient
    with TestClient(server.app) as c:
        assert c.get("/api/state").json()["telegram"] == "logged_out"      # 세션 파일 없음
        import pfa.tgclient as tgc
        v = tgc.read_login(server.store())
        assert v["state"] == "logged_out" and v["by"] == "app"


def test_fake_login_ok_is_recorded_and_client_comes_from_tgclient(fake_server):
    from fastapi.testclient import TestClient
    import pfa.tgclient as tgc
    with TestClient(fake_server.app) as c:
        c.get("/api/state")
        assert c.post("/api/telegram/reconnect").json()["telegram"] == "ok"
        assert tgc.read_login(fake_server.store())["state"] == "ok"
        assert len(fake_server.TG.client.channels) >= 5 and fake_server.TG.client.delay == 0.0


def _fake_task(server):
    from pfa import taskjob
    return taskjob.FakeRegistrar(server.DATA_DIR).get()


def test_summarizer_syncs_collector_task_fake(server):
    """요약 담당이 mcp 면 수집기 작업을 브리핑 시각에 등록하고, app 이면 지운다. 시각을 바꾸면 다시 등록한다. 실제 작업 스케줄러는 부르지 않는다."""
    from fastapi.testclient import TestClient
    from pfa import taskjob
    assert isinstance(taskjob.default_registrar(server.DATA_DIR), taskjob.FakeRegistrar)
    with TestClient(server.app) as c:
        assert _fake_task(server) is None
        assert c.post("/api/settings/briefing", json={"time": "08:00"}).json() == {"ok": True}      # app: 작업 없음
        assert _fake_task(server) is None
        assert c.post("/api/settings/summarizer", json={"value": "mcp"}).json() == {"ok": True}
        t = _fake_task(server)
        assert {k: t[k] for k in ("time", "data_dir")} == {"time": "08:00", "data_dir": str(server.DATA_DIR)}
        assert t["command"][0] == str(server.pfa_taskjob.runtime.locate().pythonw) and "-m pfa.collector" in t["command"][1]
        assert c.post("/api/settings/briefing", json={"skip_closed": False}).json() == {"ok": True}  # 시각이 안 바뀌면 그대로
        assert c.post("/api/settings/briefing", json={"time": "06:30"}).json() == {"ok": True}
        assert _fake_task(server)["time"] == "06:30"
        assert c.post("/api/settings/summarizer", json={"value": "app"}).json() == {"ok": True}
        assert _fake_task(server) is None
        assert c.post("/api/settings/briefing", json={"time": "09:00"}).json() == {"ok": True}
        assert _fake_task(server) is None


def test_summarizer_task_failure_reverts_setting(server, monkeypatch):
    from fastapi.testclient import TestClient
    from pfa import taskjob

    def boom(self, *a, **k):
        raise taskjob.TaskError("schtasks 실패(1): 거부됨")
    with TestClient(server.app) as c:
        with monkeypatch.context() as m:
            m.setattr(taskjob.FakeRegistrar, "register", boom)
            r = c.post("/api/settings/summarizer", json={"value": "mcp"})
            assert r.status_code == 500 and r.json()["error"] == "작업 등록 실패"
            assert c.get("/api/settings/summarizer").json()["value"] == "app" and _fake_task(server) is None
            # 원래 키가 없었으면 실패 뒤에도 키가 없는 상태(명시 저장된 'app' 이 남지 않는다)
            assert server.store().get(server.pfa_schedule.SUMMARIZER_KEY) is None
        assert c.post("/api/settings/summarizer", json={"value": "mcp"}).json() == {"ok": True}
        with monkeypatch.context() as m:
            m.setattr(taskjob.FakeRegistrar, "register", boom)
            r = c.post("/api/settings/briefing", json={"time": "05:00", "skip_closed": False})
            assert r.status_code == 500 and r.json()["error"] == "작업 등록 실패"
            assert c.get("/api/settings/briefing").json() == {"time": "07:00", "skip_closed": True}      # 시각·휴장일 모두 되돌림
        with monkeypatch.context() as m:
            m.setattr(taskjob.FakeRegistrar, "unregister", boom)
            r = c.post("/api/settings/summarizer", json={"value": "app"})
            assert r.status_code == 500 and r.json()["error"] == "작업 삭제 실패"
            assert c.get("/api/settings/summarizer").json()["value"] == "mcp"


def test_feedback_from_the_screen_is_recorded_as_app_source_and_startup_clears_stale_marks(server):
    """M3 후속: 앱이 넣은 평가는 출처 'app'(MCP 는 'mcp'). 앱을 켤 때 만드는 중 표시가 남은 브리핑을 정리한다(running 은 failed, 다시 요약 중이던 것은 표시만)."""
    from fastapi.testclient import TestClient
    with TestClient(server.app) as c:
        st = server.store()
        st.x("INSERT INTO runs(id, trigger, status) VALUES(1, 'm', 'ready_degraded')")
        iid = st.x("INSERT INTO briefing_items(run_id, rank, section, title, confidence, kind) VALUES(1, 1, 'watch', 't', 'single', 'fallback')")
        assert c.post("/api/feedback", json={"item_id": iid, "value": "useful"}).json() == {"ok": True}
        assert st.one("SELECT source FROM feedback WHERE item_id = ?", (iid,))["source"] == "app"
        st.x("UPDATE runs SET phase = 'summarize' WHERE id = 1")
        st.x("INSERT INTO runs(id, trigger, status, phase) VALUES(2, 'm', 'running', 'collect')")
        server.migrate_legacy(st)
        rows = {r["id"]: (r["status"], r["phase"]) for r in st.q("SELECT id, status, phase FROM runs")}
        assert rows == {1: ("ready_degraded", None), 2: ("failed", None)}
