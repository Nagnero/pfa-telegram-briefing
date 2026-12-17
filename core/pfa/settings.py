"""설정 읽기·검증·쓰기. 앱(코어), 수집기, MCP 서버가 `Store` 와 경로만 가지고 같은 함수를 부른다.
FastAPI·Telethon·server.py 의 전역에 기대지 않는다. 잘못된 입력은 SettingsError(HTTP 상태와 한국어 문장)로 알린다."""
from __future__ import annotations

import logging
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from . import briefing, catalog, filelock, fsutil, schedule, tagging
from .store import Store, now_iso

log = logging.getLogger("pfa.settings")

INTEREST_LISTS = ("macro", "sectors", "stocks")
ITEMS_MIN, ITEMS_MAX = 3, 30  # 브리핑 항목 수(화면과 같은 범위)


class SettingsError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


# ───────────────────────── 관심 지도 ─────────────────────────
def fold_holdings(data: dict) -> dict:
    """예전 파일·화면이 보낸 'holdings'(보유 종목)를 'stocks'(관심 종목) 앞에 합친다(중복은 clean·canonical 이 지운다). 'holdings' 키는 없앤다."""
    if "holdings" not in data:
        return data
    out = {k: v for k, v in data.items() if k != "holdings"}
    parts = []
    for v in (data.get("holdings"), data.get("stocks")):
        if isinstance(v, str):
            v = re.split(r"[,\n]", v)
        if isinstance(v, list):
            parts += v
        elif v is not None and v is data.get("stocks"):
            return out  # 관심 종목 칸의 형식이 틀리면 합치지 않고 그대로 두어 검사가 알린다
    out["stocks"] = parts
    return out


def load_interests(path: Path) -> dict:
    data: dict = {}
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        data = {}
    data = fold_holdings(data) if isinstance(data, dict) else {}
    out: dict[str, Any] = {}
    for k in INTEREST_LISTS:
        v = data.get(k) or []
        out[k] = list(dict.fromkeys(str(x) for x in v if str(x).strip())) if isinstance(v, list) else []
    try:
        out["briefing_items"] = int(data.get("briefing_items", 10))
    except (TypeError, ValueError):
        out["briefing_items"] = 10
    return out


def canonical_interests(data: dict) -> dict:
    """섹터·매크로는 선택지 이름으로(예전 자유 입력 '이차전지' → '2차전지'), 종목은 흔한 별칭을 이름으로(삼전 → 삼성전자)."""
    data = fold_holdings(data)
    out = dict(data)
    out["sectors"] = catalog.migrate("sectors", data.get("sectors") or [])
    out["macro"] = catalog.migrate("macro", data.get("macro") or [])
    out["stocks"] = list(dict.fromkeys(tagging.canonical_stock(x) for x in data.get("stocks") or [] if str(x).strip()))
    return out


def clean_interests(data: dict) -> dict:
    """화면·도구가 보낸 값을 검사하고 다듬는다(중복·빈 값 제거, 길이·개수 제한). 틀리면 SettingsError(400)."""
    data = fold_holdings(data)
    out: dict[str, Any] = {}
    names = {"macro": "매크로", "sectors": "섹터", "stocks": "관심 종목"}
    for k in INTEREST_LISTS:
        v = data.get(k, [])
        if isinstance(v, str):
            v = re.split(r"[,\n]", v)
        if not isinstance(v, list):
            raise SettingsError(400, f"{names[k]} 칸의 형식이 올바르지 않습니다.")
        items, seen = [], set()
        for x in v:
            s = str(x).strip()
            if s and s not in seen:
                if len(s) > 60:
                    raise SettingsError(400, f"{names[k]}의 '{s[:20]}…' 항목이 너무 깁니다. 60자 이내로 줄여 주세요.")
                seen.add(s)
                items.append(s)
        if len(items) > 100:
            raise SettingsError(400, f"{names[k]} 항목이 너무 많습니다. 100개 이내로 줄여 주세요.")
        out[k] = items
    try:
        n = int(data.get("briefing_items", 10))
    except (TypeError, ValueError):
        raise SettingsError(400, "브리핑 항목 수는 숫자로 적어 주세요.")
    if not ITEMS_MIN <= n <= ITEMS_MAX:
        raise SettingsError(400, f"항목 수는 {ITEMS_MIN}–{ITEMS_MAX}")
    out["briefing_items"] = n
    return out


