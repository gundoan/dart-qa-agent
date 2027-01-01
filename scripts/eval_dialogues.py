"""이어지는 질문(멀티턴) 평가. eval/dialogues.jsonl의 대화를 차례로 묻고 턴마다 채점한다.

후속 질문은 회사·연도·지표 가운데 하나 이상을 빼고 묻는다 ("전년보다 몇 % 늘었어?", "카카오는?").
앞 대화가 있어야만 답할 수 있는 질문인지 확인하려고, 같은 후속 질문을 기록 없이 따로 물어 비교한다 (--no-history).
채점 규칙은 25문항 평가와 같다 (grading.py).

결과는 eval/runs/dialogues/<시각>_<모델>_history.jsonl (기록 없이 물은 실행은 _nohistory)에 쌓이고,
끝나면 그 폴더의 기록과 eval/dialogue_notes.jsonl의 사람 메모를 모아 eval/dialogues.md를 다시 쓴다.
(25문항 평가 기록과 섞이지 않게 하위 폴더에 둔다.)

실행 예:
    python scripts/eval_dialogues.py                 # Haiku 5.5, 대화 기록과 함께
    python scripts/eval_dialogues.py --no-history    # 후속 질문만 기록 없이 (비교 기준)
    python scripts/eval_dialogues.py --report        # Claude API를 부르지 않고 표만 다시 만든다
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path

import anthropic
from dotenv import load_dotenv

from dart_qa.agent import AGENT_VERSION, DEFAULT_MODEL, Conversation
from dart_qa.api_errors import explain
from dart_qa.dart import PROJECT_ROOT
from dart_qa.grading import grade
from dart_qa.tools import Toolbox

DIALOGUES_PATH = PROJECT_ROOT / "eval" / "dialogues.jsonl"
NOTES_PATH = PROJECT_ROOT / "eval" / "dialogue_notes.jsonl"  # 사람이 답을 읽고 남긴 메모 (판정은 바꾸지 않는다)
RUNS_DIR = PROJECT_ROOT / "eval" / "runs" / "dialogues"
REPORT_PATH = PROJECT_ROOT / "eval" / "dialogues.md"
EVAL_TODAY = date(2026, 12, 31)  # run_eval.py와 같은 날로 고정한다
VERDICTS = {"pass": "통과", "fail": "실패", "review": "검토", "error": "오류"}


def load_dialogues() -> list[dict]:
    lines = DIALOGUES_PATH.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def load_rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def run_turn(conversation: Conversation, dialogue: dict, number: int, turn: dict, args) -> tuple[dict, bool]:
    """턴 하나를 묻고 채점한다. 돌려주는 bool은 '더 돌리지 말고 멈춰라'(인증·크레딧·지출 한도 문제)."""
    row = {
        "dialogue": dialogue["id"],
        "turn": number,
        "type": turn.get("type", "첫 질문"),
        "already_fetched": turn.get("already_fetched", False),
        "question": turn["question"],
        "history": not args.no_history,
        "version": AGENT_VERSION,
        "model": args.model,
        "effort": args.effort,
        "today": EVAL_TODAY.isoformat(),
        "expected": turn["expected"],
    }
    try:
        result = conversation.ask(turn["question"])
    except anthropic.APIStatusError as e:
        return row | {"verdict": "error", "missing": [], "error": f"{type(e).__name__}: {e}"}, explain(e) is not None
    g = grade(result.answer, turn["check"])
    return row | {
        "answer": result.answer,
        "verdict": g.verdict,
        "missing": g.missing,
        "stop_reason": result.stop_reason,
        "requests": result.requests,
        "seconds": round(result.seconds, 2),
        "cost_usd": result.cost_usd,
        "usage": asdict(result.usage),
        "prompt_tokens": result.prompt_tokens,
        "tool_calls": [asdict(c) for c in result.tool_calls],
        "thinking": result.thinking,
        "error": None,
    }, False


def run(args) -> None:
    load_dotenv(PROJECT_ROOT / ".env")
    client = anthropic.Anthropic()
    print("검색 인덱스와 임베딩 모델을 불러오는 중... (시간 측정에서는 빠진다)")
    toolbox = Toolbox()
    toolbox.warm_up()

    def new_conversation() -> Conversation:
        return Conversation(client=client, toolbox=toolbox, model=args.model, effort=args.effort, today=EVAL_TODAY)

    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    mode = "nohistory" if args.no_history else "history"
    out_path = RUNS_DIR / f"{datetime.now():%Y%m%d-%H%M}_{args.model}_{mode}.jsonl"
    print(f"{args.model} · 대화 기록 {'없이' if args.no_history else '함께'} · 에이전트 {AGENT_VERSION} · 기록: {out_path.relative_to(PROJECT_ROOT)}\n")
    spent = 0.0
    try:
        with out_path.open("w", encoding="utf-8") as out:
            for dialogue in load_dialogues():
                conversation = new_conversation()
                for number, turn in enumerate(dialogue["turns"], start=1):
                    if args.no_history:
                        if number == 1:
                            continue  # 첫 질문은 원래 혼자 물어도 되는 질문이라 비교할 것이 없다
                        conversation = new_conversation()  # 후속 질문을 앞 대화 없이 묻는다
                    row, stop = run_turn(conversation, dialogue, number, turn, args)
                    out.write(json.dumps(row, ensure_ascii=False) + "\n")
                    out.flush()
                    label = f"{dialogue['id']}-{number}"
                    if row["verdict"] == "error":
                        print(f"{label} 오류  {row['error'][:160]}")
                        if stop:
                            print("인증·크레딧·지출 한도 문제로 멈춥니다.")
                            return
                        continue
                    spent += row["cost_usd"] or 0
                    tools = ", ".join(c["name"] for c in row["tool_calls"]) or "없음"
                    note = ("  빠짐: " + ", ".join(row["missing"])) if row["missing"] else ""
                    print(
                        f"{label} {VERDICTS[row['verdict']]} {row['seconds']:5.1f}초 ${row['cost_usd'] or 0:.4f}"
                        f"  프롬프트 {row['prompt_tokens']:,}토큰  도구: {tools}{note}"
                    )
                    if spent > args.max_cost:
                        print(f"비용 상한 ${args.max_cost}를 넘어 멈춥니다.")
                        return
    finally:
        toolbox.close()
        print(f"\n총비용 ${spent:.4f}")


def cache_share(row: dict) -> str:
    """턴 하나의 요청들에서 프롬프트 가운데 캐시에서 읽은 비율."""
    u = row["usage"]
    total = u["input"] + u["cache_read"] + u["cache_write"]
    return f"{u['cache_read'] / total:.0%}" if total else "-"


def pass_count(rows: list[dict]) -> str:
    return f"{sum(r['verdict'] == 'pass' for r in rows)}/{len(rows)}" if rows else "-"


def one_line(text: str, limit: int = 160) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[:limit] + "…"


def write_report() -> None:
    runs = [(path.stem, load_rows(path)) for path in sorted(RUNS_DIR.glob("*.jsonl"))]
    lines = [
        "# 이어지는 질문(멀티턴) 평가",
        "",
        "`python scripts/eval_dialogues.py`가 [runs/dialogues/](runs/dialogues/)의 기록과 [dialogue_notes.jsonl](dialogue_notes.jsonl)의 사람 메모로 만든다. 직접 고치지 않는다.",
        "대화와 정답: [dialogues.jsonl](dialogues.jsonl). 채점 규칙은 25문항 평가와 같다: [src/dart_qa/grading.py](../src/dart_qa/grading.py).",
        "",
        "- 후속 질문은 회사·연도·지표 가운데 하나 이상을 빼고 묻는다. '기록 없이'는 같은 후속 질문을 앞 대화 없이 따로 물은 비교 기준이다.",
        "- '다시 부르지 않음': 정답이 앞에서 받은 도구 결과에 이미 있는 후속 질문 가운데, 도구를 다시 부르지 않고 답한 수.",
        "",
        "| 실행 | 버전 | 모델 | 대화 기록 | 첫 질문 | 후속 질문 | 다시 부르지 않음 | 총비용 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, rows in runs:
        first = [r for r in rows if r["turn"] == 1]
        follow = [r for r in rows if r["turn"] > 1]
        history = rows[0]["history"]
        fetched = [r for r in follow if r["already_fetched"] and r["verdict"] != "error"]
        reused = sum(1 for r in fetched if not r["tool_calls"])
        cost = sum(r.get("cost_usd") or 0 for r in rows)
        lines.append(
            f"| {name} | {rows[0]['version']} | {rows[0]['model'].removeprefix('claude-')} | {'함께' if history else '없이'} "
            f"| {pass_count(first)} | **{pass_count(follow)}** | {f'{reused}/{len(fetched)}' if history else '-'} | ${cost:.3f} |"
        )

    history_runs = [(name, rows) for name, rows in runs if rows[0]["history"]]
    if history_runs:
        name, rows = history_runs[-1]
        lines += [
            "",
            f"## 턴별 기록 ({name})",
            "",
            "프롬프트는 그 턴 마지막 요청의 크기(토큰)다. 대화가 이어질수록 커지고, 앞부분은 캐시에서 읽는다.",
            "",
            "| 턴 | 질문 | 이어받은 것 | 결과 | 도구 호출 | 프롬프트 | 캐시에서 읽음 | 비용 |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for r in rows:
            label = f"{r['dialogue']}-{r['turn']}"
            if r["verdict"] == "error":
                lines.append(f"| {label} | {r['question']} | {r['type']} | 오류 | - | - | - | - |")
                continue
            tools = ", ".join(c["name"] for c in r["tool_calls"]) or "없음"
            lines.append(
                f"| {label} | {r['question']} | {r['type']} | {VERDICTS[r['verdict']]} | {tools} "
                f"| {r['prompt_tokens']:,} | {cache_share(r)} | ${r['cost_usd'] or 0:.4f} |"
            )

    lines += ["", "## 통과하지 못한 턴 (대화 기록과 함께)", ""]
    failures = [(name, r) for name, rows in history_runs for r in rows if r["verdict"] != "pass"]
    if not failures:
        lines.append("없음.")
    for name, r in failures:
        missing = (" — 빠짐: " + ", ".join(r["missing"])) if r.get("missing") else ""
        detail = r.get("error") or one_line(r.get("answer", ""))
        lines.append(f"- **{name}** {r['dialogue']}-{r['turn']} {r['question']}{missing}<br>답: {detail}")

    no_history = [(name, r) for name, rows in runs if not rows[0]["history"] for r in rows if r["verdict"] == "pass"]
    if any(not rows[0]["history"] for _, rows in runs):
        lines += ["", "## 기록 없이도 통과한 후속 질문", ""]
        if not no_history:
            lines.append("없음. 후속 질문은 모두 앞 대화가 있어야 답할 수 있었다.")
        for name, r in no_history:
            lines.append(f"- **{name}** {r['dialogue']}-{r['turn']} {r['question']}<br>답: {one_line(r['answer'])}")

    notes = load_rows(NOTES_PATH) if NOTES_PATH.exists() else []
    if notes:
        lines += ["", "## 사람이 답을 읽고 남긴 메모", "", "자동 채점은 확인 항목만 본다. 메모는 판정을 바꾸지 않는다.", ""]
        lines += [f"- **{n['run']}** {n['turn']}: {n['note']}" for n in notes]

    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"표를 다시 만들었습니다: {REPORT_PATH.relative_to(PROJECT_ROOT)}")


def main() -> int:
    parser = argparse.ArgumentParser(description="이어지는 질문(멀티턴) 평가")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--effort", default="medium", choices=["low", "medium", "high"])
    parser.add_argument("--no-history", action="store_true", help="후속 질문을 앞 대화 없이 따로 묻는다 (비교 기준)")
    parser.add_argument("--max-cost", type=float, default=0.5, help="이 금액(달러)을 넘으면 멈춘다")
    parser.add_argument("--report", action="store_true", help="Claude API를 부르지 않고 eval/dialogues.md만 다시 만든다")
    args = parser.parse_args()
    if not args.report:
        run(args)
    write_report()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
