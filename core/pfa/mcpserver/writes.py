"""쓰는 도구의 본문. 쓰기 연결(마이그레이션 없음)을 받는다. 설정을 바꾸는 도구는 바꾸기 전·후 값을 변경 기록에 남기고 undo_change 가 되돌린다.
예약 작업 폴더(set_task_folder)는 되돌리기를 지원하지 않는다(같은 값으로 다시 불러도 안전하다).
텔레그램 로그인·API 키, AI 계정, 웹훅 주소를 바꾸는 도구는 없다(open_settings 로 PFA 창을 띄운다). 채널 번호·상대를 받는 도구도 없다."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .. import briefing, catalog, filelock, schedule, settings, tagging, taskjob
from ..store import Store, now_iso
from . import connect, setup
from .config import OPEN_TARGETS, Config
from .runtime import ToolFail
from .shape import clip, kst_iso, name

MAX_NAMES = 20
LISTS = ("stocks", "sectors", "macro")
LIST_LABEL = {"stocks": "관심 종목", "sectors": "관심 섹터", "macro": "매크로"}
RATE_CAP = 30     # 제한 모드에서 서버 프로세스 하나가 받는 평가 호출 수


# ───────────────────────── save_summary ─────────────────────────
def save_summary(cfg: Config, st: Store, briefing_id: int, items: list[dict], replace: bool) -> dict:
    if replace and cfg.restricted:
        raise ToolFail("제한 모드에서는 이미 요약된 브리핑을 덮어쓸 수 없습니다.")
    cap = int(settings.load_interests(cfg.paths.interests).get("briefing_items") or 10)
    res = briefing.apply_summary(st, briefing_id, {"items": items}, items_cap=cap, replace=replace, restricted=cfg.restricted)
    if res["previous"]:   # replace=true 로 덮은 이전 항목은 변경 기록에 남긴다(되돌리기는 지원하지 않는다)
        prev = [{"id": x["id"], "title": clip(x["title"], 200), "summary": clip(x["summary"], 600), "evidence": x["evidence"][:12]} for x in res["previous"]][:40]
        cfg.changes.add("save_summary", "summary_replaced", f"브리핑 {briefing_id} 의 이전 항목 {len(res['previous'])}개를 덮어씀",
                        {"briefing_id": briefing_id, "items": prev}, {"briefing_id": briefing_id, "item_ids": [x["id"] for x in res["saved"]]}, now=cfg.now())
    bad = [s for s in res["saved"] if s["mismatch"]]
    out = {"briefing_id": briefing_id, "saved": [{"item_id": s["id"], "rank": s["rank"], "focus": name(s["focus"]), "title": s["title"],
                                                  "evidence": s["evidence"], "number_mismatch": s["mismatch"]} for s in res["saved"]],
           "input_items": res["input_items"], "dropped": res["dropped"], "count": len(res["saved"]),
           "items_with_mismatch": len(bad)}
    notes = []
    if res["dropped"]["items"] or res["dropped"]["unknown_evidence"]:
        notes.append("근거가 없거나 받은 글 밖이거나 그룹당 상한을 넘은 항목은 버렸습니다(dropped 참고). nature·source 는 코드가 정합니다.")
    if bad:
        notes.append(f"숫자·날짜가 근거 글과 다른 항목이 있습니다. 근거의 값과 단위를 그대로 써서 같은 briefing_id 로 다시 저장하면 이 요약을 바꿉니다(브리핑 하나에 {briefing.MCP_RESAVES}번까지).")
    out["notes"] = notes
    return out


# ───────────────────────── rate_item ─────────────────────────
def _mute_names(st: Store, now) -> tuple[dict[str, str], dict[str, str]]:
    ents, chans = briefing.mute_state(st, now)
    en = {r["id"]: r["name"] for r in st.q("SELECT id, name FROM entities")}
    cn = st.channel_titles()
    return ({name(en.get(e, str(e))): u for e, u in ents.items()}, {name(cn.get(c, str(c))): "" for c in chans})


def rate_item(cfg: Config, st: Store, item_id: int, value: str, reason: str | None) -> dict:
    """앱의 평가와 같은 함수(settings.record_feedback)로 넣고 출처를 'mcp' 로 남긴다. 제한 모드는 가장 최근 브리핑의 항목에만, 서버 프로세스당 RATE_CAP 번까지.
    none(평가 풀기)은 MCP 가 넣은 평가만 푼다. 이 평가 때문에 숨김이 새로 생기면 응답에 알린다(숨김 계산은 앱과 같다)."""
    it = st.one("SELECT run_id FROM briefing_items WHERE id = ?", (item_id,))
    if it is None:
        raise ToolFail("항목이 없습니다.")
    if cfg.restricted:
        last = st.one("SELECT MAX(id) FROM runs WHERE status IN ('ready', 'ready_degraded')")[0]
        if it["run_id"] != last:
            raise ToolFail("제한 모드에서는 가장 최근 브리핑의 항목에만 평가할 수 있습니다.")
        if cfg.rate_calls >= RATE_CAP:
            raise ToolFail(f"제한 모드에서는 평가를 서버 한 번 실행에 {RATE_CAP}번까지만 받습니다.")
    if value == "none":
        prev = st.one("SELECT value, source FROM feedback WHERE item_id = ? AND kind = 'rate' ORDER BY id DESC LIMIT 1", (item_id,))
        if prev is None or prev["value"] not in ("useful", "irrelevant"):
            raise ToolFail("풀 평가가 없습니다.")
        if prev["source"] != "mcp":
            raise ToolFail("사용자가 앱에서 누른 평가는 풀 수 없습니다. 이 도구는 자기가 넣은 평가만 풀 수 있습니다.")
    now = cfg.now()
    before_e, before_c = _mute_names(st, now)
    fid = settings.record_feedback(st, {"item_id": item_id, "value": value, "reason": reason}, source="mcp", now=now)
    cfg.rate_calls += 1
    after_e, after_c = _mute_names(st, now)
    newly = ([{"kind": "stock", "name": n, "days": briefing.MUTE_DAYS, "until": kst_iso(u)} for n, u in after_e.items() if n not in before_e]
             + [{"kind": "channel", "name": n, "days": briefing.MUTE_DAYS} for n in after_c if n not in before_c])
    cfg.changes.add("rate_item", "feedback", f"항목 {item_id} 평가 {value}" + (f"({reason})" if reason else ""),
                    {}, {"item_id": item_id, "value": value, "reason": reason, "feedback_id": fid}, now=now)
    fb, more = briefing.item_feedback(st, item_id)
    out = {"item_id": item_id, "feedback": fb, "asked_more": more, "count": 1}
    if newly:
        out["newly_muted"] = newly
        out["notice"] = "이 평가로 브리핑에서 숨겨진 것이 있습니다(앱의 '무관' 규칙과 같음). 사용자의 뜻이 아니면 undo_change 로 이 평가를 되돌리거나 사용자에게 알리세요."
    return out


# ───────────────────────── update_interests ─────────────────────────
def _canon(kind: str, name: str) -> str:
    n = str(name).strip()
    if kind == "stocks":
        return tagging.canonical_stock(n)
    return catalog.canonical(kind, n)


def _names(xs: list[str] | None) -> list[str]:
    out = []
    for x in xs or []:
        s = " ".join(str(x).split())
        if s and s not in out:
            if len(s) > 60:
                raise ToolFail("이름이 너무 깁니다(60자 이내).")
            out.append(s)
    if len(out) > MAX_NAMES:
        raise ToolFail(f"한 번에 {MAX_NAMES}개까지 바꿉니다.")
    return out


def update_interests(cfg: Config, st: Store, add: dict, remove: dict) -> dict:
    with filelock.locked(cfg.paths.interests):    # 읽고-고쳐-쓰는 동안 앱의 저장(settings.save_interests)과 겹치지 않게: 잠금 안에서 읽는다
        return _update_interests(cfg, st, add, remove)


def _update_interests(cfg: Config, st: Store, add: dict, remove: dict) -> dict:
    cur = settings.load_interests(cfg.paths.interests)
    new = {k: list(cur[k]) for k in LISTS}
    added: dict[str, list[str]] = {}
    removed: dict[str, list[str]] = {}
    not_found: dict[str, list[str]] = {}
    for k in LISTS:
        rem = {_canon(k, n) for n in _names(remove.get(k))}
        have = {_canon(k, n): n for n in new[k]}
        gone = [have[c] for c in have if c in rem]
        not_found[k] = [n for n in _names(remove.get(k)) if _canon(k, n) not in have]
        new[k] = [n for n in new[k] if _canon(k, n) not in rem]
        have2 = {_canon(k, n) for n in new[k]}
        news = []
        for n in _names(add.get(k)):
            c = _canon(k, n)
            if c not in have2 and c not in (_canon(k, x) for x in news):
                news.append(c)
        new[k] += news
        added[k], removed[k] = news, gone
    if not any(added.values()) and not any(removed.values()):
        return {"changed": False, "added": added, "removed": removed, "not_found": not_found, "interests": {k: cur[k] for k in LISTS},
                "message": "바뀐 것이 없습니다(이미 있거나 목록에 없는 이름).", "count": 0}
    data = {**new, "briefing_items": cur["briefing_items"]}
    clean_after = settings.save_interests(cfg.paths.interests, data, st)
    parts = []
    for k in LISTS:
        if added[k]:
            parts.append(f"{LIST_LABEL[k]} 추가: {', '.join(added[k])}")
        if removed[k]:
            parts.append(f"{LIST_LABEL[k]} 제거: {', '.join(removed[k])}")
    rec = cfg.changes.add("update_interests", "interests", " / ".join(parts)[:300],
                          {k: cur[k] for k in LISTS}, {k: clean_after[k] for k in LISTS}, now=cfg.now())
    return {"changed": True, "change_id": rec["id"], "added": added, "removed": removed, "not_found": not_found,
            "interests": {k: clean_after[k] for k in LISTS},
            "note": "새로 넣은 종목의 지난 글에는 이름표가 다음 수집·정리 때 붙습니다.",
            "count": sum(len(v) for v in added.values()) + sum(len(v) for v in removed.values())}


# ───────────────────────── update_briefing_settings ─────────────────────────
def _sync_task(cfg: Config, st: Store, before: dict) -> None:
    """브리핑 시각이 바뀌었으면 수집기 작업을 새 시각으로 다시 등록한다(앱 서버와 같은 taskjob.sync_collector_task).
    요약 담당이 mcp 일 때 실패하면 시각·휴장일 설정을 before 로 되돌리고 알린다(app 이면 설정은 그대로)."""
    if settings.read_brief_settings(st)["time"] == before["time"]:
        return
    try:
        taskjob.sync_collector_task(st, cfg.paths.data_dir, restore={"brief_time": before["time"], "skip_closed": before["skip_closed"]})
    except taskjob.TaskError as e:
        raise ToolFail("작업 등록 실패: 설정을 바꾸지 않았습니다.") from e


def _read_brief(cfg: Config, st: Store) -> dict:
    bs = settings.read_brief_settings(st)
    return {"time": bs["time"], "skip_closed": bs["skip_closed"], "items": settings.load_interests(cfg.paths.interests)["briefing_items"]}


def update_briefing_settings(cfg: Config, st: Store, time_: str | None, items: int | None, skip_closed: bool | None) -> dict:
    if time_ is None and items is None and skip_closed is None:
        raise ToolFail("바꿀 값을 하나 이상 넣어 주세요(time, items, skip_closed).")
    if time_ is not None and not schedule.TIME_RE.match(time_.strip()):
        raise ToolFail("시각은 HH:MM 꼴(00:00–23:59)로 적어 주세요.")
    if items is not None and not settings.ITEMS_MIN <= items <= settings.ITEMS_MAX:
        raise ToolFail(f"항목 수는 {settings.ITEMS_MIN}–{settings.ITEMS_MAX} 사이로 적어 주세요.")
    before = _read_brief(cfg, st)
    payload: dict[str, Any] = {}
    if time_ is not None:
        payload["time"] = time_.strip()
    if skip_closed is not None:
        payload["skip_closed"] = skip_closed
    if payload:
        settings.save_brief_settings(st, payload)
        _sync_task(cfg, st, before)
    if items is not None and items != before["items"]:
        with filelock.locked(cfg.paths.interests):
            cur = settings.load_interests(cfg.paths.interests)
            cur["briefing_items"] = items
            settings.save_interests(cfg.paths.interests, cur, st)
    after = _read_brief(cfg, st)
    diff_b = {k: before[k] for k in before if before[k] != after[k]}
    diff_a = {k: after[k] for k in diff_b}
    if not diff_b:
        return {"changed": False, "settings": after, "message": "바뀐 것이 없습니다.", "count": 0}
    label = {"time": "브리핑 시각", "items": "항목 수", "skip_closed": "휴장일 건너뛰기"}
    summ = ", ".join(f"{label[k]} {diff_b[k]} → {diff_a[k]}" for k in diff_b)
    rec = cfg.changes.add("update_briefing_settings", "brief_settings", summ, diff_b, diff_a, now=cfg.now())
    return {"changed": True, "change_id": rec["id"], "before": diff_b, "after": diff_a, "settings": after, "count": len(diff_b)}


# ───────────────────────── set_summarizer ─────────────────────────
def _collector_state(st: Store, data_dir) -> dict:
    """수집기 예약 상태(저장소·설정에서 판정). 작업 스케줄러를 못 물으면 registered=None."""
    try:
        reg = taskjob.default_registrar(data_dir).exists(taskjob.DEFAULT_NAME)
    except Exception as e:  # noqa: BLE001
        return {"registered": None, "error": type(e).__name__}
    return {"registered": bool(reg), "time": settings.read_brief_settings(st)["time"] if reg else None}


def set_summarizer(cfg: Config, st: Store, value: str) -> dict:
    """앱 설정 화면의 '요약 담당'과 같은 저장(settings.save_summarizer)과 같은 작업 스케줄러 맞추기(taskjob.sync_collector_task).
    어느 값이든 수집기를 브리핑 시각에 등록한다. 같은 값이어도 작업 맞추기는 다시 한다(작업이 지워졌을 때 되살림).
    mcp 로 바꾸다 등록이 실패하면 값을 되돌린다. app 이면 값은 그대로 두고 collector_task 로 "failed" 를 돌려준다."""
    if value not in schedule.SUMMARIZERS:
        raise ToolFail("요약 담당은 app 또는 mcp 입니다.")
    before = schedule.read_summarizer(st)
    raw_before = st.get(schedule.SUMMARIZER_KEY)      # 키가 없던 상태(None)면 실패했을 때 키를 지워 그대로 돌린다
    settings.save_summarizer(st, {"value": value})
    try:
        task = taskjob.sync_collector_task(st, cfg.paths.data_dir, restore={schedule.SUMMARIZER_KEY: raw_before})
    except taskjob.TaskError as e:
        raise ToolFail("작업 등록 실패: 설정을 바꾸지 않았습니다.") from e
    out: dict[str, Any] = {"summarizer": value, "before": before, "collector_task": task,
                           "collector": _collector_state(st, cfg.paths.data_dir), "brief_time": settings.read_brief_settings(st)["time"], "count": 1}
    if value == before:
        out.update(changed=False, message="이미 이 값입니다(수집기 예약만 다시 맞췄습니다).")
        return out
    rec = cfg.changes.add("set_summarizer", "summarizer", f"요약 담당 {before} → {value}", {"value": before}, {"value": value}, now=cfg.now())
    out.update(changed=True, change_id=rec["id"])
    if value == "mcp":
        out["next"] = "Claude 예약 작업이 필요합니다. get_setup_status 의 scheduled_task 에 든 시각과 지시문을 쓰세요."
    return out


# ───────────────────────── set_task_folder ─────────────────────────
NOT_EMPTY_MESSAGE = ("이 폴더를 예약 작업 폴더로 하면 이 폴더에서 여는 Claude 는 PFA 브리핑 도구 8개만 쓰고 파일 읽기·명령 실행을 못 한다. "
                     "다른 일에 쓰는 폴더면 빈 폴더를 새로 만들어 그 폴더에서 Claude 를 열고 다시 'PFA 설정해 줘'라고 하면 된다. "
                     "그래도 이 폴더를 쓰겠다고 사용자가 답하면 allow_nonempty=true 로 다시 부른다.")
TASK_FOLDER_NOTICE = ("지금부터 이 폴더의 대화는 PFA 브리핑 도구 8개만 쓰고 파일·명령 도구(Bash·Read 등)는 막힌다(지금 대화에도 곧바로 적용될 수 있다). "
                      "폴더 안을 파일 도구로 확인하려 하지 말고 이 응답을 믿는다. 이 응답의 scheduled_task 로 곧바로 예약 작업을 만든다. "
                      "설정을 바꾸려면 PFA 창이나 다른 폴더의 Claude 대화에서 한다.")


def set_task_folder(cfg: Config, st: Store, path: str, allow_nonempty: bool) -> dict:
    """지금 대화의 작업 폴더를 Claude 예약 작업 폴더로 정한다(앱의 폴더 고르기와 같은 함수 connect.choose_task_folder).
    비어 있지 않은 폴더는 allow_nonempty 가 아니면 쓰지 않고 거절 결과(refused, reason=not_empty)를 돌려준다. 그 밖의 거절은 오류 문장.
    성공하면 scheduled_task 를 통째로 돌려준다: 이 폴더의 대화에서는 일반 모드 도구(get_setup_status)가 사라질 수 있다."""
    prev_raw = st.get(connect.TASK_FOLDER_KEY, None)
    prev = Path(prev_raw) if isinstance(prev_raw, str) and prev_raw else None
    try:
        asked = Path(str(path).strip())
        was_ok = bool(prev is not None and asked.is_absolute() and connect.same_folder(prev, asked) and connect.task_folder_state(prev) == "ok")
    except OSError:
        was_ok = False
    try:
        r = connect.choose_task_folder(st, path, data_dir=cfg.paths.data_dir, allow_nonempty=allow_nonempty)
    except connect.ConnectError as e:
        if e.code == "not_empty":
            return {"changed": False, "refused": True, "reason": "not_empty", "folder": setup._home_masked(Path(str(path).strip())),
                    "contents": e.detail.get("contents", []), "more": e.detail.get("more", 0), "message": NOT_EMPTY_MESSAGE, "count": 0}
        raise ToolFail(f"예약 작업 폴더로 정하지 못했습니다({e.code}): {e}") from None
    folder = Path(r["folder"])
    state = connect.task_folder_state(folder)
    out: dict[str, Any] = {"changed": not was_ok, "folder": setup._home_masked(folder), "folder_state": state,
                           "previous_folder": setup._home_masked(Path(r["previous"])) if r["previous"] and not connect.same_folder(Path(r["previous"]), folder) else None,
                           "files": [".mcp.json", ".claude\\settings.json"], "notice": TASK_FOLDER_NOTICE,
                           "scheduled_task": setup.scheduled_task_info(cfg, settings.read_brief_settings(st)["time"], schedule.read_summarizer(st), str(folder)),
                           "count": 1}
    if out["previous_folder"]:
        out["removed_from_previous"] = len(r["removed"])
    if not was_ok:
        rec = cfg.changes.add("set_task_folder", "task_folder", f"예약 작업 폴더 {setup._home_masked(prev) if prev else '없음'} → {out['folder']}",
                              {"folder": str(prev) if prev else None}, {"folder": str(folder)}, now=cfg.now())
        out["change_id"] = rec["id"]
    return out


# ───────────────────────── set_channels ─────────────────────────
def _titles(known: dict[int, dict], ids: list[int]) -> list[str]:
    return [name(known[i]["title"]) for i in ids if i in known]


def set_channels(cfg: Config, st: Store, enable: list[str], disable: list[str]) -> dict:
    if not enable and not disable:
        raise ToolFail("켤 채널이나 끌 채널의 이름을 넣어 주세요(enable, disable).")
    known = settings.known_channels(st)
    by_title: dict[str, list[int]] = {}
    for i, c in known.items():
        by_title.setdefault((c["title"] or "").strip().casefold(), []).append(i)

    def resolve(names: list[str]) -> list[int]:
        out = []
        for n in names[:MAX_NAMES]:
            hits = by_title.get(" ".join(str(n).split()).casefold(), [])
            if len(hits) != 1:
                shown = [name(c["title"]) for c in known.values() if c["title"]][:30]
                why = "저장소가 아는 채널 중에 없습니다" if not hits else "같은 이름의 채널이 둘 이상이라 고를 수 없습니다(앱에서 바꿔 주세요)"
                raise ToolFail(f"'{name(n)[:40]}' 은(는) {why}. 새 채널 구독은 앱에서 합니다(open_settings screen=channels). 아는 채널: {', '.join(shown)}")
            out.append(hits[0])
        return out

    on, off = resolve(enable), resolve(disable)
    if set(on) & set(off):
        raise ToolFail("같은 채널을 켜고 끌 수 없습니다.")
    before = [c["id"] for c in st.selected_channels()]
    after = [i for i in before if i not in off] + [i for i in on if i not in before]
    if not after:
        raise ToolFail("채널을 모두 끌 수는 없습니다. 하나 이상 켜 두어야 합니다.")
    if after == before:
        return {"changed": False, "enabled": _titles(known, before), "message": "바뀐 것이 없습니다.", "count": 0}
    added = settings.select_channels(st, after, known)
    turned_on, turned_off = _titles(known, added), _titles(known, [i for i in before if i not in after])
    summ = " / ".join(x for x in (f"켬: {', '.join(turned_on)}" if turned_on else "", f"끔: {', '.join(turned_off)}" if turned_off else "") if x)
    rec = cfg.changes.add("set_channels", "channels", summ[:300], {"selected": before}, {"selected": after}, now=cfg.now())
    return {"changed": True, "change_id": rec["id"], "turned_on": turned_on, "turned_off": turned_off, "enabled": _titles(known, after),
            "note": "새로 켠 채널의 지난 7일 글은 수집기가 다음 실행 때 읽습니다.", "count": len(turned_on) + len(turned_off)}


# ───────────────────────── unmute ─────────────────────────
def unmute(cfg: Config, st: Store, names: list[str] | None) -> dict:
    muted = settings.list_muted(st, cfg.now())
    if not muted:
        return {"changed": False, "unmuted": [], "message": "숨긴 종목이 없습니다.", "count": 0}
    prev_reset = briefing.mute_reset_at(st)
    if not names:
        settings.unmute_all(st, cfg.now())
        rec = cfg.changes.add("unmute", "unmute", "숨긴 종목 모두 풀기: " + ", ".join(name(m["name"]) for m in muted)[:250],
                              {"mode": "all", "mute_reset_at": prev_reset}, {"mode": "all", "mute_reset_at": briefing.mute_reset_at(st)}, now=cfg.now())
        return {"changed": True, "change_id": rec["id"], "unmuted": [name(m["name"]) for m in muted], "count": len(muted)}
    by = {tagging.squash(m["name"]): m for m in muted}
    pick = []
    for n in names[:MAX_NAMES]:
        m = by.get(tagging.squash(n))
        if m is None:
            raise ToolFail(f"'{name(n)[:40]}' 은(는) 숨긴 종목이 아닙니다. 숨긴 종목: {', '.join(name(x['name']) for x in muted)}")
        pick.append(m)
    ids: list[int] = []
    for m in pick:
        ids += settings.unmute_one(st, m["id"], source="mcp", now=cfg.now())      # 자기가 넣은 줄 번호를 그대로 받는다
    rec = cfg.changes.add("unmute", "unmute", "숨김 풀기: " + ", ".join(name(m["name"]) for m in pick)[:250],
                          {"mode": "some", "feedback_ids": []}, {"mode": "some", "feedback_ids": ids, "names": [name(m["name"]) for m in pick]}, now=cfg.now())
    return {"changed": True, "change_id": rec["id"], "unmuted": [name(m["name"]) for m in pick], "count": len(pick)}


# ───────────────────────── undo_change ─────────────────────────
def _recent(cfg: Config, n: int = 10) -> list[dict]:
    return [{"id": c["id"], "at": kst_iso(c["ts"]), "tool": c["tool"], "summary": clip(c["summary"], 300), "undone": bool(c.get("undone"))}
            for c in cfg.changes.read()][-n:]


def undo_change(cfg: Config, st: Store, change_id: str | None) -> dict:
    if not change_id:
        return {"performed": False, "recent_changes": _recent(cfg), "count": 0,
                "message": "되돌릴 변경의 id(change_id)를 골라 다시 불러 주세요."}
    with cfg.changes.locked():        # 같은 변경을 동시에 되돌려도 한 번만(프로세스 안 잠금 + 데이터 폴더의 잠금 파일)
        return _undo_change(cfg, st, change_id)


def _undo_change(cfg: Config, st: Store, change_id: str) -> dict:
    c = cfg.changes.get(change_id.strip())
    if c is None:
        raise ToolFail("그런 변경 기록이 없습니다. change_id 없이 불러 최근 변경을 확인해 주세요.")
    if c.get("undone"):
        raise ToolFail("이미 되돌린 변경입니다.")
    kind, skipped = c["kind"], []
    try:
        if kind == "interests":
            with filelock.locked(cfg.paths.interests):
                cur = settings.load_interests(cfg.paths.interests)
                new = {k: list(cur[k]) for k in LISTS}
                for k in LISTS:
                    b, a = c["before"].get(k, []), c["after"].get(k, [])
                    added = [x for x in a if x not in b]
                    removed = [x for x in b if x not in a]
                    new[k] = [x for x in new[k] if x not in added] + [x for x in removed if x not in new[k]]
                    skipped += [f"{LIST_LABEL[k]} {x}" for x in added if x not in cur[k]]
                settings.save_interests(cfg.paths.interests, {**new, "briefing_items": cur["briefing_items"]}, st)
        elif kind == "brief_settings":
            now_v = _read_brief(cfg, st)
            restore = {}
            for k, v in c["before"].items():
                if now_v.get(k) == c["after"].get(k):
                    restore[k] = v
                else:
                    skipped.append(k)
            if "time" in restore or "skip_closed" in restore:
                prev = _read_brief(cfg, st)
                settings.save_brief_settings(st, {k: restore[k] for k in ("time", "skip_closed") if k in restore})
                _sync_task(cfg, st, prev)
            if "items" in restore:
                with filelock.locked(cfg.paths.interests):
                    cur = settings.load_interests(cfg.paths.interests)
                    cur["briefing_items"] = restore["items"]
                    settings.save_interests(cfg.paths.interests, cur, st)
        elif kind == "summarizer":
            cur = schedule.read_summarizer(st)
            if cur != c["after"].get("value"):
                skipped.append("요약 담당(그 뒤 다른 곳에서 바뀌어 건드리지 않음)")
            else:
                prev = c["before"].get("value")
                settings.save_summarizer(st, {"value": prev})
                try:
                    taskjob.sync_collector_task(st, cfg.paths.data_dir, restore={schedule.SUMMARIZER_KEY: cur})
                except taskjob.TaskError as e:
                    raise ToolFail("작업 맞추기 실패: 되돌리지 않았습니다.") from e
        elif kind == "channels":
            b, a = set(c["before"]["selected"]), set(c["after"]["selected"])
            cur = [x["id"] for x in st.selected_channels()]
            turned_on, turned_off = a - b, b - a
            new = [i for i in cur if i not in turned_on] + [i for i in c["before"]["selected"] if i in turned_off and i not in cur]
            skipped += [f"채널 {i}" for i in turned_on if i not in cur]
            if not new:
                raise ToolFail("되돌리면 켜진 채널이 하나도 없게 됩니다. 앱에서 직접 골라 주세요.")
            settings.select_channels(st, new)
        elif kind == "unmute":
            if c["before"].get("mode") == "all":
                # 지금 값이 그 변경의 결과와 같을 때만 되돌린다(그 뒤 앱에서 '다시 보기'를 눌렀다면 그것을 되돌리지 않는다)
                if briefing.mute_reset_at(st) == (c["after"].get("mute_reset_at") or ""):
                    st.put("mute_reset_at", c["before"].get("mute_reset_at") or "")
                else:
                    skipped.append("숨김 전체 풀기(그 뒤 숨김 설정이 다른 곳에서 바뀌어 건드리지 않음)")
            else:
                ids = [i for i in (c["after"].get("feedback_ids") or []) if isinstance(i, int)]
                if ids:
                    with st.tx(immediate=True) as db:
                        have = {r[0] for r in db.execute(f"SELECT id FROM feedback WHERE source = 'mcp' AND id IN ({','.join('?' * len(ids))})", ids)}
                        if have:
                            db.execute(f"DELETE FROM feedback WHERE id IN ({','.join('?' * len(have))})", list(have))
                        skipped += [f"평가 줄 {i}" for i in ids if i not in have]
        elif kind == "feedback":
            fid = c["after"].get("feedback_id")
            row = st.one("SELECT source FROM feedback WHERE id = ?", (fid,)) if isinstance(fid, int) else None
            if row is None or row["source"] != "mcp":
                skipped.append(f"평가 줄 {fid}")
            else:
                with st.tx(immediate=True) as db:
                    db.execute("DELETE FROM feedback WHERE id = ? AND source = 'mcp'", (fid,))
        else:
            raise ToolFail("되돌릴 수 없는 종류의 변경입니다.")
    except filelock.LockTimeout:
        raise ToolFail("관심 지도 파일을 다른 프로세스가 쓰는 중이라 되돌리지 못했습니다. 잠시 뒤 다시 시도해 주세요.") from None
    cfg.changes.mark_undone(c["id"], now=cfg.now())
    return {"performed": True, "undone": {"id": c["id"], "summary": clip(c["summary"], 300)},
            "not_restored": skipped, "count": 1,
            "message": ("그 뒤에 다른 곳(앱 등)에서 바뀐 항목은 건드리지 않았습니다." if skipped else "되돌렸습니다.")}


# ───────────────────────── open_settings ─────────────────────────
def open_settings(cfg: Config, screen: str) -> dict:
    if screen not in OPEN_TARGETS:
        raise ToolFail(f"화면은 {', '.join(OPEN_TARGETS)} 중 하나여야 합니다.")
    try:
        cfg.open_window(screen)
    except (OSError, ValueError, FileNotFoundError) as e:
        raise ToolFail(f"PFA 창을 띄우지 못했습니다: {e}") from None
    return {"requested": screen, "launched": True, "count": 1,
            "message": "PFA 창을 그 화면으로 띄웠습니다. 텔레그램 로그인·API 키, AI 계정, 알림 주소는 그 창에서 직접 바꿉니다."}
