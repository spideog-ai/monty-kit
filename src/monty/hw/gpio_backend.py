"""Typed adapter over gpiozero for digital outputs and inputs."""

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


class GpioBackend(Protocol):
    def output_line(self, pin: int) -> OutputLine: ...
    def input_line(self, pin: int, pull_up: bool) -> InputLine: ...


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
    def __init__(self, device: Any) -> None:
        self._device = device

    @property
    def is_active(self) -> bool:
        return bool(self._device.is_active)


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

    def input_line(self, pin: int, pull_up: bool) -> InputLine:
        if pin not in self._inputs:
            device = DigitalInputDevice(
                pin, pull_up=pull_up, pin_factory=self._pin_factory
            )
            self._inputs[pin] = _Input(device)
        return self._inputs[pin]
