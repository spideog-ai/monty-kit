import re
import time
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import anyio
import httpx2
import pytest
from gpiozero.pins.mock import MockFactory  # pyright: ignore[reportMissingTypeStubs]

from fleet_support import serve_http
from monty.core.config import HwConfig, InputPin, OutputPin, ServerConfig
from monty.hw.events import RING_SIZE, EventBuffer, EventsRoute
from monty.hw.gpio_backend import GpiozeroBackend
from monty.hw.server import build_app
from tls_support import TEST_TOKEN

LAMP = 17
PIR = 27
BUTTON = 4
QUIET = 22
HEX32 = re.compile(r"[0-9a-f]{32}")


class Station:
    def __init__(self, root: Path, base_url: str, factory: MockFactory) -> None:
        self.base_url = base_url
        self.factory = factory
        self.root = root
        self.boots: list[str] = []

    def rise(self, pin: int = PIR) -> None:
        self.factory.pin(pin).drive_high()

    def fall(self, pin: int = PIR) -> None:
        self.factory.pin(pin).drive_low()

    def pulse(self, pin: int = PIR) -> None:
        self.rise(pin)
        self.fall(pin)

    async def get(
        self, params: dict[str, Any] | None = None, token: str | None = TEST_TOKEN
    ) -> httpx2.Response:
        headers = {} if token is None else {"Authorization": f"Bearer {token}"}
        async with httpx2.AsyncClient(headers=headers, timeout=15) as client:
            return await client.get(f"{self.base_url}/events", params=params)

    async def page(self, params: dict[str, Any] | None = None) -> dict[str, Any]:
        response = await self.get(params)
        assert response.status_code == 200
        page = response.json()
        assert HEX32.fullmatch(page["boot"])
        self.boots.append(page.pop("boot"))
        return page


@pytest.fixture
def station(tmp_path: Path) -> Iterator[Station]:
    factory = MockFactory()
    config = HwConfig(
        outputs=(OutputPin(pin=LAMP, name="lamp", max_on_seconds=30),),
        inputs=(
            InputPin(pin=PIR, name="pir", pull_up=False, watch="rising", debounce_ms=0),
            InputPin(
                pin=BUTTON, name="button", pull_up=True, watch="falling", debounce_ms=0
            ),
            InputPin(pin=QUIET, name="quiet", pull_up=False),
        ),
        server=ServerConfig(host="127.0.0.1", unpaired_file=str(tmp_path / "unpaired")),
    )
    app = build_app(config, TEST_TOKEN, GpiozeroBackend(factory))
    with serve_http(app) as base_url:
        yield Station(tmp_path, base_url, factory)


@pytest.mark.anyio
async def test_without_after_it_starts_from_now_and_replays_nothing(
    station: Station,
) -> None:
    station.pulse()
    station.pulse()
    assert await station.page() == {"seq": 2, "events": []}


@pytest.mark.anyio
async def test_an_empty_buffer_starts_at_zero(station: Station) -> None:
    assert await station.page() == {"seq": 0, "events": []}


@pytest.mark.anyio
async def test_after_returns_only_newer_events_with_every_field(
    station: Station,
) -> None:
    started = datetime.now().astimezone()
    station.pulse()
    station.pulse(BUTTON)
    station.pulse()
    page = await station.page({"after": 1, "wait": 0})
    assert page["seq"] == 3
    assert "dropped" not in page
    assert [(e["seq"], e["pin"], e["edge"]) for e in page["events"]] == [
        (2, "button", "falling"),
        (3, "pir", "rising"),
    ]
    for event in page["events"]:
        assert set(event) == {"seq", "id", "kind", "pin", "edge", "at"}
        assert event["kind"] == "input_edge"
        assert HEX32.fullmatch(event["id"])
        assert datetime.fromisoformat(event["at"]) >= started
    assert page["events"][0]["id"] != page["events"][1]["id"]


