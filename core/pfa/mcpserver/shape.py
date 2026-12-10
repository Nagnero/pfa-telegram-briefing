"""도구 출력의 공통 꼴: 근거 한 건, 신선도(as_of·stale), 글자 수 예산과 쪽 나누기, KST 시각."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .. import nature, store as S
from .config import STALE_AFTER_HOURS
from .scrub import Scrubber

KST = timezone(timedelta(hours=9))
EXCERPT_CHARS = 400          # 발췌 상한(근거 한 건의 excerpt)
PAGE_CHARS = 7_500           # 응답 하나의 JSON 글자 수 예산(쪽 나누기 기준). 한 응답이 1만 토큰(Claude Code 경고)을 넘지 않게 넉넉히 둔다
HARD_CHARS = 12_000          # 이보다 큰 응답은 내보내지 않고 오류로 돌린다
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f​-‏ -‮⁦-⁩]")
_BLANKS = re.compile(r"\n{3,}")
M_ID = re.compile(r"^\s*[mM]?(\d{1,12})\s*$")


def kst_iso(iso: str | None) -> str | None:
    d = S.parse_iso(iso)
    return d.astimezone(KST).isoformat(timespec="seconds") if d else None


def clean(s: str | None) -> str:
    """글 속 제어 문자·방향 제어 문자를 없앤다(데이터 필드로만 쓰이게)."""
    return _BLANKS.sub("\n\n", _CTRL.sub("", s or "")).strip()


def clip(s: str | None, n: int) -> str:
    """n 자 이하로(말줄임표 포함)."""
    t = clean(s)
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


NAME_CHARS = 60              # 채널 제목·종목 이름 같은 이름 필드의 상한


def name(s: str | None) -> str:
    """이름 필드(채널 제목 등): 제어 문자·줄바꿈을 없애고 60자로. 제목에 긴 글·지시문이 들어와도 한 줄 이름으로만 나간다."""
    return clip(" ".join(clean(s).split()), NAME_CHARS)


def mid(n: int) -> str:
    return f"m{n}"


def parse_ids(raw: list[Any], limit: int) -> list[int]:
    """'m1234'·1234·'1234' → 정수 번호(중복 제거, 순서 유지). 형식이 틀리면 ValueError."""
    out: list[int] = []
    for x in raw[:limit * 4]:
        m = M_ID.match(str(x))
        if not m:
            raise ValueError(f"글 번호 형식이 올바르지 않습니다: {str(x)[:20]!r} (예: m1234)")
        n = int(m.group(1))
        if n not in out:
            out.append(n)
    return out


def freshness(st: S.Store, now: datetime) -> dict:
    """as_of: 마지막 수집 시각(KST). stale: 그게 오래됐거나 알 수 없음."""
    iso = st.get("last_collect_at")
    if not iso:
        r = st.one("SELECT MAX(fetched_at) FROM messages")
        iso = r[0] if r else None
    d = S.parse_iso(iso)
    if d is None:
        return {"as_of": None, "stale": True, "age_hours": None}
    age = (now - d).total_seconds() / 3600
    return {"as_of": kst_iso(iso), "stale": age > STALE_AFTER_HOURS, "age_hours": round(max(age, 0), 1)}


def also_channels(st: S.Store, rows: list[dict]) -> dict[int, list[str]]:
    """글마다 같은 글(같은 묶음)을 올린 다른 채널 이름(최대 5개)."""
    cl = {r["cluster_id"] for r in rows if r.get("cluster_id") is not None}
    if not cl:
        return {}
    marks = ",".join("?" * len(cl))
    by: dict[int, list[tuple[int, str]]] = {}
    for x in st.q(f"""SELECT m.cluster_id, m.channel_id, c.title FROM messages m JOIN channels c ON c.id = m.channel_id
                      WHERE m.cluster_id IN ({marks})""", list(cl)):
        by.setdefault(x["cluster_id"], []).append((x["channel_id"], x["title"] or ""))
    out: dict[int, list[str]] = {}
    for r in rows:
        seen: list[str] = []
        for ch, title in by.get(r.get("cluster_id"), []):
            if ch != r.get("channel_id") and title and name(title) not in seen and title != r.get("channel"):
                seen.append(name(title))
        out[r["id"]] = seen[:5]
    return out


def evidence(row: dict, also: list[str] | None = None, chars: int = EXCERPT_CHARS) -> dict:
    """근거 한 건: {id, channel, date, excerpt, link, nature, also}. nature 는 코드가 정한 값(nature.classify)."""
    nat, _src = nature.classify(row.get("body") or "")
    return {"id": mid(row["id"]), "channel": name(row.get("channel")), "date": kst_iso(row.get("date")),
            "excerpt": clip(row.get("body"), min(chars, EXCERPT_CHARS)), "link": row.get("link"), "nature": nat, "also": also or []}


def evidences(st: S.Store, rows: list[dict], chars: int = EXCERPT_CHARS) -> list[dict]:
    al = also_channels(st, rows)
    return [evidence(r, al.get(r["id"]), chars) for r in rows]


def size(obj: Any) -> int:
    import json
    return len(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))


def paginate(units: list[Any], budget: int, cost: Callable[[Any], int] = size, first_budget: int | None = None) -> list[list[Any]]:
    """단위(그룹·항목·종목)를 순서대로 쪽에 담는다. 쪽마다 비용 합이 budget 이하(첫 쪽은 first_budget). 한 단위가 예산보다 커도 혼자 한 쪽."""
    pages: list[list[Any]] = [[]]
    used = 0
    limit = first_budget if first_budget is not None else budget
    for u in units:
        c = cost(u)
        if pages[-1] and used + c > limit:
            pages.append([])
            used, limit = 0, budget
        pages[-1].append(u)
        used += c
    return pages
