"""검색 평가: 질문마다 대화 근거(chat.gather) 또는 검색(search.search) 순위를 손으로 정한 정답 글과 비교한다.

정답표(JSON): {"cases": [{"q": 질문, "type": 종목|섹터|매크로|날짜|별명|숫자, "now": "2026-12-04T21:50:00+09:00"(선택),
                          "gold": [정답 글 id], "bad": [올라오면 안 되는 글 id](선택)}]}
- 맞음은 묶음 단위다. 정답 글과 같은 묶음(재전송·복붙)의 글이 나와도 맞음.
- recall@k = 상위 k 안의 정답 묶음 수 / min(k, 정답 묶음 수). MRR = 첫 정답 순위의 역수(없으면 0). bad@5 = 상위 5 안의 '안 되는 글' 수.
- now 가 있는 문항('오늘·어제' 질문)은 그 시각까지 저장된 글만 남긴 사본에서 묻는다.
- 놓침 분류: 상위 10에 없는 정답 글마다 질문 낱말과 정답 글 형태소가 겹치는지 본다.
  겹침 없음 = 낱말 검색으로는 찾을 수 없다(벡터 검색이 도울 몫). 겹치는데 놓침 = 순위 문제. 잡글·끈 채널 = 걸러짐.

실행: python core/eval/search_eval.py <pfa.db> <cases.json> [--mode gather|search] [--interests interests.yaml] [--show] [--out result.json]
      python core/eval/search_eval.py --sample   (꾸민 글 표본: core/eval/sample_corpus.json + sample_cases.json)
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pfa import chat, collect, search, tagging, testing, text  # noqa: E402
from pfa import store as S  # noqa: E402

HERE = Path(__file__).resolve().parent
KS = (5, 10)
# 질문에서 검색어가 아닌 말(겹침 판정에서 뺀다)
ASK_WORDS = {"뭐", "무엇", "왜", "어떻", "얼마", "언제", "어디", "누구", "알리", "정리", "소식", "내용", "기사", "관련", "이유", "있", "하", "되",
             "말", "어땠", "얼마나", "규모", "결과", "전망", "얘기"}


# ── 저장소 ──
def open_store(path: str | Path, interests: dict | None = None, words: bool = True) -> S.Store:
    """사본으로 연다(원본을 바꾸지 않게 메모리로 복사). words: 관심 종목 이름을 형태소 사전에 넣는다(수집·브리핑 작업 뒤와 같게).
    words=False 는 앱을 막 켜고 작업 전에 대화로 묻는 경우(관심 동기화 전)."""
    src = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    st = S.Store(":memory:")
    src.backup(st.db)
    src.close()
    if words:
        if interests:
            tagging.sync_entities(st, interests)
        text.add_words([e["name"] for e in tagging.active_entities(st)])
    return st


def snapshot(st: S.Store, now: datetime) -> S.Store:
    """now 까지 올라온 글만 남긴 사본('오늘' 질문을 그때 물은 것처럼)."""
    out = S.Store(":memory:")
    st.db.backup(out.db)
    t = S.now_iso(now)
    with out.tx() as db:
        db.execute("DELETE FROM message_entities WHERE message_id IN (SELECT id FROM messages WHERE date > ?)", (t,))
        db.execute("UPDATE clusters SET rep_message_id = NULL WHERE rep_message_id IN (SELECT id FROM messages WHERE date > ?)", (t,))
        db.execute("DELETE FROM messages WHERE date > ?", (t,))
        db.execute("INSERT INTO messages_fts(messages_fts) VALUES('rebuild')")
    return out


def build_sample(corpus: dict) -> S.Store:
    """꾸민 글 표본 → 저장소. 실제 수집과 같은 길(collect.collect: 형태소·이름표·묶음·검색 색인)로 넣는다."""
    st = S.Store(":memory:")
    chans = [testing.FakeChannel(c["id"], c["title"], c.get("username") or f"c{c['id']}") for c in corpus["channels"]]
    tg = testing.FakeTelegram(chans)
    st.set_selected([{"id": c.id, "title": c.title, "username": c.username} for c in chans])
    tagging.sync_entities(st, corpus.get("interests") or {})
    latest = max(datetime.fromisoformat(m["date"]) for m in corpus["messages"])
    for m in corpus["messages"]:
        tg.post(m["channel"], m["body"], datetime.fromisoformat(m["date"]).astimezone(timezone.utc))
    asyncio.run(collect.collect(st, tg, collect.Progress(), now=latest.astimezone(timezone.utc),
                                sleep=lambda *_: asyncio.sleep(0)))
    return st


# ── 묻기 ──
def ranked(st: S.Store, q: str, mode: str, now: datetime | None) -> list[int]:
    if mode == "search":
        sq = chat.WHEN.sub(" ", q).strip() or q
        return [h.message_id for h in search.search(st, sq, limit=chat.MAX_DOCS)]
    return [d["id"] for d in chat.gather(st, 0, q, None, now=now)]


def clusters_of(st: S.Store, ids: list[int]) -> dict[int, int]:
    if not ids:
        return {}
    rows = st.q(f"SELECT id, cluster_id FROM messages WHERE id IN ({','.join('?' * len(ids))})", ids)
    out = {r["id"]: (r["cluster_id"] if r["cluster_id"] is not None else -r["id"]) for r in rows}
    return {i: out.get(i, -i) for i in ids}


def _content_tokens(q: str) -> set[str]:
    """질문의 검색 낱말(검색이 실제로 쓰는 것: 다른 분석·표기 포함, 꼬리말 제외)."""
    split = getattr(search, "query_terms", text.tokens)  # 예전 판(query_terms 없음)과 비교할 때도 돌게
    return {t for t in split(chat.WHEN.sub(" ", q)) if t not in ASK_WORDS}


def why_missed(st: S.Store, q: str, mid: int) -> str:
    """놓친 정답 글의 까닭: 걸러짐(잡글·끈 채널) / 순위(질문 낱말이나 질문 속 종목·섹터 이름표가 글에 있다) /
    낱말 겹침 없음(낱말·이름표로는 닿지 않는다: 뜻으로 찾는 벡터 검색이 도울 몫)."""
    r = st.one("SELECT m.tok, m.junk, c.selected FROM messages m JOIN channels c ON c.id = m.channel_id WHERE m.id = ?", (mid,))
    if r is None:
        return "없음"
    if r["junk"] or not r["selected"]:
        return "걸러짐"
    toks = set((r["tok"] or "").split())
    if _content_tokens(q) & toks:
        return "순위"
    ents = [e["id"] for e in tagging.entities_in(q, tagging.active_entities(st))]
    if ents and st.one(f"SELECT 1 FROM message_entities WHERE message_id = ? AND entity_id IN ({','.join('?' * len(ents))})",
                       (mid, *ents)):
        return "순위"
    return "낱말 겹침 없음"


def run_cases(st: S.Store, cases: list[dict], mode: str = "gather") -> dict:
    rows = []
    snaps: dict[str, S.Store] = {}
    for c in cases:
        now = datetime.fromisoformat(c["now"]).astimezone(timezone.utc) if c.get("now") else None
        db = st
        if now is not None:
            db = snaps.get(c["now"]) or snaps.setdefault(c["now"], snapshot(st, now))
        got = ranked(db, c["q"], mode, now)
        gold_cl = clusters_of(st, list(c["gold"]))
        bad_cl = set(clusters_of(st, list(c.get("bad") or [])).values())
        got_cl = clusters_of(st, got)
        want = set(gold_cl.values())
        seq: list[int] = []
        for i in got:
            if got_cl[i] not in seq:
                seq.append(got_cl[i])
        rec = {k: len(want & set(seq[:k])) / min(k, len(want)) if want else 0.0 for k in KS}
        first = next((n for n, x in enumerate(seq, 1) if x in want), None)
        missed = [i for i in c["gold"] if gold_cl[i] not in seq[:10]]
        # 같은 묶음의 정답 글이 여럿이면 한 번만
        miss_cl: dict[int, int] = {}
        for i in missed:
            miss_cl.setdefault(gold_cl[i], i)
        reasons = {i: why_missed(db, c["q"], i) for i in miss_cl.values()}
        rows.append({"q": c["q"], "type": c.get("type", ""), "recall@5": rec[5], "recall@10": rec[10],
                     "rr": 1.0 / first if first else 0.0, "first": first, "bad@5": len(bad_cl & set(seq[:5])),
                     "got": got[:10], "missed": reasons})
    n = len(rows) or 1
    by_type: dict[str, list[dict]] = {}
    for r in rows:
        by_type.setdefault(r["type"], []).append(r)
    lexical_gap = [r for r in rows if r["recall@10"] < 1 and any(v == "낱말 겹침 없음" for v in r["missed"].values())]
    summary = {
        "n": len(rows), "mode": mode,
        "recall@5": round(sum(r["recall@5"] for r in rows) / n, 3),
        "recall@10": round(sum(r["recall@10"] for r in rows) / n, 3),
        "mrr": round(sum(r["rr"] for r in rows) / n, 3),
        "hit@1": sum(1 for r in rows if r["first"] == 1),
        "bad@5": sum(r["bad@5"] for r in rows),
        "missed_any": sum(1 for r in rows if r["recall@10"] < 1),
        "lexical_gap": len(lexical_gap),
        "by_type": {t: {"n": len(v), "recall@5": round(sum(x["recall@5"] for x in v) / len(v), 3),
                        "mrr": round(sum(x["rr"] for x in v) / len(v), 3)} for t, v in sorted(by_type.items())},
    }
    for s in snaps.values():
        s.close()
    return {"summary": summary, "rows": rows}


def show(st: S.Store, result: dict) -> None:
    for r in result["rows"]:
        print(f"[{r['type']}] {r['q']}  r@5={r['recall@5']:.2f} r@10={r['recall@10']:.2f} first={r['first']} bad@5={r['bad@5']}")
        for i in r["got"]:
            m = st.one("SELECT body FROM messages WHERE id = ?", (i,))
            print(f"    {i:>5} {text.first_line(m['body'] if m else '', 70)}")
        for i, why in r["missed"].items():
            print(f"    놓침 {i} ({why})")


def load_cases(path: str | Path) -> list[dict]:
    return json.loads(Path(path).read_text(encoding="utf-8"))["cases"]


def sample(mode: str = "gather") -> dict:
    corpus = json.loads((HERE / "sample_corpus.json").read_text(encoding="utf-8"))
    st = build_sample(corpus)
    ids = {r["body"]: r["id"] for r in st.q("SELECT id, body FROM messages")}
    by_key = {m["key"]: ids[m["body"]] for m in corpus["messages"] if m.get("key")}
    cases = []
    for c in load_cases(HERE / "sample_cases.json"):
        cases.append({**c, "gold": [by_key[k] for k in c["gold"]], "bad": [by_key[k] for k in c.get("bad", [])]})
    out = run_cases(st, cases, mode)
    out["store"] = st
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("db", nargs="?")
    ap.add_argument("cases", nargs="?")
    ap.add_argument("--mode", default="gather", choices=["gather", "search"])
    ap.add_argument("--interests")
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--sample", action="store_true")
    ap.add_argument("--cold", action="store_true", help="관심 동기화 전(앱을 막 켠 때)처럼 형태소 사전에 종목 이름 없이")
    a = ap.parse_args(argv)
    if a.sample:
        res = sample(a.mode)
        st = res.pop("store")
    else:
        interests = None
        if a.interests:
            import yaml
            from pfa import settings
            interests = settings.fold_holdings(yaml.safe_load(Path(a.interests).read_text(encoding="utf-8")) or {})
        st = open_store(a.db, interests, words=not a.cold)
        res = run_cases(st, load_cases(a.cases), a.mode)
    if a.show:
        show(st, res)
    print(json.dumps(res["summary"], ensure_ascii=False, indent=1))
    if a.out:
        Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
