"""텔레그램 수집: 첫 회는 채널별 최근 7일, 그 뒤로는 채널별 마지막 읽은 위치부터 이어 읽기.

- 읽기 전용, 고른 채널만, 채널 사이 1초 간격. 짧은 FloodWait 는 Telethon(flood_sleep_threshold)이 기다리고,
  긴 것은 그 채널을 건너뛰고 경고로 남긴다(다음 수집에서 위치부터 다시).
- 이어 읽기도 7일보다 오래된 글은 받지 않는다(전체 이력 덤프 금지).
- 저장하면서 형태소(검색), 이름표(태깅), 같은 글 묶기(재전송·복붙)를 한다.
client 는 Telethon TelegramClient 와 같은 모양(get_entity, iter_messages)이면 된다(시험은 testing.FakeTelegram).
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from . import tagging, text
from .store import Store, now_iso, parse_iso

log = logging.getLogger("pfa.collect")
DAYS = 7
GAP_SECONDS = 1.0
PER_CHANNEL_LIMIT = 3000      # 한 번에 한 채널에서 받는 최대 글 수
NEAR_DUP_HOURS = 48           # 복붙 판정 시간 창
NEAR_DUP_JACCARD = 0.72


@dataclass
class Progress:
    done: int = 0
    total: int = 0
    current: str | None = None
    warnings: list[str] = field(default_factory=list)
    new_messages: int = 0
    ok_channels: int = 0          # 끝까지 읽은 채널 수
    failed: list[str] = field(default_factory=list)   # 읽지 못한 채널 이름
    step_done: int = 0            # 요약 단계: 끝난 호출 수
    step_total: int = 0


def message_link(channel: dict, msg_id: int) -> str:
    if channel.get("username"):
        return f"https://t.me/{channel['username']}/{msg_id}"
    return f"https://t.me/c/{abs(int(channel['id']))}/{msg_id}"


def _fwd(m: Any) -> tuple[int | None, int | None, str | None, str | None]:
    f = getattr(m, "fwd_from", None)
    if not f:
        return None, None, None, None
    peer = getattr(f, "from_id", None)
    ch = getattr(peer, "channel_id", None) if peer is not None else None
    post = getattr(f, "channel_post", None)
    d = getattr(f, "date", None)
    name = getattr(f, "from_name", None)
    return ch, post, (now_iso(d) if isinstance(d, datetime) else None), name


def cluster_for(store: Store, mid: int, channel_id: int, msg_id: int, date: str, body: str,
                fwd_ch: int | None, fwd_post: int | None, fwd_date: str | None, fwd_name: str | None,
                toks: list[str], hsh: str | None) -> int:
    """같은 글 묶기. 열쇠: 재전송이면 원글(채널·글 번호), 아니면 이 글. 같은 본문 해시나 비슷한 형태소(48시간 안)면 그 묶음에."""
    titles = store.channel_titles()
    key = f"post:{fwd_ch}:{fwd_post}" if fwd_ch and fwd_post else f"post:{channel_id}:{msg_id}"
    found = store.one("SELECT id FROM clusters WHERE key = ?", (key,))
    if not found and hsh:
        found = store.one("""SELECT cluster_id AS id FROM messages WHERE norm_hash = ? AND cluster_id IS NOT NULL
                             AND id != ? ORDER BY date LIMIT 1""", (hsh, mid))
    if not found and len(toks) >= 8:
        d = parse_iso(date) or datetime.now(timezone.utc)
        lo, hi = now_iso(d - timedelta(hours=NEAR_DUP_HOURS)), now_iso(d + timedelta(hours=NEAR_DUP_HOURS))
        mine = set(toks)
        best, best_j = None, 0.0
        for r in store.q("""SELECT cluster_id, tok FROM messages WHERE date BETWEEN ? AND ? AND id != ?
                            AND cluster_id IS NOT NULL AND junk = 0 AND tok != ''""", (lo, hi, mid)):
            j = text.jaccard(mine, set(r["tok"].split()))
            if j > best_j:
                best, best_j = r["cluster_id"], j
        if best is not None and best_j >= NEAR_DUP_JACCARD:
            found = {"id": best}
    if found:
        cid = found["id"]
        # 원출처: 더 이른 글이 들어오면 바꾼다(재전송의 원글 시각 포함)
        first = fwd_date or date
        row = store.one("SELECT first_date FROM clusters WHERE id = ?", (cid,))
        if row and first < (row["first_date"] or "9"):
            oc = fwd_ch or channel_id
            store.x("UPDATE clusters SET first_date = ?, origin_channel_id = ?, origin_title = ? WHERE id = ?",
                    (first, oc, titles.get(oc) or fwd_name, cid))
        return cid
    oc = fwd_ch or channel_id
    return store.x("""INSERT INTO clusters(key, origin_channel_id, origin_title, first_date, rep_message_id)
                      VALUES(?, ?, ?, ?, ?)""", (key, oc, titles.get(oc) or fwd_name, fwd_date or date, mid))


_DOC_EXT = (".pdf", ".hwp", ".hwpx", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx")


def message_body(m: Any) -> str:
    """저장할 본문: 글 + 링크 미리보기(제목·설명·사이트 이름) + 첨부 문서 이름.
    링크만 올리는 채널은 글이 주소뿐이라 미리보기가 없으면 빈 글이 된다(U-A 지적 4). Telethon 의 MessageMediaWebPage.webpage."""
    body = (getattr(m, "message", None) or "").strip()
    extra: list[str] = []
    wp = getattr(getattr(m, "media", None), "webpage", None)
    title = (getattr(wp, "title", None) or "").strip()
    desc = (getattr(wp, "description", None) or "").strip()
    site = (getattr(wp, "site_name", None) or "").strip()
    if title and title not in body:
        extra.append(title)
    if desc and desc[:40] not in body:
        extra.append(desc[:300] + ("…" if len(desc) > 300 else ""))
    if extra and site and site not in body:
        extra.append(site)
    f = getattr(m, "file", None)
    name = (getattr(f, "name", None) or "").strip() if f is not None else ""
    if name.lower().endswith(_DOC_EXT) and len(name) >= 8 and name not in body:
        extra.append(name)
    return (body + "\n\n" + "\n".join(extra)).strip() if extra else body


def save_message(store: Store, channel: dict, m: Any, ents: list[dict]) -> int | None:
    """글 하나 저장. 이미 있으면 None. 글·검색 색인·이름표·묶음을 트랜잭션 하나로 쓴다
    (중간에 앱이 꺼져도 '묶음 없는 반쪽 글'이 남지 않는다)."""
    body = message_body(m)
    date = now_iso(m.date)
    if store.one("SELECT 1 FROM messages WHERE channel_id = ? AND msg_id = ?", (channel["id"], m.id)):
        return None
    fwd_ch, fwd_post, fwd_date, fwd_name = _fwd(m)
    toks = text.tokens(body) if body else []
    hsh = text.norm_hash(body) if body else None
    junk = text.junk_kind(body) if body else text.JUNK_EMPTY
    with store.tx():
        mid = store.x("""INSERT INTO messages(channel_id, msg_id, date, body, has_media, link, fwd_channel_id, fwd_msg_id,
                         fwd_date, fwd_name, norm_hash, tok, junk, fetched_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (channel["id"], m.id, date, body, 1 if getattr(m, "media", None) else 0, message_link(channel, m.id),
                       fwd_ch, fwd_post, fwd_date, fwd_name, hsh, " ".join(toks), junk, now_iso()))
        if body:
            _index_message(store, mid, channel["id"], m.id, date, body, fwd_ch, fwd_post, fwd_date, fwd_name, toks, hsh, ents)
    return mid


