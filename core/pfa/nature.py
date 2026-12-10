"""소식의 성격: 근거 글이 어디서 나온 말인가. 화면 근거 줄의 상태값(공시 / 조회공시 / 발표 · 주체 / 보도 · 매체 / 리서치 · 증권사 / 미확인).

정하는 순서(코드 규칙이 먼저, AI 값은 보조):
1. 글마다 규칙으로 판정한다(classify).
   disclosure  공시: 공시 봇 형식(disclosure.kind = firm) 또는 '~을 공시했다'
   inquiry     조회공시: 조회공시 요구·풍문 해명·미확정 답변(disclosure.kind = inquiry). 확인이 아니라 확인을 요구받은 상태
   unverified  미확인(강): 지라시·찌라시·받글·카더라·썰 — 매체 이름이 있어도 미확인
   press       보도: 매체 이름이 출처로 붙은 글(대괄호 머리표, '~에 따르면', '~ 보도', 기사 주소 등). 이름이 흔한 낱말과 겹치는 매체(한국경제·매일경제 …)는 출처 꼴일 때만
   research    리서치: 증권사 이름 + 리포트·목표가·투자의견·코멘트 같은 낱말
   announcement 발표: 회사의 부인·해명, 또는 회사·정부·기관·의원이 스스로 밝힌 것(밝혔다, 발표, 공개, 개최, 개소, 출시, 서한, 발의 …)
   unverified  미확인: 출처를 밝히지 않은 전언('~라는 얘기', '업계에 따르면', 소문, 루머, '~설이 돈다', '~다고 함')과 '수주설·매각설' 같은 ~설
               (단, 회사 측이 답한 글은 발표)
   None        판단하지 않음(시황 숫자, 출처 없는 짧은 속보 등). 화면에 아무 표시도 하지 않는다
2. 항목 하나(근거 글 여럿)는 가장 확인된 쪽으로 정한다: 공시 > 조회공시 > 발표 > 보도 > 리서치 > 미확인.
3. AI 값(nature, source)은 규칙이 정하지 못했거나 '미확인'으로 본 항목에서만, AI 가 댄 출처 이름이 근거 글에 그대로 있을 때 받는다
   (규칙 목록에 없는 매체·증권사·발표 주체). AI 가 '미확인'·'공시'라고 해도 규칙이 그렇게 보지 않으면 따르지 않는다.
   그래서 AI 가 엉뚱한 값을 줘도 '미확인'은 규칙이 소문의 표시를 찾은 글에만 붙는다.
"""
from __future__ import annotations

import re
import unicodedata
from urllib.parse import urlsplit

from . import disclosure

NATURES = ("disclosure", "inquiry", "announcement", "press", "research", "unverified")
LLM_NATURES = ("disclosure", "announcement", "press", "research", "unverified", "unknown")
RANK = {"disclosure": 0, "inquiry": 1, "announcement": 2, "press": 3, "research": 4, "unverified": 5}

