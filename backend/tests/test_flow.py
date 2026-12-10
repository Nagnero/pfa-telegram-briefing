"""화면 계약으로 끝까지: 가짜 텔레그램(PFA_FAKE_TG) + 가짜 AI(PFA_FAKE_LLM) 로
앱 열기 → 첫 수집 → 검토 확정 → 첫 브리핑 → 피드백 → 이어서 질문 → 코어를 다시 켜도 그대로.
"""
import importlib
import sys
import time
import uuid
from pathlib import Path

import keyring
import pytest

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture()
def fake(tmp_path, monkeypatch):
    service = f"PFA-test-{uuid.uuid4().hex[:8]}"
    for k, v in {"PFA_KEYRING_SERVICE": service, "PFA_DATA_DIR": str(tmp_path / "data"),
                 "PFA_INTERESTS_PATH": str(tmp_path / "interests.yaml"), "PFA_NO_BROWSER": "1",
                 "PFA_FAKE_TG": "1", "PFA_FAKE_LLM": "1", "PFA_TICK_SECONDS": "3600", "PFA_COLLECT_GAP": "0.05"}.items():
        monkeypatch.setenv(k, v)
    sys.path.insert(0, str(BACKEND))
    import server
    server = importlib.reload(server)
    yield server
    for name in ("tg_api_id", "tg_api_hash"):
        try:
            keyring.delete_password(service, name)
        except keyring.errors.PasswordDeleteError:
            pass


