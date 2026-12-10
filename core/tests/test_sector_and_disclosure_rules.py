"""R3-CORE: 실제 데이터 재채점에서 남은 것(섹터 선별·큰 주가 소식·감상·공시 머리표·광고·공시 제목·발표 주체·아침 '오늘').
글은 모두 꾸민 문장이다(회사 이름·숫자는 가상)."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pfa import briefing, chat, disclosure, nature, store as S, tagging, text  # noqa: E402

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


# ── 1. 관심 섹터 칸: 업황·정책 기사 > 행사 알림·나열 속 언급, 같은 사건은 하나 ──
def test_sector_weight_event_list_and_price():
    keys = ["반도체", "메모리", "낸드"]
    w = lambda b: briefing.sector_weight(_cl(1, b), keys)
    assert w("한국가상반도체협회, 국회서 '가상반도체 산업 과제' 세미나 개최") == pytest.approx(briefing.SECTOR_EVENT)
    assert w("지상 400㎞에 반도체·신약 실험실 띄웠다…민간 우주정거장 경쟁") == pytest.approx(briefing.SECTOR_PASSING)
    assert w("\"메모리 공급난 2029년까지 간다\"…AI 서버 수요 지속") == 1.0
    assert w("D램·낸드 가격 동반 상승…메모리 반도체 호황") == 1.0          # 섹터 낱말끼리의 나열은 주제다
    assert w("가상테크, 美 메모리 훈풍에 급등") == pytest.approx(briefing.SECTOR_PRICE)


def test_sector_group_prefers_industry_news_and_drops_same_event_twin():
    st, ids = _store(sectors=["반도체"])
    s = ids["반도체"]
    clusters = [
        _cl(1, "한국가상반도체협회, 국회서 '가상반도체산업 성장 조건' 세미나 개최 https://x.com/1", ents=[s], score=1.9),
        _cl(2, "지상 400㎞에 반도체·신약 실험실 띄웠다…민간 우주정거장 경쟁 https://x.com/2", ents=[s], score=1.85),
        _cl(3, "낸드 업체 가상키옥 18조원 자사주 매입…美증시 상장도 '속도' https://x.com/3", ents=[s], score=1.8),
        _cl(4, "日낸드 업체 가상키옥, 18조원 자사주 매입...美 상장도 추진 https://x.com/4", ents=[s], score=1.79),
        _cl(5, "\"AI 투자 2029년부터 수확기…메모리 수요 증가세 지속\" https://x.com/5", ents=[s], score=1.7),
        _cl(6, "\"美 의회, 대중 AI 반도체 규제 강화 법안 통과\" https://x.com/6", ents=[s], score=1.7),
    ]
    sec = next(g for g in briefing.select(st, clusters, 10, set()) if g.section == "sector")
    got = [c.id for c in sec.clusters]
    assert set(got) == {3, 5, 6}                 # 세미나·나열 속 언급은 밀리고, 같은 자사주 기사는 하나만


# ── 2. 관심 종목: 주가 글은 하나, 큰 주가 소식('20만원 회복'·5% 이상)은 한 건 더 ──
def test_big_price_news_gets_a_second_price_seat():
    st, ids = _store(stocks=["가나전자"])
    g = ids["가나전자"]
    clusters = [
        _cl(1, "가나전자 6거래일째 반등…\"조정 끝인가\" https://x.com/1", ents=[g], score=1.6),
        _cl(2, "코스피 3% 급등해 5500선 돌파…가나전자 20만원 회복 https://x.com/2", ents=[g], score=1.55),
        _cl(3, "가나전자 1%대 상승 https://x.com/3", ents=[g], score=1.5),
    ]
    watch = next(x for x in briefing.select(st, clusters, 10, set()) if x.section == "watch")
    assert [c.id for c in watch.clusters] == [1, 2]
    # 큰 소식이 아니면 여전히 하나만
    clusters[1] = _cl(2, "가나전자 2%대 상승 마감 https://x.com/2", ents=[g], score=1.55)
    watch = next(x for x in briefing.select(st, clusters, 10, set()) if x.section == "watch")
    assert [c.id for c in watch.clusters] == [1]


# ── 3. 감상: 첫 줄이 감상·이어지는 말로 끝나는 짧은 글 ──
@pytest.mark.parametrize("t, want", [
    ("가상 수급으로 인한 동시호가 거래량이 어마어마하네요\n\n동시호가\n가나전자 +2.1% 상승", True),
    ("이게 의미가 있는 건지 잘 모르겠는데, 매도했을 때는 더 오래 밀었긴 했어서...\n\n올해 외국인이 6거래일 연속한 적은 없었습니다.", True),
    ("90만원 다시 이탈하기 전까지는 숏쟁이도 무섭고\n\nFOMC 등 불확실성이 있어 롱쟁이도 부담되는 구간으로 진입 중.", True),
    ("가나전자, 3분기 영업이익 1.2조…전년비 30% 증가\n\n매출은 8조원으로 시장 예상을 웃돌았다.", False),
    ("가상 지수 사상 최고\n\n종가 5,612.30 으로 마감했다.", False),
    ("[속보] 코스피 4%대 급락했는데\n\n매도 사이드카 발동", False),
])
def test_chatter_first_line_ending(t, want):
    assert text.chatter(t) is want


# ── 4. 공시: 머리표 오탐(종합병원·애널리스트·특징주), 주식소각 ──
@pytest.mark.parametrize("t, want", [
    ("[대한민국 정책브리핑] 의료질평가 상급종합병원·종합병원 지정 결과", None),
    ("[키움 김가상] 가상바이오, 기술도입 확대", None),
    ("[美증시 특징주] 가상칩 급등…로보택시 반도체 공급계약", None),
    ("[한빛전자] 단일판매ㆍ공급계약체결", "firm"),
    ("[가상바이오] 회사합병 결정", "firm"),
    ("[가상전자] 주식소각결정", "firm"),
])
def test_disclosure_heads(t, want):
    assert disclosure.kind(t) == want


# ── 5. 광고: 공시·정부 채널에 끼운 판매 글 ──
@pytest.mark.parametrize("t, want", [
    ("🎣 [가상맨 무료 LIVE]\n왜 주식투자는 생각처럼 되지 않을까?\n📅 12.1(화) 오후 7시\nhttps://x.com/lecture", text.JUNK_AD),
    ("🚨 (오늘 마감!) 가상단테 로보어드바이저 평생 50% 할인\n이벤트 기간 내 구독 시 평생 50% 할인 혜택!", text.JUNK_AD),
    ("아직도 안쓰고 있나요?\n\n- HTS보다 빠른 뉴스채널 -\nhttps://t.me/example", text.JUNK_AD),
    ("가상하우스, 창립 30주년 기념 회원 대상 할인 행사 https://x.com/a", text.JUNK_NO),
])
def test_sales_posts_are_ads(t, want):
    assert text.junk_kind(t) == want


# ── 6. 제목: 공시 봇의 기업명·보고서명, 리서치 머리 줄 ──
def test_first_line_firm_report_and_byline():
    body = "2026.12.04 10:24:35\n기업명: 한빛전자(시가총액: 1조 4,000억) A000001\n보고서명: 단일판매ㆍ공급계약체결(자율공시)\n\n계약금액 : 86억"
    assert text.first_line(body, 80) == "한빛전자 단일판매ㆍ공급계약체결(자율공시)"
    assert text.first_line("📮 [가상증권 투자전략팀]\n가상센스 12월호: 산타랠리의 조건\n\n- 본문", 80) == "가상센스 12월호: 산타랠리의 조건"
    assert text.first_line("[가상증권 김가상]\n[주식전략]\n★ 다음 주도주 찾기", 80) == "★ 다음 주도주 찾기"
    assert text.first_line("[가상전자] 주식소각결정", 80) == "가상전자 주식소각결정"
    assert text.first_line("[가상증권 투자전략팀]", 80).startswith("가상증권")   # 머리 줄뿐이면 그 줄


# ── 7. 발표 주체: 제목의 기관·의원, 본문은 주어 자리만 ──
def test_announcer_is_title_or_subject_not_any_mention():
    gov = "[대한민국 정책브리핑] 농기계 겨울나기 \"잘 보관해야 오래 쓴다\"\nhttps://www.korea.kr/briefing/x\n농촌가상청은 4일 … 산업통상자원부 기준에 따라 …"
    assert nature.classify(gov) == ("announcement", None)
    sub = "[대한민국 정책브리핑] 플랜트 수주 기회 모색\nhttps://www.korea.kr/briefing/y\n산업통상자원부(장관 김가상)는 4일 업계와 간담회를 열었다."
    assert nature.classify(sub) == ("announcement", "산업통상자원부")
    assert nature._lawmaker("미국 상원 의원들이 법안을 냈다") is None
    assert nature._lawmaker("김가상 의원은 4일 법안을 발의했다") == "김가상 의원"


# ── 8. 아침의 '오늘': 그날 글이 없으면 글이 있는 직전 날부터 ──
def test_morning_today_widens_to_last_day_with_posts(monkeypatch):
    st, ids = _store(stocks=["가나전자"])
    day = datetime(2026, 12, 4, 6, 0, tzinfo=timezone.utc)   # 12/04 15:00 KST
    old = datetime(2026, 11, 20, 6, 0, tzinfo=timezone.utc)
    rows = [(1, "가나전자 급락에 개미 허탈 https://x.com/1", day), (2, "가나전자 북미 공장 착공 https://x.com/2", day + timedelta(hours=1)),
            (3, "가나전자 신제품 출시 https://x.com/3", old)]
    for i, b, d in rows:
        st.x("INSERT INTO messages(id, channel_id, msg_id, date, body, junk) VALUES(?, 1, ?, ?, ?, 0)", (i, i, S.now_iso(d), b))
    morning = datetime(2026, 12, 5, 7, 0, tzinfo=timezone(timedelta(hours=9)))
    assert chat.last_day_start(st, chat.when_after("오늘", morning)) == S.now_iso(datetime(2026, 12, 4, 0, 0, tzinfo=timezone(timedelta(hours=9))))
    assert chat.last_day_start(st, S.now_iso(old - timedelta(days=1))) is None
