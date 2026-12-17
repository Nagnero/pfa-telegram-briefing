"""설정 마법사 서버 스모크 테스트. 실제 PFA keyring 항목·세션·interests.yaml 은 건드리지 않는다.

실행: conda run -n pfa python -m pytest backend/tests -q
"""
import importlib
import json
import os
import sys
import uuid
from pathlib import Path

import keyring
import pytest

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture()
def srv(tmp_path, monkeypatch):
    service = f"PFA-test-{uuid.uuid4().hex[:8]}"
    monkeypatch.setenv("PFA_KEYRING_SERVICE", service)
    monkeypatch.setenv("PFA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PFA_INTERESTS_PATH", str(tmp_path / "interests.yaml"))
    monkeypatch.setenv("PFA_NO_BROWSER", "1")
    sys.path.insert(0, str(BACKEND))
    import server
    server = importlib.reload(server)
    assert server.SERVICE == service
    from fastapi.testclient import TestClient
    with TestClient(server.app) as client:
        yield server, client
    for name in ("tg_api_id", "tg_api_hash"):
        try:
            keyring.delete_password(service, name)
        except keyring.errors.PasswordDeleteError:
            pass


def test_state_initial(srv):
    _, c = srv
    s = c.get("/api/state").json()
    assert s == {"has_keys": False, "logged_in": False, "me": None, "channels_selected": 0, "telegram": "none",
                 "onboarded": False, "interests_saved": False, "collect": "idle", "review_pending": False}


@pytest.mark.parametrize("body,field", [
    ({"api_id": "12a45", "api_hash": "0" * 32}, "api_id"),
    ({"api_id": "123", "api_hash": "abc"}, "api_hash"),
    ({"api_id": "123", "api_hash": "g" * 32}, "api_hash"),
    ({"api_id": "", "api_hash": ""}, "api_id"),
])
def test_keys_invalid(srv, body, field):
    _, c = srv
    r = c.post("/api/keys", json=body)
    assert r.status_code == 400
    assert field in r.json()["fields"]
    assert any("가" <= ch <= "힣" for ch in r.json()["error"])  # 한글 문장


def test_keys_roundtrip(srv):
    server, c = srv
    r = c.post("/api/keys", json={"api_id": " 12345678 ", "api_hash": "ABCDEF0123456789abcdef0123456789"})
    assert r.json() == {"ok": True}
    assert keyring.get_password(server.SERVICE, "tg_api_hash") == "abcdef0123456789abcdef0123456789"
    assert c.get("/api/state").json()["has_keys"] is True
    assert c.delete("/api/keys").json() == {"ok": True}
    assert keyring.get_password(server.SERVICE, "tg_api_id") is None
    assert c.get("/api/state").json()["has_keys"] is False


def test_interests_roundtrip(srv):
    server, c = srv
    assert c.get("/api/interests").json() == {"macro": [], "sectors": [], "stocks": [], "briefing_items": 10}
    body = {"macro": ["미국 금리", " ", "미국 금리"], "sectors": "반도체, 2차전지", "stocks": [],
            "holdings": ["SK하이닉스"], "briefing_items": 7}  # 옛 화면이 보내는 holdings 는 stocks 로 합친다
    saved = c.post("/api/interests", json=body).json()
    got = c.get("/api/interests").json()

    assert got == saved["interests"] == {"macro": ["미국 기준금리", "미 국채 10년"], "sectors": ["반도체", "2차전지"],
                                         "stocks": ["SK하이닉스"], "briefing_items": 7}
    assert "holdings" not in server.INTERESTS_FILE.read_text(encoding="utf-8")

    saved = c.post("/api/interests", json={**got, "stocks": ["삼전", "삼성전자"], "sectors": ["이차전지", "우주항공"]}).json()
    assert saved["interests"]["stocks"] == ["삼성전자"] and saved["interests"]["sectors"] == ["2차전지", "우주항공"]
    opts = c.get("/api/interests/options").json()
    assert [g["group"] for g in opts["sectors"]][:3] == ["정보기술", "모빌리티", "산업재"]
    assert 20 <= sum(len(g["options"]) for g in opts["sectors"]) <= 30 and any("원/달러" in g["options"] for g in opts["macro"])
    assert c.get("/api/state").json()["interests_saved"] is True
    assert c.post("/api/interests", json={"briefing_items": 0}).status_code == 400


