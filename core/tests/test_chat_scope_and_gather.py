"""F2: 대화 근거·거절 규칙(U-A 12). 실제 글은 넣지 않고 같은 꼴의 가상 문장을 쓴다."""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pfa import chat, collect, store as S, testing  # noqa: E402

NOW = datetime(2026, 12, 4, 12, 43, tzinfo=timezone.utc)  # 12/04 21:43 KST


@pytest.mark.parametrize("q", ["외국인 매도 시점이 언제였어?", "기관 순매수 언제부터였어", "회사가 자사주 매입한 시점",
                               "연기금 매도 구간 정리해줘"])
def test_third_party_trading_is_a_fact_question(q):
    assert chat.out_of_scope(q) is False


@pytest.mark.parametrize("q", ["매도 시점 알려줘", "가나전자 매수 타이밍?", "가나전자 지금 팔까?", "가나전자 지금 얼마야?",
                               "외국인 따라 매수해도 돼?"])
def test_own_trading_still_refused(q):
    assert chat.out_of_scope(q) is True


def test_refusal_is_one_phrase():
    assert chat.ANSWER_SCOPE == "시세·매매 판단 없음"


@pytest.mark.parametrize("q,want", [
    ("가나전자 오늘 무슨 일 있었어?", "2026-12-03T15:00:00+00:00"),   # 12/04 00:00 KST
    ("어제 미국 증시 어땠어?", "2026-12-02T15:00:00+00:00"),         # 12/03 00:00 KST(미국 마감 기사는 오늘 아침에 온다)
    ("간밤 뉴욕 증시", "2026-12-03T06:00:00+00:00"),                 # 12/03 15:00 KST
    ("이번 주 반도체 소식", "2026-11-29T15:00:00+00:00"),             # 월요일 11/30 00:00 KST
    ("코스피 왜 빠졌어?", None),
])
def test_when_words_to_range(q, want):
    assert chat.when_after(q, NOW) == want


def test_gather_prefers_dated_posts_and_drops_chatter_and_twin_titles():
    st = S.Store(":memory:")
    tg = testing.FakeTelegram([testing.FakeChannel(60, "가나 뉴스", "gana"), testing.FakeChannel(61, "가나 잡담", "talk")])
    st.set_selected([{"id": 60, "title": "가나 뉴스", "username": "gana"}, {"id": 61, "title": "가나 잡담", "username": "talk"}])
    now = datetime.now(timezone.utc)
    tg.post(60, "가나전자 3분기 실적 발표, 영업이익 1,200억 https://n.news.example/a/1", now - timedelta(days=3))
    tg.post(61, "가나전자 버티면 됩니다", now - timedelta(hours=2))
    tg.post(60, "[속보] 가나전자 8% 급락 마감\nhttps://n.news.example/a/2", now - timedelta(hours=1))
    tg.post(60, "[속보] 가나전자 8% 급락 마감\nhttps://n.news.example/a/3", now - timedelta(minutes=50))
    asyncio.run(collect.collect(st, tg, collect.Progress(), sleep=lambda *_: asyncio.sleep(0)))
    run = st.x("INSERT INTO runs(trigger, status, window_start, window_end, started_at) VALUES('first', 'ready', '', '', '')")
    docs = chat.gather(st, run, "가나전자 오늘 무슨 일 있었어?", None)
    heads = [d["body"].splitlines()[0] for d in docs]
    assert heads[0].startswith("[속보] 가나전자 8% 급락")              # 오늘 글이 먼저
    assert sum(h.startswith("[속보] 가나전자 8% 급락") for h in heads) == 1  # 같은 제목은 한 칸
    talk = [i for i, h in enumerate(heads) if "버티면" in h]       # 한 줄 감상은(잡글로 빠지지 않았다면) 기사 뒤로
    assert all(i > heads.index(next(h for h in heads if "3분기" in h)) for i in talk)
    assert not chat._chatter("[속보] 가나전자 8% 급락 마감") and chat._chatter("가나전자 버티면 됩니다")
