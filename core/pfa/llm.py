"""LLM 호출 묶음: 연결된 AI 를 순서대로 한 번씩, JSON 스키마 출력, 모든 호출을 llm_calls 에.

실제 호출 함수(caller)는 바깥에서 넘겨받는다(server.llm_call: 이 PC 의 로그인, 사용자 맞춤 읽지 않음, stdin 프롬프트, 도구 끔).
caller(pid, model, prompt, timeout, schema) → {ok, seconds, text, error, json?}
웹 검색을 켠 호출만 caller(..., web=True) 로 부른다(그 호출에서만 CLI 의 웹 검색 도구를 연다). llm_calls.web = 1.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any, Callable

from .store import Store, now_iso

Caller = Callable[..., dict]


@dataclass
class Backend:
    pid: str
    model: str
    name: str = ""


@dataclass
class Result:
    ok: bool
    data: Any = None
    backend: Backend | None = None
    error: str | None = None


def parse_json(text: str) -> Any:
    """응답 글에서 JSON 하나를 꺼낸다(코드 블록·앞뒤 글이 섞여도)."""
    t = (text or "").strip()
    try:
        return json.loads(t)
    except ValueError:
        pass
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", t, re.S)
    if m:
        try:
            return json.loads(m.group(1))
        except ValueError:
            pass
    a, b = t.find("{"), t.rfind("}")
    if a >= 0 and b > a:
        try:
            return json.loads(t[a:b + 1])
        except ValueError:
            pass
    return None


def error_kind(msg: str | None) -> str:
    m = (msg or "")
    if "로그인" in m:
        return "auth"
    if "한도" in m:
        return "quota"
    if "응답이 오지 않아" in m:
        return "timeout"
    if "설치" in m:
        return "not_installed"
    if "형식" in m:
        return "schema"
    return "other"


def call_json(store: Store, caller: Caller, backends: list[Backend], task: str, prompt: str, schema: dict,
              validate: Callable[[Any], bool], *, run_id: int | None = None, timeout: float = 300, web: bool = False,
              on_wait: Callable[[bool], None] | None = None) -> Result:
    """backends 를 순서대로 한 번씩(첫 AI 실패 시 다음 AI 로 한 번). 모두 실패하면 ok=False.
    응답 시간(latency_ms)은 호출기가 돌려준 seconds(차례를 기다린 시간 제외)를 쓴다. 없으면 부른 시각부터 잰다.
    on_wait 는 호출기에 그대로 넘긴다(그 AI 차례를 기다리는 동안 on_wait(True), 차례가 오면 on_wait(False))."""
    last = "연결된 AI가 없습니다."
    for attempt, b in enumerate(backends, start=1):
        t0 = time.time()
        started = now_iso()
        kw: dict[str, Any] = {}
        if web:
            kw["web"] = True
        if on_wait is not None:
            kw["on_wait"] = on_wait
        try:
            r = caller(b.pid, b.model, prompt, timeout, schema, **kw)
        except Exception as e:  # 호출기 자체 오류도 실패로 기록
            r = {"ok": False, "error": f"AI를 부르지 못했습니다: {e}", "text": ""}
        secs = r.get("seconds")
        latency = int(secs * 1000) if isinstance(secs, (int, float)) and not isinstance(secs, bool) else int((time.time() - t0) * 1000)
        data = r.get("json") if r.get("ok") else None
        if r.get("ok") and data is None:
            data = parse_json(r.get("text") or "")
        err = r.get("error")
        ok = bool(r.get("ok")) and data is not None and validate(data)
        if r.get("ok") and not ok:
            err = "AI 응답 형식이 맞지 않습니다."
        store.x("""INSERT INTO llm_calls(task, run_id, backend, model, started_at, latency_ms, in_chars, out_chars, ok,
                   error_kind, error, attempt, web) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (task, run_id, b.pid, b.model, started, latency, len(prompt),
                 len(r.get("text") or ""), 1 if ok else 0, None if ok else error_kind(err), None if ok else err, attempt,
                 1 if web else 0))
        if ok:
            return Result(True, data, b)
        last = err or "AI가 응답하지 않았습니다."
    return Result(False, None, None, last)
