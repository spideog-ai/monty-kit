import pytest

from monty.core.config import AlertsConfig, FleetConfig
from monty.fleet.alerts import Alert, FleetAlerts
from monty.fleet.health import FleetHealth
from monty.fleet.registry import State, WorkerRecord

OFFLINE_AFTER = 60.0
HOT = 80.0
MARGIN = 5.0
BOOT = "abc12345"


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def record(name: str = "worker-a", state: State = "paired") -> WorkerRecord:
    return WorkerRecord(
        name=name,
        url=f"https://{name}.local:8765",
        worker_fp="f" * 64,
        token=f"{name}-secret-token-0123456789",
        paired_at=0.0,
        state=state,
    )


class Rig:
    def __init__(self) -> None:
        self.clock = FakeClock()
        self.config = FleetConfig(
            offline_after_seconds=OFFLINE_AFTER,
            alerts=AlertsConfig(hot_celsius=HOT, cool_margin_celsius=MARGIN),
        )
        self.health = FleetHealth(OFFLINE_AFTER, self.clock)
        self.alerts = FleetAlerts(self.config, self.health, self.clock, BOOT)

    def poll(self, *records: WorkerRecord) -> list[Alert]:
        return self.alerts.poll(records)

    def beat(self, worker: WorkerRecord, temperature: float | None = None) -> None:
        self.health.record_success(worker.token, (), temperature)

    def advance(self, seconds: float) -> None:
        self.clock.now += seconds


@pytest.fixture
def rig() -> Rig:
    return Rig()


def messages(alerts: list[Alert]) -> list[str]:
    return [alert.message for alert in alerts]


def test_a_healthy_worker_raises_nothing(rig: Rig) -> None:
    worker = record()
    rig.beat(worker, 50.0)
    assert rig.poll(worker) == []
    rig.advance(OFFLINE_AFTER)
    assert rig.poll(worker) == []


def test_going_offline_alerts_once_with_the_seconds_since_last_seen(rig: Rig) -> None:
    worker = record()
    rig.beat(worker)
    rig.poll(worker)
    rig.advance(OFFLINE_AFTER + 5)
    assert messages(rig.poll(worker)) == [
        "monty-fleet: worker worker-a is offline; last seen 65 s ago."
    ]


def test_no_repeat_while_still_offline(rig: Rig) -> None:
    worker = record()
    rig.beat(worker)
    rig.advance(OFFLINE_AFTER + 1)
    assert len(rig.poll(worker)) == 1
    for _ in range(5):
        rig.advance(30)
        assert rig.poll(worker) == []


def test_coming_back_alerts_once_and_a_second_outage_alerts_again(rig: Rig) -> None:
    worker = record()
    rig.beat(worker)
    rig.advance(OFFLINE_AFTER + 1)
    rig.poll(worker)
    rig.beat(worker)
    assert messages(rig.poll(worker)) == [
        "monty-fleet: worker worker-a is back online."
    ]
    assert rig.poll(worker) == []
    rig.advance(OFFLINE_AFTER + 1)
    assert [alert.kind for alert in rig.poll(worker)] == ["offline"]


def test_online_without_a_prior_offline_alert_is_silent(rig: Rig) -> None:
    worker = record()
    rig.beat(worker)
    assert rig.poll(worker) == []
    rig.beat(worker)
    assert rig.poll(worker) == []


def test_a_worker_never_seen_alerts_once_after_the_offline_threshold(rig: Rig) -> None:
    worker = record()
    assert rig.poll(worker) == []
    rig.advance(OFFLINE_AFTER)
    assert rig.poll(worker) == []
    rig.advance(1)
    assert messages(rig.poll(worker)) == [
        "monty-fleet: worker worker-a has not answered since monty-fleet started."
    ]
    rig.advance(300)
    assert rig.poll(worker) == []


def test_a_silent_worker_that_finally_answers_is_reported_back_online(
    rig: Rig,
) -> None:
    worker = record()
    rig.poll(worker)
    rig.advance(OFFLINE_AFTER + 1)
    rig.poll(worker)
    rig.beat(worker)
    assert [alert.kind for alert in rig.poll(worker)] == ["online"]


def test_a_worker_paired_later_gets_a_full_grace_period(rig: Rig) -> None:
    rig.poll()
    rig.advance(500)
    worker = record()
    assert rig.poll(worker) == []
    rig.advance(OFFLINE_AFTER)
    assert rig.poll(worker) == []
    rig.advance(1)
    assert [alert.kind for alert in rig.poll(worker)] == ["silent"]


def test_hot_alerts_once_at_the_limit_and_formats_the_message(rig: Rig) -> None:
    worker = record()
    rig.beat(worker, HOT - 0.1)
    assert rig.poll(worker) == []
    rig.beat(worker, HOT)
    assert messages(rig.poll(worker)) == [
        "monty-fleet: worker worker-a CPU is 80 °C (limit 80 °C)."
    ]


