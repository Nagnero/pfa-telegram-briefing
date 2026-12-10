"""I6 시험: 소식 성격('(풍문)' 표시 바로잡기), 저장소 v3 → v4 옮기기, 브리핑 목록(건너뛴 실행 빼기·항목 수), 대화의 미확인 표시.

실행: python -X utf8 -m pytest core/tests -q
"""
from __future__ import annotations

import asyncio
import json
import random
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import nature_cases as NC  # noqa: E402
from pfa import briefing, chat, collect, corpus, nature, store as S, tagging, testing  # noqa: E402
from pfa.llm import Backend  # noqa: E402

NOW = datetime(2026, 12, 3, 0, 30, tzinfo=timezone.utc)
B = [Backend("claude", "sonnet"), Backend("codex", "gpt-x")]
ALL = [(g, t, n, s) for g, cases in NC.GROUPS.items() for t, n, s in cases]


async def _nosleep(_s):
    return None


def collected(interests=None):
    st = S.Store(":memory:")
    tg = testing.corpus_telegram(NOW)
    st.set_selected([{"id": c.id, "title": c.title, "username": c.username} for c in tg.channels.values()])
    tagging.sync_entities(st, interests or corpus.INTERESTS)
    asyncio.run(collect.collect(st, tg, now=NOW, sleep=_nosleep))
    return st, tg


# ── 1. 규칙 판정 표 ──
@pytest.mark.parametrize("group, body, want, src", ALL, ids=[f"{g}-{i}" for i, (g, *_r) in enumerate(ALL)])
def test_classify_table(group, body, want, src):
    got = nature.classify(body)
    assert got[0] == want, (group, body, got)
    if src is not NC.ANY:
        assert got[1] == src, (group, body, got)


def test_each_kind_has_ten_or_more_cases():
    for g in ("press", "announce_company", "announce_agency", "event", "clinical", "unverified", "research", "none"):
        assert len(NC.GROUPS[g]) >= 10, g


# 사용자 브리핑 2번의 7개 항목과 같은 유형(전부 '(풍문)'이 붙었던 것)
USER_SEVEN = [
    "한국경제 보도에 따르면 세종바이오는 미국 법인 설립을 검토 중이다.",
    "[한국경제] 한빛전자, 북미 데이터센터 전력모듈 증설 검토",
    "세종바이오, SJ-201 임상 2상 예비 분석 결과 공개",
    "한빛전자, 화성 R&D 연구시설 개소",
    "김민수 의원, 금융위에 공매도 전산화 지연 사유 묻는 서한 발송",
    "식약처, 바이오시밀러 허가 심사 기간 단축 방안 발표",
    "한국배터리산업협회, 12/10 전고체 배터리 세미나 개최",
]


def test_user_seven_types_are_not_unverified_and_have_quiet_labels():
    labels = [nature.label(*nature.decide([b], "unverified", "")) for b in USER_SEVEN]
    assert "미확인" not in labels
    assert labels == ["보도 · 한국경제", "보도 · 한국경제", "발표", "발표", "발표 · 김민수 의원", "발표 · 식품의약품안전처", "발표"]


# ── 2. AI 값은 보조 ──
def test_ai_unverified_never_overrides_rules():
    for g, body, want, _ in ALL:
        if want == "unverified":
            continue
        n, _s = nature.decide([body], "unverified", "")
        assert n == want and n != "unverified", (g, body, n)


def test_random_ai_values_never_spam_unverified():
    """가짜 AI 가 아무 값(성격·출처 이름·쓰레기)을 줘도, 규칙이 소문 표시를 찾지 못한 글은 '미확인'이 되지 않는다."""
    rnd = random.Random(6)
    names = ["", "업계", "회사", "한국경제", "가람증권", "더팩트", "xx", "a" * 30, "세종바이오", "관계자", None, 3]
    natures = list(nature.LLM_NATURES) + ["rumor", "", None, "풍문"]
    clean = [(g, b, w) for g, b, w, _ in ALL if w != "unverified"]
    for _ in range(3000):
        g, body, want = rnd.choice(clean)
        n, _s = nature.decide([body], rnd.choice(natures), rnd.choice(names))
        assert n != "unverified", (g, body)
        assert n == want or (want is None and n in ("announcement", "press", "research")), (g, body, n)


def test_ai_source_only_when_in_evidence_text():
    body = "더팩트에 따르면 동해소재는 고체전해질 2공장 부지를 확보했다."  # '더팩트'는 규칙 목록에 없다
    assert nature.classify(body) == (None, None)
    assert nature.decide([body], "press", "더팩트") == ("press", "더팩트")
    assert nature.decide([body], "press", "한국경제") == (None, None)       # 근거 글에 없는 이름
    assert nature.decide([body], "announcement", "업계") == (None, None)    # 흔한 낱말
    assert nature.decide([body], "disclosure", "") == (None, None)          # 공시는 규칙만
    assert nature.decide([body], "unverified", "") == (None, None)          # 소문 표시 없음
    rumor = "업계에 따르면(더팩트) 동해소재 매각 추진"
    assert nature.classify(rumor)[0] == "unverified"
    assert nature.decide([rumor], "press", "더팩트") == ("press", "더팩트")  # 규칙이 모르는 매체를 AI 가 짚음
    assert nature.decide([rumor], "press", "") == ("unverified", None)
    # 규칙이 성격은 알지만 이름을 모를 때만 AI 이름을 쓴다
    assert nature.decide(["한빛전자, 화성 R&D 연구시설 개소"], "announcement", "한빛전자") == ("announcement", "한빛전자")
    assert nature.decide(["한빛전자, 화성 R&D 연구시설 개소"], "press", "한빛전자") == ("announcement", None)


def test_item_takes_most_confirmed_source():
    rumor = "업계 얘기로는 가람조선 LNG선 수주 임박"
    press = "[한국경제] 가람조선, LNG선 2척 수주 협상"
    inquiry = "[가람조선] 조회공시 요구(풍문 또는 보도) — LNG선 수주설"
    firm = "[가람조선] 단일판매·공급계약 체결: LNG선 2척, 6,400억 원"
    plain = "[속보] 가람조선 LNG선 2척 수주"
    assert nature.decide([rumor, press]) == ("press", "한국경제")
    assert nature.decide([rumor, inquiry])[0] == "inquiry"
    assert nature.decide([rumor, firm, press])[0] == "disclosure"
    assert nature.decide([rumor, plain])[0] == "unverified"
    assert nature.decide([plain]) == (None, None)


def test_labels():
    assert nature.label("press", "한국경제") == "보도 · 한국경제"
    assert nature.label("research", "가람증권") == "리서치 · 가람증권"
    assert nature.label("announcement", None) == "발표"
    assert nature.label("disclosure", "x") == "공시" and nature.label("inquiry") == "조회공시"
    assert nature.label("unverified", "x") == "미확인" and nature.label(None) == ""


@pytest.mark.parametrize("raw, out", [
    ("가람조선 LNG선 수주 임박 (풍문)", "가람조선 LNG선 수주 임박"),
    ("가람조선 LNG선 수주 임박(풍문)", "가람조선 LNG선 수주 임박"),
    ("가람조선 [미확인] 수주 임박", "가람조선 수주 임박"),
    ("수주 임박 (12/03) (풍문)", "수주 임박 (12/03)"),
    ("조회공시 요구(풍문 또는 보도)", "조회공시 요구(풍문 또는 보도)"),
    ("", ""),
])
def test_strip_tags(raw, out):
    assert nature.strip_tags(raw) == out


def test_prompts_no_longer_tag_rumors():
    assert '"(풍문)"을 붙인다' not in briefing.PROMPT_HEAD and "(풍문)\"을 붙인다" not in chat.PROMPT_HEAD
    assert "공시가 아니라는 이유만으로 unverified 를 고르지 않는다" in briefing.PROMPT_HEAD
    assert '"(풍문)", "(미확인)" 같은 꼬리표를 붙이지 않는다' in chat.PROMPT_HEAD
    assert '"(풍문)", "(미확인)" 같은 꼬리표를 붙이지 않는다' in chat.PROMPT_HEAD_WEB
    props = briefing.ITEM_SCHEMA["properties"]["items"]["items"]
    assert {"nature", "source"} <= set(props["required"])
    assert props["properties"]["nature"]["enum"] == list(nature.LLM_NATURES)


# ── 3. 브리핑 전체: 가짜 AI 가 모든 항목을 '미확인'이라 하고 제목에 '(풍문)'을 붙여도 ──
def _evidence_bodies(st, item_id):
    return [r["body"] for r in st.q("""SELECT m.body FROM item_evidence e JOIN messages m ON m.id = e.message_id
                                       WHERE e.item_id = ? ORDER BY e.ord""", (item_id,))]


