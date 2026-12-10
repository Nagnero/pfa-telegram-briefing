"""브리핑 알림: 디스코드 웹훅으로 브리핑이 생겼다는 짧은 글을 사용자 본인의 채널에 보낸다(폰 푸시 알림).

- 보내기만 한다(웹훅 정보 GET 한 번 + 글 POST). 받는 길 없음. 앱이 여는 포트는 그대로 0개.
- 웹훅 주소는 그 자체가 비밀이다. 서버가 keyring 에 두고, 이 모듈은 받아 쓰기만 하며 오류 문장·로그·기록 파일에 남기지 않는다.
- 받는 주소는 https://(discord.com|discordapp.com|ptb.·canary. 하위 도메인)/api/webhooks/<숫자 id>/<토큰> 꼴뿐이다.
  다른 호스트·http·다른 경로·쿼리는 거절하고, 리다이렉트는 따라가지 않는다(앱이 임의 주소로 요청을 보내는 길이 되지 않게).
- 내용: 날짜·시각 한 줄 + 구역 순서(관심 종목 → 섹터 → 매크로 → 관심 밖)의 항목 제목, 공시·미확인은 앞에 표시(제목이 이미 그 낱말이면 생략),
  새 소식 없는 관심 종목 한 줄. 폰 한 화면(15줄)을 넘으면 '외 N건'. 요약 본문·링크·원문은 넣지 않는다. 일반 글(임베드 없음, 멘션 없음).
- 호출: 시간 제한 10초, 실패하면 한 번 더(429 는 retry_after 초만큼 기다린 뒤). 표준 라이브러리(urllib)만 쓴다.
"""
from __future__ import annotations

import json
import logging
import re
import ssl
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

log = logging.getLogger("pfa.notify")
KST = timezone(timedelta(hours=9))
TIMEOUT = 10.0
MAX_LINES = 15          # 폰 한 화면
MAX_CHARS = 2000        # 디스코드 content 한도
TITLE_MAX = 40          # 제목 한 줄 길이(넘으면 '…')
QUIET_MAX = 5           # 새 소식 없는 관심 종목 이름 수(넘으면 '외 N')
NAME_MAX = 80
TEST_TEXT = "PFA 알림 시험"
WEEK = "월화수목금토일"
MARK = {"disclosure": "공시", "unverified": "미확인"}
SEND_TRIGGERS = ("first", "manual", "schedule", "catchup")   # '다시 요약'(resummarize)은 보내지 않는다
SUPPRESS_EMBEDS = 4      # 메시지 flags: 링크 미리보기(임베드) 끔

HOOK_RE = re.compile(r"https://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/api/webhooks/(\d{15,22})/([A-Za-z0-9_-]{16,200})", re.ASCII)

# 문장(화면·응답에 그대로 나간다)
E_FORMAT = "웹훅 주소 형식 오류"
E_GONE = "웹훅 없음"
E_REDIRECT = "웹훅 응답 거절"
E_NET = "연결 실패 · 인터넷 연결 확인"
E_SERVER = "디스코드 서버 오류"
E_NONE = "웹훅 연결 안 됨"

# transport(method, url, payload, timeout) -> (HTTP 상태, 응답 JSON). GET 은 payload None.
Transport = Callable[[str, str, "dict | None", float], "tuple[int, dict]"]


class HookError(Exception):
    """사용자에게 보여 줄 한 구절. 웹훅 주소는 들어가지 않는다."""

    def __init__(self, message: str, kind: str, status: int = 400):
        super().__init__(message)
        self.message, self.kind, self.status = message, kind, status


def clean_url(raw: Any) -> str:
    """붙여 넣은 웹훅 주소의 앞뒤 공백을 걷고 꼴을 본다. 틀리면 HookError(형식 오류). 쿼리·조각·끝 슬래시·다른 호스트·http 는 모두 거절."""
    u = str(raw or "").strip()
    if not HOOK_RE.fullmatch(u):
        raise HookError(E_FORMAT, "format", 400)
    return u


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401 — 따라가지 않는다(3xx 가 HTTPError 로 올라온다)
        return None


