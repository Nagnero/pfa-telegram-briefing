"""M3 시험 도우미: 꾸민 글 표본으로 임시 데이터 폴더(pfa.db + interests.yaml)를 만들고, 서버를 SDK 클라이언트로 부른다."""
from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eval import search_eval  # noqa: E402
from pfa import briefing, paths, settings, store as S  # noqa: E402
from pfa.mcpserver.config import Config  # noqa: E402
from pfa.mcpserver.server import build_server  # noqa: E402

CORPUS = json.loads((Path(__file__).resolve().parents[1] / "eval" / "sample_corpus.json").read_text(encoding="utf-8"))
LATEST = max(datetime.fromisoformat(m["date"]) for m in CORPUS["messages"]).astimezone(timezone.utc)
NOW = LATEST + timedelta(minutes=30)          # 수집 직후
_template: dict = {}


def _sample_store(with_briefing: bool = True) -> S.Store:
    st = search_eval.build_sample(CORPUS)
    if with_briefing:
        briefing.run_briefing(st, None, [], trigger="manual", slot=None, items_cap=10, now=NOW)
        st.put("last_collect_at", S.now_iso(NOW))
    return st


def make_data_dir(path: Path, *, with_briefing: bool = True, version: int | None = None) -> Path:
    """path 에 pfa.db(표본 + 요약 없는 브리핑 하나)와 interests.yaml 을 만든다. version 을 주면 user_version 을 그 값으로(스키마 다른 저장소)."""
    path.mkdir(parents=True, exist_ok=True)
    st = _sample_store(with_briefing)
    dst = sqlite3.connect(str(path / "pfa.db"))
    st.db.backup(dst)
    if version is not None:
        dst.execute(f"PRAGMA user_version = {version}")
        dst.commit()
    dst.close()
    st.close()
    settings.write_interests(path / "interests.yaml", settings.clean_interests(CORPUS["interests"]))
    return path


def config(path: Path, *, restricted: bool = False, now: datetime | None = None, opener=None) -> Config:
    cfg = Config(paths.resolve(path, env={}), restricted=restricted, opener=opener, sleep=lambda _s: None)   # get_briefing 의 기다림이 시험을 느리게 하지 않게
    if now is not None:
        cfg.now = lambda: now
    else:
        cfg.now = lambda: NOW + timedelta(hours=1)
    return cfg


def server(path: Path, **kw):
    cfg = config(path, **kw)
    return build_server(cfg), cfg


def run(coro_fn):
    return asyncio.run(coro_fn())


class Session:
    """서버를 메모리 안에서 SDK 클라이언트로 부른다. with Session(path) as s: s.call('get_status')."""

    def __init__(self, path: Path, **kw):
        self.srv, self.cfg = server(path, **kw)

    def call(self, name: str, **args):
        """→ (결과 dict(구조화), is_error, 글자). 오류면 dict 는 {} 이고 글자가 오류 문장."""
        from mcp import Client

        async def go():
            async with Client(self.srv) as c:
                return await c.call_tool(name, args)
        r = asyncio.run(go())
        text = "".join(getattr(x, "text", "") for x in r.content)
        return (r.structured_content or {}), bool(r.is_error), text

    def ok(self, name: str, **args) -> dict:
        data, err, text = self.call(name, **args)
        assert not err, text
        return data

    def tools(self):
        from mcp import Client

        async def go():
            async with Client(self.srv) as c:
                return (await c.list_tools()).tools, c.instructions
        return asyncio.run(go())


def file_digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def open_ro(path: Path) -> S.Store:
    return S.Store.open_readonly(Path(path) / "pfa.db")
