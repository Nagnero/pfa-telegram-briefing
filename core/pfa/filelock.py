"""파일 하나를 읽고-고쳐-쓰는 동안 다른 프로세스·스레드가 끼어들지 못하게 하는 잠금(<파일>.lock 을 연다).
관심 지도(settings.save_interests, MCP 서버의 update_interests·undo_change)와 MCP 변경 기록이 같은 잠금을 쓴다.
같은 스레드가 안에서 다시 잡아도 된다(재진입). 기다리다 timeout 을 넘기면 LockTimeout."""
from __future__ import annotations

import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

IS_WINDOWS = os.name == "nt"
_guard = threading.Lock()
_local: dict[str, threading.RLock] = {}
_depth = threading.local()


class LockTimeout(Exception):
    pass


def _rlock(key: str) -> threading.RLock:
    with _guard:
        return _local.setdefault(key, threading.RLock())


def _try_os_lock(fh) -> bool:
    try:
        if IS_WINDOWS:
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _os_unlock(fh) -> None:
    try:
        if IS_WINDOWS:
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass


@contextmanager
def locked(target: Path | str, timeout: float = 10.0) -> Iterator[None]:
    """target 파일 옆의 <이름>.lock 을 잡는다. 폴더가 없으면 잠금 없이 지나간다(쓰는 쪽이 폴더를 만든다)."""
    path = Path(target)
    lock_path = path.with_name(path.name + ".lock")
    key = str(lock_path).lower()
    r = _rlock(key)
    end = time.monotonic() + timeout
    if not r.acquire(timeout=timeout):
        raise LockTimeout(str(path.name))
    depth = getattr(_depth, "d", None)
    if depth is None:
        depth = _depth.d = {}
    fh = None
    try:
        if depth.get(key, 0) == 0 and lock_path.parent.is_dir():
            fh = open(lock_path, "a+b")
            while not _try_os_lock(fh):
                if time.monotonic() >= end:
                    fh.close()
                    fh = None
                    raise LockTimeout(str(path.name))
                time.sleep(0.02)
        depth[key] = depth.get(key, 0) + 1
        try:
            yield
        finally:
            depth[key] -= 1
    finally:
        if fh is not None:
            _os_unlock(fh)
            fh.close()
        r.release()
