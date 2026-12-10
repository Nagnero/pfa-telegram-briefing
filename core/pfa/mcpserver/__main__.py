"""python -m pfa.mcpserver [--restricted] [--data-dir 폴더] [--log-file 파일]  (stdio)"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m pfa.mcpserver", description="PFA MCP 서버(stdio)")
    ap.add_argument("--restricted", action="store_true", help="제한 모드(예약 실행용): 설정을 바꾸는 도구를 등록하지 않는다")
    ap.add_argument("--data-dir", help="데이터 폴더(없으면 PFA_DATA_DIR, 그것도 없으면 %%LOCALAPPDATA%%\\PFA)")
    ap.add_argument("--log-file", help="로그 파일(UTF-8). 없으면 stderr")
    a = ap.parse_args(argv)
    # Windows 기본 인코딩(cp949)에서 한글 로그가 깨지지 않게
    for s in (sys.stderr,):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    if a.log_file:
        logging.basicConfig(filename=a.log_file, encoding="utf-8", level=logging.INFO, force=True,
                            format="%(asctime)s %(levelname)s %(name)s %(message)s")
    else:
        logging.basicConfig(level=logging.WARNING, force=True, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    from .. import paths
    from .config import Config
    from .server import build_server
    # --data-dir 을 주면 관심 지도 경로도 그 폴더에서 정한다(환경변수 PFA_INTERESTS_PATH 가 다른 폴더의 실제 파일을 가리키지 않게)
    cfg = Config(paths.resolve(Path(a.data_dir), env={}) if a.data_dir else paths.resolve(None), restricted=a.restricted)
    build_server(cfg).run()


if __name__ == "__main__":
    main()
