import dataclasses
import io
import json
import re
import shlex
import shutil
import tempfile
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager, redirect_stderr
from pathlib import Path
from typing import Any

import pytest
from gpiozero.pins.mock import MockFactory  # pyright: ignore[reportMissingTypeStubs]
from mcp.server.mcpserver import MCPServer

from fleet_support import (
    Worker,
    fleet_session,
    make_worker,
    running_fleet,
    supervised,
    tool_names,
    wait_until,
)
from monty.cli import build_parser
from monty.core.auth import BearerAuthMiddleware
from monty.core.config import (
    AlertsConfig,
    Bme280Config,
    CameraConfig,
    FleetConfig,
    HooksConfig,
    HwConfig,
    InputPin,
    OutputPin,
    ServerConfig,
    load_config,
)
from monty.hw.allowlist import Allowlist
from monty.hw.gpio_backend import GpiozeroBackend
from monty.hw.server import build_server
from monty.hw.unpaired import ForgetRoute

ROOT = Path(__file__).resolve().parents[2]
RECIPES = ROOT / "recipes"
PLAN = ROOT / "docs" / "PLAN.md"
RECIPE_NAMES = ("camera", "fleet-check", "sensor-switch", "two-pi-relay")
QUALIFIED_TOOL = re.compile(r"\b[a-z0-9]+(?:-[a-z0-9]+)*__[a-z_]+\b")
BARE_TOOL = re.compile(r"[a-z]+(?:_[a-z]+)+")
BACKTICKED = re.compile(r"`([^`\n]+)`")
FENCED = re.compile(r"```.*?```", re.DOTALL)
PIN_MENTION = re.compile(r"\bpin`?\s+(\d+)\b")
PRICE = re.compile(r"\$\d+(?:\.\d+)?")
LOCAL_NAME = re.compile(r"\b[\w-]+\.local\b")
IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
OPENCLAW_COMMAND = re.compile(r"\bopenclaw(?: [a-z]+){1,2}")
MONTY_COMMAND = re.compile(r"`(monty [^`\n]+)`")
PLACEHOLDER = re.compile(r"<[a-z-]+>")
LONG_FLAG = re.compile(r"(?<![\w-])--[a-z][a-z-]*")
ALLOWED_HOSTS = re.compile(r"hub\.local|worker-\d+\.local")
ALLOWED_OPENCLAW = {
    "openclaw automations",
    "openclaw automations create",
    "openclaw automations list",
    "openclaw automations remove",
    "openclaw cron",
}
ALLOWED_FLAGS = {"--name", "--session", "--announce"}
CONFIG_TYPES = (
    OutputPin,
    InputPin,
    Bme280Config,
    CameraConfig,
    ServerConfig,
    HooksConfig,
    AlertsConfig,
    FleetConfig,
)
MAX_DESCRIPTION = 160
FLEET_STATUS_TOOLS = re.compile(
    r"fleet_status.{0,120}(?:returns?|lists?|includes?)\s+(?:the\s+)?(?:worker\s+)?tools\b"
    r"|fleet_status.{0,240}tools include"
    r"|its tools include `take_photo`",
    re.IGNORECASE | re.DOTALL,
)


class FakeCamera:
    def capture_jpeg(self) -> bytes:
        return b""


def load_recipe(recipe_dir: Path) -> dict[str, Any]:
    return tomllib.loads((recipe_dir / "recipe.toml").read_text(encoding="utf-8"))


def toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value)
    return repr(value)


def dump_toml(table: dict[str, Any], path: tuple[str, ...] = ()) -> str:
    lines = [f"[{'.'.join(path)}]"] if path else []
    nested: list[tuple[str, dict[str, Any]]] = []
    for key, value in table.items():
        if isinstance(value, dict):
            nested.append((key, value))
        else:
            lines.append(f"{key} = {toml_value(value)}")
    parts = ["\n".join(lines) + "\n"]
    parts.extend(dump_toml(child, (*path, key)) for key, child in nested)
    return "".join(parts)


@contextmanager
def worker_hw_config(worker: dict[str, Any]) -> Iterator[HwConfig]:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "monty.toml"
        path.write_text(dump_toml({"hw": worker.get("hw", {})}), encoding="utf-8")
        yield load_config(path).hw


