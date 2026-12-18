import socket
import ssl
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import anyio
import httpx2
import pytest
from mcp.types import TextContent

from fleet_support import (
    LOOPBACK_TOKEN,
    Fleet,
    Worker,
    fleet_session,
    make_worker,
    running_fleet,
    status_by_name,
    supervised,
    tool_names,
    wait_until,
)
from monty.core.config import FleetConfig
from monty.core.pinning import pinned_ssl_context
from monty.fleet.supervisor import supervise_once


@pytest.fixture
def fleet(tmp_path: Path) -> Iterator[Fleet]:
    with running_fleet(tmp_path) as running:
        yield running


@pytest.fixture
def workers(tmp_path: Path) -> Iterator[tuple[Worker, Worker]]:
    first = make_worker(tmp_path, "worker-a", 111.0)
    second = make_worker(tmp_path, "worker-b", 222.0)
    first.start()
    second.start()
    try:
        yield first, second
    finally:
        first.stop()
        second.stop()


@pytest.mark.anyio
async def test_tools_are_namespaced_and_calls_reach_the_right_worker(
    fleet: Fleet, workers: tuple[Worker, Worker]
) -> None:
    first, second = workers
    fleet.registry.add(first.record())
    fleet.registry.add(second.record())
    async with supervised(fleet), fleet_session(fleet) as session:

        async def both_listed() -> bool:
            return {"worker-a__ping", "worker-b__ping"} <= set(
                await tool_names(session)
            )

        await wait_until(both_listed)
        names = await tool_names(session)
        assert "fleet_status" in names
        assert "ping" not in names
        for expected in ("worker-a__uptime", "worker-b__uptime"):
            assert expected in names
        a_result = await session.call_tool("worker-a__uptime", {})
        b_result = await session.call_tool("worker-b__uptime", {})
        assert a_result.is_error is False
        assert a_result.structured_content == {"seconds": 111.0}
        assert b_result.structured_content == {"seconds": 222.0}
    assert first.log is not None and second.log is not None
    assert first.log.authorizations
    assert set(first.log.authorizations) == {f"Bearer {first.token}".encode()}
    assert set(second.log.authorizations) == {f"Bearer {second.token}".encode()}


@pytest.mark.anyio
@pytest.mark.parametrize("header", [None, "Bearer wrong-token", "Basic abc"])
async def test_loopback_mcp_rejects_missing_or_wrong_bearer(
    fleet: Fleet, header: str | None
) -> None:
    headers = {} if header is None else {"Authorization": header}
    async with httpx2.AsyncClient(headers=headers) as client:
        response = await client.post(
            fleet.mcp_url,
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={"Accept": "application/json, text/event-stream"},
        )
    assert response.status_code == 401


@pytest.mark.anyio
async def test_stopped_worker_goes_offline_and_returns_when_restarted(
    fleet: Fleet, workers: tuple[Worker, Worker]
) -> None:
    first, second = workers
    fleet.registry.add(first.record())
    fleet.registry.add(second.record())
    async with supervised(fleet), fleet_session(fleet) as session:

        async def second_online() -> bool:
            return "worker-b__ping" in await tool_names(session)

        async def second_gone() -> bool:
            return "worker-b__ping" not in await tool_names(session)

        await wait_until(second_online)
        second.stop()
        await wait_until(second_gone)
        status = await status_by_name(session)
        assert status["worker-b"]["online"] is False
        assert status["worker-a"]["online"] is True
        assert "worker-a__ping" in await tool_names(session)
        before = second.requests
        failed = await session.call_tool("worker-b__ping", {})
        assert failed.is_error is True
        assert "worker-b" in _text(failed.content)
        assert second.requests == before
        second.start()
        await wait_until(second_online)
        again = await session.call_tool("worker-b__ping", {})
        assert again.is_error is False


@pytest.mark.anyio
async def test_wrong_pin_never_goes_online_and_no_token_is_sent(
    fleet: Fleet, workers: tuple[Worker, Worker]
) -> None:
    first, second = workers
    fleet.registry.add(first.record(worker_fp=second.fingerprint))
    async with supervised(fleet), fleet_session(fleet) as session:
        await anyio.sleep(1.0)
        assert "worker-a__ping" not in await tool_names(session)
        status = await status_by_name(session)
        assert status["worker-a"]["online"] is False
        assert status["worker-a"]["last_seen"] is None
        failed = await session.call_tool("worker-a__ping", {})
        assert failed.is_error is True
    assert first.requests == 0
    assert second.requests == 0


