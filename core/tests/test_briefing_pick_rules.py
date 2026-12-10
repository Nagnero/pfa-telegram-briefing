"""브리핑 고르기·시장 구역·글 판정 규칙 시험. (F2-CORE) 재검토(U2-A)에서 남은 코어 규칙. 실제 글은 넣지 않고 같은 꼴의 가상 문장을 쓴다."""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pfa import briefing, chat, collect, nature, store as S, tagging, testing, text  # noqa: E402

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)   # 12/04 21:00 KST


def _cl(i, body, ch=None, ents=(), score=1.0, when=NOW):
    ch = ch if ch is not None else i
    c = briefing.Cluster(i, [{"id": i, "channel_id": ch, "body": body, "date": S.now_iso(when), "tok": ""}])
    c.channels, c.origin, c.entities, c.score = {ch}, ch, set(ents), score
    return c


def _store(stocks=("가나전자",)):
    st = S.Store(":memory:")
    for i in range(1, 10):
        st.x("INSERT INTO channels(id, title, username, selected, added_at) VALUES(?, ?, NULL, 1, ?)", (i, f"채널{i}", S.now_iso(NOW)))
    tagging.sync_entities(st, {"stocks": list(stocks)})
    return st, {e["name"]: e["id"] for e in tagging.active_entities(st)}


# ── 1. 관심 종목 칸: 회사가 한 일 > 시세 한 줄 ──
def test_watch_prefers_company_action_and_keeps_one_price_move():
    st, ids = _store()
    g = ids["가나전자"]
    clusters = [
        _cl(1, "#가나전자 고점대비 -9% 하락 중", ents=[g], score=1.8),                         # 주소 없는 한 줄 시세 글
        _cl(2, "가나전자, 美 고객사 전담조직 신설 https://x.com/1", ents=[g], score=1.4),
        _cl(3, "가나전자 사장, 주당 9만원에 스톡옵션 행사 https://x.com/2", ents=[g], score=1.4),
        _cl(4, "코스피 2%대 상승…가나전자 4%대↑ https://x.com/3", ents=[g], score=1.75),
        _cl(5, "가나전자 90만원 돌파 https://x.com/4", ents=[g], score=1.7),
    ]
    hold = next(x for x in briefing.select(st, clusters, 10, set()) if x.section == "watch")
    got = [c.id for c in hold.clusters]
    assert got[:2] == [2, 3]                    # 전담조직·스톡옵션이 앞
    assert 1 not in got                          # 한 줄 시세 글은 밀린다
    assert len({4, 5} & set(got)) == 1           # 주가 움직임 글은 하나만


def test_price_move_and_company_weight():
    assert briefing.is_price_move("가나전자 90만원 돌파")
    assert briefing.is_price_move("'30만가나·200만다라' 갈 줄 알았는데…급락에 개미 허탈")
    assert not briefing.is_price_move("가나전자, 최소 50% 장기 공급계약 확보 https://x.com/1")
    assert not briefing.is_price_move("가나전자 3분기 매출 400% 급증")
    assert briefing.company_weight(_cl(1, "가나전자 쉴 준비 중2222")) == briefing.QUOTE_LINE
    assert briefing.company_weight(_cl(2, "가나전자, 다라소재 인수 결정 https://x.com/1")) == briefing.COMPANY_ACTION


def test_recency_half_life_follows_window_length():
    old = _cl(1, "가나전자 전담조직 신설 https://x.com/1", when=NOW - timedelta(hours=20))
    assert briefing._score(old, NOW, 24) > briefing._score(old, NOW, 12)


