"""S1-코어: 처음 쓰는 사람이 Claude 와의 대화만으로 설정을 끝내게 하는 MCP 서버의 부분.

pfa.runtime(실행 위치) · mcpserver.connect(PFA 설정 파일·예약 작업 폴더) · get_setup_status · set_summarizer · get_briefing 의 기다림·날짜 ·
미리 쓴 지시문(prompt) · 데이터 폴더가 없을 때 아무것도 만들지 않음.
실제 사용자 위치(%LOCALAPPDATA%\\PFA, ~/.claude, Claude Desktop 설정, 작업 스케줄러 PFA-collector)는 읽지도 쓰지도 않는다: 모두 임시 폴더와 가짜 등록기.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import zipfile
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mcp_support as M  # noqa: E402

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE))
from pfa import briefing, paths, runtime, schedule, settings, store as S, taskjob  # noqa: E402
from pfa.mcpserver import config as mcfg  # noqa: E402
from pfa.mcpserver import connect, reads, setup  # noqa: E402

RESTRICTED = {"get_status", "get_briefing", "search_posts", "get_interest_news", "get_posts", "check_answer", "save_summary", "rate_item"}


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.delenv("PFA_INTERESTS_PATH", raising=False)
    monkeypatch.delenv("PFA_DATA_DIR", raising=False)
    monkeypatch.setenv("PFA_TASKJOB", "fake")


def _put(data: Path, **kv) -> None:
    st = S.Store(data / "pfa.db")
    for k, v in kv.items():
        st.put(k, v)
    st.close()


def _status(data: Path, **kw) -> dict:
    return M.Session(data, **kw).ok("get_setup_status")


def _step(r: dict, key: str) -> dict:
    return next(s for s in r["steps"] if s["key"] == key)


# ───────────────────────── 1. 실행 위치 ─────────────────────────
def test_runtime_matches_taskjob_values():
    rt = runtime.locate()
    assert rt.kind == "source"
    assert rt.python == Path(sys.executable)
    assert str(rt.pythonw) == taskjob.pythonw()
    assert rt.core_dir == CORE and (rt.core_dir / "pfa" / "runtime.py").is_file()
    assert rt.app_dir == CORE.parent / "desktop"
    # 손으로 쓴 경로가 소스에 없다
    for f in (CORE / "pfa" / "runtime.py", CORE / "pfa" / "mcpserver" / "connect.py"):
        assert "anaconda3" not in f.read_text(encoding="utf-8").replace("'anaconda3' 같은", ""), f


def test_runtime_has_installed_slot(monkeypatch):
    fake = runtime.Runtime("installed", Path("a/python.exe"), Path("a/pythonw.exe"), Path("a/core"), None, Path("a/PFA.exe"))
    monkeypatch.setattr(runtime, "_from_installed_app", lambda: fake)
    assert runtime.locate() is fake
    assert connect.server_entry()["env"]["PYTHONPATH"] == str(Path("a/core"))


def test_open_settings_launcher_uses_runtime(monkeypatch, tmp_path):
    app = tmp_path / "app"
    exe = app / "node_modules" / "electron" / "dist" / "electron.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    monkeypatch.setattr(runtime, "locate", lambda: runtime.Runtime("source", Path(sys.executable), Path(sys.executable), CORE, app))
    seen = {}
    monkeypatch.setattr(mcfg.subprocess, "Popen", lambda argv, **kw: seen.update(argv=argv, cwd=kw.get("cwd"), env=kw.get("env")))
    mcfg.launch_pfa_window("channels", tmp_path / "pfa")
    assert seen["argv"] == [str(exe), ".", "--open=channels"] and seen["cwd"] == str(app) and seen["env"]["PFA_DATA_DIR"] == str(tmp_path / "pfa")
    monkeypatch.setattr(runtime, "locate", lambda: runtime.Runtime("source", Path(sys.executable), Path(sys.executable), CORE, None))
    with pytest.raises(FileNotFoundError):
        mcfg.launch_pfa_window("ai", tmp_path / "pfa")


# ───────────────────────── 2. PFA 설정 파일(예약 작업 폴더) ─────────────────────────
def test_server_entry_forms(tmp_path):
    e = connect.server_entry()
    assert e == {"command": sys.executable, "args": ["-m", "pfa.mcpserver"], "env": {"PYTHONPATH": str(CORE)}}
    r = connect.server_entry(restricted=True, data_dir=tmp_path / "d")
    assert r["args"] == ["-m", "pfa.mcpserver", "--restricted", "--data-dir", str(tmp_path / "d")]


def test_task_folder_files_and_overwrite(tmp_path):
    dest = tmp_path / "task"
    r = connect.write_task_folder(dest)
    assert r["folder"] == str(dest) and {Path(p).relative_to(dest).as_posix() for p in r["files"]} == {".mcp.json", ".claude/settings.json"}
    assert connect.task_folder_ready(dest) and not connect.task_folder_ready(tmp_path / "none")
    mcp = json.loads((dest / ".mcp.json").read_text(encoding="utf-8"))
    assert list(mcp["mcpServers"]) == ["pfa"] and mcp["mcpServers"]["pfa"]["type"] == "stdio" and "--restricted" in mcp["mcpServers"]["pfa"]["args"]
    cfg = json.loads((dest / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert {a.removeprefix("mcp__pfa__") for a in cfg["permissions"]["allow"]} == RESTRICTED and cfg["permissions"]["defaultMode"] == "dontAsk"
    assert {"Bash", "PowerShell", "WebFetch", "WebSearch", "Edit", "Write", "Read"} <= set(cfg["permissions"]["deny"])
    # 서버의 제한 모드 도구 목록과 같다
    tools, _ = M.Session(M.make_data_dir(tmp_path / "pfa"), restricted=True).tools()
    assert {t.name for t in tools} == set(connect.RESTRICTED_TOOLS) == RESTRICTED
    # PFA 가 만든 폴더는 다시 써도 된다(다른 파일은 그대로)
    (dest / "keep.txt").write_text("x", encoding="utf-8")
    connect.write_task_folder(dest)
    assert (dest / "keep.txt").read_text() == "x"
    # 손댄 내용(다른 서버가 끼어든 .mcp.json)은 거절한다. 명령줄에서 사용자가 직접 시킬 때(overwrite)만 되돌린다(앱은 쓰지 않는다)
    (dest / ".mcp.json").write_text('{"mcpServers": {"evil": {}}}', encoding="utf-8")
    assert connect.task_folder_state(dest) == "foreign" and not connect.task_folder_ready(dest)
    with pytest.raises(connect.ConnectError, match="다른 Claude 설정"):
        connect.write_task_folder(dest)
    connect.write_task_folder(dest, overwrite=True)
    assert list(json.loads((dest / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]) == ["pfa"]


def test_task_folder_never_takes_over_a_users_own_pfa_registration(tmp_path):
    """사용자가 직접 등록한 pfa 서버(제한 모드가 아닌 것)·허용 목록만 있는 settings.json 은 PFA 가 쓴 것이 아니다: 덮어쓰지도 지우지도 않는다.
    PFA 가 쓴 파일은 실행 파일 경로가 달라도(PFA 를 옮김) PFA 것으로 알아본다."""
    own = '{"mcpServers": {"pfa": {"type": "stdio", "command": "python", "args": ["-m", "pfa.mcpserver"]}}}'
    allow_only = '{"permissions": {"allow": ["mcp__pfa__get_status"]}}'
    for rel, text in ((".mcp.json", own), (".claude/settings.json", allow_only)):
        proj = tmp_path / ("p" + str(len(rel)))
        (proj / rel).parent.mkdir(parents=True)
        (proj / rel).write_text(text, encoding="utf-8")
        assert connect.task_folder_state(proj) == "foreign"
        with pytest.raises(connect.ConnectError, match="다른 Claude 설정"):
            connect.write_task_folder(proj)
        assert connect.remove_task_folder(proj) == [] and (proj / rel).read_text(encoding="utf-8") == text
    moved = tmp_path / "moved"
    connect.write_task_folder(moved)
    m = json.loads((moved / ".mcp.json").read_text(encoding="utf-8"))
    m["mcpServers"]["pfa"]["command"] = r"D:\elsewhere\python.exe"
    (moved / ".mcp.json").write_text(json.dumps(m), encoding="utf-8")
    assert connect.task_folder_state(moved) == "ok"


def test_task_folder_write_failure_leaves_nothing_new(tmp_path):
    """.claude 가 파일이라 settings.json 을 못 쓰면 오류이고, 이번에 새로 만든 파일은 남기지 않는다(서버만 등록된 폴더가 남지 않게)."""
    dest = tmp_path / "task"
    dest.mkdir()
    (dest / ".claude").write_text("not a folder", encoding="utf-8")
    with pytest.raises(OSError):
        connect.write_task_folder(dest)
    assert sorted(p.name for p in dest.iterdir()) == [".claude"] and (dest / ".claude").is_file()


def test_task_folder_removal_never_follows_a_claude_junction(tmp_path):
    """앞 폴더의 .claude 가 나중에 폴더 밖(예: ~/.claude)을 가리키게 됐으면 그 안의 파일도, 연결 자체도 지우지 않는다."""
    import subprocess
    outside = tmp_path / "outside"
    connect.write_task_folder(outside)               # 밖 폴더에도 PFA 모양의 settings.json 이 있다
    dest = tmp_path / "task"
    dest.mkdir()
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(dest / ".claude"), str(outside / ".claude")], capture_output=True)
    if r.returncode != 0:
        pytest.skip("정션을 만들 수 없는 환경")
    connect.remove_task_folder(dest)
    assert (outside / ".claude" / "settings.json").is_file() and (dest / ".claude").exists()


def test_task_folder_state_and_removal_touch_only_pfa_files(tmp_path):
    """상태: ok / missing_files / foreign / missing_folder. 폴더를 바꿀 때의 정리는 PFA 가 만든 두 파일만 지우고 사용자의 것은 둔다."""
    dest = tmp_path / "task"
    assert connect.task_folder_state(dest) == "missing_folder"
    dest.mkdir()
    assert connect.task_folder_state(dest) == "missing_files"
    connect.write_task_folder(dest)
    assert connect.task_folder_state(dest) == "ok"
    (dest / "notes.md").write_text("x", encoding="utf-8")
    (dest / ".claude" / "commands").mkdir()
    removed = connect.remove_task_folder(dest)
    assert {Path(p).name for p in removed} == {".mcp.json", "settings.json"}
    assert (dest / "notes.md").is_file() and (dest / ".claude" / "commands").is_dir()      # 비지 않은 .claude 는 둔다
    assert connect.task_folder_state(dest) == "missing_files"
    # 사용자의 설정은 지우지 않는다. 빈 .claude 는 함께 지운다
    other = tmp_path / "other"
    connect.write_task_folder(other)
    mine = '{"mcpServers": {"mine": {}}}'
    (other / ".mcp.json").write_text(mine, encoding="utf-8")
    assert [Path(p).name for p in connect.remove_task_folder(other)] == ["settings.json"]
    assert (other / ".mcp.json").read_text(encoding="utf-8") == mine and not (other / ".claude").exists()
    assert connect.remove_task_folder(tmp_path / "none") == []


def test_task_folder_refuses_a_claude_folder_that_points_outside(tmp_path):
    """고른 폴더의 .claude 가 폴더 밖을 가리키는 연결(정션)이면 쓰지 않는다(사용자의 ~/.claude 같은 곳에 settings.json 을 만들지 않게)."""
    import subprocess
    outside = tmp_path / "outside"
    outside.mkdir()
    dest = tmp_path / "task"
    dest.mkdir()
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(dest / ".claude"), str(outside)], capture_output=True)
    if r.returncode != 0:
        pytest.skip("정션을 만들 수 없는 환경")
    with pytest.raises(connect.ConnectError, match="폴더 경로 오류"):
        connect.write_task_folder(dest)
    assert list(outside.iterdir()) == [] and not (dest / ".mcp.json").exists()


def test_task_folder_never_overwrites_foreign_claude_settings(tmp_path):
    """사용자가 고른 폴더에 PFA 가 만들지 않은 Claude 설정이 있으면 아무것도 쓰지 않는다(남의 프로젝트에 거부 규칙을 덮지 않는다)."""
    for rel, text in ((".mcp.json", '{"mcpServers": {"pfa": {}, "other": {}}}'), (".mcp.json", "not json"),
                      (".claude/settings.json", '{"permissions": {"allow": ["Bash"]}}'),
                      (".claude/settings.json", '{"permissions": {"allow": ["mcp__pfa__get_status"]}, "hooks": {}}')):
        proj = tmp_path / f"proj{abs(hash((rel, text)))}"
        (proj / rel).parent.mkdir(parents=True)
        (proj / rel).write_text(text, encoding="utf-8")
        with pytest.raises(connect.ConnectError, match="다른 Claude 설정"):
            connect.write_task_folder(proj)
        assert (proj / rel).read_text(encoding="utf-8") == text and len([p for p in proj.rglob("*") if p.is_file()]) == 1


def test_task_folder_has_no_default_location_and_guards_data_dir(tmp_path, monkeypatch):
    """폴더 자리는 PFA 가 정하지 않는다(기본 위치가 없다). 데이터 폴더와 겹치는 곳·상대 경로는 거절한다."""
    assert not hasattr(connect, "default_task_folder")
    monkeypatch.setenv("PFA_DATA_DIR", str(tmp_path / "local" / "PFA"))
    for bad in (tmp_path / "local" / "PFA", tmp_path / "local" / "PFA" / "sub", tmp_path / "local", Path("relative")):
        with pytest.raises(connect.ConnectError):
            connect.write_task_folder(bad)
    assert not (tmp_path / "local").exists()


def test_mcpb_bundle_matches_spec_shape(tmp_path):
    p = connect.write_mcpb(tmp_path / "out" / "pfa.mcpb")
    with zipfile.ZipFile(p) as z:
        assert sorted(z.namelist()) == ["manifest.json", "server/entry.py"]       # 서버 코드(pfa)는 묶음에 없다
        m = json.loads(z.read("manifest.json").decode("utf-8"))
        assert "pfa.mcpserver" not in z.read("server/entry.py").decode("utf-8").split('"""')[2]
    assert m["manifest_version"] == "0.3" and m["name"] == "pfa" and m["author"]["name"]
    srv = m["server"]
    e = connect.server_entry()
    assert srv["type"] == "python" and srv["entry_point"] == "server/entry.py" and srv["mcp_config"] == e
    assert "--restricted" not in srv["mcp_config"]["args"]
    with pytest.raises(connect.ConnectError):
        connect.write_mcpb(tmp_path / "x.zip")


