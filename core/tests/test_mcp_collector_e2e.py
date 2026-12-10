"""M3 끝에서 끝까지: 가짜 텔레그램으로 수집기를 실제 하위 프로세스로 돌려 요약 대기 브리핑을 만들고, MCP 서버(--restricted, stdio 하위 프로세스)로
get_status → get_briefing → save_summary → rate_item 을 부른 뒤 앱이 쓰는 briefing.briefing_view 로 같은 브리핑에 요약과 피드백이 보이는지 본다.
임시 데이터 폴더만 쓴다. 실제 텔레그램·AI·Claude 는 쓰지 않는다."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_collector_taskjob import seed  # noqa: E402
from mcp import Client, StdioServerParameters  # noqa: E402

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE))
from pfa import briefing, schedule, store as S  # noqa: E402


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for k in ("PFA_INTERESTS_PATH", "PFA_DATA_DIR", "PFA_FAKE_TG", "PFA_FAKE_TG_DELAY"):
        monkeypatch.delenv(k, raising=False)


def test_collector_to_mcp_summary_to_app_view(tmp_path):
    p = seed(tmp_path)                                            # 첫 설정을 끝낸 저장소, 요약 담당 mcp
    # PFA_TEST_PYTHONW·PFA_TEST_PYTHON: 설치 묶음의 pythonw.exe(수집기)·python.exe(MCP 서버)로 같은 흐름을 돌려 본다. 작업 폴더도 core 가 아닌 곳
    wpy, py = os.environ.get("PFA_TEST_PYTHONW"), os.environ.get("PFA_TEST_PYTHON")
    r = subprocess.run([wpy or sys.executable, "-m", "pfa.collector", "--data-dir", str(p.data_dir), "--fake-tg"],
                       cwd=str(tmp_path) if wpy else str(CORE), capture_output=True, timeout=300)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")[-500:]
    with S.Store.open_readonly(p.db) as st:
        row = st.one("SELECT id, status, error, stats FROM runs ORDER BY id DESC LIMIT 1")
        rid = row["id"]
        assert row["status"] == "ready_degraded" and row["error"] == schedule.AWAITING_SUMMARY
        assert json.loads(row["stats"])["awaiting_summary"] is True and json.loads(row["stats"])["summarizer"] == "mcp"
        assert st.one("SELECT COUNT(*) FROM briefing_items WHERE run_id = ? AND kind = 'fallback'", (rid,))[0] > 0
        assert not briefing.summarized(st, rid)

    params = StdioServerParameters(command=py or sys.executable, args=["-m", "pfa.mcpserver", "--restricted", "--data-dir", str(p.data_dir)],
                                   cwd=str(tmp_path) if py else str(CORE), env={"PYTHONIOENCODING": "utf-8"})

    async def go():
        async with Client(params) as c:
            status = (await c.call_tool("get_status", {})).structured_content
            mat = (await c.call_tool("get_briefing", {})).structured_content
            g = mat["groups"][0]
            item = {"group": g["group"], "title": "끝에서 끝까지 시험", "summary": "시험 요약이다.", "relevance": g["tag"], "evidence": [g["docs"][0]["id"]]}
            saved = await c.call_tool("save_summary", {"briefing_id": mat["briefing"]["id"], "items": [item]})
            iid = saved.structured_content["saved"][0]["item_id"]
            rated = await c.call_tool("rate_item", {"item_id": iid, "value": "useful"})
            again = (await c.call_tool("get_briefing", {})).structured_content
            resave = await c.call_tool("save_summary", {"briefing_id": mat["briefing"]["id"], "items": [item]})
            return status, mat, saved, iid, rated, again, resave

    status, mat, saved, iid, rated, again, resave = asyncio.run(go())
    assert status["summarizer"] == "mcp" and status["collector_last"]["result"] == "made" and status["collector_last"]["run_id"] == rid
    assert status["telegram"]["login"]["state"] == "ok" and status["telegram"]["login"]["by"] == "collector"
    assert status["latest_briefing"]["id"] == rid
    assert mat["mode"] == "material" and mat["awaiting_summary"] is True and mat["briefing"]["id"] == rid and mat["groups"]
    assert not saved.is_error and saved.structured_content["count"] == 1
    assert not rated.is_error and rated.structured_content["feedback"]["value"] == "useful"
    assert again["mode"] == "summary" and again["items"][0]["id"] == iid and again["items"][0]["feedback"] == "useful"
    assert resave.is_error and "평가" in resave.content[0].text      # 평가가 달린 MCP 요약은 다시 저장하지 않는다

    with S.Store.open_readonly(p.db) as st:                       # 앱이 쓰는 함수로 같은 브리핑을 본다
        v = briefing.briefing_view(st, rid)
        items = [i for sec in v["sections"] for i in sec["items"]]
        assert v["status"] == "ready" and v["error"] is None and v["backend"] == briefing.EXTERNAL_BACKEND
        assert "awaiting_summary" not in v["stats"] and [i["id"] for i in items] == [iid]
        assert items[0]["title"] == "끝에서 끝까지 시험" and items[0]["summary"] == "시험 요약이다." and items[0]["kind"] == "llm"
        assert items[0]["feedback"] == {"value": "useful", "reason": None}
        assert "awaiting_summary" not in json.loads(st.one("SELECT stats FROM runs WHERE id = ?", (rid,))["stats"])