def test_needs_keys_and_login(srv):
    _, c = srv
    r = c.post("/api/login/qr/start")
    assert r.status_code == 400 and "API 키" in r.json()["error"]
    assert c.get("/api/channels").status_code == 400
    assert c.post("/api/collect/start").status_code == 400
    assert c.post("/api/briefings/run").status_code == 400
    assert c.post("/api/login/phone/start", json={"phone": "12"}).status_code == 400


def test_phone_normalize_reused(srv):
    server, _ = srv
    assert server.normalize_phone("010-1234-5678") == "+821012345678"


def test_cross_origin_blocked(srv):
    _, c = srv
    r = c.post("/api/interests", json={}, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    r = c.get("/api/state", headers={"Host": "evil.example:8765"})
    assert r.status_code == 403


def test_static_and_404(srv):
    _, c = srv
    assert c.get("/").status_code == 200

    for p in ("/assets/../../../backend/server.py", "/assets/%2e%2e/%2e%2e/%2e%2e/backend/server.py",
              "/fonts/nope.woff2", "/static/app.js"):
        assert c.get(p).status_code == 404, p
    assert "error" in c.get("/api/nope").json()


# ───────── 5. AI 구독 연결 (v2) ─────────
def test_mask_email(srv):
    server, _ = srv
    assert server.mask_email("abcdef@naver.com") == "a***@naver.com"
    assert server.mask_email(None) is None


def test_ai_account_is_pc_login_except_in_tests(srv, monkeypatch, tmp_path):
    """보통은 PC 의 로그인을 그대로 쓴다(전용 폴더 없음). 시험(PFA_TEST_RUN=1)과 PFA_AI_HOME 을 준 경우만 전용 계정 폴더다."""
    server, c = srv
    assert server.OWN_LOGIN is True and server.AI_HOME == server.DATA_DIR / "ai"          # 이 시험 자체는 전용 폴더(실제 로그인을 건드리지 않는다)
    monkeypatch.delenv("PFA_AI_HOME", raising=False)
    monkeypatch.delenv("PFA_TEST_RUN")
    assert server._own_ai_home() is None
    monkeypatch.setenv("PFA_AI_HOME", str(tmp_path / "own"))
    assert server._own_ai_home() == tmp_path / "own"


def test_pc_login_mode_borrows_login_and_never_logs_out(srv, monkeypatch):
    """PC 로그인 방식: 계정 폴더를 덮어쓰지 않고(사용자가 정해 둔 값 그대로), 전용 폴더를 만들지 않으며, 로그아웃은 거절한다. 키·에이전트 변수는 그대로 뺀다."""
    server, c = srv
    for name in ("CLAUDE_HOME", "CODEX_HOME", "AI_HOME"):
        monkeypatch.setattr(server, name, None)
    monkeypatch.setattr(server, "OWN_LOGIN", False)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setenv("CODEX_HOME", r"D:\my-codex")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("ORCA_USER_DATA_PATH", "x")
    env = server.cli_env()
    assert "CLAUDE_CONFIG_DIR" not in env and env["CODEX_HOME"] == r"D:\my-codex"
    assert "ANTHROPIC_API_KEY" not in env and "ORCA_USER_DATA_PATH" not in env
    assert server.install_env() == env
    server.ensure_ai_homes()
    assert server.LLM_WORKDIR.is_dir() and not (server.DATA_DIR / "ai").exists()
    # 상태: PC 로그인 표시. 로그아웃은 CLI 를 부르기 전에 거절한다
    monkeypatch.setattr(server, "find_exe", lambda pid: None)
    assert server.provider_status("claude")["pc_login"] is True and server.provider_status("ollama")["pc_login"] is False
    called = []
    monkeypatch.setattr(server, "run_cli", lambda *a, **k: called.append(a))
    r = c.post("/api/llm/claude/logout")
    assert r.status_code == 400 and r.json()["error"] == "PC 로그인은 PFA 에서 풀지 않음" and called == []


def test_llm_results_belong_to_one_login(srv, monkeypatch):
    """연결 시험·호출 결과에는 어느 로그인으로 낸 것인지(login) 붙고, 다른 로그인의 결과(갈래가 없는 12-11 이전 판의 결과 포함)는 읽지 않는다."""
    server, _ = srv
    assert server.login_mode() == "own"                                  # 시험은 전용 계정 폴더
    server.LLM_TESTS_FILE.write_text(json.dumps({"claude": {"ok": True}, "codex": {"ok": True, "login": "pc"},
                                                 "ollama": {"ok": True, "login": "own"}}), encoding="utf-8")
    assert list(server.load_llm_tests()) == ["ollama"]
    monkeypatch.setattr(server, "OWN_LOGIN", False)
    assert server.login_mode() == "pc" and list(server.load_llm_tests()) == ["codex"]
    server.note_llm_result("claude", "m", {"ok": True, "seconds": 1.0})
    saved = json.loads(server.LLM_TESTS_FILE.read_text(encoding="utf-8"))
    assert saved["claude"]["login"] == "pc" and saved["claude"]["ok"] is True


def test_cli_env_uses_pfa_account_dirs(srv, monkeypatch):
    """전용 계정 폴더를 쓸 때(시험·PFA_AI_HOME): claude·codex 는 그 폴더로 돈다. 사용자·Orca 가 정한 폴더와 키 변수는 넘기지 않는다."""
    server, _ = srv
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "x")
    monkeypatch.setenv("ORCA_USER_DATA_PATH", r"C:\Users\u\AppData\Roaming\orca")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", r"D:\my-claude")
    monkeypatch.setenv("CODEX_HOME", r"D:\my-codex")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    env = server.cli_env()
    for k in ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "ORCA_USER_DATA_PATH", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        assert k not in env
    data = Path(os.environ["PFA_DATA_DIR"])
    assert env["CLAUDE_CONFIG_DIR"] == str(data / "ai" / "claude")
    assert env["CODEX_HOME"] == str(data / "ai" / "codex")
    assert "PATH" in env or "Path" in env


