"""PFA MCP 서버를 Claude 에 붙이는 파일을 만든다. 경로는 손으로 쓰지 않고 `pfa.runtime` 이 알아낸 값을 쓴다.

- server_entry(restricted, data_dir): Claude 설정에 넣을 {"command", "args", "env"}.
- write_task_folder(dest): 고른 폴더에 PFA 설정 파일 두 개를 쓴다(.mcp.json = 제한 모드 서버 하나, .claude/settings.json = 허용 8개·거부 규칙).
  사용자 홈 폴더·그 위 폴더·~/.claude 안은 언제나 거절한다.
- choose_task_folder(store, path): 예약 작업 폴더 정하기 한 벌(검사·쓰기·경로 저장·앞 폴더 정리). 앱의 폴더 고르기 API 와 MCP 도구 set_task_folder 가 같이 쓴다.
  폴더 자리는 PFA 가 정하지 않는다(앱에서 사용자가 고르거나 Claude 가 지금 대화의 작업 폴더로 넘긴다). 경로는 저장소 설정 TASK_FOLDER_KEY 에 남는다.
- write_mcpb(dest): Claude 데스크톱 설치 파일(.mcpb). 열면 Claude Desktop 이 설치 창을 띄운다. 서버 코드는 담지 않고 이 PC 의 Python·pfa 를 가리킨다.
- write_desktop_config(config_path): 대안. claude_desktop_config.json 에 `pfa` 항목만 더하거나 바꾼다.
- desktop_config_candidates(): Claude Desktop 설정 파일이 있을 만한 자리(일반 판·스토어 판).

명령줄: python -m pfa.mcpserver.connect print [--restricted] | task-folder --out 폴더 | mcpb --out 파일
이 파일은 사용자 데이터(데이터 폴더, ~/.claude, Claude Desktop 설정)를 스스로 읽거나 쓰지 않는다. 쓰는 곳은 인자로 받은 경로뿐이다.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from .. import paths as pfa_paths
from .. import runtime

SERVER_NAME = "pfa"
TASK_FOLDER_KEY = "task_folder"   # 저장소 설정: 사용자가 앱에서 고른 예약 작업 폴더의 경로(없으면 아직 고르지 않음)
DESKTOP_CONFIG_NAME = "claude_desktop_config.json"
MCPB_VERSION = "0.1.0"

# 제한 모드(예약 실행)에 허용하는 도구 8개: server.py 의 제한 모드 등록 목록과 같다(시험이 확인한다)
RESTRICTED_TOOLS = ("get_status", "get_briefing", "search_posts", "get_interest_news", "get_posts", "check_answer", "save_summary", "rate_item")
DENY_RULES = ["Bash", "PowerShell", "WebFetch", "WebSearch", "Edit", "Write", "NotebookEdit", "Read", "Glob", "Grep"]


class ConnectError(RuntimeError):
    """사용자가 알아야 할 실패(깨진 설정 파일, 잘못된 위치 등). 문장은 그대로 보여 줘도 된다.
    code: 거절 사유(bad_path | missing_folder | home | claude_home | data_dir | foreign | not_empty | write_failed | refused). detail: 사유별 덧붙임."""

    def __init__(self, message: str, code: str = "refused", detail: dict | None = None):
        super().__init__(message)
        self.code = code
        self.detail = detail or {}


# ───────────────────────── 서버 항목 ─────────────────────────
def server_entry(restricted: bool = False, data_dir: Path | None = None) -> dict:
    """Claude 설정에 넣을 {"command", "args", "env"}. python.exe(입출력을 쓰는 서버라 창 없는 pythonw 가 아니다)와
    core 폴더(PYTHONPATH)는 runtime.locate() 로 정한다."""
    rt = runtime.locate()
    args = ["-m", "pfa.mcpserver"]
    if restricted:
        args.append("--restricted")
    if data_dir is not None:
        args += ["--data-dir", str(data_dir)]
    return {"command": str(rt.python), "args": args, "env": {"PYTHONPATH": str(rt.core_dir)}}


def desktop_entry(restricted: bool = False, data_dir: Path | None = None) -> dict:
    return server_entry(restricted, data_dir)


def stdio_entry(restricted: bool = False, data_dir: Path | None = None) -> dict:
    """Claude Code(.mcp.json·add-json)용: server_entry 에 "type": "stdio" 를 앞세운다."""
    return {"type": "stdio", **server_entry(restricted, data_dir)}


def _atomic_write(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"


# ───────────────────────── 예약 작업 폴더(사용자가 고른다) ─────────────────────────
TASK_FOLDER_FILES = (".mcp.json", ".claude/settings.json")   # PFA 가 그 폴더에 쓰는 것은 이 둘뿐이다


def user_home() -> Path:
    """사용자 홈 폴더(시험이 가짜 경로로 바꿔 끼운다)."""
    return Path.home()


def same_folder(a: Path, b: Path) -> bool:
    """같은 폴더를 가리키나(대소문자·구분자·연결을 풀어 비교). 풀지 못하면 글자로 비교한다."""
    def norm(p: Path) -> str:
        try:
            return os.path.normcase(str(p.resolve()))
        except OSError:
            return os.path.normcase(os.path.abspath(str(p)))
    return norm(a) == norm(b)


def _inside(a: Path, b: Path) -> bool:
    """a 가 b 와 같거나 b 안에 있나."""
    try:
        a.resolve().relative_to(b.resolve())
        return True
    except ValueError:
        return False


def task_folder_files(data_dir: Path | None = None) -> dict[str, str]:
    """{폴더 안의 상대 경로: 파일 내용}. 쓰기 전에도 내용을 시험·점검할 수 있게 따로 둔다."""
    mcp = {"mcpServers": {SERVER_NAME: stdio_entry(restricted=True, data_dir=data_dir)}}
    settings = {"permissions": {"defaultMode": "dontAsk", "allow": [f"mcp__{SERVER_NAME}__{t}" for t in RESTRICTED_TOOLS], "deny": list(DENY_RULES)}}
    return dict(zip(TASK_FOLDER_FILES, (_dump(mcp), _dump(settings))))


def _made_by_pfa(rel: str, path: Path) -> bool:
    """이미 있는 파일이 PFA 가 예약 작업 폴더에 쓴 것인가. 모양만이 아니라 PFA 만 쓰는 표시까지 본다(사용자가 직접 등록한 pfa 서버를 덮어쓰거나 지우지 않게):
    .mcp.json = 서버가 pfa 하나이고 그 항목이 stdio·`-m pfa.mcpserver --restricted`(실행 파일 경로는 PFA 를 옮기면 바뀌므로 보지 않는다),
    settings.json = permissions 뿐이고 defaultMode dontAsk, 허용이 모두 pfa 도구, 거부 규칙을 모두 담음. 읽지 못하면 아니다."""
    try:
        cur = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return False
    if not isinstance(cur, dict):
        return False
    if rel == ".mcp.json":
        servers = cur.get("mcpServers")
        if set(cur) != {"mcpServers"} or not isinstance(servers, dict) or set(servers) != {SERVER_NAME}:
            return False
        e = servers[SERVER_NAME]
        args = e.get("args") if isinstance(e, dict) else None
        return (isinstance(args, list) and e.get("type") == "stdio" and args[:2] == ["-m", "pfa.mcpserver"] and "--restricted" in args)
    perms = cur.get("permissions")
    if set(cur) != {"permissions"} or not isinstance(perms, dict):
        return False
    allow, deny = perms.get("allow"), perms.get("deny")
    return (perms.get("defaultMode") == "dontAsk" and isinstance(allow, list) and bool(allow)
            and all(isinstance(a, str) and a.startswith(f"mcp__{SERVER_NAME}__") for a in allow)
            and isinstance(deny, list) and set(DENY_RULES) <= set(deny))


def _claude_dir_inside(folder: Path) -> bool:
    """폴더 안의 .claude 가 폴더 밖을 가리키지 않는가(정션·연결이면 그 대상까지 풀어 본다). 아직 없으면 참."""
    return _inside(folder / ".claude", folder)


def task_folder_state(folder: Path) -> str:
    """고른 폴더가 지금 어떤가: ok(두 파일이 모두 PFA 가 만든 모양) | missing_folder(폴더가 없다: 지웠거나 옮겼다)
    | missing_files(PFA 설정 파일이 빠졌다) | foreign(PFA 가 만들지 않은 Claude 설정이 들어 있다)."""
    if not folder.is_dir():
        return "missing_folder"
    state = "ok"
    for rel in TASK_FOLDER_FILES:
        p = folder / rel
        if not p.is_file():
            state = "missing_files"
        elif not _made_by_pfa(rel, p):
            return "foreign"
    return state


def task_folder_ready(folder: Path) -> bool:
    return task_folder_state(folder) == "ok"


def remove_task_folder(folder: Path) -> list[str]:
    """예약 작업 폴더였던 곳에서 PFA 가 만든 설정 파일만 지운다(다른 폴더로 바꿨을 때). PFA 가 만들지 않은 파일과 폴더 자체는 두고,
    .claude 폴더는 비었을 때만 지운다. 지운 파일 경로를 돌려준다. 못 지운 것은 그대로 둔다."""
    folder = Path(folder)
    removed: list[str] = []
    claude_ok = _claude_dir_inside(folder)   # .claude 가 폴더 밖(예: ~/.claude)을 가리키면 그 안은 건드리지 않는다
    for rel in TASK_FOLDER_FILES:
        p = folder / rel
        if rel.startswith(".claude/") and not claude_ok:
            continue
        try:
            if p.is_file() and _made_by_pfa(rel, p):
                p.unlink()
                removed.append(str(p))
        except OSError:
            pass
    d = folder / ".claude"
    if claude_ok and not d.is_symlink() and not (hasattr(d, "is_junction") and d.is_junction()):
        try:
            d.rmdir()
        except OSError:
            pass
    return removed


def check_task_folder_place(folder: Path, *, data_dir: Path | None = None) -> None:
    """어떤 경우에도 예약 작업 폴더로 쓸 수 없는 자리를 거절한다: 절대 경로가 아님, 사용자 홈 폴더 자체·그 위 폴더(드라이브 루트 포함), ~/.claude 안,
    PFA 데이터 폴더와 겹침. (홈 폴더에 설정을 쓰면 ~/.claude 의 전역 설정에 거부 규칙이 들어갈 수 있다.)"""
    if not folder.is_absolute():
        raise ConnectError("폴더 경로 오류", "bad_path")
    home = user_home()
    if _inside(home, folder):
        raise ConnectError("홈 폴더나 그 위 폴더", "home")
    if _inside(folder, home / ".claude"):
        raise ConnectError("Claude 설정 폴더 안", "claude_home")
    data = Path(data_dir) if data_dir is not None else pfa_paths.data_dir()
    if _inside(folder, data) or _inside(data, folder):
        raise ConnectError("PFA 데이터 폴더와 겹치는 폴더", "data_dir")


def write_task_folder(dest: Path, *, data_dir: Path | None = None, overwrite: bool = False) -> dict:
    """고른 폴더를 예약 작업 폴더로 만든다: 두 파일(.mcp.json, .claude/settings.json)만 쓰고 다른 파일은 건드리지 않는다.
    폴더는 사용자가(또는 지금 대화의 작업 폴더로 Claude 가) 고른다(PFA 가 자리를 정하지 않는다). 자리 검사는 check_task_folder_place.
    두 파일 가운데 PFA 가 만들지 않은 것이 이미 있으면 거절한다(남의 Claude 설정에 거부 규칙을 덮어쓰지 않게).
    폴더 안의 .claude 가 폴더 밖을 가리키는 연결(정션)이면 거절한다(사용자의 ~/.claude 같은 곳에 쓰지 않게).
    overwrite=True 는 명령줄에서 사용자가 직접 시킬 때만 쓴다(앱은 쓰지 않는다). 돌려주는 것: {"folder", "files"}."""
    folder = Path(dest)
    check_task_folder_place(folder, data_dir=data_dir)
    files = task_folder_files(data_dir)
    if not _claude_dir_inside(folder):
        raise ConnectError("폴더 경로 오류", "bad_path")
    if not overwrite:
        for rel in files:
            p = folder / rel
            if p.exists() and not _made_by_pfa(rel, p):
                raise ConnectError("다른 Claude 설정이 있는 폴더", "foreign")
    # settings.json(거부 규칙)을 먼저 쓰고 .mcp.json(서버 등록)을 나중에 쓴다: 중간에 실패해도 규칙 없이 서버만 등록된 폴더가 남지 않게.
    # 실패하면 이번에 새로 만든 파일은 지운다(쓰지 못한 폴더는 저장하지 않으므로 아무도 치우지 않는다).
    written: list[str] = []
    created: list[Path] = []
    try:
        for rel in reversed(TASK_FOLDER_FILES):
            p = folder / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            existed = p.exists()
            _atomic_write(p, files[rel])
            if not existed:
                created.append(p)
            written.append(str(p))
    except OSError:
        for p in created:
            try:
                p.unlink()
            except OSError:
                pass
        raise
    return {"folder": str(folder), "files": written}


def _extra_entries(folder: Path) -> list[str]:
    """폴더 안에 PFA 가 쓴 두 파일과 그것만 든 .claude 폴더 말고 다른 것이 있으면 그 이름들(없으면 빈 목록)."""
    extra: list[str] = []
    try:
        for e in sorted(folder.iterdir(), key=lambda x: x.name):
            if e.name == ".mcp.json" and e.is_file():
                continue
            if e.name == ".claude" and e.is_dir() and not e.is_symlink():
                extra += [f".claude/{x.name}" for x in sorted(e.iterdir(), key=lambda x: x.name) if x.name != "settings.json" or not x.is_file()]
                continue
            extra.append(e.name)
    except OSError:
        raise ConnectError("폴더를 읽지 못함", "write_failed") from None
    return extra


def choose_task_folder(store, raw_path: str | Path, *, data_dir: Path | None = None, allow_nonempty: bool = True) -> dict:
    """예약 작업 폴더 정하기 한 벌: 검사 → 그 폴더에 두 파일 쓰기 → 경로를 저장소 설정(TASK_FOLDER_KEY)에 저장 → 앞 폴더가 따로 있었으면 거기서 PFA 가 만든 두 파일만 지우기.
    store 는 get(key, default)·put(key, value) 를 가진 저장소. 폴더는 만들지 않는다(없으면 거절). 거절은 ConnectError(code 로 사유).
    비어 있지 않은 폴더(PFA 파일 말고 다른 것이 있음)는 allow_nonempty=False 이면 쓰기 전에 code='not_empty' 로 거절한다
    (앱의 폴더 고르기는 사용자가 직접 고른 것이라 True, MCP 도구는 기본 False). 이미 정해 둔 폴더를 다시 부르면 비어 있는지 보지 않고 같은 값으로 다시 쓴다(멱등).
    돌려주는 것: {"folder", "files", "removed", "previous"}. 동시에 같은 폴더를 만지지 않게 하는 잠금은 부르는 쪽이 건다."""
    raw = str(raw_path or "").strip()
    if not raw or len(raw) > 1000:
        raise ConnectError("폴더 경로 없음", "bad_path")
    folder = Path(raw)
    check_task_folder_place(folder, data_dir=data_dir)
    if not folder.is_dir():
        raise ConnectError("없는 폴더", "missing_folder")
    v = store.get(TASK_FOLDER_KEY, None)
    cur = Path(v) if isinstance(v, str) and v else None
    if not allow_nonempty and not (cur is not None and same_folder(cur, folder)) and _claude_dir_inside(folder):
        # 남의 Claude 설정(foreign)은 비어 있지 않음보다 먼저 거절한다(아래 write_task_folder 가 거절): 미리 본다
        if task_folder_state(folder) != "foreign":
            extra = _extra_entries(folder)
            if extra:
                raise ConnectError("비어 있지 않은 폴더", "not_empty", {"contents": extra[:10], "more": max(0, len(extra) - 10)})
    try:
        r = write_task_folder(folder, data_dir=data_dir)
    except OSError:
        raise ConnectError("폴더에 쓰지 못함", "write_failed") from None
    store.put(TASK_FOLDER_KEY, str(folder))
    removed: list[str] = []
    if cur is not None and not same_folder(cur, folder):
        removed = remove_task_folder(cur)
    return {"folder": str(folder), "files": r["files"], "removed": removed, "previous": str(cur) if cur is not None else None}


# ───────────────────────── .mcpb 묶음 ─────────────────────────
_ENTRY_STUB = ('"""이 파일은 MCPB 규격이 요구하는 entry_point 자리표시자다. Claude Desktop 은 manifest.json 의 server.mcp_config(이 PC 의 Python 으로 '
               'pfa.mcpserver 실행)를 실행하며 이 파일은 실행하지 않는다. PFA 서버 코드는 이 묶음에 들어 있지 않다."""\n'
               'import sys\n\n'
               'sys.stderr.write("PFA MCP 서버는 이 묶음 안에 없습니다. PFA 를 설치한 PC 에서 묶음을 다시 만들어 설치해 주세요.\\n")\n'
               'sys.exit(1)\n')


