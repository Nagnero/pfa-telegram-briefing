"""G-CORE: 저장된 글 검색(순위·표기·날짜)·과거 줄(정밀도·날짜 순·근거와 안 겹침)·시장 원인 기사·그룹 간 같은 사건·제목 자르기.
글은 모두 꾸민 문장이다(회사 이름·숫자는 가상)."""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eval import search_eval  # noqa: E402
from pfa import briefing, chat, collect, search, store as S, tagging, testing, text  # noqa: E402
from pfa.llm import Backend  # noqa: E402

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)   # 12/04 21:00 KST


def _cl(i, body, ents=(), score=1.0, when=NOW):
    c = briefing.Cluster(i, [{"id": i, "channel_id": i, "body": body, "date": S.now_iso(when), "tok": ""}])
    c.channels, c.origin, c.entities, c.score = {i}, i, set(ents), score
    return c


def _store(**interests):
    st = S.Store(":memory:")
    for i in range(1, 10):
        st.x("INSERT INTO channels(id, title, username, selected, added_at) VALUES(?, ?, NULL, 1, ?)", (i, f"채널{i}", S.now_iso(NOW)))
    tagging.sync_entities(st, interests)
    return st, {e["name"]: e["id"] for e in tagging.active_entities(st)}


def _collected(posts, now, **interests):
    """꾸민 글 [(몇 시간 전, 본문)] → 실제 수집 길(형태소·이름표·묶음·색인)로 넣은 저장소."""
    st = S.Store(":memory:")
    tg = testing.FakeTelegram([testing.FakeChannel(70, "가나 뉴스", "gnews")])
    st.set_selected([{"id": 70, "title": "가나 뉴스", "username": "gnews"}])
    tagging.sync_entities(st, interests)
    for h, body in posts:
        tg.post(70, body, now - timedelta(hours=h))
    asyncio.run(collect.collect(st, tg, collect.Progress(), now=now, sleep=lambda *_: asyncio.sleep(0)))
    return st


# ── 1. 검색: 꾸민 글 표본(core/eval)의 순위 ──
def test_search_sample_eval_keeps_ranking_quality():
    res = search_eval.sample("gather")
    s = res["summary"]
    assert s["n"] >= 15
    assert s["recall@5"] >= 0.95 and s["recall@10"] == 1.0
    assert s["mrr"] >= 0.9
    assert s["bad@5"] == 0                      # 세미나·포럼이 정부 발표·섹터 질문의 상위 5에 없다
    by_q = {r["q"]: r for r in res["rows"]}
    assert by_q["누리배터리 유상증자 이유"]["first"] == 1      # 이름표 갈래의 최근 글보다 '유상증자' 글이 앞
    assert by_q["정부 발표 반도체 지원 대책"]["first"] == 1   # 정부 보도자료 갈래
    assert by_q["미국 CPI 결과"]["first"] == 1                 # 'CPI' ↔ '소비자물가지수'
    assert by_q["어제 가람조선 뭐 있었어"]["first"] == 1      # 오늘 낮 글보다 어제 글이 앞
    assert by_q["4,820억 공급계약"]["first"] == 1               # 금액이 맞는 글이 '억'만 같은 글보다 앞


def test_query_terms_drop_units_and_add_split_spellings():
    assert "억" not in search._plain("4,820억 공급계약")
    assert "4,820" in search._plain("4,820억 공급계약")
    terms = search.query_terms("미국 CPI 결과")
    assert "소비자물가지수" in terms
    assert " ".join(text.tokens("소비자물가지수")) in terms     # 글 색인은 '소비자 물가 지수'로 나뉜다
    assert {"fed", "fomc"} <= set(search.query_terms("연준 금리"))


def test_sector_key_is_a_topic_word_unless_sector_name_is_asked():
    """'11월 낸드 고정가'의 낸드는 반도체보다 좁은 주제(낱말 갈래에 남는다). '메모리 반도체 가격'의 메모리는 이름의 꾸밈말."""
    now = NOW
    st = _collected([
        (5, "11월 낸드 고정거래가격 6% 상승, 기업용 저장장치 수요 증가 https://n.news.example/a/1"),
        (3, "11월 가나국 수출 9% 증가, 자동차·선박 호조 https://n.news.example/a/2"),
        (2, "11월 고정 지출 늘어난 가계, 소비 심리 위축 https://n.news.example/a/3"),
        (4, "반도체 후공정 세미나 개최 안내 https://n.news.example/a/4"),
    ], now, sectors=["반도체"])
    got = [h.message_id for h in search.search(st, "11월 낸드 고정가", now=now)]
    first = st.one("SELECT body FROM messages WHERE id = ?", (got[0],))["body"]
    assert first.startswith("11월 낸드 고정거래가격")


