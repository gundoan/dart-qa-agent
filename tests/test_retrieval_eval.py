"""검색 품질 평가: 정답 청크 판정, 첫 정답 순위, Hit@k와 MRR 계산, 정답 근거 파일."""

import json
from dataclasses import dataclass

import pytest

from dart_qa.dart import PROJECT_ROOT
from dart_qa.retrieval_eval import Gold, first_relevant_rank, hit_rate, load_gold, mrr
from dart_qa.tools import SEARCH_COMPANIES


@dataclass
class FakeHit:
    company: str
    text: str


D1 = Gold("D1", "현대자동차", (("북미 관세영향 및 인센티브 증가",),))
D5 = Gold("D5", "HD현대중공업", (("현대미포", "합병"),))


def test_relevant_chunk_needs_the_phrase_and_the_same_company():
    text = "영업이익은 북미 관세영향 및 인센티브 증가 등으로 전년대비 25.8% 감소"
    assert D1.matches("현대자동차", text)
    assert not D1.matches("기아", text)
    assert not D1.matches("현대자동차", "영업이익은 환율 영향으로 감소")


def test_every_term_of_an_alternative_must_appear():
    assert D5.matches("HD현대중공업", "HD현대미포(주)를 2025년 12월 1일 흡수합병")
    assert not D5.matches("HD현대중공업", "HD현대미포 | 1,777 | 9.6%")


def test_first_relevant_rank():
    hits = [
        FakeHit("현대자동차", "판매 실적"),
        FakeHit("현대자동차", "북미 관세영향 및 인센티브 증가 등으로 감소"),
        FakeHit("현대자동차", "북미 관세영향 및 인센티브 증가"),
    ]
    assert first_relevant_rank(D1, hits) == 2
    assert first_relevant_rank(D1, hits[:1]) is None


def test_hit_rate_and_mrr():
    ranks = [1, 3, None, 6]
    assert hit_rate(ranks, 1) == 0.25
    assert hit_rate(ranks, 3) == 0.5
    assert hit_rate(ranks, 5) == 0.5
    assert mrr(ranks, 5) == pytest.approx((1 + 1 / 3) / 4)
    assert hit_rate([], 5) == 0.0


def test_every_search_question_has_evidence():
    golds = load_gold(PROJECT_ROOT / "eval" / "retrieval_gold.jsonl")
    lines = (PROJECT_ROOT / "eval" / "questions.jsonl").read_text(encoding="utf-8").splitlines()
    questions = [json.loads(line) for line in lines if line.strip()]

    needs_search = {q["id"] for q in questions if "search_reports" in q["expected_tools"]}
    assert {g.id for g in golds} == needs_search
    for gold in golds:
        assert gold.company in SEARCH_COMPANIES
        assert gold.evidence and all(alt and all(alt) for alt in gold.evidence)
