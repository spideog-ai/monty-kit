"""An MCP session from the hub to one worker over its pinned certificate."""

from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager

from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

from monty.core.pinning import pinned_client
from monty.fleet.registry import WorkerRecord

MCP_PATH = "/mcp"


@asynccontextmanager
async def worker_session(
    record: WorkerRecord, timeout_seconds: float
) -> AsyncGenerator[ClientSession]:
    async with AsyncExitStack() as stack:
        client = await stack.enter_async_context(
            pinned_client(
                record.worker_fp,
                headers={"Authorization": f"Bearer {record.token}"},
                timeout=timeout_seconds,
            )
        )
        read, write = await stack.enter_async_context(
            streamable_http_client(record.url + MCP_PATH, http_client=client)
        )
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        yield session