def hw_server(config: HwConfig) -> MCPServer:
    return build_server(config, FakeCamera(), GpiozeroBackend(MockFactory()))


def qualified_tools(recipe: dict[str, Any]) -> set[str]:
    return {
        f"{name}__{tool}"
        for name, worker in recipe["workers"].items()
        for tool in worker["tools"]
    }


def expected_fleet_tools(recipe: dict[str, Any]) -> set[str]:
    return set(recipe["hub_tools"]) | qualified_tools(recipe)


def config_field_names() -> set[str]:
    return {
        field.name
        for config_type in CONFIG_TYPES
        for field in dataclasses.fields(config_type)
    }


def allowed_pins(recipe: dict[str, Any]) -> set[int]:
    pins: set[int] = set()
    for worker in recipe["workers"].values():
        with worker_hw_config(worker) as config:
            allowlist = Allowlist(config)
            for output in config.outputs:
                pins.add(allowlist.output(output.pin).pin)
            for input_pin in config.inputs:
                pins.add(allowlist.input(input_pin.pin).pin)
    return pins


async def check_worker_tools(recipe_dir: Path) -> None:
    recipe = load_recipe(recipe_dir)
    for name, worker in recipe["workers"].items():
        with worker_hw_config(worker) as config:
            listed = {tool.name for tool in await hw_server(config).list_tools()}
        missing = set(worker["tools"]) - listed
        assert not missing, f"{recipe_dir.name}: {name} does not list {sorted(missing)}"


async def check_fleet_tools(recipe_dir: Path, root: Path) -> None:
    recipe = load_recipe(recipe_dir)
    expected = expected_fleet_tools(recipe)
    workers: list[Worker] = []
    with running_fleet(root) as fleet:
        try:
            for name, worker in recipe["workers"].items():
                running = make_worker(root, name, 1.0)
                with worker_hw_config(worker) as config:
                    mcp_app = hw_server(config).streamable_http_app(
                        json_response=True, stateless_http=True, host="127.0.0.1"
                    )
                running.hw_app = BearerAuthMiddleware(
                    ForgetRoute(mcp_app, running.unpaired_file),
                    running.token,
                    running.unpaired_file,
                )
                running.start()
                workers.append(running)
                fleet.registry.add(running.record())
            async with supervised(fleet), fleet_session(fleet) as session:

                async def all_listed() -> bool:
                    return expected <= set(await tool_names(session))

                await wait_until(all_listed)
        finally:
            for running in workers:
                running.stop()


def prompt_text(recipe_dir: Path) -> str:
    return (recipe_dir / "prompt.md").read_text(encoding="utf-8")


def recipe_text(recipe_dir: Path) -> str:
    readme = (recipe_dir / "README.md").read_text(encoding="utf-8")
    return prompt_text(recipe_dir) + "\n" + readme


def check_tool_names(recipe_dir: Path) -> None:
    recipe = load_recipe(recipe_dir)
    qualified = qualified_tools(recipe)
    bare_worker_tools = {
        tool for worker in recipe["workers"].values() for tool in worker["tools"]
    }
    known_bare = (
        set(recipe["hub_tools"])
        | set(recipe["core_tools"])
        | bare_worker_tools
        | config_field_names()
    )
    document = recipe_text(recipe_dir)
    for name in QUALIFIED_TOOL.findall(document):
        assert name in qualified, f"{recipe_dir.name}: unknown tool {name}"
    prose = FENCED.sub("", document)
    for token in BACKTICKED.findall(prose):
        if BARE_TOOL.fullmatch(token):
            assert token in known_bare, f"{recipe_dir.name}: unknown name {token}"
    prompt = prompt_text(recipe_dir)
    for name in sorted(qualified):
        assert name in prompt, f"{recipe_dir.name}: prompt never uses {name}"
    for name in (*recipe["hub_tools"], *recipe["core_tools"]):
        assert re.search(rf"\b{re.escape(name)}\b", prompt), (
            f"{recipe_dir.name}: prompt never uses {name}"
        )


