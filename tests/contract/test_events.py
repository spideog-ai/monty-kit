import json
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import anyio
import pytest
from gpiozero.pins.mock import MockFactory  # pyright: ignore[reportMissingTypeStubs]
from starlette.types import Receive, Scope, Send

from fleet_support import (
    Fleet,
    fleet_session,
    make_worker,
    running_fleet,
    serve_http,
    supervised,
    wait_until,
)
from monty.core.config import HooksConfig, HwConfig, InputPin, OutputPin, ServerConfig
from monty.fleet.events import EventService, RateLimiter
from monty.fleet.hooks import HookClient
from monty.hw.gpio_backend import GpiozeroBackend
from monty.hw.server import build_app

PIR = 27
LAMP = 17
HOOKS_TOKEN = "hooks-token-secret-0123456789"
EVENT_WAIT = 2.0


@dataclass
class FakeGateway:
    fleet: Fleet
    received: list[dict[str, Any]] = field(default_factory=lambda: [])
    tool_results: list[Any] = field(default_factory=lambda: [])

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        body = b""
        more = True
        while more:
            message = await receive()
            body += message.get("body", b"")
            more = message.get("more_body", False)
        headers = {
            name.decode().lower(): value.decode() for name, value in scope["headers"]
        }
        self.received.append({"path": scope["path"], "headers": headers, "body": body})
        async with fleet_session(self.fleet) as session:
            result = await session.call_tool(
                "worker-b__set_output", {"pin": LAMP, "on": True}
            )
        self.tool_results.append(result)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})


def hw_app(
    root: Path, name: str, token: str, factory: MockFactory, config: HwConfig
) -> Any:
    return build_app(config, token, GpiozeroBackend(factory))


@pytest.fixture
def fleet(tmp_path: Path) -> Iterator[Fleet]:
    with running_fleet(tmp_path) as running:
        yield running


@pytest.mark.anyio
async def test_an_edge_on_worker_a_switches_an_output_on_worker_b(
    tmp_path: Path, fleet: Fleet
) -> None:
    factory_a = MockFactory()
    factory_b = MockFactory()
    worker_a = make_worker(tmp_path, "worker-a", 1.0)
    worker_b = make_worker(tmp_path, "worker-b", 2.0)
    config_a = HwConfig(
        inputs=(
            InputPin(pin=PIR, name="pir", pull_up=False, watch="rising", debounce_ms=0),
        ),
        server=ServerConfig(
            host="127.0.0.1", unpaired_file=str(worker_a.unpaired_file)
        ),
    )
    config_b = HwConfig(
        outputs=(OutputPin(pin=LAMP, name="lamp", max_on_seconds=30),),
        server=ServerConfig(
            host="127.0.0.1", unpaired_file=str(worker_b.unpaired_file)
        ),
    )
    worker_a.hw_app = hw_app(tmp_path, "a", worker_a.token, factory_a, config_a)
    worker_b.hw_app = hw_app(tmp_path, "b", worker_b.token, factory_b, config_b)
    worker_a.start()
    worker_b.start()
    gateway = FakeGateway(fleet)
    started = time.monotonic()
    try:
        with serve_http(gateway) as gateway_url:
            hooks_config = HooksConfig(
                url=f"{gateway_url}/hooks/agent",
                enabled=True,
                channel="chat",
                to="room",
            )
            service = EventService(
                HookClient(hooks_config, HOOKS_TOKEN),
                RateLimiter(hooks_config.event_min_interval_seconds),
                EVENT_WAIT,
            )
            fleet.registry.add(worker_a.record())
            fleet.registry.add(worker_b.record())
            async with anyio.create_task_group() as group:
                group.start_soon(
                    service.run, fleet.registry, fleet.config.heartbeat_seconds
                )
                async with supervised(fleet):

                    async def watching() -> bool:
                        return service.cursor(worker_a.token) is not None

                    await wait_until(watching)

                    async def both_online() -> bool:
                        return all(
                            fleet.health.online(worker.token)
                            for worker in (worker_a, worker_b)
                        )

                    await wait_until(both_online)
                    assert factory_b.pin(LAMP).state == 0
                    edge_at = time.monotonic()
                    factory_a.pin(PIR).drive_high()

                    async def lamp_on() -> bool:
                        return factory_b.pin(LAMP).state == 1

                    await wait_until(lamp_on)
                    assert time.monotonic() - edge_at < 2
                group.cancel_scope.cancel()
    finally:
        worker_a.stop()
        worker_b.stop()
    assert time.monotonic() - started < 9
    (request,) = gateway.received
    assert request["path"] == "/hooks/agent"
    headers = request["headers"]
    assert headers["authorization"] == f"Bearer {HOOKS_TOKEN}"
    assert re.fullmatch(r"[0-9a-f]{32}", headers["idempotency-key"])
    body = json.loads(request["body"])
    assert set(body) == {"message", "channel", "to"}
    assert (body["channel"], body["to"]) == ("chat", "room")
    assert body["message"].startswith(
        "Event from worker worker-a: input pir went rising at "
    )
    (result,) = gateway.tool_results
    assert result.is_error is False
    assert result.structured_content["on"] is True
    assert result.structured_content["name"] == "lamp"
