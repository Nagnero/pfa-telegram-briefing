"""M2: 창 없는 수집기(collector.py), 요약 담당 설정, 텔레그램 클라이언트 모듈(tgclient.py), 작업 스케줄러(taskjob.py).

실제 텔레그램·실제 AI·실제 사용자 데이터는 쓰지 않는다: 가짜 텔레그램, 임시 데이터 폴더.
작업 스케줄러 시험(test_task_scheduler_roundtrip)은 PC 의 작업 스케줄러에 `PFA-test-` 이름의 작업을 잠깐 만들었다 지우므로
환경변수 PFA_TEST_TASKSCHED=1 일 때만 돈다.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pfa import collect, collector, lock, paths, schedule, settings, taskjob, tgclient, testing  # noqa: E402
from pfa.store import Store, now_iso  # noqa: E402

REAL_NOW = datetime.now(timezone.utc)
INTERESTS = {"stocks": ["삼성전자", "SK하이닉스"], "sectors": [], "macro": [], "briefing_items": 10}


async def _nosleep(_s):
    return None


def seed(tmp_path, *, summarizer: str | None = "mcp", skip_closed: bool = False, last_slot: datetime | None = None,
         setup_done: bool = True) -> paths.Paths:
    """첫 설정을 끝낸 저장소: 가짜 텔레그램의 채널을 고르고, 지난 브리핑 하나(시각 칸 last_slot)를 넣어 둔다."""
    p = paths.resolve(tmp_path / "data")
    st = Store(p.db)
    tg = tgclient.fake_client()
    st.set_selected([{"id": c.id, "title": c.title, "username": c.username} for c in tg.channels.values()])
    st.put("onboarded", True)
    if setup_done:
        st.put("first_collect_done", True)
    st.put("skip_closed", skip_closed)
    if summarizer:
        st.put("summarizer", summarizer)
    slot = last_slot or schedule.current_slot(REAL_NOW, "07:00") - timedelta(days=2)
    end = now_iso(REAL_NOW - timedelta(days=2))
    st.x("INSERT INTO runs(trigger, slot, status, window_start, window_end, started_at, finished_at) "
         "VALUES('first', ?, 'ready', ?, ?, ?, ?)", (now_iso(slot), now_iso(REAL_NOW - timedelta(days=3)), end, end, end))
    st.close()
    settings.write_interests(p.interests, settings.clean_interests(INTERESTS))
    return p


class FakeAI:
    """앱 서버가 주는 (AI 호출기, 쓸 AI 목록, 알림 보내기) 대신. 실제 backend/server.py 는 불러오지 않는다."""

    def __init__(self, backends=None):
        from pfa.llm import Backend
        self.llm, self.notified, self.loaded = CountingLLM(), [], 0
        self.backends = [Backend("claude", "sonnet", "Claude")] if backends is None else backends

    def __call__(self, p, st):
        self.loaded += 1
        return self.llm, lambda: self.backends, self.notified.append


def run_collector(p, *, now=None, client=None, load_ai=None):
    opener = tgclient.Opener(p.session_base, p.session_file, fake=True)
    return asyncio.run(collector.run(p, now=now, opener=opener, sleep=_nosleep, get_client=client, load_ai=load_ai or FakeAI()))


def runs(p):
    st = Store(p.db)
    try:
        return [dict(r) for r in st.q("SELECT id, status, trigger, slot, error, stats FROM runs ORDER BY id")]
    finally:
        st.close()


def kv(p, key):
    st = Store(p.db)
    try:
        return st.get(key)
    finally:
        st.close()


def hold_lock(p):
    """앱이 켜져 있는 것처럼 코어 잠금을 쥔다(이 프로세스의 CoreLock 상태를 건드리지 않게 직접)."""
    import msvcrt
    p.lock.parent.mkdir(parents=True, exist_ok=True)
    fh = open(p.lock, "a+b")
    fh.seek(0)
    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
    return fh


# ───────────────────────── 수집기의 갈래 ─────────────────────────
def test_collector_made_briefing_without_ai(tmp_path):
    p = seed(tmp_path)
    res = run_collector(p)
    assert res.code == collector.EXIT_MADE == 0 and res.detail == "ready_degraded"
    rs = runs(p)
    new = rs[-1]
    assert len(rs) == 2 and new["status"] == "ready_degraded" and new["trigger"] in ("schedule", "catchup")
    assert new["error"] == schedule.AWAITING_SUMMARY
    stats = json.loads(new["stats"])
    assert stats["summarizer"] == "mcp" and stats["awaiting_summary"] is True and stats["items"] >= 1
    st = Store(p.db)
    assert st.one("SELECT COUNT(*) FROM llm_calls")[0] == 0          # AI 를 부르지 않았다
    assert st.one("SELECT COUNT(*) FROM briefing_items WHERE run_id = ? AND kind = 'fallback'", (new["id"],))[0] >= 1
    assert st.get("last_collect_at")
    st.close()
    assert kv(p, "tg_login")["state"] == "ok" and kv(p, "tg_login")["by"] == "collector"
    assert kv(p, "collector_last")["result"] == "made" and kv(p, "collector_last")["run_id"] == new["id"]
    assert lock.CoreLock.acquire(p.lock)                                # 끝나면 잠금을 푼다
    lock.CoreLock.release()


def test_collector_app_running_backs_off(tmp_path):
    p = seed(tmp_path)
    fh = hold_lock(p)
    try:
        res = run_collector(p)
    finally:
        fh.close()
    assert res.code == collector.EXIT_APP_RUNNING == 3
    assert len(runs(p)) == 1 and kv(p, "tg_login") is None and kv(p, "collector_last") is None   # 아무것도 하지 않았다


@pytest.mark.parametrize("value", ["app", None, "엉뚱한 값"])
def test_collector_app_summarizer_makes_summarized_briefing_and_notifies(tmp_path, value):
    """요약 담당이 app(기본)이면 앱이 꺼져 있어도 수집기가 앱의 AI 로 요약한 브리핑을 만들고 알림을 보낸다."""
    p = seed(tmp_path, summarizer=value)
    ai = FakeAI()
    res = run_collector(p, load_ai=ai)
    assert res.code == collector.EXIT_MADE and res.detail == "ready" and not res.yielded
    new = runs(p)[-1]
    assert new["status"] == "ready" and new["error"] is None and new["trigger"] in ("schedule", "catchup")
    assert "awaiting_summary" not in json.loads(new["stats"])
    assert ai.loaded == 1 and ai.llm.n > 0 and ai.notified == [new["id"]]      # 알림은 만든 브리핑 번호로 한 번
    st = Store(p.db)
    assert st.one("SELECT COUNT(*) FROM llm_calls WHERE ok = 1")[0] > 0
    assert st.one("SELECT COUNT(*) FROM briefing_items WHERE run_id = ? AND kind = 'llm'", (new["id"],))[0] >= 1
    st.close()
    assert kv(p, "collector_last") == {**kv(p, "collector_last"), "result": "made", "run_id": new["id"]}
    assert run_collector(p, load_ai=ai).code == collector.EXIT_NOTHING and ai.loaded == 1   # 같은 시각 칸: AI 준비도 하지 않는다


def test_collector_mcp_summarizer_never_loads_app_ai(tmp_path):
    p = seed(tmp_path)
    ai = FakeAI()
    assert run_collector(p, load_ai=ai).code == collector.EXIT_MADE
    assert ai.loaded == 0 and ai.llm.n == 0 and ai.notified == []


def test_collector_app_ai_unavailable_still_saves_briefing_without_summary(tmp_path):
    """AI 를 준비하지 못하거나(불러오기 실패) 쓸 AI 가 없으면(로그인 안 됨) 요약 없는 브리핑을 저장한다: 앱에서 '다시 요약'."""
    def boom(p, st):
        raise RuntimeError("backend 없음")
    p = seed(tmp_path, summarizer="app")
    res = run_collector(p, load_ai=boom)
    assert res.code == collector.EXIT_MADE and res.detail == "ready_degraded"
    new = runs(p)[-1]
    assert new["status"] == "ready_degraded" and new["error"] and new["error"] != schedule.AWAITING_SUMMARY
    assert "awaiting_summary" not in json.loads(new["stats"])

    p2 = seed(tmp_path / "둘", summarizer="app")
    ai = FakeAI(backends=[])
    res2 = run_collector(p2, load_ai=ai)
    assert res2.code == collector.EXIT_MADE and res2.detail == "ready_degraded" and ai.llm.n == 0
    assert ai.notified == [runs(p2)[-1]["id"]]                                  # 요약 없이 만든 것도 앱처럼 알린다


@pytest.mark.parametrize("who", ["app", "mcp"])
def test_collector_yields_when_the_app_starts_while_reading(tmp_path, monkeypatch, who):
    """수집기가 도는 중에 앱이 켜지면(앱이 collector.stop 을 만든다) 하던 일을 멈추고 잠금을 푼다. 그 시각 칸은 앱이 다시 만든다."""
    monkeypatch.setattr(collector, "WATCH_SECONDS", 0.02)
    p = seed(tmp_path, summarizer=who)
    running, stop = lock.running_file(p.lock), lock.stop_file(p.lock)
    lock.mark(stop)                                                             # 지난번에 남은 요청: 시작할 때 지운다
    seen = {}

    async def client():
        seen["stale_stop_cleared"] = not stop.exists()
        seen["running_marked"] = running.read_text(encoding="ascii") == str(os.getpid())
        lock.mark(stop)                                                         # 앱이 켜져 비켜 달라고 한다
        await asyncio.sleep(30)
        raise AssertionError("멈추지 않았다")
    ai = FakeAI()
    t0 = time.time()
    res = run_collector(p, client=client, load_ai=ai)
    assert time.time() - t0 < 10
    assert seen == {"stale_stop_cleared": True, "running_marked": True}
    assert res.code == collector.EXIT_APP_RUNNING and res.yielded and res.detail == collector.YIELDED
    new = runs(p)[-1]
    assert new["id"] == res.run_id and new["status"] == "failed" and new["error"] == "중단되었습니다."
    assert ai.llm.n == 0 and ai.notified == []
    assert kv(p, "collector_last")["result"] == "app_running"
    assert not running.exists() and stop.exists()                               # 요청 파일은 만든 쪽(앱)이 지운다
    assert lock.CoreLock.acquire(p.lock)                                        # 잠금은 풀려 있다: 앱이 잡는다
    lock.CoreLock.release()
    lock.unmark(stop)
    assert run_collector(p, load_ai=ai).code == collector.EXIT_MADE             # 중단된 칸은 다음에(또는 앱이) 다시 만든다


def test_collector_yields_while_preparing_ai_and_while_summarizing(tmp_path, monkeypatch):
    monkeypatch.setattr(collector, "WATCH_SECONDS", 0.02)
    p = seed(tmp_path, summarizer="app")
    stop = lock.stop_file(p.lock)

    def slow_load(p_, st):
        lock.mark(stop)
        time.sleep(0.3)
        return FakeAI()(p_, st)
    res = run_collector(p, load_ai=slow_load)
    assert res.code == collector.EXIT_APP_RUNNING and res.yielded and res.run_id is None and len(runs(p)) == 1   # 시작도 하지 않았다
    lock.unmark(stop)

    class SlowLLM:
        n = 0

        def __call__(self, *a, **k):
            SlowLLM.n += 1
            lock.mark(stop)                                                     # 요약하는 중에 앱이 켜진다
            time.sleep(0.5)
            return {"ok": False, "error": "AI 오류", "text": ""}
    ai = FakeAI()
    ai.llm = SlowLLM()
    exits = []
    opener = tgclient.Opener(p.session_base, p.session_file, fake=True)
    res = asyncio.run(collector.run(p, opener=opener, sleep=_nosleep, load_ai=ai, hard_exit=exits.append))
    assert res.yielded and exits == [collector.EXIT_APP_RUNNING] and SlowLLM.n >= 1   # main 은 여기서 프로세스를 끝낸다(_die)
    assert ai.notified == []
    lock.unmark(stop)


def test_collector_slot_already_made(tmp_path):
    p = seed(tmp_path, last_slot=schedule.current_slot(REAL_NOW, "07:00"))
    called = []

    async def client():
        called.append(1)
        return testing.corpus_telegram()
    res = run_collector(p, client=client)
    assert res.code == 2 and not called and len(runs(p)) == 1


def test_collector_skips_closed_day_then_makes_when_setting_off(tmp_path):
    sat = datetime(2026, 12, 12, 0, 30, tzinfo=timezone.utc)                   # 토요일 09:30 KST
    fri_slot = schedule.current_slot(datetime(2026, 12, 11, 0, 30, tzinfo=timezone.utc), "07:00")
    p = seed(tmp_path, skip_closed=True, last_slot=fri_slot)                 # 금요일 칸은 이미 있다 → 토요일 칸은 건너뜀
    assert run_collector(p, now=sat).code == 2 and len(runs(p)) == 1
    st = Store(p.db)
    st.put("skip_closed", False)
    st.close()
    assert run_collector(p, now=sat).code == 0 and len(runs(p)) == 2


def test_collector_all_channels_failed_makes_no_briefing(tmp_path):
    p = seed(tmp_path)
    tg = tgclient.fake_client()
    for cid in tg.channels:
        tg.fail[cid] = ConnectionError("채널 읽기 실패")

    async def client():
        return tg
    res = run_collector(p, client=client)
    assert res.code == collector.EXIT_FAILED == 1
    rs = runs(p)
    assert rs[-1]["status"] == "failed" and "모두 못 읽음" in rs[-1]["error"]
    assert not [r for r in rs[1:] if r["status"] in ("ready", "ready_degraded")]
    assert kv(p, "collector_last")["result"] == "failed"


def test_collector_partial_failure_makes_briefing_and_counts_failed_channels(tmp_path):
    p = seed(tmp_path)
    tg = tgclient.fake_client()
    first = next(iter(tg.channels))
    tg.fail[first] = ConnectionError("채널 읽기 실패")

    async def client():
        return tg
    res = run_collector(p, client=client)
    assert res.code == 0 and res.channels_failed == 1
    stats = json.loads(runs(p)[-1]["stats"])
    assert stats["collect_failed"] == 1 and stats["failed_channels"] == [tg.channels[first].title]


def test_collector_login_lost_is_recorded_and_fails(tmp_path):
    p = seed(tmp_path)

    async def client():
        raise tgclient.NotLoggedIn("텔레그램 로그인 필요")
    res = run_collector(p, client=client)
    assert res.code == 1 and "로그인" in res.detail
    login = kv(p, "tg_login")
    assert login["state"] == "logged_out" and login["by"] == "collector" and login["at"]
    assert runs(p)[-1]["status"] == "failed"


def test_collector_login_lost_while_reading_channels(tmp_path):
    from telethon import errors
    p = seed(tmp_path)
    tg = tgclient.fake_client()
    for cid in tg.channels:
        tg.fail[cid] = errors.AuthKeyUnregisteredError(request=None)

    async def client():
        return tg
    assert run_collector(p, client=client).code == 1
    assert kv(p, "tg_login")["state"] == "logged_out"


def test_collector_offline_is_not_login_lost(tmp_path):
    p = seed(tmp_path)

    async def client():
        raise ConnectionError("네트워크 없음")
    assert run_collector(p, client=client).code == 1
    assert kv(p, "tg_login") is None


def test_collector_before_first_setup_does_nothing(tmp_path):
    p = seed(tmp_path, setup_done=False)
    # 첫 수집을 아직 하지 않은 저장소(커서도 없음): 첫 수집·검토는 앱의 일
    assert run_collector(p).code == 2 and len(runs(p)) == 1
    assert run_collector(paths.resolve(tmp_path / "없는 폴더")).code == 2         # 저장소 파일이 없으면 만들지도 않는다
    assert not (tmp_path / "없는 폴더" / "pfa.db").exists()


def test_main_writes_utf8_log_without_post_text_and_returns_code(tmp_path, monkeypatch):
    p = seed(tmp_path)
    monkeypatch.setattr(collect, "GAP_SECONDS", 0)
    monkeypatch.delenv("PFA_FAKE_TG", raising=False)
    monkeypatch.setenv("PFA_FAKE_TG", "0")                  # main 이 --fake-tg 로 켜고 monkeypatch 가 되돌린다
    code = collector.main(["--data-dir", str(p.data_dir), "--fake-tg"])
    assert code == 0
    text = (p.data_dir / "logs" / collector.LOG_NAME).read_text(encoding="utf-8")
    assert "수집기 시작" in text and "브리핑" in text and "끝: made" in text
    for secret in ("삼성전자", "SK하이닉스", "한빛전자"):
        assert secret not in text
    assert collector.main(["--data-dir", str(p.data_dir), "--fake-tg"]) == 2      # 같은 시각 칸을 또 돌리면 할 일 없음
    assert "끝: nothing" in (p.data_dir / "logs" / collector.LOG_NAME).read_text(encoding="utf-8")


# ───────────────────────── 요약 담당 ─────────────────────────
def test_summarizer_setting_read_validate_write():
    st = Store(":memory:")
    assert settings.read_summarizer_settings(st) == {"value": "app", "options": ["app", "mcp"]}
    assert settings.save_summarizer(st, {"value": "mcp"}) == "mcp"
    assert settings.read_summarizer_settings(st)["value"] == "mcp" and st.get("summarizer") == "mcp"
    for bad in ({"value": "codex"}, {"value": None}, {}, {"value": ["mcp"]}):
        with pytest.raises(settings.SettingsError) as e:
            settings.save_summarizer(st, bad)
        assert e.value.status == 400
    assert settings.read_summarizer_settings(st)["value"] == "mcp"            # 틀린 값은 바꾸지 않는다
    st.put("summarizer", "엉뚱")
    assert settings.read_summarizer_settings(st)["value"] == "app"            # 읽을 때는 기본값으로


class CountingLLM:
    def __init__(self):
        self.inner, self.n = testing.FakeLLM(), 0

    def __call__(self, *a, **k):
        self.n += 1
        return self.inner(*a, **k)


def _pipeline(st, tg, llm):
    from pfa.llm import Backend

    async def client():
        return tg
    return schedule.Pipeline(st, get_client=client, caller=llm, get_backends=lambda: [Backend("claude", "sonnet")],
                             get_interests=lambda: INTERESTS, sleep=_nosleep)


@pytest.mark.parametrize("who,trigger,ai_called", [
    ("app", "schedule", True), ("app", "catchup", True),
    ("mcp", "schedule", False), ("mcp", "catchup", False),
    ("mcp", "manual", True),          # 사용자가 누르는 수동 만들기는 mcp 여도 앱의 AI
])
def test_app_schedule_calls_ai_unless_mcp(who, trigger, ai_called):
    st = Store(":memory:")
    tg = tgclient.fake_client()
    st.set_selected([{"id": c.id, "title": c.title, "username": c.username} for c in tg.channels.values()])
    st.put("onboarded", True)
    st.put("summarizer", who)
    llm = CountingLLM()
    pl = _pipeline(st, tg, llm)

    async def go():
        pl.start("brief", trigger)
        await pl.task
    asyncio.run(go())
    r = st.one("SELECT status, error, stats FROM runs ORDER BY id DESC LIMIT 1")
    assert (llm.n > 0) is ai_called
    if ai_called:
        assert r["status"] == "ready" and "awaiting_summary" not in json.loads(r["stats"])
    else:
        assert r["status"] == "ready_degraded" and r["error"] == schedule.AWAITING_SUMMARY
        assert json.loads(r["stats"])["awaiting_summary"] is True
        assert pl.last["ok"] is True and pl.last["error"] is None           # 실패로 알리지 않는다


def test_resummarize_uses_ai_even_when_mcp():
    st = Store(":memory:")
    tg = tgclient.fake_client()
    st.set_selected([{"id": c.id, "title": c.title, "username": c.username} for c in tg.channels.values()])
    st.put("onboarded", True)
    st.put("summarizer", "mcp")
    llm = CountingLLM()
    pl = _pipeline(st, tg, llm)

    async def go():
        pl.start("brief", "schedule")
        await pl.task
        assert llm.n == 0
        rid = pl.last["run_id"]
        pl.start("brief", "resummarize", run_id=rid)
        await pl.task
        return rid
    rid = asyncio.run(go())
    assert llm.n > 0
    assert st.one("SELECT status FROM runs WHERE id = ?", (rid,))["status"] == "ready"


# ───────────────────────── 텔레그램 클라이언트 모듈 ─────────────────────────
def test_tgclient_fake_and_note_login(monkeypatch):
    monkeypatch.setenv("PFA_FAKE_TG_DELAY", "0.25")
    monkeypatch.delenv("PFA_FAKE_TG_FEED", raising=False)
    c = tgclient.fake_client()
    assert c.delay == 0.25 and c.feed is None and len(c.channels) >= 5
    assert tgclient.fake_enabled({"PFA_FAKE_TG": "1"}) and not tgclient.fake_enabled({})
    st = Store(":memory:")
    assert tgclient.read_login(st) is None
    assert tgclient.note_login(st, "logged_out", "collector") is True
    at = tgclient.read_login(st)["at"]
    assert tgclient.note_login(st, "logged_out", "app") is False and tgclient.read_login(st)["at"] == at   # 같은 상태는 다시 쓰지 않는다
    assert tgclient.note_login(st, "ok", "app") and tgclient.read_login(st)["state"] == "ok"


def test_tgclient_opener_real_path_needs_keys_and_session(tmp_path, monkeypatch):
    monkeypatch.setattr(tgclient, "load_keys", lambda service=None: None)
    p = paths.resolve(tmp_path)
    op = tgclient.Opener(p.session_base, p.session_file, fake=False)
    with pytest.raises(tgclient.NoKeys):
        asyncio.run(op.get_client())
    monkeypatch.setattr(tgclient, "load_keys", lambda service=None: (12345678, "0" * 32))
    with pytest.raises(tgclient.NotLoggedIn):                                  # 세션 파일 없음
        asyncio.run(op.get_client())
    p.session_file.write_bytes(b"")
    made = {}

    class Offline:
        def __init__(self, base, api_id, api_hash, **kw):
            made.update(base=base, id=api_id, kw=kw)

        def is_connected(self):
            return False

        async def connect(self):
            raise ConnectionError("오프라인")

        async def disconnect(self):
            return None
        session = type("S", (), {"close": lambda s: None})()
    op = tgclient.Opener(p.session_base, p.session_file, fake=False, factory=Offline)
    with pytest.raises(ConnectionError):
        asyncio.run(op.get_client())
    assert made["base"] == str(p.session_base) and made["id"] == 12345678 and made["kw"] == {"flood_sleep_threshold": 120}
    assert op.client is None                                                   # 반쯤 연결된 것은 버린다


# ───────────────────────── 작업 스케줄러 ─────────────────────────
def test_main_hard_exit_only_when_run_as_program(tmp_path, monkeypatch):
    """`python -m pfa.collector` 로 돌 때만 비켜 주며 프로세스를 끝낸다(_die). 함수로 부르면 끝내지 않는다."""
    src = Path(collector.__file__).read_text(encoding="utf-8")
    assert "sys.exit(main(hard_exit=_die))" in src
    died = []
    monkeypatch.setattr(collector.os, "_exit", died.append)
    monkeypatch.setattr(collector.logging, "shutdown", lambda: None)
    collector._die(collector.EXIT_APP_RUNNING)
    assert died == [3]


def test_taskjob_xml_and_command(tmp_path):
    xml = taskjob.build_xml("07:00", tmp_path / "데이터", fake_tg=True, today=datetime(2026, 12, 9, 12, 0, tzinfo=schedule.KST))
    assert "<ScheduleByDay>" in xml and "<StartWhenAvailable>true" in xml and "<Hidden>true" in xml
    assert "<ExecutionTimeLimit>PT1H</ExecutionTimeLimit>" in xml               # 글 읽기 + AI 요약까지 할 시간
    assert "pythonw.exe" in xml.lower() or "python.exe" in xml.lower()
    assert "-m pfa.collector" in xml and "--fake-tg" in xml and "--data-dir" in xml
    start = taskjob.local_start("07:00", datetime(2026, 12, 9, 12, 0, tzinfo=schedule.KST))
    assert start == datetime(2026, 12, 9, 7, 0, tzinfo=schedule.KST).astimezone().replace(tzinfo=None)
    with pytest.raises(taskjob.TaskError):
        taskjob.build_xml("25:00")
    with pytest.raises(taskjob.TaskError):
        taskjob.check_name("a b; calc")
    with pytest.raises(taskjob.TaskError):
        taskjob.require_test_name(taskjob.DEFAULT_NAME)
    exe, args, cwd = taskjob.command()
    assert Path(cwd, "pfa", "collector.py").is_file() and args == "-X utf8 -m pfa.collector"


@pytest.mark.skipif(os.environ.get("PFA_TEST_TASKSCHED") != "1" or os.name != "nt", reason="PFA_TEST_TASKSCHED=1 일 때만(작업 스케줄러에 시험 작업을 잠깐 만든다)")
def test_task_scheduler_roundtrip(tmp_path):
    name = taskjob.require_test_name(f"{taskjob.TEST_PREFIX}{uuid.uuid4().hex[:8]}")
    p = seed(tmp_path)
    try:
        argv = taskjob.register("07:00", name=name, data_dir=p.data_dir, fake_tg=True)
        print("register:", "schtasks", *argv)
        assert taskjob.exists(name)
        i0 = taskjob.info(name)
        print("info after register:", i0)
        assert i0["hidden"] is True and i0["state"] == "Ready"
        taskjob.register("08:30", name=name, data_dir=p.data_dir, fake_tg=True)       # 시각이 바뀌면 덮어쓴다
        assert taskjob.exists(name)
        taskjob.run_now(name)
        deadline = time.time() + 180
        info = None
        while time.time() < deadline:
            time.sleep(2)
            info = taskjob.info(name)
            if info and info["state"] == "Ready" and info["last_result"] != 267011 and not info["last_run"].startswith("1999"):
                break
        print("info after run:", info)
        assert info and info["last_result"] == collector.EXIT_MADE
        assert [r["status"] for r in runs(p)][-1] == "ready_degraded"
        assert (p.data_dir / "logs" / collector.LOG_NAME).is_file()
    finally:
        removed = taskjob.unregister(name)
        print("unregister:", removed, "exists after:", taskjob.exists(name))
    assert not taskjob.exists(name)
