"""검색 품질을 잰다: 정답 근거가 든 청크가 검색 결과 몇 번째에 나오는지. (결정 23번)

두 가지 검색어로 잰다.
1. 질문 그대로: 평가 질문을 검색어로 쓰고 질문의 회사로 걸러 찾는다. 검색기(임베딩 + Qdrant) 자체의 성능이다.
2. 에이전트가 쓴 검색어: 평가 실행 기록(eval/runs/)에 남은 search_reports 호출을 같은 인덱스로 다시 실행한다.
   모델이 만든 검색어까지 포함해, 에이전트가 실제로 받은 검색 결과의 품질이다.

정답 청크는 eval/retrieval_gold.jsonl의 근거 구절로 판정한다 (src/dart_qa/retrieval_eval.py).
Claude API는 쓰지 않아 비용이 들지 않는다. 검색 인덱스(scripts/build_index.py)가 있어야 하고,
인덱스는 한 번에 한 프로세스만 열 수 있다.

실행:
    python scripts/eval_retrieval.py      # 결과를 eval/retrieval.md에 쓴다
"""

from __future__ import annotations

import json
from pathlib import Path

from dart_qa.dart import PROJECT_ROOT
from dart_qa.retrieval_eval import Gold, first_relevant_rank, hit_rate, load_gold, mrr
from dart_qa.search import ReportIndex
from dart_qa.tools import MAX_RESULTS

EVAL_DIR = PROJECT_ROOT / "eval"
CHUNKS_PATH = PROJECT_ROOT / "data" / "processed" / "chunks.jsonl"
DEPTH = 10  # 순위는 10위까지 본다. 5위 밖이면 얼마나 가까웠는지 보려고
RUNS = {  # 25문항 전체를 도구 사용으로 돌린 기록
    "Haiku 5.5 (v1)": "20261231-1440_claude-haiku-5-5_tools.jsonl",
    "Sonnet 5.6 (v1)": "20261231-1448_claude-sonnet-5-6_tools.jsonl",
    "Opus 5.6 (v1)": "20261231-1454_claude-opus-5-6_tools.jsonl",
    "Haiku 5.5 (v2)": "20261231-1522_claude-haiku-5-5_tools.jsonl",
}


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def count_relevant(golds: list[Gold], chunks: list[dict]) -> dict[str, int]:
    """문항별 정답 청크 수. 근거 구절이 든 청크가 하나도 없으면(청크를 다시 만들어 구절이 잘린 경우 등) 멈춘다."""
    for gold in golds:
        for alt in gold.evidence:
            if not any(gold.matches(c["company"], c["text"]) and all(t in c["text"] for t in alt) for c in chunks):
                raise SystemExit(f"{gold.id}: 근거 구절 {list(alt)}이 든 청크가 없습니다. retrieval_gold.jsonl을 고치세요.")
    return {g.id: sum(1 for c in chunks if g.matches(c["company"], c["text"])) for g in golds}


def agent_k(args: dict) -> int:
    """search_reports가 실제로 돌려준 결과 수 (tools.search_reports와 같은 규칙)."""
    return max(1, min(int(args.get("k", 5)), MAX_RESULTS))


def fmt_rank(rank: int | None) -> str:
    return f"{rank}위" if rank else f"{DEPTH}위 밖"


def fmt_hits(ranks: list[int | None], k: int) -> str:
    return f"{round(hit_rate(ranks, k) * len(ranks))}/{len(ranks)}"


