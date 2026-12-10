"""M1: 보유 종목과 관심 종목을 '관심 종목' 하나로 합친다.

- 저장소 v5 → v6: 이름표 level 과 지난 브리핑 항목 section 의 'holding' 을 'watch' 로 옮긴다(번호·피드백·대화·근거는 그대로).
- 관심 지도: 옛 파일·옛 화면의 'holdings' 는 'stocks' 앞에 합치고, 다음 저장부터 파일에 'holdings' 가 없다.
- 고르기: 합친 관심 종목 전체에 예전 보유 종목 규칙(종목당 3묶음, 모두 고름, 공시는 항목 수 상한 밖, 구역은 맨 위).
- 글자: 화면 구역 이름·AI 프롬프트·알림에 '보유 종목' 이 없다.
"""
from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pfa import briefing, notify, settings, store as S, tagging, testing  # noqa: E402
from pfa.llm import Backend  # noqa: E402

NOW = datetime(2026, 12, 3, 0, 30, tzinfo=timezone.utc)


def _v5_store(path: Path) -> None:
    """보유 종목 한빛전자(holding)와 관심 종목 세종바이오(watch), 보유 구역 항목에 피드백·대화·근거가 달린 v5 저장소."""
    db = sqlite3.connect(str(path), isolation_level=None)
    db.execute("PRAGMA journal_mode = WAL")
    for i in range(5):
        db.executescript("BEGIN;\n" + S.MIGRATIONS[i] + f"\nPRAGMA user_version = {i + 1};\nCOMMIT;")
    t = S.now_iso(NOW)
    db.execute("BEGIN")
    db.execute("INSERT INTO channels(id, title, username, selected, added_at) VALUES(1, '채널', NULL, 1, ?)", (t,))
    db.execute("INSERT INTO messages(id, channel_id, msg_id, date, body, has_media, link, junk, fetched_at) VALUES(1, 1, 1, ?, '한빛전자 공급계약', 0, 'https://t.me/x/1', 0, ?)", (t, t))
    db.execute("INSERT INTO entities(id, kind, name, level, aliases, exclude, active) VALUES(1, 'stock', '한빛전자', 'holding', '[]', '[]', 1)")
    db.execute("INSERT INTO entities(id, kind, name, level, aliases, exclude, active) VALUES(2, 'stock', '세종바이오', 'watch', '[]', '[]', 1)")
    db.execute("INSERT INTO entities(id, kind, name, level, aliases, exclude, active) VALUES(3, 'stock', '옛보유', 'holding', '[]', '[]', 0)")
    db.execute("INSERT INTO entities(id, kind, name, level, aliases, exclude, active) VALUES(4, 'sector', '반도체', 'sector', '[]', '[]', 1)")
    db.execute("INSERT INTO message_entities(message_id, entity_id) VALUES(1, 1)")
    db.execute("INSERT INTO runs(id, trigger, window_start, window_end, status, started_at, finished_at) VALUES(1, 'first', ?, ?, 'ready', ?, ?)", (t, t, t, t))
    db.execute("""INSERT INTO briefing_items(id, run_id, rank, section, focus, entity_id, title, summary, relevance, past, confidence, kind)
                  VALUES(1, 1, 1, 'holding', '한빛전자', 1, '공급계약 체결', '요약', '보유 종목 한빛전자 · 공급 계약', '', 'multi', 'llm')""")
    db.execute("""INSERT INTO briefing_items(id, run_id, rank, section, focus, entity_id, title, summary, relevance, past, confidence, kind)
                  VALUES(2, 1, 2, 'watch', '세종바이오', 2, '임상 일정', '요약', '관심 종목 세종바이오', '', 'single', 'llm')""")
    db.execute("INSERT INTO item_evidence(item_id, message_id, ord) VALUES(1, 1, 0)")
    db.execute("INSERT INTO feedback(item_id, value, reason, created_at, kind) VALUES(1, 'useful', NULL, ?, 'rate')", (t,))
    db.execute("INSERT INTO threads(id, run_id, created_at) VALUES(1, 1, ?)", (t,))
    db.execute("INSERT INTO chat_messages(id, thread_id, role, text, parts, item_id, status, created_at) VALUES(1, 1, 'user', '보유 종목 소식?', '[]', 1, 'done', ?)", (t,))
    db.execute("INSERT INTO chat_messages(id, thread_id, role, text, parts, item_id, status, created_at) VALUES(2, 1, 'assistant', '보유 종목 한빛전자 소식입니다', '[]', 1, 'done', ?)", (t,))
    db.execute("INSERT INTO chat_topics(chat_message_id, entity_id) VALUES(1, 1)")
    db.execute("COMMIT")
    db.close()


