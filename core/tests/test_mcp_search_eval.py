"""M3 검색 회귀: 꾸민 표본 평가(core/eval/search_eval.py --sample)의 질문을 search_posts 로 돌려 같은 순위가 나오는지.
검색 평가는 chat.gather 의 순위를 정답표와 비교한다. 서버의 search_posts 가 같은 길(chat.gather)을 쓰므로 글 번호 순서가 같아야 한다.
'오늘·어제' 질문(now 가 있는 문항)은 평가와 같이 그 시각까지 저장된 글만 남긴 사본에서, 서버 시계를 그 시각으로 두고 묻는다."""
from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mcp_support as M  # noqa: E402
from eval import search_eval  # noqa: E402
from pfa import settings  # noqa: E402


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("PFA_INTERESTS_PATH", raising=False)
    monkeypatch.delenv("PFA_DATA_DIR", raising=False)


def _dump(st, path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    dst = sqlite3.connect(str(path / "pfa.db"))
    st.db.backup(dst)
    dst.close()
    settings.write_interests(path / "interests.yaml", settings.clean_interests(M.CORPUS["interests"]))
    return path


def compare(tmp_path: Path) -> dict:
    """평가의 같은 문항을 서버로 묻고 순위를 견준다. → {n, same, rows: [(질문, 평가 순위, 서버 순위)]}"""
    full = search_eval.build_sample(M.CORPUS)
    ids = {r["body"]: r["id"] for r in full.q("SELECT id, body FROM messages")}
    by_key = {m["key"]: ids[m["body"]] for m in M.CORPUS["messages"] if m.get("key")}
    cases = search_eval.load_cases(Path(search_eval.HERE) / "sample_cases.json")
    dirs = {None: _dump(full, tmp_path / "full")}
    rows = []
    for i, c in enumerate(cases):
        now = datetime.fromisoformat(c["now"]).astimezone(timezone.utc) if c.get("now") else None
        if c.get("now") not in dirs:
            dirs[c["now"]] = _dump(search_eval.snapshot(full, now), tmp_path / f"snap{len(dirs)}")
        db = full if now is None else None
        # 평가가 쓴 순위(사본의 저장소에서 chat.gather)
        ref_store = full if now is None else search_eval.snapshot(full, now)
        want = search_eval.ranked(ref_store, c["q"], "gather", now)
        s = M.Session(dirs[c["now"]], now=now) if now else M.Session(dirs[None])
        got = [int(p["id"][1:]) for p in s.ok("search_posts", query=c["q"], limit=10)["posts"]]
        rows.append((c["q"], want, got))
    return {"n": len(rows), "same": sum(1 for _, a, b in rows if a == b), "rows": rows}


def test_search_posts_ranks_like_the_eval(tmp_path):
    r = compare(tmp_path)
    assert r["n"] == 17
    diff = [x for x in r["rows"] if x[1] != x[2]]
    assert not diff, diff
    print(f"\n[search regression] same ranking: {r['same']}/{r['n']}")


def test_eval_summary_unchanged_through_server_path(tmp_path):
    """평가 요약(recall·MRR)을 서버가 낸 순위로 다시 계산해도 같다."""
    res = search_eval.sample("gather")
    st = res.pop("store")
    base = res["summary"]
    ids = {r["body"]: r["id"] for r in st.q("SELECT id, body FROM messages")}
    by_key = {m["key"]: ids[m["body"]] for m in M.CORPUS["messages"] if m.get("key")}
    cases = [{**c, "gold": [by_key[k] for k in c["gold"]], "bad": [by_key[k] for k in c.get("bad", [])]}
             for c in search_eval.load_cases(Path(search_eval.HERE) / "sample_cases.json")]
    r = compare(tmp_path)
    got = {q: g for q, _, g in r["rows"]}
    k5, k10, rr, bad5 = [], [], [], 0
    for c in cases:
        cl = search_eval.clusters_of(st, got[c["q"]])
        seq = []
        for i in got[c["q"]]:
            if cl[i] not in seq:
                seq.append(cl[i])
        want = set(search_eval.clusters_of(st, list(c["gold"])).values())
        k5.append(len(want & set(seq[:5])) / min(5, len(want)))
        k10.append(len(want & set(seq[:10])) / min(10, len(want)))
        first = next((n for n, x in enumerate(seq, 1) if x in want), None)
        rr.append(1.0 / first if first else 0.0)
        bad5 += len(set(search_eval.clusters_of(st, list(c.get("bad") or [])).values()) & set(seq[:5]))
    n = len(cases)
    assert round(sum(k5) / n, 3) == base["recall@5"] and round(sum(k10) / n, 3) == base["recall@10"]
    assert round(sum(rr) / n, 3) == base["mrr"] and bad5 == base["bad@5"]