# 매체: 표시 이름 → 다른 이름들. AMBIGUOUS 는 흔한 낱말과 겹쳐 출처 꼴일 때만 센다('한국경제 성장률' ≠ 매체)
MEDIA: dict[str, list[str]] = {
    "한국경제": ["한국경제신문", "한경"], "한국경제TV": ["한경TV", "와우TV"], "매일경제": ["매일경제신문", "매경"],
    "서울경제": ["서울경제신문"], "아시아경제": [], "헤럴드경제": [], "파이낸셜뉴스": [], "이데일리": [], "머니투데이": ["머투"],
    "연합뉴스": [], "연합인포맥스": ["인포맥스"], "뉴스1": [], "뉴시스": [], "조선비즈": [], "조선일보": [], "중앙일보": [],
    "동아일보": [], "한겨레": [], "경향신문": [], "한국일보": [], "국민일보": [], "세계일보": [], "문화일보": [], "서울신문": [],
    "디지털타임스": [], "전자신문": [], "더벨": [], "비즈니스포스트": [], "아주경제": [], "데일리안": [], "이투데이": [],
    "뉴스핌": [], "머니S": [], "에너지경제": [], "한국금융신문": [], "인베스트조선": [], "딜사이트": [], "팍스넷뉴스": [],
    "디일렉": ["더일렉"], "더구루": [], "지디넷코리아": ["지디넷"], "블로터": [], "약업신문": [], "히트뉴스": [],
    "메디파나뉴스": ["메디파나"], "데일리팜": [], "청년의사": [], "바이오스펙테이터": [], "팜이데일리": [], "비즈워치": [],
    "인포스탁데일리": [], "전기신문": [], "KBS": [], "MBC": [], "SBS": [], "YTN": [], "JTBC": [], "MBN": [], "연합뉴스TV": [],
    "블룸버그": ["Bloomberg"], "로이터": ["Reuters"], "WSJ": ["월스트리트저널", "Wall Street Journal"],
    "FT": ["파이낸셜타임스", "Financial Times"], "CNBC": [], "닛케이": ["니혼게이자이", "Nikkei"], "뉴욕타임스": ["NYT", "New York Times"],
    "AFP": [], "디인포메이션": ["The Information"], "포브스": ["Forbes"], "배런스": ["Barron's"], "테크크런치": ["TechCrunch"],
}
AMBIGUOUS = {"한국경제", "매일경제", "서울경제", "아시아경제", "에너지경제", "아주경제", "청년의사", "FT"}
MEDIA_HOSTS: dict[str, str] = {
    "hankyung.com": "한국경제", "wowtv.co.kr": "한국경제TV", "mk.co.kr": "매일경제", "sedaily.com": "서울경제", "asiae.co.kr": "아시아경제",
    "heraldcorp.com": "헤럴드경제", "fnnews.com": "파이낸셜뉴스", "edaily.co.kr": "이데일리", "mt.co.kr": "머니투데이", "yna.co.kr": "연합뉴스",
    "einfomax.co.kr": "연합인포맥스", "news1.kr": "뉴스1", "newsis.com": "뉴시스", "biz.chosun.com": "조선비즈", "chosun.com": "조선일보",
    "joongang.co.kr": "중앙일보", "donga.com": "동아일보", "hani.co.kr": "한겨레", "khan.co.kr": "경향신문", "hankookilbo.com": "한국일보",
    "kmib.co.kr": "국민일보", "segye.com": "세계일보", "munhwa.com": "문화일보", "seoul.co.kr": "서울신문", "dt.co.kr": "디지털타임스",
    "etnews.com": "전자신문", "thebell.co.kr": "더벨", "businesspost.co.kr": "비즈니스포스트", "ajunews.com": "아주경제",
    "dailian.co.kr": "데일리안", "etoday.co.kr": "이투데이", "newspim.com": "뉴스핌", "moneys.co.kr": "머니S", "ekn.kr": "에너지경제",
    "fntimes.com": "한국금융신문", "dealsite.co.kr": "딜사이트", "paxnetnews.com": "팍스넷뉴스", "thelec.kr": "디일렉",
    "theguru.co.kr": "더구루", "zdnet.co.kr": "지디넷코리아", "bloter.net": "블로터", "yakup.com": "약업신문", "hitnews.co.kr": "히트뉴스",
    "medipana.com": "메디파나뉴스", "dailypharm.com": "데일리팜", "docdocdoc.co.kr": "청년의사", "biospectator.com": "바이오스펙테이터",
    "bizwatch.co.kr": "비즈워치", "infostockdaily.co.kr": "인포스탁데일리", "electimes.com": "전기신문", "kbs.co.kr": "KBS",
    "imbc.com": "MBC", "sbs.co.kr": "SBS", "ytn.co.kr": "YTN", "jtbc.co.kr": "JTBC", "mbn.co.kr": "MBN", "bloomberg.com": "블룸버그",
    "reuters.com": "로이터", "wsj.com": "WSJ", "ft.com": "FT", "cnbc.com": "CNBC", "nikkei.com": "닛케이", "nytimes.com": "뉴욕타임스",
    "news.naver.com": "", "n.news.naver.com": "", "v.daum.net": "",   # 포털 기사: 매체 이름은 모름(보도)
}
# 외국계 증권사(한글·영문). 국내 증권사는 '~증권·~투자증권·~금융투자' 꼴로 찾는다
FOREIGN_BROKERS = ["골드만삭스", "Goldman Sachs", "모건스탠리", "Morgan Stanley", "JP모건", "제이피모건", "JPMorgan", "씨티", "Citi",
                   "맥쿼리", "Macquarie", "노무라", "Nomura", "UBS", "뱅크오브아메리카", "BofA", "바클레이즈", "Barclays", "CLSA", "HSBC",
                   "제프리스", "Jefferies", "번스타인", "Bernstein", "웰스파고", "미즈호", "에버코어", "도이체방크", "Deutsche Bank"]
