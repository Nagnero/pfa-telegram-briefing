"""관심 지도에서 고르는 섹터·매크로 선택지와 태깅용 동의어.

섹터 묶음은 한국거래소 산업분류체계(KRICS, 2026-10-26 종목 분류 발표, 9개 섹터)의 섹터 이름을 쓰고,
그 안의 선택지는 증권사 리서치가 흔히 쓰는 업종·테마 단위로 잡았다(반도체, 2차전지, 조선, 방산 …).
매크로는 금리·환율·물가·고용·성장·원자재·대외·지수 묶음.

keys: 글에서 찾을 낱말(공백 없이, 소문자로 비교). 영문·숫자로만 된 낱말은 앞뒤가 영문·숫자가 아닐 때만 센다(ai ≠ email).
exclude: 이 말 안에 든 경우는 세지 않는다(조선 ≠ 조선일보).
목록에 없는 이름은 사용자가 직접 넣은 항목으로 그대로 쓴다(이름 자체만 찾는다).
"""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Option:
    name: str
    group: str
    keys: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    old: tuple[str, ...] = field(default=())   # 예전 자유 입력에서 이 선택지로 옮길 이름


def _o(name: str, group: str, keys: str = "", exclude: str = "", old: str = "") -> Option:
    split = lambda s: tuple(x.strip() for x in s.split("|") if x.strip())  # noqa: E731
    return Option(name, group, split(keys), split(exclude), split(old))


