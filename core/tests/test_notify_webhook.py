"""K: 브리핑 알림(디스코드 웹훅) — 주소 검증, 보낼 글 조립(마크다운·멘션·성격 표시), 호출의 시간 제한·다시 하기·429, 리다이렉트 거절.
실제 discord.com 은 부르지 않는다(연결 지점 notify._open 을 바꿔 끼우거나 가짜 디스코드를 쓴다)."""
from __future__ import annotations

import http.server
import io
import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pfa import notify, testing  # noqa: E402

TOK = "FAKE_webhook_token_for_tests_only_0123456789"
URL = f"https://discord.com/api/webhooks/100000000000000001/{TOK}"
URL404 = f"https://discord.com/api/webhooks/100000000000000404/{TOK}"
URL429 = f"https://discord.com/api/webhooks/100000000000000429/{TOK}"


def _it(title, section="watch", nature=None, summary="요약 본문은 보내지 않는다 https://example.com/x"):
    return {"title": title, "section": section, "nature": nature, "summary": summary,
            "sources": [{"link": "https://t.me/c/1/2", "excerpt": "원문 발췌"}]}


def _view(items, quiet=(), status="ready", created="2026-12-07T22:01:30+00:00"):
    secs = []
    for key in ("watch", "sector", "macro", "topic"):
        its = [i for i in items if i["section"] == key]
        if its:
            secs.append({"key": key, "items": its})
    return {"status": status, "created_at": created, "sections": secs, "quiet": list(quiet), "trigger": "schedule"}


def test_compose_head_order_marks_and_quiet_line():
    v = _view([_it("한빛전자 3분기 영업익 2조 1천억", "watch", "disclosure"),
               _it("세종바이오 기술수출 협상설", "watch", "unverified"),
               _it("가람조선 LNG선 2척 수주", "watch", "press"),
               _it("반도체 수출 11월 18% 증가", "sector", None),
               _it("미 10년물 4.1% 하회", "macro", "research"),
               _it("코인 거래소 규제 초안", "topic", None)], quiet=["누리배터리"])
    text = notify.compose(v)
    assert text.split("\n") == [
        "PFA 브리핑 12/08 화 07:01",
        "· [공시] 한빛전자 3분기 영업익 2조 1천억",
        "· [미확인] 세종바이오 기술수출 협상설",
        "· 가람조선 LNG선 2척 수주",
        "새 소식 없음 · 누리배터리",
        "· 반도체 수출 11월 18% 증가",
        "· 미 10년물 4.1% 하회",
        "· 코인 거래소 규제 초안",
    ]
    assert "요약 본문" not in text and "http" not in text and "원문" not in text


def test_compose_does_not_double_the_nature_word():
    v = _view([_it("공시 한빛전자 3분기 잠정실적", nature="disclosure"),
               _it("[공시] 누리배터리 유상증자", nature="disclosure"),
               _it("미확인 세종바이오 기술수출설", nature="unverified"),
               _it("공시지가 상승률 둔화", nature="disclosure"),       # '공시지가' 는 낱말이 다르니 표시를 붙인다
               _it("가람조선 조회공시 요구", nature="disclosure")])
    lines = notify.compose(v).split("\n")[1:]
    assert lines == ["· 공시 한빛전자 3분기 잠정실적", "· \\[공시\\] 누리배터리 유상증자", "· 미확인 세종바이오 기술수출설",
                     "· [공시] 공시지가 상승률 둔화", "· [공시] 가람조선 조회공시 요구"]


def test_compose_escapes_markdown_so_titles_stay_literal():
    raw = r"*굵게* _기울_ ~취소~ `코드` ||가림|| > 인용 # 제목 [링크](x) <@1>"
    assert notify.escape(raw) == r"\*굵게\* \_기울\_ \~취소\~ \`코드\` \|\|가림\|\| \> 인용 \# 제목 \[링크\](x) \<@1\>"
    assert notify.escape("a\\b") == "a\\\\b"
    text = notify.compose(_view([_it("*굵게* _기울_ ~취소~ `코드` > 인용 [x](y)"), _it("||가림|| <@1> a\\b")], quiet=["A_B*"]))
    lines = text.split("\n")
    assert lines[1] == r"· \*굵게\* \_기울\_ \~취소\~ \`코드\` \> 인용 \[x\](y)"
    assert lines[2] == r"· \|\|가림\|\| \<@1\> a\\b"
    assert lines[3] == r"새 소식 없음 · A\_B\*"



