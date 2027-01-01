"""Claude가 도구를 골라 쓰며 답하는 에이전트. Messages API로 도구 루프를 직접 돈다. (결정 15, 17, 24번)

질문 하나의 흐름:
1. 질문을 보내면 Claude가 바로 답하거나, 도구를 쓰겠다고 한다 (stop_reason == "tool_use").
2. 도구를 쓰겠다고 하면 우리 코드가 도구를 실행하고, 결과를 tool_result로 돌려보낸다.
3. Claude가 도구 없이 답을 끝낼 때까지 (stop_reason == "end_turn") 1~2를 반복한다.

이어지는 질문(멀티턴)은 Conversation이 맡는다. 앞선 질문, 도구 호출과 결과, 답을 쌓아 두었다가
다음 질문과 함께 보낸다. ask()는 앞 대화 없이 질문 하나만 하는 경우다 (25문항 평가가 쓴다).

요청마다 토큰 수를 모아 질문 하나의 비용과 시간을 계산한다. 평가에서 그대로 쓴다.
도구를 끈 모드(use_tools=False)는 평가의 비교 기준이다: 같은 모델이 아는 지식만으로 답한다.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from dart_qa.tools import TOOLS, Toolbox

DEFAULT_MODEL = "claude-haiku-5-5"
# 평가 기록에 남는 에이전트 버전. 프롬프트나 도구를 바꾸면 올린다.
# v1: 처음 버전 (결정 19, 20번) / v2: 도구가 영업이익률·순이익률·부채비율을 계산 (결정 21번)
AGENT_VERSION = "v2"
MAX_TOKENS = 8000  # 생각(thinking)도 이 한도 안에서 쓴다
MAX_REQUESTS = 10  # 한 질문에 API를 이보다 많이 부르면 멈춘다 (비용 안전장치)

# 거절(refusal) 시 서버가 다른 모델로 다시 답하게 하는 기능. Sonnet 5.6, Opus 5.6에서 켠다.
# Haiku 5.5에는 이 기능이 없어서 보내지 않는다.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
FALLBACK_MODELS = {"claude-sonnet-5-6", "claude-opus-5-6"}

# 100만 토큰당 달러 (2026-12 기준, 평가 전에 공식 가격표로 다시 확인한다)
# 캐시 쓰기는 5분 캐시 기준 입력 가격의 1.25배.
PRICES = {
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_read": 0.01, "cache_write": 0.125},
    "claude-sonnet-5-6": {"input": 2.00, "output": 10.00, "cache_read": 0.10, "cache_write": 2.50},
    "claude-opus-5-6": {"input": 4.00, "output": 20.00, "cache_read": 0.20, "cache_write": 5.00},
}
# Haiku 5.5는 프롬프트가 10만 토큰을 넘으면 요금표가 5배인 쪽으로 바뀐다.
HAIKU_LONG_PROMPT = 100_000

SYSTEM_WITH_TOOLS = """\
당신은 한국 상장사의 재무와 사업에 대한 질문에 전자공시(DART) 자료를 근거로 답하는 도우미입니다.
오늘 날짜는 {today}입니다. 검색할 수 있는 사업보고서는 2025 사업연도(2026년 3월 공시)입니다.

도구 사용:
- 매출액, 영업이익, 당기순이익, 자산·부채·자본 같은 재무 숫자는 반드시 get_financials로 가져오고, 기억에 있는 숫자는 쓰지 않습니다. 증감률과 영업이익률·순이익률·부채비율은 도구가 계산한 값을 그대로 씁니다. 그 밖의 계산이 필요하면 도구가 준 값으로 계산하고 계산식을 함께 적습니다.
- 실적이 왜 그렇게 나왔는지, 사업 내용, 전망, 위험 요인 같은 설명은 search_reports로 사업보고서 본문을 찾아 근거로 씁니다. 검색어에는 회사 이름과 연도를 넣고, 여러 회사를 비교할 때는 회사마다 따로 검색합니다.
- 사업보고서 검색은 삼성전자, 현대자동차, LG에너지솔루션, 셀트리온, NAVER, 한화에어로스페이스, HD현대중공업, CJ제일제당만 됩니다. 재무 숫자는 다른 상장사도 조회됩니다.

