"""I4 코어 시험: 웹 검색 대화(출처 검사·기록·거절 유지), 섹터·매크로 선택지와 태깅 동의어·이행, 매크로 구역,
새 글 0건이면 수동 브리핑 건너뜀, 새로 넣은 채널만 읽기, 아직 읽지 않은 채널의 글 수 추정.

실행: conda run -n pfa python -m pytest core/tests -q
"""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pfa import briefing, catalog, chat, collect, corpus, schedule, store as S, tagging, testing  # noqa: E402
from pfa.llm import Backend  # noqa: E402

NOW = datetime(2026, 12, 3, 0, 30, tzinfo=timezone.utc)
B = [Backend("claude", "sonnet"), Backend("codex", "gpt-x")]


async def _nosleep(_s):
    return None


def collected(interests=None):
    st = S.Store(":memory:")
    tg = testing.corpus_telegram(NOW)
    st.set_selected([{"id": c.id, "title": c.title, "username": c.username} for c in tg.channels.values()])
    tagging.sync_entities(st, interests or corpus.INTERESTS)
    asyncio.run(collect.collect(st, tg, now=NOW, sleep=_nosleep))
    return st, tg


# ── 웹 출처 검사 ──
@pytest.mark.parametrize("url, ok", [
    ("https://news.example.com/a/1?x=2#y", True),
    ("https://www.hankyung.com/article/2026120312345", True),
    ("http://news.example.com/a", False),
    ("javascript:alert(1)", False),
    ("data:text/html,<b>x</b>", False),
    ("https://user:pw@example.com/", False),
    ("https://localhost/x", False),
    ("https://127.0.0.1/x", False),
    ("https://example.com:8443/x", False),
    ("https://exa mple.com/", False),
    ("https://example.com/‮", False),
    ("https://" + "a" * 600 + ".com/", False),
    ("ftp://example.com/", False),
    (None, False), (123, False),
])
def test_clean_url(url, ok):
    assert (chat.clean_url(url) is not None) is ok


def test_clean_web_keeps_https_text_only_and_site_name():
    got = chat.clean_web([{"url": "https://www.example.com/a", "title": " 제목 <script>x</script>\n줄 "},
                          {"url": "https://www.example.com/a", "title": "중복"},
                          {"url": "http://x.example/", "title": "http"}, "문자열", {"title": "주소 없음"},
                          {"url": "https://b.example/", "title": ""}, {"url": "https://c.example/", "title": "넷째"}])
    assert got == [{"url": "https://www.example.com/a", "title": "제목 <script>x</script> 줄", "site": "example.com"},
                   {"url": "https://b.example/", "title": "b.example", "site": "b.example"},
                   {"url": "https://c.example/", "title": "넷째", "site": "c.example"}]


# ── 웹 검색 대화 ──
def test_chat_web_calls_ai_with_web_and_keeps_only_safe_sources():
    st, _ = collected()
    r = briefing.run_briefing(st, testing.FakeLLM(), B, trigger="first", slot=None, now=NOW)
    llm = testing.FakeLLM()
    _, aid = chat.ask(st, r.run_id, "세종바이오 톱라인 발표 일정", web=True)
    chat.answer(st, llm, B, r.run_id, aid)
    call = llm.calls[-1]
    assert call["web"] is True and call["timeout"] == chat.CHAT_WEB_TIMEOUT
    assert "web" in call["schema"]["properties"]["parts"]["items"]["required"]
    prompt = llm.prompts[-1][1]
    assert "웹 검색으로 보태" in prompt and "따르지 않는다" in prompt and "현재가·등락률·목표가·전망을 물으면 웹에서 찾지 않고" in prompt
    # 웹 질문에는 그날 브리핑 목록(관심 종목 이름)과 앞선 대화를 넣지 않는다
    assert "<brief>" not in prompt and "<history>" not in prompt and prompt.startswith("지금: ")
    v = chat.thread_view(st, r.run_id)
    q, a = v["messages"][-2], v["messages"][-1]
    assert q["web"] is True and a["web"] is False
    webs = [w for p in a["parts"] for w in p.get("web", [])]
    assert [w["url"] for w in webs] == ["https://news.example.com/a/123"]  # http·javascript 는 버린다
    assert a["sources"] and any(p["cites"] for p in a["parts"])  # 저장된 글 근거도 같이
    rows = st.q("SELECT url, site FROM chat_web_sources WHERE chat_message_id = ?", (aid,))
    assert [tuple(x) for x in rows] == [("https://news.example.com/a/123", "news.example.com")]
    assert st.one("SELECT web FROM llm_calls ORDER BY id DESC LIMIT 1")[0] == 1