def _snapshot(db, sql):
    return [tuple(r) for r in db.execute(sql).fetchall()]


def test_v6_migration_moves_holding_to_watch_and_keeps_links(tmp_path):
    path = tmp_path / "pfa.db"
    _v5_store(path)
    raw = sqlite3.connect(str(path))
    links = {q: _snapshot(raw, q) for q in (
        "SELECT item_id, message_id, ord FROM item_evidence ORDER BY 1, 2", "SELECT id, item_id, value, kind FROM feedback ORDER BY id",
        "SELECT id, thread_id, role, item_id FROM chat_messages ORDER BY id", "SELECT chat_message_id, entity_id FROM chat_topics",
        "SELECT message_id, entity_id FROM message_entities", "SELECT id, entity_id, run_id FROM briefing_items ORDER BY id")}
    raw.close()
    st = S.Store(path)
    assert st.version() == S.SCHEMA_VERSION == 7
    # 백업은 옮기기 전 그대로(v5, holding 이 남아 있다)
    bak = sqlite3.connect(str(tmp_path / "pfa.v5.bak"))
    assert bak.execute("PRAGMA user_version").fetchone()[0] == 5
    assert bak.execute("SELECT COUNT(*) FROM entities WHERE level = 'holding'").fetchone()[0] == 2
    bak.close()
    # 이름표와 지난 항목: holding 이 하나도 남지 않고 번호는 그대로
    assert {r["id"]: (r["level"], r["active"]) for r in st.q("SELECT id, level, active FROM entities")} == {
        1: ("watch", 1), 2: ("watch", 1), 3: ("watch", 0), 4: ("sector", 1)}
    assert {r["id"]: r["section"] for r in st.q("SELECT id, section FROM briefing_items")} == {1: "watch", 2: "watch"}
    # 피드백·대화·근거 연결은 한 줄도 바뀌지 않는다
    for q, before in links.items():
        assert [tuple(r) for r in st.q(q)] == before, q
    # AI 가 쓴 '보유 종목' 문구는 관심 종목으로, 사용자가 쓴 질문은 그대로
    assert st.one("SELECT relevance FROM briefing_items WHERE id = 1")[0] == "관심 종목 한빛전자 · 공급 계약"
    assert st.one("SELECT text FROM chat_messages WHERE id = 2")[0] == "관심 종목 한빛전자 소식입니다"
    assert st.one("SELECT text FROM chat_messages WHERE id = 1")[0] == "보유 종목 소식?"
    # 화면용 보기: 구역 하나, 두 항목이 그 안에, 소식 없는 종목(옛 보유 포함)은 항목 있는 종목을 뺀 나머지
    v = briefing.briefing_view(st, 1)
    assert [s["key"] for s in v["sections"]] == ["watch"] and [s["label"] for s in v["sections"]] == ["관심 종목"]
    assert [i["focus"] for i in v["sections"][0]["items"]] == ["한빛전자", "세종바이오"] and v["quiet"] == []
    assert briefing.item_feedback(st, 1)[0] == {"value": "useful", "reason": None}
    st.close()
    st = S.Store(path)  # 다시 열어도 옮기기가 다시 돌지 않는다
    assert st.version() == S.SCHEMA_VERSION and st.one("SELECT COUNT(*) FROM feedback")[0] == 1
    st.close()


