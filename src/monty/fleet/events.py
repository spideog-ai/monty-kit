"""Long-poll each paired worker for input edges and turn them into agent hooks."""

import json
import logging
import re
import time
from collections.abc import Awaitable, Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast

import anyio
import httpx2
from anyio.abc import TaskGroup

from monty.core.config import EVENT_PIN_PATTERN
from monty.core.pinning import pinned_client
from monty.fleet.hooks import HookClient, Sleep
from monty.fleet.registry import Registry, RegistryError, WorkerRecord

logger = logging.getLogger(__name__)

EVENTS_PATH = "/events"
EVENT_KIND = "input_edge"
EDGES = frozenset({"rising", "falling"})
EVENT_ID_PATTERN = re.compile(r"[0-9a-f]{32}")
MAX_TIMESTAMP_LENGTH = 64
DEFAULT_WAIT_SECONDS = 25.0
READ_TIMEOUT_MARGIN_SECONDS = 5.0
POLL_DEADLINE_MARGIN_SECONDS = 10.0
CLOSE_SECONDS = 2.0
MAX_BODY_BYTES = 64 * 1024
MAX_EVENTS_PER_REPLY = 64
BOOT_PATTERN = re.compile(r"[0-9a-f]{32}")
INITIAL_BACKOFF_SECONDS = 1.0
MAX_BACKOFF_SECONDS = 30.0
MESSAGE_TEMPLATE = (
    "Event from worker {worker}: input {pin} went {edge} at {at}. "
    "Before you reply, use skills_read to read the skill for events from workers, "
    "then do what it says."
)


@dataclass(frozen=True)
class WorkerEvent:
    id: str
    kind: str
    pin: str
    edge: str
    at: str


def parse_event(raw: object) -> WorkerEvent | None:
    if not isinstance(raw, dict):
        return None
    fields = cast("dict[str, Any]", raw)
    identifier, kind, pin = fields.get("id"), fields.get("kind"), fields.get("pin")
    edge, at = fields.get("edge"), fields.get("at")
    if kind != EVENT_KIND or edge not in EDGES:
        return None
    if not isinstance(pin, str) or EVENT_PIN_PATTERN.fullmatch(pin) is None:
        return None
    if (
        not isinstance(identifier, str)
        or EVENT_ID_PATTERN.fullmatch(identifier) is None
    ):
        return None
    moment = _parse_time(at)
    if moment is None:
        return None
    return WorkerEvent(
        id=identifier, kind=kind, pin=pin, edge=cast("str", edge), at=moment
    )


def _parse_time(value: object) -> str | None:
    if not isinstance(value, str) or not 0 < len(value) <= MAX_TIMESTAMP_LENGTH:
        return None
    try:
        return datetime.fromisoformat(value).isoformat()
    except ValueError:
        return None


def event_message(worker: str, event: WorkerEvent) -> str:
    return MESSAGE_TEMPLATE.format(
        worker=worker, pin=event.pin, edge=event.edge, at=event.at
    )


