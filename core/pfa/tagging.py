"""관심 지도(관심 종목, 섹터, 매크로) → entities 행, 글마다 이름표 붙이기.

찾는 법(I5에서 다시 씀):
- 섹터·매크로는 catalog 의 선택지 동의어로 찾는다(2차전지 = 이차전지·배터리·양극재 …). 선택지 이름 자체는 열쇠가 아니다
  ('증권' 섹터가 모든 증권사 이름에 붙지 않게). 직접 넣은 이름은 이름 자체로 찾는다.
- 한글 열쇠는 공백을 지운 글에서 부분 문자열로 찾되('SK 하이닉스의'도 잡힘), 두 글자 열쇠는 원문에서 띄어 쓴 곳을 넘지 않는다
  ('15,000원 전후' 안의 '원전', '1조 선물' 안의 '조선'은 세지 않는다). 낱말 첫머리·끝에서만 세는 짧은 열쇠가 따로 있다
  ('대한전력' 안의 '한전', '지금 가격' 안의 '금가격', '다우기술' 안의 '다우').
- 영문·숫자 열쇠는 원문에서 앞뒤가 영문·숫자가 아닐 때만 센다('ai' ≠ 'email'). 뒤에 숫자는 붙어도 된다('NIM 1.83%').
- 제외어 안에 든 경우는 세지 않는다(조선 ≠ 조선일보, 은행 ≠ 산업은행).
- 종목 이름은 낱말 경계에서만 센다: 앞이 한글이면 안 되고, 뒤에는 조사('삼성전자가', '한빛전자향')만 올 수 있다
  ('현대차증권' ≠ 현대차, 'SK하이닉스' ≠ SK, '카카오뱅크' ≠ 카카오). 종목 사전(DART·KRX)은 아직 없어 흔한 별칭만 표로 둔다.
규칙을 바꾸면 TAG_RULES 를 올린다: 저장된 글을 새 규칙으로 다시 붙인다(maintenance.apply_rule_versions).
"""
from __future__ import annotations

import json
import re
import unicodedata

from . import catalog, text
from .catalog import squash
from .store import Store

TAG_RULES = 5   # 4: '닉스테크'(다른 회사)를 SK하이닉스 별명으로 보지 않는다(G-CORE)
                # 5: 제목 속 '삼성'이 반도체·가전 낱말과 함께면 삼성전자('삼성, 美 테일러 2공장 양산…', H-CORE)

# 흔한 종목 별칭(소문자, 공백 없음). 종목 사전이 붙으면 그쪽으로 옮긴다.
STOCK_ALIASES: dict[str, list[str]] = {
    "삼성전자": ["삼전"], "sk하이닉스": ["하이닉스", "하닉"], "lg에너지솔루션": ["엘지엔솔", "lg엔솔", "엘지에너지솔루션", "엔솔"],
    "현대차": ["현대자동차"], "엔비디아": ["nvidia", "nvda"], "lg화학": ["엘지화학"], "삼성바이오로직스": ["삼바"],
    "naver": ["네이버"], "카카오": ["kakao"], "테슬라": ["tesla", "tsla"], "애플": ["apple", "aapl"],
    "삼성sdi": ["삼성에스디아이"], "posco홀딩스": ["포스코홀딩스", "포스코"], "포스코홀딩스": ["posco홀딩스", "포스코"],
    "한국전력": ["한전"],
}
# 붙여 쓰는 별명(U-A): '200만닉스', '30만전자', '삼전닉스'(두 종목 모두), '전자랑 닉스'. 낱말 경계 규칙으로는 못 잡아 꼴로 찾는다
NICKNAMES: dict[str, re.Pattern] = {
    "sk하이닉스": re.compile(r"(?<![0-9])\d{1,4}(?:\.\d)?\s?만\s?닉스|삼전\s?닉스|전자\s?닉스|(?<![가-힣a-z0-9])(?<!뉴욕\s)(?<!뉴욕)닉스(?!테크|텍)(?=\s?(?:주가|급락|급등|adr|[0-9]|[가-힣]{0,2}[^가-힣]|[가-힣]{0,2}$))"),
    "삼성전자": re.compile(r"(?<![0-9])\d{1,4}(?:\.\d)?\s?만\s?전자(?![가-힣]{2})|삼전\s?닉스|"
                       # 그룹 이름 '삼성' 하나만 쓴 기사: 같은 줄에 반도체·가전 낱말이 있으면 삼성전자('삼성, CES서 … 로봇 공개').
                       # '삼성重'·'-삼성'(증권사 꼬리) 같은 다른 계열사는 낱말이 없어 붙지 않는다
                       r"(?<![가-힣a-z0-9])삼성(?![가-힣a-z0-9重生])(?=[^\n]{0,40}?(?:파운드리|반도체|메모리|hbm|d램|디램|dram|낸드|테일러|평택|"
                       r"갤럭시|엑시노스|폴더블|스마트폰|ces|로봇|가전|비스포크))"),
}
# 별칭으로 적어도 이름으로 저장한다(삼전 → 삼성전자). 두 이름이 서로를 가리키는 것(포스코홀딩스)은 적은 그대로 둔다
STOCK_CANON = {a: name for name, al in STOCK_ALIASES.items() for a in al if a not in STOCK_ALIASES}
LEVELS = {"stocks": ("stock", "watch"),
          "sectors": ("sector", "sector"), "macro": ("macro", "macro")}
