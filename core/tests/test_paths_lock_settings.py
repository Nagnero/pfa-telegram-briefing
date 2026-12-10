"""M0-A: 경로·잠금·읽기 전용 열기·설정 함수가 core 로 나온 것을 확인한다. 모두 임시 폴더에서만 돈다(실제 데이터·텔레그램·AI 는 쓰지 않는다)."""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE))
from pfa import fsutil, lock, paths, settings  # noqa: E402
from pfa.store import BUSY_TIMEOUT_MS, SCHEMA_VERSION, Store, StoreNotReady  # noqa: E402


def make_db(tmp_path: Path) -> Path:
    p = tmp_path / "pfa.db"
    Store(p).close()
    return p


def add_item(st: Store, entity_id: int | None = None) -> int:
    rid = st.x("INSERT INTO runs(trigger, status) VALUES('manual', 'ready')")
    return st.x("INSERT INTO briefing_items(run_id, rank, section, title, confidence, kind, entity_id) "
                "VALUES(?, 1, 'watch', '제목', 'single', 'llm', ?)", (rid, entity_id))


def py(code: str, *args: str, timeout: float = 60) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {str(CORE)!r})\n" + code, *args],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


# ───────────── 경로 ─────────────
def test_paths_env_and_default(tmp_path):
    p = paths.resolve(env={"PFA_DATA_DIR": str(tmp_path / "d")})
    assert p.data_dir == tmp_path / "d" and p.db == tmp_path / "d" / "pfa.db"
    assert p.interests == tmp_path / "d" / "interests.yaml" and p.lock == tmp_path / "d" / "core.lock"
    assert p.session_file == tmp_path / "d" / "telegram.session" and p.session_base == tmp_path / "d" / "telegram"
    q = paths.resolve(env={"PFA_DATA_DIR": str(tmp_path / "d"), "PFA_INTERESTS_PATH": str(tmp_path / "i.yaml")})
    assert q.interests == tmp_path / "i.yaml"
    d = paths.resolve(env={"LOCALAPPDATA": str(tmp_path / "L")})
    assert d.data_dir == tmp_path / "L" / "PFA"


# ───────────── 읽기 전용 열기 ─────────────
def test_readonly_rejects_writes(tmp_path):
    p = make_db(tmp_path)
    ro = Store.open_readonly(p)
    try:
        assert ro.version() == SCHEMA_VERSION
        assert ro.q("SELECT COUNT(*) FROM runs")[0][0] == 0
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            ro.x("INSERT INTO runs(trigger, status) VALUES('manual', 'ready')")
        with pytest.raises(sqlite3.OperationalError):
            ro.put("k", 1)
    finally:
        ro.close()


@pytest.mark.parametrize("delta", [-1, 1])
def test_readonly_rejects_other_schema_version(tmp_path, delta):
    p = make_db(tmp_path)
    raw = sqlite3.connect(p)
    raw.execute(f"PRAGMA user_version = {SCHEMA_VERSION + delta}")
    raw.close()
    with pytest.raises(StoreNotReady, match="앱을 한 번 켜"):
        Store.open_readonly(p)
    raw = sqlite3.connect(p)  # 읽기 전용 열기는 버전을 고치지도, 마이그레이션하지도 않는다
    assert raw.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION + delta
    raw.close()


def test_readonly_missing_file_is_not_created(tmp_path):
    with pytest.raises(StoreNotReady, match="앱을 한 번 켜"):
        Store.open_readonly(tmp_path / "none" / "pfa.db")
    assert not (tmp_path / "none").exists()


def test_readonly_reads_while_another_connection_writes(tmp_path):
    p = make_db(tmp_path)
    w = Store(p)
    w.put("before", 1)
    ro = Store.open_readonly(p)
    try:
        with w.tx() as db:  # 쓰기 트랜잭션이 열려 있는 동안에도 읽기는 막히지 않고, 커밋 전 값은 보이지 않는다
            db.execute("INSERT INTO settings(key, value) VALUES('during', '2')")
            assert ro.get("before") == 1
            assert ro.get("during") is None
        assert ro.get("during") == 2  # 커밋 뒤에는 새 값이 읽힌다
    finally:
        ro.close()
        w.close()


def test_busy_timeout_is_explicit(tmp_path):
    st = Store(tmp_path / "pfa.db")
    assert BUSY_TIMEOUT_MS == 5000
    assert st.db.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    st.close()
    ro = Store.open_readonly(tmp_path / "pfa.db")
    assert ro.db.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    ro.close()


# ───────────── 두 프로세스가 동시에 쓸 때 ─────────────
WRITER = """
import sys, time
from pathlib import Path
from pfa.store import Store
db, tag, hold = Path(sys.argv[1]), sys.argv[2], float(sys.argv[3])
st = Store(db)
with st.tx() as c:
    c.execute("INSERT INTO settings(key, value) VALUES(?, '1')", (tag,))
    print("locked", flush=True)
    time.sleep(hold)
print("done", flush=True)
"""


