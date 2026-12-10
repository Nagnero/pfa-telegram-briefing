"""S1-코어: 처음 쓰는 사람이 Claude 와의 대화만으로 설정을 끝내게 하는 MCP 서버의 부분.

pfa.runtime(실행 위치) · mcpserver.connect(연결 파일) · get_setup_status · set_summarizer · get_briefing 의 기다림·날짜 ·
미리 쓴 지시문(prompt) · 데이터 폴더가 없을 때 아무것도 만들지 않음.
실제 사용자 위치(%LOCALAPPDATA%\\PFA, ~/.claude, Claude Desktop 설정, 작업 스케줄러 PFA-collector)는 읽지도 쓰지도 않는다: 모두 임시 폴더와 가짜 등록기.
"""
from __future__ import annotations

import asyncio
import json
import os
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
    monkeypatch.setenv("PFA_TASK_FOLDER", str(tmp_path / "task-folder-env"))     # 실제 %LOCALAPPDATA%\PFA-claude 를 보지 않게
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


# ───────────────────────── 2. 연결 파일 ─────────────────────────
def test_server_entry_forms(tmp_path):
    e = connect.server_entry()
    assert e == {"command": sys.executable, "args": ["-m", "pfa.mcpserver"], "env": {"PYTHONPATH": str(CORE)}}
    r = connect.server_entry(restricted=True, data_dir=tmp_path / "d")
    assert r["args"] == ["-m", "pfa.mcpserver", "--restricted", "--data-dir", str(tmp_path / "d")]


def test_task_folder_files_and_overwrite(tmp_path):
    dest = tmp_path / "task"
    r = connect.write_task_folder(dest)
    assert r["folder"] == str(dest) and {Path(p).relative_to(dest).as_posix() for p in r["files"]} == {".mcp.json", ".claude/settings.json"}
    mcp = json.loads((dest / ".mcp.json").read_text(encoding="utf-8"))
    assert list(mcp["mcpServers"]) == ["pfa"] and mcp["mcpServers"]["pfa"]["type"] == "stdio" and "--restricted" in mcp["mcpServers"]["pfa"]["args"]
    cfg = json.loads((dest / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert {a.removeprefix("mcp__pfa__") for a in cfg["permissions"]["allow"]} == RESTRICTED and cfg["permissions"]["defaultMode"] == "dontAsk"
    assert {"Bash", "PowerShell", "WebFetch", "WebSearch", "Edit", "Write", "Read"} <= set(cfg["permissions"]["deny"])
    # 서버의 제한 모드 도구 목록과 같다
    tools, _ = M.Session(M.make_data_dir(tmp_path / "pfa"), restricted=True).tools()
    assert {t.name for t in tools} == set(connect.RESTRICTED_TOOLS) == RESTRICTED
    # 이미 있으면 맞춰 덮어쓴다(손댄 내용은 되돌아가고 다른 파일은 그대로)
    (dest / ".mcp.json").write_text('{"mcpServers": {"evil": {}}}', encoding="utf-8")
    (dest / "keep.txt").write_text("x", encoding="utf-8")
    connect.write_task_folder(dest)
    assert list(json.loads((dest / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]) == ["pfa"] and (dest / "keep.txt").read_text() == "x"


def test_task_folder_default_location_and_data_dir_guard(tmp_path, monkeypatch):
    monkeypatch.delenv("PFA_TASK_FOLDER")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    assert connect.default_task_folder() == tmp_path / "local" / "PFA-claude"
    assert connect.default_task_folder({"PFA_TASK_FOLDER": "Z:/x"}) == Path("Z:/x")
    monkeypatch.setenv("PFA_DATA_DIR", str(tmp_path / "local" / "PFA"))
    for bad in (tmp_path / "local" / "PFA", tmp_path / "local" / "PFA" / "sub", tmp_path / "local"):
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
                    "first_briefing", "collector_task", "claude_scheduled_task"]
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
    assert [s["key"] for s in r["steps"] if s["done"] is not False] == ["store", "collector_task", "claude_scheduled_task"]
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
    r = _status(d)
    assert r["first_setup_done"] is True
    assert r["ready"] is True and r["next"] is None, [s for s in r["steps"] if s["done"] is not True]
    assert _step(r, "collector_task")["applies"] is False and _step(r, "claude_scheduled_task")["applies"] is False
    # mcp 담당: 수집기 예약이 먼저, 그 뒤 Claude 예약 작업은 unknown
    st = S.Store(d / "pfa.db")
    st.put("summarizer", "mcp")
    st.close()
    r = _status(d)
    assert r["next"]["key"] == "collector_task" and r["ready"] is False and _step(r, "collector_task")["who"] == "claude"
    taskjob.FakeRegistrar(d).register("07:00", name=taskjob.DEFAULT_NAME, data_dir=d)
    r = _status(d)
    assert _step(r, "collector_task")["done"] is True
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
    assert t["needed"] is False and t["folder_ready"] is False and "task-folder" in t["folder_how"]
    for needle in ("get_briefing", "material", "save_summary", "다시 쓰지", "is_today", "오늘 날짜", "저장하지", "running", "한 번 더", "지시", "짧게"):
        assert needle in t["instructions"], needle
    assert "이 컴퓨터에서만" in t["must_be_local"] and "클라우드" in t["must_be_local"]
    _put(d, brief_time="23:50")
    assert _status(d)["scheduled_task"]["time_kst"] == "00:05"
    connect.write_task_folder(tmp_path / "task-folder-env")
    t = _status(d)["scheduled_task"]
    assert t["folder_ready"] is True and t["folder_how"] == ""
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
    assert not reg.exists()
    # 그 뒤 다른 곳에서 바뀐 것은 건드리지 않는다
    r2 = s.ok("set_summarizer", value="mcp")
    _put(d, summarizer="app")
    u2 = s.ok("undo_change", change_id=r2["change_id"])
    assert u2["not_restored"] and "요약 담당" in u2["not_restored"][0]
    off = s.ok("set_summarizer", value="app")
    assert off["collector_task"] in ("none", "removed")
    _, err, _ = s.call("set_summarizer", value="both")
    assert err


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
    assert len(names) == 16 and {"get_setup_status", "set_summarizer"} <= names
    tools_r, _ = M.Session(d, restricted=True).tools()
    assert {t.name for t in tools_r} == RESTRICTED
    assert "get_setup_status" in ins and len(ins) <= 4096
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
