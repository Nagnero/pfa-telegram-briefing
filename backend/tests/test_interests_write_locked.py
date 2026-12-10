"""R4 서버 시험: 관심을 바꾼 직후 항목 수를 바꾸면 항목 수가 가끔 저장되지 않던 것.

원인: interests.yaml 은 임시 파일을 쓴 뒤 os.replace 로 바꿔 넣는다. Windows 는 그 순간 다른 쪽이 파일을 열고 있으면
(같은 코어의 다른 스레드가 load_interests 로 읽는 중, 백신 검사, E2E 의 읽기 등) 바꾸기를 PermissionError 로 거절한다.
그러면 POST /api/interests 가 실패하고 화면은 저장된 값으로 되돌린다(desktop/renderer/src/settings-save.test.tsx 의 마지막 순서).
키링·텔레그램·AI 는 쓰지 않는다(임시 폴더의 interests.yaml 만).
"""
from __future__ import annotations

import importlib
import os
import sys
import threading
import time
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture()
def srv(tmp_path, monkeypatch):
    for k, v in {"PFA_KEYRING_SERVICE": "PFA-verify-pfa-app-test", "PFA_DATA_DIR": str(tmp_path / "data"),
                 "PFA_INTERESTS_PATH": str(tmp_path / "interests.yaml"), "PFA_NO_BROWSER": "1",
                 "PFA_TICK_SECONDS": "3600"}.items():
        monkeypatch.setenv(k, v)
    sys.path.insert(0, str(BACKEND))
    import server as s
    s = importlib.reload(s)
    monkeypatch.setattr(s, "load_keys", lambda: None)
    from fastapi.testclient import TestClient
    return s, TestClient(s.app)  # lifespan(수집 루프)은 띄우지 않는다


def hold_open(path: Path, seconds: float) -> threading.Thread:
    """다른 스레드가 파일을 읽는 중인 것처럼 seconds 동안 열어 둔다(파이썬 open 은 지우기 공유를 주지 않는다)."""
    opened = threading.Event()

    def run() -> None:
        with open(path, encoding="utf-8") as fh:
            fh.read()
            opened.set()
            time.sleep(seconds)

    t = threading.Thread(target=run, daemon=True)
    t.start()
    assert opened.wait(5)
    return t


BASE = {"macro": ["미국 금리"], "sectors": ["반도체"], "stocks": ["삼성전자", "SK하이닉스"], "briefing_items": 10}


@pytest.mark.skipif(os.name != "nt", reason="열린 파일을 바꿔 넣지 못하는 것은 Windows 동작")
def test_items_saved_while_file_is_being_read(srv):
    s, c = srv
    first = c.post("/api/interests", json=BASE)  # 관심(매크로) 저장
    assert first.status_code == 200, first.text
    after_macro = first.json()["interests"]
    assert after_macro["macro"][0] == "미국 기준금리"
    t = hold_open(s.INTERESTS_FILE, 0.3)  # 바로 이어 항목 수를 바꾸는 순간 누군가 파일을 읽고 있다
    r = c.post("/api/interests", json={**after_macro, "briefing_items": 12})
    t.join()
    assert r.status_code == 200, r.text
    assert r.json()["interests"]["briefing_items"] == 12
    assert c.get("/api/interests").json()["briefing_items"] == 12
    assert "briefing_items: 12" in s.INTERESTS_FILE.read_text(encoding="utf-8")
    assert not s.INTERESTS_FILE.with_suffix(".yaml.tmp").exists()


@pytest.mark.skipif(os.name != "nt", reason="열린 파일을 바꿔 넣지 못하는 것은 Windows 동작")
def test_replace_gives_up_with_error_when_file_stays_locked(srv, monkeypatch):
    s, c = srv
    assert c.post("/api/interests", json=BASE).status_code == 200
    monkeypatch.setattr(s, "REPLACE_WAIT_SECONDS", 0.2)
    t = hold_open(s.INTERESTS_FILE, 1.0)
    r = c.post("/api/interests", json={**BASE, "briefing_items": 12})
    t.join()
    assert r.status_code >= 400  # 끝내 못 바꾸면 조용히 성공한 척하지 않는다(화면이 그 줄에 오류)
    assert c.get("/api/interests").json()["briefing_items"] == 10
