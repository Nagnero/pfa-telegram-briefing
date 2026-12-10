"""공시·별칭·시장 뉴스 판별과 화제 고르기 등 글 분류 규칙 시험. (F1-CORE) 사용자 검토(U-A·U-B·U-C) 코어 지적. 실제 채널 글의 '형식'만 살린 가상 문장으로 시험한다."""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pfa import briefing, collect, disclosure, nature, schedule, store as S, tagging, testing, text  # noqa: E402

NOW = datetime(2026, 12, 3, 0, 30, tzinfo=timezone.utc)

# ── 1. 공시 봇 형식 ──
ALIMI = [  # 첫 줄 보고서 이름 + DART 주소 + 발행자·종목 줄
    "단일판매ㆍ공급계약체결              \nhttp://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261204800001\n발행자 : 가나건설\n종목 : 가나건설(000001)",
    "단일판매ㆍ공급계약체결(자율공시)              \nhttp://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261204900002\n발행자 : 다라테크\n종목 : 다라테크(000002)",
    "소송등의제기ㆍ신청              (회생절차개시신청)\nhttp://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261204900003\n발행자 : 마바소재\n종목 : 마바소재(000003)",
    "투자판단관련주요경영사항(임상시험계획승인신청)              (ABC101의 1상)\nhttp://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261204900004\n발행자 : 사아바이오\n종목 : 사아바이오(000004)",
    "임원ㆍ주요주주특정증권등소유상황보고서\nhttp://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261204900005\n발행자 : 자차전자\n종목 : 자차전자(000005)",
    "[기재정정]단일판매ㆍ공급계약체결\nhttp://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261204900006\n발행자 : 서한\n종목 : 서한(000006)",
]
AWAKE = [  # 첫 줄 시각 + 기업명·보고서명 줄 (+ 공시링크)
    "2026.12.03 18:23:32\n기업명: 카타바이오(시가총액: 2조 1,000억) A000007\n보고서명: [기재정정]투자판단관련주요경영사항(임상시험계획변경승인)\n\n* 임상단계 : 1/2상",
    "2026.12.03 12:52:24\n기업명: 파하이노(시가총액: 6,000억) A000008\n보고서명: 주요사항보고서(무상증자결정)\n\n공시링크: https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261203000107",
    "📌 가람메디(시가총액: 900억) #A000009\n📁 공개매수신고서\n2026.12.03 07:31:19 (현재가 : 3,520원, +2.62%)\n\n매수가격 : 4,500원",
    "📢 [DART 공시]\n\n나라지노 (000010 | 코스닥 | 시총 2,600억)\n📄 기업설명회(IR)개최\n\n일시 : 2026-12-01 09:00",
    "나라지노 이사, 주식매수선택권으로 보통주 6000주 매수 보고\n\n회사 : 나라지노\n------\n공시링크 : https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261203000139",
    "2026.12.01 13:59:49\n기업명: 다온(시가총액: 1,254억) A000011\n보고서명: 단일판매ㆍ공급계약체결\n\n계약금액 : 150억",
]


@pytest.mark.parametrize("body", ALIMI + AWAKE)
def test_dart_formats_are_disclosures(body):
    assert disclosure.kind(body) == "firm"
    assert nature.classify(body)[0] == "disclosure"


def test_dart_inquiry_and_news_with_head_tag():
    q = "조회공시요구(풍문또는보도)\nhttp://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261204900099\n발행자 : 가나건설\n종목 : 가나건설(000001)"
    assert disclosure.kind(q) == "inquiry"
    assert disclosure.kind("2026.12.03 09:00\n기업명: 가나건설 A000001\n보고서명: 조회공시요구(현저한시황변동)에대한답변(미확정)") == "inquiry"
    # 기사(주소 없음)는 공시가 아니다
    assert disclosure.kind("가나건설, 1,000억 공급계약 체결… 수주 잔고 늘어 https://n.news.naver.com/x") is None
    assert disclosure.kind("[속보] 가나건설 유상증자 결정") is None