def test_run_cli_creates_homes_and_codex_file_store(srv, monkeypatch):
    server, _ = srv
    seen = {}

    class FakePopen:
        def __init__(self, args, **kw):
            seen.update(kw)
            self.returncode = 0

        def communicate(self, input=None, timeout=None):
            return "", ""

    monkeypatch.setattr(server.subprocess, "Popen", FakePopen)
    server.run_cli(["x", "--version"], timeout=5)
    assert server.CLAUDE_HOME.is_dir() and server.CODEX_HOME.is_dir()
    assert (server.CODEX_HOME / "config.toml").read_text(encoding="utf-8") == server.CODEX_CONFIG
    assert seen["env"]["CODEX_HOME"] == str(server.CODEX_HOME) and seen["cwd"] == str(server.LLM_WORKDIR)
    if os.name == "nt":
        assert seen["creationflags"] & server.subprocess.CREATE_NO_WINDOW


@pytest.mark.parametrize("pid", ["claude", "codex"])
def test_real_cli_sees_no_global_login(srv, pid):
    """이 PC에 설치된 진짜 CLI로 상태만 조회한다. 전용 폴더가 비어 있으니 전역 로그인과 상관없이 '로그인 안 됨'."""
    server, _ = srv
    if not server.find_exe(pid):
        pytest.skip(f"{pid} 가 설치되어 있지 않음")
    st = server.provider_status(pid)
    assert st["installed"] is True and st["logged_in"] is False, st
    assert st["account"] is None


def test_llm_settings_roundtrip(srv):
    _, c = srv
    s = c.get("/api/llm/settings").json()
    assert s["order"] == ["claude", "codex", "ollama"] and s["enabled"]["ollama"] is False
    body = {"order": ["codex", "claude"], "models": {"claude": "opus", "codex": "gpt-5.6-luna"},
            "enabled": {"claude": False, "codex": True, "ollama": False}}
    assert c.post("/api/llm/settings", json=body).json() == {"ok": True}
    got = c.get("/api/llm/settings").json()
    assert got["order"] == ["codex", "claude", "ollama"]
    assert got["models"] == {"claude": "opus", "codex": "gpt-5.6-luna"}
    assert got["enabled"]["claude"] is False
    assert c.post("/api/llm/settings", json={"models": {"codex": "bad model; rm"}}).status_code == 400
    assert c.post("/api/llm/settings", json={"order": ["gemini"]}).status_code == 400


