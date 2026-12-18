"""In-memory view of which workers answered recently and what tools they offer."""

import time
from collections.abc import Callable

from mcp.types import Tool


class FleetHealth:
    """Keyed by worker token, so a re-paired worker never inherits old status."""

    def __init__(
        self,
        offline_after_seconds: float,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._offline_after_seconds = offline_after_seconds
        self._clock = clock
        self._seen: dict[str, float] = {}
        self._tools: dict[str, tuple[Tool, ...]] = {}

    def record_success(self, token: str, tools: tuple[Tool, ...]) -> None:
        self._seen[token] = self._clock()
        self._tools[token] = tools

    def last_seen(self, token: str) -> float | None:
        return self._seen.get(token)

    def online(self, token: str) -> bool:
        seen = self._seen.get(token)
        return seen is not None and self._clock() - seen <= self._offline_after_seconds

    def tools(self, token: str) -> tuple[Tool, ...]:
        return self._tools.get(token, ()) if self.online(token) else ()
