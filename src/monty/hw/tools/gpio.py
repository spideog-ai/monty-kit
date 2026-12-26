"""GPIO tools for the hardware worker."""

import math

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel

from monty.core.config import HwConfig
from monty.hw.allowlist import Allowlist, OnTimeLimiter, PinNotAllowed
from monty.hw.gpio_backend import GpioBackend, GpiozeroBackend


class OutputState(BaseModel):
    pin: int
    name: str
    on: bool
    off_after_seconds: float | None = None


class InputState(BaseModel):
    pin: int
    name: str
    active: bool


class GpioTools:
    def __init__(
        self,
        allowlist: Allowlist,
        backend: GpioBackend,
        limiter: OnTimeLimiter | None = None,
    ) -> None:
        self._allowlist = allowlist
        self._backend = backend
        self._limiter = limiter or OnTimeLimiter()

    def set_output(self, pin: int, on: bool) -> OutputState:
        try:
            allowed = self._allowlist.output(pin)
        except PinNotAllowed as error:
            raise ToolError(str(error)) from error
        line = self._backend.output_line(pin)
        if on:
            line.on()
            self._limiter.arm(pin, allowed.max_on_seconds, line.off)
        else:
            self._limiter.disarm(pin)
            line.off()
        return OutputState(
            pin=pin,
            name=allowed.name,
            on=on,
            off_after_seconds=allowed.max_on_seconds if on else None,
        )

    def read_input(self, pin: int) -> InputState:
        try:
            allowed = self._allowlist.input(pin)
        except PinNotAllowed as error:
            raise ToolError(str(error)) from error
        line = self._backend.input_line(pin, allowed.pull_up)
        return InputState(pin=pin, name=allowed.name, active=line.is_active)

    def pulse(self, pin: int, seconds: float) -> OutputState:
        try:
            allowed = self._allowlist.output(pin)
        except PinNotAllowed as error:
            raise ToolError(str(error)) from error
        if not math.isfinite(seconds) or not 0 < seconds <= allowed.max_on_seconds:
            raise ToolError(
                f"seconds must be above 0 and at most {allowed.max_on_seconds} "
                f"for pin {pin}, got {seconds!r}"
            )
        line = self._backend.output_line(pin)
        line.on()
        self._limiter.arm(pin, seconds, line.off)
        return OutputState(
            pin=pin, name=allowed.name, on=True, off_after_seconds=seconds
        )


def register(
    server: MCPServer,
    hw_config: HwConfig,
    backend: GpioBackend | None = None,
    limiter: OnTimeLimiter | None = None,
) -> None:
    tools = GpioTools(Allowlist(hw_config), backend or GpiozeroBackend(), limiter)

    def set_output(pin: int, on: bool) -> OutputState:
        """Switch an allowed output pin on or off. On is capped by its maximum."""
        return tools.set_output(pin, on)

    def read_input(pin: int) -> InputState:
        """Read an allowed input pin. Active honours the pin's pull-up setting."""
        return tools.read_input(pin)

    def pulse(pin: int, seconds: float) -> OutputState:
        """Turn an allowed output on for a number of seconds, then off."""
        return tools.pulse(pin, seconds)

    for tool in (set_output, read_input, pulse):
        server.add_tool(tool)
