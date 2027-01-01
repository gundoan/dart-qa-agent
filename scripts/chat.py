"""에이전트와 이어서 대화한다. 앞 질문과 답을 기억하므로 "전년보다는?", "카카오는?"처럼 물어도 된다.

먼저 Claude API 인증이 필요하다: `ant auth login`, 또는 .env에 ANTHROPIC_API_KEY.
scripts/build_index.py로 검색 인덱스를 만들어 둬야 한다.

실행 예:
    python scripts/chat.py
    python scripts/chat.py --model claude-sonnet-5-6

대화 중 명령: /새대화 (앞 대화를 잊고 새로 시작), /끝 (나가기)
"""

from __future__ import annotations

import argparse
import sys

import anthropic
from dotenv import load_dotenv

from dart_qa.agent import DEFAULT_MODEL, PRICES, AgentResult, Conversation
from dart_qa.api_errors import explain
from dart_qa.dart import PROJECT_ROOT
from dart_qa.tools import Toolbox

NEW_COMMANDS = {"/새대화", "/new"}
QUIT_COMMANDS = {"/끝", "/quit", "/exit"}


def record_line(result: AgentResult) -> str:
    tools = ", ".join(c.name + (" [오류]" if c.is_error else "") for c in result.tool_calls) or "없음"
    cost = "알 수 없음" if result.cost_usd is None else f"${result.cost_usd:.4f}"
    return f"[도구: {tools} · {result.seconds:.1f}초 · {cost} · 대화 크기 {result.prompt_tokens:,}토큰]"


def chat(client, toolbox: Toolbox, model: str, effort: str) -> int:
    def new_conversation() -> Conversation:
        return Conversation(client=client, toolbox=toolbox, model=model, effort=effort)

    conversation = new_conversation()
    spent = 0.0
    print(f"모델 {model}. 질문을 입력하세요. /새대화 는 앞 대화를 잊고 새로 시작, /끝 은 나가기.\n")
    while True:
        try:
            question = input("질문> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not question:
            continue
        if question in QUIT_COMMANDS:
            break
        if question in NEW_COMMANDS:
            conversation = new_conversation()
            print("(새 대화를 시작합니다)\n")
            continue
        try:
            result = conversation.ask(question)
        except KeyboardInterrupt:
            print("\n(멈췄습니다. 이 질문은 대화에 넣지 않았습니다)\n")
            continue
        except (TypeError, anthropic.AnthropicError) as e:
            guide = explain(e)
            if guide is not None:  # 인증·크레딧·지출 한도: 고치기 전에는 다시 물어도 같다
                print(guide)
                return 1
            if isinstance(e, TypeError):
                raise
            print(f"API 오류로 답하지 못했습니다. 이 질문은 대화에 넣지 않았습니다.\n{e}\n")
            continue

        print(f"\n{result.answer or '(답변 없음)'}\n")
        if result.stop_reason != "end_turn":
            print(f"(답이 끝까지 나오지 않아({result.stop_reason}) 이 질문은 대화에 넣지 않았습니다)")
        spent += result.cost_usd or 0
        print(f"{record_line(result)} 누적 ${spent:.4f}\n")

    print(f"대화를 마칩니다. 이번에 쓴 비용 ${spent:.4f}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="공시 기반 금융 Q&A 에이전트와 이어서 대화하기")
    parser.add_argument("--model", default=DEFAULT_MODEL, choices=sorted(PRICES), help=f"기본 {DEFAULT_MODEL}")
    parser.add_argument("--effort", default="medium", choices=["low", "medium", "high"], help="생각을 얼마나 깊게 할지 (기본 medium)")
    args = parser.parse_args()

    load_dotenv(PROJECT_ROOT / ".env")  # .env에 ANTHROPIC_API_KEY를 넣었다면 여기서 읽힌다
    client = anthropic.Anthropic()
    toolbox = Toolbox()
    try:
        print("검색 인덱스와 임베딩 모델을 불러오는 중...")
        toolbox.warm_up()
        return chat(client, toolbox, args.model, args.effort)
    finally:
        toolbox.close()


if __name__ == "__main__":
    sys.exit(main())