def _index_message(store: Store, mid: int, channel_id: int, msg_id: int, date: str, body: str, fwd_ch, fwd_post, fwd_date,
                   fwd_name, toks: list[str], hsh: str | None, ents: list[dict]) -> None:
    store.x("INSERT INTO messages_fts(rowid, tok) VALUES(?, ?)", (mid, " ".join(toks)))
    tagging.tag_message(store, mid, body, ents)
    cid = cluster_for(store, mid, channel_id, msg_id, date, body, fwd_ch, fwd_post, fwd_date, fwd_name, toks, hsh)
    store.x("UPDATE messages SET cluster_id = ? WHERE id = ?", (cid, mid))


def repair_half_saved(store: Store) -> int:
    """예전 판(트랜잭션 없이 저장)에서 앱이 저장 도중 꺼져 남은 '묶음 없는 글'을 고친다: 검색 색인을 다시 만들고
    이름표·묶음을 다시 붙인다. 고친 글 수."""
    rows = store.q("SELECT * FROM messages WHERE body != '' AND cluster_id IS NULL ORDER BY id")
    if not rows:
        return 0
    ents = tagging.active_entities(store)
    with store.tx() as db:
        # 외부 내용 FTS 는 행 하나만 안전하게 고칠 수 없어 통째로 다시 만든다(글 수만 건이면 몇 초)
        db.execute("INSERT INTO messages_fts(messages_fts) VALUES('rebuild')")
        for r in rows:
            toks = r["tok"].split() if r["tok"] else text.tokens(r["body"])
            if not r["tok"]:
                db.execute("UPDATE messages SET tok = ? WHERE id = ?", (" ".join(toks), r["id"]))
            tagging.tag_message(store, r["id"], r["body"], ents)
            cid = cluster_for(store, r["id"], r["channel_id"], r["msg_id"], r["date"], r["body"], r["fwd_channel_id"],
                              r["fwd_msg_id"], r["fwd_date"], r["fwd_name"], toks, r["norm_hash"])
            db.execute("UPDATE messages SET cluster_id = ? WHERE id = ?", (cid, r["id"]))
        if any(not r["tok"] for r in rows):
            db.execute("INSERT INTO messages_fts(messages_fts) VALUES('rebuild')")
    log.info("반쪽 글 %d건을 고쳤습니다", len(rows))
    return len(rows)


