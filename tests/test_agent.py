from datetime import date
from types import SimpleNamespace as NS

import pytest

from dart_qa.agent import FALLBACK_BETA, MAX_REQUESTS, Conversation, ask, request_cost
from dart_qa.tools import TOOLS

TODAY = date(2026, 12, 31)


def usage(i=100, o=50, cache_read=0, cache_write=0):
    return NS(input_tokens=i, output_tokens=o, cache_read_input_tokens=cache_read, cache_creation_input_tokens=cache_write)


def response(stop_reason, content, u=None, model="claude-haiku-5-5"):
    return NS(stop_reason=stop_reason, content=content, usage=u or usage(), model=model)


def text(t):
    return NS(type="text", text=t)


def thinking(t):
    return NS(type="thinking", thinking=t)


def tool_use(block_id, name, tool_input):
    return NS(type="tool_use", id=block_id, name=name, input=tool_input)


class FakeMessages:
    """미리 정해 둔 응답을 차례로 돌려주고, 받은 요청을 기록한다. 응답 자리에 예외를 두면 그 예외를 낸다."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def create(self, **params):
        self.calls.append({**params, "messages": list(params["messages"])})  # 그 시점의 대화를 복사해 둔다
        reply = self.responses.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class FakeClient:
    def __init__(self, responses):
        self.messages = FakeMessages(responses)
        self.beta = NS(messages=FakeMessages(responses))


class FakeToolbox:
    def __init__(self, reply=('{"ok": true}', False)):
        self.reply = reply
        self.calls = []

    def run(self, name, tool_input):
        self.calls.append((name, tool_input))
        return self.reply


def test_tool_loop_runs_tools_and_returns_the_final_answer():
    client = FakeClient(
        [
            response(
                "tool_use",
                [thinking("숫자가 필요하다"), tool_use("t1", "get_financials", {"company": "삼성전자", "year": 2025})],
                usage(1000, 100, cache_write=900),
            ),
            response("end_turn", [text("삼성전자의 2025년 매출액은 333조 6,059억원입니다.")], usage(200, 300, cache_read=900)),
        ]
    )
    toolbox = FakeToolbox()
    result = ask("삼성전자 2025년 매출은?", client=client, toolbox=toolbox, today=TODAY)

    assert result.answer == "삼성전자의 2025년 매출액은 333조 6,059억원입니다."
    assert result.stop_reason == "end_turn"
    assert result.requests == 2
    assert toolbox.calls == [("get_financials", {"company": "삼성전자", "year": 2025})]
    assert [(c.name, c.is_error) for c in result.tool_calls] == [("get_financials", False)]
    assert result.thinking == ["숫자가 필요하다"]

    # 두 번째 요청: 질문 → 도구를 부른 응답(그대로) → 도구 결과
    second = client.messages.calls[1]["messages"]
    assert [m["role"] for m in second] == ["user", "assistant", "user"]
    assert second[2]["content"] == [{"type": "tool_result", "tool_use_id": "t1", "content": '{"ok": true}'}]

    assert (result.usage.input, result.usage.output, result.usage.cache_read, result.usage.cache_write) == (1200, 400, 900, 900)
    # Haiku 5.5: 입력 0.10, 출력 0.50, 캐시 읽기 0.01, 캐시 쓰기 0.125 (100만 토큰당 달러)
    expected = (1000 * 0.10 + 100 * 0.50 + 900 * 0.125 + 200 * 0.10 + 300 * 0.50 + 900 * 0.01) / 1_000_000
    assert result.cost_usd == pytest.approx(expected)


def test_request_settings():
    client = FakeClient([response("end_turn", [text("답")])])
    ask("질문", client=client, toolbox=FakeToolbox(), today=TODAY)
    params = client.messages.calls[0]
    assert params["model"] == "claude-haiku-5-5"
    assert params["tools"] == TOOLS
    assert "2026-12-31" in params["system"][0]["text"]
    assert params["output_config"] == {"effort": "medium"}
    # 캐시 지점 두 개: 시스템 프롬프트 끝(질문 사이 재사용)과 대화 끝(루프 안 재사용)
    assert params["system"][-1]["cache_control"] == {"type": "ephemeral"}
    assert params["cache_control"] == {"type": "ephemeral"}
    assert params["thinking"]["type"] == "adaptive"
    assert "temperature" not in params  # Haiku 5.5는 sampling 설정을 보내면 400


def test_without_tools_sends_no_tools():
    client = FakeClient([response("end_turn", [text("모릅니다")])])
    result = ask("질문", client=client, use_tools=False, today=TODAY)
    assert "tools" not in client.messages.calls[0]
    assert "도구 없이" in client.messages.calls[0]["system"][0]["text"]
    assert result.answer == "모릅니다"


def test_tool_errors_are_flagged_to_the_model():
    client = FakeClient(
        [
            response("tool_use", [tool_use("t1", "get_financials", {"company": "없는회사", "year": 2025})]),
            response("end_turn", [text("찾지 못했습니다.")]),
        ]
    )
    result = ask("질문", client=client, toolbox=FakeToolbox(("회사를 찾지 못했습니다.", True)), today=TODAY)
    tool_result = client.messages.calls[1]["messages"][2]["content"][0]
    assert tool_result["is_error"] is True
    assert result.tool_calls[0].is_error


def test_parallel_tool_calls_go_back_in_one_message():
    client = FakeClient(
        [
            response(
                "tool_use",
                [
                    tool_use("a", "get_financials", {"company": "삼성전자", "year": 2025}),
                    tool_use("b", "search_reports", {"query": "삼성전자 2025년 메모리 전망"}),
                ],
            ),
            response("end_turn", [text("답")]),
        ]
    )
    ask("질문", client=client, toolbox=FakeToolbox(), today=TODAY)
    results = client.messages.calls[1]["messages"][2]["content"]
    assert [r["tool_use_id"] for r in results] == ["a", "b"]


def test_request_limit_stops_the_loop():
    loop = [response("tool_use", [tool_use(f"t{i}", "search_reports", {"query": "x"})]) for i in range(MAX_REQUESTS)]
    result = ask("질문", client=FakeClient(loop), toolbox=FakeToolbox(), today=TODAY)
    assert result.requests == MAX_REQUESTS
    assert result.stop_reason == "request_limit"


def test_refusal_returns_no_answer():
    result = ask("질문", client=FakeClient([response("refusal", [])]), toolbox=FakeToolbox(), today=TODAY)
    assert result.stop_reason == "refusal"
    assert result.answer == ""


def test_sonnet_and_opus_turn_on_server_side_fallback():
    client = FakeClient([response("end_turn", [text("답")], model="claude-sonnet-5-6")])
    client.beta.messages.responses = [response("end_turn", [text("답")], model="claude-sonnet-5-6")]
    ask("질문", client=client, toolbox=FakeToolbox(), model="claude-sonnet-5-6", today=TODAY)
    assert client.messages.calls == []
    params = client.beta.messages.calls[0]
    assert params["betas"] == [FALLBACK_BETA]
    assert params["fallbacks"] == "default"


def test_conversation_sends_earlier_turns_with_the_next_question():
    first_turn = [
        response("tool_use", [thinking("숫자가 필요하다"), tool_use("t1", "get_financials", {"company": "삼성전자", "year": 2025})]),
        response("end_turn", [text("영업이익은 43조 6,011억원입니다.")]),
    ]
    second_turn = [response("end_turn", [text("전년보다 33.2% 늘었습니다.")], usage(40, 30, cache_read=1500, cache_write=60))]
    client = FakeClient(first_turn + second_turn)
    conversation = Conversation(client=client, toolbox=FakeToolbox(), today=TODAY)

    first = conversation.ask("삼성전자 2025년 영업이익은?")
    second = conversation.ask("전년보다 몇 % 늘었어?")

    # 두 번째 질문의 요청: 첫 질문 → 도구를 부른 응답 → 도구 결과 → 첫 답 → 두 번째 질문
    sent = client.messages.calls[2]["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user", "assistant", "user"]
    assert sent[0]["content"] == "삼성전자 2025년 영업이익은?"
    assert sent[1]["content"] is first_turn[0].content  # 생각 블록까지 고치지 않고 그대로
    assert sent[3]["content"] is first_turn[1].content
    assert sent[4]["content"] == "전년보다 몇 % 늘었어?"
    assert client.messages.calls[2]["system"] == client.messages.calls[0]["system"]  # 캐시되는 앞부분이 그대로다

    # 기록은 질문마다 따로 남는다. 두 번째 질문은 도구를 다시 부르지 않고 앞 대화로 답했다.
    assert [c.name for c in first.tool_calls] == ["get_financials"]
    assert (second.requests, second.tool_calls, second.answer) == (1, [], "전년보다 33.2% 늘었습니다.")
    assert second.prompt_tokens == 40 + 1500 + 60
    assert conversation.turns == [first, second]


@pytest.mark.parametrize(
    "unfinished",
    [
        [response("refusal", [])],
        [response("tool_use", [tool_use(f"t{i}", "search_reports", {"query": "x"})]) for i in range(MAX_REQUESTS)],
    ],
    ids=["refusal", "request_limit"],
)
def test_a_turn_that_did_not_finish_is_left_out_of_the_conversation(unfinished):
    client = FakeClient([response("end_turn", [text("첫 답")]), *unfinished, response("end_turn", [text("세 번째 답")])])
    conversation = Conversation(client=client, toolbox=FakeToolbox(), today=TODAY)
    conversation.ask("첫 질문")
    stopped = conversation.ask("두 번째 질문")
    conversation.ask("세 번째 질문")

    assert stopped.stop_reason in ("refusal", "request_limit")
    sent = client.messages.calls[-1]["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user"]
    assert (sent[0]["content"], sent[2]["content"]) == ("첫 질문", "세 번째 질문")
    assert len(conversation.turns) == 3  # 대화에서는 뺐어도 기록에는 남는다


def test_an_api_error_leaves_the_conversation_as_it_was():
    client = FakeClient(
        [
            response("end_turn", [text("첫 답")]),
            response("tool_use", [tool_use("t1", "search_reports", {"query": "x"})]),
            RuntimeError("연결이 끊겼다"),  # 도구 결과까지 붙인 뒤 다음 요청에서 실패
        ]
    )
    conversation = Conversation(client=client, toolbox=FakeToolbox(), today=TODAY)
    conversation.ask("첫 질문")
    before = list(conversation.messages)
    with pytest.raises(RuntimeError):
        conversation.ask("두 번째 질문")
    assert conversation.messages == before
    assert len(conversation.turns) == 1


def test_request_cost():
    assert request_cost("claude-haiku-5-5", usage(50_000, 0)) == pytest.approx(50_000 * 0.10 / 1_000_000)
    # 프롬프트가 10만 토큰을 넘으면 Haiku 5.5는 5배 요금표
    assert request_cost("claude-haiku-5-5", usage(200_000, 0)) == pytest.approx(200_000 * 0.50 / 1_000_000)
    assert request_cost("claude-opus-5-6", usage(0, 1_000_000)) == pytest.approx(20.0)
    assert request_cost("some-other-model", usage()) is None
