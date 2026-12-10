"""PFA MCP 서버를 Claude 에 연결하는 파일을 만든다. 경로는 손으로 쓰지 않고 `pfa.runtime` 이 알아낸 값을 쓴다.

- server_entry(restricted, data_dir): Claude 설정에 넣을 {"command", "args", "env"}.
- write_task_folder(dest): Claude 예약 작업 전용 폴더(.mcp.json = 제한 모드 서버 하나, .claude/settings.json = 허용 8개·거부 규칙).
- write_mcpb(dest): Claude Desktop 이 열면 설치 창을 띄우는 묶음 파일(.mcpb). 서버 코드는 담지 않고 이 PC 의 Python·pfa 를 가리킨다.
- write_desktop_config(config_path): 대안. claude_desktop_config.json 에 `pfa` 항목만 더하거나 바꾼다.
- desktop_config_candidates(): Claude Desktop 설정 파일이 있을 만한 자리(일반 판·스토어 판).

명령줄: python -m pfa.mcpserver.connect print [--restricted] | task-folder [--out 폴더] | mcpb --out 파일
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
TASK_FOLDER_ENV = "PFA_TASK_FOLDER"
TASK_FOLDER_NAME = "PFA-claude"
TASK_FOLDER_HINT = "%LOCALAPPDATA%\\" + TASK_FOLDER_NAME      # 사용자에게 보여 줄 때(사용자 이름이 든 실제 경로를 내보내지 않으려고)
DESKTOP_CONFIG_NAME = "claude_desktop_config.json"
MCPB_VERSION = "0.1.0"

# 제한 모드(예약 실행)에 허용하는 도구 8개: server.py 의 제한 모드 등록 목록과 같다(시험이 확인한다)
RESTRICTED_TOOLS = ("get_status", "get_briefing", "search_posts", "get_interest_news", "get_posts", "check_answer", "save_summary", "rate_item")
DENY_RULES = ["Bash", "PowerShell", "WebFetch", "WebSearch", "Edit", "Write", "NotebookEdit", "Read", "Glob", "Grep"]


class ConnectError(RuntimeError):
    """사용자가 알아야 할 실패(깨진 설정 파일, 잘못된 위치 등). 문장은 그대로 보여 줘도 된다."""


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


# ───────────────────────── 예약 작업 전용 폴더 ─────────────────────────
def default_task_folder(env: dict | None = None) -> Path:
    """예약 작업 전용 폴더. 환경변수 PFA_TASK_FOLDER, 없으면 %LOCALAPPDATA%\\PFA-claude. 데이터 폴더(%LOCALAPPDATA%\\PFA) 밖이다."""
    e = os.environ if env is None else env
    if e.get(TASK_FOLDER_ENV):
        return Path(e[TASK_FOLDER_ENV])
    base = e.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / TASK_FOLDER_NAME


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
    return {".mcp.json": _dump(mcp), ".claude/settings.json": _dump(settings)}


def write_task_folder(dest: Path | None = None, *, data_dir: Path | None = None) -> dict:
    """예약 작업 전용 폴더를 만든다(이미 있으면 두 파일의 내용을 맞춰 덮어쓴다). 다른 파일은 건드리지 않는다.
    데이터 폴더 안이거나 데이터 폴더를 품은 곳은 거절한다. 돌려주는 것: {"folder", "files"}."""
    folder = Path(dest) if dest is not None else default_task_folder()
    data = pfa_paths.data_dir()
    if _inside(folder, data) or _inside(data, folder):
        raise ConnectError("예약 작업 전용 폴더는 PFA 데이터 폴더 밖에 있어야 합니다(데이터 폴더와 겹치지 않는 폴더를 고르세요).")
    written = []
    for rel, text in task_folder_files(data_dir).items():
        p = folder / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(p, text)
        written.append(str(p))
    return {"folder": str(folder), "files": written}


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
        "long_description": ("이 묶음은 PFA 서버를 담고 있지 않습니다. PFA 를 설치한 이 PC 의 Python 으로 `python -m pfa.mcpserver` 를 실행하는 연결 정보입니다. "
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
    r = write_task_folder(Path(a.out) if a.out else None, data_dir=Path(a.data_dir) if a.data_dir else None)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0


def _cmd_mcpb(a: argparse.Namespace) -> int:
    p = write_mcpb(Path(a.out), data_dir=Path(a.data_dir) if a.data_dir else None)
    print(str(p))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m pfa.mcpserver.connect", description="PFA MCP 서버를 Claude 에 연결하는 파일 만들기")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("print", help="Claude 설정에 넣을 JSON 과 Claude Code 등록 한 줄을 출력")
    p1.add_argument("--restricted", action="store_true", help="제한 모드(예약 작업용) 서버")
    p1.add_argument("--data-dir", help="데이터 폴더를 따로 지정")
    p1.set_defaults(fn=_cmd_print)
    p2 = sub.add_parser("task-folder", help="예약 작업 전용 폴더 만들기(기본 %%LOCALAPPDATA%%\\PFA-claude 또는 PFA_TASK_FOLDER)")
    p2.add_argument("--out", help="만들 폴더(없으면 기본 위치)")
    p2.add_argument("--data-dir", help="데이터 폴더를 따로 지정")
    p2.set_defaults(fn=_cmd_task_folder)
    p3 = sub.add_parser("mcpb", help="Claude Desktop 설치 묶음(.mcpb) 만들기")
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