답변:
- 한국어로, 질문에 바로 답하고 근거를 짧게 덧붙입니다.
- 자료에서 찾지 못한 내용은 찾지 못했다고 말하고 추측하지 않습니다.
- 끝에 출처를 붙입니다. 숫자는 '회사 연도 사업보고서 (링크)', 설명은 '회사 사업보고서 > 목차 (링크)'로 씁니다.
"""

SYSTEM_WITHOUT_TOOLS = """\
당신은 한국 상장사의 재무와 사업에 대한 질문에 답하는 도우미입니다.
오늘 날짜는 {today}입니다. 도구 없이 알고 있는 지식으로만 답합니다.

답변:
- 한국어로, 질문에 바로 답하고 근거를 짧게 덧붙입니다.
- 확실하지 않은 숫자나 사실은 모른다고 말하고 추측하지 않습니다.
"""


@dataclass
class Usage:
    """질문 하나 동안 쓴 토큰. 캐시에서 읽은 입력과 캐시에 새로 쓴 입력은 따로 센다 (값이 다르다)."""

    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0

    def add(self, usage: Any) -> None:
        self.input += usage.input_tokens or 0
        self.output += usage.output_tokens or 0
        self.cache_read += getattr(usage, "cache_read_input_tokens", 0) or 0
        self.cache_write += getattr(usage, "cache_creation_input_tokens", 0) or 0


@dataclass
class ToolCall:
    name: str
    input: dict[str, Any]
    is_error: bool
    seconds: float


@dataclass
class AgentResult:
    question: str
    model: str
    use_tools: bool
    answer: str
    stop_reason: str  # end_turn이 정상. refusal, max_tokens, request_limit 등은 답이 없거나 잘렸다
    requests: int  # API 호출 수
    seconds: float
    usage: Usage = field(default_factory=Usage)
    cost_usd: float | None = None  # 가격표에 없는 모델이 답했으면 None
    prompt_tokens: int = 0  # 마지막 요청의 프롬프트 크기. 대화가 이어질수록 커진다
    tool_calls: list[ToolCall] = field(default_factory=list)
    thinking: list[str] = field(default_factory=list)  # 생각 요약 (공부와 디버깅용)


def _prompt_size(usage: Any) -> int:
    """요청 하나의 프롬프트 크기: 새로 읽은 입력 + 캐시에서 읽은 입력 + 캐시에 새로 쓴 입력."""
    cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
    cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
    return (usage.input_tokens or 0) + cache_read + cache_write


def request_cost(model: str, usage: Any) -> float | None:
    """요청 하나의 비용(달러). 가격표에 없는 모델이면 None."""
    key = next((name for name in PRICES if model == name or model.startswith(name + "-")), None)
    if key is None:
        return None
    prices = PRICES[key]
    cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
    cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
    scale = 5 if key == "claude-haiku-5-5" and _prompt_size(usage) > HAIKU_LONG_PROMPT else 1
    total = (
        (usage.input_tokens or 0) * prices["input"]
        + (usage.output_tokens or 0) * prices["output"]
        + cache_read * prices["cache_read"]
        + cache_write * prices["cache_write"]
    )
    return total * scale / 1_000_000


class Conversation:
    """이어지는 질문에 답하는 대화 (결정 24번).

    질문마다 앞선 질문, 도구 호출과 결과, 답을 모두 함께 보낸다. 그래서 "전년보다는?", "카카오는?"처럼
    회사나 연도를 빼고 물어도 앞 대화에서 찾아 답하고, 앞에서 받은 도구 결과는 다시 부르지 않고 쓸 수 있다.
    앞부분은 매번 그대로 다시 보내므로 프롬프트 캐시에서 읽힌다 (캐시 읽기는 입력 가격의 10분의 1).

    답이 정상으로 끝나지 않은 질문(거절, 잘림, 호출 한도, API 오류)은 대화에서 뺀다.
    짝이 없는 도구 호출이나 빈 응답이 남으면 다음 요청이 깨지기 때문이다. 질문 기록(turns)에는 남는다.
    """

    def __init__(
        self,
        *,
        client: Any,
        toolbox: Toolbox | None = None,
        model: str = DEFAULT_MODEL,
        use_tools: bool = True,
        effort: str = "medium",
        today: date | None = None,
    ) -> None:
        """client는 anthropic.Anthropic()이다 (테스트에서는 가짜를 넣는다)."""
        if use_tools and toolbox is None:
            raise ValueError("도구를 쓰려면 toolbox가 필요합니다.")
        self.client = client
        self.toolbox = toolbox
        self.model = model
        self.use_tools = use_tools
        self.effort = effort
        self.system = (SYSTEM_WITH_TOOLS if use_tools else SYSTEM_WITHOUT_TOOLS).format(today=(today or date.today()).isoformat())
        self.messages: list[dict[str, Any]] = []  # API에 보내는 대화 전체
        self.turns: list[AgentResult] = []  # 질문마다의 기록

    def ask(self, question: str) -> AgentResult:
        """앞 대화에 이어 질문 하나에 답한다."""
        start = len(self.messages)
        self.messages.append({"role": "user", "content": question})
        try:
            result = self._answer(question)
        except BaseException:  # API 오류나 Ctrl+C로 멈추면 이번 질문은 없던 일로 하고 오류는 그대로 올린다
            del self.messages[start:]
            raise
        if result.stop_reason != "end_turn":
            del self.messages[start:]
        self.turns.append(result)
        return result

    def _answer(self, question: str) -> AgentResult:
        result = AgentResult(question=question, model=self.model, use_tools=self.use_tools, answer="", stop_reason="", requests=0, seconds=0.0)
        cost: float | None = 0.0
        started = time.perf_counter()

        response = None
        for _ in range(MAX_REQUESTS):
            response = _create(self.client, self.model, self.system, self.messages, self.use_tools, self.effort)
            result.requests += 1
            result.usage.add(response.usage)
            result.prompt_tokens = _prompt_size(response.usage)
            # 거절 후 다른 모델이 대신 답했으면 그 모델 가격으로 센다
            this_cost = request_cost(getattr(response, "model", None) or self.model, response.usage)
            cost = None if cost is None or this_cost is None else cost + this_cost
            result.thinking += [b.thinking for b in response.content if b.type == "thinking" and b.thinking]
            # 생각 블록까지 포함해 응답 전체를 그대로 붙인다. 고치거나 빼면 다음 요청에서 생각이 무효가 된다.
            self.messages.append({"role": "assistant", "content": response.content})
            result.stop_reason = response.stop_reason
            if response.stop_reason == "pause_turn":  # 서버 쪽 도구가 쉬는 경우. 그대로 다시 보내면 이어진다
                continue
            if response.stop_reason != "tool_use":
                break
            tool_results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                tool_started = time.perf_counter()
                content, is_error = self.toolbox.run(block.name, block.input)
                result.tool_calls.append(ToolCall(block.name, dict(block.input), is_error, time.perf_counter() - tool_started))
                tool_result = {"type": "tool_result", "tool_use_id": block.id, "content": content}
                if is_error:
                    tool_result["is_error"] = True
                tool_results.append(tool_result)
            # 한 응답에 도구 호출이 여러 개면 결과도 한 메시지에 모아 보낸다.
            self.messages.append({"role": "user", "content": tool_results})
        else:
            if result.stop_reason in ("tool_use", "pause_turn"):
                result.stop_reason = "request_limit"

        if response is not None:
            result.answer = "\n".join(b.text for b in response.content if b.type == "text").strip()
        result.seconds = time.perf_counter() - started
        result.cost_usd = cost
        return result


def ask(
    question: str,
    *,
    client: Any,
    toolbox: Toolbox | None = None,
    model: str = DEFAULT_MODEL,
    use_tools: bool = True,
    effort: str = "medium",
    today: date | None = None,
) -> AgentResult:
    """앞 대화 없이 질문 하나에 답한다. client는 anthropic.Anthropic()이다 (테스트에서는 가짜를 넣는다)."""
    conversation = Conversation(client=client, toolbox=toolbox, model=model, use_tools=use_tools, effort=effort, today=today)
    return conversation.ask(question)


def _create(client: Any, model: str, system: str, messages: list, use_tools: bool, effort: str) -> Any:
    params: dict[str, Any] = {
        "model": model,
        "max_tokens": MAX_TOKENS,
        # 캐시 지점 1: 시스템 프롬프트 끝. 도구 정의가 그 앞에 붙으므로 둘이 함께 캐시되고,
        # 질문이 바뀌어도 이 앞부분은 다음 질문에서 다시 읽힌다.
        "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        "messages": messages,
        "thinking": {"type": "adaptive", "display": "summarized"},  # 생각 요약을 받아 기록한다 (요금은 같다)
        "output_config": {"effort": effort},
        # 캐시 지점 2 (자동): 대화의 맨 끝. 루프의 다음 요청이 앞선 대화를 다시 읽는다.
        "cache_control": {"type": "ephemeral"},
    }
    if use_tools:
        params["tools"] = TOOLS
    if model in FALLBACK_MODELS:
        return client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **params)
    return client.messages.create(**params)