def fake_status(pid):
    return {"id": pid, "name": pid, "subscription": "", "installed": pid != "ollama", "version": "1.0",
            "logged_in": pid == "claude", "account": {"email": "a***@x.com", "method": "m"} if pid == "claude" else None,
            "login_expires_at": None, "models": [{"id": "m1", "label": "m1"}], "custom_model_allowed": True,
            "status_error": None}


def test_providers_test_and_check(srv, monkeypatch):
    server, c = srv
    monkeypatch.setattr(server, "provider_status", fake_status)
    calls = []

    def fake_call(pid, model, prompt, timeout, effort="medium"):
        calls.append((pid, model, prompt))
        if model == "nope":
            return {"ok": False, "seconds": 0.5, "text": "", "usage": None, "error": "이 계정에서 쓸 수 없는 모델입니다."}
        return {"ok": True, "seconds": 1.2, "text": "OK", "usage": None, "error": None}

    monkeypatch.setattr(server, "llm_call", fake_call)
    ps = c.get("/api/llm/providers?refresh=1").json()
    assert [p["id"] for p in ps] == ["claude", "codex", "ollama"]
    assert ps[0]["model"] == "sonnet" and ps[1]["model"] == "m1" and ps[0]["test"] is None
    assert ps[0]["install"]["url"].startswith("https://")
    assert c.post("/api/llm/claude/test", json={"model": "sonnet"}).json() == {"ok": True, "seconds": 1.2}
    assert calls[-1] == ("claude", "sonnet", "OK만 답해")
    r = c.post("/api/llm/codex/test", json={"model": "nope"})
    assert r.status_code == 400 and "모델" in r.json()["error"]
    ps = c.get("/api/llm/providers").json()
    assert ps[0]["test"]["ok"] is True and ps[1]["test"]["ok"] is False
    chk = c.get("/api/llm/check").json()
    assert chk["claude"]["ok"] is True and chk["codex"]["ok"] is False and chk["ollama"]["found"] is False
    assert c.post("/api/llm/gemini/test", json={}).status_code == 404


FAKE_LOGIN = r'''
import sys, time
mode = sys.argv[1]
print("Opening browser to sign in\u2026", flush=True)
print("If the browser didn't open, visit: \x1b]8;;https://login.test/a?b=1\x07https://login.test/a?b=1\x1b]8;;\x07", flush=True)
if mode == "hang":
    time.sleep(60)
sys.stdout.write("Paste code here if prompted > "); sys.stdout.flush()
for line in sys.stdin:
    code = line.strip()
    if code == "bad":
        print("That doesn't look like the full code. Copy all of it, including the # in the middle.", flush=True)
    elif code == "good":
        print("Login successful.", flush=True); sys.exit(0)
    else:
        print("Couldn't log in: boom", file=sys.stderr, flush=True); sys.exit(1)
'''


def wait_for(cond, timeout=15.0):
    import time
    end = time.time() + timeout
    while time.time() < end:
        v = cond()
        if v:
            return v
        time.sleep(0.1)
    raise AssertionError("시간 안에 조건이 맞지 않음")


@pytest.fixture()
def fake_login(srv, monkeypatch, tmp_path):
    server, c = srv
    script = tmp_path / "fake_login.py"
    script.write_text(FAKE_LOGIN, encoding="utf-8")
    monkeypatch.setattr(server, "find_exe", lambda pid: sys.executable)

    def use(mode):
        monkeypatch.setattr(server, "LOGIN_ARGS", {"claude": [str(script), mode], "codex": [str(script), mode]})
    yield server, c, use
    server.stop_jobs()


def job(c, pid="claude", kind="login"):
    return c.get("/api/llm/jobs").json()[pid][kind]


