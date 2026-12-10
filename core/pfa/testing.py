"""가짜 텔레그램 클라이언트와 가짜 LLM. pytest, E2E(환경변수 PFA_FAKE_TG / PFA_FAKE_LLM), 프롬프트 점검이 쓴다.
진짜 계정·구독을 쓰지 않고 수집 → 저장 → 검색 → 브리핑 → 대화 흐름을 끝까지 돌리기 위한 것이다.
"""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

from . import corpus
from . import text as _text

FAKE_USER_ID = 5550001  # 가짜 텔레그램에 로그인한 계정 id(봇 알림의 받는 사람)


@dataclass
class FakeMessage:
    id: int
    date: datetime
    message: str
    media: Any = None
    fwd_from: Any = None


@dataclass
class FakeChannel:
    id: int
    title: str
    username: str | None
    broadcast: bool = True
    participants_count: int | None = None
    pfa_fake: bool = True
    messages: list[FakeMessage] = field(default_factory=list)


class FakeTelegram:
    """Telethon TelegramClient 에서 PFA 가 쓰는 부분만."""

    def __init__(self, channels: list[FakeChannel]):
        self.channels = {c.id: c for c in channels}
        self.calls: list[tuple] = []
        self.fail: dict[int, Exception] = {}
        self.delay = 0.0  # 채널 하나 읽을 때 기다리는 초(E2E 에서 진행 표시를 볼 수 있게, PFA_FAKE_TG_DELAY)
        self.feed: str | None = None  # E2E: 새 글을 적어 넣는 파일(PFA_FAKE_TG_FEED). 읽을 때마다 새 줄을 올린다
        self.fed = 0

    def drain_feed(self) -> None:
        """feed 파일에 새로 적힌 줄({"channel": 사용자명|제목, "text": ...} JSON 한 줄씩)을 지금 시각의 글로 올린다."""
        if not self.feed:
            return
        try:
            with open(self.feed, encoding="utf-8") as f:
                lines = [ln for ln in f.read().splitlines() if ln.strip()]
        except OSError:
            return
        for ln in lines[self.fed:]:
            d = json.loads(ln)
            key = d.get("channel")
            ch = next((c for c in self.channels.values() if key in (c.username, c.title)), None)
            if ch is not None:
                self.post(ch.id, str(d.get("text") or ""), preview=d.get("preview") if isinstance(d.get("preview"), dict) else None)
        self.fed = len(lines)

    # 로그인 상태
    def is_connected(self) -> bool:
        return True

    async def connect(self) -> None:
        return None

    async def is_user_authorized(self) -> bool:
        return True

    async def get_me(self):
        return SimpleNamespace(id=FAKE_USER_ID, first_name="시험", last_name="사용자", username="pfa_test")

    async def disconnect(self) -> None:
        return None

    @property
    def session(self):
        return SimpleNamespace(close=lambda: None)

    async def iter_dialogs(self):
        for c in self.channels.values():
            yield SimpleNamespace(entity=c, name=c.title)

    async def get_entity(self, key: Any) -> FakeChannel:
        self.calls.append(("get_entity", key))
        for c in self.channels.values():
            if key in (c.id, c.username):
                return c
        raise ValueError(f"채널 없음: {key}")

    async def iter_messages(self, ent: FakeChannel, limit: int | None = None, min_id: int = 0, reverse: bool = False):
        self.calls.append(("iter_messages", ent.id, min_id, reverse))
        self.drain_feed()
        if ent.id in self.fail:
            raise self.fail[ent.id]
        if self.delay:
            await asyncio.sleep(self.delay)
        msgs = sorted(ent.messages, key=lambda m: m.id, reverse=not reverse)
        n = 0
        for m in msgs:
            if m.id <= min_id:
                continue
            yield m
            n += 1
            if limit and n >= limit:
                break

    async def get_messages(self, ent: FakeChannel, limit: int = 1, offset_date: datetime | None = None):
        """Telethon get_messages 의 필요한 부분: 최신 순, offset_date 보다 앞선(이전) 글만."""
        self.calls.append(("get_messages", ent.id, offset_date))
        self.drain_feed()
        if ent.id in self.fail:
            raise self.fail[ent.id]
        msgs = sorted(ent.messages, key=lambda m: m.id, reverse=True)
        if offset_date is not None:
            msgs = [m for m in msgs if m.date < offset_date]
        return msgs[:limit]

    def post(self, channel_id: int, text: str, when: datetime | None = None, fwd: tuple[int, int, datetime] | None = None,
             preview: dict | None = None) -> FakeMessage:
        """preview: 링크 미리보기 {title, description, site_name} — Telethon MessageMediaWebPage.webpage 와 같은 모양."""
        c = self.channels[channel_id]
        mid = max([m.id for m in c.messages] or [100]) + 1
        f = None
        if fwd:
            f = SimpleNamespace(from_id=SimpleNamespace(channel_id=fwd[0]), channel_post=fwd[1], date=fwd[2], from_name=None)
        media = SimpleNamespace(webpage=SimpleNamespace(**{"title": None, "description": None, "site_name": None, **preview})) if preview else None
        m = FakeMessage(mid, when or datetime.now(timezone.utc), text, media, f)
        c.messages.append(m)
        return m


