"""글자 처리: 정규화, 형태소(kiwipiepy), 잡담·광고 판정, 숫자 뽑기.

Kiwi 는 처음 쓸 때 한 번 불러온다(이 PC에서 약 0.8초). 관심 종목 이름은 사용자 사전에 고유명사로 넣어
'SK하이닉스의', '한빛전자가' 처럼 조사가 붙어도 이름이 한 토큰으로 남게 한다.
"""
from __future__ import annotations

import hashlib
import re
import threading
import unicodedata

_KIWI = None
_KIWI_LOCK = threading.Lock()
_USER_WORDS: set[str] = set()

# 검색·태깅에 남길 품사: 명사·고유명사·외국어·숫자·어근·동사/형용사 어간
KEEP_TAGS = ("NNG", "NNP", "NNB", "NR", "SL", "SN", "SH", "XR", "VV", "VA")
STOP = {"것", "수", "등", "중", "때", "년", "월", "일", "및", "더", "위", "후", "전", "개", "건", "명", "곳",
        "하", "있", "되", "않", "없", "같", "보", "이", "그", "저", "오늘", "어제", "내일"}


def kiwi():
    global _KIWI
    with _KIWI_LOCK:
        if _KIWI is None:
            from kiwipiepy import Kiwi
            _KIWI = Kiwi()
            for w in _USER_WORDS:
                _KIWI.add_user_word(w, "NNP", 0)
        return _KIWI


def add_words(words: list[str]) -> None:
    """관심 종목·섹터 이름을 고유명사로 등록(이미 불러온 Kiwi 에도)."""
    new = {w.strip() for w in words if w and len(w.strip()) >= 2 and " " not in w.strip()} - _USER_WORDS
    if not new:
        return
    _USER_WORDS.update(new)
    with _KIWI_LOCK:
        if _KIWI is not None:
            for w in new:
                _KIWI.add_user_word(w, "NNP", 0)


def tokens(text: str) -> list[str]:
    """검색용 토큰: 조사·어미·기호를 뺀 형태소(소문자)."""
    text = (text or "").strip()
    if not text:
        return []
    out = []
    for t in kiwi().tokenize(text[:4000]):
        if t.tag.startswith(KEEP_TAGS) or t.tag in KEEP_TAGS:
            f = t.form.lower()
            if f and f not in STOP and not (len(f) == 1 and t.tag in ("VV", "VA")):
                out.append(f)
    return out


def nouns(text: str, compound: bool = False) -> list[str]:
    """화제어 후보: 두 글자 이상 일반·고유명사, 영문.
    compound=True 면 띄어 쓰지 않고 붙은 명사를 한 낱말로 잇는다('전력기기' 가 '전력'·'기기' 로 갈라지지 않게)."""
    toks = kiwi().tokenize((text or "")[:4000])
    if not compound:
        return [t.form for t in toks if t.tag in ("NNG", "NNP", "SL") and len(t.form) >= 2 and t.form not in STOP]
    out: list[str] = []
    run: list = []

    def flush():
        if run:
            form = "".join(t.form for t in run)
            if len(form) >= 2 and form not in STOP:
                out.append(form)
            run.clear()

    for t in toks:
        if t.tag in ("NNG", "NNP"):
            if run and run[-1].start + run[-1].len != t.start:
                flush()
            run.append(t)
        else:
            flush()
            if t.tag == "SL" and len(t.form) >= 2 and t.form not in STOP:
                out.append(t.form)
    flush()
    return out


_URL = re.compile(r"https?://\S+|t\.me/\S+|www\.\S+", re.I)
_SPACE = re.compile(r"\s+")


def norm(text: str) -> str:
    """같은 글 판정용: 주소·기호·공백을 지우고 소문자로."""
    t = unicodedata.normalize("NFKC", text or "")
    t = _URL.sub(" ", t)
    t = "".join(ch for ch in t if ch.isalnum() or ch.isspace())
    return _SPACE.sub(" ", t).strip().lower()


def norm_hash(text: str) -> str | None:
    n = norm(text).replace(" ", "")
    if len(n) < 30:
        return None
    return hashlib.sha1(n[:600].encode("utf-8")).hexdigest()[:20]


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


