from collections.abc import Sequence
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from monty.hw.tools.system import SystemProbe


class FakeDisk:
    total = 1000
    used = 250
    free = 750


def fake_disk(path: str) -> FakeDisk:
    return FakeDisk()


def probe_with(
    command_output: str = "",
    files: dict[str, str] | None = None,
    argv_log: list[list[str]] | None = None,
) -> SystemProbe:
    def run(argv: Sequence[str]) -> str:
        if argv_log is not None:
            argv_log.append(list(argv))
        return command_output

    def read_text(path: Path) -> str:
        return (files or {})[str(path)]

    return SystemProbe(run=run, read_text=read_text)


def missing_binary(argv: Sequence[str]) -> str:
    raise FileNotFoundError(argv[0])


def test_cpu_temperature_parses_celsius() -> None:
    assert probe_with("temp=48.3'C\n").cpu_temperature().celsius == 48.3


def test_cpu_temperature_rejects_malformed_output() -> None:
    with pytest.raises(ToolError, match="temperature"):
        probe_with("garbage").cpu_temperature()


def test_cpu_temperature_reports_missing_vcgencmd() -> None:
    probe = SystemProbe(run=missing_binary)
    with pytest.raises(ToolError, match="vcgencmd"):
        probe.cpu_temperature()


THROTTLE_FIELDS = (
    "under_voltage",
    "freq_capped",
    "throttled",
    "soft_temp_limit",
    "under_voltage_occurred",
    "freq_capped_occurred",
    "throttled_occurred",
    "soft_temp_limit_occurred",
)


@pytest.mark.parametrize(
    ("output", "raw", "expected_set"),
    [
        (
            "throttled=0x50005\n",
            0x50005,
            {
                "under_voltage",
                "throttled",
                "under_voltage_occurred",
                "throttled_occurred",
            },
        ),
        (
            "throttled=0xA000A\n",
            0xA000A,
            {
                "freq_capped",
                "soft_temp_limit",
                "freq_capped_occurred",
                "soft_temp_limit_occurred",
            },
        ),
    ],
)
def test_throttle_state_decodes_every_bit(
    output: str, raw: int, expected_set: set[str]
) -> None:
    state = probe_with(output).throttle_state()
    assert state.raw == raw
    assert {name for name in THROTTLE_FIELDS if getattr(state, name)} == expected_set


@pytest.mark.parametrize(
    ("bit", "name"),
    [
        (0, "under_voltage"),
        (1, "freq_capped"),
        (2, "throttled"),
        (3, "soft_temp_limit"),
        (16, "under_voltage_occurred"),
        (17, "freq_capped_occurred"),
        (18, "throttled_occurred"),
        (19, "soft_temp_limit_occurred"),
    ],
)
def test_throttle_state_maps_each_bit_to_one_field(bit: int, name: str) -> None:
    state = probe_with(f"throttled={1 << bit:#x}\n").throttle_state()
    assert {field for field in THROTTLE_FIELDS if getattr(state, field)} == {name}


def test_cpu_temperature_runs_measure_temp() -> None:
    argv_log: list[list[str]] = []
    probe_with("temp=48.3'C", argv_log=argv_log).cpu_temperature()
    assert argv_log == [["vcgencmd", "measure_temp"]]


def test_throttle_state_runs_get_throttled() -> None:
    argv_log: list[list[str]] = []
    probe_with("throttled=0x0", argv_log=argv_log).throttle_state()
    assert argv_log == [["vcgencmd", "get_throttled"]]


def test_vcgencmd_permission_error_is_a_tool_error() -> None:
    def denied(argv: Sequence[str]) -> str:
        raise PermissionError(argv[0])

    with pytest.raises(ToolError, match="vcgencmd"):
        SystemProbe(run=denied).cpu_temperature()


def test_vcgencmd_undecodable_output_is_a_tool_error() -> None:
    def undecodable(argv: Sequence[str]) -> str:
        raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")

    with pytest.raises(ToolError, match="vcgencmd"):
        SystemProbe(run=undecodable).throttle_state()


def test_throttle_state_all_clear() -> None:
    state = probe_with("throttled=0x0").throttle_state()
    assert state.raw == 0
    assert not any(
        [
            state.under_voltage,
            state.freq_capped,
            state.throttled,
            state.soft_temp_limit,
            state.under_voltage_occurred,
            state.freq_capped_occurred,
            state.throttled_occurred,
            state.soft_temp_limit_occurred,
        ]
    )


def test_throttle_state_rejects_malformed_output() -> None:
    with pytest.raises(ToolError, match="throttle"):
        probe_with("throttled=zzz").throttle_state()


def test_throttle_state_reports_missing_vcgencmd() -> None:
    with pytest.raises(ToolError, match="vcgencmd"):
        SystemProbe(run=missing_binary).throttle_state()


def test_vcgencmd_failure_is_a_tool_error() -> None:
    import subprocess

    def failing(argv: Sequence[str]) -> str:
        raise subprocess.CalledProcessError(1, list(argv))

    with pytest.raises(ToolError, match="vcgencmd"):
        SystemProbe(run=failing).cpu_temperature()


@pytest.mark.parametrize("path", ["/", "/boot/firmware"])
def test_disk_usage_allows_fixed_paths(path: str) -> None:
    usage = SystemProbe(measure_disk=fake_disk).disk_usage(path)
    assert usage.path == path
    assert usage.total_bytes == 1000
    assert usage.used_percent == 25.0


@pytest.mark.parametrize("path", ["/etc", "/boot", "../", "", "/boot/firmware/.."])
def test_disk_usage_refuses_other_paths(path: str) -> None:
    with pytest.raises(ToolError, match="not allowed"):
        SystemProbe().disk_usage(path)


def test_uptime_reads_seconds() -> None:
    probe = probe_with(files={"/proc/uptime": "12345.67 54321.00\n"})
    assert probe.uptime().seconds == 12345.67


def test_uptime_rejects_malformed_text() -> None:
    with pytest.raises(ToolError, match="uptime"):
        probe_with(files={"/proc/uptime": "nope"}).uptime()


def test_uptime_reports_unreadable_file() -> None:
    probe = SystemProbe(read_text=lambda path: (_ for _ in ()).throw(OSError("x")))
    with pytest.raises(ToolError, match="uptime"):
        probe.uptime()


MEMINFO = "MemTotal: 1000000 kB\nMemFree: 100000 kB\nMemAvailable: 250000 kB\n"


def test_memory_reports_totals_and_percent() -> None:
    memory = probe_with(files={"/proc/meminfo": MEMINFO}).memory()
    assert memory.total_kib == 1_000_000
    assert memory.available_kib == 250_000
    assert memory.used_percent == 75.0


def test_memory_rejects_missing_fields() -> None:
    with pytest.raises(ToolError, match="meminfo"):
        probe_with(files={"/proc/meminfo": "MemTotal: 5 kB\n"}).memory()