@pytest.mark.anyio
async def test_after_the_latest_seq_returns_nothing(station: Station) -> None:
    station.pulse()
    page = await station.page({"after": 1, "wait": 0})
    assert page == {"seq": 1, "events": []}


@pytest.mark.anyio
async def test_a_cursor_ahead_of_a_restarted_worker_starts_from_now(
    station: Station,
) -> None:
    station.pulse()
    page = await station.page({"after": 50, "wait": 5})
    assert page == {"seq": 1, "events": []}


@pytest.mark.anyio
async def test_a_long_poll_wakes_on_an_edge(station: Station) -> None:
    results: list[dict[str, Any]] = []

    async def poll() -> None:
        results.append(await station.page({"after": 0, "wait": 10}))

    started = time.monotonic()
    async with anyio.create_task_group() as group:
        group.start_soon(poll)
        await anyio.sleep(0.3)
        assert results == []
        station.rise()
    assert time.monotonic() - started < 5
    (page,) = results
    assert page["seq"] == 1
    assert [(e["seq"], e["pin"], e["edge"]) for e in page["events"]] == [
        (1, "pir", "rising")
    ]


@pytest.mark.anyio
async def test_a_long_poll_without_an_edge_returns_empty_after_the_wait(
    station: Station,
) -> None:
    started = time.monotonic()
    page = await station.page({"after": 0, "wait": 0.4})
    assert 0.3 < time.monotonic() - started < 5
    assert page == {"seq": 0, "events": []}


@pytest.mark.anyio
async def test_the_wait_is_capped() -> None:
    buffer = EventBuffer(max_wait_seconds=0.3)
    started = time.monotonic()
    page = await buffer.read(0, 1000.0)
    assert 0.2 < time.monotonic() - started < 3
    assert page == {"seq": 0, "events": [], "boot": buffer.boot}


def test_the_default_wait_cap_is_25_seconds() -> None:
    assert EventBuffer().max_wait_seconds == 25.0


@pytest.mark.anyio
async def test_overflow_keeps_the_last_64_and_reports_dropped(
    station: Station,
) -> None:
    assert RING_SIZE == 64
    for _ in range(70):
        station.pulse()
    page = await station.page({"after": 0, "wait": 0})
    assert page["seq"] == 70
    assert page["dropped"] == 6
    assert [e["seq"] for e in page["events"]] == list(range(7, 71))


@pytest.mark.anyio
async def test_a_cursor_inside_the_buffer_reports_no_drop(station: Station) -> None:
    for _ in range(70):
        station.pulse()
    page = await station.page({"after": 6, "wait": 0})
    assert "dropped" not in page
    assert len(page["events"]) == 64


@pytest.mark.anyio
async def test_only_watched_edges_produce_events(station: Station) -> None:
    station.pulse(QUIET)
    station.fall()
    station.rise(BUTTON)
    page = await station.page({"after": 0, "wait": 0})
    assert page == {"seq": 0, "events": []}


@pytest.mark.anyio
async def test_both_reports_each_direction(tmp_path: Path) -> None:
    factory = MockFactory()
    config = HwConfig(
        inputs=(
            InputPin(pin=PIR, name="pir", pull_up=False, watch="both", debounce_ms=0),
        ),
        server=ServerConfig(host="127.0.0.1", unpaired_file=str(tmp_path / "u")),
    )
    app = build_app(config, TEST_TOKEN, GpiozeroBackend(factory))
    with serve_http(app) as base_url:
        station = Station(tmp_path, base_url, factory)
        station.pulse()
        page = await station.page({"after": 0, "wait": 0})
    assert [e["edge"] for e in page["events"]] == ["rising", "falling"]


@pytest.mark.anyio
async def test_edges_are_electrical_whatever_the_pull_up(station: Station) -> None:
    station.fall(BUTTON)
    page = await station.page({"after": 0, "wait": 0})
    assert [(e["pin"], e["edge"]) for e in page["events"]] == [("button", "falling")]


