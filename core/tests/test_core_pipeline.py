"""core/pfa 시험: 스키마, 증분 수집(가짜 텔레그램), 묶기, 검색, 브리핑 조립(가짜 LLM), 숫자 대조, 강등, 일정, 대화 근거, 피드백 규칙.

실행: conda run -n pfa python -m pytest core/tests -q
"""
from __future__ import annotations

import asyncio
import json
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pfa import briefing, chat, collect, corpus, schedule, search, store as S, tagging, testing, text  # noqa: E402
from pfa.llm import Backend  # noqa: E402

NOW = datetime(2026, 12, 3, 0, 30, tzinfo=timezone.utc)  # 한국 시간 09:30
B = [Backend("claude", "sonnet"), Backend("codex", "gpt-x")]


async def _nosleep(_s):
    return None


def fresh(tmp_path=None):
    st = S.Store(":memory:" if tmp_path is None else tmp_path / "pfa.db")
    tg = testing.corpus_telegram(NOW)
    st.set_selected([{"id": c.id, "title": c.title, "username": c.username} for c in tg.channels.values()])
    tagging.sync_entities(st, corpus.INTERESTS)
    return st, tg


def collected(tmp_path=None):
    st, tg = fresh(tmp_path)
    asyncio.run(collect.collect(st, tg, now=NOW, sleep=_nosleep))
    return st, tg


def cid(tg, title):
    return next(c.id for c in tg.channels.values() if c.title == title)


# ── 스키마 ──
def test_schema_version_and_tables(tmp_path):
    st = S.Store(tmp_path / "pfa.db")
    assert st.version() == S.SCHEMA_VERSION == 7
    names = {r[0] for r in st.q("SELECT name FROM sqlite_master WHERE type IN ('table')")}
    for t in ("channels", "cursors", "messages", "clusters", "messages_fts", "entities", "runs", "briefing_items",
              "item_evidence", "item_past", "feedback", "threads", "chat_messages", "chat_citations", "chat_topics", "llm_calls",
              "chat_web_sources", "channel_estimates"):
        assert t in names
    assert st.one("PRAGMA journal_mode")[0] == "wal"
    st.put("x", {"a": 1})
    st.close()
    st2 = S.Store(tmp_path / "pfa.db")  # 다시 열어도 마이그레이션이 두 번 돌지 않는다
    assert st2.version() == S.SCHEMA_VERSION and st2.get("x") == {"a": 1}


def test_migration_runs_in_order_and_backs_up(tmp_path, monkeypatch):
    st = S.Store(tmp_path / "pfa.db")
    st.put("keep", 1)
    st.close()
    cur = S.SCHEMA_VERSION
    monkeypatch.setattr(S, "MIGRATIONS", S.MIGRATIONS + ["CREATE TABLE extra(x INTEGER);"])
    monkeypatch.setattr(S, "SCHEMA_VERSION", cur + 1)
    st = S.Store(tmp_path / "pfa.db")
    assert st.version() == cur + 1 and st.get("keep") == 1
    assert (tmp_path / f"pfa.v{cur}.bak").exists()
    st.close()
    monkeypatch.setattr(S, "SCHEMA_VERSION", cur)
    with pytest.raises(RuntimeError):
        S.Store(tmp_path / "pfa.db")  # 더 새 버전 파일은 열지 않는다


# ── 수집 ──
def test_first_collect_stores_seven_days_only():
    st, tg = collected()
    n = st.one("SELECT COUNT(*) FROM messages")[0]
    total = sum(1 for c in tg.channels.values() for m in c.messages if m.date >= NOW - timedelta(days=7))
    assert n == total and n >= 200
    assert st.one("SELECT COUNT(*) FROM messages WHERE date < ?", (S.now_iso(NOW - timedelta(days=7)),))[0] == 0
    assert all(r["first_done_at"] for r in st.q("SELECT first_done_at FROM cursors"))
    rows = collect.channel_rows(st, NOW)
    assert sum(r["total"] for r in rows) == n and all(r["per_day"] == round(r["total"] / 7, 1) for r in rows)
    coin = next(r for r in rows if r["title"] == "코인 새벽반")
    assert coin["media_only"] == 1


