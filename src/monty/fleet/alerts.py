"""Tell the agent when a worker goes offline, comes back, or runs hot."""

import logging
import time
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Literal

import anyio

from monty.core.config import FleetConfig
from monty.fleet.health import FleetHealth
from monty.fleet.hooks import HookClient
from monty.fleet.registry import Registry, RegistryError, WorkerRecord

logger = logging.getLogger(__name__)

AlertKind = Literal["offline", "silent", "online", "hot"]

OFFLINE_MESSAGE = "monty-fleet: worker {name} is offline; last seen {seconds} s ago."
SILENT_MESSAGE = (
    "monty-fleet: worker {name} has not answered since monty-fleet started."
)
ONLINE_MESSAGE = "monty-fleet: worker {name} is back online."
HOT_MESSAGE = (
    "monty-fleet: worker {name} CPU is {celsius:.0f} °C (limit {limit:.0f} °C)."
)


@dataclass(frozen=True)
class Alert:
    kind: AlertKind
    worker: str
    message: str
    key: str


@dataclass
class _WorkerState:
    watched_since: float
    offline_reported: bool = False
    hot_reported: bool = False


class FleetAlerts:
    def __init__(
        self,
        config: FleetConfig,
        health: FleetHealth,
        clock: Callable[[], float] = time.time,
        boot_id: str | None = None,
    ) -> None:
        self._offline_after = config.offline_after_seconds
        self._hot = config.alerts.hot_celsius
        self._cool_below = config.alerts.hot_celsius - config.alerts.cool_margin_celsius
        self._health = health
        self._clock = clock
        self._boot_id = boot_id or uuid.uuid4().hex[:8]
        self._started = clock()
        self._first_poll = True
        self._sent = 0
        self._states: dict[str, _WorkerState] = {}

    def poll(self, records: Iterable[WorkerRecord]) -> list[Alert]:
        now = self._clock()
        paired = [record for record in records if record.state == "paired"]
        for token in set(self._states) - {record.token for record in paired}:
            del self._states[token]
        alerts: list[Alert] = []
        for record in paired:
            if record.token not in self._states:
                since = self._started if self._first_poll else now
                self._states[record.token] = _WorkerState(watched_since=since)
            state = self._states[record.token]
            alerts.extend(self._availability(record, state, now))
            alerts.extend(self._temperature(record, state))
        self._first_poll = False
        return alerts

    def _availability(
        self, record: WorkerRecord, state: _WorkerState, now: float
    ) -> list[Alert]:
        if self._health.online(record.token):
            if not state.offline_reported:
                return []
            state.offline_reported = False
            return [
                self._alert(
                    "online", record.name, ONLINE_MESSAGE.format(name=record.name)
                )
            ]
        if state.offline_reported:
            return []
        seen = self._health.last_seen(record.token)
        if seen is not None:
            state.offline_reported = True
            message = OFFLINE_MESSAGE.format(
                name=record.name, seconds=round(now - seen)
            )
            return [self._alert("offline", record.name, message)]
        if now - state.watched_since > self._offline_after:
            state.offline_reported = True
            return [
                self._alert(
                    "silent", record.name, SILENT_MESSAGE.format(name=record.name)
                )
            ]
        return []

    def _temperature(self, record: WorkerRecord, state: _WorkerState) -> list[Alert]:
        celsius = self._health.temperature(record.token)
        if celsius is None or not self._health.online(record.token):
            return []
        if state.hot_reported:
            if celsius < self._cool_below:
                state.hot_reported = False
            return []
        if celsius < self._hot:
            return []
        state.hot_reported = True
        message = HOT_MESSAGE.format(name=record.name, celsius=celsius, limit=self._hot)
        return [self._alert("hot", record.name, message)]

    def _alert(self, kind: AlertKind, name: str, message: str) -> Alert:
        self._sent += 1
        key = f"alert-{kind}-{name}-{self._boot_id}-{self._sent}"
        return Alert(kind=kind, worker=name, message=message, key=key)


async def run_alerts(
    registry: Registry,
    alerts: FleetAlerts,
    hooks: HookClient,
    interval_seconds: float,
) -> None:
    while True:
        try:
            pending = alerts.poll(registry.records())
        except RegistryError:
            pending = []
        for alert in pending:
            try:
                await hooks.send(alert.message, alert.key)
            except Exception:
                logger.exception(
                    "alert %s for %s was not sent", alert.kind, alert.worker
                )
        await anyio.sleep(interval_seconds)