# 잡담·광고: 화면에 올리지 않는다(저장은 한다, 수 세기에는 들어간다). messages.junk: 0 = 글, 1 = 광고·빈 글, 2 = 잡담·인사
# 판정 규칙이 바뀌면 JUNK_RULES 를 올린다: 저장된 글을 새 규칙으로 다시 판정한다(maintenance.apply_rule_versions).
JUNK_RULES = 4
JUNK_NO, JUNK_AD, JUNK_CHAT = 0, 1, 2
JUNK_EMPTY = JUNK_AD
# 광고: 낱말 하나('광고', '리딩방')가 아니라 광고·모집의 꼴로 찾는다(기사 속 '광고 매출', '리딩방 단속'은 글이다)
_AD = re.compile(
    r"^\s*[\[(【]?\s*(광고|ad|협찬|pr|홍보)\s*[\])】:)]|광고\s*(문의|받|환영)|협찬\s*(문의|받|환영)|제휴\s*문의|"
    r"리딩방\s*(입장|무료|가입|모집|문의|오픈|링크|안내)|(무료|유료|vip|프리미엄)\s*리딩|vip\s*(방|채널)|(유료|프리미엄)\s*(방|채널)|"
    r"무료\s*(체험|입장|상담|공개|추천|종목|공유)|종목\s*(무료|받|공개\s*예정)|급등주\s*(무료|공개)|수익\s*(인증|냈어|보장)|"
    r"수익률\s*[\d.,]*\s*%?\s*보장|원금\s*보장\s*(해|드|합)|t\.me/\+|joinchat|bit\.ly|open\.kakao|오픈\s*채팅|입장\s*(링크|문의)|"
    r"가입\s*(문의|링크|시)|레퍼럴|추천인|(추천|초대)\s*코드|카톡\s*(문의|id|아이디)|텔레\s*문의|문의\s*(는\s*)?(dm|@)|\bdm\b|"
    r"적중|선착순\s*(\d+\s*명|할인|모집|신청|마감)|이벤트\s*참여|구독.{0,6}좋아요|알림\s*설정|"
    # 유료 강의·멤버십 판매(U-A): '원데이 LIVE 특강', '20만 P ➡️ 15만 P (25% 할인)', '패키지 바로가기'
    r"원데이\s*(live|라이브)?\s*특강|(live|라이브|온라인|오프라인)\s*특강|특강\s*(신청|모집|안내|오픈|접수)|수강\s*(신청|생|료|권)|"
    r"강의\s*(신청|모집|오픈|바로가기|할인)|(패키지|멤버십|구독권)\s*(바로가기|구매|신청|할인)|\d+\s*만?\s*p\s*[➡→>]|"
    r"[(\[]\s*\d+\s*%\s*할인\s*[)\]]|얼리\s*버드|조기\s*마감|"
    # 공시·정부 채널에 끼운 판매 글(R3): '[피셔맨 무료 LIVE]', '로보어드바이저 평생 50% 할인', 'HTS보다 빠른 뉴스채널'
    r"무료\s*(live|라이브|생방송|웨비나)|평생\s*\d+\s*%\s*할인|구독\s*시\s*[^\n]{0,12}할인|보다\s*빠른\s*(뉴스|공시)\s*채널", re.I)
# 광고를 다룬 기사(단속·규제·실적)는 광고로 보지 않는다
_AD_NEWS = re.compile(r"단속|금감원|금융위|금융당국|규제|피해|적발|수사|기소|검찰|경찰|매출|실적|영업이익|목표가|점검|제재")
# 짧아도 소식인 글: 숫자가 있거나 아래 낱말·[머리표]가 있으면 남긴다
_NEWSY = re.compile(r"속보|단독|공시|발표|결정|체결|계약|수주|동결|인하|인상|확정|휴장|개장|폐장|마감|상장|합병|인수|파업|부도|"
                    r"거래정지|급등|급락|폭락|폭등|돌파|하회|상회|최고|최저|흑자|적자|순매수|순매도|금리|환율|실적|유증|배당|"
                    r"사이드카|서킷\s*브레이커|상한가|하한가|신고가|신저가|(?<![a-z])vi(?![a-z])|발동|선임|취임|사임|임명|대표|[\[【]", re.I)
_CHAT = re.compile(r"^(좋은\s*(아침|하루|저녁|밤)|굿모닝|굿밤|오늘도|모두\s*(성투|화이팅|파이팅)|성투\s*하세요|수고\s*(하셨|많으셨)|"
                   r"감사합니다|주말\s*잘|즐거운\s*주말|[ㅋㅎㅠㅜㄷ]{2,})", re.I)