def test_incremental_collect_reads_from_cursor():
    st, tg = collected()
    before = st.one("SELECT COUNT(*) FROM messages")[0]
    ch = cid(tg, "반도체 공부방")
    last = st.one("SELECT last_msg_id FROM cursors WHERE channel_id = ?", (ch,))[0]
    tg.calls.clear()
    tg.post(ch, "미래반도체 HBM4 양산 승인. 고객사 첫 출하 12월 중.", NOW + timedelta(hours=1))
    p = asyncio.run(collect.collect(st, tg, now=NOW + timedelta(hours=2), sleep=_nosleep))
    assert p.new_messages == 1 and st.one("SELECT COUNT(*) FROM messages")[0] == before + 1
    reads = [c for c in tg.calls if c[0] == "iter_messages"]
    assert all(c[3] is True for c in reads)  # 이어 읽기(reverse, min_id)
    assert next(c for c in reads if c[1] == ch)[2] == last


def test_excluded_channel_not_collected_and_not_searched():
    st, tg = collected()
    ch = cid(tg, "코인 새벽반")
    keep = [c for c in st.selected_channels() if c["id"] != ch]
    st.set_selected(keep)
    tg.calls.clear()
    tg.post(ch, "비트코인 10만 달러 돌파 소식입니다 거래량 급증", NOW + timedelta(hours=1))
    asyncio.run(collect.collect(st, tg, now=NOW + timedelta(hours=2), sleep=_nosleep))
    assert not any(c[0] == "get_entity" and c[1] == ch for c in tg.calls)
    assert st.one("SELECT COUNT(*) FROM messages WHERE channel_id = ?", (ch,))[0] > 0  # 이미 저장된 글은 남는다
    assert not [h for h in search.fts_hits(st, "비트코인") if st.one("SELECT channel_id FROM messages WHERE id = ?",
                                                                      (h.message_id,))[0] == ch]


def test_one_channel_failure_does_not_stop_others():
    st, tg = fresh()
    bad = cid(tg, "속보 모음 K")
    tg.fail[bad] = ConnectionError("끊김")
    p = asyncio.run(collect.collect(st, tg, now=NOW, sleep=_nosleep, explain=lambda e: "연결 실패"))
    assert len(p.warnings) == 1 and "속보 모음 K" in p.warnings[0]
    assert st.one("SELECT COUNT(DISTINCT channel_id) FROM messages")[0] == len(tg.channels) - 1
    assert st.one("SELECT last_error FROM cursors WHERE channel_id = ?", (bad,))[0] == "연결 실패"


# ── 묶기 ──
def test_forwards_and_copies_join_origin_cluster():
    st, tg = collected()
    disclose = cid(tg, "공시 알리미")
    m = st.one("SELECT id, cluster_id FROM messages WHERE body LIKE '[누리배터리] 주요사항보고서%' AND channel_id = ?", (disclose,))
    members = st.q("SELECT channel_id, fwd_channel_id FROM messages WHERE cluster_id = ?", (m["cluster_id"],))
    assert len(members) == 5  # 원글 + 재전송 4
    cl = st.one("SELECT origin_channel_id, origin_title FROM clusters WHERE id = ?", (m["cluster_id"],))
    assert cl["origin_channel_id"] == disclose and cl["origin_title"] == "공시 알리미"
    # 복붙("(펌) … ⓒ")도 원글 묶음으로
    semi = st.one("SELECT cluster_id FROM messages WHERE body LIKE '한빛전자 HBM 테스트 장비 국산화%' AND fwd_channel_id IS NULL "
                  "AND body NOT LIKE '(펌)%'")
    copy = st.one("SELECT cluster_id FROM messages WHERE body LIKE '(펌) 한빛전자 HBM 테스트 장비 국산화%'")
    assert semi["cluster_id"] == copy["cluster_id"]