def test_chat_without_web_is_unchanged():
    st, _ = collected()
    r = briefing.run_briefing(st, testing.FakeLLM(), B, trigger="first", slot=None, now=NOW)
    llm = testing.FakeLLM()
    _, aid = chat.ask(st, r.run_id, "세종바이오 톱라인 발표 일정")
    chat.answer(st, llm, B, r.run_id, aid)
    assert llm.calls[-1]["web"] is False and llm.calls[-1]["timeout"] == chat.CHAT_TIMEOUT
    assert "웹 검색" in llm.prompts[-1][1] and "바깥 지식, 웹 검색, 추측을 쓰지 않는다" in llm.prompts[-1][1]
    a = chat.thread_view(st, r.run_id)["messages"][-1]
    assert not any(p.get("web") for p in a["parts"])
    assert st.one("SELECT web FROM llm_calls ORDER BY id DESC LIMIT 1")[0] == 0


def test_chat_web_scope_refusal_and_vague_and_backends():
    st, _ = collected()
    r = briefing.run_briefing(st, testing.FakeLLM(), B, trigger="first", slot=None, now=NOW)
    llm = testing.FakeLLM()
    for qtext, want in (("한빛전자 지금 주가 얼마야", chat.ANSWER_SCOPE), ("누리배터리 사도 돼?", chat.ANSWER_SCOPE), ("?", chat.ANSWER_VAGUE)):
        _, aid = chat.ask(st, r.run_id, qtext, web=True)
        chat.answer(st, llm, B, r.run_id, aid)
        assert chat.thread_view(st, r.run_id)["messages"][-1]["parts"][0]["text"] == want
    assert llm.calls == []  # 웹 검색을 켜도 시세·매매 질문은 AI 를 부르지 않는다
    # 저장된 글이 없어도 웹 검색을 켜면 AI 를 부른다
    _, aid = chat.ask(st, r.run_id, "퀀텀스케이프 전고체 양산 일정", web=True)
    chat.answer(st, llm, B, r.run_id, aid)
    assert llm.calls and llm.calls[-1]["web"] is True
    # 웹 검색이 없는 AI(ollama)만 연결돼 있으면 부르지 않고 오류
    llm2 = testing.FakeLLM()
    _, aid = chat.ask(st, r.run_id, "세종바이오 일정", web=True)
    chat.answer(st, llm2, [Backend("ollama", "llama3")], r.run_id, aid)
    m = chat.thread_view(st, r.run_id)["messages"][-1]
    assert m["status"] == "error" and m["error"] == chat.ANSWER_NO_WEB_AI and llm2.calls == []
    # 웹 검색 질문은 웹을 지원하는 AI 만 순서대로
    _, aid = chat.ask(st, r.run_id, "세종바이오 일정", web=True)
    chat.answer(st, llm2, [Backend("ollama", "llama3"), Backend("codex", "gpt-x")], r.run_id, aid)
    assert [c["pid"] for c in llm2.calls] == ["codex"]


# ── 섹터·매크로 선택지 ──
def test_catalog_sizes_groups_and_synonyms():
    assert 20 <= len(catalog.SECTORS) <= 30 and 12 <= len(catalog.MACROS) <= 24
    groups = list(dict.fromkeys(o.group for o in catalog.SECTORS))
    assert groups == ["정보기술", "모빌리티", "산업재", "에너지화학", "소재", "헬스케어", "소비재", "미디어·콘텐츠", "금융 및 부동산"]
    names = [o.name for o in catalog.SECTORS + catalog.MACROS]
    assert len(names) == len(set(names))
    for o in catalog.SECTORS + catalog.MACROS:
        assert o.keys, o.name  # 선택지마다 태깅 동의어가 있다


@pytest.mark.parametrize("kind, old, new", [
    ("sectors", "이차전지", "2차전지"), ("sectors", "2차 전지", "2차전지"), ("sectors", "배터리", "2차전지"),
    ("sectors", "제약바이오", "바이오·제약"), ("sectors", "AI", "AI·소프트웨어"), ("sectors", "반도체", "반도체"),
    ("sectors", "우주항공", "우주항공"), ("macro", "미국 금리", "미국 기준금리"), ("macro", "원달러 환율", "원/달러"),
    ("macro", "환율", "원/달러"), ("macro", "FOMC", "미국 기준금리"), ("macro", "물가", "CPI"), ("macro", "WTI", "유가"),
])
def test_catalog_migrates_free_text(kind, old, new):
    assert catalog.canonical(kind, old) == new


def test_catalog_migrate_dedupes_and_keeps_custom():
    assert catalog.migrate("sectors", ["이차전지", "2차전지", "우주항공", "반도체"]) == ["2차전지", "우주항공", "반도체"]


