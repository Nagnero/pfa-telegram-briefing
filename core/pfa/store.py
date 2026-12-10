"""SQLite 저장소 하나(<데이터 폴더>/pfa.db). 스키마 버전은 PRAGMA user_version, 마이그레이션은 MIGRATIONS 순서대로.

시각은 모두 UTC ISO 문자열(초 단위, +00:00)로 저장하고 화면에서만 한국 시간으로 바꾼다.
한 프로세스(코어)만 이 파일을 연다. 연결 하나를 잠금으로 감싸 이벤트 루프와 작업 스레드가 함께 쓴다.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

# v1: 이번에 쓰는 것만(R2 지적 3 초안에서). 컬럼은 바뀔 수 있다.
V1 = """
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);

-- 텔레그램 채널. selected=1 이 지금 읽는 채널. 뺀 채널도 행은 남는다(예전 근거를 보여 주려고).
CREATE TABLE channels (
  id INTEGER PRIMARY KEY, title TEXT, username TEXT, selected INTEGER NOT NULL DEFAULT 0,
  added_at TEXT, removed_at TEXT
);
-- 채널별 마지막 읽은 위치
CREATE TABLE cursors (
  channel_id INTEGER PRIMARY KEY REFERENCES channels(id), last_msg_id INTEGER, last_date TEXT,
  first_done_at TEXT, last_ok_at TEXT, last_error TEXT
);
-- 같은 글(재전송·복붙) 묶음. origin_channel_id 는 처음 올린 채널
CREATE TABLE clusters (
  id INTEGER PRIMARY KEY, key TEXT UNIQUE, origin_channel_id INTEGER, origin_title TEXT,
  first_date TEXT, rep_message_id INTEGER
);
CREATE TABLE messages (
  id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL, msg_id INTEGER NOT NULL, date TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '', has_media INTEGER NOT NULL DEFAULT 0, link TEXT,
  fwd_channel_id INTEGER, fwd_msg_id INTEGER, fwd_date TEXT, fwd_name TEXT,
  norm_hash TEXT, tok TEXT NOT NULL DEFAULT '', junk INTEGER NOT NULL DEFAULT 0,
  cluster_id INTEGER REFERENCES clusters(id), fetched_at TEXT,
  UNIQUE(channel_id, msg_id)
);
CREATE INDEX messages_date ON messages(date);
CREATE INDEX messages_cluster ON messages(cluster_id);
CREATE INDEX messages_hash ON messages(norm_hash);
-- 검색: Kiwi 로 미리 나눈 형태소(tok)를 넣는다. rowid = messages.id
CREATE VIRTUAL TABLE messages_fts USING fts5(tok, content='messages', content_rowid='id', tokenize='unicode61');

-- 관심 지도에서 만든 이름표(종목·섹터·매크로). level: watch(관심 종목)|sector|macro. v6 전에는 보유 종목이 holding 이었다
CREATE TABLE entities (
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, level TEXT NOT NULL,
  aliases TEXT NOT NULL DEFAULT '[]', active INTEGER NOT NULL DEFAULT 1, UNIQUE(kind, name)
);
CREATE TABLE message_entities (
  message_id INTEGER NOT NULL, entity_id INTEGER NOT NULL, PRIMARY KEY(message_id, entity_id)
);
CREATE INDEX message_entities_e ON message_entities(entity_id);