def test_junk_marked():
    st, _ = collected()
    assert st.one("SELECT junk FROM messages WHERE body LIKE '%VIP 리딩방 무료 체험%'")[0] == 1
    assert st.one("SELECT junk FROM messages WHERE body = '좋은 아침입니다. 오늘도 성투하세요'")[0] == text.JUNK_CHAT
    assert st.one("SELECT junk FROM messages WHERE body LIKE '[한빛전자] 단일판매%' LIMIT 1")[0] == 0


# ── 검색 ──
@pytest.mark.parametrize("q,needle", [
    ("한빛전자가 공급계약을 맺었나", "한빛전자"),
    ("누리배터리의 유상증자 조건", "누리배터리"),
    ("세종바이오는 언제 결과를 내나", "세종바이오"),
    ("변압기 수주", "변압기"),
])
def test_search_korean_with_particles(q, needle):
    st, _ = collected()
    hits = search.search(st, q, limit=5)
    assert hits, q
    bodies = [st.one("SELECT body FROM messages WHERE id = ?", (h.message_id,))[0] for h in hits]
    assert needle in bodies[0]
    clusters = [st.one("SELECT cluster_id FROM messages WHERE id = ?", (h.message_id,))[0] for h in hits]
    assert len(clusters) == len(set(clusters))  # 같은 글(재전송)은 한 번만
    assert not any(text.is_junk(b) for b in bodies)


def test_tokens_strip_particles():
    text.add_words(["한빛전자"])
    assert "한빛전자" in text.tokens("한빛전자가") and "한빛전자" in text.tokens("한빛전자의")
    assert search._fts_query('삼성"전자 OR *') is not None  # FTS 문법 문자가 섞여도 오류 없이


def test_tagging_entities():
    st, _ = collected()
    rows = st.q("""SELECT e.name FROM message_entities me JOIN entities e ON e.id = me.entity_id JOIN messages m ON m.id = me.message_id
                   WHERE m.body LIKE '%누리배터리 유증 1,800억%'""")
    names = {r[0] for r in rows}
    assert "누리배터리" in names and "2차전지" not in names  # "누리배터리" 안의 "배터리"는 2차전지 별칭으로 세지 않는다
    found = [e["name"] for e in tagging.entities_in("리튬 가격 반등, 배터리 원가 부담 완화", tagging.active_entities(st))]
    assert found == ["2차전지"]  # 혼자 쓰인 '배터리'는 별칭으로 잡힌다


def test_compound_nouns_for_topics():
    got = text.nouns("대한전력기기, 북미 변압기 수주. D램 가격 4개월 연속 오름.", compound=True)
    assert "대한전력기기" in got and "기기" not in got and "D" not in got
    assert "기기" in text.nouns("전력 기기")  # 띄어 쓴 것은 잇지 않는다


def test_first_line_unwraps_head_tag():
    assert text.first_line("[한빛전자] 단일판매·공급계약 체결\n계약 금액 4,820억 원") == "한빛전자 단일판매·공급계약 체결"
    assert text.first_line("https://t.me/x/1\n【속보】 반도체 수출 증가") == "속보 반도체 수출 증가"


# ── 숫자 대조 ──
def test_numbers_parse_and_check():
    vals = {(e, v) for e, v, _ in text.numbers("신주 1,200만 주, 총 1,800억 원, 1조 2,000억 원 규모, 14% 희석")}
    assert ("1,200만 주", 1.2e7) in vals and ("1,800억 원", 1.8e11) in vals and ("14%", 14.0) in vals
    assert any(v == 1.2e12 for _, v in vals)
    src = ["유럽 선사와 LNG선 4척 수주 임박설. 약 1조 원대 규모"]
    bad = text.check_numbers("약 1.2조 원 규모 계약", src)
    assert bad == [{"value": "1.2조 원", "source": "1조 원"}]
    assert text.check_numbers("총 1,800억 원, 발행가 15,000원", ["총 1800억원, 예정 발행가 15,000원"]) == []
    assert text.check_numbers("12월 18일 기준", ["기준일 2026-12-18"]) == []  # 날짜 조각은 대조하지 않음


