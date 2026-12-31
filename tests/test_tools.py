import json

import pytest

from dart_qa.dart import Company, DartError, match_companies
from dart_qa.search import Hit
from dart_qa.tools import (
    MAX_RESULTS,
    Toolbox,
    ToolError,
    compute_ratios,
    describe_change,
    format_won,
    get_financials,
    search_reports,
)


def test_format_won():
    assert format_won(333_605_938_000_000) == "333조 6,059억원"
    assert format_won(-417_012_000_000) == "-4,170억원"
    assert format_won(2_000_000_000_000) == "2조원"
    assert format_won(12_345_678) == "12,345,678원"
    assert format_won(None) is None


def test_describe_change():
    assert describe_change(110, 100) == {"change_pct": 10.0}
    assert describe_change(-5, 10) == {"change": "적자전환"}
    assert describe_change(5, -10) == {"change": "흑자전환"}
    assert describe_change(-20, -10) == {"change": "적자 폭 확대"}
    assert describe_change(-5, -10) == {"change": "적자 폭 축소"}
    assert describe_change(5, 0) == {}
    assert describe_change(None, 1) == {}


def row(account, current, previous, basis="연결"):
    return {
        "account": account,
        "statement": "손익계산서",
        "basis": basis,
        "current_period": "제 72 기",
        "current": current,
        "previous_period": "제 71 기",
        "previous": previous,
        "before_previous": None,
        "currency": "KRW",
        "rcept_no": "20260316001116",
    }


class FakeDart:
    def __init__(self, companies, rows):
        self.companies, self.rows = companies, rows

    def find_company(self, query):
        return match_companies(self.companies, query)

    def key_accounts(self, corp_code, year):
        return self.rows


CJ = Company("00635134", "CJ제일제당", "097950")
ROWS = [
    row("매출액", 27_342_600_000_000, 27_239_700_000_000),
    row("당기순이익(손실)", -417_000_000_000, 345_900_000_000),
    row("당기순이익(손실)", -417_000_000_000, 345_900_000_000),  # 같은 계정이 두 번 오는 경우
    row("매출액", 1, 1, basis="별도"),
]


def test_get_financials_formats_and_compares():
    result = get_financials(FakeDart([CJ], ROWS), "CJ제일제당", 2025)
    assert result["basis"] == "연결"
    assert result["source"] == "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260316001116"
    assert [a["account"] for a in result["accounts"]] == ["매출액", "당기순이익(손실)"]  # 별도 행과 중복은 빠진다
    sales, profit = result["accounts"]
    assert sales["current"] == "27조 3,426억원"
    assert sales["change_pct"] == 0.4
    assert profit["current"] == "-4,170억원"
    assert profit["change"] == "적자전환"
    assert profit["current_won"] == -417_000_000_000


def account(name, current, previous):
    return {"account": name, "current_won": current, "previous_won": previous}


def test_compute_ratios_from_hyundai_numbers():
    # 현대자동차 2025 사업보고서 (연결, 백만원 단위를 원으로): 본문에도 영업이익률 6.2%, 1.9%p 하락으로 나온다
    accounts = [
        account("매출액", 186_254_472_000_000, 175_231_200_000_000),
        account("영업이익", 11_467_851_000_000, 14_239_600_000_000),
        account("당기순이익(손실)", 10_364_775_000_000, 13_229_908_000_000),
        account("부채총계", 241_196_612_000_000, 219_522_500_000_000),
        account("자본총계", 127_648_237_000_000, 120_275_900_000_000),
    ]
    ratios = {r["ratio"]: r for r in compute_ratios(accounts)}
    assert ratios["영업이익률"] == {
        "ratio": "영업이익률",
        "formula": "영업이익 ÷ 매출액 × 100",
        "current_pct": 6.2,
        "previous_pct": 8.1,
        "change_pp": -1.9,
    }
    assert ratios["순이익률"]["current_pct"] == 5.6
    assert ratios["부채비율"]["current_pct"] == 189.0


def test_compute_ratios_skips_missing_or_meaningless():
    assert compute_ratios([account("매출액", 100, 100)]) == []  # 분자 계정이 없다
    no_equity = [account("부채총계", 100, 100), account("자본총계", -50, 10)]  # 자본잠식이면 부채비율이 뜻이 없다
    assert compute_ratios(no_equity) == []
    first_year = [account("영업수익", 200, None), account("영업이익(손실)", 30, None)]  # 이름이 다른 계정, 전기 없음
    assert compute_ratios(first_year) == [
        {"ratio": "영업이익률", "formula": "영업이익 ÷ 매출액 × 100", "current_pct": 15.0, "previous_pct": None}
    ]


