"""데이터 폴더와 그 안의 파일 경로. 앱(코어), 수집기, MCP 서버가 같은 폴더를 가리키도록 한 곳에서 정한다.

폴더: 환경변수 PFA_DATA_DIR, 없으면 %LOCALAPPDATA%\\PFA.
관심 지도 파일: 환경변수 PFA_INTERESTS_PATH, 없으면 <데이터 폴더>/interests.yaml.
환경변수는 `resolve()` 를 부를 때마다 읽는다(모듈을 불러올 때 한 번 굳히지 않는다).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def data_dir(env: dict | None = None) -> Path:
    e = os.environ if env is None else env
    return Path(e.get("PFA_DATA_DIR") or Path(e.get("LOCALAPPDATA", Path.home())) / "PFA")


@dataclass(frozen=True)
class Paths:
    data_dir: Path
    db: Path               # pfa.db
    interests: Path        # 관심 지도
    session_base: Path     # Telethon 이 .session 을 붙인다
    session_file: Path     # telegram.session
    channels_file: Path    # 옛 채널 선택. 처음 한 번 저장소로 옮기고 읽지 않는다
    lock: Path             # core.lock

    @property
    def session_journal(self) -> Path:
        return self.data_dir / "telegram.session-journal"


def resolve(directory: Path | str | None = None, env: dict | None = None) -> Paths:
    """directory 를 주면 그 폴더(시험·도구용), 아니면 환경변수로 정한다."""
    e = os.environ if env is None else env
    d = Path(directory) if directory is not None else data_dir(e)
    return Paths(
        data_dir=d,
        db=d / "pfa.db",
        interests=Path(e.get("PFA_INTERESTS_PATH") or d / "interests.yaml"),
        session_base=d / "telegram",
        session_file=d / "telegram.session",
        channels_file=d / "channels.json",
        lock=d / "core.lock",
    )
