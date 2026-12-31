"""질문 대상 회사 8곳. 업종이 겹치지 않게 골랐다 (이유: docs/decisions.md 7번)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Target:
    stock_code: str
    name: str
    industry: str


TARGETS = [
    Target("005930", "삼성전자", "전자·반도체"),
    Target("005380", "현대자동차", "자동차"),
    Target("373220", "LG에너지솔루션", "2차전지"),
    Target("068270", "셀트리온", "바이오"),
    Target("035420", "NAVER", "인터넷 플랫폼"),
    Target("012450", "한화에어로스페이스", "방산·항공우주"),
    Target("329180", "HD현대중공업", "조선"),
    Target("097950", "CJ제일제당", "식품"),
]