_ASCII = re.compile(r"^[a-z0-9&/.+\-]+$")
_ALNUM = re.compile(r"[a-z0-9]")
_HANGUL = re.compile(r"[가-힣]")

# 짧은 열쇠의 자리 규칙(섹터·매크로)
WORD_START = {"한은", "한전", "금값", "금가격", "금시세", "금현물", "다우", "위안"}   # 앞 글자가 한글·숫자면 세지 않음
WORD_END = {"다우", "한은", "한전", "위안"}                                         # 뒤에는 조사만
NO_DIGIT_BEFORE = {"조선", "원전"}                                                 # 앞(공백 하나 건너 포함)이 숫자면 세지 않음
# 뒤에 올 수 있는 조사·꼬리(길이 순). 그 뒤는 한글이 아니어야 한다
_PARTICLE = re.compile(r"^(에서는|에서도|으로는|으로|에서|에게|까지|부터|보다|처럼|이나|이랑|하고|이라|이다|이며|이고|와의|과의|에는|에도|에만|"
                       r"이|가|은|는|을|를|의|에|와|과|도|로|만|나|랑|측|주|향|발|우|株|社)")


def canonical_stock(name: str) -> str:
    n = str(name).strip()
    c = STOCK_CANON.get(squash(n))
    if not c:
        return n
    # 표의 이름(소문자)을 사람이 쓰는 모양으로
    return {"sk하이닉스": "SK하이닉스", "lg에너지솔루션": "LG에너지솔루션", "lg화학": "LG화학", "naver": "NAVER",
            "삼성sdi": "삼성SDI", "posco홀딩스": "POSCO홀딩스"}.get(c, c)


def keys_for(kind: str, name: str) -> tuple[list[str], list[str]]:
    if kind in ("sector", "macro"):
        keys, exclude = catalog.keys_for(name)
        return keys, exclude
    return STOCK_ALIASES.get(squash(name), []), []


def entities_version(store: Store) -> int:
    return int(store.get("entities_version", 0) or 0)