def _opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl.create_default_context()), _NoRedirect)


def _open(req: urllib.request.Request, timeout: float):
    """실제 연결 지점(시험이 바꿔 끼운다)."""
    return _opener().open(req, timeout=timeout)


def _json(raw: bytes) -> dict:
    try:
        v = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def http_transport(method: str, url: str, payload: dict | None, timeout: float) -> tuple[int, dict]:
    """실제 웹훅 호출. 주소는 여기서도 다시 검사한다(검사를 지난 주소만 나간다). POST 는 ?wait=true 로 보낸다. 오류 응답도 본문 JSON 을 돌려주고,
    연결 실패는 예외로 올린다."""
    clean_url(url)
    if method == "POST":
        full, data, headers = url + "?wait=true", json.dumps(payload, ensure_ascii=False).encode("utf-8"), {"Content-Type": "application/json"}
    elif method == "GET":
        full, data, headers = url, None, {}
    else:
        raise HookError(E_FORMAT, "format", 400)
    headers["User-Agent"] = "PFA-notify"
    req = urllib.request.Request(full, data=data, headers=headers, method=method)
    try:
        with _open(req, timeout) as r:
            return r.status, _json(r.read())
    except urllib.error.HTTPError as e:
        try:
            body = e.read()
        finally:
            e.close()
        return e.code, _json(body)


def retry_after(body: dict) -> float:
    try:
        return max(0.0, float(body.get("retry_after") or 0))
    except (TypeError, ValueError):
        return 0.0


def explain(status: int, body: dict) -> HookError:
    """응답 오류 → 한 구절. 디스코드가 준 message 는 내보내지 않는다."""
    if 300 <= status < 400:
        return HookError(E_REDIRECT, "redirect", 502)
    if status in (401, 404) or body.get("code") == 10015:
        return HookError(E_GONE, "gone", 400)
    if status == 429:
        ra = retry_after(body)
        return HookError(f"요청 제한 · {ra:g}초 뒤" if ra else "요청 제한", "limit", 429)
    if status >= 500:
        return HookError(E_SERVER, "server", 502)
    return HookError(f"요청 거절 · {status}", "other", 400)


def call(transport: Transport, method: str, url: str, payload: dict | None = None, *, max_wait: float = 60.0,
         sleep: Callable[[float], None] = time.sleep, timeout: float = TIMEOUT) -> dict:
    """한 번(+ 다시 한 번). 연결 실패·5xx 는 1초 뒤, 429 는 retry_after 초 뒤에 다시 한다(max_wait 를 넘으면 기다리지 않는다)."""
    clean_url(url)
    for attempt in (0, 1):
        try:
            status, body = transport(method, url, payload, timeout)
        except Exception as e:  # URLError·소켓·시간 초과·끊긴 응답 등. 예외 문자열에는 주소가 섞일 수 있어 종류만 남긴다
            log.warning("웹훅 %s 연결 실패(%s)", method, type(e).__name__)
            if attempt == 0:
                sleep(1.0)
                continue
            raise HookError(E_NET, "net", 503) from None  # 원래 예외(주소가 든 것)를 사슬로 남기지 않는다
        if 200 <= status < 300:
            return body
        e2 = explain(status, body)
        log.warning("웹훅 %s 실패: %s", method, e2.message)
        if attempt == 0 and e2.kind == "limit":
            ra = retry_after(body)
            if ra <= max_wait:
                sleep(ra or 1.0)
                continue
        if attempt == 0 and e2.kind == "server":
            sleep(1.0)
            continue
        raise e2
    raise HookError(E_NET, "net", 503)  # 닿지 않는다