# ── 2. 한 줄 감상: 숫자가 있어도 ──
@pytest.mark.parametrize("t,want", [
    ("가나전자 쉴 준비 중2222", True),                              # 반복 숫자는 숫자가 아니다
    ("지수 15%만 더 빠지면 기금 가동하니 좀만 버티면 됩니다", True),       # 권유 어미
    ("공매도 지금 치고 4600에 커버하면 개이득이네", True),
    ("가나 평단 75,000불 인데... 반대매매 나오나요?", True),
    ("4600이면 전 저점 깨야 들어온다는건데 분할매수할듯ㅋㅋㅋ\n#단타", True),
    ("가나전자 쉴 준비 중", True),
    ("가나전자 90만원 돌파", False),
    ("#가나전자 13만원 회복", False),
    ("블룸가나 +18% 상승 마감", False),
    ("미국 휘발유 소매가격은 3월 이후 처음 3.5불을 하회", False),
    ("[속보] 가나전자 8% 급락 마감", False),
    ("가나전자 버티면 됩니다 https://n.news.example/a/1", False),   # 기사 주소가 있으면 감상이 아니다
])
def test_chatter_is_not_saved_by_any_digit(t, want):
    assert text.chatter(t) is want
    assert briefing._chatty(t) is want and chat._chatter(t) is want   # 브리핑·대화가 같은 규칙


# ── 3. 시장 칸 ──
@pytest.mark.parametrize("t,want", [
    ("코스피 대폭락장에 50억 벌었다고?…비결은 \"OOO만 노렸다\" https://x.com/1", False),
    ("[美증시 특징주] 가나칩, 다라 공급계약에 15% 급등", False),
    ("가나칩 급등…코스닥 상장 3년 만에 최고", False),          # 급등이 시장 이름 앞: 종목 소식
    ("코스닥 급락 마감…외국인 매도", True),
    ("[속보] 코스피, 3.4% 올라 4800선 탈환", True),
])
def test_market_wide_skips_bait_and_stock_features(t, want):
    assert briefing.market_wide(t) is want


def test_market_pick_takes_one_sidecar_and_breaking_first():
    cls = [
        _cl(1, "가나AI 우려에 휘청…코스피·코스닥 매도 사이드카 https://x.com/1", score=1.70),
        _cl(2, "[속보] 코스피 4.12% 하락한 4810.20 마감…양 시장 매도 사이드카 https://x.com/2", score=1.65),
        _cl(3, "[속보] 코스닥 이어 코스피도 매도 사이드카…3%대 급락 https://x.com/3", score=1.62),
        _cl(4, "가나AI 악재에…2% 올랐다가 4% 빠졌다가 '롤러코스피' https://x.com/4", score=1.60),
        _cl(5, "코스피 대폭락장에 50억 벌었다고?…비결은 OOO https://x.com/5", score=1.90),
    ]
    assert [c.id for c in briefing.market_pick(cls, set())] == [2, 4]


def _collect(st, tg):
    asyncio.run(collect.collect(st, tg, collect.Progress(), now=NOW, sleep=lambda *_: asyncio.sleep(0)))


def test_market_past_lines_are_market_or_same_name_not_any_market_word():
    st = S.Store(":memory:")
    tg = testing.FakeTelegram([testing.FakeChannel(70, "가나 뉴스", "gnews")])
    st.set_selected([{"id": 70, "title": "가나 뉴스", "username": "gnews"}])
    now = datetime.now(timezone.utc)
    tg.post(70, "Zentra 성장 둔화 보도에…코스피 장중 5% 급락 https://n.news.example/a/1", now - timedelta(hours=2))
    tg.post(70, "Zentra 매출 목표 하회 보도 https://n.news.example/a/2", now - timedelta(days=2))
    tg.post(70, "안녕하세요, 가나바이오입니다. 성장 시장 확대를 위한 보도자료 배포 https://n.news.example/a/3",
            now - timedelta(days=2, hours=1))
    _collect(st, tg)
    clusters, _ = briefing.load_clusters(st, now, briefing.max_message_id(st), set())
    groups = briefing.select(st, clusters, 10, set())
    mkt = next(g for g in groups if g.key == "mkt")
    ws, _ = briefing.window_for(st, now)
    briefing.attach_past(st, groups, ws, 1)
    heads = [p["body"] for p in mkt.past_docs]
    assert any("Zentra 매출" in h for h in heads)
    assert not any("가나바이오" in h for h in heads)


