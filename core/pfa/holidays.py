"""국내 증시 휴장일(주말 제외). 정한 시각의 자동 브리핑을 이 날에는 만들지 않는다(설정 > 브리핑 > 휴장일 건너뛰기).

KRX 휴장일 공지를 해마다 옮겨 적는다. 지금 목록은 공휴일·대체공휴일 규정(2023 개정: 부처님오신날·성탄절 대체공휴일 포함),
선거일, 근로자의 날, 연말 휴장으로 만든 것이고 KRX 공지 원문과는 대조하지 않았다. 목록에 없는 해는 주말만 건너뛴다.
"""
from __future__ import annotations

from datetime import date

KRX_HOLIDAYS: set[date] = {
    # 2026
    date(2026, 1, 1), date(2026, 2, 16), date(2026, 2, 17), date(2026, 2, 18), date(2026, 3, 2), date(2026, 5, 1),
    date(2026, 5, 5), date(2026, 5, 25), date(2026, 6, 3), date(2026, 8, 17), date(2026, 9, 24), date(2026, 9, 25),
    date(2026, 10, 5), date(2026, 10, 9), date(2026, 12, 25), date(2026, 12, 31),
    # 2027
    date(2027, 1, 1), date(2027, 2, 8), date(2027, 2, 9), date(2027, 3, 1), date(2027, 5, 5), date(2027, 5, 13),
    date(2027, 8, 16), date(2027, 9, 14), date(2027, 9, 15), date(2027, 9, 16), date(2027, 10, 4), date(2027, 10, 11),
    date(2027, 12, 27), date(2027, 12, 31),
}


def market_closed(d: date) -> bool:
    return d.weekday() >= 5 or d in KRX_HOLIDAYS
