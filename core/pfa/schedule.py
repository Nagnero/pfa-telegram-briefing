"""작업 순서와 일정: 수집(첫 회 7일 / 이어 읽기), 브리핑(수집 → 요약), 정한 시각의 자동 실행.

한 번에 작업 하나(텔레그램 클라이언트가 하나라서). 자동 실행은 앱이 켜져 있을 때 30초마다 tick(),
앱이 꺼져 있을 때는 작업 스케줄러가 브리핑 시각에 띄우는 수집기(collector.py)가 같은 tick() 을 한 번 부른다:
- 첫 실행을 끝냈고(onboarded) 아직 한 번도 수집하지 않았으면 → 첫 수집(채널별 7일). 끝나면 검토 대기(review_pending).
- 검토를 확정하면(review_done) → 첫 브리핑을 곧바로.
- 그 뒤: 가장 최근 '브리핑 시각'(기본 07:00, 한국 시간)이 마지막 브리핑의 시각 칸보다 뒤면 → 수집 후 브리핑.
  꺼져 있다 켜져서 여러 날을 놓쳐도 가장 최근 1회만 만든다(시각 칸이 하나뿐이므로).
- 실패하면 10분 동안 자동으로 다시 하지 않는다(수동 '새 글 읽고 만들기'는 언제나).
- 브리핑 전 글 읽기가 모든 채널에서 실패하면(연결 실패·로그인 풀림) 브리핑을 만들지 않는다(runs.status = 'failed', 10분 뒤 다시).
  일부 채널만 실패하면 만들고 브리핑에 '못 읽은 채널 수'를 남긴다(stats.collect_failed, failed_channels).
  last_collect_at 은 한 채널이라도 읽었을 때만 바꾼다(사이드바의 '읽기 정상 · 시각').
- 수동으로 만들 때 새로 읽은 글까지 합쳐 지난 브리핑 뒤의 글이 0건이면 브리핑을 만들지 않는다(runs.status = 'skipped').
  정한 시각의 브리핑은 0건이어도 만든다(날마다 한 장).
- 휴장일 건너뛰기(설정, 기본 켬): 토·일과 holidays.KRX_HOLIDAYS 의 날에는 정한 시각의 브리핑을 만들지 않는다.
  범위는 지난 브리핑 뒤로 저장된 글이라, 월요일 브리핑이 금요일 브리핑 뒤의 글을 모두 담는다.
- 채널 화면에서 새로 넣은 채널은 그 채널만 7일치를 읽는다(trigger 'channels').
- 요약 없이 만든 브리핑은 '다시 요약'(trigger 'resummarize')으로 같은 범위를 다시 요약한다(글 읽기 없음).
- 브리핑을 새로 만들면(첫·수동·정한 시각·놓친 것, 새 글 없음으로 건너뛴 것과 다시 요약은 빼고) on_brief(run_id) 를 한 번 부른다(웹훅 알림).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from . import briefing, collect, holidays, tagging
from .llm import Backend, Caller
from .store import Store, now_iso, parse_iso

log = logging.getLogger("pfa.schedule")
KST = timezone(timedelta(hours=9))
DEFAULT_TIME = "07:00"
RETRY_AFTER = timedelta(minutes=10)
TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
# 요약 담당(저장소 설정 'summarizer'): app = 앱이 AI 로 요약(기본), mcp = Claude 예약 작업이 MCP 로 읽어 요약
SUMMARIZER_KEY = "summarizer"
SUMMARIZERS = ("app", "mcp")
DEFAULT_SUMMARIZER = "app"
NO_AI_TRIGGERS = ("schedule", "catchup", "first")   # first: AI 로그인 없이 첫 설정을 끝낸 Claude 예약 작업 사용자의 첫 브리핑
AWAITING_SUMMARY = briefing.AWAITING_SUMMARY
TIME_CHANGED_KEY = "brief_time_changed_at"   # 브리핑 시각을 마지막으로 바꾼 순간(settings.save_brief_settings 가 남긴다)


def read_summarizer(store: Store) -> str:
    v = store.get(SUMMARIZER_KEY, DEFAULT_SUMMARIZER)
    return v if v in SUMMARIZERS else DEFAULT_SUMMARIZER


def current_slot(now: datetime, hhmm: str) -> datetime:
    """now 이전(포함) 가장 최근의 브리핑 시각(UTC)."""
    m = TIME_RE.match(hhmm or "") or TIME_RE.match(DEFAULT_TIME)
    h, mi = int(m.group(1)), int(m.group(2))
    local = now.astimezone(KST)
    slot = local.replace(hour=h, minute=mi, second=0, microsecond=0)
    if slot > local:
        slot -= timedelta(days=1)
    return slot.astimezone(timezone.utc)


def next_slot(now: datetime, hhmm: str) -> datetime:
    return current_slot(now, hhmm) + timedelta(days=1)


def due_slot(store: Store, now: datetime, hhmm: str, skip_closed: bool = False) -> str | None:
    """만들 차례인 시각 칸(ISO). 이미 그 칸의(또는 더 뒤의) 브리핑이 있으면 None.
    skip_closed 면 휴장일의 칸은 건너뛰고 그 앞의 가장 최근 영업일 칸을 본다: 금요일 칸을 놓치고 토요일에 켜면 금요일 것 하나를 만든다."""
    cur = current_slot(now, hhmm)
    if skip_closed:
        for _ in range(14):
            if not holidays.market_closed(cur.astimezone(KST).date()):
                break
            cur -= timedelta(days=1)
        else:
            return None
    slot = now_iso(cur)
    changed = store.get(TIME_CHANGED_KEY)
    if isinstance(changed, str) and slot <= changed:
        return None   # 시각을 바꾼 순간 이미 지나 있던 칸: 바꾼 시각은 다음 번부터
    last = store.one("SELECT MAX(slot) AS s FROM runs WHERE status IN ('ready', 'ready_degraded')")
    if last and last["s"] and last["s"] >= slot:
        return None
    return slot


def next_open_slot(now: datetime, hhmm: str, skip_closed: bool) -> datetime:
    """사이드바의 '다음 브리핑': 휴장일을 건너뛴 다음 시각 칸."""
    nxt = next_slot(now, hhmm)
    for _ in range(14):
        if not skip_closed or not holidays.market_closed(nxt.astimezone(KST).date()):
            return nxt
        nxt += timedelta(days=1)
    return nxt


def all_failed_reason(p: collect.Progress) -> str:
    """모든 채널을 못 읽었을 때 한 구절: '채널 12곳 모두 못 읽음 · 사유'. 채널마다 사유가 같으면 한 번, 다르면 가장 흔한 것과 '외'."""
    reasons = [w.split(": ", 1)[1].strip() for w in p.warnings if ": " in w]
    n = p.total or len(p.failed)
    head = f"채널 {n}곳 모두 못 읽음"
    if not reasons:
        return head
    common = max(dict.fromkeys(reasons), key=reasons.count)
    kinds = len(set(reasons))
    return f"{head} · {common}" + (f" 외 {kinds - 1}가지" if kinds > 1 else "")


@dataclass
class Job:
    kind: str                 # collect | brief
    trigger: str              # first | schedule | catchup | manual | channels
    only: list[int] | None = None   # 이 채널만 읽는다(새로 넣은 채널)
    phase: str = "collect"    # collect | summarize
    progress: collect.Progress = field(default_factory=collect.Progress)
    run_id: int | None = None
    started_at: str = field(default_factory=now_iso)

    def public(self) -> dict:
        p = self.progress
        return {"kind": self.kind, "trigger": self.trigger, "phase": self.phase, "done": p.done, "total": p.total,
                "current": p.current, "run_id": self.run_id, "started_at": self.started_at, "new_messages": p.new_messages,
                "step_done": p.step_done, "step_total": p.step_total}


class Pipeline:
    def __init__(self, store: Store, *, get_client: Callable[[], Awaitable[Any]], caller: Caller | None,
                 get_backends: Callable[[], list[Backend]], get_interests: Callable[[], dict],
                 explain: Callable[[BaseException], str] = str, sleep=asyncio.sleep,
                 on_brief: Callable[[int], None] | None = None):
        self.store = store
        self.on_brief = on_brief  # 브리핑을 새로 만든 뒤(다시 요약 빼고) 그 번호로 한 번: 웹훅 알림
        self.get_client = get_client
        self.caller = caller
        self.get_backends = get_backends
        self.get_interests = get_interests
        self.explain = explain
        self.sleep = sleep
        self.job: Job | None = None
        self.task: asyncio.Task | None = None
        self.last: dict | None = None        # 마지막으로 끝난 작업 {kind, ok, error, warnings, finished_at}
        self.failed_at: datetime | None = None
        self.loop_task: asyncio.Task | None = None

    # ── 설정 ──
    def brief_time(self) -> str:
        t = self.store.get("brief_time", DEFAULT_TIME)
        return t if isinstance(t, str) and TIME_RE.match(t) else DEFAULT_TIME

    def skip_closed(self) -> bool:
        return bool(self.store.get("skip_closed", True))

    def summarizer(self) -> str:
        return read_summarizer(self.store)

    def no_ai(self, trigger: str) -> bool:
        """이 브리핑을 AI 없이(요약 없는 브리핑으로) 저장하는가. 요약 담당이 mcp 일 때 정한 시각·놓친 브리핑·첫 브리핑만.
        수동 만들기·다시 요약은 담당과 관계없이 앱의 AI 를 쓴다."""
        return trigger in NO_AI_TRIGGERS and self.summarizer() == "mcp"

    @property
    def review_pending(self) -> bool:
        return bool(self.store.get("review_pending", False))

    def collected_once(self) -> bool:
        """첫 수집을 끝냈는가. 첫 수집을 시작하면 first_collect_started, 끝나면 first_collect_done 을 남긴다
        (도중에 앱을 닫았다 켜면 채널 몇 곳만 읽었어도 끝난 것으로 보지 않고 첫 수집을 이어 한다: 채널 확인을 건너뛰지 않게).
        두 값이 없는 예전 저장소는 채널 하나라도 첫 읽기를 마쳤으면 끝난 것으로 본다."""
        if self.store.get("first_collect_done", False):
            return True
        if self.store.get("first_collect_started", False):
            return False
        return self.store.one("SELECT 1 FROM cursors WHERE first_done_at IS NOT NULL LIMIT 1") is not None

    def busy(self) -> bool:
        return self.task is not None and not self.task.done()

    def sync_interests(self) -> None:
        tagging.sync_entities(self.store, self.get_interests())

    # ── 작업 ──
    def start(self, kind: str, trigger: str, only: list[int] | None = None, run_id: int | None = None) -> Job:
        if self.busy():
            raise RuntimeError("busy")
        self.job = Job(kind, trigger, only=only, run_id=run_id)
        if trigger == "resummarize":
            self.job.phase = "summarize"
        self.task = asyncio.create_task(self._run(self.job))
        return self.job

    async def _resummarize(self, job: Job) -> str | None:
        def step(i: int, n: int) -> None:
            job.progress.step_done, job.progress.step_total = i, n
        n = int(self.get_interests().get("briefing_items") or 10)
        rr = await asyncio.to_thread(briefing.run_briefing, self.store, self.caller, self.get_backends(), trigger="resummarize",
                                     slot=None, items_cap=n, run_id=job.run_id, resummarize=True, on_step=step)
        return rr.error

    async def _run(self, job: Job) -> None:
        ok, err, skipped = True, None, None
        try:
            self.sync_interests()
            if job.trigger == "resummarize":
                err = await self._resummarize(job)
                return
            first = not self.collected_once()
            if first and job.kind == "collect":
                self.store.put("first_collect_started", True)
            if job.kind == "brief":
                job.run_id = self.store.x("INSERT INTO runs(trigger, slot, status, phase, started_at) VALUES(?, ?, 'running', 'collect', ?)",
                                          (job.trigger, now_iso(current_slot(datetime.now(timezone.utc), self.brief_time())), now_iso()))
            conn_err = None
            try:
                client = await self.get_client()
                await collect.collect(self.store, client, job.progress, sleep=self.sleep, explain=self.explain,
                                      only=set(job.only) if job.only else None)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # 텔레그램 연결 자체 실패(오프라인, 로그인 풀림)
                if job.kind == "collect":
                    raise
                conn_err = self.explain(e)
                log.warning("브리핑 전 수집 실패: %s", e)
            p = job.progress
            if conn_err or (p.total and p.ok_channels == 0):
                # 한 곳도 읽지 못했다: 브리핑을 만들지 않는다(밤사이 글이 빠진 빈 브리핑이 범위를 가져가지 않게)
                if conn_err:
                    p.warnings.append(conn_err)
                    raise RuntimeError(conn_err)
                raise RuntimeError(all_failed_reason(p))
            if p.ok_channels:
                self.store.put("last_collect_at", now_iso())
            if first and p.ok_channels:
                self.store.put("first_collect_done", True)
            if job.kind == "collect":
                if first:
                    self.store.put("review_pending", True)
            elif job.trigger == "manual" and await asyncio.to_thread(briefing.window_messages, self.store) == 0:
                # 지난 브리핑 뒤로 새 글이 없다: 같은 내용의 빈 브리핑을 또 만들지 않는다
                skipped = "no_new"
                self.store.x("UPDATE runs SET status = 'skipped', phase = NULL, finished_at = ?, stats = ? WHERE id = ?",
                             (now_iso(), json.dumps({"messages_in": 0}), job.run_id))
            else:
                job.phase = "summarize"

                def step(i: int, n: int) -> None:
                    p.step_done, p.step_total = i, n
                n = int(self.get_interests().get("briefing_items") or 10)
                no_ai = self.no_ai(job.trigger)  # 요약 담당이 mcp 면 정한 시각·놓친 브리핑은 AI 를 부르지 않는다
                rr = await asyncio.to_thread(
                    briefing.run_briefing, self.store, None if no_ai else self.caller, [] if no_ai else self.get_backends(),
                    trigger=job.trigger, slot=None, items_cap=n, run_id=job.run_id, on_step=step)
                if p.failed or no_ai:
                    st = self.store.one("SELECT stats FROM runs WHERE id = ?", (job.run_id,))
                    s = json.loads(st["stats"] or "{}")
                    if p.failed:
                        s["collect_failed"] = len(p.failed)
                        s["failed_channels"] = list(p.failed)
                    if no_ai and int(s.get("calls") or 0) > 0:
                        # 요약 재료가 있을 때만 요약 대기. 글이 없거나 관심사에 맞는 글이 없어 재료가 0개면
                        # 요약 담당이 앱일 때와 같은 빈 브리핑이다(Claude 가 저장할 것이 없다)
                        s["summarizer"] = "mcp"
                        s["awaiting_summary"] = True
                    self.store.x("UPDATE runs SET stats = ? WHERE id = ?", (json.dumps(s, ensure_ascii=False), job.run_id))
                if no_ai:
                    if rr.status == "ready_degraded":
                        self.store.x("UPDATE runs SET error = ? WHERE id = ?", (AWAITING_SUMMARY, job.run_id))
                    err = None  # 일부러 요약하지 않은 것이라 실패로 알리지 않는다
                else:
                    err = rr.error
                if self.on_brief and rr.status in ("ready", "ready_degraded"):
                    try:
                        self.on_brief(job.run_id)  # 보내기는 뒤에서 돈다. 실패해도 브리핑은 그대로
                    except Exception:
                        log.exception("브리핑 알림 시작 실패")
        except asyncio.CancelledError:
            if job.run_id and job.trigger != "resummarize":
                self.store.x("UPDATE runs SET status = 'failed', phase = NULL, error = ? WHERE id = ? AND status = 'running'",
                             ("중단되었습니다.", job.run_id))
            raise
        except Exception as e:
            ok, err = False, (str(e) if isinstance(e, RuntimeError) else self.explain(e))
            log.exception("작업 실패(%s)", job.kind)
            if job.run_id and job.trigger != "resummarize":
                self.store.x("UPDATE runs SET status = 'failed', phase = NULL, finished_at = ?, error = ? WHERE id = ? AND status = 'running'",
                             (now_iso(), err, job.run_id))
            if job.trigger != "resummarize":
                self.failed_at = datetime.now(timezone.utc)
        finally:
            self.last = {"kind": job.kind, "trigger": job.trigger, "ok": ok, "error": err, "warnings": list(job.progress.warnings),
                         "finished_at": now_iso(), "run_id": job.run_id, "new_messages": job.progress.new_messages,
                         "channels": job.progress.total, "failed": list(job.progress.failed),
                         "ok_channels": job.progress.ok_channels, "skipped": skipped}
            if self.job is job:
                self.job = None

    def review_done(self) -> Job | None:
        self.store.put("review_pending", False)
        if not self.busy() and self.store.one("SELECT 1 FROM runs WHERE status IN ('ready', 'ready_degraded') LIMIT 1") is None:
            return self.start("brief", "first")
        return None

    def tick(self, now: datetime | None = None) -> Job | None:
        """자동 실행 판정 한 번. 시작한 작업이 있으면 돌려준다."""
        now = now or datetime.now(timezone.utc)
        if self.busy() or not self.store.get("onboarded", False) or not self.store.selected_channels():
            return None
        if self.failed_at and now - self.failed_at < RETRY_AFTER:
            return None
        if not self.collected_once():
            return self.start("collect", "first")
        if self.review_pending:
            return None
        has_run = self.store.one("SELECT 1 FROM runs WHERE status IN ('ready', 'ready_degraded') LIMIT 1") is not None
        if not has_run:
            return self.start("brief", "first")
        slot = due_slot(self.store, now, self.brief_time(), self.skip_closed())
        if slot:
            late = now - (parse_iso(slot) or now) > timedelta(minutes=10)
            return self.start("brief", "catchup" if late else "schedule")
        return None

    async def loop(self, every: float = 30.0) -> None:
        while True:
            try:
                self.tick()
            except Exception:
                log.exception("일정 확인 실패")
            await asyncio.sleep(every)

    def status(self) -> dict:
        now = datetime.now(timezone.utc)
        return {"job": self.job.public() if self.job else None, "last": self.last, "review_pending": self.review_pending,
                "brief_time": self.brief_time(), "skip_closed": self.skip_closed(),
                "next_at": now_iso(next_open_slot(now, self.brief_time(), self.skip_closed())),
                "last_collect_at": self.store.get("last_collect_at")}

    async def stop(self) -> None:
        for t in (self.loop_task, self.task):
            if t and not t.done():
                t.cancel()
                try:
                    await t
                except BaseException:
                    pass