_BROKER_BAD_PREFIX = {"유가", "국내", "해외", "대형", "중소형", "중소", "각", "주요", "일부", "다른", "외국계", "국내외", "금융", "주식", "투자",
                      "신탁", "담보", "전환", "교환", "국채", "채권", "파생", "모든", "여러", "타", "해당", "상장", "비상장"}
# 정부·기관(발표 주체 이름). 다른 이름 → 표시 이름
AGENCIES: dict[str, list[str]] = {
    "금융위원회": ["금융위"], "금융감독원": ["금감원"], "기획재정부": ["기재부"], "산업통상자원부": ["산업부", "산자부"],
    "과학기술정보통신부": ["과기정통부", "과기부"], "식품의약품안전처": ["식약처"], "보건복지부": ["복지부"], "국토교통부": ["국토부"],
    "공정거래위원회": ["공정위"], "한국은행": ["한은"], "통계청": [], "관세청": [], "국세청": [], "고용노동부": ["고용부"],
    "환경부": [], "중소벤처기업부": ["중기부"], "국방부": [], "방위사업청": ["방사청"], "해양수산부": ["해수부"],
    "농림축산식품부": ["농식품부"], "행정안전부": ["행안부"], "외교부": [], "대통령실": [], "국무조정실": [], "국회": [],
    "한국거래소": ["거래소"], "금융투자협회": ["금투협"], "예금보험공사": ["예보"], "FDA": ["미 식품의약국", "미국 식품의약국"],
    "EMA": ["유럽의약품청"], "연준": ["Fed", "FOMC", "연방준비제도"], "미 상무부": ["상무부"], "미 재무부": ["재무부"],
    "백악관": [], "USTR": ["무역대표부"], "SEC": ["증권거래위원회"], "ECB": ["유럽중앙은행"], "일본은행": ["BOJ"],
    "인민은행": [], "OPEC": ["석유수출국기구"], "IEA": ["국제에너지기구"], "IMF": ["국제통화기금"], "세계은행": [],
    "EU 집행위원회": ["EU 집행위", "유럽연합 집행위원회"], "미 노동부": ["노동부"], "정부": [],
}
GENERIC_SOURCES = {"업계", "시장", "관계자", "채널", "증권가", "언론", "외신", "커뮤니티", "소식통", "익명", "미상", "없음", "알수없음",
                   "회사", "기업", "텔레그램", "카톡", "단톡", "지라시", "투자자", "개인", "기관", "외국인", "애널리스트", "연구원", "보도", "기사"}

# 이름 뒤에 올 수 있는 것(조사·이어지는 말). 그 밖의 한글이 붙으면 다른 낱말('한경협' ≠ 한경)
_AFTER = (r"(?=$|[^가-힣A-Za-z0-9]|은|는|이|가|의|에|도|와|과|와의|과의|에서|에서는|까지|측|발|단독|보도|기사|신문|TV|티비|닷컴|"
          r"인터뷰|취재|에\s*따르면|에\s*실린|이\s*전했|가\s*전했)")
