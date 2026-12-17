r"""PFA 설정 마법사 서버 (로컬 전용, http://127.0.0.1:8765).

실행(브라우저 방식, 개발·비교용):
    conda activate pfa
    python backend\server.py

화면과의 계약은 같은 폴더의 API.md 를 따른다.
저장소·수집·검색·브리핑·대화·일정은 core/pfa 패키지에 있고, 이 파일은 로그인·AI 연결과 HTTP 경로만 맡는다.

환경변수(개발·테스트용, 평소에는 쓰지 않음):
    PFA_KEYRING_SERVICE  keyring 서비스명 (기본 PFA)
    PFA_DATA_DIR         세션·설정 폴더 (기본 %LOCALAPPDATA%\PFA)
    PFA_INTERESTS_PATH   관심 지도 파일 (기본 <데이터 폴더>/interests.yaml)
    PFA_FAKE_TG=1        가짜 텔레그램(core/pfa/corpus.py 의 가상 글). E2E 전용
    PFA_FAKE_TG_DELAY    가짜 텔레그램이 채널 하나를 읽을 때 기다리는 초(진행 표시 확인용, 기본 0)
    PFA_FAKE_TG_FEED     가짜 텔레그램에 새 글을 넣는 파일(한 줄에 {"channel": 사용자명|제목, "text": ...}). E2E 전용
    PFA_FAKE_LLM=1       가짜 AI(core/pfa/testing.FakeLLM). 'fail:claude' 처럼 쓰면 그 AI 는 실패. E2E 전용
    PFA_FAKE_DISCORD=1   가짜 디스코드(core/pfa/testing.FakeDiscord). discord.com 을 부르지 않고 보낸 글을 <데이터 폴더>/fake-discord.jsonl 에 남긴다. E2E·pytest 전용
    PFA_TICK_SECONDS     자동 실행 확인 간격(기본 30)
    PFA_NO_BROWSER=1     시작할 때 브라우저를 열지 않음
    PFA_PORT             포트 (기본 8765)
"""
from __future__ import annotations

import asyncio
import base64
import errno
import io
import json
import logging
import os
import re
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import keyring
import keyring.errors
import qrcode
import yaml
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException
from telethon import TelegramClient, errors
from telethon.tl.types import Channel

BACKEND = Path(__file__).resolve().parent
REPO = BACKEND.parent
# 화면은 desktop/renderer 의 빌드 결과다(React). 데스크톱 앱은 같은 폴더를 pfa://app/ 으로 내보낸다.
STATIC = Path(os.environ.get("PFA_STATIC_DIR") or REPO / "desktop" / "renderer" / "dist")
CORE = REPO / "core"
sys.path.insert(0, str(CORE))
from pfa import briefing as pfa_briefing  # noqa: E402
from pfa import catalog as pfa_catalog  # noqa: E402
from pfa import chat as pfa_chat  # noqa: E402
from pfa import collect as pfa_collect  # noqa: E402
from pfa.mcpserver import connect as pfa_connect  # noqa: E402
from pfa import maintenance as pfa_maintenance  # noqa: E402
from pfa import fsutil as pfa_fsutil  # noqa: E402
from pfa import lock as pfa_lock  # noqa: E402
from pfa import notify as pfa_notify  # noqa: E402
from pfa import paths as pfa_paths  # noqa: E402
from pfa import taskjob as pfa_taskjob  # noqa: E402
from pfa import tgclient as pfa_tgclient  # noqa: E402
from pfa import schedule as pfa_schedule  # noqa: E402
from pfa import settings as pfa_settings  # noqa: E402
from pfa.settings import INTEREST_LISTS, SettingsError  # noqa: E402
from pfa import tagging as pfa_tagging  # noqa: E402
from pfa import text as pfa_text  # noqa: E402
from pfa.llm import Backend  # noqa: E402
from pfa.store import Store  # noqa: E402

sys.path.insert(0, str(BACKEND))
import winjob  # noqa: E402

HOST = "127.0.0.1"
PORT = int(os.environ.get("PFA_PORT", "8765"))
SERVICE = os.environ.get("PFA_KEYRING_SERVICE", "PFA")
_PATHS = pfa_paths.resolve()  # 경로는 core/pfa/paths.py 가 정한다(앱·수집기·MCP 서버 공통). 시험은 이 모듈 값을 바꿔 끼운다
DATA_DIR = _PATHS.data_dir
SESSION_BASE = _PATHS.session_base  # Telethon이 .session 을 붙인다
SESSION_FILE = _PATHS.session_file
CHANNELS_FILE = _PATHS.channels_file   # 옛 채널 선택. 처음 한 번 저장소로 옮기고 읽지 않는다
DB_FILE = _PATHS.db
# 옛 측정 결과 폴더(measure.json). 이제 쓰지 않고, 처음 한 번 채널 이름만 저장소로 옮긴다. 저장소 폴더가 아니라 데이터 폴더 아래.
LEGACY_OUT = Path(os.environ.get("PFA_OUT_DIR") or DATA_DIR / "out")
INTERESTS_FILE = _PATHS.interests
FAKE_TG = os.environ.get("PFA_FAKE_TG") == "1"
FAKE_LLM = os.environ.get("PFA_FAKE_LLM", "")
FAKE_DISCORD = os.environ.get("PFA_FAKE_DISCORD") == "1"
FAKE_DISCORD_FILE = DATA_DIR / "fake-discord.jsonl"
HOOK_KEY = "discord_webhook_url"  # keyring 항목(서비스는 SERVICE). 주소 자체가 비밀이라 파일·로그·응답에는 남기지 않는다
LEGACY_BOT_KEY = "tg_bot_token"  # 텔레그램 봇 알림이던 때의 항목. 있으면 지운다(purge_legacy_bot)
TICK_SECONDS = float(os.environ.get("PFA_TICK_SECONDS") or 30)
if os.environ.get("PFA_COLLECT_GAP"):  # 시험 전용: 채널 사이 간격(기본 1초)
    pfa_collect.GAP_SECONDS = float(os.environ["PFA_COLLECT_GAP"])
QR_MAX_SECONDS = 600  # QR을 자동 재발급하는 최대 시간. 넘으면 expired.
LOCK_FILE = _PATHS.lock

log = logging.getLogger("pfa.backend")
REPLACE_WAIT_SECONDS = pfa_fsutil.REPLACE_WAIT_SECONDS  # 시험이 이 값을 바꿔 끼운다. 쓰는 곳은 아래 래퍼가 값을 넘긴다


def replace_file(tmp: Path, dst: Path) -> None:
    pfa_fsutil.replace_file(tmp, dst, REPLACE_WAIT_SECONDS)


# ───────────────────────── 오류 ─────────────────────────
class ApiError(SettingsError):
    def __init__(self, status: int, message: str, **extra: Any):
        super().__init__(status, message)
        self.extra = extra


def classify(e: BaseException) -> tuple[int, str]:
    """예외 → (HTTP 상태, 사용자에게 보여 줄 한국어 문장)."""
    if isinstance(e, SettingsError):
        return e.status, e.message
    if isinstance(e, errors.ApiIdInvalidError):
        return 400, "API 키 불일치"
    if isinstance(e, errors.FloodWaitError):
        wait = f"{e.seconds // 60}분" if e.seconds >= 120 else f"{e.seconds}초"
        return 429, f"텔레그램 요청 제한 · {wait} 뒤 다시 시도"
    if isinstance(e, errors.PhoneNumberFloodError):
        return 429, "인증 요청 제한 · 몇 시간 뒤"
    if isinstance(e, errors.PhoneNumberInvalidError):
        return 400, "번호 형식 오류"
    if isinstance(e, errors.PhoneNumberBannedError):
        return 400, "사용 제한된 번호"
    if isinstance(e, errors.PhoneNumberUnoccupiedError):
        return 400, "가입되지 않은 번호"
    if isinstance(e, errors.PhoneCodeInvalidError):
        return 400, "인증 코드 불일치"
    if isinstance(e, errors.PhoneCodeExpiredError):
        return 400, "인증 코드 만료"
    if isinstance(e, errors.PasswordHashInvalidError):
        return 400, "2단계 인증 비밀번호 불일치"
    if isinstance(e, (errors.AuthKeyUnregisteredError, errors.SessionRevokedError)):
        return 401, "텔레그램 로그인 필요"
    if isinstance(e, errors.RPCError):
        return 502, "텔레그램이 요청을 거절함 · 잠시 뒤 다시 시도"
    if isinstance(e, sqlite3.OperationalError):
        return 503, "저장소 잠김 · pfa.db" if "locked" in str(e).lower() else "저장소 오류 · pfa.db"
    if isinstance(e, OSError) and not is_net_error(e):
        return file_error(e)
    if isinstance(e, (ConnectionError, OSError)):  # TimeoutError 포함
        return 503, "텔레그램 연결 실패 · 인터넷 연결 확인"
    return 500, "처리 실패 · PFA 다시 켜기"


# 통신 쪽 errno(POSIX + Windows 소켓). 파일 이름이 없는 OSError 중 이것이면 연결 문제다
NET_ERRNOS = {getattr(errno, n) for n in ("ECONNREFUSED", "ECONNRESET", "ECONNABORTED", "ENETUNREACH", "ENETDOWN", "ENETRESET",
                                          "EHOSTUNREACH", "EHOSTDOWN", "ETIMEDOUT", "ENOTCONN", "EPIPE") if hasattr(errno, n)}
NET_ERRNOS |= {10050, 10051, 10052, 10053, 10054, 10057, 10060, 10061, 10064, 10065, 11001, 11002, 11003, 11004}


def is_net_error(e: OSError) -> bool:
    """연결·소켓 오류인가. 파일 이름이 붙었거나 파일 쪽 예외(잠김·없음·권한)는 아니다.
    저장 파일이 잠겨(PermissionError) 실패했는데 '인터넷 연결 확인'이 나오던 것을 가른다."""
    if isinstance(e, (ConnectionError, TimeoutError, socket.gaierror, socket.herror, ssl.SSLError)):
        return True
    if e.filename is not None or e.filename2 is not None:
        return False
    if isinstance(e, (PermissionError, FileNotFoundError, FileExistsError, IsADirectoryError, NotADirectoryError)):
        return False
    return e.errno in NET_ERRNOS or getattr(e, "winerror", None) in NET_ERRNOS or e.errno is None


def file_error(e: OSError) -> tuple[int, str]:
    """파일 오류 → (상태, '파일 잠김 · interests.yaml' 처럼 무슨 일 · 어느 파일). 바꿔 넣기(os.replace)는 대상(filename2)을 말한다."""
    target = e.filename2 if e.filename2 is not None else e.filename
    name = f" · {Path(os.fsdecode(target)).name}" if target is not None else ""
    if e.errno == errno.ENOSPC or getattr(e, "winerror", None) in (39, 112):
        return 507, "디스크 공간 부족" + name
    if isinstance(e, PermissionError):
        return 423, "파일 잠김" + name
    if isinstance(e, FileNotFoundError):
        return 500, "파일 없음" + name
    return 500, "파일 오류" + name


def friendly(e: BaseException) -> str:
    return classify(e)[1]


def err(status: int, message: str, **extra: Any) -> JSONResponse:
    return JSONResponse({"error": message, **extra}, status_code=status)


async def read_json(request: Request) -> dict:
    try:
        data = await request.json()
    except Exception:
        raise ApiError(400, "요청 형식이 올바르지 않습니다. 화면을 새로 고친 뒤 다시 시도해 주세요.")
    if not isinstance(data, dict):
        raise ApiError(400, "요청 형식이 올바르지 않습니다. 화면을 새로 고친 뒤 다시 시도해 주세요.")
    return data


# ───────────────────────── 키 (keyring) ─────────────────────────
def load_keys() -> tuple[int, str] | None:
    return pfa_tgclient.load_keys(SERVICE)  # 구현은 core/pfa/tgclient.py(수집기와 같은 함수). 시험이 이 이름을 바꿔 끼운다


def validate_keys(api_id: Any, api_hash: Any) -> tuple[str, str]:
    api_id = str(api_id or "").strip()
    api_hash = str(api_hash or "").strip().lower()
    fields: dict[str, str] = {}
    if not api_id:
        fields["api_id"] = "api_id 칸이 비어 있습니다."
    elif not api_id.isdigit():
        fields["api_id"] = "api_id 는 숫자만 적어 주세요(예: 12345678). 띄어쓰기나 글자가 섞여 있습니다."
    elif len(api_id) > 12:
        fields["api_id"] = "api_id 가 너무 깁니다. my.telegram.org 의 App api_id 값을 그대로 옮겨 주세요."
    if not api_hash:
        fields["api_hash"] = "api_hash 칸이 비어 있습니다."
    elif not re.fullmatch(r"[0-9a-f]{32}", api_hash):
        if len(api_hash) != 32:
            fields["api_hash"] = (f"api_hash 는 32글자여야 하는데 지금 {len(api_hash)}글자입니다. "
                                  "앞뒤를 빠뜨리지 말고 그대로 붙여 넣어 주세요.")
        else:
            fields["api_hash"] = "api_hash 는 숫자 0~9 와 영문 a~f 로만 이루어져 있습니다. 다른 글자가 섞여 있습니다."
    if fields:
        raise ApiError(400, " ".join(fields.values()), fields=fields)
    return api_id, api_hash


# ───────────────────────── 텔레그램 클라이언트 ─────────────────────────
class TG:
    client: TelegramClient | None = None
    keys: tuple[int, str] | None = None
    me: dict | None = None
    lock: asyncio.Lock | None = None
    dialogs: dict[int, dict] = {}
    entities: dict[int, Any] = {}   # 구독 채널의 텔레그램 객체(글 수 추정에 다시 쓴다)
    # 로그인 진행 상태
    qr = None
    qr_task: asyncio.Task | None = None
    qr_status = "idle"  # waiting|need_password|done|expired
    qr_png: str | None = None
    qr_error: str | None = None
    pw_hint: str | None = None      # 2단계 인증 비밀번호 힌트
    phone: str | None = None
    phone_code_hash: str | None = None
    # 연결 상태: ok | offline(세션은 있는데 연결 안 됨) | logged_out(세션 없음·풀림) | none(키 없음) | checking
    state = "checking"
    check_task: asyncio.Task | None = None


def me_dict(user) -> dict:
    name = " ".join(x for x in (user.first_name, user.last_name) if x).strip()
    note_account(user)
    return {"name": name or (user.username or "이름 없음"), "username": user.username}


def note_account(user) -> None:
    """로그인한 텔레그램 계정을 기억한다. 다른 계정으로 로그인했을 때만 채널 선택을 지운다(키 초기화만으로는 지우지 않는다, U-B 7)."""
    uid = getattr(user, "id", None)
    if not isinstance(uid, int) or Core.locked_out:
        return
    try:
        st = store()
        prev = st.get("tg_user_id")
        if prev is not None and int(prev) != uid:
            st.clear_selected()
        if prev != uid:
            st.put("tg_user_id", uid)
    except Exception as e:  # 저장소를 못 열어도 로그인은 그대로
        log.warning("계정 기록 실패: %s", e)


async def password_hint(c: TelegramClient) -> str | None:
    """2단계 인증 비밀번호 힌트(사용자가 텔레그램에 적어 둔 것). 못 읽으면 None."""
    try:
        from telethon.tl.functions.account import GetPasswordRequest
        pw = await c(GetPasswordRequest())
        hint = (getattr(pw, "hint", None) or "").strip()
        return hint[:60] or None
    except Exception:
        return None