@pytest.mark.parametrize("fake_nature", list(nature.LLM_NATURES))
def test_briefing_with_wrong_ai_values_shows_unverified_only_for_rumors(monkeypatch, fake_nature):
    monkeypatch.setattr(testing, "FAKE_NATURE", fake_nature)
    st, _ = collected()
    r = briefing.run_briefing(st, testing.FakeLLM(), B, trigger="first", slot=None, now=NOW, items_cap=12)
    v = briefing.briefing_view(st, r.run_id)
    items = [i for s in v["sections"] for i in s["items"]]
    assert len(items) >= 8
    for it in items:
        assert "(풍문)" not in it["title"] + it["summary"] + it["past"]
        bodies = _evidence_bodies(st, it["id"])
        rule = nature.decide(bodies)
        if it["nature"] == "unverified":
            assert rule[0] == "unverified" and any(nature.classify(b)[0] == "unverified" for b in bodies)
        if fake_nature in ("unverified", "disclosure", "unknown"):
            assert (it["nature"], it["source_name"]) == rule  # AI 값이 화면을 바꾸지 못한다
    shown = [it["nature"] for it in items]
    assert shown.count("unverified") <= len(items) // 3, shown
    assert "disclosure" in shown and "inquiry" in shown and "announcement" in shown
    # AI 값은 저장되어 있다(보조 값)
    stored = {r["nature"] for r in st.q("SELECT nature FROM briefing_items WHERE kind = 'llm'")}
    assert stored == {fake_nature}


def test_degraded_briefing_still_gets_rule_nature():
    st, _ = collected()
    r = briefing.run_briefing(st, None, [], trigger="first", slot=None, now=NOW, items_cap=12)
    v = briefing.briefing_view(st, r.run_id)
    items = [i for s in v["sections"] for i in s["items"]]
    assert v["status"] == "ready_degraded" and any(i["nature"] == "disclosure" for i in items)
    assert all(i["nature"] == nature.decide(_evidence_bodies(st, i["id"]))[0] for i in items)


# ── 4. 저장소 v3 → v4: 사용자 저장소와 같은 모양(브리핑 2개·건너뛴 실행 1개·대화 4개) ──
USER_V2_TITLES = [
    ("세종바이오 미국 법인 설립 검토 (풍문)", "한국경제 보도에 따르면 세종바이오는 미국 법인 설립을 검토 중이다."),
    ("세종바이오 SJ-201 2상 예비 분석 공개 (풍문)", "세종바이오, SJ-201 임상 2상 예비 분석 결과 공개"),
    ("한빛전자 화성 연구시설 개소 (풍문)", "한빛전자, 화성 R&D 연구시설 개소"),
    ("김민수 의원 공매도 전산화 서한 (풍문)", "김민수 의원, 금융위에 공매도 전산화 지연 사유 묻는 서한 발송"),
    ("식약처 허가 심사 단축 (풍문)", "식약처, 바이오시밀러 허가 심사 기간 단축 방안 발표"),
    ("전고체 배터리 세미나 개최(풍문)", "한국배터리산업협회, 12/10 전고체 배터리 세미나 개최"),
    ("한빛전자 증설 검토 (풍문)", "[한국경제] 한빛전자, 북미 데이터센터 전력모듈 증설 검토"),
]


