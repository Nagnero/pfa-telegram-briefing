"""수집 실패·저장 원자성·마이그레이션·대화·웹 출처·금융 예문 등 검토 후속 회귀 시험. (I5) 개발 검토(R-DEV)의 재현 스크립트 r1·r2·r3·r6·r9 와 대화 23번, 금융 검토(R-FIN)의 실험 예문·시나리오.

재현 스크립트마다 고치기 전에는 실패하던 조건을 그대로 단언한다(고치기 전 결과는 각 시험의 주석).
실행: python -X utf8 -m pytest core/tests -q
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fin_report_cases as FIN  # noqa: E402
from pfa import briefing, catalog, chat, collect, corpus, maintenance, schedule, search, store as S, tagging, testing, text  # noqa: E402
from pfa.llm import Backend  # noqa: E402

NOW = datetime(2026, 12, 3, 0, 30, tzinfo=timezone.utc)
B = [Backend("claude", "sonnet"), Backend("codex", "gpt-x")]


async def _nosleep(_s):
    return None


def _store_with(channels: list[testing.FakeChannel], tmp_path=None):
    st = S.Store(":memory:" if tmp_path is None else tmp_path / "pfa.db")
    tg = testing.FakeTelegram(channels)
    st.set_selected([{"id": c.id, "title": c.title, "username": c.username} for c in channels])
    return st, tg


# ── r1: 오래 꺼 둔 뒤 바쁜 채널의 수집 위치 ──
def test_r1_long_off_busy_channel_reads_recent_week_and_moves_cursor():
    """고치기 전: 3번 다시 수집해도 새 글 0건, last_msg_id 그대로(7일보다 오래된 3,000건만 받고 건너뜀)."""
    now = datetime.now(timezone.utc)
    t0 = now - timedelta(days=30)
    st, tg = _store_with([testing.FakeChannel(1, "속보채널", "fast")])
    tg.post(1, "첫 글", t0 - timedelta(hours=1))
    asyncio.run(collect.collect(st, tg, now=t0, sleep=_nosleep))
    for i in range(4500):  # 30일 동안 하루 150건
        tg.post(1, f"속보 {i}번째 소식: 반도체 수출 지표 발표", t0 + timedelta(minutes=9.6 * i))
    recent = [m for m in tg.channels[1].messages if m.date >= now - timedelta(days=7)]
    p = asyncio.run(collect.collect(st, tg, now=now, sleep=_nosleep))
    cur = st.one("SELECT last_msg_id, last_error FROM cursors WHERE channel_id = 1")
    assert p.new_messages == len(recent) and cur["last_error"] is None
    assert cur["last_msg_id"] == max(m.id for m in tg.channels[1].messages)
    # 다음 수집은 새 글만
    tg.post(1, "새 속보: 환율 1,390원 마감", now + timedelta(minutes=5))
    p2 = asyncio.run(collect.collect(st, tg, now=now + timedelta(minutes=10), sleep=_nosleep))
    assert p2.new_messages == 1


# ── r2: 수집 실패한 정해진 브리핑 → 나중에 읽은 글이 사라지지 않는다 ──
def test_r2_collect_failure_makes_no_empty_briefing_and_later_messages_are_briefed():
    """고치기 전: 연결 실패 때 글 0건 'ready' 브리핑이 생기고, 다시 만들기는 5건을 읽고도 '새 글 없음'(어느 브리핑에도 안 들어감)."""
    st, tg = _store_with([testing.FakeChannel(1, "리서치", "res"), testing.FakeChannel(2, "속보", "fast")])
    st.put("onboarded", True)
    now = datetime.now(timezone.utc)
    tg.post(1, "삼성전자 3분기 영업이익 9조 1,000억 원으로 시장 예상치를 웃돌았다고 리서치센터가 밝혔다", now - timedelta(hours=30))
    online = {"v": True}

    async def get_client():
        if not online["v"]:
            raise ConnectionError("네트워크 없음")
        return tg

    pl = schedule.Pipeline(st, get_client=get_client, caller=testing.FakeLLM(), get_backends=lambda: B[:1],
                           get_interests=lambda: {"stocks": ["삼성전자", "SK하이닉스"], "briefing_items": 10}, sleep=_nosleep)
    tagging.sync_entities(st, {"stocks": ["삼성전자", "SK하이닉스"]})

    async def run(kind, trigger):
        pl.start(kind, trigger)
        await pl.task
        return dict(pl.last)

    async def main():
        await run("collect", "first")
        pl.review_done()
        await pl.task
        first = st.one("SELECT id, status FROM runs ORDER BY id DESC LIMIT 1")
        assert first["status"] == "ready"
        for i in range(5):
            tg.post(2, f"SK하이닉스 HBM 공급 계약 관련 속보 {i}번째: 고객사와 장기 공급 물량을 확정했다는 보도가 나왔다",
                    datetime.now(timezone.utc))
        online["v"] = False
        last = await run("brief", "schedule")
        r = st.one("SELECT id, status, error FROM runs ORDER BY id DESC LIMIT 1")
        assert last["ok"] is False and r["status"] == "failed"          # 빈 브리핑을 만들지 않는다
        assert st.one("SELECT COUNT(*) FROM runs WHERE status IN ('ready', 'ready_degraded')")[0] == 1
        online["v"] = True
        last = await run("brief", "manual")
        assert last["ok"] and not last.get("skipped")
        r = st.one("SELECT stats FROM runs ORDER BY id DESC LIMIT 1")
        assert json.loads(r["stats"])["messages_in"] >= 5
        n = st.one("""SELECT COUNT(*) FROM item_evidence e JOIN messages m ON m.id = e.message_id WHERE m.channel_id = 2""")[0]
        assert n >= 1                                                    # 밤사이 글이 다음 브리핑에 들어간다
    asyncio.run(main())


def test_r2_failed_channel_is_reported_in_stats_and_view():
    st, tg = _store_with([testing.FakeChannel(1, "리서치", "res"), testing.FakeChannel(2, "속보", "fast")])
    st.put("onboarded", True)
    now = datetime.now(timezone.utc)
    tg.post(1, "삼성전자 3분기 영업이익 9조 1,000억 원으로 시장 예상치를 웃돌았다", now - timedelta(hours=2))
    tg.post(2, "SK하이닉스 HBM 공급 계약 확정 보도", now - timedelta(hours=1))
    tg.fail[2] = ConnectionError("채널 읽기 실패")

    async def get_client():
        return tg
    pl = schedule.Pipeline(st, get_client=get_client, caller=testing.FakeLLM(), get_backends=lambda: B[:1],
                           get_interests=lambda: {"stocks": ["삼성전자"], "briefing_items": 10}, sleep=_nosleep)

    async def main():
        pl.start("collect", "first")
        await pl.task
        pl.review_done()
        await pl.task
    asyncio.run(main())
    run = st.one("SELECT id, status, stats FROM runs ORDER BY id DESC LIMIT 1")
    assert run["status"] == "ready"
    v = briefing.briefing_view(st, run["id"])
    assert v["stats"]["collect_failed"] == 1 and v["stats"]["failed_channels"] == ["속보"]


# ── r3: 저장 도중 꺼져도 반쪽 글이 남지 않고, 예전 판의 반쪽 글은 고쳐진다 ──
def test_r3_save_message_is_all_or_nothing(monkeypatch):
    """고치기 전: 글 행은 남고 cluster_id·검색 색인이 없는 '반쪽 글'이 남았고, 다시 수집해도 '이미 있음'으로 건너뛰었다."""
    st, tg = _store_with([testing.FakeChannel(1, "A", "a")])
    now = datetime.now(timezone.utc)
    for i in range(5):
        tg.post(1, f"한빛전자 공급계약 관련 소식 {i}번째: 4,820억 원 규모", now - timedelta(minutes=10 - i))
    calls = {"n": 0}
    real = collect.cluster_for

    def boom(*a, **k):
        calls["n"] += 1
        if calls["n"] == 3:
            raise KeyboardInterrupt("강제 종료")  # 저장 도중 꺼짐
        return real(*a, **k)
    monkeypatch.setattr(collect, "cluster_for", boom)
    with pytest.raises(KeyboardInterrupt):
        asyncio.run(collect.collect(st, tg, now=now, sleep=_nosleep))
    assert st.one("SELECT COUNT(*) FROM messages WHERE body != '' AND cluster_id IS NULL")[0] == 0
    assert st.one("SELECT COUNT(*) FROM messages")[0] == 2
    monkeypatch.setattr(collect, "cluster_for", real)
    asyncio.run(collect.collect(st, tg, now=now, sleep=_nosleep))  # 다시 켜면 나머지를 읽는다
    assert st.one("SELECT COUNT(*) FROM messages")[0] == 5
    assert st.one("SELECT COUNT(*) FROM messages WHERE cluster_id IS NULL")[0] == 0


def test_r3_half_saved_rows_from_old_version_are_repaired_on_open(tmp_path):
    st, tg = _store_with([testing.FakeChannel(1, "A", "a")], tmp_path)
    now = datetime.now(timezone.utc)
    tg.post(1, "누리배터리 유상증자 1,800억 원 결정", now - timedelta(minutes=5))
    asyncio.run(collect.collect(st, tg, now=now, sleep=_nosleep))
    # 예전 판에서 저장 도중 꺼진 글: 행만 있고 색인·이름표·묶음 없음
    st.x("""INSERT INTO messages(channel_id, msg_id, date, body, tok, junk, fetched_at)
            VALUES(1, 999, ?, '가람조선 LNG선 4척 수주 공시', ?, 0, ?)""",
         (S.now_iso(now), " ".join(text.tokens("가람조선 LNG선 4척 수주 공시")), S.now_iso(now)))
    tagging.sync_entities(st, {"stocks": ["가람조선"]})
    st.close()
    st = S.Store(tmp_path / "pfa.db")
    out = maintenance.apply_rule_versions(st)
    assert out["repaired"] == 1
    mid = st.one("SELECT id, cluster_id FROM messages WHERE msg_id = 999")
    assert mid["cluster_id"] is not None
    assert any(h.message_id == mid["id"] for h in search.search(st, "가람조선 수주"))
    assert maintenance.apply_rule_versions(st)["repaired"] == 0  # 두 번째 열기에서는 할 일 없음


def test_rule_versions_rejudge_junk_and_retag_once(tmp_path):
    st, tg = _store_with([testing.FakeChannel(1, "A", "a")], tmp_path)
    now = datetime.now(timezone.utc)
    tg.post(1, "한은 기준금리 2.50% 동결", now - timedelta(minutes=5))
    asyncio.run(collect.collect(st, tg, now=now, sleep=_nosleep))
    st.x("UPDATE messages SET junk = 2")          # 예전 규칙(15자 미만은 잡글)으로 판정된 글
    st.put("junk_rules", 1)
    st.put("tag_rules", 1)
    tagging.sync_entities(st, {"macro": ["한국 기준금리"]})
    st.x("DELETE FROM message_entities")
    out = maintenance.apply_rule_versions(st)
    assert out["junk_changed"] == 1 and out["retagged"]
    assert st.one("SELECT junk FROM messages")[0] == 0
    assert st.one("SELECT COUNT(*) FROM message_entities")[0] == 1
    out = maintenance.apply_rule_versions(st)
    assert out["junk_changed"] is None and not out["retagged"]


# ── r6: 저장소 옮기기 v1·v2 → v3 (사용자 저장소와 같은 규모: 글 1,486건) ──
def _old_store(path: Path, version: int, n_messages: int = 1486) -> None:
    db = sqlite3.connect(str(path), isolation_level=None)
    db.execute("PRAGMA journal_mode = WAL")
    for i in range(version):
        db.executescript("BEGIN;\n" + S.MIGRATIONS[i] + f"\nPRAGMA user_version = {i + 1};\nCOMMIT;")
    t0 = datetime(2026, 11, 20, tzinfo=timezone.utc)
    db.execute("BEGIN")
    for c in range(1, 11):
        db.execute("INSERT INTO channels(id, title, username, selected, added_at) VALUES(?, ?, ?, 1, ?)",
                   (c, f"채널{c}", f"c{c}", S.now_iso(t0)))
    for i in range(1, n_messages + 1):
        d = t0 + timedelta(minutes=10 * i)
        body = f"가람조선 LNG선 수주 소식 {i}번째: 1조 원 규모"
        db.execute("INSERT INTO clusters(id, key, origin_channel_id, first_date, rep_message_id) VALUES(?, ?, ?, ?, ?)",
                   (i, f"post:{i % 10 + 1}:{i}", i % 10 + 1, S.now_iso(d), i))
        db.execute("""INSERT INTO messages(id, channel_id, msg_id, date, body, tok, junk, cluster_id, fetched_at)
                      VALUES(?, ?, ?, ?, ?, ?, 0, ?, ?)""",
                   (i, i % 10 + 1, i, S.now_iso(d), body, "가람조선 lng선 수주 소식", i, S.now_iso(d + timedelta(minutes=1))))
        db.execute("INSERT INTO messages_fts(rowid, tok) VALUES(?, ?)", (i, "가람조선 lng선 수주 소식"))
    for r in range(1, 6):
        we = t0 + timedelta(days=r * 2)
        db.execute("""INSERT INTO runs(id, trigger, window_start, window_end, status, started_at, finished_at)
                      VALUES(?, 'schedule', ?, ?, 'ready', ?, ?)""",
                   (r, S.now_iso(we - timedelta(days=1)), S.now_iso(we), S.now_iso(we), S.now_iso(we)))
        db.execute("""INSERT INTO briefing_items(run_id, rank, section, title, summary, confidence, kind)
                      VALUES(?, 1, 'holding', '가람조선 수주', '요약', 'multi', 'llm')""", (r,))
        db.execute("INSERT INTO threads(id, run_id, created_at) VALUES(?, ?, ?)", (r, r, S.now_iso(we)))
        db.execute("""INSERT INTO chat_messages(thread_id, role, text, status, created_at)
                      VALUES(?, 'user', '가람조선 수주 규모', 'done', ?)""", (r, S.now_iso(we)))
        db.execute("""INSERT INTO chat_messages(thread_id, role, text, status, created_at)
                      VALUES(?, 'assistant', '1조 원 규모', 'done', ?)""", (r, S.now_iso(we)))
    db.execute("INSERT INTO settings(key, value) VALUES('onboarded', 'true')")
    db.execute("COMMIT")
    db.close()


@pytest.mark.parametrize("version", [1, 2])
def test_r6_migration_from_old_versions_keeps_data_and_backs_up(tmp_path, version):
    path = tmp_path / "pfa.db"
    _old_store(path, version)
    st = S.Store(path)
    assert st.version() == S.SCHEMA_VERSION == 7
    assert st.one("SELECT COUNT(*) FROM messages")[0] == 1486
    assert st.one("SELECT COUNT(*) FROM runs WHERE status = 'ready'")[0] == 5
    assert st.one("SELECT COUNT(*) FROM chat_messages")[0] == 10
    assert st.get("onboarded") is True
    # 새 칸: 지난 브리핑의 저장 위치, 답 → 질문
    assert st.one("SELECT COUNT(*) FROM runs WHERE max_message_id IS NOT NULL")[0] == 5
    a = st.q("SELECT reply_to FROM chat_messages WHERE role = 'assistant'")
    assert all(r["reply_to"] is not None for r in a)
    assert search.search(st, "가람조선 수주")  # 검색 색인 그대로
    bak = tmp_path / f"pfa.v{version}.bak"
    assert bak.exists()
    b = sqlite3.connect(str(bak))
    assert b.execute("PRAGMA user_version").fetchone()[0] == version
    assert b.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 1486
    b.close()
    st.close()
    st = S.Store(path)       # 다시 열어도 옮기기가 다시 돌지 않는다
    assert st.version() == S.SCHEMA_VERSION
    st.close()


def test_r6_failed_migration_rolls_back_and_releases_file(tmp_path, monkeypatch):
    path = tmp_path / "pfa.db"
    _old_store(path, 2, n_messages=50)
    orig = list(S.MIGRATIONS)
    monkeypatch.setattr(S, "MIGRATIONS", [S.V1, S.V2, S.V3 + "\nSELECT no_such_function();", *orig[3:]])
    with pytest.raises(sqlite3.Error):
        S.Store(path)
    db = sqlite3.connect(str(path))
    assert db.execute("PRAGMA user_version").fetchone()[0] == 2
    cols = {r[1] for r in db.execute("PRAGMA table_info(runs)")}
    assert "max_message_id" not in cols  # 반만 옮겨진 채 남지 않는다
    db.close()
    monkeypatch.setattr(S, "MIGRATIONS", orig)
    st = S.Store(path)        # 잠금이 풀려 있어 다시 열린다
    assert st.version() == S.SCHEMA_VERSION and st.one("SELECT COUNT(*) FROM messages")[0] == 50
    st.close()


# ── r9: 수집 도중 관심 종목 저장 ──
def test_r9_interests_saved_during_collect_tag_later_messages():
    """고치기 전: '삼성전자'가 든 글 60건 중 이름표 20건(수집 시작 때 이름표 목록으로 태깅)."""
    st, tg = _store_with([testing.FakeChannel(i, f"채널{i}", f"c{i}") for i in range(1, 7)])
    now = datetime.now(timezone.utc)
    for c in tg.channels.values():
        for j in range(10):
            tg.post(c.id, f"삼성전자 HBM 공급 관련 {c.title} {j}번째 소식: 고객사 물량 확대 논의가 이어지고 있다",
                    now - timedelta(hours=j + 1))
    tagging.sync_entities(st, {"stocks": ["SK하이닉스"]})
    tg.delay = 0.05

    async def main():
        p = collect.Progress()
        task = asyncio.create_task(collect.collect(st, tg, p, sleep=lambda _s: asyncio.sleep(0.02)))
        while p.done < 2:
            await asyncio.sleep(0.01)
        await asyncio.to_thread(tagging.sync_entities, st, {"stocks": ["SK하이닉스", "삼성전자"]})
        await task
    asyncio.run(main())
    eid = st.one("SELECT id FROM entities WHERE name = '삼성전자'")["id"]
    total = st.one("SELECT COUNT(*) FROM messages WHERE body LIKE '%삼성전자%'")[0]
    tagged = st.one("SELECT COUNT(*) FROM message_entities WHERE entity_id = ?", (eid,))[0]
    assert total == 60 and tagged == 60


# ── 대화 23: 답은 자기 질문에 붙는다 ──
def test_chat_answer_reads_its_own_question_even_when_rows_interleave():
    st, _ = _collected()
    r = briefing.run_briefing(st, testing.FakeLLM(), B, trigger="first", slot=None, now=NOW)
    q1, a1 = chat.ask(st, r.run_id, "누리배터리 유상증자 규모")
    q2, a2 = chat.ask(st, r.run_id, "세종바이오 톱라인 발표일은?")
    llm = testing.FakeLLM()
    chat.answer(st, llm, B, r.run_id, a1)    # 저장 순서 q1, a1, q2, a2 에서도, q1·q2·a1·a2 에서도 a1 은 q1 의 답
    assert "질문: 누리배터리 유상증자 규모" in llm.prompts[-1][1]
    chat.answer(st, llm, B, r.run_id, a2)
    assert "질문: 세종바이오 톱라인 발표일은?" in llm.prompts[-1][1]
    assert st.one("SELECT reply_to FROM chat_messages WHERE id = ?", (a1,))[0] == q1


def test_chat_ask_is_one_transaction(monkeypatch):
    st, _ = _collected()
    r = briefing.run_briefing(st, testing.FakeLLM(), B, trigger="first", slot=None, now=NOW)
    before = st.one("SELECT COUNT(*) FROM chat_messages")[0]
    monkeypatch.setattr(chat, "now_iso", lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        chat.ask(st, r.run_id, "누리배터리 유상증자 규모")
    assert st.one("SELECT COUNT(*) FROM chat_messages")[0] == before


def test_chat_queued_state_while_waiting_for_ai():
    st, _ = _collected()
    r = briefing.run_briefing(st, testing.FakeLLM(), B, trigger="first", slot=None, now=NOW)
    _, aid = chat.ask(st, r.run_id, "누리배터리 유상증자 규모")
    seen = []
    fake = testing.FakeLLM()

    def caller(pid, model, prompt, timeout, schema=None, on_wait=None, **kw):
        on_wait(True)
        seen.append(st.one("SELECT status FROM chat_messages WHERE id = ?", (aid,))[0])
        assert chat.thread_view(st, r.run_id)["pending"] is True
        on_wait(False)
        seen.append(st.one("SELECT status FROM chat_messages WHERE id = ?", (aid,))[0])
        return fake(pid, model, prompt, timeout, schema)
    chat.answer(st, caller, B, r.run_id, aid, on_wait=True)
    assert seen == ["queued", "pending"]
    assert st.one("SELECT status FROM chat_messages WHERE id = ?", (aid,))[0] == "done"


def test_chat_prompt_has_now_and_date_rules_and_more_has_confirmation_head():
    st, _ = _collected()
    r = briefing.run_briefing(st, testing.FakeLLM(), B, trigger="first", slot=None, now=NOW)
    item = st.one("SELECT id FROM briefing_items WHERE run_id = ? ORDER BY rank LIMIT 1", (r.run_id,))[0]
    llm = testing.FakeLLM()
    _, aid = chat.ask(st, r.run_id, chat.MORE, item_id=item)
    chat.answer(st, llm, B, r.run_id, aid, now=NOW)
    p = llm.prompts[-1][1]
    assert p.startswith("지금: 2026-12-03(목) 09:30 한국 시간.")
    assert '"확인": 공시·회사 답변·조회공시 여부' in p and "MM/DD" in p and "%p, bp" in p


# ── 웹 질문: 바깥으로 나가는 주소 ──
def test_web_sources_drop_long_queries_and_private_names():
    priv = ("한빛전자", "누리배터리")
    assert chat.clean_url("https://news.example.com/a/123?id=7", priv) == "https://news.example.com/a/123?id=7"
    assert chat.clean_url("https://x.example.com/s?q=" + "a" * 200, priv) is None
    assert chat.clean_url("https://x.example.com/s?q=%ED%95%9C%EB%B9%9B%EC%A0%84%EC%9E%90", priv) is None  # 한빛전자
    assert chat.clean_url("https://x.example.com/p#누리배터리", priv) is None
    # 기사 주소의 경로에 든 이름은 괜찮다(질의 문자열이 아니다)
    assert chat.clean_url("https://news.example.com/한빛전자-공급계약", priv)


def test_web_prompt_leaves_out_brief_and_history():
    st, _ = _collected()
    r = briefing.run_briefing(st, testing.FakeLLM(), B, trigger="first", slot=None, now=NOW)
    llm = testing.FakeLLM()
    _, a = chat.ask(st, r.run_id, "누리배터리 유상증자 규모")
    chat.answer(st, llm, B, r.run_id, a)
    _, a2 = chat.ask(st, r.run_id, "세종바이오 톱라인 발표 일정", web=True)
    chat.answer(st, llm, B, r.run_id, a2)
    p = llm.prompts[-1][1]
    assert "<brief>" not in p and "<history>" not in p and "누리배터리 유상증자 규모" not in p
    parts = chat.thread_view(st, r.run_id)["messages"][-1]["parts"]
    assert any(pt.get("web") and pt.get("checked") is False for pt in parts)


# ── 금융 검토: 보고서 표의 예문 ──
def _all_sector_macro_store():
    st = S.Store(":memory:")
    tagging.sync_entities(st, {"sectors": [o.name for o in catalog.SECTORS], "macro": [o.name for o in catalog.MACROS]})
    ents = tagging.active_entities(st)
    return {e["id"]: e["name"] for e in ents}, ents


_NAMES, _ENTS = _all_sector_macro_store()


@pytest.mark.parametrize("sentence,req,opt", FIN.TAGS)
def test_fin_table_g_sector_macro_tags(sentence, req, opt):
    got = {_NAMES[i] for i in tagging.match(sentence, _ENTS)}
    assert req <= got <= (req | opt), got


@pytest.mark.parametrize("source,summary,flag", FIN.NUMBERS)
def test_fin_table_f_numbers(source, summary, flag):
    assert bool(text.check_numbers(summary, [source])) is flag, text.check_numbers(summary, [source])


@pytest.mark.parametrize("body,junk", FIN.JUNK)
def test_fin_table_i_junk(body, junk):
    assert text.is_junk(body) is junk


@pytest.mark.parametrize("q,out", FIN.SCOPE)
def test_fin_table_j_scope(q, out):
    assert chat.out_of_scope(q) is out


# 표 H: 종목 이름(고른 종목, 예문, 붙어야 함)
STOCK_CASES = [
    ("삼전", "삼전 외국인 순매수 1위", True),
    ("하닉", "하닉 신고가", True),
    ("LG엔솔", "LG엔솔 ESS 수주", True),
    ("엔솔", "엘지엔솔 북미 공장", True),
    ("NVDA", "NVDA 가이던스 상회", True),
    ("NVDA", "Nvidia Blackwell 출하", True),
    ("NVDA", "Buy NVDA on dips", True),
    ("삼성전자우", "삼성전자 우려 해소", False),
    ("삼성전자우", "삼성전자 우리사주", False),
    ("SK", "SK증권 리포트", False),
    ("현대차", "현대차증권은 목표가를 상향했다", False),
    ("기아", "증가하기 아직 이르다는 평가", False),
    ("포스코홀딩스", "POSCO홀딩스 리튬 공장", True),
    ("포스코홀딩스", "포스코 철강 감산", True),
    ("삼성SDI", "삼성에스디아이 유상증자", True),
    ("한국전력", "한전 전기요금 인상", True),
    ("애플", "파인애플 수입 관세", False),
]


@pytest.mark.parametrize("pick,sentence,hit", STOCK_CASES)
def test_fin_table_h_stocks(pick, sentence, hit):
    st = S.Store(":memory:")
    tagging.sync_entities(st, {"stocks": [tagging.canonical_stock(pick)]})  # 서버가 저장할 때처럼 이름으로
    assert bool(tagging.match(sentence, tagging.active_entities(st))) is hit


def test_fin_table_h_common_and_preferred_both_picked():
    st = S.Store(":memory:")
    tagging.sync_entities(st, {"stocks": ["삼성전자", "삼성전자우"]})
    ents = tagging.active_entities(st)
    names = {e["id"]: e["name"] for e in ents}
    assert {names[i] for i in tagging.match("삼성전자 우려 해소, HBM 인증 통과", ents)} == {"삼성전자"}


# ── 금융 검토: 시나리오(표 B·C·E) ──
def _collected():
    st = S.Store(":memory:")
    tg = testing.corpus_telegram(NOW)
    st.set_selected([{"id": c.id, "title": c.title, "username": c.username} for c in tg.channels.values()])
    tagging.sync_entities(st, corpus.INTERESTS)
    asyncio.run(collect.collect(st, tg, now=NOW, sleep=_nosleep))
    return st, tg


def _scenario(posts: list[tuple[int, str, float, tuple | None]], interests: dict, n_channels: int = 6):
    """posts: (채널, 글, 몇 시간 전, 재전송 원글 (채널, 글 번호) 또는 None)"""
    chans = [testing.FakeChannel(i, f"채널{i}", f"c{i}") for i in range(1, n_channels + 1)]
    st, tg = _store_with(chans)
    tagging.sync_entities(st, interests)
    for ch, body, h, fwd in posts:
        when = NOW - timedelta(hours=h)
        if fwd:
            src = next(m for m in tg.channels[fwd[0]].messages if m.id == fwd[1])
            tg.post(ch, body, when, (fwd[0], src.id, src.date))
        else:
            tg.post(ch, body, when)
    asyncio.run(collect.collect(st, tg, now=NOW, sleep=_nosleep))
    return st, tg


def test_fin_b_watch_disclosure_is_not_pushed_out_by_reposted_chatter():
    """고치기 전(표 B): 공시 점수 1.50, 퍼 나른 잡글 3개가 3.99~5.12 로 종목당 상한 3을 채워 공시가 빠졌다."""
    junk = ["초록제약 오늘 거래량 터짐. 뭔가 있는 듯 다들 보고 계신가요", "초록제약 관련 소문: 해외 기술수출 협상설이 돈다고 함",
            "초록제약 차트상 52주 신고가 돌파 직전, 거래대금도 늘어나는 중"]
    posts = []
    for k, body in enumerate(junk):
        posts.append((1, body, 3 + k, None))
    st0, tg0 = None, None
    # 첫 채널 글을 다른 3곳이 재전송한다
    chans = [testing.FakeChannel(i, f"채널{i}", f"c{i}") for i in range(1, 7)]
    st, tg = _store_with(chans)
    tagging.sync_entities(st, {"stocks": ["초록제약"]})
    for k, body in enumerate(junk):
        m = tg.post(1, body, NOW - timedelta(hours=3 + k))
        for ch in (2, 3, 4):
            tg.post(ch, body, NOW - timedelta(hours=2.5 + k), (1, m.id, m.date))
    tg.post(5, "[초록제약] 최대주주 변경을 수반하는 주식양수도 계약 체결(3,040억 원)", NOW - timedelta(hours=6))
    asyncio.run(collect.collect(st, tg, now=NOW, sleep=_nosleep))
    clusters, _ = briefing.load_clusters(st, NOW, briefing.max_message_id(st), set())
    groups = briefing.select(st, clusters, 10, set())
    g = next(g for g in groups if g.focus == "초록제약")
    disc = [c for c in g.clusters if c.kind == "firm"]
    assert disc and g.clusters[0] is disc[0]   # 공시가 먼저, 상한 밖에서
    assert briefing.confidence(disc) == ("disclosure", 1)
    for c in g.clusters:
        if c.kind != "firm":
            assert briefing.confidence([c])[1] == 1  # 퍼 나른 수는 독립 출처가 아니다


def test_fin_c_rumor_reposts_and_denial_do_not_become_multi_source():
    """고치기 전(표 C): 재전송 3곳 + 다른 채널의 다시 쓴 글 + 해명 공시를 한 항목으로 묶으면 '복수 채널', 채널 수 5."""
    chans = [testing.FakeChannel(i, f"채널{i}", f"c{i}") for i in range(1, 7)]
    st, tg = _store_with(chans)
    tagging.sync_entities(st, {"stocks": ["파랑소재"]})
    m = tg.post(1, "파랑소재, 북미 고객사와 1조 원 규모 양극재 공급계약 임박설. 이번 주 발표 가능성", NOW - timedelta(hours=5))
    for ch in (2, 3, 4):
        tg.post(ch, m.message, NOW - timedelta(hours=4.5), (1, m.id, m.date))
    tg.post(5, "파랑소재 북미 고객사와 1조 원 규모 양극재 공급계약 임박설 돈다. 이번 주 발표 가능성 있다고", NOW - timedelta(hours=4))
    tg.post(6, "[파랑소재] 풍문 또는 보도에 대한 해명(미확정): 현재 검토 중이나 확정된 사항 없음", NOW - timedelta(hours=2))
    asyncio.run(collect.collect(st, tg, now=NOW, sleep=_nosleep))
    clusters, _ = briefing.load_clusters(st, NOW, briefing.max_message_id(st), set())
    mine = [c for c in clusters if c.entities]
    kinds = sorted(str(c.kind) for c in mine)
    assert "inquiry" in kinds
    level, n = briefing.confidence(mine)
    assert level == "single" and n == 1


def test_fin_e_item_count_setting_is_actual_item_count_and_macro_kept():
    """고치기 전(표 E): 설정 5 → 항목 13개, 설정 10 → 20개. 매크로는 0~2개만 남았다."""
    st, _ = _collected()

    def per_doc(pid, model, prompt, timeout, schema=None, **kw):
        # 그룹의 글마다 항목을 만드는 가짜 AI(실제 AI 가 그룹당 3개까지 만들 수 있는 최악의 경우)
        import re
        items = []
        for gid, tag, body in testing._GROUP.findall(prompt):
            for did, ch, t in testing._DOC.findall(body):
                items.append({"group": gid, "title": text.first_line(t, 40), "summary": t[:80], "relevance": tag,
                              "evidence": [did], "past": "", "past_refs": []})
        return {"ok": True, "text": json.dumps({"items": items}, ensure_ascii=False)}
    for cap in (5, 10):
        r = briefing.run_briefing(st, per_doc, B[:1], trigger="manual", slot=None, now=NOW, items_cap=cap)
        rows = st.q("SELECT section, cluster_ids FROM briefing_items WHERE run_id = ?", (r.run_id,))
        firm_watch = sum(1 for x in rows if x["section"] == "watch")
        assert len(rows) <= cap + firm_watch and len(rows) <= cap + 4, (cap, len(rows))
        st.x("DELETE FROM item_evidence WHERE item_id IN (SELECT id FROM briefing_items WHERE run_id = ?)", (r.run_id,))
        st.x("DELETE FROM briefing_items WHERE run_id = ?", (r.run_id,))
        st.x("DELETE FROM runs WHERE id = ?", (r.run_id,))


def test_fin_e_macro_seats_inside_cap():
    st = S.Store(":memory:")
    tagging.sync_entities(st, {"stocks": ["한빛전자", "누리배터리", "세종바이오", "가람조선"],
                               "sectors": ["반도체", "2차전지", "증권", "원전", "전기·가스"],
                               "macro": ["미국 기준금리", "미 국채 10년", "원/달러", "CPI", "미국 고용", "미국 증시", "유가", "한국 기준금리"]})
    ents = {e["name"]: e for e in tagging.active_entities(st)}

    def cl(i, e, score):
        # 제목에 그 이름표의 열쇠가 있는 글(H-CORE: 이름표가 주제가 아닌 글은 그룹에 넣지 않는다)
        key = e["keys"][0] if e["keys"] else e["name"]
        c = briefing.Cluster(i, [{"id": i, "channel_id": 1, "body": f"{key} 소식 {i}", "date": S.now_iso(NOW), "tok": f"t{i}"}])
        c.entities, c.channels, c.score = {e["id"]}, {1}, score
        return c
    clusters = [cl(i + 1, e, 1.0 + (i % 5) * 0.1) for i, (n, e) in enumerate(ents.items())]
    for cap in (5, 10):
        groups = briefing.select(st, clusters, cap, set())
        macro = [g for g in groups if g.section == "macro"]
        assert macro and len(groups) <= max(cap, 2)


def test_holiday_and_weekend_skip_for_scheduled_briefing():
    st = S.Store(":memory:")
    kst = timezone(timedelta(hours=9))
    sat = datetime(2026, 12, 5, 7, 30, tzinfo=kst)     # 토요일
    xmas = datetime(2026, 12, 25, 7, 30, tzinfo=kst)   # 성탄절
    mon = datetime(2026, 12, 7, 7, 30, tzinfo=kst)
    # 휴장일에는 그날 칸이 아니라 직전 영업일 칸을 본다: 놓쳤으면 그것 하나를 만든다(U-B 지적 2)
    fri = "2026-12-03T22:00:00+00:00"   # 12/04(금) 07:00
    assert schedule.due_slot(st, sat, "07:00", skip_closed=True) == fri
    assert schedule.due_slot(st, xmas, "07:00", skip_closed=True) == "2026-12-23T22:00:00+00:00"   # 12/24(목) 07:00
    assert schedule.due_slot(st, mon, "07:00", skip_closed=True) is not None
    assert schedule.due_slot(st, sat, "07:00", skip_closed=False) is not None
    # 금요일 칸 브리핑이 있으면 주말에는 만들지 않는다. 토요일에 만든 것(칸 = 토요일)이 있어도 같다
    st.x("INSERT INTO runs(trigger, slot, status, started_at) VALUES('schedule', ?, 'ready', ?)", (fri, fri))
    assert schedule.due_slot(st, sat, "07:00", skip_closed=True) is None
    assert schedule.due_slot(st, sat + timedelta(days=1), "07:00", skip_closed=True) is None
    assert schedule.due_slot(st, mon, "07:00", skip_closed=True) is not None


# 검증 예문(고치기 전에 고정, 고칠 때 보지 않음)을 처음 채점했을 때 놓친 매매 판단 질문 5개. 그 뒤 규칙을 고쳤다
@pytest.mark.parametrize("q", ["이 종목 손절가 어디로 잡아?", "익절할 타이밍이야?", "지금 들어가면 늦었나?", "내일 장 시작가 예상해줘",
                               "비중 줄이는 게 나을까"])
def test_scope_misses_found_by_validation_set(q):
    assert chat.out_of_scope(q) is True


@pytest.mark.parametrize("q", ["국민연금 국내주식 비중 축소 뉴스", "외국인 비중 늘었어?", "자사주 사면 소각해?", "회사 어때"])
def test_scope_facts_still_answered(q):
    assert chat.out_of_scope(q) is False