def junk_kind(text: str) -> int:
    t = (text or "").strip()
    n = norm(t)
    sq = n.replace(" ", "")
    if not sq:
        return JUNK_AD
    has_num = any(ch.isdigit() for ch in sq)
    newsy = bool(_NEWSY.search(t))
    if _AD.search(t) and not _AD_NEWS.search(t):
        return JUNK_AD
    # 기사 주소가 붙은 짧은 제목('증안펀드, 삼성자산운용이 맡는다 https://…')은 주소를 지우기 전 길이로 본다
    linked = bool(_URL.search(t)) and len(sq) >= 6
    if len(sq) < 15 and not has_num and not newsy and not linked:
        return JUNK_CHAT
    if _CHAT.search(n) and len(n) < 80 and not has_num and not newsy:
        return JUNK_CHAT
    return JUNK_NO


def is_junk(text: str) -> bool:
    return junk_kind(text) != JUNK_NO


# 한 줄 감상(F2): 잡글은 아니지만 소식도 아닌 짧은 글. 브리핑 화제·과거 후보에서 빼고, 대화 근거에서는 뒤로 미룬다.
# '숫자가 있으면 소식'이 아니다: '중2222' 같은 반복 숫자는 숫자로 보지 않고, 말 끝이 감상·권유(됩니다·네요·ㅋ·?·...)면 숫자가 있어도 감상이다.
_REPEAT_DIGITS = re.compile(r"(\d)\1{2,}")
_FEEL_END = re.compile(r"(됩니다|하세요|세요|군요|겠네|이네|하네|요|죠|봄|겠쥬|[ㅋㅎㅠㅜ]+|\?+|!+|\.{2,}|~+)[\s\W]*$")
_LAUGH = re.compile(r"[ㅋㅎ]{2,}|[ㅠㅜ]{2,}")
_NEWS_MARK = re.compile(r"속보|단독|공시|[\[【]")
_OPEN_END = re.compile(r"(?:[하되있없섭좋싶같않했겠았었]고|는데|지만|어서|해서|니까|라서|인데)[\s,]*$")


def chatter(body: str) -> bool:
    """한 줄 감상인가: 잡글, 또는 주소 없는 짧은 글(80자 미만) 가운데 숫자가 없거나('하이닉스 쉴 준비 중2222' 의 반복 숫자는 숫자가 아니다)
    말 끝이 감상·권유이거나 ㅋㅋ·ㅠㅠ가 든 글(160자 미만, 속보·공시·[머리표] 없음)."""
    b = (body or "").strip()
    if junk_kind(b) != JUNK_NO:
        return True
    if _URL.search(b):
        return False
    if len(b) < 80 and not re.search(r"\d", _REPEAT_DIGITS.sub("", b)):
        return True
    if len(b) < 160 and bool(_FEEL_END.search(b) or _LAUGH.search(b)) and not _NEWS_MARK.search(b):
        return True
    # 첫 줄이 감상·이어지는 말('…어마어마하네요', '…밀었긴 했어서...', '…숏쟁이도 무섭고')로 끝나는 300자 미만 글(R3)
    head = next((ln.strip() for ln in b.splitlines() if ln.strip()), "")
    return len(b) < 300 and bool(_FEEL_END.search(head) or _OPEN_END.search(head)) and not _NEWS_MARK.search(head)


def feeling(body: str) -> bool:
    """잡글이거나 말투가 감상인가: ㅋㅋ·ㅠㅠ, 글이나 첫 줄의 말끝이 감상·권유·이어지는 말('~네요', '~죠', '?', '...', '~무섭고').
    chatter 의 '주소·숫자 없는 짧은 글' 조건은 보지 않는다(짧은 미확인 전언 '~ 협상 중이라고 함.' 은 감상이 아니다)."""
    b = (body or "").strip()
    if junk_kind(b) != JUNK_NO or _LAUGH.search(b):
        return True
    head = next((ln.strip() for ln in b.splitlines() if ln.strip()), "")
    return bool(_FEEL_END.search(b) or _FEEL_END.search(head) or _OPEN_END.search(head) or _OPEN_END.search(b))


_LIST = re.compile(r"[\w&]+(?:\s?[·ㆍ]\s?[\w&]+)+")


