"""도구 한 번의 공통 틀: 저장소 열기(읽기 전용/쓰기, 마이그레이션 없음) → 실행 → 비밀 가리기 → 호출 기록 → 글자+구조화 출력.

오류: 모델이 읽고 고칠 수 있는 오류만 ToolError 로 낸다(문장은 비밀을 가린 뒤). 예상 못 한 예외는 종류 이름만 알리고 자세한 내용은 stderr 로그에.
확인 요청(elicitation)은 쓰지 않는다: 지원하지 않는 클라이언트에서 호출이 통째로 실패한다. 확정은 Claude 앱의 도구 호출 승인에 맡긴다.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import time
from contextlib import contextmanager
from typing import Any, Callable, Iterator

from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, TextContent

from .. import briefing, filelock, settings
from ..store import Store, StoreNotReady
from .config import Config
from .shape import HARD_CHARS, freshness

log = logging.getLogger("pfa.mcp")


class ToolFail(Exception):
    """도구가 모델에게 알릴 오류 문장(그대로 ToolError 가 된다)."""


@contextmanager
def open_store(cfg: Config, write: bool) -> Iterator[Store]:
    st = Store.open_write(cfg.paths.db) if write else Store.open_readonly(cfg.paths.db)
    try:
        yield st
    finally:
        st.close()


def collect_ids(obj: Any, out: set[int]) -> None:
    """출력 속의 글 번호(근거의 id 'm123')를 모은다 — '받은 적 있는 번호'."""
    if isinstance(obj, dict):
        v = obj.get("id")
        if isinstance(v, str) and v[:1] == "m" and v[1:].isdigit() and ("excerpt" in obj or "body" in obj):
            out.add(int(v[1:]))
        for x in obj.values():
            collect_ids(x, out)
    elif isinstance(obj, list):
        for x in obj:
            collect_ids(x, out)


def reply(cfg: Config, payload: dict) -> CallToolResult:
    data = cfg.scrub(payload)
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if len(text) > HARD_CHARS:
        raise ToolFail("응답이 너무 커서 보내지 않습니다. 범위를 좁히거나(구역·기간·개수) 쪽(part)을 나눠 받아 주세요.")
    ids: set[int] = set()
    collect_ids(data, ids)
    cfg.delivered |= ids
    return CallToolResult(content=[TextContent(type="text", text=text)], structured_content=data)


SETUP_HINT = " 설정이 끝났는지 모르겠으면 get_setup_status 로 다음 할 일을 확인하세요."


def run_tool(cfg: Config, name: str, fn: Callable[[Store], dict], *, write: bool = False, store: bool = True,
             fresh: bool = True, wait: tuple[Callable[[dict], bool], float, float] | None = None) -> CallToolResult:
    """fn(store) → 출력 dict. 'count' 키가 있으면 호출 기록의 결과 건수가 된다. store=False: 저장소를 열지 않는 도구(open_settings, get_setup_status).
    wait=(다시 할지 판정, 총 대기 초, 한 번 쉬는 초): 판정이 참이면 저장소를 닫은 채 cfg.sleep 으로 쉬었다가 다시 한다(기다리는 동안 저장소를 붙잡지 않는다).
    총 대기는 쉰 시간의 합이며, 호출 기록은 한 번만 남는다."""
    t0 = time.perf_counter()
    err: str | None = None
    count: int | None = None
    try:
        waited = 0.0
        while True:
            if store:
                with open_store(cfg, write) as st:
                    payload = fn(st)
                    if fresh and not write:
                        payload = {**payload, **freshness(st, cfg.now())}
            else:
                payload = fn(None)  # type: ignore[arg-type]
            if wait is None or not wait[0](payload) or waited >= wait[1]:
                break
            step = min(wait[2], wait[1] - waited)
            cfg.sleep(step)
            waited += step
        if waited:
            payload = {**payload, "waited_seconds": round(waited)}
        count = payload.get("count") if isinstance(payload.get("count"), int) else None
        return reply(cfg, payload)
    except StoreNotReady as e:
        err = "not_ready"
        raise ToolError(cfg.scrub(str(e)) + SETUP_HINT) from None
    except (ToolFail, settings.SettingsError, briefing.SummaryRefused) as e:
        err = "refused"
        msg = e.message if isinstance(e, settings.SettingsError) else str(e)
        raise ToolError(cfg.scrub(msg)) from None
    except filelock.LockTimeout:
        err = "file_busy"
        raise ToolError("설정 파일을 다른 프로세스가 쓰는 중이라 처리하지 못했습니다. 잠시 뒤 다시 시도해 주세요.") from None
    except sqlite3.OperationalError as e:
        err = "db_busy" if "lock" in str(e).lower() or "busy" in str(e).lower() else "db_error"
        log.warning("%s: %s", name, e)
        raise ToolError("저장소가 다른 프로세스(앱·수집기)에서 쓰이는 중이라 지금은 처리하지 못했습니다. 잠시 뒤 다시 시도해 주세요."
                        if err == "db_busy" else "저장소를 읽지 못했습니다.") from None
    except ToolError:
        err = "refused"
        raise
    except Exception as e:  # noqa: BLE001 — 내용은 로그에만, 모델에는 종류만
        err = type(e).__name__
        log.exception("%s 실패", name)
        raise ToolError(f"도구 안에서 오류가 났습니다({type(e).__name__}). PFA 앱을 한 번 켜서 상태를 확인해 주세요.") from None
    finally:
        cfg.calls.add(name, int((time.perf_counter() - t0) * 1000), count, err is None, cfg.restricted, err)
