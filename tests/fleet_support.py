import threading
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterator, Sequence
from contextlib import AsyncExitStack, ExitStack, asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import anyio
import httpx2
import uvicorn
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.mcpserver import MCPServer
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from monty.core.auth import BearerAuthMiddleware
from monty.core.certs import fingerprint_sha256
from monty.core.config import FleetConfig
from monty.fleet.health import FleetHealth
from monty.fleet.proxy import build_proxy_app
from monty.fleet.registry import Registry, State, WorkerRecord
from monty.hw.tools import system
from monty.hw.unpaired import ForgetRoute
from tls_support import free_port, serve_tls

LOOPBACK_TOKEN = "loopback-token-0123456789"
FAST_HEARTBEAT = 0.1
FAST_OFFLINE_AFTER = 1.0
FAST_CALL_TIMEOUT = 0.6
POLL_DEADLINE = 8.0


class RequestLog:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.requests = 0
        self.authorizations: list[bytes] = []

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            self.requests += 1
            for name, value in scope["headers"]:
                if name == b"authorization":
                    self.authorizations.append(value)
        await self.app(scope, receive, send)


class Dripper:
    def __init__(self, app: ASGIApp, worker: "Worker") -> None:
        self.app = app
        self.worker = worker

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not self.worker.drip or scope["path"] != "/mcp":
            await self.app(scope, receive, send)
            return
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"text/event-stream")],
            }
        )
        while self.worker.drip:
            await send(
                {
                    "type": "http.response.body",
                    "body": b": keepalive\n\n",
                    "more_body": True,
                }
            )
            await anyio.sleep(0.1)
        await send({"type": "http.response.body", "body": b""})


class Staller:
    def __init__(self, app: ASGIApp, worker: "Worker") -> None:
        self.app = app
        self.worker = worker

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not self.worker.stalls:
            await self.app(scope, receive, send)
            return
        messages: list[Message] = []
        body = b""
        more = True
        while more:
            message = await receive()
            messages.append(message)
            body += message.get("body", b"")
            more = message.get("more_body", False)
        for tool_name, seconds in self.worker.stalls.items():
            if f'"name":"{tool_name}"'.encode() in body.replace(b" ", b""):
                await anyio.sleep(seconds)
        replay = iter(messages)

        async def replayed() -> Message:
            return next(replay, {"type": "http.request", "body": b""})

        await self.app(scope, replayed, send)


class ConstantUptime:
    def __init__(self, seconds: float) -> None:
        self.text = f"{seconds} 0.0\n"

    def __call__(self, path: Path) -> str:
        return self.text


@dataclass
class Worker:
    name: str
    token: str
    uptime: float
    root: Path
    temperature: float | None = 40.0
    extra_tools: dict[str, Callable[[], Any]] = field(default_factory=lambda: {})
    drip: bool = False
    stalls: dict[str, float] = field(default_factory=lambda: {})
    port: int = field(default_factory=free_port)
    stack: ExitStack | None = None
    log: RequestLog | None = None
    hw_app: ASGIApp | None = None

    @property
    def cert(self) -> Path:
        return self.root / f"{self.name}.pem"

    @property
    def key(self) -> Path:
        return self.root / f"{self.name}.key"

    @property
    def unpaired_file(self) -> Path:
        return self.root / f"{self.name}.unpaired"

    @property
    def url(self) -> str:
        return f"https://127.0.0.1:{self.port}"

    @property
    def fingerprint(self) -> str:
        return fingerprint_sha256(self.cert.read_bytes())

    def measure_temperature(self, argv: Sequence[str]) -> str:
        if self.temperature is None:
            raise FileNotFoundError(argv[0])
        return f"temp={self.temperature}'C\n"

    def app(self) -> RequestLog:
        server = MCPServer("monty-hw")
        system.register(
            server,
            system.SystemProbe(
                run=self.measure_temperature, read_text=ConstantUptime(self.uptime)
            ),
        )
        for tool_name, function in self.extra_tools.items():
            server.add_tool(function, name=tool_name)
        mcp_app = server.streamable_http_app(
            json_response=True, stateless_http=True, host="127.0.0.1"
        )
        guarded = self.hw_app or BearerAuthMiddleware(
            ForgetRoute(mcp_app, self.unpaired_file), self.token, self.unpaired_file
        )
        self.log = RequestLog(Dripper(Staller(guarded, self), self))
        return self.log

    def start(self) -> None:
        self.stack = ExitStack()
        self.stack.enter_context(serve_tls(self.app(), self.cert, self.key, self.port))

    def stop(self) -> None:
        self.drip = False
        if self.stack is not None:
            self.stack.close()
            self.stack = None

    @property
    def requests(self) -> int:
        return 0 if self.log is None else self.log.requests

    def record(
        self, state: State = "paired", worker_fp: str | None = None
    ) -> WorkerRecord:
        return WorkerRecord(
            name=self.name,
            url=self.url,
            worker_fp=worker_fp or self.fingerprint,
            token=self.token,
            paired_at=0.0,
            state=state,
        )


