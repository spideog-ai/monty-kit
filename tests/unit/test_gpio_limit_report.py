import asyncio

from gpiozero.pins.mock import MockFactory
from mcp.types import CallToolResult

from monty.core.config import HwConfig, OutputPin
from monty.hw.gpio_backend import GpiozeroBackend
from monty.hw.server import build_server


def test_output_results_say_when_the_pin_switches_off() -> None:
    config = HwConfig(outputs=(OutputPin(pin=17, name="led", max_on_seconds=30.0),))
    server = build_server(config, backend=GpiozeroBackend(MockFactory()))

    async def call(name: str, **arguments: object) -> object:
        result = await server.call_tool(name, {"pin": 17, **arguments})
        assert isinstance(result, CallToolResult)
        assert result.structured_content is not None
        return result.structured_content["off_after_seconds"]

    async def run() -> list[object]:
        return [
            await call("set_output", on=True),
            await call("pulse", seconds=5),
            await call("set_output", on=False),
        ]

    assert asyncio.run(run()) == [30.0, 5.0, None]
