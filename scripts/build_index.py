"""사업보고서 청크를 임베딩해 Qdrant 인덱스를 만들고, 예시 질문으로 검색이 되는지 확인한다.

먼저 python scripts/build_corpus.py로 청크를 만들어 둬야 한다.
처음 실행할 때 임베딩 모델(BAAI/bge-m3, 약 2.3GB)을 내려받는다.

실행: python scripts/build_index.py
"""

from __future__ import annotations

import time

from dart_qa.dart import PROJECT_ROOT
from dart_qa.search import INDEX_PATH, ReportIndex, load_chunks

# 검색이 제대로 되는지 눈으로 확인할 예시: (회사 필터, 질문)
EXAMPLES = [
    ("CJ제일제당", "2025년에 당기순손실을 낸 이유는?"),
    ("삼성전자", "메모리 반도체 시장 전망은?"),
    ("현대자동차", "영업이익이 줄어든 이유는?"),
    (None, "수주 잔고가 많은 조선사는?"),
]


def main() -> None:
    chunks = load_chunks()
    started = time.perf_counter()
    with ReportIndex.open() as index:
        print(f"임베딩 모델 불러오기: {time.perf_counter() - started:.0f}초")

        started = time.perf_counter()

        def progress(done: int, total: int) -> None:
            print(f"\r임베딩 {done}/{total} ({time.perf_counter() - started:.0f}초)", end="", flush=True)

        index.build(chunks, on_progress=progress)
        minutes = (time.perf_counter() - started) / 60
        print(f"\n인덱스 완료: 청크 {index.count()}개, {minutes:.1f}분 → {INDEX_PATH.relative_to(PROJECT_ROOT).as_posix()}")

        for company, question in EXAMPLES:
            started = time.perf_counter()
            hits = index.search(question, company=company, k=3)
            ms = (time.perf_counter() - started) * 1000
            print(f"\n[{company or '전체'}] {question} ({ms:.0f}ms)")
            for hit in hits:
                preview = hit.text.replace("\n", " ")[:70]
                print(f"  {hit.score:.3f} {hit.company} | {hit.section} | {preview}...")


if __name__ == "__main__":
    main()