def make_worker(
    root: Path, name: str, uptime: float, **extra: Callable[[], Any]
) -> Worker:
    worker = Worker(
        name=name, token=f"{name}-token-0123456789", uptime=uptime, root=root
    )
    worker.extra_tools = dict(extra)
    from monty.core.certs import generate_self_signed

    generate_self_signed(worker.cert, worker.key, "127.0.0.1")
    return worker


@contextmanager
def serve_http(app: ASGIApp, host: str = "127.0.0.1", port: int = 0) -> Iterator[str]:
    port = port or free_port()
    server = uvicorn.Server(
        uvicorn.Config(app, host=host, port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("server did not start")
        time.sleep(0.01)
    try:
        yield f"http://{_authority(host, port)}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def _authority(host: str, port: int) -> str:
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def fast_config() -> FleetConfig:
    return FleetConfig(
        heartbeat_seconds=FAST_HEARTBEAT,
        offline_after_seconds=FAST_OFFLINE_AFTER,
        call_timeout_seconds=FAST_CALL_TIMEOUT,
    )


@dataclass
class Fleet:
    registry: Registry
    health: FleetHealth
    config: FleetConfig
    base_url: str

    @property
    def mcp_url(self) -> str:
        return f"{self.base_url}/mcp"


@contextmanager
def running_fleet(
    root: Path,
    config: FleetConfig | None = None,
    host: str = "127.0.0.1",
    port: int | None = None,
    clock: Callable[[], float] = time.time,
) -> Iterator[Fleet]:
    port = port or free_port()
    settings = config or fast_config()
    registry = Registry(root / "workers.json")
    health = FleetHealth(settings.offline_after_seconds, clock)
    app = build_proxy_app(
        registry,
        health,
        LOOPBACK_TOKEN,
        settings.call_timeout_seconds,
        settings.photos,
        host,
        port,
    )
    with serve_http(app, host, port) as base_url:
        yield Fleet(registry, health, settings, base_url)


@asynccontextmanager
async def fleet_session(
    fleet: Fleet, token: str = LOOPBACK_TOKEN
) -> AsyncGenerator[ClientSession]:
    async with AsyncExitStack() as stack:
        client = await stack.enter_async_context(
            httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"})
        )
        read, write = await stack.enter_async_context(
            streamable_http_client(fleet.mcp_url, http_client=client)
        )
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        yield session


async def wait_until(condition: Callable[[], Awaitable[bool]]) -> None:
    deadline = time.monotonic() + POLL_DEADLINE
    while not await condition():
        if time.monotonic() > deadline:
            raise AssertionError("condition not met before the deadline")
        await anyio.sleep(0.05)


@asynccontextmanager
async def supervised(fleet: Fleet) -> AsyncGenerator[None]:
    from monty.fleet.supervisor import run_supervisor

    async with anyio.create_task_group() as group:
        group.start_soon(run_supervisor, fleet.registry, fleet.health, fleet.config)
        try:
            yield
        finally:
            group.cancel_scope.cancel()


async def tool_names(session: ClientSession) -> list[str]:
    return [tool.name for tool in (await session.list_tools()).tools]


async def status_by_name(session: ClientSession) -> dict[str, dict[str, object]]:
    result = await session.call_tool("fleet_status", {})
    assert result.is_error is False
    assert isinstance(result.structured_content, dict)
    workers = result.structured_content["workers"]
    return {entry["name"]: entry for entry in workers}
