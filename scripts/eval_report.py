"""eval/runs/의 실행 기록과 eval/reviews.jsonl의 사람 판정을 모아 eval/results.md 표를 만든다.

최종 판정: 사람이 판정한 문항은 그 판정, 아니면 자동 채점. 판정이 안 된 함정 문항은 '검토 대기'로 남긴다.

실행 예:
    python scripts/eval_report.py
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from dart_qa.dart import PROJECT_ROOT

RUNS_DIR = PROJECT_ROOT / "eval" / "runs"
REVIEWS_PATH = PROJECT_ROOT / "eval" / "reviews.jsonl"
RESULTS_PATH = PROJECT_ROOT / "eval" / "results.md"
CATEGORIES = ["숫자 조회", "증감·계산", "비교", "이유·설명", "숫자+이유", "함정"]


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


def run_table(runs: dict[str, list[dict]]) -> list[str]:
    header = "| 모델 | 도구 | 정확도 | " + " | ".join(CATEGORIES) + " | 평균 시간 | 평균 비용 | 총비용 | 평균 도구 호출 |"
    lines = [header, "|" + "---|" * (len(CATEGORIES) + 7)]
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
            f"| {model} | {mode} | {accuracy} | " + " | ".join(cells)
            + f" | {seconds / n:.1f}초 | ${cost / n:.4f} | ${cost:.3f} | {tools / n:.1f} |"
        )
    return lines


def failure_notes(runs: dict[str, list[dict]]) -> list[str]:
    lines = []
    for run, rows in runs.items():
        bad = [r for r in rows if r["final"] != "pass"]
        if not bad:
            continue
        lines.append(f"\n**{run}**\n")
        for r in bad:
            why = r["review_note"] or ("빠짐: " + ", ".join(r["missing"]) if r.get("missing") else r.get("error") or "")
            lines.append(f"- {r['id']} ({r['final']}) {r['question']} — {why}")
    return lines


def main() -> int:
    reviews = {(r["run"], r["id"]): r for r in read_jsonl(REVIEWS_PATH)}
    runs: dict[str, list[dict]] = {}
    for path in sorted(RUNS_DIR.glob("*.jsonl")):
        rows = read_jsonl(path)
        if rows:
            runs[path.stem] = final_verdicts(path.stem, rows, reviews)

    lines = [
        "# 평가 결과",
        "",
        "`python scripts/eval_report.py`가 eval/runs/의 기록과 eval/reviews.jsonl의 사람 판정으로 만든다. 직접 고치지 않는다.",
        "질문과 정답: [questions.jsonl](questions.jsonl). 채점 규칙: [src/dart_qa/grading.py](../src/dart_qa/grading.py).",
        "",
        *run_table(runs),
        "",
        "## 통과하지 못한 문항",
        *failure_notes(runs),
        "",
    ]
    RESULTS_PATH.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