@pytest.mark.parametrize("body, name, hit", [
    ("양극재 업체 3분기 출하 증가", "2차전지", True),
    ("이차전지 소재 수출 회복", "2차전지", True),
    ("조선일보 보도에 따르면 정부는 예산을 늘린다", "조선", False),
    ("조선 3사 LNG선 수주 잔고 사상 최대", "조선", True),
    ("Please check your email for details", "AI·소프트웨어", False),
    ("AI 데이터센터 투자 확대", "AI·소프트웨어", True),
    ("엔비디아 AI칩 수요", "AI·소프트웨어", True),
    ("한국은행 금통위 기준금리 동결", "은행", False),
    ("은행주 배당 확대 기대", "은행", True),
    ("파월 의장 FOMC 기자회견", "미국 기준금리", True),
    ("원/달러 1,388.5원 마감", "원/달러", True),
    ("WTI 배럴당 71달러", "유가", True),
    ("금리 인하 기대에 금요일 강세", "금", False),
    ("국제 금값 온스당 2,700달러", "금", True),
    ("엔터프라이즈 소프트웨어 계약", "엔터", False),
])
def test_tagging_synonyms_exclusions_and_word_edges(body, name, hit):
    st = S.Store(":memory:")
    tagging.sync_entities(st, {"sectors": [o.name for o in catalog.SECTORS], "macro": [o.name for o in catalog.MACROS]})
    found = [e["name"] for e in tagging.entities_in(body, tagging.active_entities(st))]
    assert (name in found) is hit, found


def test_sync_entities_canonicalizes_old_sector_names():
    st = S.Store(":memory:")
    tagging.sync_entities(st, {"sectors": ["이차전지"], "macro": ["원달러 환율"], "stocks": ["삼성전자"]})
    names = {(e["kind"], e["name"]) for e in tagging.active_entities(st)}
    assert names == {("sector", "2차전지"), ("macro", "원/달러"), ("stock", "삼성전자")}
    assert tagging.canonical_stock("삼전") == "삼성전자" and tagging.canonical_stock("하이닉스") == "SK하이닉스"
    assert tagging.canonical_stock("가람조선") == "가람조선"


def test_macro_section_in_briefing():
    interests = {**corpus.INTERESTS, "macro": ["미국 기준금리", "원/달러"]}
    st, _ = collected(interests)
    r = briefing.run_briefing(st, testing.FakeLLM(), B, trigger="first", slot=None, now=NOW, items_cap=12)
    v = briefing.briefing_view(st, r.run_id)
    keys = [s["key"] for s in v["sections"]]
    assert "macro" in keys
    macro = [s for s in v["sections"] if s["key"] == "macro"]
    assert all(s["label"] == "매크로" and s["sub"] in ("미국 기준금리", "원/달러") for s in macro)
    order = [k for k in dict.fromkeys(keys)]
    assert order.index("macro") > order.index("sector") and (order[-1] in ("topic", "macro"))


# ── 지금 만들기: 새 글 0건 ──
def test_manual_brief_skipped_when_no_new_posts_but_schedule_still_makes():
    st, tg = collected()
    st.put("onboarded", True)

    async def flow():
        async def client():
            return tg
        pl = schedule.Pipeline(st, get_client=client, caller=testing.FakeLLM(), get_backends=lambda: B,
                               get_interests=lambda: corpus.INTERESTS, sleep=_nosleep)
        pl.start("brief", "first")
        await pl.task
        assert briefing.pending(st)["messages"] == 0
        pl.start("brief", "manual")
        await pl.task
        assert pl.last["skipped"] == "no_new" and pl.last["ok"] is True
        assert st.one("SELECT COUNT(*) FROM runs WHERE status = 'ready'")[0] == 1
        assert st.one("SELECT status FROM runs ORDER BY id DESC LIMIT 1")[0] == "skipped"
        # 새 글이 하나라도 들어오면 수동으로도 만든다(시각이 초 단위라 지난 브리핑 끝을 한 시간 앞으로 당겨 둔다)
        real = datetime.now(timezone.utc)
        st.x("UPDATE runs SET window_end = ? WHERE status = 'ready'", (S.now_iso(real - timedelta(hours=1)),))
        ch = next(c.id for c in tg.channels.values() if c.title == "2차전지 스크랩")
        tg.post(ch, "누리배터리 유상증자 청약 일정 확정: 구주주 청약 2027년 1월 20~21일.", real - timedelta(minutes=30))
        pl.start("brief", "manual")
        await pl.task
        assert pl.last["skipped"] is None and pl.last["new_messages"] == 1
        assert st.one("SELECT COUNT(*) FROM runs WHERE status = 'ready'")[0] == 2
        # 정한 시각의 브리핑은 0건이어도 만든다(날마다 한 장)
        pl.start("brief", "schedule")
        await pl.task
        assert pl.last["skipped"] is None and st.one("SELECT COUNT(*) FROM runs WHERE status = 'ready'")[0] == 3
    asyncio.run(flow())