def test_get_financials_includes_ratios():
    rows = ROWS + [row("영업이익", 1_233_600_000_000, 1_452_100_000_000)]
    result = get_financials(FakeDart([CJ], rows), "CJ제일제당", 2025)
    ratios = {r["ratio"]: r for r in result["ratios"]}
    assert ratios["영업이익률"]["current_pct"] == 4.5
    assert ratios["순이익률"]["current_pct"] == -1.5


def test_get_financials_falls_back_to_separate_statements():
    rows = [row("매출액", 100_000_000_000, 90_000_000_000, basis="별도")]
    assert get_financials(FakeDart([CJ], rows), "097950", 2025)["basis"] == "별도"


def test_get_financials_explains_what_went_wrong():
    two = [Company("00126380", "삼성전자", "005930"), Company("00126371", "삼성전기", "009150")]
    with pytest.raises(ToolError, match="찾지 못했습니다"):
        get_financials(FakeDart([CJ], ROWS), "없는회사", 2025)
    with pytest.raises(ToolError, match="여러 곳"):
        get_financials(FakeDart(two, ROWS), "삼성", 2025)
    with pytest.raises(ToolError, match="자료가 DART에 없습니다"):
        get_financials(FakeDart([CJ], []), "CJ제일제당", 2025)


class FakeIndex:
    def __init__(self):
        self.calls = []

    def search(self, query, company=None, k=5):
        self.calls.append((query, company, k))
        return [Hit(0.9, "1-0000", "CJ제일제당", "IV. 이사의 경영진단 및 분석의견 > 2. 개요", "본문", "https://dart/1")]


def test_search_reports_limits_k_and_keeps_sources():
    index = FakeIndex()
    result = search_reports(index, "순손실 이유", "CJ제일제당", k=50)
    assert index.calls == [("순손실 이유", "CJ제일제당", MAX_RESULTS)]
    assert result["results"][0] == {
        "rank": 1,
        "company": "CJ제일제당",
        "section": "IV. 이사의 경영진단 및 분석의견 > 2. 개요",
        "source": "https://dart/1",
        "text": "본문",
    }


def test_toolbox_returns_json_on_success():
    toolbox = Toolbox(dart=FakeDart([CJ], ROWS), index=FakeIndex())
    content, is_error = toolbox.run("get_financials", {"company": "CJ제일제당", "year": 2025})
    assert not is_error
    assert json.loads(content)["company"] == "CJ제일제당"


@pytest.mark.parametrize(
    "name, tool_input, expected",
    [
        ("unknown_tool", {}, "모르는 도구"),
        ("get_financials", {"company": "CJ제일제당"}, "'year' 값이 필요합니다"),
        ("get_financials", {"company": "CJ제일제당", "year": 1999}, "사이여야 합니다"),
        ("get_financials", {"company": " ", "year": 2025}, "'company' 값이 필요합니다"),
        ("search_reports", {"query": "전망", "company": "카카오"}, "만 됩니다"),
    ],
)
def test_toolbox_reports_bad_input_as_tool_errors(name, tool_input, expected):
    toolbox = Toolbox(dart=FakeDart([CJ], ROWS), index=FakeIndex())
    content, is_error = toolbox.run(name, tool_input)
    assert is_error
    assert expected in content


def test_toolbox_never_leaks_exception_messages():
    class BrokenDart(FakeDart):
        def key_accounts(self, corp_code, year):
            raise RuntimeError("GET https://opendart.fss.or.kr/api/x?crtfc_key=SECRET failed")

    content, is_error = Toolbox(dart=BrokenDart([CJ], ROWS)).run("get_financials", {"company": "CJ제일제당", "year": 2025})
    assert is_error
    assert "SECRET" not in content
    assert "RuntimeError" in content


def test_toolbox_passes_dart_errors_through():
    class LimitedDart(FakeDart):
        def key_accounts(self, corp_code, year):
            raise DartError("020", "요청 제한을 초과하였습니다.")

    content, is_error = Toolbox(dart=LimitedDart([CJ], ROWS)).run("get_financials", {"company": "CJ제일제당", "year": 2025})
    assert is_error
    assert "요청 제한" in content
