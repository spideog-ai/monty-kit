"""Build and run the hardware worker."""

import uvicorn
from mcp.server.mcpserver import MCPServer
from starlette.applications import Starlette

from monty.hw.tools import system

HOST = "127.0.0.1"
PORT = 8765


def build_server() -> MCPServer:
    server = MCPServer("monty-hw")
    system.register(server)
    return server


def build_app() -> Starlette:
    return build_server().streamable_http_app(json_response=True, stateless_http=True)


def main() -> None:
    uvicorn.run(build_app(), host=HOST, port=PORT)
