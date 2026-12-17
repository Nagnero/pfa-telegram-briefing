r"""PFA 데스크톱 연결부: 열린 주소(포트) 없이 Electron 앱과 파이프로 대화한다.

Electron(desktop/main.js)이 이 파일을 자식 프로그램으로 켠다. 대화는 한 줄에 JSON 하나:
    입력(stdin)  {"id": 1, "method": "GET", "path": "/api/state", "body": null}
    출력(stdout) {"id": 1, "status": 200, "data": {...}}
    출력(stdout) {"event": "ready"}            (준비 완료, 시작 시 한 번)
받은 요청은 기존 마법사 앱(server.app)에 네트워크 없이 메모리 안에서 그대로 전달한다
(httpx.ASGITransport — 테스트에서 쓰는 것과 같은 방식). 그래서 server.py 로직은 고치지 않는다.

표준 출력은 통신 전용이다. print·로그는 물론 파일 번호 1에 직접 쓰는 라이브러리·하위 프로그램의 출력까지
표준 오류로 돌리고, 통신은 따로 복제해 둔 통로(PROTO_OUT)로만 한다. 로그는 %LOCALAPPDATA%\PFA\logs\bridge.log 에도 남는다.
stdin 이 닫히면(앱 종료) 진행 중인 작업을 정리하고 곧바로 끝낸다. 하위 프로그램(claude -p 등)은 Windows 작업 개체로
묶어 두어, 이 프로그램이 어떻게 끝나든(앱 강제 종료·충돌 포함) 함께 끝난다.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import threading
from pathlib import Path
from typing import Any, TextIO

PROTO_IN: TextIO | None = None
PROTO_OUT: TextIO | None = None


def claim_pipes() -> None:
    """통신 통로(파일 번호 0·1)를 복제해 PROTO_IN/PROTO_OUT 으로 이 모듈만 쥐고, 0번은 빈 입력(NUL),
    1번은 표준 오류로 바꾼다. 그래야
    - os.write(1)·하위 프로그램 출력이 통신 줄에 끼어들어 그 응답이 영영 안 오는 일이 없고,
    - stdin 을 지정하지 않은 하위 프로그램이 읽기 대기 중인 통신 파이프를 물려받아 시작하다 멈추는 일(Windows)이 없다."""
    global PROTO_IN, PROTO_OUT
    if PROTO_OUT is not None:
        return
    sys.stdout.flush()
    PROTO_IN = os.fdopen(os.dup(0), "r", encoding="utf-8")
    PROTO_OUT = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    os.dup2(2, 1)
    sys.stdout = sys.stderr


if __name__ == "__main__":
    claim_pipes()  # 아래 라이브러리를 불러오는 동안 나오는 출력도 막는다

import httpx  # noqa: E402

BACKEND = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND))
import server  # noqa: E402

LOG_DIR = server.DATA_DIR / "logs"
_write_lock = threading.Lock()


def setup_logging() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr),
                                       logging.FileHandler(LOG_DIR / "bridge.log", encoding="utf-8")]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s",
                        handlers=handlers, force=True)
    # 요청마다 찍히는 httpx INFO 줄이 오류 화면의 마지막 출력(stderrTail)을 덮지 않게 한다.
    logging.getLogger("httpx").setLevel(logging.WARNING)


def send(obj: dict[str, Any], out: TextIO | None = None) -> None:
    line = json.dumps(obj, ensure_ascii=False)
    with _write_lock:
        o = out or PROTO_OUT
        o.write(line + "\n")
        o.flush()


async def handle(client: httpx.AsyncClient, raw: str, out: TextIO | None = None) -> None:
    try:
        req = json.loads(raw)
        if not isinstance(req, dict):
            raise ValueError("요청은 JSON 객체여야 합니다")
        rid = req.get("id")
        method = str(req.get("method") or "GET").upper()
        path = str(req.get("path") or "")
        if not path.startswith("/api/"):
            send({"id": rid, "status": 400, "data": {"error": "알 수 없는 요청입니다."}}, out)
            return
    except (ValueError, TypeError) as e:
        logging.getLogger("pfa.bridge").warning("잘못된 요청 줄: %s (%s)", raw[:200], e)
        send({"id": None, "status": 400, "data": {"error": "요청 형식이 올바르지 않습니다."}}, out)
        return
    body = req.get("body")
    try:
        r = await client.request(method, path, json=body if body is not None else None)
        try:
            data = r.json()
        except ValueError:
            data = None
        send({"id": rid, "status": r.status_code, "data": data}, out)
    except Exception as e:  # 예상 못 한 오류도 화면에는 문장으로
        logging.getLogger("pfa.bridge").exception("요청 처리 실패: %s %s", method, path)
        send({"id": rid, "status": 500, "data": {"error": server.friendly(e)}}, out)


async def read_lines(queue: asyncio.Queue[str | None]) -> None:
    """stdin 을 별도 스레드에서 읽어 큐로 넘긴다(Windows 파이프는 asyncio로 직접 읽기 어렵다)."""
    loop = asyncio.get_running_loop()

    def reader() -> None:
        for line in PROTO_IN:
            loop.call_soon_threadsafe(queue.put_nowait, line)
        loop.call_soon_threadsafe(queue.put_nowait, None)

    threading.Thread(target=reader, name="stdin-reader", daemon=True).start()


async def run(out: TextIO | None = None) -> None:
    queue: asyncio.Queue[str | None] = asyncio.Queue()
    tasks: set[asyncio.Task] = set()
    transport = httpx.ASGITransport(app=server.app)
    async with server.app.router.lifespan_context(server.app):
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver", timeout=None) as client:
            await read_lines(queue)
            send({"event": "ready"}, out)
            while True:
                line = await queue.get()
                if line is None:
                    break
                line = line.strip()
                if not line:
                    continue
                t = asyncio.create_task(handle(client, line, out))  # 요청마다 따로 처리(동시 처리)
                tasks.add(t)
                t.add_done_callback(tasks.discard)
            for t in list(tasks):
                t.cancel()
    logging.getLogger("pfa.bridge").info("입력이 닫혀 종료합니다.")


def bind_children_to_self() -> None:
    """Windows 작업 개체(KILL_ON_JOB_CLOSE | BREAKAWAY_OK)에 이 프로그램을 넣는다. 이후 만드는 하위 프로그램도 같은 작업에
    들어가므로, 이 프로그램이 끝나는 순간(정상 종료·강제 종료·충돌) 운영체제가 모두 끝낸다.
    AI 로그인 CLI 와 설치 명령(창 없이 돈다)만 이 작업 밖에서 띄운다(winjob: 로그인 때 CLI 가 연 브라우저는 PFA 를 닫아도 남는다)."""
    import winjob
    winjob.bind_self()


def main() -> None:
    claim_pipes()
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    try:
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass
    setup_logging()
    bind_children_to_self()
    code = 0
    try:
        asyncio.new_event_loop().run_until_complete(run())
    except Exception:
        logging.getLogger("pfa.bridge").exception("연결부 실행 실패")
        code = 1
    # asyncio.run 이었다면 끝나지 않은 스레드(claude -p 를 기다리는 to_thread)를 최대 5분 기다린다.
    # 앱은 이미 닫혔으니 기다리지 않고 끝내고, 하위 프로그램은 작업 개체가 함께 끝낸다.
    logging.shutdown()
    os._exit(code)


if __name__ == "__main__":
    main()
