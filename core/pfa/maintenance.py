"""저장소를 열 때 한 번: 규칙이 바뀐 뒤 저장된 글을 새 규칙으로 맞춘다.

- 반쪽 글 고치기(collect.repair_half_saved): 예전 판에서 저장 도중 꺼져 묶음 없이 남은 글.
- 잡글 판정(text.JUNK_RULES): 판이 오르면 저장된 글의 junk 를 다시 계산한다(검색 색인은 잡글도 들고 있어 손대지 않는다).
- 이름표(tagging.TAG_RULES): 판이 오르면 저장된 글 전체에 이름표를 다시 붙인다.
판 번호는 settings 의 junk_rules·tag_rules 에 남긴다. 처음 여는 빈 저장소도 같은 길을 지나며 판만 적는다.
"""
from __future__ import annotations

import logging

from . import collect, tagging, text
from .store import Store

log = logging.getLogger("pfa.maintenance")
CHUNK = 2000


def rejudge_junk(store: Store) -> int:
    """저장된 글의 잡글 판정을 지금 규칙으로 다시. 바뀐 글 수."""
    top = (store.one("SELECT MAX(id) FROM messages") or [None])[0] or 0
    changed, lo = 0, 0
    while lo < top:
        hi = lo + CHUNK
        with store.tx() as db:
            for r in db.execute("SELECT id, body, junk FROM messages WHERE id > ? AND id <= ?", (lo, hi)).fetchall():
                j = text.junk_kind(r["body"]) if r["body"] else text.JUNK_EMPTY
                if j != r["junk"]:
                    db.execute("UPDATE messages SET junk = ? WHERE id = ?", (j, r["id"]))
                    changed += 1
        lo = hi
    return changed


def apply_rule_versions(store: Store) -> dict:
    out = {"repaired": collect.repair_half_saved(store), "junk_changed": None, "retagged": False}
    if int(store.get("junk_rules", 0) or 0) < text.JUNK_RULES:
        out["junk_changed"] = rejudge_junk(store)
        store.put("junk_rules", text.JUNK_RULES)
    if int(store.get("tag_rules", 0) or 0) < tagging.TAG_RULES:
        tagging.retag_all(store)
        store.put("tag_rules", tagging.TAG_RULES)
        out["retagged"] = True
    if out["repaired"] or out["junk_changed"] or out["retagged"]:
        log.info("규칙 맞춤: %s", out)
    return out