async def _start_after(client: Any, ent: Any, last_id: int, floor: datetime) -> int:
    """오래 꺼 둔 뒤 이어 읽기: 7일 경계 직전 글의 번호. 그보다 앞선 글은 받지 않는다.
    (Telethon 은 reverse 에서 min_id 가 offset_date 보다 우선이라 둘을 같이 넘기면 오래된 글부터 온다)"""
    try:
        before = _first(await client.get_messages(ent, limit=1, offset_date=floor))
    except Exception:
        return last_id
    return max(last_id, before.id) if before is not None else last_id


async def collect(store: Store, client: Any, progress: Progress | None = None, *,
                  now: datetime | None = None, sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
                  explain: Callable[[BaseException], str] = str, only: set[int] | None = None) -> Progress:
    """고른 채널 전부(only 를 주면 그 채널만)를 한 바퀴 읽는다. 채널 하나가 실패해도 나머지는 계속한다.
    도중에 관심(이름표)이 바뀌면 다음 채널부터 새 이름표로 붙이고, 끝난 뒤 이번에 저장한 글을 다시 붙인다."""
    p = progress or Progress()
    chans = [c for c in store.selected_channels() if only is None or int(c["id"]) in only]
    p.total, p.done = len(chans), 0
    p.ok_channels = 0
    now = now or datetime.now(timezone.utc)
    floor = now - timedelta(days=DAYS)
    start_max = (store.one("SELECT MAX(id) FROM messages") or [None])[0] or 0
    ver0 = tagging.entities_version(store)
    ver = ver0
    ents = tagging.active_entities(store)
    for i, c in enumerate(chans):
        p.current = c.get("title")
        if tagging.entities_version(store) != ver:  # 수집 중에 관심을 저장했다
            ver = tagging.entities_version(store)
            ents = tagging.active_entities(store)
        cur = store.one("SELECT last_msg_id, last_date, first_done_at FROM cursors WHERE channel_id = ?", (c["id"],))
        last_id = cur["last_msg_id"] if cur and cur["first_done_at"] else None
        newest = last_id or 0
        try:
            ent = await client.get_entity(c.get("username") or c["id"])
            if last_id:
                start = last_id
                last_read = parse_iso(cur["last_date"]) if cur else None
                if last_read is None or last_read < floor:
                    start = await _start_after(client, ent, last_id, floor)
                it = client.iter_messages(ent, min_id=start, reverse=True, limit=PER_CHANNEL_LIMIT)
            else:
                it = client.iter_messages(ent, limit=PER_CHANNEL_LIMIT)
            n = 0
            async for m in it:
                if last_id:
                    newest = max(newest, m.id)  # 건너뛰는 오래된 글에서도 위치는 앞으로(바쁜 채널이 멈추지 않게)
                if m.date < floor:
                    if last_id:
                        continue  # 이어 읽기 중 7일보다 오래된 글(오래 꺼져 있던 PC)은 건너뜀
                    break
                newest = max(newest, m.id)
                if save_message(store, c, m, ents):
                    p.new_messages += 1
                n += 1
                if n % 50 == 0:
                    await asyncio.sleep(0)  # 화면 요청이 오래 기다리지 않게
            store.x("""INSERT INTO cursors(channel_id, last_msg_id, last_date, first_done_at, last_ok_at, last_error)
                       VALUES(?, ?, ?, ?, ?, NULL) ON CONFLICT(channel_id) DO UPDATE SET last_msg_id = excluded.last_msg_id,
                       last_date = excluded.last_date, first_done_at = COALESCE(cursors.first_done_at, excluded.first_done_at),
                       last_ok_at = excluded.last_ok_at, last_error = NULL""",
                    (c["id"], newest or None, now_iso(now), now_iso(), now_iso()))
            p.ok_channels += 1
        except asyncio.CancelledError:
            raise
        except Exception as e:  # 이 채널만 건너뛴다
            log.warning("채널 %s 읽기 실패: %s", c.get("title"), e)
            msg = explain(e)
            p.warnings.append(f"'{c.get('title')}' 채널을 읽지 못해 건너뛰었습니다: {msg}")
            p.failed.append(c.get("title") or str(c["id"]))
            store.x("""INSERT INTO cursors(channel_id, last_error) VALUES(?, ?)
                       ON CONFLICT(channel_id) DO UPDATE SET last_error = excluded.last_error""", (c["id"], msg))
        p.done = i + 1
        if i + 1 < len(chans):
            await sleep(GAP_SECONDS)
    p.current = None
    if tagging.entities_version(store) != ver0:
        # 수집 도중 관심이 바뀌었다: 이번에 저장한 글을 지금 이름표로 다시 붙인다
        tagging.retag_since(store, start_max)
    return p


