"""Claude 연결 API: Claude 데스크톱 설치 파일(.mcpb) 만들기·열기, 사용자가 고른 예약 작업 폴더 정하기·열기, 상태.
열기는 가짜(PFA_TEST_RUN=1: 실제로 열지 않고 fake-open.jsonl 에 기록). 예약 작업 폴더 자리는 PFA 가 정하지 않는다(사용자가 고른 경로만 쓴다)."""
import importlib
import json
import sys
import zipfile
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
EMPTY = {"mcpb": {"made_at": None, "opened": None}, "folder": {"path": None, "made_at": None, "state": None}}


@pytest.fixture()
def srv(tmp_path, monkeypatch):
    for k, v in {"PFA_KEYRING_SERVICE": "PFA-verify-pfa-app-test", "PFA_DATA_DIR": str(tmp_path / "data"),
                 "PFA_INTERESTS_PATH": str(tmp_path / "interests.yaml"), "PFA_NO_BROWSER": "1", "PFA_TICK_SECONDS": "3600"}.items():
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


def test_connect_makes_only_the_bundle_and_never_picks_a_folder(srv, tmp_path, monkeypatch):
    """'설치 창 열기'는 .mcpb 만 만들어 연다. 예약 작업 폴더는 사용자가 고르기 전에는 어디에도 만들지 않는다."""
    from fastapi.testclient import TestClient
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    with TestClient(srv.app) as c:
        assert c.get("/api/connect").json() == EMPTY
        s1 = c.post("/api/connect").json()
        assert s1["mcpb"]["made_at"] and s1["mcpb"]["opened"] is True and s1["folder"] == EMPTY["folder"]
        mcpb = srv.DATA_DIR / "connect" / "pfa.mcpb"
        assert mcpb.is_file() and "manifest.json" in zipfile.ZipFile(mcpb).namelist()
        assert opened(srv) == [str(mcpb)]                                   # 가짜 열기: 실제로 열지 않았다
        assert not (tmp_path / "local").exists()                            # 예전 기본 자리(%LOCALAPPDATA%\PFA-claude)를 만들지 않는다
        assert c.get("/api/connect").json() == s1


def test_folder_is_the_one_the_user_picked(srv, tmp_path):
    from fastapi.testclient import TestClient
    picked = tmp_path / "내 예약 작업"
    picked.mkdir()
    (picked / "keep.txt").write_text("x", encoding="utf-8")
    with TestClient(srv.app) as c:
        s = c.post("/api/connect/folder", json={"path": str(picked)}).json()
        assert s["folder"]["path"] == str(picked) and s["folder"]["made_at"] and s["folder"]["state"] == "ok" and s["mcpb"] == EMPTY["mcpb"]
        mcp = json.loads((picked / ".mcp.json").read_text(encoding="utf-8"))
        assert list(mcp["mcpServers"]) == ["pfa"] and "--restricted" in mcp["mcpServers"]["pfa"]["args"]
        assert (picked / ".claude" / "settings.json").is_file() and (picked / "keep.txt").read_text() == "x"
        assert c.get("/api/connect").json() == s
        assert c.post("/api/connect/folder/open").json() == {"ok": True} and opened(srv)[-1] == str(picked)
        # 같은 폴더를 다시 골라도 된다(PFA 가 만든 파일이라 다시 쓴다)
        assert c.post("/api/connect/folder", json={"path": str(picked)}).json()["folder"]["state"] == "ok"
        # 다른 폴더로 바꾸면 그 폴더가 되고, 앞 폴더에서는 PFA 가 만든 설정 파일 두 개만 지운다(앞 폴더가 PFA 에 닿은 채로 남지 않게)
        other = tmp_path / "other"
        other.mkdir()
        assert c.post("/api/connect/folder", json={"path": str(other)}).json()["folder"]["path"] == str(other)
        assert sorted(p.name for p in picked.rglob("*")) == ["keep.txt"] and (picked / "keep.txt").read_text() == "x"
        assert (other / ".mcp.json").is_file() and (other / ".claude" / "settings.json").is_file()


def test_connect_never_overwrites_what_the_user_put_in_the_folder(srv, tmp_path):
    """고른 폴더에 사용자가 나중에 자기 Claude 설정을 넣었으면 '설치 창 열기'도, 같은 폴더 다시 고르기도 덮어쓰지 않는다. 상태값으로만 알린다."""
    from fastapi.testclient import TestClient
    picked = tmp_path / "picked"
    picked.mkdir()
    with TestClient(srv.app) as c:
        c.post("/api/connect/folder", json={"path": str(picked)})
        mine = '{"mcpServers": {"mine": {"command": "x"}}}'
        (picked / ".mcp.json").write_text(mine, encoding="utf-8")
        s = c.post("/api/connect").json()
        assert s["mcpb"]["made_at"] and s["folder"]["state"] == "foreign"               # 설치 파일(.mcpb)은 만들고 폴더는 건드리지 않는다
        assert (picked / ".mcp.json").read_text(encoding="utf-8") == mine
        r = c.post("/api/connect/folder", json={"path": str(picked)})
        assert r.status_code == 400 and r.json()["error"] == "다른 Claude 설정이 있는 폴더"
        assert (picked / ".mcp.json").read_text(encoding="utf-8") == mine
        # 다른 폴더로 바꿔도 사용자의 파일은 지우지 않는다(PFA 가 만든 settings.json 만 지운다)
        other = tmp_path / "other"
        other.mkdir()
        assert c.post("/api/connect/folder", json={"path": str(other)}).json()["folder"]["state"] == "ok"
        assert (picked / ".mcp.json").read_text(encoding="utf-8") == mine and not (picked / ".claude").exists()