def test_v6_migration_failure_rolls_back(tmp_path, monkeypatch):
    path = tmp_path / "pfa.db"
    _v5_store(path)
    orig = list(S.MIGRATIONS)
    monkeypatch.setattr(S, "MIGRATIONS", [*orig[:5], S.V6 + "\nSELECT no_such_function();"])
    with pytest.raises(sqlite3.Error):
        S.Store(path)
    db = sqlite3.connect(str(path))
    assert db.execute("PRAGMA user_version").fetchone()[0] == 5
    assert db.execute("SELECT COUNT(*) FROM entities WHERE level = 'holding'").fetchone()[0] == 2
    assert db.execute("SELECT COUNT(*) FROM briefing_items WHERE section = 'holding'").fetchone()[0] == 1
    db.close()
    monkeypatch.setattr(S, "MIGRATIONS", orig)
    assert S.Store(path).version() == S.SCHEMA_VERSION


def test_old_interests_file_and_old_screen_holdings_merge_before_stocks(tmp_path):
    f = tmp_path / "interests.yaml"
    f.write_text("holdings:\n  - 삼성전자\n  - 한빛전자\nstocks:\n  - 세종바이오\n  - 한빛전자\nsectors:\n  - 반도체\nbriefing_items: 8\n", encoding="utf-8")
    got = settings.load_interests(f)
    assert got["stocks"] == ["삼성전자", "한빛전자", "세종바이오"] and "holdings" not in got and got["briefing_items"] == 8
    # 읽기만으로는 파일을 바꾸지 않는다. 다음 저장부터 파일에 holdings 가 없다
    assert "holdings" in f.read_text(encoding="utf-8")
    st = S.Store(tmp_path / "pfa.db")
    clean = settings.save_interests(f, got, st)
    assert "holdings" not in f.read_text(encoding="utf-8") and "보유" not in f.read_text(encoding="utf-8")
    assert clean["stocks"] == ["삼성전자", "한빛전자", "세종바이오"]
    # 옛 화면(API)이 holdings 를 보내면 같은 방식으로 합친다(문자열도 된다)
    clean = settings.save_interests(f, {"holdings": "삼전, 한빛전자", "stocks": ["세종바이오"], "briefing_items": 8}, st)
    assert clean["stocks"] == ["삼성전자", "한빛전자", "세종바이오"] and "holdings" not in clean
    assert {r["name"]: r["level"] for r in st.q("SELECT name, level FROM entities WHERE kind = 'stock' AND active = 1")} == {
        "삼성전자": "watch", "한빛전자": "watch", "세종바이오": "watch"}
    with pytest.raises(settings.SettingsError, match="관심 종목 칸의 형식"):
        settings.clean_interests({"holdings": ["가"], "stocks": 5})
    st.close()


def _words(n):
    """서로 겹치지 않는 낱말 네 개(같은 사건으로 묶이지 않게)."""
    return " ".join(chr(0xAC00 + n * 37 + j * 400) + chr(0xB000 + n * 29 + j * 300) + chr(0xC000 + n * 17 + j * 200) for j in range(4))


def _cl(i, body, entity, kind=None, score=1.0):
    c = briefing.Cluster(i, [{"id": i, "channel_id": 1, "channel": "채널1", "body": body, "date": S.now_iso(NOW), "tok": ""}])
    c.channels, c.origin, c.entities, c.score, c.kind = {1}, 1, {entity}, score, kind
    return c