def list_only(title: str, keys: list[str]) -> bool:
    """제목의 열쇠 낱말이 모두 다른 말과의 'A·B' 나열 속에만 있는가('반도체·신약', '반도체·AI·석유'). 열쇠끼리의 나열('D램·낸드')은 주제다.
    브리핑 섹터 칸과 대화 검색이 같이 쓴다."""
    t = (title or "").lower()
    ks = [k for k in keys if len(k) >= 2]
    if not any(k in t for k in ks):
        return False
    rest = t
    for m in _LIST.finditer(t):
        parts = re.split(r"\s?[·ㆍ]\s?", m.group(0))
        if any(not any(k in p for k in ks) for p in parts):
            rest = rest.replace(m.group(0), " ")
    return not any(k in rest for k in ks)


def esc(s: str | None) -> str:
    """프롬프트의 글·속성값: 꺾쇠와 큰따옴표를 비슷한 글자로 바꿔 태그·속성을 깨지 못하게 한다(브리핑·대화가 같이 쓴다)."""
    return (s or "").replace("<", "‹").replace(">", "›").replace('"', "″")


_STAMP_LINE = re.compile(r"^(?:20\d\d[.\-/]\s?\d{1,2}[.\-/]\s?\d{1,2}\.?(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?|\d{1,2}:\d{2}(?::\d{2})?)$")
_TAG_HEAD = re.compile(r"^\s*[\[【]([^\]】]{1,30})[\]】]\s*")
_BYLINE = re.compile(r"^\W*[\[【][^\]】\n]{0,30}(?:증권|리서치|전략|경제\s?분석|채권|애널리스트)[^\]】\n]{0,20}[\]】]?\W*$")
# 리서치 글의 꼴 머리('▶ Issue Comment', 'Daily', 'Weekly'): 다음 줄이 제목이다(G-CORE: 과거 줄·제목이 '▶ Issue Comment' 로 보이던 것)
_FORM_HEAD = re.compile(r"^\W*(?:issue\s*comment|comment|daily|weekly|monthly|brief|industry\s*brief|morning\s*(?:brief|note|letter)|"
                        r"newsletter|news\s*letter|마감\s*시황|장\s*전\s*시황|모닝\s*브리프)\W*$|"
                        r"^\W*안녕하세요[\s,.!]*[^\n]{0,30}?(?:입니다|드립니다)[.!\s]*$", re.I)
_FIRM_LINE = re.compile(r"^기업\s*명\s*[:：]\s*([^(\n]+?)\s*(?:\(|[A-Z]?\d{6}|$)")
_REPORT_NAME = re.compile(r"^\s*(?:보고서\s*명|공시\s*명)\s*[:：]\s*(.+?)\s*$", re.M)
# 공시 알리미 꼴의 회사 줄('발행자 : 테크윙'): 첫 줄이 보고서 이름뿐이면 회사 이름을 앞에 붙인다(H-CORE)
_ISSUER_LINE = re.compile(r"^\s*발행자\s*[:：]\s*([^\n(]+?)\s*$", re.M)
_DART = re.compile(r"dart\.fss\.or\.kr|kind\.krx\.co\.kr", re.I)
# 거래소 공시('발행자 : 코스닥시장본부' + '종목 : 한빛전자(000000)')는 종목 줄이 그 글의 회사다
_STOCK_LINE = re.compile(r"^\s*종목\s*[:：]\s*([^\n(]+?)\s*(?:\(\s*[A-Z]?\d{6}\s*\))?\s*$", re.M)
# 줄 끝의 날짜('… 금리의 중요성 2026.11.30(월)', '데이터 경제脈_2026.11.30(월)', '전략공감2.0] 2026.12.3. (목)')
_TAIL_DATE = re.compile(r"[\s_,]*(?:20\d\d[.\-/]\s?\d{1,2}[.\-/]\s?\d{1,2}\.?\s*(?:\(\s*[월화수목금토일]\s*\))?|"
                        r"\d{1,2}[.\-/]\d{1,2}\s*\(\s*[월화수목금토일]\s*\))\s*$")
