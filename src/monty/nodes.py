"""List the fleet's workers by asking the loopback MCP for fleet_status."""

from collections.abc import Sequence
from contextlib import AsyncExitStack
from datetime import datetime
from typing import Any, cast

import anyio
import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

STATUS_TOOL = "fleet_status"
REQUEST_TIMEOUT_SECONDS = 15.0
HEADERS = ("NAME", "STATE", "ONLINE", "LAST SEEN", "URL")


class FleetUnreachable(Exception):
    pass


def fleet_url(host: str, port: int) -> str:
    authority = f"[{host}]" if ":" in host else host
    return f"http://{authority}:{port}/mcp"


async def fetch_workers(url: str, token: str) -> list[dict[str, Any]]:
    try:
        with anyio.fail_after(REQUEST_TIMEOUT_SECONDS):
            return await _fetch(url, token)
    except Exception as error:
        raise FleetUnreachable(
            f"cannot reach the fleet at {url}: {_cause(error)}"
        ) from error


async def _fetch(url: str, token: str) -> list[dict[str, Any]]:
    async with AsyncExitStack() as stack:
        client = await stack.enter_async_context(
            httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"})
        )
        read, write = await stack.enter_async_context(
            streamable_http_client(url, http_client=client)
        )
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        result = await session.call_tool(STATUS_TOOL, {})
    content = result.structured_content
    if result.is_error or content is None:
        raise ValueError(f"{STATUS_TOOL} returned an error")
    return cast("list[dict[str, Any]]", content["workers"])


def _cause(error: BaseException) -> str:
    if isinstance(error, BaseExceptionGroup):
        group = cast("BaseExceptionGroup[BaseException]", error)
        return _cause(group.exceptions[0])
    return type(error).__name__


def relative_age(last_seen: str | None, now: float) -> str:
    if last_seen is None:
        return "never"
    seconds = max(0, round(now - datetime.fromisoformat(last_seen).timestamp()))
    if seconds < 60:
        return f"{seconds} s ago"
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    if seconds < 86400:
        return f"{seconds // 3600} h ago"
    return f"{seconds // 86400} d ago"


def render_table(workers: Sequence[dict[str, Any]], now: float) -> str:
    if not workers:
        return "no workers"
    rows = [
        (
            str(worker["name"]),
            str(worker["state"]),
            "online" if worker["online"] else "offline",
            relative_age(worker["last_seen"], now),
            str(worker["url"]),
        )
        for worker in workers
    ]
    widths = [max(len(row[column]) for row in [HEADERS, *rows]) for column in range(5)]
    return "\n".join(
        "  ".join(
            cell.ljust(width) for cell, width in zip(row, widths, strict=True)
        ).rstrip()
        for row in [HEADERS, *rows]
    )
