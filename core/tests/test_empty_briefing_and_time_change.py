"""0.2.2: (1) 요약할 재료가 없는 브리핑은 '요약 대기'가 아니다(저장·읽기 모두), (2) 브리핑 시각을 바꾸는 것만으로는 브리핑이 만들어지지 않는다.

실제 텔레그램·AI·Claude 는 쓰지 않는다: 가짜 텔레그램, 임시 저장소.
"""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mcp_support as M  # noqa: E402
from pfa import briefing, schedule, settings, tgclient  # noqa: E402
from pfa.mcpserver import setup  # noqa: E402
from pfa.store import Store, now_iso  # noqa: E402

KST = timezone(timedelta(hours=9))


# ───────────────────────── 문제 1: 재료 없는 브리핑 ─────────────────────────
async def _nosleep(_s):
    return None


def _mcp_pipeline(st, tg):
    async def client():
        return tg
    return schedule.Pipeline(st, get_client=client, caller=None, get_backends=lambda: [], get_interests=lambda: {}, sleep=_nosleep)


def _make(trigger="schedule", *, no_groups: bool, no_posts: bool, monkeypatch) -> tuple[Store, dict]:
    st = Store(":memory:")
    tg = tgclient.fake_client()
    st.set_selected([{"id": c.id, "title": c.title, "username": c.username} for c in tg.channels.values()])
    st.put("onboarded", True)
    st.put("summarizer", "mcp")
    if no_groups:
        monkeypatch.setattr(briefing, "select", lambda *a, **k: [])      # 글은 있으나 요약에 넘길 묶음이 없다
    if no_posts:
        async def nothing(*a, **k):
            return None
        monkeypatch.setattr(schedule.collect, "collect", nothing)        # 글을 하나도 읽지 않는다
    pl = _mcp_pipeline(st, tg)

    async def go():
        pl.start("brief", trigger)
        await pl.task
    asyncio.run(go())
    return st, dict(st.one("SELECT * FROM runs ORDER BY id DESC LIMIT 1"))


@pytest.mark.parametrize("no_groups,no_posts", [(False, True), (True, False)])
def test_no_material_briefing_is_not_awaiting(monkeypatch, no_groups, no_posts):
    st, r = _make(no_groups=no_groups, no_posts=no_posts, monkeypatch=monkeypatch)
    stats = json.loads(r["stats"])
    assert r["status"] == "ready" and r["error"] is None and stats["calls"] == 0 and stats["groups"] == 0
    assert "awaiting_summary" not in stats                          # 요약 담당이 앱일 때의 빈 브리핑과 같은 모양
    assert briefing.briefing_view(st, r["id"])["stats"].get("awaiting_summary") in (None, False)


def test_material_briefing_still_awaiting(monkeypatch):
    st, r = _make(no_groups=False, no_posts=False, monkeypatch=monkeypatch)
    stats = json.loads(r["stats"])
    assert r["status"] == "ready_degraded" and r["error"] == schedule.AWAITING_SUMMARY and stats["awaiting_summary"] is True and stats["calls"] > 0
    assert briefing.briefing_view(st, r["id"])["stats"]["awaiting_summary"] is True


def _legacy_empty(data: Path, *, status: str, error: str | None) -> None:
    """0.2.1 이 남긴 '요약 대기 + 재료 0개' 기록: 범위의 글 6건, 묶음 6개, 그룹 0개."""
    st = Store.open_write(data / "pfa.db")
    st.x("DELETE FROM briefing_items WHERE run_id = 1")
    stats = {"messages_in": 6, "clusters": 6, "groups": 0, "calls": 0, "summarizer": "mcp", "awaiting_summary": True, "items": 0}
    st.x("UPDATE runs SET status = ?, error = ?, stats = ?, max_message_id = 0 WHERE id = 1", (status, error, json.dumps(stats)))
    st.close()


def _signal(data: Path) -> bool:
    st = Store.open_write(data / "pfa.db")
    st.put("summarizer", "mcp")
    st.close()
    r = M.Session(data).ok("get_setup_status")
    step = next(s for s in r["steps"] if s["key"] == "claude_scheduled_task")
    return step["detail"]["latest_briefing_awaiting_summary"]


@pytest.mark.parametrize("status,error", [("ready", None), ("ready_degraded", schedule.AWAITING_SUMMARY)])
def test_legacy_awaiting_without_material_reads_as_not_awaiting(tmp_path, status, error):
    data = M.make_data_dir(tmp_path / "pfa")
    _legacy_empty(data, status=status, error=error)
    r = M.Session(data).ok("get_briefing")
    assert r["mode"] == "empty" and r["awaiting_summary"] is False and r["briefing"]["awaiting_summary"] is False
    assert r["groups"] == [] and r["count"] == 0 and r["nothing_to_summarize"] is True
    assert "요약할 글이 없습니다" in r["message"] and "save_summary" in r["message"]
    assert r["briefing"]["stats"] == {"posts_in_range": 6, "clusters": 6}
    st = Store.open_readonly(data / "pfa.db")
    assert briefing.briefing_view(st, 1)["stats"].get("awaiting_summary") in (None, False)
    st.close()
    # 요약 담당 mcp 의 설정 상태 신호
    assert _signal(data) is False


def test_setup_status_signal_true_when_material_exists(tmp_path):
    data = M.make_data_dir(tmp_path / "pfa")
    st = Store.open_write(data / "pfa.db")
    st.put("summarizer", "mcp")
    stats = json.loads(st.one("SELECT stats FROM runs WHERE id = 1")["stats"])
    stats.update(summarizer="mcp", awaiting_summary=True)
    st.x("UPDATE runs SET stats = ?, error = ? WHERE id = 1", (json.dumps(stats), schedule.AWAITING_SUMMARY))
    st.close()
    assert _signal(data) is True
    assert M.Session(data).ok("get_briefing")["awaiting_summary"] is True


