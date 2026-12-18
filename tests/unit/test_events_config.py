from pathlib import Path

import pytest

from monty.core.config import (
    ConfigError,
    HooksConfig,
    HwConfig,
    InputPin,
    load_config,
)


def hooks(tmp_path: Path, body: str) -> HooksConfig:
    path = tmp_path / "monty.toml"
    path.write_text(f"[fleet.hooks]\n{body}\n")
    return load_config(path).fleet.hooks


def inputs(tmp_path: Path, body: str) -> tuple[InputPin, ...]:
    path = tmp_path / "monty.toml"
    path.write_text(f'[hw.inputs.27]\nname = "pir"\n{body}\n')
    return load_config(path).hw.inputs


def test_inputs_are_unwatched_by_default(tmp_path: Path) -> None:
    (pin,) = inputs(tmp_path, "")
    assert (pin.watch, pin.debounce_ms) == (None, 50)
    assert InputPin(pin=1, name="a", pull_up=False).debounce_ms == 50
    assert HwConfig().inputs == ()


@pytest.mark.parametrize("mode", ["rising", "falling", "both"])
def test_watch_modes_are_read(tmp_path: Path, mode: str) -> None:
    (pin,) = inputs(tmp_path, f'watch = "{mode}"\ndebounce_ms = 0')
    assert (pin.watch, pin.debounce_ms) == (mode, 0)


@pytest.mark.parametrize("value", ["0", "5000", "250"])
def test_debounce_range_is_inclusive(tmp_path: Path, value: str) -> None:
    (pin,) = inputs(tmp_path, f"debounce_ms = {value}")
    assert pin.debounce_ms == int(value)


@pytest.mark.parametrize(
    "body",
    [
        'watch = "up"',
        "watch = true",
        "debounce_ms = -1",
        "debounce_ms = 5001",
        "debounce_ms = 1.5",
        "debounce_ms = true",
        'debounce_ms = "50"',
    ],
)
def test_bad_watch_settings_are_rejected(tmp_path: Path, body: str) -> None:
    with pytest.raises(ConfigError):
        inputs(tmp_path, body)


@pytest.mark.parametrize("name", ["PIR", "front door", "", "a" * 33, "pir!"])
def test_a_watched_input_needs_an_event_safe_name(tmp_path: Path, name: str) -> None:
    path = tmp_path / "monty.toml"
    path.write_text(f'[hw.inputs.27]\nname = "{name}"\nwatch = "both"\n')
    with pytest.raises(ConfigError):
        load_config(path)


def test_an_unwatched_input_keeps_any_name(tmp_path: Path) -> None:
    path = tmp_path / "monty.toml"
    path.write_text('[hw.inputs.27]\nname = "Front Door"\n')
    assert load_config(path).hw.inputs[0].name == "Front Door"


def test_hooks_defaults() -> None:
    config = HooksConfig()
    assert config.url == "http://127.0.0.1:18789/hooks/agent"
    assert config.enabled is False
    assert config.event_min_interval_seconds == 5
    assert (config.token_file, config.channel, config.to) == (None, None, None)


def test_hooks_settings_are_read(tmp_path: Path) -> None:
    config = hooks(
        tmp_path,
        'enabled = true\nurl = "http://localhost:9000/hooks/agent"\n'
        'token_file = "/t"\nchannel = "telegram"\nto = "room"\n'
        "event_min_interval_seconds = 2.5",
    )
    assert config == HooksConfig(
        url="http://localhost:9000/hooks/agent",
        token_file="/t",
        channel="telegram",
        to="room",
        event_min_interval_seconds=2.5,
        enabled=True,
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:18789/hooks/agent",
        "http://127.0.0.2/hooks/agent",
        "http://localhost/hooks/agent",
        "http://[::1]:18789/hooks/agent",
    ],
)
def test_loopback_urls_are_accepted(tmp_path: Path, url: str) -> None:
    assert hooks(tmp_path, f'url = "{url}"').url == url


@pytest.mark.parametrize(
    "url",
    [
        "http://hub.local:18789/hooks/agent",
        "http://192.0.2.10:18789/hooks/agent",
        "http://0.0.0.0:18789/hooks/agent",
        "https://127.0.0.1:18789/hooks/agent",
        "ftp://127.0.0.1/hooks/agent",
        "127.0.0.1:18789/hooks/agent",
        "http:///hooks/agent",
        "http://127.0.0.1@hub.local/hooks/agent",
    ],
)
def test_a_non_loopback_or_non_http_url_is_rejected(tmp_path: Path, url: str) -> None:
    with pytest.raises(ConfigError):
        hooks(tmp_path, f'url = "{url}"')


@pytest.mark.parametrize(
    "body",
    [
        "enabled = 1",
        "event_min_interval_seconds = -1",
        "event_min_interval_seconds = true",
        'event_min_interval_seconds = "5"',
        "event_min_interval_seconds = 100000",
        "channel = 3",
        'channel = ""',
        "surprise = 1",
    ],
)
def test_bad_hooks_settings_are_rejected(tmp_path: Path, body: str) -> None:
    with pytest.raises(ConfigError):
        hooks(tmp_path, body)