def test_name_only_and_name_plus_word_questions_rank_by_the_word():
    now = NOW
    posts = [(h, f"가나배터리 {w} https://n.news.example/b/{h}") for h, w in
             [(1, "외국인 순매수 3거래일째"), (2, "장 마감 2% 상승"), (3, "기관 매도 전환"), (4, "시간외 보합")]]
    posts.append((50, "가나배터리, 2,000억 원 유상증자 결정…유럽 공장 증설 자금 https://n.news.example/b/99"))
    st = _collected(posts, now, stocks=["가나배터리"])
    got = [h.message_id for h in search.search(st, "가나배터리 유상증자 이유", now=now)]
    assert "유상증자" in st.one("SELECT body FROM messages WHERE id = ?", (got[0],))["body"]


# ── 2. 대화의 날짜 ──
def test_date_window_and_yesterday_window():
    now = datetime(2026, 12, 4, 12, 50, tzinfo=timezone.utc)       # 12/04 21:50 KST
    d = chat.date_window("12월 2일 가나바이오 소식", now)
    assert d[0] == "2026-12-01T15:00:00+00:00" and d[1] == "2026-12-02T15:00:00+00:00" and "12월" not in d[2]
    assert chat.date_window("12월 9일 일정", now)[0].startswith("2025-12-08")   # 아직 안 온 날은 지난해
    y = chat.yesterday_window("어제 가나조선 뭐 있었어", now)
    assert y == ("2026-12-02T15:00:00+00:00", "2026-12-04T00:00:00+00:00")       # 어제 0시 ~ 오늘 9시(미국 장 마감 기사까지)
    early = datetime(2026, 12, 3, 22, 30, tzinfo=timezone.utc)      # 12/04 07:30 KST: 지금까지만
    assert chat.yesterday_window("어제 미국 증시", early)[1] == S.now_iso(early)
    assert chat.yesterday_window("오늘 가나조선", now) is None


def test_yesterday_question_puts_yesterdays_post_before_todays():
    now = datetime(2026, 12, 4, 12, 50, tzinfo=timezone.utc)
    st = _collected([
        (2, "가나조선 주가 3% 하락, 조선 업종 차익 실현 https://n.news.example/c/1"),
        (30, "가나조선, 유럽 선사와 LNG운반선 4척 수주 협상설 https://n.news.example/c/2"),
        (60, "가나조선 11월 수주 실적 2척 https://n.news.example/c/3"),
    ], now, stocks=["가나조선"])
    got = chat.gather(st, 0, "어제 가나조선 뭐 있었어", None, now=now)
    assert "LNG운반선" in got[0]["body"]


# ── 3. 과거 줄: 날짜가 분명한 이전 소식만, 같은 소식·이름만 같은 글은 빼고 ──
_FILLER = [
    "가나국 11월 수출 9% 증가, 선박·자동차 호조",
    "원달러 환율 1,390원 마감, 달러 강세",
    "가나국 국채 10년물 금리 3.1% 상승",
    "코스피 0.8% 하락 마감, 외국인 순매도",
    "가나바이오, 비만치료제 후보물질 전임상 결과 발표",
    "가나조선, 11월 수주 실적 2척",
    "가나소재, 고체전해질 파일럿 라인 준공",
    "가나건설, 해외 플랜트 수주 1조 원",
    "가나증권, 3분기 순이익 12% 증가",
    "가나식품, 라면 수출 사상 최대",
    "가나항공, 겨울 성수기 노선 증편",
    "가나화학, 친환경 소재 공장 착공",
]


def _past_store(now):
    posts = [(30 + i, f"{b} https://n.news.example/f/{i}") for i, b in enumerate(_FILLER)]
    posts += [
        (2, "가나전자, 북미 데이터센터 고객과 3,100억 원 서버 전력모듈 공급계약 체결 https://n.news.example/p/1"),
        (30, "가나전자, 북미 서버 고객과 전력모듈 공급 협상 막바지라는 업계 얘기 https://n.news.example/p/2"),
        (72, "가나전자 배당 정책 유지, 주당 1,000원 https://n.news.example/p/3"),
        (96, "가나전자 3분기 영업이익 1,870억 원, 시장 예상 상회 https://n.news.example/p/4"),
    ]
    return _collected(posts, now, stocks=["가나전자"])


