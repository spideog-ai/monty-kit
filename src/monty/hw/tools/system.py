"""System tools for the hardware worker."""

from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel

import monty


class Pong(BaseModel):
    ok: bool
    version: str


def ping() -> Pong:
    """Check that the worker is alive and report its version."""
    return Pong(ok=True, version=monty.__version__)


def register(server: MCPServer) -> None:
    server.add_tool(ping)