def _v3_store_like_user(path: Path) -> None:
    db = sqlite3.connect(str(path), isolation_level=None)
    db.execute("PRAGMA journal_mode = WAL")
    for i in range(3):
        db.executescript("BEGIN;\n" + S.MIGRATIONS[i] + f"\nPRAGMA user_version = {i + 1};\nCOMMIT;")
    t0 = datetime(2026, 12, 3, 22, 0, tzinfo=timezone.utc)  # 12/04 07:00 KST
    iso = S.now_iso
    db.execute("BEGIN")
    db.execute("INSERT INTO channels(id, title, username, selected, added_at) VALUES(1, '경제 속보', 'eco', 1, ?)", (iso(t0),))
    first = [("한빛전자 공급계약 4,820억 원 (풍문)", "[한빛전자] 단일판매·공급계약 체결: 4,820억 원"),
             ("가람조선 수주 임박설 (풍문)", "업계 얘기로는 가람조선 LNG선 수주 임박"),
             ("누리배터리 목표가 하향 (풍문)", "가람증권: 누리배터리 목표주가 41,000원으로 하향")]
    mid = 0
    for run, (trig, rows, end) in enumerate([("first", first, t0), ("manual", USER_V2_TITLES, t0 + timedelta(hours=11))], start=1):
        db.execute("""INSERT INTO runs(id, trigger, window_start, window_end, status, started_at, finished_at, max_message_id, backend)
                      VALUES(?, ?, ?, ?, 'ready', ?, ?, ?, 'claude')""",
                   (run, trig, iso(end - timedelta(hours=24 if run == 1 else 11)), iso(end), iso(end), iso(end), mid + len(rows)))
        for rank, (title, body) in enumerate(rows, start=1):
            mid += 1
            db.execute("""INSERT INTO messages(id, channel_id, msg_id, date, body, tok, junk, cluster_id, fetched_at)
                          VALUES(?, 1, ?, ?, ?, '', 0, NULL, ?)""", (mid, mid, iso(end - timedelta(minutes=30)), body, iso(end)))
            iid = db.execute("""INSERT INTO briefing_items(run_id, rank, section, title, summary, past, confidence, kind, origin_count)
                                VALUES(?, ?, 'holding', ?, ?, ?, 'single', 'llm', 1)""",
                             (run, rank, title, body + " (풍문)", "12/02 이전 소식. (풍문)" if rank == 1 else "")).lastrowid
            db.execute("INSERT INTO item_evidence(item_id, message_id, ord) VALUES(?, ?, 0)", (iid, mid))
    db.execute("""INSERT INTO runs(id, trigger, status, started_at, finished_at, stats) VALUES(3, 'manual', 'skipped', ?, ?, '{"messages_in": 0}')""",
               (iso(t0 + timedelta(hours=12)), iso(t0 + timedelta(hours=12))))
    db.execute("INSERT INTO threads(id, run_id, created_at) VALUES(1, 1, ?)", (iso(t0),))
    parts = json.dumps([{"head": "", "text": "LNG선 2척 협상 중 (12/03) (풍문)", "cites": [2]}], ensure_ascii=False)
    msgs = [("user", "가람조선 수주 (풍문) 맞아?", "[]", None), ("assistant", "LNG선 2척 협상 중 (12/03) (풍문)", parts, 1),
            ("user", "더 알려줘", "[]", None), ("assistant", "공시 없음", json.dumps([{"head": "확인", "text": "공시 없음", "cites": []}],
                                                                             ensure_ascii=False), 3)]
    for i, (role, text, p, reply) in enumerate(msgs, start=1):
        db.execute("""INSERT INTO chat_messages(id, thread_id, role, text, parts, status, reply_to, created_at)
                      VALUES(?, 1, ?, ?, ?, 'done', ?, ?)""", (i, role, text, p, reply, iso(t0 + timedelta(minutes=i))))
    db.execute("INSERT INTO settings(key, value) VALUES('onboarded', 'true')")
    db.execute("COMMIT")
    db.close()