@pytest.mark.anyio
async def test_pending_record_becomes_paired_after_its_first_heartbeat(
    fleet: Fleet, workers: tuple[Worker, Worker]
) -> None:
    first, _ = workers
    fleet.registry.add(first.record(state="pending"))
    await supervise_once(
        fleet.registry, fleet.health, fleet.config.call_timeout_seconds
    )
    [record] = fleet.registry.records()
    assert record.state == "paired"


@pytest.mark.anyio
async def test_pending_record_that_cannot_be_reached_stays_pending(
    fleet: Fleet, workers: tuple[Worker, Worker]
) -> None:
    first, _ = workers
    first.stop()
    fleet.registry.add(first.record(state="pending"))
    await supervise_once(
        fleet.registry, fleet.health, fleet.config.call_timeout_seconds
    )
    [record] = fleet.registry.records()
    assert record.state == "pending"


@pytest.mark.anyio
async def test_revoking_record_is_retried_until_the_worker_forgets(
    fleet: Fleet, workers: tuple[Worker, Worker]
) -> None:
    first, _ = workers
    first.stop()
    fleet.registry.add(first.record())
    fleet.registry.mark_revoking("worker-a")
    async with supervised(fleet):
        await anyio.sleep(0.5)
        assert len(fleet.registry.records()) == 1
        first.start()

        async def record_removed() -> bool:
            return fleet.registry.records() == ()

        await wait_until(record_removed)
    async with httpx2.AsyncClient(
        verify=_pinned(first), headers={"Authorization": f"Bearer {first.token}"}
    ) as client:
        response = await client.post(
            first.url + "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={"Accept": "application/json, text/event-stream"},
        )
    assert response.status_code == 401


@pytest.mark.anyio
async def test_revoking_record_is_not_listed_or_proxied(
    fleet: Fleet, workers: tuple[Worker, Worker]
) -> None:
    first, _ = workers
    fleet.registry.add(first.record())
    await supervise_once(
        fleet.registry, fleet.health, fleet.config.call_timeout_seconds
    )
    async with fleet_session(fleet) as session:
        assert "worker-a__ping" in await tool_names(session)
        fleet.registry.mark_revoking("worker-a")
        assert "worker-a__ping" not in await tool_names(session)
        before = first.requests
        refused = await session.call_tool("worker-a__ping", {})
        assert refused.is_error is True
        assert "worker-a" in _text(refused.content)
        assert first.requests == before
        status = await status_by_name(session)
        assert status["worker-a"]["state"] == "revoking"


@pytest.mark.anyio
async def test_unknown_worker_and_malformed_names_are_error_results(
    fleet: Fleet,
) -> None:
    async with fleet_session(fleet) as session:
        unknown = await session.call_tool("ghost__ping", {})
        assert unknown.is_error is True
        assert "ghost" in _text(unknown.content)
        bare = await session.call_tool("ping", {})
        assert bare.is_error is True


@pytest.mark.anyio
async def test_worker_tools_with_bad_names_are_dropped(
    fleet: Fleet, tmp_path: Path
) -> None:
    def odd() -> str:
        return "odd"

    worker = make_worker(
        tmp_path,
        "worker-c",
        5.0,
        x__y=odd,
        **{"bad name!": odd, "ok-tool_1": odd, "a" * 65: odd},
    )
    worker.start()
    try:
        fleet.registry.add(worker.record())
        await supervise_once(
            fleet.registry, fleet.health, fleet.config.call_timeout_seconds
        )
        async with fleet_session(fleet) as session:
            names = await tool_names(session)
            assert "worker-c__ok-tool_1" in names
            assert "worker-c__ping" in names
            assert not [name for name in names if "x__y" in name]
            assert not [name for name in names if "bad" in name]
            assert not [name for name in names if "a" * 65 in name]
            refused = await session.call_tool("worker-c__x__y", {})
            assert refused.is_error is True
            assert worker.log is not None
            before = worker.log.requests
            await session.call_tool("worker-c__bad name!", {})
            assert worker.log.requests == before
    finally:
        worker.stop()


