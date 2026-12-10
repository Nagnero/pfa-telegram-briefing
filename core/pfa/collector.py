"""창 없는 수집기: 한 번 돌고 끝나는 프로그램. Windows 작업 스케줄러가 브리핑 시각에 실행한다(taskjob.py).

    python -m pfa.collector [--data-dir 폴더] [--fake-tg]

하는 일: 글을 모으고 '요약 없는 브리핑'(코드가 고른 항목과 근거)을 저장한다. 요약은 그 뒤 Claude 예약 작업이 MCP 로 쓴다.
새 규칙은 없다. 일정 판정은 `schedule.Pipeline.tick` 그대로(시각 칸이 이미 있으면 건너뜀·휴장일 건너뛰기·모든 채널을 못 읽으면
브리핑 없음·일부만 실패하면 만들고 못 읽은 채널 수를 stats 에 남김)이고, AI 를 부르지 않는 것만 다르다.

차례: 코어 잠금(앱이 켜져 있으면 물러남) → 요약 담당이 mcp 인가(아니면 아무것도 안 함) → 첫 설정을 끝냈는가(첫 수집·검토·첫 브리핑은 앱의 일)
→ Pipeline.tick 한 번.

종료 코드(작업 스케줄러의 '마지막 실행 결과'로 보인다):
    0  브리핑을 만들었다(일부 채널이 실패했어도)
    1  실패(모든 채널을 못 읽음·텔레그램 로그인 풀림·연결 실패·그 밖의 오류)
    2  할 일 없음(요약 담당이 app · 이 시각 칸의 브리핑이 이미 있음 · 휴장일 · 첫 설정 전)
    3  앱이 켜져 있어 물러남(앱이 같은 일을 한다)

기록: <데이터 폴더>/logs/collector.log (UTF-8, 1MB 넘으면 돌려 쓴다). 글 본문·종목 이름은 남기지 않는다(번호와 개수만).
텔레그램 로그인 상태는 저장소 settings.tg_login 에 남긴다(tgclient.note_login).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import logging.handlers
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import briefing, lock, paths as paths_mod, schedule, settings, tgclient
from .store import Store, now_iso

log = logging.getLogger("pfa.collector")

EXIT_MADE, EXIT_FAILED, EXIT_NOTHING, EXIT_APP_RUNNING = 0, 1, 2, 3
EXIT_NAMES = {EXIT_MADE: "made", EXIT_FAILED: "failed", EXIT_NOTHING: "nothing", EXIT_APP_RUNNING: "app_running"}
LOG_NAME = "collector.log"
LAST_KEY = "collector_last"   # 저장소 설정: {"at", "result", "code", "run_id"} — 수집기가 마지막으로 끝난 모습


def log_dir(p: paths_mod.Paths) -> Path:
    return p.data_dir / "logs"


def setup_logging(p: paths_mod.Paths) -> Callable[[], None]:
    """logs/collector.log 에 UTF-8 로. 돌려주는 함수를 부르면 되돌린다."""
    d = log_dir(p)
    d.mkdir(parents=True, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(d / LOG_NAME, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger("pfa")
    old_level = root.level
    root.addHandler(h)
    root.setLevel(logging.INFO)

    def undo() -> None:
        root.removeHandler(h)
        root.setLevel(old_level)
        h.close()
    return undo


def explain(e: BaseException) -> str:
    """오류를 한 구절로. 예외 문구에 글 내용이 섞일 수 있어 종류만 쓴다. 로그인이 풀린 오류는 저장소에도 남기는 쪽(run)이 따로 본다."""
    if isinstance(e, (tgclient.NotLoggedIn, *tgclient.LOGGED_OUT)):
        return "텔레그램 로그인 필요"
    if isinstance(e, tgclient.NoKeys):
        return "텔레그램 API 키 없음"
    if isinstance(e, (OSError, asyncio.TimeoutError)):
        return "텔레그램 연결 실패"
    return type(e).__name__


class Result:
    def __init__(self, code: int, detail: str = "", run_id: int | None = None, channels_failed: int = 0):
        self.code, self.detail, self.run_id, self.channels_failed = code, detail, run_id, channels_failed

    @property
    def name(self) -> str:
        return EXIT_NAMES[self.code]

    def __repr__(self) -> str:
        return f"Result({self.name}, {self.detail!r}, run_id={self.run_id})"


def _first_setup_done(pl: schedule.Pipeline) -> bool:
    """첫 수집·검토·첫 브리핑까지 끝났는가. 그 전은 화면이 있는 앱이 한다(채널 확인·검토 화면)."""
    st = pl.store
    return bool(st.get("onboarded", False) and st.selected_channels() and pl.collected_once() and not pl.review_pending
                and st.one("SELECT 1 FROM runs WHERE status IN ('ready', 'ready_degraded') LIMIT 1") is not None)


async def run(p: paths_mod.Paths, *, now: datetime | None = None, opener: tgclient.Opener | None = None,
              sleep: Callable[[float], Any] = asyncio.sleep, get_client: Callable[[], Any] | None = None) -> Result:
    """수집기 한 번. 잠금을 잡고, 끝나면 푼다. opener/get_client 는 시험이 바꿔 끼우는 자리."""
    if not lock.CoreLock.acquire(p.lock):
        log.info("앱(또는 다른 코어)이 켜져 있어 물러납니다")
        return Result(EXIT_APP_RUNNING, "앱이 켜져 있음")
    st: Store | None = None
    opener = opener or tgclient.Opener(p.session_base, p.session_file)
    try:
        if not p.db.is_file():
            log.info("저장소가 아직 없습니다: 할 일 없음")
            return Result(EXIT_NOTHING, "저장소 없음")
        st = Store(p.db)
        try:
            n = briefing.recover_interrupted(st)   # 코어 잠금을 잡았으니 다른 코어는 없다: 죽은 작업의 '만드는 중' 표시를 정리
            if n:
                log.info("중단된 작업 표시 %d건을 정리했습니다", n)
        except Exception:
            log.exception("중단된 작업 정리 실패")
        res = await _run(p, st, opener, now, sleep, get_client)
        try:
            st.put(LAST_KEY, {"at": now_iso(), "result": res.name, "code": res.code, "run_id": res.run_id})
        except Exception:
            log.exception("마지막 실행 기록 실패")
        return res
    finally:
        await opener.close()
        if st is not None:
            st.close()
        lock.CoreLock.release()


async def _run(p: paths_mod.Paths, st: Store, opener: tgclient.Opener, now: datetime | None, sleep, get_client) -> Result:
    who = schedule.read_summarizer(st)
    if who != "mcp":
        log.info("요약 담당이 %s: 할 일 없음", who)
        return Result(EXIT_NOTHING, f"요약 담당 {who}")
    lost: list[str] = []

    def note(state: str) -> None:
        try:
            tgclient.note_login(st, state, "collector")
        except Exception:
            log.exception("로그인 상태 기록 실패")

    base = get_client or opener.get_client

    async def client():
        try:
            c = await base()
        except tgclient.NotLoggedIn:
            lost.append("logged_out")
            note("logged_out")
            raise
        except tgclient.LOGGED_OUT:
            lost.append("logged_out")
            note("logged_out")
            raise
        except tgclient.NoKeys:
            lost.append("none")
            note("none")
            raise
        if not lost:
            note("ok")
        return c

    def explain_(e: BaseException) -> str:
        if isinstance(e, tgclient.LOGGED_OUT) and "logged_out" not in lost:  # 채널을 읽다가 풀린 것을 알았다
            lost.append("logged_out")
            note("logged_out")
        return explain(e)

    pl = schedule.Pipeline(st, get_client=client, caller=None, get_backends=lambda: [],
                           get_interests=lambda: settings.load_interests(p.interests), explain=explain_, sleep=sleep)
    if not _first_setup_done(pl):
        log.info("첫 설정(첫 수집·검토·첫 브리핑)이 끝나지 않았습니다: 할 일 없음")
        return Result(EXIT_NOTHING, "첫 설정 전")
    job = pl.tick(now)
    if job is None:
        log.info("만들 차례인 시각 칸이 없습니다(이미 만들었거나 휴장일): 할 일 없음")
        return Result(EXIT_NOTHING, "이 시각 칸은 할 일 없음")
    log.info("브리핑을 만듭니다(trigger=%s)", job.trigger)
    await pl.task
    last = pl.last or {}
    run_id = last.get("run_id")
    if not last.get("ok"):
        log.error("실패: %s", last.get("error"))
        return Result(EXIT_FAILED, str(last.get("error") or "실패"), run_id)
    row = st.one("SELECT status, stats FROM runs WHERE id = ?", (run_id,)) if run_id else None
    if row is None or row["status"] not in ("ready", "ready_degraded"):
        log.error("브리핑이 저장되지 않았습니다(run %s)", run_id)
        return Result(EXIT_FAILED, "브리핑 저장 안 됨", run_id)
    stats = json.loads(row["stats"] or "{}")
    nfail = int(stats.get("collect_failed") or 0)
    log.info("브리핑 %s 저장(상태 %s): 새 글 %d건, 항목 %s개, 채널 %d곳 중 %d곳 못 읽음", run_id, row["status"],
             last.get("new_messages") or 0, stats.get("items"), last.get("channels") or 0, nfail)
    return Result(EXIT_MADE, row["status"], run_id, nfail)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pfa.collector", description="창 없는 PFA 수집기(한 번 돌고 끝)")
    ap.add_argument("--data-dir", help="데이터 폴더(기본: PFA_DATA_DIR 또는 %%LOCALAPPDATA%%\\PFA)")
    ap.add_argument("--fake-tg", action="store_true", help="가짜 텔레그램(시험 전용)")
    args = ap.parse_args(argv)
    if args.fake_tg:
        os.environ["PFA_FAKE_TG"] = "1"
    p = paths_mod.resolve(args.data_dir)
    undo = None
    try:
        undo = setup_logging(p)
        log.info("수집기 시작 · 데이터 폴더 %s", p.data_dir)
        res = asyncio.run(run(p))
        log.info("끝: %s (코드 %d)", res.name, res.code)
        return res.code
    except BaseException as e:
        if isinstance(e, KeyboardInterrupt):
            raise
        try:
            log.exception("수집기가 죽었습니다")
        except Exception:
            pass
        return EXIT_FAILED
    finally:
        if undo:
            undo()


if __name__ == "__main__":
    sys.exit(main())