def test_v4_migration_from_user_like_v3_store(tmp_path):
    path = tmp_path / "pfa.db"
    _v3_store_like_user(path)
    st = S.Store(path)
    assert st.version() == S.SCHEMA_VERSION == 7
    # 백업은 옮기기 전 그대로
    bak = sqlite3.connect(str(tmp_path / "pfa.v3.bak"))
    assert bak.execute("PRAGMA user_version").fetchone()[0] == 3
    assert bak.execute("SELECT COUNT(*) FROM briefing_items WHERE title LIKE '%(풍문)%'").fetchone()[0] == 10
    bak.close()
    # 꼬리표만 지워지고 나머지는 그대로
    assert st.one("SELECT COUNT(*) FROM briefing_items")[0] == 10
    assert st.one("SELECT COUNT(*) FROM briefing_items WHERE title LIKE '%풍문%' OR summary LIKE '%풍문%' OR past LIKE '%풍문%'")[0] == 0
    assert st.one("SELECT title FROM briefing_items WHERE run_id = 2 AND rank = 6")[0] == "전고체 배터리 세미나 개최"
    assert st.one("SELECT past FROM briefing_items WHERE run_id = 1 AND rank = 1")[0] == "12/02 이전 소식."
    assert st.one("SELECT COUNT(*) FROM briefing_items WHERE nature IS NULL AND source_name IS NULL")[0] == 10
    # 목록: 건너뛴 실행은 빠지고, 항목 수가 붙는다
    runs = briefing.run_list(st)
    assert [(r["id"], r["items"], r["trigger"]) for r in runs] == [(1, 3, "first"), (2, 7, "manual")]
    # 옛 항목의 성격은 규칙으로 다시 매긴다
    v2 = briefing.briefing_view(st, 2)
    shown = [nature.label(i["nature"], i["source_name"]) for s in v2["sections"] for i in s["items"]]
    assert shown == ["보도 · 한국경제", "발표", "발표", "발표 · 김민수 의원", "발표 · 식품의약품안전처", "발표", "보도 · 한국경제"]
    v1 = briefing.briefing_view(st, 1)
    assert [i["nature"] for s in v1["sections"] for i in s["items"]] == ["disclosure", "unverified", "research"]
    # 대화: AI 답의 꼬리표만 지운다. 사용자가 쓴 질문은 그대로
    t = chat.thread_view(st, 1)
    assert [m["role"] for m in t["messages"]] == ["user", "assistant", "user", "assistant"]
    assert t["messages"][0]["text"] == "가람조선 수주 (풍문) 맞아?"
    assert t["messages"][1]["text"] == "LNG선 2척 협상 중 (12/03)" and t["messages"][1]["parts"][0]["text"] == "LNG선 2척 협상 중 (12/03)"
    assert t["messages"][1]["parts"][0].get("unverified") is True  # 근거 글이 '업계 얘기'
    assert chat.thread_view(st, 2)["messages"] == []
    st.close()
    st = S.Store(path)  # 다시 열어도 옮기기가 다시 돌지 않는다
    assert st.version() == S.SCHEMA_VERSION and st.one("SELECT COUNT(*) FROM briefing_items")[0] == 10
    st.close()


def test_v4_migration_failure_rolls_back(tmp_path, monkeypatch):
    path = tmp_path / "pfa.db"
    _v3_store_like_user(path)
    orig = list(S.MIGRATIONS)
    monkeypatch.setattr(S, "MIGRATIONS", [S.V1, S.V2, S.V3, S.V4 + "\nSELECT no_such_function();", *orig[4:]])
    with pytest.raises(sqlite3.Error):
        S.Store(path)
    db = sqlite3.connect(str(path))
    assert db.execute("PRAGMA user_version").fetchone()[0] == 3
    assert "nature" not in {r[1] for r in db.execute("PRAGMA table_info(briefing_items)")}
    assert db.execute("SELECT COUNT(*) FROM briefing_items WHERE title LIKE '%(풍문)%'").fetchone()[0] == 10
    db.close()
    monkeypatch.setattr(S, "MIGRATIONS", orig)
    st = S.Store(path)
    assert st.version() == S.SCHEMA_VERSION
    st.close()


# ── 5. 브리핑 목록: 만든 브리핑만 ──
def test_run_list_has_only_made_briefings_with_item_counts():
    st = S.Store(":memory:")
    for i, status in enumerate(["ready", "skipped", "failed", "running", "ready_degraded", "ready"], start=1):
        st.x("INSERT INTO runs(id, trigger, status, started_at, finished_at) VALUES(?, ?, ?, ?, ?)",
             (i, "manual" if i > 1 else "first", status, S.now_iso(NOW + timedelta(hours=i)),
              S.now_iso(NOW + timedelta(hours=i)) if status != "running" else None))
    for run, n in ((1, 2), (5, 1)):
        for k in range(n):
            st.x("INSERT INTO briefing_items(run_id, rank, section, title, confidence, kind) VALUES(?, ?, 'holding', 't', 'single', 'llm')",
                 (run, k + 1))
    runs = briefing.run_list(st)
    assert [(r["id"], r["status"], r["items"]) for r in runs] == [(1, "ready", 2), (5, "ready_degraded", 1), (6, "ready", 0)]
    assert runs[0]["trigger"] == "first" and runs[0]["created_at"]


