"""데이터 폴더의 기록 파일 둘(DB 가 아니다): 호출 기록(mcp-calls.jsonl)과 변경 기록(mcp-changes.jsonl).
- 호출 기록: 도구 이름·걸린 시간·결과 건수·성공 여부뿐. 글 본문·질문·종목 이름·인자는 남기지 않는다.
- 변경 기록: 설정 변경 도구가 바꾸기 전·후 값을 남긴다. undo_change 가 이것으로 되돌린다. 줄마다 JSON 하나, 덧붙이기만 한다
  (되돌림도 새 줄: {"type": "undo", "of": 변경 id}). 읽을 때 깨진 바이트·객체가 아닌 줄·필수 키가 없는 줄은 건너뛴다.
두 파일 모두 데이터 폴더가 없으면 폴더를 만들지 않고 기록하지 않는다. 변경 기록은 filelock 으로 잠그고 쓴다(프로세스 둘이 동시에 써도 줄이 섞이지 않게).
"""
from __future__ import annotations

import json
import os
import secrets
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from .. import filelock

CALLS_FILE = "mcp-calls.jsonl"
CHANGES_FILE = "mcp-changes.jsonl"
MAX_CALLS_BYTES = 2_000_000   # 넘으면 .1 로 넘기고 새로 시작
NEEDED = ("id", "ts", "tool", "kind")


def _iso(dt: datetime | None = None) -> str:
    return (dt or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds")


def _append(path: Path, rec: dict) -> bool:
    if not path.parent.is_dir():
        return False   # 없는 데이터 폴더를 기록 파일 때문에 만들지 않는다
    line = json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n"
    data = line.encode("utf-8")
    with open(path, "ab+") as f:                   # 한 번의 write 로(줄이 버퍼 경계에서 갈라지지 않게)
        if f.tell() > 0:
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":                  # 앞 줄이 줄바꿈 없이 끊겼으면(쓰다 죽음) 새 줄을 그 뒤에 이어 붙이지 않는다
                data = b"\n" + data
        f.write(data)
    return True


class CallLog:
    def __init__(self, data_dir: Path):
        self.path = Path(data_dir) / CALLS_FILE

    def add(self, tool: str, ms: int, count: int | None, ok: bool, restricted: bool, error: str | None = None) -> None:
        try:
            if self.path.exists() and self.path.stat().st_size > MAX_CALLS_BYTES:
                os.replace(self.path, self.path.with_name(self.path.name + ".1"))
            rec = {"ts": _iso(), "tool": tool, "ms": ms, "count": count, "ok": ok, "restricted": restricted}
            if error:
                rec["error"] = error      # 오류 종류 이름만(예외 클래스·'not_ready' 따위). 문장·값은 넣지 않는다
            _append(self.path, rec)
        except OSError:
            pass  # 기록을 못 남겨도 도구는 돌아간다


class ChangeLog:
    def __init__(self, data_dir: Path):
        self.path = Path(data_dir) / CHANGES_FILE

    @contextmanager
    def locked(self, timeout: float = 10.0) -> Iterator[None]:
        """읽고-실행하고-표시하는 사이(undo_change)를 한 번에: 프로세스 안 잠금 + 데이터 폴더의 잠금 파일."""
        with filelock.locked(self.path, timeout):
            yield

    def read(self) -> list[dict]:
        """변경 항목(최신이 뒤), 각 항목에 undone(되돌렸는가) 을 채워서. 깨진 줄은 건너뛴다."""
        try:
            raw = self.path.read_bytes()
        except OSError:
            return []
        changes: dict[str, dict] = {}
        order: list[str] = []
        for ln in raw.decode("utf-8", errors="replace").splitlines():
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if not isinstance(r, dict):
                continue
            if r.get("type") == "undo":
                c = changes.get(r.get("of")) if isinstance(r.get("of"), str) else None
                if c is not None:
                    c["undone"] = r.get("ts") or True
            elif r.get("type") == "change" and all(isinstance(r.get(k), str) and r.get(k) for k in NEEDED):
                if not isinstance(r.get("before"), dict) or not isinstance(r.get("after"), dict):
                    continue
                r["summary"] = r["summary"] if isinstance(r.get("summary"), str) else ""
                r.setdefault("undone", None)
                if r["id"] not in changes:
                    order.append(r["id"])
                changes[r["id"]] = r
        return [changes[i] for i in order]

    def add(self, tool: str, kind: str, summary: str, before: dict, after: dict, *, now: datetime | None = None) -> dict:
        rec = {"type": "change", "id": "c" + secrets.token_hex(3), "ts": _iso(now), "tool": tool, "kind": kind,
               "summary": summary, "before": before, "after": after}
        with self.locked():
            _append(self.path, rec)
        return rec

    def mark_undone(self, change_id: str, *, now: datetime | None = None) -> None:
        with self.locked():
            _append(self.path, {"type": "undo", "of": change_id, "ts": _iso(now)})

    def get(self, change_id: str) -> dict | None:
        return next((c for c in self.read() if c["id"] == change_id), None)