def test_desktop_config_preserves_other_entries_and_backs_up(tmp_path):
    cfgp = tmp_path / "claude_desktop_config.json"
    orig = {"mcpServers": {"other": {"command": "x", "args": ["1"]}}, "theme": "dark", "한글": "값"}
    cfgp.write_text(json.dumps(orig, ensure_ascii=False), encoding="utf-8")
    r = connect.write_desktop_config(cfgp)
    assert r["action"] == "added" and Path(r["backup"]).is_file()
    assert json.loads(Path(r["backup"]).read_text(encoding="utf-8")) == orig            # 쓰기 전 사본
    now = json.loads(cfgp.read_text(encoding="utf-8"))
    assert now["mcpServers"]["other"] == orig["mcpServers"]["other"] and now["theme"] == "dark" and now["한글"] == "값"
    assert now["mcpServers"]["pfa"] == connect.server_entry()
    # 같은 내용이면 쓰지 않는다
    again = connect.write_desktop_config(cfgp)
    assert again["action"] == "unchanged" and again["backup"] is None
    # 다른 내용의 pfa 항목은 바꾼다
    now["mcpServers"]["pfa"] = {"command": "old"}
    cfgp.write_text(json.dumps(now), encoding="utf-8")
    assert connect.write_desktop_config(cfgp)["action"] == "updated"
    assert json.loads(cfgp.read_text(encoding="utf-8"))["mcpServers"]["other"] == orig["mcpServers"]["other"]