def test_compose_keeps_mentions_inert_via_payload_only():
    sent = []
    notify.send(lambda m, u, p, t: (sent.append((m, p)) or (200, {})), URL, notify.compose(_view([_it("@everyone @here 긴급")])))
    (m, payload), = sent
    assert payload["allowed_mentions"] == {"parse": []} and payload["flags"] == notify.SUPPRESS_EMBEDS and set(payload) == {"content", "allowed_mentions", "flags"}
    assert "@everyone" in payload["content"]   # 글자는 그대로 보이고 알림만 울리지 않는다


def test_compose_degraded_long_titles_and_no_items():
    v = _view([_it("가" * 60, "watch")], status="ready_degraded")
    lines = notify.compose(v).split("\n")
    assert lines[0].endswith(" · 요약 없음")
    assert lines[1] == "· " + "가" * 39 + "…"
    assert notify.compose(_view([])) is None


def test_compose_fits_one_phone_screen():
    items = [_it(f"관심 소식 {i}", "watch") for i in range(23)]
    quiet = ["가", "나", "다", "라", "마", "바", "사"]
    lines = notify.compose(_view(items, quiet=quiet)).split("\n")
    assert len(lines) == notify.MAX_LINES
    assert lines[-1] == f"외 {23 - 12}건"
    assert lines[-2] == "새 소식 없음 · 가, 나, 다, 라, 마 외 2"
    assert lines[1:4] == ["· 관심 소식 0", "· 관심 소식 1", "· 관심 소식 2"]
    exact = notify.compose(_view([_it(f"t{i}") for i in range(14)])).split("\n")
    assert len(exact) == 15 and not exact[-1].startswith("외")


def test_fit_caps_content_at_2000_chars():
    assert notify.fit("a" * 2000) == "a" * 2000
    long_lines = "\n".join(["가" * 300] * 10)
    out = notify.fit(long_lines)
    assert len(out) <= 2000 and out.count("\n") == 5            # 뒤 줄부터 덜어낸다
    one = notify.fit("나" * 5000)
    assert len(one) == 2000 and one.endswith("…")
    esc = notify.fit("다" * 1998 + "\\\\\\")                      # 자르는 자리에 역슬래시가 홀로 남지 않게
    assert len(esc) <= 2000 and not esc[:-1].endswith("\\")
    # 마크다운 글자로 가득한 제목 15줄도 한도 안
    heavy = notify.compose(_view([_it("*" * 60 + "가" * 100) for _ in range(30)]))
    assert len(heavy) <= notify.MAX_CHARS


@pytest.mark.parametrize("host", ["discord.com", "discordapp.com", "ptb.discord.com", "canary.discord.com", "ptb.discordapp.com", "canary.discordapp.com"])
def test_clean_url_accepts_the_discord_forms(host):
    u = f"https://{host}/api/webhooks/123456789012345678/{TOK}"
    assert notify.clean_url(f"  {u}\n") == u