def test_past_lines_keep_dated_precursor_and_drop_same_name_only_posts():
    now = NOW
    st = _past_store(now)
    clusters, _ = briefing.load_clusters(st, now, briefing.max_message_id(st), set())
    groups = briefing.select(st, clusters, 10, set())
    g = next(x for x in groups if x.focus == "가나전자")
    ws, _ = briefing.window_for(st, now)
    briefing.attach_past(st, groups, ws, 1)
    heads = [p["body"] for p in g.past_docs]
    first = min(m["date"] for c in g.clusters for m in c.messages)
    assert any("협상 막바지" in h for h in heads)                  # 하루 넘게 앞선 선행 소식
    assert not any("배당" in h or "영업이익" in h for h in heads)  # 이름만 같은 다른 소식
    assert all(p["date"] < first for p in g.past_docs)


def test_same_news_is_judged_against_the_cluster_it_repeats():
    """같은 사건을 먼저 낸 기사(하루 안, 흔하지 않은 낱말 넷 이상)는 근거 쪽이다. 하루 넘게 앞선 선행 소식은 과거다."""
    st, ids = _store(stocks=["가나전자"])
    g = ids["가나전자"]
    ev = _cl(1, "가나전자, 북미 서버 고객과 3,100억 원 공급계약 공시 https://x.com/1", ents=[g])
    other = _cl(2, "가나전자 반도체 데일리: 테스트 장비 수혜 https://x.com/2", ents=[g], when=NOW - timedelta(hours=20))
    rule = briefing._PastRule(st, briefing.Group("hold", "watch", "가나전자", g, "관심 종목", [ev, other]))
    pre = "가나전자, 북미 서버 고객과 공급 협상 막바지"
    assert rule.same_news(pre, S.now_iso(NOW - timedelta(hours=6)))           # 근거 6시간 전: 같은 소식
    assert not rule.same_news(pre, S.now_iso(NOW - timedelta(hours=30)))      # 근거 30시간 전: 선행 소식
    # 그룹의 다른 묶음(20시간 전 데일리)이 더 이르다고 선행 소식을 같은 소식으로 보지 않는다
    assert not rule.same_news(pre, S.now_iso(NOW - timedelta(hours=26)))
    # 셋만 겹치면 다른 기사(같은 금리 얘기라도 전망 기사와 지표 기사)
    fed = briefing._PastRule(st, briefing.Group("mac", "macro", "미국 금리", None, "매크로",
                                                [_cl(3, "마바신문 연준 워치, 12월 금리 인상 확률 70% https://x.com/3")]))
    assert not fed.same_news("다라증권: 연준 금리 인상은 선반영, 관건은 내년 점도표", S.now_iso(NOW - timedelta(hours=3)))


def test_past_order_is_by_date():
    refs = [{"kind": "message", "id": 9, "date": "2026-12-03T10:00:00+00:00"},
            {"kind": "item", "id": 2, "date": "2026-12-01T10:00:00+00:00"},
            {"kind": "message", "id": 4, "date": "2026-12-02T10:00:00+00:00"}]
    assert [r["id"] for r in briefing.past_order(refs)] == [2, 4, 9]


def test_fake_data_briefing_past_refs_are_dated_ordered_and_not_evidence():
    st = S.Store(":memory:")
    now = datetime(2026, 12, 4, 23, 0, tzinfo=timezone.utc)
    tg = testing.corpus_telegram(now)
    chans = [c for c in tg.channels.values() if c.title not in ("코인 새벽반", "수급 체크")]
    st.set_selected([{"id": c.id, "title": c.title, "username": c.username} for c in chans])
    tagging.sync_entities(st, {"stocks": ["한빛전자", "누리배터리", "세종바이오", "가람조선"], "sectors": ["반도체", "2차전지"]})
    asyncio.run(collect.collect(st, tg, collect.Progress(), now=now, sleep=lambda *_: asyncio.sleep(0)))
    r = briefing.run_briefing(st, testing.FakeLLM(), [Backend(pid="claude", model="m")], trigger="first", slot=None, now=now)
    v = briefing.briefing_view(st, r.run_id)
    n_past = 0
    for sec in v["sections"]:
        for it in sec["items"]:
            ev = st.q("SELECT m.id, m.date, m.cluster_id FROM item_evidence e JOIN messages m ON m.id = e.message_id WHERE e.item_id = ?",
                      (it["id"],))
            first = min(m["date"] for m in ev)
            dates = [p["date"] for p in it["past_refs"]]
            assert dates == sorted(dates)
            for p in it["past_refs"]:
                n_past += 1
                assert p["date"] and p["date"] < first
                if p["kind"] == "message":
                    assert p["id"] not in {m["id"] for m in ev}
    assert n_past >= 1
    hb = next(it for sec in v["sections"] for it in sec["items"] if it["focus"] == "한빛전자")
    assert any("협상 막바지" in p["excerpt"] for p in hb["past_refs"])