def channel_rows(store: Store, now: datetime | None = None) -> list[dict]:
    """채널 검토 표: 저장된 글에서 7일 합계·하루 평균·최근 24시간. 고른 채널 + 글이 있는 채널."""
    now = now or datetime.now(timezone.utc)
    d7, d1 = now_iso(now - timedelta(days=DAYS)), now_iso(now - timedelta(days=1))
    rows = store.q("""
        SELECT c.id, c.title, c.username, c.selected, k.first_done_at, k.last_ok_at, k.last_error,
          COUNT(m.id) AS total, SUM(m.body != '') AS text,
          SUM(m.body = '' AND m.has_media = 1) AS media_only,
          SUM(m.fwd_channel_id IS NOT NULL) AS forwarded,
          SUM(length(m.body)) AS chars,
          SUM(m.date >= ?) AS last24h,
          SUM(m.junk = 0 AND m.body != '') AS usable
        FROM channels c LEFT JOIN cursors k ON k.channel_id = c.id LEFT JOIN messages m ON m.channel_id = c.id AND m.date >= ?
        GROUP BY c.id HAVING c.selected = 1 OR k.first_done_at IS NOT NULL""", (d1, d7))
    out = []
    for r in rows:
        if not r["first_done_at"]:
            continue  # 아직 읽지 않은 채널은 숫자 없이(화면이 '–')
        total = int(r["total"] or 0)
        out.append({"id": r["id"], "username": r["username"], "title": r["title"], "total": total,
                    "per_day": round(total / DAYS, 1), "last24h": int(r["last24h"] or 0), "text": int(r["text"] or 0),
                    "media_only": int(r["media_only"] or 0), "forwarded": int(r["forwarded"] or 0),
                    "chars": int(r["chars"] or 0), "last_ok_at": r["last_ok_at"], "last_error": r["last_error"],
                    "usable": int(r["usable"] or 0)})
    return sorted(out, key=lambda x: -x["total"])


