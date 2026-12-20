import json
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Any

import anyio
import pytest
from starlette.types import Receive, Scope, Send

from fleet_support import (
    FAST_CALL_TIMEOUT,
    FAST_HEARTBEAT,
    FAST_OFFLINE_AFTER,
    Fleet,
    Worker,
    make_worker,
    running_fleet,
    serve_http,
    supervised,
    wait_until,
)
from monty.core.config import FleetConfig, HooksConfig
from monty.fleet.alerts import FleetAlerts, run_alerts
from monty.fleet.hooks import HookClient
from monty.fleet.supervisor import supervise_once

HOOKS_TOKEN = "hooks-token-secret-0123456789"
SETTLE_SECONDS = 0.6
HEARTBEAT_GAP_LIMIT_SECONDS = 0.5
OBSERVATION_SECONDS = 2.0


@dataclass
class FakeGateway:
    mode: str = "ok"
    released: bool = False
    received: list[dict[str, Any]] = field(default_factory=lambda: [])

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
        self.received.append({"headers": headers, "body": json.loads(body)})
        while self.mode == "hang" and not self.released:
            await anyio.sleep(0.05)
        status = 503 if self.mode == "unavailable" else 200
        await send({"type": "http.response.start", "status": status, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    @property
    def messages(self) -> list[str]:
        return [item["body"]["message"] for item in self.received]


@asynccontextmanager
async def alerting(tmp_path: Path, gateway: FakeGateway) -> AsyncGenerator[Fleet]:
    from contextlib import ExitStack

    with ExitStack() as stack:
        gateway_url = stack.enter_context(serve_http(gateway))
        hooks = HooksConfig(url=f"{gateway_url}/hooks/agent", enabled=True)
        config = FleetConfig(
            heartbeat_seconds=FAST_HEARTBEAT,
            offline_after_seconds=FAST_OFFLINE_AFTER,
            call_timeout_seconds=FAST_CALL_TIMEOUT,
            hooks=hooks,
        )
        fleet = stack.enter_context(running_fleet(tmp_path, config))
        alerts = FleetAlerts(config, fleet.health)
        client = HookClient(hooks, HOOKS_TOKEN)
        try:
            async with anyio.create_task_group() as group:
                group.start_soon(
                    run_alerts,
                    fleet.registry,
                    alerts,
                    client,
                    config.heartbeat_seconds,
                )
                async with supervised(fleet):
                    yield fleet
                group.cancel_scope.cancel()
        finally:
            gateway.released = True


async def online(fleet: Fleet, *workers: Worker) -> None:
    async def all_online() -> bool:
        return all(fleet.health.online(worker.token) for worker in workers)

    await wait_until(all_online)


async def messages_reach(gateway: FakeGateway, count: int) -> None:
    async def arrived() -> bool:
        return len(gateway.received) >= count

    await wait_until(arrived)


@pytest.mark.anyio
async def test_offline_online_and_hot_each_send_exactly_one_hook(
    tmp_path: Path,
) -> None:
    worker_a = make_worker(tmp_path, "worker-a", 1.0)
    worker_b = make_worker(tmp_path, "worker-b", 2.0)
    worker_a.start()
    worker_b.start()
    gateway = FakeGateway()
    try:
        async with alerting(tmp_path, gateway) as fleet:
            fleet.registry.add(worker_a.record())
            fleet.registry.add(worker_b.record())
            await online(fleet, worker_a, worker_b)
            await anyio.sleep(SETTLE_SECONDS)
            assert gateway.received == []

            await anyio.to_thread.run_sync(worker_b.stop)
            await messages_reach(gateway, 1)
            await anyio.sleep(FAST_OFFLINE_AFTER + SETTLE_SECONDS)
            assert len(gateway.received) == 1, gateway.messages
            assert gateway.messages[0].startswith(
                "monty-fleet: worker worker-b is offline; last seen "
            )

            await anyio.to_thread.run_sync(worker_b.start)
            await messages_reach(gateway, 2)
            await anyio.sleep(SETTLE_SECONDS)
            assert gateway.messages[1] == "monty-fleet: worker worker-b is back online."
            assert len(gateway.received) == 2

            worker_a.temperature = 91.0
            await messages_reach(gateway, 3)
            await anyio.sleep(SETTLE_SECONDS)
            assert gateway.messages[2] == (
                "monty-fleet: worker worker-a CPU is 91 °C (limit 80 °C)."
            )
            assert len(gateway.received) == 3
    finally:
        worker_a.stop()
        worker_b.stop()
    keys = [item["headers"]["idempotency-key"] for item in gateway.received]
    assert len(set(keys)) == 3
    for item in gateway.received:
        assert item["headers"]["authorization"] == f"Bearer {HOOKS_TOKEN}"
        text = json.dumps(item)
        assert worker_a.token not in text
        assert worker_b.token not in text


@pytest.mark.anyio
async def test_a_failing_temperature_read_does_not_take_the_worker_offline(
    tmp_path: Path,
) -> None:
    worker = make_worker(tmp_path, "worker-a", 1.0)
    worker.temperature = None
    worker.start()
    gateway = FakeGateway()
    try:
        async with alerting(tmp_path, gateway) as fleet:
            fleet.registry.add(worker.record())
            await online(fleet, worker)
            await anyio.sleep(FAST_OFFLINE_AFTER + SETTLE_SECONDS)
            assert fleet.health.online(worker.token)
            assert fleet.health.temperature(worker.token) is None
            assert gateway.received == []
    finally:
        worker.stop()


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["hang", "unavailable"])
async def test_a_stuck_gateway_never_delays_the_heartbeats(
    tmp_path: Path, mode: str
) -> None:
    worker_a = make_worker(tmp_path, "worker-a", 1.0)
    worker_b = make_worker(tmp_path, "worker-b", 2.0)
    worker_a.start()
    worker_b.start()
    gateway = FakeGateway(mode=mode)
    try:
        async with alerting(tmp_path, gateway) as fleet:
            fleet.registry.add(worker_a.record())
            fleet.registry.add(worker_b.record())
            await online(fleet, worker_a, worker_b)
            worker_a.temperature = 95.0
            await messages_reach(gateway, 1)
            changes = await _heartbeat_changes(fleet, worker_b)
    finally:
        worker_a.stop()
        worker_b.stop()
    gaps = [later - earlier for earlier, later in pairwise(changes)]
    assert len(changes) >= 5
    assert max(gaps) < HEARTBEAT_GAP_LIMIT_SECONDS


async def _heartbeat_changes(fleet: Fleet, worker: Worker) -> list[float]:
    changes: list[float] = []
    last = fleet.health.last_seen(worker.token)
    deadline = time.monotonic() + OBSERVATION_SECONDS
    while time.monotonic() < deadline:
        seen = fleet.health.last_seen(worker.token)
        if seen != last:
            changes.append(time.monotonic())
            last = seen
        await anyio.sleep(0.01)
    return changes


@pytest.mark.anyio
async def test_a_hung_temperature_read_after_a_slow_ping_keeps_the_worker_online(
    tmp_path: Path,
) -> None:
    worker = make_worker(tmp_path, "worker-a", 1.0)
    worker.stalls = {"ping": 0.4 * FAST_CALL_TIMEOUT, "cpu_temperature": 30.0}
    worker.start()
    try:
        with running_fleet(tmp_path) as fleet:
            fleet.registry.add(worker.record())
            started = time.monotonic()
            await supervise_once(fleet.registry, fleet.health, FAST_CALL_TIMEOUT)
            elapsed = time.monotonic() - started
            assert fleet.health.online(worker.token)
            assert fleet.health.temperature(worker.token) is None
            assert elapsed < FAST_CALL_TIMEOUT
    finally:
        worker.stalls = {}
        worker.stop()
