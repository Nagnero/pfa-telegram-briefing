"""출력에서 비밀을 가린다: 웹훅 주소, 봇 토큰, 텔레그램 api_hash·세션 문자열, 데이터 폴더 경로, 사용자 폴더 경로(C:\\Users\\<이름>).
도구 출력(글 발췌 포함)과 오류 문장은 모두 이 함수를 거친다. 글 속에 그런 값이 있어도 가린다."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

MASK = "[가림]"
USER_DIR = "<사용자 폴더>"
_PATTERNS = [
    re.compile(r"https?://(?:[\w-]+\.)*(?:discord(?:app)?\.com/api/(?:v\d+/)?webhooks|hooks\.slack\.com/(?:services|workflows)|webhook\.office\.com|"
               r"api\.telegram\.org/bot)[^\s\"'<>)\]]*", re.I),
    re.compile(r"(?<![\w:])\d{6,12}:[A-Za-z0-9_-]{30,}(?![\w-])"),          # 텔레그램 봇 토큰
    re.compile(r"(?<![0-9A-Za-z])[0-9a-fA-F]{32}(?![0-9A-Za-z])"),            # api_hash 꼴(32자리 16진수)
    re.compile(r"(?<![\w-])1[A-Za-z0-9_+/-]{200,}={0,2}"),                    # Telethon 세션 문자열 꼴
    re.compile(r"[\w.-]*telegram\.session(?:-journal)?", re.I),
]
# 사용자 폴더 경로는 이름 부분만 가리고 뒤는 둔다(C:\Users\<이름>\AppData\… → <사용자 폴더>\AppData\…)
_USER_PATHS = [
    re.compile(r"[A-Za-z]:[\\/]+(?:Users|사용자)[\\/]+[^\\/\s\"'<>|:*?]+", re.I),
    re.compile(r"(?<![\w.])/(?:Users|home)/[^/\s\"'<>|:*?]+"),
]


def _forms(v: str) -> list[str]:
    return [v, v.replace("\\", "/"), v.replace("/", "\\")] if len(v) >= 6 else []


class Scrubber:
    def __init__(self, data_dir: Path | str | None = None, extra: list[str] | None = None):
        self.literals: list[tuple[str, str]] = []     # (찾을 값, 바꿀 말)
        if data_dir is not None:
            for v in _forms(str(data_dir)):
                self.literals.append((v, "<PFA 데이터 폴더>"))
        for v in (str(Path.home()), os.environ.get("USERPROFILE", "")):
            for f in _forms(v):
                self.literals.append((f, USER_DIR))
        for v in extra or []:
            if v and len(v) >= 4:
                self.literals.append((v, MASK))
        self.literals = sorted(set(self.literals), key=lambda x: -len(x[0]))

    def text(self, s: str) -> str:
        low = s.lower()
        for lit, rep in self.literals:
            if lit.lower() in low:
                s = re.sub(re.escape(lit), lambda _m, r=rep: r, s, flags=re.I)
                low = s.lower()
        for p in _PATTERNS:
            s = p.sub(MASK, s)
        for p in _USER_PATHS:
            s = p.sub(USER_DIR, s)
        return s

    def __call__(self, obj: Any) -> Any:
        if isinstance(obj, str):
            return self.text(obj)
        if isinstance(obj, dict):
            return {k: self(v) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [self(v) for v in obj]
        return obj