def test_no_repeat_while_still_hot(rig: Rig) -> None:
    worker = record()
    rig.beat(worker, 85.0)
    assert len(rig.poll(worker)) == 1
    for temperature in (86.0, 90.0, 85.0, 79.0, 76.0):
        rig.beat(worker, temperature)
        assert rig.poll(worker) == []


def test_hysteresis_rearms_only_below_the_cool_margin(rig: Rig) -> None:
    worker = record()
    rig.beat(worker, 85.0)
    rig.poll(worker)
    rig.beat(worker, HOT - MARGIN)
    assert rig.poll(worker) == []
    rig.beat(worker, HOT)
    assert rig.poll(worker) == []
    rig.beat(worker, HOT - MARGIN - 0.1)
    assert rig.poll(worker) == []
    rig.beat(worker, HOT)
    assert [alert.kind for alert in rig.poll(worker)] == ["hot"]


def test_a_missing_reading_neither_alerts_nor_rearms(rig: Rig) -> None:
    worker = record()
    rig.beat(worker, 85.0)
    rig.poll(worker)
    rig.beat(worker, None)
    assert rig.poll(worker) == []
    rig.beat(worker, 85.0)
    assert rig.poll(worker) == []


def test_a_stale_hot_reading_from_an_offline_worker_does_not_alert(rig: Rig) -> None:
    worker = record()
    rig.beat(worker, 95.0)
    rig.advance(OFFLINE_AFTER + 1)
    assert [alert.kind for alert in rig.poll(worker)] == ["offline"]


@pytest.mark.parametrize("state", ["pending", "revoking"])
def test_workers_that_are_not_paired_never_alert(rig: Rig, state: State) -> None:
    worker = record(state=state)
    rig.beat(worker, 99.0)
    assert rig.poll(worker) == []
    rig.advance(OFFLINE_AFTER * 10)
    assert rig.poll(worker) == []


def test_a_pending_worker_that_pairs_is_judged_from_then(rig: Rig) -> None:
    pending = record(state="pending")
    rig.poll(pending)
    rig.advance(OFFLINE_AFTER * 5)
    assert rig.poll(record()) == []


def test_a_removed_worker_is_forgotten_and_a_return_starts_afresh(rig: Rig) -> None:
    worker = record()
    rig.beat(worker, 90.0)
    assert [alert.kind for alert in rig.poll(worker)] == ["hot"]
    rig.advance(OFFLINE_AFTER + 1)
    assert [alert.kind for alert in rig.poll(worker)] == ["offline"]
    assert rig.poll() == []
    rig.beat(worker, 90.0)
    assert [alert.kind for alert in rig.poll(worker)] == ["hot"]


def test_two_workers_alert_independently_in_record_order(rig: Rig) -> None:
    first, second = record("worker-a"), record("worker-b")
    rig.beat(first)
    rig.beat(second, 90.0)
    rig.advance(30)
    rig.beat(second, 90.0)
    rig.advance(OFFLINE_AFTER - 29)
    alerts = rig.poll(first, second)
    assert [(alert.kind, alert.worker) for alert in alerts] == [
        ("offline", "worker-a"),
        ("hot", "worker-b"),
    ]


def test_keys_are_unique_carry_the_boot_id_and_never_the_token(rig: Rig) -> None:
    first, second = record("worker-a"), record("worker-b")
    rig.beat(first, 90.0)
    rig.beat(second, 90.0)
    rig.advance(OFFLINE_AFTER + 1)
    rig.beat(first, 90.0)
    sent = rig.poll(first, second)
    rig.beat(first, 90.0)
    rig.beat(second)
    sent += rig.poll(first, second)
    keys = [alert.key for alert in sent]
    assert len(keys) == len(set(keys)) >= 3
    for alert in sent:
        assert BOOT in alert.key
        assert alert.kind in alert.key
        assert alert.worker in alert.key
    forbidden = [first.token, second.token, "secret"]
    for alert in sent:
        for text in (alert.message, alert.key, repr(alert)):
            assert not any(part in text for part in forbidden)


def test_the_alert_object_does_not_expose_the_token_in_its_repr(rig: Rig) -> None:
    worker = record()
    rig.beat(worker, 90.0)
    (alert,) = rig.poll(worker)
    assert worker.token not in repr(alert)
    assert worker.token not in repr(rig.alerts)


def test_default_config_reports_an_unplugged_worker_within_two_minutes() -> None:
    config = FleetConfig()
    worst_case = (
        config.offline_after_seconds
        + config.heartbeat_seconds
        + config.call_timeout_seconds
    )
    assert worst_case <= 120
