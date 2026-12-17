"""요약 담당 '앱' 끝에서 끝까지: 앱이 꺼져 있을 때 수집기가 요약까지 하는가, 도는 중에 앱이 켜지면 비켜 주는가.

앱(가짜 텔레그램·가짜 AI·가짜 디스코드)으로 첫 설정을 끝낸 뒤 앱을 끄고, 수집기를 실제 하위 프로세스(`python -m pfa.collector`)로 돌린다.
수집기는 backend/collector_ai.py 로 앱 서버의 AI 호출·알림을 빌린다. 임시 데이터 폴더와 시험용 keyring 서비스만 쓴다.
실제 텔레그램·AI·디스코드·작업 스케줄러는 부르지 않는다."""
import importlib
import json
import os
import subprocess
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import keyring
import pytest

BACKEND = Path(__file__).resolve().parents[1]
CORE = BACKEND.parent / "core"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mcp_first_setup_server import first_setup, wait  # noqa: E402

HOOK = "https://discord.com/api/webhooks/123456789012345678/" + "a" * 60


@pytest.fixture()
def fake(tmp_path, monkeypatch):
    service = f"PFA-test-{uuid.uuid4().hex[:8]}"
    for k, v in {"PFA_KEYRING_SERVICE": service, "PFA_DATA_DIR": str(tmp_path / "data"),
                 "PFA_INTERESTS_PATH": str(tmp_path / "interests.yaml"), "PFA_NO_BROWSER": "1", "PFA_FAKE_DISCORD": "1",
                 "PFA_FAKE_TG": "1", "PFA_FAKE_LLM": "1", "PFA_TICK_SECONDS": "3600", "PFA_COLLECT_GAP": "0.05"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("PFA_FAKE_TG_DELAY", raising=False)
    sys.path.insert(0, str(BACKEND))
    import server
    server = importlib.reload(server)
    yield server
    for name in ("tg_api_id", "tg_api_hash", server.HOOK_KEY):
        try:
            keyring.delete_password(service, name)
        except keyring.errors.PasswordDeleteError:
            pass


def make_due(st) -> None:
    """지난 브리핑을 여러 날 전의 것으로 돌려 오늘 시각 칸을 '만들 차례'로 만든다(범위도 함께: 그 뒤의 글이 새 브리핑에 든다)."""
    old = (datetime.now(timezone.utc) - timedelta(days=9)).isoformat(timespec="seconds")
    st.x("UPDATE runs SET slot = ?, window_end = ?, finished_at = ?, max_message_id = 0 WHERE status IN ('ready', 'ready_degraded')",
         (old, old, old))


def collector_cmd(server) -> list[str]:
    return [sys.executable, "-X", "utf8", "-m", "pfa.collector", "--data-dir", str(server.DATA_DIR), "--fake-tg"]


def rows(server) -> list[dict]:
    from pfa.store import Store
    with Store.open_readonly(server.DB_FILE) as st:
        return [dict(r) for r in st.q("SELECT id, status, trigger, error, stats, backend FROM runs ORDER BY id")]


def test_collector_summarizes_with_the_apps_ai_and_notifies_while_app_is_closed(fake):
    server = fake
    from fastapi.testclient import TestClient
    from pfa.store import Store
    with TestClient(server.app) as c:
        first = first_setup(server, c, "app")
        st = server.store()
        keyring.set_password(server.SERVICE, server.HOOK_KEY, HOOK)
        st.put("notify_hook", {"name": "시험 웹훅"})
        st.put("notify_enabled", True)
        make_due(st)
    sent_file = server.DATA_DIR / "fake-discord.jsonl"
    before = len(sent_file.read_text(encoding="utf-8").splitlines()) if sent_file.exists() else 0

    r = subprocess.run(collector_cmd(server), cwd=str(CORE), capture_output=True, timeout=300, env=dict(os.environ))
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")[-800:]
    new = rows(server)[-1]
    assert new["id"] > first["id"] and new["status"] == "ready" and new["trigger"] in ("schedule", "catchup") and new["error"] is None
    assert "awaiting_summary" not in json.loads(new["stats"]) and new["backend"]
    with Store.open_readonly(server.DB_FILE) as st:
        assert st.one("SELECT COUNT(*) FROM llm_calls WHERE run_id = ? AND ok = 1", (new["id"],))[0] >= 1
        assert st.one("SELECT COUNT(*) FROM briefing_items WHERE run_id = ? AND kind = 'llm'", (new["id"],))[0] >= 1
        assert st.get("collector_last")["result"] == "made" and st.get("collector_last")["run_id"] == new["id"]
        assert new["id"] in st.get("notify_sent") and st.get("notify_last")["ok"] is True and st.get("notify_last")["run_id"] == new["id"]
    assert len(sent_file.read_text(encoding="utf-8").splitlines()) == before + 1          # 알림은 한 번
    log = (server.DATA_DIR / "logs" / "collector.log").read_text(encoding="utf-8")
    assert "요약할 AI: claude(sonnet)" in log and "끝: made" in log and HOOK not in log
    assert not (server.DATA_DIR / "collector.running").exists()

    again = subprocess.run(collector_cmd(server), cwd=str(CORE), capture_output=True, timeout=300, env=dict(os.environ))
    assert again.returncode == 2 and rows(server)[-1]["id"] == new["id"]                   # 같은 시각 칸: 할 일 없음
    with TestClient(server.app) as c:                                                       # 앱을 켜도 또 만들지 않는다
        c.post("/api/app/open")
        time.sleep(0.5)
        b = c.get("/api/briefings").json()
        assert b["job"] is None and b["runs"][-1]["id"] == new["id"]


def test_collector_steps_aside_when_the_app_starts_and_the_app_makes_the_briefing(fake):
    server = fake
    from fastapi.testclient import TestClient
    with TestClient(server.app) as c:
        first = first_setup(server, c, "app")
        make_due(server.store())
    env = dict(os.environ, PFA_FAKE_TG_DELAY="3")                                          # 글 읽기를 느리게: 도는 중에 앱을 켠다
    proc = subprocess.Popen(collector_cmd(server), cwd=str(CORE), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        end = time.monotonic() + 60
        while time.monotonic() < end and not any(r["status"] == "running" for r in rows(server)):
            assert proc.poll() is None, proc.stderr.read().decode("utf-8", "replace")[-800:]
            time.sleep(0.1)
        assert (server.DATA_DIR / "collector.running").exists()
        t0 = time.monotonic()
        with TestClient(server.app) as c:                                                   # 앱이 켜진다: 수집기가 비킬 때까지 잠깐 기다린다
            took = time.monotonic() - t0
            assert c.get("/api/state").status_code == 200 and took < 15
            assert proc.wait(20) == 3                                                       # 앱이 켜져 물러남
            assert not (server.DATA_DIR / "collector.stop").exists() and not (server.DATA_DIR / "collector.running").exists()
            stopped = [r for r in rows(server) if r["id"] > first["id"]][0]
            assert stopped["status"] == "failed" and stopped["error"] == "중단되었습니다."   # 수집기가 만들던 것은 중단으로 남는다
            c.post("/api/app/open")                                                         # 같은 시각 칸은 켜진 앱이 만든다
            b = wait(c, "/api/briefings", lambda d: d["job"] is None and d["runs"][-1]["id"] > stopped["id"], timeout=120)
            assert b["runs"][-1]["status"] == "ready"
            made = [r for r in rows(server) if r["id"] > stopped["id"]]
            assert [r["status"] for r in made] == ["ready"]                                 # 하나만 만든다
            assert server.store().get("collector_last")["result"] == "app_running"
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.stderr.close()
