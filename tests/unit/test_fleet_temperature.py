import math
import time
from typing import Any

import anyio
import pytest
from mcp.types import CallToolResult, Tool

from monty.fleet.supervisor import TEMPERATURE_TOOL, _read_temperature  # pyright: ignore[reportPrivateUsage]

CAP_SECONDS = 0.2


class FakeSession:
    def __init__(self, behaviour: Any) -> None:
        self.behaviour = behaviour

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> CallToolResult:
        return await self.behaviour()


def tools(*names: str) -> tuple[Tool, ...]:
    return tuple(Tool(name=name, input_schema={"type": "object"}) for name in names)


def result(content: dict[str, Any] | None, is_error: bool = False) -> CallToolResult:
    return CallToolResult(content=[], structured_content=content, is_error=is_error)


async def read(behaviour: Any, offered: tuple[Tool, ...] | None = None) -> float | None:
    session: Any = FakeSession(behaviour)
    return await _read_temperature(
        session, offered or tools("ping", TEMPERATURE_TOOL), CAP_SECONDS
    )


@pytest.mark.anyio
async def test_a_good_reading_is_returned() -> None:
    async def behaviour() -> CallToolResult:
        return result({"celsius": 48.3})

    assert await read(behaviour) == 48.3


@pytest.mark.anyio
async def test_a_call_that_raises_gives_none() -> None:
    async def behaviour() -> CallToolResult:
        raise RuntimeError("connection reset")

    assert await read(behaviour) is None


@pytest.mark.anyio
async def test_an_error_result_gives_none() -> None:
    async def behaviour() -> CallToolResult:
        return result({"celsius": 99.0}, is_error=True)

    assert await read(behaviour) is None


@pytest.mark.anyio
async def test_a_hung_call_ends_within_its_cap() -> None:
    async def behaviour() -> CallToolResult:
        await anyio.sleep(30)
        return result({"celsius": 50.0})

    started = time.monotonic()
    assert await read(behaviour) is None
    assert time.monotonic() - started < CAP_SECONDS * 3


@pytest.mark.anyio
async def test_a_worker_without_the_tool_is_not_asked() -> None:
    async def behaviour() -> CallToolResult:
        raise AssertionError("must not be called")

    assert await read(behaviour, tools("ping")) is None


@pytest.mark.anyio
@pytest.mark.parametrize(
    "value", [math.nan, math.inf, -math.inf, True, "80", None, [80]]
)
async def test_non_finite_or_non_numeric_celsius_gives_none(value: Any) -> None:
    async def behaviour() -> CallToolResult:
        return result({"celsius": value})

    assert await read(behaviour) is None


@pytest.mark.anyio
async def test_missing_structured_content_gives_none() -> None:
    async def behaviour() -> CallToolResult:
        return result(None)

    assert await read(behaviour) is None
