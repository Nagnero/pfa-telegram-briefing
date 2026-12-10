"""텔레그램 클라이언트 만들기. FastAPI 없이 앱(server.py)과 창 없는 수집기가 같은 함수를 부른다.

여기 있는 것: 키링에서 키 읽기, 시험용 가짜 텔레그램(PFA_FAKE_TG), Telethon 클라이언트 생성·연결, 로그인 확인,
'텔레그램 로그인 상태'를 저장소에 남기고 읽기. 로그인 흐름(QR·전화번호)은 server.py 에 있다.
"""
from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from typing import Any, Callable

from telethon import errors

from .store import Store, now_iso

log = logging.getLogger("pfa.tgclient")

DEFAULT_SERVICE = "PFA"
CONNECT_TIMEOUT = 20.0
LOGIN_KEY = "tg_login"   # 저장소 설정: {"state": "ok"|"logged_out"|"none", "at": ISO, "by": "app"|"collector"}
# 세션이 더는 쓸 수 없다는 텔레그램의 답
LOGGED_OUT = (errors.AuthKeyUnregisteredError, errors.SessionRevokedError, errors.UserDeactivatedError,
              errors.AuthKeyDuplicatedError)


class NoKeys(Exception):
    """API 키가 키링에 없다."""


class NotLoggedIn(Exception):
    """세션이 없거나 로그인이 풀렸다."""


def service_name(env: dict | None = None) -> str:
    return (os.environ if env is None else env).get("PFA_KEYRING_SERVICE") or DEFAULT_SERVICE


def load_keys(service: str | None = None) -> tuple[int, str] | None:
    """키링의 (api_id, api_hash). 없거나 읽지 못하면 None."""
    import keyring
    service = service or service_name()
    try:
        api_id = keyring.get_password(service, "tg_api_id")
        api_hash = keyring.get_password(service, "tg_api_hash")
    except Exception as e:
        log.warning("keyring 읽기 실패: %s", e)
        return None
    if api_id and api_hash and api_id.isdigit():
        return int(api_id), api_hash
    return None


def fake_enabled(env: dict | None = None) -> bool:
    return (os.environ if env is None else env).get("PFA_FAKE_TG") == "1"


def fake_client(env: dict | None = None):
    """corpus.py 의 가상 글로 채운 가짜 텔레그램(PFA_FAKE_TG_DELAY·PFA_FAKE_TG_FEED 반영). 시험·E2E 전용."""
    from . import testing
    e = os.environ if env is None else env
    c = testing.corpus_telegram()
    c.delay = float(e.get("PFA_FAKE_TG_DELAY") or 0)
    c.feed = e.get("PFA_FAKE_TG_FEED") or None
    return c


def make_client(session_base: Path | str, keys: tuple[int, str], factory: Callable[..., Any] | None = None):
    """연결하지 않은 Telethon 클라이언트. factory 는 시험이 바꿔 끼우는 자리(기본 telethon.TelegramClient)."""
    if factory is None:
        from telethon import TelegramClient as factory
    Path(session_base).parent.mkdir(parents=True, exist_ok=True)
    # flood_sleep_threshold: 이 초 이하의 FloodWait 는 자동으로 기다린다.
    return factory(str(session_base), keys[0], keys[1], flood_sleep_threshold=120)


async def connect(client: Any, timeout: float = CONNECT_TIMEOUT) -> Any:
    if not client.is_connected():
        await asyncio.wait_for(client.connect(), timeout=timeout)
    return client


async def close_client(client: Any) -> None:
    try:
        await client.disconnect()
    except Exception:
        pass
    try:
        client.session.close()
    except Exception:
        pass


class Opener:
    """창 없는 프로세스용: 클라이언트를 하나 만들어 연결하고 로그인을 확인한다. 쓴 뒤 close().
    get_client() 는 schedule.Pipeline 의 get_client 자리에 그대로 꽂는다.
    세션 파일이 없거나 로그인이 풀렸으면 NotLoggedIn, 키가 없으면 NoKeys, 연결 실패는 OSError·TimeoutError 그대로."""

    def __init__(self, session_base: Path | str, session_file: Path | str, *, service: str | None = None,
                 fake: bool | None = None, env: dict | None = None, factory: Callable[..., Any] | None = None):
        self.session_base, self.session_file = Path(session_base), Path(session_file)
        self.service, self.env, self.factory = service, env, factory
        self.fake = fake_enabled(env) if fake is None else fake
        self.client: Any = None

    async def get_client(self) -> Any:
        if self.fake:
            if self.client is None:
                self.client = fake_client(self.env)
            return self.client
        keys = load_keys(self.service or service_name(self.env))
        if not keys:
            raise NoKeys("API 키 없음")
        if not self.session_file.exists():
            raise NotLoggedIn("텔레그램 로그인 필요")
        if self.client is None:
            self.client = make_client(self.session_base, keys, self.factory)
        try:
            await connect(self.client)
            if not await self.client.is_user_authorized():
                raise NotLoggedIn("텔레그램 로그인 필요")
        except LOGGED_OUT as e:
            raise NotLoggedIn("텔레그램 로그인 필요") from e
        except (OSError, ConnectionError, asyncio.TimeoutError):
            await self.close()  # 반쯤 연결된 클라이언트를 버린다
            raise
        return self.client

    async def close(self) -> None:
        c, self.client = self.client, None
        if c is not None and not self.fake:
            await close_client(c)


# ───────────────────────── 로그인 상태를 저장소에 ─────────────────────────
def note_login(store: Store, state: str, by: str) -> bool:
    """텔레그램 로그인 상태를 저장소(settings.tg_login)에 남긴다. 상태가 같으면 쓰지 않는다(시각은 바뀐 때의 것).
    다른 프로세스(MCP 서버의 get_status)가 읽어 사용자에게 알린다. 바꿨으면 True."""
    cur = store.get(LOGIN_KEY)
    if isinstance(cur, dict) and cur.get("state") == state:
        return False
    store.put(LOGIN_KEY, {"state": state, "at": now_iso(), "by": by})
    return True


def read_login(store: Store) -> dict | None:
    """{"state", "at", "by"} 또는 아직 기록이 없으면 None. state: ok | logged_out | none"""
    v = store.get(LOGIN_KEY)
    return v if isinstance(v, dict) and v.get("state") in ("ok", "logged_out", "none") else None