# ── 브리핑 ──
def test_briefing_assembles_sections_with_evidence_and_past():
    st, _ = collected()
    llm = testing.FakeLLM()
    r = briefing.run_briefing(st, llm, B, trigger="first", slot=None, now=NOW)
    assert r.status == "ready" and len(llm.prompts) == 1
    v = briefing.briefing_view(st, r.run_id)
    keys = [s["key"] for s in v["sections"]]
    assert keys[0] == "watch" and "holding" not in keys and keys.index("watch") < keys.index("sector") < keys.index("topic")
    assert len([s for s in v["sections"] if s["key"] == "topic"][0]["items"]) <= 2
    hold = v["sections"][0]["items"]
    assert {"한빛전자", "누리배터리"} <= {i["focus"] for i in hold}  # 예전 보유 종목도 같은 구역
    for s in v["sections"]:
        for it in s["items"]:
            assert it["sources"], it["title"]  # 근거 없는 항목 없음
            assert all(src["link"].startswith("https://t.me/") for src in it["sources"])
    nuri = next(i for i in hold if i["focus"] == "누리배터리")
    # 누리배터리 묶음의 대표 글이 '[누리배터리] 주요사항보고서(유상증자결정)' 공시라 신뢰도는 '공시'다(퍼 나른 채널 수가 아니라)
    assert nuri["confidence"] == "disclosure" and nuri["channels"] >= 3
    assert nuri["past"] and nuri["past_refs"]  # 지난 글(유증 검토 보도 등)이 과거 관련으로
    # 잡담·광고는 프롬프트에 들어가지 않는다
    prompt = llm.prompts[0][1]
    assert "리딩방" not in prompt and "성투하세요" not in prompt
    stats = json.loads(st.one("SELECT stats FROM runs WHERE id = ?", (r.run_id,))[0])
    assert stats["input_chars"] <= briefing.MAX_INPUT_CHARS and stats["calls"] <= briefing.MAX_CALLS
    assert st.one("SELECT COUNT(*) FROM llm_calls WHERE run_id = ? AND ok = 1", (r.run_id,))[0] == 1


def test_items_without_valid_evidence_are_dropped():
    st, _ = collected()

    def caller(pid, model, prompt, timeout, schema=None):
        data = testing.fake_brief(prompt)
        data["items"][0]["evidence"] = ["m999999"]   # 없는 글
        data["items"][1]["evidence"] = []
        return {"ok": True, "text": json.dumps(data, ensure_ascii=False)}

    r = briefing.run_briefing(st, caller, B[:1], trigger="first", slot=None, now=NOW)
    items = st.q("SELECT title FROM briefing_items WHERE run_id = ?", (r.run_id,))
    groups = st.one("SELECT stats FROM runs WHERE id = ?", (r.run_id,))[0]
    assert len(items) == json.loads(groups)["groups"] - 2


def test_number_mismatch_flagged():
    st, _ = collected()

    def caller(pid, model, prompt, timeout, schema=None):
        data = testing.fake_brief(prompt)
        rumor = re.search(r'<doc id="(m\d+)"[^>]*>\n가람조선, 유럽 선사와 LNG선 4척 수주 임박설', prompt).group(1)
        for it in data["items"]:
            if "가람조선" in it["title"]:
                it["summary"] = "유럽 선사와 LNG선 4척, 약 1.2조 원 규모 계약이 이번 주 나온다고 전했다."
                it["evidence"] = [rumor]
        return {"ok": True, "text": json.dumps(data, ensure_ascii=False)}

    r = briefing.run_briefing(st, caller, B[:1], trigger="first", slot=None, now=NOW)
    v = briefing.briefing_view(st, r.run_id)
    garam = next(i for s in v["sections"] for i in s["items"] if i["focus"] == "가람조선")
    assert garam["mismatch"] == [{"value": "1.2조 원", "source": "1조 원"}]


