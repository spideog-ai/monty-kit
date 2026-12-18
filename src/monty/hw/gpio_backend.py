"""Typed adapter over gpiozero for digital outputs and inputs."""

from collections.abc import Callable
from typing import Any, Protocol

from gpiozero import (  # pyright: ignore[reportMissingTypeStubs]
    DigitalInputDevice,
    DigitalOutputDevice,
)


class OutputLine(Protocol):
    def on(self) -> None: ...
    def off(self) -> None: ...
    @property
    def is_on(self) -> bool: ...


class InputLine(Protocol):
    @property
    def is_active(self) -> bool: ...
    def watch(
        self,
        on_rising: Callable[[], None] | None,
        on_falling: Callable[[], None] | None,
    ) -> None: ...


class GpioBackend(Protocol):
    def output_line(self, pin: int) -> OutputLine: ...
    def input_line(
        self, pin: int, pull_up: bool, debounce_ms: int = 0
    ) -> InputLine: ...


class _Output:
    def __init__(self, device: Any) -> None:
        self._device = device

    def on(self) -> None:
        self._device.on()

    def off(self) -> None:
        self._device.off()

    @property
    def is_on(self) -> bool:
        return bool(self._device.value)


class _Input:
    def __init__(self, device: Any, pull_up: bool) -> None:
        self._device = device
        self._pull_up = pull_up

    @property
    def is_active(self) -> bool:
        return bool(self._device.is_active)

    def watch(
        self,
        on_rising: Callable[[], None] | None,
        on_falling: Callable[[], None] | None,
    ) -> None:
        on_active, on_inactive = (
            (on_falling, on_rising) if self._pull_up else (on_rising, on_falling)
        )
        if on_active is not None:
            self._device.when_activated = on_active
        if on_inactive is not None:
            self._device.when_deactivated = on_inactive


class GpiozeroBackend:
    def __init__(self, pin_factory: Any = None) -> None:
        self._pin_factory = pin_factory
        self._outputs: dict[int, OutputLine] = {}
        self._inputs: dict[int, InputLine] = {}

    def output_line(self, pin: int) -> OutputLine:
        if pin not in self._outputs:
            device = DigitalOutputDevice(pin, pin_factory=self._pin_factory)
            self._outputs[pin] = _Output(device)
        return self._outputs[pin]

    def input_line(self, pin: int, pull_up: bool, debounce_ms: int = 0) -> InputLine:
        if pin not in self._inputs:
            device = DigitalInputDevice(
                pin,
                pull_up=pull_up,
                bounce_time=debounce_ms / 1000 if debounce_ms else None,
                pin_factory=self._pin_factory,
            )
            self._inputs[pin] = _Input(device, pull_up)
        return self._inputs[pin]
