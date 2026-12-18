import httpx2
import pytest
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

import monty
from tls_support import TEST_TOKEN, RunningServer


@pytest.mark.anyio
async def test_ping_is_listed_and_callable_over_tls_with_token(
    tls_server: RunningServer,
) -> None:
    async with (
        httpx2.AsyncClient(
            verify=tls_server.ssl_context(),
            headers={"Authorization": f"Bearer {TEST_TOKEN}"},
        ) as client,
        streamable_http_client(tls_server.mcp_url, http_client=client) as (
            read,
            write,
        ),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        tools = await session.list_tools()
        assert "ping" in [tool.name for tool in tools.tools]
        result = await session.call_tool("ping", {})
        assert result.is_error is False
        assert result.structured_content == {"ok": True, "version": monty.__version__}