# ── 6. 대화: 꼬리표 지우기, 근거가 모두 소문인 줄만 미확인 ──
def test_chat_answer_strips_tags_and_marks_rumor_only_lines():
    st, _ = collected()
    r = briefing.run_briefing(st, testing.FakeLLM(), B, trigger="first", slot=None, now=NOW, items_cap=12)
    _, aid = chat.ask(st, r.run_id, "가람조선 수주 임박")
    chat.answer(st, testing.FakeLLM(), B, r.run_id, aid, now=NOW)
    t = chat.thread_view(st, r.run_id)
    a = t["messages"][-1]
    assert a["status"] == "done" and a["parts"]
    for p in a["parts"]:
        assert "(풍문)" not in p["text"]
        bodies = [s["excerpt"] for s in a["sources"] if s["id"] in p["cites"]]
        full = [st.one("SELECT body FROM messages WHERE id = ?", (c,))[0] for c in p["cites"]]
        assert bool(p.get("unverified")) == (nature.decide(full)[0] == "unverified"), (p, bodies)
    stored = json.loads(st.one("SELECT parts FROM chat_messages WHERE id = ?", (aid,))[0])
    assert all("(풍문)" not in p["text"] for p in stored)


def test_chat_view_marks_only_rumor_lines():
    st = S.Store(":memory:")
    st.set_selected([{"id": 1, "title": "채널", "username": "c"}])
    bodies = ["업계 얘기로는 가람조선 LNG선 수주 임박", "[한국경제] 가람조선, LNG선 2척 수주 협상", "코스피 2,512.3 마감"]
    for i, b in enumerate(bodies, start=1):
        st.x("INSERT INTO messages(id, channel_id, msg_id, date, body) VALUES(?, 1, ?, ?, ?)", (i, i, S.now_iso(NOW), b))
    run = st.x("INSERT INTO runs(trigger, status, started_at, finished_at) VALUES('first', 'ready', ?, ?)", (S.now_iso(NOW), S.now_iso(NOW)))
    _, aid = chat.ask(st, run, "가람조선 수주")
    chat.finish(st, aid, [{"text": "LNG선 수주 임박 (풍문)", "cites": [1]}, {"text": "2척 협상", "cites": [2]},
                          {"text": "둘 다", "cites": [1, 2]}, {"text": "지수", "cites": [3]}])
    parts = chat.thread_view(st, run)["messages"][-1]["parts"]
    assert [p.get("unverified", False) for p in parts] == [True, False, False, False]
    assert parts[0]["text"] == "LNG선 수주 임박"


# ── 7. 검증 문항(규칙을 고친 뒤 새로 쓴 것). 첫 실행 51 / 52, 놓친 하나는 고친 뒤 통과 ──
import nature_holdout as NH  # noqa: E402


@pytest.mark.parametrize("body, want, src", NH.HOLDOUT, ids=[f"h{i}" for i in range(len(NH.HOLDOUT))])
def test_holdout(body, want, src):
    assert nature.classify(body) == (want, src)


def test_holdout_first_run_record():
    assert len(NH.HOLDOUT) >= 50 and len(NH.MISSED_FIRST_RUN) == 1


# ── 실제 채널 글에서 나온 오탐: 기사 본문을 옮긴 긴 글·주소가 붙은 글은 미확인이 아니다 ──
def test_linked_post_is_sourced_not_unverified():
    from pfa import nature
    body = "美, 중국 바이오 기술거래까지 규제 추진…업계에서는 반사 수혜 기대\nhttps://www.opinionnews.co.kr/news/articleView.html?idxno=1"
    assert nature.classify(body) == ("press", None)
    assert nature.classify("가람조선 매각설이 돈다\nhttps://t.me/somechannel/12")[0] == "unverified"  # 텔레그램 주소는 출처가 아니다


def test_long_article_text_with_reporter_phrases_is_not_unverified():
    from pfa import nature
    long = ("내년 4월 약가 조정을 앞두고 제약업계에서는 연구개발과 생산 투자가 위축될 수 있다는 우려가 나온다. " * 6
            + "업계 관계자는 제도 보완이 필요하다고 말한 것으로 전해진다.")
    assert len(long) > nature.WEAK_MAX_CHARS and nature.classify(long)[0] != "unverified"
    assert nature.classify("소식통에 따르면 백두에너지 해상풍력 인허가 지연")[0] == "unverified"  # 짧은 채널 글은 그대로
    assert nature.classify("하원 규칙위원회 공지. 전력 조항 직접 수정안은 아직 미확인")[0] != "unverified"  # '미확인'이라는 낱말만으로는 아니다