def test_old_prompt_still_ends_cleanly_on_empty():
    assert "empty" in setup.DAILY_PROMPT and "아무것도 저장하지 않고" in setup.DAILY_PROMPT


# ───────────────────────── 문제 2: 시각을 바꾸면 다음 번부터 ─────────────────────────
def _store_with_last(slot_kst: datetime) -> Store:
    st = Store(":memory:")
    st.put("brief_time", "07:00")
    st.x("INSERT INTO runs(trigger, slot, status) VALUES('catchup', ?, 'ready')", (now_iso(slot_kst),))
    return st


def test_changing_time_after_new_slot_passed_makes_nothing_until_next_day():
    st = _store_with_last(datetime(2026, 12, 17, 7, 0, tzinfo=KST))           # 오늘 07:00 칸의 브리핑이 있다
    t = datetime(2026, 12, 17, 15, 17, tzinfo=KST)
    settings.save_brief_settings(st, {"time": "08:00"}, now=t)                # 15:17 에 08:00 으로
    assert schedule.due_slot(st, t, "08:00") is None
    assert schedule.due_slot(st, t + timedelta(minutes=5), "08:00") is None
    assert schedule.due_slot(st, datetime(2026, 12, 17, 23, 59, tzinfo=KST), "08:00") is None
    nxt = schedule.due_slot(st, datetime(2026, 12, 18, 8, 0, 30, tzinfo=KST), "08:00")   # 다음 날 새 시각
    assert nxt == now_iso(datetime(2026, 12, 18, 8, 0, tzinfo=KST))
    # 사이드바의 '다음 브리핑'도 내일 08:00
    assert schedule.next_open_slot(t, "08:00", False) == datetime(2026, 12, 18, 8, 0, tzinfo=KST)


def test_changing_time_to_later_today_makes_it_then():
    st = _store_with_last(datetime(2026, 12, 17, 7, 0, tzinfo=KST))
    t = datetime(2026, 12, 17, 15, 29, tzinfo=KST)
    settings.save_brief_settings(st, {"time": "15:30"}, now=t)
    assert schedule.due_slot(st, t, "15:30") is None
    assert schedule.due_slot(st, datetime(2026, 12, 17, 15, 29, 59, tzinfo=KST), "15:30") is None
    assert schedule.due_slot(st, datetime(2026, 12, 17, 15, 30, 5, tzinfo=KST), "15:30") == now_iso(datetime(2026, 12, 17, 15, 30, tzinfo=KST))
    assert schedule.next_open_slot(t, "15:30", False) == datetime(2026, 12, 17, 15, 30, tzinfo=KST)


def test_same_time_saved_again_marks_nothing_and_unchanged_rules_hold():
    st = _store_with_last(datetime(2026, 12, 15, 7, 0, tzinfo=KST))
    settings.save_brief_settings(st, {"time": "07:00", "skip_closed": False}, now=datetime(2026, 12, 17, 15, 0, tzinfo=KST))
    assert st.get(schedule.TIME_CHANGED_KEY) is None
    # 꺼져 있다 켜지면 놓친 것 하나(시각을 바꾼 적 없음)
    assert schedule.due_slot(st, datetime(2026, 12, 17, 15, 17, tzinfo=KST), "07:00") == now_iso(datetime(2026, 12, 17, 7, 0, tzinfo=KST))


def test_changing_time_also_skips_with_holiday_walkback():
    st = _store_with_last(datetime(2026, 12, 11, 7, 0, tzinfo=KST))           # 금요일
    sat = datetime(2026, 12, 12, 10, 0, tzinfo=KST)
    settings.save_brief_settings(st, {"time": "08:00"}, now=sat)
    assert schedule.due_slot(st, sat, "08:00", skip_closed=True) is None       # 금요일 08:00 칸은 바꾼 순간 이미 지난 칸
    assert schedule.due_slot(st, datetime(2026, 12, 14, 8, 1, tzinfo=KST), "08:00", skip_closed=True) is not None   # 월요일


def test_tick_does_not_start_after_time_change():
    st = _store_with_last(datetime(2026, 12, 17, 7, 0, tzinfo=KST))
    st.put("onboarded", True)
    st.put("first_collect_done", True)
    tg = tgclient.fake_client()
    st.set_selected([{"id": c.id, "title": c.title, "username": c.username} for c in tg.channels.values()])
    t = datetime(2026, 12, 17, 15, 17, tzinfo=KST)
    settings.save_brief_settings(st, {"time": "08:00"}, now=t)
    pl = _mcp_pipeline(st, tg)

    async def go():
        assert pl.tick(t) is None
        await asyncio.sleep(0)
    asyncio.run(go())
    assert st.one("SELECT COUNT(*) FROM runs")[0] == 1


def test_collector_makes_nothing_after_time_change(tmp_path):
    """꺼져 있을 때의 수집기도 같은 판정: 시각을 바꾼 순간 이미 지난 칸은 만들지 않는다(바꾸지 않았으면 놓친 것 하나를 만든다)."""
    from pfa import collector
    from test_collector_taskjob import run_collector, runs, seed
    p = seed(tmp_path / "a")
    st = Store(p.db)
    st.put("brief_time", "07:00")
    settings.save_brief_settings(st, {"time": "08:00"}, now=datetime.now(timezone.utc))
    st.close()
    assert run_collector(p).code == collector.EXIT_NOTHING and len(runs(p)) == 1
    p2 = seed(tmp_path / "b")                                                  # 시각을 바꾸지 않았다: 놓친 것 하나
    assert run_collector(p2).code == collector.EXIT_MADE
