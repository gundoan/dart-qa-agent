"""에이전트가 부르는 도구 두 개: 재무 숫자 조회(DART)와 사업보고서 검색(RAG). (결정 16번)

- get_financials: 재무제표 주요계정. 숫자는 도구가 계산까지 끝내서 준다
  (조·억 표기, 전년 대비 증감률, 흑자·적자 전환, 영업이익률·순이익률·부채비율). 모델이 숫자를 옮기거나
  계산하다 틀리는 일을 줄이려는 것이다. 비율은 평가에서 찾은 문제 때문에 넣었다 (결정 21번).
- search_reports: 사업보고서 본문 검색. 결과마다 목차와 원문 링크가 붙어 출처로 쓴다.

도구 결과는 모델이 읽을 JSON 글자로 돌려준다. 잘못된 입력이나 자료 없음은 오류 결과(is_error)로 알려,
모델이 다른 방법을 시도하게 한다.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from dart_qa.companies import TARGETS
from dart_qa.dart import DartClient, DartError

SEARCH_COMPANIES = [t.name for t in TARGETS]
MIN_YEAR = 2015  # DART 재무제표 API가 주는 첫 사업연도
MAX_RESULTS = 10
SOURCE_URL = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcept_no}"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_financials",
        "description": (
            "DART에 공시된 사업보고서(연간)의 재무제표 주요계정을 조회한다: 매출액, 영업이익, 법인세차감전 순이익, "
            "당기순이익, 자산·부채·자본총계 등. 재무 숫자가 필요한 질문이면 반드시 이 도구로 숫자를 가져온다. "
            "상장사 전체를 조회할 수 있다. 연결 재무제표를 우선하고, 없으면 별도 재무제표를 준다. "
            "금액은 '27조 3,426억원'처럼 읽기 쉬운 표기와 원 단위 정수로 주고, 전년 대비 증감률과 "
            "흑자·적자 전환, 영업이익률·순이익률·부채비율(당기·전기·%p 변화)도 계산해 준다. "
            "증감률과 비율은 직접 계산하지 말고 이 값을 그대로 쓴다."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "company": {"type": "string", "description": "회사 이름이나 6자리 종목코드. 예: 삼성전자, 005930"},
                "year": {"type": "integer", "description": "사업연도. 예: 2025"},
            },
            "required": ["company", "year"],
        },
    },
    {
        "name": "search_reports",
        "description": (
            "2025 사업연도 사업보고서 본문에서 질문과 관련된 부분을 찾는다. 실적이 왜 늘거나 줄었는지, "
            "무슨 사업을 하는지, 시장 전망, 위험 요인처럼 설명이 필요한 질문에 쓴다. 검색 범위는 '사업의 내용'과 "
            "'이사의 경영진단 및 분석의견'이다. 검색어에 회사 이름과 연도를 넣으면 더 정확하다. "
            "여러 회사를 비교할 때는 회사마다 따로 검색한다. 결과마다 목차와 원문 링크가 붙는다."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "검색어. 예: 현대자동차 2025년 영업이익 감소 원인"},
                "company": {
                    "type": "string",
                    "enum": SEARCH_COMPANIES,
                    "description": "이 회사 자료 안에서만 찾는다. 질문이 한 회사에 관한 것이면 넣는다.",
                },
                "k": {"type": "integer", "description": f"가져올 결과 수. 기본 5, 최대 {MAX_RESULTS}"},
            },
            "required": ["query"],
        },
    },
]


class ToolError(Exception):
    """모델에게 그대로 보여 줄 오류: 잘못된 입력, 찾는 자료 없음 등."""


def format_won(amount: int | None) -> str | None:
    """원 단위 금액을 '333조 6,059억원'처럼 바꾼다. 억 원 아래는 반올림하고, 1억 원이 안 되면 원 단위로 쓴다."""
    if amount is None:
        return None
    eok = round(amount / 100_000_000)
    if eok == 0:
        return f"{amount:,}원"
    sign = "-" if eok < 0 else ""
    jo, rest = divmod(abs(eok), 10_000)
    if jo and rest:
        return f"{sign}{jo:,}조 {rest:,}억원"
    if jo:
        return f"{sign}{jo:,}조원"
    return f"{sign}{rest:,}억원"


def describe_change(current: int | None, previous: int | None) -> dict[str, Any]:
    """전년 대비 변화. 부호가 바뀌거나 둘 다 손실이면 증감률 대신 말로 알려 준다 (그때의 %는 오해를 부른다)."""
    if current is None or previous is None or previous == 0:
        return {}
    if previous > 0 and current < 0:
        return {"change": "적자전환"}
    if previous < 0 and current > 0:
        return {"change": "흑자전환"}
    if previous < 0 and current < 0:
        return {"change": "적자 폭 확대" if current < previous else "적자 폭 축소"}
    return {"change_pct": round((current - previous) / previous * 100, 1)}


# 도구가 계산해 주는 비율: (이름, 분자 계정, 분모 계정 후보, 식). 계정 이름은 앞부분으로 찾는다
# ('영업이익'은 '영업이익(손실)'도, '당기순이익'은 '당기순이익(손실)'도 찾는다).
RATIOS = [
    ("영업이익률", ("영업이익",), ("매출액", "영업수익", "수익(매출액)"), "영업이익 ÷ 매출액 × 100"),
    ("순이익률", ("당기순이익",), ("매출액", "영업수익", "수익(매출액)"), "당기순이익 ÷ 매출액 × 100"),
    ("부채비율", ("부채총계",), ("자본총계",), "부채총계 ÷ 자본총계 × 100"),
]


def _find_account(accounts: list[dict], prefixes: tuple[str, ...]) -> dict | None:
    for prefix in prefixes:
        for a in accounts:
            if a["account"].startswith(prefix):
                return a
    return None


def _percent(numerator: int | None, denominator: int | None) -> float | None:
    if numerator is None or denominator is None or denominator <= 0:  # 매출이나 자본이 0 이하면 비율이 뜻이 없다
        return None
    return round(numerator / denominator * 100, 1)


def compute_ratios(accounts: list[dict]) -> list[dict[str, Any]]:
    """영업이익률·순이익률·부채비율을 당기와 전기로 계산한다. 계정이 없거나 분모가 0 이하면 그 비율은 뺀다."""
    ratios = []
    for name, numerators, denominators, formula in RATIOS:
        num, den = _find_account(accounts, numerators), _find_account(accounts, denominators)
        if num is None or den is None:
            continue
        current = _percent(num["current_won"], den["current_won"])
        if current is None:
            continue
        previous = _percent(num["previous_won"], den["previous_won"])
        item: dict[str, Any] = {"ratio": name, "formula": formula, "current_pct": current, "previous_pct": previous}
        if previous is not None:
            item["change_pp"] = round(current - previous, 1)
        ratios.append(item)
    return ratios


def get_financials(dart: DartClient, company: str, year: int) -> dict[str, Any]:
    found = dart.find_company(company)
    if not found:
        raise ToolError(f"'{company}'에 해당하는 상장사를 찾지 못했습니다. 회사 이름이나 6자리 종목코드로 다시 조회하세요.")
    if len(found) > 1:
        names = ", ".join(f"{c.name}({c.stock_code})" for c in found[:10])
        raise ToolError(f"'{company}'에 해당하는 회사가 여러 곳입니다: {names}. 정확한 이름이나 종목코드로 다시 조회하세요.")
    corp = found[0]
    rows = dart.key_accounts(corp.corp_code, year)
    if not rows:
        raise ToolError(f"{corp.name}의 {year}년 사업보고서 재무 자료가 DART에 없습니다.")

    basis = "연결" if any(r["basis"] == "연결" for r in rows) else "별도"
    rows = [r for r in rows if r["basis"] == basis]
    accounts, seen = [], set()
    for r in rows:
        if r["account"] in seen:  # 같은 계정이 두 번 오는 회사가 있다 (예: 삼성전자의 당기순이익)
            continue
        seen.add(r["account"])
        accounts.append(
            {
                "account": r["account"],
                "current": format_won(r["current"]),
                "previous": format_won(r["previous"]),
                **describe_change(r["current"], r["previous"]),
                "current_won": r["current"],
                "previous_won": r["previous"],
            }
        )
    return {
        "company": corp.name,
        "stock_code": corp.stock_code,
        "report": f"{year}년 사업보고서",
        "basis": basis,
        "current_period": rows[0]["current_period"],
        "previous_period": rows[0]["previous_period"],
        "accounts": accounts,
        "ratios": compute_ratios(accounts),
        "source": SOURCE_URL.format(rcept_no=rows[0]["rcept_no"]),
    }


def search_reports(index, query: str, company: str | None = None, k: int = 5) -> dict[str, Any]:
    if company is not None and company not in SEARCH_COMPANIES:
        raise ToolError(f"사업보고서 검색은 {', '.join(SEARCH_COMPANIES)}만 됩니다.")
    k = max(1, min(k, MAX_RESULTS))
    hits = index.search(query, company=company, k=k)
    return {
        "query": query,
        "company": company,
        "results": [
            {"rank": rank, "company": h.company, "section": h.section, "source": h.url, "text": h.text}
            for rank, h in enumerate(hits, start=1)
        ],
    }


class Toolbox:
    """도구를 실행한다. DART 클라이언트와 검색 인덱스는 처음 쓸 때 한 번만 연다."""

    def __init__(self, dart: DartClient | None = None, index=None):
        self._dart = dart
        self._index = index

    @property
    def dart(self) -> DartClient:
        if self._dart is None:
            self._dart = DartClient()
        return self._dart

    @property
    def index(self):
        if self._index is None:
            from dart_qa.search import ReportIndex  # 임베딩 모델을 불러오는 데 10초쯤 걸려서 쓸 때만

            self._index = ReportIndex.open()
        return self._index

    def warm_up(self) -> None:
        """시간을 잴 때 모델 불러오는 시간이 섞이지 않도록 미리 연다."""
        _ = self.dart, self.index

    def close(self) -> None:
        if self._dart is not None:
            self._dart.close()
        if self._index is not None:
            self._index.close()

    def run(self, name: str, tool_input: dict[str, Any]) -> tuple[str, bool]:
        """도구를 실행해 (결과 글자, 오류 여부)를 돌려준다."""
        try:
            if name == "get_financials":
                result = get_financials(self.dart, _text(tool_input, "company"), _year(tool_input))
            elif name == "search_reports":
                result = search_reports(
                    self.index, _text(tool_input, "query"), tool_input.get("company"), _int(tool_input, "k", 5)
                )
            else:
                raise ToolError(f"모르는 도구입니다: {name}")
        except ToolError as e:
            return str(e), True
        except DartError as e:  # DartError 메시지에는 API 키가 들어가지 않는다 (결정 6번)
            return f"DART 조회 중 오류가 났습니다: {e}", True
        except Exception as e:  # 다른 예외 메시지에는 요청 URL(= API 키)이 섞일 수 있어 종류만 알린다
            return f"도구 실행 중 오류가 났습니다 ({type(e).__name__}).", True
        return json.dumps(result, ensure_ascii=False), False


def _text(tool_input: dict[str, Any], key: str) -> str:
    value = tool_input.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ToolError(f"'{key}' 값이 필요합니다.")
    return value.strip()


def _int(tool_input: dict[str, Any], key: str, default: int) -> int:
    value = tool_input.get(key, default)
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ToolError(f"'{key}'는 정수여야 합니다.") from None


def _year(tool_input: dict[str, Any]) -> int:
    if "year" not in tool_input:
        raise ToolError("'year' 값이 필요합니다. 예: 2025")
    year = _int(tool_input, "year", 0)
    if not MIN_YEAR <= year <= date.today().year:
        raise ToolError(f"'year'는 {MIN_YEAR}~{date.today().year} 사이여야 합니다.")
    return year
