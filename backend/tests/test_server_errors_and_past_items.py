"""G-UI 서버 시험: 파일 오류를 연결 오류로 말하던 것, 이전 소식(지난 브리핑 항목)의 브리핑 번호.

- 저장 파일(interests.yaml 등)이 잠겨 바꿔 넣기가 PermissionError 로 실패하면 화면에 '텔레그램 연결 실패 · 인터넷 연결 확인'이 나왔다.
  OSError 를 모두 연결 오류로 본 classify 탓이다. 파일 오류는 '파일 잠김 · interests.yaml' 처럼 무슨 일 · 어느 파일로.
- 이전 소식 중 지난 브리핑 항목(kind 'item')은 코어가 run_id 를 비워 둔다. 서버가 채워 화면이 '브리핑 열기'로 그 브리핑을 연다.
키링·텔레그램·AI 는 쓰지 않는다.
"""
from __future__ import annotations

import errno
import importlib
import os
import socket
import sqlite3
import sys
from pathlib import Path

import pytest

from test_interests_write_locked import BASE, hold_open, srv  # noqa: F401  (fixture)

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
NET = "텔레그램 연결 실패 · 인터넷 연결 확인"


@pytest.fixture()
def S(monkeypatch, tmp_path):
    monkeypatch.setenv("PFA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PFA_KEYRING_SERVICE", "PFA-verify-pfa-app-test")
    import server as s
    return importlib.reload(s)


def test_file_errors_are_not_network_errors(S):
    # os.replace(tmp, dst) 가 잠긴 dst 에 막힘: 바꿔 넣을 대상(filename2) 이름을 말한다
    locked = PermissionError(errno.EACCES, "Access is denied", "interests.yaml.tmp", None, "interests.yaml")
    assert S.classify(locked) == (423, "파일 잠김 · interests.yaml")
    assert S.classify(PermissionError(errno.EACCES, "denied", str(Path("C:/x/llm.json"))))[1] == "파일 잠김 · llm.json"
    assert S.classify(PermissionError(errno.EACCES, "denied"))[1] == "파일 잠김"
    assert S.classify(FileNotFoundError(errno.ENOENT, "no", "a/b/session.session"))[1] == "파일 없음 · session.session"
    assert S.classify(OSError(errno.ENOSPC, "No space left on device", "pfa.db"))[1] == "디스크 공간 부족 · pfa.db"
    assert S.classify(OSError(errno.EIO, "I/O error", "pfa.db"))[1] == "파일 오류 · pfa.db"
    assert S.classify(sqlite3.OperationalError("database is locked")) == (503, "저장소 잠김 · pfa.db")
    assert S.classify(sqlite3.OperationalError("disk I/O error"))[1] == "저장소 오류 · pfa.db"


def test_network_errors_still_say_network(S):
    for e in (ConnectionError("x"), ConnectionResetError(errno.ECONNRESET, "reset"), TimeoutError(), socket.gaierror(11001, "getaddrinfo failed"),
              OSError("Connection to Telegram failed 5 time(s)"), OSError(errno.ENETUNREACH, "Network is unreachable"), OSError(10060, "timed out")):
        assert S.classify(e) == (503, NET), repr(e)


@pytest.mark.skipif(os.name != "nt", reason="열린 파일을 바꿔 넣지 못하는 것은 Windows 동작")
def test_locked_interests_file_says_file_locked(srv, monkeypatch):  # noqa: F811
    s, c = srv
    assert c.post("/api/interests", json=BASE).status_code == 200
    monkeypatch.setattr(s, "REPLACE_WAIT_SECONDS", 0.2)
    t = hold_open(s.INTERESTS_FILE, 1.0)
    r = c.post("/api/interests", json={**BASE, "briefing_items": 12})
    t.join()
    assert r.status_code == 423
    assert r.json()["error"] == "파일 잠김 · interests.yaml"


def test_past_item_refs_get_their_run(S, tmp_path):
    from pfa.store import Store
    st = Store(tmp_path / "pfa.db")
    r1 = st.x("INSERT INTO runs(trigger, status, started_at) VALUES('first', 'ready', '2026-12-01T22:00:00+00:00')")
    i1 = st.x("INSERT INTO briefing_items(run_id, rank, section, title, confidence, kind) VALUES(?, 1, 'watch', 't', 'single', 'llm')", (r1,))
    v = {"sections": [{"items": [{"past_refs": [
        {"kind": "item", "id": i1, "run_id": None, "channel": "이전 브리핑", "date": "", "excerpt": "", "link": None},
        {"kind": "message", "id": 5, "channel": "c", "date": "", "excerpt": "", "link": None},
        {"kind": "item", "id": 9999, "run_id": None, "channel": "이전 브리핑", "date": "", "excerpt": "", "link": None},
    ]}]}]}
    S.fill_past_runs(st, v)
    refs = v["sections"][0]["items"][0]["past_refs"]
    assert refs[0]["run_id"] == r1
    assert "run_id" not in refs[1]  # 글은 그대로
    assert refs[2]["run_id"] is None  # 지워진 항목
