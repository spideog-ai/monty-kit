"""Heartbeats to every worker and retries of pending revocations."""

from contextlib import suppress

import anyio
from mcp.client.session import ClientSession
from mcp.types import Tool

from monty.core.config import FleetConfig
from monty.fleet.health import FleetHealth
from monty.fleet.link import worker_session
from monty.fleet.registry import Registry, RegistryError, WorkerRecord
from monty.fleet.revoke import send_forget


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
    try:
        with anyio.fail_after(call_timeout_seconds):
            async with worker_session(record, call_timeout_seconds) as session:
                tools = await _probe(session)
    except Exception:
        return
    health.record_success(record.token, tools)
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