# ── 4. 관심 밖 빈자리: 단독 거시 소식 ──
def test_macro_news_fills_empty_topic_seat_and_skips_bait():
    st, ids = _store()
    clusters = [
        _cl(1, "OECD, 가나국 성장률 전망 2.1%로 올려 https://x.com/1", score=1.7),
        _cl(2, "OECD \"가나국 명목성장률 9.6%\" https://x.com/2", score=1.6),
        _cl(3, "고물가에도 이건 못 참았다…역대급 불티 난 '다리미' 정체 https://x.com/3", score=1.9),
        _cl(4, "환율 얘기는 그만ㅋㅋ", score=2.0),
        _cl(5, "가나전자 전담조직 신설 https://x.com/4", ents=[ids["가나전자"]], score=1.5),
    ]
    topic = [g for g in briefing.select(st, clusters, 10, set()) if g.section == "topic"]
    assert len(topic) == 1 and topic[0].focus == "OECD" and [c.id for c in topic[0].clusters] == [1, 2]
    assert topic[0].tag.startswith("관심 밖")
    # 화제가 자리를 다 채우면 넣지 않는다
    assert briefing.macro_news(clusters, set(), 0) == []


# ── 5. 숫자 경고는 읽을 때 다시, '2일(현지시간)' ──
def test_local_time_day_reads_month_from_post_date():
    assert text.dates("가나제약은 2일(현지시간) 연구시설을 열었다") == []          # 올라온 날을 모르면 읽지 않는다
    assert text.dates("가나제약은 2일(현지시간) 연구시설을 열었다", [(12, 4)]) == [(12, 2)]
    assert text.dates("30일(현지 시간) 발표", [(12, 1)]) == [(11, 30)]
    assert text.check_numbers("가나제약은 12/02 연구시설을 열었다.", ["가나제약은 2일(현지시간) 연구시설을 열었다"], [(12, 4)]) == []


def test_view_rechecks_stored_mismatch_with_current_rules():
    st = S.Store(":memory:")
    tg = testing.FakeTelegram([testing.FakeChannel(80, "가나 뉴스", "gnews")])
    st.set_selected([{"id": 80, "title": "가나 뉴스", "username": "gnews"}])
    tg.post(80, "가나제약은 2일(현지시간) 월섬에 연구시설을 열었다 https://n.news.example/a/9",
            datetime(2026, 12, 4, 3, 0, tzinfo=timezone.utc))
    _collect(st, tg)
    mid = st.one("SELECT id FROM messages")["id"]
    run = st.x("INSERT INTO runs(trigger, status, window_start, window_end, started_at) VALUES('manual', 'ready', '', '', '')")
    iid = st.x("""INSERT INTO briefing_items(run_id, rank, section, focus, title, summary, confidence, kind, mismatch)
                  VALUES(?, 1, 'topic', '가나제약', '가나제약 연구시설', '가나제약은 12/02 월섬에 연구시설을 열었다.', 'single', 'llm', ?)""",
               (run, json.dumps([{"value": "12/02", "source": None}, {"value": "13", "source": None}])))
    st.x("INSERT INTO item_evidence(item_id, message_id, ord) VALUES(?, ?, 0)", (iid, mid))
    it = briefing.briefing_view(st, run)["sections"][0]["items"][0]
    assert it["mismatch"] == []
    st.x("UPDATE briefing_items SET summary = '가나제약은 12/07 월섬 연구시설에 30억 원을 투자했다.' WHERE id = ?", (iid,))
    bad = [m["value"] for m in briefing.briefing_view(st, run)["sections"][0]["items"][0]["mismatch"]]
    assert "12/07" in bad and any(v.startswith("30억") for v in bad)


# ── 6. 정부 보도자료는 매체 기사가 아니다 ──
@pytest.mark.parametrize("body", [
    "[대한민국 정책브리핑] 가나 산업 생태계 조성, 국민이 체감하는 서비스로\nhttp://www.korea.kr/briefing/pressReleaseView.do?newsId=1",
    "가나부, 내년 예산 1조 2,000억 원으로 확정\nhttps://www.gana.go.kr/news/view?id=7",
])
def test_government_release_is_announcement(body):
    assert nature.classify(body)[0] == "announcement"


def test_news_article_link_is_still_press():
    assert nature.classify("가나전자, 신공장 착공 https://www.hankyung.com/article/1")[0] == "press"