-- 브리핑 실행. status: running → ready | ready_degraded | failed
CREATE TABLE runs (
  id INTEGER PRIMARY KEY, trigger TEXT NOT NULL, slot TEXT, window_start TEXT, window_end TEXT,
  status TEXT NOT NULL, phase TEXT, backend TEXT, model TEXT, started_at TEXT, finished_at TEXT,
  error TEXT, stats TEXT NOT NULL DEFAULT '{}'
);
-- section: watch(관심 종목)|sector|macro|topic. v6 전에는 보유 종목 구역이 holding 이었다. confidence: multi|single. kind: llm|fallback
CREATE TABLE briefing_items (
  id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES runs(id), rank INTEGER NOT NULL,
  section TEXT NOT NULL, focus TEXT, entity_id INTEGER, title TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '',
  relevance TEXT NOT NULL DEFAULT '', past TEXT NOT NULL DEFAULT '', confidence TEXT NOT NULL,
  kind TEXT NOT NULL, mismatch TEXT NOT NULL DEFAULT '[]', cluster_ids TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX briefing_items_run ON briefing_items(run_id);
CREATE TABLE item_evidence (item_id INTEGER NOT NULL, message_id INTEGER NOT NULL, ord INTEGER NOT NULL,
  PRIMARY KEY(item_id, message_id));
-- 과거 관련: ref_kind message|item
CREATE TABLE item_past (item_id INTEGER NOT NULL, ref_kind TEXT NOT NULL, ref_id INTEGER NOT NULL, ord INTEGER NOT NULL);
CREATE INDEX item_past_item ON item_past(item_id);

-- 피드백 원시 기록. value: useful|irrelevant|more|none(취소). reason: entity|type|channel. v5 에서 갈래 kind(rate|more)가 붙는다
CREATE TABLE feedback (
  id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL, value TEXT NOT NULL, reason TEXT, created_at TEXT NOT NULL
);
CREATE INDEX feedback_item ON feedback(item_id);

-- 대화: 브리핑 실행 하나에 스레드 하나
CREATE TABLE threads (id INTEGER PRIMARY KEY, run_id INTEGER UNIQUE REFERENCES runs(id), created_at TEXT NOT NULL);
-- status: done|pending|error. parts: [{text, cites:[message_id]}]
CREATE TABLE chat_messages (
  id INTEGER PRIMARY KEY, thread_id INTEGER NOT NULL REFERENCES threads(id), role TEXT NOT NULL,
  text TEXT NOT NULL DEFAULT '', parts TEXT NOT NULL DEFAULT '[]', item_id INTEGER, status TEXT NOT NULL,
  backend TEXT, error TEXT, terms TEXT NOT NULL DEFAULT '[]', missed INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
);
CREATE INDEX chat_messages_thread ON chat_messages(thread_id);
CREATE TABLE chat_citations (chat_message_id INTEGER NOT NULL, message_id INTEGER NOT NULL, ord INTEGER NOT NULL);
-- 질문에 나온 종목(다음 단계의 관심 신호)
CREATE TABLE chat_topics (chat_message_id INTEGER NOT NULL, entity_id INTEGER NOT NULL);

CREATE TABLE llm_calls (
  id INTEGER PRIMARY KEY, task TEXT NOT NULL, run_id INTEGER, backend TEXT, model TEXT, started_at TEXT,
  latency_ms INTEGER, in_chars INTEGER, out_chars INTEGER, ok INTEGER NOT NULL, error_kind TEXT, error TEXT,
  attempt INTEGER NOT NULL DEFAULT 1
);
"""

# v2: 웹 검색 대화, 섹터·매크로 제외어, 아직 읽지 않은 채널의 글 수 추정, 웹 호출 구분
V2 = """
ALTER TABLE entities ADD COLUMN exclude TEXT NOT NULL DEFAULT '[]';
-- 질문에 웹 검색을 켰는가(질문 행에만 1)
ALTER TABLE chat_messages ADD COLUMN web INTEGER NOT NULL DEFAULT 0;
-- 답의 웹 출처. part = parts 안의 줄 번호. url 은 코드가 검사한 https 주소만
CREATE TABLE chat_web_sources (
  chat_message_id INTEGER NOT NULL, part INTEGER NOT NULL, ord INTEGER NOT NULL,
  url TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', site TEXT NOT NULL DEFAULT ''
);
CREATE INDEX chat_web_sources_msg ON chat_web_sources(chat_message_id);
ALTER TABLE llm_calls ADD COLUMN web INTEGER NOT NULL DEFAULT 0;
-- 구독은 했지만 아직 읽지 않은 채널: 글 번호 차이로 센 최근 7일·24시간 글 수(고르기 화면용)
CREATE TABLE channel_estimates (
  channel_id INTEGER PRIMARY KEY, total INTEGER, last24h INTEGER, latest_date TEXT,
  counted_at TEXT NOT NULL, error TEXT
);
"""

# v3: 브리핑 범위를 '저장소에 들어온 순서'로(늦게 읽은 글도 다음 브리핑에), 답이 어느 질문의 답인지, 항목의 독립 원문 수,
#     채널·날짜 인덱스(채널 표가 전 기간 글을 훑지 않게)
V3 = """
-- 이 브리핑을 만들 때 저장소의 마지막 글 id. 다음 브리핑은 이보다 뒤에 저장된 글을 쓴다
ALTER TABLE runs ADD COLUMN max_message_id INTEGER;
-- 이미 만든 브리핑: 그 브리핑이 끝나기 전에 저장된 글까지를 쓴 것으로 본다
UPDATE runs SET max_message_id = (SELECT MAX(m.id) FROM messages m WHERE m.fetched_at IS NOT NULL AND m.fetched_at <= runs.window_end)
  WHERE status IN ('ready', 'ready_degraded') AND window_end IS NOT NULL;
ALTER TABLE chat_messages ADD COLUMN reply_to INTEGER;
UPDATE chat_messages SET reply_to = (SELECT MAX(u.id) FROM chat_messages u WHERE u.thread_id = chat_messages.thread_id
  AND u.role = 'user' AND u.id < chat_messages.id) WHERE role = 'assistant';
-- 항목 근거의 서로 독립된 원문 수(같은 글을 퍼 나른 것·다시 쓴 것은 하나로)
ALTER TABLE briefing_items ADD COLUMN origin_count INTEGER;
CREATE INDEX messages_channel_date ON messages(channel_id, date);
"""

# v4: 소식의 성격(공시·발표·보도·리서치·미확인). 화면 값은 근거 원문으로 코드가 정하고(nature.decide), 여기에는 AI 가 준 보조 값만 둔다.
#     예전 프롬프트가 공시가 아닌 소식마다 붙인 '(풍문)' 꼬리표를 지운다(브리핑 항목의 제목·요약·과거, AI 의 답). 사용자가 쓴 질문은 그대로.
V4 = """
ALTER TABLE briefing_items ADD COLUMN nature TEXT;
ALTER TABLE briefing_items ADD COLUMN source_name TEXT;
UPDATE briefing_items SET title = trim(replace(replace(title, ' (풍문)', ''), '(풍문)', '')) WHERE title LIKE '%(풍문)%';
UPDATE briefing_items SET summary = trim(replace(replace(summary, ' (풍문)', ''), '(풍문)', '')) WHERE summary LIKE '%(풍문)%';
UPDATE briefing_items SET past = trim(replace(replace(past, ' (풍문)', ''), '(풍문)', '')) WHERE past LIKE '%(풍문)%';
UPDATE chat_messages SET text = trim(replace(replace(text, ' (풍문)', ''), '(풍문)', '')),
  parts = replace(replace(parts, ' (풍문)', ''), '(풍문)', '')
  WHERE role = 'assistant' AND (text LIKE '%(풍문)%' OR parts LIKE '%(풍문)%');
"""

# v5: 항목 평가(유용·무관)와 '더 알려줘'를 따로 둔다. 피드백은 누를 때마다 한 줄이고 항목마다 마지막 줄 하나가 값이었다
#     (유용 뒤에 더 알려줘를 누르면 유용이 사라짐, 취소 none 은 둘 중 무엇이든 지움). 줄마다 갈래(kind)를 붙여 갈래마다 마지막 줄을 본다.
#     rate: useful|irrelevant|none(평가 풀기), more: more(물었음)|none. 옛 줄은 값으로 갈래를 정한다:
#     more 는 more, 바로 앞 줄이 more 였던 none 은 그 more 를 지운 것이라 more, 나머지(useful·irrelevant·none)는 rate.
#     그래서 '유용 → 더 알려줘'는 유용과 물었음이 둘 다 남는다(유용 줄은 원래 지워지지 않고 남아 있었다).
V5 = """
ALTER TABLE feedback ADD COLUMN kind TEXT NOT NULL DEFAULT 'rate';
UPDATE feedback SET kind = 'more' WHERE value = 'more' OR (value = 'none' AND (SELECT p.value FROM feedback p
  WHERE p.item_id = feedback.item_id AND p.id < feedback.id ORDER BY p.id DESC LIMIT 1) = 'more');
CREATE INDEX feedback_item_kind ON feedback(item_id, kind, id);
"""

# v6: 보유 종목과 관심 종목을 '관심 종목' 하나로 합쳤다. 이미 저장된 이름표(level)와 지난 브리핑 항목(section)의 'holding' 은 'watch' 로 옮긴다.
#     이름표·항목 번호는 그대로라 지난 피드백·대화·근거 연결이 끊기지 않는다. 항목의 AI 가 쓴 '보유 종목' 문구도 '관심 종목' 으로 바꾼다.
#     (읽을 때 바꿔 보이는 방법은 이름표 읽는 곳, 구역 고르는 곳, 화면용 구역 표, 알림, 웹 출처 검사마다 'holding' 을 따로 받아야 해서 쓰지 않았다)
V6 = """
UPDATE entities SET level = 'watch' WHERE level = 'holding';
UPDATE briefing_items SET section = 'watch' WHERE section = 'holding';
UPDATE briefing_items SET relevance = replace(relevance, '보유 종목', '관심 종목') WHERE relevance LIKE '%보유 종목%';
UPDATE briefing_items SET title = replace(title, '보유 종목', '관심 종목') WHERE title LIKE '%보유 종목%';
UPDATE briefing_items SET summary = replace(summary, '보유 종목', '관심 종목') WHERE summary LIKE '%보유 종목%';
UPDATE briefing_items SET past = replace(past, '보유 종목', '관심 종목') WHERE past LIKE '%보유 종목%';
UPDATE chat_messages SET text = replace(text, '보유 종목', '관심 종목'), parts = replace(parts, '보유 종목', '관심 종목')
  WHERE role = 'assistant' AND (text LIKE '%보유 종목%' OR parts LIKE '%보유 종목%');
"""

# v7: 피드백의 출처. 앱 화면이 넣은 줄은 'app'(기본), MCP 서버가 넣은 줄은 'mcp'. MCP 는 앱에서 누른 평가를 풀 수 없고 자기가 넣은 줄만 푼다.
#     옛 줄은 모두 앱에서 눌렀으므로 기본값 'app' 그대로 둔다(줄 수·번호·값은 바뀌지 않는다).
V7 = """
ALTER TABLE feedback ADD COLUMN source TEXT NOT NULL DEFAULT 'app';
"""

MIGRATIONS: list[str] = [V1, V2, V3, V4, V5, V6, V7]  # n 번째 항목이 user_version n-1 → n
SCHEMA_VERSION = len(MIGRATIONS)


def now_iso(dt: datetime | None = None) -> str:
    return (dt or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds")


def parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


BUSY_TIMEOUT_MS = 5000  # 다른 프로세스(앱·수집기·MCP 서버)가 쓰는 동안 기다리는 시간. 넘으면 'database is locked'


class StoreNotReady(RuntimeError):
    """읽기 전용으로 열 수 없는 저장소: 파일이 없거나, 스키마 버전이 이 코드와 다르다(앱을 한 번 켜서 맞춰야 한다)."""


class Store:
    def __init__(self, path: Path | str, *, readonly: bool = False):
        self.path = Path(path)
        self.readonly = readonly
        self.lock = threading.RLock()
        if readonly:
            self._open_readonly()
            return
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), timeout=BUSY_TIMEOUT_MS / 1000, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        self.db.execute("PRAGMA foreign_keys = ON")
        try:
            if str(path) != ":memory:":
                self.db.execute("PRAGMA journal_mode = WAL")
            self.migrate()
        except BaseException:
            try:
                self.db.close()  # 열지 못한 연결이 파일 잠금을 쥔 채 남지 않게
            except sqlite3.Error:
                pass
            raise

    @classmethod
    def open_readonly(cls, path: Path | str) -> "Store":
        """읽기 전용(mode=ro). WAL 설정도 마이그레이션도 하지 않는다. 쓰기는 sqlite3.OperationalError 로 거절된다.
        파일이 없거나 user_version 이 SCHEMA_VERSION 과 다르면 StoreNotReady."""
        return cls(path, readonly=True)

    @classmethod
    def open_write(cls, path: Path | str) -> "Store":
        """쓰기 연결인데 마이그레이션은 하지 않는다(MCP 서버용). 잠금 대기(BUSY_TIMEOUT_MS)는 켠다.
        파일이 없거나 user_version 이 SCHEMA_VERSION 과 다르면 StoreNotReady(파일을 만들지도 바꾸지도 않는다)."""
        self = cls.__new__(cls)
        self.path = Path(path)
        self.readonly = False
        self.lock = threading.RLock()
        if not self.path.is_file():
            raise StoreNotReady(f"저장소 파일이 없습니다: {self.path}. PFA 앱을 한 번 켜 주세요.")
        db = sqlite3.connect(str(self.path), timeout=BUSY_TIMEOUT_MS / 1000, check_same_thread=False, isolation_level=None)
        try:
            db.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
            db.row_factory = sqlite3.Row
            v = int(db.execute("PRAGMA user_version").fetchone()[0])
            if v != SCHEMA_VERSION:
                raise StoreNotReady(f"저장소 스키마가 v{v} 인데 이 코드는 v{SCHEMA_VERSION} 을 씁니다. PFA 앱을 한 번 켜서 맞춘 뒤 다시 해 주세요.")
            db.execute("PRAGMA foreign_keys = ON")
        except BaseException:
            db.close()
            raise
        self.db = db
        return self

    def _open_readonly(self) -> None:
        if not self.path.is_file():
            raise StoreNotReady(f"저장소 파일이 없습니다: {self.path}. PFA 앱을 한 번 켜 주세요.")
        uri = self.path.resolve().as_uri() + "?mode=ro"
        db = sqlite3.connect(uri, uri=True, timeout=BUSY_TIMEOUT_MS / 1000, check_same_thread=False, isolation_level=None)
        try:
            db.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
            db.row_factory = sqlite3.Row
            v = int(db.execute("PRAGMA user_version").fetchone()[0])
        except BaseException:
            db.close()
            raise
        if v != SCHEMA_VERSION:
            db.close()
            raise StoreNotReady(f"저장소 스키마가 v{v} 인데 이 코드는 v{SCHEMA_VERSION} 을 씁니다. PFA 앱을 한 번 켜서 맞춘 뒤 다시 해 주세요.")
        self.db = db

    # ── 마이그레이션 ──
    def version(self) -> int:
        return int(self.db.execute("PRAGMA user_version").fetchone()[0])

    def migrate(self) -> None:
        with self.lock:
            v = self.version()
            if v > SCHEMA_VERSION:
                self.db.close()
                raise RuntimeError(f"저장소가 이 PFA보다 새 버전입니다(v{v}).")
            if v < SCHEMA_VERSION and v > 0 and self.path.is_file():
                # 기존 데이터가 있는 파일을 바꾸기 전에 백업 하나. WAL 에만 있는 내용까지 담기도록 SQLite 백업으로 뜬다
                bak = self.path.with_name(f"{self.path.stem}.v{v}.bak")
                dst = sqlite3.connect(str(bak))
                try:
                    self.db.backup(dst)
                finally:
                    dst.close()
            for i in range(v, SCHEMA_VERSION):
                try:
                    self.db.executescript("BEGIN;\n" + MIGRATIONS[i] + f"\nPRAGMA user_version = {i + 1};\nCOMMIT;")
                except BaseException:
                    # 실패한 옮기기가 쓰기 잠금을 쥔 채 남지 않게: 되돌리고 연결을 닫는다(파일은 옮기기 전 그대로)
                    try:
                        if self.db.in_transaction:
                            self.db.execute("ROLLBACK")
                    finally:
                        self.db.close()
                    raise

    def close(self) -> None:
        with self.lock:
            self.db.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ── 기본 ──
    @contextmanager
    def tx(self, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        """immediate=True: 시작할 때 쓰기 잠금을 잡는다(읽고 나서 쓰는 사이에 다른 프로세스가 끼어들지 못하게)."""
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            try:
                yield self.db
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
            self.db.execute("COMMIT")

    def q(self, sql: str, args: tuple | list = ()) -> list[sqlite3.Row]:
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def one(self, sql: str, args: tuple | list = ()) -> sqlite3.Row | None:
        with self.lock:
            return self.db.execute(sql, args).fetchone()

    def x(self, sql: str, args: tuple | list = ()) -> int:
        with self.lock:
            return self.db.execute(sql, args).lastrowid or 0

    # ── 설정 ──
    def get(self, key: str, default: Any = None) -> Any:
        r = self.one("SELECT value FROM settings WHERE key = ?", (key,))
        if r is None:
            return default
        try:
            return json.loads(r[0])
        except ValueError:
            return default

    def put(self, key: str, value: Any) -> None:
        self.x("INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
               (key, json.dumps(value, ensure_ascii=False)))

    # ── 채널 ──
    def selected_channels(self) -> list[dict]:
        return [dict(r) for r in self.q("SELECT id, title, username FROM channels WHERE selected = 1 ORDER BY rowid")]

    def set_selected(self, chans: list[dict]) -> None:
        """chans: [{id, title, username}] 지금 읽을 채널 전체. 나머지는 selected=0(행은 남긴다)."""
        t = now_iso()
        with self.tx() as db:
            ids = [int(c["id"]) for c in chans]
            for c in chans:
                # added_at: 읽기 시작한(다시 넣은) 시각. 그 전에 올라온 글은 다음 브리핑에 넣지 않는다(briefing.window_filter)
                db.execute("""INSERT INTO channels(id, title, username, selected, added_at) VALUES(?, ?, ?, 1, ?)
                              ON CONFLICT(id) DO UPDATE SET title = excluded.title, username = excluded.username,
                              added_at = CASE WHEN channels.selected = 0 THEN excluded.added_at ELSE channels.added_at END,
                              selected = 1, removed_at = NULL""", (int(c["id"]), c.get("title"), c.get("username"), t))
            marks = ",".join("?" * len(ids)) or "NULL"
            db.execute(f"UPDATE channels SET selected = 0, removed_at = ? WHERE selected = 1 AND id NOT IN ({marks})",
                       (t, *ids))

    def clear_selected(self) -> None:
        self.x("UPDATE channels SET selected = 0, removed_at = ? WHERE selected = 1", (now_iso(),))

    def channel_titles(self) -> dict[int, str]:
        return {r["id"]: r["title"] or "" for r in self.q("SELECT id, title FROM channels")}
