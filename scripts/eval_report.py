"""eval/runs/의 실행 기록과 eval/reviews.jsonl의 사람 판정을 모아 eval/results.md 표를 만든다.

최종 판정: 사람이 판정한 문항은 그 판정, 아니면 자동 채점. 판정이 안 된 함정 문항은 '검토 대기'로 남긴다.
전체 문항을 돌린 실행은 큰 표에, 일부 문항만 다시 돌린 실행은 따로 작은 표에 싣는다.
버전이 없는 옛 기록은 v1로 본다 (agent.AGENT_VERSION을 넣기 전에 돌린 것).

실행 예:
    python scripts/eval_report.py
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from dart_qa.dart import PROJECT_ROOT

QUESTIONS_PATH = PROJECT_ROOT / "eval" / "questions.jsonl"
RUNS_DIR = PROJECT_ROOT / "eval" / "runs"
REVIEWS_PATH = PROJECT_ROOT / "eval" / "reviews.jsonl"
RESULTS_PATH = PROJECT_ROOT / "eval" / "results.md"
CATEGORIES = ["숫자 조회", "증감·계산", "비교", "이유·설명", "숫자+이유", "함정"]
VERDICT_NAMES = {"pass": "통과", "fail": "실패", "review": "검토 대기", "error": "오류"}


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def final_verdicts(run: str, rows: list[dict], reviews: dict) -> list[dict]:
    out = []
    for r in rows:
        review = reviews.get((run, r["id"]))
        verdict = review["verdict"] if review else r["verdict"]
        out.append(r | {"final": verdict, "review_note": review["note"] if review else None})
    return out


def version_of(rows: list[dict]) -> str:
    return rows[0].get("version", "v1")


def run_table(runs: dict[str, list[dict]]) -> list[str]:
    header = "| 버전 | 모델 | 도구 | 정확도 | " + " | ".join(CATEGORIES) + " | 평균 시간 | 평균 비용 | 총비용 | 평균 도구 호출 |"
    lines = [header, "|" + "---|" * (len(CATEGORIES) + 8)]
    for run, rows in runs.items():
        done = [r for r in rows if r["final"] != "error"]
        passed = sum(r["final"] == "pass" for r in rows)
        pending = sum(r["final"] == "review" for r in rows)
        cells = []
        for category in CATEGORIES:
            in_cat = [r for r in rows if r["category"] == category]
            cell = f"{sum(r['final'] == 'pass' for r in in_cat)}/{len(in_cat)}" if in_cat else "-"
            if any(r["final"] == "review" for r in in_cat):
                cell += " (검토 대기)"
            cells.append(cell)
        cost = sum(r.get("cost_usd") or 0 for r in done)
        seconds = sum(r.get("seconds") or 0 for r in done)
        tools = sum(len(r.get("tool_calls") or []) for r in done)
        n = max(len(done), 1)
        model = rows[0]["model"].replace("claude-", "")
        mode = "사용" if rows[0]["use_tools"] else "없음"
        accuracy = f"**{passed}/{len(rows)}**" + (f" (검토 대기 {pending})" if pending else "")
        lines.append(
            f"| {version_of(rows)} | {model} | {mode} | {accuracy} | " + " | ".join(cells)
            + f" | {seconds / n:.1f}초 | ${cost / n:.4f} | ${cost:.3f} | {tools / n:.1f} |"
        )
    return lines


def partial_table(runs: dict[str, list[dict]]) -> list[str]:
    lines = ["| 실행 | 버전 | 모델 | 도구 | 문항별 결과 | 총비용 |", "|---|---|---|---|---|---|"]
    for run, rows in runs.items():
        model = rows[0]["model"].replace("claude-", "")
        mode = "사용" if rows[0]["use_tools"] else "없음"
        results = " · ".join(f"{r['id']} {VERDICT_NAMES.get(r['final'], r['final'])}" for r in rows)
        cost = sum(r.get("cost_usd") or 0 for r in rows)
        lines.append(f"| {run} | {version_of(rows)} | {model} | {mode} | {results} | ${cost:.3f} |")
    return lines


def failure_notes(runs: dict[str, list[dict]]) -> list[str]:
    lines = []
    for run, rows in runs.items():
        bad = [r for r in rows if r["final"] != "pass"]
        if not bad:
            continue
        lines.append(f"\n**{run}** ({version_of(rows)})\n")
        for r in bad:
            why = r["review_note"] or ("빠짐: " + ", ".join(r["missing"]) if r.get("missing") else r.get("error") or "")
            lines.append(f"- {r['id']} ({r['final']}) {r['question']} — {why}")
    return lines


def main() -> int:
    reviews = {(r["run"], r["id"]): r for r in read_jsonl(REVIEWS_PATH)}
    question_count = len(read_jsonl(QUESTIONS_PATH))
    runs: dict[str, list[dict]] = {}
    for path in sorted(RUNS_DIR.glob("*.jsonl")):
        rows = read_jsonl(path)
        if rows:
            runs[path.stem] = final_verdicts(path.stem, rows, reviews)
    full = {run: rows for run, rows in runs.items() if len(rows) == question_count}
    partial = {run: rows for run, rows in runs.items() if len(rows) != question_count}

    lines = [
        "# 평가 결과",
        "",
        "`python scripts/eval_report.py`가 eval/runs/의 기록과 eval/reviews.jsonl의 사람 판정으로 만든다. 직접 고치지 않는다.",
        "질문과 정답: [questions.jsonl](questions.jsonl). 채점 규칙: [src/dart_qa/grading.py](../src/dart_qa/grading.py).",
        "",
        *run_table(full),
        "",
        *(["## 일부 문항만 다시 돌린 기록", "", *partial_table(partial), ""] if partial else []),
        "## 통과하지 못한 문항",
        *failure_notes(runs),
        "",
    ]
    RESULTS_PATH.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