def check_pins(recipe_dir: Path) -> None:
    recipe = load_recipe(recipe_dir)
    allowed = allowed_pins(recipe)
    for pin in PIN_MENTION.findall(recipe_text(recipe_dir)):
        assert int(pin) in allowed, (
            f"{recipe_dir.name}: pin {pin} not in allowlist {sorted(allowed)}"
        )


def plan_prices() -> set[str]:
    rows = [
        line
        for line in PLAN.read_text(encoding="utf-8").splitlines()
        if line.startswith("|") and "| v0.1 |" in line
    ]
    return {price for row in rows for price in PRICE.findall(row)}


def check_text_rules(recipe_dir: Path) -> None:
    document = recipe_text(recipe_dir)
    for price in PRICE.findall(document):
        assert price in plan_prices(), f"{recipe_dir.name}: price {price} not in PLAN"
    for host in LOCAL_NAME.findall(document):
        assert ALLOWED_HOSTS.fullmatch(host), f"{recipe_dir.name}: host {host}"
    for address in IPV4.findall(document):
        assert address == "127.0.0.1" or address.startswith("192.0.2."), (
            f"{recipe_dir.name}: address {address}"
        )
    for command in OPENCLAW_COMMAND.findall(document):
        assert command in ALLOWED_OPENCLAW, f"{recipe_dir.name}: command {command}"
    for command in MONTY_COMMAND.findall(document):
        arguments = shlex.split(PLACEHOLDER.sub("placeholder", command))[1:]
        with redirect_stderr(io.StringIO()):
            try:
                build_parser().parse_args(arguments)
            except SystemExit:
                pytest.fail(f"{recipe_dir.name}: `{command}` does not parse")
    for flag in LONG_FLAG.findall(document):
        assert flag in ALLOWED_FLAGS, f"{recipe_dir.name}: flag {flag}"


def check_fleet_status_does_not_claim_tools(path: Path) -> None:
    document = path.read_text(encoding="utf-8")
    match = FLEET_STATUS_TOOLS.search(document)
    assert match is None, f"{path.name}: {match.group(0)}"


def check_skill_header(recipe_dir: Path) -> None:
    lines = prompt_text(recipe_dir).splitlines()
    assert lines[0] == "---", f"{recipe_dir.name}: prompt.md has no front matter"
    end = lines.index("---", 1)
    header = dict(line.split(": ", 1) for line in lines[1:end])
    assert set(header) == {"name", "description"}
    assert header["name"] == recipe_dir.name
    assert len(header["description"]) <= MAX_DESCRIPTION


def copied_recipe(tmp_path: Path, name: str) -> Path:
    destination = tmp_path / "recipes"
    shutil.copytree(RECIPES, destination)
    return destination / name