@pytest.mark.parametrize("bad", [
    "", "abc", None, 12,
    f"http://discord.com/api/webhooks/123456789012345678/{TOK}",               # http
    f"https://evil.example/api/webhooks/123456789012345678/{TOK}",             # 다른 호스트
    f"https://discord.com.evil.example/api/webhooks/123456789012345678/{TOK}",
    f"https://evil.example/https://discord.com/api/webhooks/123456789012345678/{TOK}",
    f"https://discord.com@evil.example/api/webhooks/123456789012345678/{TOK}",
    f"https://discord.com:8443/api/webhooks/123456789012345678/{TOK}",         # 포트
    f"https://evildiscord.com/api/webhooks/123456789012345678/{TOK}",
    f"https://www.discord.com/api/webhooks/123456789012345678/{TOK}",          # 허용하지 않은 하위 도메인
    f"https://discord.com/api/webhooks/123456789012345678/{TOK}/slack",        # 다른 경로
    f"https://discord.com/api/webhooks/123456789012345678/{TOK}/",
    f"https://discord.com/api/webhooks/123456789012345678/{TOK}?thread_id=1",  # 쿼리
    f"https://discord.com/api/webhooks/123456789012345678/{TOK}#x",
    f"https://discord.com/api/v10/webhooks/123456789012345678/{TOK}",
    f"https://discord.com/api/webhooks/abc/{TOK}",                             # 숫자 id 아님
    f"https://discord.com/api/webhooks/123456789012345678/short",
    f"https://discord.com/api/webhooks/123456789012345678/{TOK}\nhttps://evil.example",
    f"https://discord.com/api/webhooks/123456789012345678/{TOK} x",
    f"https://DISCORD.com/api/webhooks/123456789012345678/{TOK}",
    "https://discord.com/channels/1/2",
    "file:///etc/passwd", "ftp://discord.com/api/webhooks/123456789012345678/" + TOK,
])
def test_clean_url_rejects_everything_else(bad):
    with pytest.raises(notify.HookError) as e:
        notify.clean_url(bad)
    assert e.value.message == "웹훅 주소 형식 오류" and TOK not in str(e.value)


def test_transport_and_call_never_open_a_bad_address(monkeypatch):
    """검사를 건너뛰고 전송기를 바로 불러도, call 을 거쳐도 연결 지점(_open)까지 가지 않는다."""
    def boom(*a, **k):
        raise AssertionError("연결하면 안 된다")
    monkeypatch.setattr(notify, "_open", boom)
    for bad in ("http://discord.com/api/webhooks/123456789012345678/" + TOK, "https://evil.example/x", "https://169.254.169.254/latest/meta-data"):
        with pytest.raises(notify.HookError):
            notify.http_transport("POST", bad, {"content": "x"}, 1.0)
        with pytest.raises(notify.HookError):
            notify.send(notify.http_transport, bad, "x")
        with pytest.raises(notify.HookError):
            notify.get_hook(notify.http_transport, bad)


def test_redirects_are_not_followed():
    """실제 연결 객체(_opener)가 3xx 를 따라가지 않고 HTTPError 로 올린다(로컬 서버, 인터넷 아님)."""
    hits = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            if self.path == "/start":
                self.send_response(302)
                self.send_header("Location", "/elsewhere")
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"{}")

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with pytest.raises(urllib.error.HTTPError) as e:
            notify._opener().open(urllib.request.Request(f"http://127.0.0.1:{srv.server_port}/start"), timeout=5)
        assert e.value.code == 302
        e.value.close()
    finally:
        srv.shutdown()
        srv.server_close()
    assert hits == ["/start"]
    # 전송기는 3xx 를 상태값으로 돌려주고, call 은 그것을 거절 문구로 바꾼다
    assert notify.explain(302, {}).message == "웹훅 응답 거절"


class Seq:
    """정해 둔 응답을 차례로 돌려주는 transport(예외면 올린다)."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.n = 0

    def __call__(self, method, url, payload, timeout):
        self.n += 1
        assert timeout == notify.TIMEOUT and url == URL
        a = self.answers.pop(0)
        if isinstance(a, BaseException):
            raise a
        return a


LIMIT = (429, {"message": "You are being rate limited.", "retry_after": 0.75, "global": False})
OK = (200, {"id": "1"})


def test_call_429_waits_retry_after_seconds_then_once_more():
    waits = []
    t = Seq(LIMIT, OK)
    assert notify.send(t, URL, "x", sleep=waits.append) == {"id": "1"}
    assert waits == [0.75] and t.n == 2
    waits.clear()
    with pytest.raises(notify.HookError) as e:
        notify.send(Seq(LIMIT, LIMIT), URL, "x", sleep=waits.append)
    assert e.value.message == "요청 제한 · 0.75초 뒤" and e.value.status == 429 and waits == [0.75]
    waits.clear()
    with pytest.raises(notify.HookError):
        notify.send(Seq(LIMIT), URL, "x", sleep=waits.append, max_wait=0.5)
    assert waits == []


def test_call_retries_network_and_server_errors_once():
    waits = []
    assert notify.send(Seq(urllib.error.URLError(OSError(11001, "getaddrinfo failed")), OK), URL, "x", sleep=waits.append)
    assert notify.send(Seq((502, {}), OK), URL, "x", sleep=waits.append)
    with pytest.raises(notify.HookError) as e:
        notify.send(Seq(TimeoutError("timed out"), TimeoutError("timed out")), URL, "x", sleep=waits.append)
    assert e.value.message == "연결 실패 · 인터넷 연결 확인" and e.value.status == 503 and e.value.__cause__ is None
    assert waits == [1.0, 1.0, 1.0]


@pytest.mark.parametrize("status,body,msg", [
    (401, {"message": "Invalid Webhook Token", "code": 50027}, "웹훅 없음"),
    (404, {"message": "Unknown Webhook", "code": 10015}, "웹훅 없음"),
    (302, {}, "웹훅 응답 거절"),
    (400, {"message": "Cannot send an empty message"}, "요청 거절 · 400"),
    (403, {"message": "Missing Permissions"}, "요청 거절 · 403"),
])
def test_call_errors_are_phrases_without_retry(status, body, msg):
    t = Seq((status, body))
    with pytest.raises(notify.HookError) as e:
        notify.get_hook(t, URL, sleep=lambda s: pytest.fail("다시 하지 않는다"))
    assert e.value.message == msg and t.n == 1 and TOK not in str(e.value)


def test_http_transport_request_shapes(monkeypatch):
    """실제 연결 없이 _open 을 바꿔 요청 모양만 본다: GET 은 그대로(본문 없음), POST 는 ?wait=true 와 JSON."""
    seen = []

    class Resp(io.BytesIO):
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_open(req, timeout):
        seen.append(dict(url=req.full_url, method=req.get_method(), body=json.loads(req.data) if req.data else None, timeout=timeout,
                         ctype=req.get_header("Content-type")))
        return Resp(json.dumps({"id": "9", "name": "내 웹훅", "channel_id": "5", "guild_id": "6", "token": TOK}).encode())
    monkeypatch.setattr(notify, "_open", fake_open)
    info = notify.get_hook(notify.http_transport, URL)
    assert info == {"name": "내 웹훅", "channel_id": "5", "guild_id": "6"} and TOK not in json.dumps(info)   # 응답의 token 은 버린다
    assert seen[0] == dict(url=URL, method="GET", body=None, timeout=notify.TIMEOUT, ctype=None)
    notify.send(notify.http_transport, URL, "제목 한 줄")
    assert seen[1] == dict(url=URL + "?wait=true", method="POST", timeout=notify.TIMEOUT, ctype="application/json",
                           body={"content": "제목 한 줄", "allowed_mentions": {"parse": []}, "flags": 4})

    def http_error(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, io.BytesIO(b'{"message":"Unknown Webhook","code":10015}'))
    monkeypatch.setattr(notify, "_open", http_error)
    with pytest.raises(notify.HookError) as e:
        notify.get_hook(notify.http_transport, URL)
    assert e.value.message == "웹훅 없음"


def test_fake_discord_modes(tmp_path):
    rec = tmp_path / "fake-discord.jsonl"
    d = testing.FakeDiscord(str(rec))
    info = notify.get_hook(d, URL)
    assert info["name"] == "PFA 시험 웹훅" and info["channel_id"] and "token" not in info
    with pytest.raises(notify.HookError, match="웹훅 없음"):
        notify.get_hook(d, URL404)
    waits = []
    notify.send(d, URL429, "제한 뒤", sleep=waits.append)
    assert waits == [0.5]
    notify.send(d, URL, "@everyone 보통")
    rows = [json.loads(x) for x in rec.read_text(encoding="utf-8").splitlines()]
    assert [r["content"] for r in rows] == ["제한 뒤", "@everyone 보통"] and rows[0]["allowed_mentions"] == {"parse": []}
    assert TOK not in rec.read_text(encoding="utf-8") and "discord.com" not in rec.read_text(encoding="utf-8")