def test_folder_state_tells_missing_folder_and_missing_files(srv, tmp_path):
    """고른 폴더가 지워졌거나 PFA 설정 파일이 빠졌으면 상태값으로 알린다. '설치 창 열기'는 빠진 파일을 다시 쓰고, 없어진 폴더는 만들지 않는다."""
    import shutil
    from fastapi.testclient import TestClient
    picked = tmp_path / "picked"
    picked.mkdir()
    with TestClient(srv.app) as c:
        c.post("/api/connect/folder", json={"path": str(picked)})
        (picked / ".mcp.json").unlink()
        assert c.get("/api/connect").json()["folder"]["state"] == "missing_files"
        assert c.post("/api/connect").json()["folder"]["state"] == "ok" and (picked / ".mcp.json").is_file()
        shutil.rmtree(picked)
        s = c.get("/api/connect").json()["folder"]
        assert s == {"path": str(picked), "made_at": None, "state": "missing_folder"}
        assert c.post("/api/connect").json()["folder"]["state"] == "missing_folder" and not picked.exists()
        assert c.post("/api/connect/folder/open").status_code == 409


@pytest.mark.parametrize("make,error", [
    (lambda t, d: t / "없는 폴더", "없는 폴더"),
    (lambda t, d: d, "PFA 데이터 폴더와 겹치는 폴더"),
    (lambda t, d: d.parent, "PFA 데이터 폴더와 겹치는 폴더"),
    (lambda t, d: Path("relative/folder"), "폴더 경로 오류"),
    (lambda t, d: "", "폴더 경로 없음"),
])
def test_folder_refusals_write_nothing(srv, tmp_path, make, error):
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        target = make(tmp_path, srv.DATA_DIR)
        r = c.post("/api/connect/folder", json={"path": str(target)})
        assert r.status_code == 400 and r.json()["error"] == error, r.json()
        assert c.get("/api/connect").json()["folder"] == EMPTY["folder"]
        if isinstance(target, Path) and target.is_absolute():
            assert not (target / ".mcp.json").exists()


def test_folder_with_someone_elses_claude_settings_is_refused(srv, tmp_path):
    """다른 Claude 설정이 있는 폴더(사용자의 프로젝트 등)에는 쓰지 않는다: 거부 규칙·PFA 설정 파일을 덮어쓰지 않는다."""
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        for rel, text in ((".mcp.json", '{"mcpServers": {"other": {"command": "x"}}}'), (".claude/settings.json", '{"permissions": {"allow": ["Bash"]}}')):
            proj = tmp_path / ("proj-" + rel.strip(".").replace("/", "-"))
            (proj / rel).parent.mkdir(parents=True)
            (proj / rel).write_text(text, encoding="utf-8")
            r = c.post("/api/connect/folder", json={"path": str(proj)})
            assert r.status_code == 400 and r.json()["error"] == "다른 Claude 설정이 있는 폴더", r.json()
            assert (proj / rel).read_text(encoding="utf-8") == text
            assert sorted(p.name for p in proj.rglob("*") if p.is_file()) == [Path(rel).name]
        assert c.get("/api/connect").json()["folder"] == EMPTY["folder"]


def test_connect_open_failure_is_a_status_not_an_error(srv, monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setenv("PFA_FAKE_OPEN_FAIL", "1")
    with TestClient(srv.app) as c:
        r = c.post("/api/connect")
        assert r.status_code == 200
        s = r.json()
        assert s["mcpb"]["made_at"] and s["mcpb"]["opened"] is False   # 파일은 만들어졌고 열지 못했다는 사실만
        assert c.get("/api/connect").json()["mcpb"]["opened"] is False
        monkeypatch.delenv("PFA_FAKE_OPEN_FAIL")
        assert c.post("/api/connect").json()["mcpb"]["opened"] is True


def test_folder_open_without_folder_is_refused_and_opens_nothing(srv):
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        r = c.post("/api/connect/folder/open")
        assert r.status_code == 409 and r.json()["error"] == "폴더 없음"
        assert opened(srv) == []


def test_folder_never_takes_the_home_folder_its_ancestors_or_dot_claude(srv, tmp_path, monkeypatch):
    """사용자 홈 폴더 자체·그 위 폴더·~/.claude 안은 앱의 폴더 고르기도 거절한다(홈에 쓰면 전역 Claude 설정에 거부 규칙이 들어갈 수 있다). 시험은 가짜 홈을 쓴다."""
    from fastapi.testclient import TestClient
    home = tmp_path / "fakehome"
    (home / ".claude" / "projects").mkdir(parents=True)
    monkeypatch.setattr(srv.pfa_connect, "user_home", lambda: home)
    with TestClient(srv.app) as c:
        for target, error in ((home, "홈 폴더나 그 위 폴더"), (home.parent, "홈 폴더나 그 위 폴더"), (Path(home.anchor), "홈 폴더나 그 위 폴더"),
                              (home / ".claude", "Claude 설정 폴더 안"), (home / ".claude" / "projects", "Claude 설정 폴더 안")):
            r = c.post("/api/connect/folder", json={"path": str(target)})
            assert r.status_code == 400 and r.json()["error"] == error, (target, r.json())
        assert sorted(p.name for p in home.rglob("*")) == [".claude", "projects"] and not (home / ".mcp.json").exists()
        assert c.get("/api/connect").json()["folder"] == EMPTY["folder"]
        ok = home / "Desktop"
        ok.mkdir()
        assert c.post("/api/connect/folder", json={"path": str(ok)}).json()["folder"]["state"] == "ok"
