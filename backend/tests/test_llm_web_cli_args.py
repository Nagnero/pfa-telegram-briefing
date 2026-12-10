"""I4: 웹 검색 플래그 조립(다른 도구가 열리지 않음), 웹 출처 검사, 관심 지도 이행, 기존 v1 저장소 이행.
진짜 CLI 는 부르지 않는다(인자 목록만 본다).
"""
import importlib
import json
import sqlite3
import sys
import uuid
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND.parent / "core"))

FILE_SHELL_TOOLS = ("Bash", "PowerShell", "Read", "Edit", "Write", "Glob", "Grep", "NotebookEdit", "Task", "Agent")


@pytest.fixture()
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("PFA_KEYRING_SERVICE", f"PFA-test-{uuid.uuid4().hex[:8]}")
    monkeypatch.setenv("PFA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PFA_INTERESTS_PATH", str(tmp_path / "interests.yaml"))
    monkeypatch.setenv("PFA_NO_BROWSER", "1")
    import server as srv
    return importlib.reload(srv)


def _opt(cmd, name):
    i = cmd.index(name)
    return cmd[i + 1]


def test_claude_web_opens_only_web_tools(server):
    cmd = server.cli_command("claude", "claude.exe", "sonnet", schema={"type": "object"}, web=True)
    # 웹 질문도 검색만: 임의 주소를 여는 WebFetch 는 닫는다(개인 정보가 바깥 주소로 나가는 길)
    assert _opt(cmd, "--tools") == "WebSearch"
    assert _opt(cmd, "--allowedTools") == "WebSearch"
    assert "--safe-mode" in cmd  # 사용자 홈 쪽 CLAUDE.md·스킬·훅을 읽지 않는다
    assert _opt(cmd, "--disallowedTools") == "mcp__*" and "--strict-mcp-config" in cmd
    assert _opt(cmd, "--permission-mode") == "dontAsk"
    assert not any(t in a for a in cmd for t in FILE_SHELL_TOOLS)  # 파일·셸 도구 이름이 어느 인자에도 없다
    assert "--dangerously-skip-permissions" not in cmd and "--allow-dangerously-skip-permissions" not in cmd
    assert cmd.count("--tools") == 1 and cmd.count("--allowedTools") == 1
    assert json.loads(_opt(cmd, "--json-schema")) == {"type": "object"}


def test_claude_without_web_has_no_tools(server):
    cmd = server.cli_command("claude", "claude.exe", "sonnet", web=False)
    assert _opt(cmd, "--tools") == "" and "--allowedTools" not in cmd
    assert "WebSearch" not in " ".join(cmd) and "--strict-mcp-config" in cmd and _opt(cmd, "--permission-mode") == "dontAsk"


FEATURES = """apps                                 stable             true
auth_elicitation                     stable             true
browser_use                          stable             true
collaboration_modes                  removed            true
computer_use                         stable             true
enable_request_compression           stable             true
memories                             experimental       false
multi_agent                          stable             true
secret_auth_storage                  stable             true
shell_tool                           stable             true
"""


def test_codex_web_flag_and_no_shell(server, tmp_path, monkeypatch):
    calls = []

    def fake_run_cli(args, timeout, stdin=None):
        calls.append(args)
        return server.subprocess.CompletedProcess(args, 0, FEATURES, "")
    monkeypatch.setattr(server, "run_cli", fake_run_cli)
    server._CODEX_FEATURES.clear()
    web = server.cli_command("codex", "codex.exe", "gpt-x", web=True, last_msg=tmp_path / "o.txt", schema_file=tmp_path / "s.json")
    off = server.cli_command("codex", "codex.exe", "gpt-x", web=False, last_msg=tmp_path / "o.txt")
    assert calls == [["codex.exe", "features", "list"]]  # 설치본마다 한 번만 읽는다
    for cmd in (web, off):
        disabled = [cmd[i + 1] for i, a in enumerate(cmd) if a == "--disable"]
        # 기본으로 켜진 도구 기능은 모두 끈다. 로그인·전송에 필요한 것, 이미 없어진 것, 꺼진 것은 건드리지 않는다
        assert disabled == ["apps", "browser_use", "computer_use", "multi_agent", "shell_tool"]
        assert "--ignore-rules" in cmd and _opt(cmd, "-c") is not None and "mcp_servers={}" in cmd
        assert _opt(cmd, "--sandbox") == "read-only"
        assert "--dangerously-bypass-approvals-and-sandbox" not in cmd and "--search" not in cmd
        assert "--ignore-user-config" in cmd and cmd[-1] == "-"
    assert 'web_search="live"' in web and 'web_search="disabled"' not in web
    assert 'web_search="disabled"' in off and 'web_search="live"' not in off
    assert _opt(web, "--output-schema") == str(tmp_path / "s.json")


def test_ollama_web_refused_without_running(server, monkeypatch):
    with pytest.raises(ValueError):
        server.cli_command("ollama", "ollama.exe", "llama3", web=True)
    monkeypatch.setattr(server, "find_exe", lambda pid: "ollama.exe")
    monkeypatch.setattr(server, "run_cli", lambda *a, **k: pytest.fail("실행하면 안 된다"))
    r = server.llm_call("ollama", "llama3", "질문", 10, web=True)
    assert r["ok"] is False and "웹 검색" in r["error"]