async def get_client() -> TelegramClient:
    """서버 이벤트 루프 안에서 하나뿐인 Telethon 클라이언트를 돌려준다(필요하면 만들고 연결)."""
    if TG.lock is None:
        TG.lock = asyncio.Lock()
    async with TG.lock:
        keys = load_keys()
        if not keys:
            raise ApiError(400, "API 키 없음")
        if FAKE_TG:
            if TG.client is None:
                TG.client, TG.keys = pfa_tgclient.fake_client(), keys
            return TG.client
        if TG.client is not None and TG.keys != keys:
            await drop_client()
        if TG.client is None:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            TG.client = pfa_tgclient.make_client(SESSION_BASE, keys, TelegramClient)
            TG.keys = keys
        await pfa_tgclient.connect(TG.client)
        return TG.client


async def drop_client() -> None:
    cancel_qr()
    c, TG.client, TG.keys, TG.me = TG.client, None, None, None
    TG.dialogs = {}
    if c is not None:
        try:
            await c.disconnect()
        except Exception:
            pass
        try:
            c.session.close()
        except Exception:
            pass


_LOGGED_OUT = pfa_tgclient.LOGGED_OUT


def record_login(state: str) -> None:
    """텔레그램 로그인 상태(ok | logged_out)를 저장소에 남긴다: 수집기·MCP 서버가 읽는다. 저장소를 못 열어도 앱은 그대로."""
    if Core.locked_out:
        return
    try:
        pfa_tgclient.note_login(store(), state, "app")
    except Exception as e:
        log.warning("로그인 상태 기록 실패: %s", e)


async def authorized_client() -> TelegramClient:
    """로그인된 클라이언트. 연결 실패면 TG.state = offline, 로그인이 풀렸으면 logged_out 으로 두고 예외를 그대로 올린다."""
    try:
        c = await get_client()
        authorized = await c.is_user_authorized()
    except _LOGGED_OUT:
        TG.me, TG.state = None, "logged_out"
        record_login("logged_out")
        raise
    except ApiError:
        raise
    except (OSError, ConnectionError, asyncio.TimeoutError):
        TG.state = "offline"
        await drop_client()  # 반쯤 연결된 클라이언트를 버려 다음 시도가 새로 연결하게
        raise
    if not authorized:
        TG.me, TG.state = None, "logged_out"
        record_login("logged_out")
        raise ApiError(401, "텔레그램 로그인 필요")
    TG.state = "ok"
    record_login("ok")
    return c


async def check_telegram() -> str:
    """텔레그램 연결 상태를 확인해 TG.state 에 둔다. 세션 파일이 있는데 연결이 안 되면 'offline'(로그인이 풀린 것이 아니다)."""
    if not load_keys():
        TG.state = "none"
        return TG.state
    if not (SESSION_FILE.exists() or FAKE_TG):
        TG.me, TG.state = None, "logged_out"
        record_login("logged_out")
        return TG.state
    try:
        c = await authorized_client()
        if TG.me is None:
            TG.me = me_dict(await c.get_me())
    except ApiError as e:
        if e.status != 401:
            TG.state = "offline"
    except _LOGGED_OUT:
        pass
    except Exception as e:
        log.info("텔레그램 상태 확인 실패: %s", e)
        TG.state = "offline"
    return TG.state


def start_check() -> asyncio.Task:
    if TG.check_task is None or TG.check_task.done():
        TG.check_task = asyncio.create_task(check_telegram())
    return TG.check_task


async def current_me() -> dict | None:
    if TG.me:
        return TG.me
    await check_telegram()
    return TG.me


def delete_session_files() -> None:
    for p in (SESSION_FILE, DATA_DIR / "telegram.session-journal"):
        try:
            p.unlink(missing_ok=True)
        except OSError as e:
            log.warning("세션 파일 삭제 실패 %s: %s", p, e)


def qr_png(url: str) -> str:
    img = qrcode.make(url, box_size=8, border=2)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def cancel_qr() -> None:
    if TG.qr_task and not TG.qr_task.done():
        TG.qr_task.cancel()
    TG.qr_task = None
    TG.qr = None


async def qr_loop() -> None:
    """QR이 스캔될 때까지 기다리고, 만료되면 새 QR로 바꾼다."""
    deadline = time.monotonic() + QR_MAX_SECONDS
    while True:
        try:
            user = await TG.qr.wait()
            TG.me = me_dict(user)
            TG.qr_status, TG.state = "done", "ok"
            record_login("ok")
            return
        except asyncio.TimeoutError:
            if time.monotonic() > deadline:
                TG.qr_status = "expired"
                TG.qr_error = "QR 유효 시간 지남"
                return
            try:
                await TG.qr.recreate()
                TG.qr_png = qr_png(TG.qr.url)
                TG.qr_status = "waiting"
            except Exception as e:
                TG.qr_status, TG.qr_error = "expired", friendly(e)
                return
        except errors.SessionPasswordNeededError:
            TG.pw_hint = await password_hint(TG.client) if TG.client is not None else None
            TG.qr_status = "need_password"
            return
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.exception("QR 로그인 대기 중 오류")
            TG.qr_status, TG.qr_error = "expired", friendly(e)
            return


# ───────────────────────── 저장소 (core/pfa) ─────────────────────────
class Core:
    store: Store | None = None
    pipeline: pfa_schedule.Pipeline | None = None
    rules_task: asyncio.Task | None = None
    locked_out = False
    task_checked = False   # 이번 실행에서 수집기 작업 등록을 확인했는가(ensure_collector_task)
    task_check: asyncio.Task | None = None
    chat_tasks: set = set()
    estimate_task: asyncio.Task | None = None
    estimate: pfa_collect.EstimateProgress | None = None


def store() -> Store:
    if Core.store is None:
        Core.store = Store(DB_FILE)
        migrate_legacy(Core.store)
    return Core.store


def migrate_legacy(st: Store) -> None:
    """옛 버전의 파일에서 한 번만 옮긴다: channels.json(채널 선택), measure.json(채널 이름).
    옛 파일은 지우지 않는다. 옛 day.jsonl·measure.csv 는 쓰지 않는다(새 수집이 7일치를 저장소에 다시 받는다)."""
    if not st.get("migrated_channels_json") and not st.selected_channels():
        try:
            data = json.loads(CHANNELS_FILE.read_text(encoding="utf-8"))
            chans = [c for c in data if isinstance(c, dict) and "id" in c]
            if chans:
                st.set_selected(chans)
                log.info("channels.json 에서 채널 %d곳을 옮겼습니다", len(chans))
        except (OSError, ValueError):
            pass
        st.put("migrated_channels_json", True)
    if not st.get("migrated_measure_json"):
        try:
            n = pfa_collect.import_measure(st, json.loads((LEGACY_OUT / "measure.json").read_text(encoding="utf-8")))
            if n:
                log.info("measure.json 에서 채널 이름 %d개를 옮겼습니다", n)
        except (OSError, ValueError):
            pass
        st.put("migrated_measure_json", True)
    # 끝나지 못한 작업(앱이 중간에 닫힘)
    pfa_briefing.recover_interrupted(st)   # 만드는 중 표시가 남은 브리핑(running 은 failed 로, 다시 요약 중이던 것은 표시만 지움)
    st.x("UPDATE chat_messages SET status = 'error', error = '중단되었습니다.' WHERE status IN ('pending', 'queued')")


def load_selected() -> list[dict]:
    return store().selected_channels()


def normalize_phone(raw: str) -> str:
    digits = "".join(ch for ch in raw if ch.isdigit() or ch == "+")
    if digits.startswith("+"):
        return digits
    if digits.startswith("0"):
        return "+82" + digits[1:]
    return "+" + digits


# ───────────────────────── LLM (AI 구독 연결, API.md 5절 v3) ─────────────────────────
# 앱은 토큰·비밀번호를 다루지 않는다. 공식 CLI를 수정 없이 하위 프로세스로 부르고, 로그인도 그 CLI가 한다.
# 로그인은 이 PC 의 것을 그대로 쓴다(12-11, Orca 와 같은 방식): PC 에 이미 로그인된 claude·codex 가 있으면 PFA 에서 다시 로그인하지 않는다.
# PFA 의 '로그인' 단추는 사용자가 터미널에서 `claude auth login` 을 한 것과 같고, PC 의 로그인을 푸는 '로그아웃'은 PFA 에 두지 않는다.
# 요약·대화 호출은 로그인만 빌리고 사용자 맞춤(CLAUDE.md·플러그인·훅·MCP, Codex 설정 파일)은 읽지 않는다(cli_command 의 격리 옵션), 대화 기록도 남기지 않는다.
# PFA 전용 계정 폴더(따로 로그인)는 PFA_AI_HOME 을 줬을 때와 시험에서만 쓴다: 시험은 PC 의 실제 로그인을 읽지도 바꾸지도 않는다.
PROVIDERS = ("claude", "codex", "ollama")
LLM_FILE = DATA_DIR / "llm.json"
LLM_WORKDIR = DATA_DIR / "llm-work"  # CLI를 빈 폴더에서 실행해 프로젝트 파일을 읽지 않게 한다


def _own_ai_home() -> Path | None:
    """PFA 전용 계정 폴더(없으면 None = PC 의 로그인을 쓴다). PFA_AI_HOME 이 있으면 그 폴더, 시험(PFA_TEST_RUN=1)이면 데이터 폴더 안."""
    v = os.environ.get("PFA_AI_HOME")
    if v:
        return Path(v)
    return DATA_DIR / "ai" if os.environ.get("PFA_TEST_RUN") == "1" else None


AI_HOME = _own_ai_home()
OWN_LOGIN = AI_HOME is not None       # False = PC 의 로그인을 그대로 쓴다
CLAUDE_HOME = AI_HOME / "claude" if AI_HOME else None  # Windows 에서는 로그인이 이 폴더의 .credentials.json 에 저장된다(Claude Code 문서)
CODEX_HOME = AI_HOME / "codex" if AI_HOME else None    # 로그인은 이 폴더의 auth.json (cli_auth_credentials_store = "file")
MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/\-]{0,79}")
IS_WINDOWS = os.name == "nt"
NO_WINDOW = subprocess.CREATE_NO_WINDOW if IS_WINDOWS else 0
LOCAL = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))

PROVIDER_INFO: dict[str, dict] = {
    "claude": {
        "name": "Claude", "subscription": "Claude Pro / Max",
        "models": [{"id": "sonnet", "label": "Sonnet"}, {"id": "opus", "label": "Opus"}, {"id": "haiku", "label": "Haiku"}],
        # 공식 문서 https://code.claude.com/docs/en/setup (Windows PowerShell 네이티브 설치)
        "install": {"command": "irm https://claude.ai/install.ps1 | iex",
                    "url": "https://code.claude.com/docs/en/setup", "note": "공식 설치 스크립트"},
        # 설치 후 서버를 다시 켜지 않아도 찾을 수 있도록 공식 설치 위치도 본다
        "extra_paths": [Path.home() / ".local" / "bin" / "claude.exe"],
    },
    "codex": {
        "name": "ChatGPT (Codex)", "subscription": "ChatGPT Plus / Pro",
        "models": [],  # `codex debug models` 로 이 계정이 쓸 수 있는 목록을 받는다
        # 공식 README https://github.com/openai/codex (Windows 설치 명령)
        "install": {"command": "irm https://chatgpt.com/codex/install.ps1 | iex",
                    "url": "https://github.com/openai/codex#readme", "note": "공식 설치 스크립트"},
        "extra_paths": [LOCAL / "Programs" / "OpenAI" / "Codex" / "bin" / "codex.exe"],
    },
    "ollama": {
        "name": "로컬 모델 (Ollama)", "subscription": "무료, 이 PC에서 실행",
        "models": [],  # `ollama list` 로 이 PC에 받은 모델을 읽는다
        # 공식 다운로드 페이지 https://ollama.com/download/windows
        "install": {"command": "irm https://ollama.com/install.ps1 | iex",
                    "url": "https://ollama.com/download/windows", "note": "공식 설치 스크립트. 설치 뒤 ollama pull 로 모델을 받는다"},
        "extra_paths": [LOCAL / "Programs" / "Ollama" / "ollama.exe"],
    },
}
LOGIN_ARGS = {"claude": ["auth", "login"], "codex": ["login"]}
LOGOUT_ARGS = {"claude": ["auth", "logout"], "codex": ["logout"]}

# 하위 CLI에 넘기지 않는 변수
#  - 에이전트 터미널(Orca, 상위 Claude Code·Codex 세션)이 주입한 것: CLAUDECODE, CLAUDE_CODE_*, CLAUDE_PID, ORCA_*,
#    CODEX_THREAD_ID, CODEX_SANDBOX*, CODEX_CI 등. 남아 있으면 CLI가 자기를 하위 세션으로 여긴다.
#  - 계정을 바꾸는 것: API 키·토큰 변수(사용자 환경에 있어도 구독 로그인 대신 종량제 키로 불리지 않게).
#    CLAUDE_CONFIG_DIR·CODEX_HOME 은 사용자가 정해 둔 값을 그대로 둔다(전용 계정 폴더를 쓸 때만 그 폴더로 덮어쓴다).
_AGENT_VARS = {"CLAUDECODE", "CLAUDE_PID", "CLAUDE_AGENT_SDK_VERSION", "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE",
               "CLAUDE_EFFORT", "CODEX_THREAD_ID", "CODEX_CI"}
