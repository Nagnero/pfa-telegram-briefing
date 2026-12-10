"""공시 판정: 공시 봇이 올리는 글의 꼴을 글자로 알아본다(DART 대조는 아직 없다).

알아보는 꼴:
- '[회사명] 공시 제목' 한 줄.
- 공시 알리미 꼴: 첫 줄이 보고서 이름, 그 아래 DART 원문 주소(dart.fss.or.kr)와 '발행자 : ○○' / '종목 : ○○(코드)'.
- 옮겨 실은 꼴: '보고서명: …' 줄(앞에 '기업명: ○○', 시각 줄), 또는 '📁 보고서 이름'·'📄 보고서 이름' 줄, '[DART 공시]' 머리.
  '[기재정정]' 같은 정정 머리는 떼고 본다. DART 원문 주소가 있으면 보고서 이름이 목록에 없어도 확정 공시로 본다.

- firm: 확정 공시(공급계약, 유상증자, 최대주주 변경, 잠정실적 …). 브리핑에서 신뢰도 '공시'이고, 관심 종목이면 상한 밖에서 먼저 넣는다.
- inquiry: 조회공시 요구·풍문 해명·미확정 답변. 풍문이 돈다는 뜻이지 확인이 아니다. 신뢰도를 올리지 않고, 상한 밖에서 넣는다.
- denial: 공시는 아니지만 회사가 부인·해명한 글('확정된 바 없다', '사실무근'). 상한 밖에서 넣는다.
머리표가 뉴스 꼬리표([속보], [단독], [리마인드] …)이면 공시로 보지 않는다.
"""
from __future__ import annotations

import re
import unicodedata

_HEAD = re.compile(r"^\s*[\[【]\s*([^\]】]{1,30}?)\s*[\]】]")
# 회사 이름이 아니라 뉴스·채널 꼬리표인 머리표
_NEWS_TAGS = re.compile(r"^(속보|단독|특징주|리서치|마감\s*시황|시황|뉴스|공시\s*정리|정리|코멘트|브리핑|모닝|리마인드|펌|공유|종합|이슈|"
                        r"해외|국내|증시|美|미\s*증시|뉴욕\s*증시|대한민국|정책\s*브리핑|[^\]】]{0,6}특징주|오전|오후|장전|장후|마감|전망|분석|칼럼|단신|일정|주간|리포트|레포트|it|바이오|매크로|채권|"
                        r"환율|원자재|코인|크립토|미국|중국|일본|유럽|외신|기사|요약|재게시|업데이트|정정\s*기사|참고|광고|공지|이벤트)\b", re.I)
_FIRM = re.compile(r"단일판매|공급계약|주요사항보고서|유상증자|무상증자|감자\s*결정|전환사채|신주인수권|교환사채|자기주식|자사주\s*(취득|처분|소각)|주식\s*소각|"
                   r"최대주주|주식\s*양수도|(?<!종)합병|회사\s*분할|분할\s*결정|영업\s*양수|영업\s*양도|소송\s*등|상장\s*폐지|관리\s*종목|"
                   r"(매매)?거래\s*정지|잠정\s*\)?\s*실적|영업\s*\(?\s*잠정|결산\s*실적|매출액\s*또는\s*손익|배당\s*결정|타법인\s*주식|"
                   r"출자\s*증권|기술\s*(도입|이전)|투자\s*판단\s*관련|기타\s*경영\s*사항|기업\s*설명회|ir\s*\)?\s*개최|공개\s*매수|"
                   r"품목\s*허가|임상\s*시험\s*계획|불성실\s*공시|횡령|배임|감사\s*의견|회생\s*절차|자율\s*공시|공정\s*공시|안내\s*공시|정정\s*공시",
                   re.I)