def write_interests(path: Path, clean: dict, wait: float | None = None) -> None:
    """임시 파일에 쓴 뒤 바꿔치기. 쓰다 실패해도 원래 파일이 남는다."""
    text = ("# PFA 관심 지도 (설정 마법사가 저장함). LLM 브리핑 초안을 만들 때 쓴다.\n"
            + yaml.safe_dump(clean, allow_unicode=True, sort_keys=False))
    fsutil.atomic_write_text(Path(path), text, wait)


def save_interests(path: Path, data: dict, store: Store | None = None, wait: float | None = None) -> dict:
    """검사 → 이름 정리 → 파일 쓰기 → (store 가 있으면) 이름표 다시 붙이기. 저장한 값을 돌려준다."""
    clean = canonical_interests(clean_interests(data))
    with filelock.locked(Path(path)):   # MCP 서버의 읽고-고쳐-쓰기와 같은 잠금(관심 지도 동시 저장에서 한쪽이 사라지지 않게)
        write_interests(path, clean, wait)
        if store is not None:
            tagging.sync_entities(store, load_interests(path))
    return clean


def migrate_interest_values(path: Path, wait: float | None = None) -> bool:
    """관심 지도의 섹터·매크로가 자유 입력이던 때의 값을 선택지 이름으로 한 번 옮긴다. 바꾸기 전 <파일>.bak 을 남긴다."""
    path = Path(path)
    if not path.exists():
        return False
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return False
    if not isinstance(raw, dict):
        return False
    cur = load_interests(path)
    new = canonical_interests(cur)
    if all(new[k] == cur[k] for k in INTEREST_LISTS):
        return False
    try:
        bak = path.with_name(path.name + ".bak")
        if not bak.exists():
            shutil.copy2(path, bak)
        write_interests(path, new, wait)
        log.info("관심 지도의 섹터·매크로 이름을 선택지로 옮겼습니다")
        return True
    except OSError as e:
        log.warning("관심 지도 이행 실패: %s", e)
        return False


# ───────────────────────── 브리핑 설정 ─────────────────────────
def read_brief_settings(st: Store) -> dict:
    t = st.get("brief_time", schedule.DEFAULT_TIME)
    return {"time": t if isinstance(t, str) and schedule.TIME_RE.match(t) else schedule.DEFAULT_TIME,
            "skip_closed": bool(st.get("skip_closed", True))}


def save_brief_settings(st: Store, data: dict, now: datetime | None = None) -> None:
    """time(HH:MM), skip_closed(주말·휴장일에는 정한 시각 브리핑을 만들지 않음) 중 보낸 것만 바꾼다.
    시각이 실제로 바뀌면 그 순간을 남긴다(schedule.TIME_CHANGED_KEY): 바꾼 시각은 다음 번부터라서, 그 순간 이전의 칸은 만들 차례가 아니다.
    앱 화면·MCP(update_briefing_settings·undo_change)가 모두 여기로 시각을 쓰므로 한 곳에서 처리된다."""
    if "time" in data:
        t = str(data.get("time") or "").strip()
        if not schedule.TIME_RE.match(t):
            raise SettingsError(400, "시각 형식 00:00–23:59")
        if t != read_brief_settings(st)["time"]:
            st.put(schedule.TIME_CHANGED_KEY, now_iso(now))
        st.put("brief_time", t)
    if "skip_closed" in data:
        if not isinstance(data["skip_closed"], bool):
            raise SettingsError(400, "형식이 올바르지 않습니다.")
        st.put("skip_closed", data["skip_closed"])


# ───────────────────────── 요약 담당 ─────────────────────────
def read_summarizer_settings(st: Store) -> dict:
    """{"value": "app" | "mcp"}. app = 앱이 AI 로 요약(기본), mcp = Claude 예약 작업이 MCP 로 읽어 요약.
    mcp 이면 정한 시각·놓친 브리핑은 요약 없는 브리핑으로 저장된다(수동 만들기·다시 요약은 앱의 AI)."""
    return {"value": schedule.read_summarizer(st), "options": list(schedule.SUMMARIZERS)}


def save_summarizer(st: Store, data: dict) -> str:
    v = data.get("value") if isinstance(data, dict) else None
    if v not in schedule.SUMMARIZERS:
        raise SettingsError(400, "요약 담당은 app 또는 mcp 입니다.")
    st.put(schedule.SUMMARIZER_KEY, v)
    return v


