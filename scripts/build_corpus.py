"""대상 회사 8곳의 사업보고서 본문을 검색용 청크로 만든다.

1. 재무 숫자를 조회한 공시와 같은 공시(접수번호)를 고른다 (결정 11번).
2. 공시 원본(zip)을 받아 본문 XML에서 'II. 사업의 내용'과 'IV. 이사의 경영진단 및 분석의견'만 꺼낸다.
3. 소제목별로 최대 800자 청크로 자른다.
4. data/processed/chunks.jsonl에 한 줄에 청크 하나씩 저장하고, 회사별 통계를 출력한다.

실행: python scripts/build_corpus.py
"""

from __future__ import annotations

import json
import re
from itertools import groupby
from statistics import median

from dart_qa.chunking import chunk_lines
from dart_qa.companies import TARGETS
from dart_qa.dart import PROJECT_ROOT, DartClient
from dart_qa.report import main_document, parse_report, select_sections

YEAR = 2025
OUT = PROJECT_ROOT / "data" / "processed" / "chunks.jsonl"
SOURCE_URL = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcept_no}"
# 파서가 모르는 태그가 글자로 새어 나왔는지 보는 검사 (예: <NEW-TAG ATTR="...">)
UNKNOWN_TAG = re.compile(r'</?[A-Z][A-Z0-9\-]*\s+[A-Z]+="')


def annual_report_rcept_no(dart: DartClient, corp_code: str, year: int) -> str:
    """재무 숫자를 가져온 사업보고서의 접수번호. 숫자와 본문이 같은 공시에서 나오게 한다."""
    numbers = {row["rcept_no"] for row in dart.key_accounts(corp_code, year)}
    if len(numbers) != 1:
        raise RuntimeError(f"{corp_code} {year}년: 사업보고서 접수번호가 하나가 아닙니다 {sorted(numbers)}")
    return numbers.pop()


def main() -> None:
    records = []
    with DartClient() as dart:
        for target in TARGETS:
            company = dart.find_company(target.stock_code)[0]
            rcept_no = annual_report_rcept_no(dart, company.corp_code, YEAR)
            xml_text = main_document(dart.document(rcept_no), rcept_no)
            blocks = select_sections(parse_report(xml_text))

            chunks = []  # (목차 경로, 청크 글자)
            for path, group in groupby(blocks, key=lambda b: b.path):
                section = " > ".join(p for p in path if p)
                chunks += [(section, text) for text in chunk_lines([b.text for b in group])]

            for i, (section, text) in enumerate(chunks):
                records.append(
                    {
                        "id": f"{rcept_no}-{i:04d}",
                        "company": target.name,
                        "stock_code": target.stock_code,
                        "corp_code": company.corp_code,
                        "year": YEAR,
                        "report": "사업보고서",
                        "rcept_no": rcept_no,
                        "section": section,
                        "text": text,
                        "url": SOURCE_URL.format(rcept_no=rcept_no),
                    }
                )

            lengths = [len(text) for _, text in chunks]
            table_share = sum(b.kind == "table" for b in blocks) / len(blocks)
            unknown = sum(bool(UNKNOWN_TAG.search(text)) for _, text in chunks)
            print(
                f"{target.name} [{rcept_no}] 줄 {len(blocks):,}개(표 행 {table_share:.0%}) → "
                f"청크 {len(chunks):,}개, 길이 중앙값 {median(lengths):.0f}자 · 최대 {max(lengths)}자"
                + (f" · 모르는 태그 의심 {unknown}개" if unknown else "")
            )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"\n청크 {len(records):,}개 → {OUT.relative_to(PROJECT_ROOT).as_posix()}")


if __name__ == "__main__":
    main()
