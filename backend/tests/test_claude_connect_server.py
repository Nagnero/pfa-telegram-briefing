"""S2-앱: Claude 연결 API(.mcpb 와 예약 작업 전용 폴더 만들기, 열기, 상태). 열기는 가짜(PFA_TEST_RUN=1: 실제로 열지 않고 fake-open.jsonl 에 기록).
전용 폴더는 PFA_TASK_FOLDER 로 임시 폴더에 돌린다(실제 LOCALAPPDATA 아래 PFA-claude 를 만들지 않는다)."""
import importlib
import json
import sys
import zipfile
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture()
def srv(tmp_path, monkeypatch):
    for k, v in {"PFA_KEYRING_SERVICE": "PFA-verify-pfa-app-test", "PFA_DATA_DIR": str(tmp_path / "data"),
                 "PFA_INTERESTS_PATH": str(tmp_path / "interests.yaml"), "PFA_NO_BROWSER": "1", "PFA_TICK_SECONDS": "3600",
                 "PFA_TASK_FOLDER": str(tmp_path / "task-folder")}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("PFA_FAKE_OPEN_FAIL", raising=False)
    sys.path.insert(0, str(BACKEND))
    import server
    server = importlib.reload(server)
    monkeypatch.setattr(server, "load_keys", lambda: (12345678, "0" * 32))
    return server


def opened(server):
    f = server.DATA_DIR / "fake-open.jsonl"
    return [json.loads(x)["path"] for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []


def test_connect_makes_both_outputs_and_status_changes(srv, tmp_path):
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        s0 = c.get("/api/connect").json()
        assert s0 == {"mcpb": {"made_at": None, "opened": None}, "folder": {"path": None, "made_at": None}}
        s1 = c.post("/api/connect").json()
        assert s1["mcpb"]["made_at"] and s1["mcpb"]["opened"] is True
        assert s1["folder"]["path"] == str(tmp_path / "task-folder") and s1["folder"]["made_at"]
        mcpb = srv.DATA_DIR / "connect" / "pfa.mcpb"
        assert mcpb.is_file() and "manifest.json" in zipfile.ZipFile(mcpb).namelist()
        assert (tmp_path / "task-folder" / ".mcp.json").is_file() and (tmp_path / "task-folder" / ".claude" / "settings.json").is_file()
        assert opened(srv) == [str(mcpb)]                                   # 가짜 열기: 실제로 열지 않았다
        assert c.get("/api/connect").json() == s1
        assert c.post("/api/connect/folder/open").json() == {"ok": True}
        assert opened(srv)[-1] == str(tmp_path / "task-folder")


def test_connect_open_failure_is_a_status_not_an_error(srv, monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setenv("PFA_FAKE_OPEN_FAIL", "1")
    with TestClient(srv.app) as c:
        r = c.post("/api/connect")
        assert r.status_code == 200
        s = r.json()
        assert s["mcpb"]["made_at"] and s["mcpb"]["opened"] is False and s["folder"]["path"]   # 파일은 만들어졌고 열지 못했다는 사실만
        assert c.get("/api/connect").json()["mcpb"]["opened"] is False
        monkeypatch.delenv("PFA_FAKE_OPEN_FAIL")
        assert c.post("/api/connect").json()["mcpb"]["opened"] is True


def test_folder_open_without_folder_is_refused_and_opens_nothing(srv):
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        r = c.post("/api/connect/folder/open")
        assert r.status_code == 409 and r.json()["error"] == "폴더 없음"
        assert opened(srv) == []


def test_test_run_refuses_real_task_folder(srv, monkeypatch):
    """시험 중 PFA_TASK_FOLDER 를 안 돌려놓으면 실제 LOCALAPPDATA 아래 PFA-claude 를 만지지 않고 거절한다."""
    from fastapi.testclient import TestClient
    monkeypatch.delenv("PFA_TASK_FOLDER")
    with TestClient(srv.app) as c:
        assert c.get("/api/connect").status_code == 500
        assert c.post("/api/connect").status_code == 500
