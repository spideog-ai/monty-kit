import re
from pathlib import Path

import pytest

from monty.core.config import (
    Bme280Config,
    CameraConfig,
    HwConfig,
    InputPin,
    OutputPin,
)
from monty.hw.server import build_server

FORBIDDEN_WORDS = re.compile(
    r"\b(shell|exec|eval|spawn|subprocess|command)\b", re.IGNORECASE
)
RUN_PREFIX = re.compile(r"(?<![a-z0-9])run_", re.IGNORECASE)
WORD_SPLIT = re.compile(r"[^A-Za-z0-9]+")
EXPECTED_TOOLS = {
    "ping",
    "cpu_temperature",
    "throttle_state",
    "disk_usage",
    "uptime",
    "memory",
    "set_output",
    "read_input",
    "pulse",
    "read_env",
    "take_photo",
}
FULL_CONFIG = HwConfig(
    outputs=(OutputPin(pin=17, name="lamp", max_on_seconds=10),),
    inputs=(InputPin(pin=27, name="pir", pull_up=False),),
    bme280=Bme280Config(),
    camera=CameraConfig(),
)


def suspicious_words(text: str) -> list[str]:
    spaced = f" {WORD_SPLIT.sub(' ', text)} "
    words = [match.group(0) for match in FORBIDDEN_WORDS.finditer(spaced)]
    return words + [match.group(0) for match in RUN_PREFIX.finditer(text)]


@pytest.mark.anyio
async def test_full_config_exposes_every_expected_tool() -> None:
    names = {tool.name for tool in await build_server(FULL_CONFIG).list_tools()}
    assert names == EXPECTED_TOOLS


@pytest.mark.anyio
async def test_no_tool_name_or_description_suggests_a_shell() -> None:
    tools = await build_server(FULL_CONFIG).list_tools()
    assert len(tools) >= len(EXPECTED_TOOLS)
    offenders = {
        tool.name: suspicious_words(f"{tool.name} {tool.description or ''}")
        for tool in tools
    }
    assert {name: words for name, words in offenders.items() if words} == {}


@pytest.mark.parametrize(
    "text",
    [
        "run_command",
        "Run a shell command",
        "exec",
        "eval it",
        "spawn a process",
        "subprocess call",
        "RUN_THIS",
    ],
)
def test_the_detector_flags_shell_like_text(text: str) -> None:
    assert suspicious_words(text)


def test_the_detector_passes_benign_text() -> None:
    assert suspicious_words("Read the CPU temperature in degrees Celsius.") == []


def test_source_tree_registers_no_shell_style_tool() -> None:
    sources = Path(__file__).resolve().parents[2] / "src" / "monty" / "hw" / "tools"
    for source in sources.glob("*.py"):
        assert "shell=True" not in source.read_text()
