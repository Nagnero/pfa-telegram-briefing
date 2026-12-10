"""J: 항목 평가와 '더 알려줘'가 따로 남는 API(본문은 예전 그대로), 브리핑 목록의 대표 이름(runs[].names)."""
from __future__ import annotations

from test_server_runs_keys_ai_state import _ready
from test_server_llm_errors_and_lock import fake, server  # noqa: F401  (pytest 고정물)


def _item(c, run_id, item_id):
    v = c.get(f"/api/briefings/{run_id}").json()
    return next(i for s in v["sections"] for i in s["items"] if i["id"] == item_id)


def test_rating_and_more_are_independent_with_old_request_bodies(fake):
    server = fake
    from fastapi.testclient import TestClient
    from pfa import testing
    server._FAKE = testing.FakeLLM()
    with TestClient(server.app) as c:
        run = _ready(c)
        v = c.get(f"/api/briefings/{run['id']}").json()
        it = v["sections"][0]["items"][0]
        assert it["feedback"] is None and it["more"] is False
        post = lambda value: c.post("/api/feedback", json={"item_id": it["id"], "value": value, "reason": None}).json()  # noqa: E731
        state = lambda: ((x := _item(c, run["id"], it["id"]))["feedback"], x["more"])  # noqa: E731
        assert post("useful") == {"ok": True}
        assert post("more") == {"ok": True}
        assert state() == ({"value": "useful", "reason": None}, True)   # 유용이 남는다(예전에는 사라졌다)
        post("none")                                                       # 평가만 풀린다
        assert state() == (None, True)
        post("irrelevant")
        assert state() == ({"value": "irrelevant", "reason": None}, True)
        post("more")                                                       # 다시 눌러도 그대로
        assert state() == ({"value": "irrelevant", "reason": None}, True)
        post("useful")
        assert state() == ({"value": "useful", "reason": None}, True)
        # 다른 항목은 그대로, 틀린 값은 400
        other = v["sections"][0]["items"][1] if len(v["sections"][0]["items"]) > 1 else v["sections"][1]["items"][0]
        assert (_item(c, run["id"], other["id"])["feedback"], _item(c, run["id"], other["id"])["more"]) == (None, False)
        assert c.post("/api/feedback", json={"item_id": it["id"], "value": "bad"}).status_code == 400
        st = server.store()
        assert [(r["value"], r["kind"]) for r in st.q("SELECT value, kind FROM feedback WHERE item_id = ? ORDER BY id", (it["id"],))] == [
            ("useful", "rate"), ("more", "more"), ("none", "rate"), ("irrelevant", "rate"), ("more", "more"), ("useful", "rate")]


def test_unmute_one_clears_irrelevant_but_keeps_more(fake):
    server = fake
    from fastapi.testclient import TestClient
    from pfa import testing
    server._FAKE = testing.FakeLLM()
    with TestClient(server.app) as c:
        run = _ready(c)
        v = c.get(f"/api/briefings/{run['id']}").json()
        garam = next(i for s in v["sections"] if s["key"] == "watch" for i in s["items"])
        st = server.store()
        cols = [r[1] for r in st.q("PRAGMA table_info(briefing_items)") if r[1] != "id"]
        other = st.x(f"INSERT INTO briefing_items({', '.join(cols)}) SELECT {', '.join(cols)} FROM briefing_items WHERE id = ?",
                     (garam["id"],))
        c.post("/api/feedback", json={"item_id": garam["id"], "value": "more"})
        for iid in (garam["id"], other):
            c.post("/api/feedback", json={"item_id": iid, "value": "irrelevant"})
        muted = c.get("/api/muted").json()["items"]
        assert [m["name"] for m in muted] == [garam["focus"]]
        # 무관 뒤에 더 알려줘 → 누적이 지워진다(무관 표시는 남음)
        c.post("/api/feedback", json={"item_id": other, "value": "more"})
        assert c.get("/api/muted").json()["items"] == []
        it = _item(c, run["id"], garam["id"])
        assert it["feedback"]["value"] == "irrelevant" and it["more"] is True
        # 다시 무관 두 번 → 숨김 → 그 종목만 다시 보기: 무관만 풀리고 물었음은 남는다
        c.post("/api/feedback", json={"item_id": garam["id"], "value": "none"})
        for iid in (garam["id"], other):
            c.post("/api/feedback", json={"item_id": iid, "value": "irrelevant"})
        muted = c.get("/api/muted").json()["items"]
        assert [m["name"] for m in muted] == [garam["focus"]]
        assert c.delete(f"/api/muted/{muted[0]['id']}").json() == {"ok": True}
        assert c.get("/api/muted").json()["items"] == []
        it = _item(c, run["id"], garam["id"])
        assert it["feedback"] is None and it["more"] is True


def test_runs_carry_representative_names(fake):
    server = fake
    from fastapi.testclient import TestClient
    from pfa import testing
    server._FAKE = testing.FakeLLM()
    with TestClient(server.app) as c:
        run = _ready(c)
        v = c.get(f"/api/briefings/{run['id']}").json()
        want = list(dict.fromkeys(i["focus"] for s in v["sections"] if s["key"] != "topic" for i in s["items"] if i["focus"]))
        runs = c.get("/api/briefings").json()["runs"]
        assert runs[0]["names"] == want and want
        # 기존 필드 이름은 그대로
        assert set(runs[0]) >= {"id", "status", "trigger", "created_at", "window_start", "window_end", "items", "questions"}