# KRICS 섹터 9개: 정보기술, 모빌리티, 산업재, 에너지화학, 소재, 헬스케어, 소비재, 미디어·콘텐츠, 금융 및 부동산
SECTORS: list[Option] = [
    _o("반도체", "정보기술", "반도체|메모리|파운드리|hbm|d램|디램|dram|낸드|nand|웨이퍼|팹리스|후공정|"
                          "마이크론|micron|키옥시아|kioxia|tsmc|asml|샌디스크|sandisk|웨스턴디지털|창신메모리|ymtc|cxmt", exclude="바이오파운드리|바이오 파운드리|메모리얼",
       old="반도체 장비|메모리 반도체"),
    _o("디스플레이", "정보기술", "디스플레이|oled|올레드|lcd|마이크로led"),
    _o("전자부품", "정보기술", "전자부품|mlcc|카메라모듈|pcb|기판|it부품", old="it부품|it 하드웨어|it하드웨어"),
    _o("AI·소프트웨어", "정보기술", "인공지능|ai|소프트웨어|클라우드|saas|llm|생성형|데이터센터", old="ai|인공지능|소프트웨어|it서비스|it 서비스"),
    _o("자동차", "모빌리티", "자동차|완성차|전기차|자동차부품|ev", exclude="ev/ebitda|ev/sales|자동차보험", old="자동차부품|자동차 부품|완성차|모빌리티"),
    _o("2차전지", "산업재", "2차전지|이차전지|배터리|양극재|음극재|전해질|분리막|리튬|전고체|ess", old="이차전지|배터리|2차 전지"),
    _o("전력기기", "산업재", "전력기기|변압기|전력망|송배전|초고압|차단기|해저케이블|전선업|전선주|ls전선|대한전선|가온전선|전력케이블", old="전력|전력설비"),
    _o("조선", "산업재", "조선|조선소|lng선|컨테이너선|선박|해양플랜트|수주잔고",
       exclude="조선일보|조선비즈|조선중앙|tv조선|북조선|조선왕조|조선시대|조선족", old="조선업|조선주"),
    _o("방산", "산업재", "방산|방위산업|방위사업|방사청|자주포|전투기|미사일|k9|k2전차", old="방위산업|국방"),
    _o("원전", "산업재", "원전|원자력|smr|소형모듈원자로|원자로", old="원자력"),
    _o("로봇", "산업재", "로봇|휴머노이드|로보틱스|협동로봇", old="로보틱스|휴머노이드"),
    _o("건설", "산업재", "건설|건설사|분양|재건축|재개발|플랜트|주택공급", old="건설업|부동산 개발"),
    _o("운송", "산업재", "해운|항공사|운임|scfi|컨테이너운임|택배|물류|벌크선", old="해운|항공|물류"),
    _o("정유", "에너지화학", "정유|정제마진|정유사|원유정제", old="에너지|석유"),
    _o("화학", "에너지화학", "화학|석유화학|석화|에틸렌|nCC", old="석유화학"),
    _o("전기·가스", "에너지화학", "한국전력|한전|전기요금|가스요금|도시가스|smp|유틸리티", exclude="대한전선", old="유틸리티|전기가스"),
    _o("철강·금속", "소재", "철강|철광석|열연|냉연|비철|아연|알루미늄|니켈", old="철강|비철금속|금속"),
    _o("바이오·제약", "헬스케어", "바이오|제약|신약|임상|기술수출|fda|바이오시밀러|cdmo|위탁생산", exclude="바이오매스|바이오연료",
       old="바이오|제약|헬스케어|제약바이오|제약·바이오"),
    _o("의료기기", "헬스케어", "의료기기|미용기기|임플란트|진단키트|의료장비"),
    _o("화장품", "소비재", "화장품|뷰티|k뷰티|코스메틱", old="뷰티"),
    _o("음식료", "소비재", "음식료|식품|라면|음료|주류|담배|농심|k푸드", old="식품|음식료품|필수소비재"),
    _o("유통", "소비재", "유통|백화점|편의점|이커머스|면세점|홈쇼핑", exclude="유통주식|유통물량|유통가능|유통비율|유통주식수|유통시장", old="리테일"),
    _o("의류", "소비재", "의류|패션|섬유|아웃도어", old="패션|섬유의복"),
    _o("여행·레저", "소비재", "여행|여행사|카지노|호텔|레저|크루즈", old="여행|레저|카지노"),
    _o("인터넷·게임", "미디어·콘텐츠", "인터넷|포털|웹툰|게임|게임사|신작", exclude="게임체인저|게임이론", old="인터넷|게임|플랫폼"),
    _o("엔터", "미디어·콘텐츠", "엔터|엔터테인먼트|k팝|kpop|케이팝|음반|아이돌|드라마|ott",
       exclude="엔터프라이즈|엔터키", old="엔터테인먼트|미디어|콘텐츠"),
    _o("통신", "미디어·콘텐츠", "이통사|이통3사|통신3사|이동통신|5g|6g|통신요금|통신주|통신업", old="통신서비스|통신업"),
    _o("은행", "금융 및 부동산", "은행|은행주|금융지주|예대마진|nim",
       exclude="한국은행|세계은행|중앙은행|일본은행|인민은행|유럽중앙은행|아시아개발은행|산업은행|수출입은행|투자은행|국책은행|개발은행",
       old="금융|금융지주|은행주"),
    _o("증권", "금융 및 부동산", "증권주|증권업|증권업종|브로커리지|ib수익", old="증권주|증권업"),
    _o("보험", "금융 및 부동산", "보험|보험주|손해보험|생명보험|손보|생보",
       exclude="건강보험|고용보험|실업보험|국민건강보험|산재보험|보험료율", old="보험주"),
]