def mcpb_manifest(data_dir: Path | None = None) -> dict:
    """묶음의 manifest.json 내용(MCPB 0.3). 이 PC 의 python.exe 와 core 폴더를 가리키는 일반 모드 서버 하나."""
    e = server_entry(restricted=False, data_dir=data_dir)
    return {
        "manifest_version": "0.3",
        "name": SERVER_NAME,
        "display_name": "PFA",
        "version": MCPB_VERSION,
        "description": "이 PC 에 설치된 PFA(텔레그램 채널 브리핑 앱)를 Claude 가 도구로 부릅니다. 서버 코드는 묶음이 아니라 이 PC 의 PFA 에 있습니다.",
        "long_description": ("이 묶음은 PFA 서버를 담고 있지 않습니다. PFA 를 설치한 이 PC 의 Python 으로 `python -m pfa.mcpserver` 를 실행하는 정보만 담았습니다. "
                             "PFA 를 옮기거나 지웠으면 이 묶음을 다시 만들어 설치해야 합니다. 설치 뒤 Claude 에게 \"PFA 설정해 줘\" 라고 하면 "
                             "남은 설정을 대화로 안내합니다."),
        "author": {"name": "PFA"},
        "server": {
            "type": "python",
            "entry_point": "server/entry.py",
            "mcp_config": {"command": e["command"], "args": e["args"], "env": e["env"]},
        },
        "compatibility": {"platforms": ["win32"]},
    }