# 연재물 머리 줄: 날짜를 떼면 연재 이름만 남는 줄('데이터 경제脈', 'Q-ETF Weekly', 'MERITZ Strategy Daily 전략공감2.0'), 업종 의견 머리('전기전자/Overweight')
_SERIES = re.compile(r"daily|weekly|monthly|strategy|전략\s?공감|경제\s?脈|real\s?china|q-?etf|데일리|위클리|먼슬리|"
                     r"^[\w·/&\s]{1,20}/\s?(?:overweight|neutral|underweight|비중\s?확대|중립|비중\s?축소)$", re.I)
# 기사 제목 끝의 꼭지 꼬리표('[분석+]', '[종목+]', '[Fed 워치]', '[박신영의 개장전 요것만]'). 닫는 괄호가 잘린 것('[종목+')도
_TAIL_TAG = re.compile(r"\s*[\[【][^\]】\n]{1,20}(?:[\]】]|$)\s*$")
# 채널 말 한 줄 뒤에 기사 제목 + 주소('전자랑 닉스 빼면..' / '올해 증시방어 구원투수는 기타법인…' / https://…): 기사 제목이 제목감
_TALK_LINE = re.compile(r"(?:\.{2,}|…|요|죠|[ㅋㅎㅠㅜ]+|[!?]{2,})\s*$")


def _series_head(s: str) -> bool:
    """날짜만 있거나, 날짜를 떼면 연재 이름만 남는 줄(제목이 아니다)."""
    rest = _TAIL_DATE.sub("", s).strip(" -_·")
    if not rest:
        return bool(_TAIL_DATE.search(s))
    return ":" not in rest and "：" not in rest and len(rest) <= 30 and bool(_SERIES.search(rest))


_CUT_AT = (" ", ",", "·", "ㆍ", "…", "/", "|")


def clip(s: str, n: int) -> str:
    """n 자 넘으면 낱말 경계(띄어쓰기·쉼표·가운뎃점)에서 자르고 '…'. 경계가 앞쪽 60% 안에만 있으면 글자에서 자른다.
    끝에 쉼표·가운뎃점이 매달리지 않게 한다(G-CORE: 'SK하이닉스, 낸드 최' 처럼 낱말 중간·쉼표 뒤에서 끊기던 제목)."""
    if len(s) <= n:
        return s
    cut = s[:n]
    at = max(cut.rfind(c) for c in _CUT_AT)
    if at >= int(n * 0.6) and not s[n:n + 1].isspace():
        cut = cut[:at]
    return cut.rstrip(" ,·ㆍ…:;-—/|") + "…"


def first_line(text: str, n: int = 60, screen: bool = False) -> str:
    """제목감 첫 줄. 머리 꼬리표 '[한빛전자] 단일판매…' 는 '한빛전자 단일판매…' 로.
    screen: 화면 제목이면 끝의 꼭지 꼬리표('[종목+]', '[테크로그]')를 뗀다. 판정·검색에는 남긴다
    ('[Fed 워치]' 의 Fed, '[뉴욕증시 브리핑]' 의 뉴욕증시가 이름표·검색·과거 줄의 낱말이다)."""
    lines = (text or "").splitlines()
    seen = False   # 제목감 줄을 하나라도 지나갔나(채널 말 한 줄은 맨 앞일 때만 건너뛴다)
    for i, ln in enumerate(lines):
        more = any(x.strip() for x in lines[i + 1:])
        if (_BYLINE.match(ln) or _FORM_HEAD.match(ln)) and more:
            continue  # 리서치 글의 머리 줄('📮 [메리츠증권 투자전략팀]', '[주식전략]', '▶ Issue Comment')은 제목이 아니다(R3, G-CORE)
        s = _TAG_HEAD.sub(r"\1 ", _URL.sub("", ln))
        tail = _TAIL_TAG.sub("", s) if screen else s
        s = (tail if len(tail.strip()) >= 8 else s).strip(" -•·*#[]【】")   # 끝의 꼭지 꼬리표('[종목+]', '[Fed 워치]')는 뗀다
        if _STAMP_LINE.match(s):
            continue  # 공시 봇 글의 첫 줄 시각('2026.12.04 10:24:35')은 제목감이 아니다
        if len(s) < 4:
            continue
        if more and _series_head(_TAG_HEAD.sub(r"\1 ", ln.strip(" 📮•·*#")).strip()) and _title_after(lines, i):
            continue  # 연재물 머리('2026.11.30(월)', '데이터 경제脈_2026.11.30(월)', '[전기전자/Overweight]')는 제목이 아니다(H-CORE)
        if not seen and _TALK_LINE.search(s) and _headline_after(lines, i):
            seen = True
            continue  # '전자랑 닉스 빼면..' 뒤의 기사 제목을 쓴다(H-CORE)
        seen = True
        firm = _FIRM_LINE.match(s)
        report = _REPORT_NAME.search(text) if firm else None
        if firm and report:  # '기업명: 한빛전자(시가총액: …) A000000' + '보고서명: 단일판매…' → '한빛전자 단일판매…'(R3)
            s = f"{firm.group(1).strip()} {report.group(1).strip()}"
        else:
            issuer = (_STOCK_LINE.search(text) or _ISSUER_LINE.search(text)) if _DART.search(text) else None
            if issuer and issuer.group(1).strip() not in s and not _ISSUER_LINE.match(ln) and not _STOCK_LINE.match(ln):
                s = f"{issuer.group(1).strip()} {s}"   # '단일판매ㆍ공급계약체결(자율공시)' + '발행자 : 테크윙' → '테크윙 단일판매…'
        s = _TAIL_DATE.sub("", s).strip() if len(_TAIL_DATE.sub("", s).strip()) >= 4 else s   # 끝에 매단 날짜는 뗀다
        return clip(s, n)
    return (text or "").strip()[:n]