_AGENT_PREFIXES = ("CLAUDE_CODE_", "ORCA_", "CODEX_SANDBOX")
_CREDENTIAL_VARS = {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN"}
CODEX_CONFIG = 'cli_auth_credentials_store = "file"\n'


def ensure_ai_homes() -> None:
    """빈 작업 폴더를 만든다. 전용 계정 폴더를 쓸 때만 그 폴더도 만든다(PC 의 ~/.claude·~/.codex 에는 아무것도 만들지 않는다)."""
    LLM_WORKDIR.mkdir(parents=True, exist_ok=True)
    if CLAUDE_HOME is None or CODEX_HOME is None:
        return
    for d in (CLAUDE_HOME, CODEX_HOME):
        d.mkdir(parents=True, exist_ok=True)
    cfg = CODEX_HOME / "config.toml"
    if not cfg.exists():
        cfg.write_text(CODEX_CONFIG, encoding="utf-8")


def cli_env() -> dict[str, str]:
    """PFA 가 부르는 claude·codex·ollama 의 환경. 보통은 PC 의 로그인 그대로(사용자의 터미널과 같은 계정 폴더), 전용 계정 폴더를 쓸 때만 그 폴더."""
    env = {k: v for k, v in os.environ.items()
           if k not in _AGENT_VARS and not k.startswith(_AGENT_PREFIXES) and k not in _CREDENTIAL_VARS}
    if CLAUDE_HOME is not None and CODEX_HOME is not None:
        env["CLAUDE_CONFIG_DIR"] = str(CLAUDE_HOME)
        env["CODEX_HOME"] = str(CODEX_HOME)
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def find_exe(pid: str) -> str | None:
    exe = shutil.which(pid)
    if exe:
        return exe
    for p in PROVIDER_INFO[pid]["extra_paths"]:
        if p.is_file():
            return str(p)
    return None


def run_cli(args: list[str], timeout: float, stdin: str | None = None) -> subprocess.CompletedProcess:
    """CLI 한 번. 시간이 넘으면 프로그램 나무 전체를 끝낸다(손자가 출력 통로를 쥐고 남아 기다림이 끝나지 않는 일을 막는다)."""
    ensure_ai_homes()
    p = subprocess.Popen(args, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", env=cli_env(),
                         cwd=str(LLM_WORKDIR), creationflags=NO_WINDOW)
    try:
        out, err_ = p.communicate(input=stdin, timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_tree(p)
        try:
            p.communicate(timeout=5)
        except (subprocess.TimeoutExpired, ValueError, OSError):
            pass
        raise
    return subprocess.CompletedProcess(args, p.returncode, out, err_)


def kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if IS_WINDOWS:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)
    else:
        proc.kill()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def mask_email(email: str | None) -> str | None:
    if not email or "@" not in email:
        return None
    local, domain = email.split("@", 1)
    return (local[0] + "***" if local else "***") + "@" + domain


def short_tail(text: str, n: int = 300) -> str:
    """오류 출력에서 사람이 읽을 부분만 짧게 뽑는다(JSON 오류면 message 값)."""
    text = (text or "").strip()
    msgs = re.findall(r'"message"\s*:\s*"((?:[^"\\]|\\.)+)"', text)
    if msgs:
        text = msgs[-1].replace('\\"', '"')
    return text[-n:] if text else ""


_CODEX_ERR = re.compile(r"^(ERROR:|error:|\S+Z\s+ERROR\b)")


def error_text(pid: str, text: str, prompt: str | None = None) -> str:
    """오류 판정에 쓸 부분만: 프롬프트를 되풀이한 줄(텔레그램 글)은 빼고, Codex 는 ERROR 줄만."""
    lines = (text or "").splitlines()
    if prompt:
        echo = {ln.strip() for ln in prompt.splitlines() if ln.strip()}
        lines = [ln for ln in lines if ln.strip() not in echo]
    if pid == "codex":
        errs = [ln for ln in lines if _CODEX_ERR.match(ln.strip())]
        lines = errs or [ln for ln in lines if ln.strip() and not ln.lower().startswith(("warning", "openai codex", "--------"))][-3:]
    return "\n".join(lines)


_AUTH_RE = re.compile(r"\b401\b|unauthori[sz]ed|failed to authenticate|not logged in|please run /login|invalid api key|"
                      r"oauth token has expired|authentication_error|login required", re.I)
_QUOTA_RE = re.compile(r"rate.?limit|usage limit|limit reached|\b429\b|quota|too many requests", re.I)
_NET_RE = re.compile(r"stream disconnected|error sending request|connection (refused|reset|closed|error)|timed out|dns error|"
                     r"network is unreachable|could not resolve|econnreset|enotfound", re.I)


def explain_llm_error(pid: str, text: str, prompt: str | None = None) -> str:
    """CLI 오류 출력 → 사용자에게 보여 줄 짧은 상태값. 프롬프트 되풀이(Codex stderr)는 판정에서 뺀다."""
    text = error_text(pid, text, prompt)
    low = (text or "").lower()
    detail = short_tail(text, 200)
    if any(s in low for s in ("unrecognized_model", "issue with the selected model", "model_not_found",
                              "not supported when using codex", "model is not supported", "does not exist")) \
            or (pid == "ollama" and "not found" in low):
        if pid == "ollama":
            return "이 PC에 받아 둔 모델이 아닙니다. 목록에 있는 모델을 고르거나 먼저 ollama pull 로 받아 주세요."
        return "이 계정에서 쓸 수 없는 모델입니다. 목록에 있는 다른 모델을 골라 주세요."
    if _AUTH_RE.search(text):
        return "AI 로그인 필요"
    if _QUOTA_RE.search(text):
        return "구독 사용 한도 도달"
    if pid == "ollama" and any(s in low for s in ("could not connect", "connection refused", "server not responding")):
        return "Ollama 꺼짐"
    if _NET_RE.search(text):
        return "AI 서버 연결 실패 · 인터넷 연결 확인"
    return "AI 오류" + (f" ({detail})" if detail else "")


# 웹 검색을 켠 호출에서만 여는 도구. 그 밖의 도구(파일·셸·MCP)는 켜든 끄든 닫혀 있다.
# Claude Code(2.1.x, code.claude.com/docs/en/cli-reference·permissions·headless):
#   --tools 는 쓸 수 있는 내장 도구 목록("" 은 없음). MCP 도구는 --tools 와 상관없어 --strict-mcp-config(설정 파일의 MCP 서버를 읽지 않음)
#   + --disallowedTools mcp__* 로 막는다. WebSearch·WebFetch 는 승인이 필요한 도구라 -p 에서는 --allowedTools 로 미리 허락해야 돈다.
#   --permission-mode dontAsk: 미리 허락하지 않은 호출은 묻지 않고 거절.
# Codex CLI(0.144, learn.chatgpt.com/codex/web-search·config-reference): web_search = "live" | "disabled"
#   (로컬 실행의 기본값은 cached 라 끌 때도 명시한다). features.shell_tool = false 로 명령 실행 도구를 뺀다(--disable shell_tool).
# 웹 질문에서도 WebSearch(검색 결과 요약)만 연다. WebFetch(임의 주소 열기)는 프롬프트 속 글의 지시로 개인 정보를 바깥 주소에
# 실어 보낼 수 있는 길이라 닫는다(개발 검토 7번).
CLAUDE_WEB_TOOLS = "WebSearch"
# --safe-mode: CLAUDE.md·스킬·플러그인·훅·MCP 같은 사용자 맞춤을 읽지 않는다(로그인·모델은 그대로, 2.1.327 --help).
#   작업 폴더의 조상(…\AppData, 사용자 홈)에 CLAUDE.md 가 생겨도 프롬프트에 섞이지 않게(개발 검토 16번).
CLAUDE_ISOLATION = ["--safe-mode"]
# Codex: 기본으로 켜진 기능 가운데 이것만 남기고 모두 끈다(브라우저·컴퓨터 조작·앱 커넥터·하위 에이전트·플러그인·셸 …).
# 남기는 것은 로그인·전송에 필요한 것뿐이다. 이름은 설치본의 `codex features list` 에서 읽는다(모르는 이름을 끄면 codex 가 거절한다).
CODEX_KEEP = {"auth_elicitation", "secret_auth_storage", "enable_request_compression", "remote_compaction_v2"}
_CODEX_FEATURES: dict[str, list[str]] = {}
_FEATURE_RE = re.compile(r"^([a-z0-9_]+)\s+(.+?)\s+(true|false)\s*$")


def codex_disable_list(exe: str) -> list[str]:
    """끌 Codex 기능 이름(설치본마다 한 번 읽어 둔다). 읽지 못하면 셸 도구만."""
    key = exe
    try:
        key = f"{exe}:{os.path.getmtime(exe)}"
    except OSError:
        pass
    if key in _CODEX_FEATURES:
        return _CODEX_FEATURES[key]
    names: list[str] = []
    try:
        p = run_cli([exe, "features", "list"], timeout=30)
        for ln in (p.stdout or "").splitlines():
            m = _FEATURE_RE.match(ln.strip())
            if m and m.group(3) == "true" and m.group(2).strip() != "removed" and m.group(1) not in CODEX_KEEP:
                names.append(m.group(1))
    except (OSError, subprocess.TimeoutExpired) as e:
        log.warning("codex features list 실패: %s", e)
    if "shell_tool" not in names:
        names.append("shell_tool")
    _CODEX_FEATURES[key] = names
    return names


def cli_command(pid: str, exe: str, model: str, *, effort: str = "medium", schema: dict | None = None, web: bool = False,
                last_msg: Path | None = None, schema_file: Path | None = None) -> list[str]:
    """CLI 한 번의 인자 목록. 프롬프트는 늘 stdin 이다."""
    if pid == "claude":
        cmd = [exe, "-p", "--model", model, "--output-format", "json", "--no-session-persistence", *CLAUDE_ISOLATION,
               "--strict-mcp-config", "--disallowedTools", "mcp__*", "--permission-mode", "dontAsk"]
        cmd += ["--tools", CLAUDE_WEB_TOOLS, "--allowedTools", CLAUDE_WEB_TOOLS] if web else ["--tools", ""]
        if schema:
            cmd += ["--json-schema", json.dumps(schema, ensure_ascii=True, separators=(",", ":"))]
        return cmd
    if pid == "codex":
        # --ignore-user-config: ~/.codex/config.toml 의 모델·추론 강도 설정에 휘둘리지 않게(파일은 건드리지 않음)
        cmd = [exe, "exec", "--skip-git-repo-check", "--sandbox", "read-only", "--ephemeral",
               "--ignore-user-config", "--ignore-rules", "-c", "mcp_servers={}"]
        for name in codex_disable_list(exe):
            cmd += ["--disable", name]
        cmd += ["-m", model, "-c", f'model_reasoning_effort="{effort}"', "-c", f'web_search="{"live" if web else "disabled"}"']
        if last_msg is not None:
            cmd += ["-o", str(last_msg)]
        if schema_file is not None:
            cmd += ["--output-schema", str(schema_file)]
        cmd.append("-")
        return cmd
    if web:
        raise ValueError("웹 검색을 지원하지 않는 AI입니다.")
    return [exe, "run", model]


def llm_call(pid: str, model: str, prompt: str, timeout: float, effort: str = "medium", schema: dict | None = None,
             web: bool = False) -> dict:
    """CLI를 한 번 부른다. 프롬프트는 stdin 으로만 넘긴다. → {ok, seconds, text, usage, error, json}
    schema 가 있으면 구조화 출력: claude --json-schema(인자, 고정 문자열), codex --output-schema(파일).
    web=True 면 그 호출에서만 웹 검색 도구를 연다(cli_command)."""
    res: dict[str, Any] = {"ok": False, "seconds": None, "text": "", "usage": None, "error": None, "json": None}
    exe = find_exe(pid)
    if not exe:
        res["error"] = "설치 안 됨"
        return res
    if not MODEL_RE.fullmatch(model or ""):
        res["error"] = "모델 이름 오류"
        return res
    if web and pid not in ("claude", "codex"):
        res["error"] = "웹 검색을 지원하지 않는 AI입니다."
        return res
    last_msg = schema_file = None
    if pid == "codex":
        ensure_ai_homes()
        last_msg = LLM_WORKDIR / f"codex-last-{os.getpid()}-{threading.get_ident()}.txt"
        last_msg.unlink(missing_ok=True)
        if schema:
            schema_file = LLM_WORKDIR / f"schema-{os.getpid()}-{threading.get_ident()}.json"
            schema_file.write_text(json.dumps(schema, ensure_ascii=False), encoding="utf-8")
    cmd = cli_command(pid, exe, model, effort=effort, schema=schema, web=web, last_msg=last_msg, schema_file=schema_file)
    t0 = time.time()
    try:
        p = run_cli(cmd, timeout=timeout, stdin=prompt)
    except subprocess.TimeoutExpired:
        res["error"] = f"{int(timeout // 60) or 1}분 안에 응답이 오지 않아 멈춤"
        return res
    except OSError as e:
        res["error"] = f"프로그램을 실행하지 못했습니다: {e}"
        return res
    finally:
        if schema_file:
            schema_file.unlink(missing_ok=True)
    res["seconds"] = round(time.time() - t0, 1)
    out, errout = p.stdout or "", p.stderr or ""
    if pid == "claude":
        try:
            j = json.loads(out)
        except json.JSONDecodeError:
            res["error"] = explain_llm_error(pid, errout + "\n" + out, prompt)
            return res
        res["usage"] = j.get("usage")
        res["text"] = str(j.get("result") or "")
        if isinstance(j.get("structured_output"), (dict, list)):
            res["json"] = j["structured_output"]
        if j.get("is_error") or p.returncode != 0:
            res["error"] = explain_llm_error(pid, res["text"] + "\n" + errout, prompt)
            return res
    elif pid == "codex":
        if last_msg and last_msg.exists():
            res["text"] = last_msg.read_text(encoding="utf-8", errors="replace")
            last_msg.unlink(missing_ok=True)
        else:
            res["text"] = out
        if p.returncode != 0:
            res["error"] = explain_llm_error(pid, errout, prompt)
            return res
    else:
        res["text"] = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", out)  # 진행 표시용 제어 문자 제거
        if p.returncode != 0:
            res["error"] = explain_llm_error(pid, errout + "\n" + out, prompt)
            return res
    if not res["text"].strip() and res["json"] is None:
        res["error"] = "AI 빈 응답"
        return res
    res["ok"] = True
    return res


# ── 상태 검사 ──
def first_line(text: str) -> str:
    return next((ln.strip() for ln in (text or "").splitlines() if ln.strip()), "")


def cli_version(exe: str) -> str | None:
    try:
        p = run_cli([exe, "--version"], timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"\d+\.\d+(\.\d+)?", p.stdout + p.stderr)
    return m.group(0) if m else (first_line(p.stdout) or None)


def codex_models(exe: str) -> list[dict]:
    """이 계정이 쓸 수 있는 codex 모델(`codex debug models`, 실패하면 설치본에 든 목록)."""
    for extra in ([], ["--bundled"]):
        try:
            p = run_cli([exe, "debug", "models", *extra], timeout=40)
            data = json.loads(p.stdout)
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            continue
        items = data.get("models", data) if isinstance(data, dict) else data
        models = []
        for m in sorted((x for x in items if isinstance(x, dict)), key=lambda x: x.get("priority") or 999):
            if m.get("visibility", "list") != "list" or not m.get("slug"):
                continue
            label = m.get("display_name") or m["slug"]
            models.append({"id": m["slug"], "label": label})
        if models:
            return models
    return []


def provider_status(pid: str) -> dict:
    info = PROVIDER_INFO[pid]
    if FAKE_LLM and pid == "claude":  # E2E 전용: 가짜 AI 는 Claude 자리에 로그인된 것으로 보인다(실제 CLI 는 부르지 않음)
        return {"id": pid, "name": info["name"], "subscription": info["subscription"], "installed": True, "version": "fake",
                "logged_in": True, "account": {"email": None, "method": "가짜 AI(시험)"}, "login_expires_at": None,
                "models": list(info["models"]), "custom_model_allowed": True, "status_error": None, "pc_login": not OWN_LOGIN}
    st: dict[str, Any] = {"id": pid, "name": info["name"], "subscription": info["subscription"],
                          "installed": False, "version": None, "logged_in": False, "account": None,
                          "login_expires_at": None, "models": list(info["models"]), "custom_model_allowed": True,
                          "status_error": None, "pc_login": not OWN_LOGIN and pid in LOGIN_ARGS}
    if pid == "ollama":
        st["running"] = False
    exe = find_exe(pid)
    if not exe:
        return st
    st["installed"] = True
    st["version"] = cli_version(exe)
    try:
        if pid == "claude":
            p = run_cli([exe, "auth", "status", "--json"], timeout=30)
            j = json.loads(p.stdout)
            st["logged_in"] = bool(j.get("loggedIn"))
            if st["logged_in"]:
                method = j.get("authMethod")
                st["account"] = {"email": mask_email(j.get("email")),
                                 "method": {"claude.ai": "claude.ai 구독"}.get(method, method)}
                st["login_expires_at"] = j.get("loginExpiresAt")
        elif pid == "codex":
            p = run_cli([exe, "login", "status"], timeout=30)
            text = (p.stdout + "\n" + p.stderr).strip()  # 상태 문장은 stderr 로 나온다
            st["logged_in"] = p.returncode == 0 and "logged in" in text.lower() and "not logged in" not in text.lower()
            if st["logged_in"]:
                low = text.lower()
                method = "ChatGPT 구독" if "chatgpt" in low else ("API 키(종량제)" if "api key" in low else first_line(text))
                st["account"] = {"email": None, "method": method}
                st["models"] = codex_models(exe)
        else:
            p = run_cli([exe, "list"], timeout=30)
            st["running"] = p.returncode == 0
            st["logged_in"] = st["running"]  # 로그인이 없는 대신 '켜져 있음'을 같은 자리에 쓴다
            if st["running"]:
                names = [ln.split()[0] for ln in p.stdout.splitlines()[1:] if ln.strip()]
                st["models"] = [{"id": n, "label": f"{n} (설치됨)"} for n in names]
            else:
                st["status_error"] = "Ollama가 꺼져 있습니다. 시작 메뉴에서 Ollama를 실행해 주세요."
    except subprocess.TimeoutExpired:
        st["status_error"] = "상태 확인이 너무 오래 걸려 멈췄습니다. '다시 확인'을 눌러 주세요."
    except (OSError, ValueError) as e:
        st["status_error"] = f"상태를 확인하지 못했습니다: {e}"
    return st


# ── 설정 (llm.json) ──
def default_llm_settings() -> dict:
    return {"order": list(PROVIDERS), "models": {"claude": "sonnet"},
            "enabled": {"claude": True, "codex": True, "ollama": False}}


def load_llm_settings() -> dict:
    s = default_llm_settings()
    try:
        data = json.loads(LLM_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return s
    try:
        return clean_llm_settings(data, base=s)
    except ApiError:
        return s


def clean_llm_settings(data: dict, base: dict | None = None) -> dict:
    s = base or load_llm_settings()
    out = {"order": list(s["order"]), "models": dict(s["models"]), "enabled": dict(s["enabled"])}
    if "order" in data:
        order = data["order"]
        if not isinstance(order, list) or any(o not in PROVIDERS for o in order):
            raise ApiError(400, "AI 순서 형식이 올바르지 않습니다. 화면을 새로 고친 뒤 다시 시도해 주세요.")
        order = list(dict.fromkeys(order))
        out["order"] = order + [p for p in PROVIDERS if p not in order]
    if "models" in data:
        models = data["models"]
        if not isinstance(models, dict):
            raise ApiError(400, "모델 설정 형식이 올바르지 않습니다.")
        for k, v in models.items():
            if k not in PROVIDERS:
                raise ApiError(400, f"알 수 없는 AI입니다: {k}")
            if v in (None, ""):
                out["models"].pop(k, None)
                continue
            if not isinstance(v, str) or not MODEL_RE.fullmatch(v.strip()):
                raise ApiError(400, f"{PROVIDER_INFO[k]['name']} 모델 이름이 올바르지 않습니다. 영문·숫자·.-_:/ 만 쓸 수 있습니다.")
            out["models"][k] = v.strip()
    if "enabled" in data:
        enabled = data["enabled"]
        if not isinstance(enabled, dict) or any(k not in PROVIDERS or not isinstance(v, bool) for k, v in enabled.items()):
            raise ApiError(400, "사용 여부 설정 형식이 올바르지 않습니다.")
        out["enabled"].update(enabled)
    return out


def save_llm_settings(s: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = LLM_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    replace_file(tmp, LLM_FILE)


def model_for(pid: str, st: dict | None = None, settings: dict | None = None) -> str | None:
    settings = settings or load_llm_settings()
    m = settings["models"].get(pid)
    if m:
        return m
    models = (st or {}).get("models") or PROVIDER_INFO[pid]["models"]
    return models[0]["id"] if models else None


LLM_TESTS_FILE = DATA_DIR / "llm_tests.json"


def login_mode() -> str:
    """연결 시험·호출 결과에 붙이는 로그인 갈래: pc(이 PC 의 로그인) | own(전용 계정 폴더). 갈래가 다른 결과는 지금 로그인의 결과가 아니다."""
    return "own" if OWN_LOGIN else "pc"


def load_llm_tests() -> dict[str, dict]:
    """llm_tests.json 가운데 지금 로그인 갈래의 결과만. 갈래가 없는 결과(12-11 이전 판: 전용 로그인으로 낸 것)는 버린다:
    남겨 두면 PC 에 로그인하지 않았는데도 '연결됨'으로 보이고, 설정 안내(get_setup_status 의 ai 단계)도 끝난 것으로 읽는다."""
    try:
        d = json.loads(LLM_TESTS_FILE.read_text(encoding="utf-8"))
        return ({k: v for k, v in d.items() if k in PROVIDERS and isinstance(v, dict) and v.get("login") == login_mode()}
                if isinstance(d, dict) else {})
    except Exception:
        return {}


def note_llm_result(pid: str, model: str | None, r: dict | None) -> None:
    """연결 시험·실제 호출의 결과를 AI 줄 상태로 남긴다(앱을 다시 켜도 남는다, U-B 8). r=None 이면 지운다(로그아웃)."""
    if r is None:
        LLM.tests.pop(pid, None)
    else:
        LLM.tests[pid] = {"ok": bool(r.get("ok")), "seconds": r.get("seconds"), "error": None if r.get("ok") else r.get("error"),
                          "model": model, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "login": login_mode()}
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = LLM_TESTS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(LLM.tests, ensure_ascii=False), encoding="utf-8")
        replace_file(tmp, LLM_TESTS_FILE)
    except OSError as e:
        log.warning("AI 시험 결과 저장 실패: %s", e)


class LLM:
    status: dict[str, dict] = {}   # provider_status 캐시
    tests: dict[str, dict] = load_llm_tests()    # 마지막 연결 시험·호출 결과(llm_tests.json)
    stale: set[str] = set()        # 로그인·설치·로그아웃이 끝나 다시 확인할 것
    lock: asyncio.Lock | None = None


async def refresh_providers(force: bool) -> list[dict]:
    if LLM.lock is None:
        LLM.lock = asyncio.Lock()
    async with LLM.lock:
        todo = [p for p in PROVIDERS if force or p not in LLM.status or p in LLM.stale]
        LLM.stale.difference_update(todo)
        if todo:
            res = await asyncio.gather(*(asyncio.to_thread(provider_status, p) for p in todo))
            LLM.status.update(zip(todo, res))
    settings = load_llm_settings()
    out = []
    for pid in PROVIDERS:
        st = dict(LLM.status[pid])
        st["model"] = model_for(pid, st, settings)
        st["test"] = LLM.tests.get(pid)
        st["install"] = {k: PROVIDER_INFO[pid]["install"][k] for k in ("command", "url", "note")}
        out.append(st)
    return out


# ── 로그인·설치 작업 ──
# 로그인: 공식 CLI를 창 없이 띄운다. CLI가 기본 브라우저로 인증 주소를 열고, 출력한 주소는 화면이 '브라우저 열기'로 다시 연다.
#   claude auth login 은 터미널이 아니어도 표준입력에서 인증 코드를 받는다(브라우저가 코드를 보여 주는 경우) → 화면의 코드 칸.
#   codex login 은 이 PC의 콜백(localhost)으로 끝난다.
# 설치: 공식 설치 스크립트를 창 없이 돌리고 출력을 받아 둔다(화면이 그 줄에 진행 막대와 마지막 줄을 보인다). 끝나면 종료 코드와 실행 파일로 판정한다.
# 둘 다 10분(JOB_LIMIT) 안에 끝나지 않으면 멈춘다.
JOB_LIMIT = 600
_ESC_RE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-9;?]*[A-Za-z]")
_URL_RE = re.compile(r"https://[^\s\x07\x1b\"'<>]+")


class Job:
    """로그인·설치 한 번. state: running → done | failed | timeout | cancelled. 설치는 lines 의 마지막 줄을 화면에 보인다(line)."""

    def __init__(self, pid: str, kind: str, proc: subprocess.Popen):
        self.pid, self.kind, self.proc = pid, kind, proc
        self.started = time.time()
        self.state = "running"
        self.url: str | None = None
        self.error: str | None = None
        self.hint: str | None = None
        self.lines: list[str] = []
        self.code_from = -1  # 코드를 보낸 뒤의 출력 위치
        self.lock = threading.Lock()

    def finish(self, state: str, error: str | None = None) -> None:
        with self.lock:
            if self.state != "running":
                return
            self.state, self.error = state, error
        if state in ("done", "failed"):
            LLM.stale.add(self.pid)  # 다음 조회 때 다시 확인

    def public(self) -> dict:
        return {"kind": self.kind, "state": self.state, "url": self.url, "error": self.error, "hint": self.hint,
                "code_input": self.kind == "login" and self.pid == "claude",
                "line": (self.lines[-1][:200] if self.kind == "install" and self.lines and self.state == "running" else None),
                "seconds": round(time.time() - self.started)}


JOBS: dict[tuple[str, str], Job] = {}


_PROMPT_RE = re.compile(r"^(paste code here if prompted\s*>\s*)+", re.I)


def clean_line(raw: bytes) -> str:
    """제어 문자와, 줄바꿈 없이 찍힌 코드 입력 안내(claude)를 걷어 낸 한 줄"""
    line = _ESC_RE.sub("", raw.decode("utf-8", errors="replace")).replace("\r", "").strip()
    return _PROMPT_RE.sub("", line).strip()


def login_error(pid: str, lines: list[str]) -> str:
    text = "\n".join(lines)
    low = text.lower()
    if "address already in use" in low or "1455" in low and "in use" in low:
        return "로그인용 포트(1455)를 다른 프로그램이 쓰고 있습니다. 다른 codex 로그인 창을 닫은 뒤 다시 시도해 주세요."
    detail = next((ln for ln in reversed(lines) if ln and not _URL_RE.search(ln) and not ln.lower().startswith(("paste code", "opening browser"))), "")
    detail = re.sub(r"^(couldn't log in:|error:)\s*", "", detail, flags=re.I)[:200]
    return "로그인하지 못했습니다." + (f" ({detail})" if detail else "")


def code_hint(line: str) -> str | None:
    """claude 가 코드 칸 입력에 돌려준 한 줄 → 화면 문장"""
    low = line.lower()
    if not low or low.startswith(("paste code", "signing in", "login successful")):
        return None
    if "full code" in low or "doesn't look" in low or "invalid" in low:
        return "코드가 맞지 않습니다. # 을 포함해 전체를 붙여 넣어 주세요."
    return line[:200]


def _pump(job: Job) -> None:
    out = job.proc.stdout
    assert out is not None
    for raw in iter(out.readline, b""):
        line = clean_line(raw)
        if not line:
            continue
        job.lines = (job.lines + [line])[-60:]
        if job.url is None:
            m = _URL_RE.search(line)
            if m:
                job.url = m.group(0)
        if job.code_from >= 0:
            h = code_hint(line)
            if h:
                job.hint = h
    rc = job.proc.wait()
    if rc == 0:
        job.finish("done")
    else:
        job.finish("failed", login_error(job.pid, job.lines))


def _expire(job: Job) -> None:
    if job.state == "running":
        job.finish("timeout", "10분 초과로 멈춤")
        kill_tree(job.proc)


def start_login(pid: str) -> Job:
    old = JOBS.get((pid, "login"))
    if old and old.state == "running":
        return old
    exe = find_exe(pid)
    if not exe:
        raise ApiError(400, "먼저 설치해 주세요.")
    ensure_ai_homes()
    # 로그인 CLI 는 PFA 의 주 작업 밖, 자기 작업에서 띄운다: PFA 를 닫으면 CLI 는 끝나지만 CLI 가 연 브라우저는 남는다(winjob)
    proc = winjob.popen_own_job([exe, *LOGIN_ARGS[pid]], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, env=cli_env(), cwd=str(LLM_WORKDIR), creationflags=NO_WINDOW)
    job = JOBS[(pid, "login")] = Job(pid, "login", proc)
    threading.Thread(target=_pump, args=(job,), daemon=True).start()
    t = threading.Timer(JOB_LIMIT, _expire, args=(job,))
    t.daemon = True
    t.start()
    return job


def install_command(pid: str) -> list[str]:
    """공식 설치 명령을 창 없이 도는 PowerShell 로 감싼다. 진행 막대는 끈다(Windows PowerShell 에서 내려받기가 크게 느려진다).
    -NonInteractive: 스크립트가 입력을 기다리면 보이지 않는 채로 멈추는 대신 실패로 끝난다.
    오류·안내 줄도 보통 출력으로 합쳐 글자로 바꾼다(*>&1): 그대로 두면 파일로 받을 때 XML(CLIXML) 덩어리로 나온다.
    종료 코드: 스크립트가 스스로 실패로 끝내거나(exit N) 멈추는 오류를 내면 0 이 아니고, 끝까지 돌면 0 이다(마지막 명령의 성공 여부에 따라 흔들리지 않게 exit 0 으로 못 박는다)."""
    inner = ("$ProgressPreference = 'SilentlyContinue'; "
             "try { & { " + PROVIDER_INFO[pid]["install"]["command"] + " } *>&1 | ForEach-Object { \"$_\" } } catch { \"$_\"; exit 1 }; exit 0")
    encoded = base64.b64encode(inner.encode("utf-16-le")).decode()
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded]