def test_login_hidden_url_code_and_success(fake_login):
    server, c, use = fake_login
    use("code")
    r = c.post("/api/llm/claude/login").json()
    assert r["ok"] is True and r["job"]["state"] == "running" and r["job"]["code_input"] is True
    assert wait_for(lambda: job(c)["url"]) == "https://login.test/a?b=1"
    proc = server.JOBS[("claude", "login")].proc
    if os.name == "nt":
        assert proc.args[0] == sys.executable
    assert c.post("/api/llm/claude/login/code", json={"code": "bad"}).json() == {"ok": True}
    assert "전체" in wait_for(lambda: job(c)["hint"])
    assert c.post("/api/llm/claude/login/code", json={"code": "a\nb"}).status_code == 400
    c.post("/api/llm/claude/login/code", json={"code": "good"})
    assert wait_for(lambda: job(c)["state"] != "running" and job(c))["state"] == "done"
    assert "claude" in server.LLM.stale
    assert c.post("/api/llm/claude/login/code", json={"code": "good"}).status_code == 409


def test_login_failure_keeps_reason(fake_login):
    server, c, use = fake_login
    use("code")
    c.post("/api/llm/claude/login")
    wait_for(lambda: job(c)["url"])
    c.post("/api/llm/claude/login/code", json={"code": "nope"})
    j = wait_for(lambda: job(c)["state"] != "running" and job(c))
    assert j["state"] == "failed" and "boom" in j["error"] and j["error"].startswith("로그인하지 못했습니다")


def test_login_cancel_kills_process(fake_login):
    server, c, use = fake_login
    use("hang")
    c.post("/api/llm/codex/login")
    wait_for(lambda: job(c, "codex")["url"])
    assert job(c, "codex")["code_input"] is False
    proc = server.JOBS[("codex", "login")].proc
    assert c.delete("/api/llm/codex/login").json() == {"ok": True}
    assert job(c, "codex")["state"] == "cancelled"
    wait_for(lambda: proc.poll() is not None)


def test_login_times_out_after_limit(fake_login, monkeypatch):
    server, c, use = fake_login
    use("hang")
    monkeypatch.setattr(server, "JOB_LIMIT", 1)
    c.post("/api/llm/claude/login")
    j = wait_for(lambda: job(c)["state"] != "running" and job(c))
    assert j["state"] == "timeout" and "10분" in j["error"]
    wait_for(lambda: server.JOBS[("claude", "login")].proc.poll() is not None)


def test_login_starts_once(fake_login):
    server, c, use = fake_login
    use("hang")
    c.post("/api/llm/claude/login")
    first = server.JOBS[("claude", "login")]
    c.post("/api/llm/claude/login")
    assert server.JOBS[("claude", "login")] is first
    assert c.post("/api/llm/ollama/login").status_code == 400


INSTALL = r'''
import sys, time, pathlib
mode, log = sys.argv[1], pathlib.Path(sys.argv[2])
log.write_bytes("Downloading...\r 50%\r\n\x1b[32m설치 단계 2\x1b[0m\n".encode("utf-8"))
if mode == "wait":
    time.sleep(60)
if mode == "fail":
    with log.open("ab") as f:
        f.write("irm : 원격 서버에 연결할 수 없습니다.\n".encode("utf-8"))
    sys.exit(1)
'''


def fake_installer(server, monkeypatch, tmp_path, mode, installed):
    import subprocess
    script = tmp_path / "fake_install.py"
    script.write_text(INSTALL, encoding="utf-8")
    exe = {"now": None}
    monkeypatch.setattr(server, "find_exe", lambda pid: exe["now"])

    def fake(pid, log_file):
        if installed:
            exe["now"] = r"C:\bin\codex.exe"
        return subprocess.Popen([sys.executable, str(script), mode, str(log_file)])

    monkeypatch.setattr(server, "open_installer", fake)


@pytest.mark.parametrize("mode,installed,state", [("ok", True, "done"), ("fail", False, "failed"), ("ok", False, "failed"), ("fail", True, "failed")])
def test_install_runs_hidden_and_reports(srv, monkeypatch, tmp_path, mode, installed, state):
    """설치는 창 없이 돌고, 스크립트가 성공으로 끝났고 실행 파일이 보이면 done, 아니면 failed + 출력의 마지막 줄.
    스크립트가 실패로 끝났으면 실행 파일이 보여도(받다 만 것) failed 다."""
    server, c = srv
    fake_installer(server, monkeypatch, tmp_path, mode, installed)
    r = c.post("/api/llm/codex/install").json()
    assert r["job"]["state"] == "running" and r["job"]["kind"] == "install"
    j = wait_for(lambda: job(c, "codex", "install")["state"] != "running" and job(c, "codex", "install"))
    assert j["state"] == state and j["line"] is None, j
    if state == "failed":
        want = "원격 서버에 연결할 수 없습니다" if mode == "fail" else "설치 단계 2"
        assert j["error"].startswith("설치 실패") and want in j["error"], j
    server.stop_jobs()


