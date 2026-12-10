"""H-CORE: 아침에 읽는 사람으로 본 브리핑·답의 문제를 막는다.
- 선별: 이름이 지나가듯 나온 글은 그 종목 칸에 넣지 않고, 이름표 여러 개 글은 한 칸에만, 화제어는 낱말 첫머리에서만 센다.
- 과거 줄: 다른 회사의 같은 종류 일(무상증자·주주가치)을 잇지 않고, 거래소 공시는 '종목' 줄이 회사다.
- 제목: 끝의 꼭지 꼬리표는 화면 제목에서만 떼고 판정·검색에는 남긴다('[Fed 워치]' 의 Fed).
- 이름표: '삼성' 한 낱말은 반도체·가전 문맥일 때만 삼성전자.
- 검색: '접었대' → 철회, '빠졌어' 는 '급락' 제목을 덮고, 원인 제목 가산은 물은 대상이 제목에 있을 때만.
- AI 출력 후처리: 글 모양을 적은 제목·문장, 인용의 인용, 날짜 없는 과거 문장, 되묻기·저장 상태 줄, 전망을 '일정'으로.
글은 모두 꾸민 문장이다(회사 이름·숫자는 가상)."""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pfa import briefing, chat, collect, search, store as S, tagging, testing, text  # noqa: E402
from pfa.llm import Backend  # noqa: E402

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)   # 12/04 21:00 KST
B = [Backend("claude", "sonnet")]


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
    st = S.Store(":memory:")
    tg = testing.FakeTelegram([testing.FakeChannel(70, "가나 뉴스", "gnews")])
    st.set_selected([{"id": 70, "title": "가나 뉴스", "username": "gnews"}])
    tagging.sync_entities(st, interests)
    for h, body in posts:
        tg.post(70, body, now - timedelta(hours=h))
    asyncio.run(collect.collect(st, tg, collect.Progress(), now=now, sleep=lambda *_: asyncio.sleep(0)))
    return st


# ── 1. 선별 ──
def test_passing_mention_is_not_about_the_stock_and_multi_tag_post_sits_in_one_group():
    st, ids = _store(stocks=["가나전자", "다라전자"])
    ents = {e["name"]: e for e in tagging.active_entities(st)}
    passing = _cl(1, "오늘 장 마감 정리\n마바화학 신고가, 라사건설 수주, 가나전자 보합, 외국인 순매수 상위 정리", ents=[ids["가나전자"]])
    both = _cl(2, "반도체 업종 동반 강세\n가나전자는 장비 수주로 4% 올랐다. 가나전자 외국인 순매수. 다라전자도 3% 상승했다. 다라전자 신고가.",
               ents=[ids["가나전자"], ids["다라전자"]])
    own = _cl(3, "다라전자, 북미 고객과 1,200억 원 공급계약 https://x.com/3", ents=[ids["다라전자"]])
    assert not briefing.about(passing, ents["가나전자"])           # 나열 속 한 번
    assert briefing.about(both, ents["가나전자"]) and briefing.about(both, ents["다라전자"])
    groups = {g.focus: [c.id for c in g.clusters] for g in briefing.select(st, [passing, both, own], 10, set())}
    assert 1 not in sum(groups.values(), [])
    assert groups["가나전자"] == [2] and groups["다라전자"] == [3]  # 이름표 둘인 글은 앞 칸에만


def test_topic_term_counts_spaced_spelling_but_not_inside_a_longer_word():
    cls = [
        _cl(11, "정부, 증안펀드 10조 확대 검토 https://x.com/11"),
        _cl(12, "PBR 0.85배 밑돌면 증안펀드 투입 https://x.com/12"),
        _cl(13, "증안 펀드 가동 준비 착수 https://x.com/13"),
        _cl(14, "가나이노베이션 무상증자 결정 https://x.com/14"),
        _cl(15, "라사병원, 오픈이노베이션 생태계 논의 https://x.com/15"),
        _cl(16, "마바이노베이션 신규 시설 투자 https://x.com/16"),
    ]
    got = dict((t, [c.id for c in cl]) for t, cl in briefing.topics(cls, 9, set(), set()))
    assert sorted(got.get("증안펀드", [])) == [11, 12, 13]
    assert not any("이노베이션" in t for t in got)                # 세 회사 이름의 뒷부분은 화제가 아니다


