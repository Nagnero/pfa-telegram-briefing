"""I5 서버 시험: 개발 검토 재현 r7(작업 개체)·r8(AI 오류 분류)·r10(오프라인 시작)과 15번(시간 초과 때 손자 프로그램),
14번(AI별 차례), 12번(코어 중복 실행), 그리고 다시 요약·숨김 풀기·연결 다시 시도 경로.

키링은 쓰지 않는다(load_keys 를 바꿔 끼움). 띄우는 프로그램은 이 시험이 만든 파이썬 대역뿐이고 끝에서 PID 로 정리한다.
"""
from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
PY = sys.executable


@pytest.fixture()
def server(tmp_path, monkeypatch):
    for k, v in {"PFA_KEYRING_SERVICE": "PFA-verify-pfa-app-test", "PFA_DATA_DIR": str(tmp_path / "data"),
                 "PFA_INTERESTS_PATH": str(tmp_path / "interests.yaml"), "PFA_NO_BROWSER": "1",
                 "PFA_TICK_SECONDS": "3600"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("PFA_FAKE_TG", raising=False)
    monkeypatch.delenv("PFA_FAKE_LLM", raising=False)
    sys.path.insert(0, str(BACKEND))
    import server as srv
    srv = importlib.reload(srv)
    monkeypatch.setattr(srv, "load_keys", lambda: (12345678, "0" * 32))
    return srv


# ── r8: Codex 오류 원인을 텔레그램 글 내용으로 잘못 판단 ──
CODEX_HEAD = ("OpenAI Codex v0.144.3\n--------\nworkdir: x\nmodel: gpt-5.1-codex\nprovider: openai\napproval: never\n"
              "sandbox: read-only\n--------\nuser\n")
NET = "ERROR: stream disconnected before completion: error sending request for url (https://chatgpt.com/backend-api/codex/responses)\n"
AUTH = ("2026-12-04T07:08:19.792754Z ERROR codex_api::endpoint::responses_websocket: failed to connect to websocket: "
        "HTTP error: 401 Unauthorized, url: wss://api.openai.com/v1/responses\n"
        "ERROR: unexpected status 401 Unauthorized: Missing bearer or basic authentication in header, url: "
        "https://api.openai.com/v1/responses\n")


@pytest.mark.parametrize("post", [
    "[속보] 한빛전자 1,401억 원 규모 공급계약\n",
    "[IT] 카카오, OAuth 로그인 장애 복구\n",
    "LG엔솔 4분기 영업이익 429억, 가이던스 limit 하향\n",
    "ERROR: 이 줄은 글 속 문장이다 401 Unauthorized\n",
])
def test_r8_codex_error_ignores_prompt_echo(server, post):
    """고치기 전: 글 속 '401'·'OAuth'·'429'·'limit' 때문에 '로그인 필요'·'한도 도달'로 판단(실제 원인은 연결 끊김)."""
    prompt = "규칙 …\n<doc id=\"m1\">\n" + post + "</doc>\n"
    msg = server.explain_llm_error("codex", CODEX_HEAD + prompt + "\n" + NET, prompt)
    assert msg == "AI 서버 연결 실패 · 인터넷 연결 확인"
    from pfa.llm import error_kind
    assert error_kind(msg) not in ("auth", "quota")


def test_r8_real_codex_401_is_login(server):
    prompt = "규칙\n질문: 한빛전자 공급계약"
    msg = server.explain_llm_error("codex", CODEX_HEAD + prompt + "\n\nwarning: Model metadata not found\n" + AUTH, prompt)
    assert msg == "AI 로그인 필요"


def test_claude_error_kinds(server):
    assert server.explain_llm_error("claude", "Invalid API key · Please run /login") == "AI 로그인 필요"
    assert server.explain_llm_error("claude", "Claude AI usage limit reached|1733300000") == "구독 사용 한도 도달"
    assert server.explain_llm_error("claude", "API Error: Connection error. (ECONNRESET)").startswith("AI 서버 연결 실패")


# ── r10: 인터넷 없이 켜기 ──
class Offline:
    def __init__(self, *a, **k):
        pass

    def is_connected(self):
        return False

    async def connect(self):
        raise OSError("네트워크에 연결할 수 없음")

    async def disconnect(self):
        return None

    @property
    def session(self):
        return type("S", (), {"close": lambda self: None})()


def test_r10_offline_start_keeps_login_and_answers_fast(server, monkeypatch):
    """고치기 전: /api/state 가 15초 돈 뒤 logged_in=false → 화면이 QR 로그인 단계로 갔다."""
    server.DATA_DIR.mkdir(parents=True, exist_ok=True)
    server.SESSION_FILE.write_bytes(b"")
    monkeypatch.setattr(server, "TelegramClient", Offline)
    from fastapi.testclient import TestClient
    with TestClient(server.app) as c:
        server.store().put("onboarded", True)
        t = time.monotonic()
        s = c.get("/api/state").json()
        assert time.monotonic() - t < 5
        assert s["has_keys"] is True and s["onboarded"] is True
        assert s["telegram"] in ("offline", "checking")
        s = c.get("/api/state").json()
        assert s["telegram"] == "offline"
        assert c.get("/api/briefings").json()["telegram"] == "offline"
        r = c.post("/api/telegram/reconnect").json()
        assert r["telegram"] == "offline"


def test_logged_out_when_session_file_missing(server):
    from fastapi.testclient import TestClient
    with TestClient(server.app) as c:
        s = c.get("/api/state").json()
        assert s["telegram"] == "logged_out" and s["logged_in"] is False


# ── 12: 같은 데이터 폴더의 코어 둘 ──
def test_second_core_on_same_data_dir_is_refused(server):
    from fastapi.testclient import TestClient
    held = server.CoreLock.acquire()
    assert held
    try:
        server.CoreLock.fh, keep = None, server.CoreLock.fh  # 다른 코어가 쥔 것으로
        server.CoreLock.held = False
        with TestClient(server.app) as c:
            r = c.get("/api/state")
            assert r.status_code == 409 and r.json()["error"] == server.LOCKED_OUT
    finally:
        server.CoreLock.fh = keep
        server.CoreLock.release()
    with TestClient(server.app) as c:   # 풀리면 다시 열린다
        assert c.get("/api/state").status_code == 200


# ── 15: 시간 초과 때 손자 프로그램까지 ──
def test_run_cli_timeout_kills_grandchild_holding_pipe(server, tmp_path):
    pidfile = tmp_path / "grandchild.pid"
    child = ("import subprocess, sys, time\n"
             f"g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
             f"open(r'{pidfile}', 'w').write(str(g.pid))\n"
             "print('started', flush=True)\n"
             "time.sleep(60)\n")
    t = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        server.run_cli([PY, "-c", child], timeout=2)
    assert time.monotonic() - t < 15
    gpid = int(pidfile.read_text())
    time.sleep(0.5)
    alive = subprocess.run(["tasklist", "/FI", f"PID eq {gpid}"], capture_output=True, text=True, encoding="mbcs").stdout
    if str(gpid) in alive:
        subprocess.run(["taskkill", "/PID", str(gpid), "/F"], capture_output=True)
    assert str(gpid) not in alive


# ── r7: PFA 를 닫으면 로그인 CLI 가 연 브라우저가 같이 꺼짐 ──
@pytest.mark.skipif(os.name != "nt", reason="Windows 작업 개체")
def test_r7_login_cli_dies_with_pfa_but_browser_survives(tmp_path):
    """연결부 대역(주 작업) → 로그인 CLI 대역(자기 작업) → 브라우저 대역. 연결부가 끝나면 CLI 는 끝나고 브라우저는 남는다.
    고치기 전: CLI 가 주 작업 안에서 띄운 프로그램은 연결부와 함께 끝났다(r7_job_child.py '같이 종료됨')."""
    parent = tmp_path / "parent.py"
    parent.write_text(f'''
import subprocess, sys, time
sys.path.insert(0, {str(BACKEND)!r})
import winjob
print("bind", winjob.bind_self(), flush=True)
cli = "import subprocess, sys, time\\nb = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\\nprint('browser', b.pid, flush=True)\\ntime.sleep(60)\\n"
p = winjob.popen_own_job([sys.executable, "-c", cli], stdout=subprocess.PIPE, text=True)
line = p.stdout.readline().strip()
print("cli", p.pid, flush=True)
print(line, flush=True)
''', encoding="utf-8")
    # 대역들이 출력 통로를 물려받으므로 끝(EOF)까지 기다리지 않고 세 줄만 읽는다
    proc = subprocess.Popen([PY, "-X", "utf8", str(parent)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            stdin=subprocess.DEVNULL, text=True)
    lines = [proc.stdout.readline().strip() for _ in range(3)]
    proc.wait(30)
    out = " | ".join(lines)
    pids = dict(ln.split()[:2] for ln in lines if ln.split())
    cli, browser = pids.get("cli"), pids.get("browser")
    assert pids.get("bind") == "True" and cli and browser, out
    time.sleep(1.5)

    def alive(pid):
        return pid in subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True, encoding="mbcs").stdout
    cli_alive, browser_alive = alive(cli), alive(browser)
    for pid in (cli, browser):
        subprocess.run(["taskkill", "/PID", pid, "/F"], capture_output=True)
    assert not cli_alive and browser_alive


# ── 14: AI별 차례, 기다린 시간은 응답 시간에 넣지 않음 ──
def test_llm_gate_per_provider_and_wait_signal(server, monkeypatch):
    monkeypatch.setattr(server, "llm_call", lambda pid, model, prompt, timeout, **kw: {"ok": True, "seconds": 0.1, "text": "{}"})
    gate = server._GATES["claude"]
    gate.acquire()
    seen = []
    th = threading.Thread(target=lambda: seen.append(server.llm_caller("claude", "sonnet", "p", 5, on_wait=lambda on: seen.append(on))))
    th.start()
    time.sleep(0.3)
    assert seen == [True]
    # 다른 AI 는 기다리지 않는다
    assert server.llm_caller("codex", "gpt-x", "p", 5)["ok"] is True
    from pfa.llm import Backend
    monkeypatch.setattr(server, "brief_backends", lambda: [Backend("claude", "sonnet"), Backend("codex", "gpt-x")])
    assert [b.pid for b in server.chat_backends()] == ["codex", "claude"]  # 쓰는 중인 AI 는 뒤로
    gate.release()
    th.join(5)
    assert seen[:2] == [True, False] and seen[2]["seconds"] == 0.1


# ── 다시 요약·숨김 풀기 ──
@pytest.fixture()
def fake(tmp_path, monkeypatch):
    for k, v in {"PFA_KEYRING_SERVICE": "PFA-verify-pfa-app-test", "PFA_DATA_DIR": str(tmp_path / "data"),
                 "PFA_INTERESTS_PATH": str(tmp_path / "interests.yaml"), "PFA_NO_BROWSER": "1",
                 "PFA_FAKE_TG": "1", "PFA_FAKE_LLM": "fail:claude,codex", "PFA_TICK_SECONDS": "3600",
                 "PFA_COLLECT_GAP": "0.01"}.items():
        monkeypatch.setenv(k, v)
    sys.path.insert(0, str(BACKEND))
    import server as srv
    srv = importlib.reload(srv)
    monkeypatch.setattr(srv, "load_keys", lambda: (12345678, "0" * 32))
    return srv


def _wait(c, path, cond, timeout=30):
    end = time.monotonic() + timeout
    d = None
    while time.monotonic() < end:
        d = c.get(path).json()
        if cond(d):
            return d
        time.sleep(0.1)
    raise AssertionError(f"시간 초과: {path} {d}")


def test_degraded_briefing_can_be_resummarized_and_muted_can_be_restored(fake):
    server = fake
    from fastapi.testclient import TestClient
    from pfa import corpus, testing
    with TestClient(server.app) as c:
        chans = c.get("/api/channels").json()
        c.post("/api/channels", json={"ids": [ch["id"] for ch in chans]})
        c.post("/api/interests", json=corpus.INTERESTS)
        c.post("/api/app/open")
        _wait(c, "/api/collect/status", lambda d: d["state"] == "done")
        c.post("/api/review/done")
        b = _wait(c, "/api/briefings", lambda d: d["runs"] and not d["job"])
        run = b["runs"][0]
        assert run["status"] == "ready_degraded"     # AI 둘 다 한도: 요약 없음
        assert c.post(f"/api/briefings/{run['id']}/resummarize").status_code == 200
        _wait(c, "/api/briefings", lambda d: not d["job"])
        assert c.get("/api/briefings").json()["runs"][0]["status"] == "ready_degraded"  # 아직 한도
        server._FAKE = testing.FakeLLM()             # 한도가 풀렸다
        assert c.post(f"/api/briefings/{run['id']}/resummarize").status_code == 200
        _wait(c, "/api/briefings", lambda d: not d["job"])
        runs = c.get("/api/briefings").json()["runs"]
        assert len(runs) == 1 and runs[0]["status"] == "ready"   # 같은 브리핑이 요약된다(새 브리핑이 아니라)
        v = c.get(f"/api/briefings/{run['id']}").json()
        assert v["status"] == "ready" and any(i["summary"] for s in v["sections"] for i in s["items"])
        assert c.post(f"/api/briefings/{run['id']}/resummarize").status_code == 409
        # 관심 종목 '무관': 같은 항목을 여러 번 눌러도 한 번(항목마다 마지막 값), 서로 다른 항목 2개 → 숨김 목록 → 모두 다시 보기
        garam = next(i for s in v["sections"] for i in s["items"] if i["focus"] == "가람조선")
        for _ in range(2):
            c.post("/api/feedback", json={"item_id": garam["id"], "value": "irrelevant"})
        assert c.get("/api/muted").json()["items"] == []
        st = server.store()
        cols = [r[1] for r in st.q("PRAGMA table_info(briefing_items)") if r[1] != "id"]
        other = st.x(f"INSERT INTO briefing_items({', '.join(cols)}) SELECT {', '.join(cols)} FROM briefing_items WHERE id = ?",
                     (garam["id"],))
        c.post("/api/feedback", json={"item_id": other, "value": "irrelevant"})
        muted = c.get("/api/muted").json()["items"]
        assert [m["name"] for m in muted] == ["가람조선"] and muted[0]["until"]
        assert c.delete("/api/muted").json() == {"ok": True}
        assert c.get("/api/muted").json()["items"] == []
        # 예전 보유 종목도 같은 관심 종목이라 같은 규칙: '무관'이 쌓이면 숨긴다. 섹터는 숨기지 않는다
        hold = next(i for s in v["sections"] for i in s["items"] if s["key"] == "watch" and i["focus"] not in ("가람조선",))
        sector = next(i for s in v["sections"] for i in s["items"] if s["key"] == "sector")
        time.sleep(1.1)  # '모두 다시 보기'와 같은 초에 누른 평가는 세지 않는다(기록이 초 단위)
        for it in (hold, sector):
            dup = st.x(f"INSERT INTO briefing_items({', '.join(cols)}) SELECT {', '.join(cols)} FROM briefing_items WHERE id = ?", (it["id"],))
            for iid in (it["id"], dup):
                c.post("/api/feedback", json={"item_id": iid, "value": "irrelevant"})
        assert [m["name"] for m in c.get("/api/muted").json()["items"]] == [hold["focus"]]


def test_chat_reports_web_availability(fake):
    server = fake
    from fastapi.testclient import TestClient
    from pfa.llm import Backend
    with TestClient(server.app) as c:
        server.store().x("INSERT INTO runs(trigger, status, window_start, window_end, started_at) VALUES('first', 'ready', '', '', '')")
        rid = server.store().one("SELECT MAX(id) FROM runs")[0]
        assert c.get(f"/api/briefings/{rid}/chat").json()["web_available"] is True
        server.brief_backends = lambda: [Backend("ollama", "llama3")]
        assert c.get(f"/api/briefings/{rid}/chat").json()["web_available"] is False


def test_items_range_matches_screen(fake):
    from fastapi.testclient import TestClient
    with TestClient(fake.app) as c:
        base = {"macro": [], "sectors": [], "stocks": []}
        assert c.post("/api/interests", json={**base, "briefing_items": 2}).status_code == 400
        assert c.post("/api/interests", json={**base, "briefing_items": 31}).status_code == 400
        assert c.post("/api/interests", json={**base, "briefing_items": 30}).status_code == 200