@pytest.mark.anyio
async def test_a_watched_input_can_still_be_read_by_the_tools(
    station: Station,
) -> None:
    station.rise()
    page = await station.page({"after": 0, "wait": 0})
    assert page["seq"] == 1


@pytest.mark.anyio
@pytest.mark.parametrize("token", [None, "wrong-token"])
async def test_events_need_the_bearer_token(
    station: Station, token: str | None
) -> None:
    station.pulse()
    response = await station.get({"after": 0}, token=token)
    assert response.status_code == 401
    assert "pir" not in response.text


@pytest.mark.anyio
@pytest.mark.parametrize(
    "params",
    [
        {"after": "x"},
        {"after": -1},
        {"after": "1.5"},
        {"after": "1_0"},
        {"after": 1, "wait": "x"},
        {"after": 1, "wait": -1},
        {"after": 1, "wait": "nan"},
        {"after": 1, "wait": "inf"},
    ],
)
async def test_bad_query_values_are_a_400(
    station: Station, params: dict[str, Any]
) -> None:
    assert (await station.get(params)).status_code == 400


@pytest.mark.anyio
async def test_only_get_is_allowed(station: Station) -> None:
    async with httpx2.AsyncClient(
        headers={"Authorization": f"Bearer {TEST_TOKEN}"}
    ) as client:
        response = await client.post(f"{station.base_url}/events")
    assert response.status_code == 405


@pytest.mark.anyio
async def test_events_are_not_an_mcp_tool() -> None:
    from monty.hw.server import build_server

    names = [tool.name for tool in await build_server(HwConfig()).list_tools()]
    assert not any("event" in name for name in names)


@pytest.mark.anyio
async def test_every_reply_carries_the_same_boot_id_for_one_process(
    station: Station,
) -> None:
    station.pulse()
    await station.page()
    await station.page({"after": 0, "wait": 0})
    await station.page({"after": 50, "wait": 0})
    await station.page({"after": 1, "wait": 0.1})
    assert len(station.boots) == 4
    assert len(set(station.boots)) == 1


def test_each_process_has_its_own_boot_id() -> None:
    first, second = EventBuffer(), EventBuffer()
    assert HEX32.fullmatch(first.boot)
    assert first.boot != second.boot


async def unreachable(scope: Any, receive: Any, send: Any) -> None:
    raise AssertionError("the route must answer /events itself")


@pytest.mark.anyio
async def test_a_disconnect_ends_the_long_poll_promptly() -> None:
    buffer = EventBuffer()
    route = EventsRoute(unreachable, buffer)
    sent: list[Any] = []
    delivered = False

    async def receive() -> dict[str, Any]:
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await anyio.sleep(0.2)
        return {"type": "http.disconnect"}

    async def send(message: Any) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "path": "/events",
        "method": "GET",
        "query_string": b"after=0&wait=20",
        "headers": [],
    }
    with anyio.fail_after(3):
        await route(scope, receive, send)
    assert sent == []
    assert buffer.waiting == 0


@pytest.mark.anyio
async def test_stopping_the_server_does_not_wait_for_an_open_poll(
    tmp_path: Path,
) -> None:
    config = HwConfig(
        server=ServerConfig(host="127.0.0.1", unpaired_file=str(tmp_path / "u"))
    )
    with serve_http(
        build_app(config, TEST_TOKEN, GpiozeroBackend(MockFactory()))
    ) as url:

        async def poll(client: httpx2.AsyncClient) -> None:
            await client.get(f"{url}/events", params={"after": 0, "wait": 25})

        headers = {"Authorization": f"Bearer {TEST_TOKEN}"}
        async with (
            httpx2.AsyncClient(headers=headers, timeout=30) as client,
            anyio.create_task_group() as group,
        ):
            group.start_soon(poll, client)
            await anyio.sleep(0.4)
            group.cancel_scope.cancel()
        stopping = time.monotonic()
    assert time.monotonic() - stopping < 4