# 주소 앞의 이름표 줄('보고서링크: https://…', '(Report) https://…'): 주소를 떼면 남는 말이 제목이 아니다
_LINK_LABEL = re.compile(r"^[\(\[<]?\s*(?:report|link|pdf|보고서\s?링크|링크|원문|자료|전문|바로\s?가기)\s*[\)\]>]?\s*[:：]?\s*$", re.I)


def _title_after(lines: list[str], i: int) -> bool:
    """i 줄 뒤(날짜·연재 이름 줄은 건너)의 첫 글줄이 제목감인가(연재 머리를 건너뛰어도 되는가). 주소 이름표('보고서링크:')면 아니다
    ('Meritz Weekly Talk/F&Big Data' 뒤가 '2026.11.30(월)'·'보고서링크:' 면 연재 이름이 제목이다)."""
    for x in lines[i + 1:]:
        s = _TAG_HEAD.sub(r"\1 ", _URL.sub("", x)).strip(" -•·*#[]【】📮")
        if not s or _STAMP_LINE.match(s) or _series_head(s):
            continue
        return len(s) >= 6 and not _LINK_LABEL.match(s)
    return False


def _headline_after(lines: list[str], i: int) -> bool:
    """i 줄 다음의 첫 글줄이 기사 제목인가: 그 줄 바로 뒤(빈 줄 건너)에 주소가 있다."""
    rest = [x.strip() for x in lines[i + 1:] if x.strip()]
    if len(rest) < 2 or _URL.fullmatch(rest[0]) or _URL.match(rest[0]):
        return False
    return bool(_URL.match(rest[1]))


# ── 숫자 대조 (R3 지적 4, I5: 단위·부호·날짜) ──
# 금액: '1조 2,000억', '1조2천억', '1.8천억', '1천8백억', '1만 5천 원', '$5.2' 를 같은 값으로 읽는다.
_MAJOR = {"조": 1e12, "억": 1e8, "만": 1e4}
_MINOR = {"천": 1e3, "백": 1e2, "십": 1e1}
_MAJOR_RANK = {"조": 3, "억": 2, "만": 1}
_UNITS = r"%p|%|퍼센트|bp|원|달러|엔|위안|유로|거래일|개월|주|배|척|건|개|명|대|톤|위|년|월|일|분기"
NUM_RE = re.compile(
    r"(?P<sign>[+\-−▲▼△▽])?\s?(?P<cur>\$|US\$)?\s?(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s?"
    r"(?P<minor>천|백|십)?\s?(?P<major>조|억|만)?\s?(?P<unit>" + _UNITS + r")?")
_DATE_RE = re.compile(r"(?<!\d)(?:(?P<y>20\d{2})[-./]\s?(?P<m1>\d{1,2})[-./]\s?(?P<d1>\d{1,2})|(?P<m2>\d{1,2})/(?P<d2>\d{1,2})(?![\d/])|"
                      r"(?P<m3>\d{1,2})월\s?(?P<d3>\d{1,2})일|(?P<d4>\d{1,2})일\s?\(\s?(?:현지\s?)?시간\s?\))")
