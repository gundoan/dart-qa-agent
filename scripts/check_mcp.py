"""MCP 서버를 MCP 클라이언트로 실제로 띄워 확인한다. (결정 22번)

Claude Desktop 같은 앱과 같은 방식(stdio)으로 서버를 하위 프로세스로 실행하고, MCP 메시지로
도구 목록 → 재무 조회 → 사업보고서 검색 두 번 → 잘못된 입력 → 없는 도구 순서로 부르며 걸린 시간을 보여 준다.

DART API를 실제로 부르므로 .env에 DART_API_KEY가 있어야 하고, 검색 인덱스(scripts/build_index.py)가 있어야 한다.
Claude API는 부르지 않아 비용이 들지 않는다. 검색 인덱스는 한 번에 한 프로세스만 열 수 있으니
ask.py나 run_eval.py가 돌고 있지 않을 때 실행한다.

실행:
    python scripts/check_mcp.py
"""

from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path

import anyio
from mcp import Client, StdioServerParameters
from mcp.shared.exceptions import MCPError


def server_params() -> StdioServerParameters:
    """README의 클라이언트 설정과 같은 명령(dart-qa-mcp)으로 띄운다. pip install -e . 전이면 python -m으로."""
    command = shutil.which("dart-qa-mcp", path=str(Path(sys.executable).parent))
    if command:
        return StdioServerParameters(command=command)
    return StdioServerParameters(command=sys.executable, args=["-m", "dart_qa.mcp_server"])


async def check() -> list[str]:
    failures: list[str] = []

    def expect(ok: bool, what: str) -> None:
        print(f"  {'통과' if ok else '실패'}: {what}")
        if not ok:
            failures.append(what)

    async def call(name: str, arguments: dict):
        start = time.perf_counter()
        result = await client.call_tool(name, arguments)
        return result, time.perf_counter() - start

    server = server_params()
    print(f"서버 실행: {server.command} {' '.join(server.args)}".rstrip())
    start = time.perf_counter()
    async with Client(server) as client:
        info = client.server_info
        print(f"\n[연결] {time.perf_counter() - start:.1f}초 · 서버 {info.name} {info.version}")
        expect(info.name == "dart-qa", "서버 이름이 dart-qa다")
        expect("get_financials" in (client.instructions or ""), "서버 안내문(instructions)을 받았다")

        tools = (await client.list_tools()).tools
        print(f"\n[도구 목록] {', '.join(t.name for t in tools)}")
        expect([t.name for t in tools] == ["get_financials", "search_reports"], "도구 두 개가 보인다")

        result, seconds = await call("get_financials", {"company": "CJ제일제당", "year": 2025})
        print(f"\n[get_financials: CJ제일제당 2025] {seconds:.1f}초")
        expect(not result.is_error, "오류 없이 결과가 왔다")
        if not result.is_error:
            data = json.loads(result.content[0].text)
            for account in data["accounts"]:
                if account["account"] in ("매출액", "영업이익", "당기순이익(손실)", "당기순이익"):
                    print(f"  {account['account']}: {account['current']}")
            print(f"  출처: {data['source']}")
            expect(data["source"].startswith("https://dart.fss.or.kr/"), "DART 출처 링크가 붙어 있다")

        for label, query in (("처음", "CJ제일제당 2025년 순손실 이유"), ("두 번째", "CJ제일제당 바이오 사업 실적")):
            result, seconds = await call("search_reports", {"query": query, "company": "CJ제일제당", "k": 3})
            print(f"\n[search_reports {label}: {query}] {seconds:.1f}초")
            expect(not result.is_error, "오류 없이 결과가 왔다")
            if not result.is_error:
                hits = json.loads(result.content[0].text)["results"]
                for hit in hits:
                    print(f"  {hit['rank']}. {hit['company']} · {hit['section']}")
                expect(len(hits) == 3 and all(h["company"] == "CJ제일제당" for h in hits), "CJ제일제당 결과 3개")

        result, seconds = await call("get_financials", {"company": "CJ제일제당"})
        print(f"\n[잘못된 입력: 연도 없음] {seconds:.1f}초")
        print(f"  {result.content[0].text}")
        expect(result.is_error, "is_error로 알려 준다")

        print("\n[없는 도구: delete_everything]")
        try:
            await client.call_tool("delete_everything", {})
            expect(False, "MCP 오류로 거절한다")
        except MCPError as error:
            print(f"  MCP 오류 {error.code}: {error.message}")
            expect(True, "MCP 오류로 거절한다")
    return failures


def main() -> int:
    failures = anyio.run(check)
    print(f"\n{'모두 통과' if not failures else f'실패 {len(failures)}개: ' + ', '.join(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