# ── 아직 읽지 않은 구독 채널의 글 수 추정(채널 고르기 화면) ──
# 글을 받지 않고 글 번호만 본다: 채널 글 번호는 채널마다 1씩 늘어나므로 "가장 최근 글 번호 − 7일 전 마지막 글 번호" ≈ 7일 글 수.
# 채널당 요청 1~3번(최근 글 1건, 7일 전 1건, 24시간 전 1건, 각각 limit=1). 지운 글·서비스 글도 번호를 쓰므로 조금 많게 나올 수 있다.
ESTIMATE_GAP = 0.5            # 채널 사이 간격(초)
ESTIMATE_TTL = timedelta(hours=24)
ESTIMATE_MAX = 200            # 한 번에 세는 채널 수 상한


@dataclass
class EstimateProgress:
    done: int = 0
    total: int = 0
    stopped: str | None = None    # FloodWait 등으로 멈춘 사유


def _first(msgs: Any) -> Any:
    try:
        return msgs[0] if msgs else None
    except (IndexError, TypeError):
        return None


async def estimate_one(client: Any, ent: Any, now: datetime) -> dict:
    latest = _first(await client.get_messages(ent, limit=1))
    if latest is None:
        return {"total": 0, "last24h": 0, "latest_date": None}
    ld = latest.date if latest.date.tzinfo else latest.date.replace(tzinfo=timezone.utc)
    out = {"total": 0, "last24h": 0, "latest_date": now_iso(ld)}
    if ld < now - timedelta(days=DAYS):
        return out
    old = _first(await client.get_messages(ent, limit=1, offset_date=now - timedelta(days=DAYS)))
    out["total"] = max(0, latest.id - (old.id if old is not None else 0))
    if ld >= now - timedelta(days=1):
        d1 = _first(await client.get_messages(ent, limit=1, offset_date=now - timedelta(days=1)))
        out["last24h"] = max(0, latest.id - (d1.id if d1 is not None else 0))
    return out


def needs_estimate(store: Store, ids: list[int], now: datetime | None = None) -> list[int]:
    """숫자가 없는 채널: 지금 읽지 않고(또는 하루 넘게 안 읽었고) 추정도 하루 안에 하지 않은 채널."""
    now = now or datetime.now(timezone.utc)
    fresh_read = now_iso(now - timedelta(days=1))
    fresh_est = now_iso(now - ESTIMATE_TTL)
    have = {r["id"] for r in store.q(
        """SELECT c.id FROM channels c JOIN cursors k ON k.channel_id = c.id
           WHERE k.first_done_at IS NOT NULL AND (c.selected = 1 OR k.last_ok_at >= ?)""", (fresh_read,))}
    have |= {r["channel_id"] for r in store.q("SELECT channel_id FROM channel_estimates WHERE counted_at >= ? AND error IS NULL",
                                              (fresh_est,))}
    return [i for i in ids if i not in have]