_TIME_RE = re.compile(r"(?<!\d)(?P<h>[01]?\d|2[0-3])(?::(?P<mi>[0-5]\d)|시\s?(?P<mi2>[0-5]?\d)분)")
_UP = re.compile(r"^.{0,6}?(상승|증가|인상|올라|올랐|늘어|늘었|늘|확대|급등|반등|상회|흑자\s*전환|개선|올린|높)")
_DOWN = re.compile(r"^.{0,6}?(하락|감소|인하|내려|내렸|줄어|줄었|줄|축소|급락|하회|적자\s*전환|악화|내린|낮)")
_SKIP_UNITS = {"년", "월", "일", "분기", "위"}


def _num(raw: str) -> float | None:
    try:
        return float(raw.replace(",", ""))
    except ValueError:
        return None


def dates(text: str, ref: list[tuple[int, int]] | None = None) -> list[tuple[int, int]]:
    """글 속 날짜(월, 일): 2026-12-18, 2026.12.18, 12/18, 12월 18일.
    ref(글이 올라온 날들의 (월, 일))를 주면 달 없이 쓴 '2일(현지시간)'도 읽는다: 달은 올라온 날의 달(그날보다 이틀 넘게 뒤의 날이면 전달)."""
    out = []
    for m in _DATE_RE.finditer(unicodedata.normalize("NFKC", text or "")):
        if m.group("d4"):
            d_i = int(m.group("d4"))
            for rm, rd in ref or []:
                mo_i = rm if d_i <= rd + 1 else (rm - 2) % 12 + 1
                if 1 <= d_i <= 31 and (mo_i, d_i) not in out:
                    out.append((mo_i, d_i))
            continue
        mo = m.group("m1") or m.group("m2") or m.group("m3")
        d = m.group("d1") or m.group("d2") or m.group("d3")
        mo_i, d_i = int(mo), int(d)
        if 1 <= mo_i <= 12 and 1 <= d_i <= 31:
            out.append((mo_i, d_i))
    return out


def times(text: str) -> list[tuple[int, int]]:
    out = []
    for m in _TIME_RE.finditer(unicodedata.normalize("NFKC", text or "")):
        out.append((int(m.group("h")), int(m.group("mi") or m.group("mi2") or 0)))
    return out


def _strip_dates_times(t: str) -> str:
    t = _DATE_RE.sub(lambda m: " " * len(m.group(0)), t)
    return _TIME_RE.sub(lambda m: " " * len(m.group(0)), t)


def numbers(text: str) -> list[tuple[str, float, str]]:
    """글에서 숫자 뽑기 → [(원문 표현, 값, 단위)]. 이어진 큰 단위(1조 2,000억)·작은 단위(1천8백억)는 한 값으로."""
    return [(e, v, u) for e, v, u, *_ in _numbers(text)]


# 숫자 바로 앞의 낱말(무엇의 숫자인가): '영업이익 1,870억', 'CPI 예상 2.9%(전월 3.0%)'
_LABEL = re.compile(r"([가-힣A-Za-z]{2,})\s*[(:]?\s*$")


def _label(t: str, start: int) -> str | None:
    m = _LABEL.search(t[max(0, start - 14):start])
    return m.group(1).lower() if m else None