def sync_entities(store: Store, interests: dict) -> list[dict]:
    """관심 지도 → entities. 빠진 이름은 active=0(지난 브리핑 연결 보존). 바뀌었으면 판을 올리고 다시 태깅."""
    want: dict[tuple[str, str], str] = {}
    for key, (kind, level) in LEVELS.items():
        for name in interests.get(key) or []:
            name = str(name).strip()
            if kind == "sector":
                name = catalog.canonical("sectors", name)
            elif kind == "macro":
                name = catalog.canonical("macro", name)
            if not name:
                continue
            want[(kind, name)] = level
    cols = "kind, name, level, active, aliases, exclude"
    before = {tuple(r) for r in store.q(f"SELECT {cols} FROM entities")}
    keyed = "id, active, aliases, exclude"
    before_keys = {r["id"]: tuple(r) for r in store.q(f"SELECT {keyed} FROM entities")}
    with store.tx() as db:
        db.execute("UPDATE entities SET active = 0")
        for (kind, name), level in want.items():
            aliases, exclude = keys_for(kind, name)
            db.execute("""INSERT INTO entities(kind, name, level, aliases, exclude, active) VALUES(?, ?, ?, ?, ?, 1)
                          ON CONFLICT(kind, name) DO UPDATE SET level = excluded.level, aliases = excluded.aliases,
                          exclude = excluded.exclude, active = 1""",
                       (kind, name, level, json.dumps(aliases, ensure_ascii=False), json.dumps(exclude, ensure_ascii=False)))
    text.add_words([n for (_, n) in want])
    after = {tuple(r) for r in store.q(f"SELECT {cols} FROM entities")}
    if after != before:
        store.put("entities_version", entities_version(store) + 1)  # 수집 중이면 다음 채널부터 새 이름표로
        # 열쇠가 바뀐 이름표만 다시 붙인다: 새로 켠 것·별칭이 바뀐 것. 끈 것은 이름표를 남겨 둔다(화면·브리핑은 켠 것만 본다).
        # 등급만 바뀐 것은 다시 붙이지 않는다
        now_keys = {r["id"]: tuple(r) for r in store.q(f"SELECT {keyed} FROM entities")}
        changed = [i for i, v in now_keys.items() if v[1] == 1 and before_keys.get(i) != v]
        if changed:
            _retag_entities(store, changed)
    return active_entities(store)


def _retag_entities(store: Store, ids: list[int]) -> None:
    """이 이름표들만 다시 붙인다(관심 칩 하나를 바꿀 때 글 전체를 다시 맞추지 않게).
    열쇠 낱말이 든 글만 후보로 골라(공백을 지운 본문에서 찾기) 그 글에만 match 를 돈다."""
    ents = [e for e in active_entities(store) if e["id"] in ids]
    gone = [i for i in ids if i not in {e["id"] for e in ents}]
    top = (store.one("SELECT MAX(id) FROM messages") or [None])[0] or 0
    with store.tx() as db:
        for i in gone:
            db.execute("DELETE FROM message_entities WHERE entity_id = ?", (i,))
    for e in ents:
        anchors = {k for k in e["keys"] if len(k) >= 2}
        if e["kind"] == "stock" and squash(e["name"]) in NICKNAMES:
            anchors |= {"닉스", "만전자", "삼성"}   # 별명('200만닉스', '30만전자', 그룹 이름만 쓴 '삼성, …반도체')
        if not anchors:
            with store.tx() as db:
                db.execute("DELETE FROM message_entities WHERE entity_id = ?", (e["id"],))
            continue
        # SQLite lower() 는 영문만 바꾼다: 영문 열쇠는 lower, 한글은 그대로. 공백·줄바꿈을 지운 본문에서 찾는다
        sq = "lower(replace(replace(replace(body, ' ', ''), char(10), ''), char(13), ''))"
        cond = " OR ".join(f"instr({sq}, ?) > 0" for _ in anchors)
        lo = 0
        while lo < top:
            hi = lo + RETAG_CHUNK
            with store.tx() as db:
                rows = db.execute(f"SELECT id, body FROM messages WHERE id > ? AND id <= ? AND body != '' AND ({cond})",
                                  (lo, hi, *sorted(anchors))).fetchall()
                db.execute("DELETE FROM message_entities WHERE entity_id = ? AND message_id > ? AND message_id <= ?", (e["id"], lo, hi))
                for r in rows:
                    if e["id"] in match(r["body"], [e]):
                        db.execute("INSERT OR IGNORE INTO message_entities(message_id, entity_id) VALUES(?, ?)", (r["id"], e["id"]))
            lo = hi


def active_entities(store: Store) -> list[dict]:
    rows = store.q("SELECT id, kind, name, level, aliases, exclude FROM entities WHERE active = 1")
    out = []
    for r in rows:
        aliases = json.loads(r["aliases"])
        name_key = squash(r["name"])
        # 선택지 섹터·매크로는 이름을 열쇠로 쓰지 않는다(동의어 목록이 이름을 포함할 때만 그 이름으로 찾는다)
        own = [] if r["kind"] in ("sector", "macro") and catalog.option(r["name"]) else [name_key]
        out.append({"id": r["id"], "kind": r["kind"], "name": r["name"], "level": r["level"],
                    "keys": sorted({*own, *aliases}, key=len, reverse=True),
                    "exclude": json.loads(r["exclude"] or "[]")})
    return out


