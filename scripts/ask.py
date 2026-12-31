"""에이전트에게 질문하고, 답과 함께 도구 호출·토큰·비용·시간 기록을 보여 준다.

먼저 Claude API 인증이 필요하다: `ant auth login`, 또는 .env에 ANTHROPIC_API_KEY.
도구를 쓰려면 scripts/build_index.py로 검색 인덱스를 만들어 둬야 한다.

실행 예:
    python scripts/ask.py "CJ제일제당이 2025년에 순손실을 낸 이유는?"
    python scripts/ask.py "삼성전자 2025년 영업이익은?" --no-tools        # 도구 없이 (비교용)
    python scripts/ask.py "..." --model claude-sonnet-5-6 --show-thinking
"""

from __future__ import annotations

import argparse
import sys

import anthropic
from dotenv import load_dotenv

from dart_qa.agent import DEFAULT_MODEL, PRICES, AgentResult, ask
from dart_qa.dart import PROJECT_ROOT
from dart_qa.tools import Toolbox


def print_record(result: AgentResult, show_thinking: bool) -> None:
    if show_thinking and result.thinking:
        print("\n--- 생각 요약 ---")
        for summary in result.thinking:
            print(summary)
    print("\n--- 기록 ---")
    mode = "도구 사용" if result.use_tools else "도구 없음"
    print(f"모델 {result.model} · {mode} · 멈춘 이유 {result.stop_reason}")
    print(f"API 호출 {result.requests}번 · 도구 호출 {len(result.tool_calls)}번")
    for call in result.tool_calls:
        args = ", ".join(f"{k}={v!r}" for k, v in call.input.items())
        flag = " [오류]" if call.is_error else ""
        print(f"  - {call.name}({args}) {call.seconds:.1f}초{flag}")
    u = result.usage
    print(f"토큰: 입력 {u.input:,} · 캐시 읽기 {u.cache_read:,} · 캐시 쓰기 {u.cache_write:,} · 출력 {u.output:,}")
    cost = "알 수 없음" if result.cost_usd is None else f"${result.cost_usd:.4f}"
    print(f"비용 {cost} · 시간 {result.seconds:.1f}초")


def main() -> int:
    parser = argparse.ArgumentParser(description="공시 기반 금융 Q&A 에이전트에게 질문하기")
    parser.add_argument("question", help="질문")
    parser.add_argument("--model", default=DEFAULT_MODEL, choices=sorted(PRICES), help=f"기본 {DEFAULT_MODEL}")
    parser.add_argument("--no-tools", action="store_true", help="도구 없이 모델 지식만으로 답하기 (비교용)")
    parser.add_argument("--effort", default="medium", choices=["low", "medium", "high"], help="생각을 얼마나 깊게 할지 (기본 medium)")
    parser.add_argument("--show-thinking", action="store_true", help="모델의 생각 요약도 보여 주기")
    args = parser.parse_args()

    load_dotenv(PROJECT_ROOT / ".env")  # .env에 ANTHROPIC_API_KEY를 넣었다면 여기서 읽힌다
    client = anthropic.Anthropic()
    toolbox = None if args.no_tools else Toolbox()
    try:
        if toolbox is not None:
            print("검색 인덱스와 임베딩 모델을 불러오는 중... (시간 측정에서는 빠진다)")
            toolbox.warm_up()
        result = ask(args.question, client=client, toolbox=toolbox, model=args.model, use_tools=not args.no_tools, effort=args.effort)
    except TypeError as e:
        if "authentication method" not in str(e):
            raise
        print("Claude API 인증 정보가 없습니다. `ant auth login`으로 로그인하거나 .env에 ANTHROPIC_API_KEY를 넣어 주세요.")
        return 1
    except anthropic.AuthenticationError:
        print("Claude API 인증 정보가 잘못됐습니다. 로그인이나 API 키를 확인해 주세요.")
        return 1
    except anthropic.PaymentRequiredError:
        print("Claude API 크레딧이 없습니다. Claude Console의 Billing에서 충전해 주세요.")
        return 1
    except anthropic.BadRequestError as e:
        if "usage limits" in str(e):  # Console에서 직접 정한 월 지출 한도에 닿으면 400이 온다
            print("설정한 월 지출 한도에 도달했습니다. 오류가 풀리는 시각은 아래 메시지에 있습니다.")
            print("더 쓰려면 Claude Console의 Spend limits에서 한도를 올려 주세요.")
            print(e)
            return 1
        if "credit balance" in str(e):
            print("Claude API 크레딧이 부족합니다. Claude Console의 Billing에서 충전해 주세요.")
            return 1
        raise
    except anthropic.CredentialsError:
        print("ant 로그인 정보를 읽지 못했습니다. `ant auth login`을 다시 실행해 주세요.")
        return 1
    finally:
        if toolbox is not None:
            toolbox.close()

    print(f"\n질문: {result.question}\n\n--- 답변 ---")
    print(result.answer or "(답변 없음)")
    print_record(result, args.show_thinking)
    return 0


if __name__ == "__main__":
    sys.exit(main())
