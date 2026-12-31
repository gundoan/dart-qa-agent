"""MCP 서버: 도구 목록이 에이전트와 같은지, 도구 호출이 Toolbox로 이어지는지, 오류를 어떻게 돌려주는지.

서버를 같은 프로세스 안에서 MCP 클라이언트(mcp.Client)로 연결해, 실제 MCP 메시지를 거쳐 확인한다.
DART와 검색 인덱스 대신 가짜 Toolbox를 써서 네트워크와 임베딩 모델 없이 돈다.
"""

import anyio
import pytest
from mcp import Client
from mcp.shared.exceptions import MCPError

from dart_qa.mcp_server import build_server
from dart_qa.tools import TOOLS, Toolbox


class FakeToolbox:
    def __init__(self, result=("{}", False)):
        self.result = result
        self.calls = []

    def run(self, name, tool_input):
        self.calls.append((name, tool_input))
        return self.result


def connect_and(toolbox, action):
    """서버에 연결해 action(client)을 실행하고 그 결과를 돌려준다."""

    async def body():
        async with Client(build_server(toolbox)) as client:
            return await action(client)

    return anyio.run(body)


def test_lists_the_same_tools_as_the_agent():
    result = connect_and(FakeToolbox(), lambda client: client.list_tools())

    assert [t.name for t in result.tools] == [t["name"] for t in TOOLS]
    for tool, original in zip(result.tools, TOOLS):
        assert tool.description == original["description"]
        assert tool.input_schema == original["input_schema"]


def test_call_goes_to_the_toolbox_and_returns_its_text():
    toolbox = FakeToolbox(('{"company": "CJ제일제당"}', False))

    result = connect_and(
        toolbox, lambda client: client.call_tool("get_financials", {"company": "CJ제일제당", "year": 2025})
    )

    assert toolbox.calls == [("get_financials", {"company": "CJ제일제당", "year": 2025})]
    assert result.is_error is False
    assert result.content[0].text == '{"company": "CJ제일제당"}'


def test_tool_error_is_reported_inside_the_result():
    toolbox = FakeToolbox(("'CJ'에 해당하는 회사가 여러 곳입니다.", True))

    result = connect_and(toolbox, lambda client: client.call_tool("get_financials", {"company": "CJ", "year": 2025}))

    assert result.is_error is True
    assert "여러 곳" in result.content[0].text


def test_unknown_tool_is_an_mcp_error_and_runs_nothing():
    toolbox = FakeToolbox()

    async def call_unknown(client):
        with pytest.raises(MCPError, match="모르는 도구"):
            await client.call_tool("delete_everything", {})

    connect_and(toolbox, call_unknown)
    assert toolbox.calls == []


def test_real_toolbox_rejects_bad_input_before_calling_dart():
    # 연도가 빠지면 Toolbox가 DART를 부르기 전에 오류로 돌려준다. dart/index는 건드리지 않으므로 아무 객체나 넣는다.
    toolbox = Toolbox(dart=object(), index=object())

    result = connect_and(toolbox, lambda client: client.call_tool("get_financials", {"company": "삼성전자"}))

    assert result.is_error is True
    assert "year" in result.content[0].text