def corpus_telegram(now: datetime | None = None) -> FakeTelegram:
    """corpus.py 의 가상 글 꾸러미로 채운 가짜 텔레그램. 채널 id 는 7001부터."""
    now = now or datetime.now(timezone.utc)
    ids = {key: 7001 + i for i, (key, _, _) in enumerate(corpus.CHANNELS)}
    tg = FakeTelegram([FakeChannel(ids[k], t, u, participants_count=1000 * (i + 3)) for i, (k, t, u) in enumerate(corpus.CHANNELS)])
    # 실제 채널처럼 7일보다 오래된 글이 하나씩 있다(첫 수집 범위 밖). 글 번호로 어림하는 고르기 화면 숫자의 기준이 된다
    for cid in ids.values():
        tg.post(cid, "", now - timedelta(days=40))
    items = corpus.build()
    # 시각 순으로 올려 채널별 글 번호가 시각과 같은 순서가 되게 한다
    order = sorted(range(len(items)), key=lambda i: -items[i]["hours_ago"])
    posted: dict[int, tuple[int, int, datetime]] = {}
    for i in order:
        it = items[i]
        when = now - timedelta(hours=it["hours_ago"])
        fwd = posted.get(it["fwd"]) if it["fwd"] is not None else None
        m = tg.post(ids[it["channel"]], it["text"], when, fwd)
        posted[i] = (ids[it["channel"]], m.id, when)
    # 사진만 올린 글 몇 건(본문 없음): 수는 세고 검색·브리핑에는 안 들어간다
    for k in ("semi", "battery", "coin"):
        m = tg.post(ids[k], "", now - timedelta(hours=3))
        m.media = object()
    return tg


# ── 가짜 LLM ──
_GROUP = re.compile(r'<group id="([^"]+)"[^>]*tag="([^"]*)"[^>]*>(.*?)</group>', re.S)
_DOC = re.compile(r'<doc id="(m\d+)" channel="([^"]*)"[^>]*>\n(.*?)\n</doc>', re.S)
_PAST = re.compile(r'<past id="([pb]\d+)"[^>]*?time="(\d\d/\d\d)[^"]*"[^>]*>(.*?)</past>', re.S)


def _sentence(s: str, n: int = 160) -> str:
    """첫 문장(마침표·'다'로 끝나는 곳까지). 길면 낱말 경계에서 자른다(숫자를 중간에서 자르지 않게)."""
    s = re.sub(r"\s+", " ", s.replace("…", "")).strip()
    m = re.match(r"(.+?[.다])(\s|$)", s)
    out = (m.group(1) if m else s).strip()
    if len(out) > n:
        out = out[:n].rsplit(" ", 1)[0]
    return out if out.endswith((".", "다")) else out + "."


FAKE_NATURE = "unverified"  # 가짜 AI 가 모든 항목에 주는 성격(시험이 바꿀 수 있다)


def fake_brief(prompt: str) -> dict:
    items = []
    for gid, tag, body in _GROUP.findall(prompt):
        docs = _DOC.findall(body)
        if not docs:
            continue
        did, channel, text = docs[0]
        first = _text.first_line(text, 40)
        pasts = _PAST.findall(body)
        # 일부러 나쁜 AI 처럼: 모든 항목에 같은 성격(FAKE_NATURE, 기본 '미확인')을 주고 제목에 '(풍문)'을 붙인다
        # (화면에 그대로 나오지 않는지 보려고)
        items.append({
            "group": gid, "title": first[:40] + " (풍문)", "summary": f"{channel}은 " + _sentence(" ".join(text.split("\n")[1:]) or text),
            "relevance": tag, "evidence": [d[0] for d in docs[:2]],
            "past": f"{pasts[0][1]} " + _sentence(pasts[0][2], 60) if pasts else "", "past_refs": [pasts[0][0]] if pasts else [],
            "nature": FAKE_NATURE, "source": "",
        })
    return {"items": items}