_BEFORE = r"(?<![가-힣A-Za-z0-9])"


def _alt(names: list[str]) -> str:
    return "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "")


_MEDIA_NAME = {a.lower(): canon for canon, al in MEDIA.items() for a in [canon, *al]}
_PLAIN_MEDIA = [n for canon, al in MEDIA.items() if canon not in AMBIGUOUS for n in [canon, *al]]
_AMBIG_MEDIA = [n for canon, al in MEDIA.items() if canon in AMBIGUOUS for n in [canon]] + \
               [a for canon, al in MEDIA.items() if canon in AMBIGUOUS for a in al]
_RE_MEDIA = re.compile(_BEFORE + "(" + _alt(_PLAIN_MEDIA) + ")" + _AFTER, re.I)
_AM = "(" + _alt(_AMBIG_MEDIA) + ")"
# 흔한 낱말과 겹치는 매체: 출처 꼴일 때만
_RE_MEDIA_ATTR = re.compile("|".join([
    r"[\[(【<「『]\s*" + _AM + r"\s*[\])】>」』]",
    _BEFORE + _AM + r"\s*(?:신문|TV)",
    _BEFORE + _AM + r"\s*(?:에\s*따르면|의?\s*보도|보도에|기사|단독|발\s|취재|인터뷰)",
    _BEFORE + _AM + r"(?:은|는|이|가)\s[^\n.]{0,80}?(?:보도했|전했|보도)",
    r"(?:출처|source)\s*[:：]?\s*" + _AM,
    r"^\s*" + _AM + r"\s*[:：]",
    r"[-—–]\s*" + _AM + r"\s*$",
]), re.I | re.M)
_RE_URL = re.compile(r"https?://[^\s)\]>]+", re.I)
_RE_BROKER = re.compile(_BEFORE + r"([가-힣A-Za-z0-9]{1,8}?)(투자증권|금융투자|증권)(?=$|[^가-힣A-Za-z0-9]|은|는|이|가|의|에|도|와|과|측|발)")
_RE_FOREIGN = re.compile(_BEFORE + "(" + _alt(FOREIGN_BROKERS) + ")(?![A-Za-z])", re.I)
_RE_RESEARCH = re.compile(r"리포트|레포트|보고서|목표\s*(?:주)?가|투자\s*의견|커버리지|애널리스트|연구원|(?<![A-Za-z])TP(?![A-Za-z])|"
                          r"매수\s*(?:의견|유지)|중립\s*(?:의견|유지)|비중\s*확대|(?<![A-Za-z])(?:Buy|Hold|Outperform|Overweight)(?![A-Za-z])|"
                          r"데일리|위클리|코멘트|추정|전망|탐방|프리뷰|컨센서스|상향|하향|의견|분석", re.I)
_RE_AGENCY = re.compile(_BEFORE + "(" + _alt([n for c, al in AGENCIES.items() for n in [c, *al]]) + ")" + _AFTER)
_AGENCY_NAME = {n.lower(): c for c, al in AGENCIES.items() for n in [c, *al]}
_RE_LAWMAKER = re.compile(r"([가-힣]{2,4})\s*(?:\([^)]{1,12}\)\s*)?(?:국민의힘|더불어민주당|민주당|조국혁신당|개혁신당|진보당|무소속)?\s*의원(?=$|[^가-힣]|은|는|이|가|실|측)")

