from dart_qa.report import Block, decode, main_document, parse_report, select_sections


def texts(blocks: list[Block]) -> list[str]:
    return [b.text for b in blocks]


def section(body: str, title: str = "II. 사업의 내용") -> str:
    return f'<SECTION-1 ACLASS="MANDATORY"><TITLE ATOC="Y">{title}</TITLE>\n{body}\n</SECTION-1>'


def test_reads_what_the_standard_xml_parser_rejects():
    # 실제 사업보고서에서 표준 XML 파서를 멈추게 한 것들
    body = """
<P>R&D 투자를 늘렸습니다.</P>
<P>< TV 시장점유율 추이 ></P>
<P USERMARK="B"><Manufacturing Excellence></P>
<TABLE><COLGROUP><COL/><COL/></COLGROUP>
<TR><TE ENG=""Snow Corporation" VALIGN="MIDDLE">스노우</TE><TD>지분 100%</TD></TR>
</TABLE>"""
    assert texts(parse_report(section(body))) == [
        "R&D 투자를 늘렸습니다.",
        "< TV 시장점유율 추이 >",
        "<Manufacturing Excellence>",
        "스노우 | 지분 100%",
    ]


def test_blocks_carry_their_section_path():
    doc = section(
        """<LIBRARY>
<SECTION-2><TITLE>1. 사업의 개요</TITLE><P>개요 문단</P></SECTION-2>
<SECTION-2><TITLE>2. 주요 제품</TITLE><P>제품 문단</P></SECTION-2>
</LIBRARY>"""
    )
    blocks = parse_report(doc)
    assert blocks == [
        Block(("II. 사업의 내용", "1. 사업의 개요"), "개요 문단", "text"),
        Block(("II. 사업의 내용", "2. 주요 제품"), "제품 문단", "text"),
    ]


def test_select_sections_keeps_business_and_md_and_a_only():
    doc = "".join(
        [
            section("<P>개요</P>", "I. 회사의 개요"),
            section("<P>사업</P>", "II. 사업의 내용"),
            section("<P>재무</P>", "III. 재무에 관한 사항"),
            section("<P>경영진단</P>", "IV. 이사의 경영진단 및 분석의견"),
        ]
    )
    assert texts(select_sections(parse_report(doc))) == ["사업", "경영진단"]


def test_spans_on_their_own_lines_become_separate_lines():
    # 소제목 SPAN과 본문 SPAN은 원문에서 줄이 나뉘어 있다. 줄 안의 SPAN은 문장 일부라 이어 붙인다.
    body = """<P>
<SPAN USERMARK="F-14 B">가. 주요 제품 매출</SPAN>
<SPAN>스마트폰과 <SPAN>TV</SPAN>를 팝니다.</SPAN>
</P>"""
    assert texts(parse_report(section(body))) == ["가. 주요 제품 매출", "스마트폰과 TV를 팝니다."]


def test_table_rows_become_cell_lines():
    body = """<TABLE BORDER="1"><COLGROUP><COL/><COL/><COL/></COLGROUP>
<THEAD><TR><TH>구분</TH><TH>2025년</TH><TH>2024년</TH></TR></THEAD>
<TBODY>
<TR><TD>매출</TD><TD><P>1,000</P></TD><TD>900</TD></TR>
<TR><TD>기타</TD><TD></TD><TD>5</TD></TR>
<TR><TD></TD><TD></TD><TD></TD></TR>
</TBODY></TABLE>"""
    blocks = parse_report(section(body))
    assert texts(blocks) == ["구분 | 2025년 | 2024년", "매출 | 1,000 | 900", "기타 |  | 5"]
    assert {b.kind for b in blocks} == {"table"}


def test_single_column_table_is_read_as_paragraphs():
    # 열이 하나인 표는 문단과 다른 표를 담는 상자로 쓰인다.
    body = """<TABLE><COLGROUP><COL/></COLGROUP><TBODY><TR><TD>
<P>가. 연결회사의 개요</P>
<P>회사는 1969년에 설립되었습니다.</P>
<TABLE><COLGROUP><COL/><COL/></COLGROUP><TBODY><TR><TD>미주</TD><TD>SEA</TD></TR></TBODY></TABLE>
</TD></TR></TBODY></TABLE>"""
    blocks = parse_report(section(body))
    assert [(b.text, b.kind) for b in blocks] == [
        ("가. 연결회사의 개요", "text"),
        ("회사는 1969년에 설립되었습니다.", "text"),
        ("미주 | SEA", "table"),
    ]


def test_image_file_names_are_dropped():
    body = """<P>앞 문단</P>
<IMAGE><IMG WIDTH="600">대표이사 서명.jpg</IMG><IMG-CAPTION>그림 설명</IMG-CAPTION></IMAGE>
<IMG WIDTH="1"/>
<P>뒤 문단</P>"""
    assert texts(parse_report(section(body))) == ["앞 문단", "그림 설명", "뒤 문단"]


def test_entities_are_decoded_but_lone_ampersands_stay():
    body = "<P>A&amp;B, 1 &lt; 2, M&A</P>"
    assert texts(parse_report(section(body))) == ["A&B, 1 < 2, M&A"]


def test_decode_uses_declared_encoding():
    data = '<?xml version="1.0" encoding="euc-kr"?><P>한글</P>'.encode("euc-kr")
    assert "한글" in decode(data)


def test_main_document_prefers_the_rcept_no_file():
    files = {
        "20260310002820.xml": "<P>본문</P>".encode("utf-8"),
        "20260310002820_00760.xml": ("<P>감사보고서</P>" * 100).encode("utf-8"),
    }
    assert main_document(files, "20260310002820") == "<P>본문</P>"
