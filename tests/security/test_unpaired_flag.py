from collections.abc import Iterator
from pathlib import Path

import pytest
from mcp.server.mcpserver import MCPServer
from starlette.testclient import TestClient

from monty.core.config import HwConfig, ServerConfig
from monty.hw.server import build_app, build_server
from tls_support import TEST_TOKEN

AUTH = {"Authorization": f"Bearer {TEST_TOKEN}"}
PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
MCP_HEADERS = {**AUTH, "Accept": "application/json, text/event-stream"}


@pytest.fixture
def flag(tmp_path: Path) -> Path:
    return tmp_path / "unpaired"


@pytest.fixture
def client(flag: Path) -> Iterator[TestClient]:
    config = HwConfig(server=ServerConfig(host="127.0.0.1", unpaired_file=str(flag)))
    with TestClient(
        build_app(config, TEST_TOKEN), base_url="http://127.0.0.1:8765"
    ) as test:
        yield test


def test_paired_worker_accepts_the_token(client: TestClient) -> None:
    assert client.post("/mcp", headers=MCP_HEADERS, json=PING).status_code == 200


def test_unpaired_flag_refuses_every_request_even_with_the_right_token(
    client: TestClient, flag: Path
) -> None:
    flag.touch()
    assert client.post("/mcp", headers=MCP_HEADERS, json=PING).status_code == 401
    assert client.post("/pairing/forget", headers=AUTH).status_code == 401
    assert client.get("/anything", headers=AUTH).status_code == 401


def test_removing_the_flag_restores_access(client: TestClient, flag: Path) -> None:
    flag.touch()
    assert client.post("/mcp", headers=MCP_HEADERS, json=PING).status_code == 401
    flag.unlink()
    assert client.post("/mcp", headers=MCP_HEADERS, json=PING).status_code == 200


def test_forget_sets_the_flag_and_locks_the_worker(
    client: TestClient, flag: Path
) -> None:
    response = client.post("/pairing/forget", headers=AUTH)
    assert response.status_code == 200
    assert flag.exists()
    assert client.post("/mcp", headers=MCP_HEADERS, json=PING).status_code == 401


def test_forget_requires_the_bearer_token(client: TestClient, flag: Path) -> None:
    assert client.post("/pairing/forget").status_code == 401
    wrong = {"Authorization": "Bearer wrong-token"}
    assert client.post("/pairing/forget", headers=wrong).status_code == 401
    assert not flag.exists()


def test_forget_only_accepts_post(client: TestClient, flag: Path) -> None:
    assert client.get("/pairing/forget", headers=AUTH).status_code == 405
    assert not flag.exists()


@pytest.mark.anyio
async def test_forget_is_not_an_mcp_tool() -> None:
    server: MCPServer = build_server(HwConfig())
    names = {tool.name for tool in await server.list_tools()}
    assert not any("forget" in name or "pair" in name for name in names)
