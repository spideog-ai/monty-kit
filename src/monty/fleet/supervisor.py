"""Heartbeats to every worker and retries of pending revocations."""

import math
from contextlib import suppress
from typing import Any

import anyio
from mcp.client.session import ClientSession
from mcp.types import Tool

from monty.core.config import FleetConfig
from monty.fleet.health import FleetHealth
from monty.fleet.link import worker_session
from monty.fleet.registry import Registry, RegistryError, WorkerRecord
from monty.fleet.revoke import send_forget

TEMPERATURE_TOOL = "cpu_temperature"
TEMPERATURE_TIMEOUT_SHARE = 0.5


async def run_supervisor(
    registry: Registry, health: FleetHealth, config: FleetConfig
) -> None:
    while True:
        await supervise_once(registry, health, config.call_timeout_seconds)
        await anyio.sleep(config.heartbeat_seconds)


async def supervise_once(
    registry: Registry, health: FleetHealth, call_timeout_seconds: float
) -> None:
    async with anyio.create_task_group() as group:
        for record in registry.records():
            if record.state == "revoking":
                group.start_soon(_retry_forget, registry, record)
            else:
                group.start_soon(
                    _heartbeat, registry, health, record, call_timeout_seconds
                )


async def _heartbeat(
    registry: Registry,
    health: FleetHealth,
    record: WorkerRecord,
    call_timeout_seconds: float,
) -> None:
    tools: tuple[Tool, ...] | None = None
    temperature: float | None = None
    try:
        with anyio.move_on_after(call_timeout_seconds) as scope:
            async with worker_session(record, call_timeout_seconds) as session:
                tools = await _probe(session)
                remaining = scope.deadline - anyio.current_time()
                temperature = await _read_temperature(
                    session, tools, remaining * TEMPERATURE_TIMEOUT_SHARE
                )
    except Exception:
        pass
    if tools is None:
        return
    health.record_success(record.token, tools, temperature)
    if record.state == "pending":
        with suppress(RegistryError):
            registry.mark_paired(record.name)


async def _retry_forget(registry: Registry, record: WorkerRecord) -> None:
    with suppress(RegistryError):
        await send_forget(registry, record)


async def _probe(session: ClientSession) -> tuple[Tool, ...]:
    ping = await session.call_tool("ping", {})
    if ping.is_error:
        raise RuntimeError("ping failed")
    return tuple((await session.list_tools()).tools)


async def _read_temperature(
    session: ClientSession, tools: tuple[Tool, ...], cap_seconds: float
) -> float | None:
    if all(tool.name != TEMPERATURE_TOOL for tool in tools):
        return None
    celsius: float | None = None
    with anyio.move_on_after(cap_seconds):
        try:
            result = await session.call_tool(TEMPERATURE_TOOL, {})
        except Exception:
            return None
        celsius = None if result.is_error else _celsius(result.structured_content)
    return celsius


def _celsius(content: dict[str, Any] | None) -> float | None:
    value = None if content is None else content.get("celsius")
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None
