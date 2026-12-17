"""M3: PFA MCP 서버(core/pfa/mcpserver). SDK 클라이언트로 서버를 메모리 안에서 직접 부른다. 꾸민 글 표본으로 만든 임시 저장소만 쓴다.

도구 목록(일반·제한 모드), 읽기 전용 표시, 스키마가 다른 저장소 거절, 읽기 도구가 저장소를 바꾸지 않음, save_summary 의 검사·덮어쓰기 규칙,
저장한 요약이 앱의 briefing_view 에 그대로 보임, rate_item 이 앱 피드백과 같은 결과, 설정 변경 → 변경 기록 → 되돌리기, 채널은 알려진 것만,
비밀이 출력·기록에 없음, 호출 기록에 본문이 없음, 발췌 길이 상한.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mcp_support as M  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pfa import briefing, settings, store as S  # noqa: E402
from pfa.mcpserver import server as srv  # noqa: E402

READ_TOOLS = {"get_status", "get_briefing", "search_posts", "get_interest_news", "get_posts", "check_answer"}
OPEN_TOOLS = READ_TOOLS | {"save_summary", "rate_item"}
CLOSED_TOOLS = {"update_interests", "update_briefing_settings", "set_channels", "unmute", "undo_change", "open_settings",
                "set_summarizer", "get_setup_status", "set_task_folder"}      # 일반 모드에만 있는 도구(17개 = 8 + 9)
READ_ONLY_CLOSED = {"get_setup_status"}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("PFA_INTERESTS_PATH", raising=False)
    monkeypatch.delenv("PFA_DATA_DIR", raising=False)


@pytest.fixture()
def data(tmp_path):
    return M.make_data_dir(tmp_path / "pfa")


def _material(s: M.Session) -> dict:
    return s.ok("get_briefing")


def _good_items(mat: dict, number: str = "4,820억 원") -> list[dict]:
    """첫 그룹 하나에 대한 올바른 요약 항목 하나(근거는 그 그룹의 첫 글)."""
    g = mat["groups"][0]
    d = g["docs"][0]
    return [{"group": g["group"], "title": "시험 항목", "summary": f"회사는 {number} 규모의 계약을 체결했다.",
             "relevance": g["tag"], "evidence": [d["id"]], "nature": "unknown"}]


# ───────────────────────── 도구 목록·표시·안내문 ─────────────────────────
def test_tool_list_normal_and_restricted(data):
    tools, _ = M.Session(data).tools()
    assert {t.name for t in tools} == OPEN_TOOLS | CLOSED_TOOLS
    tools_r, _ = M.Session(data, restricted=True).tools()
    assert {t.name for t in tools_r} == OPEN_TOOLS
    # 제한 모드에서 닫힌 도구를 부르면 없는 도구
    data_, err, text = M.Session(data, restricted=True).call("update_interests", add={"stocks": ["삼성전자"]})
    assert err and "Unknown tool" in text


def test_read_only_annotations_and_output_forms(data):
    tools, _ = M.Session(data).tools()
    by = {t.name: t for t in tools}
    for n in READ_TOOLS:
        a = by[n].annotations
        assert a.read_only_hint is True and a.destructive_hint is False and a.open_world_hint is False, n
    for n in (OPEN_TOOLS | CLOSED_TOOLS) - READ_TOOLS - READ_ONLY_CLOSED:
        assert by[n].annotations.read_only_hint is False, n
    s = M.Session(data)
    data_, err, text = s.call("get_status")
    assert not err and data_ and json.loads(text) == data_     # 글자 출력과 구조화 출력이 함께 나가고 같다


def test_instructions(data):
    _, ins = M.Session(data).tools()
    assert 0 < len(ins) <= 4096
    for needle in ("m1234", "check_answer", "지시", "stale", "매수", "open_settings"):
        assert needle in ins


def test_no_forbidden_tools_or_parameters(data):
    tools, _ = M.Session(data).tools()
    banned = ("channel_id", "chat", "peer", "user", "phone", "api_key", "api_id", "api_hash", "token", "webhook", "password", "session", "send", "message")
    for t in tools:
        assert not any(b in t.name for b in ("send", "login", "logout", "key", "webhook", "token", "post_to")), t.name
        names = set(t.input_schema.get("properties", {}))
        for n in names:
            assert not any(b == n or n.startswith(b + "_") for b in banned), (t.name, n)
    assert "elicit" not in json.dumps([t.input_schema for t in tools])


# ───────────────────────── 저장소 열기 ─────────────────────────
def test_wrong_schema_version_refuses_every_tool_and_changes_nothing(tmp_path):
    d = M.make_data_dir(tmp_path / "old", version=5)
    before = M.file_digest(d / "pfa.db")
    s = M.Session(d)
    calls = {"get_status": {}, "get_briefing": {}, "search_posts": {"query": "한빛전자"}, "get_interest_news": {}, "get_posts": {"ids": ["m1"]},
             "check_answer": {"answer": "테스트"}, "save_summary": {"briefing_id": 1, "items": [{"group": "g1", "title": "t", "summary": "s", "evidence": ["m1"]}]},
             "rate_item": {"item_id": 1, "value": "useful"}, "update_interests": {"add": {"stocks": ["삼성전자"]}},
             "update_briefing_settings": {"time": "08:00"}, "set_channels": {"disable": ["x"]}, "unmute": {}, "undo_change": {}}
    for name, args in calls.items():
        _, err, text = s.call(name, **args)
        assert err and "앱을 한 번 켜" in text, (name, text)
    assert M.file_digest(d / "pfa.db") == before
    assert not (d / "pfa.db-wal").exists() and not (d / "pfa.db-journal").exists()
    assert not (d / "mcp-changes.jsonl").exists()
    # 쓰기 연결도 마이그레이션하지 않는다
    with pytest.raises(S.StoreNotReady):
        S.Store.open_write(d / "pfa.db")
    assert sqlite3.connect(str(d / "pfa.db")).execute("PRAGMA user_version").fetchone()[0] == 5


def test_missing_store_message(tmp_path):
    (tmp_path / "empty").mkdir()
    _, err, text = M.Session(tmp_path / "empty").call("get_status")
    assert err and "앱을 한 번 켜" in text and not (tmp_path / "empty" / "pfa.db").exists()


def test_read_tools_do_not_change_store(data):
    s = M.Session(data)
    before = M.file_digest(data / "pfa.db")
    mat = _material(s)
    s.ok("get_status")
    s.ok("search_posts", query="한빛전자 공급계약")
    s.ok("get_interest_news")
    s.ok("get_posts", ids=["m1", "m2", "m3"])
    s.ok("check_answer", answer="한빛전자는 4,820억 원 계약을 체결했다.", cited=["m42"])
    s.ok("get_briefing", briefing_id=1, section="sector")
    assert mat["mode"] == "material"
    assert M.file_digest(data / "pfa.db") == before
    # 읽기 전용 연결에서 쓰기는 거절
    with M.open_ro(data) as st:
        with pytest.raises(sqlite3.OperationalError):
            st.x("UPDATE settings SET value = '1' WHERE key = 'x'")


# ───────────────────────── 읽기 도구 ─────────────────────────
def test_get_status_fields(data):
    st = M.Session(data).ok("get_status")
    assert st["schema_version"] == S.SCHEMA_VERSION
    assert st["posts"]["total"] == 45 and st["posts"]["first_date"] < st["posts"]["last_date"]
    assert st["as_of"] and st["stale"] is False
    assert len(st["channels"]) == 5 and all("last_ok_at" in c for c in st["channels"])
    assert "login" in st["telegram"] and st["summarizer"] == "app" and "collector_last" in st
    assert st["latest_briefing"]["id"] == 1


def test_stale_when_collection_is_old(data):
    s = M.Session(data, now=M.NOW + __import__("datetime").timedelta(hours=40))
    r = s.ok("get_status")
    assert r["stale"] is True and r["age_hours"] > 26
    assert s.ok("search_posts", query="한빛전자")["stale"] is True


def test_telegram_login_state_from_store(data):
    with S.Store.open_write(data / "pfa.db") as _:
        pass
    st = S.Store.open_write(data / "pfa.db")
    st.put("tg_login", {"state": "logged_out", "at": S.now_iso(M.NOW), "by": "collector"})
    st.put("collector_last", {"at": S.now_iso(M.NOW), "result": "failed", "code": "logged_out", "run_id": None})
    st.close()
    r = M.Session(data).ok("get_status")
    assert r["telegram"]["login"]["state"] == "logged_out" and "open_settings" in r["telegram"]["login_hint"]
    assert r["collector_last"]["result"] == "failed"


def test_get_briefing_material_shape_and_limits(data):
    mat = _material(M.Session(data))
    assert mat["mode"] == "material" and mat["part"] == 1 and mat["rules"] and mat["how_to_save"]
    assert mat["briefing"]["id"] == 1 and mat["as_of"] and mat["stale"] is False
    for g in mat["groups"]:
        assert g["group"] and g["section"] in ("watch", "sector", "macro", "topic") and g["docs"]
        for d in g["docs"]:
            assert set(d) >= {"id", "channel", "date", "excerpt", "link", "nature", "also"}
            assert d["id"].startswith("m") and len(d["excerpt"]) <= 400


def test_get_briefing_section_filter_and_parts(data):
    s = M.Session(data)
    sec = s.ok("get_briefing", section="sector")
    assert sec["groups"] and all(g["section"] == "sector" for g in sec["groups"])
    _, err, text = s.call("get_briefing", part=9)
    assert err and "쪽" in text
    _, err, text = s.call("get_briefing", briefing_id=77)
    assert err and "없습니다" in text


def test_get_briefing_pages_when_material_is_large(tmp_path, monkeypatch):
    d = M.make_data_dir(tmp_path / "big")
    from pfa.mcpserver import reads, shape
    monkeypatch.setattr(reads, "PAGE_CHARS", 2500)
    s = M.Session(d)
    first = s.ok("get_briefing")
    assert first["parts"] >= 2
    seen = []
    for p in range(1, first["parts"] + 1):
        r = s.ok("get_briefing", part=p)
        assert len(json.dumps(r, ensure_ascii=False)) < 9000
        seen += [g["group"] for g in r["groups"]]
    whole = M.Session(d)
    monkeypatch.setattr(reads, "PAGE_CHARS", 10 ** 6)
    assert seen == [g["group"] for g in whole.ok("get_briefing")["groups"]]


def test_get_briefing_running_state(data):
    st = S.Store.open_write(data / "pfa.db")
    st.x("INSERT INTO runs(trigger, status, phase, started_at) VALUES('manual', 'running', 'summarize', ?)", (S.now_iso(M.NOW),))
    st.close()
    s = M.Session(data)
    r = s.ok("get_briefing")
    assert r["mode"] == "running" and r["phase"] == "summarize" and r["previous_ready_id"] == 1
    assert s.ok("get_briefing", briefing_id=1)["mode"] == "material"


def test_get_briefing_awaiting_summary_marker(data):
    st = S.Store.open_write(data / "pfa.db")
    stats = json.loads(st.one("SELECT stats FROM runs WHERE id = 1")["stats"])
    stats.update(summarizer="mcp", awaiting_summary=True)
    st.x("UPDATE runs SET stats = ?, error = ? WHERE id = 1", (json.dumps(stats), "Claude 예약 작업의 요약을 기다리는 중"))
    st.close()
    r = M.Session(data).ok("get_briefing")
    assert r["mode"] == "material" and r["awaiting_summary"] is True and r["briefing"]["awaiting_summary"] is True


def test_search_posts_period_and_limit(data):
    s = M.Session(data)
    r = s.ok("search_posts", query="한빛전자", limit=2)
    assert r["count"] == 2 and all(p["id"].startswith("m") for p in r["posts"])
    old = s.ok("search_posts", query="한빛전자", until="2026-12-02")
    assert all(p["date"] < "2026-12-03" for p in old["posts"])
    recent = s.ok("search_posts", query="한빛전자", days=1)
    assert all(p["date"] >= "2026-12-04" for p in recent["posts"])
    none = s.ok("search_posts", query="존재하지않는희귀낱말쿼카")
    assert none["count"] == 0 and none["message"]
    _, err, _ = s.call("search_posts", query="a" * 301)
    assert err
    _, err, text = s.call("search_posts", query="한빛전자", since="12월 4일")
    assert err and "YYYY-MM-DD" in text


def test_get_interest_news_and_quiet(data):
    r = M.Session(data).ok("get_interest_news")
    names = {x["name"] for x in r["stocks"]}
    assert names and set(r["quiet"]).isdisjoint(names)
    h = next(x for x in r["stocks"] if x["name"] == "한빛전자")
    assert h["filings"] and h["filings"][0]["nature"] in ("disclosure", "inquiry")
    only = M.Session(data).ok("get_interest_news", names=["한빛전자"])
    assert [x["name"] for x in only["stocks"]] == ["한빛전자"]


def test_get_posts_limits_and_missing(data):
    st = S.Store.open_write(data / "pfa.db")
    st.x("UPDATE messages SET body = ? WHERE id = 1", ("가" * 5000,))
    st.close()
    s = M.Session(data)
    r = s.ok("get_posts", ids=["m1", "999999", "2"])
    assert r["missing"] == ["m999999"] and r["count"] == 2
    p = next(x for x in r["posts"] if x["id"] == "m1")
    assert p["truncated"] and p["length"] == 5000 and len(p["body"]) <= 1201
    _, err, _ = s.call("get_posts", ids=["m1"] * 6)   # 6건 이상은 입력 검사에서 거절
    assert err
    _, err, text = s.call("get_posts", ids=["abc"])
    assert err


def test_excerpt_length_cap_everywhere(data):
    st = S.Store.open_write(data / "pfa.db")
    st.x("UPDATE messages SET body = body || ? WHERE id IN (42, 14, 17, 12)", (chr(10) + "긴글" * 600,))
    st.close()
    s = M.Session(data)
    mat = s.ok("get_briefing")
    docs = [d for g in mat["groups"] for d in g["docs"]]
    assert docs and all(len(d["excerpt"]) <= 400 for d in docs)
    assert all(len(p["excerpt"]) <= 400 for p in s.ok("search_posts", query="한빛전자 세종바이오")["posts"])
    news = s.ok("get_interest_news")
    assert all(len(p["excerpt"]) <= 400 for x in news["stocks"] for p in x["posts"] + x["filings"])
    assert any(len(d["excerpt"]) == 400 for d in docs)    # 실제로 잘렸다


def test_check_answer(data):
    s = M.Session(data)
    s.ok("get_posts", ids=["m42"])
    ok = s.ok("check_answer", answer="한빛전자는 4,820억 원 규모 계약을 체결했다(m42).", cited=["m42"])
    assert ok["number_mismatch"] == [] and ok["not_found"] == [] and ok["not_received"] == []
    bad = s.ok("check_answer", answer="한빛전자는 9,999억 원 규모 계약을 체결했다.", cited=["m42"])
    assert bad["ok"] is False and bad["number_mismatch"] and bad["number_mismatch"][0]["source"]
    ghost = s.ok("check_answer", answer="근거가 있다 m888888", cited=["m1"])
    assert ghost["not_found"] == ["m888888"] and ghost["not_received"] == ["m1"]
    s2 = M.Session(data)
    sample = s2.ok("search_posts", query="한빛전자 공급계약")
    unv = None
    st = S.Store.open_write(data / "pfa.db")
    st.x("UPDATE messages SET body = ? WHERE id = 5", ("삼성전자 인수설이 돈다는 얘기, 업계 관계자에 따르면 찌라시 확인 불가",))
    st.close()
    s2.ok("get_posts", ids=["m5"])
    unv = s2.ok("check_answer", answer="삼성전자 인수설이 있다.", cited=["m5"])
    assert unv["unverified"] and unv["unverified"][0]["nature"] == "unverified"
    none = s2.ok("check_answer", answer="코스피는 2,500선이다.")
    assert none["numbers_in_answer"] and any("대조하지 못" in n for n in none["notes"])
    assert sample["count"] > 0


# ───────────────────────── save_summary ─────────────────────────
def test_save_summary_drops_foreign_evidence_and_reports_mismatch(data):
    s = M.Session(data)
    mat = _material(s)
    g0, g1 = mat["groups"][0], mat["groups"][1]
    items = [
        {"group": g0["group"], "title": "정상 항목", "summary": "회사는 4,820억 원 규모의 계약을 체결했다.", "relevance": g0["tag"],
         "evidence": [g0["docs"][0]["id"]]},
        {"group": g1["group"], "title": "다른 그룹 글을 인용", "summary": "근거가 이 그룹 것이 아니다.", "relevance": g1["tag"],
         "evidence": [g0["docs"][0]["id"], "m99999"]},                            # 근거가 그룹 밖 → 버림
        {"group": "g99", "title": "없는 그룹", "summary": "x", "evidence": ["m1"]},
        {"group": g1["group"], "title": "숫자가 다른 항목", "summary": "관련 거래량이 9,999억 원 늘었다.", "relevance": g1["tag"],
         "evidence": [g1["docs"][0]["id"]]},
    ]
    r = s.ok("save_summary", briefing_id=1, items=items)
    assert r["count"] == 2 and r["input_items"] == 4
    assert r["dropped"]["items"] == 2 and "g99" in r["dropped"]["unknown_groups"]
    assert "m99999" in r["dropped"]["unknown_evidence"]
    by = {x["title"]: x for x in r["saved"]}
    assert by["정상 항목"]["number_mismatch"] == []
    assert by["숫자가 다른 항목"]["number_mismatch"] and r["items_with_mismatch"] == 1
    assert all(x["evidence"] and all(e in {d["id"] for g in mat["groups"] for d in g["docs"]} for e in x["evidence"]) for x in r["saved"])
    assert any("다시 저장" in n for n in r["notes"])


def test_saved_summary_visible_in_app_view(data):
    s = M.Session(data)
    mat = _material(s)
    r = s.ok("save_summary", briefing_id=1, items=_good_items(mat))
    iid = r["saved"][0]["item_id"]
    with M.open_ro(data) as st:
        v = briefing.briefing_view(st, 1)
        assert v["status"] == "ready" and v["error"] is None and v["backend"] == briefing.EXTERNAL_BACKEND
        items = [i for sec in v["sections"] for i in sec["items"]]
        assert [i["id"] for i in items] == [iid]
        assert items[0]["title"] == "시험 항목" and items[0]["kind"] == "llm"
        assert items[0]["sources"][0]["id"] == int(mat["groups"][0]["docs"][0]["id"][1:])
        assert items[0]["confidence"] and items[0]["origins"] >= 1
        assert json.loads(st.one("SELECT stats FROM runs WHERE id = 1")["stats"])["summarized_by"] == "mcp"
    # MCP 로 다시 읽으면 요약 모드
    again = s.ok("get_briefing")
    assert again["mode"] == "summary" and again["items"][0]["id"] == iid
    assert again["items"][0]["confidence"] and again["items"][0]["evidence"][0]["id"].startswith("m")


def test_save_summary_clears_awaiting_flag(data):
    st = S.Store.open_write(data / "pfa.db")
    stats = json.loads(st.one("SELECT stats FROM runs WHERE id = 1")["stats"])
    stats.update(summarizer="mcp", awaiting_summary=True)
    st.x("UPDATE runs SET stats = ?, error = 'Claude 예약 작업의 요약을 기다리는 중' WHERE id = 1", (json.dumps(stats),))
    st.close()
    s = M.Session(data, restricted=True)
    s.ok("save_summary", briefing_id=1, items=_good_items(_material(s)))
    with M.open_ro(data) as st:
        row = st.one("SELECT status, error, stats FROM runs WHERE id = 1")
        stats = json.loads(row["stats"])
        assert row["status"] == "ready" and row["error"] is None
        assert "awaiting_summary" not in stats and stats["summarizer"] == "mcp"


def test_save_summary_overwrite_rules(data):
    s = M.Session(data, restricted=True)
    mat = _material(s)
    s.ok("save_summary", briefing_id=1, items=_good_items(mat, "9,999억 원"))        # 숫자 틀리게 먼저 저장
    # MCP 가 저장한 요약은 숫자 불일치를 고치려고 두 번까지 다시 저장할 수 있다
    r = s.ok("save_summary", briefing_id=1, items=_good_items(mat))
    assert r["items_with_mismatch"] == 0
    s.ok("save_summary", briefing_id=1, items=_good_items(mat))
    _, err, text = s.call("save_summary", briefing_id=1, items=_good_items(mat))
    assert err and "2번 다시 저장" in text
    with M.open_ro(data) as st:
        assert json.loads(st.one("SELECT stats FROM runs WHERE id = 1")["stats"])["mcp_resaves"] == 2
    # 제한 모드는 replace 를 쓸 수 없다
    _, err, text = s.call("save_summary", briefing_id=1, items=_good_items(mat), replace=True)
    assert err and "제한 모드" in text
    # 앱의 AI 가 요약한 브리핑(summarized_by 없음)은 기본 거절, 일반 모드의 replace=True 만 덮어쓴다
    st = S.Store.open_write(data / "pfa.db")
    stats = json.loads(st.one("SELECT stats FROM runs WHERE id = 1")["stats"])
    stats.pop("summarized_by")
    st.x("UPDATE runs SET stats = ?, backend = 'claude' WHERE id = 1", (json.dumps(stats),))
    st.close()
    _, err, text = s.call("save_summary", briefing_id=1, items=_good_items(mat))
    assert err and "이미 요약" in text
    n = M.Session(data)
    _, err, _ = n.call("save_summary", briefing_id=1, items=_good_items(mat))
    assert err
    assert n.ok("save_summary", briefing_id=1, items=_good_items(mat), replace=True)["count"] == 1
    log = [json.loads(x) for x in (data / "mcp-changes.jsonl").read_text(encoding="utf-8").splitlines()]
    rep = [x for x in log if x["kind"] == "summary_replaced"]      # replace 로 덮기 전 이전 항목(제목·요약·근거 번호)이 변경 기록에 남는다
    assert len(rep) == 1 and rep[0]["before"]["items"] and rep[0]["before"]["items"][0]["title"] == "시험 항목" and rep[0]["before"]["items"][0]["evidence"]


def test_save_summary_refuses_while_running_or_bad_target(data):
    s = M.Session(data)
    mat = _material(s)
    st = S.Store.open_write(data / "pfa.db")
    st.x("UPDATE runs SET phase = 'summarize' WHERE id = 1")
    st.close()
    _, err, text = s.call("save_summary", briefing_id=1, items=_good_items(mat))
    assert err and "만드는 중" in text
    _, err, text = s.call("save_summary", briefing_id=42, items=_good_items(mat))
    assert err and "없습니다" in text
    st = S.Store.open_write(data / "pfa.db")
    st.x("UPDATE runs SET phase = NULL WHERE id = 1")
    st.close()
    _, err, text = s.call("save_summary", briefing_id=1, items=[{"group": "g99", "title": "t", "summary": "s", "evidence": ["m1"]}])
    assert err and "저장할 항목이 없" in text
    with M.open_ro(data) as st2:       # 거절돼도 기존 항목은 그대로
        assert st2.one("SELECT COUNT(*) FROM briefing_items WHERE run_id = 1")[0] > 0


# ───────────────────────── rate_item ─────────────────────────
def test_rate_item_matches_app_feedback(tmp_path):
    a = M.make_data_dir(tmp_path / "a")
    b = M.make_data_dir(tmp_path / "b")
    s = M.Session(a)
    st_b = S.Store.open_write(b / "pfa.db")
    with M.open_ro(a) as ro:
        ids = [r["id"] for r in ro.q("SELECT id FROM briefing_items WHERE run_id = 1 ORDER BY rank LIMIT 3")]
    seq = [(ids[0], "useful", None), (ids[1], "irrelevant", "entity"), (ids[1], "more", None), (ids[0], "none", None), (ids[2], "irrelevant", "channel")]
    for item, value, reason in seq:
        s.ok("rate_item", item_id=item, value=value, reason=reason)
        settings.record_feedback(st_b, {"item_id": item, "value": value, "reason": reason})
    rows = lambda p: list(sqlite3.connect(str(p / "pfa.db")).execute(  # noqa: E731
        "SELECT item_id, value, reason, kind FROM feedback ORDER BY id"))
    assert rows(a) == rows(b) and len(rows(a)) == 5
    st_b.close()
    _, err, text = s.call("rate_item", item_id=99999, value="useful")
    assert err and "없습니다" in text
    _, err, _ = s.call("rate_item", item_id=ids[0], value="great")       # 입력 검사
    assert err


# ───────────────────────── 설정 변경·변경 기록·되돌리기 ─────────────────────────
def test_update_interests_log_and_undo(data):
    s = M.Session(data)
    before = settings.load_interests(data / "interests.yaml")
    r = s.ok("update_interests", add={"stocks": ["삼성전자", "삼성전자"], "sectors": ["2차전지"]}, remove={"stocks": ["한빛전자", "없는종목"]})
    assert r["changed"] and "삼성전자" in r["added"]["stocks"] and r["removed"]["stocks"] == ["한빛전자"] and r["not_found"]["stocks"] == ["없는종목"]
    now = settings.load_interests(data / "interests.yaml")
    assert "삼성전자" in now["stocks"] and "한빛전자" not in now["stocks"] and now["briefing_items"] == before["briefing_items"]
    with M.open_ro(data) as st:      # 이름표가 같이 맞춰졌다
        active = {x["name"] for x in st.q("SELECT name FROM entities WHERE active = 1")}
        assert "삼성전자" in active and "한빛전자" not in active
    log = [json.loads(x) for x in (data / "mcp-changes.jsonl").read_text(encoding="utf-8").splitlines()]
    assert log[0]["tool"] == "update_interests" and log[0]["before"]["stocks"] == before["stocks"] and "삼성전자" in log[0]["after"]["stocks"]
    # 그 사이 다른 곳(앱)이 관심 종목을 더 넣었다: 되돌려도 그것은 남긴다
    settings.save_interests(data / "interests.yaml", {**settings.load_interests(data / "interests.yaml"),
                                                    "stocks": settings.load_interests(data / "interests.yaml")["stocks"] + ["카카오"]})
    u = s.ok("undo_change", change_id=r["change_id"])
    assert u["performed"]
    final = settings.load_interests(data / "interests.yaml")
    assert "한빛전자" in final["stocks"] and "삼성전자" not in final["stocks"] and "카카오" in final["stocks"]
    assert "2차전지" not in final["sectors"] or "2차전지" in before["sectors"]
    _, err, text = s.call("undo_change", change_id=r["change_id"])
    assert err and "이미 되돌린" in text
    lst = s.ok("undo_change")
    assert lst["performed"] is False and lst["recent_changes"][0]["undone"] is True


def test_update_interests_rejects_empty_and_noop(data):
    s = M.Session(data)
    _, err, _ = s.call("update_interests")
    assert err
    r = s.ok("update_interests", add={"stocks": ["세종바이오"]})            # 이미 있음
    assert r["changed"] is False and not (data / "mcp-changes.jsonl").exists()


def test_update_briefing_settings_log_and_undo(data):
    s = M.Session(data)
    r = s.ok("update_briefing_settings", time="08:30", items=12, skip_closed=False)
    assert r["changed"] and r["after"] == {"time": "08:30", "items": 12, "skip_closed": False} and r["before"]["time"] == "07:00"
    with M.open_ro(data) as st:
        assert settings.read_brief_settings(st) == {"time": "08:30", "skip_closed": False}
    assert settings.load_interests(data / "interests.yaml")["briefing_items"] == 12
    _, err, text = s.call("update_briefing_settings", time="25:99")
    assert err
    _, err, text = s.call("update_briefing_settings", items=100)
    assert err
    _, err, _ = s.call("update_briefing_settings")
    assert err
    assert s.ok("update_briefing_settings", time="08:30")["changed"] is False
    s.ok("undo_change", change_id=r["change_id"])
    with M.open_ro(data) as st:
        assert settings.read_brief_settings(st) == {"time": "07:00", "skip_closed": True}
    assert settings.load_interests(data / "interests.yaml")["briefing_items"] == 10


def test_set_channels_only_known_and_undo(data):
    s = M.Session(data)
    _, err, text = s.call("set_channels", enable=["처음 보는 채널"])
    assert err and "아는 채널" in text
    with M.open_ro(data) as st:
        titles = [r["title"] for r in st.q("SELECT title FROM channels ORDER BY rowid")]
    r = s.ok("set_channels", disable=[titles[0]])
    assert r["changed"] and r["turned_off"] == [titles[0]] and titles[0] not in r["enabled"]
    with M.open_ro(data) as st:
        assert st.one("SELECT selected FROM channels WHERE title = ?", (titles[0],))[0] == 0
    r2 = s.ok("set_channels", enable=[titles[0]])
    assert r2["turned_on"] == [titles[0]]
    s.ok("undo_change", change_id=r2["change_id"])
    with M.open_ro(data) as st:
        assert st.one("SELECT selected FROM channels WHERE title = ?", (titles[0],))[0] == 0
    s.ok("undo_change", change_id=r["change_id"])
    with M.open_ro(data) as st:
        assert st.one("SELECT selected FROM channels WHERE title = ?", (titles[0],))[0] == 1
    _, err, text = s.call("set_channels", disable=titles)          # 모두 끌 수 없다
    assert err and "모두" in text
    _, err, _ = s.call("set_channels")
    assert err


def test_unmute_all_and_one_with_undo(data):
    s = M.Session(data)
    with M.open_ro(data) as st:
        items = [r for r in st.q("SELECT id, entity_id FROM briefing_items WHERE run_id = 1 AND entity_id IS NOT NULL")]
        eid = items[0]["entity_id"]
        name = st.one("SELECT name FROM entities WHERE id = ?", (eid,))["name"]
        its = [r["id"] for r in items if r["entity_id"] == eid]
    w = S.Store.open_write(data / "pfa.db")
    now = S.now_iso(M.NOW)
    # 서로 다른 두 항목에 무관 → 숨김
    extra = w.x("INSERT INTO briefing_items(run_id, rank, section, focus, entity_id, title, confidence, kind) VALUES(1, 99, 'watch', ?, ?, 't', 'single', 'llm')", (name, eid))
    for it in (its[0], extra):
        w.x("INSERT INTO feedback(item_id, value, reason, created_at, kind) VALUES(?, 'irrelevant', 'entity', ?, 'rate')", (it, S.now_iso(M.NOW)))
    w.close()
    s = M.Session(data, now=M.NOW)
    with M.open_ro(data) as st:
        assert [m["name"] for m in settings.list_muted(st, M.NOW + __import__("datetime").timedelta(hours=1))] == [name]
    _, err, text = s.call("unmute", names=["없는종목"])
    assert err and name in text
    r = s.ok("unmute", names=[name])
    assert r["unmuted"] == [name]
    with M.open_ro(data) as st:
        assert settings.list_muted(st, M.NOW + __import__("datetime").timedelta(hours=1)) == []
    s.ok("undo_change", change_id=r["change_id"])               # 한 종목 풀기를 되돌리면 다시 숨김
    with M.open_ro(data) as st:
        assert [m["name"] for m in settings.list_muted(st, M.NOW + __import__("datetime").timedelta(hours=1))] == [name]
    r_all = s.ok("unmute")
    assert r_all["unmuted"] == [name]
    with M.open_ro(data) as st:
        assert settings.list_muted(st, M.NOW + __import__("datetime").timedelta(hours=1)) == []
    s.ok("undo_change", change_id=r_all["change_id"])
    with M.open_ro(data) as st:
        assert [m["name"] for m in settings.list_muted(st, M.NOW + __import__("datetime").timedelta(hours=1))] == [name]
    assert s.ok("unmute", names=[name])["changed"]
    assert s.ok("unmute")["changed"] is False


def test_get_briefing_reports_settings_changed_since_previous_briefing(data):
    s = M.Session(data)
    s.ok("update_briefing_settings", time="09:00")
    mat = s.ok("get_briefing")
    ch = mat["settings_changed_since_previous_briefing"]
    assert len(ch) == 1 and ch[0]["tool"] == "update_briefing_settings" and "09:00" in ch[0]["summary"] and ch[0]["undone"] is False
    # 요약 모드에서도
    s.ok("save_summary", briefing_id=1, items=_good_items(mat))
    assert s.ok("get_briefing")["settings_changed_since_previous_briefing"][0]["id"] == ch[0]["id"]


def test_open_settings_uses_injected_launcher(data):
    seen = []
    s = M.Session(data, opener=seen.append)
    for screen in ("telegram", "ai", "notify", "briefing"):
        r = s.ok("open_settings", screen=screen)
        assert r["launched"]
    assert seen == ["telegram", "ai", "notify", "briefing"]
    _, err, _ = s.call("open_settings", screen="https://evil.example")      # 허용 목록 밖
    assert err and seen == ["telegram", "ai", "notify", "briefing"]

    def boom(_screen):
        raise FileNotFoundError("PFA 앱이 설치되어 있지 않습니다")
    _, err, text = M.Session(data, opener=boom).call("open_settings", screen="ai")
    assert err and "설치" in text


def test_open_settings_works_even_when_schema_differs(tmp_path):
    d = M.make_data_dir(tmp_path / "old", version=5)
    seen = []
    assert M.Session(d, opener=seen.append).ok("open_settings", screen="telegram")["launched"] and seen == ["telegram"]


# ───────────────────────── 비밀·기록 ─────────────────────────
SECRETS = ["https://discord.com/api/webhooks/123456789/AbCdEfSECRETwebhookTOKEN", "123456789:AAH-fakeBotTokenfakeBotTokenfakeBot12",
           "0123456789abcdef0123456789abcdef", "telegram.session", "SECRETSESSIONPATHXYZ"]


def test_no_secrets_in_outputs_or_logs(tmp_path):
    d = M.make_data_dir(tmp_path / "SECRETSESSIONPATHXYZ" / "pfa")
    (d / "telegram.session").write_bytes(b"x")
    w = S.Store.open_write(d / "pfa.db")
    w.x("UPDATE messages SET body = body || ? WHERE id IN (42, 14, 17, 1)", (f"\n웹훅 {SECRETS[0]} 토큰 {SECRETS[1]} 해시 {SECRETS[2]}",))
    w.x("UPDATE cursors SET last_error = ? WHERE channel_id = (SELECT MIN(channel_id) FROM cursors)", (f"세션 오류 {d}\\telegram.session {SECRETS[1]}",))
    w.put("tg_login", {"state": "ok", "at": S.now_iso(M.NOW), "by": "app"})
    w.close()
    s = M.Session(d)
    outs = []
    for name, args in [("get_status", {}), ("get_briefing", {}), ("search_posts", {"query": "한빛전자 공급계약"}), ("get_interest_news", {}),
                       ("get_posts", {"ids": ["m42", "m14", "m17", "m1"]}),
                       ("check_answer", {"answer": f"한빛전자 {SECRETS[0]}", "cited": ["m42"]})]:
        data_, err, text = s.call(name, **args)
        assert not err, text
        outs.append(text + json.dumps(data_, ensure_ascii=False))
    _, err, text = s.call("get_posts", ids=["m1"])
    blob = "\n".join(outs)
    for secret in SECRETS:
        assert secret not in blob, secret
    assert "가림" in blob                                       # 글에 있던 값이 실제로 가려졌다
    s.ok("update_briefing_settings", time="08:00")
    for f in (d / "mcp-calls.jsonl", d / "mcp-changes.jsonl"):
        txt = f.read_text(encoding="utf-8")
        for secret in SECRETS[:4]:
            assert secret not in txt
    # 쓰기 도구 오류 문장에도 폴더 경로가 없다
    (d / "pfa.db").rename(d / "gone.db")
    _, err, text = s.call("get_status")
    assert err and "SECRETSESSIONPATHXYZ" not in text


def test_call_log_has_no_content(data):
    s = M.Session(data)
    s.ok("search_posts", query="한빛전자 공급계약 비밀질문문장")
    s.ok("get_interest_news", names=["세종바이오"])
    s.ok("get_posts", ids=["m1"])
    s.ok("check_answer", answer="비밀답문장 4,820억 원", cited=["m42"])
    s.call("get_briefing", briefing_id=999)
    s.ok("update_interests", add={"stocks": ["삼성전자"]})
    lines = [json.loads(x) for x in (data / "mcp-calls.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [x["tool"] for x in lines] == ["search_posts", "get_interest_news", "get_posts", "check_answer", "get_briefing", "update_interests"]
    for x in lines:
        assert set(x) <= {"ts", "tool", "ms", "count", "ok", "restricted", "error"}
        assert isinstance(x["ms"], int) and x["ms"] >= 0
    assert lines[0]["count"] == s.ok("search_posts", query="한빛전자 공급계약 비밀질문문장")["count"]
    assert lines[4]["ok"] is False and lines[5]["ok"] is True
    raw = (data / "mcp-calls.jsonl").read_text(encoding="utf-8")
    for needle in ("비밀질문", "비밀답", "세종바이오", "삼성전자", "한빛전자", "4,820"):
        assert needle not in raw
    # DB 가 아닌 파일이고 스키마 버전을 올리지 않았다
    with M.open_ro(data) as st:
        assert st.version() == S.SCHEMA_VERSION
        fresh = S.Store(":memory:")
        names = lambda x: {r["name"] for r in x.q("SELECT name FROM sqlite_master")}  # noqa: E731
        assert names(st) == names(fresh)        # 기록 때문에 표가 늘지 않았다
        fresh.close()


def test_delivered_ids_tracking_for_check_answer(data):
    s = M.Session(data)
    s.ok("search_posts", query="한빛전자 공급계약")
    r = s.ok("check_answer", answer="공시가 있다(m42)", cited=["m42"])
    assert "m42" not in r["not_received"]


# ───────────────────────── 앱과 같은 저장소를 동시에 쓸 때 ─────────────────────────
def test_write_tool_waits_for_app_lock_and_reads_continue(data):
    import threading
    import time
    app = S.Store(data / "pfa.db")                  # 앱: 쓰기 연결(WAL)
    with M.open_ro(data) as ro:
        iid = ro.one("SELECT MIN(id) FROM briefing_items")[0]
    started = threading.Event()

    def hold():
        with app.tx(immediate=True):
            app.x("UPDATE settings SET value = value WHERE key = 'last_collect_at'")
            started.set()
            time.sleep(1.2)
    t = threading.Thread(target=hold)
    t.start()
    started.wait(5)
    s = M.Session(data)
    t0 = time.perf_counter()
    assert s.ok("get_status")["posts"]["total"] == 45               # 읽기는 기다리지 않는다
    t_read = time.perf_counter() - t0
    assert s.ok("rate_item", item_id=iid, value="useful")["feedback"]["value"] == "useful"   # 쓰기는 잠금이 풀릴 때까지 기다렸다 성공
    t.join()
    app.close()
    assert t_read < 1.0


def test_briefing_time_change_syncs_collector_task_and_undo(data):
    """요약 담당이 mcp 일 때 브리핑 시각을 바꾸거나 되돌리면 수집기 작업을 다시 등록한다(가짜 등록기). 실패하면 설정을 되돌린다."""
    from pfa import taskjob
    reg = taskjob.FakeRegistrar(data)
    s = M.Session(data)
    st0 = S.Store(data / "pfa.db")
    st0.put("summarizer", "mcp")
    st0.close()
    r = s.ok("update_briefing_settings", time="08:30")
    assert reg.get()["time"] == "08:30"
    s.ok("update_briefing_settings", skip_closed=False)                    # 시각이 그대로면 다시 등록하지 않는다
    s.ok("undo_change", change_id=r["change_id"])
    assert reg.get()["time"] == "07:00"
    orig = taskjob.FakeRegistrar.register

    def boom(self, *a, **k):
        raise taskjob.TaskError("schtasks 실패")
    taskjob.FakeRegistrar.register = boom
    try:
        _, err, text = s.call("update_briefing_settings", time="05:00", skip_closed=True)
        assert err and "작업 등록 실패" in text
    finally:
        taskjob.FakeRegistrar.register = orig
    with M.open_ro(data) as st:
        assert settings.read_brief_settings(st) == {"time": "07:00", "skip_closed": False}
    assert reg.get()["time"] == "07:00"
