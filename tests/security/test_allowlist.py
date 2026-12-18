import threading
from collections.abc import Callable
from typing import ClassVar

import pytest

from monty.core.config import HwConfig, InputPin, OutputPin
from monty.hw.allowlist import (
    Allowlist,
    OnTimeLimiter,
    PinNotAllowed,
    thread_timer_schedule,
)

LAMP = OutputPin(pin=17, name="lamp", max_on_seconds=30)
FAN = OutputPin(pin=18, name="fan", max_on_seconds=60)
PIR = InputPin(pin=27, name="pir", pull_up=False)
BUTTON = InputPin(pin=4, name="button", pull_up=True)
HW = HwConfig(outputs=(LAMP, FAN), inputs=(PIR, BUTTON))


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

    def fire(self, index: int) -> None:
        self.calls[index][1]()


class OffRecorder:
    def __init__(self) -> None:
        self.count = 0

    def __call__(self) -> None:
        self.count += 1


def test_configured_output_returned() -> None:
    assert Allowlist(HW).output(17) == LAMP
    assert Allowlist(HW).output(18) == FAN


def test_configured_input_returned() -> None:
    assert Allowlist(HW).input(27) == PIR
    assert Allowlist(HW).input(4) == BUTTON


@pytest.mark.parametrize("pin", [0, 5, 16, 19, 27, 28, -1, 1000])
def test_pin_off_the_list_refused_as_output(pin: int) -> None:
    with pytest.raises(PinNotAllowed, match=f"pin {pin}"):
        Allowlist(HW).output(pin)


@pytest.mark.parametrize("pin", [0, 5, 17, 18, 26, 28, -1, 1000])
def test_pin_off_the_list_refused_as_input(pin: int) -> None:
    with pytest.raises(PinNotAllowed, match=f"pin {pin}"):
        Allowlist(HW).input(pin)


def test_input_pin_refused_as_output() -> None:
    with pytest.raises(PinNotAllowed, match="pin 27"):
        Allowlist(HW).output(27)


def test_output_pin_refused_as_input() -> None:
    with pytest.raises(PinNotAllowed, match="pin 17"):
        Allowlist(HW).input(17)


def test_empty_config_allows_nothing() -> None:
    allowlist = Allowlist(HwConfig())
    for pin in range(0, 28):
        with pytest.raises(PinNotAllowed):
            allowlist.output(pin)
        with pytest.raises(PinNotAllowed):
            allowlist.input(pin)


@pytest.mark.parametrize("pin", [True, False, "17", 17.0, None])
def test_non_int_pins_refused(pin: object) -> None:
    allowlist = Allowlist(
        HwConfig(
            outputs=(
                OutputPin(pin=1, name="a", max_on_seconds=5),
                OutputPin(pin=0, name="b", max_on_seconds=5),
            ),
            inputs=(),
        )
    )
    with pytest.raises(PinNotAllowed):
        allowlist.output(pin)  # pyright: ignore[reportArgumentType]
    with pytest.raises(PinNotAllowed):
        allowlist.input(pin)  # pyright: ignore[reportArgumentType]


def test_pin_not_allowed_is_value_error() -> None:
    assert issubclass(PinNotAllowed, ValueError)


def test_arm_schedules_turn_off_after_seconds() -> None:
    scheduler = FakeScheduler()
    off = OffRecorder()
    OnTimeLimiter(scheduler).arm(17, 30, off)
    assert [seconds for seconds, _ in scheduler.calls] == [30]
    assert off.count == 0
    scheduler.fire(0)
    assert off.count == 1


def test_output_turns_off_only_when_timer_fires() -> None:
    scheduler = FakeScheduler()
    off = OffRecorder()
    OnTimeLimiter(scheduler).arm(17, 30, off)
    assert off.count == 0
    scheduler.fire(0)
    assert off.count == 1


def test_rearm_cancels_earlier_timer_and_replaces_it() -> None:
    scheduler = FakeScheduler()
    first = OffRecorder()
    second = OffRecorder()
    limiter = OnTimeLimiter(scheduler)
    limiter.arm(17, 30, first)
    limiter.arm(17, 10, second)
    assert scheduler.cancelled == [0]
    assert [seconds for seconds, _ in scheduler.calls] == [30, 10]
    scheduler.fire(0)
    assert first.count == 0
    assert second.count == 0
    scheduler.fire(1)
    assert second.count == 1
    assert first.count == 0


def test_arm_on_different_pins_is_independent() -> None:
    scheduler = FakeScheduler()
    lamp_off = OffRecorder()
    fan_off = OffRecorder()
    limiter = OnTimeLimiter(scheduler)
    limiter.arm(17, 30, lamp_off)
    limiter.arm(18, 60, fan_off)
    assert scheduler.cancelled == []
    scheduler.fire(1)
    assert (lamp_off.count, fan_off.count) == (0, 1)
    scheduler.fire(0)
    assert (lamp_off.count, fan_off.count) == (1, 1)