@pytest.mark.anyio
async def test_a_worker_that_never_answers_times_out_with_an_error_result(
    tmp_path: Path, workers: tuple[Worker, Worker]
) -> None:
    first, _ = workers
    config = FleetConfig(
        heartbeat_seconds=0.2, offline_after_seconds=60.0, call_timeout_seconds=0.5
    )
    with running_fleet(tmp_path / "silent", config) as silent_fleet:
        silent_fleet.registry.add(first.record())
        await supervise_once(silent_fleet.registry, silent_fleet.health, 0.5)
        first.stop()
        hanging = socket.socket()
        hanging.bind(("127.0.0.1", first.port))
        hanging.listen()
        accepted: list[socket.socket] = []
        threading.Thread(
            target=lambda: accepted.append(hanging.accept()[0]), daemon=True
        ).start()
        try:
            async with fleet_session(silent_fleet) as session:
                with anyio.fail_after(5):
                    result = await session.call_tool("worker-a__ping", {})
                assert result.is_error is True
                assert "worker-a" in _text(result.content)
        finally:
            hanging.close()
            for connection in accepted:
                connection.close()


def _text(content: object) -> str:
    assert isinstance(content, list)
    return " ".join(item.text for item in content if isinstance(item, TextContent))


def _pinned(worker: Worker) -> ssl.SSLContext:
    return pinned_ssl_context(worker.fingerprint)


class Clock:
    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.mark.anyio
async def test_calling_a_worker_marked_offline_by_time_makes_no_network_call(
    tmp_path: Path, workers: tuple[Worker, Worker]
) -> None:
    first, _ = workers
    clock = Clock(time.time())
    with running_fleet(tmp_path / "timed", clock=clock) as timed:
        timed.registry.add(first.record())
        await supervise_once(timed.registry, timed.health, 2.0)
        async with fleet_session(timed) as session:
            assert (await session.call_tool("worker-a__ping", {})).is_error is False
            clock.now += 100
            before = first.requests
            refused = await session.call_tool("worker-a__ping", {})
            assert refused.is_error is True
            assert "offline" in _text(refused.content)
            assert first.requests == before


@pytest.mark.anyio
async def test_a_call_to_a_worker_that_hangs_returns_an_error_within_the_timeout(
    fleet: Fleet, workers: tuple[Worker, Worker]
) -> None:
    first, _ = workers
    fleet.registry.add(first.record())
    await supervise_once(fleet.registry, fleet.health, 2.0)
    first.drip = True
    async with fleet_session(fleet) as session:
        started = time.monotonic()
        with anyio.fail_after(fleet.config.call_timeout_seconds + 2):
            result = await session.call_tool("worker-a__ping", {})
        assert result.is_error is True
        assert "worker-a" in _text(result.content)
        assert time.monotonic() - started < fleet.config.call_timeout_seconds + 2


@pytest.mark.anyio
async def test_a_hanging_worker_does_not_take_the_others_offline(
    tmp_path: Path, workers: tuple[Worker, Worker]
) -> None:
    first, second = workers
    first.drip = True
    config = FleetConfig(
        heartbeat_seconds=0.1, offline_after_seconds=1.5, call_timeout_seconds=0.5
    )
    with running_fleet(tmp_path / "hang", config) as hung:
        hung.registry.add(first.record())
        hung.registry.add(second.record())
        async with supervised(hung), fleet_session(hung) as session:

            async def second_online() -> bool:
                return (await status_by_name(session))["worker-b"]["online"] is True

            await wait_until(second_online)
            for _ in range(8):
                await anyio.sleep(0.3)
                assert (await status_by_name(session))["worker-b"]["online"] is True
            assert (await status_by_name(session))["worker-a"]["online"] is False


@pytest.mark.anyio
@pytest.mark.parametrize("host", ["127.0.0.1", "127.0.0.2", "::1"])
async def test_dns_rebinding_protection_holds_for_every_loopback_host(
    tmp_path: Path, host: str
) -> None:
    try:
        with running_fleet(tmp_path / "bind", host=host) as bound:
            async with httpx2.AsyncClient(
                headers={"Authorization": f"Bearer {LOOPBACK_TOKEN}"}
            ) as client:
                evil = await client.post(
                    bound.mcp_url,
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                    headers={
                        "Accept": "application/json, text/event-stream",
                        "Host": "evil.example",
                    },
                )
            assert evil.status_code == 421
            async with fleet_session(bound) as session:
                assert "fleet_status" in await tool_names(session)
    except OSError as error:
        pytest.skip(f"{host} is not available here: {error}")
