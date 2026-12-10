"""저장소 검색(RAG 의 R).

갈래 셋을 RRF 로 합친다: FTS5(Kiwi 형태소, bm25) + 이름표(종목·섹터) + 출처(정부 발표·공시를 묻는 질문일 때).
벡터 검색을 붙일 때는 `vector_hits()` 를 채우면 된다(`search()` 의 갈래 목록에 이미 들어 있고, 합치는 방식은 그대로).
합친 뒤 조금 다시 줄 세운다(rerank): 제목(첫 줄)에 질문 낱말이 든 글을 앞으로, 행사 알림은 뒤로, 최근 글을 조금 앞으로.
질문 낱말(query_terms):
- 질문 꼬리말(뭐·왜·정리·소식·기사 …)은 뺀다.
- 붙여 쓰기·띄어 쓰기 차이: Kiwi 는 같은 말을 글마다 다르게 나눈다('다올투자증권' 한 토큰 ↔ '다올 투자 증권').
  질문의 다른 분석 몇 개와 붙은 명사 덩어리를 함께 찾는다.
- 한글·영문 표기('낸드' ↔ 'nand', '오픈AI' ↔ 'openai')와 종목 별칭('하닉' ↔ 'sk하이닉스')을 함께 찾는다.
- 관심 종목 이름은 형태소 사전에 고유명사로 넣은 뒤 나눈다. 앱을 켜고 수집·브리핑 전에 묻는 질문도 'SK하이닉스' 가
  'sk'·'하이닉스' 로 갈라져 'SK온' 글을 끌어오지 않게(G-CORE).
검색 대상: 지금 읽는 채널의 글, 잡담·광고 제외, 같은 묶음은 대표 한 건.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone

from . import tagging, text
from .store import Store, parse_iso

RRF_K = 60
FTS_LIMIT = 40
BRANCH_LIMIT = 30
TITLE_BONUS = 0.6        # 제목 낱말이 질문 낱말을 모두 덮으면 ×1.6
EVENT_PENALTY = 0.75     # 행사 알림(세미나·포럼 …): 행사를 묻지 않으면
RECENT_BONUS = 0.15      # 갓 올라온 글 ×1.15, 사흘 지나면 거의 1
RECENT_HOURS = 72.0

# 질문 꼬리말: 검색어가 아니다
ASK_STOP = {"뭐", "무엇", "무슨", "어떻", "어떤", "어때", "얼마", "얼마나", "언제", "어디", "누구", "누가", "왜", "정리", "요약", "소식",
            "내용", "관련", "기사", "얘기", "이야기", "알리", "알려주", "주", "해주", "말", "거", "궁금", "설명", "이유", "섹터", "업종",
            "자세히", "좀", "다시", "하", "있", "되", "나오", "오늘", "어제", "금일", "전일", "이번", "지난",
            # H-CORE: '요즘'(감상 글 '…감사한 요즘입니다'가 1위), '이렇게 빠졌어'의 '이렇'
            "요즘", "요새", "최근", "이렇", "그렇"}
# 같은 것을 가리키는 표기(소문자, 공백 없음). 종목 별칭은 tagging.STOCK_ALIASES 를 함께 쓴다
SPELLINGS: list[tuple[str, ...]] = [
    ("낸드", "nand"), ("디램", "d램", "dram"), ("오픈ai", "openai"), ("엔비디아", "nvidia"), ("앤트로픽", "anthropic"),
    ("마이크론", "micron"), ("키옥시아", "kioxia"), ("인텔", "intel"), ("구글", "google"), ("아마존", "amazon"),
    ("마이크로소프트", "microsoft"), ("브로드컴", "broadcom"), ("퀄컴", "qualcomm"), ("비트코인", "btc"), ("이더리움", "eth"),
    ("연준", "fed", "연방준비제도", "fomc", "연방공개시장위원회"), ("oecd", "경제협력개발기구"), ("imf", "국제통화기금"),
    ("gdp", "국내총생산"), ("cpi", "소비자물가지수"), ("wsj", "월스트리트저널"), ("tsmc", "대만반도체"), ("sk온", "skon"),
]
_SPELL: dict[str, set[str]] = {}
for _g in SPELLINGS:
    for _w in _g:
        _SPELL.setdefault(_w, set()).update(x for x in _g if x != _w)
for _name, _al in tagging.STOCK_ALIASES.items():
    for _w in (_name, *_al):
        _SPELL.setdefault(_w, set()).update(x for x in (_name, *_al) if x != _w)
# 질문 말 → 기사 말(H-CORE). 질문은 '늘린대·올릴까·접었대' 로 묻고 기사 제목은 '확대·인상·철회' 로 쓴다.
# 검색어 넓히기와 제목 가산에만 쓴다(브리핑의 같은 사건·과거 줄 판정은 _SPELL 만: 방향 낱말이 겹친다고 같은 사건이 아니다)
ASK_WORDS: list[tuple[str, ...]] = [
    ("인상", "올리"), ("인하", "내리"), ("확대", "늘리", "증액"), ("축소", "줄이", "감액"), ("철회", "취소"), ("공장", "팹", "fab"),
]
# 오르내림 낱말: 제목 가산에만('빠졌어' 를 '하락' 제목이 덮는다). 검색어로 넓히면 그날 '급락' 이 든 아무 글(비트코인·엔비디아)이 섞인다
MOVE_WORDS: list[tuple[str, ...]] = [("하락", "빠지", "떨어지", "급락", "폭락"), ("상승", "오르", "급등")]
# 한 글자 동사(형태소에서 빠진다): '접었대' → 철회
ASK_VERBS = {"접": ("철회",), "뛰": ("상승", "급등"), "사": ("매수",), "팔": ("매도",)}


def _groups(*tables: list[tuple[str, ...]]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {k: set(v) for k, v in _SPELL.items()}
    for table in tables:
        for g in table:
            for w in g:
                out.setdefault(w, set()).update(x for x in g if x != w)
    return out


_ALT = _groups(ASK_WORDS)                 # 검색어
_TITLE_ALT = _groups(ASK_WORDS, MOVE_WORDS)   # 제목 덮기
_MOVES = {w for g in MOVE_WORDS for w in g}

# 출처를 묻는 질문: 정부 발표·보도자료, 공시
_ASK_GOV = re.compile(r"(?:정부|부처|당국|정책)\s?(?:\S{0,3}\s)?(?:발표|대책|보도\s?자료|브리핑)|보도\s?자료|정책\s?브리핑")
_ASK_DISC = re.compile(r"공시")
SOURCE_WORDS = {"정부", "발표", "정책", "부처", "당국", "보도", "자료", "보도자료", "공시", "브리핑", "정책브리핑"}
_GOV_DOC = "(m.body LIKE '%korea.kr%' OR m.body LIKE '%.go.kr%')"
_DISC_DOC = "(m.body LIKE '%dart.fss.or.kr%' OR m.body LIKE '%kind.krx.co.kr%')"
# 행사 알림(세미나·포럼 …): 브리핑 섹터 칸과 같은 낱말
_EVENT = re.compile(r"세미나|포럼|토론회|간담회|심포지엄|컨퍼런스|콘퍼런스|박람회|전시회|시상식|공모전|발대식|출범식|협약식|설명회|개최")
# 까닭을 묻는 질문과 까닭을 말하는 제목(H-CORE: '어제 코스피 왜 이렇게 빠졌어?' 에 '오픈AI 악재에…롤러코스피' 가 10위 밖)
_ASK_CAUSE = re.compile(r"왜|이유|원인|배경|때문")
_CAUSE_TITLE = re.compile(r"(?:악재|호재|우려|여파|충격|쇼크|공포|리스크|보도|탓)\s?(?:에|로|까지|속)|때문|이유는|휘청|겹악재")
CAUSE_BONUS = 1.25


@dataclass
class Hit:
    message_id: int
    score: float


def _quote(t: str) -> str:
    return '"' + t.replace('"', '""') + '"'


# 수 단위('4,820억'의 '억'): 낱말로 찾으면 금액이 든 아무 글이나 제목 가산을 받는다
UNIT_WORDS = {"억", "조", "만", "천", "원"}


def _plain(q: str) -> list[str]:
    """질문 낱말(꼬리말·수 단위 뺀 형태소, 순서 유지)."""
    return [t for t in dict.fromkeys(text.tokens(q)) if t not in ASK_STOP and t not in UNIT_WORDS]


def _verb_terms(q: str) -> list[str]:
    """한 글자 동사 원형('접었대' → '접'): ASK_VERBS 에 있는 것만."""
    return [t.form for t in text.kiwi().tokenize((q or "")[:300]) if t.tag.startswith("VV") and t.form in ASK_VERBS]



def query_terms(q: str) -> list[str]:
    """검색어: 형태소 + Kiwi 의 다른 분석·붙은 명사 덩어리 + 다른 표기."""
    base = _plain(q)
    out = list(base)
    try:
        for toks, _ in text.kiwi().analyze((q or "")[:300], top_n=3):
            for t in toks:
                f = t.form.lower()
                if t.tag in ("NNG", "NNP", "SL", "SH") and len(f) >= 2 and f not in text.STOP and f not in ASK_STOP:
                    out.append(f)
                elif t.tag.startswith("VV") and f in ASK_VERBS:
                    out += ASK_VERBS[f]
    except Exception:  # 분석 후보가 없으면 형태소만
        pass
    out += [w.lower() for w in text.nouns(q, compound=True) if len(w) >= 3 and w.lower() not in ASK_STOP]
    for t in list(out):
        for w in sorted(_ALT.get(t, ())):
            out.append(w)
            parts = text.tokens(w)
            if len(parts) > 1:  # 글에서 '소비자 물가 지수'로 나뉘어 색인된 표기는 붙은 구문으로도
                out.append(" ".join(parts))
    return list(dict.fromkeys(out))[:24]


def _fts_query(q: str, terms: list[str] | None = None) -> str | None:
    toks = terms if terms is not None else list(dict.fromkeys(text.tokens(q)))[:12]
    if not toks:
        return None
    # 각 토큰을 문구로 감싸 FTS 문법 문자(" * - : 등)를 무력화한다
    return " OR ".join(_quote(t) for t in toks)


def _filters(before: str | None, after: str | None, exclude: set[int] | None) -> tuple[str, list]:
    sql, args = "", []
    if before:
        sql += " AND m.date < ?"
        args.append(before)
    if after:
        sql += " AND m.date >= ?"
        args.append(after)
    if exclude:
        sql += f" AND m.id NOT IN ({','.join('?' * len(exclude))})"
        args.extend(exclude)
    return sql, args


def fts_hits(store: Store, q: str, *, limit: int = 30, before: str | None = None, after: str | None = None,
             exclude: set[int] | None = None, terms: list[str] | None = None, where: str = "") -> list[Hit]:
    """낱말 검색(bm25). terms 를 주면 그 낱말들로, where 를 주면 그 조건(m 별칭)의 글 안에서만."""
    fq = _fts_query(q, terms)
    if not fq:
        return []
    f, args = _filters(before, after, exclude)
    rows = store.q(f"""SELECT m.id, bm25(messages_fts) AS s FROM messages_fts JOIN messages m ON m.id = messages_fts.rowid
                       JOIN channels c ON c.id = m.channel_id
                       WHERE messages_fts MATCH ? AND c.selected = 1 AND m.junk = 0 {where} {f}
                       ORDER BY s LIMIT ?""", (fq, *args, limit))
    return [Hit(r["id"], -float(r["s"])) for r in rows]


def entity_hits(store: Store, entity_ids: list[int], *, limit: int = 30, before: str | None = None,
                after: str | None = None, exclude: set[int] | None = None, rest: list[str] | None = None) -> list[Hit]:
    """이름표 갈래. rest(질문에서 종목·섹터 이름을 뺀 낱말)가 있으면 그 낱말이 든 글을 bm25 순으로 먼저,
    나머지는 이름표 수·최근 순('SK하이닉스 스톡옵션' 이 그날의 다른 SK하이닉스 글에 밀리지 않게)."""
    if not entity_ids:
        return []
    marks = ",".join("?" * len(entity_ids))
    first: list[Hit] = []
    if rest:
        first = fts_hits(store, "", terms=rest, limit=limit, before=before, after=after, exclude=exclude,
                         where=f" AND m.id IN (SELECT message_id FROM message_entities WHERE entity_id IN ({','.join(str(int(i)) for i in entity_ids)}))")
    f, args = _filters(before, after, exclude)
    rows = store.q(f"""SELECT m.id, COUNT(*) AS n, MAX(m.date) AS d FROM message_entities me JOIN messages m ON m.id = me.message_id
                       JOIN channels c ON c.id = m.channel_id
                       WHERE me.entity_id IN ({marks}) AND c.selected = 1 AND m.junk = 0 {f}
                       GROUP BY m.id ORDER BY n DESC, d DESC LIMIT ?""", (*entity_ids, *args, limit))
    seen = {h.message_id for h in first}
    return (first + [Hit(r["id"], float(r["n"])) for r in rows if r["id"] not in seen])[:limit]


def source_hits(store: Store, q: str, *, limit: int = 30, before: str | None = None, after: str | None = None,
                exclude: set[int] | None = None, rest: list[str] | None = None) -> list[Hit]:
    """출처 갈래: '정부 발표'를 물으면 정부 보도자료(korea.kr·go.kr), '공시'를 물으면 공시 원문(DART·KIND).
    다른 낱말이 있으면 그 낱말이 든 글을 먼저, 없으면 최근 순."""
    where = _GOV_DOC if _ASK_GOV.search(q or "") else _DISC_DOC if _ASK_DISC.search(q or "") else None
    if where is None:
        return []
    first = fts_hits(store, "", terms=rest, limit=limit, before=before, after=after, exclude=exclude,
                     where=" AND " + where) if rest else []
    f, args = _filters(before, after, exclude)
    rows = store.q(f"""SELECT m.id FROM messages m JOIN channels c ON c.id = m.channel_id
                       WHERE c.selected = 1 AND m.junk = 0 AND m.body != '' AND {where} {f} ORDER BY m.date DESC LIMIT ?""",
                   (*args, limit))
    seen = {h.message_id for h in first}
    return (first + [Hit(r["id"], 1.0) for r in rows if r["id"] not in seen])[:limit]


def vector_hits(store: Store, q: str, **kw) -> list[Hit]:
    """다음 단계: 임베딩(KURE-v1 또는 multilingual-e5-small) 검색. 지금은 비어 있다."""
    return []


def rrf(*lists: list[Hit], k: int = RRF_K) -> list[Hit]:
    score: dict[int, float] = {}
    for hits in lists:
        for rank, h in enumerate(hits):
            score[h.message_id] = score.get(h.message_id, 0.0) + 1.0 / (k + rank + 1)
    return [Hit(mid, s) for mid, s in sorted(score.items(), key=lambda x: -x[1])]


def rerank(store: Store, hits: list[Hit], q: str, terms: list[str], *, now: datetime | None = None,
           ents: list[dict] | None = None, named: set[str] | None = None) -> list[Hit]:
    """합친 순위를 조금 고친다: 제목(첫 줄)에 질문 낱말이 든 글 ×(1 + 0.6·덮은 몫), 행사 알림 ×0.75(행사를 묻지 않으면),
    최근 글 ×(1 + 0.15·e^(−경과/72시간)). now: 기준 시각(없으면 저장소의 마지막 글 시각).
    ents: 질문에 나온 종목·섹터. 제목에 그 이름표의 열쇠('메모리'·'키옥시아' → 반도체)가 있으면 그 이름을 덮은 것으로 보고,
    섹터 열쇠가 다른 업종과의 'A·B' 나열 속에만 있으면('반도체·신약 실험실') 행사 알림처럼 뒤로."""
    if not hits:
        return []
    ids = [h.message_id for h in hits]
    rows = {r["id"]: r for r in store.q(f"SELECT id, body, date FROM messages WHERE id IN ({','.join('?' * len(ids))})", ids)}
    if now is None:
        top = store.one("SELECT MAX(date) FROM messages")
        now = parse_iso(top[0]) if top and top[0] else datetime.now(timezone.utc)
    want = set(terms)
    core = set(_plain(q)) or want
    core |= {w for t in _verb_terms(q) for w in ASK_VERBS.get(t, ())[:1]}  # '접었대' → 철회
    ask_cause = bool(_ASK_CAUSE.search(q or ""))
    ask_event = bool(_EVENT.search(q or ""))
    ents = ents or []
    named = named or set()
    sectors = [e for e in ents if e.get("kind") == "sector"]
    out = []
    for h in hits:
        r = rows.get(h.message_id)
        if r is None:
            continue
        title = text.first_line(r["body"] or "", 120)
        tt = set(text.tokens(title))
        tt |= {x for t in tt for x in _TITLE_ALT.get(t, ())}
        hit = core & tt
        flat = re.sub(r"\s", "", title.lower())
        hit |= {t for t in core - hit if any(len(w) >= 3 and w in flat for w in _SPELL.get(t, ()))}  # 'CPI' ↔ '소비자물가지수'
        if ents and core & named and tagging.match(title, ents):
            hit |= core & named  # 제목에 이름표 열쇠(별칭·동의어)가 있다
        cover = len(hit) / len(core) if core else 0.0
        if not cover and want & tt:
            cover = 0.5 / len(core) if core else 0.0  # 다른 표기·분석으로만 맞은 낱말
        w = 1.0 + TITLE_BONUS * cover
        # 원인 제목 가산은 물은 대상('비트코인')이 제목에 있을 때만: '급락' 만 맞은 '엔비디아 급락…우려까지 덮쳐' 는 아니다
        if ask_cause and (hit - _MOVES or not core - _MOVES) and _CAUSE_TITLE.search(title):
            w *= CAUSE_BONUS  # '왜 빠졌어': 원인을 말하는 제목('오픈AI 악재에…', '성장정체 우려에 휘청')
        if not ask_event and _EVENT.search(title):
            w *= EVENT_PENALTY
        if sectors and any(text.list_only(title, e["keys"]) for e in sectors):
            w *= EVENT_PENALTY
        d = parse_iso(r["date"])
        if d is not None:
            age_h = max(0.0, (now - d).total_seconds() / 3600)
            w *= 1.0 + RECENT_BONUS * math.exp(-age_h / RECENT_HOURS)
        out.append(Hit(h.message_id, h.score * w))
    out.sort(key=lambda h: -h.score)
    return out


def collapse(store: Store, hits: list[Hit]) -> list[Hit]:
    """같은 묶음(재전송·복붙)은 순위가 가장 높은 한 건만."""
    if not hits:
        return []
    ids = [h.message_id for h in hits]
    cl = {r["id"]: r["cluster_id"] for r in store.q(
        f"SELECT id, cluster_id FROM messages WHERE id IN ({','.join('?' * len(ids))})", ids)}
    seen, out = set(), []
    for h in hits:
        c = cl.get(h.message_id) or -h.message_id
        if c in seen:
            continue
        seen.add(c)
        out.append(h)
    return out


def _entity_words(ents: list[dict]) -> set[str]:
    """종목·섹터 이름과 열쇠가 나뉜 형태소('sk하이닉스', '하닉', '반도체' …)."""
    out: set[str] = set()
    for e in ents:
        for k in [tagging.squash(e["name"]), *e["keys"]]:
            out.add(k.lower())
            out.update(text.tokens(k))
    return out


def search(store: Store, q: str, *, entity_ids: list[int] | None = None, limit: int = 8, before: str | None = None,
           after: str | None = None, exclude: set[int] | None = None, now: datetime | None = None) -> list[Hit]:
    """질문·주제 문장 → 관련 글. 이름표 갈래는 문장에 나온 관심 종목·섹터(또는 넘겨받은 entity_ids)."""
    active = tagging.active_entities(store)
    text.add_words([e["name"] for e in active])  # 앱을 켠 뒤 관심 동기화 전에도 종목 이름이 한 토큰으로
    if entity_ids is None:
        ents = tagging.entities_in(q, active)
        entity_ids = [e["id"] for e in ents]
    else:
        ents = [e for e in active if e["id"] in set(entity_ids)]
    terms = query_terms(q)
    if _ASK_GOV.search(q or "") or _ASK_DISC.search(q or ""):
        terms = [t for t in terms if t not in SOURCE_WORDS]  # '정부 발표'·'공시'는 출처 갈래가 찾는다(낱말로 찾으면 정부 비판 기사가 앞에)
    # 이름: 종목은 이름·별명('삼전닉스'·'200만닉스'). 섹터 열쇠('낸드'·'메모리')는 섹터 이름 없이 물으면('11월 낸드 고정가')
    # 이름보다 좁은 주제라 낱말로 남기고, 이름과 함께면('메모리 반도체 가격') 이름의 꾸밈말로 본다
    stocks = [e for e in ents if e.get("kind") != "sector"]
    have = set(terms)
    names = _entity_words(stocks)
    for e in ents:
        if e.get("kind") == "sector":
            own = _entity_words([{**e, "keys": []}])
            names |= _entity_words([e]) if own & have else own
    names |= {t for t in terms if stocks and tagging.match(t, stocks)}
    named = _entity_words(ents) | names
    rest = [t for t in terms if t not in names]
    kw = dict(before=before, after=after, exclude=exclude)
    # 종목·섹터 이름이 든 질문: 이름 낱말 검색은 이름을 여러 번 쓴 글(세미나·나열)을 이름표 갈래와 겹쳐 두 번 올린다.
    # 이름은 이름표 갈래가 맡고, 낱말 갈래는 나머지 낱말('유상증자')로만.
    # 이름뿐인 질문('반도체 소식 정리해줘')은 이름표 갈래와 제목·최근 순으로 줄 세운다
    lex = rest if entity_ids else terms
    lists = [fts_hits(store, q, terms=lex, limit=FTS_LIMIT, **kw) if lex else [],
             entity_hits(store, entity_ids, limit=BRANCH_LIMIT, rest=rest, **kw),
             source_hits(store, q, limit=BRANCH_LIMIT, rest=rest, **kw),
             vector_hits(store, q, **kw)]
    merged = rrf(*[x for x in lists if x])
    return collapse(store, rerank(store, merged, q, terms, now=now, ents=ents, named=named))[:limit]


def past_items(store: Store, entity_id: int | None, q: str, *, before_run: int, limit: int = 2) -> list[dict]:
    """이전 브리핑 항목: 같은 종목이거나 제목·요약이 겹치는 것(최근 순)."""
    rows = store.q("""SELECT i.id, i.title, i.summary, i.entity_id, r.window_end FROM briefing_items i JOIN runs r ON r.id = i.run_id
                      WHERE i.run_id < ? AND r.status IN ('ready', 'ready_degraded') ORDER BY i.run_id DESC, i.rank LIMIT 200""",
                   (before_run,))
    mine = set(text.tokens(q))
    out = []
    for r in rows:
        same_entity = entity_id is not None and r["entity_id"] == entity_id
        overlap = text.jaccard(mine, set(text.tokens(r["title"] + " " + r["summary"]))) if mine else 0.0
        if same_entity or overlap >= 0.25:
            out.append(dict(r))
        if len(out) >= limit:
            break
    return out
