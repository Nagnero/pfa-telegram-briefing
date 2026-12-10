"""PFA 코어: 저장소·수집·검색·브리핑·대화·일정.

화면과의 연결(HTTP 경로, 파이프)은 아직 backend/server.py·bridge.py 에 있고, 이 패키지를 불러 쓴다.
의존 방향: store ← text ← (collect, search) ← briefing ← chat, schedule. 이 패키지는 server 를 모른다.
텔레그램 클라이언트와 LLM 호출은 바깥에서 넘겨받는다(시험에서는 testing.py 의 가짜).
"""