def test_dart_title_is_report_name_not_timestamp():
    # R3: 기업명 줄 + 보고서명 줄 → 회사 이름과 보고서 이름(요약 없는 길의 제목이 '기업명: …(시가총액…)' 이 되지 않게)
    t = text.first_line(AWAKE[0], 160)
    assert t.startswith("카타바이오 ") and "투자판단관련주요경영사항" in t and "시가총액" not in t


# ── 2. 별명·잡글·시장 전체 ──
def ents():
    return [{"id": 1, "kind": "stock", "name": "SK하이닉스", "keys": ["sk하이닉스", "하이닉스", "하닉"], "exclude": []},
            {"id": 2, "kind": "stock", "name": "삼성전자", "keys": ["삼성전자", "삼전"], "exclude": []}]


@pytest.mark.parametrize("t, want", [
    ('"40만전자·300만닉스 가나"…급락에 허탈', [1, 2]), ("삼전닉스 5거래일째 반등", [1, 2]), ("전자랑 닉스 빼면 지수는 보합", [1]),
    ("닉스 ADR 5%↑", [1]), ("10만전자가 돌아왔다", [2]), ("뉴욕 닉스 승리", []), ("피닉스 자산운용", []), ("1만 전자제품 판매", []),
])
def test_stock_nicknames(t, want):
    assert sorted(tagging.match(t, ents())) == want


def test_semis_peers_and_biofoundry():
    keys, exc = tagging.keys_for("sector", "반도체")
    e = [{"id": 3, "kind": "sector", "name": "반도체", "keys": keys, "exclude": exc}]
    assert tagging.match("키옥시아 18조원 자사주 매입", e) == [3]
    assert tagging.match("마이크론 실적 발표", e) == [3]
    assert tagging.match("가나대 바이오파운드리 구축 사업 선정", e) == []


@pytest.mark.parametrize("t", ["코스닥 매도 사이드카", "코스피 매수 사이드카 발동", "가나전자 상한가", "다라 대표에 홍길동"])
def test_short_market_news_is_not_chat(t):
    assert text.junk_kind(t) == text.JUNK_NO


def test_linked_short_title_is_not_chat_and_paid_lecture_is_ad():
    assert text.junk_kind("증안펀드, 가나운용이 맡는다\nhttps://n.news.naver.com/article/1") == text.JUNK_NO
    ad = "🇺🇸 월가 원데이 LIVE 특강\n20만 P ➡️ 15만 P (25% 할인)\n패키지 바로가기 https://example.com/x"
    assert text.junk_kind(ad) == text.JUNK_AD
    assert text.junk_kind("가나카드, 연말 최대 30% 할인 행사로 매출 늘어") == text.JUNK_NO


@pytest.mark.parametrize("t, want", [
    ("[속보] 코스피 5.01% 하락한 5000선 마감…양 시장 매도 사이드카", True), ("코스닥 매도 사이드카", True),
    ("코스피 3% 급등해 5500선 돌파", True), ("원/달러 환율 1500원 돌파", True), ("코스피 0.3% 상승 마감", False),
    ("가나전자 5% 급등", False), ("반도체 업황 둔화 우려", False),
])
def test_market_wide(t, want):
    assert briefing.market_wide(t) == want


def _cl(i, body, ch, origin=None, ents=(), score=1.0):
    c = briefing.Cluster(i, [{"id": i, "channel_id": ch, "body": body, "date": S.now_iso(NOW), "tok": ""}])
    c.channels, c.origin, c.entities, c.score = {ch}, origin if origin is not None else ch, set(ents), score
    return c