def render(golds, counts, questions, direct, agent) -> str:
    ranks = [rank for _, rank in direct]
    lines = [
        "# 검색 품질 평가",
        "",
        "`python scripts/eval_retrieval.py`가 만든 파일입니다 ([결정 23번](../docs/decisions.md)).",
        "",
        f"- 대상: 사업보고서 검색이 필요한 {len(golds)}문항 ({', '.join(g.id for g in golds)})",
        "- 정답 청크: [retrieval_gold.jsonl](retrieval_gold.jsonl)의 근거 구절이 든 청크",
        "- Hit@k: 상위 k개 안에 정답 청크가 있었던 비율. MRR@5: 첫 정답 순위의 역수 평균(1위 1, 2위 0.5, 5위 밖 0)",
        "",
        "## 1. 질문을 그대로 검색했을 때",
        "",
        "평가 질문을 검색어로 쓰고 질문의 회사로 걸러 찾은 결과입니다. 검색기(bge-m3 + Qdrant) 자체의 성능입니다.",
        "",
        "| Hit@1 | Hit@3 | Hit@5 | MRR@5 |",
        "|---|---|---|---|",
        f"| {fmt_hits(ranks, 1)} | {fmt_hits(ranks, 3)} | {fmt_hits(ranks, 5)} | {mrr(ranks, 5):.3f} |",
        "",
        "| 문항 | 질문 | 정답 청크 수 | 첫 정답 순위 |",
        "|---|---|---|---|",
    ]
    for gold, rank in direct:
        lines.append(f"| {gold.id} | {questions[gold.id]['question']} | {counts[gold.id]} | {fmt_rank(rank)} |")

    lines += [
        "",
        "## 2. 에이전트가 실제로 쓴 검색어로",
        "",
        "평가 실행 기록([runs/](runs/))에 남은 search_reports 호출을 같은 인덱스로 다시 실행한 결과입니다.",
        "모델이 만든 검색어까지 포함한, 에이전트가 실제로 받은 검색 결과의 품질입니다.",
        "'받은 결과 안'은 모델이 정한 결과 수(k)를 기준으로, Hit@5와 MRR@5는 모두 상위 5개를 기준으로 셉니다.",
        "",
        "| 실행 | 검색 호출 | 받은 결과 안에 근거 | Hit@5 | MRR@5 | 근거를 받은 문항 |",
        "|---|---|---|---|---|---|",
    ]
    for label, calls in agent.items():
        call_ranks = [rank for _, _, rank in calls]
        received = [(gold, args, rank) for gold, args, rank in calls if rank and rank <= agent_k(args)]
        found_questions = {gold.id for gold, _, _ in received}
        lines.append(
            f"| {label} | {len(calls)} | {len(received)}/{len(calls)} | {fmt_hits(call_ranks, 5)} | "
            f"{mrr(call_ranks, 5):.3f} | {len(found_questions)}/{len(golds)} |"
        )

    lines += ["", "### 문항별 검색어와 첫 정답 순위", "", "| 문항 | 실행 | 검색어 | k | 첫 정답 순위 |", "|---|---|---|---|---|"]
    for gold in golds:
        for label, calls in agent.items():
            for call_gold, args, rank in calls:
                if call_gold.id == gold.id:
                    query = args["query"].replace("|", "\\|")
                    lines.append(f"| {gold.id} | {label} | {query} | {agent_k(args)} | {fmt_rank(rank)} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    golds = load_gold(EVAL_DIR / "retrieval_gold.jsonl")
    by_id = {g.id: g for g in golds}
    questions = {q["id"]: q for q in read_jsonl(EVAL_DIR / "questions.jsonl")}
    counts = count_relevant(golds, read_jsonl(CHUNKS_PATH))

    print("검색 인덱스와 임베딩 모델을 불러오는 중...")
    with ReportIndex.open() as index:
        direct = []
        for gold in golds:
            hits = index.search(questions[gold.id]["question"], company=gold.company, k=DEPTH)
            direct.append((gold, first_relevant_rank(gold, hits)))

        agent: dict[str, list[tuple[Gold, dict, int | None]]] = {}
        for label, name in RUNS.items():
            calls = []
            for row in read_jsonl(EVAL_DIR / "runs" / name):
                gold = by_id.get(row["id"])
                if gold is None:  # 검색이 필요 없는 문항
                    continue
                for call in row["tool_calls"]:
                    if call["name"] != "search_reports":
                        continue
                    args = call["input"]
                    hits = index.search(args["query"], company=args.get("company"), k=DEPTH)
                    calls.append((gold, args, first_relevant_rank(gold, hits)))
            agent[label] = calls

    report = render(golds, counts, questions, direct, agent)
    (EVAL_DIR / "retrieval.md").write_text(report, encoding="utf-8", newline="\n")
    print(report)


if __name__ == "__main__":
    main()
