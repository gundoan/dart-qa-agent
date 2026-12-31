"""질문으로 사업보고서 청크를 검색해 본다. 먼저 scripts/build_index.py로 인덱스를 만들어 둬야 한다.

실행 예:
    python scripts/search.py "순손실을 낸 이유" --company CJ제일제당
    python scripts/search.py "수주 잔고" -k 3
"""

from __future__ import annotations

import argparse

from dart_qa.companies import TARGETS
from dart_qa.search import ReportIndex


def main() -> None:
    parser = argparse.ArgumentParser(description="사업보고서 청크 검색")
    parser.add_argument("query", help="질문")
    parser.add_argument("--company", choices=[t.name for t in TARGETS], help="이 회사 청크 안에서만 찾기")
    parser.add_argument("-k", type=int, default=5, help="결과 개수 (기본 5)")
    args = parser.parse_args()

    with ReportIndex.open() as index:
        for rank, hit in enumerate(index.search(args.query, company=args.company, k=args.k), start=1):
            print(f"[{rank}] 유사도 {hit.score:.3f} · {hit.company} · {hit.section}")
            print(hit.url)
            print(hit.text)
            print()


if __name__ == "__main__":
    main()
