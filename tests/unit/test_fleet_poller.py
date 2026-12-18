import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import anyio
import pytest
from starlette.types import Receive, Scope, Send

from fleet_support import make_worker
from monty.core.config import HooksConfig
from monty.fleet import events as fleet_events
from monty.fleet.events import EventService, RateLimiter
from monty.fleet.hooks import HookClient

BOOT_A = "a" * 32
BOOT_B = "b" * 32


def edge(seq: int = 1, pin: str = "pir") -> dict[str, Any]:
    return {
        "seq": seq,
        "id": f"{seq:032x}",
        "kind": "input_edge",
        "pin": pin,
        "edge": "rising",
        "at": "2026-12-18T10:00:00+00:00",
    }


def page(seq: int, events: list[dict[str, Any]], boot: str = BOOT_A) -> bytes:
    return json.dumps({"seq": seq, "events": events, "boot": boot}).encode()


Reply = bytes | Callable[[Send], Awaitable[None]]


async def send_json(send: Send, body: bytes) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", b"application/json")],
        }
    )
    await send({"type": "http.response.body", "body": body})


@dataclass
class ScriptedEvents:
    replies: list[Reply]
    queries: list[dict[str, list[str]]] = field(default_factory=lambda: [])

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        index = len(self.queries)
        self.queries.append(parse_qs(scope["query_string"].decode()))
        if index >= len(self.replies):
            while (await receive())["type"] != "http.disconnect":
                pass
            return
        reply = self.replies[index]
        if isinstance(reply, bytes):
            await send_json(send, reply)
        else:
            await reply(send)


class RecordingHooks(HookClient):
    def __init__(self) -> None:
        super().__init__(HooksConfig(enabled=True), "t")
        self.sent: list[str] = []

    async def send(self, message: str, idempotency_key: str) -> bool:
        self.sent.append(idempotency_key)
        return True


class Rig:
    def __init__(self, script: ScriptedEvents, tmp_path: Path, wait: float) -> None:
        self.script = script
        self.hooks = RecordingHooks()
        self.sleeps: list[float] = []
        self.worker = make_worker(tmp_path, "worker-a", 1.0)
        self.worker.hw_app = script
        self.wait = wait

    async def fast_sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        await anyio.sleep(0)

    async def polls(self, count: int, within: float = 10.0) -> None:
        service = EventService(self.hooks, RateLimiter(0.0), self.wait, self.fast_sleep)
        self.worker.start()
        try:
            async with anyio.create_task_group() as group:
                group.start_soon(service.run_worker, self.worker.record())
                with anyio.fail_after(within):
                    while len(self.script.queries) < count:
                        await anyio.sleep(0.01)
                group.cancel_scope.cancel()
        finally:
            self.worker.stop()


def rig(tmp_path: Path, replies: list[Reply], wait: float = 0.0) -> Rig:
    return Rig(ScriptedEvents(replies), tmp_path, wait)


@pytest.mark.anyio
async def test_a_first_poll_that_carries_events_replays_nothing(
    tmp_path: Path,
) -> None:
    test = rig(tmp_path, [page(4, [edge(3), edge(4)])])
    await test.polls(2)
    assert test.hooks.sent == []
    assert test.script.queries[0] == {}
    assert test.script.queries[1]["after"] == ["4"]


@pytest.mark.anyio
async def test_a_restarted_worker_is_repolled_from_zero_and_its_edges_delivered(
    tmp_path: Path,
) -> None:
    test = rig(
        tmp_path,
        [
            page(5, []),
            page(1, [], BOOT_B),
            page(1, [edge(1)], BOOT_B),
        ],
    )
    await test.polls(4)
    assert [q.get("after") for q in test.script.queries] == [
        None,
        ["5"],
        ["0"],
        ["1"],
    ]
    assert test.hooks.sent == [f"{1:032x}"]
    assert test.sleeps == []


@pytest.mark.anyio
async def test_the_boot_change_page_itself_delivers_nothing(tmp_path: Path) -> None:
    test = rig(tmp_path, [page(5, []), page(7, [edge(7)], BOOT_B), page(7, [], BOOT_B)])
    await test.polls(4)
    assert test.hooks.sent == []


@pytest.mark.anyio
@pytest.mark.parametrize("boot", ["short", "A" * 32, 7, None])
async def test_a_page_without_a_valid_boot_is_a_failed_poll(
    tmp_path: Path, boot: Any
) -> None:
    body = json.dumps({"seq": 1, "events": [], "boot": boot}).encode()
    test = rig(tmp_path, [body])
    await test.polls(2)
    assert test.sleeps[:1] == [1.0]
    assert test.script.queries[1] == {}


@pytest.mark.anyio
async def test_an_oversized_body_is_a_failed_poll_and_keeps_the_cursor(
    tmp_path: Path,
) -> None:
    padding = json.dumps(
        {
            "seq": 9,
            "events": [],
            "boot": BOOT_A,
            "pad": "x" * (fleet_events.MAX_BODY_BYTES + 1),
        }
    ).encode()
    test = rig(tmp_path, [page(2, []), padding])
    await test.polls(3)
    assert test.sleeps[:1] == [1.0]
    assert test.script.queries[2]["after"] == ["2"]


@pytest.mark.anyio
async def test_a_body_just_under_the_cap_is_accepted(tmp_path: Path) -> None:
    body = json.dumps(
        {"seq": 9, "events": [], "boot": BOOT_A, "pad": "x" * 60000}
    ).encode()
    assert len(body) < fleet_events.MAX_BODY_BYTES
    test = rig(tmp_path, [body])
    await test.polls(2)
    assert test.sleeps == []
    assert test.script.queries[1]["after"] == ["9"]


@pytest.mark.anyio
async def test_more_than_sixty_four_events_drop_the_poll_and_advance_the_cursor(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    many = [edge(seq) for seq in range(1, 66)]
    test = rig(tmp_path, [page(0, []), page(65, many)])
    await test.polls(3)
    assert test.hooks.sent == []
    assert test.script.queries[2]["after"] == ["65"]
    assert sum("dropped a poll" in line for line in caplog.messages) == 1


@pytest.mark.anyio
async def test_exactly_sixty_four_events_are_all_delivered(tmp_path: Path) -> None:
    events = [edge(seq, pin=f"p{seq}") for seq in range(1, 65)]
    test = rig(tmp_path, [page(0, []), page(64, events)])
    await test.polls(3)
    assert len(test.hooks.sent) == 64


@pytest.mark.anyio
async def test_a_reply_dripped_past_the_deadline_is_a_failed_poll(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fleet_events, "POLL_DEADLINE_MARGIN_SECONDS", 0.3)

    async def drip(send: Send) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        for _ in range(40):
            await send({"type": "http.response.body", "body": b" ", "more_body": True})
            await anyio.sleep(0.1)
        await send({"type": "http.response.body", "body": b"{}"})

    test = rig(tmp_path, [drip], wait=0.2)
    await test.polls(2, within=4.0)
    assert test.sleeps[:1] == [1.0]
