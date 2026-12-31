"""평가 질문 세트를 한 설정(모델 × 도구 유무)으로 돌리고, 질문마다 답·채점·시간·비용을 기록한다.

결과는 eval/runs/<시각>_<모델>_<tools|notools>.jsonl 에 한 줄씩 쌓인다 (중간에 멈춰도 그때까지는 남는다).
줄마다 에이전트 버전(agent.AGENT_VERSION)이 남아, 프롬프트나 도구를 바꾸기 전후 결과를 구분할 수 있다.

실행 예:
    python scripts/run_eval.py                                   # Haiku 5.5, 도구 사용
    python scripts/run_eval.py --no-tools                        # 도구 없이 (비교 기준)
    python scripts/run_eval.py --model claude-sonnet-5-6 --max-cost 1.0
    python scripts/run_eval.py --ids A1,B2                       # 일부 질문만
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import date, datetime

import anthropic
from dotenv import load_dotenv

from dart_qa.agent import AGENT_VERSION, DEFAULT_MODEL, ask
from dart_qa.dart import PROJECT_ROOT
from dart_qa.grading import grade
from dart_qa.tools import Toolbox

QUESTIONS_PATH = PROJECT_ROOT / "eval" / "questions.jsonl"
RUNS_DIR = PROJECT_ROOT / "eval" / "runs"
EVAL_TODAY = date(2026, 12, 31)  # 시스템 프롬프트의 '오늘'을 고정해, 나중에 다시 돌려도 같은 조건이 되게 한다
STOP_ERRORS = ("usage limits", "credit balance")  # 지출 한도·크레딧 부족이면 더 돌리지 않는다


def load_questions(ids: str | None) -> list[dict]:
    lines = QUESTIONS_PATH.read_text(encoding="utf-8").splitlines()
    questions = [json.loads(line) for line in lines if line.strip()]
    if ids:
        wanted = {i.strip() for i in ids.split(",")}
        questions = [q for q in questions if q["id"] in wanted]
    return questions


def run_one(q: dict, args, client, toolbox) -> dict:
    row = {
        "id": q["id"],
        "category": q["category"],
        "question": q["question"],
        "version": AGENT_VERSION,
        "model": args.model,
        "use_tools": not args.no_tools,
        "effort": args.effort,
        "today": EVAL_TODAY.isoformat(),
        "expected": q["expected"],
        "expected_tools": q.get("expected_tools", []),
    }
    try:
        result = ask(
            q["question"],
            client=client,
            toolbox=toolbox,
            model=args.model,
            use_tools=not args.no_tools,
            effort=args.effort,
            today=EVAL_TODAY,
        )
    except anthropic.APIStatusError as e:
        return row | {"verdict": "error", "missing": [], "error": f"{type(e).__name__}: {e}"}
    g = grade(result.answer, q["check"])
    return row | {
        "answer": result.answer,
        "verdict": g.verdict,
        "missing": g.missing,
        "stop_reason": result.stop_reason,
        "requests": result.requests,
        "seconds": round(result.seconds, 2),
        "cost_usd": result.cost_usd,
        "usage": asdict(result.usage),
        "tool_calls": [asdict(c) for c in result.tool_calls],
        "thinking": result.thinking,
        "error": None,
    }


def summarize(rows: list[dict]) -> None:
    verdicts = Counter(r["verdict"] for r in rows)
    print(f"\n=== 요약: {len(rows)}문항 · 통과 {verdicts['pass']} · 실패 {verdicts['fail']} · 검토 {verdicts['review']} · 오류 {verdicts['error']}")
    by_category: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        by_category[r["category"]][r["verdict"]] += 1
    for category, c in by_category.items():
        total = sum(c.values())
        print(f"  {category}: 통과 {c['pass']}/{total}" + (f" (검토 {c['review']})" if c["review"] else ""))
    done = [r for r in rows if r["verdict"] != "error"]
    if done:
        cost = sum(r["cost_usd"] or 0 for r in done)
        print(f"  평균 시간 {sum(r['seconds'] for r in done) / len(done):.1f}초 · 평균 비용 ${cost / len(done):.4f} · 총비용 ${cost:.4f}")
        print(f"  평균 도구 호출 {sum(len(r['tool_calls']) for r in done) / len(done):.1f}번")


def main() -> int:
    parser = argparse.ArgumentParser(description="평가 질문 세트 돌리기")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--no-tools", action="store_true", help="도구 없이 (비교 기준)")
    parser.add_argument("--effort", default="medium", choices=["low", "medium", "high"])
    parser.add_argument("--ids", help="일부 질문만, 쉼표로 (예: A1,B2)")
    parser.add_argument("--max-cost", type=float, default=1.0, help="이 금액(달러)을 넘으면 멈춘다")
    args = parser.parse_args()

    load_dotenv(PROJECT_ROOT / ".env")
    questions = load_questions(args.ids)
    client = anthropic.Anthropic()
    toolbox = None
    if not args.no_tools:
        print("검색 인덱스와 임베딩 모델을 불러오는 중... (시간 측정에서는 빠진다)")
        toolbox = Toolbox()
        toolbox.warm_up()

    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    mode = "notools" if args.no_tools else "tools"
    out_path = RUNS_DIR / f"{datetime.now():%Y%m%d-%H%M}_{args.model}_{mode}.jsonl"
    print(f"{len(questions)}문항 · {args.model} · {mode} · 에이전트 {AGENT_VERSION} · 기록: {out_path.relative_to(PROJECT_ROOT)}\n")

    rows: list[dict] = []
    spent = 0.0
    try:
        with out_path.open("w", encoding="utf-8") as out:
            for q in questions:
                row = run_one(q, args, client, toolbox)
                rows.append(row)
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                out.flush()
                if row["verdict"] == "error":
                    print(f"{q['id']:>3} 오류  {row['error'][:120]}")
                    if any(s in row["error"] for s in STOP_ERRORS):
                        print("지출 한도나 크레딧에 닿아 멈춥니다.")
                        break
                    continue
                spent += row["cost_usd"] or 0
                note = ("  빠짐: " + ", ".join(row["missing"])) if row["missing"] else ""
                print(f"{q['id']:>3} {row['verdict']:<6} {row['seconds']:5.1f}초 ${row['cost_usd'] or 0:.4f}  도구 {len(row['tool_calls'])}번{note}")
                if spent > args.max_cost:
                    print(f"비용 상한 ${args.max_cost}를 넘어 멈춥니다.")
                    break
    finally:
        if toolbox is not None:
            toolbox.close()
    summarize(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
