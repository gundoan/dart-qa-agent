"""이어지는 질문 평가 세트(eval/dialogues.jsonl)가 제대로 짜였는지 본다. Claude API는 부르지 않는다."""

import json

from dart_qa.dart import PROJECT_ROOT
from dart_qa.grading import grade

CHECK_KEYS = {"amounts", "percents", "keywords", "lead", "review"}


def load():
    lines = (PROJECT_ROOT / "eval" / "dialogues.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def test_dialogues_are_well_formed():
    dialogues = load()
    assert len({d["id"] for d in dialogues}) == len(dialogues)
    for d in dialogues:
        assert len(d["turns"]) >= 2, d["id"]
        assert "2025" in d["turns"][0]["question"], d["id"]  # 첫 질문에만 연도를 쓰고, 후속 질문은 앞 대화에 기댄다
        for turn in d["turns"][1:]:
            assert turn["type"], d["id"]
            assert "2025" not in turn["question"], d["id"]
        for turn in d["turns"]:
            assert turn["check"] and set(turn["check"]) <= CHECK_KEYS, d["id"]


def test_each_expected_answer_passes_its_own_check():
    # 정답 문장이 자기 채점 기준을 통과하지 못하면 채점 기준이 잘못된 것이다
    for d in load():
        for n, turn in enumerate(d["turns"], start=1):
            assert grade(turn["expected"], turn["check"]).verdict == "pass", f"{d['id']}-{n}"
