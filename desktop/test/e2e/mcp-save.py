"""E2E 보조: 진짜 MCP 서버(stdio, 제한 모드)를 띄워 get_briefing 으로 재료를 읽고 save_summary 로 요약 하나를 저장한다(Claude 예약 작업이 하는 일).
사용: python mcp-save.py <데이터 폴더> <브리핑 번호>   출력: 저장 결과 JSON 한 줄. 실제 Claude 는 부르지 않는다."""
import asyncio
import json
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parents[3] / "core"
from mcp import Client, StdioServerParameters  # noqa: E402


async def main(data: str, rid: int) -> dict:
    params = StdioServerParameters(command=sys.executable, args=["-m", "pfa.mcpserver", "--restricted", "--data-dir", data], cwd=str(CORE),
                                   env={"PYTHONIOENCODING": "utf-8", "PFA_TASKJOB": "fake", "PFA_TEST_RUN": "1"})
    async with Client(params) as c:
        mat = (await c.call_tool("get_briefing", {"briefing_id": rid})).structured_content
        g = mat["groups"][0]
        item = {"group": g["group"], "title": "예약 요약 시험 항목", "summary": "Claude 예약 작업이 저장한 시험 요약이다.",
                "relevance": g["tag"], "evidence": [g["docs"][0]["id"]]}
        r = await c.call_tool("save_summary", {"briefing_id": rid, "items": [item]})
        return {"error": bool(r.is_error), "count": (r.structured_content or {}).get("count"), "mode": mat.get("mode")}


if __name__ == "__main__":
    print(json.dumps(asyncio.run(main(sys.argv[1], int(sys.argv[2]))), ensure_ascii=False))