def fake_chat(prompt: str, web: bool = False) -> dict:
    docs = _DOC.findall(prompt)
    parts = [{"head": "세부" if "<item>" in prompt and "질문:" not in prompt else "", "text": _sentence(t) + " (풍문)", "cites": [did]}
             for did, ch, t in docs[:2]]
    if web:
        # 웹 검색을 켠 질문: 저장된 글 뒤에 웹에서 보탠 한 줄. 화면이 걸러야 할 주소(http, javascript)도 섞는다
        for p in parts:
            p["web"] = []
        parts.append({"head": "", "text": "가상 기사: 관련 일정이 공개되었다.", "cites": [],
                      "web": [{"url": "https://news.example.com/a/123", "title": "가상 경제 기사 <b>제목</b>"},
                              {"url": "http://insecure.example.com/x", "title": "http 주소"},
                              {"url": "javascript:alert(1)", "title": "스크립트"}]})
    if not parts:
        return {"found": False, "parts": [{"head": "", "text": "저장된 자료에 없습니다.", "cites": [], **({"web": []} if web else {})}]}
    return {"found": True, "parts": parts}


class FakeLLM:
    """caller(pid, model, prompt, timeout, schema) 와 같은 모양. fail 에 든 AI 는 실패한다."""

    def __init__(self, fail: set[str] | None = None, garbage: set[str] | None = None):
        self.fail = set(fail or ())
        self.garbage = set(garbage or ())
        self.prompts: list[tuple[str, str]] = []
        self.calls: list[dict] = []

    def __call__(self, pid: str, model: str, prompt: str, timeout: float, schema: dict | None = None, web: bool = False,
                 on_wait: Any = None) -> dict:
        self.prompts.append((pid, prompt))
        self.calls.append({"pid": pid, "web": web, "timeout": timeout, "schema": schema})
        if pid in self.fail:
            return {"ok": False, "seconds": 0.1, "text": "", "error": "구독 사용 한도 도달"}
        if pid in self.garbage:
            return {"ok": True, "seconds": 0.1, "text": "죄송하지만 JSON 을 만들 수 없습니다.", "error": None}
        data = fake_chat(prompt, web) if "<group" not in prompt else fake_brief(prompt)
        return {"ok": True, "seconds": 0.1, "text": json.dumps(data, ensure_ascii=False), "error": None}


# ── 가짜 디스코드(웹훅) ──
class FakeDiscord:
    """notify.Transport 와 같은 모양: (method, url, payload, timeout) -> (상태, 응답 JSON). 실제 discord.com 을 부르지 않는다.
    웹훅 id(주소의 숫자)의 끝 세 자리로 흉내 낼 일을 고른다: 404 없는 웹훅(지워진 것), 429 글을 보낼 때마다 한 번씩 요청 제한
    (retry_after 0.5초 뒤 다시 하면 보내진다), 그 밖은 정상. 보낸 글은 record 파일에 한 줄씩(JSON) 남긴다.
    주소·토큰은 어디에도 적지 않는다. 정보 응답에는 진짜처럼 token 필드를 일부러 넣는다(앱이 그것을 새기지 않는지 시험하려고)."""

    NAME = "PFA 시험 웹훅"
    CHANNEL = "200000000000000001"
    GUILD = "300000000000000001"

    def __init__(self, record: str | None = None):
        self.record = record
        self.calls: list[dict] = []     # 시험이 보는 호출 기록(상태 포함, 주소·토큰 없음)
        self.sent: list[dict] = []
        self.limited: set[int] = set()   # 429: 이번 글에 한 번 제한을 걸었나(글 번호)
        self.n = 0

    def __call__(self, method: str, url: str, payload: dict | None, timeout: float) -> tuple[int, dict]:
        m = re.fullmatch(r"https://[^/]+/api/webhooks/(\d+)/([^/?]+)", url)
        if not m:
            return 404, {"message": "Unknown Webhook", "code": 10015}
        hook_id, token = m.group(1), m.group(2)
        status, body = self._answer(method, hook_id[-3:], hook_id, token, payload or {})
        self.calls.append({"method": method, "status": status})
        return status, body

    def _answer(self, method: str, mode: str, hook_id: str, token: str, payload: dict) -> tuple[int, dict]:
        if mode == "404":
            return 404, {"message": "Unknown Webhook", "code": 10015}
        if method == "GET":
            return 200, {"id": hook_id, "type": 1, "name": self.NAME, "channel_id": self.CHANNEL, "guild_id": self.GUILD,
                         "token": token, "url": f"https://discord.com/api/webhooks/{hook_id}/{token}"}
        if mode == "429" and self.n not in self.limited:
            self.limited.add(self.n)
            return 429, {"message": "You are being rate limited.", "retry_after": 0.5, "global": False}
        self.n += 1
        row = {"content": payload.get("content"), "allowed_mentions": payload.get("allowed_mentions"), "flags": payload.get("flags"),
               "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        self.sent.append(row)
        if self.record:
            with open(self.record, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return 200, {"id": str(self.n), "type": 0, "content": payload.get("content"), "webhook_id": hook_id}