def install_env() -> dict[str, str]:
    """설치 명령의 환경. 설치는 이 PC 에 프로그램을 까는 일이라 PFA 전용 계정 폴더(CLAUDE_CONFIG_DIR·CODEX_HOME)를 넘기지 않는다:
    넘기면 Codex 설치 스크립트가 프로그램 파일을 PFA 데이터 폴더 안($CODEX_HOME\\packages)에 깐다. 사용자가 원래 정해 둔 값이 있으면 그 값을 돌려놓는다
    (사용자가 PowerShell 에서 직접 설치한 것과 같게). 에이전트 터미널 변수와 API 키는 cli_env 처럼 뺀다. PC 의 로그인을 쓸 때는 cli_env 와 같다."""
    env = cli_env()
    for k in ("CLAUDE_CONFIG_DIR", "CODEX_HOME"):
        if k in os.environ:
            env[k] = os.environ[k]
        else:
            env.pop(k, None)
    return env


def open_installer(pid: str, log_file: Path) -> subprocess.Popen:
    """설치 명령을 창 없이 띄우고 출력을 log_file 에 받는다(화면이 마지막 줄을 보여 준다). PFA 를 닫으면 함께 끝난다(보이지 않는 채로 남지 않게)."""
    if not IS_WINDOWS:
        raise ApiError(400, "이 기능은 Windows에서만 쓸 수 있습니다. 공식 안내를 따라 설치해 주세요.")
    with open(log_file, "wb") as out:
        return winjob.popen_own_job(install_command(pid), stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                    env=install_env(), cwd=str(Path.home()), creationflags=NO_WINDOW)


