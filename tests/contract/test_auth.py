import httpx2
import pytest
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

from tls_support import TEST_TOKEN, RunningServer

INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


async def post(server: RunningServer, authorization: str | None) -> httpx2.Response:
    headers = dict(MCP_HEADERS)
    if authorization is not None:
        headers["Authorization"] = authorization
    async with httpx2.AsyncClient(verify=server.ssl_context()) as client:
        return await client.post(server.mcp_url, json=INITIALIZE, headers=headers)


@pytest.mark.anyio
async def test_no_token_is_401(tls_server: RunningServer) -> None:
    response = await post(tls_server, None)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.anyio
async def test_wrong_token_is_401(tls_server: RunningServer) -> None:
    response = await post(tls_server, "Bearer not-the-token")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert TEST_TOKEN not in response.text


@pytest.mark.anyio
async def test_bearer_without_a_token_is_401(tls_server: RunningServer) -> None:
    assert (await post(tls_server, "Bearer")).status_code == 401


@pytest.mark.anyio
async def test_a_different_scheme_is_401(tls_server: RunningServer) -> None:
    response = await post(tls_server, f"Basic {TEST_TOKEN}")
    assert response.status_code == 401


@pytest.mark.anyio
async def test_unauthenticated_get_and_delete_are_401(
    tls_server: RunningServer,
) -> None:
    async with httpx2.AsyncClient(verify=tls_server.ssl_context()) as client:
        assert (await client.get(tls_server.mcp_url)).status_code == 401
        assert (await client.delete(tls_server.mcp_url)).status_code == 401
        assert (await client.get(f"{tls_server.base_url}/anything")).status_code == 401


@pytest.mark.anyio
async def test_right_token_lists_tools_and_pings(tls_server: RunningServer) -> None:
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
        names = [tool.name for tool in (await session.list_tools()).tools]
        assert "ping" in names
        result = await session.call_tool("ping", {})
        assert result.is_error is False
        assert result.structured_content is not None
        assert result.structured_content["ok"] is True


def authorized_headers(host: str) -> dict[str, str]:
    return {
        **MCP_HEADERS,
        "Authorization": f"Bearer {TEST_TOKEN}",
        "Host": host,
    }


@pytest.mark.anyio
@pytest.mark.parametrize("host_name", ["worker-1.local", "192.0.2.7"])
async def test_lan_host_header_is_accepted_with_the_token(
    tls_server: RunningServer, host_name: str
) -> None:
    port = tls_server.base_url.rsplit(":", 1)[1]
    async with httpx2.AsyncClient(verify=tls_server.ssl_context()) as client:
        initialized = await client.post(
            tls_server.mcp_url,
            json=INITIALIZE,
            headers=authorized_headers(f"{host_name}:{port}"),
        )
        listed = await client.post(
            tls_server.mcp_url,
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            headers=authorized_headers(f"{host_name}:{port}"),
        )
    assert initialized.status_code == 200
    assert listed.status_code == 200
    assert "ping" in [tool["name"] for tool in listed.json()["result"]["tools"]]


@pytest.mark.anyio
async def test_loopback_bind_still_rejects_a_foreign_host(
    loopback_tls_server: RunningServer,
) -> None:
    port = loopback_tls_server.base_url.rsplit(":", 1)[1]
    async with httpx2.AsyncClient(verify=loopback_tls_server.ssl_context()) as client:
        response = await client.post(
            loopback_tls_server.mcp_url,
            json=INITIALIZE,
            headers=authorized_headers(f"worker-1.local:{port}"),
        )
    assert response.status_code == 421