def wait(c, path, cond, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        d = c.get(path).json()
        if cond(d):
            return d
        time.sleep(0.1)
    raise AssertionError(f"시간 초과: {path} {d}")


def test_full_flow_and_restore(fake):
    server = fake
    from fastapi.testclient import TestClient
    from pfa import corpus
    with TestClient(server.app) as c:
        c.post("/api/keys", json={"api_id": "12345678", "api_hash": "0123456789abcdef0123456789abcdef"})
        assert c.get("/api/state").json()["logged_in"] is True
        chans = c.get("/api/channels").json()
        assert len(chans) == len(corpus.CHANNELS)
        assert c.post("/api/channels", json={"ids": [ch["id"] for ch in chans]}).json()["count"] == len(chans)
        assert c.post("/api/interests", json=corpus.INTERESTS).json()["ok"] is True
        # 첫 실행 끝 → 앱 열기 → 첫 수집(7일)
        assert c.post("/api/app/open").json() == {"ok": True}
        st = wait(c, "/api/collect/status", lambda d: d["state"] == "done")
        assert st["review_pending"] is True and len(st["rows"]) == len(chans) and sum(r["total"] for r in st["rows"]) >= 200
        assert c.get("/api/briefings").json()["runs"] == []
        # 검토: 코인 채널을 빼고 확정 → 첫 브리핑
        coin = next(ch["id"] for ch in chans if ch["title"] == "코인 새벽반")
        c.post("/api/channels", json={"ids": [ch["id"] for ch in chans if ch["id"] != coin]})
        assert c.post("/api/review/done").json() == {"ok": True, "started": True}
        b = wait(c, "/api/briefings", lambda d: d["runs"] and d["job"] is None)
        run = b["runs"][-1]
        assert run["status"] == "ready" and b["review_pending"] is False
        v = c.get(f"/api/briefings/{run['id']}").json()
        assert v["sections"][0]["key"] == "watch" and v["stats"]["items"] >= 5
        items = [i for s in v["sections"] for i in s["items"]]
        assert all(i["sources"] for i in items)
        assert not any(s["channel"] == "코인 새벽반" for i in items for s in i["sources"])
        # 피드백
        it = items[0]
        assert c.post("/api/feedback", json={"item_id": it["id"], "value": "irrelevant", "reason": "entity"}).json() == {"ok": True}
        assert c.post("/api/feedback", json={"item_id": it["id"], "value": "bad"}).status_code == 400
        # 이어서 질문(항목에서)
        r = c.post(f"/api/briefings/{run['id']}/chat", json={"text": "더 알려줘", "item_id": it["id"]}).json()
        th = wait(c, f"/api/briefings/{run['id']}/chat", lambda d: not d["pending"] and d["messages"])
        assert th["messages"][-1]["id"] == r["message_id"] and th["messages"][-1]["status"] == "done"
        assert th["messages"][-1]["sources"]
        # 웹 검색을 켠 질문: 저장된 글 + 웹 출처(https 만 남는다), 호출 기록에 웹 표시
        r = c.post(f"/api/briefings/{run['id']}/chat", json={"text": "세종바이오 임상 일정", "web": True}).json()
        th = wait(c, f"/api/briefings/{run['id']}/chat", lambda d: not d["pending"] and d["messages"][-1]["id"] == r["message_id"])
        q, a = th["messages"][-2], th["messages"][-1]
        assert q["web"] is True and a["status"] == "done"
        webs = [w for p in a["parts"] for w in p.get("web", [])]
        assert webs == [{"url": "https://news.example.com/a/123", "title": "가상 경제 기사 <b>제목</b>", "site": "news.example.com"}]
        diag = c.get("/api/diagnostics").json()
        assert diag["llm_24h"]["calls"] == 3 and diag["llm_24h"]["web"] == 1 and diag["messages"] >= 200
        # 시세 질문은 웹 검색을 켜도 AI 를 부르지 않는다
        c.post(f"/api/briefings/{run['id']}/chat", json={"text": "한빛전자 지금 주가 얼마야", "web": True})
        th = wait(c, f"/api/briefings/{run['id']}/chat", lambda d: not d["pending"])
        assert th["messages"][-1]["parts"][0]["text"] == "시세·매매 판단 없음"
        assert c.get("/api/diagnostics").json()["llm_24h"]["calls"] == 3
        # 수동 '새 글 읽고 만들기': 새로 읽은 글이 없으면 브리핑을 만들지 않고 그 사실만 남긴다
        b0 = c.get("/api/briefings").json()
        assert b0["pending"] == {"messages": 0, "since": v["window_end"]}
        assert c.post("/api/briefings/run").json() == {"ok": True}
        assert c.post("/api/briefings/run").status_code == 409
        b = wait(c, "/api/briefings", lambda d: d["job"] is None and d["last"] and d["last"]["kind"] == "brief" and d["last"]["run_id"] != run["id"])
        assert len(b["runs"]) == 1 and b["last"]["skipped"] == "no_new" and b["last"]["ok"] is True
        # 채널 화면에서 뺐던 채널을 다시 넣으면 그 채널만 곧바로 읽는다
        saved = c.post("/api/channels", json={"ids": [ch["id"] for ch in chans]}).json()
        assert saved["added"] == 1 and saved["reading"] is True
        b = c.get("/api/briefings").json()
        assert b["job"] is None or (b["job"]["trigger"] == "channels" and b["job"]["total"] == 1)
        b = wait(c, "/api/briefings", lambda d: d["job"] is None and d["last"]["kind"] == "collect")
        assert b["last"]["trigger"] == "channels" and b["last"]["ok"] is True
        # 고르기 화면 숫자: 읽은 채널은 저장된 글로
        stats = c.get("/api/channels/stats").json()
        by = {r["id"]: r for r in stats["rows"]}
        assert by[coin]["source"] == "store" and by[coin]["total"] > 0
    # 코어를 다시 켜도(앱 재실행) 그대로
    server = importlib.reload(server)
    with TestClient(server.app) as c:
        b = c.get("/api/briefings").json()
        assert [x["id"] for x in b["runs"]][0] == run["id"] and b["review_pending"] is False
        v2 = c.get(f"/api/briefings/{run['id']}").json()
        it2 = next(i for s in v2["sections"] for i in s["items"] if i["id"] == it["id"])
        assert it2["feedback"] == {"value": "irrelevant", "reason": "entity"}
        th = c.get(f"/api/briefings/{run['id']}/chat").json()
        assert [m["role"] for m in th["messages"]] == ["user", "assistant"] * 3
        assert [m["web"] for m in th["messages"] if m["role"] == "user"] == [False, True, True]
        assert any(p.get("web") for p in th["messages"][3]["parts"])  # 웹 출처도 저장돼 있다
        assert c.get("/api/state").json()["collect"] == "done"