def test_every_watch_stock_gets_the_old_holding_rules():
    st = S.Store(":memory:")
    for i in range(1, 10):
        st.x("INSERT INTO channels(id, title, username, selected, added_at) VALUES(?, ?, NULL, 1, ?)", (i, f"채널{i}", S.now_iso(NOW)))
    names = ["가나전자", "다라바이오", "마바조선", "사아화학", "자차전기"]
    tagging.sync_entities(st, {"stocks": names})
    ids = {e["name"]: e["id"] for e in tagging.active_entities(st)}
    clusters = []
    n = 0
    for name in names:
        for k in range(5):  # 종목마다 일반 글 다섯 건
            n += 1
            clusters.append(_cl(n, f"{name}, {_words(n)} 신제품 공개 https://x.com/{n}", ids[name], score=1.0 + k * 0.01))
    # 한 종목에는 확정 공시
    n += 1
    clusters.append(_cl(n, f"[{names[0]}] 단일판매·공급계약 체결\n계약 금액: 100억 원 https://dart.fss.or.kr/{n}", ids[names[0]], kind="firm", score=2.5))
    groups = briefing.select(st, clusters, 3, set())   # 항목 수 3 이어도 관심 종목 다섯은 모두 고른다
    assert [g.section for g in groups][:5] == ["watch"] * 5 and {g.focus for g in groups if g.section == "watch"} == set(names)
    assert all(g.tag == f"관심 종목 {g.focus}" for g in groups if g.section == "watch")
    sizes = {g.focus: len(g.clusters) for g in groups if g.section == "watch"}
    assert sizes[names[1]] == briefing.PER_ENTITY["watch"] == 3          # 종목당 고르는 묶음 수 = 예전 보유 값
    assert sizes[names[0]] == 1 + 3                                      # 공시는 따로(상한 밖)
    # 항목 수 상한: 공시 항목은 잘리지 않고 구역은 맨 위
    drafts = briefing.drafts_fallback(groups)
    kept = briefing.cap_drafts(drafts, 3)
    assert any(any(c.kind == "firm" for c in d.clusters) and d.group.section == "watch" for d in kept)
    assert briefing.SECTION_ORDER[0] == "watch" and "holding" not in briefing.SECTION_ORDER and "보유" not in str(briefing.SECTION_LABEL)
    # 소식 없는 종목: 관심 종목 전체 기준
    st.x("INSERT INTO runs(id, trigger, status, started_at, finished_at, window_start, window_end) VALUES(1, 'first', 'ready', ?, ?, ?, ?)",
         (S.now_iso(NOW),) * 4)
    briefing.save_items(st, 1, [d for d in kept if d.group.focus == names[0]])
    v = briefing.briefing_view(st, 1)
    assert set(v["quiet"]) == set(names) - {names[0]}


def test_no_holding_wording_in_prompt_or_notification():
    st = S.Store(":memory:")
    for i in range(1, 10):
        st.x("INSERT INTO channels(id, title, username, selected, added_at) VALUES(?, ?, NULL, 1, ?)", (i, f"채널{i}", S.now_iso(NOW)))
    tagging.sync_entities(st, {"stocks": ["가나전자"]})
    ids = {e["name"]: e["id"] for e in tagging.active_entities(st)}
    g = briefing.Group("g1", "watch", "가나전자", ids["가나전자"], "관심 종목 가나전자", [_cl(1, "가나전자 공급계약 체결 https://x.com/1", ids["가나전자"])])
    prompts = briefing.build_prompts([g], {1: "채널1"}, now=NOW, ws=S.now_iso(NOW - timedelta(hours=24)), we=S.now_iso(NOW), items_cap=10)
    assert prompts and all("보유" not in p for p, _ in prompts)
    assert "관심 종목 가나전자" in prompts[0][0]
    view = {"status": "ready", "created_at": S.now_iso(NOW), "quiet": ["다라바이오"],
            "sections": [{"key": "watch", "items": [{"title": "가나전자 공급계약", "section": "watch", "nature": "disclosure"}]}]}
    text = notify.compose(view)
    assert "보유" not in text and "새 소식 없음 · 다라바이오" in text and text.split("\n")[1].startswith("· [공시]")


def test_search_corpus_uses_one_stock_list():
    from pfa import corpus
    assert "holdings" not in corpus.INTERESTS and {"한빛전자", "누리배터리", "세종바이오", "가람조선"} <= set(corpus.INTERESTS["stocks"])
    assert testing.FakeLLM is not None and Backend is not None