def replace_in(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


@pytest.fixture(params=RECIPE_NAMES)
def recipe_dir(request: pytest.FixtureRequest) -> Path:
    return RECIPES / str(request.param)


def test_all_four_recipes_are_present_and_indexed() -> None:
    folders = sorted(path.name for path in RECIPES.iterdir() if path.is_dir())
    assert folders == sorted(RECIPE_NAMES)
    index = (RECIPES / "README.md").read_text(encoding="utf-8")
    for name in RECIPE_NAMES:
        assert f"]({name}/README.md)" in index
        for filename in ("README.md", "prompt.md", "recipe.toml"):
            assert (RECIPES / name / filename).is_file()


@pytest.mark.anyio
async def test_every_worker_tool_is_listed_by_monty_hw(recipe_dir: Path) -> None:
    await check_worker_tools(recipe_dir)


@pytest.mark.anyio
async def test_every_recipe_tool_is_listed_through_the_fleet_proxy(
    recipe_dir: Path, tmp_path: Path
) -> None:
    await check_fleet_tools(recipe_dir, tmp_path)


def test_prompt_and_readme_use_exactly_the_recipe_tools(recipe_dir: Path) -> None:
    check_tool_names(recipe_dir)


def test_pins_named_in_the_text_are_in_the_allowlist(recipe_dir: Path) -> None:
    check_pins(recipe_dir)


def test_text_has_no_invented_commands_prices_or_hosts(recipe_dir: Path) -> None:
    check_text_rules(recipe_dir)


def test_prompt_is_a_workspace_skill(recipe_dir: Path) -> None:
    check_skill_header(recipe_dir)


def test_no_recipe_says_fleet_status_returns_tools() -> None:
    for path in sorted(RECIPES.rglob("*.md")):
        check_fleet_status_does_not_claim_tools(path)


def test_camera_prompt_discovers_listed_take_photo_tools() -> None:
    prompt = prompt_text(RECIPES / "camera")
    assert "<worker>__take_photo" in prompt
    assert "worker-1__take_photo" in prompt


@pytest.mark.anyio
async def test_dropping_a_tool_config_section_is_caught(tmp_path: Path) -> None:
    copied = copied_recipe(tmp_path, "sensor-switch")
    replace_in(
        copied / "recipe.toml",
        "[workers.worker-1.hw.bme280]\nbus = 1\naddress = 0x76\n",
        "",
    )
    with pytest.raises(AssertionError, match="read_env"):
        await check_worker_tools(copied)


@pytest.mark.anyio
async def test_dropping_the_camera_section_is_caught(tmp_path: Path) -> None:
    copied = copied_recipe(tmp_path, "camera")
    replace_in(
        copied / "recipe.toml",
        "[workers.worker-1.hw.camera]\nwidth = 1280\nheight = 960\n",
        "",
    )
    with pytest.raises(AssertionError, match="take_photo"):
        await check_worker_tools(copied)


def test_a_misspelled_tool_in_a_prompt_is_caught(tmp_path: Path) -> None:
    copied = copied_recipe(tmp_path, "sensor-switch")
    replace_in(copied / "prompt.md", "worker-1__read_env", "worker-1__read_envv")
    with pytest.raises(AssertionError, match="read_envv"):
        check_tool_names(copied)


def test_a_tool_missing_from_the_prompt_is_caught(tmp_path: Path) -> None:
    copied = copied_recipe(tmp_path, "fleet-check")
    replace_in(copied / "recipe.toml", '"memory"]', '"memory", "uptime_extra"]')
    with pytest.raises(AssertionError, match="uptime_extra"):
        check_tool_names(copied)


def test_a_pin_outside_the_allowlist_in_the_text_is_caught(tmp_path: Path) -> None:
    copied = copied_recipe(tmp_path, "sensor-switch")
    replace_in(copied / "README.md", "Output on pin 17", "Output on pin 22")
    with pytest.raises(AssertionError, match="pin 22"):
        check_pins(copied)


def test_a_pin_outside_the_allowlist_in_the_config_is_caught(tmp_path: Path) -> None:
    copied = copied_recipe(tmp_path, "sensor-switch")
    replace_in(copied / "recipe.toml", "hw.outputs.17", "hw.outputs.22")
    with pytest.raises(AssertionError, match="pin 17"):
        check_pins(copied)


def test_an_invented_command_is_caught(tmp_path: Path) -> None:
    copied = copied_recipe(tmp_path, "fleet-check")
    replace_in(
        copied / "README.md",
        "## Safety notes",
        "Run `openclaw sync all`.\n\n## Safety notes",
    )
    with pytest.raises(AssertionError, match="command"):
        check_text_rules(copied)


def test_a_new_price_is_caught(tmp_path: Path) -> None:
    copied = copied_recipe(tmp_path, "camera")
    replace_in(copied / "README.md", "from $25", "from $30")
    with pytest.raises(AssertionError, match="price"):
        check_text_rules(copied)


def test_a_claim_that_fleet_status_returns_tools_is_caught(tmp_path: Path) -> None:
    copied = copied_recipe(tmp_path, "camera")
    replace_in(
        copied / "prompt.md",
        "Look at the listed tools for a name of the form `<worker>__take_photo`",
        "Call `fleet_status`. A worker has a camera when its tools include "
        "`take_photo`",
    )
    with pytest.raises(AssertionError, match="tools include"):
        check_fleet_status_does_not_claim_tools(copied / "prompt.md")


def test_a_monty_command_that_does_not_parse_is_caught(tmp_path: Path) -> None:
    copied = copied_recipe(tmp_path, "fleet-check")
    replace_in(copied / "README.md", " --name worker-1", "")
    with pytest.raises(pytest.fail.Exception, match="does not parse"):
        check_text_rules(copied)
