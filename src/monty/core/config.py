"""Configuration loading for monty services."""

import math
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

DEFAULT_MAX_ON_SECONDS = 60
MAX_ON_SECONDS_CEILING = 3600
FIRST_PIN = 0
LAST_PIN = 27


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class OutputPin:
    pin: int
    name: str
    max_on_seconds: float


@dataclass(frozen=True)
class InputPin:
    pin: int
    name: str
    pull_up: bool


@dataclass(frozen=True)
class HwConfig:
    outputs: tuple[OutputPin, ...] = ()
    inputs: tuple[InputPin, ...] = ()


@dataclass(frozen=True)
class MontyConfig:
    hw: HwConfig = HwConfig()


def load_config(path: str | Path) -> MontyConfig:
    location = Path(path)
    try:
        text = location.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError(f"cannot read config {location}: {error}") from error
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"invalid TOML in {location}: {error}") from error
    return _parse_root(document)


def _parse_root(document: Mapping[str, Any]) -> MontyConfig:
    _reject_unknown(document, {"hw"}, "config")
    if "hw" not in document:
        return MontyConfig()
    return MontyConfig(hw=_parse_hw(_table(document["hw"], "hw")))


def _parse_hw(table: Mapping[str, Any]) -> HwConfig:
    _reject_unknown(table, {"outputs", "inputs"}, "hw")
    outputs = tuple(
        _parse_output(pin, entry)
        for pin, entry in _pin_entries(table.get("outputs", {}), "hw.outputs")
    )
    inputs = tuple(
        _parse_input(pin, entry)
        for pin, entry in _pin_entries(table.get("inputs", {}), "hw.inputs")
    )
    _check_unique(outputs, inputs)
    return HwConfig(outputs=outputs, inputs=inputs)


def _pin_entries(value: Any, where: str) -> list[tuple[int, Mapping[str, Any]]]:
    table = _table(value, where)
    return [
        (_parse_pin(key), _table(entry, f"{where}.{key}"))
        for key, entry in table.items()
    ]


def _parse_pin(key: str) -> int:
    canonical = key.isascii() and key.isdecimal() and str(int(key)) == key
    if not canonical or not FIRST_PIN <= int(key) <= LAST_PIN:
        raise ConfigError(
            f"pin {key} is not a BCM pin number ({FIRST_PIN} to {LAST_PIN})"
        )
    return int(key)


def _parse_output(pin: int, entry: Mapping[str, Any]) -> OutputPin:
    where = f"hw.outputs.{pin}"
    _reject_unknown(entry, {"name", "max_on_seconds"}, where)
    return OutputPin(
        pin=pin,
        name=_parse_name(entry, where),
        max_on_seconds=_parse_max_on_seconds(entry, where),
    )


def _parse_input(pin: int, entry: Mapping[str, Any]) -> InputPin:
    where = f"hw.inputs.{pin}"
    _reject_unknown(entry, {"name", "pull_up"}, where)
    pull_up = entry.get("pull_up", False)
    if not isinstance(pull_up, bool):
        raise ConfigError(f"{where}.pull_up must be true or false")
    return InputPin(pin=pin, name=_parse_name(entry, where), pull_up=pull_up)


def _parse_name(entry: Mapping[str, Any], where: str) -> str:
    name = entry.get("name")
    if not isinstance(name, str) or not name:
        raise ConfigError(f"{where}.name must be a non-empty string")
    return name


def _parse_max_on_seconds(entry: Mapping[str, Any], where: str) -> float:
    value = entry.get("max_on_seconds", DEFAULT_MAX_ON_SECONDS)
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ConfigError(f"{where}.max_on_seconds must be a number")
    if not math.isfinite(value) or not 0 < value <= MAX_ON_SECONDS_CEILING:
        raise ConfigError(
            f"{where}.max_on_seconds must be above 0 and at most "
            f"{MAX_ON_SECONDS_CEILING}"
        )
    return float(value)


def _check_unique(outputs: tuple[OutputPin, ...], inputs: tuple[InputPin, ...]) -> None:
    output_pins = {output.pin for output in outputs}
    for input_pin in inputs:
        if input_pin.pin in output_pins:
            raise ConfigError(
                f"pin {input_pin.pin} cannot be both an input and an output"
            )
    seen: set[str] = set()
    for named in (*outputs, *inputs):
        if named.name in seen:
            raise ConfigError(f"name {named.name!r} is used more than once")
        seen.add(named.name)


def _table(value: Any, where: str) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError(f"{where} must be a table")
    return cast("dict[str, Any]", value)


def _reject_unknown(table: Mapping[str, Any], allowed: set[str], where: str) -> None:
    for key in table:
        if key not in allowed:
            raise ConfigError(f"unknown key {key!r} in {where}")