def test_market_group_is_always_in_macro_and_topics_skip_generic_words():
    st = S.Store(":memory:")
    for i in range(1, 10):
        st.x("INSERT INTO channels(id, title, username, selected, added_at) VALUES(?, ?, NULL, 1, ?)", (i, f"채널{i}", S.now_iso(NOW)))
    tagging.sync_entities(st, {"stocks": ["가나전자"]})
    clusters = [
        _cl(1, "[속보] 코스피 5% 급락…양 시장 매도 사이드카", 1),
        _cl(2, "가나바이오, AI 기반 신약 개발 주요 성과 발표 https://x.com/1", 2),
        _cl(3, "다라제약, AI 임상 주요 결과 공개 https://x.com/2", 3),
        _cl(4, "마바헬스, AI 플랫폼 개발 대상 선정 https://x.com/3", 4),
        _cl(5, "🇺🇸 월가 원데이 LIVE 특강 AI 투자 25% 할인", 5),
    ]
    groups = briefing.select(st, clusters, 10, set())
    mkt = [g for g in groups if g.key == "mkt"]
    assert mkt and mkt[0].section == "macro" and [c.id for c in mkt[0].clusters] == [1]
    assert not [g for g in groups if g.section == "topic"]   # 'AI'·'주요'·'대상' 은 화제어가 아니다


def test_topic_needs_distinct_origins_and_tag_counts_item_sources():
    a = _cl(1, "APEX, 신공장 착공 https://x.com/1", 1)
    b = _cl(2, "APEX 노조 파업 돌입 https://x.com/2", 2)
    c = _cl(3, "APEX 지분 매각설 https://x.com/3", 3)
    d = _cl(4, "APEX 신공장 착공(퍼 나름) https://x.com/4", 4, origin=1)
    t = briefing.topics([a, b, c], 9, set())
    assert t and t[0][0] == "APEX"
    assert not briefing.topics([a, b, d], 9, set())    # 원출처 2곳뿐
    assert briefing.topic_tag([a]) == "관심 밖"
    assert briefing.topic_tag([a, b]) == "관심 밖 · 채널 2곳에서 언급"


def test_focus_weight_prefers_subject_over_passing_mention():
    head = _cl(1, "반도체 업황 '메모리 공급난 2028년까지'\n본문", 1)
    tail = _cl(2, "가나증권 국민성장펀드 결성\n" + "펀드 운용 계획 " * 40 + "\n12대 산업: 반도체, 바이오", 2)
    assert briefing.focus_weight(head, ["반도체"]) > 1 > briefing.focus_weight(tail, ["반도체"])


# ── 4. 링크 미리보기 ──
def test_link_preview_and_document_name_are_stored_in_body():
    m = SimpleNamespace(message="https://n.news.naver.com/article/1", media=SimpleNamespace(webpage=SimpleNamespace(
        title="가나전자, 2조 공급계약", description="가나전자가 북미 고객과 2조원 규모 계약을 맺었다.", site_name="가나일보")), file=None)
    body = collect.message_body(m)
    assert "가나전자, 2조 공급계약" in body and "가나일보" in body
    assert text.junk_kind(body) == text.JUNK_NO
    doc = SimpleNamespace(message="", media=object(), file=SimpleNamespace(name="20261204_반도체_가나증권.pdf"))
    assert collect.message_body(doc) == "20261204_반도체_가나증권.pdf"
    assert collect.message_body(SimpleNamespace(message="", media=object(), file=SimpleNamespace(name="image.jpg"))) == ""


def test_fake_telegram_preview_reaches_store_and_usable_count():
    st = S.Store(":memory:")
    tg = testing.FakeTelegram([testing.FakeChannel(50, "링크 채널", "links")])
    st.set_selected([{"id": 50, "title": "링크 채널", "username": "links"}])
    tg.post(50, "https://n.news.naver.com/a/1", NOW - timedelta(hours=1), preview={"title": "가나전자 신고가", "site_name": "가나일보"})
    tg.post(50, "https://n.news.naver.com/a/2", NOW - timedelta(hours=1))
    asyncio.run(collect.collect(st, tg, collect.Progress(), now=NOW, sleep=lambda *_: asyncio.sleep(0)))
    rows = {r["msg_id"]: r for r in st.q("SELECT msg_id, body, junk FROM messages")}
    assert "가나전자 신고가" in rows[101]["body"] and rows[101]["junk"] == 0
    assert rows[102]["junk"] == text.JUNK_AD
    row = next(r for r in collect.channel_rows(st, NOW) if r["id"] == 50)
    assert row["total"] == 2 and row["usable"] == 1