MACROS: list[Option] = [
    _o("한국 기준금리", "금리", "한국은행|한은|금통위|금융통화위원회|이창용", old="한국금리|한국 금리|기준금리|한은 금리"),
    _o("미국 기준금리", "금리", "연준|fomc|fed|파월|연방기금|연방준비", old="미국금리|미국 금리|미 금리|연준|fomc"),
    _o("미 국채 10년", "금리", "미국채|미국국채|미국10년|미10년|미10년물|us10y|미국채금리|미국국채금리|美10년|美국채", old="미국채|미국 국채|미 국채"),
    _o("국고채", "금리", "국고채|국채3년|한국국채|국고3년", old="국고채 3년|한국 국채"),
    _o("원/달러", "환율", "원/달러|원달러|달러원|환율|usdkrw|달러/원", exclude="원/엔환율|엔/원환율|원엔환율|엔원환율|엔환율|위안환율|원/위안환율", old="환율|원달러환율|원/달러 환율|원달러"),
    _o("엔화", "환율", "엔화|엔/달러|달러엔|원/엔|엔저|일본은행|boj|jpy", old="엔|엔환율|일본 엔"),
    _o("위안화", "환율", "위안화|달러위안|달러/위안|위안/달러|cny|인민은행|pboc", old="위안|중국 위안"),
    _o("달러인덱스", "환율", "달러인덱스|달러지수|dxy", old="달러 인덱스|dxy"),
    _o("CPI", "물가", "cpi|소비자물가|근원물가|물가지수|인플레이션|ppi|생산자물가", old="물가|소비자물가|인플레이션"),
    _o("PCE", "물가", "pce|개인소비지출"),
    _o("미국 고용", "고용", "비농업|고용보고서|실업률|실업수당|nfp|jolts|고용지표", old="고용|실업률|미국 고용지표"),
    _o("GDP", "성장", "gdp|국내총생산|경제성장률", old="경제성장|성장률"),
    _o("PMI", "성장", "pmi|ism|구매관리자", old="경기지표|ism"),
    _o("유가", "원자재", "유가|wti|브렌트|원유|opec|두바이유", exclude="유가증권|유가족", old="국제유가|원유"),
    _o("금", "원자재", "금값|금가격|금시세|국제금값|국제금가격|gold|금현물|금선물", old="금값|금 가격"),
    _o("구리", "원자재", "구리|전기동|copper|구리가격", exclude="구리시"),
    _o("수출입", "대외", "수출입|무역수지|수출증가율|수출입동향|관세청|수출실적", exclude="수출입은행", old="수출|무역|수출입동향"),
    _o("경상수지", "대외", "경상수지|국제수지", old="국제수지"),
    _o("미국 증시", "지수·변동성", "나스닥|s&p500|s&p|다우|다우지수|다우존스|필라델피아반도체|sox|뉴욕증시|미국증시", old="미국증시|뉴욕증시|나스닥"),
    _o("VIX", "지수·변동성", "vix|변동성지수|공포지수|vkospi", old="변동성|공포지수"),
]

KINDS = {"sectors": SECTORS, "macro": MACROS}


def squash(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "").replace(" ", "").lower()


def _index(opts: list[Option]) -> dict[str, Option]:
    out: dict[str, Option] = {}
    for o in opts:
        for k in (o.name, *o.old):
            out.setdefault(squash(k), o)
    for o in opts:  # 동의어도 옛 이름으로 받는다(예: '이차전지' → 2차전지)
        for k in o.keys:
            out.setdefault(squash(k), o)
    return out


_INDEX = {kind: _index(opts) for kind, opts in KINDS.items()}
_BY_NAME = {o.name: o for opts in KINDS.values() for o in opts}


def option(name: str) -> Option | None:
    return _BY_NAME.get(name)


def canonical(kind: str, name: str) -> str:
    """선택지 이름 또는 그 옛 이름·동의어면 선택지 이름으로, 아니면 그대로(직접 넣은 항목)."""
    o = _INDEX.get(kind, {}).get(squash(name))
    return o.name if o else str(name).strip()


# 예전 자유 입력 하나가 선택지 여럿에 해당하는 것: '미국 금리'는 기준금리와 국채금리 글을 모두 뜻했다
EXPAND = {"macro": {"미국금리": ["미국 기준금리", "미 국채 10년"], "미금리": ["미국 기준금리", "미 국채 10년"]}}


def migrate(kind: str, values: list[str]) -> list[str]:
    """예전 자유 입력 목록 → 선택지 이름(중복 제거, 순서 유지). 목록에 없는 것은 그대로 둔다."""
    out: list[str] = []
    for v in values:
        for c in EXPAND.get(kind, {}).get(squash(v)) or [canonical(kind, v)]:
            if c and c not in out:
                out.append(c)
    return out


def keys_for(name: str) -> tuple[list[str], list[str]]:
    """이름표 하나의 찾을 낱말과 뺄 낱말. 선택지가 아니면 이름 자체만."""
    o = _BY_NAME.get(name)
    if not o:
        return [], []
    return [squash(k) for k in o.keys], [squash(x) for x in o.exclude]


def public() -> dict:
    """화면에 보낼 선택지 목록(묶음 순서 유지)."""
    def groups(opts: list[Option]) -> list[dict]:
        out: list[dict] = []
        for o in opts:
            if not out or out[-1]["group"] != o.group:
                out.append({"group": o.group, "options": []})
            out[-1]["options"].append(o.name)
        return out
    return {"sectors": groups(SECTORS), "macro": groups(MACROS)}