def get_hook(transport: Transport, url: str, **kw: Any) -> dict:
    """웹훅 정보(글을 보내지 않는다). → {"name", "channel_id", "guild_id"}. 응답의 token 같은 나머지는 버린다."""
    r = call(transport, "GET", url, None, **kw)
    return {"name": " ".join(str(r.get("name") or "").split())[:NAME_MAX],
            "channel_id": str(r.get("channel_id") or ""), "guild_id": str(r.get("guild_id") or "")}


def send(transport: Transport, url: str, text: str, **kw: Any) -> dict:
    """일반 글: 멘션 없음(allowed_mentions.parse 빈 목록), 링크 미리보기 끔. 2000자를 넘으면 자른다."""
    return call(transport, "POST", url, {"content": fit(text), "allowed_mentions": {"parse": []}, "flags": SUPPRESS_EMBEDS}, **kw)


# ── 보낼 글 ──
_MD = re.compile(r"([\\*_~`|>#<\[\]])")


def escape(t: str) -> str:
    """디스코드 마크다운으로 읽히는 글자(* _ ~ ` | > # < [ ] \\)를 글자 그대로 나오게 한다."""
    return _MD.sub(r"\\\1", t)


def fit(text: str, limit: int = MAX_CHARS) -> str:
    """content 한도 안으로: 넘으면 뒤 줄부터 덜어내고, 한 줄이 넘으면 그 줄을 자른다('…')."""
    if len(text) <= limit:
        return text
    lines = text.split("\n")
    while len(lines) > 1 and len("\n".join(lines)) > limit:
        lines.pop()
    out = "\n".join(lines)
    if len(out) > limit:
        out = out[:limit - 1].rstrip("\\") + "…"   # 끝에 홀로 남은 '\'가 '…'을 덮지 않게
    return out


def _kst(iso: str | None) -> datetime | None:
    if not iso:
        return None
    try:
        d = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(KST)


def _title(t: str) -> str:
    t = " ".join((t or "").split())
    return t if len(t) <= TITLE_MAX else t[:TITLE_MAX - 1].rstrip() + "…"


def _mark(nature: str | None, title: str) -> str:
    """성격 표시. 제목이 이미 그 낱말로 시작하면('공시 한빛전자 …', '[공시] …') 붙이지 않는다."""
    word = MARK.get(nature or "")
    if not word or re.match(rf"\W*{word}(?![0-9A-Za-z가-힣])", title):
        return ""
    return f"[{word}] "


def compose(view: dict, max_lines: int = MAX_LINES) -> str | None:
    """briefing_view(…) → 보낼 글. 항목이 없으면 None(보내지 않는다)."""
    items = [it for sec in view.get("sections") or [] for it in sec.get("items") or []]
    if not items:
        return None
    when = _kst(view.get("created_at")) or datetime.now(KST)
    head = f"PFA 브리핑 {when:%m/%d} {WEEK[when.weekday()]} {when:%H:%M}"
    if view.get("status") == "ready_degraded":
        head += " · 요약 없음"
    quiet = [str(q) for q in view.get("quiet") or [] if str(q).strip()]
    quiet_line = None
    if quiet:
        names = ", ".join(escape(q) for q in quiet[:QUIET_MAX]) + (f" 외 {len(quiet) - QUIET_MAX}" if len(quiet) > QUIET_MAX else "")
        quiet_line = f"새 소식 없음 · {names}"
    lines = []
    for it in items:
        title = _title(it.get("title") or "")
        lines.append(f"· {_mark(it.get('nature'), title)}{escape(title)}")
    n_watch = sum(1 for it in items if it.get("section") == "watch")
    room = max_lines - 1 - (1 if quiet_line else 0)
    rest = 0
    if len(lines) > room:
        keep = max(1, room - 1)
        rest = len(lines) - keep
        lines = lines[:keep]
    body = lines[:min(n_watch, len(lines))] + ([quiet_line] if quiet_line else []) + lines[min(n_watch, len(lines)):]
    if rest:
        body.append(f"외 {rest}건")
    return fit("\n".join([head, *body]))
