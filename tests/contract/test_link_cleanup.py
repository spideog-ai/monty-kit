import gc
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import anyio
import httpx2
import pytest
from anyio.abc import SocketStream

from fleet_support import make_worker
from monty.core.pinning import ClosingBackend, pinned_client
from monty.fleet.link import worker_session
from tls_support import free_port

CANCEL_AFTER = 0.3
EOF_DEADLINE = 2.0


@pytest.fixture
def no_garbage_collection() -> Iterator[None]:
    gc.collect()
    gc.disable()
    try:
        yield
    finally:
        gc.enable()


@asynccontextmanager
async def silent_tls_peer() -> AsyncIterator[tuple[int, anyio.Event, anyio.Event]]:
    port = free_port()
    hello_seen = anyio.Event()
    closed_by_client = anyio.Event()

    async def serve_silently(client: SocketStream) -> None:
        await client.receive()
        hello_seen.set()
        try:
            while True:
                await client.receive()
        except (anyio.EndOfStream, anyio.BrokenResourceError):
            closed_by_client.set()

    listener = await anyio.create_tcp_listener(local_host="127.0.0.1", local_port=port)
    async with listener, anyio.create_task_group() as group:
        group.start_soon(listener.serve, serve_silently)
        yield port, hello_seen, closed_by_client
        group.cancel_scope.cancel()


async def through_worker_session(tmp_path: Path, port: int) -> None:
    worker = make_worker(tmp_path, "worker-1", 1.0)
    record = replace(worker.record(), url=f"https://127.0.0.1:{port}")
    async with worker_session(record, 5.0):
        pass


async def through_pinned_client(tmp_path: Path, port: int) -> None:
    worker = make_worker(tmp_path, "worker-1", 1.0)
    async with pinned_client(worker.fingerprint, timeout=5.0) as client:
        await client.get(f"https://127.0.0.1:{port}/")


@pytest.mark.anyio
@pytest.mark.usefixtures("no_garbage_collection")
@pytest.mark.parametrize(
    "attempt", [through_worker_session, through_pinned_client], ids=lambda f: f.__name__
)
async def test_a_call_cancelled_mid_handshake_closes_its_connection(
    tmp_path: Path, attempt: Callable[[Path, int], Awaitable[None]]
) -> None:
    async with silent_tls_peer() as (port, hello_seen, closed_by_client):
        with anyio.move_on_after(CANCEL_AFTER) as scope:
            await attempt(tmp_path, port)
        assert scope.cancelled_caught
        assert hello_seen.is_set()
        with anyio.fail_after(EOF_DEADLINE):
            await closed_by_client.wait()


def test_the_pinned_client_pool_still_uses_the_closing_backend(tmp_path: Path) -> None:
    worker = make_worker(tmp_path, "worker-1", 1.0)
    client = pinned_client(worker.fingerprint)
    transport = client._transport  # pyright: ignore[reportPrivateUsage]
    assert isinstance(transport, httpx2.AsyncHTTPTransport)
    backend = transport._pool._network_backend  # pyright: ignore[reportPrivateUsage]
    assert isinstance(backend, ClosingBackend)
