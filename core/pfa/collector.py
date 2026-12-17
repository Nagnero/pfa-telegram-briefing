"""창 없는 수집기: 한 번 돌고 끝나는 프로그램. Windows 작업 스케줄러가 브리핑 시각에 실행한다(taskjob.py).

    python -m pfa.collector [--data-dir 폴더] [--fake-tg]

하는 일: 앱이 꺼져 있어도 정한 시각의 브리핑이 생기게 한다. 글을 모으고, 요약 담당에 따라
- app: 앱이 켜져 있을 때와 같은 AI(이 PC 에 로그인된 claude·codex CLI)로 요약한 브리핑을 저장하고 알림을 보낸다.
  AI 호출 코드는 앱 서버(backend/server.py)의 것을 빌린다(load_app_ai). AI 가 없거나 실패하면 요약 없는 브리핑(앱에서 '다시 요약').
- mcp: '요약 없는 브리핑'(코드가 고른 항목과 근거)을 저장한다. 요약은 그 뒤 Claude 예약 작업이 MCP 로 쓴다.
새 규칙은 없다. 일정 판정은 `schedule.Pipeline.tick` 그대로다(시각 칸이 이미 있으면 건너뜀·휴장일 건너뛰기·모든 채널을 못 읽으면
브리핑 없음·일부만 실패하면 만들고 못 읽은 채널 수를 stats 에 남김).

차례: 코어 잠금(앱이 켜져 있으면 물러남) → 첫 설정을 끝냈는가(첫 수집·검토·첫 브리핑은 앱의 일) → 만들 차례인 시각 칸이 있는가
→ (app) AI 준비 → Pipeline.tick 한 번 → (app) 알림.
도는 동안 앱이 켜지면 비켜 준다: 앱이 만든 lock.stop_file 을 보면 하던 일을 멈추고 잠금을 풀며, 그 시각 칸의 브리핑은 앱이 만든다.

종료 코드(작업 스케줄러의 '마지막 실행 결과'로 보인다):
    0  브리핑을 만들었다(일부 채널이 실패했어도, AI 가 실패해 요약 없이 만들었어도)
    1  실패(모든 채널을 못 읽음·텔레그램 로그인 풀림·연결 실패·그 밖의 오류)
    2  할 일 없음(이 시각 칸의 브리핑이 이미 있음 · 휴장일 · 첫 설정 전)
    3  앱이 켜져 있어 물러남(앱이 같은 일을 한다). 도는 중에 앱이 켜져 비켜 준 것도 같다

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

from . import briefing, lock, paths as paths_mod, runtime, schedule, settings, tgclient
from .store import Store, now_iso

log = logging.getLogger("pfa.collector")

EXIT_MADE, EXIT_FAILED, EXIT_NOTHING, EXIT_APP_RUNNING = 0, 1, 2, 3
EXIT_NAMES = {EXIT_MADE: "made", EXIT_FAILED: "failed", EXIT_NOTHING: "nothing", EXIT_APP_RUNNING: "app_running"}
LOG_NAME = "collector.log"
LAST_KEY = "collector_last"   # 저장소 설정: {"at", "result", "code", "run_id"} — 수집기가 마지막으로 끝난 모습
WATCH_SECONDS = 0.5           # 앱이 비켜 달라고 했는지(lock.stop_file) 보는 간격
YIELDED = "앱이 켜져 비켜 줌"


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
    def __init__(self, code: int, detail: str = "", run_id: int | None = None, channels_failed: int = 0, yielded: bool = False):
        self.code, self.detail, self.run_id, self.channels_failed = code, detail, run_id, channels_failed
        self.yielded = yielded   # 도는 중에 앱이 켜져 멈췄다(뒤에서 돌던 AI 호출이 남아 있을 수 있다)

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


def load_app_ai(p: paths_mod.Paths, st: Store) -> tuple[Callable[..., dict], Callable[[], list], Callable[[int], None]]:
    """요약 담당이 app 일 때 쓸 (AI 호출기, 쓸 AI 목록, 알림 보내기). 앱 서버 폴더(backend)의 collector_ai 가 준다:
    AI 를 부르는 방법·로그인 갈래·알림이 앱이 켜져 있을 때와 같은 코드다. core 가 backend 를 불러오는 곳은 여기 하나뿐이다
    (AI CLI 호출 코드가 backend/server.py 에 있다). 설치된 앱(resources/pfa)과 저장소 모두 backend 는 core 옆에 있다."""
    backend = runtime.locate().core_dir.parent / "backend"
    os.environ["PFA_DATA_DIR"] = str(p.data_dir)   # 앱 서버 모듈이 같은 데이터 폴더를 보게(불러올 때 한 번 읽는다)
    if str(backend) not in sys.path:
        sys.path.insert(0, str(backend))
    import collector_ai  # type: ignore[import-not-found]
    return collector_ai.attach(st)


async def _watch(aw: Any, stop: Path) -> bool:
    """aw 가 끝날 때까지 기다린다. 그 사이 앱이 켜져 비켜 달라고 하면(stop 파일) 기다리기를 그만두고 True."""
    fut = asyncio.ensure_future(aw)
    while not fut.done():
        if stop.exists():
            return True
        await asyncio.wait({fut}, timeout=WATCH_SECONDS)
    return False


async def run(p: paths_mod.Paths, *, now: datetime | None = None, opener: tgclient.Opener | None = None,
              sleep: Callable[[float], Any] = asyncio.sleep, get_client: Callable[[], Any] | None = None,
              load_ai: Callable[..., Any] | None = None, hard_exit: Callable[[int], Any] | None = None) -> Result:
    """수집기 한 번. 잠금을 잡고, 끝나면 푼다. opener/get_client/load_ai 는 시험이 바꿔 끼우는 자리.
    hard_exit(종료 코드): 앱에 비켜 줄 때 잠금을 푼 뒤 부른다. 뒤에서 돌던 AI 호출(스레드)을 기다리지 않고 프로세스를 끝내는 자리(main)."""
    if not lock.CoreLock.acquire(p.lock):
        log.info("앱(또는 다른 코어)이 켜져 있어 물러납니다")
        return Result(EXIT_APP_RUNNING, "앱이 켜져 있음")
    st: Store | None = None
    opener = opener or tgclient.Opener(p.session_base, p.session_file)
    running, stop = lock.running_file(p.lock), lock.stop_file(p.lock)
    res: Result | None = None
    try:
        lock.unmark(stop)        # 지난번에 남은 요청은 지금 것이 아니다
        lock.mark(running)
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
        res = await _run(p, st, opener, now, sleep, get_client, load_ai or load_app_ai, stop)
        try:
            st.put(LAST_KEY, {"at": now_iso(), "result": res.name, "code": res.code, "run_id": res.run_id})
        except Exception:
            log.exception("마지막 실행 기록 실패")
    finally:
        await opener.close()
        if st is not None:
            st.close()
        lock.unmark(running)
        lock.CoreLock.release()
    if res.yielded:
        log.info("앱이 켜져 하던 일을 멈추고 물러납니다")
        if hard_exit is not None:
            hard_exit(res.code)
    return res


async def _run(p: paths_mod.Paths, st: Store, opener: tgclient.Opener, now: datetime | None, sleep, get_client,
               load_ai: Callable[..., Any], stop: Path) -> Result:
    who = schedule.read_summarizer(st)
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
    if schedule.due_slot(st, now or datetime.now(timezone.utc), pl.brief_time(), pl.skip_closed()) is None:
        log.info("만들 차례인 시각 칸이 없습니다(이미 만들었거나 휴장일): 할 일 없음")
        return Result(EXIT_NOTHING, "이 시각 칸은 할 일 없음")
    made: list[int] = []
    notify: Callable[[int], None] | None = None
    if who == "app":
        # AI 준비(설치·로그인 확인에 CLI 를 몇 번 부른다)는 스레드에서. 실패하면 요약 없는 브리핑으로 저장한다(앱에서 '다시 요약')
        loading = asyncio.ensure_future(asyncio.to_thread(load_ai, p, st))
        if await _watch(loading, stop):
            return Result(EXIT_APP_RUNNING, YIELDED, yielded=True)
        try:
            pl.caller, pl.get_backends, notify = loading.result()
            pl.on_brief = made.append
            log.info("요약할 AI: %s", ", ".join(f"{b.pid}({b.model})" for b in pl.get_backends()) or "없음")
        except Exception:
            log.exception("앱의 AI 를 준비하지 못했습니다: 요약 없는 브리핑으로 저장합니다")
    job = pl.tick(now)
    if job is None:
        log.info("만들 차례인 시각 칸이 없습니다(이미 만들었거나 휴장일): 할 일 없음")
        return Result(EXIT_NOTHING, "이 시각 칸은 할 일 없음")
    log.info("브리핑을 만듭니다(trigger=%s, 요약 담당=%s)", job.trigger, who)
    if await _watch(pl.task, stop):
        await pl.stop()          # 만들던 브리핑은 '중단'으로 남고, 켜진 앱이 같은 시각 칸을 다시 만든다
        return Result(EXIT_APP_RUNNING, YIELDED, job.run_id, yielded=True)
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
    if last.get("error"):
        log.warning("요약 실패: %s", last.get("error"))   # 짧은 상태값(AI 로그인 필요·한도 …). 브리핑은 요약 없이 저장됐다
    res = Result(EXIT_MADE, row["status"], run_id, nfail)
    if notify is not None:
        for rid in made:         # 알림은 브리핑을 저장한 뒤에. 보내는 동안에도 앱이 켜지면 비켜 준다(브리핑은 이미 있다)
            sending = asyncio.ensure_future(asyncio.to_thread(notify, rid))
            if await _watch(sending, stop):
                res.yielded = True
                break
            if sending.exception() is not None:
                log.error("브리핑 알림 실패: %s", type(sending.exception()).__name__)
    return res


def _die(code: int) -> None:
    """앱에 비켜 줄 때의 끝내기: 뒤에서 도는 AI 호출(스레드)을 기다리면 몇 분이 걸리고 그 사이 앱과 같은 저장소에 쓴다.
    기다리지 않고 프로세스를 끝낸다. 도는 중인 claude·codex 는 작업 개체(backend/winjob.bind_self)가 함께 끝낸다."""
    log.info("끝: %s (코드 %d)", EXIT_NAMES[code], code)
    logging.shutdown()
    os._exit(code)


def main(argv: list[str] | None = None, hard_exit: Callable[[int], Any] | None = None) -> int:
    """hard_exit 는 프로그램으로 돌 때만 준다(아래 __main__). 시험이 이 함수를 직접 부를 때는 프로세스를 끝내지 않는다."""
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
        res = asyncio.run(run(p, hard_exit=hard_exit))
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
    sys.exit(main(hard_exit=_die))