# ───────────────────────── 채널 켜기·끄기 ─────────────────────────
def parse_channel_ids(data: dict) -> list[int]:
    ids = data.get("ids")
    if not isinstance(ids, list) or not all(isinstance(x, int) or (isinstance(x, str) and x.lstrip("-").isdigit()) for x in ids):
        raise SettingsError(400, "채널 목록 형식이 올바르지 않습니다. 화면을 새로 고친 뒤 다시 골라 주세요.")
    return list(dict.fromkeys(int(x) for x in ids))


def known_channels(st: Store) -> dict[int, dict]:
    """저장소가 아는 채널(읽은 적 있거나 고른 적 있는 것): {id: {id, title, username}}."""
    return {int(r["id"]): {"id": int(r["id"]), "title": r["title"], "username": r["username"]}
            for r in st.q("SELECT id, title, username FROM channels")}


def select_channels(st: Store, ids: list[int], known: dict[int, dict] | None = None) -> list[int]:
    """지금 읽을 채널을 ids 로 바꾼다. known(기본: 저장소의 채널 표) 안의 채널만 된다. 새로 넣은 채널의 id 목록을 돌려준다.
    뺀 채널은 더 읽지 않는다(이미 저장된 글은 남기되 검색·새 브리핑에서 뺀다)."""
    known = known_channels(st) if known is None else known
    if any(i not in known for i in ids):
        raise SettingsError(400, "구독 목록에 없는 채널이 섞여 있습니다. 목록을 새로 고친 뒤 다시 골라 주세요.")
    before = {c["id"] for c in st.selected_channels()}
    st.set_selected([known[i] for i in ids])
    return [i for i in ids if i not in before]


# ───────────────────────── 숨김(음소거) ─────────────────────────
def list_muted(st: Store, now: datetime | None = None) -> list[dict]:
    """'무관'이 쌓여 숨긴 관심 종목: [{id, name, until}]. now 는 시계를 받는 자리(MCP 서버·시험이 자기 시계를 넘긴다)."""
    return briefing.muted_view(st, now)


def unmute_all(st: Store, now: datetime | None = None) -> None:
    """숨긴 종목을 모두 다시 보이게(지금까지의 '무관' 기록은 숨김 계산에서 뺀다)."""
    briefing.unmute_all(st, now)


def unmute_one(st: Store, entity_id: int, source: str = "app", now: datetime | None = None) -> list[int]:
    """숨긴 종목 하나만 다시 보이게. 그 종목 항목에 남은 '무관'을 취소(none)로 덮어 숨김 셈에서 뺀다."""
    rows = st.q("""SELECT f.item_id FROM feedback f JOIN briefing_items i ON i.id = f.item_id
                   WHERE i.entity_id = ? AND f.value = 'irrelevant'
                   AND f.id IN (SELECT MAX(id) FROM feedback WHERE kind = 'rate' GROUP BY item_id)""",
                (entity_id,))
    now = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    ids: list[int] = []
    with st.tx() as db:
        for r in rows:
            cur = db.execute("INSERT INTO feedback(item_id, value, reason, created_at, kind, source) VALUES(?, 'none', NULL, ?, 'rate', ?)",
                             (r["item_id"], now, source))
            ids.append(cur.lastrowid)
    return ids  # 넣은 줄 번호(MCP 가 되돌릴 때 쓴다)


# ───────────────────────── 피드백 ─────────────────────────
def record_feedback(st: Store, data: dict, source: str = "app", now: datetime | None = None) -> int:
    """항목 평가와 더 알려줘. useful|irrelevant 는 평가, none 은 평가 풀기, more 는 더 알려줘(물었음).
    평가와 더 알려줘는 따로 남는다(feedback.kind rate|more): 유용 뒤에 더 알려줘를 눌러도 유용은 그대로, none 은 평가만 푼다."""
    value, reason = data.get("value"), data.get("reason")
    if value not in ("useful", "irrelevant", "more", "none") or reason not in (None, "entity", "type", "channel"):
        raise SettingsError(400, "평가 형식이 올바르지 않습니다.")
    try:
        item_id = int(data.get("item_id"))
    except (TypeError, ValueError):
        raise SettingsError(400, "평가할 항목이 없습니다.")
    if not st.one("SELECT 1 FROM briefing_items WHERE id = ?", (item_id,)):
        raise SettingsError(404, "항목이 없습니다.")
    return st.x("INSERT INTO feedback(item_id, value, reason, created_at, kind, source) VALUES(?, ?, ?, ?, ?, ?)",
                (item_id, value, reason if value == "irrelevant" else None, (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
                 "more" if value == "more" else "rate", source))  # → 넣은 줄 번호