# ── 찾기 ──
def _prep(body: str) -> tuple[str, str, list[int]]:
    """원문(NFKC 소문자)과 공백을 지운 글, 지운 글의 글자마다 원문 위치."""
    orig = unicodedata.normalize("NFKC", body or "").lower()
    sq, idx = [], []
    for i, ch in enumerate(orig):
        if not ch.isspace():
            sq.append(ch)
            idx.append(i)
    return orig, "".join(sq), idx


def _ascii_pattern(k: str) -> re.Pattern:
    parts = []
    for i, ch in enumerate(k):
        if i and (ch.isdigit() != k[i - 1].isdigit() or ch.isalpha() != k[i - 1].isalpha()):
            parts.append(r"\s?")
        parts.append(re.escape(ch))
    tail = r"(?![a-z])" if k[-1].isalpha() else r"(?![0-9])"
    return re.compile(r"(?<![a-z0-9])" + "".join(parts) + tail)


_PAT: dict[str, re.Pattern] = {}


def _prev(orig: str, i: int) -> str:
    return orig[i - 1] if i > 0 else " "


def _stock_boundary(orig: str, a: int, b: int) -> bool:
    """종목 이름이 낱말로 쓰였나: 앞이 한글·영문·숫자가 아니고, 뒤는 조사나 한글이 아닌 글자."""
    p = _prev(orig, a)
    if _HANGUL.match(p) or (_ALNUM.match(p) and _ALNUM.match(orig[a])):
        return False
    rest = orig[b:b + 6]
    m = _PARTICLE.match(rest)
    nxt = rest[len(m.group(0)):] if m else rest
    if not nxt:
        return True
    if _ALNUM.match(orig[b - 1]) and _ALNUM.match(nxt[0]) and not m:
        return False  # 영문 이름 뒤에 영문·숫자가 바로 붙음(skc 안의 sk)
    return not _HANGUL.match(nxt[0])


def _hits(orig: str, sq: str, idx: list[int], k: str, stock: bool) -> list[tuple[int, int]]:
    """열쇠 k 가 나온 곳(원문 위치 [시작, 끝))."""
    out: list[tuple[int, int]] = []
    if _ASCII.match(k):
        pat = _PAT.get(k) or _PAT.setdefault(k, _ascii_pattern(k))
        for m in pat.finditer(orig):
            if not stock or _stock_boundary(orig, m.start(), m.end()):
                out.append((m.start(), m.end()))
        return out
    i = sq.find(k)
    while i >= 0:
        a, b = idx[i], idx[i + len(k) - 1] + 1
        ok = True
        if len(k) == 2 and b - a != 2:
            ok = False  # 두 글자 열쇠가 띄어 쓴 곳을 넘음('원 전후', '1조 선물')
        elif stock:
            # 종목 이름 안의 띄어쓰기는 영문·한글이 바뀌는 곳에서만('SK 하이닉스'는 되고 '삼성전자 우려'의 '삼성전자우'는 아님)
            gaps = [j for j in range(a, b) if orig[j].isspace()]
            ok = all(bool(_ALNUM.match(orig[j - 1])) != bool(_ALNUM.match(orig[j + 1])) for j in gaps) and _stock_boundary(orig, a, b)
        else:
            p = _prev(orig, a)
            if k in WORD_START and (_HANGUL.match(p) or p.isdigit()):
                ok = False
            if ok and k in WORD_END:
                rest = orig[b:b + 6]
                m = _PARTICLE.match(rest)
                nxt = rest[len(m.group(0)):] if m else rest
                ok = not (nxt and _HANGUL.match(nxt[0]))
            if ok and k in NO_DIGIT_BEFORE:
                p2 = _prev(orig, a - 1) if p.isspace() else p
                ok = not (p.isdigit() or (p.isspace() and p2.isdigit()))
            if ok and k == "제약":
                # '공급 제약'은 아니고 '○○제약'(회사)·'제약사·제약주·제약업'이면 센다
                after = sq[i + 2:i + 6]
                ok = bool(_HANGUL.match(p)) or after.startswith(("사", "주", "업", "바이오", "株", "산업"))
        if ok:
            out.append((a, b))
        i = sq.find(k, i + 1)
    return out


