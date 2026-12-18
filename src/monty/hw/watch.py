"""Turn the edges of watched inputs into buffered events."""

from collections.abc import Callable, Iterable

from monty.core.config import InputPin
from monty.hw.events import Edge, EventBuffer
from monty.hw.gpio_backend import GpioBackend


def start_watchers(
    inputs: Iterable[InputPin], backend: GpioBackend, buffer: EventBuffer
) -> None:
    for item in inputs:
        if item.watch is None:
            continue
        line = backend.input_line(item.pin, item.pull_up, item.debounce_ms)
        line.watch(
            _publisher(buffer, item.name, "rising")
            if item.watch in ("rising", "both")
            else None,
            _publisher(buffer, item.name, "falling")
            if item.watch in ("falling", "both")
            else None,
        )


def _publisher(buffer: EventBuffer, name: str, edge: Edge) -> Callable[[], None]:
    def publish() -> None:
        buffer.publish(name, edge)

    return publish
