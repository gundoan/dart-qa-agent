"""MCP 서버: 에이전트의 도구 두 개를 MCP(Model Context Protocol)로 공개한다. (결정 22번)

Claude Desktop, Claude Code 같은 MCP 클라이언트가 이 서버를 실행하면, 그 앱의 모델이
get_financials(재무 숫자)와 search_reports(사업보고서 검색)를 바로 부를 수 있다.

- 도구 정의(TOOLS)와 실행(Toolbox.run)은 에이전트와 같은 코드를 쓴다. 정의가 한 곳에만 있어 둘이 어긋나지 않는다.
- 통신은 stdio다. 클라이언트가 이 컴퓨터에서 서버를 하위 프로세스로 띄우고 표준 입출력으로 주고받는다.
  포트나 인증이 필요 없고, DART 키와 검색 인덱스가 이 컴퓨터를 떠나지 않는다.
- 도구 오류(회사 없음, 잘못된 연도 등)는 결과의 is_error로 알려 모델이 보고 다시 시도하게 한다.
  없는 도구 이름은 MCP 오류로 돌려준다 (SDK 문서가 권하는 구분).

실행: python -m dart_qa.mcp_server  (pip install -e . 뒤에는 dart-qa-mcp 명령으로도)
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version
from typing import Any

import anyio
import mcp.types as types
from anyio import to_thread
from mcp import stdio_server
from mcp.server.lowlevel import Server
from mcp.shared.exceptions import MCPError
from mcp.types.jsonrpc import INVALID_PARAMS

from dart_qa.tools import TOOLS, Toolbox

SERVER_NAME = "dart-qa"
INSTRUCTIONS = (
    "한국 상장사의 전자공시(DART) 데이터를 근거로 답할 때 쓴다. 재무 숫자는 get_financials로 가져오고, "
    "증감률과 영업이익률·순이익률·부채비율은 도구가 계산한 값을 그대로 쓴다. 실적이 왜 늘거나 줄었는지 같은 "
    "설명은 search_reports로 사업보고서 본문에서 찾는다. 답에는 도구 결과의 source 링크를 출처로 붙인다."
)
TOOL_NAMES = {t["name"] for t in TOOLS}


def _server_version() -> str:
    try:
        return version("dart-qa-agent")
    except PackageNotFoundError:
        return "0.0.0"


def mcp_tools() -> list[types.Tool]:
    """에이전트의 도구 정의(Messages API 형식)를 MCP 형식으로 바꾼다. 이름, 설명, 입력 스키마는 그대로다."""
    return [types.Tool(name=t["name"], description=t["description"], input_schema=t["input_schema"]) for t in TOOLS]


def build_server(toolbox: Toolbox) -> Server:
    """도구를 실행할 Toolbox를 받아 MCP 서버를 만든다. 테스트에서는 가짜 Toolbox를 넣는다."""
    lock = anyio.Lock()  # 도구는 한 번에 하나씩: 검색 인덱스와 임베딩 모델을 여러 스레드가 동시에 쓰지 않게

    async def list_tools(ctx: Any, params: types.PaginatedRequestParams | None) -> types.ListToolsResult:
        return types.ListToolsResult(tools=mcp_tools())

    async def call_tool(ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        if params.name not in TOOL_NAMES:
            raise MCPError(INVALID_PARAMS, f"모르는 도구입니다: {params.name}")
        async with lock:
            # DART 조회와 임베딩 계산은 시간이 걸리는 동기 코드라, 서버가 멈추지 않게 별도 스레드에서 돌린다
            content, is_error = await to_thread.run_sync(toolbox.run, params.name, params.arguments or {})
        return types.CallToolResult(content=[types.TextContent(text=content)], is_error=is_error)

    return Server(
        SERVER_NAME,
        version=_server_version(),
        instructions=INSTRUCTIONS,
        on_list_tools=list_tools,
        on_call_tool=call_tool,
    )


async def serve() -> None:
    toolbox = Toolbox()  # DART 클라이언트와 검색 인덱스는 처음 쓸 때 연다 (임베딩 모델은 첫 검색 때 약 10초)
    server = build_server(toolbox)
    try:
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())
    finally:
        toolbox.close()


def main() -> None:
    anyio.run(serve)


if __name__ == "__main__":
    main()
