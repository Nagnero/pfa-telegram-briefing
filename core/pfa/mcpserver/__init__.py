"""PFA MCP 서버: Claude 같은 범용 에이전트가 PFA 를 도구로 부른다(stdio 만, 열린 포트 없음).

실행: python -m pfa.mcpserver [--restricted] [--data-dir 폴더]
앱·수집기와 같은 데이터 폴더(DB·설정 파일)를 읽고 쓴다. 마이그레이션은 하지 않는다(스키마가 다르면 앱을 한 번 켜라고 알린다).
이 패키지의 이름이 SDK 의 `mcp` 와 겹치지 않게 mcpserver 로 했다. 설계: docs/00-concept.md 13절.
"""
SERVER_NAME = "pfa"
