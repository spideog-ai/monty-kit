from collections.abc import Iterator
from pathlib import Path

import pytest

from monty.core.config import HwConfig, ServerConfig
from monty.hw.server import build_app
from tls_support import TEST_TOKEN, RunningServer, serve_tls


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def tls_server(tmp_path: Path) -> Iterator[RunningServer]:
    app = build_app(HwConfig(), TEST_TOKEN)
    with serve_tls(app, tmp_path / "cert.pem", tmp_path / "key.pem") as running:
        yield running


@pytest.fixture
def loopback_tls_server(tmp_path: Path) -> Iterator[RunningServer]:
    config = HwConfig(server=ServerConfig(host="127.0.0.1"))
    app = build_app(config, TEST_TOKEN)
    with serve_tls(app, tmp_path / "cert.pem", tmp_path / "key.pem") as running:
        yield running