def write_mcpb(dest: Path, *, data_dir: Path | None = None) -> Path:
    """dest(.mcpb) 파일을 만든다. zip 안에는 manifest.json 과 자리표시자 entry_point 하나뿐이다."""
    dest = Path(dest)
    if dest.suffix.lower() != ".mcpb":
        raise ConnectError("묶음 파일의 확장자는 .mcpb 여야 합니다.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    stamp = (2026, 1, 1, 0, 0, 0)
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for name, text in (("manifest.json", _dump(mcpb_manifest(data_dir))), ("server/entry.py", _ENTRY_STUB)):
                info = zipfile.ZipInfo(name, stamp)
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, text.encode("utf-8"))
        os.replace(tmp, dest)
    finally:
        if tmp.exists():
            tmp.unlink()
    return dest


# ───────────────────────── Claude Desktop 설정 파일(대안) ─────────────────────────
def desktop_config_candidates(env: dict | None = None) -> list[Path]:
    """claude_desktop_config.json 이 있을 만한 자리: 일반 판 %APPDATA%\\Claude\\, 스토어 판 %LOCALAPPDATA%\\Packages\\Claude_*\\LocalCache\\Roaming\\Claude\\.
    파일이 있는지는 따지지 않는다(이미 있는 스토어 판 패키지 폴더만 나열). 이 함수는 파일 안을 읽지 않는다."""
    e = os.environ if env is None else env
    out: list[Path] = []
    appdata = e.get("APPDATA")
    if appdata:
        out.append(Path(appdata) / "Claude" / DESKTOP_CONFIG_NAME)
    local = e.get("LOCALAPPDATA")
    if local:
        pk = Path(local) / "Packages"
        try:
            pkgs = sorted(p for p in pk.glob("Claude_*") if p.is_dir())
        except OSError:
            pkgs = []
        out += [p / "LocalCache" / "Roaming" / "Claude" / DESKTOP_CONFIG_NAME for p in pkgs]
    return out


