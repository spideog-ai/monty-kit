import json
import logging
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import pytest
from starlette.types import Receive, Scope, Send

from fleet_support import serve_http
from monty.core.config import HooksConfig
from monty.fleet.hooks import HookClient

TOKEN = "hooks-token-secret-0123456789"
EVENT_ID = "0123456789abcdef0123456789abcdef"
MESSAGE = (
    "Event from worker worker-a: input pir went rising at 2026-12-18T10:00:00+00:00."
)


@dataclass
class Received:
    headers: dict[str, str]
    body: dict[str, Any]


@dataclass
class FakeGateway:
    statuses: list[int]
    retry_after: str | None = None
    received: list[Received] = field(default_factory=lambda: [])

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
        self.received.append(Received(headers, json.loads(body)))
        status = self.statuses[min(len(self.received), len(self.statuses)) - 1]
        response_headers = [(b"content-type", b"application/json")]
        if self.retry_after is not None:
            response_headers.append((b"retry-after", self.retry_after.encode()))
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": response_headers,
            }
        )
        await send({"type": "http.response.body", "body": b"{}"})


class Sleeps:
    def __init__(self) -> None:
        self.calls: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


@dataclass
class Rig:
    gateway: FakeGateway
    url: str
    sleeps: Sleeps

    def client(self, **changes: Any) -> HookClient:
        config = HooksConfig(url=self.url, enabled=True, **changes)
        return HookClient(config, TOKEN, self.sleeps)


@pytest.fixture
def gateway() -> FakeGateway:
    return FakeGateway(statuses=[200])


@pytest.fixture
def rig(gateway: FakeGateway) -> Iterator[Rig]:
    with serve_http(gateway) as base_url:
        yield Rig(gateway, f"{base_url}/hooks/agent", Sleeps())


@pytest.mark.anyio
async def test_a_hook_carries_the_token_idempotency_key_and_message_only(
    rig: Rig,
) -> None:
    assert await rig.client().send(MESSAGE, EVENT_ID) is True
    (request,) = rig.gateway.received
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert request.headers["idempotency-key"] == EVENT_ID
    assert request.headers["content-type"].startswith("application/json")
    assert request.body == {"message": MESSAGE}


@pytest.mark.anyio
async def test_channel_and_to_are_added_only_when_configured(rig: Rig) -> None:
    await rig.client(channel="telegram", to="room-1").send(MESSAGE, EVENT_ID)
    assert rig.gateway.received[0].body == {
        "message": MESSAGE,
        "channel": "telegram",
        "to": "room-1",
    }


@pytest.mark.anyio
async def test_only_channel_when_only_channel_is_configured(rig: Rig) -> None:
    await rig.client(channel="telegram").send(MESSAGE, EVENT_ID)
    assert rig.gateway.received[0].body == {"message": MESSAGE, "channel": "telegram"}


@pytest.mark.anyio
@pytest.mark.parametrize("status", [502, 503])
async def test_a_bad_gateway_is_retried_with_backoff_and_the_same_key(
    rig: Rig, status: int
) -> None:
    rig.gateway.statuses = [status, status, 200]
    assert await rig.client().send(MESSAGE, EVENT_ID) is True
    assert len(rig.gateway.received) == 3
    assert {r.headers["idempotency-key"] for r in rig.gateway.received} == {EVENT_ID}
    assert rig.sleeps.calls == [1.0, 2.0]


@pytest.mark.anyio
async def test_it_gives_up_after_three_tries(rig: Rig) -> None:
    rig.gateway.statuses = [503]
    assert await rig.client().send(MESSAGE, EVENT_ID) is False
    assert len(rig.gateway.received) == 3
    assert rig.sleeps.calls == [1.0, 2.0]


@pytest.mark.anyio
async def test_retry_after_on_429_is_honoured(rig: Rig) -> None:
    rig.gateway.statuses = [429, 200]
    rig.gateway.retry_after = "7"
    assert await rig.client().send(MESSAGE, EVENT_ID) is True
    assert len(rig.gateway.received) == 2
    assert rig.sleeps.calls == [7.0]


@pytest.mark.anyio
async def test_retry_after_is_capped_at_60_seconds(rig: Rig) -> None:
    rig.gateway.statuses = [429, 200]
    rig.gateway.retry_after = "999"
    await rig.client().send(MESSAGE, EVENT_ID)
    assert rig.sleeps.calls == [60.0]


@pytest.mark.anyio
async def test_429_is_tried_at_most_three_times(rig: Rig) -> None:
    rig.gateway.statuses = [429]
    rig.gateway.retry_after = "1"
    assert await rig.client().send(MESSAGE, EVENT_ID) is False
    assert len(rig.gateway.received) == 3
    assert rig.sleeps.calls == [1.0, 1.0]


@pytest.mark.anyio
async def test_429_without_a_usable_retry_after_backs_off(rig: Rig) -> None:
    rig.gateway.statuses = [429, 200]
    rig.gateway.retry_after = "soon"
    await rig.client().send(MESSAGE, EVENT_ID)
    assert rig.sleeps.calls == [1.0]


@pytest.mark.anyio
@pytest.mark.parametrize("status", [400, 401, 404])
async def test_a_rejected_hook_is_dropped_without_a_retry(
    rig: Rig, status: int, caplog: pytest.LogCaptureFixture
) -> None:
    rig.gateway.statuses = [status]
    with caplog.at_level(logging.INFO):
        assert await rig.client().send(MESSAGE, EVENT_ID) is False
    assert len(rig.gateway.received) == 1
    assert rig.sleeps.calls == []
    assert str(status) in caplog.text


@pytest.mark.anyio
@pytest.mark.parametrize("status", [200, 401, 503, 429])
async def test_the_token_never_reaches_the_logs(
    rig: Rig, status: int, caplog: pytest.LogCaptureFixture
) -> None:
    rig.gateway.statuses = [status]
    with caplog.at_level(logging.DEBUG):
        await rig.client().send(MESSAGE, EVENT_ID)
    assert TOKEN not in caplog.text


@pytest.mark.anyio
async def test_an_unreachable_gateway_is_retried_then_dropped(
    caplog: pytest.LogCaptureFixture,
) -> None:
    sleeps = Sleeps()
    config = HooksConfig(url="http://127.0.0.1:9/hooks/agent", enabled=True)
    with caplog.at_level(logging.DEBUG):
        assert await HookClient(config, TOKEN, sleeps).send(MESSAGE, EVENT_ID) is False
    assert sleeps.calls == [1.0, 2.0]
    assert TOKEN not in caplog.text
