"""System tools for the hardware worker."""

import re
import shutil
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel

import monty

ALLOWED_DISK_PATHS = frozenset({"/", "/boot/firmware"})
COMMAND_TIMEOUT_SECONDS = 5
TEMPERATURE_PATTERN = re.compile(r"^temp=(\d+(?:\.\d+)?)'C$")
THROTTLE_PATTERN = re.compile(r"^throttled=0x([0-9a-fA-F]+)$")
UPTIME_PATH = Path("/proc/uptime")
MEMINFO_PATH = Path("/proc/meminfo")


class DiskMeasurement(Protocol):
    @property
    def total(self) -> int: ...
    @property
    def used(self) -> int: ...
    @property
    def free(self) -> int: ...


class Pong(BaseModel):
    ok: bool
    version: str


class CpuTemperature(BaseModel):
    celsius: float


class ThrottleState(BaseModel):
    raw: int
    under_voltage: bool
    freq_capped: bool
    throttled: bool
    soft_temp_limit: bool
    under_voltage_occurred: bool
    freq_capped_occurred: bool
    throttled_occurred: bool
    soft_temp_limit_occurred: bool


class DiskUsage(BaseModel):
    path: str
    total_bytes: int
    used_bytes: int
    free_bytes: int
    used_percent: float


class Uptime(BaseModel):
    seconds: float


class Memory(BaseModel):
    total_kib: int
    available_kib: int
    used_percent: float


def run_command(argv: Sequence[str]) -> str:
    completed = subprocess.run(
        list(argv),
        check=True,
        capture_output=True,
        text=True,
        timeout=COMMAND_TIMEOUT_SECONDS,
    )
    return completed.stdout


def read_file(path: Path) -> str:
    return path.read_text()


class SystemProbe:
    def __init__(
        self,
        run: Callable[[Sequence[str]], str] = run_command,
        read_text: Callable[[Path], str] = read_file,
        measure_disk: Callable[[str], DiskMeasurement] = shutil.disk_usage,
    ) -> None:
        self._run = run
        self._read_text = read_text
        self._measure_disk = measure_disk

    def _vcgencmd(self, *arguments: str) -> str:
        try:
            return self._run(["vcgencmd", *arguments]).strip()
        except FileNotFoundError as error:
            raise ToolError("vcgencmd is not installed on this worker") from error
        except (
            OSError,
            UnicodeDecodeError,
            subprocess.CalledProcessError,
            subprocess.TimeoutExpired,
        ) as error:
            raise ToolError(f"vcgencmd {arguments[0]} failed") from error

    def _read(self, path: Path, what: str) -> str:
        try:
            return self._read_text(path)
        except OSError as error:
            raise ToolError(f"cannot read {what} from {path}") from error

    def cpu_temperature(self) -> CpuTemperature:
        output = self._vcgencmd("measure_temp")
        match = TEMPERATURE_PATTERN.match(output)
        if match is None:
            raise ToolError(f"unexpected temperature output: {output!r}")
        return CpuTemperature(celsius=float(match.group(1)))

    def throttle_state(self) -> ThrottleState:
        output = self._vcgencmd("get_throttled")
        match = THROTTLE_PATTERN.match(output)
        if match is None:
            raise ToolError(f"unexpected throttle output: {output!r}")
        raw = int(match.group(1), 16)

        def bit(position: int) -> bool:
            return bool(raw >> position & 1)

        return ThrottleState(
            raw=raw,
            under_voltage=bit(0),
            freq_capped=bit(1),
            throttled=bit(2),
            soft_temp_limit=bit(3),
            under_voltage_occurred=bit(16),
            freq_capped_occurred=bit(17),
            throttled_occurred=bit(18),
            soft_temp_limit_occurred=bit(19),
        )

    def disk_usage(self, path: str = "/") -> DiskUsage:
        if path not in ALLOWED_DISK_PATHS:
            allowed = ", ".join(sorted(ALLOWED_DISK_PATHS))
            raise ToolError(f"path {path!r} is not allowed; use one of: {allowed}")
        try:
            usage = self._measure_disk(path)
        except OSError as error:
            raise ToolError(f"cannot read disk usage for {path}") from error
        return DiskUsage(
            path=path,
            total_bytes=usage.total,
            used_bytes=usage.used,
            free_bytes=usage.free,
            used_percent=round(usage.used / usage.total * 100, 1)
            if usage.total
            else 0.0,
        )

    def uptime(self) -> Uptime:
        text = self._read(UPTIME_PATH, "uptime")
        try:
            return Uptime(seconds=float(text.split()[0]))
        except (IndexError, ValueError) as error:
            raise ToolError(f"unexpected uptime content: {text!r}") from error

    def memory(self) -> Memory:
        fields: dict[str, int] = {}
        for line in self._read(MEMINFO_PATH, "meminfo").splitlines():
            name, _, rest = line.partition(":")
            parts = rest.split()
            if parts and parts[0].isdigit():
                fields[name] = int(parts[0])
        total = fields.get("MemTotal")
        available = fields.get("MemAvailable")
        if not total or available is None:
            raise ToolError("meminfo lacks MemTotal or MemAvailable")
        return Memory(
            total_kib=total,
            available_kib=available,
            used_percent=round((total - available) / total * 100, 1),
        )


def ping() -> Pong:
    """Check that the worker is alive and report its version."""
    return Pong(ok=True, version=monty.__version__)


def register(server: MCPServer, probe: SystemProbe | None = None) -> None:
    system_probe = probe or SystemProbe()

    def cpu_temperature() -> CpuTemperature:
        """Read the CPU temperature in degrees Celsius."""
        return system_probe.cpu_temperature()

    def throttle_state() -> ThrottleState:
        """Report current and past under-voltage, frequency cap and throttling."""
        return system_probe.throttle_state()

    def disk_usage(path: str = "/") -> DiskUsage:
        """Report disk usage for / or /boot/firmware."""
        return system_probe.disk_usage(path)

    def uptime() -> Uptime:
        """Report seconds since boot."""
        return system_probe.uptime()

    def memory() -> Memory:
        """Report total and available memory in KiB and the used percentage."""
        return system_probe.memory()

    for tool in (ping, cpu_temperature, throttle_state, disk_usage, uptime, memory):
        server.add_tool(tool)
