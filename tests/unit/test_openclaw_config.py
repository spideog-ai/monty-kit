import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest

from monty.doctor import violations

OPENCLAW_DIR = Path(__file__).resolve().parents[2] / "hub" / "openclaw"
CONFIG_NAMES = ["openclaw.json", "openclaw.scaleway.json"]


def load(name: str) -> dict[str, Any]:
    return json.loads((OPENCLAW_DIR / name).read_text())


@pytest.fixture(params=CONFIG_NAMES)
def config(request: pytest.FixtureRequest) -> dict[str, Any]:
    return load(request.param)


def test_safety_settings_hold(config: dict[str, Any]) -> None:
    assert violations(config) == []


def test_version_file_is_pinned_release() -> None:
    assert re.fullmatch(
        r"\d{4}\.\d{1,2}\.\d{1,2}", (OPENCLAW_DIR / "VERSION").read_text().strip()
    )


def test_vision_preset_has_fallback_and_image_models(config: dict[str, Any]) -> None:
    defaults = config["agents"]["defaults"]
    provider_name, provider = next(iter(config["models"]["providers"].items()))
    image_capable = {
        f"{provider_name}/{model['id']}"
        for model in provider["models"]
        if "image" in model["input"]
    }
    image_model = defaults["imageModel"]
    assert {image_model["primary"], *image_model["fallbacks"]} <= image_capable
    assert defaults["model"]["primary"].startswith(f"{provider_name}/")


def test_every_secret_field_is_a_reference(config: dict[str, Any]) -> None:
    provider = next(iter(config["models"]["providers"].values()))
    assert provider["apiKey"]["source"] == "env"
    assert config["hooks"]["token"] != config["gateway"]["auth"]["token"]


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        (lambda c: c["update"]["auto"].update(enabled=True), "auto-update on"),
        (lambda c: c["gateway"].update(bind="lan"), "gateway not on loopback"),
        (
            lambda c: c["skills"]["install"].update(allowUploadedArchives=True),
            "uploaded skill archives allowed",
        ),
        (
            lambda c: c["gateway"]["controlUi"]["experimental"].update(
                customPlugins=True
            ),
            "custom plugins on",
        ),
        (
            lambda c: c["mcp"]["servers"]["monty-fleet"].update(enabled=False),
            "monty-fleet endpoint",
        ),
        (lambda c: c["gateway"].update(bind="auto"), "gateway not on loopback"),
        (
            lambda c: c["tools"]["exec"].update(mode="full"),
            "exec is not an empty allowlist",
        ),
        (
            lambda c: c["hooks"].update(token="a1b2c3d4e5f60718293a4b5c6d7e8f90"),
            "literal secret at .hooks.token",
        ),
        (
            lambda c: c["hooks"].update(token="short"),
            "literal secret at .hooks.token",
        ),
        (
            lambda c: c["hooks"].update(token="x${MONTY_HOOKS_TOKEN}y"),
            "literal secret at .hooks.token",
        ),
        (
            lambda c: next(iter(c["models"]["providers"].values())).update(
                apiKey="sk-or-v1-abcdef0123456789"
            ),
            "literal secret",
        ),
        (
            lambda c: c["mcp"]["servers"]["monty-fleet"]["headers"].update(
                Authorization="Bearer hunter2hunter2"
            ),
            "literal secret at .mcp.servers.monty-fleet.headers.Authorization",
        ),
        (
            lambda c: c["mcp"]["servers"]["monty-fleet"].update(
                url="http://0.0.0.0:8766/mcp"
            ),
            "monty-fleet endpoint",
        ),
    ],
)
def test_mutation_is_caught(config: dict[str, Any], mutate: Any, expected: str) -> None:
    mutated = copy.deepcopy(config)
    mutate(mutated)
    assert any(expected in item for item in violations(mutated))


def test_no_private_addresses_or_hostnames_in_files() -> None:
    private = re.compile(
        r"\b(?:10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+"
        r"|172\.(?:1[6-9]|2\d|3[01])\.\d+\.\d+)\b|/home/"
    )
    for path in OPENCLAW_DIR.iterdir():
        assert not private.search(path.read_text()), path.name
