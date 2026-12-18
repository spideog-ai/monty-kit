import socket
import ssl
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import uvicorn
from starlette.types import ASGIApp

from monty.core.certs import generate_self_signed
from monty.hw.server import GRACEFUL_SHUTDOWN_SECONDS

TEST_TOKEN = "test-token-0123456789"


@dataclass(frozen=True)
class RunningServer:
    base_url: str
    cert_path: Path

    @property
    def mcp_url(self) -> str:
        return f"{self.base_url}/mcp"

    def ssl_context(self) -> ssl.SSLContext:
        return ssl.create_default_context(cafile=str(self.cert_path))


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@contextmanager
def serve_tls(
    app: ASGIApp, cert_path: Path, key_path: Path, port: int | None = None
) -> Iterator[RunningServer]:
    if not cert_path.exists():
        generate_self_signed(cert_path, key_path, "127.0.0.1")
    port = port or free_port()
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            ssl_certfile=str(cert_path),
            ssl_keyfile=str(key_path),
            timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_SECONDS,
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("server did not start")
        time.sleep(0.01)
    try:
        yield RunningServer(f"https://127.0.0.1:{port}", cert_path)
    finally:
        server.should_exit = True
        thread.join(timeout=10)
