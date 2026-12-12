"""MCP tools for inspecting and exercising a running CSP lab.

No tool reboots or shuts down a node, reads or writes node memory, or changes
routes: nodes refuse those services, and csp_send reaches only ports 10-63.
csp_fault kills and restarts lab containers, never a process outside the lab.
"""

import json
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from csp_lab import docker, faults

server = MCPServer("csp-lab")
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
# Sends packets that an application may act on; never touches node memory or services.
SENDS = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False
)
# Kills lab containers and starts them again; the lab is usable afterwards when it recovers.
BREAKS = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False
)


@server.tool(
    name="csp_topology",
    description="Read the configured CSP protocol version and simulated nodes",
    annotations=READ_ONLY,
)
def csp_topology() -> str:
    return json.dumps(docker.topology().as_json())


@server.tool(
    name="csp_ping",
    description="Ping a simulated node through libcsp",
    annotations=READ_ONLY,
)
def csp_ping(address: Annotated[int, Field(strict=True, gt=0)]) -> str:
    state = docker.require_state()
    target = docker.parse_address(str(address), state.protocol)
    return json.dumps(docker.ping(target).as_json())


@server.tool(
    name="csp_diagnose",
    description="Ping both nodes and summarize lab health",
    annotations=READ_ONLY,
)
def csp_diagnose() -> str:
    return json.dumps(docker.diagnose().as_json())


@server.tool(
    name="csp_stats",
    description=(
        "Read a node's free packet buffers (CSP_BUF_FREE) and ZMQ interface counters "
        "(CMP IF_STATS): tx, rx, txError, rxError, drop, frame, and bytes"
    ),
    annotations=READ_ONLY,
)
def csp_stats(address: Annotated[int, Field(strict=True, gt=0)]) -> str:
    state = docker.require_state()
    target = docker.parse_node_target(str(address), state.protocol)
    return json.dumps(docker.stats(target).as_json())


@server.tool(
    name="csp_send",
    description=(
        "Send one packet to an application port (10-63) of a node and return the reply as "
        "hexadecimal. Demo nodes 2 and 3 echo on port 10. One send, no retries; a missing "
        "reply does not prove the request was not handled"
    ),
    annotations=SENDS,
)
def csp_send(
    address: Annotated[int, Field(strict=True, gt=0)],
    port: Annotated[int, Field(strict=True, ge=10, le=63)] = docker.ECHO_PORT,
    payload_hex: Annotated[str, Field(max_length=512, pattern=r"^([0-9a-fA-F]{2})*$")] = "",
    timeout_ms: Annotated[int, Field(strict=True, ge=100, le=10000)] = 1500,
) -> str:
    state = docker.require_state()
    target = docker.parse_node_target(str(address), state.protocol)
    result = docker.send(target, port, bytes.fromhex(payload_hex), timeout_ms)
    return json.dumps(result.as_json())


@server.tool(
    name="csp_soak",
    description=(
        "Echo COUNT packets of SIZE bytes through a demo node's port 10, one at a time, and "
        "compare its statistics before and after. healthy is true when every echo returned "
        "intact and no buffer was lost and no error counter rose. Use it to check a libcsp "
        "change for buffer leaks and dropped packets"
    ),
    annotations=SENDS,
)
def csp_soak(
    address: Annotated[int, Field(strict=True, gt=0)],
    count: Annotated[int, Field(strict=True, ge=1, le=docker.SOAK_MAX_COUNT)] = 1000,
    size: Annotated[int, Field(strict=True, ge=4, le=256)] = 64,
) -> str:
    state = docker.require_state()
    target = docker.parse_node_target(str(address), state.protocol)
    return json.dumps(docker.soak(target, count, size).as_json())


@server.tool(
    name="csp_fault",
    description=(
        "Break part of the running demo lab and check what must still hold. node-kill kills "
        "demo node NODE (2 or 3, default 3) during a 10000-packet soak of the other node, then "
        "starts it again: the other node must lose nothing and the killed node must answer "
        "ping within 30 s. hub-restart kills the ZMQ hub and starts it again: both nodes must "
        "answer within 30 s without restarting and get their buffers back. held is true when "
        "every invariant held; each invariant says what was observed"
    ),
    annotations=BREAKS,
)
def csp_fault(
    scenario: Literal["node-kill", "hub-restart"],
    node: Annotated[int, Field(strict=True, ge=2, le=3)] | None = None,
) -> str:
    return json.dumps(faults.run_scenario(scenario, node).as_json())