def write_desktop_config(config_path: Path, *, data_dir: Path | None = None) -> dict:
    """config_path(claude_desktop_config.json)의 mcpServers.pfa 만 더하거나 바꾼다. 다른 항목은 그대로 둔다.
    파일이 있으면 쓰기 전에 옆에 사본(<이름>.pfa-backup-<시각>)을 남긴다. 깨진 JSON 이면 고치지 않고 ConnectError.
    이미 같은 내용이면 아무것도 쓰지 않는다. 돌려주는 것: {"path", "action": added|updated|unchanged|created, "backup"}."""
    p = Path(config_path)
    entry = server_entry(restricted=False, data_dir=data_dir)
    if not p.parent.is_dir():
        raise ConnectError(f"설정 파일이 들어갈 폴더가 없습니다: {p.parent}. Claude Desktop 을 한 번 실행한 뒤 다시 하세요.")
    existed = p.is_file()
    if existed:
        try:
            raw = p.read_text(encoding="utf-8-sig")
            cfg = json.loads(raw) if raw.strip() else {}
        except (OSError, ValueError) as ex:
            raise ConnectError(f"설정 파일을 읽지 못했습니다(JSON 이 깨졌을 수 있음). 고치지 않았습니다: {p} ({type(ex).__name__})") from None
        if not isinstance(cfg, dict):
            raise ConnectError(f"설정 파일의 최상위가 객체가 아닙니다. 고치지 않았습니다: {p}")
    else:
        cfg = {}
    servers = cfg.get("mcpServers")
    if servers is None:
        servers = cfg["mcpServers"] = {}
    if not isinstance(servers, dict):
        raise ConnectError(f"설정 파일의 mcpServers 가 객체가 아닙니다. 고치지 않았습니다: {p}")
    prev = servers.get(SERVER_NAME)
    if prev == entry:
        return {"path": str(p), "action": "unchanged", "backup": None}
    servers[SERVER_NAME] = entry
    backup = None
    if existed:
        backup = p.with_name(f"{p.name}.pfa-backup-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}")
        shutil.copy2(p, backup)
    _atomic_write(p, _dump(cfg))
    action = "created" if not existed else ("added" if prev is None else "updated")
    return {"path": str(p), "action": action, "backup": str(backup) if backup else None}