def _blocked(orig: str, sq: str, idx: list[int], words: list[str]) -> list[tuple[int, int]]:
    out = []
    for x in words:
        i = sq.find(x)
        while i >= 0:
            out.append((idx[i], idx[i + len(x) - 1] + 1))
            i = sq.find(x, i + 1)
    return out


def match(body: str, ents: list[dict]) -> list[int]:
    """이름이 나온 이름표 id. 다른 이름표의 더 긴 이름 안에만 들어 있는 경우('누리배터리' 안의 '배터리'),
    그 이름표의 제외어 안에 든 경우('조선일보' 안의 '조선')는 세지 않는다."""
    orig, sq, idx = _prep(body)
    ents_kind = {e["id"]: e.get("kind") for e in ents}
    spans: list[tuple[int, int, int]] = []  # (시작, 끝, entity id) — 원문 위치
    for e in ents:
        stock = e.get("kind") == "stock"
        blocked = _blocked(orig, sq, idx, e.get("exclude") or [])
        for k in e["keys"]:
            if len(k) < 2:  # 한 글자('금')는 다른 말 안에 너무 흔하다. 동의어(금값·금 가격)로 찾는다
                continue
            for a, b in _hits(orig, sq, idx, k, stock):
                if any(b0 <= a and b <= b1 for b0, b1 in blocked):
                    continue
                spans.append((a, b, e["id"]))
    for e in ents:
        pat = NICKNAMES.get(squash(e["name"])) if e.get("kind") == "stock" else None
        if pat is not None:
            spans.extend((m.start(), m.end(), e["id"]) for m in pat.finditer(orig))
    out = []
    for a0, a1, eid in spans:
        inside_other = any(b0 <= a0 and a1 <= b1 and (b1 - b0) > (a1 - a0) and other != eid for b0, b1, other in spans
                           if not (ents_kind.get(other) == "stock" and ents_kind.get(eid) == "stock" and _is_nick(orig[b0:b1])))
        if not inside_other and eid not in out:
            out.append(eid)
    return out


def _is_nick(s: str) -> bool:
    """'삼전닉스' 처럼 두 종목을 함께 가리키는 별명: 그 안의 다른 종목 이름표를 지우지 않는다."""
    return "닉스" in s and "삼전" in s


def tag_message(store: Store, message_id: int, body: str, ents: list[dict]) -> list[int]:
    ids = match(body, ents)
    for eid in ids:
        store.x("INSERT OR IGNORE INTO message_entities(message_id, entity_id) VALUES(?, ?)", (message_id, eid))
    return ids


RETAG_CHUNK = 2000


def retag_all(store: Store, since_id: int = 0) -> None:
    """since_id 뒤의 글을 지금 이름표로 다시 붙인다. 2,000건씩 나눠 커밋해 화면 요청이 오래 기다리지 않게 한다.
    읽기와 지우기·다시 쓰기를 한 트랜잭션 안에서 해, 그 사이 저장된 글의 이름표를 지우지 않는다."""
    ents = active_entities(store)
    top = (store.one("SELECT MAX(id) FROM messages") or [None])[0] or 0
    lo = since_id
    while lo < top:
        hi = lo + RETAG_CHUNK
        with store.tx() as db:
            rows = db.execute("SELECT id, body FROM messages WHERE id > ? AND id <= ? AND body != ''", (lo, hi)).fetchall()
            db.execute("DELETE FROM message_entities WHERE message_id > ? AND message_id <= ?", (lo, hi))
            for r in rows:
                for eid in match(r["body"], ents):
                    db.execute("INSERT OR IGNORE INTO message_entities(message_id, entity_id) VALUES(?, ?)", (r["id"], eid))
        lo = hi


def retag_since(store: Store, since_id: int) -> None:
    retag_all(store, since_id)


def entities_in(textv: str, ents: list[dict]) -> list[dict]:
    ids = set(match(textv, ents))
    return [e for e in ents if e["id"] in ids]
