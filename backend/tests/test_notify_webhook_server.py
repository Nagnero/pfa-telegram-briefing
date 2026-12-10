"""K 서버: 설정의 알림(디스코드 웹훅 연결·시험 보내기·켜기/끄기·끊기)과 브리핑이 만들어질 때 한 번 보내기.
가짜 디스코드(PFA_FAKE_DISCORD=1)만 쓴다: 실제 discord.com 은 부르지 않는다(실제 전송기는 부르면 실패하게 막아 둔다).
키링은 이 시험마다 새 서비스 이름(PFA-test-…)이고 끝에서 지운다. 실제 서비스 PFA 는 건드리지 않는다.
"""
from __future__ import annotations

import importlib
import json
import logging
import sys
import uuid
from pathlib import Path

import keyring
import pytest

from test_server_runs_keys_ai_state import _ready
from test_server_llm_errors_and_lock import _wait

BACKEND = Path(__file__).resolve().parents[1]
TOK = "FAKE_webhook_token_for_tests_only_0123456789"


def hook(mode: str = "001") -> str:
    return f"https://discord.com/api/webhooks/100000000000000{mode}/{TOK}"


OK_URL, U404, U429 = hook(), hook("404"), hook("429")


@pytest.fixture()
def disc(tmp_path, monkeypatch):
    service = f"PFA-test-{uuid.uuid4().hex[:8]}"
    for k, v in {"PFA_KEYRING_SERVICE": service, "PFA_DATA_DIR": str(tmp_path / "data"),
                 "PFA_INTERESTS_PATH": str(tmp_path / "interests.yaml"), "PFA_NO_BROWSER": "1",
                 "PFA_FAKE_TG": "1", "PFA_FAKE_LLM": "1", "PFA_FAKE_DISCORD": "1", "PFA_TICK_SECONDS": "3600",
                 "PFA_COLLECT_GAP": "0.01"}.items():
        monkeypatch.setenv(k, v)
    sys.path.insert(0, str(BACKEND))
    import server as srv
    srv = importlib.reload(srv)
    assert srv.SERVICE == service and srv.FAKE_DISCORD

    def no_network(*a, **kw):
        raise AssertionError("실제 웹훅 호출 금지")
    monkeypatch.setattr(srv.pfa_notify, "http_transport", no_network)
    monkeypatch.setattr(srv.pfa_notify, "_open", no_network)
    monkeypatch.setattr(srv, "load_keys", lambda: (12345678, "0" * 32))
    from pfa import testing
    srv._FAKE = testing.FakeLLM()
    yield srv
    for name in ("discord_webhook_url", "tg_bot_token", "tg_api_id", "tg_api_hash"):
        try:
            keyring.delete_password(service, name)
        except keyring.errors.PasswordDeleteError:
            pass


def _sent(server):
    f = server.FAKE_DISCORD_FILE
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []


def _settle(server):
    for th in list(server.Notify.threads):
        th.join(15)
    assert not server.Notify.threads


def _connect(c, url=OK_URL):
    r = c.post("/api/notify/connect", json={"url": url})
    assert r.status_code == 200, r.text
    return r.json()


def test_connect_test_switch_disconnect(disc):
    server = disc
    from fastapi.testclient import TestClient
    with TestClient(server.app) as c:
        assert c.get("/api/notify").json() == {"hook": None, "enabled": False, "last": None}
        r = c.post("/api/notify/connect", json={"url": "https://example.com/api/webhooks/1/2"})
        assert (r.status_code, r.json()["error"]) == (400, "웹훅 주소 형식 오류")
        r = c.post("/api/notify/connect", json={"url": U404})
        assert (r.status_code, r.json()["error"]) == (400, "웹훅 없음")
        assert keyring.get_password(server.SERVICE, "discord_webhook_url") is None   # 틀린 주소는 두지 않는다
        assert c.post("/api/notify/test").status_code == 400                          # 연결 전
        # 연결(글은 보내지 않는다): 응답은 웹훅 이름과 연결 여부만
        assert _connect(c, f"  {OK_URL} ") == {"ok": True, "hook": "PFA 시험 웹훅", "enabled": True, "last": None}
        assert keyring.get_password(server.SERVICE, "discord_webhook_url") == OK_URL
        assert _sent(server) == []
        r = c.post("/api/notify/test").json()
        assert r["ok"] is True and r["last"]["ok"] is True and r["last"]["test"] is True and r["last"]["error"] is None
        assert [m["content"] for m in _sent(server)] == ["PFA 알림 시험"]
        assert _sent(server)[0]["allowed_mentions"] == {"parse": []}
        assert c.post("/api/notify/settings", json={"enabled": False}).json() == {"ok": True}
        assert c.get("/api/notify").json()["enabled"] is False
        assert c.post("/api/notify/settings", json={"enabled": "yes"}).status_code == 400
        c.post("/api/notify/settings", json={"enabled": True})
        # 끊기: 주소를 지우고 연결 안 됨으로
        assert c.delete("/api/notify").json() == {"ok": True}
        assert keyring.get_password(server.SERVICE, "discord_webhook_url") is None
        assert c.get("/api/notify").json() == {"hook": None, "enabled": False, "last": None}
        assert c.post("/api/notify/settings", json={"enabled": True}).status_code == 400