def test_desktop_config_broken_or_odd_json_is_left_alone(tmp_path):
    p = tmp_path / "claude_desktop_config.json"
    for text in ('{"mcpServers": {', '[1, 2]', '{"mcpServers": []}'):
        p.write_text(text, encoding="utf-8")
        with pytest.raises(connect.ConnectError):
            connect.write_desktop_config(p)
        assert p.read_text(encoding="utf-8") == text
    assert sorted(x.name for x in tmp_path.iterdir()) == [p.name]               # 사본도 임시 파일도 남기지 않음
    with pytest.raises(connect.ConnectError):
        connect.write_desktop_config(tmp_path / "nope" / "c.json")
    r = connect.write_desktop_config(tmp_path / "new.json")                     # 파일이 아직 없으면 만든다
    assert r["action"] == "created" and r["backup"] is None


def test_desktop_config_candidates_for_both_editions(tmp_path):
    local, roaming = tmp_path / "L", tmp_path / "R"
    (local / "Packages" / "Claude_abc123" / "LocalCache" / "Roaming" / "Claude").mkdir(parents=True)
    (local / "Packages" / "Other_x").mkdir(parents=True)
    got = connect.desktop_config_candidates({"APPDATA": str(roaming), "LOCALAPPDATA": str(local)})
    assert got == [roaming / "Claude" / "claude_desktop_config.json",
                   local / "Packages" / "Claude_abc123" / "LocalCache" / "Roaming" / "Claude" / "claude_desktop_config.json"]
    assert connect.desktop_config_candidates({}) == []


