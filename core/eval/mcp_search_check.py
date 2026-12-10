"""검색 회귀 스크립트: python core/eval/search_eval.py --sample 의 질문을 MCP 도구 search_posts 로 다시 묻고 순위를 견준다.
출력: 같은 순위인 문항 수/전체, 다른 문항이 있으면 질문과 두 순위. 종료 코드 0 = 모두 같음.
실행: python core/eval/mcp_search_check.py   (임시 폴더에 꾸민 표본 저장소를 만든다. 실제 데이터는 읽지 않는다)"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE))
sys.path.insert(0, str(CORE / "tests"))


def main() -> int:
    import test_mcp_search_eval as T
    with tempfile.TemporaryDirectory() as d:
        import os
        os.environ.pop("PFA_INTERESTS_PATH", None)
        r = T.compare(Path(d))
    print(f"search_posts 순위가 평가와 같은 문항: {r['same']}/{r['n']}")
    for q, want, got in r["rows"]:
        if want != got:
            print(f"  다름: {q}\n    평가 {want}\n    서버 {got}")
    return 0 if r["same"] == r["n"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
