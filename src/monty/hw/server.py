"""Build and run the hardware worker."""

import uvicorn
from mcp.server.mcpserver import MCPServer
from starlette.applications import Starlette

from monty.core.config import HwConfig
from monty.hw.tools import env, gpio, system

HOST = "127.0.0.1"
PORT = 8765


def build_server(hw_config: HwConfig | None = None) -> MCPServer:
    server = MCPServer("monty-hw")
    system.register(server)
    config = hw_config or HwConfig()
    gpio.register(server, config)
    if config.bme280 is not None:
        env.register(server, config.bme280)
    return server


def build_app(hw_config: HwConfig | None = None) -> Starlette:
    return build_server(hw_config).streamable_http_app(
        json_response=True, stateless_http=True
    )


def main() -> None:
    uvicorn.run(build_app(), host=HOST, port=PORT)