def test_short_rumor_about_watched_stock_is_kept_as_unverified_but_feelings_are_not():
    """관심 종목의 짧은 미확인 전언(주소·숫자 없음)은 감상 거르기에 걸려도 싣고 성격은 미확인. 감상은 계속 뺀다."""
    rumor = "다온바이오 기술수출설\n시장에 도는 얘기로는 다온바이오가 글로벌 제약사와 기술수출 협상 중이라고 함."
    feels = ["다온바이오 기술수출 협상 중이라는 얘기가 있네요ㅋㅋ", "다온바이오 매각설 도는데 진짜일까?", "다온바이오 오늘 좀 무섭고"]
    assert all(text.chatter(b) for b in [rumor, *feels])            # 셋 다 한 줄 감상 규칙에는 걸린다
    assert briefing._claim(rumor) and not any(briefing._claim(b) for b in feels)
    now = NOW
    st = _collected([(1, rumor), *[(2 + i, b) for i, b in enumerate(feels)],
                     (3, "[공시] 가나전자 3분기 잠정실적\n가나전자는 3분기 영업이익이 2조 1천억 원으로 잠정 집계됐다고 공시했다.")],
                    now, stocks=["가나전자", "다온바이오"])
    r = briefing.run_briefing(st, testing.FakeLLM(), B, trigger="first", slot=None, now=now)
    items = [it for sec in briefing.briefing_view(st, r.run_id)["sections"] for it in sec["items"]]
    mine = [it for it in items if it["focus"] == "다온바이오"]
    assert len(mine) == 1 and mine[0]["nature"] == "unverified"
    ev = st.q("SELECT m.body FROM item_evidence e JOIN messages m ON m.id = e.message_id WHERE e.item_id = ?", (mine[0]["id"],))
    assert [x[0] for x in ev] == [rumor]                              # 감상 글은 근거로도 들어오지 않는다
    # 섹터·매크로 칸에는 이 예외가 없다(관심 종목 소식만)
    st2, ids = _store(sectors=["반도체"])
    sec = {e["name"]: e for e in tagging.active_entities(st2)}["반도체"]
    c = _cl(9, "반도체 업황 바닥 통과설\n시장에 도는 얘기로는 반도체 재고가 바닥을 지났다고 함.", ents=[ids["반도체"]])
    assert briefing.about(c, sec)
    assert not any(g.section == "sector" for g in briefing.select(st2, [c], 10, set()))


# ── 2. 과거 줄 ──
def test_past_rule_does_not_link_other_company_same_kind_of_event():
    st, _ = _store()
    heads = [_cl(21, "가나바이오 주요사항보고서(무상증자결정)\nhttp://dart.fss.or.kr/dsaf001/main.do?rcpNo=3\n발행자 : 가나바이오"),
             _cl(22, "가나바이오가 주주가치 제고를 위해 5% 규모의 무상증자를 실시합니다.")]
    rule = briefing._PastRule(st, briefing.Group("t1", "topic", "가나바이오", None, "관심 밖", heads))
    halt = "주권매매거래정지 (무상증자)\nhttp://dart.fss.or.kr/x\n발행자 : 코스닥시장본부\n종목 : 다라테크(123450)"
    assert text.first_line(halt, 60).startswith("다라테크 주권매매거래정지")     # 거래소가 아니라 종목이 회사
    assert rule.related(halt) is None
    assert rule.related('다라중공업, 1조원 규모 자사주 전량 소각…"주주가치 제고"') is None
    assert rule.related("가나바이오, 무상증자 검토 중이라는 얘기") is not None


# ── 3. 제목 ──
@pytest.mark.parametrize("body, shown, searched", [
    ('가나전자 6거래일째 반등…"조정 끝인가" 개미 기대 [종목+', '가나전자 6거래일째 반등…"조정 끝인가" 개미 기대',
     '가나전자 6거래일째 반등…"조정 끝인가" 개미 기대 [종목+'),
    ("가나코인 7% 급락…매출 우려까지 덮쳐 [마켓 브리핑]", "가나코인 7% 급락…매출 우려까지 덮쳐",
     "가나코인 7% 급락…매출 우려까지 덮쳐 [마켓 브리핑"),
    ("단일판매ㆍ공급계약체결(자율공시)\nhttp://dart.fss.or.kr/dsaf001/main.do?rcpNo=2\n발행자 : 가나전자",
     "가나전자 단일판매ㆍ공급계약체결(자율공시)", "가나전자 단일판매ㆍ공급계약체결(자율공시)"),
    ("닉스랑 전자 빼면..\n올해 증시방어 구원투수는 기타법인…'역대최대' 순매수\nhttps://n.news.example/a/1",
     "올해 증시방어 구원투수는 기타법인…'역대최대' 순매수", "올해 증시방어 구원투수는 기타법인…'역대최대' 순매수"),
    ("📮[가나증권 투자전략팀]\n2026.11.30(월)\n\n주간 전략; 섹터 확산 여부에 초점\n\n본문 첫 줄 https://x.example/r",
     "주간 전략; 섹터 확산 여부에 초점", "주간 전략; 섹터 확산 여부에 초점"),
    ("📮[가나증권 통신 담당]\n\n가나 통신서비스 Weekly 2026.11.30(월)\n\n(Report) https://x.example/r\n\n▶ 11/27 기준 주가수익률:",
     "가나 통신서비스 Weekly", "가나 통신서비스 Weekly"),   # 연재 머리 뒤가 주소 이름표뿐이면 연재 이름이 제목
])
def test_first_line_drops_column_tag_on_screen_and_keeps_it_for_search(body, shown, searched):
    assert text.first_line(body, 80, screen=True) == shown
    assert text.first_line(body, 80) == searched


