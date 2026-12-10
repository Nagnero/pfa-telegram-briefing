"""bridge.py 시험.

앞쪽은 handle() 단위 시험, 뒤쪽은 bridge 를 Electron 처럼 자식 프로그램으로 띄워 파이프로 주고받는 시험이다.
실제 PFA keyring 항목·세션·interests.yaml 은 건드리지 않는다(모두 임시 폴더·시험용 서비스명).
"""
import asyncio
import importlib
import io
import json
import os
import queue
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import httpx
import pytest

BACKEND = Path(__file__).resolve().parents[1]
FAKES = Path(__file__).resolve().parent / "bridge_fakes.py"


def _isolated_env(tmp_path: Path) -> dict[str, str]:
    return {"PFA_DATA_DIR": str(tmp_path / "data"), "PFA_KEYRING_SERVICE": f"PFA-bridge-test-{uuid.uuid4().hex[:8]}",
            "PFA_INTERESTS_PATH": str(tmp_path / "interests.yaml"), "PFA_NO_BROWSER": "1"}


@pytest.fixture()
def handle_lines(tmp_path, monkeypatch):
    for k, v in _isolated_env(tmp_path).items():
        monkeypatch.setenv(k, v)
    sys.path.insert(0, str(BACKEND))
    import server
    server = importlib.reload(server)
    import bridge
    bridge = importlib.reload(bridge)
    assert str(server.DATA_DIR) == str(tmp_path / "data")

    def run(lines: list[str]) -> list[dict]:
        out = io.StringIO()

        async def go():
            transport = httpx.ASGITransport(app=server.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                for ln in lines:
                    await bridge.handle(client, ln, out)

        asyncio.run(go())
        return [json.loads(x) for x in out.getvalue().splitlines()]

    return run


def test_bad_json_line_gets_error_without_crash(handle_lines):
    [r] = handle_lines(["{이건 JSON 아님"])
    assert r["id"] is None and r["status"] == 400 and r["data"]["error"]


def test_non_api_path_rejected(handle_lines):
    [r] = handle_lines([json.dumps({"id": 7, "method": "GET", "path": "/static/app.js"})])
    assert r["id"] == 7 and r["status"] == 400 and r["data"]["error"]


def test_api_request_forwarded_with_same_id(handle_lines):
    [r] = handle_lines([json.dumps({"id": 3, "method": "GET", "path": "/api/state", "body": None})])
    assert r["id"] == 3 and r["status"] == 200 and r["data"]["has_keys"] is False


# ───────────── 자식 프로그램으로 띄운 bridge ─────────────
def _alive(pid: int) -> bool:
    import ctypes
    k32 = ctypes.WinDLL("kernel32")
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    k32.GetExitCodeProcess(h, ctypes.byref(code))
    k32.CloseHandle(h)
    return code.value == 259  # STILL_ACTIVE


class Bridge:
    """Electron(bridge-client.js)처럼 bridge 를 켜고, 표준 출력의 모든 줄을 그대로 모은다."""

    def __init__(self, tmp_path: Path):
        self.data = tmp_path / "data"
        self.data.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, **_isolated_env(tmp_path), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
        self.p = subprocess.Popen([sys.executable, "-u", str(FAKES)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, env=env, cwd=str(BACKEND))
        self.raw: list[bytes] = []
        self.lines: "queue.Queue[dict]" = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        assert self.next(60) == {"event": "ready"}
        self.ids = 0

    def _read(self):
        for raw in self.p.stdout:
            self.raw.append(raw)
            self.lines.put(json.loads(raw))  # 통신 줄이 아니면 여기서 실패 → 응답이 오지 않아 시험이 드러낸다

    def next(self, timeout: float = 20) -> dict:
        return self.lines.get(timeout=timeout)

    def send(self, method: str, path: str, body=None) -> int:
        self.ids += 1
        line = json.dumps({"id": self.ids, "method": method, "path": path, "body": body}, ensure_ascii=False)
        self.p.stdin.write((line + "\n").encode("utf-8"))
        self.p.stdin.flush()
        return self.ids

    def call(self, method: str, path: str, body=None, timeout: float = 20) -> dict:
        rid = self.send(method, path, body)
        r = self.next(timeout)
        assert r["id"] == rid
        return r

    def close(self):
        if self.p.poll() is None:
            subprocess.run(["taskkill", "/PID", str(self.p.pid), "/T", "/F"], capture_output=True)
        self.p.wait(10)


@pytest.fixture()
def br(tmp_path):
    b = Bridge(tmp_path)
    yield b
    b.close()


def test_stdout_noise_from_libraries_and_children_does_not_break_protocol(br):
    assert br.call("GET", "/api/_t/noise")["data"] == {"ok": True}
    assert br.call("GET", "/api/state")["status"] == 200
    assert all(json.loads(x) for x in br.raw)


def test_large_unicode_response_arrives_intact(br):
    r = br.call("GET", "/api/_t/big?n=200000")
    assert r["data"]["text"] == "가😀 \"\\\n" * 200000


def test_korean_request_body_roundtrip(br):
    body = {"macro": ["미국 금리 😀"], "sectors": [], "stocks": [], "briefing_items": 5}
    assert br.call("POST", "/api/interests", body)["status"] == 200
    assert br.call("GET", "/api/interests")["data"]["macro"] == ["미국 금리 😀"]


def test_concurrent_requests_each_get_their_own_answer(br):
    delays = {br.send("GET", f"/api/_t/sleep?s={(i % 4) / 10}"): (i % 4) / 10 for i in range(40)}
    got = [br.next() for _ in delays]
    assert {r["id"]: r["data"]["slept"] for r in got} == delays
    assert [r["id"] for r in got] != sorted(delays), "짧은 요청이 긴 요청을 기다리지 않아야 한다"


def test_background_job_keeps_running_between_requests(br):
    time.sleep(1.5)  # 시작 직후 형태소 사전(Kiwi)을 불러오는 약 0.6초 동안은 이벤트 루프가 멈춘다
    br.call("POST", "/api/_t/job/start")
    a = br.call("GET", "/api/_t/job/count")["data"]["done"]
    time.sleep(0.6)
    b = br.call("GET", "/api/_t/job/count")["data"]["done"]
    assert b - a >= 10


def test_stdin_close_cancels_jobs_kills_children_and_exits_promptly(br):
    br.call("POST", "/api/_t/job/start")
    child = br.call("POST", "/api/_t/child/start")["data"]["pid"]
    assert _alive(child)
    br.send("GET", "/api/_t/sleep?s=30")
    br.p.stdin.close()
    br.p.wait(10)
    assert (br.data / "job-cancelled").exists(), "lifespan 종료에서 수집 작업이 취소돼야 한다"
    deadline = time.monotonic() + 5
    while _alive(child) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not _alive(child), "claude -p 같은 하위 프로그램이 남으면 안 된다"


def test_child_dies_when_bridge_is_killed_without_tree_kill(br):
    child = br.call("POST", "/api/_t/child/start")["data"]["pid"]
    br.p.kill()
    br.p.wait(10)
    deadline = time.monotonic() + 5
    while _alive(child) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not _alive(child)