def test_two_processes_write_with_lock_wait(tmp_path):
    p = make_db(tmp_path)
    a = py(WRITER, str(p), "a", "1.5")
    assert a.stdout.readline().strip() == "locked"  # A 가 쓰기 잠금을 쥐고 있는 동안
    b = py(WRITER, str(p), "b", "0")                # B 는 잠금이 풀릴 때까지 기다린 뒤 쓴다(5초 안)
    out_a, err_a = a.communicate(timeout=60)
    out_b, err_b = b.communicate(timeout=60)
    assert a.returncode == 0, err_a
    assert b.returncode == 0, err_b
    ro = Store.open_readonly(p)
    assert ro.get("a") == 1 and ro.get("b") == 1
    ro.close()


# ───────────── 코어 잠금 ─────────────
def test_core_lock_blocks_second_process_until_release(tmp_path):
    f = tmp_path / "sub" / "core.lock"

    class L(lock.CoreLock):
        pass

    assert L.acquire(f) is True and L.held
    probe = ("import sys\nfrom pfa import lock\nclass L(lock.CoreLock): pass\n"
             "print(L.acquire(sys.argv[1]))")
    r = py(probe, str(f))
    assert r.communicate(timeout=60)[0].strip() == "False"
    L.release()
    assert not L.held and L.fh is None
    r = py(probe, str(f))
    assert r.communicate(timeout=60)[0].strip() == "True"


# ───────────── 바꿔치기 쓰기 ─────────────
def test_atomic_write_keeps_original_when_write_fails(tmp_path, monkeypatch):
    f = tmp_path / "interests.yaml"
    f.write_text("원본", encoding="utf-8")
    real = Path.write_text

    def boom(self, *a, **k):
        if self.name.endswith(".tmp"):
            real(self, "반쪽", encoding="utf-8")  # 쓰다 만 임시 파일
            raise OSError("디스크가 가득 참")
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "write_text", boom)
    with pytest.raises(OSError):
        fsutil.atomic_write_text(f, "새 값")
    monkeypatch.undo()
    assert f.read_text(encoding="utf-8") == "원본"
    assert not (tmp_path / "interests.yaml.tmp").exists()


def test_atomic_write_keeps_original_when_replace_fails(tmp_path, monkeypatch):
    f = tmp_path / "x.yaml"
    f.write_text("원본", encoding="utf-8")

    def denied(src, dst):
        raise PermissionError("다른 프로그램이 열고 있음")

    monkeypatch.setattr(os, "replace", denied)
    with pytest.raises(PermissionError):
        fsutil.atomic_write_text(f, "새 값", wait=0.05)
    monkeypatch.undo()
    assert f.read_text(encoding="utf-8") == "원본"
    assert not (tmp_path / "x.yaml.tmp").exists()


def test_replace_waits_for_a_short_lived_denial(tmp_path, monkeypatch):
    f = tmp_path / "x.yaml"
    f.write_text("원본", encoding="utf-8")
    real, n = os.replace, {"n": 0}

    def flaky(src, dst):
        n["n"] += 1
        if n["n"] < 3:
            raise PermissionError("잠깐 열려 있음")
        return real(src, dst)

    monkeypatch.setattr(os, "replace", flaky)
    fsutil.atomic_write_text(f, "새 값", wait=2.0)
    assert f.read_text(encoding="utf-8") == "새 값" and n["n"] == 3


# ───────────── 설정 함수 ─────────────
def test_interests_roundtrip_and_validation(tmp_path):
    f = tmp_path / "interests.yaml"
    assert settings.load_interests(f) == {"macro": [], "sectors": [], "stocks": [], "briefing_items": 10}
    st = Store(tmp_path / "pfa.db")
    clean = settings.save_interests(f, {"stocks": "삼전, 삼전,SK하이닉스", "holdings": ["삼성전자"], "sectors": ["이차전지"],
                                        "macro": [], "briefing_items": "12"}, st)
    assert clean["stocks"] == ["삼성전자", "SK하이닉스"] and clean["sectors"] == ["2차전지"] and clean["briefing_items"] == 12
    assert settings.load_interests(f) == clean
    assert f.read_text(encoding="utf-8").startswith("# PFA 관심 지도")
    assert {r["name"] for r in st.q("SELECT name FROM entities WHERE active = 1")} >= {"삼성전자", "SK하이닉스", "2차전지"}
    assert not (tmp_path / "interests.yaml.tmp").exists()
    for bad, status, msg in [({"stocks": 5}, 400, "관심 종목 칸의 형식"), ({"stocks": ["가" * 61]}, 400, "너무 깁니다"),
                             ({"stocks": [str(i) for i in range(101)]}, 400, "너무 많습니다"),
                             ({"briefing_items": "열"}, 400, "숫자로"), ({"briefing_items": 2}, 400, "항목 수는 3–30")]:
        with pytest.raises(settings.SettingsError, match=msg) as e:
            settings.clean_interests(bad)
        assert e.value.status == status
    st.close()


def test_migrate_interest_values_makes_bak_once(tmp_path):
    f = tmp_path / "interests.yaml"
    f.write_text("sectors: [이차전지]\nstocks: [삼전]\n", encoding="utf-8")
    assert settings.migrate_interest_values(f) is True
    assert (tmp_path / "interests.yaml.bak").read_text(encoding="utf-8").startswith("sectors: [이차전지]")
    assert settings.load_interests(f)["sectors"] == ["2차전지"]
    assert settings.migrate_interest_values(f) is False
    assert settings.migrate_interest_values(tmp_path / "없음.yaml") is False


def test_brief_settings(tmp_path):
    st = Store(tmp_path / "pfa.db")
    assert settings.read_brief_settings(st) == {"time": "07:00", "skip_closed": True}
    settings.save_brief_settings(st, {"time": " 08:30 ", "skip_closed": False})
    assert settings.read_brief_settings(st) == {"time": "08:30", "skip_closed": False}
    settings.save_brief_settings(st, {})  # 보낸 것만 바꾼다
    assert settings.read_brief_settings(st) == {"time": "08:30", "skip_closed": False}
    with pytest.raises(settings.SettingsError, match="시각 형식") as e:
        settings.save_brief_settings(st, {"time": "25:00"})
    assert e.value.status == 400
    with pytest.raises(settings.SettingsError, match="형식이 올바르지 않습니다"):
        settings.save_brief_settings(st, {"skip_closed": "yes"})
    assert settings.read_brief_settings(st)["time"] == "08:30"
    st.close()


def test_select_channels_only_known(tmp_path):
    st = Store(tmp_path / "pfa.db")
    st.set_selected([{"id": 1, "title": "가", "username": "a"}, {"id": 2, "title": "나", "username": "b"}])
    st.set_selected([{"id": 1, "title": "가", "username": "a"}])  # 2 는 뺀 채널(행은 남음)
    assert settings.parse_channel_ids({"ids": ["2", 1, 1, "-5"]}) == [2, 1, -5]
    with pytest.raises(settings.SettingsError, match="채널 목록 형식"):
        settings.parse_channel_ids({"ids": ["a"]})
    added = settings.select_channels(st, [1, 2])
    assert added == [2] and [c["id"] for c in st.selected_channels()] == [1, 2]
    with pytest.raises(settings.SettingsError, match="구독 목록에 없는") as e:
        settings.select_channels(st, [1, 99])
    assert e.value.status == 400 and [c["id"] for c in st.selected_channels()] == [1, 2]  # 거절하면 아무것도 바꾸지 않는다
    assert settings.select_channels(st, [7], known={7: {"id": 7, "title": "새", "username": None}}) == [7]
    st.close()


def test_feedback_and_unmute(tmp_path):
    st = Store(tmp_path / "pfa.db")
    eid = st.x("INSERT INTO entities(kind, name, level) VALUES('stock', '삼성전자', 'watch')")
    item = add_item(st, eid)
    settings.record_feedback(st, {"item_id": item, "value": "irrelevant", "reason": "entity"})
    settings.record_feedback(st, {"item_id": str(item), "value": "more", "reason": "entity"})
    rows = st.q("SELECT value, reason, kind FROM feedback ORDER BY id")
    assert [tuple(r) for r in rows] == [("irrelevant", "entity", "rate"), ("more", None, "more")]
    for bad, status, msg in [({"item_id": item, "value": "bad"}, 400, "평가 형식"), ({"item_id": item, "value": "useful", "reason": "x"}, 400, "평가 형식"),
                             ({"value": "useful"}, 400, "평가할 항목"), ({"item_id": 9999, "value": "useful"}, 404, "항목이 없습니다")]:
        with pytest.raises(settings.SettingsError, match=msg) as e:
            settings.record_feedback(st, bad)
        assert e.value.status == status
    settings.unmute_one(st, eid)
    last = st.one("SELECT value, kind FROM feedback ORDER BY id DESC LIMIT 1")
    assert (last["value"], last["kind"]) == ("none", "rate")
    assert settings.list_muted(st) == []
    settings.unmute_all(st)
    st.close()


def test_settings_work_with_readonly_store_for_reads(tmp_path):
    p = tmp_path / "pfa.db"
    st = Store(p)
    settings.save_brief_settings(st, {"time": "09:15"})
    st.close()
    ro = Store.open_readonly(p)
    assert settings.read_brief_settings(ro)["time"] == "09:15"
    assert settings.list_muted(ro) == []
    with pytest.raises(sqlite3.OperationalError):
        settings.save_brief_settings(ro, {"time": "10:00"})
    ro.close()
