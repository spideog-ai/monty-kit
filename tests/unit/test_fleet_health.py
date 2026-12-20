from mcp.types import Tool

from monty.fleet.health import FleetHealth


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def tool(name: str) -> Tool:
    return Tool(name=name, input_schema={"type": "object"})


def test_unseen_worker_is_offline_with_no_tools() -> None:
    health = FleetHealth(90, FakeClock())
    assert health.online("t") is False
    assert health.last_seen("t") is None
    assert health.tools("t") == ()


def test_worker_is_online_until_the_threshold_then_offline() -> None:
    clock = FakeClock()
    health = FleetHealth(90, clock)
    health.record_success("t", (tool("ping"),))
    clock.now += 90
    assert health.online("t") is True
    assert [item.name for item in health.tools("t")] == ["ping"]
    clock.now += 0.001
    assert health.online("t") is False
    assert health.tools("t") == ()
    assert health.last_seen("t") == 1000.0


def test_a_new_success_brings_the_worker_back_with_fresh_tools() -> None:
    clock = FakeClock()
    health = FleetHealth(90, clock)
    health.record_success("t", (tool("ping"),))
    clock.now += 500
    health.record_success("t", (tool("uptime"),))
    assert health.online("t") is True
    assert [item.name for item in health.tools("t")] == ["uptime"]


def test_workers_are_tracked_separately() -> None:
    clock = FakeClock()
    health = FleetHealth(10, clock)
    health.record_success("a", ())
    clock.now += 8
    health.record_success("b", ())
    clock.now += 8
    assert health.online("a") is False
    assert health.online("b") is True


def test_temperature_is_none_until_a_reading_arrives() -> None:
    health = FleetHealth(90, FakeClock())
    assert health.temperature("t") is None
    health.record_success("t", ())
    assert health.temperature("t") is None


def test_each_heartbeat_replaces_the_last_temperature_reading() -> None:
    health = FleetHealth(90, FakeClock())
    health.record_success("t", (), 61.5)
    assert health.temperature("t") == 61.5
    health.record_success("t", (), None)
    assert health.temperature("t") is None
