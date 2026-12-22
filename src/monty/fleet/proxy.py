"""The loopback MCP proxy: every worker's tools under one server."""

import json
import re
from datetime import UTC, datetime
from typing import Any

import anyio
from mcp.server.context import ServerRequestContext
from mcp.server.lowlevel.server import Server
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import (
    CallToolRequestParams,
    CallToolResult,
    ListToolsResult,
    PaginatedRequestParams,
    TextContent,
    Tool,
)
from starlette.types import ASGIApp

from monty.core.auth import BearerAuthMiddleware
from monty.core.config import DEFAULT_MCP_HOST, DEFAULT_MCP_PORT, PhotosConfig
from monty.fleet.health import FleetHealth
from monty.fleet.link import worker_session
from monty.fleet.photos import store_photos
from monty.fleet.registry import Registry, WorkerRecord

SEPARATOR = "__"
STATUS_TOOL = "fleet_status"
SAFE_TOOL_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
PROXY_NAME = "monty-fleet"
EMPTY_OBJECT_SCHEMA: dict[str, Any] = {"type": "object", "properties": {}}


def exposed_name(worker: str, tool: str) -> str | None:
    if SAFE_TOOL_NAME.fullmatch(tool) is None or SEPARATOR in tool:
        return None
    return f"{worker}{SEPARATOR}{tool}"


def split_tool_name(name: str) -> tuple[str, str] | None:
    worker, separator, tool = name.partition(SEPARATOR)
    if not separator or not worker or not tool:
        return None
    return worker, tool


def build_proxy_app(
    registry: Registry,
    health: FleetHealth,
    token: str,
    call_timeout_seconds: float,
    photos: PhotosConfig,
    host: str = DEFAULT_MCP_HOST,
    port: int = DEFAULT_MCP_PORT,
) -> ASGIApp:
    async def list_tools(
        _: ServerRequestContext[Any], __: PaginatedRequestParams | None
    ) -> ListToolsResult:
        tools = [_status_tool()]
        for record in registry.records():
            if record.state != "revoking":
                tools.extend(_worker_tools(record, health))
        return ListToolsResult(tools=tools)

    async def call_tool(
        _: ServerRequestContext[Any], params: CallToolRequestParams
    ) -> CallToolResult:
        if params.name == STATUS_TOOL:
            return _status_result(registry, health)
        return await _forward(registry, health, params, call_timeout_seconds, photos)

    server: Server[Any] = Server(
        PROXY_NAME, on_list_tools=list_tools, on_call_tool=call_tool
    )
    app = server.streamable_http_app(
        json_response=True,
        stateless_http=True,
        host=host,
        transport_security=_transport_security(host, port),
    )
    return BearerAuthMiddleware(app, token)


def _transport_security(host: str, port: int) -> TransportSecuritySettings:
    names = [f"[{host}]" if ":" in host else host]
    if host in ("127.0.0.1", "::1"):
        names.append("localhost")
    hosts = [f"{name}:{port}" for name in names]
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=hosts,
        allowed_origins=[f"http://{entry}" for entry in hosts],
    )


def _status_tool() -> Tool:
    return Tool(
        name=STATUS_TOOL,
        description="List every paired worker with its state and whether it is online.",
        input_schema=EMPTY_OBJECT_SCHEMA,
    )


def _worker_tools(record: WorkerRecord, health: FleetHealth) -> list[Tool]:
    renamed: list[Tool] = []
    for tool in health.tools(record.token):
        name = exposed_name(record.name, tool.name)
        if name is not None:
            renamed.append(tool.model_copy(update={"name": name}))
    return renamed


def _status_result(registry: Registry, health: FleetHealth) -> CallToolResult:
    workers = [
        {
            "name": record.name,
            "state": record.state,
            "online": health.online(record.token),
            "last_seen": _iso(health.last_seen(record.token)),
            "url": record.url,
        }
        for record in registry.records()
    ]
    return CallToolResult(
        content=[TextContent(text=json.dumps({"workers": workers}))],
        structured_content={"workers": workers},
    )


def _iso(timestamp: float | None) -> str | None:
    if timestamp is None:
        return None
    return datetime.fromtimestamp(timestamp, UTC).isoformat().replace("+00:00", "Z")


def _error(message: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(text=message)], is_error=True)


async def _forward(
    registry: Registry,
    health: FleetHealth,
    params: CallToolRequestParams,
    call_timeout_seconds: float,
    photos: PhotosConfig,
) -> CallToolResult:
    parts = split_tool_name(params.name)
    if parts is None:
        return _error(f"unknown tool {params.name!r}")
    worker, tool = parts
    record = registry.live(worker)
    if record is None:
        return _error(f"worker {worker} is not paired or is being revoked")
    if not health.online(record.token):
        return _error(f"worker {worker} is offline")
    if exposed_name(worker, tool) is None:
        return _error(f"worker {worker} has no tool {tool!r}")
    try:
        with anyio.fail_after(call_timeout_seconds):
            async with worker_session(record, call_timeout_seconds) as session:
                result = await session.call_tool(tool, params.arguments)
    except Exception as error:
        return _error(f"worker {worker} call failed: {type(error).__name__}")
    return store_photos(photos, worker, result)
