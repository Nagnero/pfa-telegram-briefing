"""bridge.py 를 실제 자식 프로그램으로 띄워 시험할 때 쓰는 진입점. 로그인 없이 재현할 가짜 경로를 server.app 에 붙인다.

    python bridge_fakes.py      (환경변수 PFA_DATA_DIR 등은 시험이 임시 폴더로 지정)
"""
import asyncio
import os
import subprocess
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bridge  # noqa: E402
import server  # noqa: E402

app = server.app
MARK = Path(os.environ["PFA_DATA_DIR"])


@app.get("/api/_t/big")
async def big(n: int = 1):
    return {"text": "가😀 \"\\\n" * n}


@app.get("/api/_t/sleep")
async def sleep(s: float = 0):
    await asyncio.sleep(s)
    return {"slept": s}


@app.get("/api/_t/noise")
async def noise():
    """라이브러리·하위 프로그램이 표준 출력에 줄바꿈 없이 쓰는 경우."""
    print("print-noise", end="")
    warnings.warn("warn-noise")
    os.write(1, b"fd1-noise")
    subprocess.run([sys.executable, "-c", "import sys; sys.stdout.write('child-noise')"], timeout=20)
    return {"ok": True}


@app.post("/api/_t/job/start")
async def job_start():
    """수집 작업처럼 응답 뒤에도 이벤트 루프에서 계속 도는 작업. 앱 종료(lifespan)에서 취소돼야 한다."""
    async def job():
        try:
            while True:
                COUNT["n"] += 1
                await asyncio.sleep(0.02)
        except asyncio.CancelledError:
            (MARK / "job-cancelled").write_text("1")
            raise

    COUNT["n"] = 0
    server.pipeline().task = asyncio.create_task(job())
    return {"ok": True}


COUNT = {"n": 0}


@app.get("/api/_t/job/count")
async def job_count():
    return {"done": COUNT["n"]}


@app.post("/api/_t/child/start")
async def child_start():
    """claude -p 처럼 to_thread 안에서 오래 도는 하위 프로그램."""
    def run():
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        (MARK / "child.pid").write_text(str(p.pid))
        p.communicate(timeout=900)

    async def job():
        await asyncio.to_thread(run)

    t = asyncio.create_task(job())  # 대화 답처럼(종료 때 취소)
    server.Core.chat_tasks.add(t)
    while not (MARK / "child.pid").exists():
        await asyncio.sleep(0.05)
    return {"pid": int((MARK / "child.pid").read_text())}


if __name__ == "__main__":
    bridge.main()