def test_other_addresses_never_leave_the_app(disc):
    """주소 검사에서 걸러진 것은 전송기에 닿지도 않는다(가짜 디스코드 호출 기록이 비어 있다)."""
    server = disc
    from fastapi.testclient import TestClient
    bad = ["http://discord.com/api/webhooks/100000000000000001/" + TOK, "https://evil.example/api/webhooks/100000000000000001/" + TOK,
           "https://discord.com.evil.example/api/webhooks/100000000000000001/" + TOK, OK_URL + "?thread_id=1", OK_URL + "/", "", "x"]
    with TestClient(server.app) as c:
        for u in bad:
            r = c.post("/api/notify/connect", json={"url": u})
            assert (r.status_code, r.json()["error"]) == (400, "웹훅 주소 형식 오류"), u
        assert c.post("/api/notify/connect", json={}).status_code == 400
        assert server.Notify.hook is None or server.Notify.hook.calls == []
        assert keyring.get_password(server.SERVICE, "discord_webhook_url") is None


def test_webhook_removed_404_and_rate_limit_429(disc):
    server = disc
    from fastapi.testclient import TestClient
    with TestClient(server.app) as c:
        _connect(c)
        # 연결한 뒤 웹훅이 지워진 것처럼: 보내기가 404
        keyring.set_password(server.SERVICE, "discord_webhook_url", U404)
        r = c.post("/api/notify/test").json()
        assert r["ok"] is False and r["last"]["error"] == "웹훅 없음"
        assert c.get("/api/notify").json()["last"]["error"] == "웹훅 없음"   # 설정의 알림 줄에 남는다
        assert _sent(server) == []
        _connect(c, U429)
        r = c.post("/api/notify/test").json()
        assert r["ok"] is True   # retry_after(0.5초)를 기다린 뒤 한 번 더
        assert [x["status"] for x in server.Notify.hook.calls if x["method"] == "POST"][-2:] == [429, 200]
        assert len(_sent(server)) == 1


def test_briefing_is_sent_once_with_titles_only(disc):
    server = disc
    from fastapi.testclient import TestClient
    with TestClient(server.app) as c:
        _connect(c)
        run = _ready(c)                      # 첫 브리핑
        _settle(server)
        sent = _sent(server)
        assert len(sent) == 1
        text = sent[0]["content"]
        lines = text.split("\n")
        v = c.get(f"/api/briefings/{run['id']}").json()
        items = [i for s in v["sections"] for i in s["items"]]
        assert lines[0].startswith("PFA 브리핑 ") and len(lines) <= 15 and len(text) <= 2000
        assert sent[0]["allowed_mentions"] == {"parse": []} and sent[0]["flags"] == 4
        assert all(i["summary"] not in text for i in items if i["summary"]) and "http" not in text
        titles = {i["title"] for i in items}
        body = [ln.removeprefix("· ").removeprefix("[공시] ").removeprefix("[미확인] ") for ln in lines if ln.startswith("· ")]
        assert body and all(any(t.startswith(b.rstrip("…")) or b.rstrip("…") in t for t in titles) for b in body)
        last = c.get("/api/notify").json()["last"]
        assert last["ok"] is True and last["test"] is False and last["run_id"] == run["id"]
        # 같은 브리핑은 두 번 보내지 않는다
        server.notify_run(run["id"])
        assert len(_sent(server)) == 1
        # 새 글 없음으로 건너뛴 것은 보내지 않는다
        c.post("/api/briefings/run")
        _wait(c, "/api/briefings", lambda d: not d["job"] and d["last"] and d["last"]["skipped"] == "no_new")
        _settle(server)
        assert len(_sent(server)) == 1


