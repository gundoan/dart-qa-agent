from dart_qa.dart import (
    Company,
    _error_from_xml,
    match_companies,
    normalize_name,
    parse_amount,
    parse_corp_codes,
)


def test_parse_amount():
    assert parse_amount("1,234,567") == 1234567
    assert parse_amount("-1,000") == -1000
    assert parse_amount(" 42 ") == 42
    assert parse_amount("") is None
    assert parse_amount("-") is None
    assert parse_amount(None) is None


SAMPLE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<result>
  <list>
    <corp_code>00126380</corp_code>
    <corp_name>삼성전자</corp_name>
    <stock_code>005930</stock_code>
    <modify_date>20240101</modify_date>
  </list>
  <list>
    <corp_code>00434003</corp_code>
    <corp_name>다코</corp_name>
    <stock_code> </stock_code>
    <modify_date>20170630</modify_date>
  </list>
</result>""".encode("utf-8")


def test_parse_corp_codes_keeps_only_listed():
    companies = parse_corp_codes(SAMPLE_XML)
    assert companies == [Company("00126380", "삼성전자", "005930")]


def test_normalize_name():
    assert normalize_name("삼성전자(주)") == normalize_name("삼성전자")
    assert normalize_name("주식회사 카카오") == normalize_name("카카오")
    assert normalize_name("naver") == "NAVER"


COMPANIES = [
    Company("00126380", "삼성전자", "005930"),
    Company("00126371", "삼성전기", "009150"),
    Company("00266961", "NAVER", "035420"),
]


def test_match_by_stock_code():
    assert match_companies(COMPANIES, "005930") == [COMPANIES[0]]


def test_exact_name_wins_over_partial():
    # '삼성전자'는 정확히 같은 이름이 있으니 삼성전기는 빠진다.
    assert match_companies(COMPANIES, "삼성전자") == [COMPANIES[0]]


def test_partial_name_returns_all_candidates():
    assert match_companies(COMPANIES, "삼성") == COMPANIES[:2]


def test_name_match_ignores_case():
    assert match_companies(COMPANIES, "naver") == [COMPANIES[2]]


def test_error_from_xml_reads_status():
    # zip 대신 오류 XML이 오면 상태 코드와 메시지를 꺼낸다.
    content = "<result><status>014</status><message>파일이 존재하지 않습니다.</message></result>".encode("utf-8")
    error = _error_from_xml(content)
    assert error.status == "014"
    assert error.message == "파일이 존재하지 않습니다."


def test_error_from_xml_handles_garbage():
    assert _error_from_xml(b"not xml").status == "?"
