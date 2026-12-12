"""Exercise the Python MCP server against the running native lab."""

import asyncio
import json
import os
import sys
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main() -> None:
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "csp_lab.cli", "mcp"],
        env=os.environ.copy(),
    )
    async with stdio_client(parameters) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            read_only = {
                tool.name: bool(tool.annotations and tool.annotations.read_only_hint)
                for tool in tools.tools
            }
            assert read_only == {
                "csp_diagnose": True,
                "csp_fault": False,
                "csp_ping": True,
                "csp_send": False,
                "csp_soak": False,
                "csp_stats": True,
                "csp_topology": True,
            }

            async def call(name: str, arguments: dict[str, object] | None = None) -> dict[str, Any]:
                result = await session.call_tool(name, arguments or {})
                assert not result.is_error, result
                assert result.content and result.content[0].type == "text"
                return json.loads(result.content[0].text)

            topology = await call("csp_topology")
            assert topology["protocol"] in (1, 2)
            assert topology["nodes"] == [2, 3]
            assert (await call("csp_ping", {"address": 2}))["reachable"] is True
            assert (await call("csp_ping", {"address": 5}))["reachable"] is False
            assert (await call("csp_diagnose"))["healthy"] is True
            invalid = await session.call_tool("csp_ping", {"address": True})
            assert invalid.is_error
            maximum = 31 if topology["protocol"] == 1 else 16383
            invalid = await session.call_tool("csp_ping", {"address": maximum + 1})
            assert invalid.is_error

            echo = await call("csp_send", {"address": 2, "payload_hex": "68656c6c6f"})
            assert echo == {"target": 2, "port": 10, "replied": True, "reply": "68656c6c6f"}
            stats = await call("csp_stats", {"address": 3})
            assert stats["buffersFree"] > 0 and stats["interface"]["name"] == "ZMQHUB"
            soak = await call("csp_soak", {"address": 3, "count": 200, "size": 32})
            assert soak["healthy"] is True and soak["received"] == 200, soak
            fault = await call("csp_fault", {"scenario": "hub-restart"})
            assert fault["held"] is True, fault
            for name, arguments in (
                ("csp_fault", {"scenario": "node-kill", "node": 4}),
                ("csp_fault", {"scenario": "flood"}),
                ("csp_send", {"address": 2, "port": 9}),
                ("csp_send", {"address": 2, "payload_hex": "abc"}),
                ("csp_stats", {"address": 4}),
                ("csp_soak", {"address": 2, "count": 0}),
            ):
                invalid = await session.call_tool(name, arguments)
                assert invalid.is_error, (name, arguments)
            print(f"MCP smoke test passed for CSP v{topology['protocol']}")


if __name__ == "__main__":
    asyncio.run(main())
