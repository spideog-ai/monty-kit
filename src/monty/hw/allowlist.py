"""Pin allowlist and maximum on-time for hardware outputs."""

import math
import threading
from collections.abc import Callable

from monty.core.config import HwConfig, InputPin, OutputPin

Cancel = Callable[[], None]
Schedule = Callable[[float, Callable[[], None]], Cancel]

__all__ = [
    "Allowlist",
    "Cancel",
    "InputPin",
    "OnTimeLimiter",
    "OutputPin",
    "PinNotAllowed",
    "Schedule",
    "thread_timer_schedule",
]


class PinNotAllowed(ValueError):
    pass


class Allowlist:
    def __init__(self, hw_config: HwConfig) -> None:
        self._outputs = {output.pin: output for output in hw_config.outputs}
        self._inputs = {input_pin.pin: input_pin for input_pin in hw_config.inputs}

    def output(self, pin: int) -> OutputPin:
        if type(pin) is int and pin in self._outputs:
            return self._outputs[pin]
        raise PinNotAllowed(f"pin {pin!r} is not an allowed output")

    def input(self, pin: int) -> InputPin:
        if type(pin) is int and pin in self._inputs:
            return self._inputs[pin]
        raise PinNotAllowed(f"pin {pin!r} is not an allowed input")


def thread_timer_schedule(seconds: float, callback: Callable[[], None]) -> Cancel:
    timer = threading.Timer(seconds, callback)
    timer.daemon = True
    timer.start()
    return timer.cancel


class OnTimeLimiter:
    def __init__(self, schedule: Schedule = thread_timer_schedule) -> None:
        self._schedule = schedule
        self._lock = threading.Lock()
        self._armed: dict[int, tuple[object, Cancel]] = {}

    def arm(self, pin: int, seconds: float, turn_off: Callable[[], None]) -> None:
        if not math.isfinite(seconds) or seconds <= 0:
            raise ValueError(f"seconds must be above 0 and finite, got {seconds!r}")
        token = object()

        def fire() -> None:
            with self._lock:
                current = self._armed.get(pin)
                if current is None or current[0] is not token:
                    return
                del self._armed[pin]
            turn_off()

        with self._lock:
            previous = self._armed.pop(pin, None)
            if previous is not None:
                previous[1]()
            self._armed[pin] = (token, self._schedule(seconds, fire))

    def disarm(self, pin: int) -> None:
        with self._lock:
            previous = self._armed.pop(pin, None)
        if previous is not None:
            previous[1]()