def test_disarm_cancels_the_timer() -> None:
    scheduler = FakeScheduler()
    off = OffRecorder()
    limiter = OnTimeLimiter(scheduler)
    limiter.arm(17, 30, off)
    limiter.disarm(17)
    assert scheduler.cancelled == [0]
    scheduler.fire(0)
    assert off.count == 0


def test_disarm_only_touches_its_pin() -> None:
    scheduler = FakeScheduler()
    lamp_off = OffRecorder()
    limiter = OnTimeLimiter(scheduler)
    limiter.arm(17, 30, lamp_off)
    limiter.arm(18, 30, OffRecorder())
    limiter.disarm(18)
    assert scheduler.cancelled == [1]
    scheduler.fire(0)
    assert lamp_off.count == 1


def test_disarm_without_timer_is_a_no_op() -> None:
    scheduler = FakeScheduler()
    OnTimeLimiter(scheduler).disarm(17)
    assert scheduler.cancelled == []


def test_disarm_twice_cancels_once() -> None:
    scheduler = FakeScheduler()
    limiter = OnTimeLimiter(scheduler)
    limiter.arm(17, 30, OffRecorder())
    limiter.disarm(17)
    limiter.disarm(17)
    assert scheduler.cancelled == [0]


def test_arm_after_fire_does_not_cancel_the_spent_timer() -> None:
    scheduler = FakeScheduler()
    limiter = OnTimeLimiter(scheduler)
    limiter.arm(17, 30, OffRecorder())
    scheduler.fire(0)
    limiter.arm(17, 30, OffRecorder())
    assert scheduler.cancelled == []


def test_disarm_after_fire_is_a_no_op() -> None:
    scheduler = FakeScheduler()
    limiter = OnTimeLimiter(scheduler)
    limiter.arm(17, 30, OffRecorder())
    scheduler.fire(0)
    limiter.disarm(17)
    assert scheduler.cancelled == []


@pytest.mark.parametrize("seconds", [0, -1, float("nan"), float("inf")])
def test_arm_rejects_bad_durations(seconds: float) -> None:
    scheduler = FakeScheduler()
    with pytest.raises(ValueError, match="seconds"):
        OnTimeLimiter(scheduler).arm(17, seconds, OffRecorder())
    assert scheduler.calls == []


def test_real_timer_turns_output_off() -> None:
    fired = threading.Event()
    limiter = OnTimeLimiter()
    limiter.arm(17, 0.05, fired.set)
    assert fired.wait(timeout=2)


def test_real_timer_disarm_prevents_turn_off() -> None:
    fired = threading.Event()
    limiter = OnTimeLimiter()
    limiter.arm(17, 0.05, fired.set)
    limiter.disarm(17)
    assert not fired.wait(timeout=0.3)


def test_real_timer_rearm_replaces_earlier() -> None:
    first = threading.Event()
    second = threading.Event()
    limiter = OnTimeLimiter()
    limiter.arm(17, 0.05, first.set)
    limiter.arm(17, 0.1, second.set)
    assert second.wait(timeout=2)
    assert not first.is_set()


def test_real_timer_thread_is_daemon() -> None:
    before = {thread.ident for thread in threading.enumerate()}
    limiter = OnTimeLimiter()
    limiter.arm(17, 30, lambda: None)
    created = [t for t in threading.enumerate() if t.ident not in before]
    try:
        assert len(created) == 1
        assert created[0].daemon is True
    finally:
        limiter.disarm(17)


class RecordingTimer:
    created: ClassVar[list["RecordingTimer"]] = []

    def __init__(self, interval: float, function: Callable[[], None]) -> None:
        self.interval = interval
        self.function = function
        self.daemon = False
        self.started = False
        self.cancelled = False
        RecordingTimer.created.append(self)

    def start(self) -> None:
        self.started = True

    def cancel(self) -> None:
        self.cancelled = True


@pytest.mark.parametrize("seconds", [0.05, 1.0, 30.0, 3600.0])
def test_thread_timer_schedule_passes_seconds_through(
    monkeypatch: pytest.MonkeyPatch, seconds: float
) -> None:
    RecordingTimer.created = []
    monkeypatch.setattr(threading, "Timer", RecordingTimer)
    callback = OffRecorder()
    cancel = thread_timer_schedule(seconds, callback)
    (timer,) = RecordingTimer.created
    assert timer.interval == seconds
    assert timer.function is callback
    assert timer.daemon is True
    assert timer.started is True
    assert timer.cancelled is False
    cancel()
    assert timer.cancelled is True