# ── 7·8·9. 일정 ──
def _pipe(st):
    async def client():
        return testing.FakeTelegram([])
    return schedule.Pipeline(st, get_client=client, caller=None, get_backends=lambda: [], get_interests=lambda: {})


def test_interrupted_first_collect_resumes_instead_of_skipping_review():
    st = S.Store(":memory:")
    st.put("onboarded", True)
    st.set_selected([{"id": 1, "title": "가", "username": None}, {"id": 2, "title": "나", "username": None}])
    pl = _pipe(st)
    assert not pl.collected_once()
    st.put("first_collect_started", True)   # 첫 수집이 1곳만 읽고 끊겼다
    st.x("INSERT INTO cursors(channel_id, first_done_at) VALUES(1, ?)", (S.now_iso(NOW),))
    assert not pl.collected_once()
    st.put("first_collect_done", True)
    assert pl.collected_once()
    # 예전 저장소(두 값 없음)는 채널 하나라도 읽었으면 끝난 것
    old = S.Store(":memory:")
    old.set_selected([{"id": 1, "title": "가", "username": None}])
    old.x("INSERT INTO cursors(channel_id, first_done_at) VALUES(1, ?)", (S.now_iso(NOW),))
    assert _pipe(old).collected_once()


def test_all_failed_reason_is_one_phrase():
    p = collect.Progress()
    p.total = 12
    p.warnings = [f"'채널{i}' 채널을 읽지 못해 건너뛰었습니다: 텔레그램 연결 실패" for i in range(12)]
    assert schedule.all_failed_reason(p) == "채널 12곳 모두 못 읽음 · 텔레그램 연결 실패"
    p.warnings[0] = "'채널0' 채널을 읽지 못해 건너뛰었습니다: 채널 접근 불가"
    assert schedule.all_failed_reason(p) == "채널 12곳 모두 못 읽음 · 텔레그램 연결 실패 외 1가지"


# ── 10. 관심 칩 하나 바꾸기 ──
def test_sync_entities_retags_only_changed_entities_with_same_result():
    st = S.Store(":memory:")
    st.x("INSERT INTO channels(id, title, username, selected, added_at) VALUES(1, '가', NULL, 1, ?)", (S.now_iso(NOW),))
    bodies = ["SK하이닉스 신고가", "삼전닉스 반등", "가나전자 공급계약", "반도체 업황 개선", "키옥시아 자사주", "날씨 맑음"]
    for i, b in enumerate(bodies):
        st.x("INSERT INTO messages(channel_id, msg_id, date, body, has_media, link, junk, fetched_at) VALUES(1, ?, ?, ?, 0, '', 0, ?)",
             (i + 1, S.now_iso(NOW), b, S.now_iso(NOW)))
    tagging.sync_entities(st, {"stocks": ["SK하이닉스"]})
    tagging.sync_entities(st, {"stocks": ["SK하이닉스", "삼성전자"], "sectors": ["반도체"]})
    got = {(r[0], r[1]) for r in st.q("SELECT message_id, entity_id FROM message_entities")}
    tagging.retag_all(st)
    full = {(r[0], r[1]) for r in st.q("SELECT message_id, entity_id FROM message_entities")}
    assert got == full and len(full) == 5
    # 목록 순서만 바꾸면 다시 붙이지 않아도 그대로
    tagging.sync_entities(st, {"stocks": ["삼성전자", "SK하이닉스"], "sectors": ["반도체"]})
    assert {(r[0], r[1]) for r in st.q("SELECT message_id, entity_id FROM message_entities")} == full
