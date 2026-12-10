"""F2: 두 수정 워커가 넘긴 서버 몫(대화 수·숨김 하나 풀기·숫자 경고 재계산·키 초기화·AI 시험 기억·api_id 읽기)."""
from __future__ import annotations

import json

from test_server_llm_errors_and_lock import _wait, fake, server  # noqa: F401  (pytest 고정물)


def _ready(c):
    from pfa import corpus
    chans = c.get("/api/channels").json()
    c.post("/api/channels", json={"ids": [ch["id"] for ch in chans]})
    c.post("/api/interests", json=corpus.INTERESTS)
    c.post("/api/app/open")
    _wait(c, "/api/collect/status", lambda d: d["state"] == "done")
    c.post("/api/review/done")
    return _wait(c, "/api/briefings", lambda d: d["runs"] and not d["job"])["runs"][0]


def test_runs_count_questions_and_one_muted_entity_comes_back(fake):
    server = fake
    from fastapi.testclient import TestClient
    from pfa import testing
    server._FAKE = testing.FakeLLM()   # 요약된 브리핑(관심 종목 칸이 있게)
    with TestClient(server.app) as c:
        run = _ready(c)
        assert run["questions"] == 0
        c.post(f"/api/briefings/{run['id']}/chat", json={"text": "지금 주가 얼마야?"})
        _wait(c, f"/api/briefings/{run['id']}/chat", lambda d: not d["pending"])
        assert c.get("/api/briefings").json()["runs"][0]["questions"] == 1
        v = c.get(f"/api/briefings/{run['id']}").json()
        garam = next(i for s in v["sections"] if s["key"] == "watch" for i in s["items"])
        name = garam["focus"]
        st = server.store()
        cols = [r[1] for r in st.q("PRAGMA table_info(briefing_items)") if r[1] != "id"]
        other = st.x(f"INSERT INTO briefing_items({', '.join(cols)}) SELECT {', '.join(cols)} FROM briefing_items WHERE id = ?",
                     (garam["id"],))
        for iid in (garam["id"], other):
            c.post("/api/feedback", json={"item_id": iid, "value": "irrelevant"})
        muted = c.get("/api/muted").json()["items"]
        assert [m["name"] for m in muted] == [name]
        assert c.get(f"/api/briefings/{run['id']}").json()["muted"][0]["name"] == name  # 최신 브리핑은 지금 숨김
        assert c.delete(f"/api/muted/{muted[0]['id']}").json() == {"ok": True}
        assert c.get("/api/muted").json()["items"] == []
        # 지난 브리핑은 그때 숨긴 종목만(그 브리핑을 만들 때는 숨김이 없었다)
        for iid in (garam["id"], other):
            c.post("/api/feedback", json={"item_id": iid, "value": "irrelevant"})
        st.x("INSERT INTO runs(trigger, status, window_start, window_end, started_at, stats) VALUES('manual', 'ready', '', '', '', '{}')")
        assert c.get(f"/api/briefings/{run['id']}").json()["muted"] == []


def test_stale_number_warning_is_rechecked_on_read(fake):
    server = fake
    from fastapi.testclient import TestClient
    with TestClient(server.app) as c:
        run = _ready(c)
        v = c.get(f"/api/briefings/{run['id']}").json()
        it = v["sections"][0]["items"][0]
        body = it["sources"][0]["excerpt"].splitlines()[0]
        st = server.store()
        st.x("UPDATE briefing_items SET summary = ?, mismatch = ? WHERE id = ?",
             (body, json.dumps([{"value": "13", "source": None}]), it["id"]))
        again = next(i for s in c.get(f"/api/briefings/{run['id']}").json()["sections"] for i in s["items"] if i["id"] == it["id"])
        assert again["mismatch"] == []


def test_key_reset_keeps_channels_until_another_account(server):
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    with TestClient(server.app) as c:
        st = server.store()
        st.set_selected([{"id": 7, "title": "가나 뉴스", "username": "gana"}])
        server.me_dict(SimpleNamespace(id=100, first_name="가", last_name=None, username="a"))
        assert c.delete("/api/keys").json() == {"ok": True}
        assert len(server.load_selected()) == 1                   # 키 초기화만으로는 채널 선택이 남는다
        server.me_dict(SimpleNamespace(id=100, first_name="가", last_name=None, username="a"))
        assert len(server.load_selected()) == 1                   # 같은 계정
        server.me_dict(SimpleNamespace(id=200, first_name="나", last_name=None, username="b"))
        assert server.load_selected() == []                       # 다른 계정이면 지운다
        assert c.get("/api/keys").json() == {"api_id": "12345678", "has_hash": True}


def test_ai_result_survives_restart(fake, monkeypatch):
    server = fake
    import importlib
    r = server.llm_caller("claude", "sonnet", "p", 5)
    assert r["ok"] is False
    assert server.LLM.tests["claude"]["ok"] is False and server.LLM.tests["claude"]["error"] == "구독 사용 한도 도달"
    again = importlib.reload(server)
    monkeypatch.setattr(again, "load_keys", lambda: (12345678, "0" * 32))
    assert again.LLM.tests["claude"]["error"] == "구독 사용 한도 도달"
    again.note_llm_result("claude", None, None)
    assert "claude" not in importlib.reload(again).LLM.tests