_STRONG = re.compile(r"지라시|찌라시|카더라|받글|받은\s*글|(?:^|[\s(\[])썰(?=$|[\s.,!?)\]]|이|은|도|로|에)")
_HEARSAY = re.compile(
    r"(?:라는|란|다는|단|하다는|한다는|된다는|이라는|했다는|됐다는)\s*(?:얘기|이야기|소문|말이|말도|관측|설이|설도|후문)"
    r"|업계\s*(?:얘기|이야기|소문|에\s*돌)"
    r"|시장\s*(?:얘기|소문|루머)|(?:소문|루머|풍문)(?=이|에|으로|은|도|만|지만|\s|$|[.,])|확인되지\s*않은\s*(?:얘기|이야기|소문|정보|내용|소식|루머)"
    r"|(?:도는|돌고\s*있는|나도는|퍼진|떠도는)\s*(?:얘기|이야기|소문|말)"
    r"|설이\s*(?:돌|나돌|나오|퍼지|퍼져|제기|있)|(?:다|라)고\s*함(?=$|[\s.,!?)\]])|라는\s*후문")
# 기사 문장에도 흔한 전언 표현. 짧은 채널 글(주소 없음)에서만 미확인으로 본다: 긴 기사 본문을 옮긴 글에 붙으면 오탐이다
_HEARSAY_WEAK = re.compile(r"업계\s*(?:에서는|에서\s*나오|에\s*따르면|관계자들?(?:에\s*따르면|은|는|이)|소식통)|소식통|전해진다|미확인\s*(?:정보|소식|내용)")
WEAK_MAX_CHARS = 200
_RUMOR_NOUN = re.compile(
    r"(?:수주|매각|인수|피인수|합병|임박|철수|교체|퇴진|사임|사퇴|부도|파산|유증|증자|감자|상장|상폐|분할|분사|계약|공급|납품|투자|"
    r"협력|제휴|출시|승인|허가|합작|결별|매물|구조조정|감원|폐업|블록딜|경영권|편입|탈락|선정|낙점|내정|영입|진출|중단|리콜|소송|"
    r"압수수색|제재|해임|협상|타결|결렬|인상|인하|개입|파업|디폴트|위기|흑자전환|적자전환|M&A|딜|빅딜|러브콜|접촉|추진)\s?설"
    r"(?![비명립정계치탕날득문교화법렁레마움])", re.I)
_RESPONSE = re.compile(r"(?:회사|사측|당사|측|관계자|대변인|IR\s*담당자?)(?:은|는|이|가)?\s[^\n]{0,80}?"
                       r"(?:밝혔|답변|답했|설명했|해명|부인|일축|선을\s*그었|입장)")
_ANNOUNCE = re.compile(
    r"밝혔|발표(?!일|\s*(?:을|를)?\s*앞두)|(?<!비)공개(?!\s*매수)|개최(?!를?\s*앞)|개소|출시(?:했|한다|할|하|됐)|선보(?:였|인다|일)|착공|준공|"
    r"가동(?:을|했|에\s*들어)|출범|의결|고시|입법\s*예고|보도\s*자료|기자\s*회견|간담회|설명회|컨퍼런스\s*콜|기업\s*설명회|"
    r"(?<![A-Za-z])IR(?![A-Za-z])|공식\s*(?:입장|발표|블로그|홈페이지|채널|유튜브)|홈페이지(?:에|를\s*통해|에서)|공지했|입장문|서한|발의|성명|담화|브리핑(?:했|에서)|"
    r"체결했|계약을\s*체결|협약을?\s*(?:체결|맺)|(?<![A-Za-z])MOU(?![A-Za-z])|업무\s*협약|양해\s*각서|수상(?:했|하였)|인증을?\s*(?:받|획득)|"
    r"승인(?:을\s*받|받았|했)|허가(?:를\s*받|받았)|임상\s*(?:결과|데이터)|(?:학회|컨퍼런스|콘퍼런스|심포지엄)에서|"
    r"(?:세미나|포럼|행사|설명회|시연회|데모\s*데이)(?:를|을)?\s*(?:연다|열었|열어|진행)", re.I)
# 정부·기관 이름과 함께 나오면 그 기관의 발표로 보는 말(헤드라인 꼴: '한국은행, 기준금리 동결')
_AGENCY_ACT = re.compile(r"결정|동결|인상|인하|승인|허가|시행|확정|지정|선정|부과|발효|공표|브리핑|기자\s*회견|성명|담화|보고서를?\s*(?:내|냈|발간)")
_DISCLOSED = re.compile(r"공시(?:했|하였|를\s*통해|에\s*따르면|됐|되었|한\s*바)")
_TAG = re.compile(r"\s*[(\[]\s*(?:풍문|미확인|루머|확인\s*필요)\s*[)\]]")