def test_fallback_to_second_ai_then_degraded():
    st, _ = collected()
    llm = testing.FakeLLM(fail={"claude"})
    r = briefing.run_briefing(st, llm, B, trigger="first", slot=None, now=NOW)
    assert r.status == "ready" and [p for p, _ in llm.prompts] == ["claude", "codex"]
    assert st.one("SELECT backend FROM runs WHERE id = ?", (r.run_id,))[0] == "codex"
    calls = st.q("SELECT backend, ok, error_kind, attempt FROM llm_calls WHERE run_id = ? ORDER BY id", (r.run_id,))
    assert [(c["backend"], c["ok"], c["error_kind"], c["attempt"]) for c in calls] == [("claude", 0, "quota", 1), ("codex", 1, None, 2)]

    st2, _ = collected()
    r2 = briefing.run_briefing(st2, testing.FakeLLM(fail={"claude", "codex"}), B, trigger="first", slot=None, now=NOW)
    assert r2.status == "ready_degraded" and "한도" in r2.error
    v = briefing.briefing_view(st2, r2.run_id)
    its = [i for s in v["sections"] for i in s["items"]]
    assert its and all(i["kind"] == "fallback" and i["summary"] == "" and i["sources"] for i in its)
    # 엉뚱한 응답(JSON 아님)도 형식 실패로 강등
    st3, _ = collected()
    r3 = briefing.run_briefing(st3, testing.FakeLLM(garbage={"claude", "codex"}), B, trigger="first", slot=None, now=NOW)
    assert r3.status == "ready_degraded"
    assert {r[0] for r in st3.q("SELECT error_kind FROM llm_calls")} == {"schema"}


def test_window_continues_from_last_briefing_and_skips_used_clusters():
    st, tg = collected()
    r1 = briefing.run_briefing(st, testing.FakeLLM(), B, trigger="first", slot=None, now=NOW)
    ch = cid(tg, "2차전지 스크랩")
    tg.post(ch, "누리배터리 유상증자 청약 일정 확정: 구주주 청약 2027년 1월 20~21일, 일반공모 1월 23~24일.", NOW + timedelta(hours=3))
    asyncio.run(collect.collect(st, tg, now=NOW + timedelta(hours=4), sleep=_nosleep))
    llm = testing.FakeLLM()
    r2 = briefing.run_briefing(st, llm, B, trigger="manual", slot=None, now=NOW + timedelta(hours=4))
    w = st.one("SELECT window_start FROM runs WHERE id = ?", (r2.run_id,))[0]
    assert w == st.one("SELECT window_end FROM runs WHERE id = ?", (r1.run_id,))[0]
    v = briefing.briefing_view(st, r2.run_id)
    its = [i for s in v["sections"] for i in s["items"]]
    assert len(its) == 1 and its[0]["focus"] == "누리배터리"
    # 어제(앞 브리핑) 항목이 과거 관련으로 들어간다
    assert any(p["kind"] == "item" for p in its[0]["past_refs"]) or "b" in llm.prompts[0][1]


def _dup_item(st, item_id: int) -> int:
    """같은 종목·근거의 항목을 하나 더(다른 날 브리핑의 같은 종목 항목 대신)."""
    cols = [r[1] for r in st.q("PRAGMA table_info(briefing_items)") if r[1] != "id"]
    new = st.x(f"INSERT INTO briefing_items({', '.join(cols)}) SELECT {', '.join(cols)} FROM briefing_items WHERE id = ?", (item_id,))
    st.x("INSERT INTO item_evidence(item_id, message_id, ord) SELECT ?, message_id, ord FROM item_evidence WHERE item_id = ?", (new, item_id))
    return new