class RateLimiter:
    def __init__(
        self, interval_seconds: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._interval = interval_seconds
        self._clock = clock
        self._last: dict[tuple[str, str], float] = {}

    def allow(self, worker: str, pin: str) -> bool:
        now = self._clock()
        last = self._last.get((worker, pin))
        if last is not None and now - last < self._interval:
            return False
        self._last[(worker, pin)] = now
        return True


class WorkerPoller:
    def __init__(
        self,
        record: WorkerRecord,
        hooks: HookClient,
        limiter: RateLimiter,
        wait_seconds: float,
        sleep: Sleep,
    ) -> None:
        self.record = record
        self.cursor: int | None = None
        self.boot: str | None = None
        self._resyncing = False
        self._hooks = hooks
        self._limiter = limiter
        self._wait = wait_seconds
        self._sleep = sleep

    async def run(self) -> None:
        client = pinned_client(
            self.record.worker_fp,
            headers={"Authorization": f"Bearer {self.record.token}"},
            timeout=self._wait + READ_TIMEOUT_MARGIN_SECONDS,
        )
        try:
            await self._poll_forever(client)
        finally:
            with anyio.CancelScope(shield=True), anyio.move_on_after(CLOSE_SECONDS):
                await client.aclose()

    async def _poll_forever(self, client: httpx2.AsyncClient) -> None:
        delay = INITIAL_BACKOFF_SECONDS
        while True:
            try:
                await self._poll_once(client)
                delay = INITIAL_BACKOFF_SECONDS
            except Exception as error:
                logger.warning(
                    "event poll of %s failed: %s",
                    self.record.name,
                    type(error).__name__,
                )
                await self._sleep(delay)
                delay = min(delay * 2, MAX_BACKOFF_SECONDS)

    async def _poll_once(self, client: httpx2.AsyncClient) -> None:
        wait = 0.0 if self._resyncing else self._wait
        params: dict[str, Any] = (
            {} if self.cursor is None else {"after": self.cursor, "wait": wait}
        )
        with anyio.fail_after(self._wait + POLL_DEADLINE_MARGIN_SECONDS):
            async with client.stream(
                "GET", self.record.url + EVENTS_PATH, params=params
            ) as response:
                response.raise_for_status()
                body = await _read_capped(response)
        seq, boot, events = _read_page(json.loads(body))
        self._resyncing = False
        if self.boot is not None and boot != self.boot:
            logger.info("worker %s restarted; resyncing", self.record.name)
            self.boot = boot
            self.cursor = 0
            self._resyncing = True
            return
        self.boot = boot
        if len(events) > MAX_EVENTS_PER_REPLY:
            logger.warning(
                "dropped a poll of %s: %d events", self.record.name, len(events)
            )
        elif self.cursor is not None:
            for raw in events:
                await self._handle(raw)
        self.cursor = seq

    async def _handle(self, raw: object) -> None:
        event = parse_event(raw)
        if event is None:
            logger.warning("dropped an invalid event from %s", self.record.name)
            return
        if not self._limiter.allow(self.record.name, event.pin):
            logger.info(
                "dropped event %s from %s: rate limited", event.id, self.record.name
            )
            return
        await self._hooks.send(event_message(self.record.name, event), event.id)


async def _read_capped(response: httpx2.Response) -> bytes:
    body = bytearray()
    async for chunk in response.aiter_bytes():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise ValueError("events reply is too large")
    return bytes(body)


def _read_page(page: object) -> tuple[int, str, list[object]]:
    if not isinstance(page, dict):
        raise ValueError("events page is not an object")
    fields = cast("dict[str, Any]", page)
    seq, events = fields.get("seq"), fields.get("events")
    if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
        raise ValueError("events page has no valid seq")
    if not isinstance(events, list):
        raise ValueError("events page has no events list")
    boot = fields.get("boot")
    if not isinstance(boot, str) or BOOT_PATTERN.fullmatch(boot) is None:
        raise ValueError("events page has no valid boot id")
    return seq, boot, cast("list[object]", events)


class EventTasks:
    def __init__(
        self, group: TaskGroup, run: Callable[[WorkerRecord], Awaitable[None]]
    ) -> None:
        self._group = group
        self._run = run
        self._scopes: dict[str, anyio.CancelScope] = {}

    @property
    def running(self) -> frozenset[str]:
        return frozenset(self._scopes)

    def reconcile(self, records: Iterable[WorkerRecord]) -> None:
        wanted = {
            record.token: record for record in records if record.state == "paired"
        }
        for token in set(self._scopes) - set(wanted):
            self._scopes.pop(token).cancel()
        for token, record in wanted.items():
            if token not in self._scopes:
                scope = anyio.CancelScope()
                self._scopes[token] = scope
                self._group.start_soon(self._guarded, scope, record)

    async def _guarded(self, scope: anyio.CancelScope, record: WorkerRecord) -> None:
        with scope:
            try:
                await self._run(record)
            except Exception:
                logger.exception("event task for %s crashed", record.name)


class EventService:
    def __init__(
        self,
        hooks: HookClient,
        limiter: RateLimiter,
        wait_seconds: float = DEFAULT_WAIT_SECONDS,
        sleep: Sleep = anyio.sleep,
    ) -> None:
        self._hooks = hooks
        self._limiter = limiter
        self._wait = wait_seconds
        self._sleep = sleep
        self._pollers: dict[str, WorkerPoller] = {}

    def cursor(self, token: str) -> int | None:
        poller = self._pollers.get(token)
        return None if poller is None else poller.cursor

    async def run_worker(self, record: WorkerRecord) -> None:
        poller = WorkerPoller(
            record, self._hooks, self._limiter, self._wait, self._sleep
        )
        self._pollers[record.token] = poller
        try:
            await poller.run()
        finally:
            self._pollers.pop(record.token, None)

    async def run(self, registry: Registry, interval_seconds: float) -> None:
        async with anyio.create_task_group() as group:
            tasks = EventTasks(group, self.run_worker)
            while True:
                with suppress(RegistryError):
                    tasks.reconcile(registry.records())
                await anyio.sleep(interval_seconds)