async def estimate(store: Store, client: Any, entities: dict[int, Any], ids: list[int], progress: EstimateProgress | None = None, *,
                   now: datetime | None = None, sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
                   is_flood: Callable[[BaseException], bool] = lambda e: False,
                   explain: Callable[[BaseException], str] = str) -> EstimateProgress:
    """ids 의 채널을 차례로 센다. 텔레그램이 기다리라고 하면(FloodWait) 거기서 멈추고 남은 채널은 숫자 없이 둔다."""
    p = progress or EstimateProgress()
    now = now or datetime.now(timezone.utc)
    ids = ids[:ESTIMATE_MAX]
    p.total, p.done = len(ids), 0
    for i, cid in enumerate(ids):
        ent = entities.get(cid)
        err = None
        r = {"total": None, "last24h": None, "latest_date": None}
        try:
            if ent is None:
                raise LookupError("채널 정보 없음")
            r = await estimate_one(client, ent, now)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            if is_flood(e):
                p.stopped = explain(e)
                break
            err = str(e)[:200] or type(e).__name__
            log.warning("채널 %s 글 수 추정 실패: %s", cid, e)
        store.x("""INSERT INTO channel_estimates(channel_id, total, last24h, latest_date, counted_at, error) VALUES(?, ?, ?, ?, ?, ?)
                   ON CONFLICT(channel_id) DO UPDATE SET total = excluded.total, last24h = excluded.last24h,
                   latest_date = excluded.latest_date, counted_at = excluded.counted_at, error = excluded.error""",
                (cid, r["total"], r["last24h"], r["latest_date"], now_iso(now), err))
        p.done = i + 1
        if i + 1 < len(ids):
            await sleep(ESTIMATE_GAP)
    return p


def channel_stats(store: Store, ids: list[int], now: datetime | None = None) -> dict[int, dict]:
    """고르기 화면의 채널별 숫자: 읽은 채널은 저장된 글로(정확), 아니면 글 번호 추정(≈). 없으면 빠진다."""
    now = now or datetime.now(timezone.utc)
    fresh_read = now_iso(now - timedelta(days=1))
    exact = {r["id"]: r for r in channel_rows(store, now)}
    ok_read = {r["id"] for r in store.q("""SELECT c.id FROM channels c JOIN cursors k ON k.channel_id = c.id
                                          WHERE k.first_done_at IS NOT NULL AND (c.selected = 1 OR k.last_ok_at >= ?)""", (fresh_read,))}
    est = {r["channel_id"]: r for r in store.q("SELECT * FROM channel_estimates WHERE error IS NULL AND total IS NOT NULL")}
    out: dict[int, dict] = {}
    for i in ids:
        if i in exact and i in ok_read:
            r = exact[i]
            out[i] = {"id": i, "total": r["total"], "per_day": r["per_day"], "last24h": r["last24h"], "source": "store",
                      "usable": r["usable"]}
        elif i in est:
            r = est[i]
            out[i] = {"id": i, "total": r["total"], "per_day": round(r["total"] / DAYS, 1), "last24h": r["last24h"] or 0,
                      "source": "estimate"}
    return out


def import_measure(store: Store, data: dict) -> int:
    """옛 measure.json(채널 글 수 세기 결과)에서 채널 이름만 옮긴다. 글 수는 새 수집에서 다시 센다."""
    n = 0
    for r in data.get("rows") or []:
        if isinstance(r, dict) and isinstance(r.get("id"), int):
            store.x("""INSERT INTO channels(id, title, username, selected, added_at) VALUES(?, ?, ?, 0, ?)
                       ON CONFLICT(id) DO NOTHING""", (r["id"], r.get("title"), r.get("username"), now_iso()))
            n += 1
    return n