# ───────────────────────── 명령줄 ─────────────────────────
def _add_json_lines(entry: dict) -> list[str]:
    """Claude Code 에 등록하는 한 줄(cmd·PowerShell 용: 큰따옴표를 \\\" 로). PowerShell 은 `claude --% mcp …` 로 쓴다."""
    body = json.dumps(entry, ensure_ascii=False, separators=(",", ":")).replace('"', '\\"')
    return [f'claude mcp add-json -s user {SERVER_NAME} "{body}"']


def _cmd_print(a: argparse.Namespace) -> int:
    data = Path(a.data_dir) if a.data_dir else None
    cfg = {"mcpServers": {SERVER_NAME: server_entry(a.restricted, data)}}
    print(json.dumps(cfg, ensure_ascii=False, indent=2))
    print()
    print("# Claude Code 에 등록(cmd 에서는 그대로, PowerShell 에서는 `claude` 바로 뒤에 --% 를 넣는다):")
    for ln in _add_json_lines(stdio_entry(a.restricted, data)):
        print(ln)
    return 0


def _cmd_task_folder(a: argparse.Namespace) -> int:
    r = write_task_folder(Path(a.out).resolve(), data_dir=Path(a.data_dir) if a.data_dir else None, overwrite=a.overwrite)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0


def _cmd_mcpb(a: argparse.Namespace) -> int:
    p = write_mcpb(Path(a.out), data_dir=Path(a.data_dir) if a.data_dir else None)
    print(str(p))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m pfa.mcpserver.connect", description="PFA MCP 서버를 Claude 에 붙이는 파일 만들기")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("print", help="Claude 설정에 넣을 JSON 과 Claude Code 등록 한 줄을 출력")
    p1.add_argument("--restricted", action="store_true", help="제한 모드(예약 작업용) 서버")
    p1.add_argument("--data-dir", help="데이터 폴더를 따로 지정")
    p1.set_defaults(fn=_cmd_print)
    p2 = sub.add_parser("task-folder", help="고른 폴더에 PFA 설정 파일 두 개 쓰기(예약 작업 폴더로 만들기)")
    p2.add_argument("--out", required=True, help="예약 작업 폴더로 쓸 폴더")
    p2.add_argument("--overwrite", action="store_true", help="그 폴더에 PFA 가 만들지 않은 Claude 설정이 있어도 덮어쓴다")
    p2.add_argument("--data-dir", help="데이터 폴더를 따로 지정")
    p2.set_defaults(fn=_cmd_task_folder)
    p3 = sub.add_parser("mcpb", help="Claude 데스크톱 설치 파일(.mcpb) 만들기")
    p3.add_argument("--out", required=True, help="만들 파일(.mcpb)")
    p3.add_argument("--data-dir", help="데이터 폴더를 따로 지정")
    p3.set_defaults(fn=_cmd_mcpb)
    a = ap.parse_args(argv)
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    try:
        return a.fn(a)
    except ConnectError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