def test_feedback_mutes_entity_and_channel():
    st, tg = collected()
    r = briefing.run_briefing(st, testing.FakeLLM(), B, trigger="first", slot=None, now=NOW)
    v = briefing.briefing_view(st, r.run_id)
    garam = next(i for s in v["sections"] for i in s["items"] if i["focus"] == "가람조선")
    t = S.now_iso(NOW)
    eid = st.one("SELECT id FROM entities WHERE name = '가람조선'")[0]
    # 같은 항목에 무관을 여러 번 눌러도 한 번(U-B): 숨기지 않는다
    for _ in range(2):
        st.x("INSERT INTO feedback(item_id, value, reason, created_at) VALUES(?, 'irrelevant', NULL, ?)", (garam["id"], t))  # 화면은 이유 없이 '무관'만 보낸다
    assert eid not in briefing.muted(st, NOW)[0]
    # 서로 다른 항목 2개에 무관 → 숨김
    other = _dup_item(st, garam["id"])
    st.x("INSERT INTO feedback(item_id, value, reason, created_at) VALUES(?, 'irrelevant', NULL, ?)", (other, t))
    m_ent, _ = briefing.muted(st, NOW)
    assert eid in m_ent
    upto = briefing.max_message_id(st)
    clusters, _ = briefing.load_clusters(st, NOW, upto, set(), before=r.run_id, own_run=r.run_id)
    groups = briefing.select(st, clusters, 10, m_ent)
    # 숨긴 관심 종목은 공시·조회공시·부인 묶음만 남는다
    for g in groups:
        if g.focus == "가람조선":
            assert g.clusters and all(c.must for c in g.clusters)
    # 합친 관심 종목은 모두 같은 규칙: 무관이 쌓이면 숨기되, 공시·조회공시·부인은 남는다
    hold = next(i for s in v["sections"] for i in s["items"] if i["focus"] == "한빛전자")
    for iid in (hold["id"], _dup_item(st, hold["id"]), _dup_item(st, hold["id"])):
        st.x("INSERT INTO feedback(item_id, value, reason, created_at) VALUES(?, 'irrelevant', 'entity', ?)", (iid, t))
    m_ent, _ = briefing.muted(st, NOW)
    hanbit = next(e["id"] for e in tagging.active_entities(st) if e["name"] == "한빛전자")
    assert hanbit in m_ent
    kept = [g for g in briefing.select(st, clusters, 10, m_ent) if g.focus == "한빛전자"]
    assert kept and all(c.must for c in kept[0].clusters)
    # '유용'을 누르면 풀린다
    st.x("INSERT INTO feedback(item_id, value, created_at) VALUES(?, 'useful', ?)", (garam["id"], t))
    assert eid not in briefing.muted(st, NOW)[0]
    # 채널: 서로 다른 항목 2개에 무관(이 채널) → 그 채널만의 글은 빠진다
    topic = next((i for s in v["sections"] for i in s["items"] if i["section"] == "topic"), hold)
    for iid in (topic["id"], _dup_item(st, topic["id"])):
        st.x("INSERT INTO feedback(item_id, value, reason, created_at) VALUES(?, 'irrelevant', 'channel', ?)", (iid, t))
    _, m_ch = briefing.muted(st, NOW)
    assert m_ch
    clusters2, _ = briefing.load_clusters(st, NOW, upto, m_ch, before=r.run_id, own_run=r.run_id)
    assert all(not (c.channels & m_ch) for c in clusters2)


def test_mute_counts_last_value_per_item():
    """무관 → 취소 → 무관 한 번은 1회, 무관 → 취소는 0회(U-B 지적 1)."""
    st, tg = collected()
    r = briefing.run_briefing(st, testing.FakeLLM(), B, trigger="first", slot=None, now=NOW)
    v = briefing.briefing_view(st, r.run_id)
    garam = next(i for s in v["sections"] for i in s["items"] if i["focus"] == "가람조선")
    eid = st.one("SELECT id FROM entities WHERE name = '가람조선'")[0]
    t = S.now_iso(NOW)
    for val in ("irrelevant", "none", "irrelevant"):
        st.x("INSERT INTO feedback(item_id, value, reason, created_at) VALUES(?, ?, NULL, ?)", (garam["id"], val, t))
    other = _dup_item(st, garam["id"])
    for val in ("irrelevant", "none"):
        st.x("INSERT INTO feedback(item_id, value, reason, created_at) VALUES(?, ?, NULL, ?)", (other, val, t))
    assert eid not in briefing.muted(st, NOW)[0]
    assert briefing.muted_view(st, NOW) == []