def _decode_console(raw: bytes) -> str:
    """설치 출력 한 줄의 글자. PowerShell 은 Windows 콘솔 코드 페이지(한국어 Windows 는 CP949)로, 설치 프로그램은 대개 UTF-8 로 쓴다: UTF-8 이 아니면 콘솔 코드 페이지로 읽는다."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        try:
            return raw.decode("oem" if IS_WINDOWS else "utf-8", errors="replace")
        except LookupError:
            return raw.decode("utf-8", errors="replace")


def install_lines(log_file: Path) -> list[str]:
    """설치 출력의 마지막 줄들(제어 문자·빈 줄 제외). 한 줄을 덮어 쓰는 진행 표시(캐리지 리턴)도 줄로 나눈다."""
    try:
        raw = log_file.read_bytes()[-20000:]
    except OSError:
        return []
    return [ln for ln in (clean_line(_decode_console(x).encode("utf-8")) for x in raw.replace(b"\r", b"\n").split(b"\n")) if ln][-60:]


def install_error(lines: list[str]) -> str:
    detail = lines[-1][:200] if lines else ""
    return "설치 실패" + (f" ({detail})" if detail else "")


def _watch_install(job: Job, log_file: Path) -> None:
    """설치가 끝나면 판정한다: 설치 스크립트가 성공으로 끝났고(종료 코드 0) 실행 파일이 보일 때만 done.
    스크립트가 실패로 끝났으면 실행 파일이 (받다 만 것이든 전부터 있던 것이든) 보여도 failed 다."""
    while job.state == "running":
        rc = job.proc.poll()
        job.lines = install_lines(log_file)
        if rc is not None:
            if rc == 0 and find_exe(job.pid):
                job.finish("done")
            else:
                job.finish("failed", install_error(job.lines))
            return
        time.sleep(0.5)


def start_install(pid: str) -> Job:
    old = JOBS.get((pid, "install"))
    if old and old.state == "running":
        return old
    ensure_ai_homes()
    for old_log in LLM_WORKDIR.glob(f"install-{pid}-*.log"):   # 아래에서 다른 이름으로 받았던 예전 출력
        try:
            old_log.unlink()
        except OSError:
            pass
    log_file = LLM_WORKDIR / f"install-{pid}.log"
    try:
        log_file.unlink(missing_ok=True)
    except OSError:   # 취소한 앞 설치가 아직 파일을 쥐고 있다: 다른 이름으로 받는다
        log_file = LLM_WORKDIR / f"install-{pid}-{int(time.time())}.log"
    proc = open_installer(pid, log_file)
    job = JOBS[(pid, "install")] = Job(pid, "install", proc)
    threading.Thread(target=_watch_install, args=(job, log_file), daemon=True).start()
    t = threading.Timer(JOB_LIMIT, _expire, args=(job,))
    t.daemon = True
    t.start()
    return job


def stop_jobs() -> None:
    for job in JOBS.values():
        if job.state == "running":
            job.finish("cancelled")
            kill_tree(job.proc)


# ───────────────────────── 브리핑·대화에 쓰는 AI ─────────────────────────
# 같은 AI(CLI)는 한 번에 한 호출. 서로 다른 AI 는 동시에 돌 수 있어, 브리핑이 Claude 로 요약하는 동안 대화는 ChatGPT 로 갈 수 있다.
_GATES: dict[str, threading.Lock] = {p: threading.Lock() for p in PROVIDERS}
_FAKE = None


def gate_busy(pid: str) -> bool:
    g = _GATES.get(pid)
    return bool(g and g.locked())


def llm_caller(pid: str, model: str, prompt: str, timeout: float, schema: dict | None = None, web: bool = False,
               on_wait: Any = None) -> dict:
    """AI 차례를 기다렸다가 부른다. on_wait(True/False): 기다리기 시작·끝(대화 답 자리를 '대기 중'으로).
    돌려주는 seconds 는 차례를 잡은 뒤의 시간이다(기다린 시간은 응답 시간에 넣지 않는다)."""
    global _FAKE
    gate = _GATES.setdefault(pid, threading.Lock())
    if not gate.acquire(blocking=False):
        if on_wait:
            on_wait(True)
        gate.acquire()
        if on_wait:
            on_wait(False)
    try:
        if FAKE_LLM:
            if _FAKE is None:
                from pfa import testing
                fail = set(FAKE_LLM.split(":", 1)[1].split(",")) if FAKE_LLM.startswith("fail:") else set()
                _FAKE = testing.FakeLLM(fail=fail)
            r = _FAKE(pid, model, prompt, timeout, schema, web=web)
        else:
            r = llm_call(pid, model, prompt, timeout, effort="medium", schema=schema, web=web)
        if isinstance(r, dict) and "ok" in r:
            note_llm_result(pid, model, r)
        return r
    finally:
        gate.release()


def brief_backends() -> list[Backend]:
    """설정 순서대로 켜 둔 AI 중 앞의 둘(첫 AI 실패 시 다음 AI 로 한 번). 로그인 안 된 것으로 확인된 AI 는 뺀다."""
    if FAKE_LLM:
        return [Backend("claude", "sonnet", "Claude"), Backend("codex", "gpt-fake", "ChatGPT (Codex)")]
    settings = load_llm_settings()
    out = []
    for pid in settings["order"]:
        if not settings["enabled"].get(pid):
            continue
        st = LLM.status.get(pid)
        if st is not None and not (st.get("installed") and st.get("logged_in")):
            continue
        m = model_for(pid, st, settings)
        if m:
            out.append(Backend(pid, m, PROVIDER_INFO[pid]["name"]))
    return out[:2]


def chat_backends() -> list[Backend]:
    """대화용: 브리핑과 같은 AI 들인데, 지금 다른 호출이 쓰고 있는 AI 는 뒤로(브리핑 요약을 기다리지 않게)."""
    bs = brief_backends()
    return sorted(bs, key=lambda b: gate_busy(b.pid))


def pipeline() -> pfa_schedule.Pipeline:
    if Core.pipeline is None:
        Core.pipeline = pfa_schedule.Pipeline(
            store(), get_client=authorized_client, caller=llm_caller, get_backends=brief_backends,
            get_interests=load_interests, explain=friendly, on_brief=start_notify)
    return Core.pipeline


# ───────────────────────── 관심 지도 (검증·읽기·쓰기는 core/pfa/settings.py) ─────────────────────────
# 시험이 INTERESTS_FILE·REPLACE_WAIT_SECONDS 를 바꿔 끼우므로, 아래 래퍼가 그때그때 이 모듈의 값을 넘긴다.
def load_interests() -> dict:
    return pfa_settings.load_interests(INTERESTS_FILE)


canonical_interests = pfa_settings.canonical_interests
clean_interests = pfa_settings.clean_interests


def migrate_interest_values() -> bool:
    return pfa_settings.migrate_interest_values(INTERESTS_FILE, REPLACE_WAIT_SECONDS)


def write_interests(clean: dict) -> None:
    pfa_settings.write_interests(INTERESTS_FILE, clean, REPLACE_WAIT_SECONDS)


# ───────────────────────── 앱 ─────────────────────────
class CoreLock(pfa_lock.CoreLock):
    """같은 데이터 폴더를 쓰는 코어가 둘 뜨지 않게. 구현은 core/pfa/lock.py, 잠금 파일은 이 모듈의 LOCK_FILE."""

    @classmethod
    def acquire(cls) -> bool:
        return super().acquire(LOCK_FILE)


LOCKED_OUT = "PFA가 이미 켜져 있음"
LOCK_WAIT_SECONDS = 20.0   # 창 없는 수집기가 비켜 주기를 기다리는 시간(보통 1초 안에 비킨다)


async def take_core_lock() -> bool:
    """코어 잠금을 잡는다. 창 없는 수집기(작업 스케줄러가 브리핑 시각에 띄운 것)가 쥐고 있으면 비켜 달라고 하고 잠깐 기다린다:
    수집기는 하던 일을 멈추고 잠금을 풀며(core/pfa/collector.py), 그 시각 칸의 브리핑은 이 앱이 이어 만든다(Pipeline.tick).
    다른 PFA 코어가 쥐고 있으면(수집기 표시가 없음) 기다리지 않는다."""
    if CoreLock.acquire():
        return True
    running = pfa_lock.running_file(LOCK_FILE)
    if not running.exists():
        await asyncio.sleep(0.3)   # 수집기가 잠금을 막 잡고 표시를 쓰기 직전일 수 있다: 한 번만 다시 본다
        if CoreLock.acquire():
            return True
        if not running.exists():
            return False
    stop = pfa_lock.stop_file(LOCK_FILE)
    if not pfa_lock.mark(stop):
        return False
    log.info("수집기가 도는 중이라 비켜 달라고 했습니다")
    try:
        end = time.monotonic() + LOCK_WAIT_SECONDS
        while time.monotonic() < end:
            await asyncio.sleep(0.25)
            if CoreLock.acquire():
                return True
        return False
    finally:
        pfa_lock.unmark(stop)


async def ensure_collector_task() -> None:
    """첫 설정을 끝낸 앱 틀이 열릴 때 한 번: 작업 스케줄러에 수집기 작업이 없으면 등록한다(처음 쓰는 사람·판을 올린 사람·제거 뒤 다시 설치).
    있으면 건드리지 않는다. 등록하지 못해도 앱은 그대로 쓴다(설정 > 브리핑의 수집기 줄이 `등록 안 됨`)."""
    if Core.task_checked:
        return
    Core.task_checked = True
    st = store()

    def go() -> None:
        if not pfa_taskjob.default_registrar(DATA_DIR).exists(pfa_taskjob.DEFAULT_NAME):
            log.info("수집기 작업: %s", pfa_taskjob.sync_collector_task(st, DATA_DIR))
    try:
        await asyncio.to_thread(go)
    except Exception as e:
        log.warning("수집기 작업 확인 실패: %s", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not await take_core_lock():
        log.error("다른 PFA 코어가 같은 데이터 폴더를 쓰고 있어 시작하지 않습니다: %s", DATA_DIR)
        Core.locked_out = True
        yield
        Core.locked_out = False
        return
    migrate_interest_values()
    purge_legacy_bot(store())  # 텔레그램 봇 알림이던 때 남은 토큰·이름 정리
    pl = pipeline()
    threading.Thread(target=pfa_text.kiwi, daemon=True).start()  # 형태소 사전을 미리 불러 둔다(약 1초)
    # 규칙이 바뀐 뒤 처음 열면 저장된 글을 새 규칙으로 맞춘다(반쪽 글 고치기·잡글 다시 판정·이름표 다시 붙이기). 화면은 기다리지 않는다
    Core.rules_task = asyncio.create_task(asyncio.to_thread(pfa_maintenance.apply_rule_versions, store()))
    start_check()
    pl.loop_task = asyncio.create_task(pl.loop(TICK_SECONDS))
    yield
    stop_jobs()
    if _estimating():
        Core.estimate_task.cancel()
    await pl.stop()
    for t in list(Core.chat_tasks):
        t.cancel()
    if Core.task_check is not None and not Core.task_check.done():
        try:   # 저장소를 닫기 전에 끝나기를 잠깐 기다린다(작업 스케줄러에 묻는 중)
            await asyncio.wait_for(asyncio.shield(Core.task_check), timeout=5)
        except BaseException:
            pass
    for th in list(Notify.threads):  # 보내는 중인 알림은 잠깐만 기다린다(데몬 스레드라 앱 종료를 막지 않는다)
        await asyncio.to_thread(th.join, 2.0)
    await drop_client()
    if Core.rules_task is not None:
        try:
            await asyncio.wait_for(Core.rules_task, timeout=30)
        except BaseException:
            pass
    if Core.store is not None:
        Core.store.close()
    Core.store = Core.pipeline = Core.rules_task = None
    Core.task_checked, Core.task_check = False, None
    CoreLock.release()


app = FastAPI(title="PFA 설정 마법사", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
ALLOWED_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}", "testserver"}
ALLOWED_ORIGINS = {f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"}


@app.middleware("http")
async def local_only(request: Request, call_next):
    if Core.locked_out and request.url.path.startswith("/api/"):
        return err(409, LOCKED_OUT)
    # 다른 웹사이트가 이 로컬 서버를 몰래 부르는 것(DNS 리바인딩·CSRF)을 막는다.
    if request.headers.get("host", "") not in ALLOWED_HOSTS:
        return err(403, "이 주소로는 열 수 없습니다. 브라우저에서 http://127.0.0.1:%d 로 열어 주세요." % PORT)
    origin = request.headers.get("origin")
    if request.method not in ("GET", "HEAD") and origin and origin not in ALLOWED_ORIGINS:
        return err(403, "다른 사이트에서 온 요청은 받지 않습니다.")
    return await call_next(request)


@app.exception_handler(SettingsError)
async def _api_error(request: Request, e: SettingsError):
    return err(e.status, e.message, **getattr(e, "extra", {}))


@app.exception_handler(errors.RPCError)
async def _rpc_error(request: Request, e: errors.RPCError):
    status, msg = classify(e)
    log.warning("텔레그램 오류 %s: %s", type(e).__name__, e)
    return err(status, msg)


@app.exception_handler(OSError)
async def _os_error(request: Request, e: OSError):
    status, msg = classify(e)
    log.warning("%s: %r", "연결 오류" if is_net_error(e) else "파일 오류", e)
    return err(status, msg)


@app.exception_handler(StarletteHTTPException)
async def _http_error(request: Request, e: StarletteHTTPException):
    msg = "찾는 페이지가 없습니다." if e.status_code == 404 else "요청을 처리하지 못했습니다."
    return err(e.status_code, msg)


@app.exception_handler(Exception)
async def _unexpected(request: Request, e: Exception):
    log.exception("처리하지 못한 오류")
    return err(500, friendly(e))


PLACEHOLDER = """<!doctype html><html lang="ko"><meta charset="utf-8"><title>PFA 설정 마법사</title>
<body style="font-family:sans-serif;max-width:40em;margin:4em auto;line-height:1.6">
<h1>PFA</h1><p>서버는 켜져 있지만 화면 파일(desktop/renderer/dist/index.html)을 찾지 못했습니다.
desktop 폴더에서 npm install 과 npm run build 를 실행해 주세요.</p></body></html>"""


@app.get("/")
async def index():
    page = STATIC / "index.html"
    if page.is_file():
        return FileResponse(page, headers={"Cache-Control": "no-store"})
    return HTMLResponse(PLACEHOLDER)


@app.get("/favicon.ico")
async def favicon():
    return Response(status_code=204)


def _static(path: str) -> FileResponse:
    target = (STATIC / path).resolve()
    if not target.is_relative_to(STATIC.resolve()) or not target.is_file():
        raise ApiError(404, "찾는 파일이 없습니다.")
    return FileResponse(target, headers={"Cache-Control": "no-store"})


# 화면 빌드 결과가 쓰는 두 폴더(스크립트·스타일, 글꼴)만 내보낸다.
@app.get("/assets/{path:path}")
async def asset_file(path: str):
    return _static(f"assets/{path}")


@app.get("/fonts/{path:path}")
async def font_file(path: str):
    return _static(f"fonts/{path}")


# 상태
@app.get("/api/state")
async def api_state():
    """telegram: ok | offline | logged_out | none | checking. 확인은 뒤에서 돌고 이 응답은 최대 3초만 기다린다
    (인터넷이 없을 때 시작 화면이 연결 시도 시간만큼 멈추지 않게). onboarded: 첫 실행을 마쳤나(그러면 로그인이 풀려도 앱 틀을 연다)."""
    has_keys = load_keys() is not None
    if has_keys and TG.me is None:
        task = start_check()
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=3)
        except asyncio.TimeoutError:
            pass
    elif not has_keys:
        TG.state = "none"
    interests = load_interests() if INTERESTS_FILE.exists() else None
    st = store()
    return {
        "has_keys": has_keys,
        "logged_in": TG.me is not None,
        "me": TG.me,
        "telegram": telegram_state(),
        "onboarded": bool(st.get("onboarded", False)),
        "channels_selected": len(load_selected()),
        "interests_saved": bool(interests and any(interests[k] for k in INTEREST_LISTS)),
        "collect": collect_state(),
        "review_pending": pipeline().review_pending,
    }


def telegram_state() -> str:
    if TG.me is not None and TG.state in ("ok", "checking"):
        return "ok"
    if TG.check_task is not None and not TG.check_task.done():
        return "checking"
    return TG.state


@app.post("/api/telegram/reconnect")
async def api_telegram_reconnect():
    """연결 다시 시도(오프라인·연결 실패 뒤). 연결되면 놓친 브리핑을 바로 확인한다."""
    if TG.check_task is not None and not TG.check_task.done():
        await TG.check_task
    else:
        await drop_client()
        TG.me = None
        await asyncio.wait_for(start_check(), timeout=30)
    if TG.state == "ok":
        pl = pipeline()
        pl.failed_at = None
        pl.tick()
    return {"telegram": telegram_state(), "me": TG.me}


# 1. 키
@app.post("/api/keys")
async def api_keys_save(request: Request):
    data = await read_json(request)
    api_id, api_hash = validate_keys(data.get("api_id"), data.get("api_hash"))
    try:
        keyring.set_password(SERVICE, "tg_api_id", api_id)
        keyring.set_password(SERVICE, "tg_api_hash", api_hash)
    except Exception as e:
        log.exception("keyring 저장 실패")
        raise ApiError(500, f"Windows 자격 증명 저장소에 저장하지 못했습니다: {e}")
    if TG.client is not None and TG.keys != (int(api_id), api_hash):
        await drop_client()
    return {"ok": True}


@app.get("/api/keys")
async def api_keys_get():
    """저장된 api_id(비밀이 아니다). 키 화면이 칸에 채운다. api_hash 는 돌려주지 않는다."""
    k = load_keys()
    return {"api_id": str(k[0]) if k else None, "has_hash": bool(k)}


@app.delete("/api/keys")
async def api_keys_delete():
    await drop_client()
    for name in ("tg_api_id", "tg_api_hash"):
        try:
            keyring.delete_password(SERVICE, name)
        except keyring.errors.PasswordDeleteError:
            pass
        except Exception as e:
            log.warning("keyring 삭제 실패 %s: %s", name, e)
    delete_session_files()
    TG.state = "none"
    TG.qr_status, TG.qr_png, TG.qr_error, TG.phone, TG.phone_code_hash = "idle", None, None, None, None
    return {"ok": True}


# 2. 로그인
@app.post("/api/login/qr/start")
async def api_qr_start():
    c = await get_client()
    if await c.is_user_authorized():
        TG.me = TG.me or me_dict(await c.get_me())
        raise ApiError(409, "이미 로그인되어 있습니다.", me=TG.me)
    cancel_qr()
    TG.qr = await c.qr_login()
    TG.qr_png, TG.qr_status, TG.qr_error = qr_png(TG.qr.url), "waiting", None
    TG.qr_task = asyncio.create_task(qr_loop())
    expires_in = max(0, int((TG.qr.expires - datetime.now(timezone.utc)).total_seconds()))
    return {"qr_png": TG.qr_png, "expires_in": expires_in}


@app.get("/api/login/qr/status")
async def api_qr_status():
    if TG.qr_status == "idle":
        raise ApiError(400, "QR 코드를 다시 만들어 주세요.")
    return {"status": TG.qr_status, "qr_png": TG.qr_png if TG.qr_status == "waiting" else None,
            "me": TG.me if TG.qr_status == "done" else None, "error": TG.qr_error,
            "hint": TG.pw_hint if TG.qr_status == "need_password" else None}


@app.post("/api/login/password")
async def api_login_password(request: Request):
    data = await read_json(request)
    pw = str(data.get("password") or "")
    if not pw:
        raise ApiError(400, "2단계 인증 비밀번호를 입력해 주세요.")
    c = await get_client()
    user = await c.sign_in(password=pw)
    TG.me, TG.state = me_dict(user), "ok"
    record_login("ok")
    TG.qr_status = "done" if TG.qr_status == "need_password" else TG.qr_status
    return {"ok": True, "me": TG.me}


@app.post("/api/login/phone/start")
async def api_phone_start(request: Request):
    data = await read_json(request)
    raw = str(data.get("phone") or "").strip()
    phone = normalize_phone(raw) if raw else ""
    if not re.fullmatch(r"\+\d{8,15}", phone):
        raise ApiError(400, "번호 형식 오류")
    c = await get_client()
    if await c.is_user_authorized():
        TG.me = TG.me or me_dict(await c.get_me())
        raise ApiError(409, "이미 로그인되어 있습니다.", me=TG.me)
    cancel_qr()
    sent = await c.send_code_request(phone)
    TG.phone, TG.phone_code_hash = phone, sent.phone_code_hash
    return {"ok": True}


@app.post("/api/login/phone/code")
async def api_phone_code(request: Request):
    data = await read_json(request)
    code = re.sub(r"\D", "", str(data.get("code") or ""))
    if not code:
        raise ApiError(400, "텔레그램 앱으로 받은 숫자 코드를 입력해 주세요.")
    if not TG.phone or not TG.phone_code_hash:
        raise ApiError(400, "먼저 전화번호를 입력하고 코드를 받아 주세요.")
    c = await get_client()
    try:
        user = await c.sign_in(phone=TG.phone, code=code, phone_code_hash=TG.phone_code_hash)
    except errors.SessionPasswordNeededError:
        TG.pw_hint = await password_hint(c)
        return {"need_password": True, "hint": TG.pw_hint}
    TG.me, TG.state = me_dict(user), "ok"
    record_login("ok")
    return {"ok": True, "me": TG.me}


@app.post("/api/logout")
async def api_logout():
    cancel_qr()
    if TG.client is not None or (load_keys() and SESSION_FILE.exists()):
        try:
            c = await get_client()
            if await c.is_user_authorized():
                await c.log_out()  # 텔레그램 쪽 세션도 끊고 세션 파일을 지운다
        except ApiError:
            pass
        except Exception as e:
            log.warning("로그아웃 중 오류(무시하고 세션 파일 삭제): %s", e)
    await drop_client()
    delete_session_files()
    TG.qr_status, TG.qr_png, TG.qr_error, TG.phone, TG.phone_code_hash = "idle", None, None, None, None
    TG.state = "logged_out"
    record_login("logged_out")
    return {"ok": True}


# 3. 채널
@app.get("/api/channels")
async def api_channels():
    c = await authorized_client()
    selected = {int(x["id"]) for x in load_selected()}
    result, dialogs, ents = [], {}, {}
    async for d in c.iter_dialogs():
        e = d.entity
        if (isinstance(e, Channel) or getattr(e, "pfa_fake", False)) and e.broadcast:
            dialogs[e.id] = {"id": e.id, "title": d.name, "username": e.username}
            ents[e.id] = e
            result.append({**dialogs[e.id], "selected": e.id in selected,
                           "participants": getattr(e, "participants_count", None)})
    TG.dialogs, TG.entities = dialogs, ents
    return result


def _estimating() -> bool:
    return Core.estimate_task is not None and not Core.estimate_task.done()


async def _run_estimate(ids: list[int]) -> None:
    try:
        client = await authorized_client()
        await pfa_collect.estimate(store(), client, TG.entities, ids, Core.estimate,
                                   is_flood=lambda e: isinstance(e, errors.FloodWaitError), explain=friendly)
    except asyncio.CancelledError:
        raise
    except Exception as e:  # 연결 실패 등: 숫자 없이 둔다
        log.warning("채널 글 수 추정 실패: %s", e)
        if Core.estimate:
            Core.estimate.stopped = friendly(e)


@app.get("/api/channels/stats")
async def api_channels_stats():
    """채널 고르기 화면의 숫자(7일 합계·하루 평균·최근 24시간). 읽은 채널은 저장된 글로, 아직 읽지 않은 채널은
    글 번호 차이로 추정한다(채널당 요청 1~3번, 0.5초 간격, 하루 동안 다시 세지 않음). 추정은 뒤에서 돌고 화면은 다시 묻는다."""
    if not TG.dialogs:
        await api_channels()
    ids = list(TG.dialogs)
    st = store()
    todo = await asyncio.to_thread(pfa_collect.needs_estimate, st, ids)
    started = False
    if todo and not _estimating() and not pipeline().busy():
        Core.estimate = pfa_collect.EstimateProgress(total=len(todo))
        Core.estimate_task = asyncio.create_task(_run_estimate(todo))
        started = True
    stats = await asyncio.to_thread(pfa_collect.channel_stats, st, ids)
    p = Core.estimate
    # 방금 시작한 추정이 아래 숫자를 읽는 사이에 끝났을 수 있다. 그 숫자는 이 응답에 없으므로 화면이 한 번 더 묻게 한다
    return {"rows": list(stats.values()), "counting": started or _estimating(),
            "done": p.done if p else 0, "total": p.total if p else 0, "stopped": p.stopped if p else None}


@app.post("/api/channels")
async def api_channels_save(request: Request):
    data = await read_json(request)
    ids = pfa_settings.parse_channel_ids(data)
    if any(i not in TG.dialogs for i in ids):
        await api_channels()  # 목록을 새로 읽어 제목·username 을 채운다
    st = store()
    # 뺀 채널은 더 읽지 않는다. 이미 저장된 글은 남기되 검색·새 브리핑에서 뺀다(구독 목록에 없는 채널이 섞이면 400)
    added = pfa_settings.select_channels(st, ids, TG.dialogs)
    sel = ids
    # 새로 넣은 채널은 곧바로 그 채널만 읽는다(처음이면 7일치, 예전에 읽던 채널이면 마지막 위치부터). 첫 수집 전은 첫 수집이 맡는다
    pl = pipeline()
    reading = False
    if added and st.get("onboarded", False) and pl.collected_once() and not pl.busy():
        pl.start("collect", "channels", only=added)
        reading = True
    return {"ok": True, "count": len(sel), "added": len(added), "reading": reading}


# 4. 관심 지도
@app.get("/api/interests")
async def api_interests():
    return load_interests()


@app.get("/api/interests/options")
async def api_interests_options():
    """섹터·매크로 선택지(묶음별). 목록 밖의 이름은 직접 넣을 수 있다."""
    return pfa_catalog.public()


@app.post("/api/interests")
async def api_interests_save(request: Request):
    data = await read_json(request)
    # 검사 → 파일 쓰기 → 이름표 다시 붙이기
    clean = await asyncio.to_thread(pfa_settings.save_interests, INTERESTS_FILE, data, store(), REPLACE_WAIT_SECONDS)
    return {"ok": True, "interests": clean}


# 5. AI 구독 연결
def provider_or_404(pid: str) -> None:
    if pid not in PROVIDERS:
        raise ApiError(404, "알 수 없는 AI입니다.")


@app.get("/api/llm/providers")
async def api_llm_providers(refresh: int = 0):
    return await refresh_providers(bool(refresh))


@app.post("/api/llm/{pid}/install")
async def api_llm_install(pid: str):
    provider_or_404(pid)
    info = PROVIDER_INFO[pid]["install"]
    if not info.get("command"):
        raise ApiError(400, f"자동 설치 명령이 없습니다. 공식 안내({info['url']})를 따라 설치해 주세요.")
    if find_exe(pid):
        raise ApiError(409, "이미 설치되어 있습니다.")
    return {"ok": True, "job": start_install(pid).public()}


@app.post("/api/llm/{pid}/login")
async def api_llm_login(pid: str):
    provider_or_404(pid)
    if pid not in LOGIN_ARGS:
        raise ApiError(400, "Ollama는 로그인이 필요 없습니다.")
    return {"ok": True, "job": start_login(pid).public()}


@app.post("/api/llm/{pid}/login/code")
async def api_llm_login_code(pid: str, request: Request):
    provider_or_404(pid)
    data = await read_json(request)
    code = str(data.get("code") or "").strip()
    job = JOBS.get((pid, "login"))
    if not job or job.state != "running" or job.proc.stdin is None:
        raise ApiError(409, "로그인을 다시 시작해 주세요.")
    if pid != "claude":
        raise ApiError(400, "이 AI는 코드를 받지 않습니다.")
    if not code or len(code) > 400 or any(ch in code for ch in "\r\n"):
        raise ApiError(400, "브라우저에 나온 코드를 붙여 넣어 주세요.")
    job.hint, job.code_from = None, len(job.lines)
    try:
        job.proc.stdin.write((code + "\n").encode("utf-8"))
        job.proc.stdin.flush()
    except OSError:
        raise ApiError(409, "로그인을 다시 시작해 주세요.")
    return {"ok": True}


@app.delete("/api/llm/{pid}/login")
async def api_llm_login_cancel(pid: str):
    provider_or_404(pid)
    job = JOBS.get((pid, "login"))
    if job and job.state == "running":
        job.finish("cancelled")
        await asyncio.to_thread(kill_tree, job.proc)
    return {"ok": True}


@app.delete("/api/llm/{pid}/install")
async def api_llm_install_cancel(pid: str):
    provider_or_404(pid)
    job = JOBS.get((pid, "install"))
    if job and job.state == "running":
        job.finish("cancelled")
        await asyncio.to_thread(kill_tree, job.proc)
    return {"ok": True}


@app.get("/api/llm/jobs")
async def api_llm_jobs():
    out: dict[str, dict] = {}
    for pid in PROVIDERS:
        out[pid] = {k: (JOBS[(pid, k)].public() if (pid, k) in JOBS else None) for k in ("login", "install")}
    return out


@app.post("/api/llm/{pid}/logout")
async def api_llm_logout(pid: str):
    provider_or_404(pid)
    if pid not in LOGOUT_ARGS:
        raise ApiError(400, "Ollama는 로그인이 필요 없습니다.")
    if not OWN_LOGIN:  # PC 의 로그인을 빌려 쓰는 중: 여기서 풀면 사용자의 터미널·다른 앱까지 로그아웃된다
        raise ApiError(400, "PC 로그인은 PFA 에서 풀지 않음")
    exe = find_exe(pid)
    if not exe:
        raise ApiError(400, "설치 안 됨")
    try:
        p = await asyncio.to_thread(run_cli, [exe, *LOGOUT_ARGS[pid]], 60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ApiError(500, f"로그아웃하지 못했습니다: {e}")
    LLM.stale.add(pid)
    note_llm_result(pid, None, None)
    if p.returncode != 0:
        raise ApiError(500, "로그아웃하지 못했습니다." + (f" ({short_tail(p.stderr or p.stdout, 200)})" if (p.stderr or p.stdout) else ""))
    return {"ok": True}


@app.post("/api/llm/{pid}/test")
async def api_llm_test(pid: str, request: Request):
    provider_or_404(pid)
    try:
        data = await request.json()
    except Exception:
        data = {}
    data = data if isinstance(data, dict) else {}
    model = str(data.get("model") or "").strip() or model_for(pid, LLM.status.get(pid))
    if not model:
        raise ApiError(400, "시험할 모델을 골라 주세요.")
    if FAKE_LLM:
        r = {"ok": pid == "claude", "seconds": 0.1, "error": None if pid == "claude" else "설치 안 됨"}
    else:
        r = await asyncio.to_thread(llm_call, pid, model, "OK만 답해", 180, "low")
    note_llm_result(pid, model, r)
    if not r["ok"]:
        raise ApiError(400, r["error"], seconds=r["seconds"])
    return {"ok": True, "seconds": r["seconds"]}


@app.get("/api/llm/settings")
async def api_llm_settings():
    return load_llm_settings()


@app.post("/api/llm/settings")
async def api_llm_settings_save(request: Request):
    s = clean_llm_settings(await read_json(request))
    save_llm_settings(s)
    return {"ok": True}


@app.get("/api/llm/check")
async def api_llm_check(refresh: int = 0):
    """하위 호환용: providers 요약."""
    out = {}
    for st in await refresh_providers(bool(refresh)):
        t = st["test"] or {}
        error = None
        if not st["installed"]:
            error = "설치되지 않음"
        elif not st["logged_in"]:
            error = st.get("status_error") or "로그인이 필요합니다"
        elif t and not t.get("ok"):
            error = t.get("error")
        out[st["id"]] = {"found": st["installed"], "ok": bool(st["logged_in"] and t.get("ok")),
                         "seconds": t.get("seconds"), "error": error, "install_hint": st["install"]["note"]}
    return out


# 6. 수집 (채널 글 읽기)
def collect_state() -> str:
    pl = pipeline()
    if pl.job and (pl.job.kind == "collect" or pl.job.phase == "collect"):
        return "running"
    if pl.last and pl.last["kind"] == "collect" and not pl.last["ok"]:
        return "error"
    return "done" if pl.collected_once() else "idle"


@app.post("/api/app/open")
async def api_app_open():
    """앱 틀이 열릴 때(첫 실행을 끝낸 뒤 매번). 이때부터 자동 수집·브리핑이 돈다. 놓친 브리핑이 있으면 바로 하나."""
    st = store()
    st.put("onboarded", True)
    pipeline().tick()
    if not Core.task_checked:       # PFA 가 꺼져 있을 때 브리핑을 만들 수집기 작업(없을 때만 등록). 화면은 기다리지 않는다
        Core.task_check = asyncio.create_task(ensure_collector_task())
    return {"ok": True}


@app.post("/api/collect/start")
async def api_collect_start():
    pl = pipeline()
    if pl.busy():
        raise ApiError(409, "다른 작업 중")
    if not load_selected():
        raise ApiError(400, "고른 채널 없음")
    await authorized_client()
    store().put("onboarded", True)
    pl.start("collect", "manual")
    return {"ok": True}


@app.get("/api/collect/status")
async def api_collect_status():
    pl = pipeline()
    rows = await asyncio.to_thread(pfa_collect.channel_rows, store())
    job = pl.job.public() if pl.job else None
    collecting = collect_state() == "running"
    last = pl.last or {}
    tot, chars = sum(r["total"] for r in rows), sum(r["chars"] for r in rows)
    return {
        "state": collect_state(), "done": job["done"] if collecting and job else len(rows),
        "total": job["total"] if collecting and job else len(rows), "current": job["current"] if collecting and job else None,
        "rows": rows, "summary": {"per_day_total": round(tot / pfa_collect.DAYS), "chars_per_day": round(chars / pfa_collect.DAYS)} if rows else None,
        "error": last.get("error") if last.get("kind") == "collect" and not last.get("ok") else None,
        "warnings": last.get("warnings") or [], "finished_at": store().get("last_collect_at"),
        "review_pending": pl.review_pending,
    }


@app.post("/api/review/done")
async def api_review_done():
    """첫 수집 뒤 검토를 확정했다 → 첫 브리핑을 곧바로 만든다."""
    job = pipeline().review_done()
    return {"ok": True, "started": job is not None}


# 7. 브리핑
@app.get("/api/briefings")
async def api_briefings():
    pl = pipeline()
    pending = None if pl.busy() else await asyncio.to_thread(pfa_briefing.pending, store())
    return {"runs": await asyncio.to_thread(run_list, store()), **pl.status(), "pending": pending, "telegram": telegram_state()}


def run_list(st: Store) -> list[dict]:
    """브리핑 고르기 목록 + 그 브리핑에서 물은 수(questions, 화면 '대화 N')."""
    runs = pfa_briefing.run_list(st)
    asked = {r["run_id"]: r["n"] for r in st.q("""SELECT t.run_id, COUNT(*) AS n FROM chat_messages c
                                                 JOIN threads t ON t.id = c.thread_id WHERE c.role = 'user' GROUP BY t.run_id""")}
    for r in runs:
        r["questions"] = int(asked.get(r["id"], 0))
    return runs


@app.post("/api/briefings/run")
async def api_briefings_run():
    pl = pipeline()
    if pl.busy():
        raise ApiError(409, "다른 작업 중")
    if not load_selected():
        raise ApiError(400, "고른 채널 없음")
    store().put("onboarded", True)
    pl.store.put("review_pending", False)
    pl.start("brief", "manual")
    return {"ok": True}


def run_or_404(run_id: int) -> dict:
    st = store()
    v = pfa_briefing.briefing_view(st, run_id)
    if v is None or v["status"] not in ("ready", "ready_degraded"):
        raise ApiError(404, "브리핑이 없습니다.")
    recheck_numbers(st, v)
    fill_past_runs(st, v)
    v["muted"] = muted_for_run(st, run_id, v.get("muted") or [])
    if v["status"] == "ready_degraded" and "awaiting_summary" not in v["stats"]:
        row = st.one("SELECT stats FROM runs WHERE id = ?", (run_id,))
        try:
            v["stats"]["awaiting_summary"] = bool(json.loads((row["stats"] if row else None) or "{}").get("awaiting_summary"))
        except ValueError:
            v["stats"]["awaiting_summary"] = False
    return v


def fill_past_runs(st: Store, v: dict) -> None:
    """이전 소식 중 지난 브리핑 항목(kind 'item')에 그 브리핑 번호(run_id)를 채운다. 화면의 '브리핑 열기'가 쓴다."""
    for sec in v["sections"]:
        for it in sec["items"]:
            for p in it.get("past_refs") or []:
                if p.get("kind") == "item" and p.get("run_id") is None:
                    r = st.one("SELECT run_id FROM briefing_items WHERE id = ?", (p["id"],))
                    p["run_id"] = r["run_id"] if r else None


def recheck_numbers(st: Store, v: dict) -> None:
    """요약 숫자 대조(mismatch)를 읽을 때 지금 규칙으로 다시 잰다. 저장 당시의 옛 규칙이 남긴 거짓 경고를 보이지 않는다(U-A 7)."""
    for sec in v["sections"]:
        for it in sec["items"]:
            if not it.get("summary"):
                it["mismatch"] = []
                continue
            rows = st.q("SELECT m.body, m.date FROM item_evidence e JOIN messages m ON m.id = e.message_id WHERE e.item_id = ?",
                        (it["id"],))
            if not rows:
                continue
            dates = [(k.month, k.day) for k in (pfa_briefing.kst(r["date"]) for r in rows) if k]
            it["mismatch"] = pfa_text.check_numbers(it["summary"], [r["body"] for r in rows], dates)


def muted_for_run(st: Store, run_id: int, muted: list[dict]) -> list[dict]:
    """최신 브리핑은 지금 숨긴 종목, 지난 브리핑은 그 브리핑을 만들 때 숨겼고 지금도 숨긴 종목만(U-C 9)."""
    last = st.one("SELECT MAX(id) FROM runs WHERE status IN ('ready', 'ready_degraded')")[0]
    if run_id == last:
        return muted
    r = st.one("SELECT stats FROM runs WHERE id = ?", (run_id,))
    try:
        then = set(json.loads(r["stats"] or "{}").get("muted_entities") or []) if r else set()
    except ValueError:
        then = set()
    return [m for m in muted if m["id"] in then]


@app.get("/api/briefings/{run_id}")
async def api_briefing(run_id: int):
    return await asyncio.to_thread(run_or_404, run_id)


@app.post("/api/briefings/{run_id}/resummarize")
async def api_briefing_resummarize(run_id: int):
    """요약 없이 만든 브리핑(ready_degraded)을 같은 범위로 다시 요약한다(AI 한도가 풀린 뒤)."""
    r = store().one("SELECT status FROM runs WHERE id = ?", (run_id,))
    if r is None:
        raise ApiError(404, "브리핑이 없습니다.")
    if r["status"] != "ready_degraded":
        raise ApiError(409, "이미 요약됨")
    pl = pipeline()
    if pl.busy():
        raise ApiError(409, "다른 작업 중")
    if not brief_backends():
        raise ApiError(400, "연결된 AI 없음")
    pl.start("brief", "resummarize", run_id=run_id)
    return {"ok": True}


@app.get("/api/muted")
async def api_muted():
    """'무관'이 쌓여 숨긴 관심 종목: [{id, name, until}]"""
    return {"items": await asyncio.to_thread(pfa_settings.list_muted, store())}


@app.delete("/api/muted")
async def api_muted_clear():
    """숨긴 종목을 모두 다시 보이게(지금까지의 '무관' 기록은 숨김 계산에서 뺀다)."""
    await asyncio.to_thread(pfa_settings.unmute_all, store())
    return {"ok": True}


@app.delete("/api/muted/{entity_id}")
async def api_muted_one(entity_id: int):
    """숨긴 종목 하나만 다시 보이게. 그 종목 항목에 남은 '무관'을 취소(none)로 덮어 숨김 셈에서 뺀다."""
    await asyncio.to_thread(pfa_settings.unmute_one, store(), entity_id)
    return {"ok": True}


@app.post("/api/feedback")
async def api_feedback(request: Request):
    """항목 평가와 더 알려줘. 본문은 예전 그대로: useful|irrelevant 는 평가, none 은 평가 풀기, more 는 더 알려줘(물었음).
    평가와 더 알려줘는 따로 남는다(저장소 feedback.kind rate|more): 유용 뒤에 더 알려줘를 눌러도 유용은 그대로, none 은 평가만 푼다."""
    data = await read_json(request)
    pfa_settings.record_feedback(store(), data)
    return {"ok": True}


# 8. 브리핑에서 이어지는 대화
def run_exists_or_404(run_id: int) -> None:
    r = store().one("SELECT status FROM runs WHERE id = ?", (run_id,))
    if r is None or r["status"] not in ("ready", "ready_degraded"):
        raise ApiError(404, "브리핑이 없습니다.")


def web_available() -> bool:
    return any(b.pid in pfa_chat.WEB_PIDS for b in brief_backends())


@app.get("/api/briefings/{run_id}/chat")
async def api_chat(run_id: int):
    run_exists_or_404(run_id)
    v = await asyncio.to_thread(pfa_chat.thread_view, store(), run_id)
    return {**v, "web_available": web_available()}


@app.post("/api/briefings/{run_id}/chat")
async def api_chat_ask(run_id: int, request: Request):
    run_exists_or_404(run_id)
    data = await read_json(request)
    text = str(data.get("text") or "").strip()
    if not text:
        raise ApiError(400, "질문을 입력해 주세요.")
    if len(text) > 2000:
        raise ApiError(400, "질문이 너무 깁니다. 2,000자 이내로 줄여 주세요.")
    item_id = data.get("item_id")
    item_id = int(item_id) if isinstance(item_id, int) or (isinstance(item_id, str) and item_id.isdigit()) else None
    web = data.get("web") is True and item_id is None  # 웹 검색은 직접 적은 질문에만, 켠 질문에만
    st = store()
    _, aid = await asyncio.to_thread(pfa_chat.ask, st, run_id, text, item_id, web)
    t = asyncio.create_task(asyncio.to_thread(pfa_chat.answer, st, llm_caller, chat_backends(), run_id, aid, on_wait=True))
    Core.chat_tasks.add(t)
    t.add_done_callback(Core.chat_tasks.discard)
    return {"ok": True, "message_id": aid}


async def sync_collector(st: Store, restore: dict, fail_text: str) -> None:
    """core/pfa/taskjob.sync_collector_task 를 부른다(작업 스케줄러는 느리므로 스레드에서). 실패하면 restore 를 되돌리고 짧은 상태값으로 알린다."""
    try:
        await asyncio.to_thread(pfa_taskjob.sync_collector_task, st, DATA_DIR, restore=restore)
    except pfa_taskjob.TaskError as e:
        log.warning("수집기 작업 맞추기 실패: %s", e)
        raise ApiError(500, fail_text)


# 9. 브리핑 시각
@app.get("/api/settings/briefing")
async def api_brief_settings():
    return pfa_settings.read_brief_settings(store())


@app.post("/api/settings/briefing")
async def api_brief_settings_save(request: Request):
    """time(HH:MM), skip_closed(주말·휴장일에는 정한 시각 브리핑을 만들지 않음) 중 보낸 것만 바꾼다."""
    data = await read_json(request)
    st = store()
    before = pfa_settings.read_brief_settings(st)
    pfa_settings.save_brief_settings(st, data)
    if pfa_settings.read_brief_settings(st)["time"] != before["time"]:
        # 브리핑 시각이 바뀌면 수집기 작업을 새 시각으로 다시 등록한다. 요약 담당이 mcp 일 때 실패하면 시각·휴장일 설정을 되돌린다
        # (app 이면 설정은 그대로이고 수집기 줄이 `등록 안 됨`을 보인다: taskjob.sync_collector_task)
        await sync_collector(st, {"brief_time": before["time"], "skip_closed": before["skip_closed"]}, "작업 등록 실패")
    return {"ok": True}


# 9-1. 요약 담당(app | mcp). 값은 저장소 설정 'summarizer'
@app.get("/api/settings/summarizer")
async def api_summarizer():
    return pfa_settings.read_summarizer_settings(store())


@app.post("/api/settings/summarizer")
async def api_summarizer_save(request: Request):
    """{"value": "app" | "mcp"}"""
    data = await read_json(request)
    st = store()
    before = pfa_schedule.read_summarizer(st)
    stored = st.get(pfa_schedule.SUMMARIZER_KEY)      # 저장된 원래 값(키가 없었으면 None: 실패 뒤에도 키가 없는 상태로 돌아가게)
    now = pfa_settings.save_summarizer(st, data)
    if now != before:
        # 어느 값이든 브리핑 시각에 수집기 작업을 등록한다(없으면 만들고 있으면 덮어쓴다). mcp 로 바꾸다 실패하면 요약 담당을 되돌린다
        await sync_collector(st, {pfa_schedule.SUMMARIZER_KEY: stored}, "작업 등록 실패")
    return {"ok": True}


@app.get("/api/settings/collector")
async def api_collector():
    """수집기 상태(읽기 전용): 작업 스케줄러 등록 여부(registered, 확인하지 못하면 null)와 수집기가 마지막으로 끝난 모습(last = 저장소 collector_last)."""
    st = store()
    try:
        registered = bool(await asyncio.to_thread(pfa_taskjob.default_registrar(DATA_DIR).exists, pfa_taskjob.DEFAULT_NAME))
    except Exception:
        log.warning("수집기 작업 등록 여부 확인 실패", exc_info=True)
        registered = None
    last = st.get("collector_last", None)
    if not isinstance(last, dict):
        last = None
    return {"registered": registered,
            "last": {"at": last.get("at"), "result": last.get("result"), "run_id": last.get("run_id")} if last else None}


# 9-2. Claude 연결: .mcpb(Claude Desktop 이 열면 설치 창) + 예약 작업 전용 폴더. 만드는 일은 core/pfa/mcpserver/connect.py
CONNECT_LOCK = threading.Lock()     # '연결'과 '예약 작업 폴더' 바꾸기가 같은 폴더를 동시에 만지지 않게
CONNECT_LAST_KEY = "connect_last"   # 저장소 설정: {"opened": bool} — 마지막 '연결'에서 .mcpb 를 열었는가(열지 못하면 false)


def _is_test_run() -> bool:
    return os.environ.get("PFA_TEST_RUN") == "1"


def open_with_system(path: Path) -> None:
    """Windows 기본 연결 프로그램(.mcpb) / 탐색기(폴더)로 연다. 연결 프로그램이 없으면 OSError.
    시험(PFA_TEST_RUN=1)에서는 실제로 열지 않고 <데이터 폴더>/fake-open.jsonl 에 기록한다(PFA_FAKE_OPEN_FAIL=1 이면 못 연 것처럼 OSError)."""
    if _is_test_run():
        if os.environ.get("PFA_FAKE_OPEN_FAIL") == "1":
            raise OSError("연결 프로그램 없음")
        with (DATA_DIR / "fake-open.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"path": str(path)}, ensure_ascii=False) + "\n")
        return
    os.startfile(str(path))  # type: ignore[attr-defined]  # Windows 전용


def mcpb_path() -> Path:
    return DATA_DIR / "connect" / "pfa.mcpb"


def task_folder(st: Store) -> Path | None:
    """사용자가 고른 예약 작업 폴더(없으면 아직 고르지 않음). 폴더 자리는 PFA 가 정하지 않는다."""
    v = st.get(pfa_connect.TASK_FOLDER_KEY, None)
    return Path(v) if isinstance(v, str) and v else None


def _same_folder(a: Path, b: Path) -> bool:
    """같은 폴더를 가리키나(대소문자·구분자·연결을 풀어 비교). 풀지 못하면 글자로 비교한다."""
    def norm(p: Path) -> str:
        try:
            return os.path.normcase(str(p.resolve()))
        except OSError:
            return os.path.normcase(os.path.abspath(str(p)))
    return norm(a) == norm(b)


def _mtime_iso(p: Path) -> str | None:
    try:
        return datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
    except OSError:
        return None


def connect_state(st: Store) -> dict:
    mcpb = mcpb_path()
    made = _mtime_iso(mcpb)
    last = st.get(CONNECT_LAST_KEY, None)
    folder = task_folder(st)
    # state: 고른 폴더가 지금 어떤가(ok | missing_folder | missing_files | foreign, 고르지 않았으면 null). ok 가 아니면 화면이 그 줄에 상태값을 보인다
    return {"mcpb": {"made_at": made, "opened": (last.get("opened") if isinstance(last, dict) and made else None)},
            "folder": {"path": str(folder) if folder else None,
                       "made_at": _mtime_iso(folder / ".mcp.json") if folder else None,
                       "state": pfa_connect.task_folder_state(folder) if folder else None}}


@app.get("/api/connect")
async def api_connect():
    return await asyncio.to_thread(connect_state, store())


@app.post("/api/connect")
async def api_connect_make():
    """연결 파일(.mcpb)을 만들어 연다. 열지 못하면 오류가 아니라 opened=false 로 돌려준다.
    예약 작업 폴더는 여기서 만들지 않는다(사용자가 고른다). 이미 고른 폴더가 있으면 그 폴더의 연결 파일만 지금 설치 위치에 맞춰 다시 쓴다:
    PFA 가 만든 파일(또는 빠진 파일)만 쓰고, 사용자가 그 폴더에 넣은 다른 Claude 설정은 덮어쓰지 않는다(그때는 폴더 상태가 foreign 으로 남는다)."""
    st = store()
    mcpb = mcpb_path()

    def work() -> bool:
        with CONNECT_LOCK:
            return make_and_open(task_folder(st))

    def make_and_open(folder: Path | None) -> bool:
        if folder is not None and pfa_connect.task_folder_state(folder) in ("ok", "missing_files"):
            try:
                pfa_connect.write_task_folder(folder, data_dir=DATA_DIR)
            except (pfa_connect.ConnectError, OSError):
                log.warning("예약 작업 폴더의 연결 파일을 다시 쓰지 못함", exc_info=True)   # 연결 파일(.mcpb)은 그대로 만든다
        try:
            pfa_connect.write_mcpb(mcpb, data_dir=DATA_DIR)
        except pfa_connect.ConnectError as e:
            raise ApiError(400, str(e))
        try:
            open_with_system(mcpb)
            return True
        except OSError:
            return False
    opened = await asyncio.to_thread(work)
    st.put(CONNECT_LAST_KEY, {"opened": opened})
    return await asyncio.to_thread(connect_state, st)


@app.post("/api/connect/folder")
async def api_connect_folder_set(request: Request):
    """사용자가 고른 폴더를 예약 작업 폴더로 정한다: 그 폴더에 연결 파일 두 개를 쓰고 경로를 저장한다.
    PFA 가 만들지 않은 Claude 설정이 이미 있는 폴더, 데이터 폴더와 겹치는 폴더는 거절한다(400). 이미 고른 폴더를 다시 골라도 같은 규칙이다(덮어쓰지 않는다).
    다른 폴더로 바꾸면 앞 폴더에서 PFA 가 만든 연결 파일 두 개를 지운다(앞 폴더가 PFA 에 닿은 채로 남지 않게. 다른 파일은 그대로 둔다)."""
    data = await read_json(request)
    raw = str(data.get("path") or "").strip()
    if not raw or len(raw) > 1000:
        raise ApiError(400, "폴더 경로 없음")
    folder = Path(raw)
    if not folder.is_absolute():
        raise ApiError(400, "폴더 경로 오류")
    st = store()

    def work() -> None:
        with CONNECT_LOCK:   # '연결'이 앞 폴더에 파일을 다시 쓰는 것과 겹치지 않게, 쓰기·저장·앞 폴더 정리를 한 번에
            cur = task_folder(st)
            write_folder()
            st.put(pfa_connect.TASK_FOLDER_KEY, str(folder))
            if cur is not None and not _same_folder(cur, folder):
                pfa_connect.remove_task_folder(cur)

    def write_folder() -> None:
        if not folder.is_dir():
            raise ApiError(400, "없는 폴더")
        try:
            pfa_connect.write_task_folder(folder, data_dir=DATA_DIR)
        except pfa_connect.ConnectError as e:
            raise ApiError(400, str(e))
        except OSError:
            raise ApiError(400, "폴더에 쓰지 못함")
    await asyncio.to_thread(work)
    return await asyncio.to_thread(connect_state, st)


@app.post("/api/connect/folder/open")
async def api_connect_folder_open():
    folder = task_folder(store())
    if folder is None or not folder.is_dir():
        raise ApiError(409, "폴더 없음")
    try:
        await asyncio.to_thread(open_with_system, folder)
    except OSError:
        raise ApiError(500, "폴더를 열지 못함")
    return {"ok": True}


# 10. 진단
@app.get("/api/diagnostics")
async def api_diagnostics():
    st = store()
    since = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
    calls = st.one("SELECT COUNT(*) AS n, SUM(ok = 0) AS bad, SUM(web = 1) AS web FROM llm_calls WHERE started_at >= ?", (since,))
    runs = [dict(r) for r in st.q("SELECT id, trigger, status, started_at, finished_at, error FROM runs ORDER BY id DESC LIMIT 5")]
    size = DB_FILE.stat().st_size if DB_FILE.exists() else 0
    return {"messages": st.one("SELECT COUNT(*) FROM messages")[0], "clusters": st.one("SELECT COUNT(*) FROM clusters")[0],
            "db_bytes": size, "llm_24h": {"calls": calls["n"] or 0, "failed": calls["bad"] or 0, "web": calls["web"] or 0}, "runs": runs}


# 11. 알림(디스코드 웹훅)
# 웹훅 주소는 그 자체가 비밀이라 keyring(HOOK_KEY)에만 둔다. 저장소 설정에는 웹훅 이름(notify_hook)·켜짐(notify_enabled)·마지막 결과(notify_last)·
# 보낸 브리핑 번호(notify_sent)만 둔다. 응답·로그·오류 문장에는 주소가 나오지 않는다(예외 문자열도 남기지 않는다).
class Notify:
    hook = None                      # 가짜 디스코드(FAKE_DISCORD)는 프로세스에 하나(429 흉내가 호출 사이를 기억한다)
    lock = threading.Lock()          # 보낸 브리핑 번호를 읽고 쓰는 사이
    threads: set[threading.Thread] = set()


def hook_transport() -> pfa_notify.Transport:
    if FAKE_DISCORD:
        if Notify.hook is None:
            from pfa import testing
            Notify.hook = testing.FakeDiscord(str(FAKE_DISCORD_FILE))
        return Notify.hook
    return pfa_notify.http_transport


def load_hook_url() -> str | None:
    try:
        u = keyring.get_password(SERVICE, HOOK_KEY)
    except Exception as e:
        log.warning("keyring 읽기 실패(웹훅): %s", type(e).__name__)
        return None
    return u or None


def delete_keyring_item(name: str) -> None:
    try:
        keyring.delete_password(SERVICE, name)
    except keyring.errors.PasswordDeleteError:
        pass
    except Exception as e:
        log.warning("keyring 삭제 실패(%s): %s", name, type(e).__name__)


def purge_legacy_bot(st: Store | None = None) -> None:
    """텔레그램 봇 알림이던 때 남은 것(keyring 의 봇 토큰, 저장소의 봇 이름)을 지운다. 없으면 아무 일도 없다."""
    delete_keyring_item(LEGACY_BOT_KEY)
    if st is not None:
        for k in ("notify_bot",):
            if st.get(k) is not None:
                st.put(k, None)


def notify_hook(st: Store) -> str | None:
    """연결된 웹훅 이름. 저장소에 이름이 있고 keyring 에 주소가 있을 때만(데이터 폴더를 지웠으면 연결 안 됨)."""
    h = st.get("notify_hook")
    name = h.get("name") if isinstance(h, dict) else None
    return (name or "웹훅") if isinstance(h, dict) and load_hook_url() else None


def notify_state(st: Store) -> dict:
    hook = notify_hook(st)
    last = st.get("notify_last")
    return {"hook": hook, "enabled": bool(hook and st.get("notify_enabled", False)),
            "last": last if hook and isinstance(last, dict) else None}


def note_notify(st: Store, ok: bool, error: str | None, test: bool, run_id: int | None = None) -> dict:
    last = {"ok": ok, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "error": error, "test": test, "run_id": run_id}
    st.put("notify_last", last)
    return last


def hook_send(st: Store, text: str, *, test: bool, run_id: int | None = None, max_wait: float = 60.0) -> dict:
    """웹훅으로 보낸다. 결과는 notify_last 에 남긴다(설정의 알림 줄)."""
    url = load_hook_url()
    if not url:
        return note_notify(st, False, pfa_notify.E_NONE, test, run_id)
    try:
        pfa_notify.send(hook_transport(), url, text, max_wait=max_wait)
    except pfa_notify.HookError as e:
        return note_notify(st, False, e.message, test, run_id)
    except Exception as e:  # 뜻밖의 오류도 문장으로만(주소가 섞이지 않게 예외 문자열은 남기지 않는다)
        log.warning("웹훅 보내기 실패: %s", type(e).__name__)
        return note_notify(st, False, "보내기 실패", test, run_id)
    return note_notify(st, True, None, test, run_id)


def notify_run(run_id: int) -> None:
    """브리핑 하나를 한 번만 보낸다(notify_sent 에 먼저 적고 보낸다). 꺼져 있거나 항목이 없으면 보내지 않는다."""
    if Core.locked_out or Core.store is None:
        return
    st = store()
    if not st.get("notify_enabled", False) or not notify_hook(st):
        return
    if pfa_schedule.read_summarizer(st) == "mcp":
        return  # 요약 담당이 Claude 예약 작업이면 디스코드로 보내지 않는다
    v = pfa_briefing.briefing_view(st, run_id)
    if v is None or v["status"] not in ("ready", "ready_degraded") or v.get("trigger") not in pfa_notify.SEND_TRIGGERS:
        return
    text = pfa_notify.compose(v)
    if not text:
        return
    with Notify.lock:
        sent = [int(x) for x in st.get("notify_sent") or [] if isinstance(x, int)]
        if run_id in sent:
            return
        st.put("notify_sent", (sent + [run_id])[-200:])
    hook_send(st, text, test=False, run_id=run_id)


def start_notify(run_id: int) -> threading.Thread | None:
    """브리핑이 만들어진 뒤(Pipeline.on_brief) 뒤에서 보낸다. 브리핑 작업은 기다리지 않는다."""
    if not store().get("notify_enabled", False) or pfa_schedule.read_summarizer(store()) == "mcp":
        return None

    def go() -> None:
        try:
            notify_run(run_id)
        except Exception:
            log.exception("브리핑 알림 실패")
        finally:
            Notify.threads.discard(threading.current_thread())
    th = threading.Thread(target=go, name=f"pfa-notify-{run_id}", daemon=True)
    Notify.threads.add(th)
    th.start()
    return th


@app.get("/api/notify")
async def api_notify():
    return notify_state(store())


@app.post("/api/notify/connect")
async def api_notify_connect(request: Request):
    """웹훅 주소를 GET(글을 보내지 않는다)으로 확인하고 keyring 에 둔다. 응답에는 웹훅 이름과 연결 여부만."""
    data = await read_json(request)
    try:
        url = pfa_notify.clean_url(data.get("url"))
        info = await asyncio.to_thread(pfa_notify.get_hook, hook_transport(), url, max_wait=10.0)
    except pfa_notify.HookError as e:
        raise ApiError(e.status, e.message) from None
    try:
        keyring.set_password(SERVICE, HOOK_KEY, url)
    except Exception as e:
        log.warning("keyring 저장 실패(웹훅): %s", type(e).__name__)
        raise ApiError(500, "주소 저장 실패 · Windows 자격 증명")
    st = store()
    purge_legacy_bot(st)
    st.put("notify_hook", {"name": info["name"] or "웹훅"})
    st.put("notify_enabled", True)
    st.put("notify_last", None)
    return {"ok": True, **notify_state(st)}


@app.post("/api/notify/test")
async def api_notify_test():
    st = store()
    if not notify_hook(st):
        raise ApiError(400, pfa_notify.E_NONE)
    last = await asyncio.to_thread(hook_send, st, pfa_notify.TEST_TEXT, test=True, max_wait=10.0)
    return {"ok": bool(last["ok"]), **notify_state(st)}


@app.post("/api/notify/settings")
async def api_notify_settings(request: Request):
    data = await read_json(request)
    if not isinstance(data.get("enabled"), bool):
        raise ApiError(400, "형식이 올바르지 않습니다.")
    st = store()
    if not notify_hook(st):
        raise ApiError(400, pfa_notify.E_NONE)
    st.put("notify_enabled", data["enabled"])
    return {"ok": True}


@app.delete("/api/notify")
async def api_notify_disconnect():
    """끊기: keyring 의 웹훅 주소(와 옛 봇 토큰)·웹훅 이름·마지막 결과를 지운다(보낸 브리핑 번호는 남겨 다시 이어도 옛 브리핑을 또 보내지 않는다)."""
    delete_keyring_item(HOOK_KEY)
    st = store()
    purge_legacy_bot(st)
    for k in ("notify_hook", "notify_last"):
        st.put(k, None)
    st.put("notify_enabled", False)
    return {"ok": True}


# ───────────────────────── 실행 ─────────────────────────
def port_in_use() -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((HOST, PORT)) == 0


def main() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    url = f"http://{HOST}:{PORT}"
    if port_in_use():
        print(f"마법사가 이미 켜져 있습니다. 브라우저에서 {url} 를 엽니다.")
        if os.environ.get("PFA_NO_BROWSER") != "1":
            webbrowser.open(url)
        return
    print(f"PFA 설정 마법사를 시작합니다: {url}")
    print("브라우저가 자동으로 열리지 않으면 위 주소를 직접 열어 주세요.")
    print("마법사를 끝내려면 이 창을 닫으면 됩니다.\n")
    if os.environ.get("PFA_NO_BROWSER") != "1":
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
