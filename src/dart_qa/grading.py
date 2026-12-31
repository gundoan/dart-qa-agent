"""평가 답안 자동 채점.

질문마다 정한 확인 항목(check)으로 답을 본다.
- amounts: 답에 이 금액이 있어야 한다 (±0.1%). "186조 2,545억원", "186.3조 원", "1,327,791백만원"을 읽는다.
- percents: 답에 이 비율이 있어야 한다 (±0.1%p). 부호와 '증가/감소' 표현은 보지 않는다.
- keywords: 묶음마다 그 안의 낱말 하나 이상이 답에 있어야 한다.
- lead: 답의 첫머리(결론 자리)에 이 낱말 중 하나가 있어야 한다. 비교 질문에서 고른 답을 본다.
- review: 자동 판정만으로 정하지 않고 사람이 읽어서 정한다 (함정 질문).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from dart_qa.tools import format_won

AMOUNT_TOLERANCE = 0.001  # 금액은 ±0.1%
PERCENT_TOLERANCE = 0.1  # 비율은 ±0.1%p
LEAD_CHARS = 150  # 결론을 찾는 답의 첫머리 길이

_NUMBER = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_JO = re.compile(rf"({_NUMBER})\s*조(?:\s*({_NUMBER})\s*억)?")
_EOK = re.compile(rf"({_NUMBER})\s*억")
_MILLION_WON = re.compile(rf"({_NUMBER})\s*백만\s*원")
_PERCENT = re.compile(rf"({_NUMBER})\s*%")
_MARKDOWN = re.compile(r"[*#>`_|]")


def _number(text: str) -> float:
    return float(text.replace(",", ""))


def find_amounts(text: str) -> list[float]:
    """답에 나온 원화 금액을 모두 찾는다 (원 단위, 부호 없이)."""
    found: list[float] = []
    rest = list(text)
    for m in _JO.finditer(text):
        value = _number(m.group(1)) * 1e12
        if m.group(2):
            value += _number(m.group(2)) * 1e8
        found.append(value)
        rest[m.start() : m.end()] = " " * (m.end() - m.start())  # '조 ...억'의 억을 다시 세지 않게 지운다
    rest_text = "".join(rest)
    found += [_number(m.group(1)) * 1e8 for m in _EOK.finditer(rest_text)]
    found += [_number(m.group(1)) * 1e6 for m in _MILLION_WON.finditer(rest_text)]
    return found


def find_percents(text: str) -> list[float]:
    return [_number(m.group(1)) for m in _PERCENT.finditer(text)]


def has_amount(found: list[float], target: float) -> bool:
    return any(abs(value - abs(target)) <= abs(target) * AMOUNT_TOLERANCE for value in found)


def has_percent(found: list[float], target: float) -> bool:
    return any(abs(value - abs(target)) <= PERCENT_TOLERANCE + 1e-9 for value in found)


def lead(text: str) -> str:
    """마크다운 기호를 걷어낸 답의 첫머리."""
    return " ".join(_MARKDOWN.sub(" ", text).split())[:LEAD_CHARS]


@dataclass
class Grade:
    verdict: str  # pass, fail, review(사람이 읽고 정한다)
    missing: list[str] = field(default_factory=list)  # 답에서 찾지 못한 항목


def grade(answer: str, check: dict) -> Grade:
    missing: list[str] = []
    amounts = find_amounts(answer)
    percents = find_percents(answer)
    for target in check.get("amounts", []):
        if not has_amount(amounts, target):
            missing.append(f"금액 {format_won(int(target))}")
    for target in check.get("percents", []):
        if not has_percent(percents, target):
            missing.append(f"비율 {target}%")
    for group in check.get("keywords", []):
        if not any(word in answer for word in group):
            missing.append("핵심어 " + "/".join(group))
    leads = check.get("lead")
    if leads and not any(word in lead(answer) for word in leads):
        missing.append("결론 " + "/".join(leads))
    if check.get("review"):
        return Grade("review", missing)
    return Grade("pass" if not missing else "fail", missing)