def strip_tags(t: str | None) -> str:
    """AI 가 붙인 '(풍문)'·'(미확인)' 꼬리표를 지운다. '(풍문 또는 보도)' 같은 공시 제목은 그대로."""
    return _TAG.sub("", t or "").strip()


def _media_in(body: str) -> str | None:
    for u in _RE_URL.findall(body):
        try:
            host = (urlsplit(u).hostname or "").lower()
        except ValueError:
            continue
        for h, name in MEDIA_HOSTS.items():
            if host == h or host.endswith("." + h):
                return name  # '' = 포털 기사(매체 모름)
    m = _RE_MEDIA.search(body)
    if m:
        return _MEDIA_NAME.get(m.group(1).lower(), m.group(1))
    m = _RE_MEDIA_ATTR.search(body)
    if m:
        hit = next(g for g in m.groups() if g)
        return _MEDIA_NAME.get(hit.lower(), hit)
    return None


def _broker_in(body: str) -> str | None:
    for m in _RE_BROKER.finditer(body):
        if m.group(2) != "증권" or m.group(1) not in _BROKER_BAD_PREFIX:  # '유가증권'·'국내 증권' 같은 말은 회사 이름이 아니다
            return m.group(1) + m.group(2)
    m = _RE_FOREIGN.search(body)
    return m.group(1) if m else None


# '상원 의원'·'국회 의원' 은 사람 이름이 아니다(R3)
_NOT_LAWMAKER = {"상원", "하원", "국회", "여당", "야당", "현역", "초선", "재선", "다선", "지역구", "비례", "소속", "해당", "일부", "여야",
                 "전직", "현직", "동료", "의회", "주의회", "시의회", "도의회", "구의회", "민주당", "공화당"}
# 본문에서는 주어 자리('산업통상자원부(장관 ○○○)는 ')의 기관만: 지나가듯 나온 'FDA 승인 기대' 는 발표 주체가 아니다
_SUBJ = r"(?:\s?\([^)]{0,20}\))?\s?(?:은|는|이|가)\s"
_BODY_SUBJ_CHARS = 300


def _head(body: str) -> str:
    for ln in (body or "").splitlines():
        if ln.strip():
            return ln.strip()
    return ""


def _lawmaker(t: str) -> str | None:
    for m in _RE_LAWMAKER.finditer(t):
        if m.group(1) not in _NOT_LAWMAKER:
            return f"{m.group(1)} 의원"
    return None


def _announcer_in(body: str) -> str | None:
    """발표 주체: 제목(첫 줄)의 의원·기관, 없으면 본문 앞머리에서 주어 자리에 선 의원·기관(R3: 본문 어딘가의 낱말을 주체로 쓰지 않는다)."""
    head = _head(body)
    who = _lawmaker(head)
    if who:
        return who
    m = _RE_AGENCY.search(head)
    if m:
        return _AGENCY_NAME.get(m.group(1).lower(), m.group(1))
    front = (body or "")[:_BODY_SUBJ_CHARS]
    for m in _RE_AGENCY.finditer(front):
        if re.match(_SUBJ, front[m.end():]):
            return _AGENCY_NAME.get(m.group(1).lower(), m.group(1))
    for m in _RE_LAWMAKER.finditer(front):
        if m.group(1) not in _NOT_LAWMAKER and re.match(r"\s?(?:은|는|이|가)\s", front[m.end():]):
            return f"{m.group(1)} 의원"
    return None


