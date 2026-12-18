"""Build and run the hardware worker."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import uvicorn
from mcp.server.mcpserver import MCPServer
from starlette.types import ASGIApp

from monty.core.auth import BearerAuthMiddleware
from monty.core.config import ConfigError, HwConfig, load_config
from monty.core.tokens import TokenError, load_token
from monty.hw.camera import Camera
from monty.hw.events import EventBuffer, EventsRoute
from monty.hw.gpio_backend import GpioBackend, GpiozeroBackend
from monty.hw.tools import camera as camera_tools
from monty.hw.tools import env, gpio, system
from monty.hw.unpaired import ForgetRoute
from monty.hw.watch import start_watchers

DEFAULT_CONFIG_PATH = "/etc/monty/monty.toml"


class StartupError(Exception):
    pass


def build_server(
    hw_config: HwConfig | None = None,
    camera: Camera | None = None,
    backend: GpioBackend | None = None,
) -> MCPServer:
    server = MCPServer("monty-hw")
    system.register(server)
    config = hw_config or HwConfig()
    gpio.register(server, config, backend)
    if config.bme280 is not None:
        env.register(server, config.bme280)
    if config.camera is not None:
        camera_tools.register(server, config.camera, camera)
    return server


def build_app(
    hw_config: HwConfig | None, token: str, backend: GpioBackend | None = None
) -> ASGIApp:
    config = hw_config or HwConfig()
    unpaired_file = Path(config.server.unpaired_file)
    shared_backend = backend or GpiozeroBackend()
    buffer = EventBuffer()
    start_watchers(config.inputs, shared_backend, buffer)
    mcp_app = build_server(config, backend=shared_backend).streamable_http_app(
        json_response=True, stateless_http=True, host=config.server.host
    )
    return BearerAuthMiddleware(
        EventsRoute(ForgetRoute(mcp_app, unpaired_file), buffer),
        token,
        unpaired_file,
    )


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="monty-hw")
    parser.add_argument("--config", default=DEFAULT_CONFIG_PATH)
    return parser.parse_args(argv)


GRACEFUL_SHUTDOWN_SECONDS = 3


def uvicorn_kwargs(argv: Sequence[str] | None = None) -> dict[str, Any]:
    arguments = parse_args(argv)
    try:
        hw_config = load_config(arguments.config).hw
        token = load_token(hw_config.server.token_file)
    except (ConfigError, TokenError) as error:
        raise StartupError(str(error)) from error
    certificate = _required_file(hw_config.server.cert_file, "cert_file", "certificate")
    key = _required_file(hw_config.server.key_file, "key_file", "key")
    return {
        "app": build_app(hw_config, token),
        "host": hw_config.server.host,
        "port": hw_config.server.port,
        "ssl_certfile": certificate,
        "ssl_keyfile": key,
        "timeout_graceful_shutdown": GRACEFUL_SHUTDOWN_SECONDS,
    }


def _required_file(path: str | None, setting: str, label: str) -> str:
    if path is None:
        raise StartupError(f"TLS is required: set [hw.server] {setting}")
    if not Path(path).is_file():
        raise StartupError(f"TLS {label} file {path} does not exist")
    return path


def main(argv: Sequence[str] | None = None) -> None:
    try:
        kwargs = uvicorn_kwargs(sys.argv[1:] if argv is None else argv)
    except StartupError as error:
        raise SystemExit(f"monty-hw: {error}") from error
    uvicorn.run(**kwargs)