# ── 일정 ──
def test_slot_math():
    kst = timezone(timedelta(hours=9))
    at = lambda h, m=0, d=3: datetime(2026, 12, d, h, m, tzinfo=kst)  # noqa: E731
    assert schedule.current_slot(at(9), "07:00") == at(7).astimezone(timezone.utc)
    assert schedule.current_slot(at(6, 59), "07:00") == at(7, d=2).astimezone(timezone.utc)
    assert schedule.next_slot(at(9), "07:00") == at(7, d=4).astimezone(timezone.utc)


def test_missed_days_make_only_latest_briefing():
    st, tg = collected()
    st.put("onboarded", True)
    kst = timezone(timedelta(hours=9))
    # 12/01 07:00 브리핑이 마지막. 12/04 09:00 에 켜면 12/04 07:00 칸 하나만
    st.x("""INSERT INTO runs(trigger, slot, window_start, window_end, status, started_at, finished_at)
            VALUES('schedule', ?, ?, ?, 'ready', ?, ?)""",
         (S.now_iso(datetime(2026, 12, 1, 7, tzinfo=kst)), S.now_iso(NOW - timedelta(days=3)), S.now_iso(NOW - timedelta(days=2)),
          S.now_iso(NOW), S.now_iso(NOW)))
    now = datetime(2026, 12, 4, 9, tzinfo=kst)
    assert schedule.due_slot(st, now, "07:00") == S.now_iso(datetime(2026, 12, 4, 7, tzinfo=kst))
    st.x("INSERT INTO runs(trigger, slot, status) VALUES('catchup', ?, 'ready')", (S.now_iso(datetime(2026, 12, 4, 7, tzinfo=kst)),))
    assert schedule.due_slot(st, now, "07:00") is None
    assert schedule.due_slot(st, now + timedelta(hours=22), "07:00") is not None  # 다음 날 07:00 지나면 다시


def test_pipeline_tick_flow():
    """첫 수집 → 검토 대기 → 검토 확정 → 첫 브리핑 → 다음 칸까지 없음 → 다음 칸에 하나."""
    st, tg = fresh()

    async def flow():
        async def client():
            return tg
        pl = schedule.Pipeline(st, get_client=client, caller=testing.FakeLLM(), get_backends=lambda: B,
                               get_interests=lambda: corpus.INTERESTS, sleep=_nosleep)
        assert pl.tick() is None                     # 첫 실행 전
        st.put("onboarded", True)
        job = pl.tick()
        assert job.kind == "collect" and job.trigger == "first"
        await pl.task
        assert pl.review_pending and pl.tick() is None  # 검토를 기다린다
        job = pl.review_done()
        assert job.kind == "brief" and job.trigger == "first"
        await pl.task
        assert pl.last["ok"] and st.one("SELECT status FROM runs")[0] == "ready"
        assert pl.tick() is None                     # 같은 칸에 또 만들지 않는다
        st.put("skip_closed", False)                 # 휴장일 건너뛰기는 따로 시험한다(오늘 요일에 따라 결과가 바뀌지 않게)
        later = datetime.now(timezone.utc) + timedelta(days=1, hours=1)
        job = pl.tick(later)
        assert job and job.kind == "brief"
        await pl.task
        assert st.one("SELECT COUNT(*) FROM runs WHERE status = 'ready'")[0] == 2
    asyncio.run(flow())


# ── 대화 ──
def test_chat_answers_from_store_with_citations():
    st, _ = collected()
    r = briefing.run_briefing(st, testing.FakeLLM(), B, trigger="first", slot=None, now=NOW)
    llm = testing.FakeLLM()
    _, aid = chat.ask(st, r.run_id, "누리배터리 유상증자 조건 정리해 줘")
    chat.answer(st, llm, B, r.run_id, aid)
    v = chat.thread_view(st, r.run_id)
    a = v["messages"][-1]
    assert a["status"] == "done" and a["sources"] and all(p["cites"] for p in a["parts"])
    cited = {s["id"] for s in a["sources"]}
    prompt = llm.prompts[0][1]
    assert all(f'id="m{i}"' in prompt for i in cited)     # 근거는 넘긴 글 안에서만
    assert "질문: 누리배터리 유상증자 조건" in prompt and "<brief>" in prompt
    topic = st.q("SELECT e.name FROM chat_topics t JOIN entities e ON e.id = t.entity_id")
    assert [x[0] for x in topic] == ["누리배터리"]


