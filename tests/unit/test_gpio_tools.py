from collections.abc import Callable

import pytest
from gpiozero.pins.mock import MockFactory  # pyright: ignore[reportMissingTypeStubs]
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from monty.core.config import HwConfig, InputPin, OutputPin
from monty.hw.allowlist import Allowlist, OnTimeLimiter
from monty.hw.gpio_backend import GpiozeroBackend
from monty.hw.tools import gpio
from monty.hw.tools.gpio import GpioTools

LAMP = 17
FAN = 22
PIR = 27
BUTTON = 4
OFF_LIST = 5


class FakeScheduler:
    def __init__(self) -> None:
        self.calls: list[tuple[float, Callable[[], None]]] = []
        self.cancelled: list[int] = []

    def __call__(
        self, seconds: float, callback: Callable[[], None]
    ) -> Callable[[], None]:
        index = len(self.calls)
        self.calls.append((seconds, callback))
        return lambda: self.cancelled.append(index)


class Rig:
    def __init__(self) -> None:
        self.factory = MockFactory()
        self.scheduler = FakeScheduler()
        config = HwConfig(
            outputs=(
                OutputPin(pin=LAMP, name="lamp", max_on_seconds=30),
                OutputPin(pin=FAN, name="fan", max_on_seconds=5),
            ),
            inputs=(
                InputPin(pin=PIR, name="pir", pull_up=False),
                InputPin(pin=BUTTON, name="button", pull_up=True),
            ),
        )
        self.tools = GpioTools(
            Allowlist(config),
            GpiozeroBackend(self.factory),
            OnTimeLimiter(self.scheduler),
        )

    def level(self, pin: int) -> int:
        return self.factory.pin(pin).state


@pytest.fixture
def rig() -> Rig:
    return Rig()


def test_set_output_on_drives_the_requested_physical_pin_high(rig: Rig) -> None:
    state = rig.tools.set_output(LAMP, True)
    assert (state.pin, state.name, state.on) == (LAMP, "lamp", True)
    assert rig.level(LAMP) == 1
    assert rig.factory.pin(FAN).state == 0


def test_set_output_off_drives_the_pin_low(rig: Rig) -> None:
    rig.tools.set_output(LAMP, True)
    state = rig.tools.set_output(LAMP, False)
    assert state.on is False
    assert rig.level(LAMP) == 0


def test_set_output_on_arms_limiter_with_pin_maximum(rig: Rig) -> None:
    rig.tools.set_output(LAMP, True)
    rig.tools.set_output(FAN, True)
    assert [seconds for seconds, _ in rig.scheduler.calls] == [30, 5]


def test_armed_timer_turns_the_pin_off(rig: Rig) -> None:
    rig.tools.set_output(LAMP, True)
    rig.scheduler.calls[0][1]()
    assert rig.level(LAMP) == 0


def test_set_output_off_disarms_limiter(rig: Rig) -> None:
    rig.tools.set_output(LAMP, True)
    rig.tools.set_output(LAMP, False)
    assert rig.scheduler.cancelled == [0]


def test_set_output_off_does_not_arm_limiter(rig: Rig) -> None:
    rig.tools.set_output(LAMP, False)
    assert rig.scheduler.calls == []


def test_pulse_turns_on_and_arms_for_requested_seconds(rig: Rig) -> None:
    state = rig.tools.pulse(LAMP, 2.5)
    assert (state.pin, state.name, state.on) == (LAMP, "lamp", True)
    assert rig.level(LAMP) == 1
    assert [seconds for seconds, _ in rig.scheduler.calls] == [2.5]
    rig.scheduler.calls[0][1]()
    assert rig.level(LAMP) == 0


def test_pulse_accepts_exactly_the_maximum(rig: Rig) -> None:
    rig.tools.pulse(FAN, 5)
    assert rig.level(FAN) == 1


@pytest.mark.parametrize("seconds", [0, -1, 5.01, float("nan"), float("inf")])
def test_pulse_refuses_bad_duration_and_never_acts(rig: Rig, seconds: float) -> None:
    with pytest.raises(ToolError, match="seconds"):
        rig.tools.pulse(FAN, seconds)
    assert rig.level(FAN) == 0
    assert rig.scheduler.calls == []


@pytest.mark.parametrize("pin", [OFF_LIST, PIR, -1, 99])
def test_set_output_refuses_pins_that_are_not_allowed_outputs(
    rig: Rig, pin: int
) -> None:
    with pytest.raises(ToolError, match=str(pin)):
        rig.tools.set_output(pin, True)
    assert rig.factory.pins == {}
    assert rig.scheduler.calls == []


@pytest.mark.parametrize("pin", [OFF_LIST, PIR])
def test_pulse_refuses_pins_that_are_not_allowed_outputs(rig: Rig, pin: int) -> None:
    with pytest.raises(ToolError, match=str(pin)):
        rig.tools.pulse(pin, 1)
    assert rig.factory.pins == {}
    assert rig.scheduler.calls == []


@pytest.mark.parametrize("pin", [OFF_LIST, LAMP])
def test_read_input_refuses_pins_that_are_not_allowed_inputs(
    rig: Rig, pin: int
) -> None:
    with pytest.raises(ToolError, match=str(pin)):
        rig.tools.read_input(pin)
    assert rig.factory.pins == {}


def test_read_input_follows_the_mock_pin(rig: Rig) -> None:
    first = rig.tools.read_input(PIR)
    assert (first.pin, first.name, first.active) == (PIR, "pir", False)
    rig.factory.pin(PIR).drive_high()
    assert rig.tools.read_input(PIR).active is True
    rig.factory.pin(PIR).drive_low()
    assert rig.tools.read_input(PIR).active is False


def test_inputs_respect_pull_up(rig: Rig) -> None:
    rig.tools.read_input(PIR)
    rig.tools.read_input(BUTTON)
    assert rig.factory.pin(PIR).pull == "down"
    assert rig.factory.pin(BUTTON).pull == "up"
    assert rig.tools.read_input(BUTTON).active is False
    rig.factory.pin(BUTTON).drive_low()
    assert rig.tools.read_input(BUTTON).active is True


@pytest.mark.anyio
async def test_register_exposes_the_three_tools() -> None:
    server = MCPServer("test")
    gpio.register(server, HwConfig(), GpiozeroBackend(MockFactory()))
    names = {tool.name for tool in (await server.list_tools())}
    assert names == {"set_output", "read_input", "pulse"}
