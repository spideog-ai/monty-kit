import socket
import ssl
from collections.abc import Iterator
from pathlib import Path

import httpx2
import pytest
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from starlette.types import ASGIApp, Receive, Scope, Send

import monty
from monty.core.certs import fingerprint_sha256
from monty.core.config import HwConfig
from monty.core.pinning import pinned_client, pinned_ssl_context
from monty.hw.server import build_app
from tls_support import TEST_TOKEN, RunningServer, serve_tls


class RequestCounter:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.http_requests = 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            self.http_requests += 1
        await self.app(scope, receive, send)


@pytest.fixture
def counted_server(tmp_path: Path) -> Iterator[tuple[RunningServer, RequestCounter]]:
    counter = RequestCounter(build_app(HwConfig(), TEST_TOKEN))
    with serve_tls(counter, tmp_path / "other.pem", tmp_path / "other.key") as running:
        yield running, counter


def pin_of(server: RunningServer) -> str:
    return fingerprint_sha256(server.cert_path.read_bytes())


@pytest.mark.anyio
async def test_pinned_client_calls_ping_over_mcp_on_the_right_cert(
    tls_server: RunningServer,
) -> None:
    async with (
        pinned_client(
            pin_of(tls_server), headers={"Authorization": f"Bearer {TEST_TOKEN}"}
        ) as client,
        streamable_http_client(tls_server.mcp_url, http_client=client) as (
            read,
            write,
        ),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        result = await session.call_tool("ping", {})
        assert result.is_error is False
        assert result.structured_content == {"ok": True, "version": monty.__version__}


@pytest.mark.anyio
async def test_different_cert_for_same_host_is_refused_before_any_request(
    tls_server: RunningServer,
    counted_server: tuple[RunningServer, RequestCounter],
) -> None:
    other, counter = counted_server
    assert pin_of(other) != pin_of(tls_server)
    async with pinned_client(pin_of(tls_server)) as client:
        with pytest.raises(httpx2.ConnectError):
            await client.get(other.mcp_url)
    assert counter.http_requests == 0


@pytest.mark.anyio
async def test_pin_matching_nothing_is_refused(
    counted_server: tuple[RunningServer, RequestCounter],
) -> None:
    other, counter = counted_server
    async with pinned_client("00" * 32) as client:
        with pytest.raises(httpx2.ConnectError):
            await client.get(other.mcp_url)
    assert counter.http_requests == 0


@pytest.mark.anyio
async def test_pin_differing_only_in_the_last_byte_is_refused(
    counted_server: tuple[RunningServer, RequestCounter],
) -> None:
    other, counter = counted_server
    real = pin_of(other)
    near_miss = real[:-2] + ("00" if real[-2:] != "00" else "01")
    async with pinned_client(near_miss) as client:
        with pytest.raises(httpx2.ConnectError):
            await client.get(other.mcp_url)
    assert counter.http_requests == 0


@pytest.mark.anyio
async def test_pin_differing_only_in_the_first_byte_is_refused(
    counted_server: tuple[RunningServer, RequestCounter],
) -> None:
    other, counter = counted_server
    real = pin_of(other)
    near_miss = ("00" if real[:2] != "00" else "01") + real[2:]
    async with pinned_client(near_miss) as client:
        with pytest.raises(httpx2.ConnectError):
            await client.get(other.mcp_url)
    assert counter.http_requests == 0


@pytest.mark.anyio
async def test_correct_pin_reaches_the_server(
    counted_server: tuple[RunningServer, RequestCounter],
) -> None:
    other, counter = counted_server
    async with pinned_client(pin_of(other)) as client:
        response = await client.get(other.mcp_url)
    assert response.status_code == 401
    assert counter.http_requests == 1


@pytest.mark.anyio
async def test_uppercase_pin_matches(
    counted_server: tuple[RunningServer, RequestCounter],
) -> None:
    other, counter = counted_server
    async with pinned_client(pin_of(other).upper()) as client:
        response = await client.get(other.mcp_url)
    assert response.status_code == 401
    assert counter.http_requests == 1


def test_sync_client_with_wrong_pin_is_refused_before_any_request(
    counted_server: tuple[RunningServer, RequestCounter],
) -> None:
    other, counter = counted_server
    with (
        httpx2.Client(verify=pinned_ssl_context("00" * 32)) as client,
        pytest.raises(httpx2.ConnectError),
    ):
        client.get(other.mcp_url)
    assert counter.http_requests == 0


def test_sync_client_with_right_pin_reaches_the_server(
    counted_server: tuple[RunningServer, RequestCounter],
) -> None:
    other, counter = counted_server
    with httpx2.Client(verify=pinned_ssl_context(pin_of(other))) as client:
        response = client.get(other.mcp_url)
    assert response.status_code == 401
    assert counter.http_requests == 1


def test_wrap_socket_with_wrong_pin_raises_on_default_handshake(
    counted_server: tuple[RunningServer, RequestCounter],
) -> None:
    other, counter = counted_server
    context = pinned_ssl_context("00" * 32)
    port = int(other.base_url.rsplit(":", 1)[1])
    with (
        socket.create_connection(("127.0.0.1", port)) as raw,
        pytest.raises(ssl.SSLCertVerificationError),
    ):
        context.wrap_socket(raw)
    assert counter.http_requests == 0


def test_wrap_socket_with_right_pin_completes(
    counted_server: tuple[RunningServer, RequestCounter],
) -> None:
    other, _ = counted_server
    context = pinned_ssl_context(pin_of(other))
    port = int(other.base_url.rsplit(":", 1)[1])
    with (
        socket.create_connection(("127.0.0.1", port)) as raw,
        context.wrap_socket(raw) as wrapped,
    ):
        assert wrapped.version() is not None
