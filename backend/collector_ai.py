"""창 없는 수집기(core/pfa/collector.py)가 요약 담당 '앱'일 때 쓰는 AI 와 알림.

앱 서버(server.py)의 함수를 그대로 쓴다(서버는 띄우지 않는다). 그래서 앱이 꺼져 있을 때 만든 브리핑도 앱이 켜져 있을 때와 같다:
이 PC 에 로그인된 claude·codex CLI 를 같은 격리 옵션으로 부르고, 설정의 AI 순서·모델을 따르고, 같은 웹훅으로 알린다.
수집기가 데이터 폴더(PFA_DATA_DIR)를 정한 뒤에 이 모듈을 불러온다(server 가 불러올 때 한 번 읽는다).
"""
from __future__ import annotations

import logging
from typing import Any, Callable

import server
import winjob

log = logging.getLogger("pfa.collector.ai")


def attach(st: Any) -> tuple[Callable[..., dict], Callable[[], list], Callable[[int], None]]:
    """(AI 호출기, 쓸 AI 목록, 알림 보내기). st 는 수집기가 연 저장소."""
    winjob.bind_self()          # 수집기가 끝나면(앱에 비켜 줄 때 포함) 도는 중인 claude -p·codex exec 도 운영체제가 함께 끝낸다
    server.Core.store = st      # 알림이 수집기의 저장소를 쓴다(같은 파일을 한 프로세스에서 두 번 열지 않는다)
    if not server.FAKE_LLM:
        # 앱은 화면이 AI 줄을 그릴 때 설치·로그인을 확인해 둔다. 수집기는 화면이 없으니 켜 둔 AI 만 여기서 한 번 확인한다
        # (로그인 안 된 AI 를 빼고, Codex 는 이 계정이 쓸 수 있는 모델 목록을 받는다)
        s = server.load_llm_settings()
        for pid in s["order"]:
            if not s["enabled"].get(pid):
                continue
            status = server.provider_status(pid)
            server.LLM.status[pid] = status
            log.info("AI %s: 설치 %s · 로그인 %s", pid, bool(status.get("installed")), bool(status.get("logged_in")))
    return server.llm_caller, server.brief_backends, server.notify_run