# ── 4. 시장 칸: 시장 급변 글이 함께 가리키는 원인 기사 하나 ──
def test_market_cause_picks_the_article_behind_the_market_move():
    cls = [
        _cl(1, "가나AI 악재에…코스피·코스닥 매도 사이드카 https://x.com/1", score=1.7),
        _cl(2, "[속보] 코스피 4% 하락 마감…가나AI 성장 둔화 여파 https://x.com/2", score=1.65),
        _cl(3, "가나AI, 매출 성장 정체로 4분기 내부 목표치 하회 보도 https://x.com/3", score=1.2),
        _cl(4, "가나AI 너무 무섭네요", score=1.9),                                    # 감상(주소 없음)
        _cl(5, "다라전자, 유럽 공장 착공 https://x.com/5", score=1.5),
    ]
    mkt = [cls[0], cls[1]]
    got = briefing.market_cause(cls, mkt, {1, 2})
    assert got is not None and got.id == 3
    assert briefing.market_cause(cls, mkt[:1], {1}) is None                          # 시장 글이 하나면 찾지 않는다


# ── 5. 그룹 간 같은 사건: 관심 종목 칸에 쓴 소식을 섹터 칸이 다시 싣지 않는다 ──
def test_same_event_is_not_repeated_across_groups():
    st, ids = _store(stocks=["가나전자"], sectors=["반도체"])
    g, s = ids["가나전자"], ids["반도체"]
    clusters = [
        _cl(1, "가나전자, 북미 고객과 HBM 테스트 장비 3,100억 원 공급계약 https://x.com/1", ents=[g, s], score=1.8),
        _cl(2, "가나전자 HBM 테스트 장비 북미 공급계약 3,100억 원 규모 https://x.com/2", ents=[s], score=1.7),
        _cl(3, "11월 낸드 고정거래가격 6% 상승 https://x.com/3", ents=[s], score=1.6),
    ]
    groups = briefing.select(st, clusters, 10, set())
    seen: dict[int, str] = {}
    for grp in groups:
        for c in grp.clusters:
            assert c.id not in seen, (c.id, seen.get(c.id), grp.key)
            seen[c.id] = grp.key
    sec = next(x for x in groups if x.section == "sector")
    assert 2 not in [c.id for c in sec.clusters] and 3 in [c.id for c in sec.clusters]
    assert briefing.same_event(set(text.tokens("가나전자, 북미 고객과 HBM 테스트 장비 3,100억 원 공급계약")),
                               set(text.tokens("가나전자 HBM 테스트 장비 북미 공급계약 3,100억 원 규모")))


# ── 6. 이름표: 'SK하이닉스' 별명 '닉스'가 다른 회사 이름('닉스테크')에 붙지 않는다 ──
def test_nix_nickname_does_not_tag_other_company():
    st, ids = _store(stocks=["SK하이닉스"])
    act = tagging.active_entities(st)
    assert tagging.entities_in("닉스테크, 신규 장비 수주 공시", act) == []
    assert [e["name"] for e in tagging.entities_in("삼전닉스 동반 신고가", act)] == ["SK하이닉스"]


# ── 7. 제목: 양식 머리말·인사 줄을 건너뛰고, 낱말 가운데서 자르지 않는다 ──
@pytest.mark.parametrize("body, want", [
    ("▶ Issue Comment\n가나전자, 북미 고객과 공급계약 체결", "가나전자, 북미 고객과 공급계약 체결"),
    ("안녕하세요, 가나증권 리서치센터입니다.\n가나소재 목표가 상향", "가나소재 목표가 상향"),
    ("Daily\n12월 금리 인상 전망 정리", "12월 금리 인상 전망 정리"),
])
def test_first_line_skips_form_heads_and_greetings(body, want):
    assert text.first_line(body, 80) == want


def test_clip_cuts_at_word_or_comma_boundary():
    s = "가나전자, 북미 데이터센터 고객과 3,100억 원 규모 서버 전력모듈 공급계약 체결"
    got = text.clip(s, 30)
    assert got.endswith("…") and len(got) <= 31
    assert s.startswith(got[:-1])
    assert s[len(got) - 1] in " ,·"                                   # 다음 글자가 경계: 낱말을 반으로 자르지 않았다
    assert text.clip("짧은 제목", 30) == "짧은 제목"
    long_word = "가" * 10 + " " + "나" * 40
    assert text.first_line(long_word, 30) == long_word[:30] + "…"      # 경계가 너무 앞이면 n 에서(제목이 지나치게 짧아지지 않게)