# ── 4. 이름표 ──
def test_bare_samsung_tags_samsung_electronics_only_in_chip_or_device_context():
    st, _ = _store(stocks=["삼성전자"])
    act = tagging.active_entities(st)
    names = lambda t: [e["name"] for e in tagging.entities_in(t, act)]  # noqa: E731
    assert names("삼성, 테일러 2공장 양산 앞당겨") == ["삼성전자"]
    assert names("삼성 파운드리 2나노 수율 개선") == ["삼성전자"]
    assert names("삼성重, 자사주 전량 소각") == []
    assert names("삼성SDI 배터리 증설") == []
    assert names("삼성 라이온즈 우승") == []
    assert names("범삼성 계열 지분 정리") == []


# ── 5. 검색 ──
def test_query_words_for_verbs_and_recent():
    terms = search.query_terms("가나메모리 공장 왜 접었대?")
    assert "철회" in terms and "팹" in terms
    assert "요즘" not in search.query_terms("원달러 환율 요즘 어때?")


def test_cause_title_bonus_needs_the_asked_subject_in_the_title():
    now = NOW
    st = _collected([
        (2, "마바반도체 7% 급락…매출 우려에 휘청 https://n.news.example/c/2"),
        (3, "가상화폐 시세 11% 급락…보안 공포에 투자심리 위축 https://n.news.example/c/3"),
        (1, "가상화폐 거래소 원화 마켓 거래 재개, 입출금 정상화 https://n.news.example/c/1"),
    ], now)
    got = [h.message_id for h in search.search(st, "가상화폐 요즘 왜 빠졌어?", now=now)]
    body = {r["id"]: r["body"] for r in st.q("SELECT id, body FROM messages")}
    order = [body[i].split()[0] for i in got]
    assert order[0] == "가상화폐" and "11%" in body[got[0]]          # '빠졌어' 를 '급락' 제목이 덮고, 원인 제목이 앞
    if "마바반도체" in order:
        assert order.index("마바반도체") > order.index("가상화폐", 1)   # 대상이 다른 원인 제목은 대상 글보다 뒤


# ── 6. 브리핑 AI 출력 후처리 ──
def test_drafts_replace_form_titles_and_clean_summaries_and_date_past():
    st, ids = _store(sectors=["반도체"])
    c = _cl(31, '낸드 매출 400% 급증 "가나 쌍끌이"…그 뒤는 맹추격 [테크로그]\nhttps://n.news.example/t/1', ents=[ids["반도체"]])
    g = briefing.Group("s1", "sector", "반도체", ids["반도체"], "관심 섹터 반도체", [c])
    g.past_docs = [{"id": 7, "date": "2026-12-02T01:38:00+00:00", "body": "가나 광물 수출 통제", "cluster_id": 70}]
    g.past_items = []
    data = {"items": [{
        "group": "s1", "title": "마바경제, 낸드 매출 400% 급증 기사",
        "summary": "마바경제는 12/04 15:06 기사에서 낸드 매출이 400% 급증했다고 전했다. 기사 제목은 쌍끌이와 맹추격을 함께 내세웠다.",
        "relevance": "관심 섹터 반도체", "evidence": ["m31"], "nature": "press", "source": "마바경제",
        "past": "가나 채널은 12월 2일 광물 수출 통제가 시작됐다고 전했다.", "past_refs": ["p7"]}]}
    d = briefing.drafts_from_llm(data, [g])[0]
    assert d.title.startswith("낸드 매출 400% 급증") and "기사" not in d.title
    assert d.summary == "마바경제는 낸드 매출이 400% 급증했다고 전했다."
    assert d.past == "12/02 가나 채널은 광물 수출 통제가 시작됐다고 전했다."