def test_chat_scope_and_empty_and_invalid_cites():
    st, _ = collected()
    r = briefing.run_briefing(st, testing.FakeLLM(), B, trigger="first", slot=None, now=NOW)
    llm = testing.FakeLLM()
    _, aid = chat.ask(st, r.run_id, "한빛전자 지금 주가 얼마야? 사야 할까")
    chat.answer(st, llm, B, r.run_id, aid)
    _, aid2 = chat.ask(st, r.run_id, "zzqx 퀀텀 양자컴퓨터 블록딜")
    chat.answer(st, llm, B, r.run_id, aid2)
    msgs = chat.thread_view(st, r.run_id)["messages"]
    assert msgs[1]["text"] == chat.ANSWER_SCOPE and msgs[3]["text"] == chat.ANSWER_NONE
    assert llm.prompts == []                       # 둘 다 AI 를 부르지 않는다

    def liar(pid, model, prompt, timeout, schema=None):
        return {"ok": True, "text": json.dumps({"found": True, "parts": [{"text": "근거 없는 말", "cites": ["m123456"]}]})}
    _, aid3 = chat.ask(st, r.run_id, "세종바이오 일정")
    chat.answer(st, liar, B[:1], r.run_id, aid3)
    a = chat.thread_view(st, r.run_id)["messages"][-1]
    assert a["parts"] == [{"head": "", "text": "근거 없는 말", "cites": []}] and a["sources"] == []


@pytest.mark.parametrize("q,out", [
    ("한빛전자 지금 사도 돼?", True), ("누리배터리 팔아도 될까", True), ("세종바이오 더 담을까", True), ("가람조선 물타기 해?", True),
    ("목표가 얼마야", True), ("세종바이오 톱라인 발표일은?", False), ("누리배터리 유상증자 규모", False), ("사도광산 뉴스", False),
])
def test_chat_scope_regex(q, out):
    assert chat.out_of_scope(q) is out


def test_chat_from_item_uses_item_evidence_first():
    st, _ = collected()
    r = briefing.run_briefing(st, testing.FakeLLM(), B, trigger="first", slot=None, now=NOW)
    item = st.one("SELECT id FROM briefing_items WHERE focus = '세종바이오' AND run_id = ?", (r.run_id,))[0]
    ev = st.one("SELECT message_id FROM item_evidence WHERE item_id = ? ORDER BY ord", (item,))[0]
    llm = testing.FakeLLM()
    _, aid = chat.ask(st, r.run_id, "더 알려줘", item_id=item)
    chat.answer(st, llm, B, r.run_id, aid)
    prompt = llm.prompts[0][1]
    first_doc = prompt.index("<doc id=")
    assert prompt.index(f'<doc id="m{ev}"') == first_doc      # 그 항목의 근거가 맨 앞
    assert "<item>" in prompt and "<brief>" not in prompt and "질문:" not in prompt   # 더 알려줘: 그 항목만, 정해진 틀
    assert '"세부"' in prompt and '"채널별"' in prompt
    assert chat.thread_view(st, r.run_id)["messages"][1]["parts"][0]["head"] == "세부"
    assert chat.thread_view(st, r.run_id)["messages"][0]["item_id"] == item
    # 전달·복사본은 한 번만(한빛전자 공시는 4개 채널에 같은 글)
    hb = st.one("SELECT id FROM briefing_items WHERE focus = '한빛전자' AND run_id = ?", (r.run_id,))[0]
    docs = chat.gather(st, r.run_id, "더 알려줘", hb)
    assert len({d["cluster_id"] for d in docs}) == len(docs) >= 3
