"""J: 항목 평가(유용·무관)와 '더 알려줘'를 따로(저장소 v5, feedback.kind), 사이드바 기록 줄의 대표 이름(run_names).

꾸민 저장소로만 시험한다(사용자 데이터 폴더를 열지 않는다).
"""
from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pfa import briefing, store as S, testing  # noqa: E402
from test_core_pipeline import B, NOW, _dup_item, collected  # noqa: E402

# 옛(v4) 저장소의 피드백 기록: 항목마다 누른 차례. 옮긴 뒤 (평가, 물었음)
OLD_FEEDBACK = {
    1: (["useful", "more"], "useful", True),                    # 예전 화면은 '더 알려줘'만 보였다(유용이 사라짐)
    2: (["irrelevant"], "irrelevant", False),
    3: (["more"], None, True),
    4: (["useful", "none"], None, False),
    5: (["more", "useful"], "useful", True),
    6: (["more", "none"], None, False),                        # 바로 앞이 more 인 none 은 더 알려줘를 지운 것
    7: (["irrelevant", "more", "useful", "none"], None, True),  # none 바로 앞은 useful → 평가만 풀림
    8: ([], None, False),
}


def _v4_store(path: Path) -> None:
    db = sqlite3.connect(str(path), isolation_level=None)
    db.execute("PRAGMA journal_mode = WAL")
    for i in range(4):
        db.executescript("BEGIN;\n" + S.MIGRATIONS[i] + f"\nPRAGMA user_version = {i + 1};\nCOMMIT;")
    t0 = datetime(2026, 12, 3, 22, 0, tzinfo=timezone.utc)
    db.execute("BEGIN")
    db.execute("""INSERT INTO runs(id, trigger, window_start, window_end, status, started_at, finished_at)
                  VALUES(1, 'first', ?, ?, 'ready', ?, ?)""", (S.now_iso(t0 - timedelta(hours=24)),) + (S.now_iso(t0),) * 3)
    n = 0
    for iid, (vals, _, _) in OLD_FEEDBACK.items():
        db.execute("""INSERT INTO briefing_items(id, run_id, rank, section, focus, title, confidence, kind)
                      VALUES(?, 1, ?, 'watch', ?, ?, 'single', 'llm')""", (iid, iid, f"종목{iid}", f"제목 {iid}"))
        for v in vals:
            n += 1
            db.execute("INSERT INTO feedback(item_id, value, reason, created_at) VALUES(?, ?, NULL, ?)",
                       (iid, v, S.now_iso(t0 + timedelta(minutes=n))))
    db.execute("COMMIT")
    db.close()


def test_v5_migration_keeps_old_feedback_and_splits_rating_from_more(tmp_path):
    path = tmp_path / "pfa.db"
    _v4_store(path)
    before = sqlite3.connect(str(path)).execute("SELECT id, item_id, value, reason, created_at FROM feedback ORDER BY id").fetchall()
    st = S.Store(path)
    assert st.version() == S.SCHEMA_VERSION == 7
    # 백업은 옮기기 전 그대로(v4, kind 열 없음, 같은 줄)
    bak = sqlite3.connect(str(tmp_path / "pfa.v4.bak"))
    assert bak.execute("PRAGMA user_version").fetchone()[0] == 4
    assert "kind" not in {r[1] for r in bak.execute("PRAGMA table_info(feedback)")}
    assert bak.execute("SELECT id, item_id, value, reason, created_at FROM feedback ORDER BY id").fetchall() == before
    bak.close()
    # 기록 줄은 하나도 바뀌거나 빠지지 않고 갈래만 붙는다
    after = [tuple(r) for r in st.q("SELECT id, item_id, value, reason, created_at FROM feedback ORDER BY id")]
    assert after == [tuple(r) for r in before]
    kinds = {(r["item_id"], r["value"], r["kind"]) for r in st.q("SELECT item_id, value, kind FROM feedback")}
    assert (6, "none", "more") in kinds and (7, "none", "rate") in kinds and (4, "none", "rate") in kinds
    assert all(k == "more" for _, v, k in kinds if v == "more")
    for iid, (_, rate, more) in OLD_FEEDBACK.items():
        fb, asked = briefing.item_feedback(st, iid)
        assert ((fb or {}).get("value"), asked) == (rate, more), iid
    v = briefing.briefing_view(st, 1)
    it1 = v["sections"][0]["items"][0]
    assert it1["feedback"] == {"value": "useful", "reason": None} and it1["more"] is True
    st.close()
    st = S.Store(path)  # 다시 열어도 옮기기가 다시 돌지 않는다
    assert st.version() == S.SCHEMA_VERSION and st.one("SELECT COUNT(*) FROM feedback")[0] == len(before)
    st.close()


