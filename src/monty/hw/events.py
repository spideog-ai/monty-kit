"""Ring buffer of input edges and the authenticated long-poll route that serves it."""

import asyncio
import re
import threading
import uuid
from collections import deque
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any, Literal

import anyio
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

Edge = Literal["rising", "falling"]

EVENTS_PATH = "/events"
EVENT_KIND = "input_edge"
RING_SIZE = 64
MAX_WAIT_SECONDS = 25.0
CURSOR_PATTERN = re.compile(r"[0-9]{1,15}")


class EventBuffer:
    def __init__(
        self, capacity: int = RING_SIZE, max_wait_seconds: float = MAX_WAIT_SECONDS
    ) -> None:
        self.max_wait_seconds = max_wait_seconds
        self._lock = threading.Lock()
        self._ring: deque[dict[str, Any]] = deque(maxlen=capacity)
        self._seq = 0
        self.boot = uuid.uuid4().hex
        self._waiters: set[tuple[asyncio.AbstractEventLoop, asyncio.Event]] = set()

    @property
    def current_seq(self) -> int:
        with self._lock:
            return self._seq

    @property
    def waiting(self) -> int:
        with self._lock:
            return len(self._waiters)

    def publish(self, pin: str, edge: Edge) -> None:
        with self._lock:
            self._seq += 1
            self._ring.append(
                {
                    "seq": self._seq,
                    "id": uuid.uuid4().hex,
                    "kind": EVENT_KIND,
                    "pin": pin,
                    "edge": edge,
                    "at": datetime.now(UTC).isoformat(),
                }
            )
            waiters = tuple(self._waiters)
        for loop, woken in waiters:
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(woken.set)

    async def read(self, after: int | None, wait: float) -> dict[str, Any]:
        if after is None:
            return self._empty()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + min(max(wait, 0.0), self.max_wait_seconds)
        while True:
            woken = asyncio.Event()
            waiter = (loop, woken)
            with self._lock:
                page = self._page_after(after)
                if page is None:
                    self._waiters.add(waiter)
            if page is not None:
                return page
            try:
                remaining = deadline - loop.time()
                if remaining <= 0:
                    return self._empty()
                with suppress(TimeoutError):
                    await asyncio.wait_for(woken.wait(), remaining)
            finally:
                with self._lock:
                    self._waiters.discard(waiter)

    def _empty(self) -> dict[str, Any]:
        return {"seq": self.current_seq, "events": [], "boot": self.boot}

    def _page_after(self, after: int) -> dict[str, Any] | None:
        if after > self._seq:
            return {"seq": self._seq, "events": [], "boot": self.boot}
        events = [event for event in self._ring if event["seq"] > after]
        if not events:
            return None
        page: dict[str, Any] = {
            "seq": self._seq,
            "events": events,
            "boot": self.boot,
        }
        first_kept = events[0]["seq"]
        if first_kept > after + 1:
            page["dropped"] = first_kept - after - 1
        return page


class EventsRoute:
    """GET /events long-polls the buffer; everything else goes to the app."""

    def __init__(self, app: ASGIApp, buffer: EventBuffer) -> None:
        self._app = app
        self._buffer = buffer

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] != EVENTS_PATH:
            await self._app(scope, receive, send)
            return
        response: Response | None = None

        async def respond() -> None:
            nonlocal response
            response = await self._respond(Request(scope))
            group.cancel_scope.cancel()

        async def watch_disconnect() -> None:
            while (await receive())["type"] != "http.disconnect":
                pass
            group.cancel_scope.cancel()

        async with anyio.create_task_group() as group:
            group.start_soon(respond)
            group.start_soon(watch_disconnect)
        if response is not None:
            await response(scope, receive, send)

    async def _respond(self, request: Request) -> Response:
        if request.method != "GET":
            return PlainTextResponse(
                "method not allowed", status_code=405, headers={"Allow": "GET"}
            )
        after = _cursor(request.query_params.get("after"))
        wait = _wait(request.query_params.get("wait"))
        if after is False or wait is None:
            return PlainTextResponse("bad request", status_code=400)
        return JSONResponse(await self._buffer.read(after, wait))


def _cursor(text: str | None) -> int | Literal[False] | None:
    if text is None:
        return None
    if CURSOR_PATTERN.fullmatch(text) is None:
        return False
    return int(text)


def _wait(text: str | None) -> float | None:
    if text is None:
        return 0.0
    try:
        value = float(text)
    except ValueError:
        return None
    return value if 0 <= value < float("inf") else None