def test_llm_call_uses_web_command_and_stdin(server, monkeypatch):
    seen = {}

    class P:
        returncode = 0
        stdout = json.dumps({"result": "", "structured_output": {"found": True, "parts": []}})
        stderr = ""

    def run(cmd, timeout, stdin=None):
        seen.update(cmd=cmd, timeout=timeout, stdin=stdin)
        return P()
    monkeypatch.setattr(server, "find_exe", lambda pid: "claude.exe")
    monkeypatch.setattr(server, "run_cli", run)
    r = server.llm_call("claude", "sonnet", "프롬프트", 420, schema={"type": "object"}, web=True)
    assert r["ok"] and r["json"] == {"found": True, "parts": []}
    assert seen["stdin"] == "프롬프트" and seen["timeout"] == 420 and "프롬프트" not in seen["cmd"]
    assert _opt(seen["cmd"], "--tools") == "WebSearch"


def test_llm_caller_passes_web_to_fake(server, monkeypatch):
    monkeypatch.setattr(server, "FAKE_LLM", "1")
    monkeypatch.setattr(server, "_FAKE", None)
    server.llm_caller("claude", "sonnet", '<doc id="m1" channel="A" time="x">\n글\n</doc>', 10, None, web=True)
    assert server._FAKE.calls[-1]["web"] is True


def test_interest_values_migrate_once_with_backup(server, tmp_path):
    f = tmp_path / "interests.yaml"
    f.write_text("sectors:\n  - 이차전지\n  - 반도체\n  - 우주항공\nmacro:\n  - 미국 금리\n  - 원달러 환율\n"
                 "stocks:\n  - 삼전\nholdings: []\nbriefing_items: 8\n", encoding="utf-8")
    assert server.migrate_interest_values() is True
    got = server.load_interests()
    assert got["sectors"] == ["2차전지", "반도체", "우주항공"]  # 목록에 없는 것은 직접 추가 항목으로 남는다
    # 예전 '미국 금리'는 기준금리와 국채 10년 둘로 나눠 옮긴다(금융 검토: 범위가 섞인 선택지)
    assert got["macro"] == ["미국 기준금리", "미 국채 10년", "원/달러"] and got["stocks"] == ["삼성전자"] and got["briefing_items"] == 8
    assert (tmp_path / "interests.yaml.bak").read_text(encoding="utf-8").count("이차전지") == 1
    assert server.migrate_interest_values() is False  # 두 번 옮기지 않는다


def _make_v1_db(path: Path) -> None:
    from pfa import store as S
    db = sqlite3.connect(str(path))
    db.executescript("BEGIN;\n" + S.V1 + "\nPRAGMA user_version = 1;\nCOMMIT;")
    db.execute("INSERT INTO channels(id, title, selected) VALUES(7001, '여의도 아침노트', 1)")
    db.execute("INSERT INTO messages(channel_id, msg_id, date, body) VALUES(7001, 5, '2026-12-01T00:00:00+00:00', '한빛전자 공급계약')")
    db.execute("INSERT INTO entities(kind, name, level, aliases) VALUES('sector', '반도체', 'sector', '[\"메모리\"]')")
    db.execute("INSERT INTO runs(trigger, status, window_end) VALUES('first', 'ready', '2026-12-02T00:00:00+00:00')")
    db.execute("INSERT INTO threads(run_id, created_at) VALUES(1, 'x')")
    db.execute("INSERT INTO chat_messages(thread_id, role, text, status, created_at) VALUES(1, 'user', '질문', 'done', 'x')")
    db.execute("INSERT INTO llm_calls(task, ok) VALUES('chat', 1)")
    db.commit()
    db.close()


def test_existing_v1_store_opens_and_migrates_with_backup(tmp_path):
    from pfa import store as S
    p = tmp_path / "pfa.db"
    _make_v1_db(p)
    st = S.Store(p)
    assert st.version() == S.SCHEMA_VERSION
    assert st.one("SELECT COUNT(*) FROM messages")[0] == 1 and st.one("SELECT title FROM channels")[0] == "여의도 아침노트"
    assert st.one("SELECT exclude FROM entities")[0] == "[]" and st.one("SELECT web FROM chat_messages")[0] == 0
    assert st.one("SELECT web FROM llm_calls")[0] == 0
    st.x("INSERT INTO chat_web_sources(chat_message_id, part, ord, url) VALUES(1, 0, 0, 'https://a.example/x')")
    st.close()
    bak = sqlite3.connect(str(tmp_path / "pfa.v1.bak"))
    assert bak.execute("PRAGMA user_version").fetchone()[0] == 1
    assert bak.execute("SELECT body FROM messages").fetchone()[0] == "한빛전자 공급계약"
    bak.close()
    assert S.Store(p).version() == S.SCHEMA_VERSION  # 다시 열어도 그대로


def test_v1_store_through_server_keeps_briefings(tmp_path, monkeypatch):
    """사용자 데이터 폴더에 v1 pfa.db 가 있는 채로 새 버전을 켜면 그대로 열리고 지난 브리핑 목록이 남는다."""
    data = tmp_path / "data"
    data.mkdir()
    _make_v1_db(data / "pfa.db")
    monkeypatch.setenv("PFA_KEYRING_SERVICE", f"PFA-test-{uuid.uuid4().hex[:8]}")
    monkeypatch.setenv("PFA_DATA_DIR", str(data))
    monkeypatch.setenv("PFA_INTERESTS_PATH", str(tmp_path / "interests.yaml"))
    import server as srv
    srv = importlib.reload(srv)
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        b = c.get("/api/briefings").json()
        assert [r["id"] for r in b["runs"]] == [1] and b["pending"] == {"messages": 0, "since": "2026-12-02T00:00:00+00:00"}
        assert c.get("/api/diagnostics").json()["messages"] == 1
    assert (data / "pfa.v1.bak").exists()