def test_install_shows_last_line_and_cancels(srv, monkeypatch, tmp_path):
    """도는 동안 출력의 마지막 줄(제어 문자 없이)을 돌려주고, 취소하면 cancelled 로 끝난다."""
    server, c = srv
    fake_installer(server, monkeypatch, tmp_path, "wait", False)
    c.post("/api/llm/codex/install")
    j = wait_for(lambda: job(c, "codex", "install")["line"] and job(c, "codex", "install"))
    assert j["state"] == "running" and j["line"] == "설치 단계 2", j
    assert c.delete("/api/llm/codex/install").json() == {"ok": True}
    j = job(c, "codex", "install")
    assert j["state"] == "cancelled" and j["error"] is None, j
    assert c.delete("/api/llm/codex/install").json() == {"ok": True}  # 도는 것이 없어도 그대로 성공


def test_install_command_is_hidden_noninteractive(srv):
    """설치 명령: 입력을 기다리지 않는 PowerShell 에 공식 명령 그대로. 창을 붙잡는 Read-Host 가 없다."""
    import base64
    server, _ = srv
    cmd = server.install_command("claude")
    assert cmd[0] == "powershell.exe" and "-NonInteractive" in cmd and cmd[-2] == "-EncodedCommand"
    inner = base64.b64decode(cmd[-1]).decode("utf-16-le")
    assert server.PROVIDER_INFO["claude"]["install"]["command"] in inner and "$ProgressPreference = 'SilentlyContinue'" in inner
    assert "Read-Host" not in inner and "*>&1" in inner          # 오류·안내 줄도 글자로 합쳐 받는다(XML 덩어리로 나오지 않게)
    assert "catch { \"$_\"; exit 1 }" in inner and inner.endswith("; exit 0")   # 종료 코드: 멈추는 오류는 1, 끝까지 돌면 0


def test_install_env_is_the_users_not_pfa_account(srv, monkeypatch):
    """설치는 PC 에 까는 일: PFA 전용 계정 폴더를 넘기지 않는다(넘기면 Codex 가 프로그램을 PFA 데이터 폴더 안에 깐다). API 키·에이전트 변수는 그대로 뺀다."""
    server, _ = srv
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setenv("CODEX_HOME", r"D:\my\codex")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("CLAUDECODE", "1")
    assert server.cli_env()["CODEX_HOME"] == str(server.CODEX_HOME) and server.cli_env()["CLAUDE_CONFIG_DIR"] == str(server.CLAUDE_HOME)
    env = server.install_env()
    assert "CLAUDE_CONFIG_DIR" not in env and env["CODEX_HOME"] == r"D:\my\codex"
    assert "ANTHROPIC_API_KEY" not in env and "CLAUDECODE" not in env
    assert str(server.DATA_DIR) not in " ".join(v for k, v in env.items() if k in ("CLAUDE_CONFIG_DIR", "CODEX_HOME"))


def test_install_output_decoding_handles_console_code_page(srv, tmp_path):
    """설치 출력: UTF-8 줄과 Windows 콘솔 코드 페이지(한국어 Windows 는 CP949) 줄이 섞여도 글자가 깨지지 않는다."""
    server, _ = srv
    assert server._decode_console("설치 완료".encode("utf-8")) == "설치 완료"
    log = tmp_path / "i.log"
    log.write_bytes("첫 줄\r\n".encode("utf-8") + b"plain ascii\n")
    assert server.install_lines(log) == ["첫 줄", "plain ascii"]
    try:
        raw = "원격 서버".encode("oem")
    except (LookupError, UnicodeEncodeError):
        return                                                    # 콘솔 코드 페이지가 한글을 못 담는 PC
    assert server._decode_console(raw) == "원격 서버"