@pytest.mark.parametrize("raw, want", [
    ("가람일보 보도를 인용한 오를 채널은 가나전자가 장기 공급계약을 확보했다고 전했다.", "가람일보는 가나전자가 장기 공급계약을 확보했다고 전했다."),
    ("오를 채널은 마바뉴스 보도를 인용해 의회가 법안 통과에 한 걸음 다가갔다고 전했다.", "마바뉴스는 의회가 법안 통과에 한 걸음 다가갔다고 전했다."),
    ("마바경제는 Fed 워치 기사에서 12월 금리를 올린다고 전했다. 제목에는 추가 인상 가능성은 약화됐다는 내용이 담겼다.",
     "마바경제는 Fed 워치에서 12월 금리를 올린다고 전했다. 추가 인상 가능성은 약화됐다."),
    ("가나전자는 1,200억 원 공급계약을 공시했다. 계약 기간은 11개월이다.", "가나전자는 1,200억 원 공급계약을 공시했다. 계약 기간은 11개월이다."),
])
def test_clean_summary(raw, want):
    assert briefing.clean_summary(raw) == want


def test_briefing_prompt_forbids_form_descriptions():
    assert "글의 모양을 제목으로 쓰지 않는다" in briefing.PROMPT_HEAD
    assert "인용의 인용" in briefing.PROMPT_HEAD


# ── 7. 대화 답 후처리 ──
def _answer_with(parts, item: bool):
    st2 = _collected([
        (3, "가나전자, 북미 고객과 1,200억 원 공급계약 체결 https://n.news.example/g/1"),
        (5, "가나전자 2026년 정기 주주총회 3월 20일 개최 공고 https://n.news.example/g/2"),
    ], NOW, stocks=["가나전자"])
    r = briefing.run_briefing(st2, testing.FakeLLM(), B, trigger="first", slot=None, now=NOW)
    item_id = st2.one("SELECT id FROM briefing_items WHERE run_id = ? ORDER BY id LIMIT 1", (r.run_id,))[0] if item else None
    _, aid = chat.ask(st2, r.run_id, "더 알려줘" if item else "가나전자 공급계약 정리", item_id=item_id)
    docs = chat.gather(st2, r.run_id, "가나전자 공급계약", item_id)
    mid = f"m{docs[0]['id']}"
    out = [{**p, "cites": [mid] if p.get("cites") == ["*"] else p.get("cites", [])} for p in parts]

    def caller(pid, model, prompt, timeout, schema=None, web=False, on_wait=None):
        return {"ok": True, "seconds": 0.1, "text": json.dumps({"found": True, "parts": out}, ensure_ascii=False), "error": None}

    chat.answer(st2, caller, B, r.run_id, aid)
    return json.loads(st2.one("SELECT parts FROM chat_messages WHERE id = ?", (aid,))[0])


def test_answer_drops_reask_and_storage_lines_and_uncited_lines():
    parts = _answer_with([
        {"head": "", "text": "가나전자 1,200억 원 공급계약 체결 (12/04)", "cites": ["*"]},
        {"head": "", "text": "본문 없이 제목과 링크만 저장됨 (12/04)", "cites": ["*"]},
        {"head": "", "text": "특정 종목이나 주제를 알려 주면 더 자세히 찾아 답하겠다.", "cites": []},
        {"head": "", "text": "계약 상대는 북미 고객", "cites": []},
    ], item=False)
    assert [p["text"] for p in parts] == ["가나전자 1,200억 원 공급계약 체결 (12/04)"]


def test_more_answer_moves_forecast_out_of_schedule_and_keeps_head_order():
    parts = _answer_with([
        {"head": "채널별", "text": "오를 채널: 수주 기대 (12/04)", "cites": ["*"]},
        {"head": "일정", "text": "마바증권: 12/20 추가 수주 전망 (12/04)", "cites": ["*"]},
        {"head": "일정", "text": "3/20 정기 주주총회 (12/04)", "cites": ["*"]},
        {"head": "세부", "text": "계약 기간 11개월 (12/04)", "cites": ["*"]},
    ], item=True)
    assert [(p["head"], p["text"][:6]) for p in parts] == [
        ("세부", "계약 기간 "), ("일정", "3/20 정"), ("채널별", "오를 채널:"), ("채널별", "마바증권: ")]


def test_chat_prompt_rules_for_more():
    assert "누군가의 예상·전망은 일정이 아니다" in chat.PROMPT_MORE
    assert "종목·회사 소식일 때만" in chat.PROMPT_MORE
    assert "저장 상태" in chat.PROMPT_HEAD