def test_failure_keeps_briefing_and_disabled_or_resummarize_do_not_send(disc):
    server = disc
    from fastapi.testclient import TestClient
    from pfa import testing
    server._FAKE = testing.FakeLLM(fail={"claude", "codex"})   # 요약 없이 만든 브리핑(ready_degraded)
    with TestClient(server.app) as c:
        _connect(c)
        keyring.set_password(server.SERVICE, "discord_webhook_url", U404)   # 보내기가 실패하는 웹훅
        run = _ready(c)
        _settle(server)
        assert run["status"] == "ready_degraded"
        assert c.get(f"/api/briefings/{run['id']}").status_code == 200    # 보내기가 실패해도 브리핑은 그대로
        last = c.get("/api/notify").json()["last"]
        assert last == {**last, "ok": False, "error": "웹훅 없음", "test": False, "run_id": run["id"]}
        _connect(c)
        server._FAKE = testing.FakeLLM()
        assert c.post(f"/api/briefings/{run['id']}/resummarize").json() == {"ok": True}
        _wait(c, "/api/briefings", lambda d: not d["job"] and d["runs"][0]["status"] == "ready")
        _settle(server)
        assert _sent(server) == []
        c.post("/api/notify/settings", json={"enabled": False})
        server.pipeline().store.put("notify_sent", [])
        server.notify_run(run["id"])
        assert _sent(server) == []


def test_degraded_briefing_is_sent_by_titles(disc):
    server = disc
    from fastapi.testclient import TestClient
    from pfa import testing
    server._FAKE = testing.FakeLLM(fail={"claude", "codex"})
    with TestClient(server.app) as c:
        _connect(c)
        run = _ready(c)
        _settle(server)
        assert run["status"] == "ready_degraded"
        text = _sent(server)[0]["content"]
        assert text.split("\n")[0].endswith(" · 요약 없음") and text.count("\n· ") >= 3


def test_legacy_telegram_bot_token_is_cleaned_up(disc):
    """텔레그램 봇 알림이던 때 남은 키링 항목·저장소 이름은 끊을 때(와 연결할 때, 앱을 켤 때) 지워진다."""
    server = disc
    from fastapi.testclient import TestClient
    keyring.set_password(server.SERVICE, "tg_bot_token", "100000001:AAH_legacy_token_for_tests_only_0123456")
    with TestClient(server.app) as c:                       # 켜는 것만으로도
        assert keyring.get_password(server.SERVICE, "tg_bot_token") is None
        keyring.set_password(server.SERVICE, "tg_bot_token", "100000001:AAH_legacy_token_for_tests_only_0123456")
        server.store().put("notify_bot", {"username": "old_bot"})
        assert c.get("/api/notify").json() == {"hook": None, "enabled": False, "last": None}   # 옛 봇은 연결로 치지 않는다
        assert c.delete("/api/notify").json() == {"ok": True}                                   # 끊기도 정리한다
        assert keyring.get_password(server.SERVICE, "tg_bot_token") is None and server.store().get("notify_bot") is None
        keyring.set_password(server.SERVICE, "tg_bot_token", "100000001:AAH_legacy_token_for_tests_only_0123456")
        _connect(c)                                                                             # 연결도
        assert keyring.get_password(server.SERVICE, "tg_bot_token") is None


def test_webhook_url_never_leaks_to_responses_logs_or_files(disc, caplog):
    server = disc
    from fastapi.testclient import TestClient
    caplog.set_level(logging.DEBUG)
    bodies = []
    with TestClient(server.app) as c:
        def go(method, path, **kw):
            r = getattr(c, method)(path, **kw)
            bodies.append(r.text)
            return r
        for u in (U404, "https://evil.example/api/webhooks/100000000000000001/" + TOK, OK_URL + "x" * 40, "bot " + OK_URL):
            go("post", "/api/notify/connect", json={"url": u})
        go("post", "/api/notify/connect", json={"url": U429})
        go("post", "/api/notify/test")
        go("post", "/api/notify/connect", json={"url": OK_URL})
        # 연결이 끊긴 것처럼(예외 문자열에 주소가 섞이는 경우까지)
        import urllib.error

        def broken(method, url, payload, timeout):
            raise urllib.error.URLError(f"{url} 연결 실패")
        server.Notify.hook, real = broken, server.Notify.hook
        assert go("post", "/api/notify/test").json()["last"]["error"] == "연결 실패 · 인터넷 연결 확인"
        server.Notify.hook = real
        go("post", "/api/notify/test")
        run = _ready(c)
        _settle(server)
        go("get", "/api/notify")
        go("get", "/api/state")
        go("get", f"/api/briefings/{run['id']}")
        go("get", "/api/diagnostics")
        assert len(_sent(server)) == 3   # 시험 2번(429 뒤·정상) + 브리핑 1번
    secret_parts = [OK_URL, TOK, "100000000000000001", U404]
    for s in secret_parts:
        assert all(s not in b for b in bodies), s
        assert s not in caplog.text, s
    files = [p for p in Path(server.DATA_DIR).rglob("*") if p.is_file()]
    assert any(p.name == "pfa.db" for p in files) and any(p.name == "fake-discord.jsonl" for p in files)
    for p in files:
        raw = p.read_bytes()
        for s in secret_parts:
            assert s.encode() not in raw, p.name
    assert keyring.get_password(server.SERVICE, "discord_webhook_url") == OK_URL   # 주소는 키링에만