def test_install_refuses_when_installed(srv, monkeypatch):
    server, c = srv
    monkeypatch.setattr(server, "find_exe", lambda pid: r"C:\bin\claude.exe")
    assert c.post("/api/llm/claude/install").status_code == 409


def test_logout_uses_cli_in_pfa_dir(srv, monkeypatch):
    server, c = srv
    calls = []
    monkeypatch.setattr(server, "find_exe", lambda pid: rf"C:\bin\{pid}.exe")

    def fake_run(args, timeout, stdin=None):
        calls.append(args)
        return server.subprocess.CompletedProcess(args, 0, "Successfully logged out", "")

    monkeypatch.setattr(server, "run_cli", fake_run)
    server.LLM.tests["claude"] = {"ok": True}
    assert c.post("/api/llm/claude/logout").json() == {"ok": True}
    assert c.post("/api/llm/codex/logout").json() == {"ok": True}
    assert calls == [[r"C:\bin\claude.exe", "auth", "logout"], [r"C:\bin\codex.exe", "logout"]]
    assert "claude" in server.LLM.stale and "claude" not in server.LLM.tests
    assert c.post("/api/llm/ollama/logout").status_code == 400


def test_legacy_files_migrate_once(tmp_path, monkeypatch):
    """옛 버전 사용자의 channels.json(채널 선택), measure.json(채널 이름)이 새 저장소로 이어진다."""
    data = tmp_path / "data"
    out = tmp_path / "out"
    data.mkdir()
    out.mkdir()
    (data / "channels.json").write_text('[{"id": 11, "title": "A", "username": "a"}, {"id": 12, "title": "B", "username": null}]',
                                         encoding="utf-8")
    (out / "measure.json").write_text('{"rows": [{"id": 11, "title": "A", "total": 70}, {"id": 13, "title": "C", "total": 0}]}',
                                      encoding="utf-8")
    monkeypatch.setenv("PFA_DATA_DIR", str(data))
    monkeypatch.setenv("PFA_OUT_DIR", str(out))
    monkeypatch.setenv("PFA_KEYRING_SERVICE", f"PFA-test-{uuid.uuid4().hex[:8]}")
    monkeypatch.delenv("PFA_INTERESTS_PATH", raising=False)
    sys.path.insert(0, str(BACKEND))
    import server
    server = importlib.reload(server)
    from fastapi.testclient import TestClient
    with TestClient(server.app) as c:
        st = c.get("/api/state").json()
        assert st["channels_selected"] == 2 and st["collect"] == "idle"
        names = {r["id"]: r["selected"] for r in server.store().q("SELECT id, selected FROM channels")}
        assert names == {11: 1, 12: 1, 13: 0}
    # 다시 켜도 그대로(두 번 옮기지 않음), 옛 파일은 지우지 않는다
    (data / "channels.json").write_text('[{"id": 99, "title": "Z"}]', encoding="utf-8")
    server = importlib.reload(server)
    with TestClient(server.app) as c:
        assert c.get("/api/state").json()["channels_selected"] == 2
    assert (out / "measure.json").exists()


def test_brief_backends_follow_settings(srv, monkeypatch):
    server, c = srv
    c.post("/api/llm/settings", json={"order": ["codex", "claude"], "models": {"codex": "gpt-x"},
                                      "enabled": {"claude": True, "codex": True}})
    assert [(b.pid, b.model) for b in server.brief_backends()] == [("codex", "gpt-x"), ("claude", "sonnet")]
    server.LLM.status["codex"] = {"installed": True, "logged_in": False}
    assert [b.pid for b in server.brief_backends()] == ["claude"]
    server.LLM.status.clear()


def test_brief_time_setting(srv):
    _, c = srv
    assert c.get("/api/settings/briefing").json() == {"time": "07:00", "skip_closed": True}
    assert c.post("/api/settings/briefing", json={"time": "25:00"}).status_code == 400
    assert c.post("/api/settings/briefing", json={"time": "06:30"}).json() == {"ok": True}
    assert c.post("/api/settings/briefing", json={"skip_closed": False}).json() == {"ok": True}
    assert c.get("/api/settings/briefing").json() == {"time": "06:30", "skip_closed": False}
    assert c.post("/api/settings/briefing", json={"skip_closed": "no"}).status_code == 400