def classify(body: str) -> tuple[str | None, str | None]:
    """글 하나의 성격과 출처 이름(모르면 None)."""
    b = _norm(body)
    if not b.strip():
        return None, None
    k = disclosure.kind(b)
    if k == "firm":
        return "disclosure", None
    if k == "inquiry":
        return "inquiry", None
    if _STRONG.search(b):
        return "unverified", None
    media = _media_in(b)
    if media is not None:
        return "press", media or None
    broker = _broker_in(b)
    if broker and _RE_RESEARCH.search(b):
        return "research", broker
    linked = _has_outside_link(b)
    if _DISCLOSED.search(b):
        return "disclosure", None
    if disclosure.is_denial(b):
        return "announcement", _announcer_in(b)
    if not linked and (_HEARSAY.search(b) or (len(b) <= WEAK_MAX_CHARS and _HEARSAY_WEAK.search(b))):
        return "unverified", None
    if not linked and _RUMOR_NOUN.search(b):
        return ("announcement", _announcer_in(b)) if _RESPONSE.search(b) else ("unverified", None)
    if _ANNOUNCE.search(b) or (_RE_AGENCY.search(b) and _AGENCY_ACT.search(b)):
        return "announcement", _announcer_in(b)
    if _gov_link(b):  # 정부 보도자료(korea.kr 정책브리핑·부처 go.kr): 매체 기사가 아니라 정부가 스스로 밝힌 것(F2)
        return "announcement", _announcer_in(b)
    return ("press", None) if linked else (None, None)


def _gov_link(body: str) -> bool:
    for u in _RE_URL.findall(body):
        try:
            host = (urlsplit(u).hostname or "").lower()
        except ValueError:
            continue
        if host == "korea.kr" or host.endswith(".korea.kr") or host.endswith(".go.kr"):
            return True
    return False


def _has_outside_link(body: str) -> bool:
    """텔레그램 밖으로 가는 주소(기사·보도자료·원문)가 있는가. 매체 목록에 없는 곳이어도 출처를 댄 글이다."""
    for u in _RE_URL.findall(body):
        try:
            host = (urlsplit(u).hostname or "").lower()
        except ValueError:
            continue
        if host and host not in ("t.me", "telegram.me", "telegram.org") and not host.endswith(".t.me"):
            return True
    return False


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", _norm(s)).lower()


def clean_source(name: str | None, bodies: list[str]) -> str | None:
    """AI 가 댄 출처 이름: 근거 글에 그대로 있고 흔한 낱말이 아닐 때만."""
    n = _norm(str(name or "")).strip().strip("'\"“”‘’[]()")
    if not (2 <= len(n) <= 20) or _squash(n) in {_squash(g) for g in GENERIC_SOURCES}:
        return None
    key = _squash(n)
    return n if any(key in _squash(b) for b in bodies) else None


def decide(bodies: list[str], llm_nature: str | None = None, llm_source: str | None = None) -> tuple[str | None, str | None]:
    """근거 글 여럿 → (성격, 출처 이름). 규칙이 먼저, AI 값은 보조(모듈 설명 3)."""
    best: str | None = None
    src: str | None = None
    for b in bodies:
        n, s = classify(b)
        if n is None:
            continue
        if best is None or RANK[n] < RANK[best]:
            best, src = n, s
        elif n == best and not src and s:
            src = s
    ln = llm_nature if llm_nature in LLM_NATURES else None
    ls = clean_source(llm_source, bodies)
    if best in (None, "unverified") and ln in ("announcement", "press", "research") and ls:
        return ln, ls  # 규칙 목록에 없는 이름을 AI 가 근거 글에서 짚었다
    if best in ("announcement", "press", "research") and not src and ls and ln == best:
        src = ls
    return best, src


def label(nature: str | None, source: str | None = None) -> str:
    """화면 글자(화면 쪽 natureLabel 과 같은 규칙)."""
    base = {"disclosure": "공시", "inquiry": "조회공시", "announcement": "발표", "press": "보도", "research": "리서치",
            "unverified": "미확인"}.get(nature or "", "")
    if base and source and nature in ("announcement", "press", "research"):
        return f"{base} · {source}"
    return base