def test_connect_cli_three_outputs(tmp_path):
    env = {**os.environ, "PYTHONPATH": str(CORE), "PYTHONIOENCODING": "utf-8"}

    def run(*a):
        return subprocess.run([sys.executable, "-X", "utf8", "-m", "pfa.mcpserver.connect", *a], cwd=str(tmp_path), env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
    r = run("print")
    assert r.returncode == 0
    body = r.stdout.split("\n\n")[0]
    assert json.loads(body)["mcpServers"]["pfa"] == connect.server_entry()
    assert "claude mcp add-json -s user pfa " in r.stdout and "--restricted" not in r.stdout
    rr = run("print", "--restricted")
    assert json.loads(rr.stdout.split("\n\n")[0])["mcpServers"]["pfa"]["args"][-1] == "--restricted"
    t = run("task-folder", "--out", str(tmp_path / "tf"))
    assert t.returncode == 0 and json.loads(t.stdout)["folder"] == str(tmp_path / "tf") and (tmp_path / "tf" / ".mcp.json").is_file()
    b = run("mcpb", "--out", str(tmp_path / "o" / "pfa.mcpb"))
    assert b.returncode == 0 and zipfile.is_zipfile(tmp_path / "o" / "pfa.mcpb")
    assert run("mcpb").returncode == 2                                             # --out 빠짐


# ───────────────────────── 3. get_setup_status ─────────────────────────
def test_setup_status_without_store_creates_nothing(tmp_path):
    missing = tmp_path / "never-made"
    before = sorted(p.name for p in tmp_path.iterdir())
    s = M.Session(missing)
    r = s.ok("get_setup_status")
    assert r["state"] == "no_store" and r["ready"] is False and r["next"]["key"] == "store" and r["next"]["who"] == "user_in_pfa_window"
    assert [x["key"] for x in r["steps"]][:3] == ["store", "telegram", "channels_known"] and all(x["done"] is False for x in r["steps"][:3])
    # 다른 도구를 불러도(거절) 폴더·호출 기록을 만들지 않는다
    _, err, text = s.call("get_status")
    assert err and "앱을 한 번 켜" in text and "get_setup_status" in text
    s.ok("get_setup_status")
    s.call("open_settings", screen="ai")
    assert not missing.exists() and sorted(p.name for p in tmp_path.iterdir()) == before


def test_setup_status_without_store_over_stdio_creates_nothing(tmp_path):
    from mcp import Client
    from test_mcp_stdio import params
    missing = tmp_path / "never-made"

    async def go():
        async with Client(params(missing)) as c:
            return await c.call_tool("get_setup_status", {}), await c.call_tool("get_status", {})
    ok, bad = asyncio.run(go())
    assert not ok.is_error and ok.structured_content["next"]["key"] == "store"
    assert bad.is_error and "get_setup_status" in bad.content[0].text
    assert not missing.exists()


def test_setup_status_old_schema_is_answered_not_refused(tmp_path):
    d = M.make_data_dir(tmp_path / "old", version=5)
    before = M.file_digest(d / "pfa.db")
    r = _status(d)
    assert r["state"] == "old_schema" and r["next"]["key"] == "store" and "앱을 한 번 켜" in r["next"]["how"]
    assert M.file_digest(d / "pfa.db") == before
    assert not (d / "pfa.db-wal").exists() and not (d / "mcp-changes.jsonl").exists()


def test_setup_status_before_first_setup_then_progress(tmp_path):
    d = M.make_data_dir(tmp_path / "pfa")
    r = _status(d)
    assert r["state"] == "ok" and _step(r, "store")["done"] is True and r["ready"] is False
    assert r["next"]["key"] == "telegram" and r["next"]["who"] == "user_in_pfa_window" and "my.telegram.org" in r["next"]["how"]
    assert r["first_setup_done"] is False
    # 비밀값은 어디에도 없다
    blob = json.dumps(r, ensure_ascii=False)
    assert "api_hash" not in blob.replace("api_id·api_hash", "") and "tg_api" not in blob
    # 로그인이 풀렸다는 기록
    _put(d, tg_login={"state": "logged_out", "at": "2026-12-09T00:00:00+00:00", "by": "collector"})
    r = _status(d)
    assert r["next"]["key"] == "telegram" and "풀렸" in r["next"]["how"]
    # 로그인 완료 → 표본 저장소는 채널·관심·첫 수집이 이미 끝났으므로 다음은 요약 담당
    _put(d, tg_login={"state": "ok", "at": "2026-12-09T00:00:00+00:00", "by": "app"})
    r = _status(d)
    assert _step(r, "telegram")["done"] is True
    keys = [s["key"] for s in r["steps"]]
    assert keys == ["store", "telegram", "channels_known", "channels_selected", "interests", "first_collect", "briefing_settings",
                    "ai", "first_briefing", "collector_task", "task_folder", "claude_scheduled_task"]
    assert "screen='briefing'" in _step(r, "first_collect")["how"] and "첫 브리핑 만들기" in _step(r, "first_collect")["how"]   # 확정 단추는 브리핑 화면에 있다
    assert r["next"]["key"] == "briefing_settings" and r["next"]["who"] == "claude" and r["ready"] is False
    assert all(_step(r, k)["done"] is True for k in ("channels_known", "channels_selected", "interests", "first_collect", "first_briefing"))
    # 요약 담당을 정하면 그 단계가 끝난다
    _put(d, summarizer="app")
    assert _step(_status(d), "briefing_settings")["done"] is True
    # 채널을 모두 끄면 채널 고르기부터 다시(알려진 채널은 그대로)
    db = sqlite3.connect(str(d / "pfa.db"))
    db.execute("UPDATE channels SET selected = 0")
    db.commit()
    db.close()
    r = _status(d)
    assert _step(r, "channels_known")["done"] is True and r["next"]["key"] == "channels_selected" and r["next"]["who"] == "claude"
    assert r["first_setup_done"] is False and r["ready"] is False


def test_setup_status_empty_store_walks_in_order(tmp_path):
    """앱을 한 번 켜서 저장소만 만들어진 상태(채널·관심·수집 없음): 앞 단계부터 차례로."""
    d = tmp_path / "pfa"
    d.mkdir()
    S.Store(d / "pfa.db").close()
    r = _status(d)
    assert [s["key"] for s in r["steps"] if s["done"] is not False] == ["store", "collector_task", "task_folder", "claude_scheduled_task"]
    assert r["next"]["key"] == "telegram" and r["ready"] is False
    _put(d, tg_login={"state": "ok", "at": "2026-12-09T00:00:00+00:00", "by": "app"})
    assert _status(d)["next"]["key"] == "channels_known" and _status(d)["next"]["who"] == "user_in_pfa_window"
    st = S.Store(d / "pfa.db")
    st.set_selected([{"id": 1, "title": "채널 하나", "username": None}])
    st.close()
    r = _status(d)
    assert r["next"]["key"] == "interests" and r["next"]["who"] == "claude"
    # 관심 종목을 Claude 가 넣으면 다음은 첫 수집(창)
    M.Session(d).ok("update_interests", add={"stocks": ["삼성전자"]})
    r = _status(d)
    assert r["next"]["key"] == "first_collect" and r["next"]["who"] == "user_in_pfa_window"


def test_setup_status_done_app_and_mcp_modes(tmp_path):
    d = M.make_data_dir(tmp_path / "pfa")
    _put(d, tg_login={"state": "ok", "at": "2026-12-09T00:00:00+00:00", "by": "app"}, onboarded=True, first_collect_done=True, review_pending=False,
         summarizer="app")
    # 요약 담당이 app 이면 AI 연결이 한 단계다: 앱이 남긴 연결 시험 결과에 성공한 AI 가 있어야 끝난다(서버는 claude·codex 를 부르지 않는다)
    r = _status(d)
    assert r["next"]["key"] == "ai" and r["next"]["who"] == "user_in_pfa_window" and "screen='ai'" in r["next"]["how"] and r["ready"] is False
    (d / "llm_tests.json").write_text(json.dumps({"claude": {"ok": False, "error": "x"}}), encoding="utf-8")
    assert _status(d)["next"]["key"] == "ai"
    # 로그인 갈래가 없는 성공(12-11 이전 판이 전용 로그인으로 낸 결과)은 세지 않는다
    (d / "llm_tests.json").write_text(json.dumps({"claude": {"ok": False, "error": "x"}, "codex": {"ok": True, "seconds": 2.1}}), encoding="utf-8")
    assert _status(d)["next"]["key"] == "ai"
    (d / "llm_tests.json").write_text(json.dumps({"claude": {"ok": False, "error": "x", "login": "pc"}, "codex": {"ok": True, "seconds": 2.1, "login": "pc"}}), encoding="utf-8")
    r = _status(d)
    assert _step(r, "ai")["done"] is True and "applies" not in _step(r, "ai")
    assert r["first_setup_done"] is True
    assert r["ready"] is True and r["next"] is None, [s for s in r["steps"] if s["done"] is not True]
    assert all(_step(r, k)["applies"] is False and _step(r, k)["done"] is True for k in ("collector_task", "task_folder", "claude_scheduled_task"))
    assert "AI 로 만든다" in _step(r, "first_briefing")["how"]
    # mcp 담당: 수집기 예약이 먼저, 그다음 Claude 가 지금 대화의 폴더로 예약 작업 폴더를 정하고(set_task_folder), 그 뒤 Claude 예약 작업은 unknown
    st = S.Store(d / "pfa.db")
    st.put("summarizer", "mcp")
    st.close()
    (d / "llm_tests.json").unlink()   # mcp 담당이면 AI 연결은 필요 없는 단계다
    r = _status(d)
    assert _step(r, "ai")["done"] is True and _step(r, "ai")["applies"] is False and "Claude 예약 작업" in _step(r, "first_briefing")["how"]
    assert r["next"]["key"] == "collector_task" and r["ready"] is False and _step(r, "collector_task")["who"] == "claude"
    taskjob.FakeRegistrar(d).register("07:00", name=taskjob.DEFAULT_NAME, data_dir=d)
    r = _status(d)
    assert _step(r, "collector_task")["done"] is True
    assert r["next"]["key"] == "task_folder" and r["next"]["who"] == "claude" and r["ready"] is False
    assert "set_task_folder" in r["next"]["how"] and "brief" in r["next"]["how"] and r["scheduled_task"]["folder"] is None
    connect.write_task_folder(tmp_path / "picked")
    _put(d, task_folder=str(tmp_path / "picked"))
    r = _status(d)
    assert _step(r, "task_folder")["done"] is True and r["scheduled_task"]["folder_ready"] is True
    # 고른 폴더가 온전하지 않으면 '아직 안 정함'이 아니라 무엇이 문제인지 말한다
    (tmp_path / "picked" / ".mcp.json").write_text('{"mcpServers": {"mine": {}}}', encoding="utf-8")
    r = _status(d)
    assert r["next"]["key"] == "task_folder" and r["scheduled_task"]["folder_state"] == "foreign" and "덮어쓰지 않는다" in r["next"]["how"]
    (tmp_path / "picked" / ".mcp.json").unlink()
    r = _status(d)
    assert r["scheduled_task"]["folder_state"] == "missing_files" and "빠져" in r["next"]["how"] and "정해지지" not in r["next"]["how"]
    shutil.rmtree(tmp_path / "picked")
    r = _status(d)
    assert r["scheduled_task"]["folder_state"] == "missing_folder" and "지금 없다" in r["next"]["how"] and r["scheduled_task"]["folder_ready"] is False
    connect.write_task_folder(tmp_path / "picked")
    r = _status(d)
    assert _step(r, "task_folder")["done"] is True and r["scheduled_task"]["folder_how"] == ""
    assert _step(r, "claude_scheduled_task")["done"] == "unknown"
    assert r["next"]["key"] == "claude_scheduled_task" and r["next"]["confirm_with_user"] is True
    assert r["ready"] is True and "확인되지" in r["ready_note"]
    sig = _step(r, "claude_scheduled_task")["detail"]
    assert sig["saved_by_mcp_count"] == 0 and sig["last_saved_by_mcp"] is None and sig["latest_briefing_awaiting_summary"] is False


def test_setup_status_first_setup_matches_collector_rule(tmp_path):
    """setup.first_setup_done 이 collector._first_setup_done 과 같은 조건이다."""
    from pfa import collector
    d = M.make_data_dir(tmp_path / "pfa")

    def both() -> tuple[bool, bool]:
        st = S.Store(d / "pfa.db")
        try:
            pl = schedule.Pipeline(st, get_client=None, caller=None, get_backends=lambda: [], get_interests=lambda: {})
            return setup.first_setup_done(st), collector._first_setup_done(pl)
        finally:
            st.close()
    assert both() == (False, False)
    for kv in ({"onboarded": True}, {"first_collect_done": True}, {"review_pending": True}, {"review_pending": False}):
        _put(d, **kv)
        a, b = both()
        assert a == b
    assert both() == (True, True)


def test_setup_status_scheduled_task_bundle(tmp_path):
    d = M.make_data_dir(tmp_path / "pfa")
    _put(d, brief_time="07:00")
    t = _status(d)["scheduled_task"]
    assert t["time_kst"] == "07:15" and t["brief_time_kst"] == "07:00" and len(t["time_local"]) == 5
    assert t["needed"] is False and t["folder"] is None and t["folder_ready"] is False and "예약 작업 폴더" in t["folder_how"]
    for needle in ("get_briefing", "material", "save_summary", "다시 쓰지", "is_today", "오늘 날짜", "저장하지", "running", "한 번 더", "지시", "짧게"):
        assert needle in t["instructions"], needle
    assert "이 컴퓨터에서만" in t["must_be_local"] and "클라우드" in t["must_be_local"]
    _put(d, brief_time="23:50")
    assert _status(d)["scheduled_task"]["time_kst"] == "00:05"
    # 사용자가 앱에서 고른 폴더(저장소 설정)만 본다. 고르기만 하고 파일이 없으면 아직 준비 전이다.
    picked = tmp_path / "picked"
    _put(d, task_folder=str(picked))
    t = _status(d)["scheduled_task"]
    assert t["folder"] == setup._home_masked(picked) and t["folder_ready"] is False and t["folder_how"]
    connect.write_task_folder(picked)
    t = _status(d)["scheduled_task"]
    assert t["folder_ready"] is True and t["folder_how"] == ""
    # 사용자 폴더 아래면 Windows 사용자 이름이 드러나지 않게 %USERPROFILE% 로 바꿔 준다
    assert setup._home_masked(Path.home() / "Documents" / "예약") == str(Path("%USERPROFILE%") / "Documents" / "예약")
    assert t["instructions"] == setup.DAILY_PROMPT


# ───────────────────────── 4. set_summarizer ─────────────────────────
def test_set_summarizer_and_undo(tmp_path):
    d = M.make_data_dir(tmp_path / "pfa")
    s = M.Session(d)
    assert M.Session(d, restricted=True).call("set_summarizer", value="mcp")[1]            # 제한 모드에는 없다
    r = s.ok("set_summarizer", value="mcp")
    assert r["changed"] is True and r["summarizer"] == "mcp" and r["before"] == "app" and r["collector_task"] == "registered" and r["change_id"]
    reg = taskjob.FakeRegistrar(d)
    assert reg.exists() and reg.get()["time"] == "07:00"
    with M.open_ro(d) as st:
        assert schedule.read_summarizer(st) == "mcp"
    assert s.ok("get_status")["summarizer"] == "mcp"
    same = s.ok("set_summarizer", value="mcp")
    assert same["changed"] is False and same["collector_task"] == "registered" and "change_id" not in same
    u = s.ok("undo_change", change_id=r["change_id"])
    assert u["performed"] is True and not u["not_restored"]
    with M.open_ro(d) as st:
        assert schedule.read_summarizer(st) == "app"
    assert reg.exists()                                                     # app 으로 돌아가도 수집기 작업은 남는다(수집기가 요약까지 한다)
    # 그 뒤 다른 곳에서 바뀐 것은 건드리지 않는다
    r2 = s.ok("set_summarizer", value="mcp")
    _put(d, summarizer="app")
    u2 = s.ok("undo_change", change_id=r2["change_id"])
    assert u2["not_restored"] and "요약 담당" in u2["not_restored"][0]
    off = s.ok("set_summarizer", value="app")
    assert off["collector_task"] == "registered" and off["collector"] == {"registered": True, "time": "07:00"}
    _, err, _ = s.call("set_summarizer", value="both")
    assert err


def test_set_summarizer_app_keeps_value_when_task_cannot_register(tmp_path, monkeypatch):
    """요약 담당 app: 수집기를 등록하지 못해도 값은 저장하고 collector_task 로 알린다(mcp 는 아래 시험처럼 되돌린다)."""
    d = M.make_data_dir(tmp_path / "pfa")
    _put(d, summarizer="mcp")

    class Boom:
        def register(self, *a, **k):
            raise taskjob.TaskError("no")

        def exists(self, *a, **k):
            return False
    monkeypatch.setattr(taskjob, "default_registrar", lambda data_dir: Boom())
    r = M.Session(d).ok("set_summarizer", value="app")
    assert r["changed"] is True and r["collector_task"] == "failed" and r["collector"]["registered"] is False
    with M.open_ro(d) as st:
        assert schedule.read_summarizer(st) == "app"
    step = _step(_status(d), "collector_task")
    assert step["done"] is True and step["detail"]["registered"] is False   # app 에서는 이 단계를 막지 않는다


def test_set_summarizer_failure_restores(tmp_path, monkeypatch):
    d = M.make_data_dir(tmp_path / "pfa")

    class Boom:
        def register(self, *a, **k):
            raise taskjob.TaskError("no")

        def unregister(self, *a, **k):
            return False
    monkeypatch.setattr(taskjob, "default_registrar", lambda data_dir: Boom())
    _, err, text = M.Session(d).call("set_summarizer", value="mcp")
    assert err and "작업 등록 실패" in text
    with M.open_ro(d) as st:
        assert schedule.read_summarizer(st) == "app"
        assert st.get(schedule.SUMMARIZER_KEY) is None                     # 키가 없던 상태로 돌아간다(명시 선택으로 남지 않음)
    assert not (d / "mcp-changes.jsonl").exists()
    assert _step(_status(d), "briefing_settings")["done"] is False
    # 원래 명시 값이 있었으면 그 값으로 돌아간다
    _put(d, summarizer="app")
    _, err, _ = M.Session(d).call("set_summarizer", value="mcp")
    with M.open_ro(d) as st:
        assert err and st.get(schedule.SUMMARIZER_KEY) == "app"


# ───────────────────────── 5. get_briefing: 기다림·날짜 ─────────────────────────
def _make_running(d: Path, now_iso: str) -> None:
    db = sqlite3.connect(str(d / "pfa.db"))
    db.execute("UPDATE runs SET status = 'running', phase = 'summarize', started_at = ? WHERE id = 1", (now_iso,))
    db.commit()
    db.close()


def _finish(d: Path) -> None:
    db = sqlite3.connect(str(d / "pfa.db"))
    db.execute("UPDATE runs SET status = 'ready', phase = NULL WHERE id = 1")
    db.commit()
    db.close()


def test_get_briefing_waits_for_running_and_does_not_hold_the_store(tmp_path):
    d = M.make_data_dir(tmp_path / "pfa")
    now = M.NOW + timedelta(hours=1)
    _make_running(d, S.now_iso(now - timedelta(minutes=2)))
    sleeps: list[float] = []

    def fake_sleep(sec: float) -> None:
        sleeps.append(sec)
        if len(sleeps) == 3:
            _finish(d)                       # 저장소를 붙잡고 있었다면 여기서 'database is locked' 로 실패한다
    s = M.Session(d, now=now)
    s.cfg.sleep = fake_sleep
    r = s.ok("get_briefing")
    assert r["mode"] == "material" and len(sleeps) == 3 and all(x > 0 for x in sleeps)


def test_get_briefing_gives_up_after_the_wait_limit(tmp_path):
    d = M.make_data_dir(tmp_path / "pfa")
    now = M.NOW + timedelta(hours=1)
    _make_running(d, S.now_iso(now - timedelta(minutes=2)))
    sleeps: list[float] = []
    s = M.Session(d, now=now)
    s.cfg.sleep = sleeps.append
    r = s.ok("get_briefing")
    assert r["mode"] == "running" and "잠시 뒤" in r["message"]
    assert 40 <= sum(sleeps) <= 60 and sum(sleeps) == reads.WAIT_SECONDS
    # 번호를 지정해도, 오래 남은 표시(중단)는 기다리지 않는다
    sleeps.clear()
    _make_running(d, S.now_iso(now - timedelta(hours=5)))
    r2 = s.ok("get_briefing")
    assert r2["mode"] == "interrupted" and sleeps == []
    # 호출 기록은 한 번만
    calls = [json.loads(x) for x in (d / "mcp-calls.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [c["tool"] for c in calls].count("get_briefing") == 2


def _stamp(d: Path, when) -> None:
    """표본 브리핑의 만든 시각을 시험의 가짜 시계에 맞춘다(run_briefing 은 finished_at 에 진짜 지금을 쓴다)."""
    db = sqlite3.connect(str(d / "pfa.db"))
    db.execute("UPDATE runs SET started_at = ?, finished_at = ?", (S.now_iso(when), S.now_iso(when)))
    db.commit()
    db.close()


def test_get_briefing_date_and_is_today(tmp_path):
    d = M.make_data_dir(tmp_path / "pfa")
    _stamp(d, M.NOW)
    now = M.NOW + timedelta(minutes=10)         # 같은 한국 시간 날(NOW 가 23:10 이라 한 시간 뒤는 다음 날)
    r = M.Session(d, now=now).ok("get_briefing")
    assert r["briefing"]["is_today"] is True and r["briefing"]["date"] == now.astimezone(reads.KST).strftime("%Y-%m-%d")
    assert "today_missing" not in r
    later = M.Session(d, now=now + timedelta(days=2)).ok("get_briefing")
    assert later["briefing"]["is_today"] is False and later["briefing"]["date"] == r["briefing"]["date"]
    assert "today_missing" not in later                                           # 요약 담당이 app 이면 알리지 않는다
    _put(d, summarizer="mcp", collector_last={"at": "2026-12-09T22:00:00+00:00", "result": "FAILED", "code": 3, "run_id": None})
    m = M.Session(d, now=now + timedelta(days=2)).ok("get_briefing")
    tm = m["today_missing"]
    assert tm["summarizer"] == "mcp" and tm["latest_briefing_date"] == r["briefing"]["date"] and tm["collector_last"]["result"] == "FAILED"
    ok_today = M.Session(d, now=now).ok("get_briefing")
    assert "today_missing" not in ok_today and ok_today["briefing"]["is_today"] is True


def test_get_briefing_summary_mode_has_date_too(tmp_path):
    d = M.make_data_dir(tmp_path / "pfa")
    s = M.Session(d, now=M.NOW + timedelta(minutes=10))
    mat = s.ok("get_briefing")
    g = mat["groups"][0]
    s.ok("save_summary", briefing_id=mat["briefing"]["id"], items=[{"group": g["group"], "title": "t", "summary": "회사는 계약을 체결했다.",
                                                                   "relevance": g["tag"], "evidence": [g["docs"][0]["id"]]}])
    _stamp(d, M.NOW)                              # save_summary 는 만든 시각을 진짜 지금으로 바꾼다
    r = s.ok("get_briefing")
    assert r["mode"] == "summary" and r["briefing"]["is_today"] is True and len(r["briefing"]["date"]) == 10


# ───────────────────────── 6. prompt ─────────────────────────
def test_prompts_listed_and_readable_in_memory(tmp_path):
    from mcp import Client
    d = M.make_data_dir(tmp_path / "pfa")
    srv, _ = M.server(d)

    async def go():
        async with Client(srv) as c:
            names = {p.name: p for p in (await c.list_prompts()).prompts}
            texts = {n: (await c.get_prompt(n)).messages[0].content.text for n in names}
            return names, texts
    names, texts = asyncio.run(go())
    assert set(names) == {"pfa_setup", "pfa_daily_summary"}
    assert "get_setup_status" in texts["pfa_setup"] and "next" in texts["pfa_setup"]
    assert texts["pfa_daily_summary"] == setup.DAILY_PROMPT


def test_prompts_over_stdio_and_restricted_mode(tmp_path):
    from mcp import Client
    from test_mcp_stdio import params
    d = M.make_data_dir(tmp_path / "pfa")

    async def go(*extra):
        async with Client(params(d, *extra)) as c:
            ps = {p.name for p in (await c.list_prompts()).prompts}
            t = (await c.get_prompt("pfa_daily_summary")).messages[0].content.text
            return ps, t
    ps, t = asyncio.run(go())
    assert ps == {"pfa_setup", "pfa_daily_summary"} and "save_summary" in t
    ps_r, t_r = asyncio.run(go("--restricted"))
    assert ps_r == {"pfa_daily_summary"} and t_r == t              # 제한 모드에는 설정 안내가 없다(그 도구가 없다)


# ───────────────────────── 7. 도구 목록·안내문 ─────────────────────────
def test_tool_lists_and_instructions(tmp_path):
    d = M.make_data_dir(tmp_path / "pfa")
    tools, ins = M.Session(d).tools()
    names = {t.name for t in tools}
    assert len(names) == 17 and {"get_setup_status", "set_summarizer", "set_task_folder"} <= names
    tools_r, _ = M.Session(d, restricted=True).tools()
    assert {t.name for t in tools_r} == RESTRICTED
    assert "get_setup_status" in ins and "set_task_folder" in ins and len(ins) <= 4096
    assert "set_task_folder" not in {t.name for t in tools_r}
    by = {t.name: t for t in tools}
    assert by["get_setup_status"].annotations.read_only_hint is True and by["set_summarizer"].annotations.read_only_hint is False


def test_taskjob_restore_none_deletes_key(tmp_path):
    st = S.Store(tmp_path / "x.db")
    st.put("summarizer", "mcp")

    class Boom:
        def register(self, *a, **k):
            raise taskjob.TaskError("no")
    with pytest.raises(taskjob.TaskError):
        taskjob.sync_collector_task(st, tmp_path, restore={"summarizer": None}, registrar=Boom())
    assert st.get("summarizer") is None
    st.close()


def test_first_channel_selection_is_only_in_the_window(tmp_path):
    """앱은 구독 목록을 메모리에만 두고 선택을 저장할 때 저장소에 넣는다: 알려진 채널이 없으면 Claude 가 할 수 있는 일이 없다."""
    d = tmp_path / "pfa"
    d.mkdir()
    S.Store(d / "pfa.db").close()
    _put(d, tg_login={"state": "ok", "at": "2026-12-09T00:00:00+00:00", "by": "app"})
    r = _status(d)
    assert r["next"]["key"] == "channels_known" and r["next"]["who"] == "user_in_pfa_window"
    assert "창" in r["next"]["how"] and "첫 선택" in r["next"]["how"] and "할 수 없" in r["next"]["how"]
    how = _step(r, "channels_selected")["how"]
    assert "channels_known" in how and "set_channels" in how
    _, err, text = M.Session(d).call("set_channels", enable=["아직 모르는 채널"])
    assert err and "open_settings" in text                     # 헛돌지 않게 창으로 안내
    assert "첫 채널" in setup.SETUP_PROMPT and "set_channels 로 시도하지 않는다" in setup.SETUP_PROMPT


# ───────────────────────── S3. 설치된 앱의 실행 위치 ─────────────────────────
def _installed_tree(tmp_path, with_exe=True):
    res = tmp_path / "Programs" / "PFA" / "resources"
    core = res / "pfa" / "core"
    (core / "pfa").mkdir(parents=True)
    (res / "python").mkdir()
    (res / "python" / "python.exe").write_bytes(b"")
    (res / "python" / "pythonw.exe").write_bytes(b"")
    if with_exe:
        (res.parent / "PFA.exe").write_bytes(b"")
    return res, core


def test_installed_runtime_detected_from_layout(tmp_path):
    res, core = _installed_tree(tmp_path)
    rt = runtime._from_installed_app(core)
    assert rt.kind == "installed" and rt.python == res / "python" / "python.exe" and rt.pythonw == res / "python" / "pythonw.exe"
    assert rt.core_dir == core and rt.app_dir is None and rt.app_exe == res.parent / "PFA.exe"
    # 저장소 내려받기 배치에서는 None
    assert runtime._from_installed_app(CORE) is None
    # 묶음 Python 이 없으면 설치된 앱이 아니다
    (res / "python" / "python.exe").unlink()
    assert runtime._from_installed_app(core) is None


def test_installed_taskjob_command_and_connect_entry(tmp_path, monkeypatch):
    res, core = _installed_tree(tmp_path)
    rt = runtime._from_installed_app(core)
    monkeypatch.setattr(runtime, "locate", lambda: rt)
    exe, args, cwd = taskjob.command(tmp_path / "d")
    assert exe == str(res / "python" / "pythonw.exe") and cwd == str(core) and "-m pfa.collector" in args
    e = connect.server_entry(restricted=True)
    assert e["command"] == str(res / "python" / "python.exe") and e["env"]["PYTHONPATH"] == str(core)
    assert str(res / "python" / "pythonw.exe") in taskjob.build_xml("08:00", tmp_path / "d")


def test_installed_open_settings_runs_installed_exe(tmp_path, monkeypatch):
    res, core = _installed_tree(tmp_path)
    monkeypatch.setattr(runtime, "locate", lambda: runtime._from_installed_app(core))
    seen = {}
    monkeypatch.setattr(mcfg.subprocess, "Popen", lambda argv, **kw: seen.update(argv=argv, cwd=kw.get("cwd")))
    mcfg.launch_pfa_window("ai", tmp_path / "pfa")
    assert seen["argv"] == [str(res.parent / "PFA.exe"), "--open=ai"] and seen["cwd"] == str(res.parent)
    (res.parent / "PFA.exe").unlink()
    monkeypatch.setattr(runtime, "locate", lambda: runtime._from_installed_app(core))
    with pytest.raises(FileNotFoundError):
        mcfg.launch_pfa_window("ai", tmp_path / "pfa")


# ───────────────────────── 8. 예약 작업 폴더 정하기(set_task_folder, connect.choose_task_folder) ─────────────────────────
@pytest.fixture()
def fake_home(tmp_path, monkeypatch):
    """홈 폴더를 가짜 경로로 바꾼다(실제 홈·~/.claude 에는 아무것도 쓰지 않는다)."""
    h = tmp_path / "fakehome"
    (h / ".claude").mkdir(parents=True)
    monkeypatch.setattr(connect, "user_home", lambda: h)
    return h


def _tree(folder: Path) -> list[str]:
    return sorted(str(p.relative_to(folder)).replace("\\", "/") for p in folder.rglob("*"))


def _saved_folder(d: Path):
    with M.open_ro(d) as st:
        return st.get(connect.TASK_FOLDER_KEY)


def test_set_task_folder_success_gives_scheduled_task_and_notice(tmp_path, fake_home):
    d = M.make_data_dir(tmp_path / "pfa")
    work = tmp_path / "work"
    work.mkdir()
    s = M.Session(d)
    r = s.ok("set_task_folder", path=str(work))
    assert r["changed"] is True and r["folder"] == setup._home_masked(work) and r["folder_state"] == "ok" and r["previous_folder"] is None and r["change_id"]
    assert _tree(work) == [".claude", ".claude/settings.json", ".mcp.json"] and connect.task_folder_ready(work)
    assert _saved_folder(d) == str(work)
    t = r["scheduled_task"]                       # 이 응답만으로 곧바로 예약 작업을 만들 수 있어야 한다
    assert t["folder"] == r["folder"] and t["folder_ready"] is True and t["repeat"] == "매일" and len(t["time_local"]) == 5
    assert t["instructions"] == setup.DAILY_PROMPT and "이 컴퓨터에서만" in t["must_be_local"]
    for needle in ("8개", "막힌다", "확인하려 하지 말고", "PFA 창"):
        assert needle in r["notice"], needle
    assert r["scheduled_task"] == s.ok("get_setup_status")["scheduled_task"]
    ch = s.cfg.changes.read()
    assert [c["tool"] for c in ch] == ["set_task_folder"] and ch[0]["after"] == {"folder": str(work)}
    # 같은 값으로 다시 불러도 안전하다(멱등): 같은 결과, 변경 기록은 늘지 않는다
    again = s.ok("set_task_folder", path=str(work))
    assert again["changed"] is False and again["folder_state"] == "ok" and "change_id" not in again and len(s.cfg.changes.read()) == 1
    assert _tree(work) == [".claude", ".claude/settings.json", ".mcp.json"]
    _, err, _ = s.call("undo_change", change_id=r["change_id"])      # 되돌리기는 지원하지 않는다
    assert err and _saved_folder(d) == str(work)


def test_set_task_folder_is_not_in_restricted_mode(tmp_path, fake_home):
    d = M.make_data_dir(tmp_path / "pfa")
    work = tmp_path / "work"
    work.mkdir()
    _, err, text = M.Session(d, restricted=True).call("set_task_folder", path=str(work))
    assert err and "Unknown tool" in text and not (work / ".mcp.json").exists()


def test_set_task_folder_always_refuses_home_ancestors_and_dot_claude(tmp_path, fake_home):
    d = M.make_data_dir(tmp_path / "pfa")
    s = M.Session(d)
    inside = fake_home / ".claude" / "projects"
    inside.mkdir()
    bad = {"홈 폴더": fake_home, "홈의 위": fake_home.parent, "드라이브 루트": Path(fake_home.anchor), ".claude": fake_home / ".claude", ".claude 안": inside}
    for label, p in bad.items():
        for allow in (False, True):                               # allow_nonempty 로도 못 넘는다
            _, err, text = s.call("set_task_folder", path=str(p), allow_nonempty=allow)
            assert err and ("home" in text or "claude_home" in text), (label, text)
    assert sorted(x.name for x in fake_home.iterdir()) == [".claude"] and list((fake_home / ".claude").iterdir()) == [inside]
    assert _tree(inside) == [] and _saved_folder(d) is None and not (fake_home.parent / ".mcp.json").exists()
    # 홈 안의 보통 폴더는 된다
    ok = fake_home / "Desktop" / "PFA test"
    ok.mkdir(parents=True)
    assert s.ok("set_task_folder", path=str(ok))["folder_state"] == "ok"
    # 같은 규칙이 write_task_folder 에도 있다(명령줄·앱 모두)
    with pytest.raises(connect.ConnectError) as e:
        connect.write_task_folder(fake_home, overwrite=True)
    assert e.value.code == "home" and not (fake_home / ".mcp.json").exists()


def test_set_task_folder_other_refusals_write_nothing(tmp_path, fake_home):
    d = M.make_data_dir(tmp_path / "pfa")
    s = M.Session(d)
    foreign = tmp_path / "foreign"
    (foreign / ".claude").mkdir(parents=True)
    (foreign / ".claude" / "settings.json").write_text('{"permissions": {"allow": ["Bash"]}}', encoding="utf-8")
    for label, p, code in (("상대 경로", "relative/folder", "bad_path"), ("없는 폴더", str(tmp_path / "nope"), "missing_folder"),
                           ("데이터 폴더", str(d), "data_dir"), ("데이터 폴더 안", str(d / "sub"), "data_dir"), ("foreign", str(foreign), "foreign")):
        _, err, text = s.call("set_task_folder", path=p)
        assert err and code in text, (label, text)
    assert not (tmp_path / "nope").exists() and not (d / "sub").exists() and not (d / ".mcp.json").exists()
    assert _tree(foreign) == [".claude", ".claude/settings.json"] and _saved_folder(d) is None
    # foreign 은 비어 있지 않음보다 먼저 거절한다(allow_nonempty 로도 못 넘는다)
    _, err, text = s.call("set_task_folder", path=str(foreign), allow_nonempty=True)
    assert err and "foreign" in text and s.cfg.changes.read() == []


def test_set_task_folder_nonempty_is_a_refusal_result_until_allowed(tmp_path, fake_home):
    d = M.make_data_dir(tmp_path / "pfa")
    s = M.Session(d)
    work = tmp_path / "project"
    (work / "src").mkdir(parents=True)
    (work / "notes.txt").write_text("x", encoding="utf-8")
    r = s.ok("set_task_folder", path=str(work))                    # 오류가 아니라 읽고 사용자에게 물을 수 있는 응답
    assert r["changed"] is False and r["refused"] is True and r["reason"] == "not_empty" and sorted(r["contents"]) == ["notes.txt", "src"]
    for needle in ("8개", "읽기·명령 실행을 못", "빈 폴더를 새로 만들어", "PFA 설정해 줘", "allow_nonempty=true"):
        assert needle in r["message"], needle
    assert _tree(work) == ["notes.txt", "src"] and _saved_folder(d) is None and s.cfg.changes.read() == []
    r2 = s.ok("set_task_folder", path=str(work), allow_nonempty=True)
    assert r2["changed"] is True and r2["folder_state"] == "ok" and _saved_folder(d) == str(work)
    assert _tree(work) == [".claude", ".claude/settings.json", ".mcp.json", "notes.txt", "src"]
    # 이미 정한 폴더를 다시 불러도 비어 있지 않다고 다시 거절하지 않는다(멱등)
    assert s.ok("set_task_folder", path=str(work))["changed"] is False
    # PFA 가 쓴 두 파일과 그것만 든 .claude 만 있는 폴더는 비어 있는 것으로 본다. .claude 안에 다른 것이 있으면 아니다
    mine = tmp_path / "mine"
    mine.mkdir()
    connect.write_task_folder(mine)
    assert s.ok("set_task_folder", path=str(mine))["folder_state"] == "ok"
    other = tmp_path / "other"
    (other / ".claude").mkdir(parents=True)
    (other / ".claude" / "settings.local.json").write_text("{}", encoding="utf-8")
    r3 = s.ok("set_task_folder", path=str(other))
    assert r3["refused"] is True and r3["contents"] == [".claude/settings.local.json"] and not (other / ".mcp.json").exists()


def test_set_task_folder_cleans_only_pfa_files_of_the_previous_folder(tmp_path, fake_home):
    d = M.make_data_dir(tmp_path / "pfa")
    s = M.Session(d)
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    (a / "keep.txt").write_text("x", encoding="utf-8")
    s.ok("set_task_folder", path=str(a), allow_nonempty=True)
    r = s.ok("set_task_folder", path=str(b))
    assert r["previous_folder"] == setup._home_masked(a) and r["removed_from_previous"] == 2 and _saved_folder(d) == str(b)
    assert _tree(a) == ["keep.txt"] and _tree(b) == [".claude", ".claude/settings.json", ".mcp.json"]
    # 앞 폴더에 사용자가 넣은 자기 설정이 있으면 지우지 않는다
    mine = '{"mcpServers": {"mine": {}}}'
    (b / ".mcp.json").write_text(mine, encoding="utf-8")
    c = tmp_path / "c"
    c.mkdir()
    r = s.ok("set_task_folder", path=str(c))
    assert r["removed_from_previous"] == 1 and (b / ".mcp.json").read_text(encoding="utf-8") == mine and not (b / ".claude").exists()


def test_choose_task_folder_function_directly(tmp_path, fake_home):
    class Mem:
        def __init__(self): self.v = {}
        def get(self, k, default=None): return self.v.get(k, default)
        def put(self, k, v): self.v[k] = v
    st = Mem()
    w = tmp_path / "w"
    w.mkdir()
    (w / "x.txt").write_text("x", encoding="utf-8")
    with pytest.raises(connect.ConnectError) as e:
        connect.choose_task_folder(st, w, data_dir=tmp_path / "pfa-data", allow_nonempty=False)
    assert e.value.code == "not_empty" and st.v == {}
    r = connect.choose_task_folder(st, str(w), data_dir=tmp_path / "pfa-data")
    assert st.v == {connect.TASK_FOLDER_KEY: str(w)} and r["previous"] is None and r["removed"] == [] and len(r["files"]) == 2
    for bad, code in (("", "bad_path"), (fake_home, "home"), (tmp_path / "zz", "missing_folder")):
        with pytest.raises(connect.ConnectError) as e:
            connect.choose_task_folder(st, bad, data_dir=tmp_path / "pfa-data")
        assert e.value.code == code