# 증권사 + 애널리스트 이름 머리표('[키움 허혜민]', '[메리츠증권 김은지]'): 리서치 코멘트지 공시가 아니다(R3)
_ANALYST_HEAD = re.compile(r"^(?:키움|삼성|미래에셋|한투|한국투자|nh|kb|신한|하나|메리츠|대신|유안타|교보|ibk|db|하이|im|현대차|한화|sk|이베스트|ls|유진|"
                           r"상상인|다올|부국|bnk|케이프|흥국|ds|카카오페이|토스)\s?(?:증권|투자증권|금융투자)?\s+[가-힣]{2,4}$", re.I)
_INQUIRY = re.compile(r"조회\s*공시|풍문\s*또는\s*보도|보도\s*해명|미확정", re.I)
_DENIAL = re.compile(r"확정된\s*(바|사항|것은)\s*(없|아니)|사실\s*무근|사실이\s*아니|검토\s*중이나\s*확정|결정된\s*(바|사항)\s*없|"
                     r"공식\s*부인|부인했|해명했|해명\s*공시|조회\s*공시\s*답변")


_DART_URL = re.compile(r"dart\.fss\.or\.kr/(?:dsaf001|dsab007|dsaf002|report)|dart\.fss\.or\.kr\S*rcpno", re.I)
_DART_MARK = re.compile(r"[\[【]\s*dart\s*공시\s*[\]】]", re.I)
_REPORT_LINE = re.compile(r"^\s*(?:보고서\s*명|공시\s*명|공시\s*제목)\s*[:：]\s*(.+)$", re.M)
_ICON_LINE = re.compile(r"^\s*(?:📁|📄|📑)\s*(.+)$", re.M)
_TIME_LINE = re.compile(r"^\s*(?:20\d\d[.\-/]\s?\d{1,2}[.\-/]\s?\d{1,2}\.?(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?|\d{1,2}:\d{2}(?::\d{2})?)\s*$")
_CORRECTION = re.compile(r"^\s*(?:[\[【(]\s*(?:기재\s*정정|첨부\s*정정|첨부\s*추가|정정|발행\s*조건\s*확정|변경)\s*[\]】)]\s*)+")


def _report_title(text: str, dart: bool) -> str | None:
    """공시 봇 글의 보고서 이름 줄. '보고서명:' 줄, 📁·📄 줄, 아니면 (DART 주소가 있을 때) 시각·머리 줄을 건너뛴 첫 줄."""
    m = _REPORT_LINE.search(text) or _ICON_LINE.search(text)
    if m:
        return _CORRECTION.sub("", m.group(1)).strip()[:160]
    if not dart:
        return None
    for ln in text.splitlines():
        s = ln.strip()
        if not s or _TIME_LINE.match(s) or _DART_MARK.search(s) or s.startswith("http"):
            continue
        return _CORRECTION.sub("", s)[:160]
    return None


def _first_line(body: str) -> str:
    for ln in unicodedata.normalize("NFKC", body or "").splitlines():
        if ln.strip():
            return ln.strip()[:160]
    return ""


def kind(body: str) -> str | None:
    """'firm' | 'inquiry' | None. 공시 봇 글의 꼴(첫 줄 머리표, 보고서명 줄, DART 원문 주소)로만 판정한다."""
    first = _first_line(body)
    m = _HEAD.match(first)
    if m and not _NEWS_TAGS.match(m.group(1).strip()) and not _ANALYST_HEAD.match(m.group(1).strip()):
        rest = first[m.end():]
        if _INQUIRY.search(rest):
            return "inquiry"
        if _FIRM.search(rest):
            return "firm"
    text = unicodedata.normalize("NFKC", body or "")
    dart = bool(_DART_URL.search(text) or _DART_MARK.search(text))
    title = _report_title(text, dart)
    if not title:
        return None
    if _INQUIRY.search(title):
        return "inquiry"
    if dart or _FIRM.search(title):
        return "firm"
    return None


def is_denial(body: str) -> bool:
    return bool(_DENIAL.search(unicodedata.normalize("NFKC", body or "")))