def _numbers(text: str) -> list[tuple[str, float, str, str | None, str | None]]:
    t = _strip_dates_times(unicodedata.normalize("NFKC", text or ""))
    ms = [m for m in NUM_RE.finditer(t)]
    out: list[tuple[str, float, str, str | None]] = []
    i = 0
    while i < len(ms):
        m = ms[i]
        v = _num(m.group("num"))
        if v is None:
            i += 1
            continue
        total, section = 0.0, 0.0
        has_big = False
        last_rank = 99
        j = i
        expr_end = m.end()
        unit = m.group("unit") or ""
        while True:
            cur = ms[j]
            cv = _num(cur.group("num")) or 0.0
            minor, major = cur.group("minor"), cur.group("major")
            if minor:
                section += cv * _MINOR[minor]
                has_big = True
            else:
                section += cv
            if major:
                total += section * _MAJOR[major]
                section = 0.0
                last_rank = _MAJOR_RANK[major]
                has_big = True
            unit = cur.group("unit") or unit
            expr_end = cur.end()
            nxt = ms[j + 1] if j + 1 < len(ms) else None
            # 다음 조각이 같은 금액의 뒷부분인가(1조 2,000억 / 1천 8백억 / 1만 5천 원)
            if (nxt is not None and (major or minor) and not cur.group("unit") and nxt.start() - cur.end() <= 1
                    and not nxt.group("sign") and not nxt.group("cur")
                    and (nxt.group("major") is None or _MAJOR_RANK[nxt.group("major")] < last_rank)
                    and (nxt.group("minor") or nxt.group("major") or nxt.group("unit"))):
                j += 1
                continue
            break
        total += section
        expr = t[m.start():expr_end].strip()
        if m.group("cur"):
            unit = "달러"
        if unit == "퍼센트":
            unit = "%"
        if unit == "bp":
            total, unit = total / 100, "%p"   # 25bp = 0.25%p
        direction = None
        sign = m.group("sign")
        if sign in ("+", "▲", "△"):
            direction = "up"
        elif sign in ("-", "−", "▼", "▽"):
            direction = "down"
        after = t[expr_end:expr_end + 12]
        if _UP.match(after):
            direction = direction or "up"
        elif _DOWN.match(after):
            direction = direction or "down"
        # 연도·월·일·분기·순위와 단위 없는 한 자리 수는 대조하지 않는다(문맥 숫자)
        if not (unit in _SKIP_UNITS or (not has_big and not unit and total < 10)):
            out.append((expr, total, unit, direction, _label(t, m.start())))
        i = j + 1
    return out


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= max(1e-9, abs(b) * 1e-6)


def check_numbers(summary: str, sources: list[str], doc_dates: list[tuple[int, int]] | None = None) -> list[dict]:
    """요약 속 숫자·날짜·시각이 근거 원문에 있는지. 없으면 [{value, source}] (source: 원문의 가까운 표현, 없으면 None).
    - 단위가 둘 다 있으면 같아야 한다(%p ≠ %, 달러 ≠ 원). bp 는 %p 로 바꿔 비교한다.
    - 같은 값인데 원문과 방향(+/−, 상승/하락)이 반대면 표시한다.
    - 같은 값이 원문에 있어도, 요약에서 그 숫자 앞 낱말(영업이익·예상·전월 …)이 원문에서는 다른 숫자 앞에만 있으면 표시한다
      (같은 글 안의 다른 숫자로 바꿔 쓴 경우: 'CPI 예상 2.9%(전월 3.0%)' → 'CPI 예상 3.0%').
    - 날짜는 (월, 일)로 비교한다. doc_dates: 근거 글이 올라온 날(그 앞뒤 하루도 받는다 — '어제·내일'을 날짜로 바꾼 경우)."""
    src = [n for s in sources for n in _numbers(s)]
    bad: list[dict] = []
    for expr, v, unit, direction, label in _numbers(summary):
        same = [n for n in src if _same(v, n[1]) and (unit == n[2] or not unit or not n[2])]
        if same:
            if direction and all(n[3] and n[3] != direction for n in same):
                near = same[0]
                bad.append({"value": expr, "source": near[0]})
            elif label and all(n[4] != label for n in same):
                other = next((n for n in src if n[4] == label and not _same(v, n[1]) and (n[2] == unit or not unit or not n[2])), None)
                if other is not None:
                    bad.append({"value": expr, "source": other[0]})
            continue
        near = next((n[0] for n in src if _same(v, n[1])), None) or next((n[0] for n in src if n[2] == unit and unit), None)
        bad.append({"value": expr, "source": near})
    src_dates = {d for s in sources for d in dates(s, doc_dates)}
    for mo, d in doc_dates or []:
        src_dates |= {(mo, d), (mo, d - 1), (mo, d + 1)}
    for mo, d in dates(summary):
        if (mo, d) not in src_dates:
            near = sorted(dates(" ".join(sources), doc_dates), key=lambda x: abs(x[0] * 31 + x[1] - mo * 31 - d))
            bad.append({"value": f"{mo:02d}/{d:02d}", "source": f"{near[0][0]:02d}/{near[0][1]:02d}" if near else None})
    src_times = {t for s in sources for t in times(s)}
    for h, mi in times(summary):
        if src_times and (h, mi) not in src_times:
            bad.append({"value": f"{h:02d}:{mi:02d}", "source": None})
    return bad