def test_v5_migration_failure_rolls_back(tmp_path, monkeypatch):
    path = tmp_path / "pfa.db"
    _v4_store(path)
    orig = list(S.MIGRATIONS)
    monkeypatch.setattr(S, "MIGRATIONS", [*orig[:4], S.V5 + "\nSELECT no_such_function();"])
    with pytest.raises(sqlite3.Error):
        S.Store(path)
    db = sqlite3.connect(str(path))
    assert db.execute("PRAGMA user_version").fetchone()[0] == 4
    assert "kind" not in {r[1] for r in db.execute("PRAGMA table_info(feedback)")}
    db.close()
    monkeypatch.setattr(S, "MIGRATIONS", orig)
    assert S.Store(path).version() == S.SCHEMA_VERSION


def _fb(st, item_id, value, t, kind=None):
    st.x("INSERT INTO feedback(item_id, value, reason, created_at, kind) VALUES(?, ?, NULL, ?, ?)",
         (item_id, value, S.now_iso(t), kind or ("more" if value == "more" else "rate")))


def test_mute_rule_with_rating_and_more_apart():
    """무관 누적 숨김은 그대로: 서로 다른 항목 2개의 무관이면 숨김, 뒤에 온 유용·더 알려줘가 누적을 지운다.
    더 알려줘를 눌러도 그 항목의 무관 표시는 남는다(따로이므로)."""
    st, _ = collected()
    r = briefing.run_briefing(st, testing.FakeLLM(), B, trigger="first", slot=None, now=NOW)
    v = briefing.briefing_view(st, r.run_id)
    garam = next(i for s in v["sections"] for i in s["items"] if i["focus"] == "가람조선")
    eid = st.one("SELECT id FROM entities WHERE name = '가람조선'")[0]
    a, b, c, d = garam["id"], _dup_item(st, garam["id"]), _dup_item(st, garam["id"]), _dup_item(st, garam["id"])
    t = NOW
    tick = lambda: t + timedelta(seconds=len(st.q("SELECT id FROM feedback")))  # noqa: E731
    _fb(st, a, "irrelevant", tick())
    _fb(st, b, "irrelevant", tick())
    assert eid in briefing.muted(st, NOW)[0]
    # 더 알려줘 → 누적이 지워진다. a 의 평가는 무관 그대로, 물었음
    _fb(st, a, "more", tick())
    assert eid not in briefing.muted(st, NOW)[0]
    assert briefing.item_feedback(st, a) == ({"value": "irrelevant", "reason": None}, True)
    # 그 뒤의 무관 2개는 다시 숨김(같은 항목에 두 번은 한 번)
    _fb(st, c, "irrelevant", tick())
    _fb(st, c, "irrelevant", tick())
    assert eid not in briefing.muted(st, NOW)[0]
    _fb(st, d, "irrelevant", tick())
    assert eid in briefing.muted(st, NOW)[0]
    # 유용도 지운다(평가는 마지막 값: d 는 유용)
    _fb(st, d, "useful", tick())
    assert eid not in briefing.muted(st, NOW)[0]
    assert briefing.item_feedback(st, d) == ({"value": "useful", "reason": None}, False)
    # 무관 → 취소(평가 풀기)는 0번. 더 알려줘는 평가 풀기에 지워지지 않는다
    _fb(st, b, "none", tick())
    _fb(st, b, "more", tick())
    _fb(st, b, "none", tick())
    assert briefing.item_feedback(st, b) == (None, True)
    _fb(st, c, "irrelevant", tick())
    _fb(st, a, "irrelevant", tick())
    assert eid in briefing.muted(st, NOW)[0]
    # 다시 보기(모두)는 그대로
    briefing.unmute_all(st)
    assert eid not in briefing.muted(st, NOW)[0]


