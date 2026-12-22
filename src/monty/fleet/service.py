"""The always-on hub process: pairing, loopback MCP, heartbeats, revocations."""

import argparse
import signal
import sys
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import anyio
import uvicorn
from starlette.types import ASGIApp

from monty.core.certs import fingerprint_sha256
from monty.core.config import ConfigError, FleetConfig, load_config
from monty.core.pairing import ActiveCodeStore
from monty.core.tokens import TokenError, load_token
from monty.fleet.alerts import FleetAlerts, run_alerts
from monty.fleet.events import EventService, RateLimiter
from monty.fleet.health import FleetHealth
from monty.fleet.hooks import HookClient
from monty.fleet.pairing_app import build_pairing_app
from monty.fleet.proxy import build_proxy_app
from monty.fleet.registry import Registry
from monty.fleet.supervisor import run_supervisor

DEFAULT_CONFIG_PATH = "/etc/monty/monty.toml"
FLEET_CREDENTIAL = "monty-fleet-token"
HOOKS_CREDENTIAL = "monty-hooks-token"
SHUTDOWN_GRACE_SECONDS = 10.0


class StartupError(Exception):
    pass


@dataclass(frozen=True)
class FleetSettings:
    config: FleetConfig
    token: str = field(repr=False)
    cert_file: str
    key_file: str
    hooks_token: str | None = field(default=None, repr=False)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="monty-fleet")
    parser.add_argument("--config", default=DEFAULT_CONFIG_PATH)
    return parser.parse_args(argv)


def load_settings(argv: Sequence[str] | None = None) -> FleetSettings:
    arguments = parse_args(argv)
    try:
        config = load_config(arguments.config).fleet
        token = load_token(config.mcp_token_file, credential=FLEET_CREDENTIAL)
        hooks_token = (
            load_token(config.hooks.token_file, credential=HOOKS_CREDENTIAL)
            if config.hooks.enabled
            else None
        )
    except (ConfigError, TokenError) as error:
        raise StartupError(str(error)) from error
    return FleetSettings(
        config=config,
        token=token,
        cert_file=_required_file(config.cert_file, "cert_file", "certificate"),
        key_file=_required_file(config.key_file, "key_file", "key"),
        hooks_token=hooks_token,
    )


def _required_file(path: str | None, setting: str, label: str) -> str:
    if path is None:
        raise StartupError(f"TLS is required: set [fleet] {setting}")
    if not Path(path).is_file():
        raise StartupError(f"TLS {label} file {path} does not exist")
    return path


def new_registry(settings: FleetSettings) -> Registry:
    return Registry(Path(settings.config.registry_file))


def new_health(settings: FleetSettings) -> FleetHealth:
    return FleetHealth(settings.config.offline_after_seconds)


def build_mcp_app(
    settings: FleetSettings, registry: Registry, health: FleetHealth
) -> ASGIApp:
    return build_proxy_app(
        registry,
        health,
        settings.token,
        settings.config.call_timeout_seconds,
        settings.config.photos,
        settings.config.mcp_host,
        settings.config.mcp_port,
    )


def build_pair_app(settings: FleetSettings, registry: Registry) -> ASGIApp:
    store = ActiveCodeStore(Path(settings.config.pairing_dir) / "active.json")
    hub_fp = fingerprint_sha256(Path(settings.cert_file).read_bytes())
    return build_pairing_app(store, registry, hub_fp)


class ServiceServer(uvicorn.Server):
    @contextmanager
    def capture_signals(self) -> Generator[None]:
        yield


async def serve(settings: FleetSettings) -> None:
    registry = new_registry(settings)
    health = new_health(settings)
    config = settings.config
    pairing_server = ServiceServer(
        uvicorn.Config(
            build_pair_app(settings, registry),
            host=config.host,
            port=config.port,
            ssl_certfile=settings.cert_file,
            ssl_keyfile=settings.key_file,
        )
    )
    mcp_server = ServiceServer(
        uvicorn.Config(
            build_mcp_app(settings, registry, health),
            host=config.mcp_host,
            port=config.mcp_port,
        )
    )
    async with anyio.create_task_group() as group:

        async def stop_on_signal() -> None:
            with anyio.open_signal_receiver(signal.SIGINT, signal.SIGTERM) as signals:
                async for _ in signals:
                    pairing_server.should_exit = True
                    mcp_server.should_exit = True
                    await anyio.sleep(SHUTDOWN_GRACE_SECONDS)
                    group.cancel_scope.cancel()
                    return

        async def run_servers() -> None:
            async with anyio.create_task_group() as servers:
                servers.start_soon(pairing_server.serve)
                servers.start_soon(mcp_server.serve)
            group.cancel_scope.cancel()

        group.start_soon(stop_on_signal)
        group.start_soon(run_supervisor, registry, health, config)
        if settings.hooks_token is not None:
            events = EventService(
                HookClient(config.hooks, settings.hooks_token),
                RateLimiter(config.hooks.event_min_interval_seconds),
            )
            group.start_soon(events.run, registry, config.heartbeat_seconds)
            group.start_soon(
                run_alerts,
                registry,
                FleetAlerts(config, health),
                HookClient(config.hooks, settings.hooks_token),
                config.heartbeat_seconds,
            )
        group.start_soon(run_servers)


def main(argv: Sequence[str] | None = None) -> None:
    try:
        settings = load_settings(sys.argv[1:] if argv is None else argv)
    except StartupError as error:
        raise SystemExit(f"monty-fleet: {error}") from error
    anyio.run(serve, settings)
