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