def _items(st, run_id, rows):
    for rank, (section, focus, title) in enumerate(rows, start=1):
        st.x("""INSERT INTO briefing_items(run_id, rank, section, focus, title, confidence, kind)
                VALUES(?, ?, ?, ?, ?, 'single', 'llm')""", (run_id, rank, section, focus, title))


def test_run_names_order_fallback_and_list():
    st = S.Store(":memory:")
    t = S.now_iso(NOW)
    for rid in (1, 2, 3, 4, 5):
        st.x("INSERT INTO runs(id, trigger, status, started_at, finished_at) VALUES(?, 'manual', 'ready', ?, ?)", (rid, t, t))
    st.x("INSERT INTO runs(id, trigger, status, started_at) VALUES(6, 'manual', 'skipped', ?)", (t,))
    # 1: 순위가 구역 순서와 어긋난 옛 항목도 관심 종목 → 섹터 → 매크로, 같은 이름은 한 번, 관심 밖은 넣지 않는다
    _items(st, 1, [("watch", "세종바이오", "a"), ("watch", "한빛전자", "b"), ("topic", "대한전력기기", "c"),
                   ("macro", "시장", "d"), ("sector", "반도체", "e"), ("watch", "한빛전자", "f"), ("watch", "SK하이닉스", "g")])
    # 2: 관심 밖뿐 → 초점 이름, 없으면 짧은 제목(낱말 경계)
    _items(st, 2, [("topic", None, "공시 한빛전자 3분기 잠정실적 발표와 향후 전망"), ("topic", "원전", "x")])
    # 3: 항목 없음
    # 4: 섹터·매크로뿐
    _items(st, 4, [("sector", "2차전지", "a"), ("macro", "미국 기준금리", "b"), ("sector", "2차전지", "c")])
    # 5: 초점이 빈 관심 종목 항목뿐(옛 자료) → 제목
    _items(st, 5, [("watch", "", "짧은 제목")])
    runs = {r["id"]: r for r in briefing.run_list(st)}
    assert set(runs) == {1, 2, 3, 4, 5}
    assert runs[1]["names"] == ["세종바이오", "한빛전자", "SK하이닉스", "반도체", "시장"]
    assert runs[2]["names"] == ["공시 한빛전자 3분기 잠정실적…", "원전"]
    assert runs[3]["names"] == [] and runs[3]["items"] == 0
    assert runs[4]["names"] == ["2차전지", "미국 기준금리"]
    assert runs[5]["names"] == ["짧은 제목"]
    # 기존 필드는 그대로
    assert set(runs[1]) >= {"id", "status", "trigger", "created_at", "window_start", "window_end", "items"}


def test_short_title():
    assert briefing.short_title("한빛전자 공급계약") == "한빛전자 공급계약"
    assert briefing.short_title("공시 한빛전자 3분기 잠정실적 발표") == "공시 한빛전자 3분기 잠정실적…"
    assert briefing.short_title("가나다라마바사아자차카타파하가나다라") == "가나다라마바사아자차카타파하가나…"
    assert briefing.short_title("  띄어쓰기   여러  칸 ") == "띄어쓰기 여러 칸"
