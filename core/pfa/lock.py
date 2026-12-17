"""코어 잠금: 같은 데이터 폴더를 쓰는 코어가 둘 뜨지 않게(앱 + 브라우저 방식 서버 등).
파일 잠금은 프로세스가 끝나면 운영체제가 푼다. 상태(fh, held)는 클래스에 둔다(프로세스에 하나)."""
from __future__ import annotations

import os
from pathlib import Path

IS_WINDOWS = os.name == "nt"


class CoreLock:
    fh = None
    held = False

    @classmethod
    def acquire(cls, lock_file: Path | str) -> bool:
        lock_file = Path(lock_file)
        lock_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            fh = open(lock_file, "a+b")
        except OSError:
            return False
        try:
            if IS_WINDOWS:
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        cls.fh, cls.held = fh, True
        return True

    @classmethod
    def release(cls) -> None:
        if cls.fh is not None:
            try:
                if IS_WINDOWS:
                    import msvcrt
                    cls.fh.seek(0)
                    msvcrt.locking(cls.fh.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            cls.fh.close()
        cls.fh, cls.held = None, False


# ── 수집기와 앱 사이의 비켜 주기 ──
# 창 없는 수집기(collector.py)는 잠금을 쥔 동안 running_file 을 둔다. 그때 켜진 앱은 stop_file 을 만들어 비켜 달라고 하고 잠깐 기다린다.
# 수집기는 하던 일을 멈추고 잠금을 푼다(그 시각 칸의 브리핑은 앱이 만든다). 두 파일은 잠금 파일 옆에 둔다.
def running_file(lock_file: Path | str) -> Path:
    return Path(lock_file).with_name("collector.running")


def stop_file(lock_file: Path | str) -> Path:
    return Path(lock_file).with_name("collector.stop")


def mark(path: Path) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(os.getpid()), encoding="ascii")
        return True
    except OSError:
        return False


def unmark(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass
