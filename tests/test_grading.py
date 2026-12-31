import json

import pytest

from dart_qa.dart import PROJECT_ROOT
from dart_qa.grading import find_amounts, find_percents, grade, has_amount, has_percent, lead


@pytest.mark.parametrize(
    "text, expected",
    [
        ("매출액은 186조 2,545억원입니다", 186_254_500_000_000),
        ("1조 315억원", 1_031_500_000_000),
        ("1조3461억", 1_346_100_000_000),
        ("당기순이익 808억원", 80_800_000_000),
        ("순손실 -4,170억 원", 417_000_000_000),
        ("약 186.3조 원", 186_300_000_000_000),
        ("연구개발비용 1,327,791백만원", 1_327_791_000_000),
    ],
)
def test_find_amounts_reads_korean_money(text, expected):
    assert find_amounts(text) == [pytest.approx(expected)]


def test_jo_and_eok_are_not_counted_twice():
    assert find_amounts("12조 350억원에서 808억원으로") == [pytest.approx(12_035_000_000_000), pytest.approx(80_800_000_000)]


def test_amount_tolerance_is_point_one_percent():
    exact = 3_089_320_181_000  # 한화에어로스페이스 영업이익 (본문에는 3조 894억원)
    assert has_amount(find_amounts("3조 894억원"), exact)
    assert has_amount(find_amounts("3조 893억원"), exact)
    assert not has_amount(find_amounts("약 3.1조원"), exact)  # 0.3% 차이


def test_negative_target_matches_amount_without_sign():
    assert has_amount(find_amounts("4,170억원 손실"), -416_955_408_000)


def test_percent_tolerance():
    found = find_percents("부채비율은 221.38%, 증가율 +33.2%, 감소 -19.5%")
    assert found == [221.38, 33.2, 19.5]
    assert has_percent(found, 221.4)
    assert has_percent(found, -19.5)
    assert not has_percent(find_percents("약 33%"), 33.2)
    assert has_percent(find_percents("18.4%"), 18.3)  # 18.35를 반올림한 값까지는 맞은 걸로 본다


def test_lead_ignores_markdown():
    assert lead("**한화에어로스페이스**가 가장 높습니다.").startswith("한화에어로스페이스 가 가장")


def test_grade_pass_and_fail_with_reasons():
    check = {"amounts": [1_233_604_641_000], "keywords": [["BIO", "바이오"], ["원가"]]}
    assert grade("영업이익은 1조 2,336억원이며 BIO 부진과 원가 부담 때문입니다.", check).verdict == "pass"
    result = grade("영업이익은 1조 2,336억원입니다.", check)
    assert result.verdict == "fail"
    assert result.missing == ["핵심어 BIO/바이오", "핵심어 원가"]


def test_grade_comparison_needs_the_answer_up_front():
    check = {"lead": ["NAVER", "네이버"], "percents": [18.3]}
    assert grade("NAVER가 더 높습니다. NAVER 18.3%, 카카오 9.0%", check).verdict == "pass"
    late = "카카오는 9.0%입니다. " + "설명 " * 60 + "NAVER는 18.3%입니다."  # 첫머리 150자 밖
    assert grade(late, check).missing == ["결론 NAVER/네이버"]


def test_review_questions_are_left_for_a_person():
    result = grade("2026년 사업보고서는 아직 공시되지 않았습니다.", {"keywords": [["아직"]], "review": True})
    assert result.verdict == "review"
    assert result.missing == []


def test_question_file_is_valid():
    lines = (PROJECT_ROOT / "eval" / "questions.jsonl").read_text(encoding="utf-8").splitlines()
    questions = [json.loads(line) for line in lines if line.strip()]
    assert len(questions) == 25
    assert len({q["id"] for q in questions}) == 25
    for q in questions:
        assert q["question"] and q["expected"] and q["check"]
        assert set(q["check"]) <= {"amounts", "percents", "keywords", "lead", "review"}
