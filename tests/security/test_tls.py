import ssl

import httpx2
import pytest

from tls_support import TEST_TOKEN, RunningServer


@pytest.mark.anyio
async def test_plain_http_to_the_tls_port_fails(tls_server: RunningServer) -> None:
    plain_url = tls_server.mcp_url.replace("https://", "http://")
    async with httpx2.AsyncClient() as client:
        with pytest.raises(httpx2.HTTPError):
            await client.post(
                plain_url,
                json={},
                headers={"Authorization": f"Bearer {TEST_TOKEN}"},
            )


@pytest.mark.anyio
async def test_client_without_the_pinned_cert_refuses_the_server(
    tls_server: RunningServer,
) -> None:
    async with httpx2.AsyncClient(verify=ssl.create_default_context()) as client:
        with pytest.raises(httpx2.ConnectError):
            await client.get(tls_server.mcp_url)