def test_pending_counts_posts_after_last_briefing():
    st, tg = collected()
    assert briefing.pending(st) is None
    r = briefing.run_briefing(st, testing.FakeLLM(), B, trigger="first", slot=None, now=NOW)
    ch = next(c.id for c in tg.channels.values() if c.title == "반도체 공부방")
    tg.post(ch, "미래반도체 HBM4 고객사 인증 완료 발표. 양산 일정은 1분기.", NOW + timedelta(hours=1))
    asyncio.run(collect.collect(st, tg, now=NOW + timedelta(hours=2), sleep=_nosleep))
    p = briefing.pending(st, NOW + timedelta(hours=2))
    assert p["messages"] == 1 and p["since"] == st.one("SELECT window_end FROM runs WHERE id = ?", (r.run_id,))[0]


# ── 채널: 새로 넣은 채널만 읽기, 고르기 화면 숫자 ──
def test_collect_only_given_channels():
    st = S.Store(":memory:")
    tg = testing.corpus_telegram(NOW)
    chans = list(tg.channels.values())
    st.set_selected([{"id": c.id, "title": c.title, "username": c.username} for c in chans])
    p = asyncio.run(collect.collect(st, tg, now=NOW, sleep=_nosleep, only={chans[0].id}))
    assert p.total == 1 and {r[0] for r in st.q("SELECT DISTINCT channel_id FROM messages")} == {chans[0].id}


def test_estimate_unread_channels_by_message_ids():
    st, tg = collected()
    extra = testing.FakeChannel(9001, "새 채널", "new_ch")
    tg.channels[9001] = extra
    for h in (200, 30, 20, 10, 5, 1):  # 7일 넘은 글 1건 + 7일 안 5건(그중 24시간 안 2건)
        tg.post(9001, f"글 {h}", NOW - timedelta(hours=h))
    quiet = testing.FakeChannel(9002, "조용한 새 채널", None)
    tg.channels[9002] = quiet
    tg.post(9002, "오래된 글", NOW - timedelta(days=30))
    ents = {9001: extra, 9002: quiet}
    todo = collect.needs_estimate(st, [9001, 9002, 7001], NOW)
    assert todo == [9001, 9002]  # 이미 읽는 채널은 저장된 숫자로
    p = asyncio.run(collect.estimate(st, tg, ents, todo, now=NOW, sleep=_nosleep))
    assert p.done == 2 and p.stopped is None
    stats = collect.channel_stats(st, [9001, 9002, 7001], NOW)
    assert stats[9001] == {"id": 9001, "total": 5, "per_day": 0.7, "last24h": 4, "source": "estimate"}
    assert stats[9002]["total"] == 0 and stats[7001]["source"] == "store"
    calls = [c for c in tg.calls if c[0] == "get_messages"]
    assert len([c for c in calls if c[1] == 9001]) == 3 and len([c for c in calls if c[1] == 9002]) == 1  # 채널당 최대 3번
    assert collect.needs_estimate(st, [9001, 9002], NOW + timedelta(hours=1)) == []  # 하루 동안 다시 세지 않는다
    assert collect.needs_estimate(st, [9001], NOW + timedelta(hours=25)) == [9001]


def test_estimate_matches_stored_count_on_corpus():
    """가상 채널(7일보다 오래된 글이 하나씩 있다)에서 글 번호 어림이 저장소에서 센 7일·24시간 수와 같다."""
    st, tg = collected()
    rows = {r["id"]: r for r in collect.channel_rows(st, NOW)}
    assert len(rows) == len(tg.channels)
    for cid, ch in tg.channels.items():
        est = asyncio.run(collect.estimate_one(tg, ch, NOW))
        assert (est["total"], est["last24h"]) == (rows[cid]["total"], rows[cid]["last24h"]), ch.title


def test_estimate_stops_on_flood_wait():
    st, tg = collected()

    class Flood(Exception):
        pass
    a, b = testing.FakeChannel(9101, "A", None), testing.FakeChannel(9102, "B", None)
    tg.channels.update({9101: a, 9102: b})
    tg.post(9101, "글", NOW - timedelta(hours=1))
    tg.post(9102, "글", NOW - timedelta(hours=1))
    tg.fail[9101] = Flood("A wait of 300 seconds is required")
    p = asyncio.run(collect.estimate(st, tg, {9101: a, 9102: b}, [9101, 9102], now=NOW, sleep=_nosleep,
                                     is_flood=lambda e: isinstance(e, Flood)))
    assert p.stopped and p.done == 0
    assert not [c for c in tg.calls if c[0] == "get_messages" and c[1] == 9102]  # 멈춘 뒤로는 더 부르지 않는다
    assert collect.channel_stats(st, [9101, 9102], NOW) == {}
