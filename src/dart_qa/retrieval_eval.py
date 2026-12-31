"""검색 품질 평가: 정답 근거가 든 청크가 검색 결과 몇 번째에 나오는지 잰다. (결정 23번)

답 채점(grading.py)은 최종 답만 본다. 여기서는 그 앞 단계인 검색만 따로 본다:
search_reports가 돌려준 청크 안에 답의 근거가 있었는가.

정답 청크는 eval/retrieval_gold.jsonl에 사람이 정해 둔 근거 구절로 판정한다.
evidence는 대안 목록이고, 대안 하나는 청크 본문에 모두 들어 있어야 하는 구절 목록이다. 회사도 같아야 한다.
    [["북미 관세영향 및 인센티브 증가"]]   → 이 구절이 든 청크가 정답
    [["현대미포", "합병"]]                 → 두 낱말이 모두 든 청크가 정답

지표:
    Hit@k  상위 k개 안에 정답 청크가 하나라도 있었던 비율
    MRR@k  첫 정답 청크 순위의 역수 평균 (1위면 1, 2위면 0.5, k위 밖이면 0). 얼마나 위에 있었는지까지 본다
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence


@dataclass(frozen=True)
class Gold:
    id: str
    company: str
    evidence: tuple[tuple[str, ...], ...]
    note: str = ""

    def matches(self, company: str, text: str) -> bool:
        """이 청크가 정답 청크인가: 같은 회사이고, 대안 중 하나의 구절이 모두 들어 있다."""
        return company == self.company and any(all(term in text for term in alt) for alt in self.evidence)


def load_gold(path: Path) -> list[Gold]:
    golds = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            evidence = tuple(tuple(alt) for alt in row["evidence"])
            golds.append(Gold(row["id"], row["company"], evidence, row.get("note", "")))
    return golds


def first_relevant_rank(gold: Gold, hits: Sequence) -> int | None:
    """검색 결과(company와 text가 있는 search.Hit 목록)에서 정답 청크가 처음 나온 순위. 없으면 None."""
    for rank, hit in enumerate(hits, start=1):
        if gold.matches(hit.company, hit.text):
            return rank
    return None


def hit_rate(ranks: Sequence[int | None], k: int) -> float:
    """Hit@k: 상위 k개 안에 정답 청크가 있었던 비율."""
    if not ranks:
        return 0.0
    return sum(1 for r in ranks if r is not None and r <= k) / len(ranks)


def mrr(ranks: Sequence[int | None], k: int) -> float:
    """MRR@k: 첫 정답 순위의 역수 평균. k위 밖이거나 없으면 0으로 센다."""
    if not ranks:
        return 0.0
    return sum(1 / r for r in ranks if r is not None and r <= k) / len(ranks)
