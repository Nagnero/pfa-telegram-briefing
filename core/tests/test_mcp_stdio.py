"""M3: 서버를 실제 하위 프로세스(`python -m pfa.mcpserver`, stdio)로 띄워 SDK 클라이언트로 붙는다. 실제 Claude·텔레그램·AI 는 쓰지 않는다."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mcp_support as M  # noqa: E402
from mcp import Client, StdioServerParameters  # noqa: E402

CORE = Path(__file__).resolve().parents[1]
START_LIMIT_SECONDS = 6.0     # 서버 시작부터 첫 응답까지(이 PC 에서 보통 1~2초. 느린 날도 통과하게 넉넉히)


def params(data: Path, *extra: str) -> StdioServerParameters:
    env = {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "PFA_TASKJOB": "fake", "PFA_TEST_RUN": "1"}
    # PFA_TEST_PYTHON: 설치 묶음의 python.exe 로 서버를 띄워 본다(작업 폴더도 core 가 아닌 곳: 묶음이 core 를 스스로 찾는지)
    py = os.environ.get("PFA_TEST_PYTHON")
    return StdioServerParameters(command=py or sys.executable, args=["-m", "pfa.mcpserver", "--data-dir", str(data), *extra],
                                 cwd=str(data.parent) if py else str(CORE), env=env)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("PFA_INTERESTS_PATH", raising=False)
    monkeypatch.delenv("PFA_DATA_DIR", raising=False)


def test_stdio_roundtrip_and_startup_time(tmp_path):
    d = M.make_data_dir(tmp_path / "pfa")

    async def go():
        t0 = time.perf_counter()
        async with Client(params(d)) as c:
            t_conn = time.perf_counter() - t0
            r = await c.call_tool("get_status", {})
            t_first = time.perf_counter() - t0
            tools = {t.name for t in (await c.list_tools()).tools}
            s = await c.call_tool("search_posts", {"query": "한빛전자 공급계약"})
            b = await c.call_tool("get_briefing", {})
            bad = await c.call_tool("get_posts", {"ids": ["m1", "m2", "m3", "m4", "m5", "m6"]})
            return t_conn, t_first, r, tools, s, b, bad, c.instructions

    t_conn, t_first, r, tools, s, b, bad, ins = asyncio.run(go())
    print(f"\n[stdio] connect={t_conn:.2f}s first_response={t_first:.2f}s")
    assert t_first < START_LIMIT_SECONDS
    assert not r.is_error and r.structured_content["posts"]["total"] == 45 and json.loads(r.content[0].text) == r.structured_content
    assert "get_briefing" in tools and "open_settings" in tools and 0 < len(ins) <= 4096
    assert s.structured_content["count"] > 0 and b.structured_content["mode"] == "material"
    assert bad.is_error                       # 입력 검사(최대 5건)
    assert (d / "mcp-calls.jsonl").exists()


def test_stdio_restricted_tool_list_and_unknown_tool(tmp_path):
    d = M.make_data_dir(tmp_path / "pfa")

    async def go():
        async with Client(params(d, "--restricted")) as c:
            tools = {t.name for t in (await c.list_tools()).tools}
            r = await c.call_tool("update_interests", {"add": {"stocks": ["삼성전자"]}})
            return tools, r

    tools, r = asyncio.run(go())
    assert tools == {"get_status", "get_briefing", "search_posts", "get_interest_news", "get_posts", "check_answer", "save_summary", "rate_item"}
    assert r.is_error
    assert not (d / "mcp-changes.jsonl").exists()


def test_stdio_wrong_schema_is_refused(tmp_path):
    d = M.make_data_dir(tmp_path / "old", version=5)
    before = M.file_digest(d / "pfa.db")

    async def go():
        async with Client(params(d)) as c:
            return [await c.call_tool(n, a) for n, a in (("get_status", {}), ("get_briefing", {}), ("rate_item", {"item_id": 1, "value": "useful"}))]

    for r in asyncio.run(go()):
        assert r.is_error and "앱을 한 번 켜" in r.content[0].text
    assert M.file_digest(d / "pfa.db") == before


def test_stdio_default_data_dir_comes_from_environment(tmp_path):
    d = M.make_data_dir(tmp_path / "pfa")
    p = StdioServerParameters(command=sys.executable, args=["-m", "pfa.mcpserver"], cwd=str(CORE),
                              env={"PFA_DATA_DIR": str(d), "PYTHONIOENCODING": "utf-8"})

    async def go():
        async with Client(p) as c:
            return await c.call_tool("get_status", {})
    r = asyncio.run(go())
    assert not r.is_error and r.structured_content["posts"]["total"] == 45
