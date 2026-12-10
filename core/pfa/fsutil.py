"""설정 파일 쓰기: 임시 파일에 다 쓴 뒤 바꿔치기(os.replace). 쓰다 실패해도 원본은 그대로 남는다."""
from __future__ import annotations

import os
import time
from pathlib import Path

REPLACE_WAIT_SECONDS = 2.0


def replace_file(tmp: Path, dst: Path, wait: float | None = None) -> None:
    """다 쓴 임시 파일을 dst 자리에 바꿔 넣는다. Windows 는 그 순간 다른 쪽(같은 코어의 다른 스레드, 백신 검사, 다른 프로그램)이
    dst 를 열고 있으면 바꾸기를 PermissionError 로 거절한다. 읽기는 잠깐이라 조금 기다렸다 다시 바꾼다(관심을 바꾼 직후 항목 수가 사라지던 원인)."""
    end = time.monotonic() + (REPLACE_WAIT_SECONDS if wait is None else wait)
    while True:
        try:
            os.replace(tmp, dst)
            return
        except PermissionError:
            if time.monotonic() >= end:
                raise
            time.sleep(0.02)


def atomic_write_text(path: Path, text: str, wait: float | None = None) -> None:
    """임시 파일(<이름>.tmp)에 쓰고 바꿔 넣는다. 쓰기나 바꾸기가 실패하면 임시 파일을 지우고 원본은 건드리지 않는다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        replace_file(tmp, path, wait)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
